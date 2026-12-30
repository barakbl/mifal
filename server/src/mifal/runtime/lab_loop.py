"""The loop `mifal-lab` (#1386, docs/lab.md "The gate", "Budget", "Stop and restart").

It takes the running experiment, asks the gate, and hands ONE job at a time to the runner of the experiment's mode and step
(`lab_runner.LabRunner`). The gate says no, in plain words, while a real ticket needs Claude, the usage limit is in effect,
it is outside the Lab's hours, another experiment has the Lab, or the money cannot cover the next job; the experiment is then
`paused` with the reason, and goes on by itself when the reason is gone. A job that already runs is never stopped by a
ticket: it finishes. A stop, the toggle turned off or a shutdown cancel it, release its reservation and put it back to `open`.

An error in the plan, the resize or the finish of ONE experiment (#1572) is caught for that experiment: the others go on. It is
tried again after `RETRY_S`; the third failure in a row pauses it with the code `error` and the message as the reason, and it is then
tried again every `PAUSED_RETRY_S` and goes on by itself when the error is gone. A short git or disk error that passes on its own
never gets that far.

Real tickets are never slowed by this: with no running experiment a step is one cheap read.

Gate, reservation and job start happen with no `await` in between; all repos share one event loop, so two repos cannot both
pass the gate. `asyncio.sleep` is called through this module's `asyncio` name, so a test can put in `StillClock.asyncio()`."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from .. import lab, lab_budget, lab_own
from ..db import LabExperimentRow, LabJobRow
from ..home import home_dir, load_global_settings
from ..lab_runner import JobContext, JobResult, LabNotReady, LabRunner, LabStop, LabUsageLimited
from ..schemas.settings import parse_lab_hours
from . import usage_limit as usage_limit_mod
from .redact import project_redactor

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger(__name__)

TICK_S = 2.0  # between two steps
ERROR_S = 30.0  # after a step that failed: not every two seconds into the log
WATCH_S = 1.0  # while a job runs: how often the state is read again (a stop is seen within about this)
CANCEL_S = 5.0  # a cancelled job has this long to end
JOB_TASK = "mifal-lab-job"
ERROR_MAX = 500
RETRY_S = 30.0  # an experiment whose plan or finish failed is tried again after this long
PAUSE_AFTER = 3  # failures in a row that pause it with the code `error`
PAUSED_RETRY_S = 300.0  # a paused one is tried again this often
clock = time.monotonic  # a test puts in its own


@dataclass(frozen=True)
class Gate:
    """The gate's answer: `ok`, or no with a `code` (`lab_schema.PauseCode`) and the reason in plain words."""

    ok: bool
    code: str = ""
    reason: str = ""


