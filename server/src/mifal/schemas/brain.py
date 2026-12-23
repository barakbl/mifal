"""Schemas: brain."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


BrainNoteType = Literal["hub", "how-to-run", "gotcha", "convention", "decision", "topic", "note"]


BrainRawKind = Literal["run", "session", "feedback", "inbox", "memory"]


BrainChange = Literal["added", "modified", "deleted"]


class BrainNote(BaseModel):
    """One merged note of the vault, derived from its file (`.index.db`)."""

    id: str  # vault-relative path without `.md`: "repos/acme/app/gotchas/uv-sync"
    path: str  # vault-relative file path
    title: str
    type: str = "note"
    #: decision | convention | architecture | environment | flaky-test | test-howto ("" until classified)
    kind: str = ""
    repos: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    verified: str | None = None
    updated: str | None = None
    #: the day the last re-check confirmed the note, and the commit it was checked against (docs/brain.md §13)
    last_confirmed: str | None = None
    confirmed_commit: str | None = None
    #: a merge touched the note's code (or it was never checked) and the re-check has not run yet
    recheck_pending: bool = False
    team: bool = False
    summary: str = ""
    backlinks: int = 0
    orphan: bool = False
    stale: bool = False
    obsidian_url: str | None = None
    # usage by agent steps (docs/brain.md §11); zeros when never used
    shown: int = 0
    inlined: int = 0
    opened: int = 0
    cited: int = 0
    last_used: str | None = None
    #: prompts the note went into in full (any reason), those where it matched a failure or the step's files, and the
    #: last delivery (docs/brain.md §11)
    delivered: int = 0
    relevant: int = 0
    last_delivered: str | None = None
    #: the day the note stopped being used as filler (no relevant delivery for 30 days); None while it is used
    filler_off_since: str | None = None


class BrainRetiredNote(BaseModel):
    """A note moved to `retired/`: out of the index and the prompts, still in git. `Restore` brings it back."""

    id: str  # vault-relative path without `.md`
    path: str
    title: str
    kind: str = ""
    retired: str | None = None  # the day
    reason: str = ""
    restore_to: str = ""  # the path it goes back to


class BrainRawEntry(BaseModel):
    """A raw source: written once, never edited."""

    id: str  # "runs/2026-11-22-acme-app-12" (kind folder + file stem)
    kind: BrainRawKind
    repo: str | None = None  # "owner/name"
    created_at: str
    title: str = ""
    body_md: str = ""


class BrainJudgeNote(BaseModel):
    """The judge's sentence next to a pending note it was not sure about."""

    reason: str


class BrainPendingNote(BaseModel):
    """One note (file) of the pending diff; the unit of approval."""

    id: str  # vault-relative path without `.md`
    path: str
    change: BrainChange
    title: str
    type: str = "note"
    kind: str = ""  # see BrainNote.kind
    team: bool = False
    diff: str = ""  # unified diff against the merged vault
    body_md: str = ""  # the new content ("" when deleted)
    why: str = ""  # plain-language: why the note was added ("" when the librarian gave none)
    solves: str = ""  # plain-language: what problem it solves ("" when none)
    trigger: str = ""  # what produced the fact: exactly one of failure | repair | answer | observation ("" for older notes)
    evidence: list[str] = Field(default_factory=list)  # `path:line`, `command` → result, tr:/ev:/step ids
    runs: int = 0  # how many runs reported the fact
    #: Auto approval (docs/brain.md §3): why the judge left the note for the owner (None when it was not judged)
    judge: BrainJudgeNote | None = None


class BrainPending(BaseModel):
    branch: str | None = None
    base: str | None = None
    notes: list[BrainPendingNote] = Field(default_factory=list)
    created_at: str | None = None
    updating: bool = False
    error: str | None = None


BrainRefusalCode = Literal["wrong", "trivial", "duplicate", "out_of_date", "other"]


class BrainRefusal(BaseModel):
    """Why the owner did not want a note: one of five codes, and a line of text for `other`."""

    code: BrainRefusalCode = "other"
    text: str = Field("", max_length=300)


class BrainApproveRequest(BaseModel):
    accepted: list[str] = Field(default_factory=list, max_length=500)  # BrainPendingNote.id
    #: rejected note id → why (older callers; kept as a refusal with the code `other`)
    reasons: dict[str, str] = Field(default_factory=dict)
    #: unticked note id → the reason picked (saved to raw/feedback/)
    refusals: dict[str, BrainRefusal] = Field(default_factory=dict)


