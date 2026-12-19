"""Compile OSDK 2.x-style object set filters into SQL over the JSONB object store.

Supported ``where`` syntax (mirrors ``client(Alert).where({...})``)::

    {"status": "NEW"}                                   # implicit $eq
    {"priority": {"$in": ["HIGH", "MEDIUM"]}}
    {"modelScore": {"$gte": 0.5}, "status": "NEW"}
    {"$or": [{"channel": "WIRE"}, {"amount": {"$gte": 10000}}]}
    {"$not": {"status": "CLOSED"}}
    {"caseId": {"$startsWith": "CASE-"}}, {"name": {"$containsAnyTerm": "holdings"}}, {"x": {"$isNull": True}}

Property names are validated against the ontology and values are always bound parameters, so
user- or LLM-supplied filters cannot inject SQL.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Float, and_, false, not_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import OntologyObject
from app.ontology.registry import ObjectTypeDef, OntologyError

_OPS: dict[str, Callable[[Any, Any], Any]] = {
    "$eq": operator.eq,
    "$ne": operator.ne,
    "$gt": operator.gt,
    "$gte": operator.ge,
    "$lt": operator.lt,
    "$lte": operator.le,
}
_COMPARATORS = set(_OPS)
_MAX_IN = 1000
_MAX_DEPTH = 8


def typed_property(ot: ObjectTypeDef, name: str) -> ColumnElement[Any]:
    prop = ot.prop(name)
    text: ColumnElement[Any] = OntologyObject.properties[prop.api_name].astext
    match prop.type:
        case "integer" | "double":
            return text.cast(Float)
        case "boolean":
            return text.cast(Boolean)
        case "timestamp":
            return text.cast(DateTime)
        case "date":
            return text.cast(Date)
        case _:
            # no cast: `properties->>'x'` is already text, and an uncast expression matches the
            # expression indexes the seed builds for indexedProperties
            return text


def coerce(ot: ObjectTypeDef, name: str, value: Any) -> Any:
    prop = ot.prop(name)
    if value is None:
        return None
    try:
        match prop.type:
            case "integer" | "double":
                if isinstance(value, bool):
                    raise TypeError
                return float(value)
            case "boolean":
                if not isinstance(value, bool):
                    raise TypeError
                return value
            case "timestamp":
                return value if isinstance(value, datetime) else datetime.fromisoformat(str(value).rstrip("Z"))
            case "date":
                return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
            case _:
                return str(value)
    except (TypeError, ValueError):
        raise OntologyError(f"Value {value!r} is not valid for {ot.api_name}.{name} ({prop.type})") from None


def _clause_for_property(ot: ObjectTypeDef, name: str, spec: Any) -> ColumnElement[bool]:
    col = typed_property(ot, name)
    if not isinstance(spec, dict):
        return col.is_(None) if spec is None else col == coerce(ot, name, spec)
    parts: list[ColumnElement[bool]] = []
    for op, value in spec.items():
        if op in _COMPARATORS:
            v = coerce(ot, name, value)
            clause = _OPS[op](col, v)
            parts.append(or_(clause, col.is_(None)) if op == "$ne" else clause)
        elif op == "$in":
            if not isinstance(value, list) or len(value) > _MAX_IN:
                raise OntologyError(f"$in on {name} needs a list of at most {_MAX_IN} values")
            parts.append(col.in_([coerce(ot, name, v) for v in value]) if value else false())
        elif op == "$isNull":
            parts.append(col.is_(None) if value else col.is_not(None))
        elif op == "$startsWith":
            parts.append(OntologyObject.properties[name].astext.startswith(str(value), autoescape=True))
        elif op in ("$contains", "$containsAnyTerm"):
            terms = str(value).split() if op == "$containsAnyTerm" else [str(value)]
            parts.append(or_(*[OntologyObject.properties[name].astext.icontains(t, autoescape=True) for t in terms]))
        else:
            raise OntologyError(f"Unsupported operator {op!r}")
    return and_(*parts) if parts else true()


def compile_where(ot: ObjectTypeDef, where: dict[str, Any] | None, depth: int = 0) -> ColumnElement[bool]:
    if not where:
        return true()
    if depth > _MAX_DEPTH:
        raise OntologyError("Filter nesting too deep")
    if not isinstance(where, dict):
        raise OntologyError("where must be an object")
    clauses: list[ColumnElement[bool]] = []
    for key, spec in where.items():
        if key == "$and":
            clauses.append(and_(*[compile_where(ot, w, depth + 1) for w in _as_list(spec)]))
        elif key == "$or":
            clauses.append(or_(*[compile_where(ot, w, depth + 1) for w in _as_list(spec)]))
        elif key == "$not":
            clauses.append(not_(compile_where(ot, spec, depth + 1)))
        else:
            clauses.append(_clause_for_property(ot, key, spec))
    return and_(*clauses)


def _as_list(spec: Any) -> list[dict[str, Any]]:
    if not isinstance(spec, list) or not spec:
        raise OntologyError("$and/$or take a non-empty list")
    return spec


def match_in_memory(ot: ObjectTypeDef, where: dict[str, Any] | None, obj: dict[str, Any]) -> bool:
    """Evaluate a filter against one object's properties (used for validation and tests)."""
    if not where:
        return True
    for key, spec in where.items():
        if key == "$and":
            ok = all(match_in_memory(ot, w, obj) for w in spec)
        elif key == "$or":
            ok = any(match_in_memory(ot, w, obj) for w in spec)
        elif key == "$not":
            ok = not match_in_memory(ot, spec, obj)
        else:
            ok = _match_prop(ot, key, spec, obj.get(key))
        if not ok:
            return False
    return True


def _match_prop(ot: ObjectTypeDef, name: str, spec: Any, actual: Any) -> bool:
    if not isinstance(spec, dict):
        return actual is None if spec is None else _norm(ot, name, actual) == coerce(ot, name, spec)
    a = _norm(ot, name, actual)
    for op, value in spec.items():
        if op in _COMPARATORS:
            v = coerce(ot, name, value)
            ok = _OPS[op](a, v) if op in ("$eq", "$ne") else (a is not None and _OPS[op](a, v))
        elif op == "$in":
            ok = a in [coerce(ot, name, x) for x in value]
        elif op == "$isNull":
            ok = (a is None) == bool(value)
        elif op == "$startsWith":
            ok = isinstance(a, str) and a.startswith(str(value))
        elif op == "$contains":
            ok = isinstance(a, str) and str(value).lower() in a.lower()
        elif op == "$containsAnyTerm":
            ok = isinstance(a, str) and any(t.lower() in a.lower() for t in str(value).split())
        else:
            raise OntologyError(f"Unsupported operator {op!r}")
        if not ok:
            return False
    return True


def _norm(ot: ObjectTypeDef, name: str, value: Any) -> Any:
    return None if value is None else coerce(ot, name, value)
