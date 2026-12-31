"""Schemas: settings."""

from __future__ import annotations

import re
from typing import Annotated, Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from ..models import OPUS as _M_OPUS, SONNET as _M_SONNET
from ..config import DEFAULT_PORT
from .manager import ACTION_NAMES
from .publish import PublishSettings
from .common import BRANCH_PATTERN, GitHubLogin, RiskLevel, ENV_NAME_PATTERN, Effort, GITHUB_SLUG_PATTERN, MODEL_PATTERN, NODE_NAME_PATTERN

TipEffort = Literal["off", "on", "compare"]  # #1308
TipModel = Literal["off", "on", "compare"]  # #1350
PlannerBoost = Literal["off", "on", "compare"]  # #1382
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class RuntimeLimits(BaseModel):
    agent_timeout_s: int = Field(1200, ge=30, le=86400)
    #: #1405: how often mifal extends a step that makes progress by itself (0 = never: the step pauses at its limit)
    agent_extensions: int = Field(2, ge=0, le=2)
    agent_max_turns: int = Field(60, ge=1, le=1000)
    check_timeout_s: int = Field(600, ge=5, le=86400)
    run_max_cost_usd: float = Field(5.0, gt=0, le=1000)
    run_max_duration_s: int = Field(7200, ge=60, le=7 * 86400)


