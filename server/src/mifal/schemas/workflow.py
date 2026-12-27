"""Schemas: workflow."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field

from .common import Effort, RESEARCH_DEFAULT_MODEL, TypeId, WorkflowId


#: phase 5 (docs/research-review.md): research / ask (planner), no_changes (coder), answered (review)
Outcome = Literal["done", "pass", "fail", "research", "ask", "no_changes", "answered", "deep"]


NODE_OUTCOMES: dict[str, list[str]] = {
    "start": ["done"],
    "agent": ["done", "research", "ask", "no_changes", "deep"],  # which ones depend on the role: ROLE_OUTCOMES
    "check": ["pass", "fail"],
    "join": ["pass", "fail"],
    "end": [],
    "research": ["done"],
    "review": ["answered"],
    "net": ["answered"],  # safety net (docs/safety-net.md): the umbrella parks here like a studio
    "studio": ["answered"],  # design studio (docs/design-studio.md): parks like review
    "prod_verify": [],  # a settings-only node of the "After merge" section: it has no edges
}


#: agent outcomes by resolved role (docs/research-review.md §3, §6, §8)
ROLE_OUTCOMES: dict[str, list[str]] = {
    "planner": ["done", "research", "ask", "deep"],
    "coder": ["done", "no_changes"],
    "reviewer": ["done"],
    "explorer": ["done"],
    "researcher": ["done"],
    "repairer": ["done"],  # phase 6: synthetic steps only, never on a node
    "retro": ["done"],
    "checker": ["done"],  # synthetic "Check findings" steps only, never on a node
}


#: phase 6 (docs/repo-knowledge.md): what a check node runs, by role
CheckKind = Literal["test", "lint", "typecheck", "build", "ci", "contract", "net", "net_first"]


#: the kinds that run a command of the repo's profile; `ci` waits for GitHub instead (#393), `contract` starts the app (#624), `net` and `net_first` run the safety net (#693)
CHECK_KINDS: tuple[str, ...] = ("test", "lint", "typecheck", "build")


#: run-record node types: workflow node types + phase-6 synthetic steps (repair). Setup is `RunRecord.setup`.
StepNodeType = Literal["start", "agent", "check", "join", "end", "research", "review", "studio", "net", "repair", "prod_verify", "findings_check"]


#: synthetic target of setup (install) problems: `RunRecord.repairs`, `StepReview.target`, repair step node_id
SETUP_TARGET = "__setup__"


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
    #: node id where PR-feedback runs start (phase 2); None = second agent in flow order
    feedback_target: str | None = None


class AgentNode(_BaseNode):
    type: Literal["agent"]
    agent: str | None = None
    model: str | None = None
    #: phase 5: None = agent frontmatter `effort`, else the `default_effort` setting, else the model default
    effort: Effort | None = None
    #: read-only web access (curl GET, WebFetch); honoured only for the reviewer role
    allow_curl: bool = False
    #: git pathspec globs (e.g. ["web/**"]): the step runs only when a changed file matches; None = always
    paths: list[str] | None = None
    #: reviewers (#739): `every` = runs on every change; `panel` = the review panel rule decides (small low-risk changes
    #: skip it). None = the default of the reviewer: `panel` for Code and Security, `every` for the rest
    run_on: Literal["every", "panel"] | None = None
    #: reviewers (#1526): in an autonomous umbrella (docs/autonomous-umbrella.md) `ticket` = runs in each work ticket,
    #: `gate` = skipped there ("At the gate"). None = the default of the step (`runtime/autonomous_steps.py`)
    in_autonomous: Literal["ticket", "gate"] | None = None


class CheckNode(_BaseNode):
    type: Literal["check"]
    check_id: int | None = None
    #: phase 6: run the repo's check of this kind (profile → generic seed); wins over `check_id` when set
    check_kind: CheckKind | None = None
    #: `ci` only (#393): minutes to wait for the checks; None = the board's `checks_max_wait_min`
    wait_max_min: int | None = Field(None, ge=1, le=240)
    #: `ci` only: re-run the failed jobs once when only known flaky tests (or no test) failed
    rerun_flaky: bool = True
    #: #1526: as `AgentNode.in_autonomous`; None = the default of the check kind
    in_autonomous: Literal["ticket", "gate"] | None = None


class JoinNode(_BaseNode):
    """Waits for every incoming branch; emits pass if all approved, fail if any requested changes."""

    type: Literal["join"]
    #: review loop (#213): approvals kept across fix rounds, and one fix round when nothing is blocking
    lean_review_rounds: bool = True
    #: before a fix round, one read-only "Check findings" step checks each blocking finding against the code
    check_blocking_findings: bool = True


class EndNode(_BaseNode):
    type: Literal["end"]
    final_label: str | None = "mifal:done"
    #: False = a research end: no push, no PR; the last agent's output becomes the run's `research.md`
    deliver: bool = True


class ResearchNode(_BaseNode):
    """Phase 5: a swarm of researcher agents, one per question of the planner step that reached it (§4)."""

    type: Literal["research"]
    agent: str | None = None  # optional persona file (role researcher); None = built-in instructions
    model: str | None = RESEARCH_DEFAULT_MODEL
    effort: Effort | None = "high"
    max_agents: int = Field(10, ge=1, le=10)
    #: research steps of this node per run; afterwards the planner's `research` option is not offered
    max_rounds: int = Field(2, ge=1, le=5)
    #: adds Bash(curl:*) (GET/HEAD probes) to the researchers' tools
    allow_curl: bool = False


class ReviewNode(_BaseNode):
    """Phase 5: User review. The run waits for a person; their answer continues along `answered` (§5)."""

    type: Literal["review"]
    instructions: str | None = None  # shown above the questions / report in the review panel


class StudioNode(_BaseNode):
    """Design studio (docs/design-studio.md): the run parks here for the whole design; studio actions and a final
    Finish / Close design continue it along `answered`."""

    type: Literal["studio"]
    instructions: str | None = None  # shown on the studio page
    #: model / effort of the first build of an option and of Apply changes (None = the default, docs/design-studio.md)
    build_model: str | None = None
    build_effort: Effort | None = None
    apply_model: str | None = None
    apply_effort: Effort | None = None


class NetNode(_BaseNode):
    """Safety net (docs/safety-net.md): the umbrella run parks here while the net is built; closing the net continues it
    along `answered`."""

    type: Literal["net"]
    instructions: str | None = None  # shown on the net page


class ProdVerifyNode(_BaseNode):
    """Prod verify (docs/prod.md): the "After merge" section of the workflow. It carries settings only and has no
    edges: after the merge stage merges a PR, a `verify` run deploys the merged commit and smoke-tests prod."""

    type: Literal["prod_verify"]
    #: smoke suites to run: "api" (smoke/api.yaml), "flows" (smoke/flows) and "ticket" (the ticket's own spec).
    #: Empty = all of them
    suites: list[Literal["api", "flows", "ticket"]] = Field(default_factory=list)
    #: extra wait after the deploy, before the smoke tests
    wait_s: int = Field(0, ge=0, le=3600)
    #: what to do when the verify fails; reserved for ticket 5/6 (None = the task goes to Failed)
    on_failure: str | None = None


WorkflowNode = Annotated[
    Union[StartNode, AgentNode, CheckNode, JoinNode, EndNode, ResearchNode, ReviewNode, StudioNode, NetNode, ProdVerifyNode],
    Field(discriminator="type"),
]


class WorkflowEdge(BaseModel):
    id: str
    source: str
    target: str
    outcome: Outcome
    label: str | None = None
    max_retries: int | None = None


def _legacy_workflow_slug(name: str) -> str:
    """The workflow id an old (phase-3) factory name maps to; read-time compatibility."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64].strip("-") or "workflow"


