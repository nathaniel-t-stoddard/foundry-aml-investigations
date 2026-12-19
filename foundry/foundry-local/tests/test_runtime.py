from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from foundry_local.runner import Builder, BuildError, execution_order, lineage
from foundry_local.store import DatasetStore
from transforms import expectations as E
from transforms.api import Check, Input, Output, Pipeline, incremental, transform, transform_df


@pytest.fixture
def store(tmp_path: Path) -> DatasetStore:
    return DatasetStore(tmp_path)


# -- store ------------------------------------------------------------------------------------------
def test_snapshot_and_append_view(store: DatasetStore) -> None:
    store.write("/p/ds", pl.DataFrame({"a": [1, 2]}))
    store.write("/p/ds", pl.DataFrame({"a": [3]}), mode="modify")
    assert store.read("/p/ds")["a"].to_list() == [1, 2, 3]
    assert store.read("/p/ds", since_txn=1)["a"].to_list() == [3]
    store.write("/p/ds", pl.DataFrame({"a": [9]}))  # new snapshot replaces the view
    assert store.read("/p/ds")["a"].to_list() == [9]
    assert [t.type for t in store.transactions("/p/ds")] == ["SNAPSHOT", "APPEND", "SNAPSHOT"]
    assert store.has_snapshot_after("/p/ds", 2)


def test_append_schema_mismatch_rejected(store: DatasetStore) -> None:
    store.write("/p/ds", pl.DataFrame({"a": [1]}))
    with pytest.raises(ValueError, match="Schema mismatch"):
        store.write("/p/ds", pl.DataFrame({"b": ["x"]}), mode="modify")


@pytest.mark.parametrize("bad", ["", "/", "/../etc", "/a/../../b", "/a/b;rm"])
def test_path_traversal_rejected(store: DatasetStore, bad: str) -> None:
    with pytest.raises(ValueError):
        store.dataset_dir(bad)


# -- expectations -----------------------------------------------------------------------------------
def test_expectations() -> None:
    df = pl.DataFrame({"id": [1, 2, 2, None], "v": [1, -1, 3, 4], "s": ["a", "b", "z", "a"]})
    assert not E.primary_key("id").evaluate(df).passed
    assert E.primary_key("id").evaluate(df.head(2)).passed
    r = E.col("v").gt(0).evaluate(df)
    assert not r.passed and r.failing_rows == 1
    assert not E.col("s").is_in(["a", "b"]).evaluate(df).passed
    assert E.col("s").is_in("a", "b", "z").evaluate(df).passed
    assert E.schema().contains({"id": "long", "s": "string"}).evaluate(df).passed
    assert not E.schema().equals({"id": "long"}).evaluate(df).passed
    assert E.any(E.col("v").gt(100), E.count().gte(4)).evaluate(df).passed
    assert not E.all(E.col("v").gt(100), E.count().gte(4)).evaluate(df).passed


# -- runner -----------------------------------------------------------------------------------------
def _make_pipeline(version: int = 1, require: bool = False) -> Pipeline:
    @incremental(semantic_version=version, require_incremental=require)
    @transform.using(out=Output("/p/clean"), raw=Input("/p/raw"))
    def clean(ctx, raw, out):  # type: ignore[no-untyped-def]
        out.write_table(raw.polars().with_columns(pl.lit(ctx.is_incremental).alias("inc")))

    @transform.using(out=Output("/p/agg", checks=[Check(E.col("n").gte(0), "non-negative")]), clean=Input("/p/clean"))
    def agg(clean, out):  # type: ignore[no-untyped-def]
        out.write_table(clean.polars().select(pl.len().alias("n")))

    p = Pipeline()
    p.add_transforms(agg, clean)
    return p


def test_incremental_build_processes_only_new_transactions(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [1, 2]}))
    p = _make_pipeline()
    b = Builder(store)
    first = b.build(p)
    assert first.status == "SUCCEEDED" and not first.runs[0].incremental
    store.write("/p/raw", pl.DataFrame({"x": [3]}), mode="modify")
    second = b.build(p)
    clean_run = next(r for r in second.runs if r.transform.endswith("clean"))
    assert clean_run.incremental and clean_run.rows_in == 1
    out = store.read("/p/clean")
    assert out["x"].to_list() == [1, 2, 3] and out["inc"].to_list() == [False, False, True]
    assert store.read("/p/agg")["n"].item() == 3


def test_semantic_version_bump_and_snapshot_force_full(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [1]}))
    b = Builder(store)
    b.build(_make_pipeline(1))
    store.write("/p/raw", pl.DataFrame({"x": [2]}), mode="modify")
    report = b.build(_make_pipeline(2))
    assert not report.runs[0].incremental and store.read("/p/clean").height == 2
    store.write("/p/raw", pl.DataFrame({"x": [7]}))  # upstream replaced
    report = b.build(_make_pipeline(2))
    assert not report.runs[0].incremental and store.read("/p/clean")["x"].to_list() == [7]


def test_require_incremental_raises_on_fallback(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [1]}))
    with pytest.raises(BuildError, match="requires incremental"):
        Builder(store).build(_make_pipeline(require=True))


def test_failed_check_blocks_write_and_skips_downstream(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [1, 1]}))

    @transform.using(out=Output("/p/clean", checks=[Check(E.primary_key("x"), "pk")]), raw=Input("/p/raw"))
    def clean(raw, out):  # type: ignore[no-untyped-def]
        out.write_table(raw.polars())

    @transform.using(out=Output("/p/agg"), clean=Input("/p/clean"))
    def agg(clean, out):  # type: ignore[no-untyped-def]
        out.write_table(clean.polars())

    p = Pipeline()
    p.add_transforms(clean, agg)
    report = Builder(store).build(p)
    assert report.status == "FAILED"
    assert [r.status for r in report.runs] == ["FAILED", "SKIPPED"]
    assert not store.exists("/p/clean")


def test_warn_check_still_writes(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [-1]}))

    @transform.using(out=Output("/p/o", checks=[Check(E.col("x").gte(0), "nn", on_error="WARN")]), raw=Input("/p/raw"))
    def t(raw, out):  # type: ignore[no-untyped-def]
        out.write_table(raw.polars())

    p = Pipeline()
    p.add_transforms(t)
    report = Builder(store).build(p)
    assert report.status == "SUCCEEDED" and store.exists("/p/o")
    assert report.runs[0].checks[0].passed is False


def test_execution_order_and_lineage() -> None:
    p = _make_pipeline()
    order = [t.compute.__name__ for t in execution_order(p.transforms)]
    assert order == ["clean", "agg"]
    g = lineage(p)
    assert {"source": "/p/raw", "target": p.transforms[1].name} in g["edges"]


def test_duplicate_output_rejected() -> None:
    @transform.using(out=Output("/p/x"), a=Input("/p/a"))
    def one(a, out):  # type: ignore[no-untyped-def]
        ...

    @transform.using(out=Output("/p/x"), b=Input("/p/b"))
    def two(b, out):  # type: ignore[no-untyped-def]
        ...

    p = Pipeline()
    with pytest.raises(ValueError, match="more than one"):
        p.add_transforms(one, two)


def test_spark_transforms_are_recognised_but_not_run(store: DatasetStore) -> None:
    store.write("/p/raw", pl.DataFrame({"x": [1]}))

    @transform_df(Output("/p/out"), raw=Input("/p/raw"))
    def spark(raw):  # type: ignore[no-untyped-def]
        return raw

    with pytest.raises(BuildError, match="Spark"):
        Builder(store).run_transform(spark)
