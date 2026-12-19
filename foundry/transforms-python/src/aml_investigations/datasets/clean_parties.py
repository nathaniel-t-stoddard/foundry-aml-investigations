"""Customer records from four systems, standardized into one schema, plus the watchlist."""

from __future__ import annotations

import polars as pl

from aml_investigations import paths
from aml_investigations.utils import normalize as n
from transforms import expectations as E
from transforms.api import Check, Input, LightweightInput, LightweightOutput, Output, transform

SOURCE_RECORD_COLUMNS = [
    "source_record_id",
    "source_system",
    "party_type",
    "name_raw",
    "first_name",
    "middle_name",
    "last_name",
    "suffix",
    "business_name",
    "dba_name",
    "dob",
    "tax_id",
    "address_line",
    "unit",
    "city",
    "state",
    "zip5",
    "phone",
    "email",
    "device_id",
    "record_created",
    "kyc_risk",
    "naics",
    "beneficial_owners",
]


def _person_name_parts(given: pl.Expr) -> list[pl.Expr]:
    """Split 'FIRST [MIDDLE...] [SUFFIX]' into first, middle and suffix."""
    tokens = n.upper_clean(given).str.split(" ")
    has_suffix = tokens.list.last().is_in(n.SUFFIX_TOKENS)
    core = pl.when(has_suffix).then(tokens.list.slice(0, tokens.list.len() - 1)).otherwise(tokens)
    return [
        core.list.first().alias("first_name"),
        n.blank_to_null(core.list.slice(1).list.join(" ")).alias("middle_name"),
        pl.when(has_suffix).then(tokens.list.last()).otherwise(None).alias("suffix"),
    ]


def _core(raw: pl.LazyFrame) -> pl.LazyFrame:
    person = pl.col("party_type") == "P"
    name = pl.col("full_name").str.to_uppercase()
    business_part = name.str.split(" DBA ")
    given = name.str.split(", ").list.get(1, null_on_oob=True)
    parts = _person_name_parts(given)
    return raw.select(
        pl.col("cif_no").alias("source_record_id"),
        pl.lit("CORE").alias("source_system"),
        pl.when(person).then(pl.lit("PERSON")).otherwise(pl.lit("BUSINESS")).alias("party_type"),
        pl.col("full_name").alias("name_raw"),
        *[pl.when(person).then(p).otherwise(None).alias(str(p.meta.output_name())) for p in parts],
        pl.when(person).then(n.upper_clean(name.str.split(", ").list.first())).otherwise(None).alias("last_name"),
        pl.when(~person).then(n.business_name(business_part.list.first())).otherwise(None).alias("business_name"),
        pl.when(~person)
        .then(n.business_name(business_part.list.get(1, null_on_oob=True)))
        .otherwise(None)
        .alias("dba_name"),
        n.parse_date(pl.col("date_of_birth"), "%Y-%m-%d").alias("dob"),
        n.digits(pl.col("tax_id")).alias("tax_id"),
        n.address_line(pl.col("addr_line1")).alias("address_line"),
        n.unit(pl.col("addr_line2")).alias("unit"),
        n.upper_clean(pl.col("city")).alias("city"),
        n.upper_clean(pl.col("state")).alias("state"),
        n.zip5(pl.col("zip")).alias("zip5"),
        n.phone10(pl.col("phone")).alias("phone"),
        n.email(pl.col("email")).alias("email"),
        pl.lit(None, pl.String).alias("device_id"),
        n.parse_date(pl.col("customer_since"), "%Y-%m-%d").alias("record_created"),
        n.upper_clean(pl.col("kyc_risk")).alias("kyc_risk"),
        n.blank_to_null(pl.col("naics")).alias("naics"),
        pl.lit(None, pl.String).alias("beneficial_owners"),
    )


def _digital(raw: pl.LazyFrame) -> pl.LazyFrame:
    return raw.select(
        pl.col("application_id").alias("source_record_id"),
        pl.lit("DIGITAL").alias("source_system"),
        pl.lit("PERSON").alias("party_type"),
        pl.concat_str(["first_name", "last_name"], separator=" ").alias("name_raw"),
        n.upper_clean(pl.col("first_name")).alias("first_name"),
        n.upper_clean(pl.col("middle_name")).alias("middle_name"),
        n.upper_clean(pl.col("suffix")).alias("suffix"),
        n.upper_clean(pl.col("last_name")).alias("last_name"),
        pl.lit(None, pl.String).alias("business_name"),
        pl.lit(None, pl.String).alias("dba_name"),
        n.parse_date(pl.col("birth_date"), "%m/%d/%Y").alias("dob"),
        pl.lit(None, pl.String).alias("tax_id"),
        n.address_line(pl.col("street")).alias("address_line"),
        n.blank_to_null(pl.col("unit").str.to_uppercase()).alias("unit"),
        n.upper_clean(pl.col("city")).alias("city"),
        n.upper_clean(pl.col("state")).alias("state"),
        n.zip5(pl.col("postal_code")).alias("zip5"),
        n.phone10(pl.col("mobile")).alias("phone"),
        n.email(pl.col("email")).alias("email"),
        n.blank_to_null(pl.col("device_id")).alias("device_id"),
        n.parse_timestamp(pl.col("submitted_at")).dt.date().alias("record_created"),
        pl.lit(None, pl.String).alias("kyc_risk"),
        pl.lit(None, pl.String).alias("naics"),
        pl.lit(None, pl.String).alias("beneficial_owners"),
    )


