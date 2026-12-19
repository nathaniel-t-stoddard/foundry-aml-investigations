"""Build orchestration: dependency graph, incremental resolution, checks and build reports."""

from __future__ import annotations

import importlib
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from graphlib import CycleError, TopologicalSorter
from typing import Any

import polars as pl
import structlog

from foundry_local.store import DatasetStore
from transforms.api import (
    Check,
    LightweightContext,
    LightweightInput,
    LightweightOutput,
    Pipeline,
    Transform,
)

log = structlog.get_logger("foundry_local")


class BuildError(RuntimeError):
    pass


@dataclass
class CheckOutcome:
    name: str
    target: str
    on_error: str
    passed: bool
    message: str


@dataclass
class TransformRun:
    transform: str
    outputs: list[str]
    status: str
    incremental: bool
    rows_in: int
    rows_out: int
    duration_ms: float
    checks: list[CheckOutcome] = field(default_factory=list)
    error: str | None = None


@dataclass
class BuildReport:
    build_id: str
    started_at: str
    finished_at: str = ""
    status: str = "RUNNING"
    runs: list[TransformRun] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)


def load_pipeline(ref: str) -> Pipeline:
    """Load ``package.module:attribute`` and return the Pipeline it names."""
    module_name, _, attr = ref.partition(":")
    module = importlib.import_module(module_name)
    pipeline = getattr(module, attr or "my_pipeline")
    if not isinstance(pipeline, Pipeline):
        raise TypeError(f"{ref} is not a transforms.api.Pipeline")
    return pipeline


def execution_order(transforms: list[Transform]) -> list[Transform]:
    producers = {o.alias: t for t in transforms for o in t.outputs.values()}
    graph: dict[str, set[str]] = {}
    for t in transforms:
        deps = {producers[i.alias].name for i in t.inputs.values() if i.alias in producers}
        graph[t.name] = deps
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as exc:  # pragma: no cover - defensive
        raise BuildError(f"Cycle in pipeline: {exc.args[1]}") from exc
    by_name = {t.name: t for t in transforms}
    return [by_name[n] for n in order]


def lineage(pipeline: Pipeline) -> dict[str, Any]:
    """Dataset/transform graph for UIs (dataset → transform → dataset)."""
    nodes: dict[str, dict[str, str]] = {}
    edges: list[dict[str, str]] = []
    for t in pipeline.transforms:
        nodes[t.name] = {"id": t.name, "kind": "transform", "label": t.compute.__name__}
        for i in t.inputs.values():
            nodes.setdefault(i.alias, {"id": i.alias, "kind": "dataset", "label": i.alias})
            edges.append({"source": i.alias, "target": t.name})
        for o in t.outputs.values():
            nodes.setdefault(o.alias, {"id": o.alias, "kind": "dataset", "label": o.alias})
            edges.append({"source": t.name, "target": o.alias})
    return {"nodes": list(nodes.values()), "edges": edges}


