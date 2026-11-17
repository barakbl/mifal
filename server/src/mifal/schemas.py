"""Pydantic models mirroring web/src/lib/api/types.ts (the shared contract)."""

from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

FACTORY_NAME_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$"
FACTORY_NAME_RE = re.compile(FACTORY_NAME_PATTERN)

NodeType = Literal["start", "agent", "check", "join", "end"]
Outcome = Literal["done", "pass", "fail"]

NODE_OUTCOMES: dict[str, list[str]] = {
    "start": ["done"],
    "agent": ["done"],
    "check": ["pass", "fail"],
    "join": ["pass", "fail"],
    "end": [],
}

FactoryName = Annotated[str, Field(pattern=FACTORY_NAME_PATTERN)]


class Position(BaseModel):
    x: float
    y: float


class _BaseNode(BaseModel):
    id: str
    name: str
    position: Position


class StartNode(_BaseNode):
    type: Literal["start"]
    trigger_label: str = "mifal:ready"


class AgentNode(_BaseNode):
    type: Literal["agent"]
    agent: str | None = None
    model: str | None = None


class CheckNode(_BaseNode):
    type: Literal["check"]
    check_id: int | None = None


class JoinNode(_BaseNode):
    """Waits for every incoming branch; emits pass if all approved, fail if any requested changes."""

    type: Literal["join"]


class EndNode(_BaseNode):
    type: Literal["end"]
    final_label: str | None = "mifal:done"


FactoryNode = Annotated[
    Union[StartNode, AgentNode, CheckNode, JoinNode, EndNode], Field(discriminator="type")
]


class FactoryEdge(BaseModel):
    id: str
    source: str
    target: str
    outcome: Outcome
    label: str | None = None
    max_retries: int | None = None


class Factory(BaseModel):
    schema_version: Literal[1] = 1
    name: str
    description: str = ""
    nodes: list[FactoryNode] = Field(default_factory=list)
    edges: list[FactoryEdge] = Field(default_factory=list)


class FactorySummary(BaseModel):
    name: str
    description: str
    node_count: int
    updated_at: str
    has_draft: bool


class FactoryDetail(BaseModel):
    name: str
    factory: Factory
    updated_at: str
    draft: Factory | None = None
    draft_updated_at: str | None = None


class _CreateBase(BaseModel):
    name: FactoryName


class CreateEmpty(_CreateBase):
    source: Literal["empty"]


class CreateTemplate(_CreateBase):
    source: Literal["template"]


class CreateCopy(_CreateBase):
    source: Literal["copy"]
    copy_from: FactoryName


class CreateContent(_CreateBase):
    source: Literal["content"]
    factory: Factory


CreateFactoryRequest = Annotated[
    Union[CreateEmpty, CreateTemplate, CreateCopy, CreateContent],
    Field(discriminator="source"),
]


class DraftSaved(BaseModel):
    draft_updated_at: str


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: Literal[True] = True
    version: str


class AgentSummary(BaseModel):
    file: str
    name: str
    description: str
    model: str | None = None


class AgentDetail(AgentSummary):
    content: str


class CheckSummary(BaseModel):
    id: int
    path: str
    name: str
    missing: bool
    created_at: str


class CheckDetail(CheckSummary):
    content: str | None = None


class CheckResult(BaseModel):
    status: Literal["pass", "fail"]
    summary: str
    details: dict[str, object] = Field(default_factory=dict)
