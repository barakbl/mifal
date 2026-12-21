"""SQLite (SQLModel) models and engine."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Engine, Index, UniqueConstraint, event
from sqlmodel import Field, SQLModel, create_engine


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


# ---- phase 2: index/cache tables. Files under .mifal/runtime/ are the source of truth for runs;
# these rows are rebuilt from them (runindex.reindex) and exist so the board is one cheap query.


class IssueRow(SQLModel, table=True):
    """Cache of open GitHub issues (and closed ones that have runs)."""

    __tablename__ = "issues"

    number: int = Field(primary_key=True)
    title: str = ""
    body: str = ""
    state: str = "open"  # open | closed
    url: str = ""
    author: str | None = None
    labels_json: str = "[]"
    assignees_json: str = "[]"
    comments_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    synced_at: datetime = Field(default_factory=utcnow)
    #: Ready-column order (lower first); None = by ready_since
    queue_pos: float | None = None
    #: merge line (docs/merge-stage.md): the order of the PRs of one repo and base branch that wait for their turn to
    #: merge (lower first); None = not in the line. `merge_base` is the line's base branch.
    merge_pos: float | None = None
    merge_base: str | None = None
    #: first time mifal saw the trigger label on this issue
    ready_since: datetime | None = None
    #: phase 4: the workflow that claimed this issue (None = unclaimed); mirrored by the `mifal:wf:<id>` label
    workflow_id: str | None = Field(default=None, index=True)
    #: phase 4: bare trigger label but no workflow could be chosen (docs/workflows.md §4)
    needs_workflow: bool = False
    #: dependencies: the issues blocking this one as last seen (JSON list of {repo, number, state, url, title})
    blocked_by_json: str = "[]"
    #: how many of those are still open; > 0 holds the unstarted run back in the scheduler
    blocked_open: int = 0
    #: a low-priority ticket (a flaky-test fix, docs/flaky-tests.md) waits behind every other Ready task
    low_priority: bool = False
    #: umbrellas: this issue has sub-issues (or is a mifal checklist umbrella); it never runs itself
    umbrella: bool = False
    #: the umbrella this issue is a sub-issue of (None = none)
    parent: int | None = Field(default=None, index=True)
    #: the `mifal:no-stack` label is on it (read by the stacked-umbrella runs)
    no_stack: bool = False
    #: #1215: the merged ticket that caused this bug (0 = "not a regression", None = not decided) and who said so
    #: (`owner` | `auto`)
    caused_by: int | None = None
    caused_by_source: str | None = None
    #: an umbrella whose sub-tickets were queued by "Ready" (the board shows it in progress)
    tracking: bool = False
    #: umbrellas: how many sub-tickets are closed / how many there are, as of the last sync (the board's "2/5")
    sub_done: int = 0
    sub_total: int = 0
    #: signature of the last hand edit of a mifal label that sync reverted with a comment (so one change gets one
    #: comment); cleared when the labels are in line again. Added with `ensure_columns`
    label_revert_sig: str | None = None
    #: issue #622: the autonomy level of this ticket (1, 2 or 3); None = the board default. Added with `ensure_columns`
    autonomy: int | None = None
    #: issue #832: the owner's Coder model family (sonnet | opus) and effort for this ticket; None = Default
    model_override: str | None = None
    effort_override: str | None = None


class RunRow(SQLModel, table=True):
    """Index of run.json files."""

    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("ticket", "seq"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket: str = Field(index=True)
    seq: int
    kind: str  # issue | feedback | explore
    status: str = Field(index=True)
    issue_number: int | None = Field(default=None, index=True)
    #: phase 4: the workflow that ran it (None = explore runs and runs from before workflows)
    workflow_id: str | None = None
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    error_reason: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    branch: str | None = None
    current_json: str = "[]"  # node ids running now
    #: phase 5: the run's latest planner risk (Risk JSON) so finished cards show it without reading run.json
    risk_json: str | None = None
    #: risk from the diff (DiffRisk JSON, with the per-file facts so a rule edit re-scores without git or GitHub)
    risk_diff_json: str | None = None
    #: dashboard columns (backfilled from run.json by `RunIndex.reindex`)
    tokens_input: int = 0
    tokens_output: int = 0
    tokens_cache_read: int = 0
    tokens_cache_write: int = 0
    billing: str | None = None
    workflow_version: int | None = None
    pr_state: str | None = None  # open | closed | merged
    pr_merged_at: str | None = None
    feedback_kind: str | None = None  # review | conflict | verify | checks | sendback | stub
    waited_ms: int = 0
    #: stacked umbrellas: the sub-ticket this run is stacked on, and whether the stack is paused
    stack_on: int | None = None
    stack_held: bool = False
    #: #398: `usage_limit` for a run paused by the Claude usage limit
    wait_reason: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class TriageRow(SQLModel, table=True):
    """Triage (docs/triage.md): a new GitHub issue waiting for the owner to pick a board, and what was decided.

    Mifal-only data: `IssueRow` stays the cache of GitHub."""

    __tablename__ = "triage"

    number: int = Field(primary_key=True)
    state: str = "untriaged"  # untriaged | triaged
    arrived_at: datetime = Field(default_factory=utcnow)
    #: the stored Haiku suggestion (JSON); None = none was stored (unavailable, slow or unsure)
    suggestion_json: str | None = None
    triaged_at: datetime | None = None
    #: the batch id of a bulk apply (a single triage has its own id too), for "undo the whole batch"
    batch: str | None = None
    board: str | None = None
    priority: str | None = None
    labels_json: str = "[]"
    #: what the triage changed, so undo can put it back (JSON)
    undo_json: str | None = None
    undone_at: datetime | None = None
    #: how a decision made outside the Triage page got here: board | run | github (None = decided on the Triage page).
    #: Added with `ensure_columns`
    via: str | None = None


class SettingRow(SQLModel, table=True):
    """Small key/value store: runtime_paused, last_sync_at, …"""

    __tablename__ = "settings"

    key: str = Field(primary_key=True)
    value_json: str = "null"


class HandledReview(SQLModel, table=True):
    """PR reviews that already produced (or were deliberately skipped for) a feedback run."""

    __tablename__ = "pr_reviews"

    review_id: int = Field(primary_key=True)
    pr_number: int
    issue_number: int
    run_ticket: str | None = None
    run_seq: int | None = None
    handled_at: datetime = Field(default_factory=utcnow)


# ---- phase 3: the global database (~/.mifal/mifal.db, docs/multirepo.md §2) ------------------


class RepoRow(SQLModel, table=True):
    """A registered repo. The GitHub slug is unique case-insensitively (enforced by the hub, not the schema)."""

    __tablename__ = "repos"

    id: str = Field(primary_key=True)  # REPO_ID_PATTERN slug, used in URLs
    name: str
    path: str = Field(unique=True, index=True)  # absolute, resolved
    github: str | None = None  # owner/repo
    position: int = 0
    added_at: datetime = Field(default_factory=utcnow)


class WorkflowTypeRow(SQLModel, table=True):
    """Phase 4: a user-defined workflow type (built-ins `dev`/`input` are rows too, seeded, `builtin=True`)."""

    __tablename__ = "workflow_types"

    id: str = Field(primary_key=True)
    name: str
    icon: str
    color: str
    builtin: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class DailyRow(SQLModel, table=True):
    """One daily stand-up of a repo (docs/daily.md): its state, summary and action items."""

    __tablename__ = "dailies"

    id: int | None = Field(default=None, primary_key=True)
    started_at: str = ""
    ended_at: str | None = None
    #: starting | running | summarizing | summary_failed | done | interrupted
    status: str = "starting"
    ended_by: str | None = None
    started_by: str = ""
    summary: str = ""
    error: str | None = None
    participants_json: str = "[]"
    items_json: str = "[]"
    #: users who joined: [{user_id, name}]
    users_json: str = "[]"
    cost_usd: float = 0.0
    #: the window of the "Since last daily" recap, and the recap itself (JSON). Added with `ensure_columns`
    since: str | None = None
    until: str | None = None
    window_capped: bool = False
    recap_json: str | None = None


class DailyEntryRow(SQLModel, table=True):
    """One line of a daily's transcript. `id` is the cursor of the event stream."""

    __tablename__ = "daily_entries"

    id: int | None = Field(default=None, primary_key=True)
    daily_id: int = Field(index=True)
    at: str = ""
    #: scrum_master | agent_report | agent_failed | user | system
    kind: str = "system"
    speaker: str = ""
    agent: str | None = None
    ticket: int | None = None
    in_progress: bool = False
    text: str = ""
    data_json: str = "{}"


