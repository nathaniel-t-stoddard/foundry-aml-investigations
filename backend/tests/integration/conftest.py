"""Integration fixtures: a throwaway Postgres database indexed from a freshly built pipeline.

Requires Postgres (``docker compose up -d db``); tests are skipped when it is unreachable.
``TEST_DATABASE_ADMIN_URL`` points at a database used only to create/drop ``aml_test``.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql+asyncpg://aml:aml@localhost:5402/aml")
TEST_DB = "aml_test"
TEST_URL = ADMIN_URL.rsplit("/", 1)[0] + f"/{TEST_DB}"


async def _recreate_db() -> bool:
    engine = create_async_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
            await conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
        return True
    except OSError:
        return False
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not asyncio.run(_recreate_db()):
        pytest.skip("Postgres not reachable; run `docker compose up -d db`")
    tmp = tmp_path_factory.mktemp("world")
    os.environ.update(
        DATABASE_URL=TEST_URL,
        DATASET_ROOT=str(tmp / "foundry"),
        LLM_MODE="replay",
        LLM_FIXTURES_DIR=str(tmp / "fixtures"),
        RATE_LIMIT_PER_MINUTE="100000",
        ENVIRONMENT="test",
    )
    from app.core.config import get_settings
    from app.db.session import get_engine, get_sessionmaker
    from app.ontology.registry import get_ontology

    for cached in (get_settings, get_engine, get_sessionmaker, get_ontology):
        cached.cache_clear()
    from app.pipeline_local import build_world
    from app.seed import run_migrations

    _, reports = build_world(tmp / "raw", tmp / "foundry", people=500, businesses=70, seed=11)
    assert all(r.status == "SUCCEEDED" for r in reports)
    run_migrations()
    return tmp


@pytest.fixture(scope="session")
def truth(world: Path) -> dict:
    import json

    data: dict = json.loads((world / "raw" / "ground_truth.json").read_text())
    return data


_indexed = False


@pytest.fixture
async def fresh(world: Path) -> AsyncIterator[None]:
    """Restore the indexed objects and clear the action log so each mutating test starts from the build.

    The first use indexes the pipeline's datasets and keeps a copy of the table; later uses restore that
    copy inside Postgres, which is much faster than re-reading Parquet.
    """
    global _indexed
    from app.db.session import get_sessionmaker
    from app.ontology.registry import get_ontology
    from app.seed import ensure_indexes, index_objects
    from foundry_local.store import DatasetStore

    if not _indexed:
        await ensure_indexes(get_ontology())
        await index_objects(get_ontology(), DatasetStore(world / "foundry"), reset=True)
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(text("DROP TABLE IF EXISTS ontology_objects_snapshot"))
            await session.execute(text("CREATE TABLE ontology_objects_snapshot AS TABLE ontology_objects"))
        _indexed = True
    else:
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(text("TRUNCATE ontology_objects, action_log"))
            await session.execute(text("INSERT INTO ontology_objects SELECT * FROM ontology_objects_snapshot"))
    yield


@pytest.fixture
async def app(fresh: None):
    from app.main import build_drafter, create_app

    application = create_app()
    application.state.drafter = build_drafter()  # replay mode with no fixtures: template fallback
    return application


@pytest.fixture
async def client(app) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(client: httpx.AsyncClient, persona: str) -> dict[str, str]:
    r = await client.post("/api/auth/token", json={"persona": persona})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['accessToken']}"}


API = "/api/v2/ontology"


async def search(client: httpx.AsyncClient, h: dict[str, str], object_type: str, where: dict, **extra) -> list[dict]:
    r = await client.post(
        f"{API}/objects/{object_type}/search", json={"where": where, "pageSize": 100, **extra}, headers=h
    )
    assert r.status_code == 200, r.text
    data: list[dict] = r.json()["data"]
    return data


async def get(client: httpx.AsyncClient, h: dict[str, str], object_type: str, pk: str) -> dict:
    r = await client.get(f"{API}/objects/{object_type}/{pk}", headers=h)
    assert r.status_code == 200, r.text
    obj: dict = r.json()
    return obj


async def apply(client: httpx.AsyncClient, h: dict[str, str], action: str, params: dict, **options) -> httpx.Response:
    return await client.post(f"{API}/actions/{action}/apply", json={"parameters": params, **options}, headers=h)
