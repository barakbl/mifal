"""The time of a long agent step (#1405).

A step that reaches its time limit used to be stopped and the run failed, also when the step went well. Now the step is
checked shortly before the limit, from facts (no model call): when it makes progress it is extended by itself, at most
twice; when it is unclear a person is asked while the agent keeps working; when it goes in circles or has done nothing
for a long time it is stopped. A stopped step does not fail the run: the run waits and only a person gives more time.

`decide` is the pure part. `TimeWatch` holds what the check sees (the trace and the worktree) and the clock; `run_timed`
replaces the one `asyncio.wait` of a runner. The clock and the sleep are injected, so a test lets hours pass at once."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..schemas import StepTime, StepTimeAsk, StepTimeView, TraceEntry
from ..vcs import git_safe

log = logging.getLogger(__name__)

#: the check comes this long before the limit: 1/8 of it, at least 2 and at most 15 minutes
MARGIN_MIN_S, MARGIN_MAX_S = 120, 900
#: an automatic extension is the step's own limit, at most this long
MAX_EXTENSION_S = 3600
#: an extension that the run's limits cut below this is not given: a step must not get a few seconds
MIN_EXTENSION_S = 300
#: an unclear step keeps working this long past its limit while it waits for an answer
ASK_GRACE_S = 1800
#: a command that ran this long counts for "the same long command again and again"
LONG_COMMAND_S = 300
REPEATS = 3
#: no trace entry and no file change for this long (or for the margin, when that is longer) is "nothing happened"
STUCK_MIN_S = 1200
#: the longest wait between two looks at the clock (a runner waits for its driver meanwhile)
POLL_S = 30.0
#: kept so that the run's own duration watchdog (which ends the run) is never the first to stop an extended step
RUN_CAP_SLACK_S = 60

Kind = Literal["progress", "unclear", "circles", "stuck"]
#: why a call was stopped before it finished: a `ParkReason`, or "update" (a mifal update waits for this step), or "stop"
#: (a person said "Stop here" while the step still ran)
StopReason = Literal["circles", "stuck", "unclear", "limit", "update", "stop"]


def margin_s(limit_s: int) -> int:
    """How long before the end the check runs; never so early that it comes before half of the limit."""
    return int(min(max(limit_s / 8, MARGIN_MIN_S), MARGIN_MAX_S, limit_s / 2))


def normalise(command: str) -> str:
    return re.sub(r"\s+", " ", command).strip()


@dataclass(frozen=True)
class Facts:
    """What the check sees."""

    #: the worktree changed since the last check (HEAD or a changed file), and how many files differ from HEAD
    files_changed_now: bool = False
    files_total: int = 0
    #: tool results since the last check
    new_results: int = 0
    #: seconds since the last trace entry or file change
    idle_s: float = 0.0
    command_running: bool = False
    #: the same long command ran this often with no file change in between (see `TimeWatch.repeats`)
    repeats: int = 0
    repeated_command: str = ""
    margin_s: int = MARGIN_MIN_S


@dataclass(frozen=True)
class Decision:
    kind: Kind
    reason: str


def decide(f: Facts) -> Decision:
    """The decision of the check, in this order: circles, stuck, progress, unclear."""
    if f.repeats >= REPEATS:
        return Decision("circles", f"it ran `{f.repeated_command[:80]}` {f.repeats} times with no file changed in between")
    if not f.command_running and f.idle_s >= max(f.margin_s, STUCK_MIN_S):
        return Decision("stuck", f"nothing happened for {int(f.idle_s // 60)} minutes")
    if f.files_changed_now or f.new_results > 0:
        why = "files changed" if f.files_changed_now else "new tool results"
        return Decision("progress", why)
    return Decision("unclear", "no file changed and no new result since the last check")


@dataclass
class Snapshot:
    """The worktree at one moment: HEAD and the changed files with their size and time."""

    head: str = ""
    files: frozenset[tuple[str, int, int]] = frozenset()

    @property
    def count(self) -> int:
        return len(self.files)


def git_snapshot(worktree: Path) -> Snapshot:
    """`git status` of the worktree as a `Snapshot`; empty when git cannot be asked (never raises)."""
    try:
        head = git_safe.run(  # noqa: S603
            ["git", "rev-parse", "HEAD"], cwd=worktree, capture_output=True, text=True, timeout=20, check=False,
        ).stdout.strip()
        out = git_safe.run(  # noqa: S603
            # The watch runs beside the CI step's git writes (merge, reset, commit): it must not take `index.lock`.
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=worktree, capture_output=True, timeout=20, check=False,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("could not read the worktree for the time check: %s", exc)
        return Snapshot()
    files: set[tuple[str, int, int]] = set()
    parts = out.split("\0")
    skip = False
    for part in parts:
        if skip:  # the old name of a rename
            skip = False
            continue
        if len(part) < 4:
            continue
        if part[0] in "RC":
            skip = True
        path = part[3:]
        try:
            st = (worktree / path).stat()
            files.add((path, st.st_mtime_ns, st.st_size))
        except OSError:
            files.add((path, 0, 0))  # deleted
    return Snapshot(head, frozenset(files))


@dataclass
class _Run:
    command: str
    started: float
    ended: float | None = None
    snap: Snapshot | None = None

    def long(self, now: float) -> bool:
        return ((self.ended if self.ended is not None else now) - self.started) >= LONG_COMMAND_S


_EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})


@dataclass
class Ended:
    """How `run_timed` ended: the driver finished, or the call must be stopped for `reason`."""

    reason: StopReason | None = None


@dataclass
class TimeWatch:
    """One agent call under a time limit. `state` is the node's saved `StepTime`; `on_*` hooks tell the executor."""

    state: StepTime
    limit_s: int
    worktree: Path | None = None
    clock: Callable[[], float] = field(default=lambda: 0.0)
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)
    snapshot: Callable[[Path], Snapshot] = git_snapshot
    #: seconds of the run's duration that are left, and whether the run's cost limit still has room
    run_left_s: Callable[[], float] = field(default=lambda: float("inf"))
    cost_ok: Callable[[], bool] = field(default=lambda: True)
    #: a mifal update waits for the running steps
    update_waiting: Callable[[], bool] = field(default=lambda: False)
    max_extensions: int = 2
    #: no check, no extension: the step stops at its limit (a call that a person approved, or `agent_extensions` 0)
    auto: bool = True
    on_extended: Callable[[int, int], None] | None = None
    on_ask: Callable[[StepTimeAsk], None] | None = None
    on_answered: Callable[[int], None] | None = None

    def __post_init__(self) -> None:
        self.start = self.clock()
        self.stopped: StopReason | None = None
        self.checked = False
        self._last_snap: Snapshot | None = None
        self._runs: list[_Run] = []
        self._open: dict[str, _Run] = {}
        self._results = 0
        self._results_at_check = 0
        self._last_entry = self.start
        self._note: str | None = None
        self._answer: tuple[Literal["extend", "stop"], int] | None = None
        #: set by `answer`: `run_timed` wakes at once instead of at the next poll
        self.wake = asyncio.Event()
        self.session_id: str | None = None
        self.last_decision: Decision | None = None
        if self.worktree is not None:
            self._last_snap = self.snapshot(self.worktree)

    # ---- what the runner tells ----------------------------------------------------------------

    def observe(self, entry: TraceEntry) -> None:
        """Take one trace entry: the last tool results, the commands that run, the edits."""
        now = self.clock()
        self._last_entry = now
        if entry.kind == "tool_use" and entry.tool_use_id:
            command = (entry.input or {}).get("command") if entry.tool == "Bash" else None
            if isinstance(command, str):
                run = _Run(normalise(command), now)
                self._open[entry.tool_use_id] = run
                self._runs.append(run)
        elif entry.kind == "tool_result":
            self._results += 1
            run = self._open.pop(entry.tool_use_id or "", None)
            if run is not None:
                run.ended = now
                if run.long(now) and self.worktree is not None:
                    run.snap = self.snapshot(self.worktree)  # what the files were when it ended

    def set_session(self, session_id: str | None) -> None:
        if session_id:
            self.session_id = session_id
            self.state.session_id = session_id

    def take_note(self) -> str | None:
        """The text for the agent about its new limit (once); None when there is none."""
        note, self._note = self._note, None
        return note

    # ---- the person's answer while the step runs -----------------------------------------------

    def answer(self, choice: Literal["extend", "stop"], minutes: int = 0) -> None:
        self._answer = (choice, minutes)
        self.wake.set()

    # ---- time -----------------------------------------------------------------------------------

    def elapsed(self) -> float:
        return self.clock() - self.start

    @property
    def deadline_s(self) -> float:
        """The end of the call in seconds from its start: the limit, or the end of the grace time of an open question."""
        ask = self.state.ask
        return self.limit_s + (self._grace() if ask is not None else 0)

    def _grace(self) -> float:
        return float(ASK_GRACE_S)

    def seconds_to_next(self) -> float:
        t = self.elapsed()
        ahead = [self.deadline_s - t]
        if not self.checked:
            ahead.append(self.limit_s - margin_s(self.limit_s) - t)
        cap = POLL_S if self.state.ask is not None else POLL_S * 4  # an open question: look often (below RUN_CAP_SLACK_S)
        return max(0.0, min(min(ahead), cap))

    async def tick(self) -> StopReason | None:
        """Look at the clock and what is due. A reason means: stop the call."""
        if self._answer is not None:
            choice, minutes = self._answer
            self._answer = None
            if choice == "stop":
                return self._stop("stop")
            self._grant(minutes * 60)
        t = self.elapsed()
        if not self.checked and t >= self.limit_s - margin_s(self.limit_s):
            self.checked = True
            reason = await self._check(t)
            if reason is not None:
                return self._stop(reason)
        if self.state.ask is not None:
            if t >= self.deadline_s or (t >= self.limit_s and self.run_left_s() <= RUN_CAP_SLACK_S):
                return self._stop("unclear")
        elif t >= self.limit_s:
            return self._stop("limit")
        return None

    def _stop(self, reason: StopReason) -> StopReason:
        self.stopped = reason
        return reason

    def _grant(self, seconds: int) -> None:
        """A person gave time while the step runs: it is the new limit; no more checks or automatic extensions."""
        over = int(max(self.elapsed() - self.limit_s, 0))  # given in the grace time: count from now, not from the old limit
        self.limit_s += over + seconds
        self.state.limit_s += over + seconds
        self.state.extra_s += seconds
        self.state.ask = None
        self.auto = False
        self._note = _note_text(self.limit_s - self.elapsed())
        if self.on_answered is not None:
            self.on_answered(seconds)

    async def _check(self, t: float) -> StopReason | None:
        if self.update_waiting():  # a mifal update waits for this step: it pauses here and goes on after the restart
            return "update"
        if not self.auto:
            return None
        facts = await self._facts(t)
        d = self.last_decision = decide(facts)
        if d.kind in ("circles", "stuck"):
            return d.kind
        if self.state.extensions >= self.max_extensions:
            return None  # the limit comes: the step stops there and the person is asked
        if d.kind == "progress":
            add = self._extension_room(t)
            if add > 0:
                self._extend(add)
                self.checked = False  # one more check before the new limit
            return None
        ask = StepTimeAsk(
            asked_at="", until="", reason=f"{d.reason}; the step has {int(max(self.limit_s - t, 0) // 60)} minutes left",
        )
        self.state.ask = ask
        if self.on_ask is not None:
            self.on_ask(ask)
        return None

    def _extension_room(self, t: float) -> int:
        """Seconds an automatic extension may add: the step's own limit (at most an hour), within what the run's duration
        and cost limits still allow; 0 when there is no room."""
        if not self.cost_ok():
            return 0
        add = min(self.state.base_s or self.limit_s, MAX_EXTENSION_S)
        left = self.run_left_s() - max(self.limit_s - t, 0) - RUN_CAP_SLACK_S
        room = int(min(add, left))
        return room if room >= MIN_EXTENSION_S else 0

    def _extend(self, add: int) -> None:
        self.limit_s += add
        st = self.state
        st.extensions += 1
        st.extra_s += add
        st.limit_s += add
        st.ask = None
        self._note = _note_text(self.limit_s - self.elapsed())
        if self.on_extended is not None:
            self.on_extended(add, st.extensions)

    async def _facts(self, t: float) -> Facts:
        snap = await asyncio.to_thread(self.snapshot, self.worktree) if self.worktree is not None else Snapshot()
        before = self._last_snap
        changed = before is not None and snap != before
        self._last_snap = snap
        now = self.clock()
        running = any(r.ended is None for r in self._runs)
        repeats, command = self.repeats(now, snap)
        idle = now - self._last_entry
        if changed:
            idle = 0.0
        facts = Facts(
            files_changed_now=changed, files_total=snap.count, new_results=self._results - self._results_at_check,
            idle_s=idle, command_running=running, repeats=repeats, repeated_command=command,
            margin_s=margin_s(self.limit_s),
        )
        self._results_at_check = self._results
        return facts

    def repeats(self, now: float, current: Snapshot | None = None) -> tuple[int, str]:
        """How often the latest long command ran again and again with no file change in between: the trailing runs of
        the same text (a long run that is still going counts), where the files at the end of each are the same.
        `current` is the worktree now: it stands for the end of a run that still goes, and a file changed since the
        last run ended means the agent works on something (no circles)."""
        long_runs = [r for r in self._runs if r.long(now)]
        if not long_runs:
            return 0, ""
        last = long_runs[-1]
        snap = last.snap if last.ended is not None else current
        if last.ended is not None and last.snap is not None and current is not None and current != last.snap:
            return 0, last.command
        count = 0
        for r in reversed(long_runs):
            if r.command != last.command or (r.snap is not None and snap is not None and r.snap != snap):
                break
            count += 1
        return count, last.command


