"""Schemas: chat."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from .common import MAX_BATCH_TASKS, MAX_NEW_ISSUE_BODY, MAX_NEW_ISSUE_TITLE
from .workflow import WorkflowGraph


class DraftChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class DraftProposal(BaseModel):
    """A suggested rewrite of the ticket draft (the planner's structured output)."""

    title: str = Field(max_length=MAX_NEW_ISSUE_TITLE)
    summary: str = ""
    acceptance: list[str] = Field(default_factory=list)
    context: str = ""


class BoardElement(BaseModel):
    """One whiteboard element, summarised by the client (the bot reads the board as data)."""

    id: str = Field(max_length=64)
    type: str = Field(max_length=32)
    text: str = Field("", max_length=500)
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0
    color: str = Field("", max_length=32)
    from_: str | None = Field(default=None, alias="from", max_length=64)
    to: str | None = Field(default=None, max_length=64)
    count: int | None = Field(default=None, ge=0, le=100_000)  # freehand strokes / images are only counted

    model_config = {"populate_by_name": True}


class BoardPayload(BaseModel):
    """The whiteboard as sent with a chat turn: structured elements plus an optional PNG for freehand and pictures."""

    elements: list[BoardElement] = Field(default_factory=list, max_length=200)
    image_png_b64: str | None = Field(default=None, max_length=2_000_000)


class BoardOp(BaseModel):
    """A shape or text the bot adds to the board. Arrows connect other ops (or existing elements) by id."""

    kind: Literal["rect", "ellipse", "diamond", "text", "arrow"]
    id: str | None = Field(default=None, max_length=64)
    x: float | None = None
    y: float | None = None
    w: float | None = Field(default=None, ge=0, le=5000)
    h: float | None = Field(default=None, ge=0, le=5000)
    text: str = Field("", max_length=500)
    color: str | None = Field(default=None, max_length=32)
    from_: str | None = Field(default=None, alias="from", max_length=64)
    to: str | None = Field(default=None, max_length=64)

    model_config = {"populate_by_name": True}


class ChatSkillRef(BaseModel):
    """The skill a chat turn runs (docs/skills.md, "Running skills in chats"). The client resends it on every turn
    while the skill stays loaded; the server re-checks it each time."""

    id: str = Field(max_length=64)
    args: str = Field("", max_length=2_000)
    #: false on the turn that starts the skill (it gets the args), true on the later turns that keep it loaded
    resume: bool = False


class ChatQuestionOption(BaseModel):
    id: str = Field(max_length=64)
    label: str = Field(max_length=300)


class ChatQuestion(BaseModel):
    """A question a skill asks, shown as a selectable card."""

    id: str = Field(max_length=64)
    question: str = Field(max_length=500)
    options: list[ChatQuestionOption] = Field(default_factory=list, max_length=6)


class DraftChatRequest(BaseModel):
    """`POST /issues/draft/chat` body: stateless; the client sends the draft and the conversation so far."""

    title: str = Field("", max_length=MAX_NEW_ISSUE_TITLE)
    summary: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    acceptance: list[str] = Field(default_factory=list, max_length=50)
    context: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    board: BoardPayload | None = None
    skill: ChatSkillRef | None = None


class SplitTask(DraftProposal):
    """One task of a suggested split; `blocked_by` holds 0-based indexes of the other tasks in the list."""

    blocked_by: list[int] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)


#: the signs a premortem risk may name: what the risk would look like in the run, from what mifal can observe
PREMORTEM_SIGNS: tuple[str, ...] = (
    "planner_question", "check_failed:tests", "check_failed:lint", "check_failed:typecheck", "check_failed:e2e",
    "check_failed:other", "review_blocking", "send_back", "merge_conflict", "environment", "timeout", "flaky_test",
    "after_merge",
)
PremortemSign = Literal[
    "planner_question", "check_failed:tests", "check_failed:lint", "check_failed:typecheck", "check_failed:e2e",
    "check_failed:other", "review_blocking", "send_back", "merge_conflict", "environment", "timeout", "flaky_test",
    "after_merge",
]
PREMORTEM_MIN_RISKS, PREMORTEM_MAX_RISKS = 3, 5


class PremortemRisk(BaseModel):
    """One risk of the Premortem skill: a forecast a later ticket checks against what happened in the run."""

    risk: str = Field(max_length=300)
    why_here: str = Field(max_length=600)
    likelihood: Literal["low", "medium", "high"]
    sign: PremortemSign
    prevention: str = Field(max_length=300)


class PremortemMeta(BaseModel):
    """Which model and which skill text produced the risks (stored with them)."""

    model: str = Field("", max_length=100)
    prompt_sha: str = Field("", max_length=64)


