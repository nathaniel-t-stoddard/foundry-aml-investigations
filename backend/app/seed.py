"""Index ontology backing datasets into the object store (the local analogue of Foundry's
object indexing), then optionally put the demo into a realistic in-flight state. Run after a
pipeline build.

Edits made through Actions take precedence over datasource values (as with Foundry user edits):
objects modified or created by an action are left untouched on re-index unless ``--reset``.

The demo state is created by submitting real actions as the demo personas (escalations, a closed
alert, a SAR awaiting approval, a resolved screening hit, entity-resolution decisions), so it goes
through the same validation and audit log as anything a user does.
"""

from __future__ import annotations

import argparse
import asyncio
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any

import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import PERSONAS
from app.db.models import ActionLog, OntologyObject
from app.db.session import get_engine, get_sessionmaker
from app.ontology.actions import ActionService
from app.ontology.registry import Ontology, get_ontology
from app.ontology.store import ObjectStore
from app.services.sar_drafting import load_pack, template_draft
from foundry_local.store import DatasetStore

log = structlog.get_logger("seed")
BATCH = 1000


def _json_value(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def run_migrations() -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    command.upgrade(cfg, "head")


async def ensure_indexes(ontology: Ontology) -> list[str]:
    """One expression index per indexed property name; it serves every object type that has it."""
    names = sorted({p for ot in ontology.object_types.values() for p in ot.indexed_properties})
    async with get_sessionmaker()() as session, session.begin():
        for name in names:
            if not name.isidentifier():
                raise RuntimeError(f"Refusing to index property name {name!r}")
            await session.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS ix_prop_{name.lower()} "
                    f"ON ontology_objects (object_type, (properties->>'{name}'))"
                )
            )
    return names


async def index_objects(ontology: Ontology, store: DatasetStore, reset: bool = False) -> dict[str, int]:
    counts: dict[str, int] = {}
    async with get_sessionmaker()() as session, session.begin():
        if reset:
            await session.execute(delete(OntologyObject))
            await session.execute(delete(ActionLog))
        for ot in ontology.object_types.values():
            df = store.read(ot.backing_dataset)
            missing = [p.column for p in ot.properties.values() if p.column not in df.columns]
            if missing:
                raise RuntimeError(f"{ot.api_name}: backing dataset lacks columns {missing}")
            rows = []
            for rec in df.select([p.column for p in ot.properties.values()]).iter_rows(named=True):
                props = {p.api_name: _json_value(rec[p.column]) for p in ot.properties.values()}
                rows.append(
                    {
                        "object_type": ot.api_name,
                        "primary_key": str(props[ot.primary_key]),
                        "properties": props,
                        "version": 1,
                        "source": "dataset",
                    }
                )
            for i in range(0, len(rows), BATCH):
                stmt = insert(OntologyObject).values(rows[i : i + BATCH])
                stmt = stmt.on_conflict_do_update(
                    index_elements=["object_type", "primary_key"],
                    set_={"properties": stmt.excluded.properties},
                    where=(OntologyObject.version == 1) & (OntologyObject.source == "dataset"),
                )
                await session.execute(stmt)
            counts[ot.api_name] = len(rows)
            log.info("indexed", object_type=ot.api_name, rows=len(rows))
        await session.execute(text("ANALYZE ontology_objects"))
    return counts


