"""Schemas: common."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field
from ..models import OPUS as _M_OPUS


NodeType = Literal["start", "agent", "check", "join", "end", "research", "review", "studio", "net", "prod_verify"]


ENV_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]{0,127}$"


#: reasoning effort (the Agent SDK's EffortLevel); None = not passed (model default)
Effort = Literal["low", "medium", "high", "xhigh", "max"]


RESEARCH_DEFAULT_MODEL = _M_OPUS


class DraftSaved(BaseModel):
    draft_updated_at: str


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: Literal[True] = True
    version: str
    #: free GB on the volume of the mifal home (#359)
    disk_free_gb: float | None = None
    #: the worst lag of the server's event loop in the last 5 minutes, in ms (#1118)
    loop_lag_max_ms: float | None = None
    #: the brain vault this service uses: the CLI and the mifal-brain hooks follow it (#715)
    brain_dir: str | None = None
    #: the folder of the imported `mifal` package and HEAD of the checkout that holds it (null: not a git checkout); the
    #: review shots and the design check ask the app they started which code it runs (#1485)
    code_dir: str | None = None
    code_commit: str | None = None


#: phase 5: `waiting` = parked at a User review node (no slot, no executor; answer → queued again)
RunStatus = Literal["queued", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted"]


StepStatus = Literal["pending", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted", "skipped"]


RunKind = Literal["issue", "feedback", "explore", "review", "verify", "umbrella"]


#: per-board autonomy of Prod verify: off = no deploy, ask = a person approves each deploy, auto = deploy at once
ProdVerifyMode = Literal["off", "ask", "auto"]


Verdict = Literal["approve", "request_changes"]


FindingSeverity = Literal["blocking", "should_fix", "nice_to_have"]


AgentRole = Literal["planner", "coder", "reviewer", "explorer", "researcher", "repairer", "retro", "librarian", "orchestrator", "checker", "manager", "triager", "scrum_master", "inspector", "challenger"]


RuntimeState = Literal["running", "paused", "external", "stopped"]


TICKET_PATTERN = r"^(explore|[0-9]{1,9})$"


STEP_ID_PATTERN = r"^[0-9]{2,3}-[a-z0-9-]{1,48}$"


class TokenUsage(BaseModel):
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0


FollowUpImpact = Literal["high", "medium", "low"]


FollowUpEffort = Literal["S", "M", "L"]


FOLLOW_UP_CATEGORY_MAX = 24


ProfileStatus = Literal["verified", "partial", "failed", "unverified"]


RiskLevel = Literal["low", "medium", "high"]


ReviewKind = Literal["questions", "verify", "approval", "environment", "ticket_changed", "overlap", "studio", "net", "not_done", "web_access", "screenshots", "no_change", "more_time", "text_changed"]  # text_changed: #1471; more_time: #1405  # no_change: #1243; not_done: #710; environment: phase 6 §6; ticket_changed: #205; overlap: #206


class BoardColumn(BaseModel):
    #: phase 5: "review" = every User review node of the workflow in one column
    id: str  # "backlog" | "ready" | "node:<id>" | "group:<join id>" | "review" | "done" | "sandbox" | "deploying" | "verifying" | "verified" | "failed"
    kind: Literal["backlog", "ready", "node", "group", "review", "done", "sandbox", "deploying", "verifying", "verified", "failed"]
    title: str
    node_ids: list[str] = Field(default_factory=list)
    node_type: NodeType | None = None  # node columns
    count: int = 0


#: a GitHub login (a bot's ends in "[bot]")
GitHubLogin = Annotated[str, Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?$")]


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


REPO_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"


REPO_ID_RE = re.compile(REPO_ID_PATTERN)


RepoId = Annotated[str, Field(pattern=REPO_ID_PATTERN)]


GITHUB_SLUG_PATTERN = r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"


MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,99}$"


BRANCH_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$"


NODE_NAME_PATTERN = r"^([a-z0-9][a-z0-9._-]{0,62})?$"


WORKFLOW_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"


WORKFLOW_ID_RE = re.compile(WORKFLOW_ID_PATTERN)


WorkflowId = Annotated[str, Field(pattern=WORKFLOW_ID_PATTERN)]


TYPE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"


TypeId = Annotated[str, Field(pattern=TYPE_ID_PATTERN)]


MAX_NEW_ISSUE_TITLE = 256


MAX_NEW_ISSUE_BODY = 60_000


MAX_BATCH_TASKS = 8
