"""Schemas: merge."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator

from .common import GitHubLogin, RiskLevel, TokenUsage


MergeMethod = Literal["merge", "squash", "rebase"]


MergeRule = Literal["auto", "review"]


MergeOutcomeKind = Literal[
    "merged", "needs_review", "conflict", "resolving", "checks", "pending", "blocked", "behind", "draft", "unknown", "error",
    "sha_mismatch", "merging", "merge_failed", "train", "base_red",
]


class MergeRules(BaseModel):
    """Per-board merge rules: what the merge manager does with a PR of each risk level."""

    method: MergeMethod = "squash"
    levels: dict[RiskLevel, MergeRule] = Field(
        default_factory=lambda: {"low": "auto", "medium": "review", "high": "review"}
    )
    #: GitHub logins whose issues may merge by an `auto` rule. Everyone else's need a review mark at every risk level;
    #: an empty list means nothing auto-merges. Never saved: the GitHub account mifal runs as
    auto_authors: list[GitHubLogin] = Field(default_factory=list, max_length=100)
    #: when the only blocker is running checks, re-check in the background and merge once they pass
    wait_for_checks: bool = False
    #: a red CI check: rerun the failed jobs once per head when no test failed, and send a failing test the PR touches
    #: back to the Coder once per head (docs/merge-stage.md). Off: the stage just fails
    auto_ci_recovery: bool = True
    #: merge only a PR whose head contains the current base branch (checked with local git after a fetch, at the start of
    #: the merge stage and again right before the merge); a branch that is behind is rebased first. Off: the stage
    #: rebases only when GitHub reports a conflict or `behind` (docs/merge-stage.md)
    require_up_to_date: bool = True
    #: the merge stage's hard ceiling when it waits for the GitHub checks, in minutes (docs/merge-stage.md)
    checks_max_wait_min: int = Field(60, ge=5, le=240)
    #: the CI step says so when the PR head still has no checks this many minutes after the push (docs/ci.md)
    ci_no_checks_min: int = Field(10, ge=1, le=240)
    #: checks that must be present and green on the head before a merge (docs/merge-stage.md). Enforced only for names
    #: the base branch's head also has, so a repo whose CI job is named otherwise is not blocked
    required_checks: list[str] = Field(default_factory=lambda: ["test"], max_length=20)
    #: a PR that adds more than this many seconds to the suite's test time gets one warning comment per head and "Adds N s
    #: of tests" on the run page; the merge is never blocked (docs/ci.md)
    test_time_budget_s: int = Field(20, ge=1, le=3600)
    #: red `main` (docs/merge-stage.md, "Red main"): how often the failed jobs of one base commit are rerun once its run
    #: has completed. 0 = never
    base_rerun_limit: int = Field(2, ge=0, le=3)

    @field_validator("required_checks")
    @classmethod
    def _clean_required(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for name in v:
            name = name.strip()
            if name and name not in out:
                out.append(name)
        return out

    @field_validator("auto_authors")
    @classmethod
    def _dedupe_authors(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for login in v:
            if login.lower() not in seen:
                seen.add(login.lower())
                out.append(login)
        return out


class MergeDefaults(BaseModel):
    """The global defaults a board with no saved rules starts with (`GlobalSettings.merge_default_*`)."""

    auto: list[RiskLevel] | None = None
    authors: list[GitHubLogin] = Field(default_factory=list)

    def levels(self) -> dict[RiskLevel, MergeRule]:
        """Risk level -> rule: `auto` for the levels in `auto`, `review` for the rest (None: the code default)."""
        if self.auto is None:
            return dict(MergeRules().levels)
        return {lvl: ("auto" if lvl in self.auto else "review") for lvl in ("low", "medium", "high")}


class BaseHealth(BaseModel):
    """The checks on the head commit of the base branch (docs/merge-stage.md, "Red main")."""

    sha: str
    short_sha: str
    branch: str = ""
    state: Literal["green", "running", "red", "none"]
    #: merging into the base is paused (red and not overridden)
    paused: bool = False
    overridden: bool = False
    checks_failed: list[str] = Field(default_factory=list)
    run_id: int | None = None
    run_url: str = ""
    #: the failing test ids read from the run's report (empty: unknown, or a check without tests)
    failed_tests: list[str] = Field(default_factory=list)
    #: why merging goes on although the base is red (every failing test is known flaky), or other plain text for the board
    note: str = ""
    #: red, its run complete and no rerun is coming (used up, refused or `auto_ci_recovery` off): a person has to act
    settled: bool = False
    #: when the snapshot was read (ISO, UTC); empty on a snapshot saved by an older server
    checked_at: str = ""


class BaseHealthOverride(BaseModel):
    sha: str


class MergeOutcome(BaseModel):
    number: int  # issue number
    pr: int
    outcome: MergeOutcomeKind
    detail: str = ""
    checks: str = ""  # a merged outcome: the checks accepted on the head ("test, lint on abc1234"); empty = a repo without CI


class MergeRunResult(BaseModel):
    workflow: str
    outcomes: list[MergeOutcome] = Field(default_factory=list)


class ReviewedRequest(BaseModel):
    reviewed: bool = True


class MergeRequest(BaseModel):
    number: int | None = Field(None, ge=1)  # one task only; None = every task of the board


class MergeStageStep(BaseModel):
    """One step of a merge stage (Rebase, Tests, Push, Checks, Merge, ...), timed like a run step."""

    name: str
    status: Literal["running", "succeeded", "failed", "skipped"]
    detail: str = ""
    started_at: str | None = None
    finished_at: str | None = None  # None while the step runs
    #: #351: the Tests step's wait for a check slot, the load average (1 min) when it held the slot and when it ended, CPUs
    slot_wait_ms: int | None = None
    load_start: float | None = None
    load_end: float | None = None
    cpus: int | None = None
    workers: int | None = None  # pytest-xdist workers the Tests step was capped to


class MergeStageCi(BaseModel):
    """What the CI run of a merge stage showed (docs/merge-stage.md): the failing tests, where, and what mifal did."""

    test_ids: list[str] = Field(default_factory=list)  # failed even after the in-job retry
    job: str = ""
    run_url: str = ""
    excerpt: str = ""  # at most 2 KB
    triage: str = ""  # "reran the failed jobs (1 of 1)", "sent back to the Coder", "failed on tests this PR does not touch"


class MergeStageStability(BaseModel):
    """Changed tests that failed the PR's stability job (scripts/stability.py): the run page shows "Not stable: ..."."""

    tests: list[str] = Field(default_factory=list)
    runs: int = 0


