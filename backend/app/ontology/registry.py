"""Typed view of ``ontology.yaml``: object types, properties, link types, action types, functions."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml

from app.core.config import get_settings

PropertyType = Literal["string", "integer", "double", "boolean", "date", "timestamp"]


class OntologyError(ValueError):
    pass


@dataclass(frozen=True)
class PropertyDef:
    api_name: str
    column: str
    type: PropertyType
    display_name: str
    description: str | None = None


@dataclass(frozen=True)
class ObjectTypeDef:
    api_name: str
    display_name: str
    plural_display_name: str
    description: str
    primary_key: str
    title_property: str
    backing_dataset: str
    icon: str
    properties: dict[str, PropertyDef]
    indexed_properties: tuple[str, ...] = ()

    def prop(self, name: str) -> PropertyDef:
        try:
            return self.properties[name]
        except KeyError:
            raise OntologyError(f"{self.api_name} has no property {name!r}") from None


@dataclass(frozen=True)
class LinkDef:
    """A traversal from ``source`` to ``target`` (each FK link type yields two LinkDefs)."""

    api_name: str
    link_type: str
    source: str
    target: str
    cardinality: Literal["ONE", "MANY"]
    # match target.<target_property> == source.<source_property>
    source_property: str
    target_property: str


@dataclass(frozen=True)
class ParameterDef:
    name: str
    type: str
    required: bool
    object_type: str | None = None
    allowed_values: list[Any] | None = None
    min: float | None = None
    max: float | None = None
    min_length: int | None = None
    max_length: int | None = None


@dataclass(frozen=True)
class ActionTypeDef:
    api_name: str
    display_name: str
    description: str
    handler: str
    parameters: dict[str, ParameterDef]
    submission_criteria: list[dict[str, Any]]
    edits: list[str]


@dataclass
class Ontology:
    api_name: str
    display_name: str
    object_types: dict[str, ObjectTypeDef]
    links: dict[str, dict[str, LinkDef]] = field(default_factory=dict)  # source type -> link name -> def
    action_types: dict[str, ActionTypeDef] = field(default_factory=dict)
    functions: list[dict[str, Any]] = field(default_factory=list)

    def object_type(self, api_name: str) -> ObjectTypeDef:
        try:
            return self.object_types[api_name]
        except KeyError:
            raise OntologyError(f"Unknown object type {api_name!r}") from None

    def link(self, source: str, link_name: str) -> LinkDef:
        try:
            return self.links.get(source, {})[link_name]
        except KeyError:
            raise OntologyError(f"{source} has no link {link_name!r}") from None

    def action_type(self, api_name: str) -> ActionTypeDef:
        try:
            return self.action_types[api_name]
        except KeyError:
            raise OntologyError(f"Unknown action type {api_name!r}") from None

    def describe_for_llm(self) -> str:
        """Compact, deterministic schema summary (stable text, suitable for a cached prompt prefix)."""
        lines: list[str] = []
        for ot in self.object_types.values():
            props = ", ".join(f"{p.api_name}:{p.type}" for p in ot.properties.values())
            lines.append(f"- {ot.api_name} (pk {ot.primary_key}): {ot.description} Properties: {props}")
            for ln in self.links.get(ot.api_name, {}).values():
                lines.append(f"    link {ln.api_name} -> {ln.target} ({ln.cardinality})")
        lines.append("Actions:")
        for at in self.action_types.values():
            params = ", ".join(
                f"{p.name}:{p.object_type or p.type}{'' if p.required else '?'}" for p in at.parameters.values()
            )
            lines.append(f"- {at.api_name}({params}): {at.description or at.display_name}")
        return "\n".join(lines)


def _parse(raw: dict[str, Any]) -> Ontology:
    object_types: dict[str, ObjectTypeDef] = {}
    for ot in raw["objectTypes"]:
        props = {
            name: PropertyDef(
                api_name=name,
                column=spec["column"],
                type=spec["type"],
                display_name=spec.get("displayName", name),
                description=spec.get("description"),
            )
            for name, spec in ot["properties"].items()
        }
        if ot["primaryKey"] not in props:
            raise OntologyError(f"{ot['apiName']}: primary key {ot['primaryKey']} is not a property")
        indexed = tuple(ot.get("indexedProperties", []))
        for name in indexed:
            if name not in props:
                raise OntologyError(f"{ot['apiName']}: indexed property {name} is not a property")
        object_types[ot["apiName"]] = ObjectTypeDef(
            api_name=ot["apiName"],
            display_name=ot.get("displayName", ot["apiName"]),
            plural_display_name=ot.get("pluralDisplayName", ot["apiName"] + "s"),
            description=ot.get("description", ""),
            primary_key=ot["primaryKey"],
            title_property=ot.get("titleProperty", ot["primaryKey"]),
            backing_dataset=ot["backingDataset"],
            icon=ot.get("icon", "box"),
            properties=props,
            indexed_properties=indexed,
        )
    onto = Ontology(raw["ontology"]["apiName"], raw["ontology"]["displayName"], object_types)

    for lt in raw.get("linkTypes", []):
        src, dst, fk = lt["from"], lt["to"], lt["foreignKey"]
        if fk not in object_types[src].properties:
            raise OntologyError(f"link {lt['apiName']}: {src} has no property {fk}")
        dst_pk = object_types[dst].primary_key
        onto.links.setdefault(src, {})[lt["fromLinkName"]] = LinkDef(
            lt["fromLinkName"], lt["apiName"], src, dst, "ONE", fk, dst_pk
        )
        onto.links.setdefault(dst, {})[lt["toLinkName"]] = LinkDef(
            lt["toLinkName"], lt["apiName"], dst, src, "MANY", object_types[dst].primary_key, fk
        )

    for at in raw.get("actionTypes", []):
        params = {
            name: ParameterDef(
                name=name,
                type=spec["type"],
                required=spec.get("required", False),
                object_type=spec.get("objectType"),
                allowed_values=spec.get("allowedValues"),
                min=spec.get("min"),
                max=spec.get("max"),
                min_length=spec.get("minLength"),
                max_length=spec.get("maxLength"),
            )
            for name, spec in at["parameters"].items()
        }
        for p in params.values():
            if p.type == "objectReference" and p.object_type not in object_types:
                raise OntologyError(f"action {at['apiName']}: unknown object type {p.object_type}")
        onto.action_types[at["apiName"]] = ActionTypeDef(
            api_name=at["apiName"],
            display_name=at.get("displayName", at["apiName"]),
            description=at.get("description", ""),
            handler=at["handler"],
            parameters=params,
            submission_criteria=at.get("submissionCriteria", []),
            edits=at.get("edits", []),
        )
    onto.functions = raw.get("functions", [])
    return onto


def load_ontology(path: Path) -> Ontology:
    return _parse(yaml.safe_load(path.read_text()))


@lru_cache
def get_ontology() -> Ontology:
    return load_ontology(get_settings().ontology_path)
