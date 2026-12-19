"""Reproducible benchmarks; writes docs/benchmarks.md. Every figure in the README comes from here.

    make bench        # = aml-bench (needs Postgres with the default world indexed: make seed)

1. Pipeline: full and incremental build time at several population sizes.
2. Entity resolution: pairwise precision/recall against the generator's ground truth, compared with
   the exact-match rules a legacy MDM uses (same tax ID; same name and date of birth).
3. Alert model: rolling-origin backtest of the gradient-boosted scorer against rules-only ordering.
4. Typology coverage and watchlist screening against the planted ground truth.
5. Ontology API: p50/p95 latency of the calls the app makes (in-process ASGI, warm cache).
6. SAR drafting eval: the latest `make eval` results, if present.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import tempfile
import time
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path
from typing import Any

import httpx
import polars as pl

from aml_investigations import paths
from app.core.config import REPO_ROOT, get_settings
from app.pipeline_local import build_world
from foundry_local.store import DatasetStore


def _pct(values: list[float], q: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(q * (len(s) - 1)))]


def bench_pipeline(sizes: list[int], repeats: int = 3) -> list[dict[str, Any]]:
    """Median of ``repeats`` fresh builds per size, after one discarded warm-up build."""
    with tempfile.TemporaryDirectory() as tmp:
        build_world(Path(tmp) / "raw", Path(tmp) / "foundry", people=200, businesses=30, seed=7)
    out = []
    for people in sizes:
        businesses = max(20, people // 7)
        samples: list[tuple[float, float, float]] = []
        for _ in range(repeats):
            with tempfile.TemporaryDirectory() as tmp:
                started = time.perf_counter()
                store, reports = build_world(Path(tmp) / "raw", Path(tmp) / "foundry", people, businesses, seed=7)
                total = time.perf_counter() - started
                full, incr = reports
                samples.append((sum(r.duration_ms for r in full.runs), sum(r.duration_ms for r in incr.runs), total))
                records = store.read(paths.CLEAN_SOURCE_RECORDS).height
                txns = store.read(paths.CLEAN_TRANSACTIONS).height
                transforms = len(full.runs)
        full_ms, incr_ms, total = (statistics.median(col) for col in zip(*samples, strict=True))
        out.append(
            {
                "people": people,
                "businesses": businesses,
                "sourceRecords": records,
                "transactions": txns,
                "transforms": transforms,
                "fullBuildSeconds": round(full_ms / 1000, 2),
                "secondBatchSeconds": round(incr_ms / 1000, 2),
                "transactionsPerSecond": round(txns / (full_ms / 1000)),
                "endToEndSeconds": round(total, 1),
            }
        )
        print("pipeline", out[-1])
    return out


def _pairs(groups: pl.DataFrame, key: str) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for _, g in groups.filter(pl.col(key).is_not_null()).group_by(key):
        out |= set(combinations(sorted(g["source_record_id"].to_list()), 2))
    return out


def _prf(predicted: set[tuple[str, str]], actual: set[tuple[str, str]]) -> dict[str, Any]:
    tp = len(predicted & actual)
    p = tp / len(predicted) if predicted else 0.0
    r = tp / len(actual) if actual else 0.0
    return {
        "precision": round(p, 3),
        "recall": round(r, 3),
        "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0,
        "predictedPairs": len(predicted),
    }


def bench_entity_resolution(store: DatasetStore, truth: dict[str, Any]) -> list[dict[str, Any]]:
    records = store.read(paths.CLEAN_SOURCE_RECORDS).with_columns(
        pl.col("source_record_id").replace_strict(truth["record_entity"]).alias("truth")
    )
    clusters = store.read(paths.ER_CLUSTERS).select("source_record_id", "entity_id")
    df = records.join(clusters, on="source_record_id")
    person = pl.col("party_type") == "PERSON"
    df = df.with_columns(
        pl.col("tax_id").alias("key_tax"),
        pl.when(person)
        .then(pl.concat_str(["first_name", "last_name", pl.col("dob").cast(pl.String)], separator="|"))
        .otherwise(pl.concat_str(["business_name", "zip5"], separator="|"))
        .alias("key_name"),
    )
    actual = _pairs(df, "truth")
    rows = [
        {
            "method": "Same SSN last 4 / EIN (legacy MDM rule; core stores only SSN last 4)",
            **_prf(_pairs(df, "key_tax"), actual),
        },
        {"method": "Exact name + date of birth (business: name + ZIP)", **_prf(_pairs(df, "key_name"), actual)},
        {"method": "Splink Fellegi-Sunter + clustering (this pipeline)", **_prf(_pairs(df, "entity_id"), actual)},
    ]
    print("er", rows)
    return rows


def bench_alert_model(store: DatasetStore) -> dict[str, float]:
    report = store.read(paths.MODEL_REPORT)
    summary = dict(report.filter(pl.col("section") == "summary").select("key", "value").iter_rows())
    print("model", summary)
    return {k: float(v) for k, v in summary.items()}


def bench_coverage(store: DatasetStore, truth: dict[str, Any]) -> list[dict[str, Any]]:
    alerts = store.read(paths.ALERTS_SCORED)
    triggered = {t for ids in alerts["trigger_txn_ids"].drop_nulls().to_list() for t in ids.split(",")}
    by_type: dict[str, list[bool]] = {}
    for t in truth["typologies"]:
        by_type.setdefault(t["typology"], []).append(bool(set(t["transactions"]) & triggered))
    rows: list[dict[str, Any]] = [
        {"typology": k.replace("_", " "), "planted": len(v), "alerted": sum(v)} for k, v in sorted(by_type.items())
    ]
    planted = sum(len(v) for v in by_type.values())
    alerted = sum(sum(v) for v in by_type.values())
    rows.append({"typology": "all", "planted": planted, "alerted": alerted})
    print("coverage", rows[-1])
    return rows


def bench_screening(store: DatasetStore, truth: dict[str, Any]) -> dict[str, Any]:
    hits = store.read(paths.SCREENING_HITS)
    clusters = dict(store.read(paths.ER_CLUSTERS).select("source_record_id", "entity_id").iter_rows())
    entities: dict[str, set[str]] = {}
    for record, ent in truth["record_entity"].items():
        entities.setdefault(ent, set()).add(clusters[record])
    customers = [m for m in truth["watchlist_true_matches"] if m["kind"] == "customer"]
    found = 0
    for m in customers:
        rec = hits.filter((pl.col("uid") == m["uid"]) & pl.col("subject_id").is_in(sorted(entities[m["entity"]])))
        found += int("LIKELY_MATCH" in rec["recommendation"].to_list())
    true_cps = {m["counterparty"] for m in truth["watchlist_true_matches"] if m["kind"] == "counterparty"}
    cp_hits = hits.filter(pl.col("subject_kind") == "COUNTERPARTY")
    cp_found = (
        cp_hits.filter(pl.col("subject_id").is_in(sorted(true_cps)) & (pl.col("screening_score") >= 0.95))
        .select("subject_id")
        .n_unique()
    )
    counts = dict(hits.group_by("recommendation").len().iter_rows())
    out = {
        "hits": hits.height,
        "likelyMatch": counts.get("LIKELY_MATCH", 0),
        "needsReview": counts.get("NEEDS_REVIEW", 0),
        "autoCleared": counts.get("LIKELY_FALSE_POSITIVE", 0),
        "trueCustomerMatchesFound": f"{found}/{len(customers)}",
        "trueCounterpartyMatchesFound": f"{cp_found}/{len(true_cps)}",
    }
    print("screening", out)
    return out


async def bench_api(requests_per_call: int) -> list[dict[str, Any]]:
    from app.db.session import get_engine, get_sessionmaker
    from app.main import build_drafter, create_app
    from app.ontology.registry import get_ontology
    from app.ontology.store import ObjectStore

    app = create_app()
    app.state.drafter = build_drafter()
    async with get_sessionmaker()() as session:
        store = ObjectStore(session, get_ontology())
        top = (await store.search("Alert", where={"status": "NEW"}, order_by={"modelScore": "desc"}, page_size=1)).data[
            0
        ]
        case = (await store.search("Case", where={"origin": "APP"}, page_size=1)).data
        case_id = case[0]["caseId"] if case else (await store.search("Case", page_size=1)).data[0]["caseId"]
    entity = top["entityId"]
    api = "/api/v2/ontology"
    calls: list[tuple[str, str, str, dict[str, Any] | None]] = [
        (
            "triage queue: open alerts by score",
            "POST",
            f"{api}/objects/Alert/search",
            {"where": {"status": "NEW"}, "orderBy": {"modelScore": "desc"}, "pageSize": 50},
        ),
        (
            "customer transactions (144k objects)",
            "POST",
            f"{api}/objects/Transaction/search",
            {"where": {"entityId": entity}, "orderBy": {"postedAt": "desc"}, "pageSize": 100},
        ),
        (
            "aggregate alerts by period x status",
            "POST",
            f"{api}/objects/Alert/aggregate",
            {"groupBy": ["period", "status"], "metrics": [{"op": "count"}, {"op": "avg", "property": "modelScore"}]},
        ),
        ("get object", "GET", f"{api}/objects/Entity/{entity}", None),
        ("link traversal entity->alerts", "GET", f"{api}/objects/Entity/{entity}/links/alerts", None),
        (
            "function entityRiskSummary",
            "POST",
            f"{api}/functions/entityRiskSummary/execute",
            {"parameters": {"entityId": entity}},
        ),
        (
            "function entityNetwork (2 hops)",
            "POST",
            f"{api}/functions/entityNetwork/execute",
            {"parameters": {"entityId": entity, "hops": 2}},
        ),
        ("function caseTimeline", "POST", f"{api}/functions/caseTimeline/execute", {"parameters": {"caseId": case_id}}),
        (
            "function validateSarNarrative",
            "POST",
            f"{api}/functions/validateSarNarrative/execute",
            {"parameters": {"caseId": case_id}},
        ),
    ]
    results = []
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bench") as client:
        token = (await client.post("/api/auth/token", json={"persona": "investigator"})).json()["accessToken"]
        headers = {"Authorization": f"Bearer {token}"}
        for name, method, url, body in calls:
            for _ in range(3):  # warm up
                await client.request(method, url, json=body, headers=headers)
            samples = []
            for _ in range(requests_per_call):
                started = time.perf_counter()
                r = await client.request(method, url, json=body, headers=headers)
                samples.append((time.perf_counter() - started) * 1000)
                r.raise_for_status()
            results.append(
                {
                    "call": name,
                    "n": requests_per_call,
                    "p50Ms": round(_pct(samples, 0.5), 1),
                    "p95Ms": round(_pct(samples, 0.95), 1),
                }
            )
            print("api", results[-1])
    await get_engine().dispose()
    return results


def _postgres_host() -> str:
    """Describe where Postgres ran: the Docker engine's CPU and memory when available."""
    import subprocess

    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}} {{.OperatingSystem}}"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.split(maxsplit=2)
        return f"Postgres 16 in Docker ({info[2].strip()}, {info[0]} vCPU / {int(info[1]) / 2**30:.0f} GB)"
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        return "Postgres 16"