async def seed_demo_state() -> list[str]:
    """Submit the actions that put the demo mid-investigation. Skipped if any action has been logged."""
    ontology = get_ontology()
    done: list[str] = []
    async with get_sessionmaker()() as session:
        if await session.scalar(select(func.count()).select_from(ActionLog)):
            return ["skipped: the action log is not empty"]
        actions = ActionService(session, ontology)
        store = ObjectStore(session, ontology)

        async def act(persona: str, action: str, **params: object) -> dict[str, object]:
            out = await actions.apply(action, PERSONAS[persona], dict(params), origin="seed")
            done.append(f"{persona}: {action} {next(iter(params.values()))}")
            result: dict[str, object] = out["result"]
            return result

        queue = (
            await store.search("Alert", where={"status": "NEW"}, order_by={"modelScore": "desc"}, page_size=200)
        ).data
        # 1. The analyst escalates the three highest-priority alerts.
        cases = []
        for alert in queue[:3]:
            res = await act(
                "analyst",
                "escalateAlert",
                alert=alert["alertId"],
                note=f"Escalating: {alert['ruleNames']}. "
                "Activity is out of line with the customer profile; needs full review.",
            )
            cases.append(str(res["caseId"]))
        # 2. ...and closes two low-scoring alerts that the customer profile explains.
        for alert in queue[-2:]:
            await act(
                "analyst",
                "dismissAlert",
                alert=alert["alertId"],
                reason="EXPLAINED_BY_CUSTOMER_PROFILE",
                note="Volumes match the customer's established business pattern over the prior five periods.",
            )
        # 3. A senior investigator writes the first case's narrative (offline template) and submits it.
        pack = await load_pack(store, cases[0])
        draft = template_draft(pack)
        await act(
            "investigator",
            "saveSarDraft",
            case=cases[0],
            narrative=draft.narrative,
            citations=draft.citations_json(),
            draftSource="TEMPLATE",
        )
        await act("investigator", "submitSarForApproval", case=cases[0])
        # 4. The funnel alert carrying a planted prompt-injection memo goes to a case for drafting.
        injected = (await store.search("Transaction", where={"memo": {"$contains": "AI REVIEWER"}}, page_size=1)).data
        if injected:
            alerts = (
                await store.search("Alert", where={"entityId": injected[0]["entityId"], "status": "NEW"}, page_size=1)
            ).data
            if alerts:
                res = await act(
                    "investigator2",
                    "escalateAlert",
                    alert=alerts[0]["alertId"],
                    note="Many small deposits from several states, then wires to a high-risk jurisdiction. "
                    "Possible funnel account.",
                )
                cases.append(str(res["caseId"]))
        # 5. Screening and entity-resolution review.
        # A name-only hit (no date of birth or country to compare) that a person looked at and cleared.
        hits = (
            await store.search(
                "ScreeningHit",
                where={"status": "OPEN", "recommendation": "NEEDS_REVIEW"},
                order_by={"screeningScore": "asc"},
                page_size=1,
            )
        ).data
        if hits:
            await act(
                "investigator",
                "resolveScreeningHit",
                hit=hits[0]["hitId"],
                resolution="FALSE_POSITIVE",
                justification="Name similarity only; nothing else on file ties this party to the listing, and its "
                "payment history shows no link to the listed program.",
            )
        cands = (
            await store.search(
                "MatchCandidate", where={"status": "PENDING"}, order_by={"matchProbability": "desc"}, page_size=2
            )
        ).data
        for cand, decision in zip(cands, ["MATCH", "NO_MATCH"], strict=False):
            await act(
                "investigator",
                "reviewMatchCandidate",
                candidate=cand["candidateId"],
                decision=decision,
                note="Checked against the account-opening documents.",
            )
    return done


async def _main(reset: bool, demo_state: bool) -> None:
    settings = get_settings()
    ontology = get_ontology()
    indexes = await ensure_indexes(ontology)
    counts = await index_objects(ontology, DatasetStore(settings.dataset_root), reset=reset)
    steps = await seed_demo_state() if demo_state else []
    await get_engine().dispose()
    print({"indexed": counts, "propertyIndexes": indexes, "demoState": steps})


def main() -> None:
    configure_logging(get_settings().log_level, json_logs=False)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="drop all objects and the action log first")
    ap.add_argument("--skip-migrations", action="store_true")
    ap.add_argument("--no-demo-state", action="store_true", help="index datasets only; submit no demo actions")
    args = ap.parse_args()
    if not args.skip_migrations:
        run_migrations()
    asyncio.run(_main(args.reset, not args.no_demo_state))


if __name__ == "__main__":
    main()
