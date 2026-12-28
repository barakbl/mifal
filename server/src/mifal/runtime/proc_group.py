"""Run one command and end everything it started (#1482).

Playwright starts a `webServer` in a group of its own and only stops it when it gets SIGINT; a plain SIGKILL for the
group of Playwright leaves the server running for weeks. `run` starts a command in a session of its own with a
`MIFAL_JOB` of its own, and `end` finds all that belongs to it (the job's mark and the process tree, taken before the
first signal), sends SIGTERM to all of it at once, gives it `STEP_GRACE_S` and then sends SIGKILL to what is left, also
what has a group of its own or lost its parent. `end` runs at a timeout, at a cancel, at any error and at a normal end.

`work(...)` is the same mark for a piece of work in the service (a merge stage, a design check, the phone shots of a
step): the programs started inside carry the mark, a cancel is told to the thread that waits for them, and the sweep
(`leftovers.left_over`) knows the work is still live."""

from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import signal
import subprocess
import threading
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import leftovers
from .leftovers import JOB_VAR, STEP_GRACE_S, Proc

log = logging.getLogger("mifal.proc_group")
#: how long a waiting `run` looks away from the process between two looks at the clock and at a cancel
SLICE_S = 0.1


class Cancelled(Exception):
    """The work this command belongs to was cancelled: the command was ended and no result exists."""


# ---- ending a job ---------------------------------------------------------------------------------------


def _row_proc(row: leftovers.Row, job: str) -> Proc:
    return Proc(row.pid, row.ppid, "", "", "", row.cpu, row.elapsed_s, row.command, row.started, row.rss_kb, "", job)


def snapshot(pid: int, job: str, *, leader_alive: bool) -> tuple[list[Proc], bool]:
    """Everything of one job: the programs with its mark, the leader and its process group (only while the leader has not
    been reaped: its number is then still its own), and all that run below them. The flag says that the process table
    could be read."""
    me = os.getpid()
    found = {p.pid: p for p in leftovers.scan(job=job)}
    table = leftovers.read_table()
    if leader_alive:
        if pid in table and pid not in found:
            found[pid] = _row_proc(table[pid], job)
        for row in table.values():
            if row.pgid == pid and row.pid not in found and row.pid not in (me, 0, 1):
                found[row.pid] = _row_proc(row, job)
    found.pop(me, None)
    return leftovers.with_descendants(list(found.values()), table), bool(table)


