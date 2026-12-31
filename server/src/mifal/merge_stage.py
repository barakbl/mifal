"""The merge stage: one item per task covering its PR and the merge (docs/merge-stage.md).

The board's Merge button (and the minute tick) only start it, `merge_manager.run` after its gates. The stage then:

1. **Rebase** when the PR conflicts or is behind: `git rebase origin/<base>` in the task's worktree. While files are
   conflicted the Coder resolves them (a few rounds); if it cannot, the rebase is aborted and the stage fails.
2. **Tests**, only after a rebase: the PR's own test files, the ones the base commits brought, and the direct importers of
   conflicted or shared files (`targeted_tests.select_after_rebase`, at most 20), not the whole suite. A failure fails the stage and blocks the merge. When the rebase brought new commits from the base, the
   Coder first gets up to `MAX_TEST_FIX_ROUNDS` rounds to fix it (the merged code wins; the review mark is withdrawn).
3. **Push** the rebased branch with `--force-with-lease`. The review mark moves to the new head when it held on the old.
4. **Checks and merge**: waits until the PR is mergeable on GitHub (its required checks passed on the head commit),
   then `merge_manager._decide` merges. The full suite runs in GitHub, not here. A person pushing or merging into the
   base during the turn turns the PR conflicting or behind: the stage goes back to step 1 ("Rebase (2): main moved,
   #184 merged"), at most `MAX_REREBASES` times (a fallback: nothing else of the line merges during a turn).
   With the rule `require_up_to_date` (default on) a head that does not contain `origin/<base>` is "behind" even when
   GitHub says `clean`: decided by local git after a fetch, at the start and right before the merge call. Such an update
   does not count against `MAX_REREBASES`.

A stage is the **turn** of its PR in the merge line of its repo and base branch (`merge_manager.run` starts only the card
whose turn it is; `Runtime.line_holders`). It holds the line from its start until it ends: at the merge, or, on a board
with a Prod verify node, after Verifying. A stage that fails on its tests or a conflict it cannot resolve sends the PR
to Fix (the Coder) and passes the turn on; one that is stuck steps aside once (`_step_aside`) and keeps its place.

Progress and the outcome are kept per task (`merge_manager.stage_records`, plus the board's merge state, and every stage
in its own file `merge/stages/<n>.json`, which the dashboard and the run page read), so the card
shows `merging` and then `merged` or `merge_failed` with the reason. A failed stage also comments on the issue.
A failed stage on the same PR head is retried by Retry merge on the card, by Start merging when the checks were rerun,
and once by the minute tick after the checks turned green (`merge_manager._retry_reason`)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from . import publish as publish_mod
from . import shutdown as shutdown_mod
from . import publish_guard
from . import base_red, disk, dup_guard, features, flaky, flaky_tickets, merge_ci, merge_store, merge_summary, risk_diff, ticket_ok
from . import merge_manager as mm
from . import merge_parts
from . import profile as repo_profile
from .runtime.brief import stop_rule, time_limit_text
from .runtime import explore_after_merge, integration, killed_outside, leftovers, local_tests, port_blocks, proc_group, targeted_tests, test_outcome, testmap, wall_scope
from .runtime.checks_runner import run_shell, start_progress, stop_progress
from .runtime.ports import AgentRequest, AgentResult, GhPr, GitError, GitHubError, GitHubRateLimited
from .runtime.roles import denied_tools_for, step_limits, tools_for
from .runtime.runindex import append_event, now_iso
from .runtime.stack import carried_anywhere
from .runtime.trace import TraceWriter
from .schemas import MergeOutcome, Risk, TokenUsage
from . import model_override
from .settings import load_settings
from .workflows import WorkflowNotFound, WorkflowStore

log = logging.getLogger("mifal.merge")

MAX_RESOLVE_ROUNDS = 5  # Coder rounds over one rebase (each stopped commit may need one)
PUSH_GRACE_S = 120.0  # after a push GitHub has not registered the checks yet: "blocked" is not final for a while
_DETAIL_CAP = 700
RERUN_GRACE_S = 60.0  # after a rerun GitHub may still show the old failure for a while: that is not a second failure
RESOLVE_STEP = "Resolve conflict (Coder)"  # the Coder rounds of a rebase, one step for all of them
FIX_STEP = "Fix after rebase (Coder)"  # the Coder rounds after the targeted tests failed on a rebased branch
#: #1526: the Checks step of a work ticket's PR into an autonomous umbrella's shared branch
NOT_WAITED = "Not waited for: all tests run at the gate"
TESTS_IN_CI = "Not run here: the full suite runs in GitHub (`merge_tests: ci`)"
MAX_CHECK_FIX_ROUNDS = 2  # Coder rounds over one red lint, typecheck or duplicate guard after conflicts were resolved
CHECKS_STEP = "Local checks"
MAX_TEST_FIX_ROUNDS = 2  # Coder rounds over one failing test run after a rebase that brought in new base commits
#: the step id of the Tests step in `RunDetail.step_progress` and the `progress` events of the merge stage
MERGE_TESTS_STEP = "merge-tests"
_TESTS_TAIL_CAP = 4000  # the failing output the fix brief carries
_CRITERIA_CAP = 1500
_DUP_MAX_BYTES = 1_000_000  # larger files are not read by the duplicate guard
_SHARED_DIFF_CAP = 12000
_PR_SUBJECT = re.compile(r"\(#(\d+)\)\s*$")
MAX_REREBASES = 3  # times one stage goes back to Rebase because main moved while it waited; then it fails (docs/merge-stage.md)
MAX_BEHIND_UPDATES = 10  # sanity cap on updates that were needed only because the base moved (a person merging by hand)
MOVED_TITLE = "main kept moving while the merge waited"
_GH_BACKOFF_S = (30.0, 60.0, 120.0)  # a GitHub error inside the wait is retried after these; the 3rd failure in a row fails the stage
GIT_LOCK_NOTICE_S = 30.0  # waiting this long for the runtime's git lock shows who holds it (#345)
_GIT_LOCK_REFRESH_S = 5.0  # then the detail is refreshed this often
_GH_PERMANENT = re.compile(r"HTTP (?:403|404|405|422)\b")  # an answer that will not change by asking again

_SYSTEM_PROMPT = (
    "You resolve git rebase conflicts for the mifal merge stage. You change only what the conflicts require, keep the "
    "intent of both sides and never push."
)

_FIX_SYSTEM_PROMPT = (
    "You fix tests that fail after mifal rebased a branch onto a base that moved. The code already on the base wins "
    "where both sides did the same thing. You never weaken the merged code or its tests and never push."
)

def _with_stop_rule(prompt: str) -> str:
    """#1490: the Coder of the stage is told, as every Coder is, to stop its own programs with `mifal agent stop`."""
    return f"{prompt} {stop_rule()}"


#: #1490: the mark of the processes of the stage's Coder; no step of a run has this id
MERGE_CODER_STEP = "merge-coder"
STOPPED_TITLE = "an agent was stopped from outside twice"

_CATEGORY_TITLE = {
    "conflict": "the rebase could not resolve the merge conflict",
    "tests": "the tests for the changed files failed after the rebase",
    "tests_timeout": "the tests for the changed files timed out",
    "checks": "the GitHub checks failed",
    "checks_feedback": "CI failed: sent back to the Coder",
    "checks_unmapped": "CI failed on tests this PR does not touch",
    "timeout": "the GitHub checks did not finish in time",
    "blocked": "GitHub does not allow the merge",
    "review": "the Coder changed the code to resolve conflicts, so the PR needs a new review",
    "sha_mismatch": "the PR head is not the commit that was verified",
    "error": "the merge stage failed",
}


_SQUASH_PR_RE = re.compile(r"\(#(\d+)\)\s*$")


@dataclass(frozen=True)
class StageRequest:
    number: int  # issue
    pr: int
    workflow_id: str
    run_seq: int  # the run that made the PR (the review mark is tied to it)
    level: str
    author: str | None
    head: str  # the PR head commit the stage started on
    retry: str | None = None  # a retry of a failed stage: the name of its first step ("Retry after checks passed")
    base: str = ""  # the base branch of the PR: the merge line it holds the turn of


@dataclass(frozen=True)
class _TestFailure:
    command: str
    exit_code: int
    output: str


@dataclass
class _TestRun:
    """What `_run_test_commands` saw: the first failure (None: none), the commands that ran tests and the ones that ran
    none (pytest's exit code 5) with the reason (#1498)."""

    failure: _TestFailure | None = None
    failed_cmd: Any = None  # the command that failed (the later ones did not run)
    ran: list[Any] = field(default_factory=list)
    nothing: list[tuple[Any, str]] = field(default_factory=list)


class StageFailed(Exception):
    def __init__(self, category: str, message: str, title: str | None = None, github: bool = False,
                 output: str | None = None) -> None:
        super().__init__(message)
        self.output = output  # a failed test run's longer output tail (the fix brief)
        self.category = category
        self.message = message
        self.github = github  # GitHub did not answer: the tick retries it once (`merge_manager._retry_reason`)
        self.title = title  # replaces the category's title in the comment, the card detail and the steps


class StageWaiting(Exception):
    """The ceiling was reached while checks still run on GitHub: not a failure, the tick merges it when they are green."""


def _phase_of(step: str) -> str | None:
    """The `merge_step` a running step of the stage stands for (None: it leaves the phase as it was)."""
    if step.startswith(RESOLVE_STEP):
        return "resolve"
    if step.startswith(FIX_STEP):
        return "fix"
    for prefix, phase in (("Rebase", "rebase"), ("Tests", "tests"), ("Push", "push"), ("Checks", "ci"),
                          ("Rerunning", "ci"), ("Merge", "merging"), ("Verify", "verify")):
        if step.startswith(prefix):
            return phase
    return None