class PremortemSave(PremortemMeta):
    """The applied risks, sent with the create or update request and stored in `premortem_risks`."""

    risks: list[PremortemRisk] = Field(default_factory=list, max_length=PREMORTEM_MAX_RISKS)


class DraftChatResponse(BaseModel):
    reply: str
    proposal: DraftProposal | None = None
    #: only for a big task of differently scoped features: the tasks to split it into (empty = no split)
    split: list[SplitTask] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)
    board_ops: list[BoardOp] = Field(default_factory=list, max_length=40)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)
    #: only the Premortem skill fills these (3 to 5), with the model and skill text that made them
    risks: list[PremortemRisk] = Field(default_factory=list, max_length=PREMORTEM_MAX_RISKS)
    premortem: PremortemMeta | None = None


class WorkflowChatRequest(BaseModel):
    """`POST /workflows/{id}/chat` body: stateless; the client sends the graph it is editing and the conversation."""

    graph: WorkflowGraph
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    skill: ChatSkillRef | None = None

    @field_validator("graph")
    @classmethod
    def _bounded_graph(cls, g: WorkflowGraph) -> WorkflowGraph:
        if len(g.nodes) > 200 or len(g.edges) > 600:
            raise ValueError("the workflow is too large to chat about (200 nodes, 600 connections at most)")
        return g


class WorkflowChatResponse(BaseModel):
    reply: str
    #: a complete edited graph the person may apply (validated server-side); None = advice only
    proposal: WorkflowGraph | None = None
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


class FollowUpsChatRequest(BaseModel):
    """`POST /follow-ups/chat` body: stateless; the client sends the conversation so far."""

    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    skill: ChatSkillRef | None = None


