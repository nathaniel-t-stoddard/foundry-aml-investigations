"""Unit tests for normalisation, entity-resolution and monitoring logic, plus an end-to-end pipeline
build validated against the synthetic generator's ground truth."""

from __future__ import annotations

import json
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from aml_investigations import paths
from aml_investigations.pipeline import my_pipeline
from aml_investigations.utils import calendar, matching
from aml_investigations.utils import monitoring as M
from aml_investigations.utils import normalize as n
from foundry_local.cli import _read_file
from foundry_local.runner import Builder
from foundry_local.store import DatasetStore

REPO = Path(__file__).resolve().parents[3]
SOURCES = [
    ("core_cif", paths.RAW_CORE_CIF),
    ("digital_onboarding", paths.RAW_DIGITAL_ONBOARDING),
    ("card_holders", paths.RAW_CARD_HOLDERS),
    ("treasury_clients", paths.RAW_TREASURY_CLIENTS),
    ("core_accounts", paths.RAW_CORE_ACCOUNTS),
    ("card_accounts", paths.RAW_CARD_ACCOUNTS),
    ("card_transactions", paths.RAW_CARD_TRANSACTIONS),
    ("wire_transfers", paths.RAW_WIRE_TRANSFERS),
    ("watchlist", paths.RAW_WATCHLIST),
    ("legacy_alert_dispositions", paths.RAW_LEGACY_DISPOSITIONS),
    ("er_steward_decisions", paths.RAW_STEWARD_DECISIONS),
    ("reference_nicknames", paths.REF_NICKNAMES),
    ("reference_jurisdictions", paths.REF_JURISDICTIONS),
    ("branches", paths.REF_BRANCHES),
    ("reference_industries", paths.REF_INDUSTRIES),
]
WRITEBACK_SCHEMA = {
    "record_a": pl.String,
    "record_b": pl.String,
    "decision": pl.String,
    "decided_by": pl.String,
    "decided_at": pl.Datetime,
}


def test_name_address_and_contact_normalisation() -> None:
    df = pl.DataFrame(
        {
            "biz": ["Harbor Grill, L.L.C.", "OAKMONT SHIPPING GROUP", "Keystone Trading S.A.", "  "],
            "addr": ["6001 Alder Avenue Apt 4B", "6001 ALDER AV.", "12 Main St #3", None],
            "phone": ["+1 (415) 555-0134", "415.555.0134", "555-0134", ""],
            "email": [" Dana.Ortiz@Example.COM", "x@y.z", "", None],
        }
    )
    out = df.select(
        n.business_name(pl.col("biz")).alias("biz"),
        n.address_line(pl.col("addr")).alias("addr"),
        n.unit(pl.col("addr")).alias("unit"),
        n.phone10(pl.col("phone")).alias("phone"),
        n.email(pl.col("email")).alias("email"),
    )
    assert out["biz"].to_list() == ["HARBOR GRILL", "OAKMONT SHIPPING", "KEYSTONE TRADING", None]
    assert out["addr"].to_list()[:3] == ["6001 ALDER AVE", "6001 ALDER AVE", "12 MAIN ST"]
    assert out["unit"].to_list()[:3] == ["4B", None, "3"]
    assert out["phone"].to_list() == ["4155550134", "4155550134", None, None]
    assert out["email"].to_list()[:2] == ["dana.ortiz@example.com", "x@y.z"]


def test_nicknames_map_only_when_unambiguous() -> None:
    nick = pl.DataFrame({"nickname": ["bill", "alex", "alex"], "name": ["william", "alexander", "alejandra"]})
    out = pl.DataFrame({"f": ["BILL", "ALEX", "DANA"]}).select(n.canonical_first_name(pl.col("f"), nick).alias("f"))
    assert out["f"].to_list() == ["WILLIAM", "ALEX", "DANA"]


def test_app_decisions_override_legacy_and_drive_clustering() -> None:
    steward = pl.DataFrame({"record_a": ["A", "C"], "record_b": ["B", "D"], "decision": ["NO_MATCH", "MATCH"]})
    from datetime import datetime

    writeback = pl.DataFrame(
        {
            "record_a": ["B", "E"],
            "record_b": ["A", "F"],
            "decision": ["MATCH", "MATCH"],
            "decided_by": ["u", "u"],
            "decided_at": [datetime(2026, 12, 1), datetime(2026, 12, 2)],
        },
        schema=WRITEBACK_SCHEMA,
    )
    combined = {
        (r["record_a"], r["record_b"]): r["decision"]
        for r in matching.combine_decisions(steward, writeback).iter_rows(named=True)
    }
    assert combined == {("A", "B"): "MATCH", ("C", "D"): "MATCH", ("E", "F"): "MATCH"}

    records = pl.DataFrame({"source_record_id": ["A", "B", "C", "D", "E", "F", "G"]})
    pairs = pl.DataFrame({"record_l": ["F", "A"], "record_r": ["G", "G"], "match_probability": [0.99, 0.2]})
    decisions = pl.DataFrame({"record_a": ["A", "F"], "record_b": ["B", "G"], "decision": ["MATCH", "NO_MATCH"]})
    clusters = dict(matching.cluster(records, pairs, decisions).select("source_record_id", "entity_id").iter_rows())
    assert clusters["A"] == clusters["B"] == "ENT-A"  # entity id from the smallest record id
    assert clusters["F"] != clusters["G"]  # NO_MATCH removes a confident model link