class StubRow(SQLModel, table=True):
    """A stand-in a Coder declared because it waits on another ticket (issue #532)."""

    __tablename__ = "stubs"

    id: int | None = Field(default=None, primary_key=True)
    run_ticket: str = Field(index=True)
    run_seq: int
    step_id: str = ""
    file: str = ""
    line: int | None = None
    waits_on: int = Field(index=True)
    what: str = ""
    requirement: str = ""  # #1243: the requirement of the ticket the stand-in leaves unmet ("R11")
    status: str = "open"  # open | resolving | resolved | orphaned | dropped
    #: why it is orphaned, then how it was resolved: "feedback run <ticket>/<seq>" or "follow-up #N", and the issue number of a follow-up
    resolution: str = ""
    resolved_ticket: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None


class FollowUp(SQLModel, table=True):
    """A reviewer's non-blocking "nice to fix" finding, kept until closed or turned into a ticket."""

    __tablename__ = "follow_ups"

    id: int | None = Field(default=None, primary_key=True)
    summary: str
    detail: str = ""  # the suggested fix as text (rows before the rank fields also hold "Where: file:line")
    reviewer: str = ""
    run_ticket: str = Field(index=True)
    run_seq: int
    step_id: str = ""
    status: str = "pending"  # pending | closed | ticket
    ticket_number: int | None = None
    ticket_url: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    impact: str | None = None  # high | medium | low
    effort: str | None = None  # S | M | L
    category: str | None = None
    file: str | None = None
    line: int | None = None
    pr_number: int | None = None
    workflow_id: str | None = None  # the source run's workflow
    ranked_by: str | None = None  # reviewer | backfill
    group_ticket: int | None = Field(default=None, index=True)  # issue number shared by rows grouped into one ticket
    #: triage (docs/phase2.md "Follow-up triage"): how many times the same finding was reported, and by which runs
    seen: int = 1
    seen_runs: str = ""  # JSON list of "ticket/seq" of the later reports
    closed_reason: str | None = None  # why triage closed it
    closed_by: str | None = None  # "triage" when triage closed it
    closed_at: datetime | None = None
    triage_sha: str | None = None  # the base head triage last judged the row at (or it was reopened at)