class RuntimeSettings(BaseModel):
    """`runtime:` section of .mifal/config.yaml (phase 3+: the effective settings, global ⊕ repo)."""

    repo: str | None = Field(None, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")  # None = from origin
    #: None = repo default branch. A git ref name; never starts with "-" (it reaches `git fetch` as an argument)
    base_branch: str | None = Field(None, pattern=r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$")
    poll_interval_s: int = Field(30, ge=5, le=3600)
    #: how often an idle repo syncs (and runs its merge tick); equal to `poll_interval_s` = the feature is off
    idle_poll_interval_s: int = Field(180, ge=5, le=3600)
    max_concurrent: int = Field(3, ge=1, le=10)
    #: test and build checks, baselines, merge stage and restack tests running at once across every repo on this machine (runtime/check_slots.py)
    max_concurrent_checks: int = Field(2, ge=1, le=20)
    #: free GB the repo's volume must have before a run, check or merge stage starts (#359; below 3 GB syncs stop writing too)
    min_free_disk_gb: int = Field(10, ge=1, le=1000)
    #: #472: minutes the Run tests step waits for the failed tests on the base commit; then it goes on with no baseline
    baseline_timeout_min: int = Field(20, ge=1, le=600)
    default_model: str = Field(_M_SONNET, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,99}$")
    default_effort: Effort | None = None  # phase 5
    #: #1308: off | on | compare: the Coder runs at high on a ticket the Planner's tip calls hard
    tip_effort: TipEffort = "off"
    #: #1350: off | on | compare: the Coder runs on Opus on a ticket whose tip says opus (only raises)
    tip_model: TipModel = "off"
    #: #1382: off | on | compare: the Planner of a normal run (and its re-plans) runs on Opus at high effort (only raises)
    planner_boost: PlannerBoost = "off"
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    #: phase 6 (docs/repo-knowledge.md §8, §9)
    env_allow: list[str] = Field(default_factory=list)
    learn_from_runs: bool = True
    #: phase 7 (docs/brain.md): the brain vault ("" = <mifal home>/brain; $MIFAL_BRAIN_DIR overrides)
    brain_dir: str = ""
    #: multiple nodes (GlobalSettings.node_name / auto_take_authors)
    node_name: str = ""
    auto_take_authors: list[str] = Field(default_factory=list)
    #: umbrellas (docs/workflows.md, "Umbrellas"): `umbrellas` is the global toggle `mifal-167-umbrellas`;
    #: `stack_umbrellas` is read by the stacked-umbrella runs
    umbrellas: bool = False
    stack_umbrellas: bool = True
    #: "Only mifal changes labels": every hand edit of a mifal label on GitHub is reverted (adding the trigger still starts)
    labels_locked: bool = False
    #: what a local test check runs (docs/repo-knowledge.md, "Local tests"): everything, or the tests near the change
    local_tests: Literal["everything", "near_change"] = "everything"
    #: the merge stage's Tests step after a rebase (docs/merge-stage.md): targeted tests on this Mac, or only GitHub CI
    #: "Tests after a rebase" in the merge stage; the repo's computed default when it sets none (merge_tests_default.py)
    merge_tests: Literal["local", "ci"] = "local"
    #: where a ticket's tests run (#838): "ci" = only in GitHub CI (the run skips the local Tests node but waits for CI in
    #: parallel with the reviewers, #854); "local" = on this Mac as before. The repo's computed default when it sets none
    tests_in: Literal["local", "ci"] = "local"
    #: the Run tests check skips the test files the Coder already ran cleanly on exactly this code (#395,
    #: docs/repo-knowledge.md); only in effect when CI runs the full suite
    reuse_agent_tests: bool = True
    #: which brain notes wait for the owner's approval (docs/brain.md): everything, or only decisions, conventions and
    #: architecture (test-howto, environment and flaky-test notes with valid evidence merge by themselves)
    brain_approval: Literal["everything", "decisions", "auto"] = "everything"
    #: days a finished run's worktree is kept before the cleanup removes it (docs/phase2.md §4)
    worktree_keep_days: int = Field(3, ge=0, le=365)
    #: before/after phone shots of the routes a change touches, for the UI and UX reviewers (docs/phone-audit.md): at most
    #: this many routes per run (0 = no shots) and this many seconds for each side (before, after)
    phone_audit_max_routes: int = Field(6, ge=0, le=50)
    #: #1473: questions are answered first, the picks of mifal and the assistant come after (off = recommended first, marked)
    answer_first: bool = False
    #: the wall around the programs agents start (#1472, docs/security.md): off | report (counts only) | on
    agent_wall: Literal["off", "report", "on"] = "report"
    phone_audit_timeout_s: int = Field(240, ge=30, le=3600)
    #: shell commands an umbrella that runs as one checks its integration branch with before its final PR is reviewed
    #: (the web e2e, the phone audit, the design flows); empty = none (docs/workflows.md, "Run as one")
    integration_checks: list[str] = Field(default_factory=list)
    #: repo-relative globs of files a change should draw attention to ("Where to look"); empty by default
    shared_files: list[str] = Field(default_factory=list)
    #: files whose change makes the test map select everything (#255); globs, a name without `/` matches at any depth
    test_map_global_files: list[str] = Field(default_factory=lambda: list(DEFAULT_TEST_MAP_GLOBAL_FILES))
    #: follow-up triage (docs/phase2.md): one cleanup ticket a week from the pending follow-ups, on this weekday
    follow_up_cleanup: bool = True
    follow_up_cleanup_day: Weekday = "mon"
    #: design acceptance (docs/workflows.md, "Design acceptance"): the walk of a design umbrella's flow map before it closes
    design_acceptance: bool = True
    acceptance_command: str = ""
    acceptance_url: str = ""
    acceptance_timeout_s: int = 600
    acceptance_max_cost_usd: float = 2.0
    acceptance_max_rounds: int = 3


#: files whose change can change what any server test does: the test map then selects everything (#255). Test helpers
#: that are not tests (`server/tests/helpers.py`) are covered by `local_tests.affects_every_test`.
DEFAULT_TEST_MAP_GLOBAL_FILES: tuple[str, ...] = (
    "conftest.py", "pyproject.toml", "uv.lock", "*.lock", "package-lock.json", "**/seeds/**", ".github/**",
)


#: phase-2 RuntimeSettings defaults; a migrated `runtime:` key equal to one of these is dropped (inherits)
PHASE2_DEFAULTS: dict[str, object] = {
    "poll_interval_s": 30,
    "max_concurrent": 3,
    "default_model": _M_SONNET,
    "limits": RuntimeLimits().model_dump(),
}


DEFAULT_REPO_MAX_CONCURRENT = 1


class ChatSettings(BaseModel):
    """Chat integrations (docs/chat.md). Secrets (the bot token) and the allow-list live in the env, not here."""

    telegram_enabled: bool = False
    #: push a message to every allowed chat when an attention item of this kind appears (docs/chat.md, "Notifications")
    notify_question: bool = True
    notify_environment: bool = True
    notify_run_failed: bool = True
    notify_merge_failed: bool = True
    notify_needs_review: bool = True
    notify_base_red: bool = True
    #: #398: the Claude usage limit started (and ended): one message for the account, not one per run
    notify_usage_limit: bool = True


class ChatServiceStatus(BaseModel):
    name: str
    enabled: bool
    #: disabled | running | missing_token | error
    state: Literal["disabled", "running", "missing_token", "error"]
    token_configured: bool = False
    allowed_count: int = 0
    error: str | None = None
    #: "@username" of the bot, once a check has seen it (run when the service starts, and by `POST /api/chat/reload`)
    bot_username: str | None = None
    #: ISO time of the last successful call; with `error` set it says how long the service has been failing
    last_ok_at: str | None = None
    #: seconds the service is rate-limited for (Telegram's retry_after), when it is
    retry_after_s: int | None = None


class ChatStatus(BaseModel):
    """`GET /api/chat/status`: never carries the token or the allowed ids."""

    services: list[ChatServiceStatus] = Field(default_factory=list)
    #: env var names and the dotenv file the integration reads (for the settings page hint)
    env_file: str = ""
    token_env: str = ""
    allowed_env: str = ""


#: empty = the GitHub account mifal acts as (the `gh` login) is the only author whose tasks a node takes by itself
DEFAULT_AUTO_TAKE_AUTHORS: list[str] = []


DEFAULT_MANAGER_CAP_USD = 5.0
DEFAULT_MANAGER_MODEL = _M_SONNET
DEFAULT_MANAGER_ESCALATION_MODEL = _M_OPUS
DEFAULT_MANAGER_REVIEW_MODEL = _M_OPUS
DEFAULT_MANAGER_SWEEP_S = 300
DEFAULT_MANAGER_STUCK_FACTOR = 3
DEFAULT_MANAGER_MAX_AUTO = 2

ManagerLevel = Literal["off", "suggest", "auto"]
ManagerEffort = Literal["low", "medium", "high"]


def _known_actions(v: dict[str, str]) -> dict[str, str]:
    unknown = sorted(set(v) - set(ACTION_NAMES))
    if unknown:
        raise ValueError(f"unknown manager action: {', '.join(unknown)}")
    return v


class ManagerDefaults(BaseModel):
    """`manager` of the global settings (docs/manager.md): the board manager's defaults for every repo. Off by default."""

    enabled: bool = False
    #: per action: `off` (never offered), `suggest` (a button) or `auto` (applied by the manager); an action that is
    #: not listed has its default (`runtime/manager/levels.py`)
    levels: dict[str, ManagerLevel] = Field(default_factory=dict)
    model: str = Field(DEFAULT_MANAGER_MODEL, pattern=MODEL_PATTERN)
    escalation_model: str = Field(DEFAULT_MANAGER_ESCALATION_MODEL, pattern=MODEL_PATTERN)
    #: how hard each model thinks (and how readily it uses its read-only tools): low, medium or high
    effort: ManagerEffort = "medium"
    escalation_effort: ManagerEffort = "medium"
    #: the model and effort that decide a problem whose run waits at a User review (kinds `question`, `needs_review`)
    review_model: str = Field(DEFAULT_MANAGER_REVIEW_MODEL, pattern=MODEL_PATTERN)
    review_effort: ManagerEffort = "high"
    #: the agent's budget per UTC day and repo, in USD; above it the manager asks no more
    daily_cap_usd: float = Field(DEFAULT_MANAGER_CAP_USD, ge=0, le=100000)
    sweep_interval_s: int = Field(DEFAULT_MANAGER_SWEEP_S, ge=30, le=3600)
    #: a step is stuck when it runs this many times longer than its usual duration
    stuck_factor: int = Field(DEFAULT_MANAGER_STUCK_FACTOR, ge=1, le=20)
    #: automatic actions on one problem cause; the next decision is a suggestion
    max_auto_per_cause: int = Field(DEFAULT_MANAGER_MAX_AUTO, ge=0, le=10)
    #: Pause: while true the manager only suggests, it applies nothing by itself
    paused: bool = False
    #: one inbox and Telegram message a day with what the manager handled, what waits and the cost
    digest: bool = False
    #: the harness review may offer "Report to mifal" (a redacted issue on mifal's own repo, sent only on a click)
    report_misses: bool = True

    @field_validator("levels")
    @classmethod
    def _known(cls, v: dict[str, str]) -> dict[str, str]:
        return _known_actions(v)


class ManagerSettings(BaseModel):
    """`runtime.manager` of a repo (docs/manager.md): overrides of `ManagerDefaults`. None (and an unlisted action)
    inherits the global value."""

    enabled: bool | None = None
    levels: dict[str, ManagerLevel] = Field(default_factory=dict)
    model: str | None = Field(None, pattern=MODEL_PATTERN)
    escalation_model: str | None = Field(None, pattern=MODEL_PATTERN)
    effort: ManagerEffort | None = None
    escalation_effort: ManagerEffort | None = None
    review_model: str | None = Field(None, pattern=MODEL_PATTERN)
    review_effort: ManagerEffort | None = None
    daily_cap_usd: float | None = Field(None, ge=0, le=100000)
    sweep_interval_s: int | None = Field(None, ge=30, le=3600)
    stuck_factor: int | None = Field(None, ge=1, le=20)
    max_auto_per_cause: int | None = Field(None, ge=0, le=10)
    paused: bool | None = None
    digest: bool | None = None
    report_misses: bool | None = None

    @field_validator("levels")
    @classmethod
    def _known(cls, v: dict[str, str]) -> dict[str, str]:
        return _known_actions(v)


class EffectiveManager(ManagerDefaults):
    """global ⊕ repo: every field concrete, exactly what the engine uses."""


DEFAULT_CHALLENGER_WEEKLY_CAP_USD = 25.0
DEFAULT_CHALLENGER_LOOK_MAX_USD = 1.0
DEFAULT_CHALLENGER_MODEL = _M_OPUS
DEFAULT_CHALLENGER_OWN_ACTIONS = 5
DEFAULT_CHALLENGER_OWNER_CARDS = 3


class ChallengerSettings(BaseModel):
    """`challenger` of the global settings (docs/challenger.md): the budget and limits of the Challenger. The agent
    cannot change them. The feature itself is the toggle `mifal-1204-challenger` (Off by default)."""

    #: the agent's paid work per week, in USD; at the cap paid work stops until the next week
    weekly_cap_usd: float = Field(DEFAULT_CHALLENGER_WEEKLY_CAP_USD, ge=0, le=100000)
    #: the most one look may cost, in USD
    look_max_usd: float = Field(DEFAULT_CHALLENGER_LOOK_MAX_USD, ge=0, le=100000)
    model: str = Field(DEFAULT_CHALLENGER_MODEL, pattern=MODEL_PATTERN)
    effort: Effort = "high"
    #: notes it may retire, switch, queue or fact-check by itself per week
    own_actions_per_week: int = Field(DEFAULT_CHALLENGER_OWN_ACTIONS, ge=0, le=1000)
    #: owner cards open at once; the rest wait in line
    owner_cards_open_max: int = Field(DEFAULT_CHALLENGER_OWNER_CARDS, ge=0, le=100)

    @field_validator("weekly_cap_usd", "look_max_usd", "own_actions_per_week", "owner_cards_open_max", mode="before")
    @classmethod
    def _not_negative(cls, v, info):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0:
            raise ValueError(f"error: {info.field_name} is negative. next: set it to 0 or more")
        return v

    @model_validator(mode="after")
    def _look_within_cap(self):
        if self.look_max_usd > self.weekly_cap_usd:
            raise ValueError("error: look_max_usd is above weekly_cap_usd. next: lower look_max_usd or raise weekly_cap_usd")
        return self


_LAB_HOURS_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])$")


