"""Ontology functions exposed to the apps (the emulator's "Functions on Objects")."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import or_, select

from app.core.clock import business_today
from app.db.models import ActionLog
from app.domain.sar import sar_deadline
from app.ontology.actions import narrative_report
from app.ontology.registry import OntologyError
from app.ontology.store import ObjectStore

MAX_NETWORK_EDGES = 80
ENTITY_NODE_PROPS = [
    "displayName",
    "entityType",
    "openAlertCount",
    "currentModelScore",
    "priorSarCount",
    "openWatchlistHits",
    "kycRisk",
]
COUNTERPARTY_NODE_PROPS = ["name", "country", "jurisdictionRisk", "openWatchlistHits", "watchlistTopScore"]


async def _require(store: ObjectStore, object_type: str, pk: str) -> dict[str, Any]:
    obj = await store.get(object_type, pk)
    if obj is None:
        raise OntologyError(f"{object_type} {pk!r} not found")
    return obj


async def fn_entity_risk_summary(store: ObjectStore, entity_id: str) -> dict[str, Any]:
    entity = await _require(store, "Entity", entity_id)
    alerts = (
        await store.search("Alert", where={"entityId": entity_id}, order_by={"period": "desc"}, page_size=50)
    ).data
    cases = (
        await store.search("Case", where={"entityId": entity_id}, order_by={"openedAt": "desc"}, page_size=50)
    ).data
    hits = (
        await store.search(
            "ScreeningHit", where={"entityId": entity_id}, order_by={"screeningScore": "desc"}, page_size=20
        )
    ).data
    by_period = await store.aggregate(
        "Transaction",
        where={"entityId": entity_id, "isSelfTransfer": False},
        group_by=["period", "direction"],
        metrics=[{"op": "count"}, {"op": "sum", "property": "amount"}],
    )
    series: dict[int, dict[str, Any]] = {}
    for row in by_period:
        p = int(row["group"]["period"])
        slot = series.setdefault(p, {"period": p, "in": 0.0, "out": 0.0, "count": 0})
        slot["in" if row["group"]["direction"] == "CR" else "out"] = row.get("sum:amount") or 0.0
        slot["count"] += row["$count"]
    channels = await store.aggregate(
        "Transaction",
        where={"entityId": entity_id, "isSelfTransfer": False},
        group_by=["channel", "direction"],
        metrics=[{"op": "count"}, {"op": "sum", "property": "amount"}],
    )
    return {
        "entity": entity,
        "alerts": [
            {
                k: a.get(k)
                for k in ("alertId", "period", "status", "priority", "modelScore", "ruleNames", "disposition", "caseId")
            }
            for a in alerts
        ],
        "cases": [
            {k: c.get(k) for k in ("caseId", "title", "status", "typology", "openedAt", "sarReference", "origin")}
            for c in cases
        ],
        "screeningHits": hits,
        "activityByPeriod": [series[p] for p in sorted(series)],
        "activityByChannel": [
            {
                "channel": r["group"]["channel"],
                "direction": r["group"]["direction"],
                "count": r["$count"],
                "amount": r.get("sum:amount"),
            }
            for r in sorted(channels, key=lambda r: -(r.get("sum:amount") or 0))
        ],
    }


async def fn_entity_network(
    store: ObjectStore, entity_id: str, hops: int = 1, min_amount: float = 0.0
) -> dict[str, Any]:
    """Money-flow graph around an entity. Hop 2 expands through neighbouring *customers* only (not
    external counterparties), which is how funnel and mule networks are usually traced."""
    if hops not in (1, 2):
        raise OntologyError("hops must be 1 or 2")
    await _require(store, "Entity", entity_id)
    edges: dict[str, dict[str, Any]] = {}

    async def expand(node: str, budget: int) -> list[dict[str, Any]]:
        page = await store.search(
            "MoneyFlow",
            where={"$and": [{"$or": [{"sourceId": node}, {"targetId": node}]}, {"amount": {"$gte": min_amount}}]},
            order_by={"amount": "desc"},
            page_size=budget,
        )
        return page.data

    frontier = await expand(entity_id, MAX_NETWORK_EDGES)
    for f in frontier:
        edges[f["flowId"]] = f
    if hops == 2:
        neighbours = sorted(
            {f["sourceId"] if f["targetId"] == entity_id else f["targetId"] for f in frontier} - {entity_id},
        )
        entity_neighbours = [n for n in neighbours if n.startswith("ENT-")]
        per_node = max(5, MAX_NETWORK_EDGES // max(1, len(entity_neighbours)))
        for n in entity_neighbours[:20]:
            for f in await expand(n, per_node):
                edges.setdefault(f["flowId"], f)
    kept = sorted(edges.values(), key=lambda f: -(f.get("amount") or 0))[: MAX_NETWORK_EDGES * 2]
    ids = sorted({f["sourceId"] for f in kept} | {f["targetId"] for f in kept} | {entity_id})
    entities = await store.get_many("Entity", [i for i in ids if i.startswith("ENT-")])
    cps = await store.get_many("Counterparty", [i for i in ids if not i.startswith("ENT-")])
    nodes = []
    for i in ids:
        if i in entities:
            e = entities[i]
            nodes.append(
                {
                    "id": i,
                    "kind": "ENTITY",
                    "label": e.get("displayName"),
                    "focus": i == entity_id,
                    **{k: e.get(k) for k in ENTITY_NODE_PROPS},
                }
            )
        elif i in cps:
            c = cps[i]
            nodes.append(
                {
                    "id": i,
                    "kind": "COUNTERPARTY",
                    "label": c.get("name"),
                    "focus": False,
                    **{k: c.get(k) for k in COUNTERPARTY_NODE_PROPS},
                }
            )
    known = {n["id"] for n in nodes}
    return {
        "focus": entity_id,
        "hops": hops,
        "nodes": nodes,
        "edges": [
            {
                k: f.get(k)
                for k in (
                    "flowId",
                    "sourceId",
                    "targetId",
                    "amount",
                    "txnCount",
                    "channels",
                    "firstAt",
                    "lastAt",
                    "periods",
                )
            }
            for f in kept
            if f["sourceId"] in known and f["targetId"] in known
        ],
    }


async def fn_case_timeline(store: ObjectStore, case_id: str) -> dict[str, Any]:
    case = await _require(store, "Case", case_id)
    evidence = (await store.search("Evidence", where={"caseId": case_id}, order_by={"seq": "asc"}, page_size=1000)).data
    alert_ids = [a for a in (case.get("alertIds") or "").split(",") if a]
    stmt = (
        select(ActionLog)
        .where(ActionLog.status == "APPLIED")
        .where(
            or_(
                ActionLog.parameters["case"].astext == case_id,
                ActionLog.parameters["alert"].astext.in_(alert_ids or [""]),
            )
        )
        .order_by(ActionLog.id)
    )
    log_rows = (await store.session.scalars(stmt)).all()
    events: list[dict[str, Any]] = [
        {
            "at": e.get("occurredAt"),
            "kind": "activity",
            "evidenceId": e["evidenceId"],
            "label": f"E{e['seq']}",
            "title": e.get("title"),
            "amount": e.get("amount"),
            "evidenceKind": e.get("kind"),
        }
        for e in evidence
        if e.get("kind") in ("TRANSACTION", "ALERT", "LEGACY_RECORD")
    ]
    events += [
        {
            "at": r.created_at.isoformat() if r.created_at else None,
            "kind": "action",
            "actionType": r.action_type,
            "user": r.username,
            "message": (r.parameters or {}).get("note")
            or (r.parameters or {}).get("comments")
            or (r.parameters or {}).get("justification"),
        }
        for r in log_rows
    ]
    events.sort(key=lambda ev: str(ev.get("at") or ""))
    return {"caseId": case_id, "events": events}


def _as_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.fromisoformat(str(v).rstrip("Z")).date() if "T" in str(v) else date.fromisoformat(str(v)[:10])


async def fn_sar_deadline(store: ObjectStore, case_id: str) -> dict[str, Any]:
    case = await _require(store, "Case", case_id)
    detected = _as_date(case.get("detectedAt")) or _as_date(case.get("openedAt"))
    if detected is None:
        raise OntologyError(f"Case {case_id!r} has no detection date")
    filed = case.get("status") in ("SAR_FILED", "CLOSED_NO_SAR")
    return {
        "caseId": case_id,
        "today": business_today().isoformat(),
        **sar_deadline(detected, business_today(), filed=filed).to_dict(),
    }


async def fn_validate_sar_narrative(store: ObjectStore, case_id: str, narrative: str | None = None) -> dict[str, Any]:
    case = await _require(store, "Case", case_id)
    return {"caseId": case_id, **(await narrative_report(store, case, narrative)).to_dict()}


FUNCTIONS: dict[str, dict[str, Any]] = {
    "entityRiskSummary": {
        "description": "Alerts, cases, screening hits and activity by period and channel for one customer.",
        "parameters": {"entityId": "string"},
    },
    "entityNetwork": {
        "description": "Money-flow graph around a customer; hop 2 expands through neighbouring customers.",
        "parameters": {"entityId": "string", "hops": "1 | 2 (default 1)", "minAmount": "number (default 0)"},
    },
    "caseTimeline": {
        "description": "Activity (alerts, cited transactions) and investigator actions on a case, in time order.",
        "parameters": {"caseId": "string"},
    },
    "sarDeadline": {
        "description": "SAR filing due date and days remaining (30 days from detection).",
        "parameters": {"caseId": "string"},
    },
    "validateSarNarrative": {
        "description": (
            "Checks a narrative against the case evidence: citations resolve, every paragraph cites, amounts match."
        ),
        "parameters": {"caseId": "string", "narrative": "string? (defaults to the saved narrative)"},
    },
}


async def execute_function(store: ObjectStore, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "entityRiskSummary":
        return await fn_entity_risk_summary(store, str(args.get("entityId", "")))
    if name == "entityNetwork":
        return await fn_entity_network(
            store, str(args.get("entityId", "")), int(args.get("hops", 1)), float(args.get("minAmount", 0))
        )
    if name == "caseTimeline":
        return await fn_case_timeline(store, str(args.get("caseId", "")))
    if name == "sarDeadline":
        return await fn_sar_deadline(store, str(args.get("caseId", "")))
    if name == "validateSarNarrative":
        narrative = args.get("narrative")
        if narrative is not None and (not isinstance(narrative, str) or len(narrative) > 20_000):
            raise OntologyError("narrative must be a string of at most 20,000 characters")
        return await fn_validate_sar_narrative(store, str(args.get("caseId", "")), narrative)
    raise OntologyError(f"Unknown function {name!r}")
