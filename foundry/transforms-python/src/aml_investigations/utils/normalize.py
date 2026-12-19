"""Standardization shared by the cleaning transforms (Polars expressions and small helpers)."""

from __future__ import annotations

import polars as pl

STREET_TYPES = {
    "STREET": "ST",
    "ST": "ST",
    "AVENUE": "AVE",
    "AVE": "AVE",
    "AV": "AVE",
    "ROAD": "RD",
    "RD": "RD",
    "DRIVE": "DR",
    "DR": "DR",
    "LANE": "LN",
    "LN": "LN",
    "BOULEVARD": "BLVD",
    "BLVD": "BLVD",
    "COURT": "CT",
    "CT": "CT",
    "PLACE": "PL",
    "PL": "PL",
}
SUFFIX_TOKENS = ["JR", "SR", "II", "III", "IV"]
LEGAL_SUFFIXES = r"\b(LLC|L L C|INC|INCORPORATED|CORP|CORPORATION|CO|LTD|LIMITED|SA|S A|FZE|GROUP)\b"
UNIT_PATTERN = r"(?i)\b(?:APT|UNIT|STE|SUITE)\.?\s*#?\s*([0-9A-Z-]+)|#\s*([0-9A-Z-]+)"
TIMESTAMP_FORMATS = ["%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"]


def blank_to_null(expr: pl.Expr) -> pl.Expr:
    s = expr.cast(pl.String).str.strip_chars()
    return pl.when(s == "").then(None).otherwise(s)


def upper_clean(expr: pl.Expr) -> pl.Expr:
    """Uppercase, strip punctuation (except hyphens inside words) and collapse whitespace."""
    return blank_to_null(
        expr.cast(pl.String)
        .str.to_uppercase()
        .str.replace_all(r"[.,'\"]", "")
        .str.replace_all(r"\s+", " ")
        .str.strip_chars()
    )


def digits(expr: pl.Expr) -> pl.Expr:
    return blank_to_null(expr.cast(pl.String).str.replace_all(r"[^0-9]", ""))


def phone10(expr: pl.Expr) -> pl.Expr:
    """North American numbers to 10 digits (drops a leading country code 1)."""
    d = digits(expr)
    return pl.when(d.str.len_chars() == 11).then(d.str.slice(1)).when(d.str.len_chars() == 10).then(d).otherwise(None)


def email(expr: pl.Expr) -> pl.Expr:
    return blank_to_null(expr.cast(pl.String).str.to_lowercase())


def parse_date(expr: pl.Expr, fmt: str) -> pl.Expr:
    return blank_to_null(expr).str.strptime(pl.Date, fmt, strict=False)


def parse_timestamp(expr: pl.Expr) -> pl.Expr:
    s = blank_to_null(expr)
    return pl.coalesce([s.str.strptime(pl.Datetime("us"), f, strict=False) for f in TIMESTAMP_FORMATS])


def unit(expr: pl.Expr) -> pl.Expr:
    """Apartment/suite designator from free text ("Apt 4B", "#4B", "Unit 4B", "Suite 12") -> "4B"."""
    s = expr.cast(pl.String).str.to_uppercase()
    return blank_to_null(pl.coalesce([s.str.extract(UNIT_PATTERN, 1), s.str.extract(UNIT_PATTERN, 2)]))


def address_line(expr: pl.Expr) -> pl.Expr:
    """'6001 Alder Avenue' / '6001 ALDER AV.' -> '6001 ALDER AVE' (unit designators removed)."""
    s = upper_clean(expr.cast(pl.String).str.replace_all(UNIT_PATTERN, ""))
    tokens = s.str.split(" ")
    last = tokens.list.last()
    std = last.replace_strict(STREET_TYPES, default=last)
    return blank_to_null(
        pl.when(tokens.list.len() > 1)
        .then(pl.concat_str([tokens.list.slice(0, tokens.list.len() - 1).list.join(" "), std], separator=" "))
        .otherwise(s)
    )


def zip5(expr: pl.Expr) -> pl.Expr:
    return digits(expr).str.slice(0, 5)


def business_name(expr: pl.Expr) -> pl.Expr:
    """Legal or trading name without legal-form suffixes: 'Harbor Grill, L.L.C.' -> 'HARBOR GRILL'."""
    s = upper_clean(expr.cast(pl.String).str.replace_all(r"[.,]", ""))
    return blank_to_null(s.str.replace_all(LEGAL_SUFFIXES, "").str.replace_all(r"\s+", " ").str.strip_chars())


def canonical_first_name(first: pl.Expr, nicknames: pl.DataFrame) -> pl.Expr:
    """Map nicknames to a formal name using the reference table (BILL -> WILLIAM). Ambiguous nicknames
    (ALEX -> ALEXANDER / ALEJANDRA) keep the nickname so neither formal name is preferred."""
    mapping = (
        nicknames.select(pl.col("nickname").str.to_uppercase(), pl.col("name").str.to_uppercase())
        .group_by("nickname")
        .agg(pl.col("name").unique().sort())
        .filter(pl.col("name").list.len() == 1)
        .select("nickname", pl.col("name").list.first())
    )
    lookup = dict(zip(mapping["nickname"].to_list(), mapping["name"].to_list(), strict=True))
    return first.replace(lookup)