def _group_signal(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


def _group_empty(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def end(
    pid: int, job: str, *, leader_running: Callable[[], bool], grace_s: float = STEP_GRACE_S,
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
) -> list[Proc]:
    """End the command `pid` (our child, not reaped yet when `leader_running()`) and everything of its `job`: SIGTERM to
    all at once, up to `grace_s` to stop, SIGKILL to what is left. Blocking: call it from a thread. Never raises.
    `leader_running` reads the leader's exit from its `Popen` or asyncio object: `leftovers._alive` reaps the child and
    would take its exit code away. Returns what was signalled."""
    try:
        running = leader_running()
        procs, readable = snapshot(pid, job, leader_alive=running)
        net = running or not readable  # the group is the net for a leader that is still there, or a table that cannot be read
        if net:
            _group_signal(pid, signal.SIGTERM)

        def alive(p: int) -> bool:
            return leader_running() if p == pid else leftovers._alive(p)

        signalled = leftovers.stop(procs, grace_s, alive=alive, sleep=sleep, clock=clock)
        if not readable:  # nothing could be listed: give the group the same time, then SIGKILL for all that is left
            deadline = clock() + grace_s
            while not _group_empty(pid) and clock() < deadline:
                sleep(0.05)
            _group_signal(pid, signal.SIGKILL)
        elif leader_running():
            _group_signal(pid, signal.SIGKILL)
        # one more look: a teardown or a restarting server may have started something while the others stopped
        again, _ = snapshot(pid, job, leader_alive=leader_running())
        if again:
            signalled += leftovers.stop(again, 0.0, alive=alive, sleep=sleep, clock=clock)
        return signalled
    except Exception:  # noqa: BLE001 - the end of a command never fails the step that waits for it
        log.exception("could not end the programs of job %s", job)
        if leader_running():
            _group_signal(pid, signal.SIGKILL)
        return []


async def end_async(proc: Any, job: str, grace_s: float = STEP_GRACE_S) -> None:
    """`end` for an asyncio subprocess, in a thread; it finishes even when the awaiting task is cancelled."""
    import asyncio

    await asyncio.shield(asyncio.to_thread(
        end, proc.pid, job, leader_running=lambda: proc.returncode is None, grace_s=grace_s))


def job_env(env: dict[str, str], mark: dict[str, str] | None = None) -> tuple[dict[str, str], str]:
    """`env` with the mark of the current `work(...)` (or the given `mark`, which wins) and a fresh `MIFAL_JOB`: for a
    command that is started by its caller and ended with `end` / `end_async`. Returns (environment, job)."""
    w = current()
    job = uuid.uuid4().hex[:12]
    return {**env, **(w.env if w is not None else {}), **(mark or {}), JOB_VAR: job}, job


# ---- work of the service ---------------------------------------------------------------------------------


@dataclass
class Work:
    """The mark of one piece of work and the flag that says it was cancelled."""

    env: dict[str, str]
    cancelled: threading.Event = field(default_factory=threading.Event)

    def is_cancelled(self) -> bool:
        return self.cancelled.is_set()


_current: contextvars.ContextVar[Work | None] = contextvars.ContextVar("mifal_work", default=None)
_live: Counter[tuple[str, str]] = Counter()
_live_lock = threading.Lock()


def current() -> Work | None:
    return _current.get()


def is_live(run: str, step: str) -> bool:
    """True while a `work(...)` of this run and step is open in this process."""
    with _live_lock:
        return _live[(run, step)] > 0


def mark_live(run: str, step: str) -> None:
    """For work that is not an `async with work(...)` (a thread that makes its own mark): the sweep leaves it alone."""
    with _live_lock:
        _live[(run, step)] += 1


def unmark_live(run: str, step: str) -> None:
    with _live_lock:
        _live[(run, step)] -= 1
        if _live[(run, step)] <= 0:
            del _live[(run, step)]


@contextlib.asynccontextmanager
async def work(
    ticket: str, seq: int | str, step: str, root: Path | str, home: Path | str | None = None, also: tuple[str, ...] = (),
) -> AsyncIterator[Work]:
    """Programs started inside (in a thread too: `asyncio.to_thread` copies the context) carry the step's mark. At the
    end, or a cancel, the thread that is still waiting for one is told to end it."""
    env = leftovers.marker_env(ticket, int(seq), step, root, home)
    w = Work(env)
    keys = [(env[leftovers.RUN_VAR], name) for name in (step, *also)]  # `also`: other step ids the same work marks
    for run_id, name in keys:
        mark_live(run_id, name)
    token = _current.set(w)
    try:
        yield w
    finally:
        w.cancelled.set()
        _current.reset(token)
        for run_id, name in keys:
            unmark_live(run_id, name)


# ---- running a command -------------------------------------------------------------------------------------


def run(
    cmd: list[str], cwd: Path | str | None, env: dict[str, str], timeout: float | None = None, *, stdout: Any = None,
    stderr: Any = None, stdin: Any = None, cancelled: Callable[[], bool] | None = None,
    clock: Callable[[], float] = time.monotonic, grace_s: float = STEP_GRACE_S,
) -> int:
    """Start `cmd` in a session of its own, wait for it, and end all that it started: at the timeout
    (`subprocess.TimeoutExpired`), at a cancel (`Cancelled`), at any error and at a normal end. Returns its exit code.
    `OSError` when it cannot start. The environment gets the mark of the current `work(...)` and a `MIFAL_JOB`."""
    w = current()
    if cancelled is None and w is not None:
        cancelled = w.is_cancelled
    if cancelled is not None and cancelled():
        raise Cancelled()
    job = uuid.uuid4().hex[:12]
    full = {**env, **(w.env if w is not None else {}), JOB_VAR: job}
    proc = subprocess.Popen(cmd, cwd=cwd, env=full, stdout=stdout, stderr=stderr, stdin=stdin, start_new_session=True)

    def finish() -> None:
        end(proc.pid, job, leader_running=lambda: proc.poll() is None, grace_s=grace_s)
        proc.wait()

    deadline = None if timeout is None else clock() + timeout
    try:
        while True:
            try:
                code = proc.wait(timeout=SLICE_S)
                break
            except subprocess.TimeoutExpired:
                pass
            if cancelled is not None and cancelled():
                raise Cancelled()
            if deadline is not None and clock() >= deadline:
                raise subprocess.TimeoutExpired(cmd, timeout)  # type: ignore[arg-type]
    except BaseException:
        finish()
        raise
    finish()  # a normal end: what the command left running goes too
    return code
