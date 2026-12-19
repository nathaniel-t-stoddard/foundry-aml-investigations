"""Local end-to-end pipeline run: generate synthetic source extracts, ingest them the way the
source-system syncs would (the core ledger arrives in two batches), and build every transform.

    aml-pipeline --people 1500 --businesses 200 --seed 7    # used by `make data` and the compose job
    aml-pipeline --apply-review-decisions                   # writeback: app ER decisions -> rebuild

The second form is the Foundry writeback pattern: entity-resolution decisions made in the app
(reviewMatchCandidate edits on MatchCandidate objects) are exported to a writeback dataset, and the
next build of resolve_entities applies them. Re-index afterwards with `aml-seed`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import polars as pl

from aml_investigations import paths
from aml_investigations.pipeline import my_pipeline
from app.core.config import REPO_ROOT, get_settings
from foundry_local.cli import _read_file
from foundry_local.runner import Builder, BuildReport
from foundry_local.store import DatasetStore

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


def generate(raw_dir: Path, people: int, businesses: int, seed: int) -> dict[str, Any]:
    argv = [
        sys.executable,
        str(REPO_ROOT / "data/generators/generate.py"),
        "--out",
        str(raw_dir),
        "--people",
        str(people),
        "--businesses",
        str(businesses),
        "--seed",
        str(seed),
    ]
    subprocess.run(argv, check=True, capture_output=True)  # noqa: S603 - fixed argv: this interpreter + repo script
    truth: dict[str, Any] = json.loads((raw_dir / "ground_truth.json").read_text())
    return truth


def build_world(
    raw_dir: Path, root: Path, people: int = 1500, businesses: int = 200, seed: int = 7
) -> tuple[DatasetStore, list[BuildReport]]:
    generate(raw_dir, people, businesses, seed)
    store = DatasetStore(root)
    for name, dataset in SOURCES:
        store.write(dataset, _read_file(raw_dir / f"{name}.csv"))
    store.write(paths.WRITEBACK_ER_DECISIONS, pl.DataFrame(schema=WRITEBACK_SCHEMA))  # no app decisions yet
    builder = Builder(store)
    store.write(paths.RAW_CORE_TRANSACTIONS, _read_file(raw_dir / "core_transactions_batch1.csv"), mode="modify")
    first = builder.build(my_pipeline)
    store.write(paths.RAW_CORE_TRANSACTIONS, _read_file(raw_dir / "core_transactions_batch2.csv"), mode="modify")
    second = builder.build(my_pipeline)
    return store, [first, second]


async def decided_candidates() -> list[dict[str, Any]]:
    """MatchCandidate objects a reviewer has decided in the app (the edits to write back)."""
    from sqlalchemy import select

    from app.db.models import OntologyObject
    from app.db.session import get_sessionmaker

    async with get_sessionmaker()() as session:
        rows = (
            await session.scalars(
                select(OntologyObject)
                .where(OntologyObject.object_type == "MatchCandidate")
                # edited in the app (version > 1, like re-indexing uses); legacy steward decisions are already upstream
                .where((OntologyObject.version > 1) | (OntologyObject.source == "action"))
                .where(OntologyObject.properties["reviewedAt"].astext.is_not(None))
            )
        ).all()
    return [r.properties for r in rows]


def apply_review_decisions(root: Path, decided: list[dict[str, Any]]) -> BuildReport:
    """Export app ER decisions to the writeback dataset (a snapshot of all of them) and rebuild."""
    from datetime import datetime

    frame = pl.DataFrame(
        [
            {
                "record_a": c["recordL"],
                "record_b": c["recordR"],
                "decision": c["decision"],
                "decided_by": c["reviewedBy"],
                "decided_at": datetime.fromisoformat(str(c["reviewedAt"]).rstrip("Z")),
            }
            for c in decided
            if c.get("decision") in ("MATCH", "NO_MATCH")
        ],
        schema=WRITEBACK_SCHEMA,
    )
    store = DatasetStore(root)
    store.write(paths.WRITEBACK_ER_DECISIONS, frame)
    print(f"writeback: {frame.height} entity-resolution decision(s) exported")
    return Builder(store).build(my_pipeline)


def main() -> None:
    settings = get_settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--people", type=int, default=1500)
    ap.add_argument("--businesses", type=int, default=200)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--raw", type=Path, default=REPO_ROOT / "data/raw")
    ap.add_argument("--root", type=Path, default=settings.dataset_root)
    ap.add_argument("--apply-review-decisions", action="store_true", help="export app ER decisions and rebuild")
    args = ap.parse_args()
    if args.apply_review_decisions:
        import asyncio

        from app.db.session import get_engine

        async def _collect() -> list[dict[str, Any]]:
            try:
                return await decided_candidates()
            finally:
                await get_engine().dispose()

        report = apply_review_decisions(args.root, asyncio.run(_collect()))
        print(f"build {report.build_id}: {report.status} ({len(report.runs)} transforms)")
        sys.exit(0 if report.status == "SUCCEEDED" else 1)
    if any(args.root.glob("*")):
        sys.exit(f"{args.root} is not empty; remove it first (make clean) for a fresh build")
    _, reports = build_world(args.raw, args.root, args.people, args.businesses, args.seed)
    for report in reports:
        print(f"build {report.build_id}: {report.status} ({len(report.runs)} transforms)")
        if report.status != "SUCCEEDED":
            sys.exit(1)


if __name__ == "__main__":
    main()
