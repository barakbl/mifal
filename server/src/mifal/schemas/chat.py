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


class DraftChatResponse(BaseModel):
    reply: str
    proposal: DraftProposal | None = None
    #: only for a big task of differently scoped features: the tasks to split it into (empty = no split)
    split: list[SplitTask] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)
    board_ops: list[BoardOp] = Field(default_factory=list, max_length=40)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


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


GrillLevel = Literal["quick", "normal", "deep"]


#: how many questions each level asks
GRILL_QUESTIONS: dict[str, int] = {"quick": 3, "normal": 6, "deep": 10}


class FeatureGrillInput(BaseModel):
    """The feature being designed: the design issue's title and body."""

    title: str = Field("", max_length=200)
    body: str = Field("", max_length=20_000)
    number: int | None = Field(None, ge=1)


class GrillContext(BaseModel):
    """What the chat is about: a ticket draft (`kind` ticket), the workflow graph being edited (`kind` workflow) or a
    feature to design (`kind` feature: the design issue's title and body)."""

    kind: Literal["ticket", "workflow", "feature"]
    draft: DraftChatRequest | None = None
    graph: WorkflowGraph | None = None
    feature: FeatureGrillInput | None = None

    @model_validator(mode="after")
    def _matches_kind(self) -> "GrillContext":
        if self.kind == "feature":
            if self.feature is None or self.draft is not None or self.graph is not None:
                raise ValueError("a feature grill needs `feature` and no `draft` or `graph`")
            return self
        if self.feature is not None:
            raise ValueError("`feature` is only for a feature grill")
        if self.kind == "ticket" and (self.draft is None or self.graph is not None):
            raise ValueError("a ticket grill needs `draft` and no `graph`")
        if self.kind == "workflow":
            if self.graph is None or self.draft is not None:
                raise ValueError("a workflow grill needs `graph` and no `draft`")
            if len(self.graph.nodes) > 200 or len(self.graph.edges) > 600:
                raise ValueError("the workflow is too large to grill (200 nodes, 600 connections at most)")
        return self


class GrillOption(BaseModel):
    id: str = Field(max_length=64)
    label: str = Field(max_length=300)


class GrillQuestion(BaseModel):
    id: str = Field(max_length=64)
    text: str = Field(max_length=500)
    options: list[GrillOption] = Field(min_length=2, max_length=5)
    why: str = Field("", max_length=500)


class GrillQuestionsRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "normal"
    text: str = Field("", max_length=20_000)  # what the person typed in the chat input


class GrillQuestionsResponse(BaseModel):
    questions: list[GrillQuestion]


class GrillResearchRequest(BaseModel):
    context: GrillContext
    question: GrillQuestion
    text: str = Field("", max_length=20_000)


class GrillResearchResponse(BaseModel):
    suggested_option_id: str | None = None
    answer: str
    context_notes: str = ""
    model: str = ""


class GrillAnswer(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2_000)
    source: Literal["option", "custom", "research"] = "option"
    notes: str = Field("", max_length=4_000)  # context a deep research added


class GrillFinishRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "normal"
    text: str = Field("", max_length=20_000)
    answers: list[GrillAnswer] = Field(max_length=20)


class DesignScreen(BaseModel):
    name: str = Field("", max_length=120)
    purpose: str = Field("", max_length=500)
    #: empty, loading, error, many items, ...
    states: list[str] = Field(default_factory=list, max_length=12)


class DesignBrief(BaseModel):
    """What a feature grill produces (kind `feature`): the Design brief, before it is rendered as Markdown."""

    summary: str = Field("", max_length=2_000)
    goals: list[str] = Field(default_factory=list, max_length=15)
    users: list[str] = Field(default_factory=list, max_length=15)
    screens: list[DesignScreen] = Field(default_factory=list, max_length=20)
    data_shown: list[str] = Field(default_factory=list, max_length=20)
    constraints: list[str] = Field(default_factory=list, max_length=20)
    out_of_scope: list[str] = Field(default_factory=list, max_length=20)
    open_questions: list[str] = Field(default_factory=list, max_length=15)
    #: the planner's call; the person can override it
    has_ui: bool = True
    has_ui_reason: str = Field("", max_length=500)


class SaveBriefRequest(BaseModel):
    markdown: str = Field(max_length=60_000)
    has_ui: bool = True


class BriefState(BaseModel):
    """`GET/PUT /issues/{n}/design/brief`."""

    markdown: str = ""
    has_ui: bool = True
    comment_url: str | None = None
    #: demos exist: an edit is a change request to the editing stage
    has_demos: bool = False
    updated_at: str | None = None


class GrillFinishResponse(BaseModel):
    summary: str
    suggestions: list[str] = Field(default_factory=list)
    #: nothing is applied: the person approves a proposal in the chat (ticket kind / workflow kind)
    proposal_draft: DraftProposal | None = None
    proposal_graph: WorkflowGraph | None = None
    #: the feature kind: the Design brief instead of a ticket draft
    brief: DesignBrief | None = None
    #: the brief rendered with the fixed sections, ready for the editor
    brief_markdown: str | None = None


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
