"""HTTP-level protections: rate limiting, CORS on every response, security headers."""

from pathlib import Path

import httpx
import pytest

ORIGIN = {"Origin": "http://localhost:3102"}


@pytest.fixture
def limited_app(world: Path, monkeypatch: pytest.MonkeyPatch):
    from app.core.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    yield create_app()
    monkeypatch.undo()
    get_settings.cache_clear()


async def test_preflights_are_not_rate_limited_and_429_keeps_cors(limited_app) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=limited_app), base_url="http://test") as c:
        for _ in range(10):
            r = await c.options("/api/auth/personas", headers={**ORIGIN, "Access-Control-Request-Method": "GET"})
            assert r.status_code == 200
            assert r.headers["access-control-allow-origin"] == ORIGIN["Origin"]
        for _ in range(3):
            assert (await c.get("/api/auth/personas", headers=ORIGIN)).status_code == 200
        r = await c.get("/api/auth/personas", headers=ORIGIN)
        assert r.status_code == 429
        assert r.json()["errorCode"] == "RATE_LIMITED"
        assert r.headers["access-control-allow-origin"] == ORIGIN["Origin"]
        assert 1 <= int(r.headers["retry-after"]) <= 61
        # Only /api/ is limited; health and metrics stay reachable for probes and scrapers.
        assert (await c.get("/metrics")).status_code == 200


async def test_unknown_origins_get_no_cors_grant(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/auth/personas", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


async def test_security_headers_present(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/auth/personas")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-request-id"]


async def test_health_reports_unreachable_database_as_503(app, monkeypatch) -> None:
    import app.main as main

    class Broken:
        async def __aenter__(self):
            raise ConnectionRefusedError("db down")

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(main, "get_sessionmaker", lambda: lambda: Broken())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/health")
    assert r.status_code == 503
    assert r.json() == {"status": "unavailable", "database": "unreachable"}