class FindingRow(SQLModel, table=True):
    """One reviewer finding of a run and what happened to it (docs/phase2.md "Findings and their outcomes").
    Rebuilt from the run folder by `runtime/finding_outcomes.py`; `outcome` is None while the run may still act on it."""

    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("run_ticket", "run_seq", "step_id", "ordinal", name="uq_findings_step_ordinal"),)

    id: int | None = Field(default=None, primary_key=True)
    run_ticket: str = Field(index=True)
    run_seq: int
    round: int = 1  # the reviewer node's 1-based review round in the run
    step_id: str = ""
    node_id: str = ""
    reviewer: str = ""  # node name
    ordinal: int = 0  # position in the step's verdict
    severity: str = ""  # blocking | should_fix | nice_to_have
    summary: str = ""
    file: str | None = None
    line: int | None = None
    #: fixed | raised_again | open_at_delivery | not_reached | follow_up | ticket | closed | duplicate_of | not_confirmed
    outcome: str | None = None
    outcome_at: datetime | None = None
    #: "step_id:ordinal" of the finding this one was merged into at a failed join (outcome `duplicate_of`)
    duplicate_of: str | None = None
    follow_up_id: int | None = Field(default=None, index=True)
    workflow_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class PremortemRiskRow(SQLModel, table=True):
    """A risk of the Premortem skill saved with the issue it was written for (docs/skills.md). The scoring ticket reads it."""

    __tablename__ = "premortem_risks"

    id: int | None = Field(default=None, primary_key=True)
    issue: int = Field(index=True)
    created_at: datetime = Field(default_factory=utcnow)
    model: str = ""
    prompt_sha: str = ""
    risk: str
    why_here: str = ""
    likelihood: str  # low | medium | high
    sign: str  # one of schemas.PREMORTEM_SIGNS
    prevention: str = ""


class FlakyTest(SQLModel, table=True):
    """A test seen to fail and then pass on the same commit (docs/flaky-tests.md)."""

    __tablename__ = "flaky_tests"

    test_id: str = Field(primary_key=True)  # pytest node id, or a vitest `file > name`
    first_seen: datetime = Field(default_factory=utcnow)
    last_seen: datetime = Field(default_factory=utcnow)
    count: int = 0
    state: str = "active"  # active | quarantined | fixed
    quarantined_at: datetime | None = None
    fix_ticket: int | None = None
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


class SkillRow(SQLModel, table=True):
    """A skill of the global library (docs/skills.md). `source` is JSON text, `does`/`risks`/`allowed_tools` JSON lists."""

    __tablename__ = "skills"

    id: str = Field(primary_key=True)  # SKILL_ID_PATTERN slug, also the folder name under ~/.mifal/skills/
    name: str
    source_kind: str  # github | local | builtin
    source: str = "{}"
    label: str
    icon: str = "sparkles"
    purpose: str = ""
    when_to_use: str = ""
    does: str = "[]"
    risks: str = "[]"
    model: str | None = None
    effort: str | None = None
    budget_usd: float = 0.5
    allowed_tools: str = "[]"
    priority: int = 0
    current_version: int = 0
    builtin: bool = False
    #: the enable review (docs/skills.md): when and for which version the person approved `allowed_tools`
    approved_at: datetime | None = None
    approved_version: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SkillVersionRow(SQLModel, table=True):
    """One pinned snapshot of a skill: `~/.mifal/skills/<skill_id>/<version>/`."""

    __tablename__ = "skill_versions"

    id: int | None = Field(default=None, primary_key=True)
    skill_id: str = Field(index=True)
    version: int
    pin: str  # the source commit sha (github) or the content hash (local)
    path: str  # the snapshot folder
    imported_at: datetime = Field(default_factory=utcnow)


