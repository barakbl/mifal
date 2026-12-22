"""The Ideas page."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class IdeaRow(SQLModel, table=True):
    """An idea of the owner (docs/design/976-*): one line that grows into a brief. Stored per repo, never on GitHub."""

    __tablename__ = "ideas"

    id: int | None = Field(default=None, primary_key=True)
    title: str
    maturity: str = "spark"  # spark | shaping | ready | in_work | closed
    status: str = "active"  # active | needs_you | parked
    tags_json: str = "[]"  # free text, lower case
    source_kind: str = "page"  # page | header | cli | telegram | run | claude | surprise
    source_detail: str = ""
    brief: str = ""  # markdown; empty until a grill writes one
    ticket_number: int | None = None  # the ticket of an In work idea
    closed_reason: str | None = None
    ready_suggested: bool = False
    ticket_numbers_json: str = "[]"  # an idea split into several tickets (`ticket_number` stays the first)
    sketch_json: str = ""  # the whiteboard scene (Excalidraw elements) as JSON; empty = no sketch
    cost_usd: float = 0.0  # what the model calls made for this idea cost, in total (later tickets add to it)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class IdeaNoteRow(SQLModel, table=True):
    """A note on an idea, kept as written. Append-only: a note is never edited."""

    __tablename__ = "idea_notes"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    text: str
    via: str = "page"
    created_at: datetime = Field(default_factory=utcnow)


class IdeaBriefVersionRow(SQLModel, table=True):
    """An older or current version of an idea's brief."""

    __tablename__ = "idea_brief_versions"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    version: int
    text: str
    by: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class IdeaFileRow(SQLModel, table=True):
    """A file attached to an idea. The bytes live in `<repo>/.mifal/runtime/ideas/<id>/` under `stored_name`."""

    __tablename__ = "idea_files"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    name: str  # as shown: the client's file name, without any folder
    stored_name: str  # on disk: a generated name, never the client's path
    mime: str = "application/octet-stream"
    size: int = 0
    created_at: datetime = Field(default_factory=utcnow)


class IdeaLinkRow(SQLModel, table=True):
    """A link of an idea to a URL, a ticket, a brain note or another idea."""

    __tablename__ = "idea_links"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    kind: str  # url | ticket | brain | idea
    target: str
    label: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class IdeaAiRunRow(SQLModel, table=True):
    """One model call made on the owner's click for an idea (or across ideas: `idea_id` None for Ask): what it cost."""

    __tablename__ = "idea_ai_runs"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int | None = Field(default=None, index=True)
    kind: str  # grill | review | chat | ask
    cost_usd: float = 0.0
    model: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class IdeaReviewRow(SQLModel, table=True):
    """The last review results of an idea (newest wins) and the brief version it was applied as."""

    __tablename__ = "idea_reviews"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    result_json: str = "{}"
    cost_usd: float = 0.0
    applied_version: int | None = None
    applied_ids_json: str = "[]"
    created_at: datetime = Field(default_factory=utcnow)


class IdeaChatMessageRow(SQLModel, table=True):
    """A message of the chat of an idea. An assistant message may carry a brief edit the owner has not decided yet."""

    __tablename__ = "idea_chat_messages"

    id: int | None = Field(default=None, primary_key=True)
    idea_id: int = Field(index=True)
    role: str  # user | assistant | system
    text: str = ""
    cost_usd: float = 0.0
    proposal_json: str = ""  # {section, before, after, base_version}
    proposal_state: str | None = None  # pending | accepted | rejected
    created_at: datetime = Field(default_factory=utcnow)
