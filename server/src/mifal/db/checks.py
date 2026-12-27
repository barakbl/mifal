"""The checks and their runs, flaky tests and test times."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class Check(SQLModel, table=True):
    __tablename__ = "checks"

    id: int | None = Field(default=None, primary_key=True)
    path: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    missing: bool = False


class CheckRun(SQLModel, table=True):
    """One execution of a check script (written by the runtime's check runner)."""

    __tablename__ = "check_runs"

    id: int | None = Field(default=None, primary_key=True)
    check_id: int = Field(foreign_key="checks.id", index=True)
    status: str = ""
    result_json: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class FlakyTest(SQLModel, table=True):
    """A test seen to fail and then pass on the same commit (docs/flaky-tests.md)."""

    __tablename__ = "flaky_tests"

    test_id: str = Field(primary_key=True)  # pytest node id, or a vitest `file > name`
    first_seen: datetime = Field(default_factory=utcnow)
    last_seen: datetime = Field(default_factory=utcnow)
    count: int = 0
    state: str = "active"  # active | quarantined | unproven | dormant | fixed
    quarantined_at: datetime | None = None
    fix_ticket: int | None = None
    #: did the run of the fix ticket prove the fix (docs/flaky-tests.md, "Fix not proven"): `proven` | `not_proven` | "" (unknown)
    fix_proof: str = ""
    #: when the fix ticket's PR merged: an `unproven` row becomes `fixed` after 14 quiet days
    fixed_at: datetime | None = None
    #: the older fix ticket whose fix was not proven, when the test failed again
    prior_ticket: int | None = None
    #: the merge commit of the fix ticket's PR: flakes on commits that do not contain it are history (#496)
    fixed_sha: str = ""
    #: the last 10 occurrences: JSON list of {pr, head, run_url, date, source: retry|rerun|quarantine-job,
    #: both_attempts_failed}
    occurrences_json: str = "[]"
    #: the quarantine job ran this test green this many times in a row (on distinct commits)
    quarantine_passes: int = 0
    last_pass_head: str = ""
    ready_noted: bool = False  # the "ready to leave quarantine" comment was posted
    escalated: bool = False  # the fix ticket was moved to the top of Ready after the quarantine deadline
    #: #1518: what made the test flaky, from the Coder's `Flaky cause:` line of the fix that merged ("" = none given)
    cause: str = ""
    cause_at: datetime | None = None


class TestFileTime(SQLModel, table=True):
    """The summed test time of one test file in the CI run of one base-branch commit (docs/ci.md, "Test time")."""

    __test__ = False  # not a pytest class
    __tablename__ = "test_file_times"

    sha: str = Field(primary_key=True)
    file: str = Field(primary_key=True)
    seconds: float = 0.0
    tests: int = 0
    recorded_at: datetime = Field(default_factory=utcnow, index=True)


class TestCaseTime(SQLModel, table=True):
    """The time of each test in the newest recorded base commit; other commits' rows are deleted."""

    __test__ = False  # not a pytest class
    __tablename__ = "test_case_times"

    sha: str = Field(primary_key=True)
    test_id: str = Field(primary_key=True)
    seconds: float = 0.0
