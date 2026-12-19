"""Ontology backing datasets: one dataset per object type, shaped for Ontology Manager mappings.

Columns are snake_case; ``foundry/ontology/ontology.yaml`` maps each column to a property apiName.
Tax identifiers are masked here, so the full value never reaches the object layer or the apps.
"""

from __future__ import annotations

import polars as pl

from aml_investigations import paths
from aml_investigations.utils import calendar
from aml_investigations.utils import monitoring as M
from transforms import expectations as E
from transforms.api import Check, Input, LightweightInput, LightweightOutput, Output, transform

CANDIDATE_MIN_P, CANDIDATE_MAX_P = 0.2, 0.95  # the band where a person should look at the pair
SAR_FILING_DAYS = 30  # SARs are due 30 calendar days after initial detection of suspicious activity
WEIGHT_COLUMNS = [
    "weight_first_name_canonical",
    "weight_last_name",
    "weight_dob",
    "weight_location",
    "weight_phone",
    "weight_email",
    "weight_business_name",
    "weight_tax_id",
]


def mask_tax_id(col: str = "tax_id") -> pl.Expr:
    digits = pl.col(col).str.replace_all(r"\D", "")
    return pl.when(digits.str.len_chars() >= 4).then(pl.lit("•••••") + digits.str.slice(-4)).otherwise(None)


def _period_bounds(period: pl.Expr) -> list[pl.Expr]:
    start = calendar.period_start_ts_expr(period)
    return [
        start.alias("period_start"),
        (start + pl.duration(days=calendar.PERIOD_DAYS) - pl.duration(seconds=1)).alias("period_end"),
    ]


@transform.using(
    out=Output(paths.ONT_ENTITY, checks=[Check(E.primary_key("entity_id"), "pk")]),
    entities=Input(paths.ENTITIES),
    alerts=Input(paths.ALERTS_SCORED),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
    accounts=Input(paths.CLEAN_ACCOUNTS),
    clusters=Input(paths.ER_CLUSTERS),
    screening=Input(paths.SCREENING_HITS),
    features=Input(paths.ENTITY_FEATURES),
    dispositions=Input(paths.RAW_LEGACY_DISPOSITIONS),
)
def ontology_entity(
    entities: LightweightInput,
    alerts: LightweightInput,
    txns: LightweightInput,
    accounts: LightweightInput,
    clusters: LightweightInput,
    screening: LightweightInput,
    features: LightweightInput,
    dispositions: LightweightInput,
    out: LightweightOutput,
) -> None:
    a = (
        alerts.polars()
        .group_by("entity_id")
        .agg(
            (pl.col("status") == "NEW").sum().alias("open_alert_count"),
            pl.len().alias("alert_count"),
            pl.col("model_score")
            .filter(pl.col("period") == calendar.CURRENT_PERIOD)
            .max()
            .alias("current_model_score"),
            pl.col("priority").filter(pl.col("period") == calendar.CURRENT_PERIOD).first().alias("current_priority"),
        )
    )
    sars = (
        M.legacy_outcomes(dispositions.polars(), clusters.polars())
        .group_by("entity_id")
        .agg(pl.col("legacy_sar").sum().alias("prior_sar_count"))
    )
    t = (
        txns.polars(lazy=True)
        .filter(~pl.col("is_self_transfer"))
        .group_by("entity_id")
        .agg(
            pl.col("amount").filter(pl.col("direction") == "CR").sum().round(2).alias("total_in"),
            pl.col("amount").filter(pl.col("direction") == "DR").sum().round(2).alias("total_out"),
            pl.len().alias("txn_count"),
            pl.col("posted_at").max().alias("last_activity_at"),
        )
        .collect()
    )
    acct = (
        accounts.polars()
        .join(
            clusters.polars().select(pl.col("source_record_id").alias("owner_record_id"), "entity_id"),
            on="owner_record_id",
        )
        .group_by("entity_id")
        .agg(pl.len().alias("account_count"))
    )
    hits = (
        screening.polars()
        .filter(pl.col("subject_kind") == "ENTITY")
        .group_by(pl.col("subject_id").alias("entity_id"))
        .agg(
            (pl.col("recommendation") != "LIKELY_FALSE_POSITIVE").sum().alias("open_watchlist_hits"),
            pl.col("screening_score").max().alias("watchlist_top_score"),
        )
    )
    shared = (
        features.polars()
        .group_by("entity_id")
        .agg(
            pl.col("shared_device_entities").max(),
            pl.col("shared_phone_entities").max(),
            pl.col("shared_address_entities").max(),
        )
    )
    df = entities.polars()
    for part in (a, sars, t, acct, hits, shared):
        df = df.join(part, on="entity_id", how="left")
    df = df.with_columns(
        mask_tax_id().alias("tax_id_masked"),
        pl.col("device_ids").str.split(",").list.len().fill_null(0).alias("device_count"),
        *[
            pl.col(c).fill_null(0)
            for c in (
                "open_alert_count",
                "alert_count",
                "prior_sar_count",
                "txn_count",
                "account_count",
                "open_watchlist_hits",
                "shared_device_entities",
                "shared_phone_entities",
                "shared_address_entities",
            )
        ],
        pl.col("total_in").fill_null(0.0),
        pl.col("total_out").fill_null(0.0),
    ).drop("tax_id", "device_ids")
    out.write_table(df.sort("entity_id"))