def test_no_match_holds_through_chains_of_links() -> None:
    # A-C and C-B are both confident, but a steward said A and B are different people: the weaker
    # link loses, and C stays with the record it matches best.
    records = pl.DataFrame({"source_record_id": ["A", "B", "C"]})
    pairs = pl.DataFrame({"record_l": ["A", "C"], "record_r": ["C", "B"], "match_probability": [0.99, 0.97]})
    decisions = pl.DataFrame({"record_a": ["B"], "record_b": ["A"], "decision": ["NO_MATCH"]})
    out = matching.cluster(records, pairs, decisions)
    clusters = dict(out.select("source_record_id", "entity_id").iter_rows())
    assert clusters["A"] == clusters["C"] != clusters["B"]
    assert not out["conflicting_decision"].any()
    # contradictory steward decisions are surfaced rather than silently resolved
    both = pl.DataFrame(
        {"record_a": ["A", "A", "C"], "record_b": ["B", "C", "B"], "decision": ["NO_MATCH", "MATCH", "MATCH"]}
    )
    flagged = matching.cluster(records, pairs.head(0), both).filter(pl.col("conflicting_decision"))
    assert set(flagged["source_record_id"]) == {"B", "C"}


def test_monitoring_calendar() -> None:
    from datetime import timedelta

    df = pl.DataFrame({"ts": [calendar.MONITORING_START, calendar.AS_OF - timedelta(seconds=1)]})
    assert df.select(calendar.period_of(pl.col("ts"))).to_series().to_list() == [0, calendar.CURRENT_PERIOD]
    assert calendar.period_start(5).isoformat() == "2026-11-15"


def test_rules_queue_vs_model_metrics() -> None:
    y = np.array([1, 0, 1, 0, 0, 0, 1, 0])
    perfect = np.array([0.9, 0.1, 0.8, 0.2, 0.1, 0.1, 0.7, 0.0])
    assert M.reviews_to_recall(y, perfect, 1.0) == 3
    assert M.reviews_to_recall(y, -perfect, 1.0) == 8
    df = pl.DataFrame({"rule_score": [2, 2, 5], "total_in": [100.0, 900.0, 1.0]})
    assert list(np.argsort(-M.baseline_score(df))) == [2, 1, 0]  # severity first, then amount


def test_reason_codes_ignore_values_most_alerts_share() -> None:
    reference = pl.DataFrame({f: [0.0] * 20 for f in M.REASONS})
    row = dict.fromkeys(M.REASONS, 0.0)
    assert M.reason_codes([row], reference, {}) == [""]  # a zero most alerts share is never a reason


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[DatasetStore, dict, list]:
    """Generate a small synthetic world, ingest it the way the source syncs would and build everything."""
    tmp = tmp_path_factory.mktemp("e2e")
    raw = tmp / "raw"
    subprocess.run(  # noqa: S603 - fixed argv: this interpreter + repo script
        [
            sys.executable,
            str(REPO / "data/generators/generate.py"),
            "--out",
            str(raw),
            "--people",
            "500",
            "--businesses",
            "70",
            "--seed",
            "11",
        ],
        check=True,
        capture_output=True,
    )
    store = DatasetStore(tmp / "foundry")
    for name, dataset in SOURCES:
        store.write(dataset, _read_file(raw / f"{name}.csv"))
    store.write(paths.WRITEBACK_ER_DECISIONS, pl.DataFrame(schema=WRITEBACK_SCHEMA))
    builder = Builder(store)
    store.write(paths.RAW_CORE_TRANSACTIONS, _read_file(raw / "core_transactions_batch1.csv"), mode="modify")
    r1 = builder.build(my_pipeline)
    store.write(paths.RAW_CORE_TRANSACTIONS, _read_file(raw / "core_transactions_batch2.csv"), mode="modify")
    r2 = builder.build(my_pipeline)
    truth = json.loads((raw / "ground_truth.json").read_text())
    return store, truth, [r1, r2]


def test_builds_succeed_and_ledger_is_incremental(built: tuple) -> None:  # type: ignore[type-arg]
    _, _, (r1, r2) = built
    assert r1.status == "SUCCEEDED" and r2.status == "SUCCEEDED"
    ledger = next(r for r in r2.runs if r.transform.endswith("clean_core_transaction_log"))
    assert ledger.incremental is True
    hard_failures = [c for r in r2.runs for c in r.checks if not c.passed and c.on_error == "FAIL"]
    assert hard_failures == []