class MergeStageTestTime(BaseModel):
    """The test time a PR adds (#256): what the run page and the card show as "Adds 34 s of tests"."""

    added_s: float
    budget_s: int
    slow: list[str] = Field(default_factory=list)  # new tests over 5 s


class MergeStageRecord(BaseModel):
    """One merge stage of a task, kept as `merge/stages/<n>.json` (docs/merge-stage.md)."""

    n: int
    status: Literal["running", "succeeded", "failed"]
    pr: int
    head: str = ""
    category: str | None = None
    detail: str = ""
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    started_at: str | None = None
    finished_at: str | None = None
    run_seq: int | None = None  # the run whose PR the stage merges
    steps: list[MergeStageStep] = Field(default_factory=list)
    resolve_dirs: list[str] = Field(default_factory=list)  # `merge/resolve-<k>`, relative to the ticket directory
    ci: MergeStageCi | None = None
    test_time: MergeStageTestTime | None = None
    stability: MergeStageStability | None = None
    waiting: bool = False  # timed out with the checks still running: the card shows Waiting for CI, not Merge failed
    cause: str | None = None  # "github": GitHub did not answer (the tick retries it once)
    summary: str | None = None  # the one-line summary of a failed stage (merge_summary.py)


class MergeCheckNames(BaseModel):
    """The check names on the base branch head: suggestions for `required_checks`."""

    names: list[str] = Field(default_factory=list, max_length=30)
