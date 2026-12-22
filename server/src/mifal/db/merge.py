"""The merge line: marks, stages, outcomes, CI recovery and notices."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class MergeMarkRow(SQLModel, table=True):
    """A person's review mark: it belongs to one commit of one PR of one run (`merge_store.py`). A task has one mark."""

    __tablename__ = "merge_marks"

    ticket: int = Field(primary_key=True)
    run_seq: int = Field(primary_key=True)
    pr: int = Field(primary_key=True)
    head_sha: str = Field(primary_key=True)
    who: str = ""
    at: str = ""


class MergeStageRow(SQLModel, table=True):
    """One merge stage of a task, kept for the history. `n` is its file `merge/stages/<n>.json` (0 = a stage that is
    queued and has no file yet). `record_json` is the live record the board shows; `shown` is false once the card's
    latest-stage view was cleared (the row stays as history)."""

    __tablename__ = "merge_stages"

    ticket: int = Field(primary_key=True)
    n: int = Field(primary_key=True)
    run_seq: int = Field(default=0, index=True)
    pr: int = 0
    head: str = ""
    status: str = ""
    category: str | None = None
    cause: str | None = None
    summary: str | None = None
    detail: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    file: str = ""  # relative to the task's folder, `merge/stages/<n>.json`
    shown: bool = True
    record_json: str = "{}"


class MergeOutcomeRow(SQLModel, table=True):
    """The latest decision for one PR head of one run: merging, needs review, merge failed, merged, ..."""

    __tablename__ = "merge_outcomes"

    ticket: int = Field(primary_key=True)
    run_seq: int = Field(primary_key=True)
    pr: int = Field(primary_key=True)
    head_sha: str = Field(default="", primary_key=True)
    outcome: str = ""
    detail: str = ""
    at: str = ""


class CiRecoveryRow(SQLModel, table=True):
    """CI recovery of one PR head: the failed jobs were rerun once, the Coder got one feedback run."""

    __tablename__ = "merge_ci_recovery"

    ticket: int = Field(primary_key=True)
    head_sha: str = Field(primary_key=True)
    rerun: int = 0
    feedback: int = 0
    failed_json: str = "{}"  # {test id: attempts}
    commented: bool = False
    warned_time: bool = False


class MergeNoticeRow(SQLModel, table=True):
    """A mismatch notice was posted on the task for this PR head."""

    __tablename__ = "merge_notices"

    ticket: int = Field(primary_key=True)
    head_sha: str = Field(primary_key=True)
    at: str = ""
