"""Probabilistic record linkage with Splink (Fellegi-Sunter), plus clustering with steward overrides.

Locally Splink runs on DuckDB. In Foundry the same settings run on Spark (``SparkAPI``) inside a
Spark transform when record volumes need it; the comparisons and training steps are unchanged.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

import duckdb
import polars as pl
import splink.comparison_level_library as cll
import splink.comparison_library as cl
from splink import DuckDBAPI, Linker, SettingsCreator, block_on

# Match probability at or above which two records are treated as the same customer.
CLUSTER_THRESHOLD = 0.95  # a false merge (two people's activity combined) costs more than a missed link
# Pairs kept for review and evaluation (well below the clustering threshold).
PREDICT_MIN_WEIGHT = -8.0
SEED = 7

COMPARISON_COLUMNS = [
    "first_name_canonical",
    "last_name",
    "dob",
    "zip5",
    "address_line",
    "phone",
    "email",
    "tax_id",
    "business_name",
]


def _location() -> cl.CustomComparison:
    """Address and zip as one comparison: they are strongly correlated, and Fellegi-Sunter assumes
    independent evidence, so scoring them separately would count a shared address twice."""
    return cl.CustomComparison(
        output_column_name="location",
        comparison_description="Street address and zip code",
        comparison_levels=[
            cll.NullLevel("zip5"),
            cll.And(cll.ExactMatchLevel("address_line"), cll.ExactMatchLevel("zip5")).configure(
                label_for_charts="Same address and zip"
            ),
            cll.ExactMatchLevel("zip5").configure(label_for_charts="Same zip"),
            cll.ElseLevel(),
        ],
    )


@dataclass(frozen=True)
class LinkageResult:
    pairs: pl.DataFrame
    parameters: pl.DataFrame


def _settings(party_type: str) -> SettingsCreator:
    common: dict[str, Any] = {
        "link_type": "dedupe_only",
        "unique_id_column_name": "source_record_id",
        "retain_intermediate_calculation_columns": True,
        "retain_matching_columns": True,
        "additional_columns_to_retain": ["source_system"],
    }
    if party_type == "PERSON":
        return SettingsCreator(
            comparisons=[
                cl.NameComparison("first_name_canonical", jaro_winkler_thresholds=[0.92, 0.8]),
                cl.NameComparison("last_name", jaro_winkler_thresholds=[0.92, 0.8]).configure(
                    term_frequency_adjustments=True
                ),
                # Starting m-probabilities: levels that the training pairs never exhibit (true matches with
                # completely different birth dates) keep these domain-based values instead of a default.
                cl.DateOfBirthComparison("dob", input_is_string=False).configure(
                    m_probabilities=[0.8, 0.05, 0.02, 0.08, 0.04, 0.01]
                ),
                _location(),
                cl.ExactMatch("phone"),
                cl.ExactMatch("email"),
            ],
            blocking_rules_to_generate_predictions=[
                block_on("dob"),
                block_on("phone"),
                block_on("email"),
                block_on("last_name", "zip5"),
                block_on("first_name_canonical", "last_name"),
                block_on("first_name_canonical", "zip5"),
                block_on("address_line", "zip5"),
            ],
            **common,
        )
    return SettingsCreator(
        comparisons=[
            cl.JaroWinklerAtThresholds("business_name", [0.95, 0.88, 0.75]).configure(
                term_frequency_adjustments=True, m_probabilities=[0.85, 0.08, 0.04, 0.02, 0.01]
            ),
            cl.ExactMatch("tax_id"),
            _location(),
            cl.ExactMatch("phone"),
        ],
        blocking_rules_to_generate_predictions=[
            block_on("tax_id"),
            block_on("phone"),
            block_on("zip5"),
            block_on("substr(business_name, 1, 4)"),
        ],
        **common,
    )


def _train(linker: Linker, party_type: str) -> None:
    if party_type == "PERSON":
        linker.training.estimate_probability_two_random_records_match(
            [block_on("first_name_canonical", "last_name", "dob"), block_on("email")], recall=0.7
        )
        linker.training.estimate_u_using_random_sampling(max_pairs=2e6, seed=SEED)
        # EM learns m-probabilities from the pairs a blocking rule admits. Rules that admit people who
        # merely live together (same surname and address) or namesakes (same full name) teach the model
        # that those are matches, so train only on rules they rarely pass: same date of birth, same e-mail.
        for rule in (block_on("dob"), block_on("email")):
            linker.training.estimate_parameters_using_expectation_maximisation(rule, record_sample_proportion=1.0)
    else:
        linker.training.estimate_probability_two_random_records_match(
            [block_on("tax_id"), block_on("business_name", "zip5")], recall=0.8
        )
        linker.training.estimate_u_using_random_sampling(max_pairs=1e6, seed=SEED)
        for rule in (block_on("tax_id"), block_on("zip5")):
            linker.training.estimate_parameters_using_expectation_maximisation(rule, record_sample_proportion=1.0)


def _parameters(model: dict[str, Any], party_type: str) -> pl.DataFrame:
    rows = []
    for comparison in model["comparisons"]:
        for level in comparison["comparison_levels"]:
            if level.get("is_null_level"):
                continue
            m, u = level.get("m_probability"), level.get("u_probability")
            bf = (m / u) if m and u else None
            rows.append(
                {
                    "party_type": party_type,
                    "comparison": comparison["output_column_name"],
                    "level": level.get("label_for_charts") or level.get("sql_condition", ""),
                    "m_probability": m,
                    "u_probability": u,
                    "bayes_factor": bf,
                    "match_weight": math.log2(bf) if bf else None,
                }
            )
    prior = model["probability_two_random_records_match"]
    rows.append(
        {
            "party_type": party_type,
            "comparison": "prior",
            "level": "two random records match",
            "m_probability": prior,
            "u_probability": None,
            "bayes_factor": prior / (1 - prior),
            "match_weight": math.log2(prior / (1 - prior)),
        }
    )
    return pl.DataFrame(
        rows,
        schema_overrides={
            "m_probability": pl.Float64,
            "u_probability": pl.Float64,
            "bayes_factor": pl.Float64,
            "match_weight": pl.Float64,
        },
    )


def score_pairs(records: pl.DataFrame, party_type: str) -> LinkageResult:
    """Train a Splink model on one party type and score every blocked pair above PREDICT_MIN_WEIGHT."""
    logging.getLogger("splink").setLevel(logging.ERROR)
    con = duckdb.connect()
    con.execute("SET threads = 1")  # single-threaded aggregation keeps EM estimates bit-for-bit reproducible
    db = DuckDBAPI(connection=con)
    columns = ["source_record_id", "source_system", *[c for c in COMPARISON_COLUMNS if c in records.columns]]
    subset = records.filter(pl.col("party_type") == party_type).select(columns).sort("source_record_id")
    sdf = db.register(subset.to_arrow(), dataset_display_name=f"records_{party_type.lower()}")
    linker = Linker(sdf, _settings(party_type), log_level=logging.ERROR)
    _train(linker, party_type)
    predictions = linker.inference.predict(threshold_match_weight=PREDICT_MIN_WEIGHT)
    raw = pl.from_arrow(predictions.as_pyarrow_table())  # type: ignore[no-untyped-call]
    assert isinstance(raw, pl.DataFrame)
    weight_cols = [c for c in raw.columns if c.startswith("mw_") and not c.startswith("mw_tf_")]
    pairs = raw.select(
        pl.col("source_record_id_l").alias("record_l"),
        pl.col("source_record_id_r").alias("record_r"),
        pl.col("source_system_l").alias("system_l"),
        pl.col("source_system_r").alias("system_r"),
        pl.lit(party_type).alias("party_type"),
        pl.col("match_weight").round(6),
        pl.col("match_probability").round(6),
        *[pl.col(c).round(4).alias(f"weight_{c[3:]}") for c in weight_cols],
    ).sort("record_l", "record_r")
    return LinkageResult(pairs, _parameters(linker.misc.save_model_to_json(), party_type))


class _UnionFind:
    """Union-find with cannot-link constraints: a merge that would join two records a steward
    marked NO_MATCH is refused, so the decision holds even through chains of other links."""

    def __init__(self, items: list[str]) -> None:
        self.parent = {i: i for i in items}
        self.members: dict[str, set[str]] = {i: {i} for i in items}
        self.forbidden: dict[str, set[str]] = {i: set() for i in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def forbid(self, a: str, b: str) -> None:
        self.forbidden[self.find(a)].add(b)
        self.forbidden[self.find(b)].add(a)

    def union(self, a: str, b: str) -> bool:
        """Merge the clusters of a and b; False if they are already one or a NO_MATCH forbids it."""
        ra, rb = self.find(a), self.find(b)
        if ra == rb or self.forbidden[ra] & self.members[rb]:
            return False
        # keep the smallest id as root so entity ids are stable
        lo, hi = sorted((ra, rb))
        self.parent[hi] = lo
        self.members[lo] |= self.members.pop(hi)
        self.forbidden[lo] |= self.forbidden.pop(hi)
        return True


def combine_decisions(steward: pl.DataFrame, writeback: pl.DataFrame) -> pl.DataFrame:
    """One decision per record pair: app review decisions (newest first) override legacy steward ones."""
    base = steward.select("record_a", "record_b", "decision").with_columns(
        pl.lit(0).alias("rank"), pl.lit(None, pl.String).alias("at")
    )
    frames = [base]
    if writeback.height:
        frames.append(
            writeback.select(
                "record_a",
                "record_b",
                "decision",
                pl.lit(1).alias("rank"),
                pl.col("decided_at").cast(pl.String).alias("at"),
            )
        )
    return (
        pl.concat(frames)
        .with_columns(
            pl.min_horizontal("record_a", "record_b").alias("a"), pl.max_horizontal("record_a", "record_b").alias("b")
        )
        .sort(["a", "b", "rank", "at"], descending=[False, False, True, True], nulls_last=True)
        .unique(subset=["a", "b"], keep="first", maintain_order=True)
        .select(pl.col("a").alias("record_a"), pl.col("b").alias("record_b"), "decision")
    )


def cluster(
    records: pl.DataFrame, pairs: pl.DataFrame, decisions: pl.DataFrame, threshold: float = CLUSTER_THRESHOLD
) -> pl.DataFrame:
    """Clusters records into customers from confident links, under data-steward decisions.

    MATCH decisions are applied first, then model links from the most to the least likely. A NO_MATCH
    decision is a cannot-link constraint: any merge that would put the pair in one customer is skipped,
    including merges through chains of other records. ``conflicting_decision`` marks records whose
    MATCH and NO_MATCH decisions contradict each other, which only a person can settle.
    """
    ids = records["source_record_id"].to_list()

    def key(a: str, b: str) -> tuple[str, str]:
        return (a, b) if a < b else (b, a)

    no_match = {
        key(a, b)
        for a, b in decisions.filter(pl.col("decision") == "NO_MATCH").select("record_a", "record_b").iter_rows()
    }
    must = sorted(
        key(a, b) for a, b in decisions.filter(pl.col("decision") == "MATCH").select("record_a", "record_b").iter_rows()
    )
    uf = _UnionFind(ids)
    for a, b in no_match:
        if a in uf.parent and b in uf.parent:
            uf.forbid(a, b)
    conflicts: set[str] = set()
    for a, b in must:
        if a in uf.parent and b in uf.parent and uf.find(a) != uf.find(b) and not uf.union(a, b):
            conflicts |= {a, b}
    links = (
        pairs.filter(pl.col("match_probability") >= threshold)
        .with_columns(
            pl.min_horizontal("record_l", "record_r").alias("a"), pl.max_horizontal("record_l", "record_r").alias("b")
        )
        .sort(["match_probability", "a", "b"], descending=[True, False, False])
    )
    for a, b in links.select("a", "b").iter_rows():
        if a in uf.parent and b in uf.parent:
            uf.union(a, b)
    df = pl.DataFrame({"source_record_id": ids, "root": [uf.find(i) for i in ids]})
    df = df.with_columns(
        ("ENT-" + pl.col("root")).alias("entity_id"),
        pl.len().over("root").alias("cluster_size"),
        pl.col("source_record_id").is_in(sorted(conflicts)).alias("conflicting_decision"),
    ).drop("root")
    return df.sort("source_record_id")
