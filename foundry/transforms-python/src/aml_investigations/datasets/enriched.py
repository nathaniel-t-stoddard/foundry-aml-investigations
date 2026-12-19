"""Golden records, counterparties, the enriched ledger, money-flow network, behaviour features and
watchlist screening."""

from __future__ import annotations

import polars as pl
from rapidfuzz import fuzz, process

from aml_investigations import paths
from aml_investigations.utils import calendar
from aml_investigations.utils import normalize as n
from transforms import expectations as E
from transforms.api import Check, Input, LightweightInput, LightweightOutput, Output, transform

SYSTEM_PRIORITY = {"CORE": 0, "TREASURY": 1, "DIGITAL": 2, "CARD": 3}
RISK_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
NEAR_CTR_LOW, CTR_THRESHOLD = 8_000.0, 10_000.0
SCREENING_MIN_SCORE = 88  # token-sort similarity (0-100) below which a name is not reported


def _first_by_priority(r: pl.DataFrame, col: str, source_alias: str | None = None) -> pl.DataFrame:
    sel = [pl.col(col).first()]
    if source_alias:
        sel.append(pl.col("source_record_id").first().alias(source_alias))
    return (
        r.filter(pl.col(col).is_not_null())
        .sort("entity_id", "prio", "source_record_id")
        .group_by("entity_id", maintain_order=True)
        .agg(sel)
    )


def _latest(r: pl.DataFrame, cols: list[str], source_alias: str) -> pl.DataFrame:
    return (
        r.filter(pl.col(cols[0]).is_not_null())
        .sort(
            ["entity_id", "record_created", "prio", "source_record_id"],
            descending=[False, True, False, False],
            nulls_last=True,
        )
        .group_by("entity_id", maintain_order=True)
        .agg([pl.col(c).first() for c in cols] + [pl.col("source_record_id").first().alias(source_alias)])
    )


@transform.using(
    out=Output(
        paths.ENTITIES,
        checks=[
            Check(E.primary_key("entity_id"), "entity pk"),
            Check(E.col("display_name").non_null(), "every entity has a name"),
            Check(E.col("entity_type").is_in("PERSON", "BUSINESS"), "entity type conformed"),
        ],
    ),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    clusters=Input(paths.ER_CLUSTERS),
    industries=Input(paths.REF_INDUSTRIES),
)
def entities(
    records: LightweightInput, clusters: LightweightInput, industries: LightweightInput, out: LightweightOutput
) -> None:
    """Golden record per resolved entity, with field-level survivorship and provenance.

    * name and tax id: most trusted system (CORE, then TREASURY, DIGITAL, CARD)
    * date of birth: most frequent value across records, ties broken by system trust
    * address, phone, e-mail: most recently created record that has one
    * KYC risk: highest rating any system holds
    """
    r = (
        records.polars()
        .join(clusters.polars().select("source_record_id", "entity_id"), on="source_record_id")
        .with_columns(pl.col("source_system").replace_strict(SYSTEM_PRIORITY).alias("prio"))
    )
    base = r.group_by("entity_id").agg(
        pl.col("party_type").first().alias("entity_type"),
        pl.len().alias("record_count"),
        pl.col("source_system").unique().sort().str.join(",").alias("source_systems"),
        pl.col("record_created").min().alias("customer_since"),
        pl.col("kyc_risk").replace_strict(RISK_RANK, default=None).max().alias("kyc_rank"),
        pl.col("device_id").drop_nulls().unique().sort().str.join(",").alias("device_ids"),
    )
    name = _first_by_priority(r, "display_name", "name_source")
    legal = _first_by_priority(r, "business_name").rename({"business_name": "legal_name"})
    tax = _first_by_priority(r, "tax_id")
    naics = _first_by_priority(r, "naics")
    owners = _first_by_priority(r, "beneficial_owners")
    dob = (
        r.filter(pl.col("dob").is_not_null())
        .group_by("entity_id", "dob")
        .agg(pl.len().alias("n"), pl.col("prio").min(), pl.col("source_record_id").min().alias("dob_source"))
        .sort(["entity_id", "n", "prio", "dob"], descending=[False, True, False, False])
        .group_by("entity_id", maintain_order=True)
        .agg(pl.col("dob").first(), pl.col("dob_source").first())
    )
    addr = _latest(r, ["address_line", "unit", "city", "state", "zip5"], "address_source")
    zip_any = _latest(r, ["zip5"], "zip_source").select("entity_id", pl.col("zip5").alias("zip_fallback"))
    phone = _latest(r, ["phone"], "phone_source")
    email = _latest(r, ["email"], "email_source")
    ind = industries.polars().select(
        pl.col("naics"), pl.col("label").alias("industry"), (pl.col("cash_intensive") == "true").alias("cash_intensive")
    )
    df = base
    for part in (name, legal, tax, naics, owners, dob, addr, zip_any, phone, email):
        df = df.join(part, on="entity_id", how="left")
    df = (
        df.join(ind, on="naics", how="left")
        .with_columns(
            pl.coalesce("zip5", "zip_fallback").alias("zip5"),
            pl.col("kyc_rank").replace_strict({1: "LOW", 2: "MEDIUM", 3: "HIGH"}, default="UNRATED").alias("kyc_risk"),
            pl.col("cash_intensive").fill_null(False),
        )
        .drop("zip_fallback", "kyc_rank")
        .sort("entity_id")
    )
    out.write_table(df)


