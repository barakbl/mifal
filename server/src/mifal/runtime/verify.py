"""The `verify` run (Prod verify, docs/prod.md): deploy the merged commit, smoke-test prod, report the outcome.

A verify run has no workflow graph. Its steps are synthetic: `deploy` (`ProdService.deploy <merge sha>`), `smoke`
(`run_smoke`, both toggle passes when the task had a toggle) and `outcome`. A succeeded run is what turns the task
Done. Ask mode: the run is created `waiting` (see `Runtime.queue_verify`) and only starts after an approval. The global
"Pause all deploys" switch keeps a run `queued` until it is cleared (`Runtime._schedule`).

The steps are idempotent so a run that was interrupted resumes: a step that succeeded is not run again, and a deploy
the release log already shows for this run is not repeated."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .states import is_in_flight
from .. import prod_verify, toggles_setup
from ..prod import ProdBusy, ProdError, ProdService
from ..schemas import RunError, RunRecord, StepRecord, StepStatus
from ..smoke import run_smoke
from ..toggles import load_prod
from .deliver import RunFailure
from .executor import ExecEnv
from .paths import step_id
from .runindex import append_event, end_wait, now_iso, run_duration_ms, save_record, save_step
from .verify_recovery import failed_pass_of

log = logging.getLogger("mifal.runtime")

DEPLOY, SMOKE, OUTCOME = "deploy", "smoke", "outcome"
_NAMES = {DEPLOY: "Deploy", SMOKE: "Smoke", OUTCOME: "Outcome"}
_BUSY_RETRIES = 24  # another production action (a manual deploy or rollback) holds the script: wait, up to ~2 min
_BUSY_WAIT_S = 5.0


class VerifyExecutor:
    """Same surface as `RunExecutor` for the engine: `record`, `run()` and `cancel()`."""

    def __init__(self, env: ExecEnv, record: RunRecord) -> None:
        self.env = env
        self.record = record
        self.paths = env.paths
        self._t0: dict[str, float] = {}
        self._work: asyncio.Task[None] | None = None
        self._cancelled = False
        assert record.verify is not None, "a verify run carries its VerifyInfo"

    # ---- helpers -----------------------------------------------------------------------------

    @property
    def info(self) -> Any:
        assert self.record.verify is not None
        return self.record.verify

    def _event(self, type_: str, message: str, **data: object) -> None:
        append_event(self.paths, self.record.ticket, self.record.seq, type_, message, **data)

    def _notify(self, event: str) -> None:
        if self.env.notify is not None:
            try:
                self.env.notify(event, self.record)
            except Exception:  # noqa: BLE001 - a missing message never fails the run
                log.exception("verify notification %s failed", event)

    def _save(self, step: StepRecord | None = None) -> None:
        r = self.record
        r.active = [s.node_id for s in r.steps if s.status == "running"]
        save_record(self.paths, r)
        if step is not None:
            save_step(self.paths, r, step.index)
        self.env.index.upsert(r)
        self.env.bus.run(r.ticket, r.seq)
        if step is not None:
            self.env.bus.step(r.ticket, r.seq, step.id)
        self.env.bus.board()

    def cancel(self) -> None:
        self._cancelled = True
        if self._work is not None:
            self._work.cancel()

    def _begin(self, node_id: str) -> StepRecord:
        r = self.record
        index = max((s.index for s in r.steps), default=0) + 1
        name = _NAMES[node_id]
        step = StepRecord(
            id=step_id(index, name), index=index, node_id=node_id, node_type="prod_verify", node_name=name,
            status="running", started_at=now_iso(),
            attempt=1 + sum(1 for s in r.steps if s.node_id == node_id and s.status != "interrupted"),
        )
        r.steps.append(step)
        self._t0[step.id] = time.monotonic()
        self.paths.step_dir(r.ticket, r.seq, step.id).mkdir(parents=True, exist_ok=True)
        self._event("step.started", f"Started {step.id}", step=step.id)
        self._save(step)
        return step

    def _end(self, step: StepRecord, status: StepStatus, summary: str = "", error: RunError | None = None) -> None:
        step.status = status
        step.summary = summary or step.summary
        step.error = error or step.error
        step.finished_at = now_iso()
        step.duration_ms = int((time.monotonic() - self._t0.get(step.id, time.monotonic())) * 1000)
        self._event("step.finished", f"Finished {step.id}: {step.summary or status}", step=step.id, status=status)
        self._save(step)

    def _done(self, node_id: str) -> StepRecord | None:
        return next((s for s in self.record.steps if s.node_id == node_id and s.status == "succeeded"), None)

    def _write(self, step: StepRecord, name: str, data: Any) -> None:
        path = self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / name
        text = json.dumps(data, indent=2, ensure_ascii=False, default=str)
        from ..runtime.redact import project_redactor

        path.write_text(project_redactor(self.env.project).text(text) + "\n", encoding="utf-8")

    # ---- entry point -------------------------------------------------------------------------

    async def run(self) -> None:
        r = self.record
        try:
            self._work = asyncio.ensure_future(self._body())
            await self._work
        except asyncio.CancelledError:
            if self._cancelled:  # a person cancelled the run
                await self._finish("cancelled", RunFailure("cancelled", "Cancelled"))
                return
            raise  # the runtime is stopping: leave the run as it is, recovery resumes it
        except RunFailure as f:
            await self._finish("cancelled" if f.reason == "cancelled" else "failed", f)
        except _Held:
            r.status, r.started_at = "queued", None  # the kill switch: the scheduler starts it again once the switch is cleared
            self._event("info", "Held before the deploy: all deploys are paused")
            self._save()
        except Exception as exc:  # noqa: BLE001 - a bug must still end the run cleanly
            log.exception("verify run %s/%s crashed", r.ticket, r.seq)
            await self._finish("failed", RunFailure("step_error", f"{type(exc).__name__}: {exc}"))

    async def _body(self) -> None:
        r = self.record
        if r.status != "running":
            r.status = "running"
            r.started_at = r.started_at or now_iso()
            self._event("run.started", f"Run {r.seq} started: verify {self.info.sha[:7]} on prod")
            self._save()
        if self._done(DEPLOY) is None and prod_verify.deploys_paused(self.env.project):
            raise _Held()
        await self._deploy()
        await self._smoke()
        await self._outcome()

    # ---- deploy ------------------------------------------------------------------------------

    async def _deploy(self) -> None:
        r, info = self.record, self.info
        done = self._done(DEPLOY)
        if done is not None:
            return
        step = self._begin(DEPLOY)
        svc = ProdService(self.env.project)
        prior = next(
            (e for e in svc.history(200) if e.action == "deploy" and e.result == "ok" and e.sha == info.sha
             and e.ticket == r.ticket and e.run == r.seq),
            None,
        )
        if prior is not None:  # interrupted after the script finished: it is not run twice
            info.release = prior.release
            self._write(step, "deploy.json", prior.model_dump())
            self._end(step, "succeeded", f"Already deployed as {prior.release} (resumed)")
            self._after_deploy()
            return
        info.phase = DEPLOY
        self._save(step)
        self._notify("deploy_started")
        result = None
        for attempt in range(_BUSY_RETRIES):
            try:
                release, result = await svc.deploy(info.sha, r.ticket, r.seq)
                break
            except ProdBusy:
                if attempt == _BUSY_RETRIES - 1:
                    self._fail_step(step, "Another production action kept the deploy script busy")
                await asyncio.sleep(_BUSY_WAIT_S)
            except ProdError as exc:
                self._fail_step(step, str(exc))
        assert result is not None
        info.release, info.url = result.release or release.release, result.url or info.url
        self._write(step, "deploy.json", {"result": result.model_dump(), "release": release.model_dump()})
        if result.status != "ok":
            self._notify("deploy_finished")
            self._fail_step(step, f"The deploy failed: {result.summary or 'deploy.sh reported a failure'}")
        self._end(step, "succeeded", f"Deployed {info.sha[:7]} as {info.release or 'a new release'}")
        self._after_deploy()
        self._notify("deploy_finished")

    def _after_deploy(self) -> None:
        self.info.phase = SMOKE
        self._save()

    def _fail_step(self, step: StepRecord, message: str) -> None:
        err = RunError(reason="verify_failed", message=message, step=step.id)
        self._end(step, "failed", message, err)
        raise RunFailure("verify_failed", message, step.id)

    # ---- smoke -------------------------------------------------------------------------------

    async def _smoke(self) -> None:
        r, info = self.record, self.info
        if self._done(SMOKE) is not None:
            return
        if info.wait_s and not any(s.node_id == SMOKE for s in r.steps):
            self._event("info", f"Waiting {info.wait_s}s before the smoke tests")
            await asyncio.sleep(info.wait_s)
        step = self._begin(SMOKE)
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        from ..runtime.executor import load_allowed_env

        env = load_allowed_env(self.env.project)
        report = await asyncio.to_thread(
            run_smoke, self.env.project.root, step_dir, repo=self.env.project.root.name, ticket=r.ticket,
            toggle=info.toggle, suites=info.suites, env=env,
        )
        step.files.smoke = "smoke.json" if (step_dir / "smoke.json").is_file() else None
        s = report.summary
        line = f"{s.passed}/{s.total} checks passed" + (f", {s.failed} failed" if s.failed else "")
        if not report.ok:
            info.failed_pass = failed_pass_of(report) if info.toggle else None  # type: ignore[assignment]
            reason = report.errors[0] if report.errors else line
            self._fail_step(step, f"The smoke tests failed: {reason}")
        self._end(step, "succeeded", line)

    # ---- outcome -----------------------------------------------------------------------------

    async def _outcome(self) -> None:
        step = self._begin(OUTCOME)
        await self._check_toggles()
        self.info.phase = OUTCOME
        self._end(step, "succeeded", f"Verified: {self.info.sha[:7]} is live" + (f" as {self.info.release}" if self.info.release else ""))
        await self._finish("succeeded")

    async def _check_toggles(self) -> None:
        """Best effort: the deploy may have just made the toggle service reachable (issue #180)."""
        try:
            if load_prod(self.env.project) is not None:
                await asyncio.to_thread(toggles_setup.check, self.env.project)
        except Exception:  # noqa: BLE001 - never fails a verify run
            log.exception("toggle setup check failed")

    async def _finish(self, status: str, failure: RunFailure | None = None) -> None:
        r = self.record
        for s in r.steps:
            if is_in_flight(s.status):
                self._end(s, "cancelled" if status == "cancelled" else "failed")
        if failure is not None:
            r.error = RunError(reason=failure.reason, message=failure.message, step=failure.step)
            if failure.reason == "cancelled":
                r.error.step = min((s.id for s in r.steps if s.status == "cancelled"), default=None)
        if status == "failed" and self.env.recover is not None and failure is not None:
            # prod is made safe and the fix run starts while the run is still open: the train holds until then
            self._save()
            self._notify("failed")
            await self.env.recover(r)
        r.status = status  # type: ignore[assignment]
        r.frontier, r.active = [], []
        end_wait(r)
        r.finished_at = now_iso()
        r.duration_ms = run_duration_ms(r)
        self._event("run.finished", f"Run {r.seq} {status}" + (f": {failure.message}" if failure else ""), status=status)
        self._save()
        if status == "succeeded":
            self._notify("passed")
        elif status == "failed" and (self.env.recover is None or failure is None):
            self._notify("failed")


class _Held(Exception):
    """The kill switch is on: the run goes back to the queue before the deploy."""