def _card(raw: pl.LazyFrame) -> pl.LazyFrame:
    tokens = n.upper_clean(pl.col("name_on_card")).str.split(" ")
    has_suffix = tokens.list.last().is_in(n.SUFFIX_TOKENS)
    core = pl.when(has_suffix).then(tokens.list.slice(0, tokens.list.len() - 1)).otherwise(tokens)
    return raw.select(
        pl.col("holder_id").alias("source_record_id"),
        pl.lit("CARD").alias("source_system"),
        pl.lit("PERSON").alias("party_type"),
        pl.col("name_on_card").alias("name_raw"),
        core.list.first().alias("first_name"),
        n.blank_to_null(core.list.slice(1, core.list.len() - 2).list.join(" ")).alias("middle_name"),
        pl.when(has_suffix).then(tokens.list.last()).otherwise(None).alias("suffix"),
        core.list.last().alias("last_name"),
        pl.lit(None, pl.String).alias("business_name"),
        pl.lit(None, pl.String).alias("dba_name"),
        n.parse_date(pl.col("dob"), "%Y%m%d").alias("dob"),
        pl.lit(None, pl.String).alias("tax_id"),
        pl.lit(None, pl.String).alias("address_line"),
        pl.lit(None, pl.String).alias("unit"),
        pl.lit(None, pl.String).alias("city"),
        pl.lit(None, pl.String).alias("state"),
        n.zip5(pl.col("billing_zip")).alias("zip5"),
        n.phone10(pl.col("phone")).alias("phone"),
        pl.lit(None, pl.String).alias("email"),
        pl.lit(None, pl.String).alias("device_id"),
        n.parse_date(pl.col("opened"), "%Y-%m-%d").alias("record_created"),
        pl.lit(None, pl.String).alias("kyc_risk"),
        pl.lit(None, pl.String).alias("naics"),
        pl.lit(None, pl.String).alias("beneficial_owners"),
    )


def _treasury(raw: pl.LazyFrame) -> pl.LazyFrame:
    pattern = r"^(.*?),\s*([^,]+),\s*([A-Za-z]{2})\s+(\d{5})"
    addr = pl.col("registered_address")
    return raw.select(
        pl.col("client_ref").alias("source_record_id"),
        pl.lit("TREASURY").alias("source_system"),
        pl.lit("BUSINESS").alias("party_type"),
        pl.col("legal_name").alias("name_raw"),
        pl.lit(None, pl.String).alias("first_name"),
        pl.lit(None, pl.String).alias("middle_name"),
        pl.lit(None, pl.String).alias("suffix"),
        pl.lit(None, pl.String).alias("last_name"),
        n.business_name(pl.col("legal_name")).alias("business_name"),
        n.business_name(pl.col("dba_name")).alias("dba_name"),
        pl.lit(None, pl.Date).alias("dob"),
        n.digits(pl.col("ein")).alias("tax_id"),
        n.address_line(addr.str.extract(pattern, 1)).alias("address_line"),
        n.unit(addr.str.extract(pattern, 1)).alias("unit"),
        n.upper_clean(addr.str.extract(pattern, 2)).alias("city"),
        n.upper_clean(addr.str.extract(pattern, 3)).alias("state"),
        addr.str.extract(pattern, 4).alias("zip5"),
        n.phone10(pl.col("contact_phone")).alias("phone"),
        pl.lit(None, pl.String).alias("email"),
        pl.lit(None, pl.String).alias("device_id"),
        n.parse_date(pl.col("onboarded"), "%Y-%m-%d").alias("record_created"),
        pl.lit(None, pl.String).alias("kyc_risk"),
        n.blank_to_null(pl.col("naics")).alias("naics"),
        n.blank_to_null(pl.col("beneficial_owners")).alias("beneficial_owners"),
    )


