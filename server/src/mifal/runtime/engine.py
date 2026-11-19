"""`Runtime`: lock, scheduler, sync loop and the control API used by the HTTP layer and `mifal run`.

One process per project owns the runtime (`runtime/.lock`). Others are observers: they serve status, move issues
on GitHub directly, and forward cancel / retry / explore to the owner through request files.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import Engine
from sqlmodel import Session, select

from ..config import Project
from ..db import IssueRow, utcnow
from ..schemas import (
    Factory, FeedbackRef, IssueRef, MoveIssueRequest, RunError, RunKind, RunRecord, RunRef, RunSummary,
    RuntimeStatus,
)
from ..settings import (
    ACTIVE_FACTORY, LAST_SYNC_AT, RUNTIME_PAUSED, get_setting, load_settings, poll_interval_override, set_setting,
)
from ..store import FactoryInvalid, FactoryStore, dump_factory, load_factory_file
from ..util import atomic_write, iso
from .build import build_ports
from .bus import Bus
from .executor import ExecEnv, RunExecutor, initial_frontier
from .labels import DEFAULT_TRIGGER, FAILED, apply, on_failure, trigger_label
from .paths import EXPLORE_TICKET, RuntimePaths
from .redact import default_redactor
from .ports import GhIssueDetail, Ports
from .recovery import copy_step_folders, mark_stopped, plan_resume, recover_interrupted
from .requests import ControlRequest, LockInfo, acquire_lock, release_lock, take_requests, write_request
from .slots import RunSlots
from .runindex import RunIndex, append_event, now_iso, save_record, summarize
from .sync import Syncer, apply_issue

log = logging.getLogger("mifal.runtime")

SCHEDULER_TICK_S = 1.0
OBSERVER_POLL_S = 2.0
_FAR = float("inf")


class GitHubNotConfigured(RuntimeError):
    """No GitHub repository could be determined (no `runtime.repo` setting and no GitHub `origin` remote)."""

    def __init__(self) -> None:
        super().__init__(
            "No GitHub repository is configured. Set it in Settings → Repository, or add a GitHub `origin` remote "
            "to this project, then try again."
        )


class FactoryUnavailable(ValueError):
    """No usable active factory: nothing can be queued."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class Runtime:
    def __init__(
        self, project: Project, engine: Engine, bus: Bus, *, mode: Literal["ui", "headless"] = "ui",
        ports: Ports | None = None, slots: RunSlots | None = None, repo_id: str | None = None,
    ) -> None:
        self.project = project
        self.engine = engine
        self.bus = bus
        self.mode = mode
        #: global run cap shared with the other repos of a hub; standalone runtimes get an unlimited private one
        self.slots = slots or RunSlots(lambda: 10**6)
        self.repo_key = repo_id or str(project.root)
        self._unsubscribe_slots: Any = None
        self.paths = RuntimePaths(project)
        self.index = RunIndex(project, engine)
        self._ports = ports
        #: tunables (tests shorten them)
        self.comment_debounce_s = 5.0
        self.watch_interval_s = 1.0
        self.tick_s = SCHEDULER_TICK_S

        self._lock_info: LockInfo | None = None
        self._external: LockInfo | None = None
        self._started = False
        self._loops: list[asyncio.Task[None]] = []
        self._run_tasks: dict[tuple[str, int], asyncio.Task[None]] = {}
        self._executors: dict[tuple[str, int], RunExecutor] = {}
        self._wake = asyncio.Event()
        self._sync_lock = asyncio.Lock()
        self._syncer = Syncer(self)
        self._sync_error: str | None = None
        self._factory_error: str | None = None
        self._repo: str | None = None
        self._git_lock = asyncio.Lock()
        self._bg: set[asyncio.Task[None]] = set()

    # ---- ports ----------------------------------------------------------------------------

    @property
    def ports(self) -> Ports:
        if self._ports is None:
            self._ports = build_ports(self.project, load_settings(self.project))
        return self._ports

    @ports.setter
    def ports(self, value: Ports) -> None:
        self._ports = value

    @property
    def is_owner(self) -> bool:
        return self._lock_info is not None

    # ---- lifecycle ------------------------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._unsubscribe_slots = self.slots.subscribe(self._wake.set)
        _ = self.ports
        if self._repo is None and self.ports.git is not None:
            # cheap local guess so status() names the repo before the first sync confirms it via GitHub
            try:
                self._repo = await asyncio.to_thread(self.ports.git.origin_repo)
            except Exception:  # noqa: BLE001 - best effort; the sync loop resolves it properly
                self._repo = None
        owner, info = await asyncio.to_thread(acquire_lock, self.paths, self.mode)
        if owner:
            self._lock_info = info
            await asyncio.to_thread(self.index.reindex)
            recover_interrupted(self.paths, self.index)
            self._loops = [asyncio.create_task(self._sync_loop()), asyncio.create_task(self._scheduler_loop())]
            log.info("runtime started (%s) for %s", self.mode, self.project.root)
        else:
            self._external = info
            self._loops = [asyncio.create_task(self._observer_loop())]
            log.info("runtime is an observer; owner: %s", info.describe())
        self.bus.runtime()
        self.bus.board()

    async def stop(self) -> None:
        """Stop the loops. Running runs keep status `running` and are resumed by the next owner."""
        if not self._started:
            return
        self._started = False
        if self._unsubscribe_slots is not None:
            self._unsubscribe_slots()
            self._unsubscribe_slots = None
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
        self.slots.forget(self.repo_key)
        if self._lock_info is not None:
            release_lock(self.paths, self._lock_info)
            self._lock_info = None
        self._external = None
        self.bus.runtime()

    # ---- status ---------------------------------------------------------------------------

    def active_factory(self) -> str | None:
        return get_setting(self.engine, ACTIVE_FACTORY)

    def set_active_factory(self, name: str | None) -> None:
        set_setting(self.engine, ACTIVE_FACTORY, name)
        self._factory_error = None
        self._wake.set()
        self.bus.runtime()
        self.bus.board()

    def is_paused(self) -> bool:
        return bool(get_setting(self.engine, RUNTIME_PAUSED, False))

    def status(self) -> RuntimeStatus:
        settings = load_settings(self.project)
        running, queued = self.index.counts()
        needs: list[str] = []
        if self.try_active_factory() is None:
            needs.append("no_active_factory")
        if self.ports.github is None:
            needs.append("no_repo")
        state: Literal["running", "paused", "external", "stopped"]
        if not self._started:
            state = "stopped"
        elif self._external is not None:
            state = "external"
        else:
            state = "paused" if self.is_paused() else "running"
        return RuntimeStatus(
            state=state, external_owner=self._external.describe() if self._external else None,
            active_factory=self.active_factory(), repo=settings.repo or self._repo, running=running, queued=queued,
            max_concurrent=settings.max_concurrent, last_sync_at=get_setting(self.engine, LAST_SYNC_AT),
            sync_error=self._sync_error or self._factory_error, needs_setup=needs,
            poll_interval_override_s=poll_interval_override(),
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

    # ---- active factory -------------------------------------------------------------------

    def load_active_factory(self) -> tuple[str, Factory, str]:
        """(name, factory, raw yaml text); raises FactoryUnavailable."""
        name = self.active_factory()
        if not name:
            raise FactoryUnavailable("no_active_factory", "No active factory is set")
        store = FactoryStore(self.project)
        if not store.exists(name):
            raise FactoryUnavailable("no_active_factory", f"The active factory '{name}' no longer exists")
        try:
            factory = load_factory_file(store.file(name))
        except FactoryInvalid as exc:
            raise FactoryUnavailable("invalid_factory", f"The active factory '{name}' is invalid: {exc}") from exc
        return name, factory, store.file(name).read_text(encoding="utf-8")

    def try_active_factory(self) -> Factory | None:
        try:
            factory = self.load_active_factory()[1]
        except FactoryUnavailable as exc:
            self._factory_error = str(exc) if exc.reason == "invalid_factory" else None
            return None
        self._factory_error = None
        return factory

    # ---- run creation ---------------------------------------------------------------------

    def create_run(
        self, kind: RunKind, ticket: str, issue: GhIssueDetail | None = None, *,
        feedback: FeedbackRef | None = None, reset: bool = False, resume: RunRecord | None = None,
    ) -> RunRecord:
        """Write a queued run (files + index). Raises FactoryUnavailable or ValueError("nothing to resume")."""
        seq = self.paths.next_seq(ticket)
        factory_name: str | None = None
        factory: Factory | None = None
        factory_text = ""
        if kind != "explore":
            if resume is not None:
                snapshot = self.paths.run_factory(resume.ticket, resume.seq)
                factory = load_factory_file(snapshot)
                factory_name, factory_text = resume.factory_name, snapshot.read_text(encoding="utf-8")
            else:
                factory_name, factory, factory_text = self.load_active_factory()
        settings = load_settings(self.project)
        record = RunRecord(
            ticket=ticket, seq=seq, kind=kind, factory_name=factory_name, created_at=now_iso(),
            limits=settings.limits, feedback=feedback,
            issue=IssueRef(number=issue.number, title=issue.title, url=issue.url) if issue else None,
            frontier=initial_frontier(factory, kind),
        )
        plan = None
        if resume is not None:
            plan = plan_resume(resume, factory)
            record.frontier = plan.frontier
            record.joins, record.retries = plan.joins, plan.retries
            record.steps = [s.model_copy(deep=True) for s in plan.copied]
            record.cost_usd = sum(s.cost_usd for s in plan.copied)
            record.resume_of = RunRef(ticket=resume.ticket, seq=resume.seq, from_step=plan.failed.id)
            record.kind = resume.kind
            record.feedback = resume.feedback
        run_dir = self.paths.run_dir(ticket, seq)
        run_dir.mkdir(parents=True, exist_ok=True)
        if factory is not None:
            atomic_write(self.paths.run_factory(ticket, seq), factory_text or dump_factory(factory))
        if issue is not None:
            atomic_write(self.paths.issue_json(ticket), default_redactor().text(issue.model_dump_json(indent=1)))
        if plan is not None:
            copy_step_folders(self.paths, resume, record, plan.copied)  # type: ignore[arg-type]
        save_record(self.paths, record)
        message = f"Queued {kind} run {seq}"
        if plan is not None:
            message = f"Queued run {seq}, resuming run {resume.seq} at step {plan.failed.id}"  # type: ignore[union-attr]
        append_event(self.paths, ticket, seq, "run.created", message, reset=reset)
        self.index.upsert(record)
        self.bus.run(ticket, seq)
        self.bus.board()
        self._wake.set()
        return record

    # ---- sync -----------------------------------------------------------------------------

    async def sync_now(self) -> RuntimeStatus:
        if self._external is not None or not self._started:
            return self.status()
        async with self._sync_lock:
            try:
                gh = self.ports.github
                if gh is not None:
                    if self._repo is None:
                        self._repo = (await asyncio.to_thread(gh.repo)).full_name
                    await self._syncer.run()
                    self._sync_error = None
                    set_setting(self.engine, LAST_SYNC_AT, iso(datetime.now(timezone.utc)))
            except FactoryUnavailable as exc:
                self._factory_error = str(exc)
            except Exception as exc:  # the loop must survive anything GitHub or git throws
                log.warning("sync failed: %s", exc)
                self._sync_error = str(exc) or type(exc).__name__
        self.bus.board()
        self.bus.runtime()
        self._wake.set()
        return self.status()

    async def _sync_loop(self) -> None:
        while True:
            await self.sync_now()
            await asyncio.sleep(load_settings(self.project).poll_interval_s)

    # ---- scheduler ------------------------------------------------------------------------

    async def _scheduler_loop(self) -> None:
        while True:
            try:
                await self._consume_requests()
                self._schedule()
            except Exception:
                log.exception("scheduler tick failed")
            try:
                await asyncio.wait_for(self._wake.wait(), self.tick_s)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    def _priority(self, record: RunRecord, rows: dict[int, IssueRow]) -> tuple[Any, ...]:
        if record.status in ("running", "interrupted"):  # recovered after a restart
            return (0, record.created_at)
        if record.kind != "issue":
            return (1, record.created_at)
        row = rows.get(int(record.ticket))
        pos = row.queue_pos if row and row.queue_pos is not None else _FAR
        since = row.ready_since.timestamp() if row and row.ready_since else _FAR
        return (2, pos, since, int(record.ticket))

    def _schedule(self) -> None:
        key = self.repo_key
        if self.is_paused():
            self.slots.acquire(key, 0)  # not waiting for slots while paused
            return
        room = load_settings(self.project).max_concurrent - len(self._run_tasks)
        candidates = [r for r in self.index.active() if (r.ticket, r.seq) not in self._run_tasks]
        wanted = min(len(candidates), room)
        if wanted <= 0:
            self.slots.acquire(key, 0)
            return
        granted = self.slots.acquire(key, wanted)
        if granted <= 0:
            return
        with Session(self.engine) as s:
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
        for record in sorted(candidates, key=lambda r: self._priority(r, rows))[:granted]:
            if not self._launch(record):
                self.slots.release(key)  # nothing was started, so the slot goes back

    def _launch(self, record: RunRecord) -> bool:
        """Start the run's executor; False when it could not start (the caller returns the slot)."""
        key = (record.ticket, record.seq)
        factory: Factory | None = None
        if record.kind != "explore":
            try:
                factory = load_factory_file(self.paths.run_factory(record.ticket, record.seq))
            except (FactoryInvalid, OSError) as exc:
                self._end_unstarted(record, "invalid_factory", f"The run's factory snapshot is unusable: {exc}")
                task = asyncio.create_task(self._relabel_failed(record))
                self._bg.add(task)
                task.add_done_callback(self._bg.discard)
                return False
        env = ExecEnv(
            project=self.project, engine=self.engine, bus=self.bus, ports=self.ports, index=self.index,
            settings=load_settings(self.project), is_paused=self.is_paused,
            comment_debounce_s=self.comment_debounce_s, watch_interval_s=self.watch_interval_s,
            git_lock=self._git_lock,
        )
        executor = RunExecutor(env, record, factory)
        task = asyncio.create_task(self._supervise(executor), name=f"run-{record.ticket}-{record.seq}")
        self._executors[key] = executor
        self._run_tasks[key] = task
        task.add_done_callback(lambda _t, k=key: self._run_done(k))
        self.bus.runtime()
        return True

    async def _supervise(self, executor: RunExecutor) -> None:
        await executor.run()

    def _run_done(self, key: tuple[str, int]) -> None:
        if self._run_tasks.pop(key, None) is not None:
            self.slots.release(self.repo_key)
        self._executors.pop(key, None)
        self._wake.set()
        self.bus.runtime()

    def _end_unstarted(self, record: RunRecord, reason: str, message: str, status: str = "failed") -> None:
        """End a run that has no executor (still queued, or recovered but never launched); files and index only."""
        record.status = status  # type: ignore[assignment]
        record.error = RunError(reason=reason, message=message)
        record.finished_at = now_iso()
        for s in record.steps:
            if s.status == "running":
                s.status = "cancelled"
        record.frontier, record.active = [], []
        save_record(self.paths, record)
        append_event(self.paths, record.ticket, record.seq, "run.finished", f"Run {record.seq} {status}: {message}")
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
        self.bus.board()

    async def _relabel_failed(self, record: RunRecord) -> None:
        gh = self.ports.github
        if gh is None or record.issue is None:
            return
        snap = self.paths.run_factory(record.ticket, record.seq)
        try:
            trigger = trigger_label(load_factory_file(snap)) if snap.is_file() else DEFAULT_TRIGGER
        except FactoryInvalid:
            trigger = DEFAULT_TRIGGER
        change = on_failure(record.labels, trigger)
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
        for req in await asyncio.to_thread(take_requests, self.paths):
            try:
                await self._handle_request(req)
            except (LookupError, ValueError) as exc:
                log.info("control request %s (%s) ignored: %s", req.id, req.action, exc)
            except Exception:
                log.exception("control request %s failed", req.id)

    async def _handle_request(self, req: ControlRequest) -> None:
        if req.action == "cancel" and req.number is not None:
            await self.cancel_issue(req.number)
        elif req.action == "cancel":
            await self.cancel_explore()
        elif req.action == "retry" and req.number is not None and req.mode is not None:
            await self.retry_issue(req.number, req.mode)
        elif req.action == "explore":
            await self.start_explore()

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

    async def run_until_idle(self, timeout: float = 60) -> None:
        deadline = time.monotonic() + timeout
        while self.index.active() or self._run_tasks:
            if time.monotonic() > deadline:
                raise TimeoutError("runs are still queued or running")
            await asyncio.sleep(0.05)

    def _active_run(self, number: int) -> RunRecord | None:
        latest = self.index.latest_for_issue(number)
        return latest if latest is not None and latest.status in ("queued", "running", "interrupted") else None

    async def cancel_issue(self, number: int) -> RunSummary:
        record = self._active_run(number)
        if record is None:
            raise LookupError(f"Issue #{number} has no active or queued run")
        return await self._cancel_record(record, number)

    async def cancel_explore(self) -> RunSummary:
        """Cancel the queued or running explorer run (it has no issue to cancel through)."""
        record = next(
            (r for r in self.index.active() if r.kind == "explore" and r.status in ("queued", "running", "interrupted")),
            None,
        )
        if record is None:
            raise LookupError("No explore run is queued or running")
        return await self._cancel_record(record, None)

    async def _cancel_record(self, record: RunRecord, number: int | None) -> RunSummary:
        key = (record.ticket, record.seq)
        if self._external is not None:
            self.paths.cancel_flag(record.ticket, record.seq).parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.paths.cancel_flag(record.ticket, record.seq), now_iso())
            write_request(self.paths, "cancel", number=number)  # number None = the explore run
            return summarize(record)
        task, executor = self._run_tasks.get(key), self._executors.get(key)
        if task is not None and executor is not None:
            executor.cancel()
            await asyncio.wait({task}, timeout=30)
        else:
            self._end_unstarted(record, "cancelled", "Cancelled", status="cancelled")
            await self._relabel_failed(record)
        self._wake.set()
        return summarize(self.index.load(record.ticket, record.seq))

    async def retry_issue(self, number: int, mode: Literal["scratch", "resume"]) -> RunSummary:
        latest = self.index.latest_for_issue(number)
        if latest is None:
            raise LookupError(f"Issue #{number} has no runs")
        if latest.status not in ("failed", "cancelled"):
            raise ValueError(f"The latest run of #{number} is {latest.status}; only failed or cancelled runs can be retried")
        if self._external is not None:
            write_request(self.paths, "retry", number=number, mode=mode)
            queued = latest.model_copy(update={"seq": latest.seq + 1, "status": "queued", "error": None, "steps": []})
            return summarize(queued)
        issue = await self._fresh_issue(number)
        if mode == "resume":
            record = self.create_run("issue", str(number), issue, resume=latest)
        else:
            record = self.create_run("issue", str(number), issue, reset=True)
        return summarize(record)

    async def _fresh_issue(self, number: int) -> GhIssueDetail:
        gh = self.ports.github
        if gh is not None:
            try:
                return await asyncio.to_thread(gh.get_issue, number)
            except Exception as exc:
                log.info("could not refresh issue #%s: %s", number, exc)
        return GhIssueDetail.model_validate_json(self.paths.issue_json(str(number)).read_text(encoding="utf-8"))

    async def start_explore(self) -> RunSummary:
        active = next((r for r in self.index.active() if r.kind == "explore"), None)
        if active is not None:
            return summarize(active)
        if self._external is not None:
            write_request(self.paths, "explore")
            seq = self.paths.next_seq(EXPLORE_TICKET)
            return RunSummary(
                ticket=EXPLORE_TICKET, seq=seq, kind="explore", status="queued", factory_name=None, issue=None,
                created_at=now_iso(), started_at=None, finished_at=None, duration_ms=None, cost_usd=0.0,
                error=None, pr=None,
            )
        return summarize(self.create_run("explore", EXPLORE_TICKET))

    # ---- moving issues --------------------------------------------------------------------

    def _trigger(self) -> str:
        try:
            return trigger_label(self.load_active_factory()[1])
        except FactoryUnavailable:
            return DEFAULT_TRIGGER

    async def move_issue(self, number: int, req: MoveIssueRequest) -> None:
        gh = self.ports.github
        if gh is None:
            raise GitHubNotConfigured()
        trigger = self._trigger()
        if req.to == "backlog":
            if self._active_run(number) is not None:
                await self.cancel_issue(number)
            await asyncio.to_thread(gh.remove_labels, number, [trigger, FAILED])
            self._update_row(number, remove=[trigger, FAILED], ready=False)
        else:
            detail = await asyncio.to_thread(gh.get_issue, number)
            await asyncio.to_thread(gh.add_labels, number, [trigger])
            self._place_in_ready(detail, trigger, req.before)
            if self._external is None and self._active_run(number) is None:
                latest = self.index.latest_for_issue(number)
                reset = latest is not None and latest.status in ("failed", "cancelled")
                try:
                    self.create_run("issue", str(number), detail, reset=reset)
                except FactoryUnavailable as exc:  # the label is set; a run is queued once a factory is active
                    self._factory_error = str(exc)
        self.bus.board()

    def _update_row(self, number: int, *, remove: list[str], ready: bool) -> None:
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
            if row is None:
                return
            row.labels_json = json.dumps([x for x in json.loads(row.labels_json) if x not in remove])
            if not ready:
                row.queue_pos = None
                row.ready_since = None
            s.add(row)
            s.commit()

    def _place_in_ready(self, detail: GhIssueDetail, trigger: str, before: int | None) -> None:
        """Mark the issue Ready and give it a `queue_pos` before issue `before` (None = end of the queue)."""
        queued_tickets = {int(r.ticket) for r in self.index.active() if r.kind == "issue" and r.status == "queued"}
        with Session(self.engine) as s:
            row = s.get(IssueRow, detail.number) or IssueRow(number=detail.number)
            apply_issue(row, detail)
            labels = json.loads(row.labels_json)
            if trigger not in labels:
                row.labels_json = json.dumps([*labels, trigger])
            row.ready_since = row.ready_since or utcnow()
            s.add(row)
            s.flush()
            ready = [
                r for r in s.exec(select(IssueRow)).all()
                if r.number != detail.number and (r.ready_since is not None or r.number in queued_tickets)
            ]
            ready.sort(key=lambda r: (
                r.queue_pos if r.queue_pos is not None else _FAR,
                r.ready_since.timestamp() if r.ready_since else _FAR, r.number,
            ))
            for i, r in enumerate(ready, start=1):  # normalise so neighbours have distinct integer positions
                r.queue_pos = float(i)
                s.add(r)
            target = next((r.queue_pos for r in ready if r.number == before), None)
            row.queue_pos = target - 0.5 if target is not None else float(len(ready) + 1)
            s.add(row)
            s.commit()