@transform.using(
    out=Output(paths.ONT_SOURCE_RECORD, checks=[Check(E.primary_key("source_record_id"), "pk")]),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    clusters=Input(paths.ER_CLUSTERS),
)
def ontology_source_record(records: LightweightInput, clusters: LightweightInput, out: LightweightOutput) -> None:
    df = records.polars().join(clusters.polars().drop("party_type"), on="source_record_id", how="left")
    out.write_table(
        df.with_columns(mask_tax_id().alias("tax_id_masked")).drop("tax_id", "name_key").sort("source_record_id")
    )


@transform.using(
    out=Output(
        paths.ONT_ACCOUNT,
        checks=[Check(E.primary_key("account_id"), "pk"), Check(E.col("entity_id").non_null(), "owner resolved")],
    ),
    accounts=Input(paths.CLEAN_ACCOUNTS),
    clusters=Input(paths.ER_CLUSTERS),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
)
def ontology_account(
    accounts: LightweightInput, clusters: LightweightInput, txns: LightweightInput, out: LightweightOutput
) -> None:
    activity = (
        txns.polars(lazy=True)
        .group_by("account_id")
        .agg(
            pl.len().alias("txn_count"),
            pl.col("amount").filter(pl.col("direction") == "CR").sum().round(2).alias("total_in"),
            pl.col("amount").filter(pl.col("direction") == "DR").sum().round(2).alias("total_out"),
            pl.col("posted_at").max().alias("last_activity_at"),
        )
        .collect()
    )
    df = (
        accounts.polars()
        .join(
            clusters.polars().select(pl.col("source_record_id").alias("owner_record_id"), "entity_id"),
            on="owner_record_id",
            how="left",
        )
        .join(activity, on="account_id", how="left")
        .with_columns(
            pl.col("txn_count").fill_null(0), pl.col("total_in").fill_null(0.0), pl.col("total_out").fill_null(0.0)
        )
    )
    out.write_table(df.sort("account_id"))


@transform.using(
    out=Output(paths.ONT_TRANSACTION, checks=[Check(E.primary_key("txn_id"), "pk")]),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
)
def ontology_transaction(txns: LightweightInput, out: LightweightOutput) -> None:
    out.write_table(
        txns.polars(lazy=True).select(
            "txn_id",
            "account_id",
            "entity_id",
            "posted_at",
            "direction",
            "amount",
            "currency",
            "original_amount",
            "channel",
            "tran_code",
            "counterparty_name",
            "counterparty_id",
            "counterparty_entity_id",
            "counterparty_country",
            "jurisdiction_risk",
            "branch_code",
            "branch_state",
            "memo",
            "period",
            "high_risk_jurisdiction",
            "cash_near_ctr",
            "cash_out_of_area",
            "is_self_transfer",
            "source_feed",
        )
    )