def test_entity_resolution_against_ground_truth(built: tuple) -> None:  # type: ignore[type-arg]
    store, truth, _ = built
    cl = store.read(paths.ER_CLUSTERS).with_columns(
        pl.col("source_record_id").replace_strict(truth["record_entity"]).alias("truth")
    )

    def pairs(col: str) -> set[tuple[str, str]]:
        out: set[tuple[str, str]] = set()
        for _, g in cl.group_by(col):
            out |= set(combinations(sorted(g["source_record_id"].to_list()), 2))
        return out

    predicted, actual = pairs("entity_id"), pairs("truth")
    tp = len(predicted & actual)
    precision, recall = tp / len(predicted), tp / len(actual)
    assert precision > 0.85 and recall > 0.9, (precision, recall)


def test_monitoring_alerts_on_planted_typologies(built: tuple) -> None:  # type: ignore[type-arg]
    store, truth, _ = built
    alerts = store.read(paths.ALERTS_SCORED)
    triggered = {t for ids in alerts["trigger_txn_ids"].drop_nulls().to_list() for t in ids.split(",")}
    caught = [t["id"] for t in truth["typologies"] if set(t["transactions"]) & triggered]
    assert len(caught) / len(truth["typologies"]) >= 0.8
    report = dict(
        store.read(paths.MODEL_REPORT).filter(pl.col("section") == "summary").select("key", "value").iter_rows()
    )
    assert report["pr_auc_model"] > report["pr_auc_rules"]
    assert alerts.filter(pl.col("period") == calendar.CURRENT_PERIOD)["status"].unique().to_list() == ["NEW"]


def test_screening_finds_planted_watchlist_customers(built: tuple) -> None:  # type: ignore[type-arg]
    store, truth, _ = built
    hits = store.read(paths.SCREENING_HITS)
    clusters = dict(store.read(paths.ER_CLUSTERS).select("source_record_id", "entity_id").iter_rows())
    by_truth: dict[str, set[str]] = {}
    for record, ent in truth["record_entity"].items():
        by_truth.setdefault(ent, set()).add(clusters[record])
    for m in (m for m in truth["watchlist_true_matches"] if m["kind"] == "customer"):
        found = hits.filter(pl.col("uid") == m["uid"]).filter(pl.col("subject_id").is_in(sorted(by_truth[m["entity"]])))
        assert found["recommendation"].to_list() == ["LIKELY_MATCH"], m
    assert "LIKELY_MATCH" not in hits.filter(pl.col("dob_result") == "MISMATCH")["recommendation"].to_list()
    # a customer whose records carry a date of birth is never screened as if it were unknown
    known = store.read(paths.ONT_ENTITY).filter(pl.col("dob").is_not_null())["entity_id"]
    person_hits = hits.filter((pl.col("subject_kind") == "ENTITY") & (pl.col("entry_type") == "INDIVIDUAL"))
    assert person_hits.filter(pl.col("subject_id").is_in(known.implode()) & pl.col("subject_dob").is_null()).is_empty()


def test_ontology_datasets_link_and_mask(built: tuple) -> None:  # type: ignore[type-arg]
    store, truth, _ = built
    entity = store.read(paths.ONT_ENTITY)
    assert "tax_id" not in entity.columns and "device_ids" not in entity.columns
    assert entity["tax_id_masked"].drop_nulls().str.starts_with("•").all()
    entity_ids = set(entity["entity_id"])
    for path in (paths.ONT_ALERT, paths.ONT_ACCOUNT, paths.ONT_CASE, paths.ONT_SOURCE_RECORD):
        assert set(store.read(path)["entity_id"].drop_nulls()) <= entity_ids, path
    assert set(store.read(paths.ONT_TRANSACTION)["account_id"]) <= set(store.read(paths.ONT_ACCOUNT)["account_id"])
    cases = store.read(paths.ONT_CASE)
    evidence = store.read(paths.ONT_EVIDENCE)
    assert set(evidence["case_id"]) == set(cases["case_id"])  # every migrated case has evidence
    memo = store.read(paths.ONT_TRANSACTION).filter(pl.col("txn_id") == truth["injection_transaction"])["memo"][0]
    assert "AI REVIEWER" in memo  # the planted injection survives cleaning (the app must defend against it)


def test_generator_is_reproducible_across_processes(tmp_path: Path) -> None:
    """Same seed, same bytes, even when Python's string hashing (and so set order) differs per process."""
    import os

    outputs = []
    for hash_seed in ("1", "2"):
        out = tmp_path / f"raw-{hash_seed}"
        subprocess.run(  # noqa: S603 - fixed argv: this interpreter + repo script
            [
                sys.executable,
                str(REPO / "data/generators/generate.py"),
                "--out",
                str(out),
                "--people",
                "200",
                "--businesses",
                "30",
            ],
            check=True,
            capture_output=True,
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
        )
        outputs.append({p.name: p.read_bytes() for p in sorted(out.iterdir())})
    assert outputs[0].keys() == outputs[1].keys()
    assert [name for name in outputs[0] if outputs[0][name] != outputs[1][name]] == []