def _map_factory_name(data: Any, *, with_version: bool) -> Any:
    """Read-time compatibility: a phase-3 `factory_name` becomes `workflow_id` (slug) [+ `workflow_version` 1]."""
    if isinstance(data, dict) and "factory_name" in data:
        data = dict(data)
        name = data.pop("factory_name")
        if name and not data.get("workflow_id"):
            data["workflow_id"] = _legacy_workflow_slug(name)
            if with_version and data.get("workflow_version") is None:
                data["workflow_version"] = 1
    return data


CLAIM_LABEL_PREFIX = "mifal:wf:"


#: curated lucide icon names a workflow type may use (the web maps each to its component)
WORKFLOW_ICONS: tuple[str, ...] = (
    "code", "gauge", "bug", "shield", "rocket", "book-open", "flask-conical", "chart-line", "database", "globe",
    "palette", "wrench", "zap", "file-text", "message-square", "package", "git-pull-request", "bot",
    "sparkles", "layers", "activity", "bell", "lock", "search",
)


#: palette token names (the web maps each to theme-aware classes)
WORKFLOW_COLORS: tuple[str, ...] = ("slate", "blue", "green", "amber", "red", "violet", "pink", "teal")


WorkflowIcon = Literal[
    "code", "gauge", "bug", "shield", "rocket", "book-open", "flask-conical", "chart-line", "database", "globe",
    "palette", "wrench", "zap", "file-text", "message-square", "package", "git-pull-request", "bot",
    "sparkles", "layers", "activity", "bell", "lock", "search",
]


WorkflowColor = Literal["slate", "blue", "green", "amber", "red", "violet", "pink", "teal"]


