"""The engine loop `mifal-net`: after the approval it moves every approved safety net forward by itself (#1480).

A step is `NetLoop.tick`: it runs on a thread of its own (measuring takes minutes, so never on the event loop and never on the
API's pool), one step per repo at a time. The loop wakes when mifal starts, when an issue is closed or merged, when the Claude
limit lifts, when a person presses Go on, and at a slow regular check. After a step it queues the net's tickets that have no run
yet and, once, tells the person the result (a comment on the umbrella and an Inbox item)."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from .net_loop import TERMINAL, NetLoop
from .net_loop_env import HubLoopEnv
from .net_proc import Canceller
from .net_service import LEAN_WORKFLOW_ID, NetError, NetService
from .schemas import MoveIssueRequest, NetLoopState, NetView
from .workflows import claim_label

if TYPE_CHECKING:
    from .runtime.engine import Runtime

log = logging.getLogger("mifal.net")

TICK_S = 300.0  # the slow regular check
RESULT_MARKER = "<!-- mifal:net-result -->"
CLOSE_NOTICE = ".close-notice"  # `<issue>.close-notice` in the net folder: a person closed the net and the message is still owed


def close_notice_path(service: NetService, issue: int):
    return service._dir / f"{issue}{CLOSE_NOTICE}"  # noqa: SLF001


def result_text(view: NetView, state: NetLoopState, closed: bool) -> str:
    g = state.gauges

    def one(name: str, value: float | None) -> str:
        return f"{name} {value:g}%" if value is not None else f"{name} not measured"

    numbers = f"{one('Things it does', g.surface)}, {one('Code the tests run', g.reach)}, {one('Mistakes the tests catch', g.mutation)}"
    head = {
        "targets_met": "The safety net is done: every target is met.",
        "plateau": "The safety net stopped: the last rounds brought almost nothing new.",
        "budget": "The safety net stopped: its budget is used.",
    }.get(state.stop.state, "The safety net was closed." if closed else "The safety net stopped.")
    left = f" Still missing: {'; '.join(state.missing)}." if state.missing and state.stop.state != "targets_met" else ""
    return f"{head} After {len(state.rounds)} round{'s' if len(state.rounds) != 1 else ''}: {numbers}.{left}"


class NetDriver:
    def __init__(self, rt: Runtime) -> None:
        self.rt = rt
        self.canceller = Canceller()
        self.tick_s = TICK_S
        #: finished steps; `wait_steps` lets a test (or a caller) wait for the next one without a sleep
        self.steps = 0
        self._pool: ThreadPoolExecutor | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._kick = asyncio.Event()
        self._cond = asyncio.Condition()

    @property
    def running(self) -> bool:
        """The `net` loop is running in this process."""
        return self._loop is not None

    # -- wake-ups ------------------------------------------------------------------------------
    def kick(self) -> None:
        """Run a step soon. Safe from any thread (the sync pass, a route, the usage limit)."""
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(self._kick.set)
        except RuntimeError:  # the loop is closed: mifal is stopping
            pass

    def cancel_running(self) -> None:
        """Stop the commands of the running step (a person paused or closed the net)."""
        self.canceller.cancel()

    async def wait_steps(self, after: int, timeout: float = 60.0) -> None:
        """Wait until more than `after` steps have finished (no polling: the loop notifies)."""
        async with self._cond:
            await asyncio.wait_for(self._cond.wait_for(lambda: self.steps > after), timeout)

    # -- the loop --------------------------------------------------------------------------------
    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mifal-net")
        unsubscribe = self.rt.usage_limit.subscribe(self.kick)
        try:
            while True:
                self._kick.clear()
                self.canceller.reset()
                try:
                    await self.step()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - a failing step never stops the loop
                    log.exception("the safety net step failed")
                async with self._cond:
                    self.steps += 1
                    self._cond.notify_all()
                try:
                    await asyncio.wait_for(self._kick.wait(), self.tick_s)
                except asyncio.TimeoutError:
                    pass
        finally:
            unsubscribe()
            self.canceller.cancel()  # the running command's process group ends, so the thread ends too
            pool, self._pool = self._pool, None
            if pool is not None:
                await asyncio.to_thread(pool.shutdown, True, cancel_futures=True)  # never blocks the event loop of the other repos
            self._loop = None

    async def step(self) -> None:
        """One pass over the repo's nets."""
        rt = self.rt
        github = rt.ports.github
        if github is None:
            return
        service = NetService(rt.project, github)
        nets = await asyncio.to_thread(service.list)
        for view in nets:
            if view.state == "closed":
                await asyncio.to_thread(self._closed, service, view)
            elif view.state == "approved":
                await self._one(view)

    async def _one(self, view: NetView) -> None:
        rt = self.rt
        env = HubLoopEnv(rt.project, rt.ports.github, rt, rt.engine)
        env.canceller = self.canceller
        loop = NetLoop(rt.project, rt.ports.github, env)
        assert self._pool is not None
        try:
            state = await asyncio.get_running_loop().run_in_executor(self._pool, loop.tick, view.issue)
        except NetError as exc:
            log.info("net #%s: %s", view.issue, exc)
            return
        await self._queue_children(loop, state)
        if state.stop.state in TERMINAL:
            await asyncio.to_thread(self._send_result, loop, view, state, False)

    # -- tickets of the net -----------------------------------------------------------------------
    async def _queue_children(self, loop: NetLoop, state: NetLoopState) -> None:
        """The net opens tickets with labels only: queue each one that has no run yet, on the workflow that claims it."""
        rt = self.rt
        gh = rt.ports.github
        errors: list[str] = []
        if state.stop.state == "paused":  # a person's pause, the Claude limit or waiting tickets: nothing new starts
            return
        for child in state.children:
            if child.status != "open" or child.pr is not None:
                continue
            try:
                if await asyncio.to_thread(rt.index.list, str(child.issue)):
                    continue
                detail = await asyncio.to_thread(gh.get_issue, child.issue)
                workflow = LEAN_WORKFLOW_ID if claim_label(LEAN_WORKFLOW_ID) in detail.labels else rt.default_workflow()
                if workflow is None:
                    errors.append(f"#{child.issue}: no workflow is active to run it")
                    continue
                await rt.move_issue(child.issue, MoveIssueRequest(to="ready", workflow=workflow), automatic=True)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one ticket that cannot be queued must not stop the others
                log.warning("net: could not queue #%s", child.issue, exc_info=True)
                errors.append(f"#{child.issue}: {exc}")
        if errors:
            await asyncio.to_thread(loop.note_queue_errors, state.issue, errors)

    # -- the one message --------------------------------------------------------------------------------
    def _closed(self, service: NetService, view: NetView) -> None:
        notice = close_notice_path(service, view.issue)
        if not notice.is_file():
            return
        loop = NetLoop(self.rt.project, self.rt.ports.github, None)  # type: ignore[arg-type]
        if self._send_result(loop, view, loop.get(view.issue), True):
            notice.unlink(missing_ok=True)

    def _send_result(self, loop: NetLoop, view: NetView, state: NetLoopState, closed: bool) -> bool:
        """The result as one comment on the umbrella, once. True when it is sent (now or before)."""
        if state.result_sent:
            return True
        gh = self.rt.ports.github
        try:
            comments = gh.get_issue(view.issue).comments
            if not any(RESULT_MARKER in (c.body or "") for c in comments):  # sent, but the flag was lost in a restart
                gh.create_comment(view.issue, f"{RESULT_MARKER}\n{result_text(view, state, closed)}")
            loop.mark_result_sent(view.issue)
        except Exception:  # noqa: BLE001 - the next step tries again
            log.warning("net #%s: could not send the result", view.issue, exc_info=True)
            return False
        return True

