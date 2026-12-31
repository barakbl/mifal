"""`Runtime`: lock, scheduler, sync loop and the control API used by the HTTP layer and `mifal run`.

One process per project owns the runtime (`runtime/.lock`). Others are observers: they serve status, move issues
on GitHub directly, and forward cancel / retry / explore to the owner through request files.
"""

from __future__ import annotations

import asyncio
import re
import contextlib
import hashlib
import json
import logging
import shutil
import threading
import time
from collections.abc import AsyncIterator, Callable, Collection, Iterator
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, col, select

from .states import (
    can_hold_label_request,
    is_active,
    is_executing,
    is_failed_or_cancelled,
    is_finished,
    is_in_flight,
    is_live,
    is_succeeded_or_waiting,
)
from .. import blind_pick, challenges, deploy_manager, disk, features, lab, lab_ask, lab_explore, lab_own, lab_trial, ticket_ok, ticket_questions
from ..config import Project
from ..db import IssueRow, PremortemRiskRow, RunRow, utcnow
from .. import profile as repo_profile
from .. import prod_verify
from .. import sandbox as sandbox_mod
from ..graph import load_graph_file, validate_for_activation
from ..logs import repo_context
from ..schemas import (
    StackRebasePreview,
    StackRebaseResult,
    AcceptDesignRequest,
    StepReview,
    AnswerReviewRequest,
    WebChoice,
    CloseFailedRequest,
    CloseReviewRequest,
    FinishDesignRequest,
    FeedbackRef,
    FindingsCheckReport,
    IssueRef,
    MoveIssueRequest,
    PlannerOutput,
    PrRef,
    Risk,
    RunError,
    RunKind,
    RunRecord,
    RunRef,
    RunSummary,
    RuntimeStatus,
    VerifyInfo,
    ValidationIssue,
    WorkflowGraph,
    WorkflowMeta,
    WorkflowVersion,
)
from ..schemas.settings import DEFAULT_MANAGER_SWEEP_S, RuntimeSettings
from ..settings import (
    LAST_SYNC_AT,
    RUNTIME_PAUSED,
    get_setting,
    load_manager,
    load_settings,
    poll_interval_override,
    set_setting,
)
from ..util import atomic_write, iso
from .. import model_override
from ..workflows import (
    VersionNotFound,
    WorkflowInvalid,
    WorkflowNotFound,
    WorkflowStore,
    NODE_PREFIX,
    claim_label,
    claimed_node,
    claimed_workflow,
    dump_graph,
    node_label,
)
from .baseline import BaselineService
from . import umbrella_lanes
from .build import build_ports
from .bus import Bus
from .daily import DailyService
from .retro_decisions import file_decisions
from .executor import ExecEnv, RunExecutor, initial_frontier, load_allowed_env, redactor_for, reviewer_nodes
from .labels import (
    DEFAULT_TRIGGER,
    FAILED,
    NEEDS_INPUT,
    RISK_PREFIX,
    apply,
    final_label,
    on_continue,
    on_failure,
    on_risk,
    on_success,
    required_labels,
    risk_label,
    trigger_label,
)
from .nodes import claim_issue as claim_node_issue
from .nodes import may_auto_take, release_issue
from .paths import EXPLORE_TICKET, FINDINGS_CHECK_JSON, REVIEW_JSON, RuntimePaths, issue_branch
from .ports import GhIssueDetail, GitHubRateLimited, Ports
from .umbrella_run import UmbrellaExecutor
from .deploy_group import DeployGroup, GroupError  # noqa: F401
from .verify import VerifyExecutor
from .verify_recovery import RecoveryRefused, VerifyRecovery
from .recovery import copy_step_folders, mark_stopped, plan_resume, recover_interrupted
from .redact import project_redactor
from .requests import (
    ControlRequest,
    LockInfo,
    acquire_lock,
    release_lock,
    take_requests,
    write_request,
)
from .issue_watch import overlap_choice_read, ticket_changed_choice_read, with_read_as
from . import no_change as no_change_mod, text_changed as text_changed_mod
from .not_done import not_done_choice
from .runindex import (
    _iso_dt,
    RunIndex,
    append_event,
    end_wait,
    is_review_run,
    now_iso,
    run_duration_ms,
    save_record,
    save_step,
    summarize,
)
from .slots import RunSlots
from .first_sync import FirstSyncGate
from .usage_limit import UsageLimit
from .stack import Stacker, stack_wait_s, open_blockers, stackable_blocker
from .status_comment import StatusComment
from . import integration, leftovers, never_ask, proc_group, spec_shots, net_intake, replace_facts, temp_folders, web_requests as web_req
from ..net_service import NetError
from . import inspector as inspector_mod
from . import origin, port_blocks
from .parts_sync import PartsSync
from ..schemas.run_origin import ActorAction, ReplanOf
from . import umbrella as umbrella_mod
from . import lane_units, umbrella_money
from .sync import Syncer, apply_issue, pick_default_workflow

log = logging.getLogger("mifal.runtime")

CHALLENGER_CHECK_S = 3600.0  # how often the Challenger's loop looks at whether the weekly pass is due
INSPECTOR_ACTOR = "inspector"  # `started_by.actor` of the run an umbrella inspector re-plan starts

#: how long syncing pauses after a rate limit with no known reset time (GitHub's secondary limits clear within a minute)
RATE_LIMIT_BACKOFF = timedelta(seconds=60)
#: an unchanged sync pass still tells the UI "last synced" this often, as a light `runtime` event
LIGHT_RUNTIME_EVERY_S = 60.0

IDLE_AFTER_S = 600.0  # a repo with nothing going on for this long syncs at `idle_poll_interval_s`
MERGE_TICK_S = 60.0  # how often the merge manager checks every active board for PRs it may merge
SCHEDULER_TICK_S = 1.0
LEFTOVER_POLL_S = 30.0  # how often the watcher looks for runaway processes of running steps (#487)
LEFTOVER_SWEEP_S = 3600.0  # how often marked programs that nobody owns any more are stopped (#1482)
#: phase 6: an automatic re-verify for the same setup files runs at most once per this many seconds, so a verify that
#: fails (or cannot fingerprint) never turns every issue run start into another explore run
REVERIFY_RETRY_S = 6 * 3600.0
BRAIN_MARKER = "brain-upkeep.json"  # .mifal/runtime/brain-upkeep.json: {job key: epoch s}
BRAIN_SWEEP_S = 24 * 3600.0
BRAIN_LINT_S = 7 * 24 * 3600.0
REVERIFY_MARKER = "reverify.json"  # .mifal/runtime/reverify.json: {"target": <fingerprint>, "at": <epoch s>}
OBSERVER_POLL_S = 2.0
OBSERVER_APPLY_S = 5.0  # #1570: how long an answer round written through the owner process is waited for
_FAR = float("inf")


class GitHubNotConfigured(RuntimeError):
    """No GitHub repository could be determined (no `runtime.repo` setting and no GitHub `origin` remote)."""

    def __init__(self) -> None:
        super().__init__(
            "No GitHub repository is configured. Set it in Settings → Repository, or add a GitHub `origin` remote "
            "to this project, then try again."
        )


class WorkflowInactive(ValueError):
    """The workflow has no active version (or no usable one): nothing can be queued on it (HTTP 409 `workflow_inactive`)."""

    def __init__(self, workflow_id: str, message: str | None = None) -> None:
        super().__init__(message or f"Workflow {workflow_id!r} is not active")
        self.workflow_id = workflow_id


class MoveRefused(ValueError):
    """A move the run state does not allow (docs/workflows.md §4): `code` is `run_active`, `not_in_ready` or
    `not_failed`. Nothing was changed."""

    def __init__(self, code: str, message: str, **extra: object) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra  # `replaces_pr`: {"pr": N}


#: a hand-made start (Ready move) on a card in one of these starts over; sync never resets after `succeeded`


class IssueClaimedElsewhere(ValueError):
    """The issue belongs to another workflow (HTTP 409 `claimed`); move it to a workflow first."""

    def __init__(self, owner: str) -> None:
        super().__init__(f"This issue is claimed by workflow {owner!r}; use \"Move to workflow\" first")
        self.owner = owner


class IssueClaimedByNode(ValueError):
    """Another mifal node holds the issue (HTTP 409 `claimed_by_node`); move it back to Backlog there to release it."""

    def __init__(self, node: str) -> None:
        super().__init__(f"This issue is taken by mifal node {node!r}; move it to Backlog to release it")
        self.node = node


class ActivationFailed(ValueError):
    """`set_active_version` was refused: the version has validation errors (HTTP 422 `ActivationError`)."""

    def __init__(self, workflow_id: str, issues: list[ValidationIssue]) -> None:
        errors = [i for i in issues if i.severity == "error"]
        super().__init__(f"Workflow {workflow_id!r} has {len(errors)} error(s): {errors[0].message if errors else ''}")
        self.workflow_id = workflow_id
        self.issues = issues


def more_time_answer_ok(answers: list[str]) -> bool:
    """The one answer of a "More time" review: `stop`, or `extend:<minutes>` with 1 to 240 minutes."""
    if len(answers) != 1:
        return False
    first = answers[0]
    if first == "stop":
        return True
    head, _, tail = first.partition(":")
    return head == "extend" and tail.isdigit() and 1 <= int(tail) <= 240


class TimeNotAllowed(RuntimeError):
    """#1405: more time cannot be given (HTTP 409): the run's cost limit is reached."""


class NotWaiting(LookupError):
    """Phase 5: the issue's latest run is not waiting at a User review (HTTP 409 `not_waiting`)."""

    def __init__(self, number: int) -> None:
        super().__init__(f"Issue #{number} is not waiting for an answer")
        self.number = number


FLAKY_CLEANED = "flaky_registry_cleaned_614"  # the one-time cleanup of the 7-8 Dec base-run records ran
FLAKY_CLEANED_726 = "flaky_registry_cleaned_726"  # the second one: the 7-10 Dec base records with no text (#726)


#: The background loops and one-time backfills an owner starts, by name (`Runtime(loops=...)`), in start order. Each one
#: acts on its own clock: `scheduler` starts queued runs, `sync` reads GitHub, `merge` presses Merge on every board.
LOOPS: dict[str, tuple[str, str | None]] = {  # name -> (coroutine method, task name)
    "sync": ("_sync_loop", None),
    "scheduler": ("_scheduler_loop", None),
    "merge": ("_merge_loop", None),
    "follow_up_backfill": ("_follow_up_backfill", None),  # one-time; cancelled with the loops
    "follow_up_duplicates": ("_follow_up_duplicates", None),  # one-time duplicate merge
    "findings_backfill": ("_findings_backfill", None),  # one-time, no agent calls
    "disk": ("_disk_loop", None),
    "leftovers": ("_leftover_loop", "mifal-leftovers"),
    "manager": ("_manager_loop", "mifal-manager"),
    "scorecard_backfill": ("_scorecard_backfill", "mifal-scorecard-backfill"),  # one-time
    "challenger": ("_challenger_loop", "mifal-challenger"),
    "net": ("_net_loop", "mifal-net"),  # #1480: the approved safety net's rounds, one step at a time
    "lab": ("_lab_loop", "mifal-lab"),  # #1386: the Lab's jobs, one at a time, behind the real tickets
}


def loop_names(loops: bool | Collection[str]) -> frozenset[str]:
    """`Runtime(loops=...)` as names: True is all of them, False none. An unknown name is an error, not a silent no-op."""
    if isinstance(loops, bool):
        return frozenset(LOOPS) if loops else frozenset()
    names = frozenset([loops] if isinstance(loops, str) else loops)
    if unknown := names - LOOPS.keys():
        raise ValueError(f"unknown loop(s) {', '.join(sorted(unknown))}; known: {', '.join(LOOPS)}")
    return names



def _rebase_view(p: Any, model: Any, **extra: Any) -> Any:
    """The schema of a `stack.RebasePreview` (commits as `sha` / `subject`, short shas)."""
    def commits(rows: list[tuple[str, str]]) -> list[dict[str, str]]:
        return [{"sha": sha[:7], "subject": subject} for sha, subject in rows]

    return model(case=p.case, blocker=p.blocker, base=p.base, branch=p.branch, dropped=commits(p.dropped),
                 kept=commits(p.kept), warnings=list(p.warnings), **extra)


