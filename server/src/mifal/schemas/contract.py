"""Schemas: API contracts (issue #624): the fragment the Planner writes and the inventory of the repo's current API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ContractFormat = Literal["openapi", "asyncapi"]


class ContractFragment(BaseModel):
    """One contract fragment of a plan: OpenAPI 3.1 (REST) or AsyncAPI 3 (SSE, WebSocket, queues), as YAML text."""

    format: ContractFormat = "openapi"
    slug: str = ""  # folder suffix: `docs/api/<issue>-<slug>/`
    content: str = ""  # the YAML document, with JSON Schema for messages and at least one example for each
    breaking: list[str] = Field(default_factory=list)  # what it removes or changes, one line each


class ApiField(BaseModel):
    name: str
    type: str = ""
    required: bool = True


class ApiModel(BaseModel):
    name: str
    fields: list[ApiField] = Field(default_factory=list)


class ApiRoute(BaseModel):
    method: str  # GET, POST, ..., WEBSOCKET
    path: str  # the full path, `/api/repos/{repo}`
    params: list[str] = Field(default_factory=list)
    request: str = ""  # request model name
    response: str = ""  # response model name
    file: str = ""


class ApiStream(BaseModel):
    kind: Literal["sse", "websocket"] = "sse"
    path: str
    file: str = ""


class ApiConventions(BaseModel):
    error_format: str = ""
    naming: str = ""
    pagination: str = ""
    authentication: str = ""


class ApiInventory(BaseModel):
    """What the repo's API looks like at one base commit: routes, streams, bus messages, and the conventions."""

    schema_version: Literal[1] = 1
    base_sha: str = ""
    source: Literal["code", "openapi"] = "code"
    routes: list[ApiRoute] = Field(default_factory=list)
    streams: list[ApiStream] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)  # event type names
    models: list[ApiModel] = Field(default_factory=list)
    conventions: ApiConventions = Field(default_factory=ApiConventions)