@transform.using(
    out=Output(paths.ONT_COUNTERPARTY, checks=[Check(E.primary_key("counterparty_id"), "pk")]),
    counterparties=Input(paths.COUNTERPARTIES),
    screening=Input(paths.SCREENING_HITS),
)
def ontology_counterparty(
    counterparties: LightweightInput, screening: LightweightInput, out: LightweightOutput
) -> None:
    hits = (
        screening.polars()
        .filter(pl.col("subject_kind") == "COUNTERPARTY")
        .group_by(pl.col("subject_id").alias("counterparty_id"))
        .agg(
            pl.col("screening_score").max().alias("watchlist_top_score"),
            (pl.col("recommendation") != "LIKELY_FALSE_POSITIVE").sum().alias("open_watchlist_hits"),
        )
    )
    df = (
        counterparties.polars()
        .join(hits, on="counterparty_id", how="left")
        .with_columns(pl.col("open_watchlist_hits").fill_null(0))
    )
    out.write_table(df.sort("counterparty_id"))


@transform.using(
    out=Output(paths.ONT_MONEY_FLOW, checks=[Check(E.primary_key("flow_id"), "pk")]),
    edges=Input(paths.NETWORK_EDGES),
    entities=Input(paths.ENTITIES),
    counterparties=Input(paths.COUNTERPARTIES),
)
def ontology_money_flow(
    edges: LightweightInput, entities: LightweightInput, counterparties: LightweightInput, out: LightweightOutput
) -> None:
    """Who paid whom over the monitoring window: the edges of the investigation network graph."""
    names = pl.concat(
        [
            entities.polars().select(pl.col("entity_id").alias("id"), pl.col("display_name").alias("name")),
            counterparties.polars().select(pl.col("counterparty_id").alias("id"), "name"),
        ]
    )
    df = (
        edges.polars()
        .group_by("source_id", "source_kind", "target_id", "target_kind")
        .agg(
            pl.col("txn_count").sum(),
            pl.col("amount").sum().round(2),
            pl.col("first_at").min(),
            pl.col("last_at").max(),
            pl.col("period").unique().sort().cast(pl.String).str.join(",").alias("periods"),
            pl.col("channels")
            .str.split(",")
            .list.explode(keep_nulls=False, empty_as_null=False)
            .unique()
            .sort()
            .str.join(",")
            .alias("channels"),
        )
        .join(names.rename({"id": "source_id", "name": "source_name"}), on="source_id", how="left")
        .join(names.rename({"id": "target_id", "name": "target_name"}), on="target_id", how="left")
        .with_columns(pl.concat_str(["source_id", "target_id"], separator=">").alias("flow_id"))
    )
    out.write_table(df.sort("flow_id"))


@transform.using(
    out=Output(paths.ONT_ALERT, checks=[Check(E.primary_key("alert_id"), "pk")]),
    alerts=Input(paths.ALERTS_SCORED),
    hits=Input(paths.RULE_HITS),
    entities=Input(paths.ENTITIES),
)
def ontology_alert(
    alerts: LightweightInput, hits: LightweightInput, entities: LightweightInput, out: LightweightOutput
) -> None:
    details = (
        hits.polars()
        .sort("rule_id")
        .group_by("entity_id", "period", maintain_order=True)
        .agg(
            pl.concat_str([pl.col("rule_id"), pl.lit(" "), pl.col("rule_name"), pl.lit(": "), pl.col("detail")])
            .str.join("\n")
            .alias("rule_details")
        )
    )
    ent = entities.polars().select("entity_id", pl.col("display_name").alias("entity_name"), "entity_type")
    generated = calendar.period_start_ts_expr(pl.col("period") + 1)
    df = (
        alerts.polars()
        .join(details, on=["entity_id", "period"], how="left")
        .join(ent, on="entity_id", how="left", suffix="_e")
        .with_columns(
            *_period_bounds(pl.col("period")),
            generated.alias("created_at"),
            pl.when(pl.col("status") == "CLOSED")
            .then(generated + pl.duration(days=12))
            .otherwise(None)
            .alias("closed_at"),
            pl.when(pl.col("status") == "CLOSED").then(pl.lit("legacy-migration")).otherwise(None).alias("closed_by"),
            pl.when(pl.col("status") == "NEW")
            .then(None)
            .when(pl.col("legacy_disposition") == "NONE")
            .then(pl.lit("NO_LEGACY_ALERT"))
            .otherwise(pl.col("legacy_disposition"))
            .alias("disposition"),
            pl.lit(None, pl.String).alias("assigned_to"),
            pl.lit(None, pl.String).alias("case_id"),
            pl.lit(None, pl.String).alias("disposition_note"),
            (pl.col("model_score").rank("ordinal", descending=True).over("period")).alias("queue_rank"),
        )
    )
    keep = [
        "alert_id",
        "entity_id",
        "entity_name",
        "entity_type",
        "period",
        "period_start",
        "period_end",
        "created_at",
        "status",
        "priority",
        "queue_rank",
        "model_score",
        "rules",
        "rule_names",
        "rule_details",
        "rule_count",
        "rule_score",
        "reasons",
        "trigger_txn_ids",
        "trigger_txn_count",
        "total_in",
        "total_out",
        "cash_near_ctr_count",
        "cash_near_ctr_total",
        "cash_out_of_area_count",
        "inbound_sources",
        "rapid_out_ratio",
        "high_risk_wire_in",
        "high_risk_wire_out",
        "foreign_return_amount",
        "shared_device_entities",
        "newest_account_days",
        "watchlist_payment_count",
        "disposition",
        "disposition_note",
        "closed_at",
        "closed_by",
        "assigned_to",
        "case_id",
    ]
    out.write_table(df.select(keep).sort("alert_id"))


