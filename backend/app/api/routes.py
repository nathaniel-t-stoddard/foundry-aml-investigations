from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import Actions, DrafterDep, OntologyDep, Session, Store
from app.api.schemas import (
    AggregateRequest,
    ApplyActionRequest,
    ExecuteFunctionRequest,
    ObjectPage,
    SearchRequest,
    TokenRequest,
    TokenResponse,
)
from app.core.clock import business_today
from app.core.config import Settings, get_settings
from app.core.metrics import ACTIONS, LLM_TOKENS, SAR_DRAFTS
from app.core.security import PERSONAS, CurrentUser, issue_token
from app.db.models import ActionLog
from app.llm.clients import LLMError
from app.services.functions import FUNCTIONS, execute_function
from app.services.sar_drafting import PROMPT_VERSION

auth = APIRouter(prefix="/api/auth", tags=["auth"])
ontology_router = APIRouter(prefix="/api/v2/ontology", tags=["ontology"])
sar_router = APIRouter(prefix="/api/sar", tags=["sar drafting"])
pipeline_router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])

SettingsDep = Annotated[Settings, Depends(get_settings)]


# --- auth ---------------------------------------------------------------------------------------


@auth.get("/personas")
async def personas() -> list[dict[str, Any]]:
    return [u.model_dump() for u in PERSONAS.values()]


@auth.post("/token", response_model=TokenResponse, response_model_by_alias=True)
async def token(body: TokenRequest, settings: SettingsDep) -> TokenResponse:
    if settings.auth_mode != "demo":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Persona tokens are disabled; use the identity provider")
    user = PERSONAS[body.persona]
    return TokenResponse(access_token=issue_token(user, settings), user=user.model_dump())


@auth.get("/me")
async def me(user: CurrentUser) -> dict[str, Any]:
    return user.model_dump()


# --- ontology metadata ------------------------------------------------------------------------------


@ontology_router.get("")
async def ontology_metadata(ontology: OntologyDep, _: CurrentUser) -> dict[str, Any]:
    return {
        "apiName": ontology.api_name,
        "displayName": ontology.display_name,
        "objectTypes": [
            {
                "apiName": ot.api_name,
                "displayName": ot.display_name,
                "pluralDisplayName": ot.plural_display_name,
                "description": ot.description,
                "primaryKey": ot.primary_key,
                "titleProperty": ot.title_property,
                "icon": ot.icon,
                "backingDataset": ot.backing_dataset,
                "properties": [
                    {
                        "apiName": p.api_name,
                        "dataType": p.type,
                        "displayName": p.display_name,
                        "description": p.description,
                        "column": p.column,
                    }
                    for p in ot.properties.values()
                ],
                "links": [
                    {
                        "apiName": ln.api_name,
                        "targetObjectType": ln.target,
                        "cardinality": ln.cardinality,
                        "linkType": ln.link_type,
                    }
                    for ln in ontology.links.get(ot.api_name, {}).values()
                ],
            }
            for ot in ontology.object_types.values()
        ],
        "actionTypes": [
            {
                "apiName": at.api_name,
                "displayName": at.display_name,
                "description": at.description,
                "parameters": [
                    {
                        "name": p.name,
                        "dataType": p.type,
                        "required": p.required,
                        "objectType": p.object_type,
                        "allowedValues": p.allowed_values,
                        "min": p.min,
                        "max": p.max,
                        "minLength": p.min_length,
                        "maxLength": p.max_length,
                    }
                    for p in at.parameters.values()
                ],
                "submissionCriteria": [c.get("message") for c in at.submission_criteria],
                "edits": at.edits,
            }
            for at in ontology.action_types.values()
        ],
        "functions": [{"apiName": n, **spec} for n, spec in FUNCTIONS.items()],
    }


# --- objects ----------------------------------------------------------------------------------------


@ontology_router.post("/objects/{object_type}/search", response_model=ObjectPage, response_model_by_alias=True)
async def search_objects(object_type: str, body: SearchRequest, store: Store, _: CurrentUser) -> ObjectPage:
    page = await store.search(
        object_type, body.where, dict(body.order_by or {}), body.page_size, body.page_token, body.select
    )
    return ObjectPage(data=page.data, next_page_token=page.next_page_token, total_count=page.total_count)