def parse_lab_hours(spec: str) -> tuple[int, int] | None:
    """`lab.hours` as (start, end) in minutes after midnight, or None for "always" (empty). The start is in, the end is out;
    an end before the start goes over midnight. A value that is not `HH:MM-HH:MM`, or whose ends are equal, is a ValueError."""
    if spec == "":
        return None
    m = _LAB_HOURS_RE.match(spec)
    if m is None:
        raise ValueError("error: lab.hours is not a time range. next: write it as 23:00-07:00, or leave it empty for always")
    start, end = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    if start == end:
        raise ValueError("error: lab.hours starts and ends at the same time. next: give two different times, or leave it empty for always")
    return start, end


class LabSettings(BaseModel):
    """`lab` of the global settings (docs/lab.md "Hours"). The Lab itself is the toggle `mifal-1384-lab` (Off by default)."""

    #: when the Lab may start a job, in the machine's local time: `HH:MM-HH:MM`, may go over midnight (`23:00-07:00`); empty = always
    hours: str = ""

    @field_validator("hours", mode="before")
    @classmethod
    def _range(cls, v):
        if not isinstance(v, str):
            raise ValueError("error: lab.hours is not a time range. next: write it as 23:00-07:00, or leave it empty for always")
        parse_lab_hours(v)
        return v

    #: the folder `mifal lab pdf` writes to; empty = `.mifal/experiments` in the repo's folder; a relative path counts from the repo's folder
    pdf_dir: str = ""

    @field_validator("pdf_dir", mode="before")
    @classmethod
    def _pdf_dir(cls, v):
        if not isinstance(v, str):
            raise ValueError("error: lab.pdf_dir is not a path. next: give a folder path, or leave it empty")
        v = v.strip()
        if "\x00" in v:
            raise ValueError("error: lab.pdf_dir has a NUL character. next: give a plain folder path, or leave it empty")
        if len(v) > 1000:
            raise ValueError("error: lab.pdf_dir is too long. next: give a shorter path, or leave it empty")
        return v