@transform.using(
    out=Output(paths.ONT_WATCHLIST_ENTRY, checks=[Check(E.primary_key("uid"), "pk")]),
    watchlist=Input(paths.CLEAN_WATCHLIST),
)
def ontology_watchlist_entry(watchlist: LightweightInput, out: LightweightOutput) -> None:
    df = (
        watchlist.polars()
        .sort("uid", "listed_name")
        .group_by("uid", maintain_order=True)
        .agg(
            pl.col("entry_type").first(),
            pl.col("primary_name").first(),
            pl.col("listed_name")
            .filter(pl.col("listed_name") != pl.col("primary_name"))
            .unique()
            .sort()
            .str.join("; ")
            .alias("aliases"),
            pl.col("dob").first(),
            pl.col("nationality").first(),
            pl.col("program").first(),
            pl.col("listed_on").first(),
        )
    )
    out.write_table(df)


@transform.using(
    out=Output(paths.ONT_SCREENING_HIT, checks=[Check(E.primary_key("hit_id"), "pk")]),
    screening=Input(paths.SCREENING_HITS),
)
def ontology_screening_hit(screening: LightweightInput, out: LightweightOutput) -> None:
    df = screening.polars().with_columns(
        pl.when(pl.col("subject_kind") == "ENTITY").then(pl.col("subject_id")).alias("entity_id"),
        pl.when(pl.col("subject_kind") == "COUNTERPARTY").then(pl.col("subject_id")).alias("counterparty_id"),
        # rule-based auto-clearing (contradicting date of birth or country) is common practice when documented
        pl.when(pl.col("recommendation") == "LIKELY_FALSE_POSITIVE")
        .then(pl.lit("AUTO_CLEARED"))
        .otherwise(pl.lit("OPEN"))
        .alias("status"),
        pl.lit(None, pl.String).alias("resolved_by"),
        pl.lit(None, pl.Datetime).alias("resolved_at"),
        pl.lit(None, pl.String).alias("resolution_note"),
    )
    out.write_table(df.drop("subject_id"))