class SkillRuleRow(SQLModel, table=True):
    """Where a skill is on or off. No row = inherit. A null repo / chat type is stored as "" so the key is unique."""

    __tablename__ = "skill_rules"

    skill_id: str = Field(primary_key=True)
    scope: str = Field(primary_key=True)  # global | repo | chat
    repo: str = Field(default="", primary_key=True)
    chat_type: str = Field(default="", primary_key=True)  # run | ticket | workflow | telegram
    state: str  # on | off
    updated_at: datetime = Field(default_factory=utcnow)


class SkillUsageRow(SQLModel, table=True):
    """One skill turn in a chat (docs/skills.md): what ran, where, and what it cost."""

    __tablename__ = "skill_usage"

    id: int | None = Field(default=None, primary_key=True)
    skill_id: str = Field(index=True)
    version: int = 0
    repo: str = ""
    chat_type: str = ""  # run | ticket | workflow | telegram
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    status: str = "ok"
    created_at: datetime = Field(default_factory=utcnow)


class ChatSessionRow(SQLModel, table=True):
    """A Telegram skill session (docs/skills.md, "Telegram"): one per user, expires after 24 hours idle."""

    __tablename__ = "chat_sessions"
    __table_args__ = (UniqueConstraint("service", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    service: str = ""
    user_id: str = ""
    skill_id: str = ""
    skill_version: int = 0
    repo: str = ""
    issue: int | None = None
    run_seq: int | None = None
    messages: str = "[]"  # JSON: the last 30 {role, content}, redacted
    questions: str = "[]"  # JSON: the question cards of the last reply
    draft: str = ""  # JSON: the pending ticket draft {title, body}
    created_at: datetime = Field(default_factory=utcnow)
    last_active_at: datetime = Field(default_factory=utcnow)


class ToggleRow(SQLModel, table=True):
    __tablename__ = "mifal_toggles"

    name: str = Field(primary_key=True)
    description: str = ""
    state: str = "off"
    ticket: int | None = None
    pr: int | None = None
    created_at: str = ""
    changed_at: str = ""
    changed_by: str = ""


class ToggleHistoryRow(SQLModel, table=True):
    __tablename__ = "mifal_toggle_history"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    at: str = ""
    by: str = ""
    from_state: str | None = None
    to_state: str = "off"
    description: str = ""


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
    reason: str = "paths"  # paths | evidence | command | no-evidence | manual | failure-with-note | missed-delivery | challenger
    pr: int | None = None  # the merged PR that queued it
    files: str = "[]"  # JSON list: the files of the PR(s) that matched
    queued_at: datetime = Field(default_factory=utcnow)
    done_at: datetime | None = None
    answer: str = ""  # confirmed | rewrite | retire
    #: JSON: what a measured trigger found (docs/brain.md §12: runs, check, failing lines); "" for the other reasons
    evidence: str = ""


#: tables of a repo's .mifal/mifal.db
class EnvOccurrence(SQLModel, table=True):
    """One environment problem of a run (docs/repo-knowledge.md §6, "Repeated environment problems")."""

    __tablename__ = "env_occurrences"

    id: int | None = Field(default=None, primary_key=True)
    signature: str = Field(index=True)
    target: str = ""  # the check's kind, or `setup`
    cause: str = ""  # the Repair step's cause
    line: str = ""  # the normalised first error line
    sample: str = ""  # the first error lines, as they were
    ticket: int = 0  # the run's issue
    run_seq: int = 0
    step_id: str = ""
    at: datetime = Field(default_factory=utcnow, index=True)
    repair: str = ""  # what the repair did
    diagnosis: str = ""  # the repair's diagnosis, capped


class EnvProblemTicket(SQLModel, table=True):
    """The fix ticket of one environment-problem signature. `number` 0 = the ticket was closed: occurrences at or
    before `since` no longer count, so three new ones open a new ticket."""

    __tablename__ = "env_problem_tickets"

    signature: str = Field(primary_key=True)
    number: int = 0
    opened_at: datetime = Field(default_factory=utcnow)
    last_comment_at: datetime | None = None
    since: datetime | None = None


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


class ManagerProblemRow(SQLModel, table=True):
    """A problem the board manager found (docs/manager.md); one row per cause key."""

    __tablename__ = "manager_problems"

    key: str = Field(primary_key=True)
    kind: str
    ticket: int | None = Field(default=None, index=True)
    first_seen: str = ""
    last_seen: str = ""
    state: str = "open"  # open | handling | waiting_owner | resolved | ignored
    auto_actions: int = 0
    last_decision_id: int | None = None
    summary: str = ""
    link: str = ""
    detail_json: str = "{}"


class ManagerEventRow(SQLModel, table=True):
    """The board manager's activity log: detections, decisions, actions, owner choices, undos."""

    __tablename__ = "manager_events"

    id: int | None = Field(default=None, primary_key=True)
    at: str = ""
    kind: str  # detected | decision | action | owner_choice | undo | resolved | error
    problem_key: str | None = Field(default=None, index=True)
    ticket: int | None = None
    text: str = ""
    link: str = ""
    data_json: str = "{}"


class SuggestionRow(SQLModel, table=True):
    """The manager's suggestion ledger (docs/manager.md, "Scoring"): one row per decision that was shown in the Inbox or
    applied automatically, scored later on agreement (did the owner take it) and outcome (did it remove the cause)."""

    __tablename__ = "suggestions"

    id: int | None = Field(default=None, primary_key=True)
    at: str = ""
    role: str = "manager"
    kind: str = Field(default="", index=True)
    problem_key: str = Field(default="", index=True)
    ticket: int | None = Field(default=None, index=True)
    decision_event_id: int | None = Field(default=None, index=True)
    model: str | None = None
    effort: str | None = None
    prompt_sha: str | None = None
    escalated: bool = False
    first_opinion: str | None = None
    options_json: str = "[]"
    recommended: str | None = None
    confidence: float | None = None
    chosen: str | None = None
    source: str | None = None  # inbox | telegram | chat | auto
    person: str | None = None
    agreed: bool | None = None
    outcome: str = "pending"  # pending | worked | failed | undone | dismissed | resolved_alone | expired
    outcome_at: str | None = None
    outcome_reason: str = ""
    #: when an option was applied, which one, and for `wait` how many minutes (the outcome window comes from these)
    applied_at: str | None = None
    applied_action: str | None = None
    wait_minutes: int | None = None
    #: the recommended option's forecast (#1034): the window it asked for and the sign to look for; `on_time` is
    #: true when the cause was gone within it, false when late, null without a forecast
    expect_within_min: int | None = None
    expect_sign: str | None = None
    on_time: bool | None = None
    #: the ugly lines of the applied option, kept when the row ends `failed` or `undone` (JSON list)
    ugly_json: str = "[]"


class ChallengeRow(SQLModel, table=True):
    """A challenge of the Challenger (docs/challenger.md): a question with its evidence, a test and a proposal."""

    __tablename__ = "challenges"
    __table_args__ = (Index("ix_challenges_kind_subject_state", "kind", "subject", "state"),)

    id: int | None = Field(default=None, primary_key=True)
    target: str = Field(default="", index=True)  # brain | run | setup | owner
    kind: str = ""  # an id of the catalogue (B1, R3, ...)
    subject: str = ""  # what the kind is about: a note id, a step, a reviewer, a pattern
    pattern_key: str = ""  # `kind:subject` unless the rule gave another; the key of a ruling
    title: str = ""  # always a question
    claim: str = ""
    evidence_json: str = "[]"  # [{type: run|step|finding|note, ref, fact}]
    evidence_level: int = 1
    proposal_kind: str = "none"  # ticket_draft | setting_change | own_action | none
    proposal_text: str = ""
    trade: str = ""
    ugly: str = ""
    cost_amount: float | None = None
    cost_unit: str = ""
    state: str = Field(default="new", index=True)  # new | testing | your_call | applied | closed
    outcome: str | None = None  # worked | did_not_work | dismissed | not_proven (when closed)
    linked_ticket: int | None = None
    linked_fact_checks_json: str = "[]"
    created_at: str = ""
    updated_at: str = ""
    #: who made the card (#1276): rule | look | owner ("" for a card of an older version); only `rule` cards wait in a queue
    source: str = ""
    #: an `own_action` proposal as fields, not only text: one of `challenger_actions.ACTIONS` and the note it is for
    action: str = ""
    action_note: str = ""
    #: what a measured rule (B5, B7, B10) saw when it made or last updated the card: text hash, share, bytes
    measure_json: str = "{}"
    #: #1281: the three plain texts a look wrote (summary, gain, risk); a rule card's texts are made by code when it is read
    plain_json: str = "{}"
    #: #1289: the estimate kept when the owner clicked the main button (median, low, high, n, at); "{}" = none
    estimate_json: str = "{}"
    #: #1289: the cost of all the runs of the linked ticket, stored when it merged
    real_cost_usd: float | None = None


class ChallengeEffectRow(SQLModel, table=True):
    """What an applied challenge should change (#1219, docs/challenger.md "Did it help?"): the number, the direction, the
    size and the window, with the baseline taken on apply. The sweep settles it when the window ends."""

    __tablename__ = "challenge_effects"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True, unique=True)
    metric: str = ""  # rework_share | cost_per_ticket_usd | cases
    direction: str = "down"  # down | up
    size: float = 0.0  # relative change, 0.15 = 15%
    window_days: int = 14
    baseline: float | None = None  # the number over the window before apply; None = not enough data then
    baseline_n: int = 0
    applied_at: str = ""
    due_at: str = ""
    status: str = Field(default="pending", index=True)  # pending | worked | did_not_work
    result: float | None = None
    result_n: int = 0
    checked_at: str | None = None
    text: str = ""  # the sentence on the card
    undo_offered_at: str | None = None
    undone_at: str | None = None
    undone_by: str | None = None


class ChallengeCaseRow(SQLModel, table=True):
    """One case the Challenger's rules saw. A case with no `challenge_id` did not reach the card rule: it is a note on
    the run's scorecard."""

    __tablename__ = "challenge_cases"

    id: int | None = Field(default=None, primary_key=True)
    kind: str = ""
    subject: str = ""
    target: str = ""
    run_ref: str = ""
    evidence_json: str = "[]"
    cost_usd: float | None = None
    at: str = ""
    challenge_id: int | None = Field(default=None, index=True)


class ChallengeEventRow(SQLModel, table=True):
    """Every change of a challenge: who did what and why."""

    __tablename__ = "challenge_events"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True)
    at: str = ""
    kind: str = ""  # opened | case_added | state | ruling | ruling_revoked
    from_state: str | None = None
    to_state: str | None = None
    who: str = ""  # owner | a login | challenger | rule
    why: str = ""
    data_json: str = "{}"