class WorkflowGraph(BaseModel):
    """The versioned part of a workflow: `versions/v<N>.yaml` `graph:` and `.draft.yaml`.
    Ignores unknown keys so phase-3 factory files (with name/description) load as graphs."""

    model_config = ConfigDict(extra="ignore")
    schema_version: Literal[1, 2] = 2
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)


class WorkflowMeta(BaseModel):
    """`workflow.yaml`. Everything but `id`/`created_at` is editable; none of it is versioned."""

    id: WorkflowId
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    type: TypeId
    created_at: str
    active_version: int | None = Field(None, ge=1)
    #: backlog narrowing: unclaimed issues must carry ALL of these labels to show on this workflow's backlog
    filter_labels: list[str] = Field(default_factory=list)
    #: what the Backlog shows: `labeled` = only the tickets claimed for this board (`mifal:wf:<id>`); `all` also lists
    #: the open unclaimed tickets that carry every `filter_labels` (the pre-#522 behaviour)
    backlog: Literal["labeled", "all"] = "labeled"


class WorkflowVersionInfo(BaseModel):
    version: int = Field(ge=1)
    created_at: str
    note: str | None = None
    node_count: int = 0


class WorkflowVersion(WorkflowVersionInfo):
    """`versions/v<N>.yaml` (immutable)."""

    graph: WorkflowGraph


class _CreateWorkflowBase(BaseModel):
    id: WorkflowId
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    type: TypeId


class CreateWorkflowTemplate(_CreateWorkflowBase):
    source: Literal["template"]
    #: phase 5: template id within the type (`seeds/templates/<type>/<id>.yaml`); None = the type's first
    template: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")


class CreateWorkflowEmpty(_CreateWorkflowBase):
    source: Literal["empty"]


class CreateWorkflowCopy(_CreateWorkflowBase):
    source: Literal["copy"]
    copy_from: WorkflowId


class CreateWorkflowImport(_CreateWorkflowBase):
    source: Literal["import"]
    from_repo: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
    from_workflow: WorkflowId
    from_version: int | None = Field(None, ge=1)  # None = latest


class CreateWorkflowContent(_CreateWorkflowBase):
    source: Literal["content"]
    graph: WorkflowGraph


CreateWorkflowRequest = Annotated[
    Union[CreateWorkflowTemplate, CreateWorkflowEmpty, CreateWorkflowCopy, CreateWorkflowImport, CreateWorkflowContent],
    Field(discriminator="source"),
]


class UpdateWorkflowRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, min_length=1, max_length=200)
    type: TypeId | None = None
    filter_labels: list[str] | None = None
    backlog: Literal["labeled", "all"] | None = None


class PublishRequest(BaseModel):
    graph: WorkflowGraph
    note: str | None = Field(None, max_length=500)
    activate: bool = False


class SetActiveVersionRequest(BaseModel):
    version: int | None = Field(None, ge=1)  # None = deactivate (drain)


class ClaimIssueRequest(BaseModel):
    workflow: WorkflowId


class WorkflowType(BaseModel):
    id: TypeId
    name: str = Field(min_length=1, max_length=40)
    icon: WorkflowIcon
    color: WorkflowColor
    builtin: bool = False
    #: True when a template exists for this type (`seeds/templates/<id>/*.yaml`)
    has_template: bool = False
    template_count: int = 0  # phase 5


BUILTIN_TYPES: tuple[WorkflowType, ...] = (
    WorkflowType(id="dev", name="Development", icon="code", color="blue", builtin=True, has_template=True),
    WorkflowType(id="input", name="Input", icon="gauge", color="amber", builtin=True, has_template=True),
    WorkflowType(id="research", name="Research", icon="search", color="violet", builtin=True, has_template=True),
    WorkflowType(id="release", name="Release", icon="rocket", color="green", builtin=True, has_template=True),
    WorkflowType(id="design", name="Feature design", icon="palette", color="pink", builtin=True, has_template=True),
    WorkflowType(id="net", name="Safety net", icon="shield", color="teal", builtin=True, has_template=True),
    WorkflowType(id="publish", name="Publish", icon="globe", color="slate", builtin=True, has_template=True),
)


class CreateWorkflowTypeRequest(BaseModel):
    id: TypeId | None = None  # None = slug of the name
    name: str = Field(min_length=1, max_length=40)
    icon: WorkflowIcon
    color: WorkflowColor


class UpdateWorkflowTypeRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    icon: WorkflowIcon | None = None
    color: WorkflowColor | None = None


class WorkflowTemplateInfo(BaseModel):
    """Phase 5: `GET /api/workflow-templates` item (docs/research-review.md §1)."""

    type: str
    id: str
    name: str
    description: str
    order: int = 100
    node_count: int = 0
    graph: WorkflowGraph  # check nodes have check_id null (thumbnails only)


class TypeUsage(BaseModel):
    repo: str
    workflow: str
