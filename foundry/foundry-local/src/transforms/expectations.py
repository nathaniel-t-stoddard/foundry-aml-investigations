"""Subset of Foundry data expectations (``from transforms import expectations as E``).

Implemented: ``primary_key``, ``col(...).non_null / is_in / gt / gte / lt / lte / equals / matches``,
``schema().contains / equals``, ``group_by(...).is_unique``, ``count().gt / gte / lt / lte``,
``all`` and ``any``. Each expectation evaluates eagerly against a Polars DataFrame.
"""

from __future__ import annotations

import builtins
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import polars as pl

_TYPE_MAP: dict[str, tuple[type[pl.DataType], ...]] = {
    "string": (pl.String,),
    "long": (pl.Int64,),
    "integer": (pl.Int32, pl.Int64),
    "double": (pl.Float64, pl.Float32),
    "boolean": (pl.Boolean,),
    "date": (pl.Date,),
    "timestamp": (pl.Datetime,),
}


@dataclass(frozen=True)
class ExpectationResult:
    passed: bool
    message: str
    failing_rows: int = 0


class Expectation:
    def __init__(self, description: str, fn: Callable[[pl.DataFrame], ExpectationResult]) -> None:
        self.description = description
        self._fn = fn

    def evaluate(self, df: pl.DataFrame) -> ExpectationResult:
        return self._fn(df)

    def __repr__(self) -> str:
        return f"Expectation({self.description})"


def _row_predicate(description: str, column: str, predicate: Callable[[pl.Expr], pl.Expr]) -> Expectation:
    def fn(df: pl.DataFrame) -> ExpectationResult:
        if column not in df.columns:
            return ExpectationResult(False, f"column {column!r} missing")
        failing = df.filter(~predicate(pl.col(column)).fill_null(False)).height
        if failing:
            return ExpectationResult(False, f"{failing} row(s) violate {description}", failing)
        return ExpectationResult(True, "ok")

    return Expectation(description, fn)


class _ColumnBuilder:
    def __init__(self, name: str) -> None:
        self.name = name

    def non_null(self) -> Expectation:
        return _row_predicate(f"{self.name} is non-null", self.name, lambda c: c.is_not_null())

    def is_in(self, *values: Any) -> Expectation:
        allowed = list(values[0]) if len(values) == 1 and isinstance(values[0], list | tuple | set) else list(values)
        # nulls are not judged by is_in; pair with non_null() when required
        return _row_predicate(f"{self.name} in {allowed}", self.name, lambda c: c.is_in(allowed) | c.is_null())

    def gt(self, value: Any) -> Expectation:
        return _row_predicate(f"{self.name} > {value}", self.name, lambda c: (c > value) | c.is_null())

    def gte(self, value: Any) -> Expectation:
        return _row_predicate(f"{self.name} >= {value}", self.name, lambda c: (c >= value) | c.is_null())

    def lt(self, value: Any) -> Expectation:
        return _row_predicate(f"{self.name} < {value}", self.name, lambda c: (c < value) | c.is_null())

    def lte(self, value: Any) -> Expectation:
        return _row_predicate(f"{self.name} <= {value}", self.name, lambda c: (c <= value) | c.is_null())

    def equals(self, value: Any) -> Expectation:
        return _row_predicate(f"{self.name} == {value}", self.name, lambda c: c == value)

    def matches(self, pattern: str) -> Expectation:
        return _row_predicate(
            f"{self.name} matches {pattern}", self.name, lambda c: c.str.contains(pattern) | c.is_null()
        )


class _SchemaBuilder:
    @staticmethod
    def _check(expected: dict[str, str], df: pl.DataFrame, exact: bool) -> ExpectationResult:
        problems: list[str] = []
        for col_name, type_name in expected.items():
            if col_name not in df.columns:
                problems.append(f"missing {col_name}")
                continue
            allowed = _TYPE_MAP.get(type_name.lower())
            if allowed and not isinstance(df.schema[col_name], allowed):
                problems.append(f"{col_name} is {df.schema[col_name]}, expected {type_name}")
        if exact:
            extra = set(df.columns) - set(expected)
            if extra:
                problems.append(f"unexpected columns {sorted(extra)}")
        return ExpectationResult(not problems, "; ".join(problems) or "ok")

    def contains(self, expected: dict[str, str]) -> Expectation:
        return Expectation(f"schema contains {expected}", lambda df: self._check(expected, df, exact=False))

    def equals(self, expected: dict[str, str]) -> Expectation:
        return Expectation(f"schema equals {expected}", lambda df: self._check(expected, df, exact=True))


class _GroupByBuilder:
    def __init__(self, cols: tuple[str, ...]) -> None:
        self.cols = list(cols)

    def is_unique(self) -> Expectation:
        def fn(df: pl.DataFrame) -> ExpectationResult:
            missing = [c for c in self.cols if c not in df.columns]
            if missing:
                return ExpectationResult(False, f"columns missing: {missing}")
            dupes = df.height - df.select(self.cols).unique().height
            return ExpectationResult(dupes == 0, f"{dupes} duplicate key(s)" if dupes else "ok", dupes)

        return Expectation(f"{self.cols} unique", fn)


class _CountBuilder:
    def _cmp(self, op: str, value: int, test: Callable[[int], bool]) -> Expectation:
        return Expectation(
            f"row count {op} {value}",
            lambda df: ExpectationResult(test(df.height), f"row count is {df.height}"),
        )

    def gt(self, value: int) -> Expectation:
        return self._cmp(">", value, lambda n: n > value)

    def gte(self, value: int) -> Expectation:
        return self._cmp(">=", value, lambda n: n >= value)

    def lt(self, value: int) -> Expectation:
        return self._cmp("<", value, lambda n: n < value)

    def lte(self, value: int) -> Expectation:
        return self._cmp("<=", value, lambda n: n <= value)


def col(name: str) -> _ColumnBuilder:
    return _ColumnBuilder(name)


def schema() -> _SchemaBuilder:
    return _SchemaBuilder()


def group_by(*cols: str) -> _GroupByBuilder:
    return _GroupByBuilder(cols)


def count() -> _CountBuilder:
    return _CountBuilder()


def primary_key(*cols: str) -> Expectation:
    unique = group_by(*cols).is_unique()
    non_null = [col(c).non_null() for c in cols]
    return all(unique, *non_null)


def all(*expectations: Expectation) -> Expectation:
    def fn(df: pl.DataFrame) -> ExpectationResult:
        results = [e.evaluate(df) for e in expectations]
        failed = [r.message for r in results if not r.passed]
        return ExpectationResult(not failed, "; ".join(failed) or "ok", sum(r.failing_rows for r in results))

    return Expectation(" AND ".join(e.description for e in expectations), fn)


def any(*expectations: Expectation) -> Expectation:
    def fn(df: pl.DataFrame) -> ExpectationResult:
        results = [e.evaluate(df) for e in expectations]
        if builtins.any(r.passed for r in results):
            return ExpectationResult(True, "ok")
        return ExpectationResult(False, "none passed: " + "; ".join(r.message for r in results))

    return Expectation(" OR ".join(e.description for e in expectations), fn)