class FollowUpDraft(BaseModel):
    """The drafted ticket of a pick: the same text the Preview shows and Create sends."""

    title: str = Field(max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field(max_length=MAX_NEW_ISSUE_BODY)


class FollowUpPick(BaseModel):
    title: str
    why: str
    impact: str = ""
    effort: str = ""
    files: list[str] = Field(default_factory=list, max_length=20)
    source_ids: list[int] = Field(default_factory=list, max_length=50)
    draft: FollowUpDraft


class FollowUpFixed(BaseModel):
    id: int
    summary: str = ""
    reason: str = ""


class FollowUpsChatResponse(BaseModel):
    reply: str
    picks: list[FollowUpPick] = Field(default_factory=list, max_length=5)
    already_fixed: list[FollowUpFixed] = Field(default_factory=list, max_length=100)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


GrillLevel = Literal["shallow", "in_depth"]
#: the levels of the old UI, accepted for one release
_LEGACY_LEVELS = {"quick": "shallow", "normal": "in_depth", "deep": "in_depth"}

#: shallow: one round of at most 5 questions. In depth: 8 a round, 6 rounds, 30 questions (all enforced on the server)
GRILL_SHALLOW_MAX = 5
GRILL_ROUND_MAX, GRILL_ROUNDS_MAX, GRILL_TOTAL_MAX = 8, 6, 30


def _legacy_level(v: Any) -> Any:
    return _LEGACY_LEVELS.get(v, v) if isinstance(v, str) else v


class FeatureGrillInput(BaseModel):
    """The feature a design grill is about."""

    title: str = Field(max_length=300)
    description: str = Field("", max_length=20_000)
    #: the design issue's body as written, sent as its own section so an emptied box does not lose it
    ticket: str = Field("", max_length=60_000)


class BriefScreen(BaseModel):
    name: str = Field(max_length=200)
    purpose: str = Field("", max_length=1_000)
    states: list[str] = Field(default_factory=list, max_length=20)


class DesignBrief(BaseModel):
    """What a design grill produces for a feature (docs/design-studio.md)."""

    title: str = Field(max_length=300)
    goals: list[str] = Field(default_factory=list, max_length=30)
    users: list[str] = Field(default_factory=list, max_length=30)
    screens: list[BriefScreen] = Field(default_factory=list, max_length=30)
    data_shown: list[str] = Field(default_factory=list, max_length=40)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    out_of_scope: list[str] = Field(default_factory=list, max_length=30)
    open_questions: list[str] = Field(default_factory=list, max_length=30)
    #: the planner's call; the person can override it
    has_ui: bool = True


class GrillContext(BaseModel):
    """What the chat is about: a ticket draft (`kind` ticket) or the workflow graph being edited (`kind` workflow)."""

    kind: Literal["ticket", "workflow", "feature"]
    draft: DraftChatRequest | None = None
    graph: WorkflowGraph | None = None
    feature: FeatureGrillInput | None = None

    @model_validator(mode="after")
    def _matches_kind(self) -> "GrillContext":
        if self.kind == "ticket" and (self.draft is None or self.graph is not None or self.feature is not None):
            raise ValueError("a ticket grill needs `draft` and no `graph`")
        if self.kind == "feature" and (self.feature is None or self.draft is not None or self.graph is not None):
            raise ValueError("a feature grill needs `feature` and no `draft` or `graph`")
        if self.kind == "workflow":
            if self.graph is None or self.draft is not None or self.feature is not None:
                raise ValueError("a workflow grill needs `graph` and no `draft`")
            if len(self.graph.nodes) > 200 or len(self.graph.edges) > 600:
                raise ValueError("the workflow is too large to grill (200 nodes, 600 connections at most)")
        return self


class GrillOption(BaseModel):
    id: str = Field(max_length=64)
    label: str = Field(max_length=300)


class GrillPick(BaseModel):
    """A recommended or runner-up answer: an option id and one line on why."""

    option_id: str = Field(max_length=64)
    why: str = Field("", max_length=300)


class GrillQuestion(BaseModel):
    id: str = Field(max_length=64)
    text: str = Field(max_length=500)
    options: list[GrillOption] = Field(min_length=2, max_length=5)
    why: str = Field("", max_length=500)
    recommended: GrillPick | None = None
    runner_up: GrillPick | None = None


class GrillAnswer(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2_000)
    source: Literal["option", "custom", "research"] = "option"
    notes: str = Field("", max_length=4_000)  # context a deep research added
    pick: Literal["recommended", "runner_up", "other", "custom"] | None = None


class GrillRound(BaseModel):
    """An earlier round: the questions asked and the answers heard (a skipped question has no answer)."""

    questions: list[GrillQuestion] = Field(max_length=GRILL_ROUND_MAX)
    answers: list[GrillAnswer] = Field(default_factory=list, max_length=GRILL_ROUND_MAX)


class GrillQuestionsRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "in_depth"
    text: str = Field("", max_length=20_000)  # what the person typed in the chat input
    rounds: list[GrillRound] = Field(default_factory=list, max_length=GRILL_ROUNDS_MAX + 1)
    max_rounds: int | None = Field(default=None, ge=1, le=GRILL_ROUNDS_MAX)  # a lower cap on the rounds (ideas: normal = 2)

    _legacy = field_validator("level", mode="before")(_legacy_level)


class GrillQuestionsResponse(BaseModel):
    questions: list[GrillQuestion]
    round: int = 1
    done: bool = False
    reason: Literal["frontier_empty", "cap"] | None = None


class GrillResearchRequest(BaseModel):
    context: GrillContext
    question: GrillQuestion
    text: str = Field("", max_length=20_000)


class GrillResearchResponse(BaseModel):
    suggested_option_id: str | None = None
    answer: str
    context_notes: str = ""
    model: str = ""
    runner_up_option_id: str | None = None
    runner_up_why: str = ""


class GrillFinishRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "in_depth"
    text: str = Field("", max_length=20_000)
    answers: list[GrillAnswer] = Field(max_length=GRILL_TOTAL_MAX)
    #: questions still open when the person finished or the cap was reached
    open_questions: list[str] = Field(default_factory=list, max_length=GRILL_TOTAL_MAX)

    _legacy = field_validator("level", mode="before")(_legacy_level)


class GrillFinishResponse(BaseModel):
    summary: str
    suggestions: list[str] = Field(default_factory=list)
    #: nothing is applied: the person approves a proposal in the chat (ticket kind / workflow kind)
    proposal_draft: DraftProposal | None = None
    proposal_graph: WorkflowGraph | None = None
    #: the feature kind: the Design brief (instead of a ticket draft)
    brief: DesignBrief | None = None


class RunChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class RunChatRequest(BaseModel):
    """`POST /runs/{ticket}/{seq}/chat` body: stateless; the client sends the conversation so far."""

    messages: list[RunChatMessage] = Field(min_length=1, max_length=30)
    skill: ChatSkillRef | None = None


class RetryAction(BaseModel):
    """Proposed by the orchestrator; runs only when the person confirms it (`POST /issues/{n}/retry`)."""

    type: Literal["retry"] = "retry"
    mode: Literal["scratch", "resume"] = "resume"
    from_seq: int | None = Field(None, ge=1)


class OpenTicketAction(BaseModel):
    """Proposed by the orchestrator; runs only when the person confirms it (`POST /issues`, left in the Backlog)."""

    type: Literal["open_ticket"] = "open_ticket"
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)


class ManagerChatAction(BaseModel):
    """Proposed in the Discuss chat of a manager item; runs only when the owner confirms it (`POST /manager/problems/{key}/act`)."""

    type: Literal["manager_action"] = "manager_action"
    action: str = Field(min_length=1, max_length=60)
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = Field(default="", max_length=120)


RunChatAction = Annotated[RetryAction | OpenTicketAction | ManagerChatAction, Field(discriminator="type")]


class RunChatResponse(BaseModel):
    reply: str
    actions: list[RunChatAction] = Field(default_factory=list)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)
