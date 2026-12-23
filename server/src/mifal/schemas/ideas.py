"""Schemas: ideas (the Ideas page, `mifal idea …`)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .chat import BoardOp

IdeaMaturity = Literal["spark", "shaping", "ready", "in_work", "closed"]
IdeaStatus = Literal["active", "needs_you", "parked"]
IdeaSource = Literal["page", "header", "cli", "telegram", "run", "claude", "surprise"]

MAX_IDEA_TEXT = 2000


class IdeaNote(BaseModel):
    id: int
    text: str
    via: str = "page"
    created_at: str


IdeaLinkKind = Literal["url", "ticket", "brain", "idea"]
TicketState = Literal["open", "closed", "merged"]


class IdeaFile(BaseModel):
    id: int
    name: str
    mime: str
    size: int
    is_image: bool = False
    created_at: str


class IdeaLink(BaseModel):
    id: int
    kind: IdeaLinkKind
    target: str
    label: str = ""


IdeaTicketStep = Literal["ticket", "queued", "running", "pr", "merged"]


class IdeaTicket(BaseModel):
    """Where one ticket of an In work idea stands (#1304): the board, its column, the PR and the step."""

    number: int
    title: str = ""
    state: TicketState | None = None
    column: str = ""  # what the board shows for it: Ready, Queued, In progress, In review, Done, Closed
    board: str = ""
    step: IdeaTicketStep = "ticket"
    pr_number: int | None = None


class IdeaView(BaseModel):
    id: int
    title: str
    maturity: IdeaMaturity
    status: IdeaStatus
    tags: list[str] = []
    source_kind: IdeaSource
    source_detail: str = ""
    brief: str = ""
    brief_versions: int = 0
    notes: list[IdeaNote] = []
    ticket_number: int | None = None
    closed_reason: str | None = None
    ready_suggested: bool = False
    ticket_numbers: list[int] = []
    ticket_state: TicketState | None = None  # of `ticket_number`, from the issue cache
    ticket_closed_unmerged: bool = False  # the ticket was closed (wontfix): the idea does not reopen by itself
    total_cost_usd: float = 0.0
    cost_by_kind: dict[str, float] = {}  # grill | review | chat | ask, from the model calls of this idea
    files: list[IdeaFile] = []
    links: list[IdeaLink] = []
    has_sketch: bool = False
    file_count: int = 0  # all attached files (the list carries it, too, for the note's foot)
    image_count: int = 0
    ticket_column: str | None = None  # of `ticket_number`: the board column ("In review"), for the note's foot
    ticket_board: str | None = None
    tickets: list[IdeaTicket] = []  # the detail only: one per ticket of the idea
    created_at: str
    updated_at: str


class IdeaList(BaseModel):
    ideas: list[IdeaView]
    starter_tags: list[str]


class NewIdea(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IDEA_TEXT)
    tags: list[str] | None = None
    source_kind: IdeaSource = "page"
    source_detail: str = ""


class AddNote(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IDEA_TEXT)
    via: IdeaSource = "page"


class IdeaPatch(BaseModel):
    maturity: IdeaMaturity | None = None
    status: IdeaStatus | None = None
    tags: list[str] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    ticket_number: int | None = Field(default=None, ge=1)
    closed_reason: str | None = Field(default=None, max_length=500)  # kept when a move to Closed is undone


class IdeaCreated(BaseModel):
    idea: IdeaView
    suggested_tags: list[str]


class BriefVersion(BaseModel):
    version: int
    text: str
    by: str
    created_at: str


class BriefVersions(BaseModel):
    versions: list[BriefVersion]


class BriefSave(BaseModel):
    text: str = Field(max_length=60_000)
    by: str = Field(default="you", max_length=40)


class LinkIn(BaseModel):
    kind: IdeaLinkKind
    target: str = Field(min_length=1, max_length=500)
    label: str = Field(default="", max_length=200)


class CloseIdea(BaseModel):
    reason: str = Field(default="", max_length=500)


class SketchSave(BaseModel):
    scene: list[dict] = Field(default_factory=list, max_length=500)
    png_b64: str | None = Field(default=None, max_length=2_000_000)


class SketchView(BaseModel):
    scene: list[dict] = []
    has_png: bool = False
    drawing: bool = False  # the AI is drawing: `ops` is the next batch to apply
    ops_id: int = 0
    ops: list[BoardOp] = []


class SketchOps(BaseModel):
    ops: list[BoardOp] = Field(max_length=40)
    drawing: bool = False  # more batches follow