@transform.using(
    out=Output(paths.COUNTERPARTIES, checks=[Check(E.primary_key("counterparty_id"), "counterparty pk")]),
    txns=Input(paths.CLEAN_TRANSACTIONS),
    jurisdictions=Input(paths.REF_JURISDICTIONS),
)
def counterparties(txns: LightweightInput, jurisdictions: LightweightInput, out: LightweightOutput) -> None:
    """External parties customers send money to or receive it from (card merchants excluded)."""
    t = txns.polars(lazy=True).filter(
        ~pl.col("counterparty_internal") & pl.col("counterparty_account").is_not_null() & (pl.col("channel") != "CARD")
    )
    cp = t.group_by("counterparty_account").agg(
        pl.col("counterparty_name").drop_nulls().mode().sort().first().alias("name"),
        pl.col("counterparty_name").drop_nulls().n_unique().alias("name_variants"),
        pl.col("counterparty_country").drop_nulls().mode().sort().first().alias("country"),
        pl.len().alias("txn_count"),
        pl.col("amount").filter(pl.col("direction") == "DR").sum().alias("total_sent_by_customers"),
        pl.col("amount").filter(pl.col("direction") == "CR").sum().alias("total_received_by_customers"),
        pl.col("account_id").n_unique().alias("customer_accounts"),
        pl.col("posted_at").min().alias("first_seen"),
        pl.col("posted_at").max().alias("last_seen"),
        pl.col("channel").unique().sort().str.join(",").alias("channels"),
    )
    risk = jurisdictions.polars(lazy=True).select(
        pl.col("code").alias("country"), pl.col("risk").alias("jurisdiction_risk")
    )
    df = (
        cp.rename({"counterparty_account": "counterparty_id"})
        .join(risk, on="country", how="left")
        .with_columns(pl.col("jurisdiction_risk").fill_null("UNKNOWN"))
    )
    out.write_table(df.sort("counterparty_id"))


