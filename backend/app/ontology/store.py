"""Object storage operations: fetch, search/page, aggregate, link traversal and edits."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Float, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OntologyObject
from app.ontology.query import coerce, compile_where, typed_property
from app.ontology.registry import ObjectTypeDef, Ontology, OntologyError

MAX_PAGE_SIZE = 1000
_AGG: dict[str, Callable[[Any], Any]] = {"avg": func.avg, "sum": func.sum, "min": func.min, "max": func.max}


@dataclass
class Page:
    data: list[dict[str, Any]]
    next_page_token: str | None
    total_count: int


@dataclass
class Edit:
    type: Literal["addObject", "modifyObject"]
    object_type: str
    primary_key: str
    before: dict[str, Any] | None
    after: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        changed = (
            sorted(k for k in self.after if (self.before or {}).get(k) != self.after.get(k))
            if self.before is not None
            else sorted(self.after)
        )
        return {
            "type": self.type,
            "objectType": self.object_type,
            "primaryKey": self.primary_key,
            "changedProperties": changed,
            "before": {k: (self.before or {}).get(k) for k in changed} if self.before is not None else None,
            "after": {k: self.after.get(k) for k in changed},
        }


def _encode_token(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode()).decode()


def _decode_token(token: str | None) -> int:
    if not token:
        return 0
    try:
        offset = int(json.loads(base64.urlsafe_b64decode(token.encode()))["o"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise OntologyError("Invalid page token") from None
    if offset < 0:
        raise OntologyError("Invalid page token")
    return offset


def _jsonable(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _metric_value(value: Any) -> Any:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float | Decimal):
        return round(float(value), 3)
    return _jsonable(value)


class ObjectStore:
    def __init__(self, session: AsyncSession, ontology: Ontology) -> None:
        self.session = session
        self.ontology = ontology

    @staticmethod
    def _shape(ot: ObjectTypeDef, row: OntologyObject, select_: list[str] | None = None) -> dict[str, Any]:
        props = row.properties if not select_ else {k: row.properties.get(k) for k in select_}
        return {
            "$apiName": ot.api_name,
            "$primaryKey": row.primary_key,
            "$title": row.properties.get(ot.title_property),
            **props,
        }

    async def get(self, object_type: str, pk: str) -> dict[str, Any] | None:
        ot = self.ontology.object_type(object_type)
        row = await self.session.get(OntologyObject, (object_type, pk))
        return self._shape(ot, row) if row else None

    async def get_many(self, object_type: str, pks: list[str]) -> dict[str, dict[str, Any]]:
        ot = self.ontology.object_type(object_type)
        if not pks:
            return {}
        rows = await self.session.scalars(
            select(OntologyObject).where(OntologyObject.object_type == object_type, OntologyObject.primary_key.in_(pks))
        )
        return {r.primary_key: self._shape(ot, r) for r in rows}

    async def search(
        self,
        object_type: str,
        where: dict[str, Any] | None = None,
        order_by: dict[str, str] | None = None,
        page_size: int = 100,
        page_token: str | None = None,
        select_: list[str] | None = None,
    ) -> Page:
        ot = self.ontology.object_type(object_type)
        if not 1 <= page_size <= MAX_PAGE_SIZE:
            raise OntologyError(f"pageSize must be between 1 and {MAX_PAGE_SIZE}")
        for name in select_ or []:
            ot.prop(name)
        offset = _decode_token(page_token)
        cond = (OntologyObject.object_type == object_type) & compile_where(ot, where)
        stmt = select(OntologyObject).where(cond)
        for name, direction in (order_by or {}).items():
            col = typed_property(ot, name)
            stmt = stmt.order_by(col.desc().nulls_last() if direction == "desc" else col.asc().nulls_last())
        stmt = stmt.order_by(OntologyObject.primary_key).offset(offset).limit(page_size + 1)
        rows = list(await self.session.scalars(stmt))
        total = await self.session.scalar(select(func.count()).select_from(OntologyObject).where(cond)) or 0
        has_more = len(rows) > page_size
        return Page(
            data=[self._shape(ot, r, select_) for r in rows[:page_size]],
            next_page_token=_encode_token(offset + page_size) if has_more else None,
            total_count=int(total),
        )

    async def aggregate(
        self,
        object_type: str,
        where: dict[str, Any] | None = None,
        group_by: list[str] | None = None,
        metrics: list[dict[str, str]] | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """``metrics``: [{"op": "count"}, {"op": "avg"|"sum"|"min"|"max", "property": "amount"}]."""
        ot = self.ontology.object_type(object_type)
        group_by = group_by or []
        metrics = metrics or [{"op": "count"}]
        group_cols = [OntologyObject.properties[g].astext.label(g) for g in group_by if ot.prop(g)]
        agg_cols = []
        for m in metrics:
            op = m.get("op")
            if op == "count":
                agg_cols.append(func.count().label("$count"))
                continue
            prop = ot.prop(m.get("property", ""))
            if op not in {"avg", "sum", "min", "max"}:
                raise OntologyError(f"Unsupported metric {op!r}")
            if op in {"avg", "sum"} and prop.type not in {"integer", "double"}:
                raise OntologyError(f"{op} requires a numeric property, {prop.api_name} is {prop.type}")
            col = typed_property(ot, prop.api_name)
            agg_cols.append(_AGG[op](col).label(f"{op}:{prop.api_name}"))
        stmt = (
            select(*group_cols, *agg_cols)
            .where((OntologyObject.object_type == object_type) & compile_where(ot, where))
            .group_by(*group_cols)
            .order_by(func.count().desc())
            .limit(limit)
        )
        rows = (await self.session.execute(stmt)).mappings().all()
        out = []
        for r in rows:
            group = {g: (coerce(ot, g, r[g]) if r[g] is not None else None) for g in group_by}
            values = {k: _metric_value(v) for k, v in r.items() if k not in group_by}
            out.append({"group": {k: _jsonable(v) for k, v in group.items()}, **values})
        return out

    async def linked(
        self,
        object_type: str,
        pk: str,
        link_name: str,
        page_size: int = 100,
        where: dict[str, Any] | None = None,
        order_by: dict[str, str] | None = None,
    ) -> Page:
        link = self.ontology.link(object_type, link_name)
        source = await self.get(object_type, pk)
        if source is None:
            raise OntologyError(f"{object_type} {pk!r} not found")
        key = source.get(link.source_property)
        if key is None:
            return Page([], None, 0)
        cond: dict[str, Any] = {link.target_property: key}
        return await self.search(
            link.target, {"$and": [cond, where]} if where else cond, order_by=order_by, page_size=page_size
        )

    # -- edits (used by action handlers inside a transaction) ---------------------------------
    def _validate_props(self, ot: ObjectTypeDef, props: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for k, v in props.items():
            ot.prop(k)
            clean[k] = _jsonable(coerce(ot, k, v)) if v is not None else None
            if ot.prop(k).type == "integer" and clean[k] is not None:
                clean[k] = int(clean[k])
        return clean

    async def create(self, object_type: str, props: dict[str, Any]) -> Edit:
        ot = self.ontology.object_type(object_type)
        clean = self._validate_props(ot, props)
        pk = clean.get(ot.primary_key)
        if pk is None:
            raise OntologyError(f"{object_type} requires primary key {ot.primary_key}")
        full = {name: clean.get(name) for name in ot.properties}
        stmt = insert(OntologyObject).values(
            object_type=object_type, primary_key=str(pk), properties=full, source="action"
        )
        await self.session.execute(stmt)
        return Edit("addObject", object_type, str(pk), None, full)

    async def modify(self, object_type: str, pk: str, patch: dict[str, Any]) -> Edit:
        ot = self.ontology.object_type(object_type)
        row = await self.session.get(OntologyObject, (object_type, pk), with_for_update=True)
        if row is None:
            raise OntologyError(f"{object_type} {pk!r} not found")
        before = dict(row.properties)
        after = {**before, **self._validate_props(ot, patch)}
        await self.session.execute(
            update(OntologyObject)
            .where(OntologyObject.object_type == object_type, OntologyObject.primary_key == pk)
            .values(properties=after, version=OntologyObject.version + 1)
        )
        row.properties = after
        return Edit("modifyObject", object_type, pk, before, after)

    async def count(self, object_type: str, where: dict[str, Any] | None = None) -> int:
        ot = self.ontology.object_type(object_type)
        stmt = (
            select(func.count())
            .select_from(OntologyObject)
            .where((OntologyObject.object_type == object_type) & compile_where(ot, where))
        )
        return int(await self.session.scalar(stmt) or 0)

    async def numeric(self, object_type: str, prop: str, op: str, where: dict[str, Any] | None = None) -> float | None:
        ot = self.ontology.object_type(object_type)
        col = OntologyObject.properties[prop].astext.cast(Float)
        v = await self.session.scalar(
            select(_AGG[op](col)).where((OntologyObject.object_type == object_type) & compile_where(ot, where))
        )
        return float(v) if v is not None else None