def _note_text(left_s: float) -> str:
    return (
        f"Your time limit changed: you now have about {max(int(left_s // 60), 1)} minutes left. "
        "Finish the most important work first and keep commands short."
    )


async def run_timed(driver: asyncio.Future[Any], watch: TimeWatch) -> Ended:
    """Wait for `driver` while the watch looks at the clock. Ends when the driver is done or the watch says stop."""
    while True:
        timer = asyncio.ensure_future(watch.sleep(watch.seconds_to_next()))
        woken = asyncio.ensure_future(watch.wake.wait())
        try:
            await asyncio.wait({driver, timer, woken}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (timer, woken):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        watch.wake.clear()
        if driver.done():
            return Ended()
        reason = await watch.tick()
        if reason is not None:
            return Ended(reason)


def view_of(state: StepTime, node_name: str, max_extensions: int, *, waiting: bool) -> StepTimeView:
    return StepTimeView(
        step_id=state.step_id, node_name=node_name, base_s=state.base_s, extra_s=state.extra_s,
        extensions=state.extensions, max_extensions=max_extensions, asking=state.ask is not None, waiting=waiting,
    )


def view_for(record: Any) -> StepTimeView | None:
    """What the card and the run summary show: the step that runs with more time than its limit, asks, or waits for a person."""
    best: tuple[int, StepTimeView] | None = None
    for node_id, st in record.step_time.items():
        step = next((s for s in record.steps if s.id == st.step_id), None)
        if step is None:
            continue
        waiting = any(
            s.status == "waiting" and s.review is not None and s.review.kind == "more_time" and s.review.target == node_id
            for s in record.steps
        )
        if not (waiting or (step.status == "running" and (st.extra_s or st.ask is not None))):
            continue
        view = view_of(st, step.node_name, record.limits.agent_extensions, waiting=waiting)
        if best is None or step.index > best[0]:
            best = (step.index, view)
    return best[1] if best else None


def limit_text(state: StepTime) -> str:
    """"2 h + 1 h, extension 1 of 2" (the card and the run page)."""
    def hours(s: int) -> str:
        m = round(s / 60)
        return f"{m // 60} h" if m >= 60 and m % 60 == 0 else f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
    text = hours(state.base_s)
    if state.extra_s:
        text += f" + {hours(state.extra_s)}"
    return text

