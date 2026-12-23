"""The use and the upkeep of brain notes."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class BrainNoteUse(SQLModel, table=True):
    """How often agent steps were shown, opened and cited a brain note (docs/brain.md §11); rebuildable from the
    step folders (`brain.json`)."""

    __tablename__ = "brain_note_use"

    note_id: str = Field(primary_key=True)  # vault-relative path without `.md`
    shown: int = 0
    inlined: int = 0
    opened: int = 0
    cited: int = 0
    last_used: datetime | None = None  # the last step that opened, cited or inlined the note
    #: prompts the note went into in full (any reason) / for a reason that matched (`failure` or `paths`), and when last
    delivered: int = 0
    relevant: int = 0
    last_delivered: datetime | None = None
    last_relevant: datetime | None = None


class BrainFillerOverride(SQLModel, table=True):
    """The owner turned a note's filler use back on (docs/brain.md §12). Not derived from the step folders: `rebuild-usage`
    keeps it."""

    __tablename__ = "brain_filler_override"

    note_id: str = Field(primary_key=True)
    on_at: datetime = Field(default_factory=utcnow)


class BrainFillerOff(SQLModel, table=True):
    """The Challenger turned a note's filler use off by hand (#1217, docs/brain.md §12). It holds while it is newer than
    the note's `brain_filler_override` row; a later "on" wins."""

    __tablename__ = "brain_filler_off"

    note_id: str = Field(primary_key=True)
    off_at: datetime = Field(default_factory=utcnow)
    by: str = "challenger"


class BrainRecheck(SQLModel, table=True):
    """A brain note waiting to be re-checked against the code (docs/brain.md §13). One open row (`done_at` empty) per
    note: a later merge adds its files to it. Rows stay after the answer, so a note is queued once for a reason."""

    __tablename__ = "brain_recheck"

    id: int | None = Field(default=None, primary_key=True)
    note_id: str = Field(index=True)  # vault-relative path without `.md`
    reason: str = "paths"  # paths | evidence | command | no-evidence | blind-retired | restore-check | manual | failure-with-note | missed-delivery | challenger
    pr: int | None = None  # the merged PR that queued it
    files: str = "[]"  # JSON list: the files of the PR(s) that matched
    queued_at: datetime = Field(default_factory=utcnow)
    done_at: datetime | None = None
    answer: str = ""  # confirmed | rewrite | retire | unsure
    #: JSON: what a measured trigger found (docs/brain.md §12: runs, check, failing lines); "" for the other reasons
    evidence: str = ""
