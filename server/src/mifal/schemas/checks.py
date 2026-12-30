"""Schemas: checks."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class CheckSummary(BaseModel):
    id: int
    path: str
    name: str
    missing: bool
    created_at: str


class CheckDetail(CheckSummary):
    content: str | None = None


FailureCategory = Literal["code", "environment"]


class CheckResult(BaseModel):
    status: Literal["pass", "fail"]
    summary: str
    details: dict[str, object] = Field(default_factory=dict)
    #: phase 6: a script may say why it failed (generated scripts: "environment" on exit code 127)
    category: FailureCategory | None = None


class DetectedCommand(BaseModel):
    command: str
    confidence: Literal["high", "medium", "low"]
    note: str = ""  # phase 6: e.g. "needs EIFO_CONFIG_FILE=config/does-not-exist.toml; ~6 min"


CommandStatus = Literal["pass", "fail", "error", "skipped", "unverified"]


CheckSource = Literal["profile", "generic", "pinned"]


StepFailureCategory = Literal["code", "environment", "preexisting"]


class CheckRunResult(CheckResult):
    exit_code: int | None = None
    duration_ms: int = 0
    error: str | None = None  # crash / invalid JSON / timeout explanation
    #: the script was stopped because it ran out of time (not a verdict on the code)
    timed_out: bool = False
    #: ids of the failing tests of a `test` check (JUnit file, else the output); None = unknown
    failed_tests: list[str] | None = None
    #: pytest-xdist workers the check was capped to (`PYTEST_XDIST_AUTO_NUM_WORKERS`); None = no cap set
    workers: int | None = None


class WaitingOn(BaseModel):
    """#472: what a running step waits for (`StepRecord.waiting_on`), with the live counts of the baseline run."""

    kind: Literal["baseline", "slot", "main"]
    sha: str = ""
    since: str = ""
    ahead: int | None = None
    done: int | None = None
    total: int | None = None
    failed: int | None = None
