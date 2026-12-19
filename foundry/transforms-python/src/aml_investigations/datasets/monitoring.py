"""Transaction monitoring: rule hits, alerts, and a model that prioritizes the alert queue."""

from __future__ import annotations

import polars as pl

from aml_investigations import paths
from aml_investigations.utils import calendar
from aml_investigations.utils import monitoring as M
from transforms import expectations as E
from transforms.api import Check, Input, LightweightInput, LightweightOutput, Output, transform

WATCHLIST_PAYMENT_MIN_SCORE = 0.95  # exact or near-exact name, and a country that does not contradict the listing
TEST_PERIODS = [2, 3, 4]  # rolling-origin backtest over the labelled history


def _with_watchlist(
    features: pl.DataFrame, txns: pl.DataFrame, hits: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    listed_cps = hits.filter(
        (pl.col("subject_kind") == "COUNTERPARTY") & (pl.col("screening_score") >= WATCHLIST_PAYMENT_MIN_SCORE)
    )["subject_id"]
    txns = txns.with_columns(
        pl.col("counterparty_id").is_in(listed_cps.implode()).fill_null(False).alias("watchlist_counterparty")
    )
    payments = (
        txns.filter(pl.col("watchlist_counterparty") & (pl.col("direction") == "DR"))
        .group_by("entity_id", "period")
        .agg(pl.len().alias("watchlist_payment_count"))
    )
    entity_scores = (
        hits.filter(pl.col("subject_kind") == "ENTITY")
        .group_by(pl.col("subject_id").alias("entity_id"))
        .agg(pl.col("screening_score").max().alias("watchlist_score"))
    )
    features = (
        features.join(payments, on=["entity_id", "period"], how="left")
        .join(entity_scores, on="entity_id", how="left")
        .with_columns(pl.col("watchlist_payment_count").fill_null(0), pl.col("watchlist_score").fill_null(0.0))
    )
    return features, txns


@transform.using(
    hits_out=Output(
        paths.RULE_HITS,
        checks=[Check(E.primary_key("entity_id", "period", "rule_id"), "one hit per rule, entity and period")],
    ),
    alerts_out=Output(
        paths.ALERTS_SCORED,
        checks=[
            Check(E.primary_key("alert_id"), "alert pk"),
            Check(E.col("model_score").gte(0), "scores are probabilities"),
            Check(E.col("rule_count").gte(1), "every alert has a rule hit"),
        ],
    ),
    report_out=Output(paths.MODEL_REPORT),
    features=Input(paths.ENTITY_FEATURES),
    txns=Input(paths.TRANSACTIONS_ENRICHED),
    screening=Input(paths.SCREENING_HITS),
    dispositions=Input(paths.RAW_LEGACY_DISPOSITIONS),
    clusters=Input(paths.ER_CLUSTERS),
)
def alerts(
    features: LightweightInput,
    txns: LightweightInput,
    screening: LightweightInput,
    dispositions: LightweightInput,
    clusters: LightweightInput,
    hits_out: LightweightOutput,
    alerts_out: LightweightOutput,
    report_out: LightweightOutput,
) -> None:
    """Run the monitoring rules, group hits into one alert per entity and period, and score alerts.

    Rules decide what becomes an alert; the model only orders the queue. It is trained on the
    legacy system's outcomes (SAR filed or not) for past periods, evaluated with a rolling-origin
    backtest against a rules-only ordering, and then scores the current period's queue.
    """
    f, t = _with_watchlist(features.polars(), txns.polars(), screening.polars())
    hit_frames = []
    for rule in M.RULES:
        matched = f.filter(rule.condition)
        if matched.is_empty():
            continue
        hit_frames.append(
            matched.select("entity_id", "period").with_columns(
                pl.lit(rule.rule_id).alias("rule_id"),
                pl.lit(rule.name).alias("rule_name"),
                pl.lit(rule.severity).alias("severity"),
                pl.Series("detail", [rule.detail(r) for r in matched.iter_rows(named=True)], dtype=pl.String),
            )
        )
    rule_hits = pl.concat(hit_frames).sort("entity_id", "period", "rule_id")
    hits_out.write_table(rule_hits)

    grouped = rule_hits.group_by("entity_id", "period").agg(
        pl.col("rule_id").sort().str.join(",").alias("rules"),
        pl.col("rule_name").sort_by("rule_id").str.join("; ").alias("rule_names"),
        pl.len().alias("rule_count"),
        pl.col("severity").sum().alias("rule_score"),
    )
    a = (
        grouped.join(f, on=["entity_id", "period"], how="left")
        .join(
            M.legacy_outcomes(dispositions.polars(), clusters.polars()).drop("scenario_family"),
            on=["entity_id", "period"],
            how="left",
        )
        .with_columns(pl.col("legacy_sar").fill_null(False), pl.col("legacy_disposition").fill_null("NONE"))
        .with_columns(pl.col("legacy_sar").cast(pl.Int32).alias("label"))
        .sort("period", "entity_id")
    )
    labeled = a.filter(pl.col("period") < calendar.CURRENT_PERIOD)
    bt = M.backtest(labeled, TEST_PERIODS)
    model = M.new_model().fit(M.matrix(labeled), labeled["label"].to_numpy())
    weights = M.importances(model, M.matrix(labeled), labeled["label"].to_numpy())
    a = a.with_columns(pl.Series("model_score", model.predict_proba(M.matrix(a))[:, 1].round(6)))
    a = a.with_columns(pl.Series("reasons", M.reason_codes(a.to_dicts(), labeled, weights), dtype=pl.String))
    rank = (pl.col("model_score").rank("ordinal", descending=True).over("period") - 1) / pl.len().over("period")
    a = a.with_columns(
        pl.concat_str(
            [pl.lit("AL-"), pl.col("period").cast(pl.String), pl.lit("-"), pl.col("entity_id").str.replace("ENT-", "")]
        ).alias("alert_id"),
        pl.when(rank < 0.15)
        .then(pl.lit("HIGH"))
        .when(rank < 0.5)
        .then(pl.lit("MEDIUM"))
        .otherwise(pl.lit("LOW"))
        .alias("priority"),
        pl.when(pl.col("period") == calendar.CURRENT_PERIOD)
        .then(pl.lit("NEW"))
        .otherwise(pl.lit("CLOSED"))
        .alias("status"),
    )

    # Evidence: the transactions behind each rule hit, largest first.
    evidence = []
    for rule in M.RULES:
        keys = rule_hits.filter(pl.col("rule_id") == rule.rule_id).select("entity_id", "period")
        if keys.is_empty():
            continue
        evidence.append(
            t.join(keys, on=["entity_id", "period"])
            .filter(rule.evidence)
            .select("entity_id", "period", "txn_id", "amount")
        )
    triggers = (
        pl.concat(evidence)
        .unique(subset=["entity_id", "period", "txn_id"])
        .sort("amount", "txn_id", descending=[True, False])
        .group_by("entity_id", "period", maintain_order=True)
        .agg(pl.col("txn_id").head(40).str.join(",").alias("trigger_txn_ids"), pl.len().alias("trigger_txn_count"))
    )
    a = a.join(triggers, on=["entity_id", "period"], how="left").with_columns(pl.col("trigger_txn_count").fill_null(0))
    alerts_out.write_table(a.sort("alert_id"))

    summary = bt.summary()
    report = [{"section": "summary", "key": k, "value": round(v, 6), "value2": None} for k, v in summary.items()]
    report += [
        {"section": "summary", "key": "train_alerts", "value": float(len(labeled)), "value2": None},
        {"section": "summary", "key": "train_positives", "value": float(labeled["label"].sum()), "value2": None},
        {
            "section": "summary",
            "key": "queue_alerts",
            "value": float(a.filter(pl.col("status") == "NEW").height),
            "value2": None,
        },
    ]
    report += [
        {"section": "importance", "key": k, "value": v, "value2": None}
        for k, v in sorted(weights.items(), key=lambda kv: -kv[1])
    ]
    report += [
        {"section": "pr_curve_model", "key": str(i), "value": r, "value2": p}
        for i, (r, p) in enumerate(M.pr_curve(bt.y, bt.model))
    ]
    report += [
        {"section": "pr_curve_rules", "key": str(i), "value": r, "value2": p}
        for i, (r, p) in enumerate(M.pr_curve(bt.y, bt.baseline))
    ]
    report_out.write_table(
        pl.DataFrame(report, schema={"section": pl.String, "key": pl.String, "value": pl.Float64, "value2": pl.Float64})
    )
