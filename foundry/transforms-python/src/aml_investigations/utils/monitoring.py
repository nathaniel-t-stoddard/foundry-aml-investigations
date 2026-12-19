"""Transaction monitoring rules, the alert prioritization model and its reason codes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score, precision_recall_curve

SEED = 7


@dataclass(frozen=True)
class Rule:
    rule_id: str
    name: str
    severity: int
    condition: pl.Expr
    detail: Callable[[dict[str, object]], str]
    # which of the entity's transactions in the period explain the hit
    evidence: pl.Expr


def _money(v: object) -> str:
    return f"${float(v or 0):,.0f}"  # type: ignore[arg-type]


def _pct(v: object) -> str:
    return f"{round(float(v or 0) * 100)}%"  # type: ignore[arg-type]


CR, DR = pl.col("direction") == "CR", pl.col("direction") == "DR"
WIRE, CASH = pl.col("channel") == "WIRE", pl.col("channel") == "CASH"

RULES: list[Rule] = [
    Rule(
        "R01",
        "Structuring",
        3,
        (pl.col("cash_near_ctr_count") >= 3) & (pl.col("cash_near_ctr_total") >= 25_000),
        lambda r: (
            f"{r['cash_near_ctr_count']} cash deposits between $8,000 and $10,000 "
            f"totalling {_money(r['cash_near_ctr_total'])}"
        ),
        pl.col("cash_near_ctr"),
    ),
    Rule(
        "R02",
        "Funnel account",
        2,
        ((pl.col("inbound_sources") >= 12) | (pl.col("cash_out_of_area_count") >= 4)) & (pl.col("total_in") >= 20_000),
        lambda r: (
            f"{r['inbound_sources']} inbound sources and {r['cash_out_of_area_count']} out-of-area cash deposits; "
            f"{_money(r['total_in'])} received"
        ),
        CR & (pl.col("channel") != "CARD"),
    ),
    Rule(
        "R03",
        "Rapid movement of funds",
        2,
        (pl.col("rapid_out_ratio") >= 0.8) & (pl.col("total_in") >= 50_000),
        lambda r: f"{_pct(r['rapid_out_ratio'])} of {_money(r['total_in'])} received left again within 3 days",
        (pl.col("amount") >= 5_000) & (pl.col("channel") != "CARD"),
    ),
    Rule(
        "R04",
        "High-risk jurisdiction",
        2,
        (pl.col("high_risk_wire_in") + pl.col("high_risk_wire_out")) >= 10_000,
        lambda r: (
            f"Wires to or from high-risk jurisdictions: {_money(r['high_risk_wire_out'])} out, "
            f"{_money(r['high_risk_wire_in'])} in"
        ),
        WIRE & pl.col("high_risk_jurisdiction"),
    ),
    Rule(
        "R05",
        "Funds returning from abroad",
        3,
        pl.col("foreign_return_amount") >= 50_000,
        lambda r: f"{_money(r['foreign_return_amount'])} came back from foreign counterparties it had paid",
        WIRE & (pl.col("counterparty_country") != "US"),
    ),
    Rule(
        "R06",
        "Shared identifiers on a new relationship",
        2,
        (
            (pl.col("shared_device_entities") >= 1)
            | ((pl.col("shared_address_entities") + pl.col("shared_phone_entities")) >= 3)
        )
        & (pl.col("newest_account_days") <= 120)
        & (pl.col("total_in") >= 2_000),
        lambda r: (
            "Device, phone or address shared with "
            f"{max(int(r['shared_device_entities']), int(r['shared_address_entities']), int(r['shared_phone_entities']))} "  # type: ignore[call-overload]  # noqa: E501
            f"other customers; newest account {r['newest_account_days']} days old"
        ),
        CR & (pl.col("channel") != "CARD"),
    ),
    Rule(
        "R07",
        "Pass-through on a new account",
        2,
        (pl.col("newest_account_days") <= 90) & (pl.col("rapid_out_ratio") >= 0.9) & (pl.col("total_in") >= 5_000),
        lambda r: (
            f"Account {r['newest_account_days']} days old moved on {_pct(r['rapid_out_ratio'])} of "
            f"{_money(r['total_in'])} within 3 days"
        ),
        pl.col("channel") != "CARD",
    ),
    Rule(
        "R08",
        "Payment to a watchlist match",
        4,
        pl.col("watchlist_payment_count") >= 1,
        lambda r: f"{r['watchlist_payment_count']} payment(s) to counterparties resembling watchlist entries",
        pl.col("watchlist_counterparty"),
    ),
    Rule(
        "R09",
        "Cash deposited away from home",
        1,
        (pl.col("cash_out_of_area_count") >= 4) & (pl.col("cash_in") >= 10_000),
        lambda r: f"{r['cash_out_of_area_count']} cash deposits at branches outside the customer's state",
        pl.col("cash_out_of_area"),
    ),
]
RULES_BY_ID = {r.rule_id: r for r in RULES}

FEATURES = [
    "total_in",
    "total_out",
    "max_credit",
    "txn_count",
    "cash_in",
    "cash_deposits",
    "cash_near_ctr_count",
    "cash_near_ctr_total",
    "cash_over_ctr_count",
    "cash_branches",
    "cash_out_of_area_count",
    "inbound_sources",
    "outbound_targets",
    "wire_in",
    "wire_out",
    "wire_out_share",
    "high_risk_wire_in",
    "high_risk_wire_out",
    "high_risk_countries",
    "rapid_out_ratio",
    "foreign_return_amount",
    "shared_device_entities",
    "shared_address_entities",
    "shared_phone_entities",
    "relationship_days",
    "newest_account_days",
    "kyc_rank",
    "is_business",
    "cash_intensive",
    "receives_payroll",
    "card_purchases",
    "round_credits",
    "watchlist_score",
    "watchlist_payment_count",
    "rule_count",
    "rule_score",
]

# Reason-code templates: feature -> function of the alert row producing investigator-facing text.
REASONS: dict[str, Callable[[dict[str, object]], str]] = {
    "cash_near_ctr_count": lambda r: f"{r['cash_near_ctr_count']} cash deposits just under $10,000",
    "cash_branches": lambda r: f"cash deposited at {r['cash_branches']} different branches",
    "cash_out_of_area_count": lambda r: f"{r['cash_out_of_area_count']} cash deposits outside the home state",
    "inbound_sources": lambda r: f"money received from {r['inbound_sources']} different sources",
    "wire_out_share": lambda r: f"{round(float(r['wire_out_share']) * 100)}% of outflow by wire",  # type: ignore[arg-type]
    "high_risk_wire_out": lambda r: f"${float(r['high_risk_wire_out']):,.0f} wired to high-risk jurisdictions",  # type: ignore[arg-type]
    "high_risk_wire_in": lambda r: f"${float(r['high_risk_wire_in']):,.0f} received from high-risk jurisdictions",  # type: ignore[arg-type]
    "rapid_out_ratio": lambda r: f"{round(float(r['rapid_out_ratio']) * 100)}% of inflow left within 3 days",  # type: ignore[arg-type]
    "foreign_return_amount": lambda r: f"${float(r['foreign_return_amount']):,.0f} returned from abroad",  # type: ignore[arg-type]
    "shared_device_entities": lambda r: f"device shared with {r['shared_device_entities']} other customers",
    "newest_account_days": lambda r: f"newest account opened {r['newest_account_days']} days earlier",
    "total_in": lambda r: f"${float(r['total_in']):,.0f} received in the period",  # type: ignore[arg-type]
    "watchlist_score": lambda r: f"name resembles a watchlist entry ({float(r['watchlist_score']):.2f})",  # type: ignore[arg-type]
    "watchlist_payment_count": lambda r: f"{r['watchlist_payment_count']} payment(s) to watchlist-like counterparties",
    "receives_payroll": lambda r: "no payroll income" if not r["receives_payroll"] else "receives payroll",
    "card_purchases": lambda r: f"{r['card_purchases']} card purchases (everyday spending)",
    "cash_over_ctr_count": lambda r: f"{r['cash_over_ctr_count']} cash deposits over $10,000",
}
# Features where a LOW value is the suspicious direction.
LOW_IS_RISKY = {"newest_account_days", "card_purchases", "receives_payroll", "cash_over_ctr_count"}


def legacy_outcomes(dispositions: pl.DataFrame, clusters: pl.DataFrame) -> pl.DataFrame:
    """Outcomes of the legacy monitoring system, keyed by resolved entity and monitoring period.

    The legacy system knew customers by core-banking id; entity resolution maps each to an entity.
    """
    from aml_investigations.utils import calendar

    starts = {calendar.period_start(p).isoformat(): p for p in range(calendar.N_PERIODS)}
    return (
        dispositions.join(
            clusters.select(pl.col("source_record_id").alias("legacy_customer_ref"), "entity_id"),
            on="legacy_customer_ref",
        )
        .with_columns(
            pl.col("period_start")
            .cast(pl.String)
            .str.slice(0, 10)
            .replace_strict(starts, default=None)
            .cast(pl.Int32)
            .alias("period")
        )
        .filter(pl.col("period").is_not_null())
        .group_by("entity_id", "period")
        .agg(
            (pl.col("disposition") == "SAR_FILED").any().alias("legacy_sar"),
            pl.col("disposition").sort(descending=True).first().alias("legacy_disposition"),
            pl.col("scenario_family").drop_nulls().sort().first().alias("scenario_family"),
        )
        .sort("entity_id", "period")
    )


def matrix(df: pl.DataFrame) -> np.ndarray:
    return df.select([pl.col(f).cast(pl.Float64).fill_null(0.0) for f in FEATURES]).to_numpy()


def new_model() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=250,
        learning_rate=0.05,
        max_leaf_nodes=15,
        min_samples_leaf=8,
        l2_regularization=1.0,
        class_weight="balanced",
        early_stopping=False,
        random_state=SEED,
    )


def baseline_score(df: pl.DataFrame) -> np.ndarray:
    """How a rules-only queue is ordered: total rule severity, then amount received."""
    rs = df["rule_score"].cast(pl.Float64).to_numpy()
    amt = df["total_in"].cast(pl.Float64).fill_null(0).to_numpy()
    return np.asarray(rs + amt / (amt.max() + 1.0), dtype=np.float64)


def reviews_to_recall(y: np.ndarray, score: np.ndarray, recall: float) -> int:
    """Alerts an investigator works, highest score first, before reaching ``recall`` of true positives."""
    order = np.argsort(-score, kind="stable")
    hits = np.cumsum(y[order])
    need = int(np.ceil(recall * y.sum()))
    return int(np.searchsorted(hits, need) + 1) if need > 0 else 0


@dataclass
class Backtest:
    y: np.ndarray
    model: np.ndarray
    baseline: np.ndarray
    periods: np.ndarray

    def summary(self) -> dict[str, float]:
        out: dict[str, float] = {
            "alerts": float(len(self.y)),
            "positives": float(self.y.sum()),
            "pr_auc_model": float(average_precision_score(self.y, self.model)),
            "pr_auc_rules": float(average_precision_score(self.y, self.baseline)),
        }
        for recall in (0.8, 0.9):
            m, b = reviews_to_recall(self.y, self.model, recall), reviews_to_recall(self.y, self.baseline, recall)
            pos = int(np.ceil(recall * self.y.sum()))
            out[f"reviews_at_{int(recall * 100)}_model"] = float(m)
            out[f"reviews_at_{int(recall * 100)}_rules"] = float(b)
            out[f"fp_reduction_at_{int(recall * 100)}"] = float(1 - (m - pos) / max(1, b - pos))
        return out


def backtest(labeled: pl.DataFrame, test_periods: list[int]) -> Backtest:
    """Rolling-origin backtest: for each test period, train only on earlier periods."""
    ys, ms, bs, ps = [], [], [], []
    for k in test_periods:
        train = labeled.filter(pl.col("period") < k)
        test = labeled.filter(pl.col("period") == k)
        if train["label"].sum() < 3 or test.is_empty():
            continue
        model = new_model().fit(matrix(train), train["label"].to_numpy())
        ys.append(test["label"].to_numpy())
        ms.append(model.predict_proba(matrix(test))[:, 1])
        bs.append(baseline_score(test))
        ps.append(np.full(len(test), k))
    return Backtest(np.concatenate(ys), np.concatenate(ms), np.concatenate(bs), np.concatenate(ps))


def pr_curve(y: np.ndarray, score: np.ndarray, points: int = 40) -> list[tuple[float, float]]:
    precision, recall, _ = precision_recall_curve(y, score)
    idx = np.linspace(0, len(recall) - 1, min(points, len(recall))).astype(int)
    return sorted({(round(float(recall[i]), 4), round(float(precision[i]), 4)) for i in idx})


def importances(model: HistGradientBoostingClassifier, x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    result = permutation_importance(model, x, y, scoring="average_precision", n_repeats=5, random_state=SEED, n_jobs=1)
    return {f: round(float(v), 5) for f, v in zip(FEATURES, result.importances_mean, strict=True)}


def reason_codes(
    rows: list[dict[str, object]], reference: pl.DataFrame, weights: dict[str, float], k: int = 3
) -> list[str]:
    """Top reasons per alert: important features where the alert is extreme relative to all alerts.

    A pragmatic, model-agnostic explanation (global importance x how unusual this alert's value is);
    it says which facts drove priority, not an exact attribution of the score.
    """
    candidates = list(REASONS)
    weights = {f: max(0.0, weights.get(f, 0.0)) + 1e-3 for f in candidates}  # small floor: extreme values still explain
    sorted_ref = {f: np.sort(reference[f].cast(pl.Float64).fill_null(0).to_numpy()) for f in candidates}
    out = []
    for row in rows:
        scored = []
        for f in candidates:
            v = float(row[f] or 0)  # type: ignore[arg-type]
            ref, size = sorted_ref[f], max(1, len(sorted_ref[f]))
            # share of alerts this one strictly exceeds (or, for low-is-risky features, strictly undercuts):
            # ties do not count, so a value most alerts share (often zero) is never a reason
            if f in LOW_IS_RISKY:
                pct = float((size - np.searchsorted(ref, v, side="right")) / size)
            else:
                pct = float(np.searchsorted(ref, v, side="left") / size)
            if pct >= 0.75:
                scored.append((weights[f] * pct, f))
        scored.sort(reverse=True)
        out.append(" | ".join(REASONS[f](row) for _, f in scored[:k]))
    return out