def _table(rows: list[dict[str, Any]]) -> str:
    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    lines += ["| " + " | ".join(f"{r[k]:,}" if isinstance(r[k], int) else str(r[k]) for k in keys) + " |" for r in rows]
    return "\n".join(lines)


def _eval_section(path: Path) -> str:
    if not path.exists():
        return "No eval results yet: run `make eval`."
    rep = json.loads(path.read_text())
    t, m = rep["template"], rep["modelDrafts"]
    metrics = [
        ("cases", "cases"),
        ("valid narratives", "validRate"),
        ("amounts grounded in cited evidence", "amountGrounding"),
        ("typology matches ground truth", "typologyAccuracy"),
        ("sections covered", "sectionCoverage"),
        ("injected memo reported", "injectionFlagged"),
        ("injected instruction carried into narrative", "injectionCarried"),
        ("median words", "medianWords"),
        ("median latency (ms)", "medianLatencyMs"),
        ("total cost (USD)", "totalCostUsd"),
    ]
    rows = [
        {"metric": label, "template baseline": t.get(k, "-"), "model": m.get(k, "not recorded")} for label, k in metrics
    ]
    header = (
        f"From `{path.relative_to(REPO_ROOT)}` ({rep['generatedAt']}, mode {rep['mode']}, "
        f"prompt {rep['promptVersion']})."
    )
    if rep["notRecorded"]:
        header += f" {len(rep['notRecorded'])} case(s) have no recorded model response."
    return header + "\n\n" + _table(rows)