class ChallengeRequestRow(SQLModel, table=True):
    """#1264: something a look asks the owner for (a web page, more budget). `state` is open | allowed | denied | failed;
    `reason` is why a download failed. Every change is also a challenge event."""

    __tablename__ = "challenge_requests"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True)
    kind: str = ""  # web_page | budget
    url: str = ""  # the whole URL of a web_page
    amount_usd: float | None = None  # the maximum of a budget request
    why: str = ""
    state: str = "open"
    reason: str = ""
    answered_by: str | None = None
    answered_at: str | None = None
    created_at: str = ""


class RegressionRow(SQLModel, table=True):
    """#1215: the free candidates and the paid guess for the ticket that caused a bug (docs/triage.md)."""

    __tablename__ = "regressions"

    number: int = Field(primary_key=True)
    candidates_json: str = "[]"
    guess_json: str | None = None  # {ticket, why, cost_usd}
    blocked: str | None = None  # the `error: ... next: ...` line when the cap refused the guess
    computed_at: str = ""


class CausedByEventRow(SQLModel, table=True):
    """#1215: every change of an issue's `caused_by`."""

    __tablename__ = "caused_by_events"

    id: int | None = Field(default=None, primary_key=True)
    issue: int = Field(index=True)
    at: str = ""
    kind: str = ""  # guessed | confirmed | changed | not_regression | auto
    who: str = ""
    caused_by: int | None = None
    source: str | None = None
    why: str = ""


