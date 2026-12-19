from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.ontology.actions import ActionService
from app.ontology.registry import Ontology, get_ontology
from app.ontology.store import ObjectStore
from app.services.sar_drafting import SarDrafter

Session = Annotated[AsyncSession, Depends(get_session)]
OntologyDep = Annotated[Ontology, Depends(get_ontology)]


def get_store(session: Session, ontology: OntologyDep) -> ObjectStore:
    return ObjectStore(session, ontology)


def get_actions(session: Session, ontology: OntologyDep) -> ActionService:
    return ActionService(session, ontology)


def get_drafter(request: Request) -> SarDrafter:
    drafter: SarDrafter = request.app.state.drafter
    return drafter


Store = Annotated[ObjectStore, Depends(get_store)]
Actions = Annotated[ActionService, Depends(get_actions)]
DrafterDep = Annotated[SarDrafter, Depends(get_drafter)]
