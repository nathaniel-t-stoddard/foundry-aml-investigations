"""Transactional, file-backed dataset store that mimics Foundry dataset semantics locally.

Each dataset is a directory of Parquet files plus a ``_meta.json`` transaction log:

* ``SNAPSHOT`` transactions replace the dataset view (Foundry "replace" write mode).
* ``APPEND`` transactions add files on top of the current view (Foundry "modify" write mode,
  and how Data Connection appends incremental syncs).

The *current view* of a dataset is the latest SNAPSHOT transaction plus every APPEND after it.
Incremental transforms read only the transactions committed since their last successful build.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import polars as pl

TxnType = Literal["SNAPSHOT", "APPEND"]
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9_\-. ]+$")


@dataclass(frozen=True)
class Transaction:
    id: int
    type: TxnType
    file: str
    rows: int
    committed_at: str


class DatasetNotFoundError(FileNotFoundError):
    pass


class DatasetStore:
    """Maps Foundry-style dataset paths (``/AmlInvestigations/raw/core_cif``) onto a local directory tree."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # -- paths -----------------------------------------------------------------------------------
    def dataset_dir(self, path: str) -> Path:
        segments = [s for s in path.strip("/").split("/") if s]
        if not segments or any(not _SAFE_SEGMENT.match(s) or s in {".", ".."} for s in segments):
            raise ValueError(f"Invalid dataset path: {path!r}")
        return self.root.joinpath(*segments)

    def _meta_path(self, path: str) -> Path:
        return self.dataset_dir(path) / "_meta.json"

    def exists(self, path: str) -> bool:
        return self._meta_path(path).exists()

    # -- transaction log -------------------------------------------------------------------------
    def transactions(self, path: str) -> list[Transaction]:
        meta = self._meta_path(path)
        if not meta.exists():
            return []
        raw = json.loads(meta.read_text())
        return [Transaction(**t) for t in raw["transactions"]]

    def latest_txn_id(self, path: str) -> int:
        txns = self.transactions(path)
        return txns[-1].id if txns else 0

    def _view(self, path: str) -> list[Transaction]:
        txns = self.transactions(path)
        last_snapshot = max((i for i, t in enumerate(txns) if t.type == "SNAPSHOT"), default=0)
        return txns[last_snapshot:]

    def has_snapshot_after(self, path: str, txn_id: int) -> bool:
        return any(t.type == "SNAPSHOT" and t.id > txn_id for t in self.transactions(path))

    # -- read / write ----------------------------------------------------------------------------
    def scan(self, path: str, since_txn: int | None = None) -> pl.LazyFrame:
        """Lazy view of the dataset; with ``since_txn`` only transactions newer than it."""
        if not self.exists(path):
            raise DatasetNotFoundError(f"Dataset {path} has not been built or ingested")
        txns = self._view(path)
        if since_txn is not None:
            txns = [t for t in txns if t.id > since_txn]
        files = [str(self.dataset_dir(path) / t.file) for t in txns if t.rows > 0]
        if not files:
            schema = self._schema(path)
            return pl.LazyFrame(schema=schema)
        return pl.scan_parquet(files)

    def read(self, path: str, since_txn: int | None = None) -> pl.DataFrame:
        return self.scan(path, since_txn).collect()

    def _schema(self, path: str) -> dict[str, pl.DataType]:
        txns = self.transactions(path)
        if not txns:
            return {}
        return dict(pl.read_parquet_schema(self.dataset_dir(path) / txns[-1].file))

    def write(self, path: str, df: pl.DataFrame, mode: Literal["replace", "modify"] = "replace") -> Transaction:
        ddir = self.dataset_dir(path)
        ddir.mkdir(parents=True, exist_ok=True)
        txns = self.transactions(path)
        if mode == "modify" and txns:
            existing = self._schema(path)
            if existing and dict(df.schema) != existing:
                raise ValueError(f"Schema mismatch appending to {path}: expected {existing}, got {dict(df.schema)}")
        txn_id = (txns[-1].id if txns else 0) + 1
        txn_type: TxnType = "APPEND" if (mode == "modify" and txns) else "SNAPSHOT"
        fname = f"txn-{txn_id:06d}.parquet"
        df.write_parquet(ddir / fname)
        txn = Transaction(
            id=txn_id,
            type=txn_type,
            file=fname,
            rows=df.height,
            committed_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        txns.append(txn)
        self._meta_path(path).write_text(
            json.dumps({"path": path, "transactions": [asdict(t) for t in txns]}, indent=2)
        )
        return txn

    def list_datasets(self) -> list[str]:
        out = []
        for meta in sorted(self.root.rglob("_meta.json")):
            rel = meta.parent.relative_to(self.root)
            if rel.parts and rel.parts[0].startswith("_"):
                continue
            out.append("/" + "/".join(rel.parts))
        return out