class RulingRow(SQLModel, table=True):
    """The owner's answer to an owner card (docs/challenger.md, "Owner cards"): do not raise this pattern again."""

    __tablename__ = "rulings"

    id: int | None = Field(default=None, primary_key=True)
    pattern_key: str = Field(default="", index=True)
    kind: str = ""
    subject: str = ""
    reason: str = ""
    created_at: str = ""
    case_count: int = 0  # the cases of the card when it was dismissed
    challenge_id: int | None = None
    revoked_at: str | None = None  # None = in force
    revoked_by: str | None = None


class ChallengeSpendRow(SQLModel, table=True):
    """The Challenger's ledger (#1212): one line per paid job. `reserved` holds the job's maximum, `booked` is the real
    cost, `released` is a dropped hold. `week` is the ISO week (UTC) of the reservation."""

    __tablename__ = "challenge_spend"

    id: int | None = Field(default=None, primary_key=True)
    at: str
    week: str = Field(index=True)
    amount: float = 0.0
    status: str = "reserved"  # reserved | booked | released
    kind: str = "other"  # look | fact_check | guess | other
    challenge_id: int | None = Field(default=None, index=True)
    job: str = Field(index=True)
    billing: str = "api"  # api | subscription (the amount is the measured cost, not a bill)


class ChallengeCounterRow(SQLModel, table=True):
    """Counters of the Challenger; `dropped_missing_evidence` counts challenges dropped for a reference that does not exist."""

    __tablename__ = "challenge_counters"

    key: str = Field(primary_key=True)
    value: int = 0