@transform.using(
    out=Output(
        paths.TRANSACTIONS_ENRICHED,
        checks=[
            Check(E.primary_key("txn_id"), "one row per transaction"),
            Check(E.col("entity_id").non_null(), "every transaction belongs to a resolved entity"),
        ],
    ),
    txns=Input(paths.CLEAN_TRANSACTIONS),
    accounts=Input(paths.CLEAN_ACCOUNTS),
    clusters=Input(paths.ER_CLUSTERS),
    entities_in=Input(paths.ENTITIES),
    jurisdictions=Input(paths.REF_JURISDICTIONS),
    branches=Input(paths.REF_BRANCHES),
)
def transactions_enriched(
    txns: LightweightInput,
    accounts: LightweightInput,
    clusters: LightweightInput,
    entities_in: LightweightInput,
    jurisdictions: LightweightInput,
    branches: LightweightInput,
    out: LightweightOutput,
) -> None:
    """Every transaction with the entity on our side, the entity or counterparty on the other side,
    its monitoring period, jurisdiction risk and cash-handling context."""
    owners = (
        accounts.polars(lazy=True)
        .select("account_id", "owner_record_id", "product")
        .join(
            clusters.polars(lazy=True).select(pl.col("source_record_id").alias("owner_record_id"), "entity_id"),
            on="owner_record_id",
            how="left",
        )
    )
    t = (
        txns.polars(lazy=True)
        .join(owners.select("account_id", "entity_id", "product"), on="account_id", how="left")
        .join(
            owners.select(
                pl.col("account_id").alias("counterparty_account"), pl.col("entity_id").alias("counterparty_entity_id")
            ),
            on="counterparty_account",
            how="left",
        )
        .join(
            jurisdictions.polars(lazy=True).select(
                pl.col("code").alias("counterparty_country"), pl.col("risk").alias("jurisdiction_risk")
            ),
            on="counterparty_country",
            how="left",
        )
        .join(
            branches.polars(lazy=True).select("branch_code", pl.col("state").alias("branch_state")),
            on="branch_code",
            how="left",
        )
        .join(
            entities_in.polars(lazy=True).select("entity_id", pl.col("state").alias("entity_state")),
            on="entity_id",
            how="left",
        )
    )
    cash_in = (pl.col("channel") == "CASH") & (pl.col("direction") == "CR")
    t = t.with_columns(
        pl.when(pl.col("counterparty_internal") | (pl.col("channel") == "CARD"))
        .then(None)
        .otherwise(pl.col("counterparty_account"))
        .alias("counterparty_id"),
        (pl.col("counterparty_entity_id") == pl.col("entity_id")).fill_null(False).alias("is_self_transfer"),
        calendar.period_of(pl.col("posted_at")).alias("period"),
        (pl.col("jurisdiction_risk") == "HIGH").fill_null(False).alias("high_risk_jurisdiction"),
        (cash_in & (pl.col("amount") >= NEAR_CTR_LOW) & (pl.col("amount") < CTR_THRESHOLD)).alias("cash_near_ctr"),
        (
            cash_in
            & pl.col("entity_state").is_not_null()
            & pl.col("branch_state").is_not_null()
            & (pl.col("branch_state") != pl.col("entity_state"))
        ).alias("cash_out_of_area"),
    ).filter(pl.col("period").is_between(0, calendar.N_PERIODS - 1))
    out.write_table(t.sort("posted_at", "txn_id"))


@transform.using(
    out=Output(
        paths.NETWORK_EDGES,
        checks=[Check(E.primary_key("source_id", "target_id", "period"), "one edge per pair and period")],
    ),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
)
def network_edges(txns: LightweightInput, out: LightweightOutput) -> None:
    """Directed money flows between entities and counterparties, per monitoring period.

    Internal transfers appear on both accounts; only the paying side is kept so each flow counts once.
    Card purchases, cash and transfers between an entity's own accounts are not network flows.
    """
    t = txns.polars(lazy=True).filter(~pl.col("is_self_transfer") & (pl.col("channel") != "CARD"))
    internal = t.filter(
        pl.col("counterparty_internal") & (pl.col("direction") == "DR") & pl.col("counterparty_entity_id").is_not_null()
    ).select(
        pl.col("entity_id").alias("source_id"),
        pl.lit("ENTITY").alias("source_kind"),
        pl.col("counterparty_entity_id").alias("target_id"),
        pl.lit("ENTITY").alias("target_kind"),
        "period",
        "amount",
        "posted_at",
        "channel",
    )
    ext = t.filter(pl.col("counterparty_id").is_not_null())
    out_ext = ext.filter(pl.col("direction") == "DR").select(
        pl.col("entity_id").alias("source_id"),
        pl.lit("ENTITY").alias("source_kind"),
        pl.col("counterparty_id").alias("target_id"),
        pl.lit("COUNTERPARTY").alias("target_kind"),
        "period",
        "amount",
        "posted_at",
        "channel",
    )
    in_ext = ext.filter(pl.col("direction") == "CR").select(
        pl.col("counterparty_id").alias("source_id"),
        pl.lit("COUNTERPARTY").alias("source_kind"),
        pl.col("entity_id").alias("target_id"),
        pl.lit("ENTITY").alias("target_kind"),
        "period",
        "amount",
        "posted_at",
        "channel",
    )
    edges = (
        pl.concat([internal, out_ext, in_ext])
        .group_by("source_id", "source_kind", "target_id", "target_kind", "period")
        .agg(
            pl.len().alias("txn_count"),
            pl.col("amount").sum().round(2).alias("amount"),
            pl.col("posted_at").min().alias("first_at"),
            pl.col("posted_at").max().alias("last_at"),
            pl.col("channel").unique().sort().str.join(",").alias("channels"),
        )
        .sort("source_id", "target_id", "period")
    )
    out.write_table(edges)


