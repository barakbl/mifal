"""Stacked umbrellas (docs/workflows.md, "Stacked umbrellas"): the sub-tickets of an umbrella run as stacked PRs.

A queued sub-ticket whose only open blocker is a sibling that passed review starts on top of the blocker's branch
(`stackable_blocker`). The `Stacker` then keeps the stack in sync:

- **restack**: the blocker's branch moved (a reviewer fix, a merge-stage rebase, feedback) -> the stacked branch is
  rebased onto the new head (`git rebase --onto <new> <stack_base_sha>`), pushed with a lease, and its targeted tests
  run. A conflict goes to the Coder as a `conflict` feedback run. A clean restack is not reviewed again.
- **bottom-up merge**: once the base PR merged, the branch is rebased onto the base branch (`--onto origin/<base>
  <old blocker head>`, a squash merge breaks the ancestry), the PR is retargeted to it, `stack_on` is cleared, and the
  PR then merges like any other.
- **blocker failure**: when the blocker's run fails or is cancelled, or its PR is closed unmerged, every run stacked on
  it (directly or further up) pauses with a `StackHold`. Three actions follow: retry the blocker, unstack, cancel the
  stack.

A run's GitHub CI step also restacks (#579, docs/ci.md): once the parent's PR is squash-merged it moves only the run's own
commits onto the base branch before it pushes, and a conflict there goes to the Coder without using a CI retry.

Every step compares the stored shas with the real ones first, so a restart in the middle of one repeats it safely.
The tick runs from the merge loop and whenever a run or a merge stage ends; it never touches a run whose own executor
or merge stage is active (the agent may be writing in the worktree)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from .. import disk
from .states import is_failed_or_cancelled, is_live
from ..db import IssueRow, utcnow
from ..schemas import BlockerRef, FeedbackRef, RunRecord, StackHold
from .executor import HOLD_REASONS
from ..settings import load_settings
from .check_slots import check_env, check_slot, slots_dir
from . import integration, lane_waits, origin, port_blocks, wall_scope
from .paths import issue_branch
from .ports import GitError, GitHubError
from .runindex import append_event, end_wait, now_iso, save_record

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.stack")


def open_blockers(blocked_by_json: str) -> list[BlockerRef]:
    try:
        found = [BlockerRef.model_validate(b) for b in json.loads(blocked_by_json or "[]")]
    except (ValueError, TypeError):
        return []
    return [b for b in found if b.state == "open"]


#: how long a sub-ticket waits for its blocker to merge before it starts on the blocker's branch instead. A stack costs a
#: move onto main and often a conflict (40% of the 67 stacked tickets of 10-21 Dec 2026, 8% of those that waited), and most
#: blockers merge within minutes of passing review: 53 of the 67 had saved less than this.
STACK_WAIT_S = 15 * 60.0
#: the e2e server sets this to 0 so the browser test of a stack does not wait a quarter of an hour (like `MIFAL_POLL_INTERVAL_S`)
STACK_WAIT_ENV = "MIFAL_STACK_WAIT_S"


def stack_wait_s() -> float:
    """`STACK_WAIT_S`, or `MIFAL_STACK_WAIT_S` seconds when that is set to a number (tests and e2e only)."""
    raw = os.environ.get(STACK_WAIT_ENV, "")
    try:
        return max(0.0, float(raw)) if raw else STACK_WAIT_S
    except ValueError:
        return STACK_WAIT_S


def _passed_for(run: RunRecord) -> float:
    """Seconds since the run ended; endless when the record does not say."""
    try:
        return (utcnow() - datetime.fromisoformat(run.finished_at or "")).total_seconds()
    except (ValueError, TypeError):
        return float("inf")


def stackable_blocker(
    index: Any, rows: dict[int, IssueRow], settings: Any, record: RunRecord, repo: str | None, wait_s: float = STACK_WAIT_S,
) -> int | None:
    """The blocker `record` (a queued, fresh issue run) would stack on, or None when it waits as today.

    All of: `stack_umbrellas` on (and umbrellas on); the ticket is a sub-ticket of an umbrella without `mifal:no-stack`;
    exactly one blocker is open, a sibling under the same umbrella, in this repo and the same workflow; and that
    blocker's latest run passed every review with green checks (it succeeded: it is at the merge stage or waiting for
    one) at least `wait_s` ago and still has its PR open."""
    if record.kind != "issue" or record.status != "queued" or record.started_at or not record.ticket.isdigit():
        return None
    if not (settings.umbrellas and settings.stack_umbrellas):
        return None
    row = rows.get(int(record.ticket))
    if row is None or row.parent is None or row.blocked_open != 1:
        return None
    umbrella = rows.get(row.parent)
    if umbrella is None or umbrella.no_stack:
        return None
    blockers = open_blockers(row.blocked_by_json)
    if len(blockers) != 1:
        return None
    blocker = blockers[0]
    if repo and blocker.repo.lower() != repo.lower():
        return None
    sibling = rows.get(blocker.number)
    if sibling is None or sibling.parent != row.parent:
        return None
    latest = index.latest_for_issue(blocker.number)
    if (
        latest is None or latest.kind not in ("issue", "feedback") or latest.status != "succeeded"
        or latest.workflow_id != record.workflow_id or latest.stack_hold is not None or not latest.branch
        or latest.pr is None or latest.pr.state not in (None, "open") or _passed_for(latest) < wait_s
    ):
        return None
    return blocker.number


def depth_of(record: RunRecord, by_ticket: dict[int, RunRecord]) -> int:
    """How many runs are below it in its stack."""
    depth, seen, cur = 0, {int(record.ticket)}, record
    while cur.stack_on is not None and cur.stack_on not in seen:
        seen.add(cur.stack_on)
        depth += 1
        nxt = by_ticket.get(cur.stack_on)
        if nxt is None:
            break
        cur = nxt
    return depth


@dataclass
class RebasePreview:
    """What `Stacker.rebase_onto_base` would do to a PR (#1489), read only. `case`: `carried_from_merged` (commits of a
    merged blocker are dropped), `blocker_not_merged` (they belong to a ticket whose PR is not merged) or `nothing_carried`
    (a plain rebase onto the base branch; it may change nothing). `dropped` and `kept` are `(sha, subject)`, oldest first."""

    case: str = "nothing_carried"
    blocker: int | None = None
    base: str = ""
    branch: str = ""
    dropped: list[tuple[str, str]] = field(default_factory=list)
    kept: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class RebaseOutcome:
    """What `Stacker.rebase_onto_base` did: `conflicts` (files; nothing was pushed), `failure` (the tests failed after the
    rebase; nothing was pushed) or the move it made. `changed`: the head moved (and was pushed)."""

    conflicts: list[str] = field(default_factory=list)
    dropped: int = 0
    head: str = ""
    kept_ref: str = ""
    base: str = ""
    failure: str = ""
    changed: bool = False
    preview: RebasePreview = field(default_factory=RebasePreview)


class _RetargetFix(Exception):
    """The retarget of a run whose base merged conflicts or fails its tests: it goes to a Fix (the git lock is free)."""

    def __init__(self, problem: str, files: list[str]) -> None:
        super().__init__(problem)
        self.problem, self.files = problem, files


class _Conflict(Exception):
    """The restack's rebase conflicts: leaves the git lock before the Coder run is queued."""


