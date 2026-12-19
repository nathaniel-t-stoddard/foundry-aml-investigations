"""Action semantics end to end: validation, permissions, atomic edits, the SAR lifecycle, audit."""

from __future__ import annotations

import pytest

from tests.integration.conftest import API, apply, get, login, search

pytestmark = pytest.mark.integration

NOTE = "Out of pattern for this customer; needs a full review of the account activity."


async def _open_alert(client, h, rank: int = 0) -> dict:
    alerts = await search(client, h, "Alert", {"status": "NEW"}, orderBy={"modelScore": "desc"})
    return alerts[rank]


async def _escalate(client, h, alert) -> dict:
    r = await apply(client, h, "escalateAlert", {"alert": alert["alertId"], "note": NOTE})
    assert r.status_code == 200, r.text
    result: dict = r.json()["result"]
    return result


async def test_escalation_opens_a_case_with_evidence_and_updates_counts(client):
    h = await login(client, "analyst")
    alert = await _open_alert(client, h)
    entity_before = await get(client, h, "Entity", alert["entityId"])
    result = await _escalate(client, h, alert)
    assert result["createdCase"] is True

    case = await get(client, h, "Case", result["caseId"])
    assert case["status"] == "OPEN" and case["origin"] == "APP"
    assert case["entityId"] == alert["entityId"] and case["alertIds"] == alert["alertId"]
    assert case["assignee"] is None  # analysts escalate; a senior investigator picks the case up
    evidence = await search(client, h, "Evidence", {"caseId": case["caseId"]}, orderBy={"seq": "asc"})
    kinds = [e["kind"] for e in evidence]
    assert kinds[0] == "ENTITY" and kinds[1] == "ALERT" and kinds[-1] == "NOTE"
    assert kinds.count("TRANSACTION") == min(alert["triggerTxnCount"], 25)
    assert [e["seq"] for e in evidence] == list(range(1, len(evidence) + 1))
    txn_total = sum(e["amount"] for e in evidence if e["kind"] == "TRANSACTION")
    assert case["suspiciousAmount"] == pytest.approx(txn_total, abs=0.01)

    assert (await get(client, h, "Alert", alert["alertId"]))["status"] == "ESCALATED"
    entity_after = await get(client, h, "Entity", alert["entityId"])
    assert entity_after["openAlertCount"] == entity_before["openAlertCount"] - 1

    # a closed alert cannot be escalated again
    r = await apply(client, h, "escalateAlert", {"alert": alert["alertId"], "note": NOTE})
    assert r.status_code == 422
    assert any(
        c["condition"] == "alertIsOpen" and c["result"] == "INVALID"
        for c in r.json()["validation"]["submissionCriteria"]
    )


async def test_second_alert_on_the_same_customer_joins_the_open_case(client):
    from app.db.session import get_sessionmaker
    from app.ontology.registry import get_ontology
    from app.ontology.store import ObjectStore

    h = await login(client, "analyst")
    for alert in await search(client, h, "Alert", {"status": "NEW"}, orderBy={"modelScore": "desc"}):
        older = await search(client, h, "Alert", {"entityId": alert["entityId"], "status": "CLOSED"})
        if older:
            break
    else:
        pytest.fail("no open alert whose customer also has an earlier alert")
    case_id = (await _escalate(client, h, alert))["caseId"]
    async with get_sessionmaker()() as session, session.begin():  # reopen an earlier alert for the test
        await ObjectStore(session, get_ontology()).modify("Alert", older[0]["alertId"], {"status": "NEW"})
    result = await _escalate(client, h, older[0])
    assert result == {"caseId": case_id, "createdCase": False, "evidenceAdded": result["evidenceAdded"]}
    case = await get(client, h, "Case", case_id)
    assert case["alertCount"] == 2 and older[0]["alertId"] in case["alertIds"].split(",")
    kinds = [e["kind"] for e in await search(client, h, "Evidence", {"caseId": case_id})]
    assert kinds.count("ENTITY") == 1  # the profile is not attached twice


