from __future__ import annotations

import pytest

from app.core.config import get_settings
from tests.integration.conftest import API, login, search

pytestmark = pytest.mark.integration


async def test_auth_required_and_token_tampering_rejected(client):
    assert (await client.post(f"{API}/objects/Alert/search", json={})).status_code == 401
    headers = await login(client, "analyst")
    token = headers["Authorization"].split()[1]
    forged = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
    me = (await client.get("/api/auth/me", headers=headers)).json()
    assert me["groups"] == ["analyst", "investigator"]


async def test_metadata_lists_types_actions_functions(client):
    h = await login(client, "analyst")
    meta = (await client.get(API, headers=h)).json()
    assert {o["apiName"] for o in meta["objectTypes"]} >= {"Entity", "Alert", "Case", "Evidence", "MatchCandidate"}
    assert {"escalateAlert", "fileSar", "reviewMatchCandidate"} <= {a["apiName"] for a in meta["actionTypes"]}
    assert {f["apiName"] for f in meta["functions"]} >= {
        "entityRiskSummary",
        "entityNetwork",
        "caseTimeline",
        "sarDeadline",
        "validateSarNarrative",
    }


async def test_search_filter_order_select_and_paging(client):
    h = await login(client, "analyst")
    body = {
        "where": {"status": "CLOSED"},
        "orderBy": {"modelScore": "desc"},
        "pageSize": 5,
        "select": ["alertId", "status", "modelScore"],
    }
    first = (await client.post(f"{API}/objects/Alert/search", json=body, headers=h)).json()
    assert len(first["data"]) == 5 and first["totalCount"] > 5
    scores = [o["modelScore"] for o in first["data"]]
    assert scores == sorted(scores, reverse=True)
    assert set(first["data"][0]) == {"$apiName", "$primaryKey", "$title", "alertId", "status", "modelScore"}
    second = (
        await client.post(f"{API}/objects/Alert/search", json={**body, "pageToken": first["nextPageToken"]}, headers=h)
    ).json()
    assert not {o["alertId"] for o in first["data"]} & {o["alertId"] for o in second["data"]}


async def test_search_rejects_unknown_property_and_type(client):
    h = await login(client, "analyst")
    r = await client.post(f"{API}/objects/Alert/search", json={"where": {"bogus": 1}}, headers=h)
    assert r.status_code == 400 and r.json()["errorCode"] == "INVALID_ARGUMENT"
    assert (await client.post(f"{API}/objects/Spaceship/search", json={}, headers=h)).status_code == 404


async def test_aggregate_matches_search_counts(client):
    h = await login(client, "analyst")
    agg = (await client.post(f"{API}/objects/Alert/aggregate", json={"groupBy": ["status"]}, headers=h)).json()["data"]
    counts = {g["group"]["status"]: g["$count"] for g in agg}
    total = (await client.post(f"{API}/objects/Alert/search", json={"pageSize": 1}, headers=h)).json()["totalCount"]
    assert sum(counts.values()) == total
    new = (
        await client.post(f"{API}/objects/Alert/search", json={"where": {"status": "NEW"}, "pageSize": 1}, headers=h)
    ).json()
    assert counts["NEW"] == new["totalCount"] > 0


async def test_links_both_directions(client):
    h = await login(client, "analyst")
    alert = (await search(client, h, "Alert", {"status": "NEW"}))[0]
    entity = (await client.get(f"{API}/objects/Alert/{alert['alertId']}/links/entity", headers=h)).json()
    assert entity["data"][0]["entityId"] == alert["entityId"]
    back = (await client.get(f"{API}/objects/Entity/{alert['entityId']}/links/alerts?pageSize=100", headers=h)).json()
    assert alert["alertId"] in {a["alertId"] for a in back["data"]}
    records = (await client.get(f"{API}/objects/Entity/{alert['entityId']}/links/sourceRecords", headers=h)).json()[
        "data"
    ]
    assert records and all(r["entityId"] == alert["entityId"] for r in records)


