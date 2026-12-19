"""Local implementation of the ``transforms.api`` surface used by lightweight transforms.

Mirrors (a subset of) the documented Foundry API:

* ``@transform.using(**io)`` lightweight transforms receiving ``LightweightInput`` / ``LightweightOutput``
  (``.with_resources(...)`` and ``.with_container(...)`` are accepted and recorded)
* ``@incremental(...)`` stacked on top of a transform
* ``Input``, ``Output``, ``Check`` and ``Pipeline`` with ``discover_transforms``

Spark-backed ``@transform`` / ``@transform_df`` are recognised so the same repository can be
imported, but they cannot be executed locally (there is no Spark runtime here).
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import Callable
from dataclasses import dataclass, field
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, overload

import polars as pl

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

    from transforms.expectations import Expectation


@dataclass
class Check:
    expectation: Expectation
    name: str
    on_error: Literal["FAIL", "WARN"] = "FAIL"
    description: str | None = None


def _as_checks(checks: Check | list[Check] | None) -> list[Check]:
    if checks is None:
        return []
    return [checks] if isinstance(checks, Check) else list(checks)


class Input:
    def __init__(
        self,
        alias: str | None = None,
        branch: str | None = None,
        description: str | None = None,
        stop_propagating: Any = None,
        stop_requiring: Any = None,
        checks: Check | list[Check] | None = None,
        failure_strategy: Any = None,
        transaction_limit: Any = None,
    ) -> None:
        if not alias:
            raise ValueError("Input requires a dataset path or RID alias")
        self.alias = alias
        self.branch = branch
        self.description = description
        self.checks = _as_checks(checks)


class Output:
    def __init__(
        self,
        alias: str | None = None,
        sever_permissions: bool = False,
        description: str | None = None,
        checks: Check | list[Check] | None = None,
    ) -> None:
        if not alias:
            raise ValueError("Output requires a dataset path or RID alias")
        self.alias = alias
        self.description = description
        self.checks = _as_checks(checks)


# --- runtime objects handed to compute functions --------------------------------------------------
class LightweightInput:
    def __init__(self, path: str, frame: pl.LazyFrame) -> None:
        self._path = path
        self._frame = frame

    @overload
    def polars(self, lazy: Literal[True]) -> pl.LazyFrame: ...
    @overload
    def polars(self, lazy: Literal[False] = ...) -> pl.DataFrame: ...
    def polars(self, lazy: bool = False) -> pl.DataFrame | pl.LazyFrame:
        return self._frame if lazy else self._frame.collect()

    def pandas(self) -> pd.DataFrame:
        return self._frame.collect().to_pandas()

    def dataframe(self) -> pd.DataFrame:
        return self.pandas()

    def arrow(self) -> pa.Table:
        return self._frame.collect().to_arrow()

    def path(self) -> str:
        return self._path


class LightweightOutput:
    def __init__(self, path: str, default_mode: Literal["replace", "modify"]) -> None:
        self._path = path
        self.mode: Literal["replace", "modify"] = default_mode
        self.written: pl.DataFrame | None = None
        self.column_descriptions: dict[str, str] = {}

    def set_mode(self, mode: Literal["replace", "modify", "append"]) -> None:
        self.mode = "modify" if mode in ("modify", "append") else "replace"

    def write_table(self, df: Any, column_descriptions: dict[str, str] | None = None) -> None:
        if isinstance(df, pl.LazyFrame):
            df = df.collect()
        elif not isinstance(df, pl.DataFrame):
            df = pl.from_pandas(df) if hasattr(df, "to_numpy") else pl.from_arrow(df)
        self.written = df
        self.column_descriptions = column_descriptions or {}

    def write_pandas(self, df: pd.DataFrame, **_: Any) -> None:
        self.write_table(df)

    def write_dataframe(self, df: Any, **_: Any) -> None:
        self.write_table(df)

    def path(self) -> str:
        return self._path


@dataclass
class LightweightContext:
    is_incremental: bool = False
    auth_header: str = "Bearer local"
    aborted: bool = False

    def abort_job(self) -> None:
        self.aborted = True


# --- transform definitions -----------------------------------------------------------------------
@dataclass
class IncrementalOptions:
    require_incremental: bool = False
    semantic_version: int = 1
    snapshot_inputs: list[str] = field(default_factory=list)


@dataclass
class Transform:
    compute: Callable[..., Any]
    inputs: dict[str, Input]
    outputs: dict[str, Output]
    kind: Literal["lightweight", "spark", "spark_df", "pandas"]
    resources: dict[str, Any] = field(default_factory=dict)
    incremental: IncrementalOptions | None = None

    @property
    def name(self) -> str:
        return f"{self.compute.__module__}.{self.compute.__qualname__}"

    @property
    def wants_ctx(self) -> bool:
        params = list(inspect.signature(self.compute).parameters)
        return bool(params) and params[0] == "ctx"

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.compute(*args, **kwargs)


def _split_io(specs: dict[str, Any]) -> tuple[dict[str, Input], dict[str, Output]]:
    inputs = {k: v for k, v in specs.items() if isinstance(v, Input)}
    outputs = {k: v for k, v in specs.items() if isinstance(v, Output)}
    unknown = set(specs) - set(inputs) - set(outputs)
    if unknown:
        raise TypeError(f"Unsupported transform parameters: {sorted(unknown)}")
    return inputs, outputs


class _UsingDecorator:
    def __init__(self, specs: dict[str, Any]) -> None:
        self._specs = specs
        self._resources: dict[str, Any] = {}

    def with_resources(self, **resources: Any) -> _UsingDecorator:
        self._resources.update(resources)
        return self

    def with_container(self, **container: Any) -> _UsingDecorator:
        self._resources.update({"container": container})
        return self

    def __call__(self, fn: Callable[..., Any]) -> Transform:
        inputs, outputs = _split_io(self._specs)
        return Transform(fn, inputs, outputs, kind="lightweight", resources=self._resources)


class transform:
    """``@transform(...)`` (Spark) and ``@transform.using(...)`` (lightweight) decorators."""

    def __init__(self, **specs: Any) -> None:
        self._specs = specs

    def __call__(self, fn: Callable[..., Any]) -> Transform:
        inputs, outputs = _split_io(self._specs)
        return Transform(fn, inputs, outputs, kind="spark")

    @classmethod
    def using(cls, **specs: Any) -> _UsingDecorator:
        return _UsingDecorator(specs)


def transform_df(output: Output, **inputs: Input) -> Callable[[Callable[..., Any]], Transform]:
    def deco(fn: Callable[..., Any]) -> Transform:
        return Transform(fn, dict(inputs), {"output": output}, kind="spark_df")

    return deco


def transform_pandas(output: Output, **inputs: Input) -> Callable[[Callable[..., Any]], Transform]:
    def deco(fn: Callable[..., Any]) -> Transform:
        return Transform(fn, dict(inputs), {"output": output}, kind="pandas")

    return deco


def incremental(
    require_incremental: bool = False,
    semantic_version: int = 1,
    snapshot_inputs: list[str] | None = None,
    allow_retention: bool = False,
    allow_user_deletes: bool = False,
    strict_append: bool = False,
    v2_semantics: bool = False,
) -> Callable[[Transform], Transform]:
    def deco(t: Transform) -> Transform:
        if not isinstance(t, Transform):
            raise TypeError("@incremental must be stacked on top of a transform decorator")
        t.incremental = IncrementalOptions(require_incremental, semantic_version, list(snapshot_inputs or []))
        return t

    return deco


class Pipeline:
    def __init__(self) -> None:
        self._transforms: list[Transform] = []

    @property
    def transforms(self) -> list[Transform]:
        return list(self._transforms)

    def add_transforms(self, *transforms: Transform) -> None:
        outputs = {o.alias for t in self._transforms for o in t.outputs.values()}
        for t in transforms:
            for o in t.outputs.values():
                if o.alias in outputs:
                    raise ValueError(f"Dataset {o.alias} is produced by more than one transform")
                outputs.add(o.alias)
            self._transforms.append(t)

    def discover_transforms(self, *modules: ModuleType) -> None:
        found: list[Transform] = []
        for module in modules:
            mods = [module]
            if hasattr(module, "__path__"):
                for info in pkgutil.walk_packages(module.__path__, module.__name__ + "."):
                    mods.append(importlib.import_module(info.name))
            for mod in mods:
                for _, obj in inspect.getmembers(mod, lambda o: isinstance(o, Transform)):
                    if obj.compute.__module__ == mod.__name__ and obj not in found:
                        found.append(obj)
        self.add_transforms(*found)