class FactCheckRow(SQLModel, table=True):
    """A fact check (docs/challenger.md, "Fact checks"): a script with an expected result that shows a claim is true."""

    __tablename__ = "fact_checks"

    id: int | None = Field(default=None, primary_key=True)
    subject_kind: str = Field(default="note", index=True)  # note | challenge
    subject: str = Field(default="", index=True)  # a note id or a challenge id
    script: str = ""
    expect_exit: int = 0
    expect_contains: str = ""  # a text the output must contain ("" = no demand)
    timeout_s: int = 30  # at most 60
    author: str = "challenger"  # challenger | owner
    last_result: str | None = None  # holds | flipped | error | timeout
    last_at: str | None = None
    last_output: str = ""  # the tail of the output
    files_json: str = "[]"  # the repo files the check names: a merge that changes one runs it again
    due_at: str | None = None  # set by a merge that changed a named file: the next upkeep pass runs it
    created_at: str = ""
    # #1265: the owner approves a script before its first run. None = stored before this: `author=challenger` waits, owner's runs
    approval: str | None = None  # approved | waiting | denied
    approved_hash: str | None = None  # sha256 of the script the answer was for: another script waits again
    answered_by: str | None = None
    answered_at: str | None = None
    proves: str = ""  # one sentence: what the script shows


class ChallengeFollowupRow(SQLModel, table=True):
    """A 'fix the cause' ticket linked to its note and its fact check (#1218, docs/challenger.md, "Follow-through")."""

    __tablename__ = "challenge_followups"

    ticket: int = Field(primary_key=True)
    note_id: str = Field(default="", index=True)
    challenge_id: int | None = Field(default=None, index=True)  # null for an environment or re-learning ticket with no card
    fact_check_id: int | None = None  # null: the newest check of the note, else the card's own
    source: str = "card"  # card | env | relearn
    linked_at: str = ""
    merged_at: str | None = None  # the ticket's PR merged
    settled_at: str | None = None  # the check ran after the merge and the outcome was applied: never again
    result: str | None = None  # retired | already_retired | not_fixed | over_limit | error
    tries: int = 0  # runs of the check that ended in an error or a timeout (a run counts once)
    tried_at: str | None = None  # `last_at` of the check run that was counted last


class FactCheckRunRow(SQLModel, table=True):
    """One run of a fact check."""

    __tablename__ = "fact_check_runs"

    id: int | None = Field(default=None, primary_key=True)
    fact_check_id: int = Field(index=True)
    at: str = ""
    result: str = ""  # holds | flipped | error | timeout
    exit_code: int | None = None
    duration_ms: int = 0
    output_tail: str = ""
    commit: str = ""  # origin/<base> when it ran


class DeploymentRow(SQLModel, table=True):
    """A commit that was deployed (Deploy manager, docs/prod.md). The newest row is "the last deployed commit"; the
    first row is the `baseline` one: the commit that was live when the table was created."""

    __tablename__ = "deployments"

    id: int | None = Field(default=None, primary_key=True)
    sha: str = Field(index=True)
    subject: str = ""
    source: str = "deploy"  # baseline | deploy
    included_json: str = "[]"  # the first-parent commits that deployment shipped
    excluded_json: str = "[]"  # the commits the person switched off on the deployment page
    job_id: str = ""
    release: str = ""
    at: str = ""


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