@transform.using(
    out=Output(
        paths.CLEAN_SOURCE_RECORDS,
        checks=[
            Check(E.primary_key("source_record_id"), "record pk"),
            Check(E.col("party_type").is_in("PERSON", "BUSINESS"), "party type conformed"),
            Check(E.col("source_system").is_in("CORE", "DIGITAL", "CARD", "TREASURY"), "known system"),
            Check(E.col("name_key").non_null(), "every record has a usable name"),
            Check(E.col("phone").matches(r"^\d{10}$"), "phones are 10 digits", on_error="WARN"),
        ],
    ),
    core=Input(paths.RAW_CORE_CIF, checks=[Check(E.count().gt(0), "core extract not empty")]),
    digital=Input(paths.RAW_DIGITAL_ONBOARDING),
    card=Input(paths.RAW_CARD_HOLDERS),
    treasury=Input(paths.RAW_TREASURY_CLIENTS),
    nicknames=Input(paths.REF_NICKNAMES),
)
def clean_source_records(
    core: LightweightInput,
    digital: LightweightInput,
    card: LightweightInput,
    treasury: LightweightInput,
    nicknames: LightweightInput,
    out: LightweightOutput,
) -> None:
    """One standardized row per customer record, whichever system it came from.

    Names are split into parts and nicknames mapped to formal names; addresses, phones, e-mails,
    dates and tax ids are normalized so the matching step compares like with like.
    """
    frames = [
        _core(core.polars(lazy=True)),
        _digital(digital.polars(lazy=True)),
        _card(card.polars(lazy=True)),
        _treasury(treasury.polars(lazy=True)),
    ]
    df = pl.concat([f.select(SOURCE_RECORD_COLUMNS) for f in frames], how="vertical_relaxed")
    df = df.with_columns(
        n.canonical_first_name(pl.col("first_name"), nicknames.polars()).alias("first_name_canonical"),
    ).with_columns(
        pl.when(pl.col("party_type") == "PERSON")
        .then(pl.concat_str(["first_name_canonical", "last_name"], separator=" "))
        .otherwise(pl.col("business_name"))
        .alias("name_key"),
        pl.when(pl.col("party_type") == "PERSON")
        .then(
            pl.concat_str(
                [pl.col("first_name"), pl.col("middle_name"), pl.col("last_name"), pl.col("suffix")],
                separator=" ",
                ignore_nulls=True,
            ).str.to_titlecase()
        )
        .otherwise(pl.coalesce("dba_name", "business_name").str.to_titlecase())
        .alias("display_name"),
    )
    out.write_table(df.sort("source_record_id"))


@transform.using(
    out=Output(paths.CLEAN_WATCHLIST, checks=[Check(E.col("name_norm").non_null(), "screenable name")]),
    raw=Input(paths.RAW_WATCHLIST, checks=[Check(E.primary_key("uid"), "watchlist uid unique")]),
)
def clean_watchlist(raw: LightweightInput, out: LightweightOutput) -> None:
    """One row per screenable name (primary name and each alias), normalized for fuzzy matching.

    'WALKER, Guadalupe' is reordered to 'GUADALUPE WALKER' so it compares with customer names.
    """
    df = raw.polars(lazy=True).with_columns(
        pl.concat_list(
            pl.col("primary_name"),
            pl.when(pl.col("aliases").str.strip_chars() != "")
            .then(pl.col("aliases").str.split("; "))
            .otherwise(pl.lit([], pl.List(pl.String))),
        ).alias("names")
    )
    names = (
        df.explode("names")
        .with_columns(
            (pl.col("names") == pl.col("primary_name")).alias("is_primary"),
            pl.when(pl.col("names").str.contains(", "))
            .then(
                pl.concat_str(
                    [pl.col("names").str.split(", ").list.get(1), pl.col("names").str.split(", ").list.first()],
                    separator=" ",
                )
            )
            .otherwise(pl.col("names"))
            .alias("reordered"),
        )
        .select(
            "uid",
            pl.col("entry_type"),
            pl.col("primary_name"),
            pl.col("names").alias("listed_name"),
            "is_primary",
            pl.when(pl.col("entry_type") == "ENTITY")
            .then(n.business_name(pl.col("reordered")))
            .otherwise(n.upper_clean(pl.col("reordered")))
            .alias("name_norm"),
            n.parse_date(pl.col("date_of_birth"), "%Y-%m-%d").alias("dob"),
            pl.col("nationality"),
            pl.col("program"),
            n.parse_date(pl.col("listed_on"), "%Y-%m-%d").alias("listed_on"),
        )
        .sort("uid", "listed_name")
    )
    out.write_table(names)