class Runtime:
    def __init__(
        self, project: Project, engine: Engine, bus: Bus, *, mode: Literal["ui", "headless"] = "ui",
        ports: Ports | None = None, slots: RunSlots | None = None, repo_id: str | None = None,
        loops: bool | Collection[str] = True, usage_limit: UsageLimit | None = None,
    ) -> None:
        #: Which of `LOOPS` run after `start` (True: all, what a server does). With none, `start` takes the lock and
        #: recovers and nothing moves by itself: tests drive `sync_now` / `tick`, or name the one loop they need.
        self._loops_on = loop_names(loops)
        self.project = project
        self.engine = engine
        self.bus = bus
        self.mode = mode
        #: global run cap shared with the other repos of a hub; standalone runtimes get an unlimited private one
        self.slots = slots or RunSlots(lambda: 10**6)
        self.repo_key = repo_id or str(project.root)
        #: #398: the account's Claude usage limit, shared with the other repos of a hub (a private one when standalone)
        self.usage_limit = usage_limit or UsageLimit()
        #: #1275: set by the hub; None means the first sync is not held back
        self.first_sync_gate: FirstSyncGate | None = None
        self._resumed_at_start = False
        self._unsubscribe_slots: Any = None
        self._unsubscribe_limit: Any = None
        self.paths = RuntimePaths(project)
        self.index = RunIndex(project, engine)
        self._ports = ports
        self._baseline: BaselineService | None = None
        #: phase 6: background work of finished runs (retros); cancelled by `stop`
        self._background: set[asyncio.Task[Any]] = set()
        #: #1488: compares the parts of the repo with the profile when a run delivers and when the base moves
        self._parts_sync = PartsSync(self)
        #: #1480: the safety net's rounds (the `net` loop); its kick wakes it when a ticket of the net is closed or merged
        from ..net_driver import NetDriver  # here: it imports the loop's env, which imports the runtime

        self.net_driver = NetDriver(self)
        #: Prod verify failure policy (docs/prod.md): toggle off or roll back, revert PR, one fix run
        self.recovery = VerifyRecovery(self)
        self.deploy_group = DeployGroup(self)
        #: tunables (tests shorten them)
        self.comment_debounce_s = 5.0
        self.issue_check_s = 60.0  # issue #205: how often a run reads its issue; tests set 0
        self.stagger_timeout_s = 20.0  # issue #214: how long reviewers wait for the first one's first response
        self.issue_clock: Callable[[], float] = time.monotonic
        #: #1405: the clock of a step's time (None = the real one; a test sets a `StillClock`), and "a mifal update waits
        #: for the steps": they pause at their next time check (`SelfUpdater._pause_all` sets it, never a manual Pause)
        self.step_clock: Any = None
        self.update_waiting = False
        self.watch_interval_s = 1.0
        self.tick_s = SCHEDULER_TICK_S
        self.stack_wait_s = stack_wait_s()
        self.merge_tick_s = MERGE_TICK_S
        #: idle polling (#259): the clock tests replace, when anything last happened, and the loops' wake-up events
        self.idle_clock: Callable[[], float] = time.monotonic
        self._last_change_at = self.idle_clock()
        self._sync_kick = asyncio.Event()
        self._merge_kick = asyncio.Event()
        #: the board manager (docs/manager.md): the attention list (set by the hub), seconds between sweeps, its clock
        self.manager_attention: Callable[[], list[Any]] | None = None
        #: the repo context the manager's actions run in (set by the hub; None = built from this runtime)
        self.manager_ctx: Callable[[], Any] | None = None
        #: None = `manager.sweep_interval_s` (docs/manager.md; the attention event wakes the loop sooner); tests set it
        self.manager_tick_s: float | None = None
        self.manager_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
        self._manager_kick = asyncio.Event()
        #: triage (docs/triage.md): "now" for the undo window and arrival times; tests set a fake clock
        self.triage_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

        self._lock_info: LockInfo | None = None
        self._external: LockInfo | None = None
        self.observer_apply_s = OBSERVER_APPLY_S  # tests set it
        self._started = False
        #: set by `stop()`: blocking work in a thread (the follow-up pass) looks at it and ends. A new one per start,
        #: never cleared: an old thread may still hold the old one.
        self.stop_signal = threading.Event()
        self._loops: list[asyncio.Task[None]] = []
        self._run_tasks: dict[tuple[str, int], asyncio.Task[None]] = {}
        self._replans: dict[tuple[str, int], int | None] = {}  # runs the umbrella inspector sends back to the Planner -> its umbrella
        #: control requests taken from disk (their files are gone) but not handled yet
        self._requests_in_flight = 0
        self._executors: dict[tuple[str, int], RunExecutor] = {}
        self._wake = asyncio.Event()
        self._run_finished = asyncio.Event()  # set by _run_done: wakes run_until_idle at once
        #: one sync pass at a time (sync_now). Issue mutations never wait for it (a pass can take a minute of GitHub
        #: calls on a real repo); they mark the issue instead, and the pass leaves marked issues alone (`issue_guard`).
        self._sync_lock = asyncio.Lock()
        #: drain passes (`_release_inactive`) from a deactivation and from the sync never interleave
        self._release_lock = asyncio.Lock()
        #: issues a mutation (move / claim / return) is changing right now, and when each one last finished
        self._issue_busy: dict[int, int] = {}
        self._issue_touched: dict[int, float] = {}
        self._syncer = Syncer(self)
        self._sync_error: str | None = None
        #: #359: why nothing starts (low free disk), None when space is fine; `_disk_warned` = the 2x-limit warning was logged
        self._disk_wait: str | None = None
        self._disk_warned = False
        self.leftover_watcher = leftovers.Watcher()  # #487: marked processes of a running step that burn CPU on their own
        self._sync_digest: str | None = None
        self._last_runtime_at = float('-inf')
        #: GitHub's API rate limit is used up: no sync pass (manual or polled) talks to GitHub before this time
        self._sync_paused_until: datetime | None = None
        #: set by the hub: a sync pass saw an issue close (usually a merged PR) -> self-update looks for new commits
        self.on_issue_closed: Callable[[], None] | None = None
        self._workflow_error: str | None = None
        self._repo: str | None = None
        self._git_lock = asyncio.Lock()
        #: one autonomous start at a time (docs/autonomous-umbrella.md): a second identical start finds the first one's work
        self._autonomous_lock = asyncio.Lock()
        #: who holds the git lock now (set by `git()`, for the merge stage's "Waiting for the git lock (...)")
        self.git_holder: str | None = None
        self._move_notices: dict[int, str] = {}
        self._bg: set[asyncio.Task[None]] = set()
        #: merge stages (`merge_stage.py`): issue number -> its task (None between queueing and spawning). Queued from
        #: the merge manager's worker thread, so guarded, and spawned on the runtime's own event loop
        self._stages: dict[int, asyncio.Task[None] | None] = {}
        #: the merge line (docs/merge-stage.md): base branch -> the issue whose stage holds the turn. One runtime serves
        #: one repo, so this is one line per (repo, base) shared by every board. Guarded by `_stages_guard`.
        self.line_holders: dict[str, int] = {}
        #: issue -> (PR, when its turn started) for the merged PRs whose turn lasts until Prod verify is over; the stage
        #: has ended, the turn is released by `line_holder` once the task's verify run is (docs/prod.md)
        self.verify_turns: dict[int, tuple[int, float]] = {}
        #: set by the hub: Prod verify messages (`deploy_started`, ..., `approval`) go to chat
        self.on_verify_event: Callable[[str, RunRecord], None] | None = None
        self._stages_guard = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        #: the daily stand-up (docs/daily.md): at most one runs at a time
        self.daily = DailyService(self)
        #: stacked umbrellas (runtime/stack.py): restack, bottom-up merge, pause on a failed blocker
        self.stack = Stacker(self)
        #: #1386: the runtimes of every open repo of this mifal (the hub sets it), which the Lab's gate asks; alone, only itself
        self.lab_peers: Callable[[], list[Runtime]] = lambda: [self]
        #: #1386: Lab job tasks that did not end after a cancel; while one lives no other job starts
        self.lab_stuck: set[asyncio.Task[Any]] = set()
        self.lab_errors: dict[int, tuple[int, float]] = {}  # experiment -> (failures in a row, earliest next try), #1572
        #: #1388: the first Lab runner, the Trial of the Planner; one for every repo, set once (a test may put in its own first)
        lab.RUNNERS.setdefault(("trial", "planner"), lab_trial.PlannerTrial())
        #: #1465: the second one, a bring-your-own test that runs in the box and calls no model
        lab.RUNNERS.setdefault(("trial", "own"), lab_own.OwnTrial())
        #: #1464: the second one, an Explore: one agent that works freely in the filled box
        lab.RUNNERS.setdefault(("explore", "planner"), lab_explore.Explore())
        #: #1462: the questions asked of the Lab in plain words (`lab_ask`): in memory, one running at a time
        self.lab_asks = lab_ask.Asks(self)
        #: #1386: the local time the Lab's hours are read against (aware); tests put in a fixed one
        self.lab_clock: Callable[[], datetime] = lambda: datetime.now().astimezone()
        #: #1386: tickets whose usage-limit pause is being resumed: their old run is cancelled and the new one not created yet
        self._limit_resuming: set[str] = set()
        #: (ticket, seq) of runs made by a resume after the usage limit that may still be `queued` (#1409); in memory only
        self._limit_queued: set[tuple[str, int]] = set()
        #: #1386: ticket number -> merge-stage agent calls in flight (the Coder resolving conflicts or fixing tests)
        self._merge_agents: dict[int, int] = {}
        #: umbrella number -> queued sub-ticket runs that wait only for a slot (set by `_schedule`)
        self._slot_wait: dict[int, int] = {}

    # ---- ports ----------------------------------------------------------------------------

    @property
    def ports(self) -> Ports:
        if self._ports is None:
            self._ports = build_ports(self.project, load_settings(self.project))
        return self._ports

    @ports.setter
    def ports(self, value: Ports) -> None:
        self._ports = value
        self._baseline = None

    @property
    def baseline(self) -> BaselineService:
        """Baseline checks on the base commit, cached per commit; one per runtime, created on first use (§7)."""
        if self._baseline is None:
            self._baseline = BaselineService(
                self.project, self.ports, self.paths, redactor_for(load_allowed_env(self.project)), bus=self.bus,
                on_flakes=self._base_flakes, on_red=self._base_red,
            )
        return self._baseline

    def request_parts_sync(self, branch: str = "", sha: str = "") -> None:
        """#1488: look for a new or removed part of the repo (a run delivered `branch` at `sha`; without them, the base moved)."""
        if self._external is None and self._started:
            self._parts_sync.request(branch, sha)

    def _spawn_side_job(self, coro: Any) -> asyncio.Task[Any] | None:
        """A side job of the baseline callbacks: owned by the runtime, which cancels it on stop. Returns the task (None when no
        loop runs), so a caller that must cancel one job can (#1462)."""
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return None
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    def _base_flakes(self, sha: str, ids: list[str], excerpts: dict[str, str] | None = None) -> None:
        """Tests that failed and then passed on the base commit (#383): flakes of the registry, a fix ticket when due. A
        mass of them is an environment problem (`flaky_guard.admit`): nothing is recorded."""
        from .. import flaky, flaky_guard

        clean = [flaky.clean_id(i) for i in dict.fromkeys(ids) if i.strip()]
        text = {flaky.clean_id(k): v for k, v in (excerpts or {}).items()}
        clean = flaky_guard.admit(
            self.engine, "base", sha, clean, excerpts={t: text.get(t, "") for t in clean}, on_change=self.bus.attention,
            event=lambda kind, msg: log.warning("base flakes: %s", msg))
        for tid in clean:
            flaky.record_flake(self.engine, tid, pr=None, head=sha, run_url="", source="base", excerpt=text.get(tid, ""))
        if clean:
            self._spawn_side_job(self.open_flake_tickets(clean))

    def _base_red(self, sha: str, ids: list[str]) -> None:
        """Tests that failed twice on the base commit (#383), or none (the commit passes): stored for the commit."""
        from .. import base_red

        if base_red.is_stale_result(self.engine, self.ports.git, sha, ids):  # older than the fix of the closed ticket
            return
        if base_red.store(self.engine, sha, ids) and ids:
            self.bus.board()
        if ids:
            self._spawn_side_job(base_red.report(self.engine, self.ports.github, self, sha, ids))

    async def open_flake_tickets(self, ids: list[str]) -> None:
        """Open the fix ticket of every test that is due one (flakes in 2 runs within 7 days, from any source). Never raises."""
        from .. import flaky_tickets

        try:
            await flaky_tickets.open_due(self.engine, self.ports.github, self, ids, self.bus.attention)
        except Exception:  # noqa: BLE001
            log.exception("could not open the flaky-test fix tickets")

    async def report_base_red(self, sha: str, ids: list[str]) -> None:
        from .. import base_red

        if base_red.is_stale_result(self.engine, self.ports.git, sha, ids):
            return
        base_red.store(self.engine, sha, ids)
        await base_red.report(self.engine, self.ports.github, self, sha, ids)

    def take_move_notice(self, number: int) -> str | None:
        """What the last move of #number has to tell the person (an umbrella's "Queued 3 of 5 sub-tickets"), once."""
        return self._move_notices.pop(number, None)

    @property
    def git_lock(self) -> asyncio.Lock:
        """Serialises fetches and worktree changes of the shared repository (runs, explore, the hub, knowledge PRs)."""
        return self._git_lock

    @contextlib.asynccontextmanager
    async def git(self, holder: str) -> AsyncIterator[None]:
        """Take the git lock and record `holder` while it is held (git work only: never run tests under it)."""
        async with self._git_lock:
            self.git_holder = holder
            try:
                yield
            finally:
                self.git_holder = None

    @property
    def is_owner(self) -> bool:
        return self._lock_info is not None

    # ---- lifecycle ------------------------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.stop_signal = threading.Event()
        self._loop = asyncio.get_running_loop()
        self._last_change_at = self.idle_clock()  # a fresh boot counts as busy for the first 10 minutes
        self._unsubscribe_slots = self.slots.subscribe(self._wake.set)
        self._unsubscribe_limit = self.usage_limit.subscribe(self._wake.set)
        _ = self.ports
        if self._repo is None and self.ports.git is not None:
            # cheap local guess so status() names the repo before the first sync confirms it via GitHub
            try:
                self._repo = await asyncio.to_thread(self.ports.git.origin_repo)
            except Exception:  # noqa: BLE001 - best effort; the sync loop resolves it properly
                self._repo = None
        owner, info = await asyncio.to_thread(acquire_lock, self.paths, self.mode)
        # everything the start logs, and the loops (and the runs they spawn), belong to this repo's log
        with repo_context(self.repo_key):
            if owner:
                self._lock_info = info
                from .. import merge_manager  # local: merge_manager -> board -> this module

                from .. import merge_store  # local: like merge_manager

                await asyncio.to_thread(merge_store.migrate_blobs, self.engine, self.project.mifal_dir)  # the old blobs, once
                interrupted = merge_manager.interrupt_stages(self.engine, self.paths)  # stages that died with the last server
                if interrupted:
                    await asyncio.to_thread(self._abort_interrupted_rebases, interrupted)
                    self.bus.board()
                await asyncio.to_thread(self.index.reindex)
                await self._reap_leftovers("the last server left")  # #487: before recovery resumes any run
                self._resumed_at_start = bool(recover_interrupted(self.paths, self.index))
                self.daily.interrupt_leftovers()  # a daily the last server left open is over
                self.recovery.reset_stale_markers()  # a manual recovery action the last server died in
                try:  # what is live is finished, a half-finished group is repaired (docs/prod.md)
                    self.deploy_group.repair()  # on the loop: it writes runs and events
                except Exception:  # noqa: BLE001 - never stops the start
                    log.exception("could not settle the waiting deploys at start")
                self._spawn_side_job(self.recovery.resume_owed_fixes())  # the fix run a person picked, lost in a restart
                if not self._loops_on:
                    log.info("runtime started without loops (%s) for %s", self.mode, self.project.root)
                    self.bus.runtime()
                    self.bus.board()
                    return
                if self.first_sync_gate is not None and "sync" in self._loops_on:
                    self.first_sync_gate.expect(self.repo_key)
                self._loops = [
                    asyncio.create_task(getattr(self, method)(), name=task_name)
                    for name, (method, task_name) in LOOPS.items() if name in self._loops_on
                ]
                log.info("runtime started (%s) for %s", self.mode, self.project.root)
            else:
                self._external = info
                self._loops = [asyncio.create_task(self._observer_loop())]
                log.info("runtime is an observer; owner: %s", info.describe())
        self.bus.runtime()
        self.bus.board()

    async def _follow_up_backfill(self) -> None:
        """Rank the follow-ups saved before reviewers ranked them (once per repo, see follow_up_backfill)."""
        from .follow_up_backfill import run_backfill

        try:
            await run_backfill(self)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next start retries
            log.exception("follow-up backfill failed")

    async def _follow_up_duplicates(self) -> None:
        """Merge the duplicate pending follow-ups saved before triage (once per repo, see followup_triage)."""
        from .. import followup_triage

        try:
            await asyncio.to_thread(followup_triage.run_duplicates_once, self)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next start retries
            log.exception("follow-up duplicate merge failed")

    async def _findings_backfill(self) -> None:
        """Fill the findings table from the run folders (once per repo, see findings_backfill)."""
        from .findings_backfill import run_backfill

        try:
            await run_backfill(self)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next start retries
            log.exception("findings backfill failed")
        try:
            await self._challenger_clean_up()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next start retries
            log.exception("Challenger clean-up failed")

    async def _challenger_clean_up(self) -> None:
        """#1447: once the findings are recounted, every open card of a rule is checked again (code only, no model). Marked
        done per version of the recount, so it runs once now and once after a later recount. A card that failed leaves it open."""
        from .. import challenges
        from ..settings import get_setting, set_setting
        from . import challenger_recheck, findings_backfill, librarian

        if not findings_backfill.is_done(self) or not challenges.enabled(self.project.home):
            return
        mark: Any = get_setting(self.engine, "challenger_recheck", None)
        if isinstance(mark, dict) and mark.get("done") and mark.get("findings_version") == findings_backfill.VERSION:
            return

        def brain_of():
            env = self._exec_env()
            repo = librarian.repo_name(env)
            return (librarian.vault_of(env), repo) if repo else None

        ctx = challenger_recheck.Ctx(self.engine, self.paths, self.project.home, datetime.now(timezone.utc), brain_of)
        closed, failed = await asyncio.to_thread(challenger_recheck.clean_up, ctx)
        if failed:
            log.warning("Challenger clean-up: %d card(s) could not be checked; the next start tries again", failed)
            return
        set_setting(self.engine, "challenger_recheck", {"done": True, "findings_version": findings_backfill.VERSION})
        log.info("Challenger clean-up done: %d card(s) closed", closed)

    async def stop(self) -> None:
        """Stop the loops. Running runs keep status `running` and are resumed by the next owner."""
        if not self._started:
            return
        self._started = False
        self.stop_signal.set()
        was_owner = self.is_owner
        if self._unsubscribe_slots is not None:
            self._unsubscribe_slots()
            self._unsubscribe_slots = None
        if self._unsubscribe_limit is not None:
            self._unsubscribe_limit()
            self._unsubscribe_limit = None
        if self.first_sync_gate is not None:
            self.first_sync_gate.forget(self.repo_key)
        tasks = [*self._loops, *self._run_tasks.values()]
        in_flight = list(self._executors.values())  # `_run_done` empties the dict as the tasks finish
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for executor in in_flight:
            try:
                mark_stopped(self.paths, self.index, executor.record)
            except Exception:  # never block shutdown; recovery handles a run left `running` too
                log.exception("could not mark run %s/%s interrupted", executor.record.ticket, executor.record.seq)
        for key in list(self._run_tasks):  # a done callback that has not run yet must still return its slot
            self._run_done(key)
        self._loops, self._run_tasks, self._executors = [], {}, {}
        with self._stages_guard:
            stages = [t for t in self._stages.values() if t is not None]
            self._stages.clear()
            self.line_holders.clear()
            self.verify_turns.clear()
        for t in stages:  # a stopped stage is marked failed by the next start (`interrupt_stages`)
            t.cancel()
        await asyncio.gather(*stages, return_exceptions=True)
        if was_owner:  # #1482: after the merge stages are cancelled: their tests carry a mark, and stopping them first looks like failed tests
            await self._reap_leftovers("left running at the stop")
        self._loop = None
        # retros of finished runs and baseline prefetches: cheap, best effort, never left running past a stop
        background = list(self._background)
        pending = getattr(self._baseline, "background_tasks", None)  # a stub baseline has none
        if callable(pending):
            background += pending()
        for t in background:
            t.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        self._background.clear()
        await self.daily.shutdown()
        self.slots.forget(self.repo_key)
        if self._lock_info is not None:
            release_lock(self.paths, self._lock_info)
            self._lock_info = None
        self._external = None
        self.bus.runtime()

    # ---- status ---------------------------------------------------------------------------

    @property
    def store(self) -> WorkflowStore:
        return WorkflowStore(self.project)

    def is_paused(self) -> bool:
        return bool(get_setting(self.engine, RUNTIME_PAUSED, False))

    def status(self) -> RuntimeStatus:
        settings = load_settings(self.project)
        running, queued = self.index.counts()
        active = self.active_workflows()
        needs: list[str] = []
        if not active:
            needs.append("no_active_workflow")
        if self.ports.github is None:
            needs.append("no_repo")
        state: Literal["running", "paused", "external", "stopped"]
        if not self._started:
            state = "stopped"
        elif self._external is not None:
            state = "external"
        else:
            state = "paused" if self.is_paused() else "running"
        calls = notmod = remaining = None
        stats_fn = getattr(self.ports.github, "transport_stats", None)
        stats = stats_fn() if callable(stats_fn) else None
        if stats:
            calls, remaining = stats["calls_1h"], stats["remaining"]
            notmod = round(100 * stats["not_modified_1h"] / calls) if calls else 0
        idle = self.is_idle()
        return RuntimeStatus(
            github_calls_1h=calls, github_not_modified_pct=notmod, github_remaining=remaining,
            disk_free_gb=round(disk.free_gb(self.project.root), 1), disk_min_gb=settings.min_free_disk_gb,
            usage_limit_until=self.usage_limit.until.isoformat() if self.usage_limit.active() and self.usage_limit.until else None,
            usage_limit_waiting=sum(1 for w in self.index.waiting() if w.wait_reason == "usage_limit"),
            state=state, external_owner=self._external.describe() if self._external else None,
            active_workflows=[m.id for m in active], repo=settings.repo or self._repo,
            running=running, queued=queued,
            max_concurrent=settings.max_concurrent, last_sync_at=get_setting(self.engine, LAST_SYNC_AT),
            sync_error=self._sync_error or self._workflow_error, needs_setup=needs,
            poll_interval_override_s=poll_interval_override(),
            idle=idle if state == "running" else False,
            poll_every_s=int(self.poll_delay(settings)) if state == "running" else None,
            has_profile=repo_profile.profile_path(self.project).is_file(),
            waiting_for_slot=dict(self._slot_wait),
        )

    async def pause(self) -> RuntimeStatus:
        set_setting(self.engine, RUNTIME_PAUSED, True)
        self.slots.acquire(self.repo_key, 0)  # stop waiting for global slots right away (not on the next tick)
        self.bus.runtime()
        return self.status()

    async def resume(self) -> RuntimeStatus:
        set_setting(self.engine, RUNTIME_PAUSED, False)
        self._wake.set()
        self.bus.runtime()
        return self.status()

    def idle_worktree_count(self) -> int | None:
        """How many worktrees the cleanup would remove now (stored PR state, no network); None without git."""
        from .housekeeping import idle_worktrees, stored_open_heads

        if self.ports.git is None:
            return None
        keep = load_settings(self.project).worktree_keep_days
        return len(idle_worktrees(self, datetime.now(timezone.utc), stored_open_heads(self), keep))

    # ---- active workflows -----------------------------------------------------------------

    def active_workflows(self) -> list[WorkflowMeta]:
        """Workflows that have an active version, oldest first (files are the truth: read fresh)."""
        metas = [m for m in self.store.list() if m.active_version is not None]
        return sorted(metas, key=lambda m: (m.created_at, m.id))

    def load_active(self, workflow_id: str) -> tuple[WorkflowMeta, WorkflowVersion]:
        """The workflow's meta and active version. `WorkflowNotFound`, `WorkflowInactive` (no active version, or the
        version file is unusable)."""
        store = self.store
        meta = store.meta(workflow_id)
        if meta.active_version is None:
            raise WorkflowInactive(workflow_id)
        try:
            return meta, store.version(workflow_id, meta.active_version)
        except (WorkflowInvalid, VersionNotFound, WorkflowNotFound) as exc:
            raise WorkflowInactive(
                workflow_id, f"The active version of workflow {workflow_id!r} is unusable: {exc}"
            ) from exc

    def active_graphs(self) -> dict[str, tuple[WorkflowMeta, WorkflowVersion]]:
        """Every active workflow whose active version loads (oldest first); records unusable ones as the sync error."""
        out: dict[str, tuple[WorkflowMeta, WorkflowVersion]] = {}
        problems: list[str] = []
        for meta in self.active_workflows():
            try:
                out[meta.id] = self.load_active(meta.id)
            except WorkflowInactive as exc:
                problems.append(str(exc))
            except WorkflowNotFound:  # deleted since it was listed
                continue
        self._workflow_error = "; ".join(problems) or None
        return out

    def default_workflow(self) -> str | None:
        return pick_default_workflow(self.project, self.active_workflows())

    def _owner_of(self, number: int) -> str | None:
        """The workflow that claims the issue (local record), or None; a claim of a deleted workflow counts as none."""
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
        owner = row.workflow_id if row else None
        return owner if owner and self.store.exists(owner) else None

    async def set_active_version(self, workflow_id: str, version: int | None) -> None:
        """Activate `version` (validated; `ActivationFailed` on errors) or deactivate with None = drain (docs §5).

        Running runs finish; queued ones are cancelled and their issues returned to the backlog; done/failed issues
        lose their claim. Raises `WorkflowNotFound` / `VersionNotFound`."""
        store = self.store
        store.meta(workflow_id)
        if version is not None:
            target = store.version(workflow_id, version)
            issues = await asyncio.to_thread(validate_for_activation, self.project, self.engine, target.graph)
            if any(i.severity == "error" for i in issues):
                raise ActivationFailed(workflow_id, issues)
        store.set_active(workflow_id, version)
        self._workflow_error = None
        if version is None and self._external is None:
            await self._release_inactive()  # not behind an in-flight sync pass: it has its own short lock
        self._wake.set()
        self.bus.workflows()
        self.bus.runtime()
        self.bus.board()

    async def _release_inactive(self) -> None:
        """Drain (docs §5): issues claimed by a workflow that is not active lose the claim, unless a run is running.
        Queued runs are cancelled and the issue returns to the backlog (trigger/failed/claim labels removed);
        done/failed issues keep their run history and only lose the claim label. Idempotent; serialized by its own
        lock (never the sync lock, so a deactivation answers right away)."""
        async with self._release_lock:
            await self._release_inactive_locked()

    async def _release_inactive_locked(self) -> None:
        active_ids = {m.id for m in self.active_workflows()}
        with Session(self.engine) as s:
            claimed = [
                (r.number, r.workflow_id, json.loads(r.labels_json)) for r in s.exec(select(IssueRow)).all()
                if r.workflow_id
            ]
        gh = self.ports.github
        released = False
        for number, wid, labels in claimed:
            if wid in active_ids or wid is None or number in self._issue_busy:
                continue
            latest = self.index.latest_for_issue(number)
            if latest is not None and (
                can_hold_label_request(latest.status) or (latest.status == "queued" and latest.started_at)
            ):
                continue  # finishes (or is answered, or continues after an answer) first; the next pass clears the claim
            remove = [claim_label(wid)]
            returned = latest is not None and latest.status == "queued"
            if returned:
                await self._cancel_record(latest, number, relabel=False)
                remove += [self._trigger_for_snapshot(latest), FAILED]
            # an issue in Ready without a run yet (e.g. labelled while an observer owned the engine) is "queued" too:
            # its trigger label goes, or the next pass would route it to another workflow listening for that label
            remove += [t for t in self._workflow_triggers(wid, latest) if t in labels and t not in remove]
            if gh is not None:
                try:
                    await asyncio.to_thread(gh.remove_labels, number, remove)
                except Exception as exc:  # noqa: BLE001 - the next pass retries (the claim stays until the label is gone)
                    log.warning("could not release #%s from workflow %s: %s", number, wid, exc)
                    continue
            self._set_claim(number, None, remove=remove, ready=False if returned else None)
            released = True
        if released:  # every sync pass comes through here: say so only when a claim was dropped
            self.bus.board()

    @contextlib.asynccontextmanager
    async def issue_guard(self, number: int) -> AsyncIterator[None]:
        """Mark issue `number` as being changed by a mutation. A sync pass that is fetching or reconciling meanwhile
        (its GitHub snapshot may predate the mutation's label changes) skips the issue: see `sync_may_touch`."""
        self._issue_busy[number] = self._issue_busy.get(number, 0) + 1
        try:
            yield
        finally:
            self._issue_done(number)

    def _issue_done(self, number: int) -> None:
        left = self._issue_busy.get(number, 1) - 1
        if left > 0:
            self._issue_busy[number] = left
        else:
            self._issue_busy.pop(number, None)
        self._issue_touched[number] = time.monotonic()

    def sync_may_touch(self, number: int, pass_started: float) -> bool:
        """False while a mutation is changing the issue, or when one finished after the sync pass took its GitHub
        snapshot (that snapshot is stale for this issue; the next pass picks it up)."""
        if number in self._issue_busy:
            return False
        return self._issue_touched.get(number, float("-inf")) < pass_started

    def _workflow_triggers(self, workflow_id: str, latest: RunRecord | None) -> list[str]:
        """Trigger labels workflow `workflow_id` listens (or listened) for: its latest version's and the run's."""
        out: list[str] = []
        try:
            version = self.store.latest(workflow_id)
        except (WorkflowNotFound, WorkflowInvalid):
            version = None
        if version is not None:
            out.append(trigger_label(version.graph))
        if latest is not None and latest.workflow_id == workflow_id:
            out.append(self._trigger_for_snapshot(latest))
        return list(dict.fromkeys(out))

    def _trigger_for_snapshot(self, record: RunRecord) -> str:
        snap = self.paths.run_snapshot(record.ticket, record.seq)
        try:
            return trigger_label(load_graph_file(snap)) if snap.is_file() else DEFAULT_TRIGGER
        except WorkflowInvalid:
            return DEFAULT_TRIGGER

    def _set_claim(
        self, number: int, workflow_id: str | None, *, remove: list[str] | None = None, add: list[str] | None = None,
        ready: bool | None = None,
    ) -> None:
        """Local claim bookkeeping: `IssueRow.workflow_id`, label cache, `needs_workflow` cleared, queue state.
        `ready`: False clears queue position/ready_since, None leaves them."""
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
            if row is None:
                return
            row.workflow_id = workflow_id
            row.needs_workflow = False
            labels = [x for x in json.loads(row.labels_json) if x not in (remove or [])]
            labels.extend(a for a in (add or []) if a not in labels)
            row.labels_json = json.dumps(labels)
            if ready is False:
                row.queue_pos = None
                row.ready_since = None
            s.add(row)
            s.commit()

    # ---- run creation ---------------------------------------------------------------------

    def _base_merged(self, number: int) -> bool:
        """The PR of the run's stack base was closed without a merge: it is no base for a new run. A merged base is kept
        (#1489): the run moves onto the base branch with `stack_base_sha`, dropping the blocker's commits."""
        base = self.index.latest_for_issue(number)
        return base is not None and base.pr is not None and base.pr.state == "closed"

    def _pin_text(self, kind: RunKind, issue: GhIssueDetail | None, resume: RunRecord | None) -> GhIssueDetail | None:
        """Every run reads the title and body the owner said OK to, never the live text of another author's ticket
        (docs/security.md). The safety net: a new issue run for another author's ticket that has no OK is refused."""
        if issue is None:
            return None
        viewer = ticket_ok.cached_viewer(self)
        if not ticket_ok.is_other_author(issue.author, viewer):
            return issue
        if ticket_ok.get(self.engine, issue.number) is None:
            if kind == "issue" and resume is None:
                raise MoveRefused(
                    "author_confirm", f"Written by @{issue.author}, not you. Read it, then confirm to start it.",
                    tickets=[ticket_ok.facts(issue, viewer)],
                )
            return issue
        return ticket_ok.pinned(self.engine, issue)

    def create_run(
        self, kind: RunKind, ticket: str, issue: GhIssueDetail | None = None, *, workflow_id: str | None = None,
        feedback: FeedbackRef | None = None, reset: bool = False, replace_ok: bool = False,
        resume: RunRecord | None = None,
        explore_mode: Literal["full", "verify"] | None = None, verify: VerifyInfo | None = None,
        issue_ref: IssueRef | None = None, pr: PrRef | None = None,
        started_action: ActorAction = "ready", replan_of: ReplanOf | None = None,
    ) -> RunRecord:
        """Write a queued run (files + index) on the workflow's CURRENT active version, snapshotted into the run
        folder. A resume reuses the old run's snapshot and workflow. Raises `WorkflowNotFound`, `WorkflowInactive` or
        ValueError("nothing to resume")."""
        if kind == "issue" and resume is None and ticket.isdigit() and umbrella_mod.is_umbrella_issue(self, int(ticket)):
            raise ValueError(f"#{ticket} is an umbrella: it never runs, its sub-tickets do")
        if kind == "issue" and ticket.isdigit():
            self._refuse_step(int(ticket))  # #1582: the last guard; the callers refuse earlier, with a reason
        issue = self._pin_text(kind, issue, resume)
        seq = self.paths.next_seq(ticket)
        version: int | None = None
        graph: WorkflowGraph | None = None
        graph_text = ""
        if kind == "verify":  # no graph to snapshot: the run carries its settings (`verify`)
            if not workflow_id or verify is None:
                raise ValueError("a verify run needs a workflow and its VerifyInfo")
            _, wv = self.load_active(workflow_id)
            version = wv.version
        elif kind == "umbrella":  # the inspector run of an umbrella: no graph, its own steps (`umbrella_run.py`)
            pass
        elif kind != "explore":
            if resume is not None:
                snapshot = self.paths.run_snapshot(resume.ticket, resume.seq)
                graph = load_graph_file(snapshot)
                graph_text = snapshot.read_text(encoding="utf-8")
                workflow_id, version = resume.workflow_id, resume.workflow_version
            else:
                if not workflow_id:
                    raise WorkflowInactive("", "A run needs a workflow")
                _, wv = self.load_active(workflow_id)
                graph, version, graph_text = wv.graph, wv.version, dump_graph(wv.graph)
        else:
            workflow_id = None
        settings = load_settings(self.project)
        record = RunRecord(
            ticket=ticket, seq=seq, kind=kind, workflow_id=workflow_id, workflow_version=version, created_at=now_iso(),
            limits=settings.limits, default_model=settings.default_model, feedback=feedback, explore_mode=(explore_mode or "full") if kind == "explore" else None,
            issue=IssueRef(number=issue.number, title=issue.title, url=issue.url) if issue else issue_ref,
            frontier=initial_frontier(graph, kind, self.project), verify=verify, pr=pr,
            started_by=origin.actor_for(started_action), replan_of=replan_of,
        )
        if verify is not None and verify.awaiting_approval:  # Ask mode: parked until a person approves the deploy
            record.status, record.started_at, record.waiting_since = "waiting", now_iso(), now_iso()
        plan = None
        if resume is not None:
            plan = plan_resume(resume, graph)
            record.frontier = plan.frontier
            record.joins, record.retries = plan.joins, plan.retries
            record.steps = [s.model_copy(deep=True) for s in plan.copied]
            record.cost_usd = sum(s.cost_usd for s in plan.copied)
            for s in plan.copied:
                record.tokens.input += s.tokens.input
                record.tokens.output += s.tokens.output
                record.tokens.cache_read += s.tokens.cache_read
                record.tokens.cache_write += s.tokens.cache_write
            record.resume_of = RunRef(ticket=resume.ticket, seq=resume.seq, from_step=plan.failed.id)
            record.kind = resume.kind
            record.feedback = resume.feedback
            if any(s.role == "planner" for s in plan.copied):  # #1382: the Planner's group goes on with its plan
                record.planner_boost = resume.planner_boost
            umbrella_lanes.carry(self.paths, resume, record, clear_step=True)  # #1583: the lane's finished steps and handovers
        elif kind in ("feedback", "review") and ticket.isdigit():
            newer = self.index.latest_for_issue(int(ticket))  # #1583: the lane's steps, for the fix round's brief
            if newer is not None and newer.lane_steps:
                umbrella_lanes.carry(self.paths, newer, record, clear_step=False)
        if kind in ("issue", "feedback", "review") and ticket.isdigit() and (resume is not None or kind != "issue"):
            # a rerun of a stacked ticket stays stacked (the blocker's branch is its base) until it is retargeted
            prev = resume or self.index.latest_for_issue(int(ticket))
            if prev is not None and prev.stack_on is not None and not self._base_merged(prev.stack_on):
                record.stack_on, record.stack_base_sha, record.stack_pr = prev.stack_on, prev.stack_base_sha, prev.stack_pr
        run_dir = self.paths.run_dir(ticket, seq)
        run_dir.mkdir(parents=True, exist_ok=True)
        if graph is not None:
            atomic_write(self.paths.run_workflow(ticket, seq), graph_text or dump_graph(graph))
        if issue is not None:
            atomic_write(self.paths.issue_json(ticket), project_redactor(self.project).text(issue.model_dump_json(indent=1)))
        if plan is not None:
            copy_step_folders(self.paths, resume, record, plan.copied)  # type: ignore[arg-type]
        save_record(self.paths, record)
        message = f"Queued {kind} run {seq}"
        if plan is not None:
            message = f"Queued run {seq}, resuming run {resume.seq} at step {plan.failed.id}"  # type: ignore[union-attr]
        append_event(self.paths, ticket, seq, "run.created", message, reset=reset, replace_ok=replace_ok)
        self.index.upsert(record)
        if kind == "issue" and ticket.isdigit() and workflow_id:
            self._settle_triage(int(ticket), workflow_id, "run")  # a run starting is a decision
        if kind in ("issue", "feedback") and ticket.isdigit():
            from .. import merge_manager  # local: merge_manager -> board -> this module

            merge_manager.clear_merge_state(self.engine, int(ticket))  # the card shows this run, not an earlier PR
        self.bus.run(ticket, seq)
        self.bus.board()
        self._wake.set()
        self.note_activity("run")
        return record

    # ---- sync -----------------------------------------------------------------------------

    async def sync_now(self, *, polled: bool = False) -> RuntimeStatus:
        """One sync pass. A manual call ("Sync now", the API) counts as activity: the repo goes back to the normal
        pace; the poll loop passes `polled=True`."""
        if not polled:
            self.note_activity("sync_now")
        if self._external is not None or not self._started:
            return self.status()
        if self._sync_paused_until is not None and datetime.now(timezone.utc) < self._sync_paused_until:
            return self.status()  # each call would fail anyway; the error already says when syncing resumes
        hard_free = disk.free_gb(self.project.root)
        if hard_free < disk.HARD_MIN_GB:
            # a sync writes the database and git refs: on a nearly full disk it would only fail in odd ways
            self._sync_error = f"Sync stopped, disk almost full: {disk.fmt_gb(hard_free)} GB free, needs {disk.HARD_MIN_GB} GB"
            return self.status()
        async with self._sync_lock:
            try:
                gh = self.ports.github
                if gh is not None:
                    if self._repo is None:
                        self._repo = (await asyncio.to_thread(gh.repo)).full_name
                    await self._syncer.run()
                    self._sync_error = None
                    self._sync_paused_until = None
                    set_setting(self.engine, LAST_SYNC_AT, iso(datetime.now(timezone.utc)))
            except WorkflowInactive as exc:
                self._workflow_error = str(exc)
            except GitHubRateLimited as exc:
                now = datetime.now(timezone.utc)
                until = exc.reset_at if exc.reset_at is not None and exc.reset_at > now else now + RATE_LIMIT_BACKOFF
                self._sync_paused_until = until + timedelta(seconds=5)  # GitHub's clock and ours differ a little
                resumes = self._sync_paused_until.astimezone().strftime("%H:%M")
                log.warning("GitHub rate limit reached; syncing pauses until %s: %s", resumes, exc)
                self._sync_error = (
                    f"GitHub's API rate limit is used up. Syncing pauses and resumes at {resumes}. "
                    "The limit is shared with your own gh commands and the agents."
                )
            except Exception as exc:  # the loop must survive anything GitHub or git throws
                log.warning("sync failed: %s", exc)
                self._sync_error = str(exc) or type(exc).__name__
        self._publish_sync()
        self._wake.set()
        return self.status()

    def _sync_digest_now(self) -> str:
        """A hash of everything a sync pass writes that the UI shows (not the timestamps that change every pass)."""
        with Session(self.engine) as s:
            issues = [i.model_dump(mode="json", exclude={"synced_at"}) for i in s.exec(select(IssueRow).order_by(IssueRow.number)).all()]
            prs = [
                (r.ticket, r.seq, r.status, r.pr_number, r.pr_state)
                for r in s.exec(select(RunRow).order_by(RunRow.ticket, RunRow.seq)).all()
            ]
        paused = self._sync_paused_until.isoformat() if self._sync_paused_until else None
        state = [issues, prs, self.index.counts(), self._sync_error, self._workflow_error, paused]
        return hashlib.sha1(json.dumps(state, sort_keys=True, default=str).encode()).hexdigest()

    def _publish_sync(self) -> None:
        """Publish `board` and `runtime` only when the pass changed something; else at most a light `runtime`
        heartbeat (for "last synced") once a minute."""
        digest = self._sync_digest_now()
        now = time.monotonic()
        if digest != self._sync_digest:
            if self._sync_digest is not None:
                self.note_activity("change")  # the first digest after boot is not a change
            self._sync_digest = digest
            self._last_runtime_at = now
            self.bus.board()
            self.bus.runtime()
        elif now - self._last_runtime_at >= LIGHT_RUNTIME_EVERY_S:
            self._last_runtime_at = now
            self.bus.runtime(light=True)

    # ---- idle polling (#259) ----------------------------------------------------------------

    def is_idle(self) -> bool:
        """No run queued, running or waiting, no merge stage, no open PR, and nothing changed for 10 minutes."""
        if self.idle_clock() - self._last_change_at <= IDLE_AFTER_S:
            return False
        if self.merge_stages_running() > 0:
            return False
        return self.index.active_count() == 0 and not self.index.has_open_pr()

    def note_activity(self, reason: str = "") -> None:
        """Something happened in this repo: back to the normal pace, and the sleeping loops re-check at once. Safe
        from any thread."""
        self._last_change_at = self.idle_clock()
        loop = self._loop
        if loop is None or loop.is_closed():
            self._sync_kick.set()
            self._merge_kick.set()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._sync_kick.set()
            self._merge_kick.set()
        else:
            try:
                loop.call_soon_threadsafe(self._sync_kick.set)
                loop.call_soon_threadsafe(self._merge_kick.set)
            except RuntimeError:  # the loop closed between the check and the call
                pass

    def _idle_pace(self, normal: float, idle_s: float, idle: bool) -> float:
        return max(normal, idle_s) if idle else normal

    def poll_delay(self, settings: Any | None = None) -> float:
        """Seconds between sync passes now: `poll_interval_s`, or the idle pace while the repo is idle (never faster
        than the normal one, so equal values turn the feature off)."""
        s = settings or load_settings(self.project)
        delay: float = self._idle_pace(s.poll_interval_s, s.idle_poll_interval_s, self.is_idle())
        if self._sync_paused_until is not None:
            delay = max(delay, (self._sync_paused_until - datetime.now(timezone.utc)).total_seconds())
        return delay

    def merge_delay(self, settings: Any | None = None) -> float:
        """Seconds between merge ticks now: `merge_tick_s`, or the idle pace while the repo is idle and the idle pace
        is slower than the sync's normal one."""
        s = settings or load_settings(self.project)
        idle = self.is_idle() and s.idle_poll_interval_s > s.poll_interval_s
        return self._idle_pace(self.merge_tick_s, s.idle_poll_interval_s, idle)

    async def _nap(self, since: float, delay_of: Callable[[], float], kick: asyncio.Event) -> None:
        """Sleep until `since + delay_of()`, re-evaluating the delay after every wake-up (a kick shortens it)."""
        while True:
            wait = since + delay_of() - self.idle_clock()
            if wait <= 0:
                return
            kick.clear()
            try:
                await asyncio.wait_for(kick.wait(), wait)
            except asyncio.TimeoutError:
                return

    async def _sync_loop(self) -> None:
        first = True
        while True:
            started = self.idle_clock()
            if first and self.first_sync_gate is not None:  # #1275: two repos at a time; "Sync now" never waits
                async with self.first_sync_gate.place(self.repo_key, self._resumed_at_start):
                    await self.sync_now(polled=True)
            else:
                await self.sync_now(polled=True)
            first = False
            await self._nap(started, self.poll_delay, self._sync_kick)

    # ---- merge manager ----------------------------------------------------------------------

    async def _merge_loop(self) -> None:
        """Owner only: about once a minute the merge manager runs on every active board."""
        while True:
            started = self.idle_clock()
            with repo_context(self.repo_key):
                await self.flaky_tick()
                await self._flake_hunt_tick()
                await self._follow_up_triage_tick()
                await self._merge_tick()
            await self._nap(started, self.merge_delay, self._merge_kick)

    async def _manager_loop(self) -> None:
        """Owner only: detect and record the board's problems (docs/manager.md). Wakes on the `attention` event and
        sweeps every `manager.sweep_interval_s`, then asks the agent about what is open. Off unless `runtime.manager.enabled`. The
        sweep runs in a thread, so it never blocks the other loops, and an exception is logged without stopping the loop."""
        from .manager import digest
        from .manager.agent import decide_pending
        from .manager.sweep import sweep_once

        loop = asyncio.get_running_loop()

        def on_event(event: dict[str, Any]) -> None:  # on the publishing thread: only set a flag
            if event.get("type") == "attention":
                try:
                    loop.call_soon_threadsafe(self._manager_kick.set)
                except RuntimeError:  # the loop is closed: the runtime is going away
                    pass

        self.bus.listen(on_event)
        try:
            while True:
                started = self.idle_clock()
                self._manager_kick.clear()
                try:
                    with repo_context(self.repo_key):
                        await asyncio.to_thread(sweep_once, self)
                        await decide_pending(self)  # the agent: analysis and options for what the sweep found
                        await asyncio.to_thread(digest.maybe_send, self)  # once a day, when the owner asked for it
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a failing sweep never stops the loop
                    log.exception("manager sweep failed")
                tick = self.manager_tick_s
                if tick is None:
                    try:
                        tick = float(load_manager(self.project).sweep_interval_s)
                    except Exception:  # noqa: BLE001 - unreadable settings: the default pace
                        log.exception("manager settings unreadable")
                        tick = float(DEFAULT_MANAGER_SWEEP_S)
                wait = started + tick - self.idle_clock()
                if wait > 0 and not self._manager_kick.is_set():
                    try:
                        await asyncio.wait_for(self._manager_kick.wait(), wait)
                    except asyncio.TimeoutError:
                        pass
        finally:
            self.bus.unlisten(on_event)

    async def _challenger_loop(self) -> None:
        """The Challenger's weekly pass (#1213): every `CHALLENGER_CHECK_S` it asks `weekly_pass` to look at the costliest
        flagged runs, which does nothing while the toggle is off or once the ISO week has had its pass. A failure is logged;
        it never stops the loop."""
        from . import challenger_look

        while True:
            try:
                with repo_context(self.repo_key):
                    await challenger_look.weekly_pass(self)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a failing pass never stops the loop
                log.exception("challenger weekly pass failed")
            await asyncio.sleep(CHALLENGER_CHECK_S)

    async def _net_loop(self) -> None:
        """#1480: moves the repo's approved safety net forward (`net_driver.NetDriver`)."""
        with repo_context(self.repo_key):
            await self.net_driver.run()

    async def _lab_loop(self) -> None:
        """#1386: the Lab's jobs, one at a time, when no real ticket needs Claude (`lab_loop.run`)."""
        from . import lab_loop

        with repo_context(self.repo_key):
            await lab_loop.run(self)

    def _is_live_work(self) -> Callable[[leftovers.Proc], bool]:
        """The question "is the work of this program still going on?", from what the engine knows now (call it on the
        loop, after the processes were read: a step that starts in between has no program in that list yet). Live: a
        `proc_group.work` that is open, or a run that executes and has not ended the step."""
        runs = {f"{ex.record.ticket}/{ex.record.seq}": [(s.id, s.status) for s in ex.record.steps] for ex in self._executors.values()}

        def live(p: leftovers.Proc) -> bool:
            if proc_group.is_live(p.run, p.step):
                return True
            steps = runs.get(p.run)
            if steps is None:
                return False
            if not p.step:
                return True
            status = next((st for sid, st in steps if sid == p.step), None)
            return status is None or is_in_flight(status)

        return live

    async def _reap_leftovers(self, what: str) -> None:
        """Stop the marked programs of this repo and home that nobody owns any more (#487, #1482): their owner process is
        gone, or this service started them for work that has ended. The programs are read first, the live work after.
        One line in the log and one `warning` event per run it touched; then the temp folders they named go."""
        root = self.project.root
        home = self.project.home or leftovers.home_path()
        try:
            procs = await asyncio.to_thread(leftovers.scan, None, None, root)
            live = self._is_live_work()
            mine = await asyncio.to_thread(leftovers.left_over_of, procs, root, home, live)
            stopped = await asyncio.to_thread(leftovers.stop, mine) if mine else []
        except Exception:  # noqa: BLE001 - never blocks a start or a stop
            log.exception("could not stop the leftover processes")
            return
        if not stopped:
            return
        by_run: dict[str, list[leftovers.Proc]] = {}
        for p in stopped:
            by_run.setdefault(p.run, []).append(p)
        for run, procs in by_run.items():
            who = ", ".join(sorted({p.step for p in procs if p.step})) or "an earlier run"
            text = leftovers.describe_left(procs, who) + f" ({what})"
            log.info("#%s: %s", run, text)
            parsed = leftovers.split_run(run)
            if parsed is None or not self.paths.run_dir(parsed[0], parsed[1]).is_dir():
                continue  # a run that is gone: `append_event` would make its folder again
            try:
                append_event(
                    self.paths, parsed[0], parsed[1], "warning", text, pids=[p.pid for p in procs],
                    commands=[leftovers.short(p.command) for p in procs],
                )
            except Exception:  # noqa: BLE001
                log.exception("could not log the stopped processes of %s", run)
        try:
            keep = await asyncio.to_thread(temp_folders.keep_list, root, home)
            if keep is not None:
                await asyncio.to_thread(temp_folders.remove_named, [p.command for p in stopped], keep=keep)
        except Exception:  # noqa: BLE001
            log.exception("could not remove the temp folders of the stopped programs")

    async def _leftover_loop(self) -> None:
        """Owner only (#487): every 30 s look for marked processes of a running step that were re-parented to pid 1 and burn
        CPU (`leftovers.Watcher`); a new one is logged on its run and offered to the board manager as a problem."""
        last_sweep = time.monotonic()  # the start has just looked (`_reap_leftovers` in `start`)
        while True:
            with repo_context(self.repo_key):
                try:
                    await self._leftover_tick(time.monotonic())
                    if time.monotonic() - last_sweep >= LEFTOVER_SWEEP_S:  # #1482: once an hour
                        last_sweep = time.monotonic()
                        await self._reap_leftovers("found by the hourly look")
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a failing probe never stops the loop
                    log.exception("leftover watch failed")
            await asyncio.sleep(LEFTOVER_POLL_S)

    def checking_runs(self) -> set[str]:
        """The `<ticket>/<seq>` of the runs executing a check step now (#726: load tag of a timeout flake)."""
        return {f"{ex.record.ticket}/{ex.record.seq}" for ex in self._executors.values()
                if any(s.status == "running" and s.check_kind is not None for s in ex.record.steps)}

    def steps_running(self) -> int:
        """Steps in flight over this repo's runs (a step waiting at a User review or a parked run is not one)."""
        return sum(1 for ex in self._executors.values() for s in ex.record.steps if s.status == "running")

    async def _leftover_tick(self, now: float) -> None:
        root = str(self.project.root)
        running = {
            (f"{ex.record.ticket}/{ex.record.seq}", s.id)
            for ex in self._executors.values() for s in ex.record.steps if s.status == "running"
        }
        procs = await asyncio.to_thread(leftovers.scan, None, None, root)
        fresh = self.leftover_watcher.tick(now, [p for p in procs if p.run], running)  # a job-only program has no step
        auto_stop = False
        if fresh:
            try:
                from .manager import levels

                mgr = load_manager(self.project)
                auto_stop = mgr.enabled and levels.level_of(mgr, "stop_processes") == "auto"
            except Exception:  # noqa: BLE001 - a bad manager config must not hide the warning
                log.exception("could not read the board manager level of stop_processes")
        for r in fresh:
            try:
                append_event(
                    self.paths, r.ticket, r.seq, "warning",
                    f"A process of {r.step} runs on its own and uses {r.cpu:.0f}% CPU: pid {r.pid}, `{leftovers.short(r.command)}`"
                    + (". The board manager will stop it." if auto_stop else ""),
                    step=r.step, pid=r.pid,
                )
            except Exception:  # noqa: BLE001
                log.exception("could not log the runaway process %s", r.pid)
        if fresh:
            self._manager_kick.set()  # the board manager looks at once

    async def _disk_loop(self) -> None:
        """Owner only (#359): sweep old pytest temp at start and hourly; every minute check free space."""
        last_sweep = float("-inf")
        while True:
            with repo_context(self.repo_key):
                if time.monotonic() - last_sweep >= 3600:
                    last_sweep = time.monotonic()
                    gone = await asyncio.to_thread(disk.sweep_pytest_temp)
                    if gone:
                        log.info("temp sweep: removed %d old pytest folders", len(gone))
                    # #1348: the temp folders of port blocks a stopped mifal left (a block a live step holds stays)
                    left = await asyncio.to_thread(port_blocks.sweep, self.project.home)
                    if left:
                        log.info("temp sweep: removed %d folders of port blocks nobody holds", len(left))
                    # #1482: the mifal-* folders of ended work, and those older than 3 days that no program uses
                    keep = await asyncio.to_thread(temp_folders.keep_list, self.project.root, self.project.home)
                    folders = await asyncio.to_thread(temp_folders.sweep, keep=keep) if keep is not None else []
                    if folders:
                        log.info("temp sweep: removed %d mifal-* folders nobody uses", len(folders))
                try:
                    await self._disk_tick()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a failing probe never stops the loop
                    log.exception("disk tick failed")
            await asyncio.sleep(60)

    async def _disk_tick(self) -> None:
        """Free space: warn once below 2x the limit, wake the scheduler when space is back, and resume each run that died
        of a full disk once (a second ENOSPC failure of the same ticket is left alone)."""
        need = load_settings(self.project).min_free_disk_gb
        free = disk.free_gb(self.project.root)
        if free < 2 * need:
            if not self._disk_warned:
                self._disk_warned = True
                log.warning("low disk space: %.1f GB free on the volume of %s (limit %d GB)", free, self.project.root, need)
        else:
            self._disk_warned = False
        if free < need:
            self._disk_wait = disk.waiting_reason(free, need)
            return
        if self._disk_wait is not None:
            self._disk_wait = None
            self._wake.set()
        for number in await asyncio.to_thread(self._disk_full_tickets):
            try:
                latest = self.index.latest_for_issue(number)
                if latest is None or not latest.error or latest.error.reason != "disk_full":
                    continue
                mode: Literal["scratch", "resume"] = "resume" if latest.started_at and latest.steps else "scratch"
                log.info("disk space is back: retrying #%s once (%s)", number, mode)
                await self.retry_issue(number, mode, ask_replace=False)
            except (MoveRefused, LookupError, ValueError, OSError) as exc:
                log.warning("could not retry #%s after a full disk: %s", number, exc)

    def _disk_full_tickets(self) -> list[int]:
        """Tickets whose latest run failed with `disk_full` and whose run before it did not (one retry only)."""
        found: list[int] = []
        with Session(self.engine) as s:
            rows = s.exec(select(RunRow).where(RunRow.error_reason == "disk_full")).all()
            for number in sorted({int(r.ticket) for r in rows if r.ticket.isdigit()}):
                runs = s.exec(select(RunRow).where(RunRow.ticket == str(number)).order_by(col(RunRow.seq).desc())).all()
                runs = [r for r in runs if r.kind not in ("review", "verify", "umbrella")]
                if not runs or runs[0].error_reason != "disk_full" or not is_failed_or_cancelled(runs[0].status):
                    continue
                if len(runs) > 1 and runs[1].error_reason == "disk_full":
                    continue
                found.append(number)
        return found

    async def _follow_up_triage_tick(self) -> None:
        """The follow-up close pass and the weekly cleanup ticket (docs/phase2.md "Follow-up triage"). Never raises."""
        from .. import followup_triage

        if self.first_sync_gate is not None and self.first_sync_gate.active:
            return  # the first syncs of a start come first (#1365); the next tick does the pass
        await followup_triage.tick(self)

    async def _flake_hunt_tick(self) -> None:
        """Read the nightly flake hunt (docs/flaky-tests.md) at most every 30 minutes. Never raises (except cancellation)."""
        now = time.monotonic()
        if now - getattr(self, "_flake_hunt_at", float("-inf")) < 1800:
            return
        self._flake_hunt_at = now
        try:
            from .. import flake_hunt

            await flake_hunt.ingest(self)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the hunt is a bonus: a GitHub error or a bad report never stops the merge loop
            log.exception("flake hunt tick failed")

    async def _flaky_cleanup_once(self) -> None:
        """Once per repo DB (#614): remove the incident's false base records, clear links to not-planned tickets. The
        setting is set only when every ticket lookup worked, so an outage retries the link clearing next tick
        (the occurrence cleanup is idempotent)."""
        from .. import flaky

        if get_setting(self.engine, FLAKY_CLEANED_726) and get_setting(self.engine, FLAKY_CLEANED):
            return
        hub = self.ports.github
        failed = False
        cache: dict[int, bool] = {}

        def not_planned(number: int) -> bool:
            nonlocal failed
            if number not in cache:
                issue = None
                try:
                    issue = hub.get_issue(number) if hub is not None else None
                except Exception:  # noqa: BLE001 - unknown: keep the link, retry on the next tick
                    log.warning("flaky-test cleanup: could not read ticket #%d", number, exc_info=True)
                if issue is None:
                    failed = True
                cache[number] = bool(issue is not None and issue.state == "closed" and issue.state_reason == "not_planned")
            return cache[number]

        if not get_setting(self.engine, FLAKY_CLEANED):
            res = await asyncio.to_thread(flaky.cleanup_base_incident, self.engine, not_planned)
            if not failed:
                set_setting(self.engine, FLAKY_CLEANED, True)
        else:
            res = {"occurrences_removed": 0, "rows_deleted": 0, "rows_recomputed": 0, "links_cleared": 0}
        if not get_setting(self.engine, FLAKY_CLEANED_726):
            res2 = await asyncio.to_thread(
                flaky.cleanup_base_incident, self.engine, lambda _n: False,
                windows=((flaky.INCIDENT_726_START, flaky.INCIDENT_726_END),), recompute=True)
            set_setting(self.engine, FLAKY_CLEANED_726, True)
            res = {k: res[k] + res2[k] for k in res}
        log.info("flaky-test registry cleanup: %d occurrences removed, %d rows deleted, %d rows recomputed, %d links cleared%s",
                 res["occurrences_removed"], res["rows_deleted"], res["rows_recomputed"], res["links_cleared"],
                 " (will retry the links)" if failed else "")
        self.bus.board()

    async def _flaky_dormant_sweep(self) -> None:
        """Once a day: an `active` flaky test not seen for 7 days with no open fix ticket becomes `dormant` (#614)."""
        from .. import flaky

        now = time.monotonic()
        if now - getattr(self, "_flaky_dormant_at", float("-inf")) < 86400:
            return
        self._flaky_dormant_at = now

        def ticket_open(number: int) -> bool:
            with Session(self.engine) as s:
                row = s.get(IssueRow, number)
                return row is None or row.state != "closed"  # unknown: keep the test active

        gone = await asyncio.to_thread(flaky.retire_dormant, self.engine, ticket_open)
        log.info("flaky-test registry: %d tests went dormant", len(gone))
        settled = await asyncio.to_thread(flaky.settle_unproven, self.engine)
        if settled:
            log.info("flaky-test registry: %d unproven fixes were quiet for 14 days: fixed", len(settled))
        if gone or settled:
            self.bus.board()

    async def flaky_tick(self) -> list[int]:
        """The fix ticket of a test quarantined for over 7 days moves to the top of Ready (docs/flaky-tests.md). Never
        raises (except cancellation). Returns the tickets moved."""
        from .. import flaky  # local: flaky is DB-only, but keep the runtime's imports light

        try:
            await self._flaky_cleanup_once()
            await self._flaky_dormant_sweep()
            moved = await asyncio.to_thread(flaky.escalate_overdue, self.engine)
        except Exception:
            log.exception("flaky-test deadline tick failed")
            return []
        if moved:
            self.bus.board()
            self._wake.set()
        return moved

    async def _merge_tick(self) -> None:
        """One pass: merge what each board's rules allow and whose checks are green. A PR with failing or pending
        checks, conflicts or a missing review is left alone; the outcome is kept per task and shown on the board.
        No-op while the global switch is off. Never raises (except cancellation)."""
        from .. import merge_manager  # local: merge_manager -> board -> this module

        try:
            await self.stack.tick()  # restack, retarget after a base PR merged, pause on a failed blocker
            if not merge_manager.enabled(self.project) or self.ports.github is None:
                return
            changed = False
            for meta in self.active_workflows():
                try:
                    result = await asyncio.to_thread(
                        merge_manager.run, self.project, self.engine, self, meta.id, None, self.bus
                    )
                except (merge_manager.MergeBusy, merge_manager.MergeOff, merge_manager.MergeUnavailable,
                        WorkflowInactive, WorkflowNotFound) as exc:
                    log.debug("auto-merge skipped for %s: %s", meta.id, exc)
                    continue
                except Exception:
                    log.exception("auto-merge failed for workflow %s", meta.id)
                    continue
                changed = changed or bool(result.outcomes)
            if changed:
                self.bus.board()
        except Exception:
            log.exception("auto-merge tick failed")

    # ---- merge stages ------------------------------------------------------------------------

    def _line_runs(self, holder: int) -> list[RunRecord]:
        """The verify runs that keep the line: a deploy or smoke test that is running, or a deploy waiting to start.
        A run that waits for a person (an approval, a sandbox question) does not: the next PRs merge and join the group.
        A deploy that runs holds the line for everyone, whoever merged last."""
        try:
            paused = prod_verify.deploys_paused(self.project)
            # under "Pause all deploys" a queued run is held back by the kill switch: it does not hold the line
            runs = [r for r in prod_verify.open_verify_runs(self.index)
                    if r.status != "waiting" and not (paused and r.status == "queued")]
        except Exception:  # noqa: BLE001 - never hold the line on a read that fails
            log.exception("could not read the verify runs of #%s", holder)
            return []
        return sorted(runs, key=lambda r: r.ticket != str(holder))

    def _busy_line(self) -> int | None:
        """A deploy or smoke test that runs stops new merges, whoever merged last (docs/merge-stage.md)."""
        runs = self._line_runs(-1)
        if runs:
            return int(runs[0].ticket)
        job = deploy_manager.latest_job(self.project)  # a Deploy page deploy or smoke test holds the line too
        return 0 if job is not None and job.state == "running" else None  # 0: no issue holds it

    def peek_line_holder(self, base: str) -> int | None:
        """`line_holder` for a read (the board): the same answer, and it writes nothing. A turn held for Prod verify
        whose runs are over reads as free here; the merge manager's `line_holder` is the one that releases it."""
        with self._stages_guard:
            holder = self.line_holders.get(base)
            held = self.verify_turns.get(holder) if holder is not None else None
        if holder is None:
            return self._busy_line()
        if held is None:
            return holder
        open_runs = self._line_runs(holder)
        return holder if open_runs else self._busy_line()

    def line_holder(self, base: str) -> int | None:
        """The issue whose merge stage holds the turn of the line of `base` (None: nobody; the next card may go). A merged
        PR keeps the turn until its Prod verify run is over, and this is where that ends. It writes (turn history, a
        `board` event): a board read uses `peek_line_holder`."""
        with self._stages_guard:
            holder = self.line_holders.get(base)
            held = self.verify_turns.get(holder) if holder is not None else None
        if holder is None:
            return self._busy_line()
        if held is None:
            return holder
        open_runs = self._line_runs(holder)
        if open_runs:
            return holder
        with self._stages_guard:
            if self.verify_turns.pop(holder, None) is None:
                return self.line_holders.get(base)  # released by someone else meanwhile
            if self.line_holders.get(base) == holder:
                del self.line_holders[base]
        from .. import merge_manager

        merge_manager.record_turn(self.engine, holder, held[0], time.monotonic() - held[1])
        self.bus.board()
        return self._busy_line()

    def hold_turn_for_verify(self, base: str, number: int, pr: int, started: float) -> None:
        """The stage merged the PR and queued its Prod verify run: the turn goes on until that run is over."""
        with self._stages_guard:
            if self.line_holders.get(base) == number:
                self.verify_turns[number] = (pr, started)

    def release_turn(self, base: str, number: int) -> None:
        """The stage of issue `number` is done with the turn of the line of `base` (idempotent). A turn held for Prod
        verify is not released here."""
        with self._stages_guard:
            if number in self.verify_turns:
                return
            if self.line_holders.get(base) == number:
                del self.line_holders[base]
    def _abort_interrupted_rebases(self, numbers: list[int]) -> None:
        """Best effort: a rebase the interrupted stage left in its worktree is aborted so the retry starts clean."""
        for n in numbers:
            worktree = self.paths.worktree(str(n))
            if not worktree.is_dir():
                continue
            try:
                self.ports.git.rebase_abort(worktree)
            except Exception as exc:  # noqa: BLE001 - the stage aborts again itself before it rebases
                log.warning("merge: could not abort a rebase in %s: %s", worktree, exc)

    def merge_stages_running(self) -> int:
        with self._stages_guard:
            return len(self._stages)

    @contextlib.contextmanager
    def merge_agent(self, number: int) -> Iterator[None]:
        """#1386: a merge stage has an agent call in flight for ticket `number`: it uses Claude, so the Lab's gate says no. A
        stage that only waits for CI or its turn is not marked."""
        with self._stages_guard:
            self._merge_agents[number] = self._merge_agents.get(number, 0) + 1
        try:
            yield
        finally:
            with self._stages_guard:
                left = self._merge_agents.get(number, 1) - 1
                if left > 0:
                    self._merge_agents[number] = left
                else:
                    self._merge_agents.pop(number, None)

    def merge_stage_active(self, number: int) -> bool:
        with self._stages_guard:
            return number in self._stages

    def queue_merge_stage(self, request: Any) -> bool:
        """Start the merge stage of a task (any thread). False when the runtime is not running or the task already has
        a stage."""
        loop = self._loop
        if disk.low(self.project.root, load_settings(self.project).min_free_disk_gb) is not None:
            return False  # #359: the merge tick asks again in a minute
        with self._stages_guard:
            if loop is None or not self._started or request.number in self._stages:
                return False
            holder = self.line_holders.get(request.base)
            if holder is not None and holder != request.number:
                return False  # one PR at a time per line: the turn is taken
            self.line_holders[request.base] = request.number
            self._stages[request.number] = None
        loop.call_soon_threadsafe(self._spawn_stage, request)
        return True

    def _spawn_stage(self, request: Any) -> None:
        from ..merge_stage import MergeStage

        async def go() -> None:
            with repo_context(self.repo_key):
                await MergeStage(self, request).run()

        task = asyncio.ensure_future(go())
        with self._stages_guard:
            if request.number not in self._stages:  # stop() ran in between
                task.cancel()
                if self.line_holders.get(request.base) == request.number:
                    del self.line_holders[request.base]
                return
            self._stages[request.number] = task

        def done(_: asyncio.Future[None]) -> None:
            # release the turn first: whoever sees no running stage (merge_stages_running, a test) must also see a free line
            self.release_turn(request.base, request.number)  # a cancelled or crashed stage never holds the line
            with self._stages_guard:
                if self._stages.get(request.number) is task:
                    del self._stages[request.number]
            self.stack.kick()  # a merged PR retargets the runs stacked on it; a stage that pushed restacks them
            self.net_driver.kick()  # a stage that pushed a rebased head: its passes are for the old head (#1480)

        task.add_done_callback(done)

    async def start_checks_feedback_run(self, number: int, pr_number: int, ci_text: str) -> bool:
        """Queue a feedback run of kind `checks`: the Coder gets the failing CI tests (ids and log excerpt) and pushes the
        fix to the same PR. The caller limits it to one per PR head. Refused (False) when the task's latest run is not
        finished or no workflow can run it. It holds nothing back."""
        github = self.ports.github
        if github is None:
            return False
        latest = self.index.latest_for_issue(number)
        if latest is None or latest.status != "succeeded" or latest.workflow_id is None:
            return False
        detail = await asyncio.to_thread(github.get_issue, number)
        if integration.mode_of(self.engine, number) == integration.INTEGRATED:  # the final PR: the inspector's guess
            ci_text = f"{ci_text}\n\n{await integration.guess(self, number, ci_text)}"
        feedback = FeedbackRef(
            kind="checks", pr_number=pr_number, review_id=0, reviewer="mifal merge stage", submitted_at=now_iso(),
            ci_text=ci_text,
        )
        async with self.issue_guard(number):
            try:
                self.create_run("feedback", str(number), detail, workflow_id=latest.workflow_id, feedback=feedback)
            except (WorkflowInactive, WorkflowNotFound) as exc:
                log.info("no checks run for #%s: %s", number, exc)
                return False
        return True

    # ---- scheduler ------------------------------------------------------------------------

    async def tick(self) -> None:
        """One scheduler step: take the control requests from disk, then start what can start."""
        await self._consume_requests()
        await self._usage_limit_tick()
        await never_ask.sweep(self)  # an autonomous umbrella: the second try of a failed ticket, or set it aside
        self._schedule()

    async def _usage_limit_tick(self) -> None:
        """The Claude usage limit (#398): when its window is over, the first runtime to see it ends it (one end message
        for the account), and every runtime resumes its own paused runs, each on the step it stopped at. A run that
        was paused before a restart waits for its own `wait_until` (the shared state is gone, the record is not)."""
        limit = self.usage_limit
        if limit.due() and limit.end():
            log.info("Claude usage limit is over: resuming the paused runs")
        if limit.active():
            return
        now = limit.now()
        for rec in self.index.waiting():
            if rec.wait_reason != "usage_limit":
                continue
            until = _iso_dt(rec.wait_until)
            if until is not None and now < until:
                continue
            await self._resume_usage_paused(rec)

    async def _resume_usage_paused(self, rec: RunRecord) -> None:
        """Continue a run the usage limit paused, the way a stack resume does: the paused record ends, a resumed run
        starts at the step that was stopped (the agent starts it again: a session cannot be resumed)."""
        fresh = self.index.load(rec.ticket, rec.seq)
        self._limit_resuming.add(fresh.ticket)  # #1386: until its new run exists the ticket still waits for the limit (the Lab's gate)
        try:
            end_wait(fresh)
            fresh.wait_reason, fresh.wait_until = None, None
            fresh.status, fresh.finished_at = "cancelled", now_iso()
            append_event(self.paths, fresh.ticket, fresh.seq, "usage_limit.resumed", "The Claude usage limit is over: resumed")
            save_record(self.paths, fresh)
            self.index.upsert(fresh)
            try:
                detail = await self._fresh_issue(int(fresh.ticket))
                async with self.issue_guard(int(fresh.ticket)):
                    new = self.create_run("issue", fresh.ticket, detail, resume=fresh)
                self._limit_queued.add((new.ticket, new.seq))
            except (ValueError, LookupError, WorkflowInactive) as exc:  # stopped between two steps: nothing to resume from
                log.warning("usage limit: could not resume #%s: %s", fresh.ticket, exc)
                fresh.status = "failed"
                fresh.error = RunError(reason="usage_limit", message=f"Could not resume after the Claude usage limit: {exc}")
                save_record(self.paths, fresh)
                self.index.upsert(fresh)
        finally:
            self._limit_resuming.discard(fresh.ticket)
        self.bus.run(fresh.ticket, fresh.seq)
        self.bus.board()
        self._wake.set()

    async def _scheduler_loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            try:
                await asyncio.wait_for(self._wake.wait(), self.tick_s)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    def _priority(self, record: RunRecord, rows: dict[int, IssueRow]) -> tuple[Any, ...]:
        if is_executing(record.status) or record.started_at:  # recovered, or answered review
            return (0, record.created_at)
        if record.kind != "issue":
            return (1, record.created_at)
        row = rows.get(int(record.ticket))
        pos = row.queue_pos if row and row.queue_pos is not None else _FAR
        since = row.ready_since.timestamp() if row and row.ready_since else _FAR
        low = bool(row and row.low_priority)  # a flaky-test fix waits behind every other Ready task
        return (2, low, pos, since, int(record.ticket))

    @staticmethod
    def _blocked(record: RunRecord, rows: dict[int, IssueRow]) -> bool:
        """A fresh issue run waits while a GitHub blocker is open. Started, recovered and answered runs and feedback
        re-runs are never held back."""
        if record.kind != "issue" or is_executing(record.status) or record.started_at:
            return False
        row = rows.get(int(record.ticket)) if record.ticket.isdigit() else None
        return row is not None and row.blocked_open > 0

    @staticmethod
    def _fresh_issue_run(record: RunRecord) -> bool:
        """A queued run that has not started yet and would open a new PR (not a feedback, review or resumed run)."""
        return record.kind == "issue" and record.status == "queued" and not record.started_at

    def _schedule(self) -> None:
        key = self.repo_key
        if self.is_paused():
            self.slots.acquire(key, 0)  # not waiting for slots while paused
            self._slot_wait = {}
            return
        settings = load_settings(self.project)
        self._disk_wait = disk.low(self.project.root, settings.min_free_disk_gb)
        if self._disk_wait is not None:  # #359: nothing starts on a nearly full disk; the disk tick wakes us when space is back
            self.slots.acquire(key, 0)
            self._slot_wait = {}
            return
        room = settings.max_concurrent - len(self._run_tasks)
        with Session(self.engine) as s:
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
        active = self.index.active()
        limited = self.usage_limit.active()  # #398: no run starts that would call an agent; started runs pause at theirs
        verify_busy = any(r.kind == "verify" and (r.ticket, r.seq) in self._run_tasks for r in active)
        candidates, stacking = self._candidates(active, rows, settings, limited)
        wanted = min(len(candidates), room)
        ordered = sorted(candidates, key=lambda r: self._priority(r, rows))
        granted = self.slots.acquire(key, wanted) if wanted > 0 else self.slots.acquire(key, 0)
        granted = max(granted, 0) if wanted > 0 else 0
        self._note_slot_waiters(ordered[granted:], rows)
        if granted <= 0:
            return
        for record in ordered[:granted]:
            if record.kind == "verify":  # one deploy at a time per repo: the train never overlaps two verifications
                if verify_busy:
                    self.slots.release(key)
                    continue
                verify_busy = True
            blocker = stacking.get((record.ticket, record.seq))
            if blocker is not None and not self._begin_stack(record, blocker):
                self.slots.release(key)
                continue
            if not self._launch(record):
                self.slots.release(key)  # nothing was started, so the slot goes back

    def _candidates(
        self, active: list[RunRecord], rows: dict[int, IssueRow], settings: RuntimeSettings, limited: bool,
    ) -> tuple[list[RunRecord], dict[tuple[str, int], int]]:
        """The runs that could start now: the scheduler's own rule, also asked by the Lab's gate (#1386), so the two cannot
        disagree. Second: the fresh runs that would start on top of their one open blocker."""
        deploys_paused = any(r.kind == "verify" for r in active) and prod_verify.deploys_paused(self.project)
        stacking: dict[tuple[str, int], int] = {}

        def gated(r: RunRecord) -> bool:
            if not self._blocked(r, rows):
                return False
            if r.stack_on is not None:  # a resumed stacked run: already decided
                return False
            if r.ticket.isdigit() and integration.umbrella_of_sub(self.engine, int(r.ticket)) is not None:
                row = rows.get(int(r.ticket))  # run as one: no stacking; a blocker merged into the branch is done
                blockers = [b.number for b in open_blockers(row.blocked_by_json)] if row is not None else []
                return not integration.sub_unblocked(self.engine, self.index, int(r.ticket), blockers)
            blocker = stackable_blocker(self.index, rows, settings, r, self._repo or settings.repo, self.stack_wait_s)
            if blocker is None:
                return True
            stacking[(r.ticket, r.seq)] = blocker
            return False

        money = umbrella_money.Gate(self, rows)  # #1529: an autonomous umbrella at its limit holds runs that have not started

        candidates = [
            r for r in active
            if (r.ticket, r.seq) not in self._run_tasks and not gated(r) and not money.holds(r)
            and not (limited and r.kind != "verify" and (not r.started_at or r.kind == "umbrella"))
            and not (r.kind != "verify" and r.ticket.isdigit() and self.merge_stage_active(int(r.ticket)))  # the stage owns the worktree
            and not (r.kind == "verify" and deploys_paused and not any(s.status == "succeeded" and s.node_id == "deploy" for s in r.steps))
        ]
        return candidates, stacking

    def claude_need(self) -> str | None:
        """#1386: why a real ticket of this repo needs Claude now, in plain words, or None. A ticket that only waits (for its
        blocker, for the owner, for a merge) is not asked for: parked runs are `waiting` and not in `active()`. With no
        active run this is one cheap read."""
        with self._stages_guard:
            fixing = min(self._merge_agents, default=None)
        if fixing is not None:  # the merge stage's Coder is working: it uses Claude though the run is not `active`
            return f"ticket #{fixing} is being fixed for its merge"
        active = self.index.active()
        if not active:
            return None
        for r in active:
            if r.status == "running" or (r.ticket, r.seq) in self._run_tasks:
                return f"{self._run_name(r)} is running"
        if self.is_paused():  # a paused repo starts nothing
            return None
        settings = load_settings(self.project)
        with Session(self.engine) as s:
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
        candidates, _ = self._candidates(active, rows, settings, False)
        if not candidates:
            return None
        first = sorted(candidates, key=lambda r: self._priority(r, rows))[0]
        return f"{self._run_name(first)} is queued and can start now"

    @staticmethod
    def _run_name(r: RunRecord) -> str:
        return f"the explore run of {r.ticket}" if r.kind == "explore" else f"ticket #{r.ticket}"

    def limit_waiter(self) -> str | None:
        """#1386: a ticket that waits for the usage limit to end (or is being resumed after it), in plain words, or None. The
        Lab starts again only after these have started."""
        for r in self.index.waiting():
            if r.wait_reason == "usage_limit":
                return f"ticket #{r.ticket} waits for the usage limit and has not started again"
        for t in sorted(self._limit_resuming):
            return f"ticket #{t} is being resumed after the usage limit"
        return self._queued_after_limit()

    def _queued_after_limit(self) -> str | None:
        """#1409: a run resumed after the usage limit that is still `queued` and could start now (no free slot yet). The
        ticket gate held the Lab back for it; an experiment that does not wait for tickets still waits for it. One that
        is blocked, or in a paused repo, does not hold the Lab."""
        if not self._limit_queued:
            return None
        active = self.index.active()
        by_key = {(r.ticket, r.seq): r for r in active}
        self._limit_queued = {k for k in self._limit_queued if k in by_key and by_key[k].status == "queued" and k not in self._run_tasks}
        if not self._limit_queued or self.is_paused():
            return None
        settings = load_settings(self.project)
        with Session(self.engine) as s:
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
        candidates, _ = self._candidates(active, rows, settings, False)
        startable = {(r.ticket, r.seq) for r in candidates}
        for key in sorted(self._limit_queued):
            if key in startable:
                return f"ticket #{key[0]} is being resumed after the usage limit"
        return None

    def _note_slot_waiters(self, waiting: list[RunRecord], rows: dict[int, IssueRow]) -> None:
        """Per umbrella: the fresh sub-ticket runs (and unstarted feedback runs that show "Waiting for a slot", not conflict
        runs: those show "Restacking") that could start now and wait only for a free slot."""
        counts: dict[int, int] = {}
        for r in waiting:
            row = rows.get(int(r.ticket)) if r.ticket.isdigit() else None
            if row is None or row.parent is None:
                continue
            fresh_feedback = (
                r.kind == "feedback" and r.status == "queued" and not r.started_at
                and not (r.feedback and r.feedback.kind == "conflict")
            )
            if self._fresh_issue_run(r) or fresh_feedback:
                counts[row.parent] = counts.get(row.parent, 0) + 1
        self._slot_wait = counts

    def _begin_stack(self, record: RunRecord, blocker: int) -> bool:
        """The run starts on top of `blocker`: record it before the executor starts (it reads `stack_on`). The blocker is
        read again: it may have changed since the candidates were chosen. False = no longer stackable, the run waits."""
        latest = self.index.latest_for_issue(blocker)
        if latest is None or latest.status != "succeeded" or latest.pr is None or latest.stack_hold is not None:
            return False
        record.stack_on, record.stack_pr = blocker, latest.pr.number
        save_record(self.paths, record)
        self.index.upsert(record)
        append_event(self.paths, record.ticket, record.seq, "info", f"Stacked on #{blocker} (PR #{latest.pr.number})")
        return True

    # ---- prod verify (docs/prod.md) ---------------------------------------------------------

    def _notify_verify(self, event: str, record: RunRecord) -> None:
        """A Prod verify message for chat. Never raises."""
        if self.on_verify_event is None:
            return
        try:
            self.on_verify_event(event, record)
        except Exception:  # noqa: BLE001 - a message that cannot be sent never changes the run
            log.exception("verify event %s could not be sent", event)

    def _plan_toggle(self, number: int) -> str | None:
        """The feature toggle the task's planner chose, if any (the smoke tests then run both passes)."""
        run = self.index.latest_for_issue(number)
        if run is None:
            return None
        planners = [s for s in run.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded" and s.files.planner]
        if not planners:
            return None
        step = max(planners, key=lambda s: s.index)
        try:
            raw = (self.paths.step_dir(run.ticket, run.seq, step.id) / str(step.files.planner)).read_text(encoding="utf-8")
            plan = PlannerOutput.model_validate_json(raw)
        except (OSError, ValueError):
            return None
        return plan.toggle.name if plan.toggle else None

    def queue_verify(
        self, number: int, workflow_id: str, sha: str, pr_number: int | None = None, force: bool = False,
        own: str = "",
    ) -> RunRecord | None:
        """After a merge: start the task's `verify` run. None when this board does not verify (no Prod verify node, mode
        Off, or no `.mifal/prod/`). Ask mode parks the run until `approve_deploy`. `force`: a person retries a failed
        verify, so the same merge is verified again. `own`: the ticket's own commit
        when `sha` is a revert commit that shipped for it, so a later rollback never reverts the revert."""
        try:
            _, version = self.load_active(workflow_id)
        except (WorkflowNotFound, WorkflowInactive):
            return None
        node = prod_verify.verify_node(version.graph)
        mode = prod_verify.get_mode(self.engine, workflow_id)
        if node is None or mode == "off" or not prod_verify.prod_ready(self.project) or not sha:
            return None
        for earlier in self.index.list(ticket=str(number), limit=100):  # the same merge is never verified twice
            if not force and earlier.kind == "verify" and earlier.verify is not None and earlier.verify.sha == sha:
                return self.index.load(earlier.ticket, earlier.seq)
        latest = self.index.latest_for_issue(number)
        # with a sandbox the approval is asked after the sandbox passed (and shows its result), not up front
        info = VerifyInfo(
            sha=sha, own_sha=own if own and own != sha else "", pr=pr_number, mode=mode, suites=list(node.suites), wait_s=node.wait_s, on_failure=node.on_failure,
            awaiting_approval=mode == "ask" and not sandbox_mod.names(self.project), toggle=self._plan_toggle(number),
        )
        record = self.create_run(
            "verify", str(number), workflow_id=workflow_id, verify=info,
            issue_ref=latest.issue if latest else None, pr=latest.pr if latest else None,
        )
        if info.awaiting_approval:
            self._notify_verify("approval", record)
        return record

    async def deploy_merged(self, expect: str, confirm: str = "") -> Any:
        """Deploy all merged: the newest merged commit goes live once, for every waiting ticket (docs/prod.md).
        `GroupError` when it is refused (409 / 422)."""
        if self._external is not None:
            write_request(self.paths, "deploy_merged", payload={"expect": expect, "confirm": confirm})
            return None
        return await self.deploy_group.start(expect, confirm)

    # ---- prod verify: the manual actions (docs/prod.md, "When verify fails") ---------------------

    def _verify_record(self, number: int, seq: int | None) -> RunRecord:
        """The task's verify run a manual action is about (the latest one unless `seq` says which)."""
        runs = [r for r in self.index.list(ticket=str(number), limit=200) if r.kind == "verify" and (seq is None or r.seq == seq)]
        if not runs:
            raise LookupError(f"Task #{number} has no verify run")
        return self.index.load(str(number), max(runs, key=lambda r: r.seq).seq)

    def _spawn(self, coro: Any, record: RunRecord, what: str) -> None:
        async def go() -> None:
            try:
                await coro
            except RecoveryRefused as exc:
                append_event(self.paths, record.ticket, record.seq, "error", f"{what}: {exc}")
            except Exception as exc:  # noqa: BLE001 - reported on the run, never lost
                log.exception("%s of %s/%s failed", what, record.ticket, record.seq)
                append_event(self.paths, record.ticket, record.seq, "error", f"{what} failed: {type(exc).__name__}: {exc}")

        task = asyncio.create_task(go(), name=f"verify-{what}-{record.ticket}-{record.seq}")
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def rollback_now(self, number: int, seq: int | None = None) -> RunSummary:
        """Roll prod back to the last verified release, run the base smoke and merge the revert PR. Raises
        `RecoveryRefused` when it does not apply (HTTP 409), `LookupError` when there is no verify run."""
        record = self._verify_record(number, seq)
        self.recovery.check_rollback(record)
        if self._external is not None:
            write_request(self.paths, "rollback_now", number=number, payload={"seq": record.seq})
            return summarize(record)
        self.recovery.mark_busy(record, "rolling_back")
        self._spawn(self.recovery.rollback_now(record), record, "Roll back now")
        return summarize(record)

    async def toggle_off(self, number: int, seq: int | None = None) -> RunSummary:
        """Set the task's feature toggle to Off in prod."""
        record = self._verify_record(number, seq)
        self.recovery.check_toggle_off(record)
        if self._external is not None:
            write_request(self.paths, "toggle_off", number=number, payload={"seq": record.seq})
            return summarize(record)
        self.recovery.mark_busy(record, "toggling")
        self._spawn(self.recovery.toggle_off_now(record), record, "Toggle off")
        return summarize(record)

    async def retry_verify(self, number: int, seq: int | None = None) -> RunSummary:
        """Verify the same merge again after a failed verify run. `RecoveryRefused` when the last verify did not fail
        or the task is busy."""
        record = self._verify_record(number, seq)
        if record.kind != "verify" or record.verify is None or not is_failed_or_cancelled(record.status):
            raise RecoveryRefused("Only a failed verify run can be retried")
        if any(r.ticket == str(number) and r.seq > record.seq for r in self.index.list(ticket=str(number), limit=200)):
            raise RecoveryRefused("The task has a newer run: retry that one")
        if self._external is not None:
            write_request(self.paths, "retry_verify", number=number, payload={"seq": record.seq})
            return summarize(record)
        if record.workflow_id is None:
            raise RecoveryRefused("The run has no workflow")
        again = self.queue_verify(number, record.workflow_id, record.verify.sha, record.verify.pr, force=True,
                                  own=record.verify.own)
        if again is None:
            raise RecoveryRefused("This board does not verify (Prod verify is off or prod is not set up)")
        append_event(self.paths, again.ticket, again.seq, "info", f"Retry of verify run {record.seq}")
        return summarize(again)

    async def retry_retro(self, ticket: str, seq: int) -> RunSummary:
        """Run the retro of a finished run again after it failed. `LookupError` for an unknown run, `RecoveryRefused`
        (HTTP 409) when its retro did not fail."""
        from . import retro as retro_mod

        try:
            record = self.index.load(ticket, seq)
        except FileNotFoundError as exc:
            raise LookupError(f"No run {ticket}/{seq}") from exc
        executor = RunExecutor(self._exec_env(), record, None)
        if not retro_mod.reset_failed(executor):
            raise RecoveryRefused("The retro did not fail")
        retro_mod.schedule(executor)
        append_event(self.paths, record.ticket, record.seq, "info", "Retro retried")
        return summarize(record)

    #: what a sandbox hold offers (docs/sandbox.md, "The verify stage")
    SANDBOX_ACTIONS = {
        "smoke_failed": ("deploy_anyway", "fix", "stop"),
        "cannot_start": ("retry", "deploy_without_sandbox", "stop"),
        "crash": ("retry", "deploy_without_sandbox", "fix", "stop"),
    }

    async def sandbox_decision(self, number: int, action: str, seq: int | None = None) -> RunSummary:
        """Answer the hold of a verify run's sandbox stage; the run goes on (or ends) from there. `RecoveryRefused`
        when no hold is waiting or the action is not offered for it (HTTP 409)."""
        record = next(
            (r for r in prod_verify.open_verify_runs(self.index)
             if r.ticket == str(number) and (seq is None or r.seq == seq) and r.status == "waiting"
             and r.verify is not None and r.verify.sandbox is not None and r.verify.sandbox.hold),
            None,
        )
        if record is None or record.verify is None or record.verify.sandbox is None or record.verify.sandbox.hold is None:
            raise RecoveryRefused("No sandbox decision is waiting for this task")
        sb = record.verify.sandbox
        if action not in self.SANDBOX_ACTIONS[sb.hold]:
            raise RecoveryRefused(f"{action.replace('_', ' ')} is not offered when the sandbox {sb.hold.replace('_', ' ')}")
        if action in ("deploy_anyway", "deploy_without_sandbox"):  # a rolled-back change is never shipped this way
            revert_sha, revert_open = self.deploy_group.revert_status(record.verify.sha)
            if revert_open:
                raise RecoveryRefused(self.deploy_group.revert_open_text(record.verify.sha))
            if revert_sha is not None:
                raise RecoveryRefused(f"{record.verify.sha[:7]} still contains a change that was rolled back and its revert "
                                      f"{revert_sha[:7]} is not in it: fix it first, or wait for the next deploy list")
        if self._external is not None:
            write_request(self.paths, "sandbox_decision", number=number, payload={"seq": record.seq, "action": action})
            return summarize(record.model_copy(update={"status": "queued"}))
        sb.decision = action  # type: ignore[assignment]
        end_wait(record)
        record.status = "queued"
        save_record(self.paths, record)
        append_event(self.paths, record.ticket, record.seq, "info", f"Sandbox: {action.replace('_', ' ')}")
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
        self.bus.board()
        self._wake.set()
        return summarize(record)

    # ---- the umbrella run, the flight inspector (#828) ----------------------------------------

    def create_umbrella_run(self, number: int, workflow_id: str, subs: list[int] = ()) -> RunRecord:  # type: ignore[assignment]
        """The umbrella's inspector run: the open one when there is one (a second Ready never starts another)."""
        record = inspector_mod.run_of(self, number, open_only=True) or self.create_run("umbrella", str(number), workflow_id=workflow_id)
        inspector_mod.remember_subs(self.paths, record, list(subs))
        return record

    async def finish_umbrella_run(self, number: int) -> None:
        """The umbrella closed: its inspector run ends. A wake-up that is running finishes first (it parks into the end)."""
        record = inspector_mod.run_of(self, number, open_only=True)
        if record is None:
            return
        executor = self._executors.get((record.ticket, record.seq))
        if executor is not None:
            executor.ended = True
            return
        end_wait(record)
        record.status, record.frontier, record.active = "succeeded", [], []
        record.finished_at = now_iso()
        record.duration_ms = run_duration_ms(record)
        save_record(self.paths, record)
        append_event(self.paths, record.ticket, record.seq, "run.finished", f"Run {record.seq} succeeded: the umbrella closed")
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
        self.bus.board()

    async def cancel_verify(self, number: int, seq: int) -> RunSummary:
        record = next((r for r in prod_verify.open_verify_runs(self.index) if r.ticket == str(number) and r.seq == seq), None)
        if record is None:
            raise LookupError(f"Task #{number} has no verify run {seq} in progress")
        return await self._cancel_record(record, number, relabel=False)

    def wake(self) -> None:
        """Run the scheduler now (the settings changed: the Pause all deploys switch)."""
        self._wake.set()

    def _launch(self, record: RunRecord) -> bool:
        """Start the run's executor; False when it could not start (the caller returns the slot)."""
        key = (record.ticket, record.seq)
        graph: WorkflowGraph | None = None
        if record.kind in ("verify", "umbrella"):
            executor: Any = VerifyExecutor(self._exec_env(), record) if record.kind == "verify" else UmbrellaExecutor(self, record)
            task = asyncio.create_task(self._supervise(executor), name=f"run-{record.ticket}-{record.seq}")
            self._executors[key] = executor
            self._run_tasks[key] = task
            task.add_done_callback(lambda _t, k=key: self._run_done(k))
            self.bus.runtime()
            self.note_activity("launch")
            return True
        if record.kind != "explore":
            try:
                graph = load_graph_file(self.paths.run_snapshot(record.ticket, record.seq))
            except (WorkflowInvalid, OSError) as exc:
                self._end_unstarted(record, "invalid_workflow", f"The run's workflow snapshot is unusable: {exc}")
                self._relabel_failed_soon(record)
                return False
        env = self._exec_env()
        executor = RunExecutor(env, record, graph)
        task = asyncio.create_task(self._supervise(executor), name=f"run-{record.ticket}-{record.seq}")
        self._executors[key] = executor
        self._run_tasks[key] = task
        task.add_done_callback(lambda _t, k=key: self._run_done(k))
        self.bus.runtime()
        self.note_activity("launch")
        return True

    async def _supervise(self, executor: RunExecutor) -> None:
        await executor.run()

    def _run_done(self, key: tuple[str, int]) -> None:
        if self._run_tasks.pop(key, None) is not None:
            self.slots.release(self.repo_key)
        executor = self._executors.pop(key, None)
        pending_replan = key in self._replans
        umbrella = self._replans.pop(key, None)
        # the umbrella inspector's re-plan (docs/manager.md): a new run at the Planner, only when the run stopped at
        # the replan boundary (an owner cancel or a run that ended on its own drops the request)
        if pending_replan and getattr(executor, "replanned", False):
            self._spawn_side_job(self._start_replan(int(key[0]), key, umbrella))
        umbrella_mod.inspector.watch(self)  # a sub-ticket's run ended or moved on: the inspector may have news
        if isinstance(executor, VerifyExecutor):  # its members take its result, what is live is finished
            try:
                self.deploy_group.on_run_ended(key[0], key[1])
            except Exception:  # noqa: BLE001 - never breaks the run's end
                log.exception("could not settle the deploy group after %s/%s", key[0], key[1])
        if integration.integrated_umbrellas(self.engine):  # run as one: the next phase may be due
            self._spawn_side_job(self._after_run_as_one())
        self._score_premortem(key[0])
        self._build_scorecard(key)
        self._wake.set()
        self._run_finished.set()
        self.bus.runtime()
        self.stack.kick()  # the run pushed (restack what is stacked on it), or ended (pause what it blocks)
        self.net_driver.kick()  # a ticket of the safety net may be this run: its PR needs its three passes now (#1480)

    async def _after_run_as_one(self) -> None:
        """A run of an umbrella's ticket ended: the second try of a failed ticket of an autonomous umbrella starts first
        (the phases then see it), then the next phase of every umbrella."""
        await never_ask.sweep(self)
        await integration.advance_all(self)

    def _score_premortem(self, ticket: str) -> None:
        """A run of `ticket` ended: score its Premortem (#1051) in the background. Nothing is started for a ticket with
        no stored risks, and a failure is logged: scoring never fails or delays a run."""
        try:
            number = int(ticket)
            with Session(self.engine) as s:
                has_risks = s.exec(select(PremortemRiskRow.id).where(PremortemRiskRow.issue == number)).first() is not None
        except (ValueError, SQLAlchemyError) as exc:
            log.debug("no premortem scoring for %s: %s", ticket, exc)
            return
        if has_risks:
            self._spawn_side_job(self._score_premortem_job(number))

    def _build_scorecard(self, key: tuple[str, int]) -> None:
        """A run ended (#1207): build its scorecard in the background. `_run_done` also fires when a run parks, so only a
        finished run is built; with the Challenger off nothing starts. A failure is logged: it never fails a run."""
        try:
            if not features.is_on("mifal-1204-challenger", self.project.home):
                return
            record = self.index.load(key[0], key[1])
        except (OSError, ValueError, SQLAlchemyError) as exc:
            log.debug("no scorecard for %s/%s: %s", key[0], key[1], exc)
            return
        if is_finished(record.status):
            self._spawn_side_job(self._scorecard_job(key))

    async def _scorecard_job(self, key: tuple[str, int]) -> None:
        from . import challenger_runs, scorecard

        try:
            row = await asyncio.to_thread(scorecard.ensure, self.paths, self.engine, key[0], key[1])
        except Exception:  # noqa: BLE001 - the run is over; losing a scorecard must not fail anything
            log.exception("could not build the scorecard of %s/%s", key[0], key[1])
            row = None
        if row is not None:
            now = datetime.now(timezone.utc)  # #1209: the run rules, then the weekly pass (once per ISO week), with no model
            try:
                await asyncio.to_thread(
                    challenger_runs.after_scorecard, self.paths, self.engine, json.loads(row.data_json), now,
                    self.project.home)
            except Exception:  # noqa: BLE001 - the card is built; a rule failing must not fail anything
                log.exception("the Challenger run rules failed for %s/%s", key[0], key[1])
            try:
                await asyncio.to_thread(challenger_runs.weekly, self.paths, self.engine, now, self.project.home)
            except Exception:  # noqa: BLE001 - the next scorecard tries again
                log.exception("the Challenger weekly pass failed")
        await self._owner_patterns()

    async def _owner_patterns(self) -> None:
        """Owner patterns and cards (#1211); gated by the toggle inside `sweep`. A failure is logged, never raised."""
        from . import challenger_cards

        try:
            await asyncio.to_thread(challenger_cards.sweep, self.paths, self.engine, self.project.home, datetime.now(timezone.utc))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next run retries
            log.exception("owner patterns failed")

    async def _scorecard_backfill(self) -> None:
        """The scorecards of the last 30 days, once per repo (see scorecard.backfill); nothing when the Challenger is off."""
        from . import challenger_runs, scorecard

        if not features.is_on("mifal-1204-challenger", self.project.home):
            return
        try:
            now = datetime.now(timezone.utc)
            await asyncio.to_thread(scorecard.backfill, self.paths, self.engine, now)
            await asyncio.to_thread(challenger_runs.weekly, self.paths, self.engine, now, self.project.home)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background job; the next start retries
            log.exception("scorecard backfill failed")
        await self._owner_patterns()

    async def _score_premortem_job(self, number: int) -> None:
        from .. import premortem_score

        now = datetime.now(timezone.utc)
        try:
            await asyncio.to_thread(premortem_score.score_ticket, self.project, self.engine, number, now)
            await asyncio.to_thread(premortem_score.settle_pending, self.project, self.engine, now)
        except Exception:  # noqa: BLE001 - the run is over; losing a score must not fail anything
            log.exception("could not score the premortem of #%s", number)

    def _end_unstarted(self, record: RunRecord, reason: str, message: str, status: str = "failed") -> None:
        """End a run that has no executor (still queued, or recovered but never launched); files and index only."""
        record.status = status  # type: ignore[assignment]
        if reason in ("cancelled", "replan"):  # the person or agent who stopped it, when an entry point said who
            record.cancelled_by = origin.actor_for("cancel")
        record.error = RunError(reason=reason, message=message)
        record.wait_reason, record.wait_until = None, None
        if reason not in ("stack_paused", "run_held"):
            record.stack_hold = None  # an ended run is no longer paused (a pause itself sets the hold afterwards)
        end_wait(record)
        record.finished_at = now_iso()
        if record.started_at:
            record.duration_ms = run_duration_ms(record)
        for s in record.steps:
            if is_in_flight(s.status):
                s.status = "cancelled"
                s.finished_at = s.finished_at or record.finished_at
        if status == "cancelled" and record.waiting_step:  # a cancelled review is where a resume picks up
            record.error.step = record.waiting_step
        record.waiting_step = None
        record.frontier, record.active = [], []
        save_record(self.paths, record)
        append_event(self.paths, record.ticket, record.seq, "run.finished", f"Run {record.seq} {status}: {message}")
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
        self.bus.board()

    async def _clear_labels_after_cancel(self, record: RunRecord) -> None:
        """A run cancelled because its issue was closed: drop what it held (risk labels stay), no `failed` label."""
        gh = self.ports.github
        if gh is None or record.issue is None:
            return
        remove = [h for h in record.labels if not h.startswith(RISK_PREFIX)]
        remove = list(dict.fromkeys([*remove, NEEDS_INPUT]))
        try:
            await asyncio.to_thread(gh.remove_labels, record.issue.number, remove)
        except Exception as exc:  # noqa: BLE001 - the issue is closed; cosmetic
            log.info("could not clean labels of closed #%s: %s", record.issue.number, exc)
            return
        record.labels = [h for h in record.labels if h not in remove]
        save_record(self.paths, record)

    def _relabel_failed_soon(self, record: RunRecord) -> None:
        """Relabel a run that failed before it started, in the background. The issue is marked busy right away (not
        when the task first runs): a sync pass in between saw the trigger label and no active run, and queued it again.
        """
        number = record.issue.number if record.issue is not None else None
        if number is not None:
            self._issue_busy[number] = self._issue_busy.get(number, 0) + 1

        async def relabel() -> None:
            try:
                await self._relabel_failed(record)
            finally:
                if number is not None:
                    self._issue_done(number)

        task = asyncio.create_task(relabel())
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    async def _relabel_failed(self, record: RunRecord) -> None:
        gh = self.ports.github
        if gh is None or record.issue is None or record.kind == "review":  # a rerun never touches labels
            return
        trigger = self._trigger_for_snapshot(record)
        change = on_failure([h for h in record.labels if not h.startswith(RISK_PREFIX)], trigger)
        change = type(change)(add=change.add, remove=tuple(dict.fromkeys((*change.remove, NEEDS_INPUT))))
        try:
            await asyncio.to_thread(gh.remove_labels, record.issue.number, list(change.remove))
            await asyncio.to_thread(gh.add_labels, record.issue.number, list(change.add))
        except Exception as exc:
            log.warning("could not update labels for %s/%s: %s", record.ticket, record.seq, exc)
            return
        record.labels = apply(record.labels, change)
        save_record(self.paths, record)

    # ---- control requests (observer -> owner) ----------------------------------------------

    async def _consume_requests(self) -> None:
        self._requests_in_flight += 1
        try:
            for req in await asyncio.to_thread(take_requests, self.paths):
                try:
                    await self._handle_request(req)
                except (LookupError, ValueError) as exc:
                    log.info("control request %s (%s) ignored: %s", req.id, req.action, exc)
                except Exception:
                    log.exception("control request %s failed", req.id)
        finally:
            self._requests_in_flight -= 1

    async def _handle_request(self, req: ControlRequest) -> None:
        with origin.acting_from_payload(req.payload):
            await self._handle_request_as(req)

    async def _handle_request_as(self, req: ControlRequest) -> None:
        if req.action == "cancel" and req.number is not None:
            await self.cancel_issue(req.number)
        elif req.action == "cancel":
            await self.cancel_explore()
        elif req.action == "retry" and req.number is not None and req.mode is not None:
            from_seq = (req.payload or {}).get("from_seq")
            await self.retry_issue(
                req.number, req.mode, from_seq if isinstance(from_seq, int) else None,
                confirm_replace=bool((req.payload or {}).get("confirm_replace")),
            )
        elif req.action == "rerun_reviews" and req.number is not None:
            await self.rerun_reviews(req.number)
        elif req.action == "send_back" and req.number is not None and req.payload is not None:
            await self.send_back(
                req.number, str(req.payload.get("note", "")),
                model=req.payload.get("model"), effort=req.payload.get("effort"),
            )
        elif req.action == "explore":
            mode = (req.payload or {}).get("mode")
            await self.start_explore("verify" if mode == "verify" else "full")
        elif req.action == "answer" and req.number is not None and req.payload is not None:
            await self.answer_review(
                req.number, AnswerReviewRequest.model_validate(req.payload), source=req.source or "ui", author=req.author
            )
        elif req.action == "answer_picks" and req.number is not None and req.payload is not None:
            payload = req.payload
            try:
                await self.answer_picks(
                    req.number, str(payload.get("op", "")), dict(payload.get("body") or {}),
                    source=payload.get("source") or "ui", at=payload.get("at"),
                )
            except blind_pick.PickError as exc:
                log.info("answer round request %s refused: %s", req.id, exc)
        elif req.action == "close_review" and req.number is not None:
            await self.close_review(req.number, CloseReviewRequest.model_validate(req.payload or {}))
        elif req.action == "finish_design" and req.number is not None:
            await self.finish_design(req.number, FinishDesignRequest.model_validate(req.payload or {}))
        elif req.action == "close_failed" and req.number is not None:
            await self.close_failed(req.number, CloseFailedRequest.model_validate(req.payload or {}))
        elif req.action == "accept_design" and req.number is not None:
            await self.accept_design(req.number, AcceptDesignRequest.model_validate(req.payload or {}))
        elif req.action == "recheck_design" and req.number is not None:
            await self.recheck_design(req.number)
        elif req.action == "approve_deploy":
            log.info("dropped an approve_deploy request: deploys are no longer approved per ticket")
        elif req.action == "deploy_merged":
            payload = req.payload or {}
            try:
                await self.deploy_merged(str(payload.get("expect") or ""), str(payload.get("confirm") or ""))
            except GroupError as exc:
                log.info("deploy_merged request refused: %s", exc)
        elif req.action == "sandbox_decision" and req.number is not None:
            seq, action = (req.payload or {}).get("seq"), (req.payload or {}).get("action")
            if isinstance(action, str):
                await self.sandbox_decision(req.number, action, seq if isinstance(seq, int) else None)
        elif req.action in ("rollback_now", "toggle_off", "retry_verify") and req.number is not None:
            seq = (req.payload or {}).get("seq")
            await getattr(self, req.action)(req.number, seq if isinstance(seq, int) else None)

    async def _observer_loop(self) -> None:
        last = self.index.last_update()
        while True:
            await asyncio.sleep(OBSERVER_POLL_S)
            current = self.index.last_update()
            if current != last:
                last = current
                self.bus.board()
                self.bus.runtime()

    # ---- public control API ------------------------------------------------------------------

    async def run_until_idle(self, timeout: float = 60, background: bool = False) -> None:
        """Wait for the runs; with `background`, also for the background work of finished runs (retros)."""
        deadline = time.monotonic() + timeout
        # a taken request (a retry, an explore) has no run yet: wait for it, or the queue it adds is missed
        while (
            self.index.active() or self._run_tasks or self._requests_in_flight
            or (background and any(not t.done() for t in self._background))
        ):
            if time.monotonic() > deadline:
                active = ", ".join(f"#{r.ticket} run {r.seq} {r.status}" for r in self.index.active()) or "none"
                raise TimeoutError(
                    f"runs are still queued or running after {timeout}s: {active} "
                    f"({len(self._run_tasks)} run task(s), {self._requests_in_flight} request(s) in flight)"
                )
            self._run_finished.clear()
            try:  # a finished run wakes us; the other conditions have no signal, so poll at the old rate too
                await asyncio.wait_for(self._run_finished.wait(), 0.05)
            except TimeoutError:
                pass

    def _active_run(self, number: int) -> RunRecord | None:
        if (review := self.index.active_review(number)) is not None:
            return review  # a rerun of the reviews is in flight: cancel and "is it busy" see it
        latest = self.index.latest_for_issue(number)
        return latest if latest is not None and is_active(latest.status) else None

    async def cancel_issue(self, number: int) -> RunSummary:
        record = self._active_run(number)
        if record is None:
            raise LookupError(f"Issue #{number} has no active or queued run")
        # the guard keeps a sync pass off the issue until the trigger label is gone, or it requeues the cancelled run
        async with self.issue_guard(number):
            return await self._cancel_record(record, number)

    async def cancel_explore(self) -> RunSummary:
        """Cancel the queued or running explorer run (it has no issue to cancel through)."""
        record = next(
            (r for r in self.index.active() if r.kind == "explore" and is_live(r.status)),
            None,
        )
        if record is None:
            raise LookupError("No explore run is queued or running")
        return await self._cancel_record(record, None)

    async def _cancel_record(
        self, record: RunRecord, number: int | None, *, relabel: bool = True, reason: str = "Cancelled",
        error_reason: str = "cancelled",
    ) -> RunSummary:
        key = (record.ticket, record.seq)
        if self._external is not None:
            self.paths.cancel_flag(record.ticket, record.seq).parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.paths.cancel_flag(record.ticket, record.seq), now_iso())
            write_request(self.paths, "cancel", number=number, payload=origin.with_origin(None))  # number None = the explore run
            return summarize(record)
        task, executor = self._run_tasks.get(key), self._executors.get(key)
        if task is not None and executor is not None:
            executor.cancel()
            await asyncio.wait({task}, timeout=30)
            # the executor may have parked the run (User review) just before: its walk was over, so the cancel found
            # nothing to stop and the run is still waiting. It has no executor now: end it like an unstarted one.
            parked = self.index.load(record.ticket, record.seq)
            if is_review_run(parked.status, parked.started_at):
                self._end_unstarted(parked, "cancelled", "Cancelled", status="cancelled")
                if relabel:
                    await self._relabel_failed(parked)
                record.labels = parked.labels
        else:
            never_started = not record.started_at
            self._end_unstarted(record, error_reason, reason, status="cancelled")
            if record.kind == "verify":  # #1570: the tickets that wait for this deploy are free again, not hidden until a restart
                try:
                    self.deploy_group.on_run_ended(record.ticket, record.seq)
                except Exception:  # noqa: BLE001 - never breaks the cancel
                    log.exception("could not settle the deploy group after %s/%s", record.ticket, record.seq)
            # a run that never started leaves a closed ticket, and a queued feedback run's ticket, as they were
            leave = never_started and (record.kind == "feedback" or self._issue_closed(number))
            if relabel and not leave:
                await self._relabel_failed(record)
        self._wake.set()
        return summarize(self.index.load(record.ticket, record.seq))

    def _issue_closed(self, number: int | None) -> bool:
        if number is None:
            return False
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
        return row is not None and row.state == "closed"

    async def retry_issue(
        self, number: int, mode: Literal["scratch", "resume"], from_seq: int | None = None,
        confirm_replace: bool = False, ask_replace: bool = True, replan_of: ReplanOf | None = None,
        ok_texts: dict[str, str] | None = None, cannot_merge: bool = False,
    ) -> RunSummary:
        """`from_seq` (resume only) resumes an earlier run instead of the latest, e.g. when the latest one is a mess
        a clean earlier one would not reproduce. The latest run must still be failed or cancelled."""
        self._refuse_step(number)
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        if is_active(latest.status):
            raise MoveRefused(
                "run_active", f"#{number} is {latest.status}. It goes back to Ready on its own if it fails.",
            )
        if not is_failed_or_cancelled(latest.status) and not (cannot_merge and mode == "scratch" and latest.status == "succeeded"):
            raise MoveRefused(
                "not_failed", f"The latest run of #{number} is {latest.status}; only failed or cancelled runs can be retried",
            )
        source = latest
        if from_seq is not None and from_seq != latest.seq:
            if mode != "resume":
                raise ValueError("Only a resume can start from an earlier run")
            try:
                source = self.index.load(str(number), from_seq)
            except OSError as exc:
                raise LookupError(f"Issue #{number} has no run {from_seq}") from exc
            if not is_failed_or_cancelled(source.status):
                raise ValueError(f"Run {from_seq} of #{number} is {source.status}; only failed or cancelled runs can be resumed")
        if mode == "resume" and source.error is not None and source.error.reason == "retries_exhausted":
            raise MoveRefused(
                "retries_exhausted",
                "error: resuming replays the used-up review rounds and fails the same way. "
                f"next: send it back for one more round (mifal issue send-back {number}), or retry from scratch",
            )
        if mode == "scratch" and ask_replace:  # a person's retry: another author's text needs its OK first (`author_confirm`)
            await self.author_gate([number], ok_texts)
        if mode == "scratch" and ask_replace:  # (False: an automatic caller; the run start then keeps an open PR's branch)
            await self._replace_guard(number, confirm_replace)
        if self._external is not None:
            payload: dict[str, Any] = {"from_seq": source.seq} if source is not latest else {}
            if confirm_replace:
                payload["confirm_replace"] = True
            write_request(self.paths, "retry", number=number, mode=mode, payload=origin.with_origin(payload) or None)
            queued = latest.model_copy(update={"seq": latest.seq + 1, "status": "queued", "error": None, "steps": []})
            return summarize(queued)
        issue = await self._fresh_issue(number)
        if mode == "resume":
            record = self.create_run("issue", str(number), issue, resume=source, started_action="resume", replan_of=replan_of)
        else:
            workflow_id = self._owner_of(number) or latest.workflow_id or self.default_workflow()
            if workflow_id is None:
                raise WorkflowInactive("", "No active workflow can take this issue")
            record = self.create_run(
                "issue", str(number), issue, workflow_id=workflow_id, reset=True, replace_ok=confirm_replace,
                started_action="retry", replan_of=replan_of,
            )
            self._set_claim(number, workflow_id, add=[claim_label(workflow_id)])
        return summarize(record)

    async def release_hold(self, number: int) -> RunSummary:
        """Clear the umbrella inspector's hold on the run of `number` (Resume / Undo); a stack hold is refused."""
        return summarize(await self.stack.release_hold(number))

    async def replan_run(self, number: int, umbrella: int | None = None) -> str:
        """The umbrella inspector's re-plan of a sibling that is mid-run: stop at the next step boundary and start a
        new run at the Planner (the inspector's note is already delivered). Returns how it went: `stopping` (a live run
        stops at the boundary), `restarted` (a parked run was ended and restarted), or `noted` (not started yet: its
        first Planner reads the note)."""
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        key = (latest.ticket, latest.seq)
        executor = self._executors.get(key)
        with origin.acting("inspector", INSPECTOR_ACTOR, "replan"):
            if executor is not None and key in self._run_tasks:
                self._replans[key] = umbrella
                executor.request_replan()
                return "stopping"
            if latest.status == "queued" and not latest.started_at:
                return "noted"
            await self._cancel_record(
                latest, number, relabel=False, reason="Sent back to the Planner by the umbrella inspector",
                error_reason="replan",
            )
            await self._start_replan(number, key, umbrella)
        return "restarted"

    async def _start_replan(self, number: int, cancelled: tuple[str, int], umbrella: int | None) -> None:
        """The new run at the Planner after an inspector re-plan; it records the run it replaces and the umbrella."""
        try:
            with origin.acting("inspector", INSPECTOR_ACTOR, "replan"):
                await self.retry_issue(
                    number, "scratch", ask_replace=False,
                    replan_of=ReplanOf(ticket=cancelled[0], seq=cancelled[1], umbrella=umbrella),
                )
        except Exception as exc:  # noqa: BLE001 - the run stays cancelled; the owner can retry it by hand
            log.warning("re-plan of #%s: could not start the new run: %s", number, exc)

    async def stack_retry_blocker(self, number: int) -> RunSummary:
        """A paused stacked run: retry the run of the blocker that failed; the stack resumes when it passes review."""
        return await self.stack.retry_blocker(number)

    async def stack_unstack(self, number: int) -> RunSummary:
        """A paused stacked run: rebase it onto the base branch and continue it as a normal run."""
        return summarize(await self.stack.unstack(number))

    def _rebase_target(self, number: int) -> RunRecord:
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        return latest

    async def stack_rebase_preview(self, number: int) -> StackRebasePreview:
        """#1489: what `stack_rebase` would drop and keep. Read only. LookupError: no run; ValueError: nothing to rebase."""
        return _rebase_view(await self.stack.rebase_preview(self._rebase_target(number)), StackRebasePreview)  # type: ignore[no-any-return]

    async def stack_rebase(self, number: int) -> StackRebaseResult:
        """#1489: move the PR's own commits onto the base branch and drop the carried commits of a merged blocker; the
        run resumes only when its latest run failed or was cancelled. LookupError: no run; ValueError (409): the run is
        active, no open PR, the branch differs from GitHub, a conflict (the files) or failed tests: nothing was pushed."""
        from .. import merge_manager  # late: the merge manager imports the runtime

        latest = self._rebase_target(number)
        done = await self.stack.rebase_onto_base(latest)
        if done.conflicts:
            raise ValueError(f"Rebasing #{number} onto {done.base} conflicts in {', '.join(done.conflicts[:10])}; nothing was pushed")
        if done.failure:
            raise ValueError(f"The tests failed after rebasing #{number} onto {done.base}; nothing was pushed\n{done.failure[:500]}")
        await asyncio.to_thread(merge_manager.forget_retarget_conflict, self.engine, number)
        fresh = self.index.latest_for_issue(number) or latest
        resumed: int | None = None
        warnings: list[str] = []
        try:
            if fresh.stack_hold is not None and fresh.stack_hold.kind == "stack":
                before = fresh.seq
                # its stack is gone: the tick would never resume it
                await self.stack._resume(fresh, f"#{number} was rebased onto {done.base}: resumed")
                after = (self.index.latest_for_issue(number) or fresh).seq
                resumed = after if after != before else None  # a run that only was paused is not started again
            elif is_failed_or_cancelled(fresh.status):
                resumed = (await self.retry_issue(number, "resume")).seq
        except (ValueError, LookupError) as exc:  # the branch is rewritten and pushed already: report it, do not refuse
            warnings.append(
                f"Rebased and pushed, but the run was not resumed: {exc}. "
                f"Next: mifal issue send-back {number}, or retry it from scratch with mifal issue retry {number} --mode scratch"
            )
        self.bus.board()
        result = _rebase_view(  # type: ignore[no-any-return]
            done.preview, StackRebaseResult, changed=done.changed, head=done.head, kept_ref=done.kept_ref or None,
            resumed_seq=resumed)
        result.warnings.extend(warnings)
        return result  # type: ignore[no-any-return]

    async def stack_cancel(self, number: int) -> list[RunSummary]:
        """A paused stacked run: cancel every run stacked on its failed blocker."""
        return [summarize(r) for r in await self.stack.cancel_stack(number)]

    async def rerun_reviews(self, number: int) -> RunSummary:
        """Start a `review` run: only the workflow's reviewers and their join, on the PR branch as it is now.
        Raises LookupError (no runs), WorkflowInactive, or ValueError with the reason for a 409."""
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        if self.index.active_review(number) is not None:
            raise ValueError(f"The reviews of #{number} are already being rerun")
        if is_live(latest.status):
            raise ValueError(f"Issue #{number} has a run in progress; wait for it to finish")
        if latest.kind == "explore" or latest.pr is None:
            raise ValueError(f"The latest run of #{number} has no pull request to review")
        if not is_succeeded_or_waiting(latest.status):
            raise ValueError(f"The latest run of #{number} is {latest.status}; only a run with an open PR can be rerun")
        if not latest.workflow_id:
            raise ValueError(f"The latest run of #{number} has no workflow")
        _, wv = self.load_active(latest.workflow_id)  # WorkflowNotFound / WorkflowInactive: the current version
        if not reviewer_nodes(wv.graph, self.project):
            raise ValueError(f"The workflow {latest.workflow_id} has no reviewer nodes to rerun")
        hub = self.ports.github
        branch = latest.branch or f"mifal/issue-{number}"
        if hub is not None:
            try:
                pr = await asyncio.to_thread(hub.find_pr, branch)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"Could not check the pull request of #{number}: {exc}") from exc
            if pr is None or pr.state != "open":
                raise ValueError(f"The pull request of #{number} is not open")
        if self._external is not None:
            write_request(self.paths, "rerun_reviews", number=number)
            queued = latest.model_copy(update={
                "seq": self.paths.next_seq(str(number)), "kind": "review", "status": "queued", "error": None, "steps": [],
            })
            return summarize(queued)
        issue = await self._fresh_issue(number)
        record = self.create_run("review", str(number), issue, workflow_id=latest.workflow_id)
        record.pr, record.branch = latest.pr, latest.branch
        record.base_branch, record.worktree = latest.base_branch, latest.worktree
        save_record(self.paths, record)
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
        return summarize(record)

    def _merge_failure_text(self, number: int) -> str | None:
        """The text of the ticket's failed merge stage (its detail and its failed steps), None when the last merge did
        not fail."""
        from .. import merge_manager  # local: merge_manager -> board -> this module

        if merge_manager.merge_states(self.engine).get(number) not in ("merge_failed", "sha_mismatch"):
            return None
        rec = merge_manager.stage_records(self.engine).get(number)
        if not rec:
            return None
        lines = [str(rec["detail"])] if rec.get("detail") else []
        for st in rec.get("steps") or []:
            if isinstance(st, dict) and st.get("status") == "failed":
                lines.append(f"- {st.get('name', 'step')}: {st.get('detail') or 'failed'}")
        text = "\n".join(lines)
        return text[:4096] if text else None

    def _apply_owner_model(self, number: int, model: str | None, effort: str | None) -> None:
        """#1066: a person's model and effort for the next Coder round: the ticket's override and a pending `owner`
        change (recorded in `run.json` at the next Coder step), logged on the latest run. Call it after every refusal."""
        change = model_override.apply_owner_choice(self.engine, self.project, self.store, number, model, effort)
        if change is None:
            return
        latest = self.index.latest_for_issue(number)
        if latest is not None:
            append_event(
                self.paths, latest.ticket, latest.seq, "model.changed",
                f"Coder {change.from_.model} · {change.from_.effort or 'default'} → {change.to.model} · "
                f"{change.to.effort or 'default'} (applies at the next Coder step)",
                by=change.by, **{"from": change.from_.model_dump(), "to": change.to.model_dump()},
            )
            self.bus.run(latest.ticket, latest.seq)
        self.bus.board()

    def _run_with_pr(self, number: int) -> RunRecord | None:
        """The issue's newest run that holds a pull request (a failed run after it has none of its own)."""
        for summary in sorted(self.index.list(str(number)), key=lambda r: r.seq, reverse=True):
            if summary.pr is None or summary.kind in ("explore", "verify"):
                continue
            try:
                return self.index.load(str(number), summary.seq)
            except (OSError, ValueError):
                continue
        return None

    def _remaining_findings(self, run: RunRecord) -> str | None:
        """The confirmed and unclear findings of the run's last Check findings step (a resumed run that has none
        of its own: the run it resumed), as text for the Coder; None when there are none."""
        current: RunRecord | None = run
        for _ in range(4):
            if current is None:
                return None
            steps = [s for s in current.steps if s.node_type == "findings_check" and s.error is None]
            if steps:
                step = max(steps, key=lambda s: s.index)
                path = self.paths.step_dir(current.ticket, current.seq, step.id) / FINDINGS_CHECK_JSON
                try:
                    report = FindingsCheckReport.model_validate_json(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    return None
                lines = []
                for g in report.findings:
                    if g.check.status not in ("confirmed", "unclear"):
                        continue
                    where = f" ({g.file}:{g.line})" if g.file and g.line else f" ({g.file})" if g.file else ""
                    line = f"- [{g.severity}] {g.summary}{where}"
                    if g.reviewers:
                        line += f" - reviewers: {', '.join(g.reviewers)}"
                    if g.check.reason:
                        line += f"; checker ({g.check.status}): {g.check.reason}"
                    lines.append(line)
                return "\n".join(lines) or None
            ref = current.resume_of
            if ref is None:
                return None
            try:
                current = self.index.load(ref.ticket, ref.seq)
            except (OSError, ValueError):
                return None
        return None

    async def one_more_round(self, number: int) -> dict[str, Any]:
        """Whether a failed `retries_exhausted` run can go one more round (an open PR), and the findings left."""
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        none: dict[str, Any] = {"available": False, "pr": None, "note": ""}
        if latest.status != "failed" or latest.error is None or latest.error.reason != "retries_exhausted":
            return none
        pr_run = latest if latest.pr is not None else self._run_with_pr(number)
        hub = self.ports.github
        if pr_run is None or hub is None or self.index.active_review(number) is not None:
            return none
        branch = pr_run.branch or latest.branch or issue_branch(number)
        try:
            pr = await asyncio.to_thread(hub.find_pr, branch)
        except Exception as exc:  # noqa: BLE001
            log.info("one more round for #%s: could not check the pull request: %s", number, exc)
            return none
        if pr is None or pr.state != "open":
            return none
        return {"available": True, "pr": pr.number, "note": self._remaining_findings(latest) or ""}

    async def send_back(
        self, number: int, note: str, model: str | None = None, effort: str | None = None,
    ) -> RunSummary:
        """Send a finished run back to the Coder: a `feedback` run on the same branch and PR (nothing is reset or closed)
        that carries the owner's `note` (and the failed merge stage's text). Raises LookupError (no runs), MoveRefused
        (`no_finished_run`, `run_active`, `merge_running`, `pr_not_open`) or WorkflowInactive."""
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        if is_active(latest.status) or self.index.active_review(number) is not None:
            raise MoveRefused("run_active", f"#{number} has a run in progress; wait for it to finish")
        if self.merge_stage_active(number):
            raise MoveRefused("merge_running", f"The merge stage of #{number} is running; wait for it to finish")
        if latest.kind in ("explore", "verify") or not (latest.status == "succeeded" or is_failed_or_cancelled(latest.status)):
            raise MoveRefused(
                "no_finished_run", f"#{number} has no finished run with a pull request to send back",
            )
        pr_run = latest if latest.pr is not None else self._run_with_pr(number)
        if pr_run is None:
            raise MoveRefused(
                "no_finished_run", f"#{number} has no finished run with a pull request to send back",
            )
        hub = self.ports.github
        if hub is None:
            raise MoveRefused("no_finished_run", "There is no GitHub repo to send the pull request back on")
        branch = pr_run.branch or latest.branch or integration.final_branch(self.engine, number) or issue_branch(number)
        try:
            pr = await asyncio.to_thread(hub.find_pr, branch)
        except Exception as exc:  # noqa: BLE001
            raise MoveRefused("pr_not_open", f"Could not check the pull request of #{number}: {exc}") from exc
        if pr is None or pr.state != "open":
            raise MoveRefused("pr_not_open", f"The pull request of #{number} is not open (merged or closed)")
        workflow_id = latest.workflow_id or pr_run.workflow_id
        if not workflow_id:
            raise MoveRefused("no_finished_run", f"The latest run of #{number} has no workflow")
        self.load_active(workflow_id)  # WorkflowNotFound / WorkflowInactive
        if self._external is not None:
            write_request(
                self.paths, "send_back", number=number,
                payload=origin.with_origin({"note": note, "model": model, "effort": effort}),
            )
            queued = latest.model_copy(update={
                "seq": self.paths.next_seq(str(number)), "kind": "feedback", "status": "queued", "error": None, "steps": [],
            })
            return summarize(queued)
        failure_text = self._merge_failure_text(number)
        left = self._remaining_findings(latest) if latest.error and latest.error.reason == "retries_exhausted" else None
        viewer = await asyncio.to_thread(hub.repo)
        feedback = FeedbackRef(
            kind="sendback", pr_number=pr.number, review_id=0, reviewer=viewer.viewer_login or "owner",
            submitted_at=now_iso(), note=note, failure_text=failure_text,
            findings_text=left if left and left not in note else None,
        )
        async with self.issue_guard(number):
            issue = await self._fresh_issue(number)
            # Re-check with no await before create_run: the awaits above let a second submit get this far.
            current = self.index.latest_for_issue(number)
            if (current is None or is_active(current.status) or self.index.active_review(number) is not None
                    or current.seq != latest.seq):
                raise MoveRefused("run_active", f"#{number} has a run in progress; wait for it to finish")
            if self.merge_stage_active(number):
                raise MoveRefused("merge_running", f"The merge stage of #{number} is running; wait for it to finish")
            self._apply_owner_model(number, model, effort)  # after the refusals: a refused send-back leaves no override
            record = self.create_run(
                "feedback", str(number), issue, workflow_id=workflow_id, feedback=feedback, started_action="send_back",
            )
            with Session(self.engine) as s:
                row = s.get(IssueRow, number)
                claimed = row is None or row.workflow_id == workflow_id
            if not claimed:
                self._set_claim(number, workflow_id)
        body = "<!-- mifal:send-back -->\nSent back to the Coder: " + note.replace("<!--", "<! --")
        try:
            await asyncio.to_thread(hub.create_comment, pr.number, body)
        except Exception as exc:  # noqa: BLE001 - the run exists; the PR just misses the explanation
            log.warning("could not post the send-back note on PR #%s: %s", pr.number, exc)
        return summarize(record)

    async def _fresh_issue(self, number: int) -> GhIssueDetail:
        gh = self.ports.github
        if gh is not None:
            try:
                return await asyncio.to_thread(gh.get_issue, number)
            except Exception as exc:
                log.info("could not refresh issue #%s: %s", number, exc)
        return GhIssueDetail.model_validate_json(self.paths.issue_json(str(number)).read_text(encoding="utf-8"))

    async def start_explore(self, mode: Literal["full", "verify"] = "full") -> RunSummary:
        """Queue an explore run (`verify`: only update how the repo runs). An active explore run is returned as is."""
        active = next((r for r in self.index.active() if r.kind == "explore"), None)
        if active is not None:
            return summarize(active)
        if self._external is not None:
            write_request(self.paths, "explore", payload={"mode": mode})
            seq = self.paths.next_seq(EXPLORE_TICKET)
            return RunSummary(
                ticket=EXPLORE_TICKET, seq=seq, kind="explore", status="queued", workflow_id=None, issue=None,
                created_at=now_iso(), started_at=None, finished_at=None, duration_ms=None, cost_usd=0.0,
                error=None, pr=None,
            )
        return summarize(self.create_run("explore", EXPLORE_TICKET, explore_mode=mode))

    async def maybe_reverify(self, git_fetched: bool = False) -> RunSummary | None:
        """Start a `verify` explore run when the setup files changed on the base branch since the profile was verified
        (docs/repo-knowledge.md §2). Never without a profile; never while an explore run is queued or running.
        `git_fetched`: the caller just fetched the base branch (else this fetches it)."""
        if self._external is not None or not self._started:
            return None
        try:
            prof = repo_profile.load_profile(self.project)
            git = self.ports.git
            if prof is None or git is None or any(r.kind == "explore" for r in self.index.active()):
                return None
            if not prof.setup_fingerprint:  # bootstrapped, never verified: only a manual Re-verify runs it
                return None
            base = load_settings(self.project).base_branch
            if base is None:
                gh = self.ports.github
                base = (await asyncio.to_thread(gh.repo)).default_branch if gh is not None else "main"
            if not git_fetched:
                async with self.git("re-verify check"):
                    await asyncio.to_thread(git.fetch, base)
            if prof.parts:  # #1488: a part that appeared or went away on the base: its checks follow (files only)
                try:
                    head = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                    if head != prof.parts_sha:
                        self.request_parts_sync()
                except Exception as exc:  # noqa: BLE001
                    log.info("parts check failed: %s", exc)
            now = await asyncio.to_thread(
                repo_profile.setup_fingerprint, git, f"origin/{base}", repo_profile.setup_globs(prof)
            )
            if now == prof.setup_fingerprint:
                return None
            if await asyncio.to_thread(
                repo_profile.setup_change_is_ci_only, git, prof.base_sha, f"origin/{base}", repo_profile.setup_globs(prof)
            ):  # #404: CI flags or lockfile versions only: record it, no run
                repo_profile.save_profile(self.project, prof.model_copy(update={
                    "setup_fingerprint": now, "setup_note": repo_profile.CI_ONLY_NOTE, "setup_note_at": now_iso(),
                }))
                self.bus.profile()
                log.info("setup files changed on %s (CI flags or lockfiles only): no re-verify needed", base)
                return None
            if not self._claim_reverify(now):
                return None
            log.info("setup files changed on %s: re-verifying how the repo runs", base)
            return await self.start_explore("verify")
        except Exception as exc:  # noqa: BLE001 - best effort; the next run start or sync tries again
            log.info("re-verify check failed: %s", exc)
            return None

    async def maybe_brain(self) -> list[str]:
        """Brain upkeep (docs/brain.md §7): re-generate how-to-run.md and lint when the setup fingerprint changed, a
        daily sweep for session notes waiting for this repo, a weekly lint. De-duplicated by `brain.claim`.
        Returns what it started."""
        if self._external is not None or not self._started:
            return []
        from .. import brain, brain_recheck
        from . import brain_judge, challenger_brain
        from . import librarian

        started: list[str] = []
        try:
            env = self._exec_env()
            marker = self.paths.root / BRAIN_MARKER
            if challenges.enabled() and brain.claim(marker, "challenger-effects:daily", BRAIN_SWEEP_S):
                try:  # did the applied changes help? (#1219) A plain function: it needs no vault and no model
                    await asyncio.to_thread(self._sweep_effects, datetime.now(timezone.utc))
                except Exception as exc:  # noqa: BLE001 - logged; the upkeep goes on
                    log.warning("challenger effects sweep failed: %s", exc)
            repo = await asyncio.to_thread(librarian.repo_name, env)
            if repo is None:
                await self._fact_checks_due()
                return []
            vault = librarian.vault_of(env)
            prof = repo_profile.load_profile(self.project)
            # a repo whose brain holds no merged note yet has nothing to lint
            has_notes = await asyncio.to_thread(vault.has_notes, repo)
            if prof is not None and prof.setup_fingerprint:
                changed = await asyncio.to_thread(vault.sync_how_to_run, repo, prof)
                if changed and has_notes and brain.claim(marker, f"fingerprint:{prof.setup_fingerprint}", 10 * 365 * 86400):
                    if librarian.schedule(env, repo, "lint"):
                        started.append("lint:setup")
            if has_notes and brain.claim(marker, "lint:weekly", BRAIN_LINT_S) and librarian.schedule(env, repo, "lint"):
                started.append("lint:weekly")
            if brain.claim(marker, "sweep:daily", BRAIN_SWEEP_S):
                waiting = await asyncio.to_thread(vault.waiting, repo, ("session",))
                if waiting and librarian.schedule(env, repo, "ingest"):
                    started.append("sweep")
            if has_notes:  # re-check queue (docs/brain.md §13): the pass limits itself to one run an hour
                try:
                    await asyncio.to_thread(brain_recheck.queue_no_evidence, self.engine, vault, repo)
                    # a note judged before the pass could read the repo gets one more look (once: it changes nothing twice)
                    await asyncio.to_thread(brain_recheck.requeue_blind, self.engine, vault, repo)
                    # the measured triggers get their own daily slot: the re-check pass that used to queue them only
                    # starts once the queue already holds a note, so a quiet repo never queued the first one
                    # (behind the toggle mifal-1204-challenger: off, nothing new runs)
                    if challenges.enabled() and brain.claim(marker, "measured:daily", BRAIN_SWEEP_S):
                        await asyncio.to_thread(librarian.queue_measured, env, vault, repo)
                    if challenges.enabled() and brain.claim(marker, "challenger-brain:daily", BRAIN_SWEEP_S):
                        try:  # an optional feature must not stop the librarian upkeep below
                            await asyncio.to_thread(
                                challenger_brain.run, self.engine, self.paths, vault, repo, datetime.now(timezone.utc))
                        except Exception as exc:  # noqa: BLE001 - logged; the upkeep goes on
                            log.warning("challenger brain pass failed: %s", exc)
                    if await asyncio.to_thread(brain_recheck.open_note_ids, self.engine) and librarian.schedule(env, repo, "recheck"):
                        started.append("recheck")
                    if brain.claim(marker, "unused:daily", BRAIN_SWEEP_S) and librarian.schedule(env, repo, "unused"):
                        started.append("unused")
                    if (
                        getattr(getattr(env, "settings", None), "brain_approval", "") == "auto"  # notes without a verdict go to the judge
                        and await asyncio.to_thread(brain_judge.unjudged, vault, repo)
                        and brain.claim(marker, f"judge:{repo}", brain_judge.JUDGE_INTERVAL_S)
                        and librarian.schedule(env, repo, "judge")
                    ):
                        started.append("judge")
                except Exception as exc:  # noqa: BLE001 - the upkeep above is done; the next call tries again
                    log.info("brain re-check scheduling failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - best effort; the next profile check tries again
            log.info("brain upkeep failed: %s", exc)
        due = getattr(self, "_fact_checks_due", None)  # a stand-in runtime in a test may not have it
        if due is not None:
            await due()
        return started

    async def _fact_checks_due(self) -> None:
        """The Challenger's fact checks (#1216): the weekly pass and the checks a merge queued. Off with the toggle."""
        from .. import challenges, fact_checks

        git = self.ports.git
        if git is None or not challenges.enabled(self.project.home):
            return
        try:
            base = await asyncio.to_thread(fact_checks.resolve_base, self.project, self.ports.github)
            ran = await asyncio.to_thread(
                fact_checks.run_due, self.engine, git, self.paths, base, datetime.now(timezone.utc), home=self.project.home,
                hold=fact_checks.hold_from_thread(self._git_lock, asyncio.get_running_loop()),
            )
            if ran:
                log.info("fact checks run: %s", ran)
        except Exception as exc:  # noqa: BLE001 - best effort; the next upkeep pass tries again
            log.info("fact checks failed: %s", exc)
        try:  # the follow-through of #1218: a fix ticket's merge settles its note and card once its check has run
            await asyncio.to_thread(self._settle_followthroughs)
        except Exception as exc:  # noqa: BLE001 - best effort; the next upkeep pass tries again
            log.info("follow-through failed: %s", exc)

    def _settle_followthroughs(self) -> None:
        from .. import challenger_followthrough
        from . import librarian

        env = self._exec_env()
        repo = librarian.repo_name(env)
        if not repo:
            return
        vault = librarian.vault_of(env)
        if not vault.path.is_dir():
            return
        settled = challenger_followthrough.settle(
            self.engine, self.paths, vault, repo, self.project.home, datetime.now(timezone.utc),
        )
        if settled:
            log.info("follow-through settled: %s", settled)

    def _sweep_effects(self, now: datetime) -> list[int]:
        """Settle the applied Challenger changes whose window ended (#1219): the same numbers as the dashboard."""
        from types import SimpleNamespace

        from .. import challenge_effects

        ctx = SimpleNamespace(project=self.project, engine=self.engine)
        return challenge_effects.sweep(
            self.engine, lambda metric, kind, lo, hi: challenge_effects.measure(ctx, metric, kind, lo, hi), now)

    def _exec_env(self) -> ExecEnv:
        return ExecEnv(
            project=self.project, engine=self.engine, bus=self.bus, ports=self.ports, index=self.index,
            settings=load_settings(self.project), is_paused=self.is_paused,
            comment_debounce_s=self.comment_debounce_s, watch_interval_s=self.watch_interval_s,
            issue_check_s=self.issue_check_s, stagger_timeout_s=self.stagger_timeout_s, issue_clock=self.issue_clock, git_lock=self._git_lock, git_hold=self.git, baseline=self.baseline, reverify=self.maybe_reverify, parts_sync=self.request_parts_sync,
            background=self._background, notify=self._notify_verify, group=self.deploy_group,
            recover=self.recovery.on_failure, usage_limit=self.usage_limit,
            flake_tickets=self.open_flake_tickets, base_red=self.report_base_red, checking_runs=self.checking_runs,
            step_clock=self.step_clock, update_waiting=lambda: self.update_waiting,
        )

    def _claim_reverify(self, target: str) -> bool:
        """True (and recorded) unless an automatic re-verify for these same setup files started in the last
        REVERIFY_RETRY_S. A manual Re-verify (`start_explore`) is never limited."""
        marker = self.paths.root / REVERIFY_MARKER
        try:
            last = json.loads(marker.read_text(encoding="utf-8"))
            if last.get("target") == target and time.time() - float(last.get("at", 0)) < REVERIFY_RETRY_S:
                return False
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            atomic_write(marker, json.dumps({"target": target, "at": time.time()}))
        except OSError as exc:  # without the marker the in-flight explore run still de-duplicates
            log.info("could not record the re-verify: %s", exc)
        return True

    # ---- moving issues (docs/workflows.md §4) ----------------------------------------------

    async def move_issue(self, number: int, req: MoveIssueRequest, *, automatic: bool = False) -> str | None:
        """`to: ready` claims the issue for `req.workflow` and queues a run on its active version; `to: backlog` with a
        workflow keeps it on that board's Backlog (cancels the active or queued run, queues none; an umbrella with
        `hold_sub_tickets` holds its open sub-tickets the same way); `to: triage` (or backlog without a workflow)
        returns it to the Triage page (cancels the active run, removes trigger/failed/claim labels, clears the claim).

        Returns the workflow whose board shows the result: the target workflow, or the previous owner after a return
        (None when it had none). Raises `GitHubNotConfigured`, `WorkflowNotFound`, `WorkflowInactive`,
        `IssueClaimedElsewhere`, ValueError (ready without a workflow)."""
        gh = self.ports.github
        if gh is None:
            raise GitHubNotConfigured()
        async with self.issue_guard(number):  # a sync pass in flight must not re-derive a claim from stale labels
            if req.to == "triage" or (req.to == "backlog" and not req.workflow):
                return await self._return_to_backlog(gh, number)
            if req.to == "backlog":  # Backlog keeps the board: the claim_issue semantics
                assert req.workflow is not None
                self.load_active(req.workflow)  # WorkflowNotFound / WorkflowInactive
                if req.hold_sub_tickets and umbrella_mod.is_umbrella_issue(self, number):
                    await self._hold_sub_tickets(gh, number, req.workflow)
                await self._claim_locked(gh, number, req.workflow)
                self.bus.board()
                return req.workflow
            if req.to == "merge":
                return await self._move_in_merge_line(number, req)
            if not req.workflow:
                raise ValueError("Moving an issue to Ready needs a workflow")
            workflow_id = req.workflow
            meta, version = self.load_active(workflow_id)  # WorkflowNotFound / WorkflowInactive
            owner = self._owner_of(number)
            if owner is not None and owner != workflow_id:
                raise IssueClaimedElsewhere(owner)
            is_umbrella = umbrella_mod.is_umbrella_issue(self, number)
            if not (automatic and is_umbrella):  # a sync pass starts an umbrella's sub-tickets one by one (`auto_author_ok`)
                await self.author_gate(await self._start_numbers(gh, number), req.ok_texts)  # before any change on GitHub or here
            if meta.type == net_intake.NET_WORKFLOW_TYPE:  # a move onto the Safety net board starts the net (#697)
                try:
                    await net_intake.start_for_issue(self, gh, number)
                except NetError as exc:
                    raise ValueError(f"A safety net is already running (#{exc.extra.get('issue')}), so #{number} cannot start another") from exc
            trigger = trigger_label(version.graph)
            detail = await asyncio.to_thread(gh.get_issue, number)
            if not umbrella_mod.is_umbrella_issue(self, number):
                self._check_move(number, req)  # raises MoveRefused before any label or run changes
            on_github = claimed_workflow(detail.labels)
            if on_github and on_github != workflow_id and self.store.exists(on_github):
                raise IssueClaimedElsewhere(on_github)
            if self._external is None and self._active_run(number) is None and not umbrella_mod.is_umbrella_issue(self, number):
                latest = self.index.latest_for_issue(number)
                if latest is not None and is_finished(latest.status):
                    await self._replace_guard(number, req.confirm_replace or req.keep_pr)  # raises before any label changes
            if umbrella_mod.is_umbrella_issue(self, number):  # an umbrella never runs: it queues its sub-tickets
                started = await umbrella_mod.start(self, gh, number, workflow_id, trigger, automatic=automatic)
                self._move_notices[number] = started.notice()
                self.bus.board()
                return workflow_id
            node = load_settings(self.project).node_name
            if node:  # several nodes share the repo: take the issue first (a manual move ignores the allowed list)
                if not await asyncio.to_thread(claim_node_issue, gh, number, node):
                    raise IssueClaimedByNode(claimed_node(detail.labels) or "another node")
                detail = await asyncio.to_thread(gh.get_issue, number)
            await asyncio.to_thread(gh.add_labels, number, [trigger, claim_label(workflow_id)])
            self._place_in_ready(detail, trigger, req.before, workflow_id)
            if self._external is None and self._active_run(number) is None:
                latest = self.index.latest_for_issue(number)
                reset = latest is not None and is_finished(latest.status)
                self.create_run(
                    "issue", str(number), detail, workflow_id=workflow_id, reset=reset, replace_ok=req.confirm_replace,
                )
        self.bus.board()
        return workflow_id

    async def _start_numbers(self, gh: Any, number: int) -> list[int]:
        """The tickets a move to Ready starts: the ticket, or the open sub-tickets of an umbrella."""
        if not umbrella_mod.is_umbrella_issue(self, number):
            return [number]
        subs = await asyncio.to_thread(gh.list_sub_issues, number)
        return [sub.number for sub in subs if sub.state == "open"]

    async def auto_author_ok(self, detail: Any) -> bool:
        """The start label (or a sync pass) of another author's ticket does not start it by itself (docs/security.md): it
        waits for the owner's OK in mifal (the card and the Inbox say so). Authors in `auto_take_authors` start as before,
        and their text is stored now. A ticket with an OK, and the owner's own, pass."""
        viewer = await asyncio.to_thread(ticket_ok.cached_viewer, self)
        if not ticket_ok.is_other_author(detail.author, viewer):
            return True
        if await asyncio.to_thread(ticket_ok.get, self.engine, detail.number) is not None:
            return True  # an OK exists: the run reads that text, and a change asks the owner (`text_changed`)
        allowed = list(load_settings(self.project).auto_take_authors)
        if allowed and may_auto_take(detail.author, allowed):
            await asyncio.to_thread(ticket_ok.store, self.engine, detail, f"auto_take:{detail.author}")
            return True
        log.info("#%s was written by @%s: it waits for the owner's OK", detail.number, detail.author)
        return False

    async def author_gate(self, numbers: list[int], ok_texts: dict[str, str] | None = None) -> None:
        """Another author's ticket needs the owner's OK for its current text before it starts (docs/security.md). Raises
        `MoveRefused("author_confirm", tickets=[...])` for the tickets that have none; the caller repeats with `ok_texts`
        (ticket number -> the `text_sha` it was shown). A text that changed since is asked again. Stores the OK of the
        rest. Nothing on GitHub or in the board changes here. The owner's own tickets are not asked."""
        gh = self.ports.github
        if gh is None or not numbers:
            return
        viewer = await asyncio.to_thread(ticket_ok.cached_viewer, self)
        ask: list[Any] = []
        accept: list[Any] = []
        for n in numbers:
            issue = await asyncio.to_thread(gh.get_issue, n)
            if not ticket_ok.needs_ok(self.engine, issue, viewer):
                continue
            shown = (ok_texts or {}).get(str(n))
            (accept if shown == ticket_ok.text_sha(issue.title, issue.body) else ask).append(issue)
        if ask:
            raise MoveRefused(
                "author_confirm", "Written by " + ", ".join(f"@{i.author}" for i in ask) + ", not you. Read it, then confirm to start it.",
                tickets=[ticket_ok.facts(i, viewer) for i in ask],
            )
        for issue in accept:
            ticket_ok.store(self.engine, issue)
            log.info("#%s: the owner said OK to the text written by @%s", issue.number, issue.author)

    async def _move_in_merge_line(self, number: int, req: MoveIssueRequest) -> str | None:
        """`to: merge`: a reorder inside the merge line (docs/merge-stage.md). Raises `MoveRefused` (`in_turn`,
        `above_turn`, `above_base`, `below_stacked`, `stale`)."""
        from .. import merge_manager

        if not merge_manager.enabled(self.project):
            raise MoveRefused("merge_off", merge_manager.OFF_MESSAGE)
        try:
            await asyncio.to_thread(merge_manager.line_move, self.engine, self, number, req.before)
        except merge_manager.LineMoveRefused as exc:
            raise MoveRefused(exc.code, str(exc)) from exc
        self.bus.board()
        return req.workflow or self._owner_of(number)

    async def _replace_guard(self, number: int, confirm: bool) -> None:
        """A start that resets the branch while a PR is open on it needs the person's confirm (`replaces_pr`, 409).
        A lookup that fails does not block here: the run start itself never resets when it cannot tell."""
        hub = self.ports.github
        if hub is None or confirm:
            return
        try:
            pr = await asyncio.to_thread(hub.find_pr, issue_branch(number))
        except Exception as exc:  # noqa: BLE001 - the executor's guard is the safety net
            log.info("could not look up the PR of #%s: %s", number, exc)
            return
        if pr is not None and pr.state == "open":
            raise MoveRefused(
                "replaces_pr", f"This replaces the work on PR #{pr.number}", **await self._replace_facts(number, pr),
            )

    async def _replace_facts(self, number: int, pr: Any) -> dict[str, Any]:
        """The facts the dialog shows (runtime/replace_facts.py); each lookup that fails leaves its fact out."""
        checks = None
        if pr.head_sha:
            try:
                checks = await asyncio.to_thread(self.ports.github.list_checks, pr.head_sha)
            except Exception as exc:  # noqa: BLE001 - a missing fact is left out
                log.info("could not read the checks of PR #%s: %s", pr.number, exc)
        rec = self.index.latest_for_issue(number)
        return replace_facts.build(rec, pr, checks, self.index.fresh_run_estimate(str(number)))

    def _refuse_step(self, number: int) -> None:
        """#1582: a given ticket that is a step of a lane never runs by itself: the lane's ticket builds it. Raises
        `MoveRefused("in_lane")` before any label or run changes."""
        step = lane_units.step_in(self.engine, number)
        if step is not None:
            raise MoveRefused("in_lane", lane_units.refusal(number, step))

    def _check_move(self, number: int, req: MoveIssueRequest) -> None:
        """The run state decides a move to Ready (docs/workflows.md §4), never the labels or the client. Raises
        `MoveRefused`: `run_active` (a run is running, waiting or interrupted), `not_in_ready` (a reorder of a card
        that is not queued), `not_failed` (a retry of a card whose latest run did not fail)."""
        self._refuse_step(number)
        latest = self.index.latest_for_issue(number)
        status = latest.status if latest is not None else None
        queued = latest is not None and latest.kind == "issue" and status == "queued"
        expect_col = req.expect.column if req.expect is not None else None
        if is_active(status) and not queued:
            raise MoveRefused(
                "run_active", f"#{number} is {status}. It goes back to Ready on its own if it fails.",
            )
        waiting_ok = latest is None and ticket_ok.get(self.engine, number) is not None  # a start label that waited for the OK, just given
        if expect_col == "ready" and not queued and not waiting_ok:
            raise MoveRefused("not_in_ready", f"#{number} is not queued in Ready.")
        if expect_col == "failed" and not is_failed_or_cancelled(status):
            raise MoveRefused("not_failed", f"#{number} has no failed run to retry.")

    async def _return_to_backlog(self, gh: Any, number: int) -> str | None:
        owner = self._owner_of(number)
        if self._active_run(number) is not None:
            await self.cancel_issue(number)
        detail = await asyncio.to_thread(gh.get_issue, number)
        on_github = claimed_workflow(detail.labels)
        previous = owner or (on_github if on_github and self.store.exists(on_github) else None)
        remove = [DEFAULT_TRIGGER, FAILED, *self._known_triggers(previous)]
        remove += [x for x in detail.labels if x.startswith("mifal:wf:")]
        remove = list(dict.fromkeys(remove))
        await asyncio.to_thread(gh.remove_labels, number, remove)
        node = load_settings(self.project).node_name
        if node:  # back to Backlog ends every node's claim (this is also how a dead node's claim is released)
            await asyncio.to_thread(release_issue, gh, number, node, detail.labels)
            remove += [x for x in detail.labels if x.startswith(NODE_PREFIX)]
        self._set_claim(number, None, remove=remove, ready=False)
        from .. import triage  # it imports this package's ports

        triage.reopen(self, number)  # no board now: back on the Triage page
        self.bus.board()
        return previous

    def _known_triggers(self, workflow_id: str | None) -> list[str]:
        """Trigger labels to clear when an issue leaves workflow `workflow_id` (its active start label, if any); an
        unclaimed issue (None) clears every active workflow's trigger so it is not routed again."""
        if workflow_id is None:
            return [trigger_label(v.graph) for _, v in self.active_graphs().values()]
        try:
            return [trigger_label(self.load_active(workflow_id)[1].graph)]
        except (WorkflowNotFound, WorkflowInactive):
            return []

    def _settle_triage(self, number: int, board: str | None, source: str) -> None:
        """A decision outside the Triage page settles the ticket's triage row (docs/triage.md). Never raises."""
        from .. import triage  # it imports this package's ports

        triage.settle(self, number, board, source)

    async def claim_issue(self, number: int, workflow_id: str) -> None:
        """Move the issue to `workflow_id`'s Backlog: cancel its active run, swap the claim label, no run is queued.
        Raises `GitHubNotConfigured`, `WorkflowNotFound`, `WorkflowInactive`."""
        gh = self.ports.github
        if gh is None:
            raise GitHubNotConfigured()
        self.load_active(workflow_id)
        async with self.issue_guard(number):
            await self._claim_locked(gh, number, workflow_id)
        self.bus.board()

    async def _hold_sub_tickets(self, gh: Any, number: int, workflow_id: str) -> None:
        """Umbrella to Backlog: move each open sub-ticket (not claimed by another workflow) to the board's Backlog.
        One failing sub-ticket does not stop the others."""
        subs = await asyncio.to_thread(gh.list_sub_issues, number)
        for sub in subs:
            if sub.state != "open":
                continue
            owner = self._owner_of(sub.number)
            if owner is not None and owner != workflow_id:
                continue  # claimed by another workflow
            try:
                async with self.issue_guard(sub.number):
                    await self._claim_locked(gh, sub.number, workflow_id)
            except Exception as exc:  # noqa: BLE001 - one sub-ticket must not stop the others
                log.warning("could not hold #%s of umbrella #%s: %s", sub.number, number, exc)

    async def _claim_locked(self, gh: Any, number: int, workflow_id: str) -> None:
        """The body of `claim_issue`; the caller holds the issue guard."""
        owner = self._owner_of(number)
        if self._active_run(number) is not None:
            await self.cancel_issue(number)
        detail = await asyncio.to_thread(gh.get_issue, number)
        old = [x for x in detail.labels if x.startswith("mifal:wf:") and x != claim_label(workflow_id)]
        remove = list(dict.fromkeys([DEFAULT_TRIGGER, FAILED, *self._known_triggers(owner), *old]))
        await asyncio.to_thread(gh.remove_labels, number, remove)
        await asyncio.to_thread(gh.add_labels, number, [claim_label(workflow_id)])
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
            if row is None:
                row = IssueRow(number=number)
                apply_issue(row, detail)
            if row.tracking:  # a held umbrella is no longer Tracking
                row.tracking = False
            s.add(row)
            s.commit()
        self._set_claim(number, workflow_id, remove=remove, add=[claim_label(workflow_id)], ready=False)
        self._settle_triage(number, workflow_id, "board")

    def _place_in_ready(
        self, detail: GhIssueDetail, trigger: str, before: int | None, workflow_id: str | None = None
    ) -> None:
        """Mark the issue Ready and give it a `queue_pos` before issue `before` (None = end of the queue)."""
        queued_tickets = {int(r.ticket) for r in self.index.active() if r.kind == "issue" and r.status == "queued"}
        with Session(self.engine) as s:
            row = s.get(IssueRow, detail.number) or IssueRow(number=detail.number)
            apply_issue(row, detail)
            row.workflow_id = workflow_id
            row.needs_workflow = False
            labels = json.loads(row.labels_json)
            extra = [x for x in (trigger, claim_label(workflow_id) if workflow_id else None) if x and x not in labels]
            if extra:
                row.labels_json = json.dumps([*labels, *extra])
            row.ready_since = row.ready_since or utcnow()
            s.add(row)
            s.flush()
            ready = [
                r for r in s.exec(select(IssueRow)).all()
                if r.number != detail.number and (r.ready_since is not None or r.number in queued_tickets)
            ]
            ready.sort(key=lambda r: (
                r.low_priority, r.queue_pos if r.queue_pos is not None else _FAR,
                r.ready_since.timestamp() if r.ready_since else _FAR, r.number,
            ))
            for i, r in enumerate(ready, start=1):  # normalise so neighbours have distinct integer positions
                r.queue_pos = float(i)
                s.add(r)
            target = next((r.queue_pos for r in ready if r.number == before), None)
            row.queue_pos = target - 0.5 if target is not None else float(len(ready) + 1)
            s.add(row)
            s.commit()
        if workflow_id:
            self._settle_triage(detail.number, workflow_id, "board")

    # ---- phase 5: User review (docs/research-review.md §5) ----------------------------------------------

    def _waiting_run(self, number: int, only: str | None = None) -> tuple[RunRecord, Any]:
        """The issue's latest run and its waiting step, or `NotWaiting`. `only`: the waiting step to answer (#1405: with
        parallel branches several reviews wait)."""
        latest = self.index.latest_for_issue(number)
        if latest is None or latest.status != "waiting":
            raise NotWaiting(number)
        if only is not None:
            step = next((s for s in latest.steps if s.id == only and s.status == "waiting" and s.review is not None), None)
            if step is None:
                raise NotWaiting(number)
            return latest, step
        step = next(
            (s for s in latest.steps if s.id == latest.waiting_step and s.status == "waiting" and s.review is not None),
            None,
        ) or next((s for s in latest.steps if s.status == "waiting" and s.review is not None), None)
        if step is None:
            raise NotWaiting(number)
        return latest, step

    def _write_review(self, record: RunRecord, step: Any) -> None:
        save_step(self.paths, record, step.index)
        atomic_write(
            self.paths.step_dir(record.ticket, record.seq, step.id) / REVIEW_JSON,
            project_redactor(self.project).text(step.review.model_dump_json(indent=1)),
        )

    async def answer_review(
        self, number: int, req: AnswerReviewRequest, *, source: Literal["ui", "github", "manager"] = "ui",
        author: str | None = None, only_step: str | None = None,
    ) -> RunSummary:
        """Record the answer on the waiting step and queue the run to continue. `NotWaiting`; ValueError (empty)."""
        record, step = self._waiting_run(number, only_step)
        answers = [a.strip() for a in req.answers]
        note = req.note.strip()
        if step.review.kind == "text_changed" and source != "ui":  # only the owner, in mifal, decides which text a run reads
            raise PermissionError("only the owner in mifal decides which text of the ticket the run reads")
        if step.review.kind == "text_changed" and (len(answers) != 1 or answers[0] not in text_changed_mod.CHOICES):
            raise ValueError("Choose new, old or stop")  # a note or free text never picks which text the run reads
        if step.review.kind == "more_time":  # #1405: only a person in mifal gives a step more time
            if source != "ui":
                raise PermissionError("only a person gives a step more time")
            if not more_time_answer_ok(answers):
                raise ValueError("Choose 1 to 240 more minutes, or stop")
        only_ticket = step.review.kind == "questions" and bool(step.review.question_items) and all(
            ticket_questions.is_ticket_id(q.id) for q in step.review.question_items
        )  # #1128: leaving a question of the ticket empty skips it
        if not any(answers) and not note and step.review.kind not in ("environment", "web_access", "screenshots") and not req.web_choices and not only_ticket:  # environment: empty = "Retry"
            raise ValueError("Write an answer or a note")
        if (step.review.kind == "screenshots" and source != "github" and not note
                and spec_shots.screenshots_choice(answers[0] if answers else "") == "accept"):
            raise ValueError("Say why you accept it without screenshots")  # #1059: the waiver is logged with its why
        if (step.review.kind == "no_change" and source == "ui" and not note
                and no_change_mod.no_change_choice(answers[0] if answers else "") == "accept"):
            raise ValueError("Say why you accept the findings")  # #1243: the acceptance is logged with its why
        if self._external is not None:
            write_request(
                self.paths, "answer", number=number, payload=req.model_dump(), source=source, author=author
            )
            return summarize(record.model_copy(update={"status": "queued"}))
        if step.review.kind == "not_done":
            choice = self._not_done_pick(answers, source)
            if choice in ("wontfix", "backlog"):  # these end the run: no executor goes on
                return await self._end_not_done(number, choice, note)
        async with self.issue_guard(number):
            record, step = self._waiting_run(number, only_step)  # re-read: another answer may have won while we waited
            review = step.review
            if review.kind == "screenshots":
                choice = spec_shots.screenshots_choice(answers[0] if answers else "")
                answers = ["retry" if source == "github" else choice]  # accepting is never a GitHub reply
            if review.kind == "no_change":  # accepting or stopping is never a GitHub reply or the manager's
                answers = [no_change_mod.pick(answers[0] if answers else "", source)]
            if review.kind == "not_done":  # a GitHub reply is free text: map it to one of the choices
                answers = [self._not_done_pick(answers, source)]
            elif review.kind == "ticket_changed":  # a GitHub reply is free text: map it to one of the three choices
                choice, inferred = ticket_changed_choice_read(answers[0] if answers else "", note)
                answers, note = [choice], with_read_as(note, choice, inferred)
            elif review.kind == "overlap":  # drop / wait / go, the same way
                choice, inferred = overlap_choice_read(answers[0] if answers else "", note)
                answers, note = [choice], with_read_as(note, choice, inferred)
            if review.kind == "not_done" and answers == ["coder"] and (req.model or req.effort):
                self._apply_owner_model(number, req.model, req.effort)  # #1066: only the `coder` choice reads them
            if review.picks is not None and review.picks.state != "sent":  # #1473: a one-step answer is "not measured"
                blind_pick.mark_unmeasured(review, answers, source, now_iso())
            elif review.picks is not None and answers != blind_pick.answers(review):
                review.picks.measured = False  # #1570: a round left "sent" by a failed send, answered by hand with other words
            review.answers, review.note = answers, note
            if req.web_choices:  # #713: validated here so a stale screen is a 422, applied when the run goes on
                web_req.validate_choices(record, req.web_choices)
                review.web_choices = list(req.web_choices)
            review.answered_at, review.answer_source = now_iso(), source
            review.answered_by = author if source == "github" else None
            self._write_review(record, step)
            end_wait(record)
            record.status = "queued"
            save_record(self.paths, record)
            append_event(
                self.paths, record.ticket, record.seq, "review.answered",
                f"Answered {step.node_name}" + (
                    f" by @{author}" if review.answered_by else " by the manager" if source == "manager" else " in mifal"
                ),
                step=step.id, source=source,
            )
            self.index.upsert(record)
            self.bus.run(record.ticket, record.seq)
            self.bus.step(record.ticket, record.seq, step.id)
            self.bus.board()
        await asyncio.to_thread(file_decisions, self._exec_env(), record, step)  # the person's choice goes to the brain
        self._wake.set()
        return summarize(record)

    def picks_review(self, number: int) -> tuple[Any, Any]:
        """(run, step) of the waiting questions review that has an answer round (#1473). `NotWaiting`; LookupError: no round."""
        record, step = self._waiting_run(number)
        if step.review.picks is None:
            raise LookupError("this question has no answer round")
        return record, step

    @staticmethod
    def _apply_pick_op(review: Any, op: str, body: dict[str, Any], source: str, now: str) -> list[str] | None:
        """One write of an answer round on a loaded review. Returns the answers the run gets when the picks are settled."""
        send: list[str] | None = None
        rno = int(body.get("round", 0))
        pairs = [(str(p.get("question", "")), p.get("option"), p.get("text")) for p in body.get("picks") or []]
        if op in ("first", "final") and review.picks is not None and review.picks.state == "sent":
            # #1570: sent, but the run still waits (the answer never reached it): send the stored answers again
            send = blind_pick.resend(review, rno, pairs, now, first=op == "first")
        elif op == "first":
            if blind_pick.put_first(review, rno, pairs, now, source=source) == "send":
                send = blind_pick.answers(review)
        elif op == "reveal":
            blind_pick.reveal(review, rno, str(body.get("question", "")), body.get("reason"), now)
        elif op == "assistant":
            blind_pick.lock_assistant(review, rno, body.get("picks"), bool(body.get("no_pick")), now)
        elif op == "final":
            send = blind_pick.put_final(review, rno, pairs, now)
        elif op == "not-in-question":
            blind_pick.not_in_question(review, rno, str(body.get("question", "")))
        elif op == "ask-again":
            blind_pick.ask_again(review, rno, str(body.get("question", "")), str(body.get("fact", "")), now)
        else:
            raise ValueError(f"unknown picks step {op!r}")
        if review.note == "" and body.get("note"):
            review.note = str(body["note"]).strip()
        return send

    async def answer_picks(
        self, number: int, op: str, body: dict[str, Any], *, source: Literal["ui", "github", "manager", "telegram", "cli"] = "ui",
        at: str | None = None,
    ) -> StepReview:
        """One write of an answer round (#1473), under the issue's guard: `first`, `reveal`, `assistant`, `final`,
        `not-in-question`, `ask-again`. `blind_pick.PickError` for a stale or refused write (the first writer wins), NotWaiting.
        When the picks are settled the run gets exactly the final picks, through the one answer path. A round that is
        `sent` while the run still waits is sent again (#1570). Another process that runs the repo applies the write: it
        goes through a control request (`at` is the time that process stores). Returns the review."""
        if self._external is not None:
            return await self._answer_picks_external(number, op, body, source)
        async with self.issue_guard(number):
            record, step = self.picks_review(number)
            review = step.review
            send = self._apply_pick_op(review, op, body, source, at or now_iso())
            self._write_review(record, step)
            save_record(self.paths, record)
            self.index.upsert(record)
            self.bus.run(record.ticket, record.seq)
            self.bus.step(record.ticket, record.seq, step.id)
        if send is not None:
            await self.answer_review(number, AnswerReviewRequest(answers=send, note=review.note), source=source if source in ("ui", "github", "manager") else "ui")
        return review

    async def _answer_picks_external(self, number: int, op: str, body: dict[str, Any], source: str) -> StepReview:
        """`answer_picks` in a process that does not run the repo (#1570): the write is checked on a copy of the round (a
        stale or bad pick is refused at once), sent to the owner as a control request, and waited for up to
        `observer_apply_s`. The owner stays the only writer. At the limit with the request still queued, the expected round
        is returned (as the other answers do); a request taken but not applied is `not_applied`."""
        _, step = self.picks_review(number)
        review = step.review.model_copy(deep=True)
        at = now_iso()
        send = self._apply_pick_op(review, op, body, source, at)
        request = write_request(self.paths, "answer_picks", number=number, payload={"op": op, "body": body, "source": source, "at": at})
        queued = self.paths.requests_dir / f"{request.id}.json"
        expected = json.loads(project_redactor(self.project).text(review.picks.model_dump_json())) if review.picks is not None else None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.observer_apply_s
        while True:
            if self._picks_applied(number, step.id, expected, send is not None):
                return review
            if loop.time() >= deadline:
                break
            await asyncio.sleep(0.05)
        if queued.exists() or self._picks_applied(number, step.id, expected, send is not None):
            return review  # the owner has not read the request yet: it is sent, and the screen shows what it will be
        raise blind_pick.PickError(
            "not_applied", "error: the other mifal process did not apply the answer. next: reload the question and answer again",
        )

    def _picks_applied(self, number: int, step_id: str, expected: Any, sent: bool) -> bool:
        """Whether the owner process wrote the round: the step no longer waits, or (nothing was sent) its round is the expected one."""
        latest = self.index.latest_for_issue(number)
        step = next((s for s in (latest.steps if latest else []) if s.id == step_id), None)
        if latest is None or step is None or step.status != "waiting" or step.review is None:
            return True
        if sent:  # answer_review sets answered_at in the save that queues the run; the step leaves "waiting" only when it starts
            return bool(step.review.answered_at)
        if step.review.picks is None or expected is None:
            return False
        stored = json.loads(project_redactor(self.project).text(step.review.picks.model_dump_json()))
        return stored == expected

    def waiting_review_kind(self, number: int) -> str | None:
        """The kind of the User review the issue's run waits at (None: it waits at none)."""
        try:
            return self._waiting_run(number)[1].review.kind
        except NotWaiting:
            return None

    async def extend_step(
        self, number: int, choice: Literal["extend", "stop"], minutes: int | None = None, step_id: str | None = None,
        *, source: Literal["ui", "github", "manager"] = "ui",
    ) -> RunSummary:
        """#1405: a person gives a long step more time (`extend`, with `minutes`) or ends it (`stop`). A step that still runs
        and asked is answered at once; a run parked at a "More time" review is answered like any review. Never the manager
        or a GitHub reply (PermissionError). `NotWaiting` when no step asks; `TimeNotAllowed` when the cost limit is reached."""
        if source != "ui":
            raise PermissionError("only a person gives a step more time")
        if choice == "extend" and not minutes:
            raise ValueError("minutes is required to extend")
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError("Issue not found")
        if choice == "extend" and latest.cost_usd >= latest.limits.run_max_cost_usd:
            raise TimeNotAllowed(f"The run's cost limit of ${latest.limits.run_max_cost_usd:.2f} is reached")
        executor = self._executors.get((latest.ticket, latest.seq))
        if self._external is None and executor is not None and latest.status != "waiting":
            async with self.issue_guard(number):
                if not executor.answer_time(choice, minutes or 0, step_id):
                    raise NotWaiting(number)
            return summarize(executor.record)
        waiting = [s for s in latest.steps if s.status == "waiting" and s.review is not None and s.review.kind == "more_time"]
        if latest.status != "waiting" or not waiting:
            raise NotWaiting(number)
        picked = [s for s in waiting if step_id is None or s.review.source_step == step_id]  # type: ignore[union-attr]
        if not picked:
            raise NotWaiting(number)
        answer = f"extend:{minutes}" if choice == "extend" else "stop"
        return await self.answer_review(number, AnswerReviewRequest(answers=[answer]), only_step=picked[0].id)

    async def answer_web_access(self, number: int, answers: list[WebChoice]) -> RunSummary:
        """#713: answer the open web access requests of the issue's run. A run whose agent step holds a call goes on at
        once (same session); a run parked on a "Web access" step queues to resume. `NotWaiting` when nothing is open."""
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError("Issue not found")
        if not any(q.status == "open" for q in latest.web_requests):
            raise NotWaiting(number)
        if self._external is not None:
            raise NotWaiting(number)  # a CLI run has no live hold to answer from here
        executor = self._executors.get((latest.ticket, latest.seq))
        if executor is not None and latest.status != "waiting":
            async with self.issue_guard(number):
                web_req.validate_choices(executor.record, answers)
                executor.answer_web(answers)
            return summarize(executor.record)
        if latest.status == "waiting" and any(
            s.status == "waiting" and s.review is not None and s.review.kind == "web_access" for s in latest.steps
        ):
            return await self.answer_review(number, AnswerReviewRequest(web_choices=answers))
        raise NotWaiting(number)

    async def close_review(self, number: int, req: CloseReviewRequest) -> RunSummary:
        """"Close: nothing to do": end the waiting run as succeeded without a PR and close the GitHub issue."""
        record, step = self._waiting_run(number)
        if self._external is not None:
            write_request(self.paths, "close_review", number=number, payload=req.model_dump())
            return summarize(record.model_copy(update={"status": "succeeded"}))
        return await self._end_waiting_run(number, req.note.strip() or "Closed from mifal: nothing to do", None)

    @staticmethod
    def _not_done_pick(answers: list[str], source: str) -> str:
        """The choice of a "not done" answer. Merging or closing comes only from the mifal UI: a GitHub reply (anyone
        can write one) or the manager can only send the run back to the Coder, with the text as the note."""
        choice = not_done_choice(answers[0] if answers else "")
        return choice if source == "ui" or choice in ("coder", "planner") else "coder"

    async def _end_not_done(self, number: int, choice: str, note: str) -> RunSummary:
        """The person answered a "not done" review with `wontfix` (close the PR, close the issue as not planned with the
        note as the comment) or `backlog` (close the PR, the issue stays open and goes to its workflow's Backlog)."""
        hub = self.ports.github
        if hub is None:
            raise GitHubNotConfigured()
        async with self.issue_guard(number):
            record, step = self._waiting_run(number)
            if step.review.kind != "not_done":
                raise NotWaiting(number)
            what = "Won't fix" if choice == "wontfix" else "Returned to the backlog"
            why = f"{what} from mifal." + (f" {note}" if note else "")
            pr = await asyncio.to_thread(hub.find_pr, record.branch or issue_branch(number))
            if pr is not None and pr.state == "open":  # first: a failure leaves the run waiting
                await asyncio.to_thread(hub.close_pr, pr.number, why)
            step.review.answers, step.review.note = [choice], note
            if choice == "wontfix":
                return await self._end_waiting_run(
                    number, note or "Closed from mifal: won't fix", None, reason="not_planned", summary="Closed: won't fix",
                )
            step.review.answered_at, step.review.answer_source = now_iso(), "ui"
            self._write_review(record, step)
            await asyncio.to_thread(hub.create_comment, number, why)
            workflow_id = record.workflow_id
            try:
                if workflow_id:
                    await self.claim_issue(number, workflow_id)  # cancels the waiting run, then moves the card
                else:
                    await self.cancel_issue(number)
            except (WorkflowNotFound, WorkflowInactive):
                await self.cancel_issue(number)
            return summarize(self.index.load(record.ticket, record.seq))

    async def finish_design(self, number: int, req: FinishDesignRequest) -> RunSummary:
        """"Finish design" (docs/design-studio.md): end the parked design run as succeeded. With a docs PR the issue
        stays open (the PR's `Closes #N` closes it on merge, and the merge stage merges it like any finished run);
        without one the issue is closed with the note."""
        record, step = self._waiting_run(number)
        if self._external is not None:
            write_request(self.paths, "finish_design", number=number, payload=req.model_dump())
            return summarize(record.model_copy(update={"status": "succeeded"}))
        pr = PrRef(number=req.pr_number, url=req.pr_url) if req.pr_number is not None else None
        return await self._end_waiting_run(number, req.note.strip() or "Design finished from mifal", pr, req)

    async def _end_waiting_run(
        self, number: int, note: str, pr: PrRef | None, design: FinishDesignRequest | None = None,
        reason: str = "completed", summary: str = "Closed: nothing to do",
    ) -> RunSummary:
        gh = self.ports.github
        if gh is None:
            raise GitHubNotConfigured()
        async with self.issue_guard(number):
            record, step = self._waiting_run(number)
            if pr is None:
                await asyncio.to_thread(gh.close_issue, number, note, reason)  # first: a failure leaves the run waiting
            elif design is not None:
                record.pr = pr
                record.branch = design.branch or record.branch
                record.base_branch = design.base_branch or record.base_branch
                level, why = await asyncio.to_thread(self._docs_risk, pr.number, design.docs_path)
                record.risk = Risk(level=level, note=why)
            now = now_iso()
            step.review.closed = True
            step.status, step.outcome, step.finished_at = "succeeded", None, now
            step.summary = summary if pr is None else "Design finished"
            started = datetime.fromisoformat(step.started_at) if step.started_at else None
            if started is not None:
                step.duration_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
            self._write_review(record, step)
            try:
                graph = load_graph_file(self.paths.run_snapshot(record.ticket, record.seq))
            except (WorkflowInvalid, OSError):
                graph = None
            held = [h for h in record.labels if not h.startswith(RISK_PREFIX)]
            final = final_label(graph)
            add = list(dict.fromkeys([*on_success(held, final).add]))
            remove = list(dict.fromkeys([*on_success(held, final).remove, *on_continue(held).remove, NEEDS_INPUT]))
            claim = record.workflow_id
            if pr is not None and claim:
                # a finished design with a docs PR stays claimed: the card keeps its run (not Backlog) and the merge
                # tick queues the normal merge stage for the PR (docs/design-studio.md, "Finish: the hand-off")
                remove = [x for x in remove if x != claim_label(claim)]
                if design is not None:
                    add = list(dict.fromkeys([*add, risk_label(record.risk.level)]))
                    await self._label_docs_pr(number, pr.number, record.risk.level)
            elif claim:
                remove.append(claim_label(claim))
            node = load_settings(self.project).node_name
            if node:
                remove.append(node_label(node))
            try:
                await asyncio.to_thread(gh.remove_labels, number, remove)
                if add:
                    await asyncio.to_thread(gh.add_labels, number, add)
            except Exception as exc:  # noqa: BLE001 - the issue is closed; labels are cosmetic
                log.warning("could not update labels of closed #%s: %s", number, exc)
            record.labels = [h for h in record.labels if h not in remove] + [a for a in add if a not in record.labels]
            end_wait(record)
            record.status, record.finished_at, record.frontier, record.waiting_step = "succeeded", now, [], None
            record.duration_ms = run_duration_ms(record)
            record.active = []
            self._set_claim(number, claim if pr is not None else None, remove=remove, add=add, ready=False)
            if pr is None:
                with Session(self.engine) as s:
                    row = s.get(IssueRow, number)
                    if row is not None:
                        row.state = "closed"
                        s.add(row)
                        s.commit()
            save_record(self.paths, record)
            append_event(self.paths, record.ticket, record.seq, "step.finished", f"Finished {step.id}: {step.summary}", step=step.id, status="succeeded")
            done = ("closed, won't fix" if reason == "not_planned" else "closed, nothing to do") if pr is None else f"design finished, docs PR #{pr.number}"
            append_event(self.paths, record.ticket, record.seq, "run.finished", f"Run {record.seq} succeeded: {done}", status="succeeded")
            self.index.upsert(record)
            self.bus.run(record.ticket, record.seq)
            self.bus.step(record.ticket, record.seq, step.id)
            self.bus.board()
            if record.status_comment_id is not None:  # best effort: the status comment shows the final state
                comment = StatusComment(
                    gh, number, lambda: record, lambda *a, **k: None, 0.0, comment_id=record.status_comment_id
                )
                await comment.flush()
        self._wake.set()
        return summarize(record)

    def _docs_risk(self, pr_number: int, docs_path: str) -> tuple[str, str]:
        """The docs PR is low risk; medium when it holds a file outside the design folder (or the files cannot be read)."""
        client = self.ports.github
        folder = docs_path or "docs/design/"
        try:
            outside = [f for f in client.list_pr_files(pr_number) if not f.startswith(folder)]
        except Exception as exc:  # noqa: BLE001 - an unreadable file list is not "docs only"
            log.warning("could not list the files of docs PR #%s: %s", pr_number, exc)
            return "medium", "could not check the files of the docs PR"
        if outside:
            return "medium", f"files outside {folder}: {', '.join(outside[:3])}"
        return "low", "docs only"

    async def _label_docs_pr(self, number: int, pr_number: int, level: str) -> None:
        """Best effort: `mifal:risk:<level>` on the design issue and its docs PR (the other risk labels go)."""
        client = self.ports.github
        change = on_risk([], level)
        try:
            await asyncio.to_thread(client.ensure_labels, [s for s in required_labels([]) if s[0].startswith(RISK_PREFIX)])
        except Exception as exc:  # noqa: BLE001 - labels are cosmetic, Finish must not fail on them
            log.warning("could not create the risk labels: %s", exc)
        for n in (number, pr_number):
            for call, names in ((client.add_labels, change.add), (client.remove_labels, change.remove)):
                try:
                    await asyncio.to_thread(call, n, list(names))
                except Exception as exc:  # noqa: BLE001 - the same
                    log.warning("could not label #%s with the risk %s: %s", n, level, exc)

    async def _cancel_background_of(self, ticket: str) -> None:
        """Cancel and await the background tasks (retro, verify) of one ticket's runs. Tasks are named `…-{ticket}-{seq}`."""
        pattern = re.compile(rf".*-{re.escape(ticket)}-\d+")
        current = asyncio.current_task()
        tasks = [
            t for t in self._background
            if t is not current and not t.done() and pattern.fullmatch(t.get_name())
        ]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def accept_design(self, number: int, req: AcceptDesignRequest) -> None:
        """"Accept as is" on a design umbrella (issue #533): keep the reason, comment it and close the umbrella.
        `ValueError` when it is not a design umbrella."""
        from .. import design_acceptance

        if self._external is not None:
            write_request(self.paths, "accept_design", number=number, payload={"reason": req.reason})
            return
        client = self.ports.github
        if client is None:
            raise GitHubNotConfigured()
        await design_acceptance.accept_as_is(self, client, number, req.reason)

    async def recheck_design(self, number: int) -> int:
        """Run the design acceptance of a design umbrella again, open or closed (#1268). Returns its round.
        `ValueError` when there is nothing to check or a check is running."""
        from .. import design_acceptance

        if self._external is not None:
            write_request(self.paths, "recheck_design", number=number)
            return design_acceptance.next_round(self, number)
        client = self.ports.github
        if client is None:
            raise GitHubNotConfigured()
        return await design_acceptance.recheck(self, client, number)

    async def close_failed(self, number: int, req: CloseFailedRequest) -> None:
        """Close a failed (or cancelled) task: log the optional reason, close the GitHub issue and delete every local
        trace of the task. `LookupError` (no run), `ValueError` (not failed)."""
        def check() -> RunRecord:
            latest = self.index.latest_for_issue(number)
            if latest is None:
                raise LookupError(f"issue #{number} has no run")
            if not is_failed_or_cancelled(latest.status):
                raise ValueError(f"issue #{number} did not fail (its latest run is {latest.status})")
            return latest

        latest = check()
        reason = " ".join(req.reason.split())  # one line: no forged log lines
        if self._external is not None:
            write_request(self.paths, "close_failed", number=number, payload={"reason": reason})
            return
        gh = self.ports.github
        if gh is None:
            raise GitHubNotConfigured()
        async with self.issue_guard(number):
            latest = check()  # re-read: a retry may have started while we waited
            await asyncio.to_thread(gh.close_issue, number)  # first: a failure leaves the task intact
            message = f"Closed from mifal: {reason}" if reason else "Closed from mifal (no reason given)"
            append_event(self.paths, latest.ticket, latest.seq, "run.finished", message, status=latest.status)
            remove = [claim_label(latest.workflow_id)] if latest.workflow_id else []
            node = load_settings(self.project).node_name
            if node:
                remove.append(node_label(node))
            if remove:
                try:
                    await asyncio.to_thread(gh.remove_labels, number, remove)
                except Exception as exc:  # noqa: BLE001 - the issue is closed; labels are cosmetic
                    log.warning("could not update labels of closed #%s: %s", number, exc)
            ticket = str(number)
            worktree = self.paths.worktree(ticket)
            git = self.ports.git
            if git is not None and worktree.exists():
                try:
                    await asyncio.to_thread(git.remove_worktree, worktree)
                except Exception as exc:  # noqa: BLE001 - the folder is removed below either way
                    log.warning("could not remove worktree of #%s: %s", number, exc)
            await self._cancel_background_of(ticket)  # a late retro would save the run again
            self.index.remove_ticket(ticket)
            with Session(self.engine) as s:
                row = s.get(IssueRow, number)
                if row is not None:
                    s.delete(row)
                    s.commit()
            await asyncio.to_thread(shutil.rmtree, self.paths.ticket_dir(ticket), ignore_errors=True)
            self.bus.board()
        self._wake.set()
