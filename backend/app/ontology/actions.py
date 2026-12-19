"""Action types: parameter validation, submission criteria, transactional edits and audit.

Mirrors Foundry Action semantics:
  * parameters are typed and validated (object references must resolve);
  * submission criteria gate who can submit and with which values; failures are returned as
    ``VALID``/``INVALID`` evaluations per criterion (what ``$validateOnly`` returns);
  * all edits of one submission commit atomically, and every submission is logged.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import PERSONAS, User
from app.db.models import ActionLog
from app.domain.sar import EvidenceRef, ValidationReport, sar_deadline, validate_narrative
from app.ontology.registry import ActionTypeDef, Ontology, OntologyError, ParameterDef
from app.ontology.store import Edit, ObjectStore

log = structlog.get_logger("actions")


class ActionValidationError(OntologyError):
    def __init__(self, result: ValidationResult) -> None:
        super().__init__("; ".join(result.messages()) or "Action is not valid")
        self.result = result


@dataclass
class ValidationResult:
    parameters: dict[str, dict[str, Any]] = field(default_factory=dict)
    criteria: list[dict[str, Any]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return all(p["result"] == "VALID" for p in self.parameters.values()) and all(
            c["result"] == "VALID" for c in self.criteria
        )

    def messages(self) -> list[str]:
        return [f"{k}: {v['message']}" for k, v in self.parameters.items() if v["result"] != "VALID"] + [
            c["message"] for c in self.criteria if c["result"] != "VALID"
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "result": "VALID" if self.valid else "INVALID",
            "parameters": self.parameters,
            "submissionCriteria": self.criteria,
        }


@dataclass
class ActionContext:
    store: ObjectStore
    user: User
    params: dict[str, Any]  # raw parameter values (object references as primary keys)
    objects: dict[str, dict[str, Any]]  # resolved object-reference parameters
    edits: list[Edit] = field(default_factory=list)
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


# --- parameter validation -------------------------------------------------------------------


def _check_param(p: ParameterDef, value: Any) -> str | None:
    if value is None or value == "":
        return "is required" if p.required else None
    match p.type:
        case "integer":
            if isinstance(value, bool) or not isinstance(value, int | float) or int(value) != value:
                return "must be an integer"
        case "double":
            if isinstance(value, bool) or not isinstance(value, int | float):
                return "must be a number"
        case "string" | "objectReference":
            if not isinstance(value, str):
                return "must be a string"
    if p.allowed_values is not None and value not in p.allowed_values:
        return f"must be one of {p.allowed_values}"
    if p.min is not None and isinstance(value, int | float) and value < p.min:
        return f"must be ≥ {p.min}"
    if p.max is not None and isinstance(value, int | float) and value > p.max:
        return f"must be ≤ {p.max}"
    if isinstance(value, str):
        if p.min_length is not None and len(value.strip()) < p.min_length:
            return f"must be at least {p.min_length} characters"
        if p.max_length is not None and len(value) > p.max_length:
            return f"must be at most {p.max_length} characters"
    return None


# --- shared helpers ---------------------------------------------------------------------------

ACTIVE_CASE_STATUSES = ["OPEN", "SAR_DRAFTING", "PENDING_APPROVAL", "RETURNED"]
DRAFTABLE_CASE_STATUSES = {"OPEN", "SAR_DRAFTING", "RETURNED"}
OPEN_ALERT_STATUSES = ["NEW", "IN_REVIEW"]
MAX_TRIGGER_EVIDENCE = 25
RULE_TYPOLOGY = {
    "R01": "structuring",
    "R02": "funnel_account",
    "R03": "rapid_movement",
    "R04": "high_risk_jurisdiction",
    "R05": "round_tripping",
    "R06": "mule_ring",
    "R07": "mule_ring",
    "R08": "watchlist_exposure",
    "R09": "cash_out_of_area",
}
CHANNEL_LABEL = {
    "ACH": "ACH",
    "CASH": "Cash",
    "WIRE": "Wire",
    "CARD": "Card",
    "TRANSFER": "Internal transfer",
    "CHECK": "Check",
}
# Which rule names a case's typology when several fire: specific behaviours before risk factors
# (a high-risk jurisdiction or out-of-area cash describes where, not what).
RULE_SEVERITY = {"R08": 9, "R05": 8, "R01": 7, "R06": 6, "R07": 6, "R02": 5, "R03": 4, "R04": 2, "R09": 1}


def _ts(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).rstrip("Z"))


def _money(v: Any) -> str:
    return f"${float(v or 0):,.2f}"


def typology_for(rules: str | None) -> str:
    ids = [r for r in (rules or "").split(",") if r]
    if not ids:
        return "unspecified"
    return RULE_TYPOLOGY.get(max(ids, key=lambda r: (RULE_SEVERITY.get(r, 0), r)), "unspecified")


def evidence_for_entity(e: dict[str, Any]) -> dict[str, Any]:
    parts = [
        "Business" if e.get("entityType") == "BUSINESS" else "Individual",
        f"customer since {e.get('customerSince')}" if e.get("customerSince") else None,
        e.get("industry"),
        f"KYC risk {e.get('kycRisk')}",
        f"{e.get('accountCount')} account(s)",
        f"address {e.get('city')}, {e.get('state')} {e.get('zip5')}" if e.get("city") else None,
        f"date of birth {e.get('dob')}" if e.get("dob") else None,
        f"tax ID {e.get('taxIdMasked')}" if e.get("taxIdMasked") else None,
        f"prior SARs: {e.get('priorSarCount') or 0}",
        f"records in {e.get('sourceSystems')}",
    ]
    return {
        "kind": "ENTITY",
        "refObjectType": "Entity",
        "refPrimaryKey": e["entityId"],
        "title": f"Customer profile: {e.get('displayName')}",
        "summary": "; ".join(p for p in parts if p),
        "amount": None,
        "occurredAt": e.get("customerSince"),
    }


def evidence_for_alert(a: dict[str, Any]) -> dict[str, Any]:
    details = (a.get("ruleDetails") or "").replace("\n", "; ")
    return {
        "kind": "ALERT",
        "refObjectType": "Alert",
        "refPrimaryKey": a["alertId"],
        "title": f"Alert {a['alertId']} ({a.get('ruleNames')})",
        "summary": f"{details}. Period {str(a.get('periodStart'))[:10]} to {str(a.get('periodEnd'))[:10]}; "
        f"received {_money(a.get('totalIn'))}, sent {_money(a.get('totalOut'))}; "
        f"model score {float(a.get('modelScore') or 0):.2f}"
        + (f"; reasons: {a['reasons']}" if a.get("reasons") else ""),
        "amount": a.get("totalIn"),
        "occurredAt": a.get("createdAt"),
    }


def evidence_for_transaction(t: dict[str, Any]) -> dict[str, Any]:
    posted = _ts(t.get("postedAt"))
    side = "from" if t.get("direction") == "CR" else "to"
    who = f" {side} {t['counterpartyName']}" if t.get("counterpartyName") else ""
    where = f" ({t['counterpartyCountry']})" if t.get("counterpartyCountry") and t.get("channel") == "WIRE" else ""
    branch = f" at branch {t['branchCode']} ({t.get('branchState')})" if t.get("branchCode") else ""
    memo = f"; memo: {t['memo']}" if t.get("memo") else ""
    kind = "credit" if t.get("direction") == "CR" else "debit"
    return {
        "kind": "TRANSACTION",
        "refObjectType": "Transaction",
        "refPrimaryKey": t["txnId"],
        "title": f"{CHANNEL_LABEL.get(str(t.get('channel')), str(t.get('channel', '')).title())} {kind} {t['txnId']}",
        "summary": f"{posted:%Y-%m-%d %H:%M} {t.get('channel')} {t.get('direction')} {_money(t.get('amount'))}"
        f"{who}{where}{branch} "
        f"on account {t.get('accountId')}{memo}",
        "amount": t.get("amount"),
        "occurredAt": posted,
    }


def evidence_for_note(user: User, note: str, now: datetime) -> dict[str, Any]:
    return {
        "kind": "NOTE",
        "refObjectType": None,
        "refPrimaryKey": None,
        "title": f"Investigator note ({user.display_name})",
        "summary": note.strip(),
        "amount": None,
        "occurredAt": now,
    }


async def _case_evidence(store: ObjectStore, case_id: str) -> list[dict[str, Any]]:
    page = await store.search("Evidence", where={"caseId": case_id}, order_by={"seq": "asc"}, page_size=1000)
    return page.data


async def _add_evidence(ctx: ActionContext, case_id: str, items: list[dict[str, Any]]) -> list[str]:
    existing = await _case_evidence(ctx.store, case_id)
    attached = {(e.get("refObjectType"), e.get("refPrimaryKey")) for e in existing if e.get("refPrimaryKey")}
    seq = max((int(e["seq"]) for e in existing), default=0)
    added = []
    for item in items:
        key = (item.get("refObjectType"), item.get("refPrimaryKey"))
        if item.get("refPrimaryKey") and key in attached:
            continue
        attached.add(key)
        seq += 1
        evidence_id = f"{case_id}-E{seq}"
        ctx.edits.append(
            await ctx.store.create(
                "Evidence",
                {
                    **item,
                    "evidenceId": evidence_id,
                    "caseId": case_id,
                    "seq": seq,
                    "addedBy": ctx.user.username,
                    "addedAt": ctx.now,
                },
            )
        )
        added.append(evidence_id)
    return added


async def _trigger_transactions(store: ObjectStore, alert: dict[str, Any]) -> list[dict[str, Any]]:
    ids = [i for i in (alert.get("triggerTxnIds") or "").split(",") if i][:MAX_TRIGGER_EVIDENCE]
    found = await store.get_many("Transaction", ids)
    return sorted(found.values(), key=lambda t: (str(t.get("postedAt")), t["txnId"]))


async def _refresh_entity_alert_count(ctx: ActionContext, entity_id: str) -> None:
    entity = await ctx.store.get("Entity", entity_id)
    if entity is None:
        return
    n = await ctx.store.count("Alert", {"entityId": entity_id, "status": {"$in": OPEN_ALERT_STATUSES}})
    if int(entity.get("openAlertCount") or 0) != n:
        ctx.edits.append(await ctx.store.modify("Entity", entity_id, {"openAlertCount": n}))


async def _close_case_alerts(ctx: ActionContext, case: dict[str, Any], disposition: str, note: str) -> None:
    alerts = (await ctx.store.search("Alert", where={"caseId": case["caseId"]}, page_size=200)).data
    for a in alerts:
        if a["status"] != "CLOSED":
            ctx.edits.append(
                await ctx.store.modify(
                    "Alert",
                    a["alertId"],
                    {
                        "status": "CLOSED",
                        "disposition": disposition,
                        "dispositionNote": note,
                        "closedAt": ctx.now,
                        "closedBy": ctx.user.username,
                    },
                )
            )
    await _refresh_entity_alert_count(ctx, case["entityId"])


async def narrative_report(store: ObjectStore, case: dict[str, Any], narrative: str | None = None) -> ValidationReport:
    evidence = await _case_evidence(store, case["caseId"])
    return validate_narrative(
        narrative if narrative is not None else case.get("sarNarrative") or "",
        [EvidenceRef.from_object(e) for e in evidence],
        case.get("entityName"),
    )


# --- function-backed submission criteria ------------------------------------------------------


async def _alert_is_open(ctx: ActionContext) -> bool:
    return bool(ctx.objects["alert"]["status"] in OPEN_ALERT_STATUSES)


async def _case_is_active(ctx: ActionContext) -> bool:
    return bool(ctx.objects["case"]["status"] in ACTIVE_CASE_STATUSES)


async def _assignee_is_investigator(ctx: ActionContext) -> bool:
    persona = PERSONAS.get(str(ctx.params.get("assignee")))
    return bool(persona and persona.in_any(["analyst", "senior_investigator"]))


async def _evidence_provided_once(ctx: ActionContext) -> bool:
    txn = ctx.objects.get("transaction")
    if txn is None:
        return bool((ctx.params.get("note") or "").strip())
    existing = await _case_evidence(ctx.store, ctx.objects["case"]["caseId"])
    return not any(e.get("refObjectType") == "Transaction" and e.get("refPrimaryKey") == txn["txnId"] for e in existing)


async def _hit_is_open(ctx: ActionContext) -> bool:
    return bool(ctx.objects["hit"]["status"] in ("OPEN", "AUTO_CLEARED"))


async def _candidate_pending(ctx: ActionContext) -> bool:
    return bool(ctx.objects["candidate"]["status"] == "PENDING")


async def _case_accepts_draft(ctx: ActionContext) -> bool:
    return bool(ctx.objects["case"]["status"] in DRAFTABLE_CASE_STATUSES)


async def _sar_narrative_valid(ctx: ActionContext) -> bool:
    case = ctx.objects["case"]
    if not case.get("sarNarrative"):
        return False
    return (await narrative_report(ctx.store, case)).valid


async def _case_awaiting_approval(ctx: ActionContext) -> bool:
    return bool(ctx.objects["case"]["status"] == "PENDING_APPROVAL")


async def _four_eyes(ctx: ActionContext) -> bool:
    case = ctx.objects["case"]
    return ctx.user.username not in {case.get("sarSubmittedBy"), case.get("sarDraftedBy")}


CRITERIA_FUNCTIONS: dict[str, Callable[[ActionContext], Awaitable[bool]]] = {
    "alertIsOpen": _alert_is_open,
    "caseIsActive": _case_is_active,
    "assigneeIsInvestigator": _assignee_is_investigator,
    "evidenceProvidedOnce": _evidence_provided_once,
    "hitIsOpen": _hit_is_open,
    "candidatePending": _candidate_pending,
    "caseAcceptsDraft": _case_accepts_draft,
    "sarNarrativeValid": _sar_narrative_valid,
    "caseAwaitingApproval": _case_awaiting_approval,
    "fourEyes": _four_eyes,
}


# --- handlers ---------------------------------------------------------------------------------


async def escalate_alert(ctx: ActionContext) -> dict[str, Any]:
    alert = ctx.objects["alert"]
    entity = await ctx.store.get("Entity", alert["entityId"])
    if entity is None:
        raise OntologyError(f"Entity {alert['entityId']!r} not found")
    open_cases = (
        await ctx.store.search(
            "Case",
            where={"entityId": alert["entityId"], "status": {"$in": ACTIVE_CASE_STATUSES}},
            order_by={"openedAt": "asc"},
            page_size=1,
        )
    ).data
    triggers = await _trigger_transactions(ctx.store, alert)
    trigger_total = round(sum(float(t.get("amount") or 0) for t in triggers), 2)
    senior = ctx.user.in_any(["senior_investigator"])
    if open_cases:
        case = open_cases[0]
        case_id = case["caseId"]
        ids = [i for i in (case.get("alertIds") or "").split(",") if i]
        start, end = _ts(case.get("activityStart")), _ts(case.get("activityEnd"))
        a_start, a_end = _ts(alert.get("periodStart")), _ts(alert.get("periodEnd"))
        ctx.edits.append(
            await ctx.store.modify(
                "Case",
                case_id,
                {
                    "alertIds": ",".join([*ids, alert["alertId"]]),
                    "alertCount": len(ids) + 1,
                    "suspiciousAmount": round(float(case.get("suspiciousAmount") or 0) + trigger_total, 2),
                    "activityStart": min(x for x in (start, a_start) if x) if (start or a_start) else None,
                    "activityEnd": max(x for x in (end, a_end) if x) if (end or a_end) else None,
                },
            )
        )
        created = False
    else:
        case_id = f"CASE-{ctx.now:%y%m%d}-{uuid.uuid4().hex[:5].upper()}"
        detected = _ts(alert.get("createdAt")) or ctx.now
        ctx.edits.append(
            await ctx.store.create(
                "Case",
                {
                    "caseId": case_id,
                    "entityId": entity["entityId"],
                    "entityName": entity.get("displayName"),
                    "title": f"{entity.get('displayName')}: {alert.get('ruleNames')}",
                    "status": "OPEN",
                    "priority": alert.get("priority") or "MEDIUM",
                    "typology": typology_for(alert.get("rules")),
                    "detectedAt": detected,
                    "openedAt": ctx.now,
                    "openedBy": ctx.user.username,
                    "assignee": ctx.user.username if senior else None,
                    "alertIds": alert["alertId"],
                    "alertCount": 1,
                    "suspiciousAmount": trigger_total,
                    "activityStart": alert.get("periodStart"),
                    "activityEnd": alert.get("periodEnd"),
                    "sarDueDate": sar_deadline(detected.date(), ctx.now.date()).due_date,
                    "origin": "APP",
                },
            )
        )
        created = True
    items = ([evidence_for_entity(entity)] if created else []) + [evidence_for_alert(alert)]
    items += [evidence_for_transaction(t) for t in triggers]
    items.append(evidence_for_note(ctx.user, ctx.params["note"], ctx.now))
    added = await _add_evidence(ctx, case_id, items)
    ctx.edits.append(
        await ctx.store.modify(
            "Alert",
            alert["alertId"],
            {
                "status": "ESCALATED",
                "caseId": case_id,
                "assignedTo": ctx.user.username,
                "dispositionNote": ctx.params["note"],
            },
        )
    )
    await _refresh_entity_alert_count(ctx, entity["entityId"])
    return {"caseId": case_id, "createdCase": created, "evidenceAdded": len(added)}


async def dismiss_alert(ctx: ActionContext) -> dict[str, Any]:
    alert = ctx.objects["alert"]
    ctx.edits.append(
        await ctx.store.modify(
            "Alert",
            alert["alertId"],
            {
                "status": "CLOSED",
                "disposition": "CLOSED_NO_CASE",
                "dispositionNote": f"{ctx.params['reason']}: {ctx.params['note'].strip()}",
                "assignedTo": alert.get("assignedTo") or ctx.user.username,
                "closedAt": ctx.now,
                "closedBy": ctx.user.username,
            },
        )
    )
    await _refresh_entity_alert_count(ctx, alert["entityId"])
    return {"alertId": alert["alertId"], "disposition": "CLOSED_NO_CASE"}


async def assign_case(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    ctx.edits.append(await ctx.store.modify("Case", case["caseId"], {"assignee": ctx.params["assignee"]}))
    return {"caseId": case["caseId"], "assignee": ctx.params["assignee"]}


async def add_case_evidence(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    items = []
    if (txn := ctx.objects.get("transaction")) is not None:
        items.append(evidence_for_transaction(txn))
    if note := (ctx.params.get("note") or "").strip():
        items.append(evidence_for_note(ctx.user, note, ctx.now))
    added = await _add_evidence(ctx, case["caseId"], items)
    return {"caseId": case["caseId"], "evidenceIds": added}


async def _refresh_watchlist_hits(ctx: ActionContext, object_type: str, pk: str, key: str) -> None:
    obj = await ctx.store.get(object_type, pk)
    if obj is None:
        return
    n = await ctx.store.count("ScreeningHit", {key: pk, "status": "OPEN"})
    if int(obj.get("openWatchlistHits") or 0) != n:
        ctx.edits.append(await ctx.store.modify(object_type, pk, {"openWatchlistHits": n}))


async def resolve_screening_hit(ctx: ActionContext) -> dict[str, Any]:
    hit = ctx.objects["hit"]
    resolution = ctx.params["resolution"]
    ctx.edits.append(
        await ctx.store.modify(
            "ScreeningHit",
            hit["hitId"],
            {
                "status": resolution,
                "resolvedBy": ctx.user.username,
                "resolvedAt": ctx.now,
                "resolutionNote": ctx.params["justification"].strip(),
            },
        )
    )
    if hit.get("entityId"):
        await _refresh_watchlist_hits(ctx, "Entity", hit["entityId"], "entityId")
        if resolution == "CONFIRMED_MATCH":
            ctx.edits.append(await ctx.store.modify("Entity", hit["entityId"], {"kycRisk": "HIGH"}))
    if hit.get("counterpartyId"):
        await _refresh_watchlist_hits(ctx, "Counterparty", hit["counterpartyId"], "counterpartyId")
    return {"hitId": hit["hitId"], "status": resolution}


async def review_match_candidate(ctx: ActionContext) -> dict[str, Any]:
    cand = ctx.objects["candidate"]
    ctx.edits.append(
        await ctx.store.modify(
            "MatchCandidate",
            cand["candidateId"],
            {
                "status": "DECIDED",
                "decision": ctx.params["decision"],
                "reviewedBy": ctx.user.username,
                "reviewedAt": ctx.now,
                "reviewNote": (ctx.params.get("note") or "").strip() or None,
            },
        )
    )
    return {"candidateId": cand["candidateId"], "decision": ctx.params["decision"], "appliesAt": "next pipeline build"}


async def save_sar_draft(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    report = await narrative_report(ctx.store, case, ctx.params["narrative"])
    ctx.edits.append(
        await ctx.store.modify(
            "Case",
            case["caseId"],
            {
                "sarNarrative": ctx.params["narrative"],
                "sarCitations": ctx.params.get("citations"),
                "sarDraftSource": ctx.params["draftSource"],
                "sarDraftedBy": ctx.user.username,
                "status": "SAR_DRAFTING",
                "assignee": case.get("assignee") or ctx.user.username,
            },
        )
    )
    return {"caseId": case["caseId"], "validation": report.to_dict()}


async def submit_sar_for_approval(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    ctx.edits.append(
        await ctx.store.modify(
            "Case",
            case["caseId"],
            {"status": "PENDING_APPROVAL", "sarSubmittedBy": ctx.user.username, "sarSubmittedAt": ctx.now},
        )
    )
    return {"caseId": case["caseId"], "status": "PENDING_APPROVAL"}


async def return_sar_for_rework(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    ctx.edits.append(
        await ctx.store.modify(
            "Case", case["caseId"], {"status": "RETURNED", "reviewComments": ctx.params["comments"].strip()}
        )
    )
    return {"caseId": case["caseId"], "status": "RETURNED"}


async def file_sar(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    reference = f"BSA-{ctx.now:%Y}-{int(uuid.uuid4().hex[:8], 16) % 900_000 + 100_000}"
    ctx.edits.append(
        await ctx.store.modify(
            "Case",
            case["caseId"],
            {
                "status": "SAR_FILED",
                "sarApprovedBy": ctx.user.username,
                "sarFiledAt": ctx.now,
                "sarReference": reference,
                "closedAt": ctx.now,
            },
        )
    )
    await _close_case_alerts(ctx, case, "SAR_FILED", f"SAR {reference} filed")
    entity = await ctx.store.get("Entity", case["entityId"])
    if entity is not None:
        ctx.edits.append(
            await ctx.store.modify(
                "Entity", case["entityId"], {"priorSarCount": int(entity.get("priorSarCount") or 0) + 1}
            )
        )
    return {"caseId": case["caseId"], "sarReference": reference}


async def close_case_no_sar(ctx: ActionContext) -> dict[str, Any]:
    case = ctx.objects["case"]
    reason = f"{ctx.params['reason']}: {ctx.params['justification'].strip()}"
    ctx.edits.append(
        await ctx.store.modify(
            "Case", case["caseId"], {"status": "CLOSED_NO_SAR", "closeReason": reason, "closedAt": ctx.now}
        )
    )
    await _close_case_alerts(ctx, case, "CLOSED_NO_SAR", reason)
    return {"caseId": case["caseId"], "status": "CLOSED_NO_SAR"}


HANDLERS: dict[str, Callable[[ActionContext], Awaitable[dict[str, Any]]]] = {
    "escalate_alert": escalate_alert,
    "dismiss_alert": dismiss_alert,
    "assign_case": assign_case,
    "add_case_evidence": add_case_evidence,
    "resolve_screening_hit": resolve_screening_hit,
    "review_match_candidate": review_match_candidate,
    "save_sar_draft": save_sar_draft,
    "submit_sar_for_approval": submit_sar_for_approval,
    "return_sar_for_rework": return_sar_for_rework,
    "file_sar": file_sar,
    "close_case_no_sar": close_case_no_sar,
}


# --- service ----------------------------------------------------------------------------------


class ActionService:
    def __init__(self, session: AsyncSession, ontology: Ontology) -> None:
        self.session = session
        self.ontology = ontology
        self.store = ObjectStore(session, ontology)

    async def validate(
        self, action: ActionTypeDef, user: User, params: dict[str, Any]
    ) -> tuple[ValidationResult, ActionContext]:
        result = ValidationResult()
        unknown = set(params) - set(action.parameters)
        for name in sorted(unknown):
            result.parameters[name] = {"result": "INVALID", "message": "unknown parameter"}
        objects: dict[str, dict[str, Any]] = {}
        for name, p in action.parameters.items():
            value = params.get(name)
            problem = _check_param(p, value)
            if problem is None and p.type == "objectReference" and value not in (None, ""):
                obj = await self.store.get(p.object_type or "", str(value))
                if obj is None:
                    problem = f"{p.object_type} {value!r} not found"
                else:
                    objects[name] = obj
            result.parameters[name] = {
                "result": "INVALID" if problem else "VALID",
                "message": problem or "",
                "required": p.required,
            }
        ctx = ActionContext(self.store, user, params, objects)
        params_ok = all(v["result"] == "VALID" for v in result.parameters.values())
        for crit in action.submission_criteria:
            kind = crit["condition"]
            if kind == "currentUserInGroup":
                ok = user.in_any(crit["groups"])
            elif kind == "parametersDiffer":
                vals = [params.get(n) for n in crit["parameters"]]
                ok = len(set(map(str, vals))) == len(vals)
            elif kind == "function":
                # function criteria read resolved parameters, so they only run on valid input
                ok = params_ok and await CRITERIA_FUNCTIONS[crit["function"]](ctx)
                if not params_ok:
                    result.criteria.append(
                        {
                            "condition": crit.get("function", kind),
                            "result": "NOT_EVALUATED",
                            "message": crit["message"] + " (fix parameters first)",
                        }
                    )
                    continue
            else:
                raise OntologyError(f"Unknown submission criterion {kind!r}")
            result.criteria.append(
                {
                    "condition": crit.get("function", kind),
                    "result": "VALID" if ok else "INVALID",
                    "message": "" if ok else crit["message"],
                }
            )
        return result, ctx

    async def apply(
        self, action_name: str, user: User, params: dict[str, Any], *, validate_only: bool = False, origin: str = "ui"
    ) -> dict[str, Any]:
        action = self.ontology.action_type(action_name)
        result, ctx = await self.validate(action, user, params)
        if validate_only:
            await self.session.rollback()
            return {"validation": result.to_dict()}
        if not result.valid:
            await self.session.rollback()
            await self._log(action_name, user, params, "REJECTED", [], "; ".join(result.messages()), origin)
            raise ActionValidationError(result)
        try:
            output = await HANDLERS[action.handler](ctx)
            edits = [e.to_dict() for e in ctx.edits]
            self.session.add(
                ActionLog(
                    action_type=action_name,
                    username=user.username,
                    parameters=params,
                    status="APPLIED",
                    edits=edits,
                    origin=origin,
                )
            )
            await self.session.commit()
        except OntologyError as exc:
            await self.session.rollback()
            await self._log(action_name, user, params, "FAILED", [], str(exc), origin)
            raise
        log.info("action_applied", action=action_name, user=user.username, edits=len(edits), origin=origin)
        return {"validation": result.to_dict(), "result": output, "edits": edits}

    async def _log(
        self,
        action: str,
        user: User,
        params: dict[str, Any],
        status: str,
        edits: list[dict[str, Any]],
        message: str,
        origin: str,
    ) -> None:
        self.session.add(
            ActionLog(
                action_type=action,
                username=user.username,
                parameters=params,
                status=status,
                edits=edits,
                message=message,
                origin=origin,
            )
        )
        await self.session.commit()
