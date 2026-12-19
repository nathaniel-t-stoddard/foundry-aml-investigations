"""``foundry-local`` command line: ingest raw files, build pipelines, inspect lineage and reports."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl

from foundry_local.runner import Builder, lineage, load_pipeline
from foundry_local.store import DatasetStore


def _read_file(path: Path) -> pl.DataFrame:
    if path.suffix == ".parquet":
        return pl.read_parquet(path)
    # Raw source extracts are ingested as all-string columns, like a Data Connection CSV sync:
    # typing and cleaning are the pipeline's job.
    return pl.read_csv(path, infer_schema=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="foundry-local", description=__doc__)
    parser.add_argument("--root", default="data/foundry", help="dataset store root (default: data/foundry)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    ing = sub.add_parser("ingest", help="ingest a CSV/Parquet extract into a raw dataset (Data Connection sync)")
    ing.add_argument("file", type=Path)
    ing.add_argument("dataset")
    ing.add_argument("--mode", choices=["snapshot", "append"], default="snapshot")

    b = sub.add_parser("build", help="build a pipeline")
    b.add_argument("--pipeline", required=True, help="module:attribute, e.g. aml_investigations.pipeline:my_pipeline")
    b.add_argument("--select", nargs="*", help="only these transforms (function names)")
    b.add_argument("--full", action="store_true", help="force snapshot (non-incremental) builds")

    lin = sub.add_parser("lineage", help="print the dataset/transform graph as JSON")
    lin.add_argument("--pipeline", required=True)

    sub.add_parser("datasets", help="list datasets in the store")

    args = parser.parse_args(argv)
    store = DatasetStore(args.root)

    if args.cmd == "ingest":
        df = _read_file(args.file)
        txn = store.write(args.dataset, df, mode="modify" if args.mode == "append" else "replace")
        print(f"{args.dataset}: committed {txn.type} transaction {txn.id} ({txn.rows} rows)")
        return 0
    if args.cmd == "build":
        report = Builder(store).build(
            load_pipeline(args.pipeline), select=set(args.select) if args.select else None, force_full=args.full
        )
        for run in report.runs:
            flag = "inc" if run.incremental else "full"
            print(
                f"{run.status:<10} {flag:<4} {run.rows_in:>9} -> {run.rows_out:>9} rows "
                f"{run.duration_ms:>8.1f} ms  {run.transform}"
            )
            for c in run.checks:
                if not c.passed:
                    print(f"    check {c.on_error} {c.name}: {c.message}")
            if run.error:
                print(f"    error: {run.error}")
        print(f"build {report.build_id}: {report.status}")
        return 0 if report.status == "SUCCEEDED" else 1
    if args.cmd == "lineage":
        print(json.dumps(lineage(load_pipeline(args.pipeline)), indent=2))
        return 0
    if args.cmd == "datasets":
        for path in store.list_datasets():
            print(f"{path}  (txn {store.latest_txn_id(path)}, rows {store.read(path).height})")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