@ontology_router.post("/objects/{object_type}/aggregate")
async def aggregate_objects(object_type: str, body: AggregateRequest, store: Store, _: CurrentUser) -> dict[str, Any]:
    rows = await store.aggregate(
        object_type, body.where, body.group_by, [m.model_dump(exclude_none=True) for m in body.metrics]
    )
    return {"data": rows}


@ontology_router.get("/objects/{object_type}/{primary_key}")
async def get_object(object_type: str, primary_key: str, store: Store, _: CurrentUser) -> dict[str, Any]:
    obj = await store.get(object_type, primary_key)
    if obj is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{object_type} {primary_key!r} not found")
    return obj


@ontology_router.get(
    "/objects/{object_type}/{primary_key}/links/{link}", response_model=ObjectPage, response_model_by_alias=True
)
async def linked_objects(
    object_type: str,
    primary_key: str,
    link: str,
    store: Store,
    _: CurrentUser,
    page_size: Annotated[int, Query(alias="pageSize", ge=1, le=1000)] = 100,
    order_by: Annotated[str | None, Query(alias="orderBy")] = None,
) -> ObjectPage:
    order = None
    if order_by:
        prop, _sep, direction = order_by.partition(":")
        order = {prop: "desc" if direction == "desc" else "asc"}
    page = await store.linked(object_type, primary_key, link, page_size=page_size, order_by=order)
    return ObjectPage(data=page.data, next_page_token=page.next_page_token, total_count=page.total_count)


# --- actions ----------------------------------------------------------------------------------------


@ontology_router.post("/actions/{action_type}/apply")
async def apply_action(
    action_type: str, body: ApplyActionRequest, actions: Actions, user: CurrentUser
) -> dict[str, Any]:
    validate_only = body.options.mode == "VALIDATE_ONLY"
    try:
        out = await actions.apply(action_type, user, body.parameters, validate_only=validate_only, origin=body.origin)
    except Exception:
        ACTIONS.labels(action_type, "rejected").inc()
        raise
    if not validate_only:
        ACTIONS.labels(action_type, "applied").inc()
    if body.options.return_edits == "NONE":
        out.pop("edits", None)
    return out


