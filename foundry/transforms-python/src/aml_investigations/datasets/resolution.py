"""Entity resolution: which customer records across the four systems are the same person or business."""

from __future__ import annotations

import polars as pl

from aml_investigations import paths
from aml_investigations.utils import matching
from transforms import expectations as E
from transforms.api import Check, Input, LightweightInput, LightweightOutput, Output, transform


@transform.using(
    pairs_out=Output(
        paths.ER_PAIRS,
        checks=[
            Check(E.primary_key("record_l", "record_r"), "one score per pair"),
            Check(E.col("match_probability").gte(0), "probabilities in range"),
            Check(E.col("match_probability").lte(1), "probabilities in range (upper)"),
        ],
    ),
    clusters_out=Output(
        paths.ER_CLUSTERS,
        checks=[
            Check(E.primary_key("source_record_id"), "every record in exactly one cluster"),
            Check(E.col("conflicting_decision").equals(False), "steward NO_MATCH decisions respected", on_error="WARN"),
        ],
    ),
    model_out=Output(paths.ER_MODEL),
    records=Input(paths.CLEAN_SOURCE_RECORDS),
    decisions=Input(paths.RAW_STEWARD_DECISIONS),
    writeback=Input(paths.WRITEBACK_ER_DECISIONS),
)
def resolve_entities(
    records: LightweightInput,
    decisions: LightweightInput,
    writeback: LightweightInput,
    pairs_out: LightweightOutput,
    clusters_out: LightweightOutput,
    model_out: LightweightOutput,
) -> None:
    """Score record pairs with Splink, then cluster confident links into entities.

    Persons and businesses get separate models (different evidence). Parameters are estimated
    without labels: u-probabilities by random sampling, m-probabilities by expectation
    maximisation over several blocking rules. Data-steward decisions override the model: those from
    the legacy MDM tool, and review decisions made in the app (the ontology writeback dataset), with
    the most recent decision on a pair winning.
    """
    df = records.polars()
    results = [matching.score_pairs(df, party) for party in ("PERSON", "BUSINESS")]
    pairs = pl.concat([r.pairs for r in results], how="diagonal_relaxed")
    all_decisions = matching.combine_decisions(decisions.polars(), writeback.polars())
    clusters = matching.cluster(df, pairs, all_decisions)
    entity = dict(zip(clusters["source_record_id"].to_list(), clusters["entity_id"].to_list(), strict=True))
    steward = all_decisions.select(
        pl.min_horizontal("record_a", "record_b").alias("record_l"),
        pl.max_horizontal("record_a", "record_b").alias("record_r"),
        pl.col("decision").alias("steward_decision"),
    )
    pairs = (
        pairs.join(steward, on=["record_l", "record_r"], how="left")
        .with_columns(
            (pl.col("record_l").replace_strict(entity) == pl.col("record_r").replace_strict(entity)).alias(
                "same_entity"
            ),
            pl.col("record_l").replace_strict(entity).alias("entity_l"),
            pl.col("record_r").replace_strict(entity).alias("entity_r"),
        )
        .sort("record_l", "record_r")
    )
    party = df.select("source_record_id", "party_type")
    pairs_out.write_table(pairs)
    clusters_out.write_table(clusters.join(party, on="source_record_id", how="left"))
    model_out.write_table(pl.concat([r.parameters for r in results]))