async def test_dismissal_requires_a_reason_and_note(client):
    h = await login(client, "analyst")
    alert = await _open_alert(client, h, rank=-1)
    r = await apply(client, h, "dismissAlert", {"alert": alert["alertId"], "reason": "BECAUSE", "note": "ok"})
    assert r.status_code == 422
    params = r.json()["validation"]["parameters"]
    assert params["reason"]["result"] == "INVALID" and params["note"]["result"] == "INVALID"
    ok = await apply(
        client,
        h,
        "dismissAlert",
        {
            "alert": alert["alertId"],
            "reason": "DOCUMENTED_BUSINESS_PURPOSE",
            "note": "Payroll funding confirmed with the client.",
        },
    )
    assert ok.status_code == 200, ok.text
    closed = await get(client, h, "Alert", alert["alertId"])
    assert (closed["status"], closed["disposition"], closed["closedBy"]) == ("CLOSED", "CLOSED_NO_CASE", "analyst")


async def test_sar_lifecycle_with_validation_and_four_eyes(client):
    analyst, senior, bsa = [await login(client, p) for p in ("analyst", "investigator", "bsa_officer")]
    case_id = (await _escalate(client, analyst, await _open_alert(client, analyst)))["caseId"]

    # analysts cannot assign; a BSA officer can, but only to an investigator
    assert (
        await apply(client, analyst, "assignCase", {"case": case_id, "assignee": "investigator"})
    ).status_code == 422
    assert (await apply(client, bsa, "assignCase", {"case": case_id, "assignee": "bsa_officer"})).status_code == 422
    assert (await apply(client, bsa, "assignCase", {"case": case_id, "assignee": "investigator"})).status_code == 200

    # an uncited narrative can be saved as a draft, but not submitted
    case = await get(client, senior, "Case", case_id)
    uncited = (
        "\n\n".join([f"{case['entityName']} is a customer of the bank and moved funds in an unusual way."] * 3)
        + " " * 10
    )
    uncited = uncited + "\n\nThe activity is described in the alert and needs no further evidence here."
    r = await apply(client, senior, "saveSarDraft", {"case": case_id, "narrative": uncited, "draftSource": "MANUAL"})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["validation"]["valid"] is False
    r = await apply(client, senior, "submitSarForApproval", {"case": case_id})
    assert r.status_code == 422 and "narrative fails validation" in r.json()["message"]

    # the drafting endpoint (replay mode, nothing recorded) returns the labelled template draft
    draft = await client.post(f"/api/sar/cases/{case_id}/draft", headers=senior)
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["source"] == "TEMPLATE" and body["note"] and body["validation"]["valid"]
    assert (await client.post(f"/api/sar/cases/{case_id}/draft", headers=analyst)).status_code == 403

    r = await apply(
        client,
        senior,
        "saveSarDraft",
        {
            "case": case_id,
            "narrative": body["narrative"],
            "citations": body["citationsJson"],
            "draftSource": "TEMPLATE",
        },
    )
    assert r.status_code == 200 and r.json()["result"]["validation"]["valid"]
    assert (await apply(client, senior, "submitSarForApproval", {"case": case_id})).status_code == 200

    # returned for rework, edited, resubmitted
    r = await apply(
        client,
        bsa,
        "returnSarForRework",
        {"case": case_id, "comments": "Add the branch locations to the activity section."},
    )
    assert r.status_code == 200
    assert (await get(client, bsa, "Case", case_id))["status"] == "RETURNED"
    await apply(
        client,
        senior,
        "saveSarDraft",
        {"case": case_id, "narrative": body["narrative"], "draftSource": "AI_DRAFT_EDITED"},
    )
    assert (await apply(client, senior, "submitSarForApproval", {"case": case_id})).status_code == 200

    # admin holds every group but drafted nothing; the drafter cannot approve their own SAR
    admin = await login(client, "admin")
    assert (
        await apply(
            client, admin, "saveSarDraft", {"case": case_id, "narrative": body["narrative"], "draftSource": "MANUAL"}
        )
    ).status_code == 422
    entity_before = await get(client, bsa, "Entity", case["entityId"])
    r = await apply(client, bsa, "fileSar", {"case": case_id})
    assert r.status_code == 200, r.text
    reference = r.json()["result"]["sarReference"]
    filed = await get(client, bsa, "Case", case_id)
    assert (
        filed["status"] == "SAR_FILED"
        and filed["sarReference"] == reference
        and filed["sarApprovedBy"] == "bsa_officer"
    )
    for alert_id in filed["alertIds"].split(","):
        a = await get(client, bsa, "Alert", alert_id)
        assert (a["status"], a["disposition"]) == ("CLOSED", "SAR_FILED")
    entity_after = await get(client, bsa, "Entity", case["entityId"])
    assert entity_after["priorSarCount"] == (entity_before["priorSarCount"] or 0) + 1

    log = (await client.get(f"{API}/actions/log", headers=bsa)).json()["data"]
    applied = [e["actionType"] for e in log if e["status"] == "APPLIED"]
    assert {
        "escalateAlert",
        "assignCase",
        "saveSarDraft",
        "submitSarForApproval",
        "returnSarForRework",
        "fileSar",
    } <= set(applied)