class BrainRememberRequest(BaseModel):
    """`mifal brain remember`: an owner's decision, convention or gotcha as one raw entry."""

    text: str = Field(max_length=2000)
    why: str = Field("", max_length=1000)
    paths: list[str] = Field(default_factory=list, max_length=10)
    kind: Literal["decision", "convention", "gotcha"] = "decision"
    source: str = Field("owner, command line", max_length=200)


class BrainRememberResult(BaseModel):
    status: Literal["written", "duplicate"]
    raw_id: str
    title: str
    woke: bool = False
    repo: str


class BrainAutoMerged(BaseModel):
    """A note that merged without approval (setting "Decisions, conventions and architecture"), listed for 7 days."""

    id: str
    path: str
    title: str
    kind: str = ""
    merged_at: str
    #: Auto approval: the merge was a retirement (Remove brings the note back)
    retired: bool = False


BrainDroppedChange = Literal["added", "modified", "retire"]


class BrainDropped(BaseModel):
    """A note the judge refused in the last 7 days (Auto approval); **Let it in anyway** merges it."""

    id: str
    path: str
    title: str
    kind: str = ""
    code: BrainRefusalCode = "other"
    reason: str = ""
    change: BrainDroppedChange = "added"
    dropped_at: str


class BrainLetInRequest(BaseModel):
    id: str = Field(max_length=300)


class BrainRemoveRequest(BaseModel):
    id: str = Field(max_length=300)
    refusal: BrainRefusal = Field(default_factory=BrainRefusal)


class BrainSearchHit(BaseModel):
    id: str
    path: str
    title: str
    type: str = "note"
    snippet: str = ""
    score: float = 0.0


class KindStats(BaseModel):
    """One kind of learning over a window (docs/brain.md §3): what became of the learnings of that kind."""

    proposed: int = 0
    candidates: int = 0  # seen once, waiting
    confirmed: int = 0
    expired: int = 0
    #: confirmed / (confirmed + expired); None below 5 candidates (too few to say) or with nothing decided yet
    rate: float | None = None
    median_days_to_confirm: float | None = None


class LearningStats(BaseModel):
    """The last 30 days of learnings (docs/brain.md §3): the counter on the Knowledge page."""

    proposed: int = 0
    dropped: int = 0  # evidence not found
    candidates: int = 0  # waiting for a second run
    expired: int = 0
    notes: int = 0  # qualified and handed to the librarian
    #: dropped learnings by why their evidence failed (docs/brain.md §3): code -> count
    dropped_by_reason: dict[str, int] = Field(default_factory=dict)
    expiring_this_week: int = 0  # candidates that expire within 7 days
    #: per window ("30", "90" days), then per kind of learning ("unknown" for events from before the kinds)
    by_kind: dict[str, dict[str, KindStats]] = Field(default_factory=dict)
    restated: int = 0  # learnings that restated a note or a title noted lately (a sighting, no new candidate)


class BrainCandidate(BaseModel):
    """A learning seen once ("Seen once" on the Knowledge page): it waits for a second run until `expires_at`
    (30 days after first seen) and `runs_left` more finished runs of the repo have passed."""

    id: str
    title: str
    body_md: str = ""
    kind: str = ""
    first_seen: str
    expires_at: str  # the day it can expire at the earliest ("not before")
    runs_left: int = 0  # finished runs of the repo still needed before it can expire


class BrainView(BaseModel):
    brain_dir: str
    #: the doctor's "one brain vault" message when it fails (a second vault with notes, or a stale MIFAL_BRAIN_DIR), else None
    vault_problem: str | None = None
    pending: BrainPending
    notes: list[BrainNote] = Field(default_factory=list)
    raw_waiting: int = 0
    lint: list[str] = Field(default_factory=list)
    #: toggle `mifal-153-brain-evidence`: None while it is off
    learning_stats: LearningStats | None = None
    candidates: list[BrainCandidate] = Field(default_factory=list)  # seen once, waiting (toggle on)
    #: the repo's "Ask me to approve" setting
    approval: Literal["everything", "decisions", "auto"] = "everything"
    #: notes that merged without approval in the last 7 days (each can be removed)
    auto_merged: list[BrainAutoMerged] = Field(default_factory=list)
    #: Auto approval: notes the judge dropped in the last 7 days (each can be let in anyway)
    dropped: list[BrainDropped] = Field(default_factory=list)