@transform.using(
    out=Output(paths.ONT_MATCH_CANDIDATE, checks=[Check(E.primary_key("candidate_id"), "pk")]),
    pairs=Input(paths.ER_PAIRS),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    model=Input(paths.ER_MODEL),
)
def ontology_match_candidate(
    pairs: LightweightInput, records: LightweightInput, model: LightweightInput, out: LightweightOutput
) -> None:
    """Record pairs where the model is unsure (or a steward has ruled), for human review.

    Each carries the per-comparison match weights, so the app can show why the model scored it so.
    """
    prior = (
        model.polars()
        .filter(pl.col("comparison") == "prior")
        .select("party_type", pl.col("match_weight").alias("weight_prior"))
    )
    names = records.polars().select("source_record_id", "display_name", "source_system")
    p = pairs.polars().filter(
        pl.col("match_probability").is_between(CANDIDATE_MIN_P, CANDIDATE_MAX_P, closed="left")
        | pl.col("steward_decision").is_not_null()
    )
    df = (
        p.join(prior, on="party_type", how="left")
        .join(
            names.rename({"source_record_id": "record_l", "display_name": "name_l"}).drop("source_system"),
            on="record_l",
            how="left",
        )
        .join(
            names.rename({"source_record_id": "record_r", "display_name": "name_r"}).drop("source_system"),
            on="record_r",
            how="left",
        )
        .with_columns(
            pl.concat_str([pl.lit("MC-"), pl.col("record_l"), pl.lit("-"), pl.col("record_r")]).alias("candidate_id"),
            pl.when(pl.col("same_entity"))
            .then(pl.lit("LINKED"))
            .otherwise(pl.lit("NOT_LINKED"))
            .alias("model_outcome"),
            pl.when(pl.col("steward_decision").is_not_null())
            .then(pl.lit("DECIDED"))
            .otherwise(pl.lit("PENDING"))
            .alias("status"),
            pl.col("steward_decision").alias("decision"),
            pl.when(pl.col("steward_decision").is_not_null())
            .then(pl.lit("legacy-mdm"))
            .otherwise(None)
            .alias("reviewed_by"),
            pl.lit(None, pl.Datetime).alias("reviewed_at"),
            pl.lit(None, pl.String).alias("review_note"),
        )
    )
    keep = [
        "candidate_id",
        "record_l",
        "record_r",
        "entity_l",
        "entity_r",
        "party_type",
        "system_l",
        "system_r",
        "name_l",
        "name_r",
        "match_probability",
        "match_weight",
        "weight_prior",
        *WEIGHT_COLUMNS,
        "model_outcome",
        "status",
        "decision",
        "reviewed_by",
        "reviewed_at",
        "review_note",
    ]
    out.write_table(df.select(keep).sort("candidate_id"))


def _historical_cases(
    dispositions: pl.DataFrame, clusters: pl.DataFrame, alerts: pl.DataFrame, entities: pl.DataFrame
) -> pl.DataFrame:
    sar = M.legacy_outcomes(dispositions, clusters).filter(pl.col("legacy_sar"))
    al = alerts.select("entity_id", "period", "alert_id", pl.col("total_in").alias("alert_total_in"))
    ent = entities.select("entity_id", pl.col("display_name").alias("entity_name"))
    detected = calendar.period_start_ts_expr(pl.col("period") + 1)
    return (
        sar.join(al, on=["entity_id", "period"], how="left")
        .join(ent, on="entity_id", how="left")
        .sort("period", "entity_id")
        .with_columns(
            pl.concat_str(
                [
                    pl.lit("CASE-L"),
                    pl.col("period").cast(pl.String),
                    pl.lit("-"),
                    pl.col("entity_id").str.replace("ENT-", ""),
                ]
            ).alias("case_id"),
            pl.format(
                "{}: {}",
                pl.col("entity_name"),
                pl.col("scenario_family").fill_null("unspecified").str.replace_all("_", " "),
            ).alias("title"),
            pl.lit("SAR_FILED").alias("status"),
            pl.lit("MEDIUM").alias("priority"),
            pl.col("scenario_family").fill_null("unspecified").alias("typology"),
            detected.alias("detected_at"),
            (detected + pl.duration(days=2)).alias("opened_at"),
            pl.lit("legacy-migration").alias("opened_by"),
            pl.lit(None, pl.String).alias("assignee"),
            pl.col("alert_id").alias("alert_ids"),
            pl.col("alert_id").is_not_null().cast(pl.Int64).alias("alert_count"),
            pl.col("alert_total_in").alias("suspicious_amount"),
            calendar.period_start_ts_expr(pl.col("period")).alias("activity_start"),
            (calendar.period_start_ts_expr(pl.col("period") + 1) - pl.duration(seconds=1)).alias("activity_end"),
            (detected + pl.duration(days=SAR_FILING_DAYS)).dt.date().alias("sar_due_date"),
            pl.lit(None, pl.String).alias("sar_narrative"),
            pl.lit(None, pl.String).alias("sar_citations"),
            pl.lit(None, pl.String).alias("sar_draft_source"),
            pl.lit(None, pl.String).alias("sar_drafted_by"),
            pl.lit("legacy-migration").alias("sar_submitted_by"),
            (detected + pl.duration(days=21)).alias("sar_submitted_at"),
            pl.lit("legacy-migration").alias("sar_approved_by"),
            (detected + pl.duration(days=24)).alias("sar_filed_at"),
            pl.format("BSA-2026-{}", (pl.int_range(pl.len()) + 41_000).cast(pl.String)).alias("sar_reference"),
            (detected + pl.duration(days=24)).alias("closed_at"),
            pl.lit("SAR filed in the legacy case system; narrative not migrated").alias("close_reason"),
            pl.lit(None, pl.String).alias("review_comments"),
            pl.lit("LEGACY_MIGRATION").alias("origin"),
        )
    )