YES = Gate(True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def in_hours(spec: str, at: datetime) -> bool:
    """`at` (local time) is inside `spec`, `HH:MM-HH:MM`; the start is in, the end is out, an end before the start goes over
    midnight, empty is always."""
    window = parse_lab_hours(spec)
    if window is None:
        return True
    start, end = window
    minute = at.hour * 60 + at.minute
    return start <= minute < end if start < end else minute >= start or minute < end


def _home(rt: Runtime) -> Any:
    """The global mifal home: the repo's own when a hub opened it, else the default one (a standalone runtime)."""
    return rt.project.home if rt.project.home is not None else home_dir()


def _peers(rt: Runtime) -> list[Runtime]:
    peers = [p for p in rt.lab_peers() if p is not rt and getattr(p, "_started", True)]
    return [rt, *peers]


def _name(rt: Runtime, peer: Runtime) -> str:
    return "" if peer is rt else f" in repo {peer.repo_key}"


def _usage_gate(rt: Runtime, peers: list[Runtime]) -> Gate:
    limit = rt.usage_limit
    if limit.until is not None:
        if limit.active():
            return Gate(False, "usage_limit", f"the Claude usage limit is in effect until {usage_limit_mod.clock_text(limit.until)}")
        return Gate(False, "usage_limit", "the Claude usage limit is over, and the tickets that waited for it have not started again")
    for p in peers:
        waiter = p.limit_waiter()
        if waiter is not None:
            return Gate(False, "usage_limit", waiter + _name(rt, p))
    return YES


def _ticket_gate(rt: Runtime, peers: list[Runtime]) -> Gate:
    if rt.first_sync_gate is not None and rt.first_sync_gate.active:
        return Gate(False, "ticket", "mifal just started and is still reading the tickets")
    for p in peers:
        try:
            need = p.claude_need()
        except Exception as exc:  # noqa: BLE001 - a repo that cannot be read is not known to be free: the Lab waits
            log.warning("lab gate: could not read the tickets of %s: %s", p.repo_key, exc)
            return Gate(False, "ticket", f"the tickets of repo {p.repo_key} cannot be read now")
        if need is not None:
            return Gate(False, "ticket", need + _name(rt, p))
    return YES


def _order(peer: Runtime, row: LabExperimentRow) -> tuple[str, str, int]:
    return (row.locked_at or "", peer.repo_key, row.id or 0)


def _experiment_gate(rt: Runtime, row: LabExperimentRow, peers: list[Runtime]) -> Gate:
    """Another experiment has the Lab: its job is in flight (or did not end after a cancel), or it is `running` and was
    approved earlier. A paused one does not block the others, so two approved experiments cannot wait for each other."""
    mine = _order(rt, row)
    if lab_own.checking():  # #1465: `mifal lab check` runs a draft in the box: the Lab waits for it
        return Gate(False, "experiment", "a check of a draft of a bring-your-own test is running")
    for p in peers:
        stuck = [t for t in getattr(p, "lab_stuck", ()) if not t.done()]
        if stuck:
            return Gate(False, "experiment", "a job that was cancelled has not ended yet" + _name(rt, p))
        for j in lab_budget.in_flight(p.engine):
            if p is not rt or j.experiment_id != row.id:
                return Gate(False, "experiment", f"experiment {j.experiment_id}{_name(rt, p)} is running a job")
    for p in peers:
        for o in lab.live_rows(p.engine):
            if o.state == "running" and _order(p, o) < mine:
                return Gate(False, "experiment", f"experiment {o.id}{_name(rt, p)} was approved first and has the Lab")
    return YES


def may_start(rt: Runtime, row: LabExperimentRow, max_usd: float) -> Gate:
    """May the next job of `row` (it may cost up to `max_usd`) start now? Yes, or no with a code and the reason in plain
    words. In this order: the usage limit, a ticket (skipped when `row.no_wait`), the hours, another experiment, the money."""
    peers = _peers(rt)
    uses_claude = getattr(lab.RUNNERS.get((row.mode, row.step)), "uses_claude", True)
    gate = _usage_gate(rt, peers) if uses_claude else YES  # #1465: a test that calls no model has no usage limit to wait for
    if gate.ok and not row.no_wait:  # an experiment that does not wait for tickets (#1409) skips only this reason
        gate = _ticket_gate(rt, peers)
    if gate.ok:
        spec = load_global_settings(_home(rt)).lab.hours
        if not in_hours(spec, rt.lab_clock()):
            gate = Gate(False, "hours", f"it is outside the Lab's hours ({spec})")
    if gate.ok:
        gate = _experiment_gate(rt, row, peers)
    if gate.ok and lab_budget.left(rt.engine, row) + lab_budget.EPS < max_usd:
        gate = Gate(False, "budget", lab.budget_reason(row, lab_budget.summary(rt.engine, row), max_usd))
    return gate


# -- one step ------------------------------------------------------------------------------------------------------


def _pause(rt: Runtime, row: LabExperimentRow, gate: Gate) -> None:
    try:
        lab.pause(rt.engine, row.id or 0, gate.code, gate.reason)
    except lab.LabError as exc:  # stopped by a person in the meantime: nothing to pause
        log.info("lab: experiment %s was not paused: %s", row.id, exc.message)


async def step(rt: Runtime) -> bool:
    """One look at the experiments of this repo; runs at most one job. True when a job ran. With the toggle off, or with
    no running experiment, this is one cheap read."""
    if rt.mode != "ui" or not lab.enabled(_home(rt)):
        return False
    live, stopped = lab.loop_rows(rt.engine)
    if stopped:
        await _hand_over_stopped(rt, stopped)
    for row in live:
        if await _work(rt, row):
            return True
    return False


async def _hand_over_stopped(rt: Runtime, rows: list[LabExperimentRow]) -> None:
    """An Explore that was stopped while no job of it ran (paused, or between a restart and the next session) still hands over what it
    collected: its runner writes the outcome (#1464). Not while a job is in flight or a cancelled one has not ended: that one writes
    it itself, from the final files. One cheap read when there is none."""
    if [t for t in getattr(rt, "lab_stuck", ()) if not t.done()]:
        return
    busy = {j.experiment_id for j in lab_budget.in_flight(rt.engine)}
    for row in rows:
        hook = getattr(lab.RUNNERS.get((row.mode, row.step)), "stopped", None)
        if hook is None or row.id in busy:
            continue
        try:
            await hook(rt, row)
        except Exception:  # noqa: BLE001 - never stops the step; the next one tries again
            log.exception("lab: the outcome of stopped experiment %s was not kept", row.id)


async def _work(rt: Runtime, row: LabExperimentRow) -> bool:
    engine = rt.engine
    runner = lab.RUNNERS.get((row.mode, row.step))
    if runner is None:
        _pause(rt, row, Gate(False, "no_runner", f"no runner exists for a {row.mode} on the {row.step} step"))
        return False
    failed = rt.lab_errors.get(row.id or 0)
    if failed is not None and failed[1] > clock():
        return False  # it failed lately: not every two seconds
    try:
        job = await _prepare(rt, runner, row)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - one broken experiment never stops the others
        _failed(rt, row, exc)
        return False
    rt.lab_errors.pop(row.id or 0, None)
    if job is None:
        return False
    # from here to the start of the job there is no `await`: nothing can change between the gate and the reservation
    row = lab.get_row(engine, row.id or 0)
    if row.state not in ("running", "paused"):
        return False
    gate = may_start(rt, row, job.max_usd)
    if not gate.ok:
        _pause(rt, row, gate)
        return False
    try:
        if row.state == "paused":
            lab.resume(engine, row.id or 0)
    except lab.LabError as exc:
        log.info("lab: experiment %s was not resumed: %s", row.id, exc.message)
        return False
    billing = getattr(runner, "billing", "api")
    if not lab_budget.begin_job(engine, job.id or 0, billing, _now()):
        return False  # the money or the job changed under us: the next step looks again
    job = lab_budget.get_job(engine, job.id or 0) or job
    await _drive(rt, runner, lab.get_row(engine, row.id or 0), job, billing)
    return True


async def _prepare(rt: Runtime, runner: LabRunner, row: LabExperimentRow) -> LabJobRow | None:
    """What comes before the gate: the next open job (planned now when none is open), or None when there is nothing to start (the
    experiment was stopped, counted or paused by the runner's `ready`). An error here belongs to this experiment alone."""
    engine = rt.engine
    job = lab_budget.next_open(engine, row.id or 0)
    if job is None:
        try:
            prepare = getattr(runner, "prepare", None)
            if prepare is not None:
                await prepare(rt, row)
                row = lab.get_row(engine, row.id or 0)
            specs = await runner.plan(engine, row, lab_budget.jobs_of(engine, row.id or 0))
        except LabStop as stop:  # the runner ends the experiment: no job is open, so no money is held
            _stop(rt, row, stop.reason)
            return None
        if specs:
            lab_budget.add_jobs(engine, row.id or 0, specs, _now())
            job = lab_budget.next_open(engine, row.id or 0)
    if job is None:
        await _conclude(rt, runner, row)
        return None
    resize = getattr(runner, "resize", None)
    if resize is not None:  # a job that was given back may need less now (#1464); None: nothing is left to pay it with
        job = await _resized(rt, resize, row, job)
        if job is None:
            await _conclude(rt, runner, lab.get_row(engine, row.id or 0))
            return None
    ready = getattr(runner, "ready", None)  # #1465: something the job needs that is not there (Docker): paused with its own code
    if ready is not None:
        why = await ready(rt, row)
        if why:
            _pause(rt, lab.get_row(engine, row.id or 0), Gate(False, "docker", why))
            return None
    return job


def _failed(rt: Runtime, row: LabExperimentRow, exc: Exception) -> None:
    """The plan or the finish of one experiment failed: count it, try again later, and pause it after `PAUSE_AFTER` in a row so that the
    owner sees why. Never raises: the next experiment must get its turn."""
    exp = row.id or 0
    count = (rt.lab_errors.get(exp) or (0, 0.0))[0] + 1
    log.exception("lab step failed for experiment %s (try %d)", exp, count, exc_info=exc)
    try:
        current = lab.get_row(rt.engine, exp)
        if current.state == "paused" and current.pause_code == "error":
            count = max(count, PAUSE_AFTER)  # paused for this already (before a restart): keep waiting
        if count >= PAUSE_AFTER:
            text = project_redactor(rt.project).text(str(exc) or type(exc).__name__)
            _pause(rt, current, Gate(False, "error", f"{count} tries in a row failed: {text}"[:ERROR_MAX]))
    except Exception:  # noqa: BLE001 - the pause itself failed: logged, the next try pauses again
        log.exception("lab: experiment %s could not be paused after its error", exp)
    rt.lab_errors[exp] = (count, clock() + (PAUSED_RETRY_S if count >= PAUSE_AFTER else RETRY_S))


async def _resized(rt: Runtime, resize: Any, row: LabExperimentRow, job: LabJobRow) -> LabJobRow | None:
    """Ask the runner what the open job may cost now. A number becomes the job's maximum; a runner that returns `(None, result)` drops
    the job: it is done at no cost with that result, and the loop concludes the experiment. `resize` may be async (it may read files)."""
    out = resize(rt, row, job)
    new, result = await out if inspect.isawaitable(out) else out
    if new is None:
        lab_budget.drop_job(rt.engine, job.id or 0, result, _now())
        return None
    if abs(new - job.max_usd) > lab_budget.EPS:
        lab_budget.resize_job(rt.engine, job.id or 0, new)
        return lab_budget.get_job(rt.engine, job.id or 0) or job
    return job


def _stop(rt: Runtime, row: LabExperimentRow, reason: str) -> None:
    try:
        lab.stop(rt.engine, row.repo, row.id or 0, reason, "lab")
        log.info("lab: experiment %s stopped by its runner: %s", row.id, reason)
    except lab.LabError as exc:  # stopped by a person in the meantime
        log.info("lab: experiment %s was not stopped: %s", row.id, exc.message)


async def _conclude(rt: Runtime, runner: LabRunner, row: LabExperimentRow) -> None:
    """No job is open and the runner plans none: the experiment is counted, with the runner's verdict."""
    engine = rt.engine
    jobs = lab_budget.jobs_of(engine, row.id or 0)
    verdict, result = await runner.finish(engine, row, jobs)
    try:
        if lab.get_row(engine, row.id or 0).state == "paused":
            lab.resume(engine, row.id or 0)
        lab.finish(engine, row.id or 0, verdict, result)
    except lab.LabError as exc:  # stopped while the runner was thinking
        log.info("lab: experiment %s was not counted: %s", row.id, exc.message)


# -- one job ---------------------------------------------------------------------------------------------------------


def _stop_reason(rt: Runtime, row_id: int) -> str | None:
    """Why the running job must be cut off now, or None."""
    if not lab.enabled(_home(rt)):
        return "the Lab was turned off"
    state = lab.get_row(rt.engine, row_id).state
    if state != "running":
        return f"the experiment is {state}"
    return None


async def _drive(rt: Runtime, runner: LabRunner, row: LabExperimentRow, job: LabJobRow, billing: str) -> None:
    """Run the job as a task and watch it: it ends by itself, or it is cut off (a stop, the toggle, a shutdown)."""
    ctx = JobContext(rt, row, job, billing)
    ctx.uses_claude = getattr(runner, "uses_claude", True)
    task = asyncio.get_running_loop().create_task(runner.run(job, ctx), name=JOB_TASK)
    try:
        while not task.done():
            ticker = asyncio.get_running_loop().create_task(asyncio.sleep(WATCH_S))
            try:
                await asyncio.wait({task, ticker}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if not ticker.done():
                    ticker.cancel()
                    await asyncio.gather(ticker, return_exceptions=True)
            if task.done():
                break
            why = _stop_reason(rt, row.id or 0)
            if why is not None:
                log.info("lab: job %s of experiment %s is cut off: %s", job.key, row.id, why)
                await _cut_off(rt, task, ctx, job)
                return
    except asyncio.CancelledError:  # a shutdown: the job goes back to open, and runs again after the start
        await _cut_off(rt, task, ctx, job)
        raise
    except Exception:  # noqa: BLE001 - the watching failed (a read): never leave the job running with its hold open
        log.exception("lab: watching job %s of experiment %s failed; it is cut off", job.key, job.experiment_id)
        await _cut_off(rt, task, ctx, job)
        raise
    _settle_safe(rt, task, ctx, job)


async def _cut_off(rt: Runtime, task: asyncio.Task[Any], ctx: JobContext, job: LabJobRow) -> None:
    """Cancel the job, give it `CANCEL_S` to end, and give its reservation back. What it returns now is thrown away: a
    cancelled job is never `done`. One that does not end is logged and keeps every other job from starting while it lives."""
    if task.done():
        _settle_safe(rt, task, ctx, job)  # it ended before the cancel: book it as usual
        return
    task.cancel()
    try:
        done, _ = await asyncio.wait({task}, timeout=CANCEL_S)
        if not done:
            log.error("lab: job %s did not end %g s after it was cancelled; no other job starts until it does", job.key, CANCEL_S)
            rt.lab_stuck.add(task)
            task.add_done_callback(rt.lab_stuck.discard)
        elif not task.cancelled():
            task.exception()  # read, so that it is never "never retrieved"; what it returned is thrown away
    finally:  # also when the shutdown cancels this wait: no reservation stays open
        spent = ctx.cost_usd if ctx.reported else 0.0
        lab_budget.give_back(rt.engine, job.id or 0, _now(), spent, _billing(ctx) if spent > 0 else None)


def _billing(ctx: JobContext) -> str | None:
    """The billing the runner reported, or None when it is not one the ledger knows (a bad value must not keep a hold open)."""
    return ctx.billing if ctx.billing in lab_budget.BILLINGS else None


def _settle_safe(rt: Runtime, task: asyncio.Task[Any], ctx: JobContext, job: LabJobRow) -> None:
    """`_settle`, and when booking the result itself fails (a result that cannot be stored, an unknown billing, a cost that is
    not a number) the job is `failed` with the whole maximum booked and is not run again: a broken runner cannot spend in a
    loop (d4), and no reservation stays open."""
    try:
        _settle(rt, task, ctx, job)
    except Exception as exc:  # noqa: BLE001 - whatever it is, the hold must end
        log.error("lab: job %s of experiment %s could not be booked", job.key, job.experiment_id, exc_info=exc)
        text = f"the result could not be booked: {str(exc) or type(exc).__name__}"[:ERROR_MAX]
        lab_budget.fail_job(rt.engine, job.id or 0, text, None, None, _now())


def _settle(rt: Runtime, task: asyncio.Task[Any], ctx: JobContext, job: LabJobRow) -> None:
    """A job that ended by itself: book it, or give it back when the usage limit cut it off."""
    engine, now = rt.engine, _now()
    spent = ctx.cost_usd if ctx.reported else None
    if task.cancelled():  # the runner cancelled itself: it did not finish
        lab_budget.give_back(engine, job.id or 0, now, spent or 0.0, _billing(ctx) if spent else None)
        return
    exc = task.exception()
    if exc is None:
        out = task.result()
        if not isinstance(out, JobResult):
            lab_budget.fail_job(engine, job.id or 0, "the runner returned no JobResult", spent, _billing(ctx) if spent else None, now)
            return
        if ctx.uses_claude:
            rt.usage_limit.ok()
        lab_budget.finish_job(engine, job.id or 0, out.result, out.cost_usd, out.billing, now)
    elif isinstance(exc, LabNotReady):  # #1465: Docker went away: the job is given back, no try is used
        log.info("lab: job %s of experiment %s is given back: %s", job.key, job.experiment_id, exc)
        lab_budget.give_back(engine, job.id or 0, now, spent or 0.0, _billing(ctx) if spent else None)
    elif isinstance(exc, LabUsageLimited):
        rt.usage_limit.hit(exc.reset)
        lab_budget.give_back(engine, job.id or 0, now, spent or 0.0, _billing(ctx) if spent else None)
    else:
        log.error("lab: job %s of experiment %s failed", job.key, job.experiment_id, exc_info=exc)
        text = (str(exc) or type(exc).__name__)[:ERROR_MAX]
        lab_budget.fail_job(engine, job.id or 0, text, spent, _billing(ctx) if spent is not None else None, now)


# -- the loop --------------------------------------------------------------------------------------------------------


async def run(rt: Runtime) -> None:
    """Forever: a job a killed process left is given back once, then a step every `TICK_S`. A failing step is logged and
    never ends the loop."""
    try:
        for job_id in lab_budget.recover(rt.engine, _now()):
            log.info("lab: job %s was left running by the last start; it is open again", job_id)
    except Exception:  # noqa: BLE001 - never stops the loop; the next start tries again
        log.exception("lab: could not give back the jobs the last start left")
    while True:
        delay = TICK_S
        try:
            await step(rt)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a failing step never ends the loop
            log.exception("lab step failed")
            delay = ERROR_S
        await asyncio.sleep(delay)
