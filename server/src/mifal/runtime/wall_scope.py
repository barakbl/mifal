"""Entering and leaving a wall outside a step's own run (#1472, docs/security.md).

`RunExecutor._execute` puts a wall around each step. The same wall is needed wherever else mifal runs code that an
agent wrote: the merge stage (its Coder and its test runs), the checks of an umbrella's shared branch. They call
`around()` with the project, so one place decides: the repo's setting, whether the wall can start, the denial
counter. `on` and it cannot start: `WallRefused` (never a silent run without the wall). No FastAPI.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import time
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from pathlib import Path

from . import wall, wall_watch


class WallRefused(Exception):
    """The wall is `on` and cannot start. `str(exc)` is the one-line `error: ... next: ...` text."""


def enter_sync(
    mode: str, home: Path | None, name: str, *, reopen: Sequence[str | Path] = (), fake: bool = False,
    warn: Callable[[str], None] = lambda text: None,
) -> wall.Wall | None:
    """Start the wall of `name` (a folder `<home>/wall/<name>-<tag>/`, unique even when two repos use one name). None when there is none to run (`off`, a fake run, no home,
    or `report` on a system that cannot count: its `warn` text names why). Raises `WallRefused` when it is `on` and cannot start. Blocking: a thread."""
    if mode == "off" or home is None:
        return None
    if fake and not os.environ.get(wall.FAKE_VAR):  # fake runs (tests, `dev.sh --fake`) start no program of a repo
        return None
    status = wall.check()
    if not status.ok:
        if mode == "on":
            raise WallRefused(wall.refusal_text(status))
        warn(f"The wall is not counting: {status.detail}")
        return None
    if mode == "report" and not status.counts:
        why = f": {status.no_count}" if status.no_count else ""
        warn(f"The wall's report mode cannot count on this system ({status.kind}){why}")
        return None
    policy = wall.default_policy(mode, home=Path(home), reopen=reopen)
    # Linux: the counter goes in front of every command, in both modes (`on` keeps bwrap and Landlock behind it)
    w = wall.Wall(policy, Path(home) / "wall" / f"{name}-{policy.tag}",  # the tag makes it ours: names repeat across repos
                  linux_counter=status.counts and status.kind == "bwrap")
    try:
        w.write()
        if status.counts and not w.linux_counter:  # macOS: the system's denial log; the Linux counter needs no reader
            wall_watch.watcher.ensure()
    except OSError as exc:
        failure = wall.Status(False, status.kind, f"the wall's files or its counter could not start: {exc}", None)
        if mode == "on":
            raise WallRefused(wall.refusal_text(failure)) from exc
        warn(f"The wall is not counting: {failure.detail}")
        return None
    wall_watch.watcher.register(w)
    return w


async def enter(
    mode: str, home: Path | None, name: str, *, reopen: Sequence[str | Path] = (), fake: bool = False,
    warn: Callable[[str], None] = lambda text: None,
) -> wall.Wall | None:
    """`enter_sync` off the event loop."""
    return await asyncio.to_thread(enter_sync, mode, home, name, reopen=reopen, fake=fake, warn=warn)


def leave_sync(w: wall.Wall | None) -> int | None:
    """`leave` for a thread: the tries counted for the wall after the log caught up; forgets its tag. None when the wall
    could not count (the counter did not start for a command): no number, never 0."""
    if w is None:
        return 0
    try:
        if w.log_lags:
            time.sleep(wall_watch.GRACE_S)  # flaky-ok: the system's log reaches the watcher a moment after the program
        return _remember(w)
    finally:
        wall_watch.watcher.unregister(w)
        shutil.rmtree(w.dir, ignore_errors=True)  # its profile and log are of no use after the step


def _remember(w: wall.Wall) -> int | None:
    """Read the count and the last try. None, with one log line, when the counter could not start for a command of the step."""
    why = w.count_failed()
    if why:
        wall.log.warning("wall: the counter could not start (%s): no number for %s", why, w.dir.name)
        w.final_count, w.final_last = None, ""
        return None
    w.final_count, w.final_last = w.blocked(), w.last_blocked()
    return w.final_count


async def leave(w: wall.Wall | None) -> int | None:
    """The tries counted for the wall (`on`: blocked, `report`: would have been) after the log caught up; forgets its tag.
    Cancelled in the grace wait: the tag is forgotten all the same. None: the wall could not count (`leave_sync`)."""
    if w is None:
        return 0
    try:
        if not w.linux_counter:  # the Linux counter's log is complete when the command returns
            await asyncio.sleep(wall_watch.GRACE_S)  # the system's log reaches the watcher a moment after the program
        return await asyncio.to_thread(_remember, w)
    finally:
        wall_watch.watcher.unregister(w)
        shutil.rmtree(w.dir, ignore_errors=True)


@contextlib.asynccontextmanager
async def around(
    mode: str, home: Path | None, name: str, *, reopen: Sequence[str | Path] = (), fake: bool = False,
    warn: Callable[[str], None] = lambda text: None, on_report: Callable[[str], None] | None = None,
) -> AsyncIterator[wall.Wall | None]:
    """Everything started inside runs in the wall (`wall.use`). `WallRefused` from the start. `on_report` gets the line of
    the tries a `report` wall counted (`wall.report_line`), once, after the block, and only when there were some."""
    w = await enter(mode, home, name, reopen=reopen, fake=fake, warn=warn)
    token = wall.use(w) if w is not None else None
    try:
        yield w
    finally:
        if token is not None:
            wall.reset(token)
        await leave(w)
        _tell(w, on_report)


def _tell(w: wall.Wall | None, on_report: Callable[[str], None] | None) -> None:
    """Hand the report line of a `report` wall to the caller's surface. A surface that fails must not hide the result."""
    if w is None or on_report is None or w.mode != "report":
        return
    line = w.report_line()
    if not line:
        return
    try:
        on_report(line)
    except Exception:  # noqa: BLE001 - only a message; the work's own outcome stays
        wall.log.warning("the wall's report line could not be shown: %s", line, exc_info=True)