class GlobalSettings(BaseModel):
    """Global defaults (`settings.global_settings` in ~/.mifal/mifal.db)."""

    poll_interval_s: int = Field(30, ge=5, le=3600)
    #: cap on concurrently running runs across every repo
    max_concurrent_total: int = Field(2, ge=1, le=50)
    #: check scripts (test suites, builds) running at once across every repo: each one can load every core
    max_concurrent_checks: int = Field(2, ge=1, le=20)
    #: free GB the repo's volume must have before a run, check or merge stage starts (#359; below 3 GB syncs stop writing too)
    min_free_disk_gb: int = Field(10, ge=1, le=1000)
    #: #472: minutes the Run tests step waits for the failed tests on the base commit; then it goes on with no baseline
    baseline_timeout_min: int = Field(20, ge=1, le=600)
    default_model: str = Field(_M_SONNET, pattern=MODEL_PATTERN)
    default_effort: Effort | None = None  # phase 5
    tip_effort: TipEffort = "off"  # #1308
    tip_model: TipModel = "off"  # #1350
    planner_boost: PlannerBoost = "off"  # #1382
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    learn_from_runs: bool = True  # phase 6: the post-run retro proposes learnings
    brain_dir: str = Field("", max_length=1000)  # phase 7: "" = <mifal home>/brain
    #: read by `mifal serve` at start (changing them needs a restart)
    host: str = Field("127.0.0.1", min_length=1, max_length=255)
    port: int = Field(DEFAULT_PORT, ge=1, le=65535)
    #: publish mifal on the tailnet with `tailscale serve` (docs/service.md); the server still binds loopback
    tailscale_serve: bool = False
    #: Tailscale logins allowed besides the node's owner (who is always allowed)
    tailscale_allowed_logins: list[str] = Field(default_factory=list, max_length=50)
    #: self-update of mifal's own checkout (docs/self-update.md): off | notify (banner) | auto (when idle)
    self_update: Literal["off", "notify", "auto"] = "notify"
    self_update_interval_s: int = Field(120, ge=30, le=86400)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    #: the board merge manager (merge_manager.py): off by default, since it merges PRs on GitHub. Off hides it on the
    #: board and the API and chat commands refuse it
    merge_manager: bool = False
    #: the merge levels a new board starts with (#1187): the risk levels that merge by themselves. None = never set, so
    #: the code default (low only) stays. A board's own saved rules win
    merge_default_auto: list[RiskLevel] | None = None
    #: GitHub logins whose issues auto-merge on a board with no saved authors. Empty = the cached GitHub account
    merge_default_authors: list[GitHubLogin] = Field(default_factory=list, max_length=100)
    #: "Add repo" remembers the last GitHub owner, visibility and parent folder (#1018)
    add_repo_owner: str = Field("", max_length=100)
    add_repo_visibility: Literal["private", "public"] = "private"
    add_repo_parent: str = Field("", max_length=1000)
    #: kill switch: while on, no verify run deploys (docs/prod.md); runs wait before the deploy
    pause_deploys: bool = False
    #: the style of the TL;DR summary the built-in `tldr` skill adds to chat replies while it is On (docs/skills.md)
    tldr_style: Literal["technical", "human"] = "technical"
    #: this machine's name when several mifal nodes share a repo (docs/workflows.md §Multiple nodes); "" = one node,
    #: no claiming
    node_name: str = Field("", pattern=NODE_NAME_PATTERN)
    #: issue authors whose Ready tasks a node takes by itself (GitHub login or email, case-insensitive); other
    #: authors' tasks are only taken when moved by hand. Only used when `node_name` is set. Empty = the GitHub account
    #: mifal acts as
    auto_take_authors: list[str] = Field(default_factory=lambda: list(DEFAULT_AUTO_TAKE_AUTHORS), max_length=50)
    #: the board manager's defaults (docs/manager.md); a repo overrides them under `runtime.manager`
    manager: ManagerDefaults = Field(default_factory=ManagerDefaults)
    #: the Challenger's budget and limits (docs/challenger.md); global only
    challenger: ChallengerSettings = Field(default_factory=ChallengerSettings)
    #: the Lab's hours (docs/lab.md); global only: every repo shares one Claude login
    lab: LabSettings = Field(default_factory=LabSettings)