async def move_onto_base(git: Any, wt: Any, base: str, old_sha: str | None, restore: str, in_run: bool = False) -> tuple[str, list[str]]:
    """The rebase of a stacked branch onto the repo's base branch (`origin/<base>`, already fetched), from the blocker's
    old head `old_sha`: shared by the Stacker (an idle run) and the GitHub CI step (inside the run). The caller holds the
    git lock. Returns `("moved", [])`, `("unchanged", [])` (a restart left it rebased already: it holds the base branch
    and no longer the blocker's old head) or `("conflict", files)`; a conflict is aborted and the branch reset to `restore`.
    `in_run`: the CI step's call. A Coder that merged `origin/<base>` to resolve a conflict still has the old head
    reachable, so holding the base branch is enough to be "unchanged"; the Stacker keeps the stricter check."""
    main_sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
    has_main = await asyncio.to_thread(git.merge_base, main_sha, "HEAD", wt) == main_sha
    has_old = bool(old_sha) and (await asyncio.to_thread(git.merge_base, old_sha, "HEAD", wt) == old_sha)
    if has_main and (in_run or not has_old):
        return "unchanged", []
    if not old_sha:
        raise GitError("the run has no recorded blocker head to rebase from")
    conflicted = await asyncio.to_thread(git.rebase_onto, wt, f"origin/{base}", old_sha)
    if conflicted:
        await asyncio.to_thread(git.rebase_abort, wt)
        await asyncio.to_thread(git.reset_hard, wt, restore)
        return "conflict", list(conflicted)
    return "moved", []


def carried_upstream(
    git: Any, wt: Any, base: str, rec: RunRecord, ahead: list[tuple[str, str]], head: str = "HEAD",
) -> tuple[str, list[str], int | None]:
    """What a bottom-up move drops: `(upstream, carried shas, ticket they were carried from)`. The carried commits are
    the leading ones (oldest first) named for another ticket; `upstream` is the blocker's recorded head when it is still
    in the branch, else the last carried commit, else the merge-base with `origin/<base>`. `head` is the ref that is read
    (`origin/<branch>` for a preview that touches no worktree). Blocking git calls."""
    from .manager.facts import carried_subjects  # local: the manager imports the runtime

    carried: list[str] = []
    other_ticket: int | None = None
    for sha, _subject, other in carried_subjects(ahead, rec.ticket):
        if other is None:
            break
        carried.append(sha)
        other_ticket = other_ticket or other
    if rec.stack_base_sha and git.is_ancestor(rec.stack_base_sha, head, wt):
        upstream = rec.stack_base_sha
    elif carried:
        upstream = carried[-1]
    else:
        upstream = git.merge_base(f"origin/{base}", head, wt)
    return upstream, carried, other_ticket


def carried_anywhere(git: Any, wt: Any, base: str, rec: RunRecord, ahead: list[tuple[str, str]]) -> tuple[list[str], int | None]:
    """The commits of the branch that belong to another ticket, wherever they sit (#929): `(shas oldest first, a ticket
    they were carried from)`. `carried_upstream` stops at the first commit named for this ticket, so a carried commit
    after the run's own survives it. A commit counts when its subject names another ticket, or when its change is
    already on `origin/<base>` (same patch-id, or it reverses cleanly on the base's tree: what a squash merge of the
    blocker leaves behind). Blocking git calls."""
    from .manager.facts import carried_subjects  # local: the manager imports the runtime

    named = {sha: other for sha, _s, other in carried_subjects(ahead, rec.ticket) if other is not None}
    by_content = set(git.carried_by_content(wt, f"origin/{base}"))
    order = [sha for sha, _subject in reversed(ahead)]
    shas = [sha for sha in order if sha in named or sha in by_content]
    other = next((named[sha] for sha in shas if sha in named), None)
    return shas, other


def unstack_record(rec: RunRecord, base: str, base_sha: str | None) -> None:
    """The run is on the repo's base branch now: no blocker, its diff starts at `base_sha`."""
    rec.stack_on = rec.stack_base_sha = rec.stack_pr = None
    rec.base_branch, rec.base_sha = base, base_sha