def _rapid_out(t: pl.DataFrame, days: int = 3) -> pl.DataFrame:
    """Value of inbound funds matched by outbound payments within ``days`` days, per entity-period."""
    daily = t.group_by("entity_id", "posted_date", "period").agg(
        pl.col("amount").filter(pl.col("direction") == "CR").sum().alias("in_d"),
        pl.col("amount").filter(pl.col("direction") == "DR").sum().alias("out_d"),
    )
    outs = daily.select("entity_id", "posted_date", "out_d")
    acc = daily.with_columns(pl.lit(0.0).alias("out_next"))
    for k in range(days + 1):
        shifted = outs.with_columns((pl.col("posted_date") - pl.duration(days=k)).alias("posted_date")).rename(
            {"out_d": f"o{k}"}
        )
        acc = (
            acc.join(shifted, on=["entity_id", "posted_date"], how="left")
            .with_columns((pl.col("out_next") + pl.col(f"o{k}").fill_null(0.0)).alias("out_next"))
            .drop(f"o{k}")
        )
    return acc.group_by("entity_id", "period").agg(
        pl.min_horizontal("in_d", "out_next").sum().alias("rapid_out_amount")
    )


def _foreign_returns(edges: pl.DataFrame, countries: pl.DataFrame) -> pl.DataFrame:
    """Money that comes back from abroad: inbound from a foreign counterparty that the entity paid,
    directly or through an entity it paid, in the same or the previous period."""
    out_ext = edges.filter((pl.col("source_kind") == "ENTITY") & (pl.col("target_kind") == "COUNTERPARTY")).select(
        pl.col("source_id").alias("entity_id"),
        pl.col("target_id").alias("counterparty_id"),
        pl.col("period").alias("p_out"),
    )
    out_int = edges.filter((pl.col("source_kind") == "ENTITY") & (pl.col("target_kind") == "ENTITY")).select(
        pl.col("source_id").alias("entity_id"), pl.col("target_id").alias("via"), pl.col("period").alias("p1")
    )
    two_hop = out_int.join(out_ext.rename({"entity_id": "via"}), on="via").select(
        "entity_id", "counterparty_id", pl.max_horizontal("p1", "p_out").alias("p_out")
    )
    reach = pl.concat([out_ext, two_hop]).unique()
    foreign = countries.filter(pl.col("country") != "US").select("counterparty_id")
    inbound = (
        edges.filter((pl.col("source_kind") == "COUNTERPARTY") & (pl.col("target_kind") == "ENTITY"))
        .select(
            pl.col("target_id").alias("entity_id"),
            pl.col("source_id").alias("counterparty_id"),
            pl.col("period"),
            "amount",
        )
        .join(foreign, on="counterparty_id")
    )
    return (
        inbound.join(reach, on=["entity_id", "counterparty_id"])
        .filter((pl.col("period") - pl.col("p_out")).is_between(0, 1))
        .unique(subset=["entity_id", "counterparty_id", "period"])
        .group_by("entity_id", "period")
        .agg(pl.col("amount").sum().alias("foreign_return_amount"))
    )


def _shared_identifiers(records: pl.DataFrame) -> pl.DataFrame:
    """How many other entities share a device, phone or street address with each entity."""
    result = records.select("entity_id").unique()
    for name, cols in (("device", ["device_id"]), ("phone", ["phone"]), ("address", ["address_line", "zip5"])):
        pairs = (
            records.filter(pl.all_horizontal([pl.col(c).is_not_null() for c in cols]))
            .select("entity_id", pl.concat_str(cols, separator="|").alias("v"))
            .unique()
        )
        counts = (
            pairs.join(pairs, on="v", suffix="_o")
            .filter(pl.col("entity_id") != pl.col("entity_id_o"))
            .group_by("entity_id")
            .agg(pl.col("entity_id_o").n_unique().alias(f"shared_{name}_entities"))
        )
        result = result.join(counts, on="entity_id", how="left")
    return result.fill_null(0)