class UpdateCommit(BaseModel):
    sha: str
    subject: str


class UpdateState(BaseModel):
    """`GET /api/update`: where the self-update of mifal's own checkout stands."""

    status: Literal["unavailable", "up_to_date", "available", "blocked", "waiting", "applying", "failed", "done"]
    mode: Literal["off", "notify", "auto"] = "notify"
    #: unavailable / blocked: why
    reason: str | None = None
    #: blocked: not_on_base | dirty | local_commits | manual_deps
    blocker: str | None = None
    #: blocked (manual_deps): the command to run by hand
    command: str | None = None
    behind: int = 0
    commits: list[UpdateCommit] = Field(default_factory=list)
    current: str | None = None
    target: str | None = None
    #: the pending change touches server/ (a restart is needed) / only web/ (reload the page afterwards)
    needs_restart: bool = False
    needs_reload: bool = False
    #: waiting: steps still in flight (runs parked between steps are not counted)
    running: int = 0
    #: waiting: merge stages still running
    merging: int = 0
    #: applying: the current step
    step: str | None = None
    error: str | None = None
    #: one per server process: a client that sees it change knows the restarted server is up
    boot_id: str | None = None


class RuntimeLimitsOverride(BaseModel):
    """Per-repo limit overrides; None = inherit the global value."""

    agent_timeout_s: int | None = Field(None, ge=30, le=86400)
    agent_extensions: int | None = Field(None, ge=0, le=2)
    agent_max_turns: int | None = Field(None, ge=1, le=1000)
    check_timeout_s: int | None = Field(None, ge=5, le=86400)
    run_max_cost_usd: float | None = Field(None, gt=0, le=1000)
    run_max_duration_s: int | None = Field(None, ge=60, le=7 * 86400)