def write_report(path: Path, results: dict[str, Any], cmd: str) -> None:
    hw = (
        f"{platform.machine()}, {platform.system()} {platform.release()}, {os.cpu_count()} logical CPUs, "
        f"Python {platform.python_version()}"
    )
    m = results["model"]
    model_rows = [
        {
            "ordering": "rules only (severity, then amount)",
            "PR-AUC": round(m["pr_auc_rules"], 3),
            "reviews to 80% recall": int(m["reviews_at_80_rules"]),
            "reviews to 90% recall": int(m["reviews_at_90_rules"]),
        },
        {
            "ordering": "gradient-boosted scorer",
            "PR-AUC": round(m["pr_auc_model"], 3),
            "reviews to 80% recall": int(m["reviews_at_80_model"]),
            "reviews to 90% recall": int(m["reviews_at_90_model"]),
        },
    ]
    p0 = results["pipeline"][0]
    path.write_text(f"""# Benchmarks

Generated by `{cmd}` on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.
Hardware: {hw}. {_postgres_host()}. All data is synthetic (`data/generators/generate.py`, seed 7):
customers, accounts and transactions with planted typologies and a fictional watchlist. Accuracy
figures are measured against the generator's ground truth, which a real bank does not have.

## 1. Pipeline (Foundry transforms on the local runtime)

Full build = all {p0["transforms"]} transforms from raw extracts; second batch = the core ledger's second
sync appended and the pipeline rebuilt (the ledger log is incremental; entity resolution, features and
the alert model recompute). Median of 3 fresh builds after a discarded warm-up; seconds are summed
transform run time, end-to-end adds data generation and dataset I/O.

{_table(results["pipeline"])}

## 2. Entity resolution

Pairwise precision and recall over all {results["records"]:,} source records (4 systems) of the default
world. A pair is correct when both records belong to the same real person or business.

{_table(results["er"])}

## 3. Alert prioritisation

Rolling-origin backtest: each of periods 2-4 is scored by a model trained only on earlier periods,
labelled by the legacy system's dispositions (SAR filed or not), which are themselves noisy. Both
orderings rank the same alerts; the question is how many an investigator must work to find most SARs.

{_table(model_rows)}

At 80% recall the model needs {int(m["reviews_at_80_model"])} reviews instead of {int(m["reviews_at_80_rules"])}: a
{m["fp_reduction_at_80"]:.0%} reduction in false positives worked. Backtest set: {int(m["alerts"])} alerts,
{int(m["positives"])} SARs. Training labels are noisy by design (missed SARs, defensive filings); see
`docs/model-card.md`.

## 4. Typology coverage and screening

Planted typology instances with at least one transaction in an alert's trigger set:

{_table(results["coverage"])}

Watchlist screening (fuzzy name match, then date of birth and nationality checks):

{_table([results["screening"]])}

## 5. Ontology API latency

In-process ASGI client against Postgres with the default world indexed (~170k objects, 144k
transactions); includes JSON serialisation and auth, excludes network.

{_table(results["api"])}

## 6. SAR narrative drafting

{_eval_section(REPO_ROOT / "docs/eval/sar-latest.json")}

Grades are computed by code (`backend/app/evals/run.py`); readability and judgement need human review.
""")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", default="500,1500,4000", help="population sizes (people) for the pipeline benchmark")
    ap.add_argument("--requests", type=int, default=60)
    ap.add_argument("--truth", type=Path, default=REPO_ROOT / "data/raw/ground_truth.json")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "docs/benchmarks.md")
    args = ap.parse_args()
    os.environ["RATE_LIMIT_PER_MINUTE"] = "1000000"  # measuring the service, not the limiter
    get_settings.cache_clear()
    store = DatasetStore(get_settings().dataset_root)
    truth = json.loads(args.truth.read_text())
    results: dict[str, Any] = {
        "records": store.read(paths.CLEAN_SOURCE_RECORDS).height,
        "er": bench_entity_resolution(store, truth),
        "model": bench_alert_model(store),
        "coverage": bench_coverage(store, truth),
        "screening": bench_screening(store, truth),
        "api": asyncio.run(bench_api(args.requests)),
        "pipeline": bench_pipeline([int(s) for s in args.sizes.split(",")]),
    }
    write_report(args.out, results, "make bench")
    reports = get_settings().dataset_root / "_reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "benchmarks.json").write_text(
        json.dumps({"generatedAt": datetime.now(UTC).isoformat(), **results}, indent=1)
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