@ontology_router.get("/actions/log")
async def action_log(
    session: Session,
    _: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    action_type: Annotated[str | None, Query(alias="actionType")] = None,
) -> dict[str, Any]:
    stmt = select(ActionLog).order_by(ActionLog.id.desc()).limit(limit)
    if action_type:
        stmt = stmt.where(ActionLog.action_type == action_type)
    rows = (await session.scalars(stmt)).all()
    return {
        "data": [
            {
                "id": r.id,
                "actionType": r.action_type,
                "user": r.username,
                "parameters": r.parameters,
                "status": r.status,
                "edits": r.edits,
                "message": r.message,
                "origin": r.origin,
                "createdAt": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


# --- functions ------------------------------------------------------------------------------------


@ontology_router.post("/functions/{function_name}/execute")
async def run_function(
    function_name: str, body: ExecuteFunctionRequest, store: Store, _: CurrentUser
) -> dict[str, Any]:
    return {"value": await execute_function(store, function_name, body.parameters)}


# --- SAR drafting ---------------------------------------------------------------------------------


@sar_router.get("/status")
async def sar_status(settings: SettingsDep, drafter: DrafterDep, _: CurrentUser) -> dict[str, Any]:
    fixtures = list(settings.llm_fixtures_dir.glob("*.json")) if settings.llm_fixtures_dir.exists() else []
    return {
        "mode": drafter.client.mode,
        "model": settings.llm_model,
        "effort": settings.llm_effort,
        "promptVersion": PROMPT_VERSION,
        "recordedDrafts": sorted(json.loads(f.read_text()).get("label", "") for f in fixtures),
        "businessDate": business_today().isoformat(),
    }


@sar_router.post("/cases/{case_id}/draft")
async def draft_sar(case_id: str, drafter: DrafterDep, store: Store, user: CurrentUser) -> dict[str, Any]:
    """Draft a narrative from the case evidence. Returns the draft and its validation; nothing is saved
    until the investigator submits saveSarDraft."""
    if not user.in_any(["senior_investigator", "admin"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only senior investigators draft SAR narratives")
    try:
        draft = await drafter.draft(store, case_id)
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    SAR_DRAFTS.labels(draft.source, str(draft.validation.valid).lower()).inc()
    for kind in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
        LLM_TOKENS.labels(kind).inc(int(draft.usage.get(kind) or 0))
    return {**draft.to_dict(), "citationsJson": draft.citations_json()}


# --- pipeline ---------------------------------------------------------------------------------------


def _read_json(path: Path) -> Any:
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{path.name} not found; run the pipeline build first")
    return json.loads(path.read_text())


BUILD_REPORT = re.compile(r"\d{8}T\d{12}\.json")


@pipeline_router.get("/builds")
async def builds(
    settings: SettingsDep, _: CurrentUser, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> dict[str, Any]:
    reports_dir = settings.dataset_root / "_reports"
    # Only build reports (named by build id); latest.json and benchmarks.json share the folder.
    files = (
        sorted((p for p in reports_dir.glob("*.json") if BUILD_REPORT.fullmatch(p.name)), reverse=True)[:limit]
        if reports_dir.exists()
        else []
    )
    return {"data": [json.loads(p.read_text()) for p in files]}


@pipeline_router.get("/lineage")
async def lineage(settings: SettingsDep, _: CurrentUser) -> dict[str, Any]:
    data: dict[str, Any] = _read_json(settings.dataset_root / "_lineage.json")
    return data


@pipeline_router.get("/datasets")
async def datasets(settings: SettingsDep, _: CurrentUser) -> dict[str, Any]:
    from foundry_local.store import DatasetStore

    store = DatasetStore(settings.dataset_root)
    out = []
    for path in store.list_datasets():
        txns = store.transactions(path)
        out.append(
            {
                "path": path,
                "transactions": len(txns),
                "lastTransaction": txns[-1] if txns else None,
                "rows": store.scan(path).select("*").collect().height,
            }
        )
    return {"data": out}


def _read_dataset(settings: Settings, path: str) -> Any:
    from foundry_local.store import DatasetStore

    store = DatasetStore(settings.dataset_root)
    if path not in store.list_datasets():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{path} not built yet; run the pipeline first")
    return store.read(path)


@pipeline_router.get("/model-report")
async def model_report(settings: SettingsDep, _: CurrentUser) -> dict[str, Any]:
    """Alert-model backtest from the latest build: summary metrics, feature importance, PR curves."""
    from aml_investigations import paths

    df = _read_dataset(settings, paths.MODEL_REPORT)
    out: dict[str, Any] = {"summary": {}, "importance": [], "prCurveModel": [], "prCurveRules": []}
    for row in df.iter_rows(named=True):
        if row["section"] == "summary":
            out["summary"][row["key"]] = row["value"]
        elif row["section"] == "importance":
            out["importance"].append({"feature": row["key"], "value": row["value"]})
        elif row["section"] == "pr_curve_model":
            out["prCurveModel"].append({"recall": row["value"], "precision": row["value2"]})
        elif row["section"] == "pr_curve_rules":
            out["prCurveRules"].append({"recall": row["value"], "precision": row["value2"]})
    return out


@pipeline_router.get("/er-model")
async def er_model(settings: SettingsDep, _: CurrentUser) -> dict[str, Any]:
    """Fellegi-Sunter parameters learned by the entity-resolution model (m, u and match weight per level)."""
    from aml_investigations import paths

    df = _read_dataset(settings, paths.ER_MODEL)
    return {"data": df.to_dicts()}


@pipeline_router.get("/benchmarks")
async def benchmarks(settings: SettingsDep, _: CurrentUser) -> dict[str, Any]:
    """Results of `make bench` against the synthetic ground truth, if it has been run."""
    data: dict[str, Any] = _read_json(settings.dataset_root / "_reports" / "benchmarks.json")
    return data