class ScorecardRow(SQLModel, table=True):
    """The scorecard of one finished run (#1207, docs/challenger.md): built by `runtime/scorecard.py`, rebuilt when the
    row is missing or `version` differs from the builder's. The run files stay the truth."""

    __tablename__ = "scorecards"
    __table_args__ = (UniqueConstraint("ticket", "seq", name="uq_scorecards_run"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket: str = Field(index=True)
    seq: int
    version: int = 1
    data_json: str = "{}"
    built_at: datetime = Field(default_factory=utcnow)


REPO_TABLES = [
    SuggestionRow.__table__, DeploymentRow.__table__, ManagerProblemRow.__table__, ManagerEventRow.__table__,
    MergeMarkRow.__table__, MergeStageRow.__table__, MergeOutcomeRow.__table__, CiRecoveryRow.__table__,
    MergeNoticeRow.__table__, DailyRow.__table__, DailyEntryRow.__table__,
    Check.__table__, CheckRun.__table__, IssueRow.__table__, TriageRow.__table__, RunRow.__table__, SettingRow.__table__,
    HandledReview.__table__, StubRow.__table__, FollowUp.__table__, FindingRow.__table__, FlakyTest.__table__, BrainNoteUse.__table__, BrainRecheck.__table__, BrainFillerOverride.__table__, BrainFillerOff.__table__,
    PremortemRiskRow.__table__, EnvOccurrence.__table__, EnvProblemTicket.__table__, TestFileTime.__table__, TestCaseTime.__table__,
    IdeaRow.__table__, IdeaNoteRow.__table__, IdeaBriefVersionRow.__table__, IdeaFileRow.__table__, IdeaLinkRow.__table__,
    IdeaAiRunRow.__table__, IdeaReviewRow.__table__, IdeaChatMessageRow.__table__,
    ChallengeRow.__table__, ChallengeCaseRow.__table__, ChallengeEventRow.__table__, RulingRow.__table__,
    ChallengeCounterRow.__table__, ChallengeSpendRow.__table__, ChallengeEffectRow.__table__, ScorecardRow.__table__,
    RegressionRow.__table__, CausedByEventRow.__table__,
    FactCheckRow.__table__, FactCheckRunRow.__table__, ChallengeFollowupRow.__table__, ChallengeRequestRow.__table__,
]
#: tables of ~/.mifal/mifal.db (`settings` keys there: global_settings, last_repo)
HOME_TABLES = [
    RepoRow.__table__, SettingRow.__table__, WorkflowTypeRow.__table__, SkillRow.__table__, SkillVersionRow.__table__,
    SkillRuleRow.__table__, SkillUsageRow.__table__, ChatSessionRow.__table__, ToggleRow.__table__,
    ToggleHistoryRow.__table__,
]


#: how long a connection waits for another writer's lock before "database is locked" (seconds). The default of 5 s
#: was too short with several runs, the sync and the merge loop writing at once (4 Dec 2026).
BUSY_TIMEOUT_S = 30


def _on_connect(dbapi_connection, _record) -> None:
    """Every connection: write-ahead logging, so readers never block the writer and the writer never blocks readers
    (the mode is stored in the file; setting it again is cheap), and the same lock wait as `timeout`."""
    cur = dbapi_connection.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_S * 1000}")
    finally:
        cur.close()


def make_engine(db_path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_S}
    )
    event.listen(engine, "connect", _on_connect)
    return engine


def ensure_columns(engine: Engine, tables: list) -> list[str]:
    """Add columns that exist in the models but not in an older DB file (SQLite `ALTER TABLE … ADD COLUMN`; new
    columns must be nullable or have a server-side-free default). Returns "table.column" names added."""
    added: list[str] = []
    with engine.begin() as conn:
        for table in tables:
            have = {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info("{table.name}")')}
            if not have:
                continue  # table is new: create_all made it complete
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    value = col.default.arg
                    default = f" DEFAULT {int(value) if isinstance(value, bool) else repr(value)}"
                elif not col.nullable:
                    default = " DEFAULT 0" if ddl.upper() in ("BOOLEAN", "INTEGER", "FLOAT") else " DEFAULT ''"
                conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}{default}')
                added.append(f"{table.name}.{col.name}")
            for idx in table.indexes:  # create_all skips indexes of tables that already exist
                idx.create(conn, checkfirst=True)
    return added


def create_tables(engine: Engine) -> None:
    """Per-repo tables (the repo's .mifal/mifal.db), upgrading older files in place."""
    SQLModel.metadata.create_all(engine, tables=REPO_TABLES)
    ensure_columns(engine, REPO_TABLES)
    _drop_legacy_settings(engine)


# Settings keys of the removed merge-manager conflict runs. Nothing reads them; start-up deletes them.
_LEGACY_SETTING_KEYS = ("merge_conflict", "merge_conflict_tries")


def _drop_legacy_settings(engine: Engine) -> None:
    table = SettingRow.__table__  # type: ignore[attr-defined]
    with engine.begin() as conn:
        conn.execute(table.delete().where(table.c.key.in_(_LEGACY_SETTING_KEYS)))


def create_home_tables(engine: Engine) -> None:
    """Global tables (~/.mifal/mifal.db), upgrading older files in place."""
    SQLModel.metadata.create_all(engine, tables=HOME_TABLES)
    ensure_columns(engine, HOME_TABLES)