class _Wait:
    """What the checks wait knows: the progress deadline, the hard ceiling and the checks seen running."""

    def __init__(self, max_s: float) -> None:
        now = time.monotonic()
        self.ceiling = now + max_s
        self.idle_deadline = now + mm._CHECKS_IDLE_S
        self.pending: dict[str, float] = {}  # check name -> when this stage first saw it running

    def running_text(self) -> str:
        now = time.monotonic()
        names = list(self.pending)
        shown = ", ".join(f"`{n}`" for n in names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")
        return f"Waiting for {shown} (running {int((now - min(self.pending.values())) // 60)}m)"


def _needs_rebase(pr: GhPr) -> bool:
    """GitHub reports `behind` only when the branch must be up to date to merge (otherwise the state is `clean`), so
    both states mean a rebase is needed. `mergeable` None (not computed yet) is not."""
    return pr.mergeable is False or pr.mergeable_state in ("dirty", "behind")


def _cap(text: str, limit: int = _DETAIL_CAP) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


class MergeStage:
    async def _contract_back(self, wt: Any) -> None:
        """#1527: a Coder's work in the merge stage of an autonomous umbrella's ticket keeps the contract files as locked."""
        from .runtime import umbrella_contract  # late: it imports the integration module

        try:
            built = await asyncio.to_thread(
                umbrella_contract.put_built_back, self.engine, self.rt.index, self.rt.ports.git, self.req.number, wt)
            if built:
                log.info("built files put back for #%s: %s", self.req.number, ", ".join(built))
        except Exception as exc:  # noqa: BLE001 - never stops the merge line
            log.warning("built files put-back failed for #%s: %s", self.req.number, exc)
        try:
            back = await asyncio.to_thread(
                umbrella_contract.put_back, self.engine, self.rt.index, self.rt.ports.git, self.req.number, wt)
        except Exception as exc:  # noqa: BLE001 - a broken contract must not stop the merge line
            log.warning("contract put-back failed for #%s: %s", self.req.number, exc)
            return
        if back:
            log.info("contract files put back for #%s: %s", self.req.number, ", ".join(back))

    def __init__(self, rt: Any, req: StageRequest) -> None:
        self.rt = rt
        self.req = req
        self.engine = rt.engine
        self.project = rt.project
        self.hub = rt.ports.github
        self.git = rt.ports.git
        self.steps: list[dict[str, str]] = []
        self.cost_usd = 0.0
        self.tokens = TokenUsage()
        self.n: int | None = None  # the number of this stage's file `merge/stages/<n>.json`, taken on the first save
        self.started_at = now_iso()
        self.resolve_dirs: list[str] = []
        self._progress: tuple[Path, Any] | None = None  # #303: the Tests step's progress file and its callback
        self.pushed_at: float | None = None
        self.pushed_head: str | None = None  # the commit this stage pushed: the only head it may merge afterwards
        # every head this stage started with or pushed: a lagging GitHub may still show any of them for PUSH_GRACE_S
        self.own_heads: set[str] = {req.head}
        self.rebases = 0  # re-rebases after the first one: main moved while the stage waited
        self.attempts = 1  # the number of the last Rebase step (the first is always shown, skipped or not)
        self.behind_updates = 0  # updates that were needed only because the head lacked the base (not in `rebases`)
        self.behind_only = False  # the rebase in progress is only for "behind" (GitHub says the PR is clean)
        self.phase = "rebase"  # what the turn is doing now (`BoardCard.merge_step`), and since when
        self.phase_at = now_iso()
        self.turn_started = time.monotonic()
        self.rescored = False  # the diff risk was scored again after a push with Coder changes
        self.viewer: str | None = None
        self.moved_by: str | None = None  # who moved main the last time ("#184" or a short sha)
        self._rebase_inputs: tuple[str, str, list[str]] | None = None  # old base, new base, files that conflicted
        self._left_out: list[Any] = []  # #1527: promises of other tickets whose red tests this PR's Tests step leaves out
        self._own_from = self._own_branch = ""  # what the current rebase started from (see _record_own)
        self.rebase_context: dict[str, Any] | None = None  # `merge_tests: ci`: what the rebase brought in (for red CI)
        self.rebuilding = False  # the branch is rebuilt by a merge of the base, not rebased (docs/merge-stage.md)
        self.rebasing = False  # a rebase (or the merge of a rebuild) is in progress in the worktree (to abort it when cancelled)
        self.ci: dict[str, Any] | None = None  # the failing tests of the CI run: ids, job, run URL, log excerpt, triage
        self.test_time: dict[str, Any] | None = None  # the test time the PR adds over the budget (merge_ci._test_time)
        self.stability: dict[str, Any] | None = None  # the changed tests that failed the stability job (merge_ci._stability)
        self.rerun_at: float | None = None  # when the failed jobs were last rerun (monotonic)
        self.recovery: merge_ci.CiRecovery | None = None
        self.gh_fails = 0  # GitHub errors in a row inside the wait
        self._stopped_twice = False  # the last Coder call was stopped from outside twice (#1490)
        self.extra: dict[str, Any] = {}  # `cause` / `waiting` of the stage record
        self.worktree: Path = rt.paths.worktree(str(req.number))
        self.dir: Path = rt.paths.merge_dir(str(req.number))

    # ---- records ---------------------------------------------------------------------------

    def _save(self, status: str = "running", detail: str = "", category: str | None = None) -> None:
        previous = mm.stage_records(self.engine).get(self.req.number, {})
        if self.n is None:
            self.n = mm.next_stage_number(self.rt.paths, str(self.req.number), self.engine)
        record = {
            **previous, "status": status, "pr": self.req.pr, "head": self.req.head, "detail": detail or
            previous.get("detail", ""), "category": category, "steps": self.steps, "cost_usd": round(self.cost_usd, 4),
            "finished_at": now_iso() if status != "running" else None, "n": self.n,
            "run_seq": self.req.run_seq, **({"ci": self.ci} if self.ci is not None else {}),
            **({"test_time": self.test_time} if self.test_time is not None else {}),
            **({"stability": self.stability} if self.stability is not None else {}), "cause": None, "waiting": False,
            "summary": None, "phase": self.phase, "phase_started_at": self.phase_at, **self.extra,
        }
        mm.write_stage(self.engine, self.req.number, record)
        mm.write_stage_file(self.rt.paths, str(self.req.number), self.n, {
            **record, "started_at": record.get("started_at") or self.started_at, "run_seq": self.req.run_seq,
            "tokens": self.tokens.model_dump(), "resolve_dirs": self.resolve_dirs,
        })
        self.rt.bus.board(self.req.workflow_id)

    def _step(self, name: str, status: str, detail: str = "") -> None:
        """Start or update the step `name`. The stage's detail line follows the latest step."""
        now = now_iso()
        entry = next((s for s in self.steps if s["name"] == name), None)
        if entry is None:
            entry = {"name": name, "status": status, "detail": detail, "started_at": now, "finished_at": None}
            self.steps.append(entry)
        else:
            entry.update(status=status, detail=detail or entry["detail"])
            entry.setdefault("started_at", now)  # a step recorded before timestamps existed
        entry["finished_at"] = None if status == "running" else now
        if status == "running" and (phase := _phase_of(name)) is not None and phase != self.phase:
            self.phase, self.phase_at = phase, now
        line = f"{name}: {detail}" if detail else name
        self._save(detail=_cap(line))

    # ---- the stage -------------------------------------------------------------------------

    def _tell_wall_report(self, line: str) -> None:
        """#1472: a `report` wall counted tries in this stage: say so in the run's events (the stage's result stays as it is)."""
        append_event(self.rt.paths, str(self.req.number), self.req.run_seq, "info", f"Merge stage: {line}")

    async def run(self) -> None:
        try:
            try:
                # #1472: the Coder's programs and the test runs of this stage run in the repo's wall; `on` and it cannot
                # start: the stage fails as an error that says why (not as a conflict or failing tests)
                async with wall_scope.around_runtime(
                        self.rt, f"{self.req.number}-{self.req.run_seq}-merge", warn=lambda text: log.warning("merge: #%s: %s", self.req.number, text),
                        on_report=self._tell_wall_report):
                    # #1482: the tests, the checks and the Coder of the stage carry its mark; the sweep leaves them alone while it runs
                    async with proc_group.work(
                        str(self.req.number), self.req.run_seq, MERGE_TESTS_STEP, self.project.root, self.project.home,
                        also=(MERGE_CODER_STEP,),
                    ):
                        await self._run()
            except wall_scope.WallRefused as refused:
                raise StageFailed("error", str(refused)) from refused
        except StageWaiting as w:
            await self._step_aside(str(w))
        except StageFailed as f:
            if f.category == "timeout":
                await self._step_aside(f.message, f)
            else:
                await self._fail(f)
        except asyncio.CancelledError:
            if self.rebasing:  # do not leave a half-done rebase for the next run in this worktree
                await asyncio.shield(self._abort_rebase())
            raise  # the server is stopping: the next start marks the stage interrupted (`interrupt_stages`)
        except Exception as exc:  # noqa: BLE001 - a stage must always end with a recorded outcome
            log.exception("merge stage for #%s crashed", self.req.number)
            await self._fail(StageFailed("error", f"{type(exc).__name__}: {exc}"))
        finally:
            self._release_turn()
            from .runtime import progress

            progress.finish(self.project.root, str(self.req.number), self.req.run_seq, MERGE_TESTS_STEP)

    async def _run(self) -> None:
        if self.hub is None:
            raise StageFailed("error", "This repo is not connected to GitHub.")
        if self.req.retry:
            self._step(self.req.retry, "succeeded", "The earlier merge failed on this commit; trying again.")
        pr = await asyncio.to_thread(mm._check_pr, self.hub, self.req.pr)
        if pr.state != "open":
            await asyncio.to_thread(mm._record_pr, self.project, self.engine, self.req.number, pr, self.rt.bus)
            if pr.state == "merged":
                await self._succeed(MergeOutcome(number=self.req.number, pr=pr.number, outcome="merged",
                                                 detail="The PR is already merged."))
            else:
                self._close_unmerged()
            return
        require = (await self._rules()).require_up_to_date
        behind = await self._behind(pr) if require else []  # local git, after a fresh fetch
        if _needs_rebase(pr) or behind:
            if not await self._rebase_locked(pr):
                self._step("Rebase", "skipped", "The branch is up to date with the base.")
        else:  # with the rule on this is said only after the ancestry check passed
            self._step("Rebase", "skipped", "The branch is up to date with the base.")
        await self._wait_and_merge()

    def _close_unmerged(self) -> None:
        """The PR was closed without merging: nothing to do and no stale "merging" badge. The stage's file is closed as
        failed first (it keeps the history), then the board's record is cleared."""
        for step in self.steps:
            if step["status"] == "running":
                step.update(status="failed", finished_at=now_iso())
        self._save(status="failed", detail="The PR was closed without merging.", category="error")
        mm.write_stage(self.engine, self.req.number, None)
        self._forget_state()
        self.rt.bus.board(self.req.workflow_id)

    def _forget_state(self) -> None:
        merge_store.forget_outcome(self.engine, self.req.number)

    # ---- rebase ----------------------------------------------------------------------------

    async def _rebase_locked(self, pr: GhPr, n: int = 1, moved_by: str | None = None) -> bool:
        """Rebase in the turn of the line. The PR is read again first. False when no rebase was needed any more."""
        behind: list[tuple[str, str]] = []
        if self.hub is not None:
            try:
                pr = await asyncio.to_thread(self.hub.get_pr, self.req.pr)
            except GitHubError as exc:
                raise StageFailed("error", f"GitHub: {exc}") from exc
            if pr.state == "open" and (await self._rules()).require_up_to_date:
                behind = await self._behind(pr)
            if pr.state != "open" or not (_needs_rebase(pr) or behind):
                return False
        self.behind_only = not _needs_rebase(pr)
        reason: str | None = None
        if self.behind_only and behind:  # GitHub says it is fine, local git says it is not
            prs = [m.group(1) for _, subject in reversed(behind) if (m := _PR_SUBJECT.search(subject))]
            moved_by = ", ".join(f"#{p}" for p in prs) or f"{behind[0][0][:7]}"
            reason = (f"Rebase: {len(behind)} commit{'' if len(behind) == 1 else 's'} behind {pr.base}"
                      + (f" ({', '.join(f'#{p}' for p in prs)})" if prs else ""))
            if self.behind_updates >= MAX_BEHIND_UPDATES:
                msg = f"{pr.base} kept moving: the branch was updated {self.behind_updates} times; retry the merge."
                self._step("Checks", "failed", msg)
                raise StageFailed("conflict", msg, title=MOVED_TITLE)
        await self._rebase_and_verify(pr, n, moved_by, reason)
        self.attempts = n
        if self.behind_only:
            self.behind_updates += 1  # not counted against MAX_REREBASES
        return True

    async def _rules(self) -> Any:
        if self.viewer is None:
            self.viewer = await self._gh(mm.viewer_login, self.hub)
            mm.cache_viewer(self.engine, self.viewer)
        return mm.get_rules(self.engine, self.req.workflow_id, self.viewer, mm.global_defaults(self.project))

    async def _fetch_retrying(self, branch: str, retry: bool) -> None:
        """Fetch one branch. Inside the wait (`retry`) a failed fetch is retried after the GitHub back-off delays, as a
        GitHub error is; at the stage start it fails fast."""
        git = self.git
        for delay in (_GH_BACKOFF_S if retry else ()):
            try:
                await self._git(git.fetch, branch)
                return
            except StageFailed:
                await asyncio.sleep(delay)
        await self._git(git.fetch, branch)

    async def _behind(self, pr: GhPr, retry: bool = False) -> list[tuple[str, str]]:
        """The commits of `origin/<base>` that the PR head does not contain, decided by local git after a fresh fetch
        (GitHub reports `behind` only for protected branches). Empty: the head contains the base."""
        git = self.git
        if git is None:
            return []
        base, head = f"origin/{pr.base}", f"origin/{pr.head}"
        await self._fetch_retrying(pr.base, retry)
        await self._fetch_retrying(pr.head, retry)
        if await self._git(git.is_ancestor, base, head):
            return []
        return await self._git(git.behind_commits, base, head)

    def _release_turn(self) -> None:
        """The turn is over (the stage ended): the next card of the line may go. Idempotent."""
        self.rt.release_turn(self.req.base, self.req.number)

    async def _moved_by(self, pr: GhPr) -> str:
        """The PR that moved the base: the PR named by the tip commit of the base (a squash merge ends its subject with
        `(#N)`), else the latest merged PR on it, else the new tip of the base. Never raises."""
        try:
            await asyncio.to_thread(self.git.fetch, pr.base)  # type: ignore[union-attr]
            tip = await asyncio.to_thread(self.git.commits_ahead, f"origin/{pr.base}~1", f"origin/{pr.base}")  # type: ignore[union-attr]
            m = _SQUASH_PR_RE.search(tip[-1][1]) if tip else None
            if m and int(m.group(1)) != self.req.pr:
                named = await asyncio.to_thread(self.hub.get_pr, int(m.group(1)))  # type: ignore[union-attr]
                if named.state == "merged" and named.base == pr.base:  # the subject can name anything: check it
                    return f"#{named.number}"
        except Exception as exc:  # noqa: BLE001 - only a label for the message: look the merged PRs up instead
            log.info("merge: could not read the tip commit of %s: %s", pr.base, exc)
        try:
            merged = await asyncio.to_thread(self.hub.list_prs, "", "merged")  # type: ignore[union-attr]
            merged = [p for p in merged if p.base == pr.base and p.number != self.req.pr]
            if merged:
                return f"#{max(merged, key=lambda p: (p.merged_at or '', p.number)).number}"
        except Exception as exc:  # noqa: BLE001 - only a label for the message
            log.warning("merge: could not list the merged PRs: %s", exc)
        try:
            await asyncio.to_thread(self.git.fetch, pr.base)  # type: ignore[union-attr]
            return str(await asyncio.to_thread(self.git.rev_parse, f"origin/{pr.base}"))[:7]  # type: ignore[union-attr]
        except Exception as exc:  # noqa: BLE001
            log.warning("merge: could not read the new tip of %s: %s", pr.base, exc)
            return f"new commits on {pr.base}"

    async def _rerebase(self, pr: GhPr) -> bool:
        """Main moved while the stage waited: go back to the Rebase step, at most MAX_REREBASES times."""
        moved_by = await self._moved_by(pr)
        self.moved_by = moved_by
        if _needs_rebase(pr) and self.rebases >= MAX_REREBASES:  # an update only for "behind" is not counted here
            msg = f"main kept moving: re-rebased {self.rebases} times; retry the merge. Last moved by {moved_by}."
            self._step("Checks", "failed", msg)
            raise StageFailed("conflict", msg, title=MOVED_TITLE)
        n = self.attempts + 1  # the first rebase is attempt 1
        moved = f"main moved, {moved_by} merged" if moved_by.startswith("#") else f"main moved to {moved_by}"
        self._step("Checks", "running", f"{moved[0].upper()}{moved[1:]} while waiting; rebasing again.")
        if not await self._rebase_locked(pr, n, moved_by):  # fine again once the lock was ours: nothing was rebased
            self._step("Checks", "running", NOT_WAITED if self._no_wait() else "Waiting for the required GitHub checks.")
            return False
        if not self.behind_only:
            self.rebases += 1
        self.rerun_at = None
        return True

    @contextlib.asynccontextmanager
    async def _git_turn(self, step: str, branch: str, base: str) -> AsyncIterator[None]:
        """The runtime's git lock for the rebase. While it is not ours the step says what it waits for: a restack or
        retarget of this PR that runs its tests (it uses this PR's worktree), or, after `GIT_LOCK_NOTICE_S`, the holder
        of the lock. "Rebasing" is shown only once the rebase can start."""
        rt, number = self.rt, self.req.number
        lock = rt.git_lock
        waited = 0.0
        while True:
            restack_t0 = time.monotonic()
            while rt.stack.busy(str(number)):
                secs = int(time.monotonic() - restack_t0)
                since = f" · {secs // 60}m {secs % 60:02d}s" if secs >= 60 else f" · {secs}s" if secs else ""
                self._step(step, "running", f"Waiting for the restack of this PR's tests (#{number}){since}.")
                await asyncio.sleep(min(2.0, _GIT_LOCK_REFRESH_S))
            if lock.locked():  # say so at once, not after the first notice
                self._step(step, "running", f"Waiting for the git lock ({rt.git_holder or 'another git operation'}).")
            acquiring = asyncio.ensure_future(lock.acquire())
            try:
                interval = GIT_LOCK_NOTICE_S
                while True:
                    done, _ = await asyncio.wait({acquiring}, timeout=interval)
                    if done:
                        break
                    waited += interval
                    interval = min(_GIT_LOCK_REFRESH_S, GIT_LOCK_NOTICE_S)
                    holder = rt.git_holder or "another git operation"
                    self._step(step, "running", f"Waiting for the git lock ({holder}), {int(waited)}s.")
            except BaseException:
                if acquiring.done() and not acquiring.cancelled():
                    lock.release()
                else:
                    acquiring.cancel()
                raise
            if rt.stack.busy(str(number)):  # a restack began while we queued: let it finish first
                lock.release()
                continue
            break
        rt.git_holder = f"rebase of #{number}"
        try:
            yield
        finally:
            rt.git_holder = None
            lock.release()

    async def _rebase_and_verify(self, pr: GhPr, n: int = 1, moved_by: str | None = None,
                                 reason: str | None = None) -> None:
        git = self.git
        if git is None:
            raise StageFailed("error", "This project is not a git repository.")
        base, branch = pr.base, pr.head
        if branch.startswith("-") or base.startswith("-"):
            raise StageFailed("error", f"Refusing to rebase the branch name {branch!r}.")
        wt = self.worktree
        mark_held = mm._mark_holds(mm.review_marks(self.engine).get(self.req.number), pr, self.req.run_seq)
        suffix = "" if n == 1 else f" ({n})"
        rebase_step = reason if n == 1 and reason else "Rebase" if n == 1 else f"Rebase ({n}): " + (
            f"main moved, {moved_by} merged" if moved_by and moved_by.startswith("#")
            else f"main moved to {moved_by}" if moved_by else "main moved")
        async with self._git_turn(rebase_step, branch, base):
            self._step(rebase_step, "running", f"Rebasing {branch} onto {base}.")
            busy = next((r for r in self.rt.index.active() if r.ticket == str(self.req.number)), None)
            if busy is not None:
                raise StageFailed("error", f"Run #{busy.seq} of this task is still {busy.status} and uses the same "
                                           "worktree. Merge again when it has finished.")
            await self._git(git.fetch, base)
            await self._git(git.fetch, branch)
            await self._git(git.ensure_worktree, wt, branch, f"origin/{base}", False)
            await self._git(git.rebase_abort, wt)  # a rebase left over from a stopped stage
            await self._git(git.discard_changes, wt)
            try:
                await self._git(git.fast_forward, wt, branch)
            except StageFailed:
                log.info("merge: could not fast-forward %s", branch)
            local, remote = await self._git(git.rev_parse, "HEAD", wt), await self._git(git.rev_parse, f"origin/{branch}")
            dropped = ""
            if local != remote:
                if not self._is_own_rebase(branch, remote, local):
                    raise StageFailed("error", f"The local branch {branch} differs from the PR on GitHub. Resolve it by hand.")
                # An earlier stage rebased this branch and was stopped before the push: its commits are only local.
                await self._keep_replaced(local)
                await self._git(git.reset_hard, wt, remote)
                dropped = (f"Dropped an unpushed rebase of this stage ({local[:7]}), kept as "
                           f"refs/mifal/replaced/{self.req.number}-{local[:7]}; starting again from origin/{branch}. ")
                self._step(rebase_step, "running", dropped)
                local = remote
            self._clear_own()
            self._own_from, self._own_branch = remote, branch
            old_base = await self._git(git.merge_base, "HEAD", f"origin/{base}", wt)
            new_base = await self._git(git.rev_parse, f"origin/{base}")
            rebuild_why = await self._rebuild_reason(base)
            self.rebasing = True
            self._rebase_inputs = None
            self.rebuilding = bool(rebuild_why)
            if rebuild_why:
                self._step(rebase_step, "running", f"Rebuilding {branch} on {base}: {rebuild_why}.")
                conflicted = await self._git(git.merge_in, wt, f"origin/{base}")  # keeps earlier resolutions, replays nothing
            else:
                conflicted = await self._git(git.rebase, wt, f"origin/{base}")
        rounds, by_coder = 0, False
        all_conflicted: set[str] = set(conflicted)
        while conflicted:
            if self._publish_record() is not None:  # no Coder to resolve it: the person republishes
                await self._abort_rebase()
                raise StageFailed("conflict", "The publish conflicts with " + ", ".join(conflicted[:10])
                                  + " on the base branch, and a publish has no Coder to resolve it. Publish again.")
            rounds += 1
            if rounds > MAX_RESOLVE_ROUNDS:
                await self._abort_rebase()
                raise StageFailed("conflict", "Could not resolve the conflict in " + ", ".join(conflicted[:10]) + ".")
            try:
                # both sides only added lines: no Coder is needed
                kept = await self._git(git.keep_both, wt, conflicted, not self.rebuilding)
                conflicted = [f for f in conflicted if f not in kept]
                if kept:
                    self._step(rebase_step, "running", f"Kept the lines both sides added in {', '.join(kept[:5])}.")
                if conflicted:
                    self._step(rebase_step, "running", f"Resolving conflicts in {', '.join(conflicted[:5])} (round {rounds}).")
                    await self._resolve(conflicted, base, rounds, n)
                    by_coder = True
                left = await self._git(git.unresolved_conflicts, wt)
                if left:
                    conflicted = left
                    all_conflicted.update(left)
                    continue
                await self._contract_back(wt)
                if self.rebuilding:
                    await self._git(git.commit_all, wt, f"Merge origin/{base} (mifal merge stage)")
                    conflicted = []
                else:
                    conflicted = await self._git(git.rebase_continue, wt)
                all_conflicted.update(conflicted)
            except StageFailed:
                await self._abort_rebase()
                raise
        self.rebasing = False
        if self.rebuilding:
            await self._keep_replaced(local)
            try:
                await self._squash(pr, base, local)
            except StageFailed:
                await asyncio.to_thread(git.reset_hard, wt, local)
                raise
        rebased = await self._git(git.rev_parse, "HEAD", wt)
        self._record_own(rebased)
        self._rebase_inputs = (old_base, new_base, sorted(all_conflicted))
        self._step(rebase_step, "succeeded", f"{dropped}{'Rebuilt' if self.rebuilding else 'Rebased'} onto {base} as {rebased[:7]}.")
        fixed: list[str] | None = None  # the files the Coder changed to make the tests pass again
        merged: list[tuple[str, int, str]] = []
        # a work ticket of an autonomous umbrella has no GitHub run to lean on (#1526): its picked tests run here
        ci_only = load_settings(self.project).merge_tests == "ci" and not self._no_wait()
        self.rebase_context = None
        checks_fixed = False  # the Coder changed code to make a check of the new parts pass (a clean rebase)
        try:
            # A clean rebase onto a moved base can still not build: two branches that are fine alone declare the same name.
            parts_only = rounds == 0 and old_base != new_base and bool(await self._new_part_checks(base))
            if ci_only:  # the full suite runs in GitHub after the push; red CI goes back to the Coder (merge_ci)
                if rounds > 0 or parts_only:
                    checks_fixed = await self._cheap_checks(pr, base, rounds, n, parts_only=rounds == 0)
                self._step(f"Tests{suffix}", "skipped", TESTS_IN_CI)
                if old_base != new_base:
                    merged = await self._merged_since(old_base, new_base)
                self.rebase_context = {"merged": merged, "old_base": old_base, "new_base": new_base, "base": base}
            else:
                if rounds > 0 or parts_only:  # the Coder wrote code: lint, typecheck and the duplicate guard before the tests
                    checks_fixed = await self._cheap_checks(pr, base, rounds, n, parts_only=rounds == 0)
                try:
                    await self._run_targeted_tests(base, suffix)
                except StageFailed as failure:
                    if failure.category != "tests" or old_base == new_base:
                        raise
                    merged = await self._merged_since(old_base, new_base)
                    fixed = await self._fix_after_rebase(failure, base, suffix, old_base, new_base, merged)
            self._step(f"Push{suffix}", "running", f"Pushing {branch}.")
            await self._git(git.push, wt, branch, True)  # the lease: a push from anyone else since the fetch wins
        except StageFailed:
            # Nothing was pushed: put the worktree back on the PR head, or the next stage would find the local branch
            # diverged from GitHub and could never get past the rebase step.
            try:
                await asyncio.to_thread(git.reset_hard, wt, local)
            except GitError as exc:
                log.warning("merge: could not reset %s to %s: %s", branch, local, exc)
            raise
        new_head = await self._git(git.rev_parse, "HEAD", wt)
        self._clear_own()  # the commits are on GitHub now
        self.pushed_at = time.monotonic()
        self.pushed_head = new_head
        self.own_heads.add(new_head)
        await asyncio.to_thread(mm.record_verified_sha, self.project, self.engine, self.req.number, self.req.run_seq,
                                new_head)  # the rebased head passed the targeted tests: verify it again
        if fixed is not None or rounds > 0 or checks_fixed:  # the Coder wrote part of this head: score the diff of the new head again
            await self._rescore_diff(base, new_head)
        if mark_held and rounds == 0 and fixed is None and not checks_fixed:  # the person reviewed these commits; replaying them only moves them onto the base
            merge_store.move_mark(self.engine, self.req.number, pr.number, self.req.run_seq, new_head)
        elif mark_held:  # the Coder wrote part of this head: a person has not seen it
            merge_store.clear_mark(self.engine, self.req.number)
            self._step("Review", "running", ("The Coder resolved conflicts" if by_coder else "Conflicts were resolved by keeping both sides")
                       + ", so the review mark was withdrawn." if rounds
                       else "The Coder changed code after the rebase; review it again.")
        self._step(f"Push{suffix}", "succeeded", f"Pushed {new_head[:7]}.")
        if fixed is not None:
            await self._comment_fix(fixed, merged)

    async def _rescore_diff(self, base: str, new_head: str) -> None:
        """The risk from the diff of `origin/<base>..new_head` (docs/merge-stage.md). Never fails the stage."""
        git = self.git
        try:
            files = await asyncio.to_thread(risk_diff.facts_from_git, git, self.worktree, f"origin/{base}", new_head)
            if files is None:
                return
            scored = await asyncio.to_thread(
                mm.rescore_diff, self.project, self.engine, self.req.number, self.req.run_seq, files, new_head,
                self.rt.ports.github)
        except (GitError, OSError, ValueError) as exc:
            log.warning("merge: could not score the diff risk of #%s: %s", self.req.number, exc)
            return
        if scored is not None:
            self.rescored = True
            log.info("merge: #%s diff risk %s after the push", self.req.number, scored.level)

    # The proof that unpushed local commits are this stage's own rebase: `merge/own-rebase.json` holds the PR head the
    # rebase started from and every head the stage made on top of it (the rebase, then each Fix commit).
    @property
    def _own_path(self) -> Path:
        return self.dir / "own-rebase.json"

    def _load_own(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self._own_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _is_own_rebase(self, branch: str, remote: str, local: str) -> bool:
        rec = self._load_own()
        return bool(rec and rec.get("branch") == branch and rec.get("from") == remote
                    and isinstance(rec.get("shas"), list) and local in rec["shas"])

    def _record_own(self, sha: str) -> None:
        rec = {"branch": self._own_branch, "from": self._own_from,
               "shas": [*((self._load_own() or {}).get("shas") or []), sha]}
        tmp = self._own_path.with_name(".own-rebase.json.tmp")
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
            os.replace(tmp, self._own_path)
        except OSError as exc:
            log.warning("merge: could not write %s: %s", self._own_path, exc)

    def _clear_own(self) -> None:
        try:
            self._own_path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("merge: could not remove %s: %s", self._own_path, exc)

    async def _keep_replaced(self, sha: str) -> None:
        """Keep the dropped commit reachable under refs/mifal/replaced/ (best effort)."""
        keep = getattr(self.git, "keep_ref", None)
        if keep is None:
            return
        try:
            await asyncio.to_thread(keep, f"refs/mifal/replaced/{self.req.number}-{sha[:7]}", sha)
        except GitError as exc:
            log.warning("merge: could not keep %s: %s", sha, exc)

    async def _abort_rebase(self) -> None:
        try:
            if self.rebuilding:
                await asyncio.to_thread(self.git.merge_abort, self.worktree)  # type: ignore[union-attr]
            else:
                await asyncio.to_thread(self.git.rebase_abort, self.worktree)  # type: ignore[union-attr]
        except GitError as exc:
            log.warning("merge: could not abort the rebase: %s", exc)

    async def _git(self, fn: Any, *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except GitError as exc:
            raise StageFailed("error", f"git failed: {exc}") from exc

    async def _resolve(self, files: list[str], base: str, round_no: int, n: int = 1, fix: str | None = None) -> None:
        """One Coder round: resolve the conflicted files in the worktree and `git add` them. With `fix` (the output of a
        red local check) the conflicts are resolved already: the round repairs what the check names, and mifal commits."""
        from .runtime.executor import load_allowed_env, redactor_for

        settings = load_settings(self.project)
        limits = settings.limits
        max_turns, timeout_s = step_limits(None, limits)
        label = f"{round_no}" if n == 1 else f"{n}-{round_no}"
        resolve_step = RESOLVE_STEP if n == 1 else f"{RESOLVE_STEP} ({n})"
        step_dir = self.dir / f"resolve-{label}"
        step_dir.mkdir(parents=True, exist_ok=True)
        if (rel := f"merge/resolve-{label}") not in self.resolve_dirs:
            self.resolve_dirs.append(rel)
        allowed = load_allowed_env(self.project)
        if fix is not None:
            prompt = "\n".join([
                f"# Fix the checks after the conflict resolution of PR #{self.req.pr}",
                "",
                f"The conflicts of the branch of issue #{self.req.number} with `{base}` are resolved, but a local check "
                "fails on the result. Fix exactly what it names:",
                "",
                _cap(fix, _TESTS_TAIL_CAP),
                "",
                "- A definition or a section that appears twice is content that was applied twice: keep one copy (the "
                "one that matches the base) and remove the other.",
                "- Do not run `git commit`, `git rebase` or `git push`: mifal commits your edits.",
                "- Change nothing else.",
                "",
                "Files changed against the base:",
                *[f"- `{f}`" for f in files[:40]],
            ])
        elif self.rebuilding:
            prompt = "\n".join([
                f"# Resolve the merge conflict of PR #{self.req.pr}",
                "",
                f"mifal ran `git merge origin/{base}` in this worktree for the branch of issue #{self.req.number} and "
                "it stopped on conflicts. Resolve them:",
                "",
                "- Edit the conflicted files below, keep the intent of both sides, and remove every conflict marker "
                "(`<<<<<<<`, `=======`, `>>>>>>>`). Remember that in this merge `HEAD` is the PR branch and the other "
                "side is the base branch. The branch may hold commits of another ticket that are already on the base: "
                "keep one copy of that content, never both.",
                "- Stage the files with `git add`. Do not run `git merge --continue`, `--abort`, do not commit and do "
                "not push: mifal does that.",
                "- Change nothing else.",
                "",
                "Conflicted files:",
                *[f"- `{f}`" for f in files],
            ])
        else:
            prompt = "\n".join([
                f"# Resolve the rebase conflict of PR #{self.req.pr}",
                "",
                f"mifal ran `git rebase origin/{base}` in this worktree for the branch of issue #{self.req.number} and it "
                "stopped on conflicts. Resolve them:",
                "",
                "- Edit the conflicted files below, keep the intent of both sides, and remove every conflict marker "
                "(`<<<<<<<`, `=======`, `>>>>>>>`). Remember that in a rebase `HEAD` is the base branch and the other "
                "side is the PR's own commit being replayed.",
                "- Stage the files with `git add`. Do not run `git rebase --continue`, `--abort` or `--skip`, do not "
                "commit and do not push: mifal does that.",
                "- Change nothing else.",
                "",
                "Conflicted files:",
                *[f"- `{f}`" for f in files],
            ])
        if limit_text := time_limit_text("coder", timeout_s):  # #1392
            prompt = f"{prompt}\n\n{limit_text}"
        coder_model, coder_effort = model_override.resolve_for_ticket(  # issue #832: the ticket's own model and effort
            self.engine, self.req.number, None, None, None, settings,
            model_override.tip_of_ticket(self.engine, self.project, self.req.number, self.req.run_seq),  # issue #1308
        )
        writer = TraceWriter(step_dir, redactor_for(allowed), lambda n: None)
        (step_dir / "prompt.md").write_text(_with_stop_rule(_SYSTEM_PROMPT) + "\n\n---\n\n" + prompt, encoding="utf-8")
        req = AgentRequest(
            step_dir=step_dir, cwd=self.worktree, role="coder", agent_file=None, node_name="Merge: resolve conflicts",
            system_prompt=_with_stop_rule(_SYSTEM_PROMPT), prompt=prompt, model=coder_model,
            tools=tools_for("coder", None), max_turns=max_turns, timeout_s=timeout_s,
            max_budget_usd=max(limits.run_max_cost_usd - self.cost_usd, 0.01), ticket=str(self.req.number),
            attempt=round_no, effort=coder_effort, disallowed_tools=denied_tools_for("coder"),
            env=self._coder_env(allowed),
        )
        self._step(resolve_step, "running", f"Round {round_no}: {', '.join(files[:5])}.")
        try:
            result = await self._run_coder(req, writer, allowed, req.node_name)
        finally:
            writer.close()
        self.cost_usd += result.cost_usd
        self.tokens = TokenUsage(
            input=self.tokens.input + result.tokens.input, output=self.tokens.output + result.tokens.output,
            cache_read=self.tokens.cache_read + result.tokens.cache_read,
            cache_write=self.tokens.cache_write + result.tokens.cache_write)
        if self._stopped_twice:
            raise StageFailed("error", f"The Coder could not resolve the conflict: {result.error or result.status}.", title=STOPPED_TITLE)
        if result.status != "ok":
            raise StageFailed("conflict", f"The Coder could not resolve the conflict: {result.error or result.status}.")
        self._step(resolve_step, "succeeded", f"Round {round_no} resolved {len(files)} file(s).")

    def _coder_env(self, allowed: dict[str, str]) -> dict[str, str]:
        """The allowed env plus the mark of a step (#1490): the Coder's programs are found by `mifal agent stop`, and its
        guard knows which pids are its own."""
        return {**allowed, **leftovers.marker_env(str(self.req.number), self.req.run_seq, MERGE_CODER_STEP, self.project.root)}

    async def _run_coder(self, req: AgentRequest, writer: TraceWriter, allowed: dict[str, str], node_name: str) -> AgentResult:
        """Run the stage's Coder. When its process ends by a signal that mifal did not send (#1490), it continues once with
        its session and its uncommitted work; the second time `_stopped_twice` is set and the stage fails as an error that
        names it, not as a conflict or failing tests (that would send the ticket back to the Coder for nothing)."""
        from .runtime.executor import redactor_for

        number, seq = str(self.req.number), self.req.run_seq

        def feed(entry: Any) -> None:
            killed_outside.commands.note(number, seq, MERGE_CODER_STEP, "coder", entry)
            writer.sink(entry)

        async def once(note: str, resume: str | None = None, prompt: str | None = None) -> AgentResult:
            call = replace(req, prompt=prompt, resume_session=resume) if prompt is not None else (
                replace(req, resume_session=resume) if resume else req)
            with self.rt.merge_agent(self.req.number):  # #1386: the Lab's gate sees that Claude is in use
                return await self.rt.ports.agents.run(call, feed)

        def by_mifal() -> bool:
            ref = f"{number}/{seq}"
            return (shutdown_mod.stop_requested_at() is not None
                    or leftovers.stopped_by_mifal(self.project.root, ref, MERGE_CODER_STEP)
                    or leftovers.stopped_by_mifal(self.project.root, ref, ""))

        def event(level: str, text: str) -> None:
            log.warning("merge: #%s: %s", number, text)
            if running := next((s["name"] for s in reversed(self.steps) if s["status"] == "running"), None):
                self._step(running, "running", text)

        self._stopped_twice = False
        result = await once("")
        if result.status != "error" or result.killed_by is None:
            return result
        result, twice = await killed_outside.continue_once(
            result, once, stopped_by_mifal=by_mifal, seen=set(), data_root=self.rt.paths.root,
            repo=self.project.root.name, ticket=number, seq=seq, step=MERGE_CODER_STEP, agent=None, role="coder",
            node_name=node_name, redact=redactor_for(allowed).text, event=event,
        )
        self._stopped_twice = twice
        return result

    # ---- rebuild instead of rebase (#929) ----------------------------------------------------

    async def _rebuild_reason(self, base: str) -> str:
        """Why the branch is rebuilt (a merge of the base, then one commit) instead of rebased; "" when the plain rebase
        is right. A rebase replays every commit: the merge commits go and with them the Coder's resolutions, and the
        commits of a blocker that was squash-merged come back, some of them without a conflict, so their content lands
        twice. mifal squash-merges, so only the tree counts (docs/merge-stage.md)."""
        git, wt = self.git, self.worktree
        assert git is not None
        ref = f"origin/{base}"
        try:
            merges = await self._git(git.merge_commits, wt, ref)
            ahead = await self._git(git.commits_ahead, ref, "HEAD", wt)
            rec = SimpleNamespace(ticket=str(self.req.number))
            carried, _other = await asyncio.to_thread(carried_anywhere, git, wt, base, rec, ahead)
            current = await self._git(git.is_ancestor, ref, "HEAD", wt)
        except (StageFailed, GitError) as exc:
            log.warning("merge: could not look at the history of #%s, rebasing: %s", self.req.number, exc)
            return ""
        parts = []
        if merges and not current:
            parts.append(f"{len(merges)} merge commit(s)")
        if carried:
            parts.append(f"{len(carried)} commit(s) whose change is on {base} or that belong to another ticket")
        return " and ".join(parts)

    async def _squash(self, pr: GhPr, base: str, old_head: str) -> None:
        """The rebuilt branch becomes one commit on `origin/<base>` with the tree it has now."""
        git = self.git
        assert git is not None
        message = (f"{pr.title or pr.head}\n\nOne commit on {base}: the merge stage rebuilt the branch because it held "
                   f"merge commits or commits already on {base}. The old head {old_head[:7]} is kept at "
                   f"refs/mifal/replaced/{self.req.number}-{old_head[:7]}.")
        head = await self._git(git.squash_onto, self.worktree, f"origin/{base}", message)
        if head is None:
            raise StageFailed("error", f"Nothing of this branch is left once the commits already on {base} are "
                                       "dropped. Check the PR.")

    # ---- cheap checks after the Coder wrote code (#929) ---------------------------------------

    async def _new_part_checks(self, base: str) -> list[tuple[str, list[Any]]]:
        """The lint and typecheck rows of the rebased tree that the profile's commands do not reach (#1488), for the files this
        branch changes. Reads files only; nothing is run."""
        git, wt = self.git, self.worktree
        assert git is not None
        try:
            names = await self._git(git.changed_files, wt, f"origin/{base}")
        except StageFailed as exc:
            log.warning("merge: could not list the changed files for the new-part checks: %s", exc.message)
            return []
        profile = repo_profile.load_profile(self.project)
        return await asyncio.to_thread(merge_parts.planned, self.project, wt, names, profile)

    @contextlib.asynccontextmanager
    async def _base_tree(self, base: str) -> AsyncIterator[Path]:
        """A throwaway checkout of `origin/<base>` (the git lock is held only to add and to remove it)."""
        from .runtime import part_trial

        dest = self.dir / "base-tree"
        cm = part_trial.throwaway_worktree(self.worktree, dest, f"origin/{base}")
        async with self.rt.git(f"base checkout for the checks of #{self.req.number}"):
            tree = await asyncio.to_thread(cm.__enter__)
        try:
            yield tree
        finally:
            async with self.rt.git(f"removing the base checkout of #{self.req.number}"):
                await asyncio.to_thread(cm.__exit__, None, None, None)

    async def _cheap_checks(self, pr: GhPr, base: str, rounds: int, n: int, parts_only: bool = False) -> bool:
        """Lint, typecheck and a duplicate-definition guard on the result of a conflict resolution, before the tests and
        before anything is pushed. A failure goes back to the Coder for up to MAX_CHECK_FIX_ROUNDS rounds; still red:
        the stage fails (category `conflict`) and nothing is pushed. `parts_only` (a clean rebase): only the checks of the parts
        the profile's commands do not reach. True when the Coder changed code."""
        git, wt = self.git, self.worktree
        assert git is not None
        fixed = False
        for attempt in range(MAX_CHECK_FIX_ROUNDS + 1):
            self._step(CHECKS_STEP, "running", ("Lint and typecheck of the parts the profile does not cover." if parts_only
                                                   else "Lint, typecheck and duplicate definitions.") if attempt == 0 else
                       f"Again after fix round {attempt}.")
            failure, ran = await self._run_cheap_checks(base, parts_only)
            if failure is None:
                self._step(CHECKS_STEP, "succeeded", ran)
                break
            if attempt == MAX_CHECK_FIX_ROUNDS:
                self._step(CHECKS_STEP, "failed", _cap(failure, 300))
                raise StageFailed("conflict", f"The {'rebase leaves' if parts_only else 'conflict fix leaves'} a local check red after "
                                              f"{MAX_CHECK_FIX_ROUNDS} fix rounds, nothing was pushed:\n{_cap(failure, 1200)}", output=failure)
            self._step(CHECKS_STEP, "running", f"Red: {_cap(failure.splitlines()[0], 160)}; the Coder fixes it.")
            files = await self._git(git.changed_files, wt, f"origin/{base}")
            await self._resolve(files, base, rounds + attempt + 1, n, fix=failure)
            await self._contract_back(wt)
            await self._git(git.commit_all, wt, "Fix local checks after the conflict resolution (mifal merge stage)")
            fixed = True
        if fixed:
            if self.rebuilding:
                await self._squash(pr, base, await self._git(git.rev_parse, "HEAD", wt))
            self._record_own(await self._git(git.rev_parse, "HEAD", wt))
        return fixed

    async def _run_cheap_checks(self, base: str, parts_only: bool = False) -> tuple[str | None, str]:
        """(failure text or None, what ran) for the changed files against `origin/<base>`."""
        git, wt = self.git, self.worktree
        assert git is not None
        ref = f"origin/{base}"
        names = await self._git(git.changed_files, wt, ref)
        texts: dict[str, str] = {}
        before: dict[str, str] = {}
        for name in names:
            path = wt / name
            try:
                if path.is_file() and path.stat().st_size <= _DUP_MAX_BYTES:
                    texts[name] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            old = await asyncio.to_thread(git.show_file, ref, name)
            if old is not None:
                before[name] = old
        dupes = [] if parts_only else dup_guard.find_duplicates(texts, before)
        if dupes:
            return "Duplicate definitions after the conflict resolution:\n" + "\n".join(f"- {d}" for d in dupes[:20]), ""
        profile = repo_profile.load_profile(self.project)
        commands = [(kind, profile.commands[kind]) for kind in ("lint", "typecheck")
                    if profile is not None and profile.commands.get(kind) is not None
                    and profile.commands[kind].status == "pass" and not parts_only]  # one that is red or unverified on the base blocks nothing here
        extras = await asyncio.to_thread(merge_parts.planned, self.project, wt, names, profile)  # #1488: parts the profile lacks
        if not commands and not extras:
            return None, "Passed: duplicate guard (no lint or typecheck command in the repo profile)."
        from .runtime.executor import load_allowed_env
        from .runtime.check_slots import check_env, check_slot, slots_dir

        settings = load_settings(self.project)
        allowed = load_allowed_env(self.project)
        env = {**allowed, **check_env(allowed, check_slots=settings.max_concurrent_checks),
               "MIFAL_PROJECT": str(self.project.root), "MIFAL_WORKTREE": str(wt)}
        ran = [] if parts_only else ["duplicate guard"]
        async with check_slot(slots_dir(self.project.home), settings.max_concurrent_checks, lambda: None,
                              lambda _w: None, None):
            for kind, command in commands:
                result = await run_shell(command.command, cwd=wt, env=env, timeout_s=settings.limits.check_timeout_s)
                if result.timed_out:
                    return f"The {kind} check `{command.command}` timed out.", ""
                if result.exit_code == 127 or "command not found" in result.output[-400:]:
                    log.warning("merge: the %s command of #%s is not runnable here, skipped", kind, self.req.number)
                    continue
                if result.exit_code != 0:
                    tail = "\n".join(result.output.strip().splitlines()[-60:])
                    return f"`{_cap(command.command, 160)}` ({kind}) exited with {result.exit_code}:\n{tail}", ""
                ran.append(kind)
            for kind, rows in extras:
                failure, _timed_out = await merge_parts.run(
                    self.project, wt, names, kind, rows, env, settings.limits.check_timeout_s, lambda: self._base_tree(base))
                if failure is not None:
                    return failure, ""
                ran.append(f"{kind} of the new parts")
        return None, "Passed: " + ", ".join(ran) + "."

    # ---- fix rounds after a rebase ----------------------------------------------------------

    async def _merged_since(self, old_base: str, new_base: str) -> list[tuple[str, int, str]]:
        """[(sha, PR number, title)] of the PRs that merged on the base between the branch's old base and the new one."""
        try:
            commits = await asyncio.to_thread(self.git.log_first_parent, self.worktree, old_base, new_base)  # type: ignore[union-attr]
        except GitError as exc:
            log.warning("merge: could not list the commits on the base: %s", exc)
            return []
        merged: list[tuple[str, int, str]] = []
        for sha, subject in commits:
            m = _PR_SUBJECT.search(subject)
            if m:
                merged.append((sha, int(m.group(1)), _PR_SUBJECT.sub("", subject).strip()))
        return merged

    async def _criteria_of(self, number: int) -> str:
        """The acceptance criteria of the issue behind merged PR `number`, best effort ("" when unknown)."""
        try:
            pr = await asyncio.to_thread(self.hub.get_pr, number)  # type: ignore[union-attr]
            m = re.fullmatch(r"mifal/issue-(\d+)", pr.head)
            body = pr.body
            if m:
                issue = await asyncio.to_thread(self.hub.get_issue, int(m.group(1)))  # type: ignore[union-attr]
                issue = ticket_ok.pinned(self.engine, issue)  # the OK'd text
                body = issue.body or body
        except Exception as exc:  # noqa: BLE001 - the brief is useful without it
            log.warning("merge: could not read the issue of PR #%s: %s", number, exc)
            return ""
        section = re.search(r"(?im)^#+\s*acceptance criteria.*?$(.*?)(?=^#+\s|\Z)", body, re.S)
        return _cap((section.group(1) if section else body).strip()[:_CRITERIA_CAP * 2], _CRITERIA_CAP) if body.strip() else ""

    async def _merged_context(self, merged: list[tuple[str, int, str]], old_base: str, new_base: str, base: str) -> str:
        git, wt = self.git, self.worktree
        lines = ["## What changed on the base", "",
                 f"These PRs merged into `{base}` since this branch was last based on it:", ""]
        for sha, number, title in merged:
            lines.append(f"### #{number}: {title}")
            criteria = await self._criteria_of(number)
            if criteria:
                lines += ["", "Acceptance criteria:", "", criteria]
            try:
                stat = await asyncio.to_thread(git.diff_stat, wt, f"{sha}^1", sha)  # type: ignore[union-attr]
            except GitError:
                stat = []
            lines += ["", "Diff stat:", *[f"- `{f}` (+{a} -{d})" for f, a, d in stat[:40]], ""]
        if not merged:
            lines += ["(no merged PR could be identified from the commit subjects)", ""]
        try:
            own = set(await asyncio.to_thread(git.changed_files, wt, f"origin/{base}"))  # type: ignore[union-attr]
            theirs = await asyncio.to_thread(git.changed_between, wt, old_base, new_base)  # type: ignore[union-attr]  # no renames: a moved file is its new path
            shared = sorted(own.intersection(theirs))
            patch = await asyncio.to_thread(git.diff_patch_paths, wt, old_base, new_base, shared) if shared else ""  # type: ignore[union-attr]
        except GitError as exc:
            log.warning("merge: could not diff the shared files: %s", exc)
            shared, patch = [], ""
        if shared:
            lines += ["## Files both sides changed", "", ", ".join(f"`{f}`" for f in shared), "",
                      "What the base changed in them (full diff, capped):", "", "```diff",
                      patch if len(patch) <= _SHARED_DIFF_CAP else patch[:_SHARED_DIFF_CAP] + "\n… (cut)", "```", ""]
        return "\n".join(lines)

    async def _fix_after_rebase(self, failure: StageFailed, base: str, suffix: str, old_base: str, new_base: str,
                                merged: list[tuple[str, int, str]]) -> list[str]:
        """Up to MAX_TEST_FIX_ROUNDS Coder rounds, each followed by the same targeted tests. Returns the files the
        Coder changed; raises the tests failure naming the merged PRs when the last round did not fix it."""
        git, wt = self.git, self.worktree
        assert git is not None
        names = ", ".join(f"#{n}" for _, n, _ in merged) or f"the new commits on {base}"
        step = FIX_STEP + suffix
        before = await self._git(git.rev_parse, "HEAD", wt)
        context = await self._merged_context(merged, old_base, new_base, base)
        output = failure.output or failure.message
        last = failure
        for round_no in range(1, MAX_TEST_FIX_ROUNDS + 1):
            self._step(step, "running", f"Round {round_no}: tests from {names} fail after the rebase.")
            try:
                await self._fix_round(round_no, suffix, base, output, context)
                await self._contract_back(wt)
                await self._git(git.commit_all, wt, "Fix tests after rebase (mifal merge stage)")
                self._record_own(await self._git(git.rev_parse, "HEAD", wt))
            except StageFailed as exc:
                self._step(step, "failed", _cap(f"Round {round_no}: {exc.message}", 300))
                raise StageFailed(exc.category, f"Tests from {names}: {exc.message}", title=exc.title, output=exc.output) from exc
            try:
                await self._run_targeted_tests(base, suffix, rerun=False)
            except StageFailed as again:
                if again.category != "tests":
                    raise
                output = again.output or again.message
                self._step(step, "running", f"Round {round_no} did not fix the tests.")
                last = again
                continue
            self._step(step, "succeeded", f"Fixed in round {round_no}.")
            return [f for f, _, _ in await self._git(git.diff_stat, wt, before, "HEAD")]
        self._step(step, "failed", f"The tests still fail after {MAX_TEST_FIX_ROUNDS} rounds.")
        raise StageFailed("tests", f"Tests from {names} fail after the rebase (after {MAX_TEST_FIX_ROUNDS} fix rounds):\n"
                                   f"{test_outcome.clip(last.output or last.message, 1200)}", output=last.output)

    async def _fix_round(self, round_no: int, suffix: str, base: str, output: str, context: str) -> None:
        from .runtime.executor import load_allowed_env, redactor_for

        settings = load_settings(self.project)
        limits = settings.limits
        max_turns, timeout_s = step_limits(None, limits)
        label = f"{round_no}" if not suffix else f"{suffix.strip(' ()')}-{round_no}"
        step_dir = self.dir / f"fix-{label}"
        step_dir.mkdir(parents=True, exist_ok=True)
        if (rel := f"merge/fix-{label}") not in self.resolve_dirs:
            self.resolve_dirs.append(rel)
        allowed = load_allowed_env(self.project)
        prompt = "\n".join([
            f"# Fix the tests of PR #{self.req.pr} after the rebase",
            "",
            f"mifal rebased the branch of issue #{self.req.number} onto `origin/{base}`. The rebase worked, but the "
            "targeted tests now fail. Other PRs merged on the base meanwhile (below).",
            "",
            "## Rules",
            "",
            "- **The merged code wins where both did the same thing.** Remove or adapt this PR's own duplicate.",
            "- Never change or weaken the merged PRs' behaviour or tests. Keep this PR's own scope.",
            "- You may run the targeted tests. Do not push, do not edit `.mifal/` and do not run git commands that "
            "rewrite history; mifal commits your edits.",
            "",
            "## Failing test output",
            "",
            "```",
            test_outcome.clip(output, _TESTS_TAIL_CAP),
            "```",
            "",
            context,
        ])
        if limit_text := time_limit_text("coder", timeout_s):  # #1392
            prompt = f"{prompt}\n\n{limit_text}"
        coder_model, coder_effort = model_override.resolve_for_ticket(  # issue #832: the ticket's own model and effort
            self.engine, self.req.number, None, None, None, settings,
            model_override.tip_of_ticket(self.engine, self.project, self.req.number, self.req.run_seq),  # issue #1308
        )
        writer = TraceWriter(step_dir, redactor_for(allowed), lambda n: None)
        (step_dir / "prompt.md").write_text(_with_stop_rule(_FIX_SYSTEM_PROMPT) + "\n\n---\n\n" + prompt, encoding="utf-8")
        req = AgentRequest(
            step_dir=step_dir, cwd=self.worktree, role="coder", agent_file=None, node_name="Merge: fix tests after rebase",
            system_prompt=_with_stop_rule(_FIX_SYSTEM_PROMPT), prompt=prompt, model=coder_model,
            tools=tools_for("coder", None), max_turns=max_turns, timeout_s=timeout_s,
            max_budget_usd=max(limits.run_max_cost_usd - self.cost_usd, 0.01), ticket=str(self.req.number),
            attempt=round_no, effort=coder_effort, disallowed_tools=denied_tools_for("coder"),
            env=self._coder_env(allowed),
        )
        try:
            result = await self._run_coder(req, writer, allowed, req.node_name)
        finally:
            writer.close()
        self.cost_usd += result.cost_usd
        self.tokens = TokenUsage(
            input=self.tokens.input + result.tokens.input, output=self.tokens.output + result.tokens.output,
            cache_read=self.tokens.cache_read + result.tokens.cache_read,
            cache_write=self.tokens.cache_write + result.tokens.cache_write)
        if self._stopped_twice:
            raise StageFailed("error", f"The Coder could not fix the tests: {result.error or result.status}.", title=STOPPED_TITLE)
        if result.status != "ok":
            raise StageFailed("tests", f"The Coder could not fix the tests: {result.error or result.status}.")

    async def _comment_fix(self, files: list[str], merged: list[tuple[str, int, str]]) -> None:
        lines = [f"The merge stage rebased PR #{self.req.pr} and the tests from the PRs that merged meanwhile failed. "
                 "The Coder changed code to fit them, so the review mark was withdrawn; review it again.", ""]
        if merged:
            lines += ["Adapted to:", *[f"- #{n} {title}" for _, n, title in merged], ""]
        lines += ["Files the Coder changed:", *[f"- `{f}`" for f in files[:30]]] if files else ["The Coder changed no files."]
        try:
            await asyncio.to_thread(self.hub.create_comment, self.req.number, "\n".join(lines))  # type: ignore[union-attr]
        except GitHubError as exc:
            log.warning("merge: could not comment on #%s: %s", self.req.number, exc)

    # ---- targeted tests --------------------------------------------------------------------

    async def _run_targeted_tests(self, base: str, suffix: str = "", rerun: bool = True) -> None:
        git = self.git
        assert git is not None
        wt = self.worktree
        self._step(f"Tests{suffix}", "running", "Choosing the tests for the changed files.")
        own_changed = await self._git(git.changed_files, wt, f"origin/{base}")
        old_base, new_base, conflicted = self._rebase_inputs or ("", "", [])
        base_changed: list[str] = []
        if old_base and old_base != new_base:
            try:
                base_changed = await asyncio.to_thread(git.changed_between, wt, old_base, new_base)
            except GitError as exc:
                log.warning("merge: could not list the files the base commits changed: %s", exc)
        sel = await asyncio.to_thread(targeted_tests.select_after_rebase, wt, own_changed, base_changed, conflicted)
        sel = await self._with_test_map(sel, base, own_changed, base_changed)
        tests = sel.tests
        skip_opts = ""
        go_skip = ""
        left_note = ""
        left = await asyncio.to_thread(merge_ci._left_out_promises, self.engine, self.req.number, wt)
        self._left_out = list(left)
        if left:  # #1527: the contract tests of other tickets are red until those tickets are done: they never run here
            from .runtime import umbrella_contract

            ignore, deselect = await asyncio.to_thread(umbrella_contract.runner_flags, self.engine, self.req.number, wt)
            skip_opts = umbrella_contract.skip_options(ignore, deselect)
            go_skip = await asyncio.to_thread(umbrella_contract.go_skip, self.engine, self.req.number, wt)  # #1563

            def _ignored(t: str) -> bool:
                return any(t == f or t.endswith("/" + f) or f.endswith("/" + t) for f in ignore)

            dropped = [t for t in tests if _ignored(t)]
            tests = [t for t in tests if not _ignored(t)]
            if dropped:
                left_note = f" Left out, contract tests of other tickets: {', '.join(dropped[:3])}."
        # #1526: a work ticket of an autonomous umbrella merges without GitHub's checks, so nothing else tests the rebased
        # code before the gate: the umbrella's listed commands run, and what cannot be narrowed runs whole
        no_wait = self._no_wait()
        listed: list[Any] = []
        if no_wait:
            umbrella = integration.autonomous_umbrella(self.engine, self.req.number)
            entries = integration.test_list(self.engine, umbrella) if umbrella is not None else []
            listed = local_tests.listed_commands(local_tests.match_list(entries, own_changed))
        if not tests and not sel.opt_in and not listed:
            self._step(f"Tests{suffix}", "skipped", ("No test files changed or mapped; all tests run at the gate"
                       if no_wait else "No test files changed or mapped; CI decides") + (f".{left_note}" if left_note else ""))
            return
        kept_mapped = max(0, len(tests) - len(sel.own) - len(sel.base))
        if sel.source:
            counts = f"{len(tests)} test file(s), selected by {sel.source}"
        else:
            counts = (f"{len(tests)} test file(s): {len(sel.own)} from this PR's own tests, {len(sel.base)} from the "
                      f"base commits, {kept_mapped} mapped from conflicted or shared files")
        later = "the gate runs" if no_wait else "CI runs"
        limit_note = f" Ran {len(tests)} of {sel.total_mapped} mapped test files; {later} the rest." if sel.limited else ""
        profile = repo_profile.load_profile(self.project)
        command = profile.commands.get("test") if profile is not None else None
        quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.engine))
        commands = targeted_tests.build_commands(command.command, tests, quarantined, progress=True,
                                                   root=wt) if command is not None and tests else []
        skipped = targeted_tests.quarantined_in(quarantined, tests)
        opt_reason = (f"{test_outcome.names_of(sel.opt_in)} is an opt-in test that a normal run leaves out"
                      if sel.opt_in else "")
        if no_wait and tests and not commands and command is not None:
            # the command cannot be narrowed (`make test`): nothing runs later in GitHub, so the whole command runs
            whole = targeted_tests.whole_command(command.command, quarantined, root=wt, progress=True)
            if whole:
                commands = [targeted_tests.ShellCommand(cwd="", command=whole)]
                counts = f"the repo's whole test command (it cannot be narrowed for {len(tests)} test file(s))"
        if listed:
            counts = f"{len(listed)} listed command(s)" + (f" and {counts}" if commands else "")
            commands = [*listed, *commands]
        if tests and not commands:
            why = "no test command for this repo" if command is None else "the test command cannot be narrowed"
            self._step(f"Tests{suffix}", "skipped", f"Not run: {why}. The full suite runs in "
                       f"{'the gate' if no_wait else 'GitHub'}.")
            return
        if command is None and not commands:  # only opt-in tests changed, and the repo has no test command to check the code instead
            self._step(f"Tests{suffix}", "skipped", f"{test_outcome.no_test_ran(opt_reason)} The repo has no test "
                                                    "command for the changed files; the board's merge rules decide.")
            return
        from .runtime import progress
        from .runtime.executor import load_allowed_env, redactor_for
        from .runtime.check_slots import check_env, check_slot, load_snapshot, slots_dir

        allowed = load_allowed_env(self.project)
        settings = load_settings(self.project)
        slots = settings.max_concurrent_checks
        # the check share of the machine (#217): these tests hold a check slot, like a test check
        env = {**allowed, **check_env(allowed, check_slots=slots),
               "MIFAL_PROJECT": str(self.project.root), "MIFAL_WORKTREE": str(wt)}
        if skip_opts:
            env["PYTEST_ADDOPTS"] = f"{env.get('PYTEST_ADDOPTS', '')} {skip_opts}".strip()
        if go_skip:  # #1563: the Go tests of other tickets, as `GOFLAGS=-skip=...`; a command with its own `GOFLAGS=` gets it in its text
            from .runtime import contract_runners

            env["GOFLAGS"] = contract_runners.add_go_skip(env.get("GOFLAGS", os.environ.get("GOFLAGS", "")), go_skip)
            commands = [replace(c, command=contract_runners.skip_in_command(c.command, go_skip)) for c in commands]
        timeout_s = settings.limits.check_timeout_s
        running = f"{counts}: {{}}.{limit_note}"
        # #303: live counts of this Tests step, shown like a test check's (in memory, `progress` events)
        progress_file = self.rt.paths.root / "merge" / str(self.req.number) / progress.PROGRESS_FILE
        progress_file.parent.mkdir(parents=True, exist_ok=True)
        tracker = progress.begin(self.project.root, str(self.req.number), self.req.run_seq, MERGE_TESTS_STEP,
                                 self.rt.bus, redactor_for(allowed))
        env = {**env, **progress.plugin_env(env, progress_file, wt)}
        self._progress = (progress_file, tracker.on_progress)

        def waiting() -> None:
            self._step(f"Tests{suffix}", "running", "Waiting for another check to finish.")

        def acquired(waited_s: float) -> None:  # #351: the wait and the load while the tests ran, for the time report
            entry = next((s for s in self.steps if s["name"] == f"Tests{suffix}"), None)
            if entry is not None:
                load, entry["cpus"] = load_snapshot()
                workers = env.get("PYTEST_XDIST_AUTO_NUM_WORKERS", "")
                entry.update(slot_wait_ms=int(waited_s * 1000), load_start=load, workers=int(workers) if workers.isdigit() else None)

        fallback_ran: list[Any] = []
        base_cmd = command.command if command is not None else ""
        checked = bool(tests) or bool(listed)  # something chose what runs; else the repo's own command checks the code
        # no git lock is held here, so waiting for a slot blocks nothing; the timeout starts once the slot is held
        async with check_slot(slots_dir(self.project.home), slots, waiting, acquired, tracker.on_queue), \
                port_blocks.held(self.project.home, f"merge #{self.req.number} tests") as ports:  # #1348
            env = {**env, **ports.env}
            run = _TestRun()
            if commands:
                run = await self._run_with_rerun(commands, base_cmd, wt, env, timeout_s, running, suffix,
                                                 quarantined, rerun)
            reasons = [r for _, r in run.nothing] + ([opt_reason] if opt_reason and not checked else [])
            fallback: list[Any] = []
            if (run.nothing or not checked) and command is not None:
                # exit code 5 is no failure and no pass (#1498): the repo's own test command checks the code instead
                changed = sorted({*own_changed, *base_changed})
                fallback = targeted_tests.fallback_commands(
                    base_cmd, changed, run.ran, quarantined, root=wt,
                    parts=list(profile.parts) if profile is not None else None, progress=True)
                if fallback and go_skip:
                    from .runtime import contract_runners

                    fallback = [replace(c, command=contract_runners.skip_in_command(c.command, go_skip)) for c in fallback]
                if fallback:
                    self._step(f"Tests{suffix}", "running", f"{test_outcome.no_test_ran('; '.join(reasons))} Running "
                               "the repo's own test command instead.")
                    said = test_outcome.no_test_ran("; ".join(reasons)).replace("{", "{{").replace("}", "}}")
                    second = await self._run_with_rerun(fallback, base_cmd, wt, env, timeout_s,
                                                        f"{said} Running the repo's own test command instead: {{}}.",
                                                        suffix, quarantined, rerun)
                    fallback_ran = second.ran
        if (entry := next((s for s in self.steps if s["name"] == f"Tests{suffix}"), None)) is not None:
            entry["load_end"] = load_snapshot()[0]
        if run.nothing or not checked:
            self._step_nothing_ran(suffix, "; ".join(dict.fromkeys(reasons)), run, fallback, fallback_ran)
            return
        note = f" Quarantined, not blocking: {', '.join(skipped)}." if skipped else ""
        if sel.opt_in:
            note += f" Left out, opt-in: {', '.join(sel.opt_in[:3])}."
        self._step(f"Tests{suffix}", "succeeded", f"{counts} passed.{limit_note}{note}{left_note}")

    def _step_nothing_ran(self, suffix: str, reason: str, run: _TestRun, fallback: list[Any], fallback_ran: list[Any]) -> None:
        """The Tests step when a targeted command ran no test (#1498): never "passed" for that, and it says why."""
        said = test_outcome.no_test_ran(reason)
        passed = sum(len(c.tests) for c in run.ran)
        others = f" {passed} other test file(s) passed." if passed else ""
        if not fallback:
            self._step(f"Tests{suffix}", "skipped", f"{said}{others} The repo has no test command for the changed files; "
                                                    "the board's merge rules decide.")
        elif not fallback_ran:
            self._step(f"Tests{suffix}", "skipped", f"{said}{others} The repo's own test command ran no test either; "
                                                    "the board's merge rules decide.")
        else:
            shown = _cap(" && ".join(c.command for c in fallback_ran), 160)
            self._step(f"Tests{suffix}", "succeeded", f"{said}{others} The repo's own test command ran instead and "
                                                      f"passed: `{shown}`.")

    async def _run_with_rerun(self, commands: list[Any], base_command: str, wt: Path, env: dict[str, str], timeout_s: int,
                              running: str, suffix: str, quarantined: list[str], rerun: bool) -> _TestRun:
        """Run `commands`; a failure in the turn reruns the failed tests once (a pass is a flake, not a failure). Raises
        the tests failure; the text starts with the command and its exit code. A rerun that runs no test proves nothing,
        so the first failure stands."""
        run = await self._run_test_commands(commands, wt, env, timeout_s, running, suffix, quarantined)
        failed = run.failure
        if failed is None:
            return run
        if not rerun:  # after a Coder fix round: no rerun, the Coder changed the code
            raise self._tests_failed(failed, "")
        ids = re.findall(r"^FAILED (\S+::\S+)", failed.output, re.M)
        listed = getattr(run.failed_cmd, "listed", False)  # a command of the umbrella's list is never narrowed (#1526)
        narrowed = targeted_tests.build_node_commands(base_command, ids, quarantined) if ids and not listed else []
        self._step(f"Tests{suffix}", "running", "Failed; running the failed tests once more"
                   + (f" ({len(ids)} test(s))." if narrowed else "."))
        again = await self._run_test_commands(narrowed or commands, wt, env, timeout_s, running, suffix, quarantined)
        if again.failure is not None:
            raise self._tests_failed(again.failure, " (again on a second run)")
        if not again.ran:
            raise self._tests_failed(failed, " (the second run ran no test)")
        await self._record_test_flakes(ids)
        if not narrowed:  # the whole list ran again, so its result is the real one
            return again
        # the failed command passed on its rerun, but the commands after it never ran: run them now, with the same
        # failure and rerun handling, and count only what really ran (#1498)
        at = next(i for i, c in enumerate(commands) if c is run.failed_cmd)
        rest = commands[at + 1:]
        more = await self._run_with_rerun(rest, base_command, wt, env, timeout_s, running, suffix, quarantined,
                                          rerun) if rest else _TestRun()
        ran = [*run.ran, run.failed_cmd, *more.ran]
        nothing = [*run.nothing, *more.nothing]
        return _TestRun(ran=[c for c in commands if any(c is r for r in ran)], nothing=nothing)

    @staticmethod
    def _tests_failed(failure: _TestFailure, note: str) -> StageFailed:
        """The command and its exit code first, then the failing tests, then the end of the output (#1498)."""
        return StageFailed(
            "tests", test_outcome.failure_text(failure.command, failure.exit_code, failure.output, note=note, limit=500),
            output=test_outcome.failure_text(failure.command, failure.exit_code, failure.output, note=note,
                                             tail_lines=200, limit=_TESTS_TAIL_CAP))

    async def _with_test_map(self, sel: targeted_tests.Selection, base: str, own_changed: list[str],
                             base_changed: list[str]) -> targeted_tests.Selection:
        """The Python test files the test map selects in place of the import rule (#255), the JS ones kept. `sel`
        unchanged when the toggle is off, the board's merge does not wait for the GitHub checks (nothing then runs the
        rest), there is no usable map, or the map says "run everything"; the full suite then stays in CI."""
        git = self.git
        assert git is not None
        if not features.is_on("mifal-255-test-map-selection", self.project.home):
            return sel
        try:
            rules = await self._rules()
            if not (rules.required_checks or rules.wait_for_checks):
                return sel
            ctx = self.project.mifal_dir / "context"
            await asyncio.to_thread(testmap.refresh, self.hub, ctx, base)
            head = await self._git(git.rev_parse, f"origin/{base}", self.worktree)
            tm, _why = await asyncio.to_thread(testmap.choose, ctx, head, git, self.worktree)
            if tm is None:
                return sel
            picked = await asyncio.to_thread(self._map_tests, tm, sorted({*own_changed, *base_changed}))
        except Exception as exc:  # noqa: BLE001 - the import rule is always a safe answer
            log.warning("merge: the test map could not be used: %s", exc)
            return sel
        if picked is None:
            return sel
        js = [t for t in sel.tests if not t.endswith(".py")]
        picked, opt_in = await asyncio.to_thread(targeted_tests.split_opt_in, self.worktree, picked)  # #1498
        tests = sorted({*js, *picked})
        return targeted_tests.Selection(
            own=sel.own, base=sel.base, mapped=[], total_mapped=len(tests), tests=tests, limited=False,
            source=f"the map of {tm.short}", opt_in=sorted({*sel.opt_in, *opt_in}),
        )

    def _map_tests(self, tm: testmap.CoverageMap, changed: list[str]) -> list[str] | None:
        """The Python test files for `changed`; None for "run everything" (CI runs the rest)."""
        from .runtime import local_tests

        files = targeted_tests._walk(self.worktree)
        existing = {f for f in files if f.endswith(".py") and targeted_tests.is_test_file(f)}
        globs = list(load_settings(self.project).test_map_global_files)
        sel = testmap.select(
            tm, changed, [], existing,
            lambda f: local_tests.affects_every_test(f) or testmap.matches_any(f, globs),
            lambda path: targeted_tests._map_sources(self.worktree, files, {path}),
        )
        return None if sel.everything else sel.tests

    async def _run_test_commands(self, commands: list[Any], wt: Path, env: dict[str, str], timeout_s: int, running: str,
                                 suffix: str, quarantined: list[str]) -> _TestRun:
        """Run the commands one after the other, until the first that fails (`failure`). A command that ends with pytest's
        exit code 5 ran no test (#1498): it is no failure and no pass, it comes back in `nothing` with the reason. A
        timeout fails the stage at once (it is not rerun)."""
        need = load_settings(self.project).min_free_disk_gb
        while (reason := disk.low(self.project.root, need)) is not None:  # #359: not on a nearly full disk
            self._step(f"Tests{suffix}", "running", reason)
            await asyncio.sleep(disk.WAIT_POLL_S)
        run = _TestRun()
        with disk.bounded_pytest_temp(self.dir, env) as temp_env:  # gone when the tests end, pass or fail
            env = {**env, **temp_env}
            for cmd in commands:
                self._step(f"Tests{suffix}", "running", running.format(_cap(cmd.command, 160)))
                pfile, on_progress = self._progress or (None, None)
                if pfile is not None:
                    pfile.unlink(missing_ok=True)  # the file of the earlier command or run
                poller = start_progress(pfile, on_progress)
                try:
                    result = await run_shell(cmd.command, cwd=wt / cmd.cwd if cmd.cwd else wt, env=env, timeout_s=timeout_s)
                finally:
                    await stop_progress(poller, pfile, on_progress)
                if result.timed_out:
                    raise StageFailed("tests_timeout", f"The tests timed out after {timeout_s}s: {cmd.command}")
                if test_outcome.ran_nothing(cmd.command, result.exit_code):
                    files = list(cmd.tests)
                    run.nothing.append((cmd, test_outcome.why_nothing_ran(
                        files, result.output, targeted_tests.quarantined_in(quarantined, files))))
                    continue
                if result.exit_code != 0 and self._left_out and await self._only_left_out(cmd, result.output, wt, env, timeout_s):
                    run.ran.append(cmd)  # red only on other tickets' contract tests (a runner that is not pytest)
                    continue
                if result.exit_code != 0:
                    run.failure = _TestFailure(cmd.command, result.exit_code, result.output)
                    run.failed_cmd = cmd
                    return run
                run.ran.append(cmd)
        return run

    async def _only_left_out(self, cmd: Any, output: str, wt: Path, env: dict[str, str], timeout_s: int) -> bool:
        """#1527: the failed command is red only on tests of other tickets' promises, which are left out (the executor's rule,
        `umbrella_contract.kept_failures`). A failure that can't be read stays a failure."""
        from .runtime import junit, umbrella_contract

        failed = junit.parse_log(output)
        if not failed:
            return False
        chain = cmd.command if umbrella_contract.chained(cmd.command) else None
        cwd = wt / cmd.cwd if cmd.cwd else wt
        kept, broken = await umbrella_contract.kept_failures(failed, output, chain, self._left_out, cwd, env, timeout_s)
        return not kept and not broken

    async def _record_test_flakes(self, ids: list[str]) -> None:
        """The failed tests passed on their rerun: a flake. Recorded in the registry (never fails the stage)."""
        if not ids:
            return
        try:
            head = await self._git(self.git.rev_parse, "HEAD", self.worktree)  # type: ignore[union-attr]
            for test_id in ids:
                await asyncio.to_thread(
                    flaky.record_flake, self.engine, test_id, pr=self.req.pr, head=head, run_url="", source="rerun",
                    run=str(self.req.number), step="merge turn")
        except Exception:  # noqa: BLE001 - the registry never blocks a merge
            log.exception("merge: could not record the flaky tests of #%s", self.req.number)

    # ---- checks and merge ------------------------------------------------------------------

    async def _wait_and_merge(self) -> None:
        req, hub = self.req, self.hub
        assert hub is not None
        no_wait = self._no_wait()
        self._step("Checks", "running", NOT_WAITED if no_wait else "Waiting for the required GitHub checks.")
        viewer = await self._gh(mm.viewer_login, hub)
        defaults = mm.global_defaults(self.project)
        wait = _Wait(mm.get_rules(self.engine, req.workflow_id, viewer, defaults).checks_max_wait_min * 60.0)  # read once, at the start
        self.recovery = recovery = merge_ci.CiRecovery(self)
        while True:
            if self._turned_off():
                return
            rules = mm.get_rules(self.engine, req.workflow_id, viewer, defaults)
            expected = self.pushed_head or req.head  # follows the stage's own pushes: those are not "a new commit"
            try:
                current = await asyncio.to_thread(hub.get_pr, req.pr)
                if current.state == "open" and current.head_sha != expected:
                    stale = (self.pushed_head is not None and current.head_sha in self.own_heads
                             and time.monotonic() - (self.pushed_at or 0) < PUSH_GRACE_S)
                    if not stale:
                        log.warning("merge: #%s: PR head is %s, expected %s", req.number, current.head_sha[:7],
                                    expected[:7])
                        raise StageFailed("error", "A new commit arrived on the PR while the merge waited (saw "
                                                   f"{current.head_sha[:7]}, expected {expected[:7]}); review it and "
                                                   "merge again.")
                    self._step("Checks", "running", "Waiting for GitHub to show the pushed commit.")
                    self._expire(wait, "GitHub did not show the pushed commit in time.")
                    await asyncio.sleep(mm._WAIT_INTERVAL_S)
                    continue
                behind = await self._behind(current, retry=True) if current.state == "open" and rules.require_up_to_date else []
                if current.state == "open" and (behind or _needs_rebase(current)):  # main moved: back to the Rebase step
                    if not behind and self._in_push_grace():  # GitHub may still show the state of the old head
                        self._step("Checks", "running", "The branch looks out of date; waiting for GitHub to settle on "
                                                        "the pushed commit before rebasing again.")
                        self._expire(wait, "GitHub did not settle on the pushed commit in time.")
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                        continue
                    if not await self._rerebase(current):
                        self._expire(wait, "Still waiting for the GitHub checks; merge again when CI finishes.")
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                    continue
                if self._turned_off():  # the git reads and the wait for the turn take a while: look once more
                    return
                if current.state == "open" and rules.require_up_to_date and await self._behind(current, retry=True):
                    # the base moved while the stage waited for its turn: right before the merge call, check again
                    if not await self._rerebase(current):
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                    continue
                if current.state == "open":
                    await self._publish_guard(current)  # a publish PR: the guard on the rebased head
                outcome, merged = await asyncio.to_thread(
                    mm._decide, hub, self.engine, rules, req.number, req.pr, req.run_seq,
                    mm.current_level(self.project, self.engine, req.number, req.run_seq, Risk(level=req.level, note="")) if self.rescored else req.level,
                    req.author,
                    self.project, self.rt.bus, expected_head=expected,
                    known_heads=[h for h in self.own_heads if h != expected])
            except GitHubError as exc:
                await self._gh_failed(exc, wait)
                continue
            self.gh_fails = 0
            if outcome is not None and outcome.outcome in ("conflict", "behind") \
                    and not self._in_push_grace():
                try:  # it turned conflicting between the read and the decision
                    rebased = await self._rerebase(await asyncio.to_thread(hub.get_pr, req.pr))
                except GitHubError as exc:
                    await self._gh_failed(exc, wait)
                    continue
                if not rebased:
                    await asyncio.sleep(mm._WAIT_INTERVAL_S)
                continue
            if outcome is None:  # closed while it waited
                self._close_unmerged()
                return
            kind = outcome.outcome
            if merged or kind == "merged":
                flaked = [] if no_wait else await self._scan_green(recovery, expected)  # no finished CI run to read
                note = f" Retried and passed (recorded as flaky): {', '.join(flaked[:3])}." if flaked else ""
                self._step("Checks", "succeeded", f"{NOT_WAITED if no_wait else self._accepted_text(outcome)}{note}")
                self._step("Merge", "succeeded", outcome.detail)
                merge_store.clear_mark(self.engine, req.number)
                await asyncio.to_thread(mm._announce, hub, outcome)
                await self._succeed(outcome, merged_here=True)
                return
            if kind == "base_red":  # main is red: the turn waits, without its timer (the line is paused)
                self._step("Merge", "running", outcome.detail)
                await asyncio.sleep(mm._WAIT_INTERVAL_S)
                wait.ceiling += mm._WAIT_INTERVAL_S
                wait.idle_deadline += mm._WAIT_INTERVAL_S
                continue
            grace = self.pushed_at is not None and time.monotonic() - self.pushed_at < PUSH_GRACE_S
            if kind in ("pending", "unknown") or (kind in ("blocked", "conflict", "behind") and grace):
                await self._note_progress(wait, expected, outcome.detail)
                no_ci = outcome.detail.startswith("Waiting for CI to start")
                missing = re.search(r"Waiting for required checks on \S+: (.+) \(not started\)", outcome.detail)
                minutes = int(mm._CHECKS_IDLE_S // 60)
                self._expire(wait, f"No CI check started on {expected[:7]} within {minutes} minutes."
                             if no_ci else f"No check named {missing.group(1)} started on {expected[:7]} within {minutes} minutes."
                             if missing else "Still waiting for the GitHub checks; merge again when CI finishes.")
                await asyncio.sleep(mm._WAIT_INTERVAL_S)
                continue
            if kind == "checks":
                if self.rerun_at is not None and time.monotonic() - self.rerun_at < RERUN_GRACE_S:
                    self._step("Checks", "running", "Waiting for the rerun of the failed jobs.")
                    self._expire(wait, "Still waiting for the rerun; merge again when CI finishes.")
                    await asyncio.sleep(mm._WAIT_INTERVAL_S)
                    continue
                try:
                    recovery.pending_names = None
                    verdict = await recovery.on_failed(current, expected, outcome.detail, rules.auto_ci_recovery)
                    if verdict == "wait":  # the run has not completed: GitHub would refuse the rerun
                        await self._note_progress(wait, expected, "", recovery.pending_names)
                        triage = str(self.ci.get("triage") or "")
                        if triage.startswith("CI failed in "):  # #849: failing tests wait for every test job
                            self._step("Checks", "running", triage + ".")
                        elif triage.startswith("Waiting for the other CI jobs:"):  # #1527: no rerun involved
                            self._step("Checks", "running", triage + ".")
                        else:
                            self._step("Checks", "running", "Waiting for the other CI jobs before a rerun"
                                       f": {', '.join(wait.pending)}." if wait.pending else
                                       "GitHub says the run is still running; the failed jobs are rerun when it completes.")
                        wait.idle_deadline = time.monotonic() + mm._CHECKS_IDLE_S  # the wait is progress
                        self._expire(wait, "Still waiting for the other CI jobs; merge again when CI finishes.")
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                        continue
                    if verdict == "excused":  # #1527: the next look lets the head through the CI gate
                        self._step("Checks", "running", "CI is red only on the contract tests of other tickets; they are left out.")
                        self._expire(wait, "Still waiting for CI; merge again when it finishes.")  # never spins past the ceiling
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                        continue
                    if verdict == "rerun":
                        self.rerun_at = time.monotonic()
                        await asyncio.sleep(mm._WAIT_INTERVAL_S)
                        continue
                except merge_ci.CiFailure as f:
                    self._step("Checks", "failed", f.message)
                    raise StageFailed(f.category, f.message) from f
            category = {"checks": "checks", "conflict": "conflict", "needs_review": "review",
                        "sha_mismatch": "sha_mismatch"}.get(kind, "blocked")
            self._step("Checks", "failed", outcome.detail)
            raise StageFailed(category, outcome.detail)

    def _publish_record(self) -> "publish_mod.PublishRecord | None":
        """The record of this issue when its board is a `publish` board (None for every other board)."""
        try:
            if WorkflowStore(self.project).meta(self.req.workflow_id).type != "publish":
                return None
        except WorkflowNotFound:
            return None
        rec = publish_mod.record_for_issue(self.project.root, self.req.number)
        if rec is None:
            raise StageFailed("error", f"No publish record for issue #{self.req.number}.")
        return rec

    async def _publish_guard(self, pr: GhPr) -> None:
        """The path guard again, on the PR's branch as the stage last fetched or pushed it (the rebased head): a PR edited
        by hand cannot slip through."""
        rec = self._publish_record()
        if rec is None:
            return
        self._step("Checks", "running", "Running the path guard on the head.")
        try:
            found = await asyncio.to_thread(publish_guard.check_diff, self.worktree, f"origin/{pr.base}", rec.dir,
                                            rec.target, f"origin/{pr.head}")
        except publish_guard.GuardError as exc:
            raise StageFailed("error", f"The path guard could not read the diff: {exc}") from exc
        if found:
            self._step("Checks", "failed", found[0])
            raise StageFailed("error", f"The path guard refuses this head: {found[0]}"
                              + (f" (and {len(found) - 1} more)" if len(found) > 1 else ""))

    def _no_wait(self) -> bool:
        """The PR is a work ticket's into an autonomous umbrella's branch: it merges without GitHub's checks (#1526)."""
        return integration.is_branch(self.req.base) and integration.autonomous_umbrella(self.engine, self.req.number) is not None

    @staticmethod
    def _accepted_text(outcome: MergeOutcome) -> str:
        """The Checks step of a merge: names the checks and the commit accepted; never claims a pass nobody saw."""
        if outcome.checks:
            return f"Checks passed: {outcome.checks}."
        if outcome.detail.startswith("Merged"):
            return "No CI checks on this repo; merged without waiting for any."
        return "The PR was already merged."

    def _turned_off(self) -> bool:
        """The merge manager was turned off while the stage waited: stop quietly, nothing is merged."""
        if mm.enabled(self.project):
            return False
        self._step("Checks", "failed", "The merge manager was turned off.")
        self._save(status="failed", detail="The merge manager was turned off.", category="error")
        return True

    async def _gh(self, fn: Any, *args: Any) -> Any:
        """A GitHub read of the wait, retried like the loop's other calls (`_gh_failed`)."""
        wait = _Wait(60 * 60.0)
        while True:
            try:
                result = await asyncio.to_thread(fn, *args)
            except GitHubError as exc:
                await self._gh_failed(exc, wait)
                continue
            self.gh_fails = 0
            return result

    async def _gh_failed(self, exc: GitHubError, wait: _Wait) -> None:
        """A GitHub error inside the wait. A rate limit waits for its reset (not counted); an answer that will not change
        (403/404/405/422) fails at once; anything else (timeout, 5xx, reset) is retried after 30s, 60s and 120s and
        fails the stage on the third in a row."""
        if isinstance(exc, GitHubRateLimited):
            now = time.monotonic()
            if now >= wait.ceiling:
                raise StageFailed("error", f"GitHub rate limit: {exc}", github=True) from exc
            reset = exc.reset_at
            delay = (reset - datetime.now(timezone.utc if reset.tzinfo else None)).total_seconds() if reset else 60.0
            self._step("Checks", "running", "GitHub rate limit reached; waiting for it to reset.")
            await asyncio.sleep(max(1.0, min(delay, wait.ceiling - now)))
            return
        if _GH_PERMANENT.search(str(exc)):
            raise StageFailed("error", f"GitHub: {exc}") from exc
        self.gh_fails += 1
        if self.gh_fails >= len(_GH_BACKOFF_S):
            raise StageFailed("error", f"GitHub did not answer: {exc} ({self.gh_fails} attempts)", github=True) from exc
        delay = _GH_BACKOFF_S[self.gh_fails - 1]
        log.warning("merge: GitHub error for #%s, retrying in %ss: %s", self.req.number, delay, exc)
        self._step("Checks", "running", f"GitHub did not answer ({exc}); trying again in {int(delay)}s.")
        await asyncio.sleep(delay)

    async def _note_progress(self, wait: _Wait, head: str, fallback: str, pending: list[str] | None = None) -> None:
        """Read the checks of the expected head (unless the caller just did and passes the `pending` names): while one is
        queued or running the wait makes progress (the idle deadline moves) and the step names it."""
        if pending is None:
            checks = mm.counted(await self._gh(self.hub.list_checks, head))  # type: ignore[union-attr]
            pending = [c.name for c in checks if c.state == "pending"]
        names = pending
        now = time.monotonic()
        wait.pending = {n: wait.pending.get(n, now) for n in names}
        if names:
            wait.idle_deadline = now + mm._CHECKS_IDLE_S
            self._step("Checks", "running", wait.running_text())
        else:
            self._step("Checks", "running", fallback)

    def _expire(self, wait: _Wait, message: str) -> None:
        """The ceiling with checks still running is a wait (the tick merges when they pass); with nothing running, or
        no progress for `checks_idle_timeout`, it is a timeout."""
        now = time.monotonic()
        if now >= wait.ceiling and wait.pending:
            raise StageWaiting(f"{wait.running_text()} on GitHub; merges when they pass.")
        if now >= wait.ceiling or now >= wait.idle_deadline:
            raise StageFailed("timeout", message)

    async def _step_aside(self, message: str, failure: StageFailed | None = None) -> None:
        """The wait ceiling or the idle limit gave up the turn. The PR keeps its place in the line and the next card goes:
        "Stepped aside: <reason>", the head is marked as retried. At its next turn the stage tries once more per head
        (`merge_manager._retry_reason`); stuck again on the same head, it fails with the reason."""
        req = self.req
        previous = mm.stage_records(self.engine).get(req.number, {})
        if previous.get("auto_retried_head") == req.head:  # the one retry per head is used up
            await self._fail(failure or StageFailed("timeout", message))
            return
        detail = _cap(f"Stepped aside: {message}")
        for step in self.steps:
            if step["status"] == "running":
                step.update(status="skipped", detail=_cap(message, 300), finished_at=now_iso())
        self.phase, self.phase_at = "stepped_aside", now_iso()
        self.extra = {"waiting": True, "stepped_aside": True, "auto_retried_head": self.pushed_head or req.head,
                      "summary": self._summary("timeout", message, detail)}
        self._save(status="failed", detail=detail, category="timeout")
        mm.remember_outcomes(self.engine, [MergeOutcome(number=req.number, pr=req.pr, outcome="pending", detail=detail)])
        self.rt.bus.board(req.workflow_id)

    def _summary(self, category: str, message: str, detail: str, output: str | None = None) -> str | None:
        """The card's one-liner; a bug in the summary must never stop the failure from being recorded."""
        try:
            return merge_summary.summarize(category, message, detail, self.ci, output)
        except Exception:
            log.exception("merge summary failed for #%s", self.req.number)
            try:
                return merge_summary.fallback_summary(detail)
            except Exception:
                return None

    def _in_push_grace(self) -> bool:
        return self.pushed_at is not None and time.monotonic() - self.pushed_at < PUSH_GRACE_S

    async def _scan_green(self, recovery: merge_ci.CiRecovery, head: str) -> list[str]:
        """A green run can hold flakes (a test that passed on its retry): record them. Never fails the merge. Returns the
        tests that were retried and passed."""
        try:
            return (await recovery.scan(head)).flaked
        except Exception:  # noqa: BLE001 - the registry never blocks a merge that already happened
            log.exception("merge: could not read the CI report of #%s", self.req.number)
            return []

    # ---- the end ---------------------------------------------------------------------------

    async def _succeed(self, outcome: MergeOutcome, merged_here: bool = False) -> None:
        try:  # a flaky-test fix: those tests are fixed, and a duplicate ticket of them is closed
            sha = await self._merge_sha()
        except Exception:  # noqa: BLE001
            sha = ""
        fixed = await asyncio.to_thread(
            flaky.mark_fixed, self.engine, self.req.number, sha,
            lambda: self.rt.index.flaky_cause(self.req.number, self.req.pr),  # #1518
        )
        if fixed:
            await flaky_tickets.close_duplicates(self.engine, self.hub, self.req.number, fixed, sha)
        if sha and not integration.is_branch(self.req.base):
            await asyncio.to_thread(base_red.note_merged, self.engine, self.req.number, sha)
        verify = await self._start_verify()  # first: its step save must not overwrite the final "succeeded" record
        for step in self.steps:  # a step left open (the Review note) ends with the stage
            if step["status"] == "running":
                step.update(status="succeeded", finished_at=now_iso())
        self._save(status="succeeded", detail=outcome.detail)
        mm.remember_outcomes(self.engine, [outcome])
        mm.line_leave(self.engine, self.req.number, force=True)  # merged: out of the line
        self.rt.bus.board(self.req.workflow_id)
        await self._explore_after_first_merge()
        if verify is not None:  # the turn ends after Verifying: the runtime releases it when the verify run is over
            self.rt.hold_turn_for_verify(self.req.base, self.req.number, self.req.pr, self.turn_started)
        elif merged_here:
            mm.record_turn(self.engine, self.req.number, self.req.pr, time.monotonic() - self.turn_started)

    async def _explore_after_first_merge(self) -> None:
        """A repo made by "Add repo" from nothing gets no explorer run until its first PR is merged (#1019). The merge
        has happened whatever goes wrong here, so a failure is logged, never raised."""
        try:
            if explore_after_merge.take(self.rt.paths):
                await self.rt.start_explore()
        except Exception:  # noqa: BLE001
            log.exception("could not start the explorer after the first merged PR")

    async def _start_verify(self) -> Any:
        """Prod verify (docs/prod.md): the merge is done, so the task's `verify` run deploys the merge commit. Does
        nothing for a board without a Prod verify node, with the mode Off, or a repo without prod files. The merge
        has happened whatever goes wrong here, so a failure is logged, never raised. Returns the verify run, or None."""
        if integration.is_branch(self.req.base):
            return None  # a sub-PR merged into an umbrella branch: nothing is deployed until the final PR merges
        try:
            sha = await self._merge_sha()
            record = self.rt.queue_verify(self.req.number, self.req.workflow_id, sha, self.req.pr)  # on the loop: it wakes the scheduler
            if record is not None:
                self._step("Verify", "succeeded", f"Prod verify queued (run {record.seq}).")
            return record
        except Exception:  # noqa: BLE001
            log.exception("merge: could not start the Prod verify run of #%s", self.req.number)
            return None

    async def _merge_sha(self) -> str:
        """The commit the merge made on the base branch; falls back to the base branch's tip, then the PR head."""
        pr = await asyncio.to_thread(self.hub.get_pr, self.req.pr)  # type: ignore[union-attr]
        if pr.merge_commit_sha:
            return pr.merge_commit_sha
        if self.git is not None:
            try:
                await asyncio.to_thread(self.git.fetch, pr.base)
                return str(await asyncio.to_thread(self.git.rev_parse, f"origin/{pr.base}"))
            except GitError as exc:
                log.warning("merge: could not read the merge commit of PR #%s: %s", self.req.pr, exc)
        return self.pushed_head or pr.head_sha or self.req.head

    async def _send_to_fix(self, failure: StageFailed) -> bool:
        """Failing tests (after the rerun and the fix rounds) or a conflict the Coder could not resolve: the PR leaves the
        line to Fix, the Coder gets the failure, and the turn passes on. Not for "main kept moving" (that one is a retry)."""
        if failure.category not in ("tests", "conflict") or failure.title == MOVED_TITLE:
            return False
        what = ("the targeted tests fail after the rebase" if failure.category == "tests"
                else "the rebase could not be resolved")
        text = (f"The merge stage could not merge PR #{self.req.pr}: {what}.\n\n```\n"
                f"{test_outcome.clip(failure.output or failure.message, _TESTS_TAIL_CAP)}\n```")
        try:
            return bool(await self.rt.start_checks_feedback_run(self.req.number, self.req.pr, text))
        except Exception:  # noqa: BLE001 - the stage fails the normal way
            log.exception("merge: could not send #%s to Fix", self.req.number)
            return False

    async def _fail(self, failure: StageFailed) -> None:
        req = self.req
        title = failure.title or _CATEGORY_TITLE.get(failure.category, _CATEGORY_TITLE["error"])
        lead = f"Merge failed: {title}. "
        detail = lead + test_outcome.clip(failure.message, _DETAIL_CAP - len(lead))
        for step in self.steps:
            if step["status"] == "running":
                step.update(status="failed", detail=test_outcome.clip(failure.message, 300), finished_at=now_iso())
        fix = await self._send_to_fix(failure)
        self.extra = {"cause": "github"} if failure.github else {}
        if fix:
            self.extra["fix"] = True  # the PR left the line to Fix and keeps its place (`merge_manager.keeps_place`)
        self.extra["summary"] = self._summary(failure.category, failure.message, detail, failure.output)
        self._save(status="failed", detail=detail, category=failure.category)
        mismatch = failure.category == "sha_mismatch"
        mm.remember_outcomes(self.engine, [MergeOutcome(number=req.number, pr=req.pr,
                                                        outcome="sha_mismatch" if mismatch else "merge_failed",
                                                        detail=detail)])
        if not fix and failure.category != "checks_feedback":
            mm.line_leave(self.engine, req.number, force=True)  # failed for good: no position until it passes again
        self.rt.bus.board(req.workflow_id)
        if mismatch:  # the merge manager already told a person, once per head commit
            return
        if fix or failure.category == "checks_feedback":  # the Coder run that follows tells the story
            return
        if failure.category == "checks_unmapped" and self.recovery is not None and self.recovery.commented(
                self.pushed_head or req.head):
            return  # one comment per head, however often the stage is retried
        excerpt = f"\n\nLog excerpt:\n```\n{str(self.ci['excerpt']).replace('```', chr(39) * 3)}\n```" if self.ci and self.ci.get("excerpt") else ""
        body = (f"mifal could not merge PR #{req.pr}: {title}.\n\n```\n{_cap(failure.message, 1500)}\n```{excerpt}\n\n"
                "Resolve it by hand, then press Retry merge on the card (or Start merging) on the board.")
        try:
            await asyncio.to_thread(self.hub.create_comment, req.number, body)  # type: ignore[union-attr]
        except GitHubError as exc:  # the failure is recorded on the board regardless
            log.warning("merge: comment on #%s failed: %s", req.number, exc)