_DOMAIN_PATTERN = r"^(?:\*\.)?[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*$"


class WebAddedHost(BaseModel):
    """A host added to `domains` by an "Always allow" answer (#713): when, and for which ticket."""

    host: str
    at: str = ""
    ticket: str = ""


class WebAccessSettings(BaseModel):
    """The top-level `web_access:` key of the repo's config.yaml (#709, #713): what the planner and coder may read."""

    domains: list[Annotated[str, Field(pattern=_DOMAIN_PATTERN, max_length=200)]] = Field(default_factory=list, max_length=50)
    roles: list[Literal["planner", "coder"]] = Field(default_factory=lambda: ["planner", "coder"])
    ask: bool = True  # an unknown host becomes a request for the owner (False: refused, the run fails at step end)
    hold_minutes: int = Field(10, ge=1, le=120)
    builtin: bool = True  # the docs and registries list
    added: list[WebAddedHost] = Field(default_factory=list, max_length=200)  # provenance of hosts added by approvals

    @field_validator("domains")
    @classmethod
    def _lower(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(d.lower() for d in v))


class RepoSettings(BaseModel):
    """`runtime:` section of <repo>/.mifal/config.yaml. Every None inherits (global, or the built-in default)."""

    repo: str | None = Field(None, pattern=GITHUB_SLUG_PATTERN)  # None = from origin
    base_branch: str | None = Field(None, pattern=BRANCH_PATTERN)  # None = repo default branch
    max_concurrent: int | None = Field(None, ge=1, le=10)  # None = DEFAULT_REPO_MAX_CONCURRENT
    default_model: str | None = Field(None, pattern=MODEL_PATTERN)
    default_effort: Effort | None = None  # phase 5; None = inherit
    tip_effort: TipEffort | None = None  # #1308; None = inherit
    tip_model: TipModel | None = None  # #1350; None = inherit
    planner_boost: PlannerBoost | None = None  # #1382; None = inherit
    limits: RuntimeLimitsOverride = Field(default_factory=RuntimeLimitsOverride)
    #: phase 4: takes bare-trigger-label issues when several workflows share the label; None = first active `dev`
    default_workflow: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    #: phase 6: env var names (from the main checkout's .env / mifal's environment) passed to agents and checks
    env_allow: list[Annotated[str, Field(pattern=ENV_NAME_PATTERN)]] = Field(default_factory=list, max_length=50)
    learn_from_runs: bool | None = None  # None = inherit GlobalSettings.learn_from_runs
    #: stacked umbrella runs (docs/workflows.md, "Umbrellas"); None = the default, on
    stack_umbrellas: bool | None = None
    #: "Only mifal changes labels" (docs/workflows.md §4); None = the default, off
    labels_locked: bool | None = None
    #: "Local tests" (docs/repo-knowledge.md); None = the default, everything
    local_tests: Literal["everything", "near_change"] | None = None
    #: "Tests after a rebase" (docs/merge-stage.md); None = the computed default: ci for a repo with CI, else local
    merge_tests: Literal["local", "ci"] | None = None
    #: "Tests run in" (#838); None = the computed default: ci for a repo with CI, else local
    tests_in: Literal["local", "ci"] | None = None
    #: "Reusing the Coder's tests" (docs/repo-knowledge.md); None = the default, on
    reuse_agent_tests: bool | None = None
    #: "Ask me to approve" for brain notes (docs/brain.md); None = the default, everything
    brain_approval: Literal["everything", "decisions", "auto"] | None = None
    #: days to keep the worktree of a finished run; None = the default, 3
    worktree_keep_days: int | None = Field(None, ge=0, le=365)
    #: routes per run with phone shots (0 = off) and seconds per side; None = the defaults, 6 and 240
    phone_audit_max_routes: int | None = Field(None, ge=0, le=50)
    #: answer first, then see the picks (#1473); None = the default, off
    answer_first: bool | None = None
    #: "Wall around agents' programs" (#1472); None = the default, report
    agent_wall: Literal["off", "report", "on"] | None = None
    phone_audit_timeout_s: int | None = Field(None, ge=30, le=3600)
    integration_checks: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(default_factory=list, max_length=10)
    #: how often an idle repo syncs; None = 180. The same value as the poll interval turns the feature off
    idle_poll_interval_s: int | None = Field(None, ge=5, le=3600)
    #: files shared across the repo (globs); a change to one is listed under "Where to look"
    shared_files: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=100)
    #: globs of files that make the test map select everything (docs/ci.md); empty = the defaults
    test_map_global_files: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=100)
    #: the weekly follow-up cleanup ticket; None = the default, on
    follow_up_cleanup: bool | None = None
    #: the weekday of the cleanup ticket; None = the default, Monday
    follow_up_cleanup_day: Weekday | None = None
    #: design acceptance of a design umbrella; None = the defaults (on; no command, so the walk is unavailable;
    #: 600 s, $2 for the visual review, 3 rounds)
    design_acceptance: bool | None = None
    acceptance_command: str | None = Field(None, max_length=500)
    acceptance_url: str | None = Field(None, max_length=300)
    acceptance_timeout_s: int | None = Field(None, ge=10, le=7200)
    acceptance_max_cost_usd: float | None = Field(None, gt=0, le=100)
    acceptance_max_rounds: int | None = Field(None, ge=1, le=10)
    #: the board manager (docs/manager.md)
    manager: ManagerSettings = Field(default_factory=ManagerSettings)
    #: #709: stored as the top-level `web_access:` key (not under `runtime:`); empty = no web access
    web_access: WebAccessSettings = Field(default_factory=WebAccessSettings)
    #: the publish workflow (docs/publish.md): where static files go, and whether the repo serves them
    publish: PublishSettings = Field(default_factory=PublishSettings)


class RepoSettingsView(BaseModel):
    overrides: RepoSettings
    #: global ⊕ overrides, exactly what the engine uses (without the MIFAL_POLL_INTERVAL_S test override)
    effective: RuntimeSettings
    #: the manager's settings, global ⊕ overrides
    manager: EffectiveManager = Field(default_factory=EffectiveManager)
    #: what `merge_tests` is when the repo sets none, and why ("this repo has CI")
    merge_tests_default: Literal["local", "ci"] = "local"
    merge_tests_reason: str = ""
    #: what `tests_in` is when the repo sets none, and why
    tests_in_default: Literal["local", "ci"] = "local"
    tests_in_reason: str = ""
