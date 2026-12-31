"""The `verify` run (Prod verify, docs/prod.md): deploy the merged commit, smoke-test prod, report the outcome.

A verify run has no workflow graph. Its steps are synthetic: with a sandbox, `sandbox` (up), `sandbox_smoke` and
`sandbox_down` come first (docs/sandbox.md, "The verify stage"); then `deploy` (`ProdService.deploy <merge sha>`), `smoke`
(`run_smoke`, both toggle passes when the task had a toggle) and `outcome`. A succeeded run is what turns the task
Done. Ask mode: the run is created `waiting` (see `Runtime.queue_verify`) and only starts after an approval. The global
"Pause all deploys" switch keeps a run `queued` until it is cleared (`Runtime._schedule`).

The steps are idempotent so a run that was interrupted resumes: a step that succeeded is not run again, and a deploy
the release log already shows for this run is not repeated."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from .deploy_group import tried_to_deploy
from .states import is_in_flight
from .. import prod_verify, sandbox, toggles_setup
from ..prod import AlreadyLive, LiveUnknown, ProdBusy, ProdError, ProdService
from ..sandbox_smoke import smoke_in_snapshot
from ..schemas import RunError, RunRecord, SandboxJobRef, SandboxResult, SandboxStage, StepRecord, StepStatus
from ..smoke import run_smoke
from ..toggles import load_prod
from ..vcs.git import GitCli
from .deliver import RunFailure
from .executor import ExecEnv
from .paths import step_id
from .runindex import append_event, end_wait, now_iso, run_duration_ms, save_record, save_step
from .verify_recovery import failed_pass_of

log = logging.getLogger("mifal.runtime")

DEPLOY, SMOKE, OUTCOME = "deploy", "smoke", "outcome"
SANDBOX, SANDBOX_SMOKE, SANDBOX_DOWN = "sandbox", "sandbox_smoke", "sandbox_down"
_NAMES = {
    DEPLOY: "Deploy", SMOKE: "Smoke", OUTCOME: "Outcome", SANDBOX: "Sandbox", SANDBOX_SMOKE: "Sandbox smoke",
    SANDBOX_DOWN: "Sandbox down",
}
_TRACEBACK = "Traceback (most recent call last)"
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
        self._already_live = False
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
        except _Parked:
            pass  # a hold (or the Ask approval) saved the run as `waiting`: an answer queues it again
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
            if not r.steps:
                self._event("run.started", f"Run {r.seq} started: verify {self.info.sha[:7]} on prod")
            self._save()
        if self._done(DEPLOY) is None and prod_verify.deploys_paused(self.env.project):
            raise _Held()
        await self._sandbox()
        self._defer_to_newer()
        self._lead_auto()
        await self._deploy()
        if self._already_live:  # a newer (or the same) commit is live: nothing was deployed, nothing to smoke-test
            await self._finish("succeeded")
            return
        await self._smoke()
        await self._outcome()

    # ---- sandbox -----------------------------------------------------------------------------

    def _sandbox_record(self) -> tuple[str, str] | None:
        """(sandbox name, how the commit got past it) for the release log; None when the run had no sandbox."""
        sb = self.info.sandbox
        if sb is None:
            return None
        if sb.without_sandbox:
            return sb.name, "deployed_anyway" if sb.decision == "deploy_anyway" else "without_sandbox"
        return sb.name, "passed" if sb.passed_sha == self.info.sha else "not_run"

    async def _sandbox(self) -> None:
        """The merged commit goes through the board's sandbox before prod: up, smoke, down. A failure parks the run."""
        info = self.info
        if self._done(DEPLOY) is not None:
            return
        sb = info.sandbox
        if sb is None:
            name = await asyncio.to_thread(self._pick_sandbox)
            if name:
                sb = info.sandbox = SandboxStage(name=name)
        if sb is not None:
            if sb.hold is not None and sb.decision is not None:
                self._apply_decision(sb)
            if not sb.without_sandbox and sb.passed_sha != info.sha:
                await self._sandbox_run(sb)
        # Ask before deploy: asked here, with the sandbox result (also when the sandbox vanished since queueing)
        if info.mode == "ask" and not info.approved_at:  # Ask before deploy: asked now, with the sandbox result
            info.awaiting_approval = True
            self.record.status, self.record.waiting_since = "waiting", now_iso()
            self._event("info", "Waiting for the approval to deploy" if sb is None else "The sandbox passed: waiting for the approval to deploy")
            self._save()
            self._notify("approval")
            raise _Parked()

    def _defer_to_newer(self) -> None:
        """Auto mode: when a newer commit waits to be deployed by an automatic run too, only that one deploys, once, for
        all (docs/prod.md). This run parks as a member and takes its result."""
        r, info = self.record, self.info
        if info.mode != "auto" or info.deploy_id or self._done(DEPLOY) is not None:
            return
        group = getattr(self.env, "group", None)
        if group is None:
            return
        newer = group.newer_auto_run(r)
        if newer is None:
            return
        assert newer.verify is not None
        info.wait_for, info.deploy_id, info.leader = "group", f"{newer.ticket}-{newer.seq}", int(newer.ticket)
        info.awaiting_approval = False
        r.status, r.waiting_since = "waiting", now_iso()
        self._event("info", f"A newer commit (#{newer.ticket}) deploys for everything merged: this one goes live with it")
        self._save()
        raise _Parked()

    def _lead_auto(self) -> None:
        """Auto mode, this run deploys for everything merged: it is the leader of the deploy (so a failure shows on the
        Deploy page and a person decides). It first parks for a person when it would ship what nobody asked about: a
        waiting ticket of an Ask board, a rolled-back ticket, or after a failed deploy nobody decided about (docs/prod.md)."""
        r, info = self.record, self.info
        group = getattr(self.env, "group", None)
        if info.mode != "auto" or group is None or self._done(DEPLOY) is not None:
            return
        if not info.approved_at and not info.deploy_id:
            why = group.auto_blocker(r)
            if why:
                info.awaiting_approval, info.wait_for = True, ""
                r.status, r.waiting_since = "waiting", now_iso()
                self._event("info", f"Waiting for the approval to deploy: {why}")
                self._save()
                self._notify("approval")
                raise _Parked()
        if not info.deploy_id or info.deploy_id == f"{r.ticket}-{r.seq}":
            info.deploy_id, info.leader = f"{r.ticket}-{r.seq}", int(r.ticket)
            members = [int(m.ticket) for m in group.members_of(r)]
            info.deploy_tickets = sorted({int(r.ticket), *members, *info.deploy_tickets})
            self._save()

    def _pick_sandbox(self) -> str:
        return sandbox.get_default(self.env.project, self.env.engine, self.record.workflow_id)

    def _apply_decision(self, sb: SandboxStage) -> None:
        """The person's answer to a hold (`Runtime.sandbox_decision`)."""
        info, d = self.info, sb.decision
        self._event("info", f"Sandbox hold answered: {str(d).replace('_', ' ')}")
        if d in ("deploy_anyway", "deploy_without_sandbox"):
            sb.without_sandbox, sb.hold = True, None
            info.approved_at = info.approved_at or now_iso()  # a typed "yes" is the approval
        elif d == "retry":
            sb.hold, sb.decision, sb.result = None, None, None
        elif d == "fix":
            raise RunFailure("sandbox_failed", f"The sandbox {sb.name} failed; a fix run follows: {sb.reason}"[:600])
        else:
            raise RunFailure("sandbox_failed", f"Stopped after the sandbox {sb.name} failed: {sb.reason}"[:600])

    async def _sandbox_run(self, sb: SandboxStage) -> None:
        r, info, project = self.record, self.info, self.env.project
        info.phase, sb.phase, sb.reason, sb.checks, sb.log_tail, sb.result = "sandbox", "up", "", [], "", None
        self._save()
        up = self._begin(SANDBOX)
        git = GitCli(project.root)
        lines: list[str] = []
        ref = SandboxJobRef(holder=f"verify run {r.seq} of #{r.ticket}", kind="verify", sha=info.sha, started_at=now_iso())
        held = False
        target: sandbox.Target | None = None
        tmp: Path | None = None
        outcome: tuple[str, str, str, list[str]] | None = None
        try:
            try:
                await asyncio.to_thread(sandbox.acquire, project, sb.name, ref, lines.append)
                held = True
                tmp = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="mifal-verify-sandbox-"))
                lines.append(f"Checking out {info.sha[:7]} for sandbox {sb.name}")
                await asyncio.to_thread(git.ensure_detached_worktree, tmp / "src", info.sha)
                target = await asyncio.to_thread(sandbox.new_target, project, sb.name)
                res = await asyncio.to_thread(sandbox.start_and_wait, project, target, info.sha, tmp / "src", lines.append)
            except Exception as exc:  # noqa: BLE001 - SSH down, a busy sandbox, a broken config: the person is asked
                res = SandboxResult(status="failed", summary=f"{type(exc).__name__}: {exc}")
            tail = "\n".join(lines)[-sandbox.LOGS_CAP:]
            self._write(up, "sandbox.json", {"sandbox": sb.name, "status": res.status, "summary": res.summary, "log": tail})
            if res.status != "ok":
                kind = "crash" if _TRACEBACK in tail else "cannot_start"
                self._end(up, "failed", f"Sandbox {sb.name} did not start: {res.summary}")
                outcome = (kind, res.summary or "the sandbox did not come up", tail, [])
            else:
                assert target is not None
                sb.url = target.url
                self._end(up, "succeeded", f"Sandbox {sb.name} is up at {target.url}")
                outcome = await self._sandbox_smoke(sb, git, target.url)
        finally:
            await self._sandbox_down(project, target, tmp, git, held, sb)
        if outcome is not None:
            self._hold(sb, *outcome)
        sb.passed_sha, sb.result, sb.phase = info.sha, "passed", "done"
        self._save()

    async def _sandbox_smoke(self, sb: SandboxStage, git: GitCli, url: str) -> tuple[str, str, str, list[str]] | None:
        """The suites of the merged commit against the sandbox (both toggle passes when the plan had a toggle).
        None: it passed; else the hold to ask."""
        r, info = self.record, self.info
        sb.phase = "smoke"
        info.phase = "sandbox"
        step = self._begin(SANDBOX_SMOKE)
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        try:
            report = await asyncio.to_thread(
                smoke_in_snapshot, self.env.project, git, info.sha, step_dir, url, r.ticket, info.toggle, info.suites)
        except Exception as exc:  # noqa: BLE001 - the smoke could not run at all: not a code failure
            self._end(step, "failed", f"The sandbox smoke could not run: {exc}")
            return "cannot_start", f"The smoke tests could not run: {type(exc).__name__}: {exc}", "", []
        step.files.smoke = "smoke.json" if (step_dir / "smoke.json").is_file() else None
        s = report.summary
        line = f"{s.passed}/{s.total} checks passed" + (f", {s.failed} failed" if s.failed else "")
        if report.ok:
            self._end(step, "succeeded", line)
            return None
        if report.not_run:  # the wall could not start (#1472): a problem of this computer, not of the code: Retry, not Fix
            self._end(step, "failed", report.errors[0])
            return "cannot_start", report.errors[0], "", []
        info.failed_pass = failed_pass_of(report) if info.toggle else None  # type: ignore[assignment]
        checks = [f"{p.name}: {c.name}: {c.error or c.status}" for p in report.passes for c in p.results
                  if c.status not in ("pass", "skipped")]
        checks = [*report.errors, *checks]
        reason = report.errors[0] if report.errors else line
        self._end(step, "failed", f"The sandbox smoke tests failed: {reason}")
        return "smoke_failed", reason, "", checks[:50]

    async def _sandbox_down(self, project: Any, target: Any, tmp: Path | None, git: GitCli, held: bool,
                            sb: SandboxStage) -> None:
        """Always: `down`, the checkout removed, the sandbox released (every outcome, a cancel included)."""
        try:
            if target is not None:
                sb.phase = "down"
                step = self._begin(SANDBOX_DOWN)
                res = await asyncio.to_thread(sandbox.bring_down, project, target)
                self._end(step, "succeeded" if res.status == "ok" else "failed", res.summary or "")
        except Exception:  # noqa: BLE001 - a sandbox that will not go down never changes the outcome
            log.exception("sandbox %s did not go down", sb.name)
        finally:
            if tmp is not None:
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(git.remove_worktree, tmp / "src")
                shutil.rmtree(tmp, ignore_errors=True)
            if held:
                sandbox.release(project, sb.name)

    def _hold(self, sb: SandboxStage, kind: str, reason: str, tail: str, checks: list[str]) -> None:
        """Park the run: prod is not deployed, the person decides (`Runtime.sandbox_decision`). Notified once."""
        r = self.record
        sb.hold, sb.reason, sb.log_tail, sb.checks, sb.decision = kind, reason, tail, checks, None  # type: ignore[assignment]
        sb.result = "failed" if kind == "smoke_failed" else "cannot_start"
        sb.phase = "done"
        r.status, r.waiting_since = "waiting", now_iso()
        self._event("info", f"Waiting for you: sandbox {sb.name} {'smoke failed' if kind == 'smoke_failed' else 'could not start'}: {reason}")
        self._save()
        self._notify("sandbox_hold")
        raise _Parked()

    # ---- deploy ------------------------------------------------------------------------------

    async def _deploy(self) -> None:
        r, info = self.record, self.info
        done = self._done(DEPLOY)
        if done is not None:
            return
        step = self._begin(DEPLOY)
        svc = ProdService(self.env.project, self.env.engine)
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
                release, result = await svc.deploy(info.sha, r.ticket, r.seq, sandbox=self._sandbox_record(),
                                                   confirm_live=info.confirm_live, on_start=self._mark_tried)
                break
            except AlreadyLive as exc:
                if self._smoke_owed():  # a retry of a deploy whose smoke test failed: the smoke test runs again
                    info.release = exc.release or info.release
                    self._end(step, "succeeded", f"Already live as {exc.release or 'a release'}: only the smoke test runs again")
                    self._after_deploy()
                    return
                info.live_note = f"Live since {now_iso()[:10]}, with release {exc.release or 'unnamed'}"
                info.release = exc.release or info.release
                self._end(step, "succeeded", f"Nothing deployed: {exc}")
                self._already_live = True
                self._save()
                return
            except LiveUnknown as exc:
                self._park_unknown(step, str(exc))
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
        hint = (result.logs_hint or "").strip()  # e.g. what the wall would have blocked under `report` (#1472)
        summary = f"Deployed {info.sha[:7]} as {info.release or 'a new release'}"
        self._end(step, "succeeded", f"{summary}. {hint}" if hint else summary)
        self._after_deploy()
        self._notify("deploy_finished")

    def _smoke_owed(self) -> bool:
        """mifal tried to deploy this very commit before (an earlier verify run of this ticket, or this run before it was
        interrupted), and it was not rolled back or toggled off: its smoke test is what is still owed."""
        r, info = self.record, self.info
        if info.tried_sha == info.sha and info.recovery not in ("rolled_back", "toggled_off"):
            return True
        for earlier in self.env.index.list(ticket=r.ticket, limit=100):
            if earlier.kind != "verify" or earlier.seq >= r.seq:
                continue
            old = self.env.index.load(earlier.ticket, earlier.seq)
            if old.verify is not None and old.verify.sha == info.sha and tried_to_deploy(self.env.index, old):
                return True
        return False

    def _mark_tried(self) -> None:
        """Saved right before `deploy.sh deploy` starts: a failure or a lost connection after the switch still leaves it."""
        self.info.tried_sha = self.info.sha
        self._save()

    def _park_unknown(self, step: StepRecord, message: str) -> None:
        """The live version cannot be compared with this commit: nothing is deployed, a person sees both and types yes."""
        info = self.info
        self._end(step, "interrupted", message)
        info.awaiting_approval, info.wait_for, info.approved_at, info.confirm_live = True, "live_unknown", None, None
        self.record.status, self.record.waiting_since = "waiting", now_iso()
        self._event("info", message)
        self._save()
        self._notify("approval")
        raise _Parked()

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
            toggle=info.toggle, suites=info.suites, env=env, project=self.env.project,
        )
        step.files.smoke = "smoke.json" if (step_dir / "smoke.json").is_file() else None
        s = report.summary
        line = f"{s.passed}/{s.total} checks passed" + (f", {s.failed} failed" if s.failed else "")
        if not report.ok:
            info.failed_pass = failed_pass_of(report) if info.toggle else None  # type: ignore[assignment]
            reason = report.errors[0] if report.errors else line
            # a wall that cannot start is not a failing service: the same stop for a person, with its own words
            self._fail_step(step, reason if report.not_run else f"The smoke tests failed: {reason}")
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
        # a failed deploy or smoke test is decided by a person (Roll back, Keep it live, Toggle off, Retry): nothing is
        # rolled back, reverted or fixed by itself. Only a failed sandbox test goes to the failure policy (`_recovers`)
        by_button = failure is None or not _recovers(failure)
        if status == "failed" and self.env.recover is not None and failure is not None and not by_button:
            # the failure policy (the fix run a person picked) runs while the run is still open: the train holds until then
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
        elif status == "failed" and (self.env.recover is None or failure is None or by_button):
            self._notify("failed")


def _recovers(failure: RunFailure) -> bool:
    """Only a sandbox failure (nothing was deployed: the person picked "Fix run") goes to the failure policy by itself;
    a failed deploy or smoke test is decided by a person on the Deploy page (docs/prod.md). A test seam."""
    return failure.reason == "sandbox_failed"


class _Parked(Exception):
    """The run is saved `waiting` for a person (a sandbox hold, or the Ask approval after the sandbox)."""


class _Held(Exception):
    """The kill switch is on: the run goes back to the queue before the deploy."""