async def test_four_eyes_blocks_the_submitter(client):
    admin = await login(client, "admin")
    case_id = (await _escalate(client, admin, await _open_alert(client, admin)))["caseId"]
    body = (await client.post(f"/api/sar/cases/{case_id}/draft", headers=admin)).json()
    await apply(
        client, admin, "saveSarDraft", {"case": case_id, "narrative": body["narrative"], "draftSource": "TEMPLATE"}
    )
    assert (await apply(client, admin, "submitSarForApproval", {"case": case_id})).status_code == 200
    r = await apply(client, admin, "fileSar", {"case": case_id})
    assert r.status_code == 422
    assert any(
        c["condition"] == "fourEyes" and c["result"] == "INVALID" for c in r.json()["validation"]["submissionCriteria"]
    )


async def test_close_without_sar_and_evidence_rules(client):
    h = await login(client, "investigator")
    case_id = (await _escalate(client, h, await _open_alert(client, h)))["caseId"]
    case = await get(client, h, "Case", case_id)
    assert case["assignee"] == "investigator"  # senior investigators own what they escalate
    txns = await search(client, h, "Transaction", {"entityId": case["entityId"]}, orderBy={"amount": "desc"})
    evidence = await search(client, h, "Evidence", {"caseId": case_id})
    attached = {e["refPrimaryKey"] for e in evidence}
    new_txn = next(t for t in txns if t["txnId"] not in attached)
    r = await apply(
        client,
        h,
        "addCaseEvidence",
        {"case": case_id, "transaction": new_txn["txnId"], "note": "Largest payment this year."},
    )
    assert r.status_code == 200 and len(r.json()["result"]["evidenceIds"]) == 2
    again = await apply(client, h, "addCaseEvidence", {"case": case_id, "transaction": new_txn["txnId"]})
    assert again.status_code == 422  # the same transaction is not attached twice
    assert (await apply(client, h, "addCaseEvidence", {"case": case_id})).status_code == 422  # nothing provided

    r = await apply(
        client,
        h,
        "closeCaseNoSar",
        {
            "case": case_id,
            "reason": "ACTIVITY_EXPLAINED",
            "justification": "Customer documented the sale of a family property.",
        },
    )
    assert r.status_code == 200, r.text
    closed = await get(client, h, "Case", case_id)
    assert closed["status"] == "CLOSED_NO_SAR" and closed["closeReason"].startswith("ACTIVITY_EXPLAINED")
    for alert_id in closed["alertIds"].split(","):
        assert (await get(client, h, "Alert", alert_id))["disposition"] == "CLOSED_NO_SAR"
    assert (await apply(client, h, "addCaseEvidence", {"case": case_id, "note": "Late note."})).status_code == 422