async def test_sensitive_identifiers_are_masked(client):
    h = await login(client, "analyst")
    entity = (await search(client, h, "Entity", {"taxIdMasked": {"$isNull": False}}))[0]
    assert entity["taxIdMasked"].startswith("•") and "taxId" not in entity and "deviceIds" not in entity


async def test_functions(client):
    h = await login(client, "analyst")

    async def call(name, **params):
        r = await client.post(f"{API}/functions/{name}/execute", json={"parameters": params}, headers=h)
        assert r.status_code == 200, r.text
        return r.json()["value"]

    alert = (await search(client, h, "Alert", {"status": "NEW"}, orderBy={"modelScore": "desc"}))[0]
    summary = await call("entityRiskSummary", entityId=alert["entityId"])
    assert alert["alertId"] in {a["alertId"] for a in summary["alerts"]}
    assert {p["period"] for p in summary["activityByPeriod"]} <= set(range(6))
    net = await call("entityNetwork", entityId=alert["entityId"], hops=2)
    ids = {n["id"] for n in net["nodes"]}
    assert alert["entityId"] in ids and all(e["sourceId"] in ids and e["targetId"] in ids for e in net["edges"])
    assert next(n for n in net["nodes"] if n["id"] == alert["entityId"])["focus"] is True
    case = (await search(client, h, "Case", {"status": "SAR_FILED"}))[0]  # migrated legacy case
    deadline = await call("sarDeadline", caseId=case["caseId"])
    assert deadline["status"] == "FILED"
    check = await call("validateSarNarrative", caseId=case["caseId"], narrative="Too short [E9].")
    assert check["valid"] is False and {"TOO_SHORT", "UNKNOWN_CITATION"} <= {i["code"] for i in check["issues"]}
    timeline = await call("caseTimeline", caseId=case["caseId"])
    assert timeline["events"]
    r = await client.post(
        f"{API}/functions/entityNetwork/execute",
        json={"parameters": {"entityId": alert["entityId"], "hops": 3}},
        headers=h,
    )
    assert r.status_code == 400


async def test_health_and_metrics(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    await client.get("/api/auth/personas")
    metrics = (await client.get("/metrics")).text
    assert "http_requests_total" in metrics and "/api/auth/personas" in metrics


async def test_pipeline_endpoints(client):
    h = await login(client, "analyst")
    # `make bench` writes its results next to the build reports; they must not be listed as a build
    bench = get_settings().dataset_root / "_reports" / "benchmarks.json"
    bench.write_text('{"generatedAt": "x"}')
    try:
        builds = (await client.get("/api/pipeline/builds", headers=h)).json()["data"]
    finally:
        bench.unlink()
    assert len(builds) >= 2 and all(b["status"] == "SUCCEEDED" and b["runs"] for b in builds)
    lineage = (await client.get("/api/pipeline/lineage", headers=h)).json()
    assert any(n["id"] == "/AmlInvestigations/ontology/alert" for n in lineage["nodes"])
    datasets = (await client.get("/api/pipeline/datasets", headers=h)).json()["data"]
    ledger = next(d for d in datasets if d["path"] == "/AmlInvestigations/raw/core_transactions")
    assert ledger["transactions"] == 2  # two sync batches
    report = (await client.get("/api/pipeline/model-report", headers=h)).json()
    assert report["summary"]["pr_auc_model"] > report["summary"]["pr_auc_rules"]
    assert report["importance"] and report["prCurveModel"]
    er = (await client.get("/api/pipeline/er-model", headers=h)).json()["data"]
    assert er and {"comparison", "m_probability", "u_probability"} <= set(er[0])


async def test_sar_status(client):
    h = await login(client, "analyst")
    status = (await client.get("/api/sar/status", headers=h)).json()
    assert status["mode"] == "replay" and status["businessDate"] == "2026-12-19" and len(status["promptVersion"]) == 12
