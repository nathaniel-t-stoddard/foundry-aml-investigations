"""Request/response models. Response shapes follow the OSDK/Ontology REST API v2 conventions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Camel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


class TokenRequest(Camel):
    persona: Literal["analyst", "investigator", "investigator2", "bsa_officer", "admin"]


class TokenResponse(Camel):
    access_token: str = Field(serialization_alias="accessToken")
    token_type: str = Field(default="bearer", serialization_alias="tokenType")
    user: dict[str, Any]


class SearchRequest(Camel):
    where: dict[str, Any] | None = None
    order_by: dict[str, Literal["asc", "desc"]] | None = Field(default=None, alias="orderBy")
    page_size: int = Field(default=100, ge=1, le=1000, alias="pageSize")
    page_token: str | None = Field(default=None, alias="pageToken")
    select: list[str] | None = None


class ObjectPage(Camel):
    data: list[dict[str, Any]]
    next_page_token: str | None = Field(serialization_alias="nextPageToken")
    total_count: int = Field(serialization_alias="totalCount")


class Metric(Camel):
    op: Literal["count", "avg", "sum", "min", "max"]
    property: str | None = None


class AggregateRequest(Camel):
    where: dict[str, Any] | None = None
    group_by: list[str] = Field(default_factory=list, alias="groupBy", max_length=3)
    metrics: list[Metric] = Field(default_factory=lambda: [Metric(op="count")], max_length=6)


class ApplyOptions(Camel):
    mode: Literal["VALIDATE_ONLY", "VALIDATE_AND_EXECUTE"] = "VALIDATE_AND_EXECUTE"
    return_edits: Literal["ALL", "NONE"] = Field(default="ALL", alias="returnEdits")


class ApplyActionRequest(Camel):
    parameters: dict[str, Any]
    options: ApplyOptions = Field(default_factory=ApplyOptions)
    origin: Literal["ui", "sar-draft", "api"] = "ui"


class ExecuteFunctionRequest(Camel):
    parameters: dict[str, Any] = Field(default_factory=dict)