class Stacker:
    """Owned by the `Runtime`; one tick at a time."""

    def __init__(self, rt: Runtime) -> None:
        self.rt = rt
        self._lock = asyncio.Lock()
        self._kicked: asyncio.Task[None] | None = None
        self._again = False
        #: (ticket, sha) of restacks and retargets that failed on that head: not tried again until it moves (memory only:
        #: a restart tries once more)
        self._failed: dict[tuple[str, str], None] = {}  # insertion order: the oldest go first
        #: ticket -> the blocker's head that is the old one rebased: this ticket stays where it is (memory only)
        self._same: dict[str, str] = {}
        #: ticket -> the text of the wall refusal already told in its run events (#1472): told once, not on each poll
        self._refused: dict[str, str] = {}
        #: ticket -> the merged blocker whose commits its open PR still carries (#1489; memory only, filled by the tick;
        #: the board card offers `mifal issue rebase` for it)
        self.carried_from: dict[int, int] = {}
        #: tickets whose worktree a restack or retarget is using right now, with the git lock released for the tests
        self._working: set[str] = set()
        #: executor tasks signalled to pause for a stack hold, not yet waited for (up to 30 s, never under `_lock`)
        self._waits: list[asyncio.Task[Any]] = []

    #: most failure memories kept; the oldest are dropped past it (#780)
    MAX_FAILED = 500

    def _fail(self, ticket: str, sha: str) -> None:
        self._failed[(ticket, sha)] = None
        while len(self._failed) > self.MAX_FAILED:
            del self._failed[next(iter(self._failed))]

    # ---- the stacks --------------------------------------------------------------------------

    def _rows(self) -> dict[int, IssueRow]:
        with Session(self.rt.engine) as s:
            return {r.number: r for r in s.exec(select(IssueRow)).all()}

    def stacked_runs(self, rows: dict[int, IssueRow] | None = None) -> list[RunRecord]:
        """The latest run of every open sub-ticket that is stacked, bottom of the stack first."""
        rows = rows if rows is not None else self._rows()
        runs: list[RunRecord] = []
        for number, row in rows.items():
            if row.parent is None or row.state != "open":
                continue
            latest = self.rt.index.latest_for_issue(number)
            if latest is not None and latest.stack_on is not None:
                runs.append(latest)
        by_ticket = {int(r.ticket): r for r in runs}
        return sorted(runs, key=lambda r: (depth_of(r, by_ticket), int(r.ticket)))

    @staticmethod
    def walk(runs: list[RunRecord], number: int) -> list[RunRecord]:
        """The runs stacked on `number`, directly and further up, nearest first."""
        found: list[RunRecord] = []
        below = {number}
        while True:
            level = [r for r in runs if r.stack_on in below and r not in found]
            if not level:
                return found
            found += level
            below = {int(r.ticket) for r in level}

    def busy(self, ticket: str) -> bool:
        """A restack or retarget of the ticket is running (its tests run without the git lock)."""
        return ticket in self._working

    def _idle(self, rec: RunRecord, own: bool = False) -> bool:
        """No executor, no merge stage and no other queued run of the ticket: nothing writes in its worktree. Also not
        while a restack or retarget uses it (`own`: that is the caller itself)."""
        rt = self.rt
        if not own and rec.ticket in self._working:
            return False
        if (rec.ticket, rec.seq) in rt._run_tasks or rt.merge_stage_active(int(rec.ticket)):
            return False
        return not any(r.ticket == rec.ticket for r in rt.index.active())

    # ---- the tick ----------------------------------------------------------------------------

    def kick(self) -> None:
        """Run a tick soon (a run or a merge stage ended). Several kicks while one tick runs make one more tick."""
        rt = self.rt
        if not rt._started or rt._external is not None:
            return
        if self._kicked is not None and not self._kicked.done():
            self._again = True
            return
        task = asyncio.ensure_future(self._kicked_ticks())
        self._kicked = task
        rt._background.add(task)
        task.add_done_callback(rt._background.discard)

    async def _kicked_ticks(self) -> None:
        while True:
            self._again = False
            await self.tick()
            if not self._again:
                return

    async def tick(self) -> None:
        """Pause what a failed blocker holds up, resume what healed, then restack or retarget every stacked run.
        Never raises (except cancellation)."""
        rt = self.rt
        if rt._external is not None or rt.ports.github is None or rt.ports.git is None:
            return
        async with self._lock:
            try:
                await self._pause_failed()
                await self._resume_healed()
                await self._resume_lanes()
                for rec in self.stacked_runs():
                    await self._tend(rec)
                await self._scan_carried()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("stack tick failed")
        await self._drain()

    async def _scan_carried(self) -> None:
        """#1489: which open sub-ticket PRs still lead with the commits of a blocker whose PR merged. Local refs only (no
        fetch, no worktree): a miss shows no card action, never a wrong one. Tells the board when the answer changes."""
        from .manager.facts import carried_subjects  # local: the manager imports the runtime

        rt = self.rt
        git = rt.ports.git
        assert git is not None
        found: dict[int, int] = {}
        for number, row in self._rows().items():
            if row.parent is None or row.state != "open":
                continue
            rec = rt.index.latest_for_issue(number)
            if (rec is None or rec.stack_on is not None or rec.pr is None or rec.pr.state != "open" or not rec.branch
                    or is_live(rec.status) or not rec.base_branch or rec.base_branch.startswith("mifal/")):
                continue
            try:
                ahead = await asyncio.to_thread(git.commits_ahead, f"origin/{rec.base_branch}", rec.branch)
            except GitError:
                continue  # no local branch or base ref
            ordered = carried_subjects(ahead, rec.ticket)  # oldest first
            other = ordered[0][2] if ordered else None  # the branch leads with another ticket's commit
            blocker = rt.index.latest_for_issue(other) if other is not None else None
            if blocker is not None and blocker.pr is not None and blocker.pr.state == "merged":
                found[number] = other  # type: ignore[assignment]
        if found != self.carried_from:
            self.carried_from = found
            rt.bus.board()

    async def _drain(self) -> None:
        """Wait (up to 30 s) for the executors that were signalled to pause; the tick's lock is not held."""
        waits, self._waits = self._waits, []
        if waits:
            await asyncio.wait(waits, timeout=30)

    async def _tend(self, rec: RunRecord) -> None:
        rt = self.rt
        fresh = rt.index.latest_for_issue(int(rec.ticket))
        if fresh is None or fresh.stack_on is None or fresh.stack_hold is not None:
            return
        blocker = rt.index.latest_for_issue(fresh.stack_on)
        number = (blocker.pr.number if blocker is not None and blocker.pr is not None else fresh.stack_pr)
        if number is None:
            return
        try:
            pr = await asyncio.to_thread(rt.ports.github.get_pr, number)  # type: ignore[union-attr]
        except GitHubError as exc:
            log.info("stack: could not read PR #%s: %s", number, exc)
            return
        if pr.state == "merged":
            await self.retarget(fresh)
        elif pr.state == "closed":  # closed without merging: the blocker failed
            await asyncio.to_thread(rt.index.set_pr_state, fresh.stack_on, pr.number, pr.state, pr.merged_at)
            await self.pause(fresh.stack_on)
        else:
            await self.restack(fresh)

    # ---- git helpers -------------------------------------------------------------------------

    def _event(self, rec: RunRecord, type_: str, message: str, **data: object) -> None:
        append_event(self.rt.paths, rec.ticket, rec.seq, type_, message, **data)

    def _store(self, rec: RunRecord) -> None:
        save_record(self.rt.paths, rec)
        self.rt.index.upsert(rec)
        self.rt.bus.run(rec.ticket, rec.seq)
        self.rt.bus.board()

    # The proof that unpushed local commits are the stacker's own unfinished rebase: `<ticket dir>/stack-step.json`
    # holds the step (restack or retarget), the PR head it started from (`before`), the target `base` and every local
    # head the step made (`shas`). A restart in the middle leaves it behind; `_prepare_worktree` reads it back.
    def _step_path(self, ticket: str) -> Any:
        return self.rt.paths.ticket_dir(ticket) / "stack-step.json"

    def _load_step(self, ticket: str) -> dict[str, Any] | None:
        try:
            data = json.loads(self._step_path(ticket).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_step(self, ticket: str, data: dict[str, Any]) -> None:
        path = self._step_path(ticket)
        tmp = path.with_name(".stack-step.json.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log.warning("stack: could not write %s: %s", path, exc)

    def _add_step_sha(self, ticket: str, sha: str) -> None:
        data = self._load_step(ticket)
        if data is not None and sha not in (data.get("shas") or []):
            data["shas"] = [*(data.get("shas") or []), sha]
            self._write_step(ticket, data)

    def _clear_step(self, ticket: str) -> None:
        try:
            self._step_path(ticket).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("stack: could not remove %s: %s", self._step_path(ticket), exc)

    async def _prepare_worktree(
        self, rec: RunRecord, base_ref: str, *, remote: bool, kind: str = "restack",
    ) -> str | None:
        """The ticket's worktree on its branch, clean and in step with the PR branch. Returns the head sha, or None
        when the local branch differs from GitHub (someone pushed: do not rewrite it). Call under the git lock.

        Records the step first (`stack-step.json`). A local branch that differs from GitHub is dropped (and the step
        redone) only when it is the unfinished rebase of an earlier step the record proves: GitHub still has the
        recorded head and the local head is one the step made."""
        git = self.rt.ports.git
        assert git is not None and rec.branch is not None
        wt = self.rt.paths.worktree(rec.ticket)
        if remote:
            await asyncio.to_thread(git.fetch, rec.branch)
        await asyncio.to_thread(git.ensure_worktree, wt, rec.branch, base_ref, False)
        await asyncio.to_thread(git.rebase_abort, wt)  # left over from a stopped restack
        await asyncio.to_thread(git.discard_changes, wt)
        if remote:
            try:
                await asyncio.to_thread(git.fast_forward, wt, rec.branch)
            except GitError as exc:
                log.info("stack: could not fast-forward %s: %s", rec.branch, exc)
        local = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
        if not remote:
            return local
        head = await asyncio.to_thread(git.rev_parse, f"origin/{rec.branch}")
        if local != head:
            earlier = self._load_step(rec.ticket)
            if not (
                earlier and earlier.get("branch") == rec.branch and earlier.get("before") == head
                and isinstance(earlier.get("shas"), list) and local in earlier["shas"]
            ):
                return None
            keep = getattr(git, "keep_ref", None)
            if keep is not None:
                try:
                    await asyncio.to_thread(keep, f"refs/mifal/replaced/{rec.ticket}-{local[:7]}", local)
                except GitError as exc:
                    log.warning("stack: could not keep %s: %s", local, exc)
            await asyncio.to_thread(git.reset_hard, wt, head)
            word = "retarget" if earlier.get("kind") == "retarget" else "restack"
            self._event(rec, "info", f"Restarted {word}: dropped the unfinished local rebase {local[:7]}",
                        dropped=local, head=head)
            local = head
        self._write_step(rec.ticket, {
            "kind": kind, "run": rec.seq, "branch": rec.branch, "before": head, "base": base_ref, "shas": [],
        })
        return local

    def _slot(self, rec: RunRecord) -> Any:
        """A check slot for the tests after a rebase (#272), taken with no git lock held, and only when a test is
        selected (#780): the slot wait blocks no git work and no rebase."""
        from .. import profile as repo_profile

        rt = self.rt
        profile = repo_profile.load_profile(rt.project)
        if profile is None or profile.commands.get("test") is None:
            return check_slot(None, 1)  # no test command: no test can run, so take no slot
        return check_slot(
            slots_dir(rt.project.home), load_settings(rt.project).max_concurrent_checks,
            lambda: self._event(rec, "info", "Waiting for another check to finish: the tests of the changed files run after the rebase"),
        )

    async def _targeted_failure(self, rec: RunRecord, base_ref: str) -> str | None:
        """Run the tests mapped to the changed files, like the merge stage after a rebase. None = passed or none."""
        from .. import profile as repo_profile
        from . import targeted_tests

        rt, git = self.rt, self.rt.ports.git
        assert git is not None
        if load_settings(rt.project).tests_in == "ci":  # #838: the rebased head's CI must be green to merge anyway
            self._event(rec, "info", "No local tests after the rebase: the tests run in CI after the push")
            return None
        wt = rt.paths.worktree(rec.ticket)
        changed = await asyncio.to_thread(git.changed_files, wt, base_ref)
        picked = await asyncio.to_thread(targeted_tests.select_tests, wt, changed)
        tests, opt_in = await asyncio.to_thread(targeted_tests.split_opt_in, wt, picked)  # #1498: pytest runs none of them
        profile = repo_profile.load_profile(rt.project)
        command = profile.commands.get("test") if profile is not None else None
        if (not tests and not opt_in) or command is None:
            return None  # nothing selected: no slot is taken either
        async with self._slot(rec):  # only the tests wait for a check slot, not the fetch, rebase and push (#780)
            # #1472: the tests run in the repo's wall; `on` and it cannot start raises WallRefused (the caller undoes the rebase)
            async with wall_scope.around_runtime(
                    rt, f"{rec.ticket}-{rec.seq}-stack",
                    on_report=lambda line: self._event(rec, "info", f"Tests of the rebase: {line}")):
                return await self._run_targeted(rec, wt, tests, command, changed, opt_in, profile)

    async def _tested_or_undone(self, rec: RunRecord, base_ref: str, wt: Any, local: str, holder: str) -> str | None:
        """`_targeted_failure`, and when it raises (a wall that cannot start, a crash) put the branch back on `local` so it
        is not left rebased and unpushed, then raise again. A cancel keeps the rebase: the step record resumes it."""
        rt = self.rt
        try:
            failure = await self._targeted_failure(rec, base_ref)
        except Exception:  # (not CancelledError: that is a BaseException)
            async with rt.git(holder):
                await asyncio.to_thread(rt.ports.git.reset_hard, wt, local)  # type: ignore[union-attr]
            raise
        self._refused.pop(rec.ticket, None)
        return failure

    def _tell_refused(self, rec: RunRecord, what: str, refused: wall_scope.WallRefused) -> None:
        """The wall is `on` and cannot start: say so once per text in the run's events. Nothing failed, so nothing is
        remembered in `_failed` and the next poll tries again."""
        text = str(refused)
        if self._refused.get(rec.ticket) != text:
            self._refused[rec.ticket] = text
            self._event(rec, "error", f"{what}: the wall for the tests cannot start; the rebase was undone, mifal tries again later. {text}")

    async def _run_targeted(self, rec: RunRecord, wt: Any, tests: Any, command: Any, changed: list[str] | None = None,
                            opt_in: list[str] | None = None, profile: Any = None) -> str | None:
        from .. import flaky
        from . import targeted_tests, test_outcome
        from .checks_runner import run_shell
        from .executor import load_allowed_env

        rt = self.rt
        quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, rt.engine))
        commands = targeted_tests.build_commands(command.command, tests, quarantined, root=wt) if tests else []
        allowed = load_allowed_env(rt.project)
        env = {**allowed, **check_env(allowed, check_slots=load_settings(rt.project).max_concurrent_checks),
               "MIFAL_PROJECT": str(rt.project.root), "MIFAL_WORKTREE": str(wt)}
        timeout_s = load_settings(rt.project).limits.check_timeout_s
        need = load_settings(rt.project).min_free_disk_gb
        told: str | None = None
        while (reason := disk.low(rt.project.root, need)) is not None:  # not on a nearly full disk, like the merge stage
            if reason != told:
                told = reason
                self._event(rec, "info", reason)
            await asyncio.sleep(disk.WAIT_POLL_S)

        async def run_set(cmds: list[Any]) -> tuple[str | None, list[Any], list[str]]:
            """(the failure text, the commands that ran tests, why the others ran none). A failure runs once more."""
            ran: list[Any] = []
            nothing: list[str] = []
            for cmd in cmds:
                where = wt / cmd.cwd if cmd.cwd else wt
                result = await run_shell(cmd.command, cwd=where, env=env, timeout_s=timeout_s)
                if result.timed_out:
                    return f"The tests timed out after {timeout_s}s: {cmd.command[:160]}", ran, nothing
                if test_outcome.ran_nothing(cmd.command, result.exit_code):  # exit code 5: no failure, no pass (#1498)
                    files = list(cmd.tests)
                    nothing.append(test_outcome.why_nothing_ran(
                        files, result.output, targeted_tests.quarantined_in(quarantined, files)))
                    continue
                if result.exit_code not in (0, None):
                    # the whole targeted command again: it is already narrowed to the tests selected for this PR
                    self._event(rec, "info", "The tests failed after the rebase; running them once more, like the merge turn")
                    first = result
                    result = await run_shell(cmd.command, cwd=where, env=env, timeout_s=timeout_s)
                    if result.timed_out:
                        return f"The tests timed out after {timeout_s}s: {cmd.command[:160]}", ran, nothing
                    if test_outcome.ran_nothing(cmd.command, result.exit_code):  # proves nothing: the first failure stands
                        return test_outcome.failure_text(cmd.command, first.exit_code, first.output,
                                                         note=" (the second try ran no test)"), ran, nothing
                if result.exit_code != 0:
                    return test_outcome.failure_text(cmd.command, result.exit_code, result.output,
                                                     note=" on both tries", tail_lines=8), ran, nothing
                ran.append(cmd)
            return None, ran, nothing

        async with port_blocks.held(rt.project.home, f"restack #{rec.ticket} tests") as ports:  # #1348
            env = {**env, **ports.env}
            with disk.bounded_pytest_temp(rt.paths.ticket_dir(rec.ticket), env) as temp_env:  # #359
                env = {**env, **temp_env}
                failure, ran, nothing = await run_set(commands)
                if failure is not None:
                    return failure
                if not nothing and tests:
                    return None
                reasons = list(nothing)
                if opt_in and not tests:
                    reasons.append(f"{test_outcome.names_of(opt_in)} is an opt-in test that a normal run leaves out")
                said = test_outcome.no_test_ran("; ".join(dict.fromkeys(reasons)))
                # no failure and no pass: the repo's own test command checks the code instead
                fallback = targeted_tests.fallback_commands(
                    command.command, changed or [], ran, quarantined, root=wt,
                    parts=list(profile.parts) if profile is not None else None)
                if not fallback:
                    self._event(rec, "info", f"{said} The repo has no test command for the changed files.")
                    return None
                self._event(rec, "info", f"{said} Running the repo's own test command instead.")
                failure, ran2, _ = await run_set(fallback)
                if failure is not None:
                    return failure
                self._event(rec, "info", f"{said} The repo's own test command "
                            + ("ran instead and passed." if ran2 else "ran no test either; the board's merge rules decide."))
        return None

    def _move_review_mark(self, rec: RunRecord, pr: Any, new_head: str) -> None:
        """A person's review mark follows a clean rebase (the same commits, replayed), like the merge stage does."""
        from .. import merge_manager as mm
        from .. import merge_store

        mark = mm.review_marks(self.rt.engine).get(int(rec.ticket))
        if mm._mark_holds(mark, pr, rec.seq):
            merge_store.move_mark(self.rt.engine, int(rec.ticket), pr.number, rec.seq, new_head)

    # ---- restack -----------------------------------------------------------------------------

    async def restack(self, rec: RunRecord) -> bool:
        """The blocker's branch head moved since `stack_base_sha`: rebase this branch onto the new head. True when the
        branch was restacked. Waits (False) while the run's own executor or merge stage is active. A blocker that was only
        rebased (its merge stage does that each time main moves) changes nothing here: this branch then moves once, onto
        the base branch, when the blocker merged.

        The git lock covers only git: fetch, worktree, rebase, reset and push. The targeted tests run between two lock
        holds, in the ticket's own worktree, which `_working` keeps free of every other writer (#345)."""
        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        if (
            git is None or gh is None or rec.stack_on is None or rec.status != "succeeded" or rec.pr is None
            or not rec.branch or not rec.stack_base_sha or not self._idle(rec)
        ):
            return False
        blocker_branch = issue_branch(rec.stack_on)
        old = rec.stack_base_sha
        holder = f"restack of #{rec.ticket}"
        head = ""
        conflicts: list[str] = []
        try:
            async with rt.git(holder):  # nothing to do for most polls: do not take a check slot for those
                await asyncio.to_thread(git.fetch, blocker_branch)
                head = await asyncio.to_thread(git.rev_parse, f"origin/{blocker_branch}")
                if head == old or (rec.ticket, head) in self._failed or self._same.get(rec.ticket) == head:
                    return False
                if await self._only_rebased(rec, old, head):
                    self._same[rec.ticket] = head
                    return False
            mine = stepped = False
            try:
                if rec.ticket in self._working:  # (no await before the guard is set: a slot wait is not "busy")
                    return False
                self._working.add(rec.ticket)
                mine = True
                wt = rt.paths.worktree(rec.ticket)
                async with rt.git(holder):  # lock A: fetch, worktree, rebase
                    await asyncio.to_thread(git.fetch, blocker_branch)
                    head = await asyncio.to_thread(git.rev_parse, f"origin/{blocker_branch}")
                    if head == old or (rec.ticket, head) in self._failed or not self._idle(rec, own=True):
                        return False  # (the slot wait can take minutes: a run may have started meanwhile)
                    local = await self._prepare_worktree(rec, f"origin/{blocker_branch}", remote=True, kind="restack")
                    stepped = local is not None
                    if local is None:
                        self._fail(rec.ticket, head)
                        self._event(rec, "error", f"Not restacked: {rec.branch} differs from the PR on GitHub; resolve by hand")
                        return False
                    if await asyncio.to_thread(git.merge_base, head, "HEAD", wt) == head:
                        conflicted: list[str] = []  # already on the new head: a restack that stopped before its record
                    else:
                        conflicted = await asyncio.to_thread(git.rebase_onto, wt, f"origin/{blocker_branch}", old)
                    if conflicted:
                        await asyncio.to_thread(git.rebase_abort, wt)
                        await asyncio.to_thread(git.reset_hard, wt, local)
                        self._fail(rec.ticket, head)
                        conflicts = conflicted
                        raise _Conflict
                    rebased = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                    if rebased != local:
                        self._add_step_sha(rec.ticket, rebased)
                failure = await self._tested_or_undone(rec, f"origin/{blocker_branch}", wt, local, holder)  # no git lock
                async with rt.git(holder):  # lock B: re-check, then reset or push
                    if failure is not None:
                        await asyncio.to_thread(git.reset_hard, wt, local)
                        self._fail(rec.ticket, head)
                        self._event(rec, "error", f"Not restacked on {head[:7]}: the tests failed after the rebase\n{failure}")
                        return False
                    await asyncio.to_thread(git.fetch, blocker_branch)
                    now = await asyncio.to_thread(git.rev_parse, f"origin/{blocker_branch}")
                    here = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                    if now != head or here != rebased or not self._idle(rec, own=True):
                        await asyncio.to_thread(git.reset_hard, wt, local)  # stale: the next poll redoes it
                        log.info("stack: dropped the restack of #%s on %s: it moved while the tests ran", rec.ticket, head[:7])
                        return False
                    pr_before = await asyncio.to_thread(gh.get_pr, rec.pr.number)
                    new_head = rebased
                    if new_head != local:
                        await asyncio.to_thread(git.push, wt, rec.branch, True)  # the lease: a push since the fetch wins
            except asyncio.CancelledError:
                stepped = False  # stopped in the middle (a restart): keep the record for the next start
                raise
            finally:
                if stepped:
                    self._clear_step(rec.ticket)  # finished: pushed, failed or dropped
                if mine:
                    self._working.discard(rec.ticket)
        except _Conflict:
            await self._conflict_run(rec, conflicts, blocker_branch)  # (the git lock is free again)
            return False
        except wall_scope.WallRefused as refused:  # #1472: not a test failure (that would send the ticket to Fix)
            self._tell_refused(rec, "Not restacked", refused)
            return False
        except (GitError, GitHubError) as exc:
            self._fail(rec.ticket, head)
            log.warning("stack: could not restack #%s on #%s: %s", rec.ticket, rec.stack_on, exc)
            self._event(rec, "error", f"Not restacked: {exc}")
            return False
        fresh = rt.index.load(rec.ticket, rec.seq)
        fresh.stack_base_sha = fresh.base_sha = head
        fresh.verified_sha = new_head
        self._store(fresh)
        if new_head != local:
            self._move_review_mark(fresh, pr_before, new_head)
        self._event(fresh, "stack.restacked", f"Restacked on {head[:7]}", sha=head, head=new_head)
        rt._wake.set()
        return True

    async def _only_rebased(self, rec: RunRecord, old: str, head: str) -> bool:
        """`head` makes the same change to the base branch as `old`. Call under the git lock."""
        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        assert git is not None and gh is not None
        base = load_settings(rt.project).base_branch or (await asyncio.to_thread(gh.repo)).default_branch
        try:
            was, now = [await asyncio.to_thread(git.patch_id, f"origin/{base}", sha) for sha in (old, head)]
        except GitError as exc:  # the old head is gone from this clone: restack, as for any change
            log.info("stack: could not compare %s with %s for #%s: %s", old[:7], head[:7], rec.ticket, exc)
            return False
        return bool(was) and was == now

    async def _conflict_run(self, rec: RunRecord, files: list[str], blocker_branch: str) -> None:
        """The restack conflicts: the Coder resolves it in a `conflict` feedback run (the blocker's branch is merged
        into the stacked branch), then Lint, Typecheck, Tests and the reviews run again."""
        rt = self.rt
        assert rec.pr is not None and rec.workflow_id is not None
        self._event(rec, "info", f"Restack on {blocker_branch} conflicts in {', '.join(files[:5])}: sent to the Coder")
        feedback = FeedbackRef(
            kind="conflict", pr_number=rec.pr.number, review_id=0, reviewer="mifal stack", submitted_at=now_iso(),
        )
        detail = await asyncio.to_thread(rt.ports.github.get_issue, int(rec.ticket))  # type: ignore[union-attr]
        async with rt.issue_guard(int(rec.ticket)):
            with origin.acting("stack", "stack"):
                rt.create_run("feedback", rec.ticket, detail, workflow_id=rec.workflow_id, feedback=feedback)

    # ---- bottom-up merge ---------------------------------------------------------------------

    async def retarget(self, rec: RunRecord, *, force: bool = False) -> bool:
        """Move the run onto the repo's base branch: rebase `--onto origin/<base> <old blocker head>`, push with the
        lease, retarget the PR, clear `stack_on`. Called when the base PR merged (or by `unstack`: `force`). Every part
        compares with what is there first, so it can run again after a restart. True when the run is no longer stacked.
        Waits (False) while the run's executor or merge stage is active."""
        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        if git is None or gh is None or rec.stack_on is None or not rec.branch or not self._idle(rec):
            return False
        if not force and (rec.status != "succeeded" or rec.pr is None):
            return False
        base = load_settings(rt.project).base_branch or (await asyncio.to_thread(gh.repo)).default_branch
        wt = rt.paths.worktree(rec.ticket)
        holder = f"retarget of #{rec.ticket}"
        try:
            mine = stepped = False
            try:
                if rec.ticket in self._working:  # (no await before the guard is set: a slot wait is not "busy")
                    return False
                self._working.add(rec.ticket)
                mine = True
                tested = False
                failure: str | None = None
                async with rt.git(holder):  # lock A: fetch, worktree, rebase
                    if not self._idle(rec, own=True):  # the slot wait can take minutes: a run may have started meanwhile
                        return False
                    await asyncio.to_thread(git.fetch, base)
                    remote = await asyncio.to_thread(git.remote_branch_exists, rec.branch)
                    local = await self._prepare_worktree(rec, f"origin/{base}", remote=remote, kind="retarget")
                    if local is None:
                        self._event(rec, "error", f"Not retargeted: {rec.branch} differs from the PR on GitHub; resolve by hand")
                        return False
                    stepped = remote
                    main_sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                    if (rec.ticket, main_sha) in self._failed and not force:
                        return False
                    moved, conflicted = await move_onto_base(git, wt, base, rec.stack_base_sha, local)
                    if moved == "conflict":
                        self._fail(rec.ticket, main_sha)
                        self._event(rec, "error", f"Not retargeted: rebasing onto {base} conflicts in "
                                                  f"{', '.join(conflicted[:5])}; sent to Fix")
                        if force:
                            return False
                        raise _RetargetFix("conflicts in " + ", ".join(conflicted[:10]), conflicted)
                    tested = moved == "moved" and load_settings(rt.project).tests_in != "ci"
                    rebased = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                    if rebased != local:
                        self._add_step_sha(rec.ticket, rebased)
                if tested:
                    failure = await self._tested_or_undone(rec, f"origin/{base}", wt, local, holder)  # no git lock
                async with rt.git(holder):  # lock B: re-check, then reset or push
                    if failure is not None:
                        await asyncio.to_thread(git.reset_hard, wt, local)
                        self._fail(rec.ticket, main_sha)
                        self._event(rec, "error", f"Not retargeted: the tests failed after the rebase\n{failure}")
                        if force:
                            return False
                        raise _RetargetFix(f"tests fail after the rebase: {failure[:500]}", [])
                    if tested:
                        await asyncio.to_thread(git.fetch, base)
                        now = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                        here = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                        if now != main_sha or here != rebased or not self._idle(rec, own=True):
                            await asyncio.to_thread(git.reset_hard, wt, local)  # stale: the next poll redoes it
                            log.info("stack: dropped the retarget of #%s onto %s: it moved while the tests ran", rec.ticket, main_sha[:7])
                            return False
                    new_head = rebased
                    pr_before = await asyncio.to_thread(gh.get_pr, rec.pr.number) if rec.pr is not None else None
                    if remote and new_head != local:
                        await asyncio.to_thread(git.push, wt, rec.branch, True)
                    new_base_sha = await asyncio.to_thread(git.merge_base, f"origin/{base}", "HEAD", wt)
            except asyncio.CancelledError:
                stepped = False  # stopped in the middle (a restart): keep the record for the next start
                raise
            finally:
                if stepped:
                    self._clear_step(rec.ticket)  # finished: pushed, failed or dropped
                if mine:
                    self._working.discard(rec.ticket)
            if rec.pr is not None and pr_before is not None and pr_before.state == "open" and pr_before.base != base:
                # after the push: a retargeted PR on a branch that still holds the blocker's commits would show them
                await asyncio.to_thread(gh.update_pr_base, rec.pr.number, base)
        except _RetargetFix as fix:
            await self._retarget_fix(rec, base, fix)  # (the git lock and the worktree guard are free again)
            return False
        except wall_scope.WallRefused as refused:  # #1472: not a test failure (that would send the ticket to Fix)
            if force:
                raise ValueError(str(refused)) from refused  # `unstack`: the route answers with the text
            self._tell_refused(rec, "Not retargeted", refused)
            return False
        except (GitError, GitHubError) as exc:
            log.warning("stack: could not retarget #%s onto %s: %s", rec.ticket, base, exc)
            self._event(rec, "error", f"Not retargeted onto {base}: {exc}")
            return False
        fresh = rt.index.load(rec.ticket, rec.seq)
        was = fresh.stack_on
        unstack_record(fresh, base, new_base_sha)
        fresh.verified_sha = new_head if fresh.verified_sha else fresh.verified_sha
        self._store(fresh)
        if pr_before is not None and new_head != local:
            self._move_review_mark(fresh, pr_before, new_head)
        self._event(fresh, "stack.retargeted", f"Retargeted onto {base} (was stacked on #{was})", base=base, sha=new_head)
        rt._wake.set()
        return True

    async def _classify(self, rec: RunRecord, base: str, head: str, cwd: Any) -> tuple[RebasePreview, str]:
        """What a rebase of the branch at `head` onto `origin/<base>` drops and keeps: the preview and the `upstream` the
        rebase starts from. Read only. Blocking git calls run in threads."""
        from .manager.facts import carried_subjects  # local: the manager imports the runtime

        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        assert git is not None and gh is not None and rec.branch is not None
        ahead = await asyncio.to_thread(git.commits_ahead, f"origin/{base}", head, cwd)
        upstream, _carried, other = await asyncio.to_thread(carried_upstream, git, cwd, base, rec, ahead, head)
        below = await asyncio.to_thread(git.commits_ahead, f"origin/{base}", upstream, cwd)
        gone = {sha for sha, _s in below}
        dropped = [(sha, subject) for sha, subject in reversed(ahead) if sha in gone]
        kept = [(sha, subject) for sha, subject in reversed(ahead) if sha not in gone]
        out = RebasePreview(base=base, branch=rec.branch, dropped=dropped, kept=kept)
        if not dropped:
            return out, upstream
        out.blocker = other or rec.stack_on
        merged = False
        if out.blocker is not None:
            try:
                pr = await asyncio.to_thread(gh.find_pr, issue_branch(out.blocker))
            except GitHubError as exc:
                log.info("stack: could not read the PR of blocker #%s: %s", out.blocker, exc)
                pr = None
            if pr is None:
                latest = rt.index.latest_for_issue(out.blocker)
                state = latest.pr.state if latest is not None and latest.pr is not None else None
            else:
                state = pr.state
            merged = state == "merged"
        if merged:
            out.case = "carried_from_merged"
        else:
            out.case = "blocker_not_merged"
            who = f"#{out.blocker}" if out.blocker is not None else "another ticket"
            out.warnings.append(f"this PR no longer builds on {who}: its commits are dropped and {who} has not merged")
        for sha, subject, owner in carried_subjects(ahead, rec.ticket):
            if owner is not None and sha not in gone and not subject.startswith("Merge "):
                out.warnings.append(f"the kept commit {sha[:7]} is named for #{owner}: it stays")
        return out, upstream

    async def rebase_preview(self, rec: RunRecord) -> RebasePreview:
        """The same question as `rebase_onto_base`, answered without a worktree change, a push or a record (#1489).
        Raises ValueError when there is nothing to rebase (no PR, not open); GitError / GitHubError on a failed command."""
        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        if git is None or gh is None:
            raise ValueError("Not connected to git and GitHub")
        if not rec.branch or rec.pr is None:
            raise ValueError("The ticket has no PR: nothing to rebase")
        pr = await asyncio.to_thread(gh.get_pr, rec.pr.number)
        if pr.state != "open":
            raise ValueError(f"PR #{rec.pr.number} is {pr.state}: nothing to rebase")
        base = await self._rebase_base(rec, gh)
        async with rt.git(f"rebase preview of #{rec.ticket}"):
            await asyncio.to_thread(git.fetch, base)
            await asyncio.to_thread(git.fetch, rec.branch)
            preview, _upstream = await self._classify(rec, base, f"origin/{rec.branch}", None)
        return preview

    async def _rebase_base(self, rec: RunRecord, gh: Any) -> str:
        """The branch the PR of `rec` targets when it is not stacked: its umbrella's integration branch (a run-as-one
        sub-ticket), else the configured or default base branch."""
        from . import integration

        own = await asyncio.to_thread(integration.target_base, self.rt.engine, int(rec.ticket))
        return own or load_settings(self.rt.project).base_branch or (await asyncio.to_thread(gh.repo)).default_branch

    async def rebase_onto_base(self, rec: RunRecord) -> RebaseOutcome:
        """Move the run's own commits onto the base branch and drop the commits the branch carries from a blocker (the
        bottom-up move, by hand: `mifal issue rebase`, the board manager's `rebase_onto_base`, #473, #1489). The carried
        commits are the leading ones named for another ticket, or everything up to `stack_base_sha`; when nothing is
        carried it is a plain rebase. Runs the tests of the changed files between the rebase and the push when they run
        here (`tests_in` is not `ci`). Pushes with a lease, keeps the old head at `refs/mifal/replaced/<ticket>-<sha>`,
        clears the stack in the record and retargets the PR. A conflict or failed tests push nothing and are returned.
        Raises ValueError when it cannot be done now (the run is busy, no open PR, the local branch differs from
        GitHub); GitError / GitHubError on a failed command."""
        rt = self.rt
        git, gh = rt.ports.git, rt.ports.github
        if git is None or gh is None:
            raise ValueError("Not connected to git and GitHub")
        if not rec.branch or rec.pr is None:
            raise ValueError("The ticket has no PR: nothing to rebase")
        if not self._idle(rec):
            raise ValueError("The run is active: wait for it to stop")
        self._working.add(rec.ticket)  # (no await since `_idle`: nothing else can start on the worktree)
        stepped = False
        holder = f"rebase of #{rec.ticket} onto the base"
        try:
            pr = await asyncio.to_thread(gh.get_pr, rec.pr.number)
            if pr.state != "open":
                raise ValueError(f"PR #{rec.pr.number} is {pr.state}: nothing to rebase")
            base = await self._rebase_base(rec, gh)
            wt = rt.paths.worktree(rec.ticket)
            tested = False
            async with rt.git(holder):  # lock A: fetch, worktree, rebase
                await asyncio.to_thread(git.fetch, base)
                local = await self._prepare_worktree(rec, f"origin/{base}", remote=True, kind="retarget")
                if local is None:
                    raise ValueError(f"{rec.branch} differs from the PR on GitHub; resolve by hand")
                stepped = True
                preview, upstream = await self._classify(rec, base, "HEAD", wt)
                conflicted = await asyncio.to_thread(git.rebase_onto, wt, f"origin/{base}", upstream)
                if conflicted:
                    await asyncio.to_thread(git.rebase_abort, wt)
                    await asyncio.to_thread(git.reset_hard, wt, local)
                    self._event(rec, "error", f"Not rebased onto {base}: conflicts in {', '.join(conflicted[:5])}")
                    return RebaseOutcome(conflicts=conflicted, base=base, preview=preview)
                rebased = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                main_sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                tested = rebased != local and load_settings(rt.project).tests_in != "ci"
                if rebased != local:
                    self._add_step_sha(rec.ticket, rebased)
            try:
                failure = await self._tested_or_undone(rec, f"origin/{base}", wt, local, holder) if tested else None  # no git lock
            except asyncio.CancelledError:
                stepped = False  # stopped in the middle (a restart): keep the record for the next start
                raise
            except wall_scope.WallRefused as refused:  # #1472: the rebase is undone; the caller answers with the text
                raise ValueError(str(refused)) from refused
            async with rt.git(holder):  # lock B: re-check, then reset or push
                if failure is not None:
                    await asyncio.to_thread(git.reset_hard, wt, local)
                    self._event(rec, "error", f"Not rebased onto {base}: the tests failed after the rebase\n{failure}")
                    return RebaseOutcome(failure=failure, base=base, preview=preview)
                if tested:
                    await asyncio.to_thread(git.fetch, base)
                    now = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                    here = await asyncio.to_thread(git.rev_parse, "HEAD", wt)
                    if now != main_sha or here != rebased or not self._idle(rec, own=True):
                        await asyncio.to_thread(git.reset_hard, wt, local)
                        raise ValueError(f"{base} or the branch moved while the tests ran; nothing was pushed: try again")
                changed = rebased != local
                kept = ""
                if changed:
                    kept = f"refs/mifal/replaced/{rec.ticket}-{local[:7]}"
                    await asyncio.to_thread(git.keep_ref, kept, local)
                    await asyncio.to_thread(git.push, wt, rec.branch, True)
                new_base_sha = await asyncio.to_thread(git.merge_base, f"origin/{base}", "HEAD", wt)
            pr = await asyncio.to_thread(gh.get_pr, rec.pr.number)
            if pr.state == "open" and pr.base != base:
                await asyncio.to_thread(gh.update_pr_base, rec.pr.number, base)
        finally:
            if stepped:
                self._clear_step(rec.ticket)
            self._working.discard(rec.ticket)
        fresh = rt.index.load(rec.ticket, rec.seq)
        was = fresh.stack_on
        fresh.stack_on = fresh.stack_base_sha = fresh.stack_pr = None
        fresh.base_branch, fresh.base_sha = base, new_base_sha
        fresh.verified_sha = rebased if fresh.verified_sha and changed else fresh.verified_sha
        self._store(fresh)
        n = len(preview.dropped)
        self._event(fresh, "stack.retargeted", f"Rebased onto {base}: dropped {n} carried commit(s)"
                    + (f" (was stacked on #{was})" if was else ""), base=base, sha=rebased, kept=kept)
        return RebaseOutcome(dropped=n, head=rebased, kept_ref=kept, base=base, changed=changed, preview=preview)

    async def _retarget_fix(self, rec: RunRecord, base: str, fix: _RetargetFix) -> None:
        """The base merged but moving onto `base` conflicts (or its tests fail): the stack is over. Clear it and send the
        PR to a Fix (a `conflict` feedback run, which merges `origin/<base>` into the branch). When no Fix can start, the
        card is Can't merge with the reason, never "stacked" on a merged base."""
        rt = self.rt
        fresh = rt.index.load(rec.ticket, rec.seq)
        old_base = fresh.stack_base_sha
        was = fresh.stack_on
        fresh.stack_on = fresh.stack_base_sha = fresh.stack_pr = None
        self._store(fresh)
        where = f"#{was} merged and moving onto {base} {fix.problem}"
        note = f"{where}; rebase onto origin/{base}" + (f" from {old_base[:7]}" if old_base else "")
        if fresh.pr is None or fresh.workflow_id is None:
            return
        try:
            feedback = FeedbackRef(
                kind="conflict", pr_number=fresh.pr.number, review_id=0, reviewer="mifal stack", submitted_at=now_iso(),
                note=note,
            )
            detail = await asyncio.to_thread(rt.ports.github.get_issue, int(rec.ticket))  # type: ignore[union-attr]
            async with rt.issue_guard(int(rec.ticket)):
                with origin.acting("stack", "stack"):
                    rt.create_run("feedback", rec.ticket, detail, workflow_id=fresh.workflow_id, feedback=feedback)
            self._event(fresh, "info", f"Moving onto {base} {fix.problem}: sent to Fix")
        except Exception as exc:  # the max-runs limit, an inactive workflow, GitHub: the card must say why it is stuck
            log.warning("stack: no Fix for #%s after its base merged: %s", rec.ticket, exc)
            self._event(fresh, "error", f"Moving onto {base} {fix.problem}; no Fix could start: {exc}")
            from .. import merge_manager  # local: merge_manager -> board -> runtime

            try:  # the head the note is about: a later head (a hand-made rebase) makes the note stale
                head = (await asyncio.to_thread(rt.ports.github.get_pr, fresh.pr.number)).head_sha  # type: ignore[union-attr]
            except Exception as head_exc:  # noqa: BLE001 - without it the note stays until a new run
                log.info("stack: could not read the head of PR #%s: %s", fresh.pr.number, head_exc)
                head = ""
            merge_manager.remember_retarget_conflict(
                rt.engine, int(rec.ticket), fresh.seq, f"Can't merge: moving onto {base} {fix.problem}", head=head)
            rt.bus.board()
        rt._wake.set()

    # ---- blocker failure ---------------------------------------------------------------------

    async def _pause_failed(self) -> None:
        for rec in self.stacked_runs():
            if rec.stack_hold is not None or rec.stack_on is None:
                continue
            blocker = self.rt.index.latest_for_issue(rec.stack_on)
            if blocker is not None and is_failed_or_cancelled(blocker.status):
                await self.pause(rec.stack_on)

    async def pause(self, blocker: int) -> int:
        """Pause every run stacked on `blocker`, directly and further up ("Blocker #N failed"). Returns how many."""
        paused = 0
        for rec in self.walk(self.stacked_runs(), blocker):
            if rec.stack_hold is not None or is_failed_or_cancelled(rec.status):
                continue
            await self._hold(rec, StackHold(blocker=blocker, reason=f"Blocker #{blocker} failed", since=now_iso()))
            paused += 1
        if not self._lock.locked():  # called from the tick, `tick` drains after it released the lock
            await self._drain()
        return paused

    async def _hold(self, rec: RunRecord, hold: StackHold) -> None:
        rt = self.rt
        key = (rec.ticket, rec.seq)
        task, executor = rt._run_tasks.get(key), rt._executors.get(key)
        if task is not None and executor is not None:
            executor.pause_with_hold(hold)  # the executor ends `waiting` itself (no failed label)
            self._waits.append(task)  # waited for by `_drain`, outside the tick's lock (#780)
            return
        fresh = rt.index.load(rec.ticket, rec.seq)
        if is_live(fresh.status):  # no executor: stop it on the files
            rt._end_unstarted(fresh, HOLD_REASONS[hold.kind], hold.reason, status="cancelled")
            fresh = rt.index.load(rec.ticket, rec.seq)
            fresh.status, fresh.finished_at = "waiting", None
        fresh.stack_hold = hold
        if hold.kind == "inspector":
            self._event(fresh, "run.held", hold.reason, umbrella=hold.umbrella)
        else:
            self._event(fresh, "stack.paused", hold.reason, blocker=hold.blocker)
        self._store(fresh)

    async def hold_run(self, rec: RunRecord, hold: StackHold) -> RunRecord:
        """Hold one run for a reason that is not a failed blocker (the umbrella inspector's pause, approved by the
        owner): a live run stops at once and ends `waiting`; `release_hold` lets it go on."""
        async with self._lock:
            await self._hold(rec, hold)
        await self._drain()
        fresh = self.rt.index.load(rec.ticket, rec.seq)
        if fresh.stack_hold is None:  # the run parked on its own just before the signal: the hold goes on its files
            fresh.stack_hold = hold
            self._event(fresh, "run.held", hold.reason, umbrella=hold.umbrella)
            self._store(fresh)
        return fresh

    async def release_hold(self, number: int) -> RunRecord:
        """Clear an inspector hold (Resume / Undo). A stack hold is refused: it has its own three actions."""
        rec = self.rt.index.latest_for_issue(number)
        if rec is None:
            raise LookupError(f"Issue #{number} has no runs")
        if rec.stack_hold is None or rec.stack_hold.kind != "inspector":
            raise ValueError(f"The run of #{number} is not paused by the umbrella inspector")
        async with self._lock:
            await self._resume(rec)
        return self.rt.index.latest_for_issue(number) or rec

    def _healthy(self, blocker: int) -> bool:
        latest = self.rt.index.latest_for_issue(blocker)
        return (
            latest is not None and latest.status == "succeeded" and latest.stack_hold is None
            and (latest.pr is None or latest.pr.state != "closed")
        )

    async def _resume_healed(self) -> None:
        for rec in self.stacked_runs():
            if rec.stack_hold is not None and rec.stack_hold.kind == "stack" and self._healthy(rec.stack_hold.blocker):
                await self._resume(rec)

    async def _resume_lanes(self) -> None:
        """#1584: a lane that paused for another lane goes on when every lane it waits for is merged (or closed). It takes the
        shared branch in first (`umbrella_lanes.take_in`), which also clears its entry. A run that is still ending, an umbrella that
        is on hold and a lane that waits for a lane that failed stay as they are."""
        rt = self.rt
        for umbrella, ticket in lane_waits.finished_waits(rt.engine, rt.index):
            rec = rt.index.latest_for_issue(ticket)
            if (
                rec is None or rec.stack_hold is None or rec.stack_hold.kind != "lane" or (rec.ticket, rec.seq) in rt._run_tasks
                or integration.on_hold(rt.engine, umbrella)
            ):
                continue
            await self._resume(rec, f"Lane #{rec.stack_hold.blocker} is merged: takes in the shared branch and goes on")

    async def _resume(self, rec: RunRecord, why: str | None = None) -> None:
        """Clear the hold. A run that was stopped in the middle (`waiting`, no review) continues as a resumed run."""
        rt = self.rt
        fresh = rt.index.load(rec.ticket, rec.seq)
        hold, fresh.stack_hold = fresh.stack_hold, None
        parked = fresh.status == "waiting" and fresh.waiting_step is None
        if parked:
            end_wait(fresh)
            fresh.status, fresh.finished_at = "cancelled", now_iso()
        if hold is not None and hold.kind == "inspector":
            self._event(fresh, "run.released", "The umbrella inspector's pause was lifted: resumed")
        elif why is not None:
            self._event(fresh, "stack.resumed", why)
        else:
            self._event(fresh, "stack.resumed", f"Blocker #{hold.blocker if hold else '?'} passed review again: resumed")
        self._store(fresh)
        if not parked:
            return
        detail = await rt._fresh_issue(int(fresh.ticket))
        try:
            async with rt.issue_guard(int(fresh.ticket)):
                with origin.acting("stack", "stack"):
                    rt.create_run("issue", fresh.ticket, detail, resume=fresh, started_action="resume")
        except ValueError as exc:  # stopped between two steps: nothing to resume from
            log.warning("stack: could not resume #%s: %s", fresh.ticket, exc)
            if hold is not None and hold.kind in ("inspector", "lane"):  # the pause was not a failure: start the run again, do not fail it
                try:
                    with origin.acting("stack", "stack"):
                        await rt.retry_issue(int(fresh.ticket), "scratch", ask_replace=False)
                    return
                except (ValueError, LookupError) as again:
                    log.warning("stack: could not restart #%s: %s", fresh.ticket, again)
            fresh.status = "failed"
            self._store(fresh)

    # ---- the three actions on a paused run ---------------------------------------------------

    def _paused(self, number: int) -> RunRecord:
        rec = self.rt.index.latest_for_issue(number)
        if rec is None:
            raise LookupError(f"Issue #{number} has no runs")
        if rec.stack_on is None or rec.stack_hold is None or rec.stack_hold.kind != "stack":
            raise ValueError(f"The run of #{number} is not paused on a failed blocker")
        return rec

    async def retry_blocker(self, number: int) -> Any:
        """Retry the failed blocker's run; the stack resumes when it passes review again (the tick sees it)."""
        rec = self._paused(number)
        assert rec.stack_hold is not None
        blocker = rec.stack_hold.blocker
        from .engine import MoveRefused

        try:
            return await self.rt.retry_issue(blocker, "resume")
        except MoveRefused as exc:
            if exc.code != "retries_exhausted":
                raise
            # Resume would replay the used-up review rounds: one more round, else from scratch. One try each.
            try:
                return await self.rt.send_back(blocker, "One more review round: fix the findings left from the last round.")
            except MoveRefused:
                return await self.rt.retry_issue(blocker, "scratch", ask_replace=False)
        except ValueError as exc:
            if "nothing to resume" not in str(exc):
                raise
            return await self.rt.retry_issue(blocker, "scratch", ask_replace=False)

    async def unstack(self, number: int) -> RunRecord:
        """Rebase the run onto the base branch and continue it as a normal run. The runs stacked on it now wait for
        this one (their hold points at it)."""
        rec = self._paused(number)
        async with self._lock:
            if not await self.retarget(rec, force=True):
                raise ValueError(f"#{number} could not be rebased onto the base branch (see its run events)")
            above = self.walk(self.stacked_runs(), number)
            for up in above:
                fresh = self.rt.index.load(up.ticket, up.seq)
                fresh.stack_hold = StackHold(
                    blocker=number, reason=f"Waiting for #{number}, which left the stack", since=now_iso())
                self._store(fresh)
            await self._resume(rec)
        return self.rt.index.latest_for_issue(number) or rec

    async def cancel_stack(self, number: int) -> list[RunRecord]:
        """Cancel every run stacked on the failed blocker of this paused run (this one included)."""
        rec = self._paused(number)
        assert rec.stack_hold is not None
        victims = [r for r in self.walk(self.stacked_runs(), rec.stack_hold.blocker)
                   if r.stack_hold is not None and r.stack_hold.kind == "stack"]
        out: list[RunRecord] = []
        async with self._lock:
            for victim in reversed(victims):  # the top first: nothing is left stacked on a run that is gone
                fresh = self.rt.index.load(victim.ticket, victim.seq)
                fresh.stack_hold = None
                self._store(fresh)
                await self.rt._cancel_record(fresh, int(fresh.ticket))
                out.append(self.rt.index.load(victim.ticket, victim.seq))
        return out