@contextlib.contextmanager
def ensure_sync(
    project: object, name: str, *, fake: bool = False, warn: Callable[[str], None] = lambda text: None,
    on_report: Callable[[str], None] | None = None,
) -> Iterator[wall.Wall | None]:
    """`ensure` for code that runs in a thread (the previews, the net check's runs): the wall of the caller when it has
    one, else the repo's own for the length of the block, and its folder removed after. `WallRefused` from the start."""
    if wall.current() is not None:
        yield wall.current()
        return
    from ..settings import load_settings

    w = enter_sync(load_settings(project).agent_wall, project.home, name, fake=fake, warn=warn)  # type: ignore[attr-defined]
    token = wall.use(w) if w is not None else None
    try:
        yield w
    finally:
        if token is not None:
            wall.reset(token)
        leave_sync(w)
        if w is not None:
            shutil.rmtree(w.dir, ignore_errors=True)
        _tell(w, on_report)


@contextlib.asynccontextmanager
async def ensure(
    project: object, name: str, *, fake: bool = False, warn: Callable[[str], None] = lambda text: None,
    on_report: Callable[[str], None] | None = None,
) -> AsyncIterator[wall.Wall | None]:
    """The wall the caller is already in (a step's), else the repo's own for the length of the block. For code that runs
    both inside a step and on its own (the base commit's baseline). `WallRefused` as `around`."""
    if wall.current() is not None:
        yield wall.current()
        return
    from ..settings import load_settings

    async with around(load_settings(project).agent_wall, project.home, name, fake=fake, warn=warn, on_report=on_report) as w:  # type: ignore[attr-defined]
        yield w
    if w is not None:  # its folder is ours: profile and log go with it (`leave` has read the count by then)
        shutil.rmtree(w.dir, ignore_errors=True)


def around_runtime(
    rt: object, name: str, *, warn: Callable[[str], None] = lambda text: None, on_report: Callable[[str], None] | None = None,
):
    """`around()` for engine-level work of a repo (`rt` is its `Runtime`): the mode is the repo's setting, a fake run has none."""
    from ..settings import load_settings

    project = rt.project  # type: ignore[attr-defined]
    return around(
        load_settings(project).agent_wall, project.home, name, fake=bool(getattr(rt.ports, "fake", False)), warn=warn,
        on_report=on_report)  # type: ignore[attr-defined]