@transform.using(
    out=Output(
        paths.ENTITY_FEATURES,
        checks=[
            Check(E.primary_key("entity_id", "period"), "one row per entity and period"),
            Check(E.col("total_in").gte(0), "non-negative inflow"),
        ],
    ),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
    edges=Input(paths.NETWORK_EDGES),
    entities_in=Input(paths.ENTITIES),
    counterparties_in=Input(paths.COUNTERPARTIES),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    clusters=Input(paths.ER_CLUSTERS),
    accounts=Input(paths.CLEAN_ACCOUNTS),
)
def entity_period_features(
    txns: LightweightInput,
    edges: LightweightInput,
    entities_in: LightweightInput,
    counterparties_in: LightweightInput,
    records: LightweightInput,
    clusters: LightweightInput,
    accounts: LightweightInput,
    out: LightweightOutput,
) -> None:
    """Behaviour per entity and 30-day period: the inputs to monitoring rules and the alert model."""
    t = txns.polars().filter(~pl.col("is_self_transfer"))
    cr, dr = pl.col("direction") == "CR", pl.col("direction") == "DR"
    cash, wire = pl.col("channel") == "CASH", pl.col("channel") == "WIRE"
    node = pl.coalesce("counterparty_id", "counterparty_entity_id")
    flows = ~pl.col("channel").is_in(["CASH", "CARD"])
    base = t.group_by("entity_id", "period").agg(
        pl.len().alias("txn_count"),
        pl.col("amount").filter(cr).sum().alias("total_in"),
        pl.col("amount").filter(dr).sum().alias("total_out"),
        pl.col("amount").filter(cr).max().alias("max_credit"),
        pl.col("amount").filter(cash & cr).sum().alias("cash_in"),
        (cash & cr).sum().alias("cash_deposits"),
        pl.col("cash_near_ctr").sum().alias("cash_near_ctr_count"),
        (cash & cr & (pl.col("amount") >= CTR_THRESHOLD)).sum().alias("cash_over_ctr_count"),
        pl.col("amount").filter(pl.col("cash_near_ctr")).sum().alias("cash_near_ctr_total"),
        pl.col("branch_code").filter(cash & cr).drop_nulls().n_unique().alias("cash_branches"),
        pl.col("cash_out_of_area").sum().alias("cash_out_of_area_count"),
        node.filter(cr & flows).drop_nulls().n_unique().alias("inbound_sources"),
        node.filter(dr & flows).drop_nulls().n_unique().alias("outbound_targets"),
        pl.col("amount").filter(wire & cr).sum().alias("wire_in"),
        pl.col("amount").filter(wire & dr).sum().alias("wire_out"),
        pl.col("amount").filter(wire & cr & pl.col("high_risk_jurisdiction")).sum().alias("high_risk_wire_in"),
        pl.col("amount").filter(wire & dr & pl.col("high_risk_jurisdiction")).sum().alias("high_risk_wire_out"),
        pl.col("counterparty_country")
        .filter(wire & pl.col("high_risk_jurisdiction"))
        .drop_nulls()
        .n_unique()
        .alias("high_risk_countries"),
        (cr & pl.col("memo").str.contains("PAYROLL").fill_null(False)).any().alias("receives_payroll"),
        ((pl.col("channel") == "CARD") & dr).sum().alias("card_purchases"),
        (cr & ((pl.col("amount") % 100) == 0) & (pl.col("amount") >= 1000)).sum().alias("round_credits"),
    )
    cps = counterparties_in.polars().select("counterparty_id", "country")
    rec = records.polars().join(clusters.polars().select("source_record_id", "entity_id"), on="source_record_id")
    tenure = (
        accounts.polars()
        .join(
            clusters.polars().select(pl.col("source_record_id").alias("owner_record_id"), "entity_id"),
            on="owner_record_id",
        )
        .group_by("entity_id")
        .agg(
            pl.col("opened_date").min().alias("first_account_opened"),
            pl.col("opened_date").max().alias("last_account_opened"),
        )
    )
    ent = entities_in.polars().select(
        "entity_id", "entity_type", "kyc_risk", "cash_intensive", pl.col("state").alias("entity_state")
    )
    df = (
        base.join(_rapid_out(t), on=["entity_id", "period"], how="left")
        .join(_foreign_returns(edges.polars(), cps), on=["entity_id", "period"], how="left")
        .join(_shared_identifiers(rec), on="entity_id", how="left")
        .join(tenure, on="entity_id", how="left")
        .join(ent, on="entity_id", how="left")
        .with_columns(calendar.period_start_expr(pl.col("period")).alias("period_start"))
        .with_columns(
            (pl.col("period_start") + pl.duration(days=calendar.PERIOD_DAYS - 1)).alias("period_end"),
            pl.col("rapid_out_amount").fill_null(0.0),
            pl.col("foreign_return_amount").fill_null(0.0),
        )
        .with_columns(
            (pl.col("rapid_out_amount") / pl.col("total_in"))
            .fill_nan(0.0)
            .fill_null(0.0)
            .clip(0, 1)
            .alias("rapid_out_ratio"),
            (pl.col("period_end") - pl.col("first_account_opened")).dt.total_days().alias("relationship_days"),
            (pl.col("period_end") - pl.col("last_account_opened")).dt.total_days().alias("newest_account_days"),
            (pl.col("wire_out") / pl.col("total_out")).fill_nan(0.0).fill_null(0.0).alias("wire_out_share"),
            pl.col("kyc_risk").replace_strict(RISK_RANK, default=0).alias("kyc_rank"),
            (pl.col("entity_type") == "BUSINESS").alias("is_business"),
        )
        .sort("entity_id", "period")
    )
    float_cols = [c for c, dt in df.schema.items() if dt in (pl.Float64, pl.Float32)]
    out.write_table(df.with_columns([pl.col(c).round(4) for c in float_cols]))