class Builder:
    def __init__(self, store: DatasetStore) -> None:
        self.store = store
        self.state_dir = store.root / "_builds"
        self.reports_dir = store.root / "_reports"
        self.state_dir.mkdir(exist_ok=True)
        self.reports_dir.mkdir(exist_ok=True)

    # -- incremental state ---------------------------------------------------------------------
    def _state_path(self, t: Transform) -> Any:
        return self.state_dir / f"{t.name}.json"

    def _load_state(self, t: Transform) -> dict[str, Any] | None:
        p = self._state_path(t)
        return json.loads(p.read_text()) if p.exists() else None

    def _save_state(self, t: Transform, input_txns: dict[str, int]) -> None:
        version = t.incremental.semantic_version if t.incremental else None
        self._state_path(t).write_text(json.dumps({"semantic_version": version, "inputs": input_txns}, indent=2))

    def _resolve_incremental(self, t: Transform, force_full: bool) -> tuple[bool, dict[str, int | None]]:
        """Return (is_incremental, {input_name: since_txn or None for full read})."""
        full: dict[str, int | None] = {name: None for name in t.inputs}
        if t.incremental is None or force_full:
            return False, full
        state = self._load_state(t)
        reason = None
        if state is None:
            reason = "no previous build"
        elif state.get("semantic_version") != t.incremental.semantic_version:
            reason = "semantic version changed"
        if reason is None and state is not None:
            since: dict[str, int | None] = {}
            for name, inp in t.inputs.items():
                last = state["inputs"].get(inp.alias)
                if name in t.incremental.snapshot_inputs:
                    since[name] = None
                elif last is None or self.store.has_snapshot_after(inp.alias, last):
                    reason = f"input {inp.alias} was replaced (new SNAPSHOT)"
                    break
                else:
                    since[name] = last
            if reason is None:
                return True, since
        if t.incremental.require_incremental:
            raise BuildError(f"{t.name} requires incremental but must run as snapshot: {reason}")
        log.info("incremental_fallback", transform=t.name, reason=reason)
        return False, full

    # -- checks --------------------------------------------------------------------------------
    @staticmethod
    def _run_checks(checks: list[Check], df: pl.DataFrame, target: str) -> list[CheckOutcome]:
        outcomes = []
        for check in checks:
            result = check.expectation.evaluate(df)
            outcomes.append(CheckOutcome(check.name, target, check.on_error, result.passed, result.message))
        return outcomes

    # -- execution -----------------------------------------------------------------------------
    def run_transform(self, t: Transform, force_full: bool = False) -> TransformRun:
        if t.kind != "lightweight":
            raise BuildError(f"{t.name} is a Spark transform ({t.kind}); only lightweight transforms run locally")
        started = time.perf_counter()
        is_inc, since = self._resolve_incremental(t, force_full)
        input_txns = {inp.alias: self.store.latest_txn_id(inp.alias) for inp in t.inputs.values()}
        checks: list[CheckOutcome] = []
        rows_in = 0
        kwargs: dict[str, Any] = {}
        for name, inp in t.inputs.items():
            frame = self.store.scan(inp.alias, since_txn=since[name])
            if inp.checks:
                df_in = frame.collect()
                checks += self._run_checks(inp.checks, df_in, inp.alias)
                frame = df_in.lazy()
            rows_in += frame.select(pl.len()).collect().item()
            kwargs[name] = LightweightInput(inp.alias, frame)
        outputs = {name: LightweightOutput(o.alias, "modify" if is_inc else "replace") for name, o in t.outputs.items()}
        kwargs.update(outputs)
        ctx = LightweightContext(is_incremental=is_inc)
        try:
            t.compute(ctx, **kwargs) if t.wants_ctx else t.compute(**kwargs)
        except Exception as exc:
            return TransformRun(
                t.name,
                [o.alias for o in t.outputs.values()],
                "FAILED",
                is_inc,
                rows_in,
                0,
                (time.perf_counter() - started) * 1000,
                checks,
                repr(exc),
            )
        rows_out = 0
        pending: list[tuple[str, pl.DataFrame, LightweightOutput]] = []
        for name, out in outputs.items():
            if out.written is None:
                raise BuildError(f"{t.name} did not write output {name!r}")
            checks += self._run_checks(t.outputs[name].checks, out.written, out.path())
            pending.append((name, out.written, out))
            rows_out += out.written.height
        failed = [c for c in checks if not c.passed and c.on_error == "FAIL"]
        status = "SUCCEEDED"
        error = None
        if ctx.aborted:
            status = "ABORTED"
        elif failed:
            status, error = "FAILED", "; ".join(f"{c.name}: {c.message}" for c in failed)
        else:
            for _, df, out in pending:
                self.store.write(out.path(), df, mode=out.mode)
            self._save_state(t, input_txns)
        run = TransformRun(
            t.name,
            [o.alias for o in t.outputs.values()],
            status,
            is_inc,
            rows_in,
            rows_out,
            round((time.perf_counter() - started) * 1000, 2),
            checks,
            error,
        )
        log.info(
            "transform_finished",
            transform=t.name,
            status=status,
            incremental=is_inc,
            rows_in=rows_in,
            rows_out=rows_out,
            ms=run.duration_ms,
        )
        return run

    def build(self, pipeline: Pipeline, select: set[str] | None = None, force_full: bool = False) -> BuildReport:
        now = datetime.now(UTC)
        report = BuildReport(build_id=now.strftime("%Y%m%dT%H%M%S%f"), started_at=now.isoformat())
        failed_outputs: set[str] = set()
        for t in execution_order(pipeline.transforms):
            if select and t.compute.__name__ not in select and t.name not in select:
                continue
            upstream_failed = [i.alias for i in t.inputs.values() if i.alias in failed_outputs]
            if upstream_failed:
                report.runs.append(
                    TransformRun(
                        t.name,
                        [o.alias for o in t.outputs.values()],
                        "SKIPPED",
                        False,
                        0,
                        0,
                        0.0,
                        error=f"upstream failed: {upstream_failed}",
                    )
                )
                failed_outputs.update(o.alias for o in t.outputs.values())
                continue
            run = self.run_transform(t, force_full=force_full)
            report.runs.append(run)
            if run.status != "SUCCEEDED":
                failed_outputs.update(run.outputs)
        report.status = "FAILED" if failed_outputs else "SUCCEEDED"
        report.finished_at = datetime.now(UTC).isoformat()
        (self.reports_dir / f"{report.build_id}.json").write_text(report.to_json())
        (self.reports_dir / "latest.json").write_text(report.to_json())
        (self.store.root / "_lineage.json").write_text(json.dumps(lineage(pipeline), indent=2))
        return report
