"""Persistence for the Ontology emulator.

Objects of every type live in one JSONB-backed table, the way Foundry's object storage indexes
backing datasets into a uniform object store. The ontology registry (YAML) supplies the schema, so
new object types need no migration. Action submissions are logged append-only for audit.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class OntologyObject(Base):
    __tablename__ = "ontology_objects"

    object_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    primary_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="dataset")  # dataset | action
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # Property indexes are expression indexes declared per object type in ontology.yaml
    # (indexedProperties) and created by the seed job, so adding one needs no migration.


class ActionLog(Base):
    __tablename__ = "action_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action_type: Mapped[str] = mapped_column(String(64), index=True)
    username: Mapped[str] = mapped_column(String(64), index=True)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))  # APPLIED | REJECTED | FAILED
    edits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(String(32), default="ui")  # ui | sar-draft | api | seed
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