async def test_screening_resolution_updates_the_customer(client):
    h = await login(client, "investigator")
    hit = (await search(client, h, "ScreeningHit", {"status": "OPEN", "entityId": {"$isNull": False}}))[0]
    before = await get(client, h, "Entity", hit["entityId"])
    r = await apply(
        client,
        h,
        "resolveScreeningHit",
        {"hit": hit["hitId"], "resolution": "CONFIRMED_MATCH", "justification": "Passport and DOB match the listing."},
    )
    assert r.status_code == 200, r.text
    after = await get(client, h, "Entity", hit["entityId"])
    assert after["openWatchlistHits"] == before["openWatchlistHits"] - 1
    assert after["kycRisk"] == "HIGH"
    again = await apply(
        client,
        h,
        "resolveScreeningHit",
        {"hit": hit["hitId"], "resolution": "FALSE_POSITIVE", "justification": "Changing my mind about this one."},
    )
    assert again.status_code == 422


async def test_match_review_is_senior_only_and_applies_at_the_next_build(client, world):
    from aml_investigations import paths
    from app.pipeline_local import apply_review_decisions, decided_candidates
    from foundry_local.store import DatasetStore

    analyst, senior = await login(client, "analyst"), await login(client, "investigator")
    store = DatasetStore(world / "foundry")
    clusters = {r["source_record_id"]: r["entity_id"] for r in store.read(paths.ER_CLUSTERS).iter_rows(named=True)}
    pending = await search(
        client, senior, "MatchCandidate", {"status": "PENDING"}, orderBy={"matchProbability": "desc"}
    )
    cand = next(c for c in pending if clusters[c["recordL"]] != clusters[c["recordR"]])
    params = {
        "candidate": cand["candidateId"],
        "decision": "MATCH",
        "note": "Same SSN on the account-opening documents.",
    }
    assert (await apply(client, analyst, "reviewMatchCandidate", params)).status_code == 422
    r = await apply(client, senior, "reviewMatchCandidate", params)
    assert r.status_code == 200 and r.json()["result"]["appliesAt"] == "next pipeline build"
    assert (await apply(client, senior, "reviewMatchCandidate", params)).status_code == 422  # already decided

    # Foundry writeback: export the decision, rebuild, and the two records resolve to one entity
    try:
        report = apply_review_decisions(world / "foundry", await decided_candidates())
        assert report.status == "SUCCEEDED"
        rebuilt = {r["source_record_id"]: r["entity_id"] for r in store.read(paths.ER_CLUSTERS).iter_rows(named=True)}
        assert rebuilt[cand["recordL"]] == rebuilt[cand["recordR"]]
        writeback = store.read(paths.WRITEBACK_ER_DECISIONS)
        assert writeback.height == 1 and writeback["decided_by"][0] == "investigator"
    finally:  # leave the shared world as it was built for the other tests
        import polars as pl

        from aml_investigations.pipeline import my_pipeline
        from app.pipeline_local import WRITEBACK_SCHEMA
        from foundry_local.runner import Builder

        store.write(paths.WRITEBACK_ER_DECISIONS, pl.DataFrame(schema=WRITEBACK_SCHEMA))
        assert Builder(store).build(my_pipeline).status == "SUCCEEDED"


async def test_validate_only_mode_changes_nothing(client):
    h = await login(client, "analyst")
    alert = await _open_alert(client, h)
    r = await apply(
        client, h, "escalateAlert", {"alert": alert["alertId"], "note": NOTE}, options={"mode": "VALIDATE_ONLY"}
    )
    assert r.status_code == 200 and r.json()["validation"]["result"] == "VALID"
    assert (await get(client, h, "Alert", alert["alertId"]))["status"] == "NEW"
    assert await search(client, h, "Case", {"origin": "APP"}) == []