CASE_COLUMNS = [
    "case_id",
    "entity_id",
    "entity_name",
    "title",
    "status",
    "priority",
    "typology",
    "detected_at",
    "opened_at",
    "opened_by",
    "assignee",
    "alert_ids",
    "alert_count",
    "suspicious_amount",
    "activity_start",
    "activity_end",
    "sar_due_date",
    "sar_narrative",
    "sar_citations",
    "sar_draft_source",
    "sar_drafted_by",
    "sar_submitted_by",
    "sar_submitted_at",
    "sar_approved_by",
    "sar_filed_at",
    "sar_reference",
    "closed_at",
    "close_reason",
    "review_comments",
    "origin",
]


@transform.using(
    out=Output(paths.ONT_CASE, checks=[Check(E.primary_key("case_id"), "pk")]),
    evidence_out=Output(paths.ONT_EVIDENCE, checks=[Check(E.primary_key("evidence_id"), "pk")]),
    dispositions=Input(paths.RAW_LEGACY_DISPOSITIONS),
    clusters=Input(paths.ER_CLUSTERS),
    alerts=Input(paths.ALERTS_SCORED),
    entities=Input(paths.ENTITIES),
)
def ontology_case(
    dispositions: LightweightInput,
    clusters: LightweightInput,
    alerts: LightweightInput,
    entities: LightweightInput,
    out: LightweightOutput,
    evidence_out: LightweightOutput,
) -> None:
    """Investigation cases migrated from the legacy case system (SARs already filed). New cases are
    created in the app by the escalateAlert action and live only as ontology edits."""
    cases = _historical_cases(dispositions.polars(), clusters.polars(), alerts.polars(), entities.polars())
    out.write_table(cases.select(CASE_COLUMNS))
    # Every migrated case gets one evidence item: the alert from the current rules for that period, or,
    # where the current rules raised none (the legacy system filed on activity they do not cover),
    # a record of the legacy filing itself.
    has_alert = pl.col("alert_ids").is_not_null()
    typology = pl.col("typology").str.replace_all("_", " ")
    ev = cases.select(
        pl.concat_str([pl.col("case_id"), pl.lit("-E1")]).alias("evidence_id"),
        "case_id",
        pl.lit(1).alias("seq"),
        pl.when(has_alert).then(pl.lit("ALERT")).otherwise(pl.lit("LEGACY_RECORD")).alias("kind"),
        pl.when(has_alert).then(pl.lit("Alert")).otherwise(None).alias("ref_object_type"),
        pl.col("alert_ids").alias("ref_primary_key"),
        pl.when(has_alert)
        .then(pl.format("Alert {}", pl.col("alert_ids")))
        .otherwise(pl.format("Legacy case record {}", pl.col("sar_reference")))
        .alias("title"),
        pl.when(has_alert)
        .then(pl.format("Monitoring alert that led to the legacy investigation ({})", typology))
        .otherwise(
            pl.format(
                "SAR {} filed by the legacy case system ({}); the current rules raised no alert for this period",
                pl.col("sar_reference"),
                typology,
            )
        )
        .alias("summary"),
        pl.col("suspicious_amount").alias("amount"),
        pl.col("activity_end").alias("occurred_at"),
        pl.lit("legacy-migration").alias("added_by"),
        pl.col("opened_at").alias("added_at"),
    )
    evidence_out.write_table(ev.sort("evidence_id"))