@transform.using(
    out=Output(
        paths.SCREENING_HITS,
        checks=[
            Check(E.primary_key("hit_id"), "hit pk"),
            Check(E.col("name_score").gte(SCREENING_MIN_SCORE / 100), "only reportable similarities"),
        ],
    ),
    watchlist=Input(paths.CLEAN_WATCHLIST),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    clusters=Input(paths.ER_CLUSTERS),
    counterparties_in=Input(paths.COUNTERPARTIES),
)
def watchlist_screening(
    watchlist: LightweightInput,
    records: LightweightInput,
    clusters: LightweightInput,
    counterparties_in: LightweightInput,
    out: LightweightOutput,
) -> None:
    """Fuzzy name screening of customers (every name variant across their records) and payment
    counterparties against the watchlist. Date of birth confirms or contradicts a person match."""
    wl = watchlist.polars()
    rec = records.polars().join(clusters.polars().select("source_record_id", "entity_id"), on="source_record_id")
    person_rec = rec.filter(pl.col("party_type") == "PERSON")
    resolved_dob = person_rec.group_by("entity_id").agg(pl.col("dob").drop_nulls().mode().min().alias("resolved_dob"))
    persons = person_rec.join(resolved_dob, on="entity_id", how="left").select(
        pl.lit("ENTITY").alias("subject_kind"),
        pl.col("entity_id").alias("subject_id"),
        pl.concat_str(["first_name", "last_name"], separator=" ").alias("query"),
        # A record without a date of birth (the card platform keeps none) borrows the customer's resolved one.
        # Otherwise its UNKNOWN result would outscore the MISMATCH that clears the hit, and hide the evidence.
        pl.coalesce("dob", "resolved_dob").alias("dob"),
        pl.lit(None, pl.String).alias("country"),
    )
    businesses = pl.concat(
        [
            rec.filter(pl.col("party_type") == "BUSINESS").select(
                pl.lit("ENTITY").alias("subject_kind"),
                pl.col("entity_id").alias("subject_id"),
                n.business_name(pl.col(c)).alias("query"),
                pl.lit(None, pl.Date).alias("dob"),
                pl.lit(None, pl.String).alias("country"),
            )
            for c in ("business_name", "dba_name")
        ]
    )
    cps = counterparties_in.polars().select(
        pl.lit("COUNTERPARTY").alias("subject_kind"),
        pl.col("counterparty_id").alias("subject_id"),
        n.business_name(pl.col("name")).alias("query"),
        pl.lit(None, pl.Date).alias("dob"),
        "country",
    )
    hits: list[pl.DataFrame] = []
    for subjects, entry_types in ((persons, ["INDIVIDUAL"]), (businesses, ["ENTITY"]), (cps, ["ENTITY", "INDIVIDUAL"])):
        q = (
            subjects.filter(pl.col("query").is_not_null())
            .unique(subset=["subject_id", "query", "dob"])
            .sort("subject_id", "query", "dob")
        )
        w = wl.filter(pl.col("entry_type").is_in(entry_types)).sort("uid", "listed_name")
        if q.is_empty() or w.is_empty():
            continue
        scores = process.cdist(q["query"].to_list(), w["name_norm"].to_list(), scorer=fuzz.token_sort_ratio, workers=1)
        qi, wi = (scores >= SCREENING_MIN_SCORE).nonzero()
        if len(qi) == 0:
            continue
        hits.append(
            pl.concat(
                [
                    q[qi.tolist()].rename({"dob": "subject_dob", "country": "subject_country"}),
                    w[wi.tolist()].select(
                        "uid",
                        "entry_type",
                        "listed_name",
                        "primary_name",
                        "program",
                        "nationality",
                        pl.col("dob").alias("listed_dob"),
                    ),
                ],
                how="horizontal",
            ).with_columns(pl.Series("name_score", (scores[qi, wi] / 100).round(4)))
        )
    if not hits:
        out.write_table(pl.DataFrame(schema={"hit_id": pl.String, "name_score": pl.Float64}))
        return
    df = pl.concat(hits)
    dob_gap = (pl.col("subject_dob") - pl.col("listed_dob")).dt.total_days().abs()
    df = (
        df.with_columns(
            pl.when(pl.col("subject_dob").is_null() | pl.col("listed_dob").is_null())
            .then(pl.lit("UNKNOWN"))
            .when(dob_gap == 0)
            .then(pl.lit("MATCH"))
            .when(dob_gap <= 366)
            .then(pl.lit("NEAR"))
            .otherwise(pl.lit("MISMATCH"))
            .alias("dob_result"),
            pl.when(pl.col("subject_country").is_null())
            .then(pl.lit("UNKNOWN"))
            .when(pl.col("subject_country") == pl.col("nationality"))
            .then(pl.lit("MATCH"))
            .otherwise(pl.lit("MISMATCH"))
            .alias("country_result"),
        )
        .with_columns(
            (
                pl.col("name_score")
                + pl.col("dob_result").replace_strict({"MATCH": 0.05, "NEAR": 0.0, "UNKNOWN": 0.0, "MISMATCH": -0.15})
                + pl.col("country_result").replace_strict({"MATCH": 0.03, "UNKNOWN": 0.0, "MISMATCH": -0.1})
            )
            .clip(0, 1)
            .round(4)
            .alias("screening_score")
        )
        .sort(["subject_id", "uid", "screening_score"], descending=[False, False, True])
        .unique(subset=["subject_id", "uid"], keep="first", maintain_order=True)
        .with_columns(
            pl.concat_str([pl.lit("SH-"), pl.col("subject_id"), pl.lit("-"), pl.col("uid")]).alias("hit_id"),
            pl.when((pl.col("screening_score") >= 0.95) & (pl.col("dob_result") == "MATCH"))
            .then(pl.lit("LIKELY_MATCH"))
            .when((pl.col("dob_result") == "MISMATCH") | (pl.col("country_result") == "MISMATCH"))
            .then(pl.lit("LIKELY_FALSE_POSITIVE"))
            .otherwise(pl.lit("NEEDS_REVIEW"))
            .alias("recommendation"),
        )
        .rename({"query": "subject_name"})
        .sort("hit_id")
    )
    out.write_table(df)
