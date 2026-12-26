"""The failure policy of Prod verify (docs/prod.md, "When verify fails"): make prod safe, then fix the change once.

When a `verify` run fails:

1. **Make prod safe**, the cheapest way. Only the feature pass failed (the base pass, toggle Off, passed) and the task
   has a toggle: turn the toggle Off, prod needs no redeploy. Anything else (the base pass failed, no toggle, the
   deploy failed): `deploy.sh rollback <last verified release>`, the base smoke again to confirm prod is healthy, and a
   revert PR merged without review so main keeps matching prod (it still has to pass the checks). A rollback that
   fails stops the repo (the same switch as Pause) and sends an urgent message: nothing more happens by itself.
2. **One automatic fix run** (kind `feedback`, `feedback.kind = "verify"`) whose brief carries the failure
   (`verify-failure.json` in the failed verify run's folder).
3. **A second failure** of the same task: prod is made safe again, nothing else is automatic, the card stays Failed and
   a "needs you" message goes out.

Every step lands in the verify run (steps, events) and in the release log (toggle changes, deploys, rollbacks).
The manual actions (Roll back now, Toggle off, Retry verify) use the same pieces and start no fix run.

Nothing is rolled back automatically for a failed deploy or smoke test: the run stays Failed and a person decides (Roll
back, Keep it live, Toggle off, Retry; docs/prod.md). `on_failure` still runs for a failed sandbox test: when the
person picked "Fix run" there, it starts the one fix run (nothing was deployed, nothing to roll back)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .states import is_succeeded_or_failed
from .. import live_version, toggles
from ..prod import ProdBusy, ProdError, ProdService
from ..schemas import FeedbackRef, RunRecord, StepRecord
from ..settings import load_settings
from ..smoke import run_smoke
from ..smoke.models import SmokeReport
from .paths import step_id
from .ports import GitError, GitHubError
from .runindex import append_event, now_iso, save_record, save_step

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

FAILURE_FILE = "verify-failure.json"
ROLLBACK, CONFIRM, REVERT, TOGGLE_OFF = "rollback", "confirm", "revert", "toggle_off"
_NAMES = {ROLLBACK: "Rollback", CONFIRM: "Confirm smoke", REVERT: "Revert PR", TOGGLE_OFF: "Toggle off"}
_BUSY_RETRIES = 24
_BUSY_WAIT_S = 5.0
_BUNDLE_CAP = 6000


class RecoveryRefused(Exception):
    """A manual action that does not apply (no release to go back to, no toggle, ...)."""


@dataclass
class Decision:
    action: str  # toggle_off | rollback
    target: str | None = None  # rollback: the release to go back to
    why: str = ""


def failed_pass_of(report: SmokeReport) -> str | None:
    """Which pass of a two-pass smoke run failed first: `base` (toggle Off) or `feature`; None for a single pass."""
    by_name = {p.name: p for p in report.passes}
    if "single" in by_name:
        return None
    if not by_name and not report.errors:
        return None

    def ok(name: str) -> bool:
        p = by_name.get(name)
        return p is not None and p.summary.failed == 0 and p.summary.total > 0

    if not ok("base"):
        return "base"
    if not ok("feature"):
        return "feature"
    return None


def last_verified_release(svc: ProdService, index: Any, exclude: str = "") -> str | None:
    """The newest release of the log that a succeeded verify run deployed (a release nobody verified is not a safe
    place to go back to), other than `exclude` (the failing one)."""
    for e in svc.history(200):
        if e.action != "deploy" or e.result != "ok" or not e.release or e.release == exclude:
            continue
        if e.ticket is None or e.run is None:
            continue
        try:
            run = index.load(e.ticket, e.run)
        except (OSError, ValueError):
            continue
        if run.kind == "verify" and run.status == "succeeded":
            return str(e.release)
    return None


def decide(record: RunRecord, svc: ProdService, index: Any) -> Decision:
    """The decision rule (docs/prod.md): toggle Off when that isolates the failure, otherwise roll back."""
    info = record.verify
    assert info is not None
    failed = max((s for s in record.steps if s.status == "failed" and s.node_id in ("deploy", "smoke")),
                 key=lambda s: s.index, default=None)
    if info.toggle and failed is not None and failed.node_id == "smoke" and info.failed_pass == "feature":
        return Decision("toggle_off", why="only the feature pass failed: the base pass passed with the toggle Off")
    if info.toggle and failed is not None and failed.node_id == "smoke" and info.failed_pass == "base":
        why = "the base pass failed with the toggle Off"
    elif failed is not None and failed.node_id == "deploy":
        why = "the deploy failed"
    else:
        why = "the change has no toggle" if not info.toggle else "the failure is not isolated by the toggle"
    return Decision("rollback", last_verified_release(svc, index, info.release), why)


BUSY = ("rolling_back", "toggling")  # `VerifyInfo.recovery` while a manual action runs


class VerifyRecovery:
    """One per runtime. `on_failure` is called by the verify run itself; the `*_now` methods by a person."""

    def __init__(self, rt: Runtime) -> None:
        self.rt = rt

    # ---- plumbing ------------------------------------------------------------------------------

    @property
    def paths(self) -> Any:
        return self.rt.paths

    def _event(self, record: RunRecord, message: str, **data: object) -> None:
        append_event(self.paths, record.ticket, record.seq, "info", message, **data)

    def _notify(self, event: str, record: RunRecord) -> None:
        self.rt._notify_verify(event, record)

    def _save(self, record: RunRecord, step: StepRecord | None = None) -> None:
        save_record(self.paths, record)
        if step is not None:
            save_step(self.paths, record, step.index)
        self.rt.index.upsert(record)
        self.rt.bus.run(record.ticket, record.seq)
        self.rt.bus.board()

    def _begin(self, record: RunRecord, node_id: str) -> tuple[StepRecord, float]:
        index = max((s.index for s in record.steps), default=0) + 1
        step = StepRecord(
            id=step_id(index, _NAMES[node_id]), index=index, node_id=node_id, node_type="prod_verify",
            node_name=_NAMES[node_id], status="running", started_at=now_iso(),
            attempt=1 + sum(1 for s in record.steps if s.node_id == node_id),
        )
        record.steps.append(step)
        self.paths.step_dir(record.ticket, record.seq, step.id).mkdir(parents=True, exist_ok=True)
        self._event(record, f"Started {step.id}", step=step.id)
        self._save(record, step)
        return step, time.monotonic()

    def _end(self, record: RunRecord, step: StepRecord, t0: float, ok: bool, summary: str) -> None:
        step.status = "succeeded" if ok else "failed"
        step.summary = summary
        step.finished_at = now_iso()
        step.duration_ms = int((time.monotonic() - t0) * 1000)
        self._event(record, f"Finished {step.id}: {summary}", step=step.id, status=step.status)
        self._save(record, step)

    def _audit(self, record: RunRecord, kind: str, message: str, **data: object) -> None:
        """A run event for the Production tab and the run page: `data.kind` says what it is."""
        self._event(record, message, kind=kind, **data)

    # ---- the automatic policy ----------------------------------------------------------------

    async def on_failure(self, record: RunRecord) -> None:
        """Called while the failed verify run is still open (it holds the merge train). Never raises."""
        try:
            await self._on_failure(record)
        except Exception as exc:  # noqa: BLE001 - a bug here must never leave prod unreported
            log.exception("verify recovery of %s/%s crashed", record.ticket, record.seq)
            self._event(record, f"The failure policy crashed: {type(exc).__name__}: {exc}")
            self._notify("second_failure", record)  # "needs you": nothing is known to be safe

    async def _on_failure(self, record: RunRecord) -> None:
        info = record.verify
        assert info is not None
        second = bool(self._fix_runs(record.ticket))
        if record.error is not None and record.error.reason == "sandbox_failed":
            # prod was never deployed: nothing to make safe. Only "Fix run" goes on to a fix run.
            self._audit(record, "decision", "Failure policy: prod was not deployed, nothing to roll back")
            if info.sandbox is None or info.sandbox.decision != "fix":
                return
            if second:
                info.recovery = info.recovery or "needs_you"
                self._event(record, "The second failure of this task: nothing more happens automatically")
                self._save(record)
                self._notify("second_failure", record)
                return
            await self._start_fix(record)
            return
        svc = ProdService(self.rt.project)
        decision = await asyncio.to_thread(decide, record, svc, self.rt.index)
        self._audit(record, "decision", f"Failure policy: {decision.action.replace('_', ' ')} ({decision.why})",
                    action=decision.action, target=decision.target)
        safe = False
        if decision.action == "toggle_off":
            safe = await self._toggle_off(record)
            if not safe:
                decision = Decision("rollback", last_verified_release(svc, self.rt.index, info.release),
                                    "the toggle could not be turned off")
        if not safe:
            if decision.target is None:
                info.recovery = "no_target"
                self._event(record, "There is no verified release to roll back to; prod was left as it is")
                self._save(record)
                self._notify("no_rollback", record)
            else:
                if not await self._rollback(record, decision.target):
                    return  # the repo is stopped and a person was told: nothing more is automatic
                if not await self._revert(record):
                    return  # main and prod disagree: a person decides what runs next
        if second:
            info.recovery = "needs_you" if info.recovery is None else info.recovery
            self._event(record, "The second failure of this task: nothing more happens automatically")
            self._save(record)
            self._notify("second_failure", record)
            return
        await self._start_fix(record)

    # ---- toggle off --------------------------------------------------------------------------

    async def _toggle_off(self, record: RunRecord) -> bool:
        info = record.verify
        assert info is not None and info.toggle
        step, t0 = self._begin(record, TOGGLE_OFF)
        svc = ProdService(self.rt.project)
        try:
            cfg = toggles.load_prod(self.rt.project)
            if cfg is None:
                raise toggles.ToggleServiceError("the toggle service is not set up in prod.yaml")
            service = toggles.Service(self.rt.project, cfg)
            await asyncio.to_thread(service.put_toggle, info.toggle, "off", None)
        except Exception as exc:  # noqa: BLE001 - the caller rolls back instead
            msg = f"Could not turn the toggle {info.toggle} off: {exc}"
            await asyncio.to_thread(svc.record_toggle, info.toggle, "off", record.ticket, record.seq, False, msg)
            self._end(record, step, t0, False, msg)
            return False
        await asyncio.to_thread(svc.record_toggle, info.toggle, "off", record.ticket, record.seq, True,
                                f"toggle {info.toggle} turned Off after a failed verify")
        info.recovery = "toggled_off"
        self._end(record, step, t0, True, f"Toggle {info.toggle} is Off: prod is safe without a redeploy")
        self._audit(record, "toggle", f"Toggle {info.toggle} set to off", toggle=info.toggle, state="off")
        self._notify("toggle_off", record)
        return True

    # ---- rollback ----------------------------------------------------------------------------

    async def _rollback(self, record: RunRecord, target: str) -> bool:
        """`deploy.sh rollback <target>`, then the base smoke. False when either fails (the repo is stopped)."""
        info = record.verify
        assert info is not None
        svc = ProdService(self.rt.project)
        step, t0 = self._begin(record, ROLLBACK)
        self._notify("rollback_started", record)
        result = None
        error = ""
        for attempt in range(_BUSY_RETRIES):
            try:
                _, result = await svc.rollback(target, record.ticket, record.seq)
                break
            except ProdBusy:
                if attempt == _BUSY_RETRIES - 1:
                    error = "Another production action kept the deploy script busy"
                    break
                await asyncio.sleep(_BUSY_WAIT_S)
            except ProdError as exc:
                error = str(exc)
                break
        if result is None or result.status != "ok":
            error = error or (result.summary if result else "") or "deploy.sh reported a failure"
            self._end(record, step, t0, False, f"The rollback to {target} failed: {error}")
            await self._rollback_failed(record, f"The rollback to {target} failed: {error}")
            return False
        self._end(record, step, t0, True, f"Rolled back to {target}")
        info.rolled_back_to = target
        self._audit(record, "rollback", f"Rolled back to {target}", release=target)
        ok, line = await self._confirm_smoke(record)
        if not ok:
            await self._rollback_failed(record, f"Prod is not healthy after the rollback to {target}: {line}")
            return False
        info.recovery = "rolled_back"
        self._save(record)
        self._notify("rollback_finished", record)
        return True

    async def _confirm_smoke(self, record: RunRecord) -> tuple[bool, str]:
        """The base smoke (no toggle, no ticket spec) against the rolled-back prod."""
        info = record.verify
        assert info is not None
        step, t0 = self._begin(record, CONFIRM)
        step_dir = self.paths.step_dir(record.ticket, record.seq, step.id)
        from .executor import load_allowed_env

        report = await asyncio.to_thread(
            run_smoke, self.rt.project.root, step_dir, repo=self.rt.project.root.name, ticket=None, toggle=None,
            suites=[s for s in info.suites if s != "ticket"], env=load_allowed_env(self.rt.project),
        )
        step.files.smoke = "smoke.json" if (step_dir / "smoke.json").is_file() else None
        s = report.summary
        line = f"{s.passed}/{s.total} checks passed" + (f", {s.failed} failed" if s.failed else "")
        if not report.ok:
            line = report.errors[0] if report.errors else line
        self._end(record, step, t0, report.ok, line)
        return report.ok, line

    async def _rollback_failed(self, record: RunRecord, message: str) -> None:
        """Stop everything for this repo (the Pause switch) and tell a person, urgently."""
        info = record.verify
        assert info is not None
        info.recovery = "rollback_failed"
        self._audit(record, "rollback_failed", message)
        self._save(record)
        try:
            await self.rt.pause()
        except Exception:  # noqa: BLE001 - the urgent message must still go out
            log.exception("could not pause the repo after a failed rollback")
        self._notify("rollback_failed", record)

    # ---- revert PR ---------------------------------------------------------------------------

    async def _revert(self, record: RunRecord) -> bool:
        """Open a revert PR for the merge and merge it without review; it must still pass the checks. False when it
        could not (a person is told); nothing else is automatic then."""
        info = record.verify
        assert info is not None
        gh, git = self.rt.ports.github, self.rt.ports.git
        if gh is None or git is None:
            info.revert_pending = False
            return True  # no GitHub: nothing to revert here
        step, t0 = self._begin(record, REVERT)
        try:
            number = await self._open_revert_pr(record)
            if number is None:
                self._end(record, step, t0, True, "The merge changes nothing any more: no revert needed")
                info.revert_pending = False
                self._save(record)
                return True
            info.revert_pr = number
            self._save(record)
            self._notify("revert_pr", record)
            await self._merge_revert(record, number)
            await self._fetch_base(gh, git)  # `origin/<base>` must show the revert now: it lifts the block on the button
        except (GitError, GitHubError, _RevertFailed) as exc:
            msg = f"The revert PR could not be merged: {exc}"
            info.recovery = "revert_failed"
            self._end(record, step, t0, False, msg)
            self._audit(record, "revert_failed", msg)
            self._save(record)
            self._notify("revert_failed", record)
            return False
        info.revert_pending = False
        self._save(record)
        self._end(record, step, t0, True, f"Revert PR #{info.revert_pr} merged: main matches prod")
        self._audit(record, "revert_merged", f"Revert PR #{info.revert_pr} merged", pr=info.revert_pr)
        return True

    async def _fetch_base(self, gh: Any, git: Any) -> None:
        try:
            base = load_settings(self.rt.project).base_branch or (await asyncio.to_thread(gh.repo)).default_branch
            await asyncio.to_thread(git.fetch, base)
        except (GitError, GitHubError):
            log.warning("could not fetch the base branch after the revert merge", exc_info=True)

    async def _open_revert_pr(self, record: RunRecord) -> int | None:
        info = record.verify
        assert info is not None
        gh, git = self.rt.ports.github, self.rt.ports.git
        assert gh is not None and git is not None
        base = load_settings(self.rt.project).base_branch or (await asyncio.to_thread(gh.repo)).default_branch
        own = info.own  # the ticket's own commit, also when a revert commit shipped as this run's sha
        branch = f"mifal/revert-{own[:7]}"
        worktree = self.paths.run_dir(record.ticket, record.seq) / "revert-worktree"
        async with self.rt.git("verify recovery"):
            try:
                await asyncio.to_thread(git.fetch, base)
                await asyncio.to_thread(git.create_branch_worktree, worktree, branch, f"origin/{base}")
                changed = await asyncio.to_thread(git.revert_commit, worktree, own)
                if not changed:
                    return None
                await asyncio.to_thread(git.push, worktree, branch, False)
            finally:
                await asyncio.to_thread(git.remove_worktree, worktree, branch)
        title = record.issue.title if record.issue else f"#{record.ticket}"
        body = (f"mifal reverts {own[:7]} (#{record.ticket}): Prod verify failed and prod was rolled back"
                f"{f' to {info.rolled_back_to}' if info.rolled_back_to else ''}. This keeps `{base}` matching prod; "
                "the change is fixed in a new run of the task.\n\n_Generated by mifal_")
        pr = await asyncio.to_thread(gh.create_pr, branch, base, f"Revert: {title} (#{record.ticket})", body)
        return int(pr.number)

    async def _merge_revert(self, record: RunRecord, number: int) -> None:
        """Wait for the PR's checks, then merge. The risk rules and the review marks do not apply; the checks do."""
        from .. import merge_manager as mm  # it imports the board, which imports the engine

        gh = self.rt.ports.github
        assert gh is not None
        method = "squash"
        max_wait_s = 60 * 60.0
        try:
            rules = mm.get_rules(self.rt.engine, record.workflow_id or "", None)
            method, max_wait_s = rules.method, rules.checks_max_wait_min * 60.0
        except Exception:  # noqa: BLE001 - the default method is fine
            log.debug("no merge rules for the revert PR", exc_info=True)
        deadline = time.monotonic() + max_wait_s
        while True:
            pr = await asyncio.to_thread(mm._check_pr, gh, number)
            if pr.state == "merged":
                return
            if pr.state != "open":
                raise _RevertFailed(f"PR #{number} was closed without merging")
            if pr.mergeable is False or pr.mergeable_state == "dirty":
                raise _RevertFailed(f"PR #{number} has merge conflicts")
            if pr.mergeable_state in mm._OK_STATES:
                # the message carries the full sha, whatever the repo's squash setting: it is how the revert is found
                await asyncio.to_thread(gh.merge_pr, number, method, pr.head_sha, None,
                                        f"This reverts commit {record.verify.own}." if record.verify else None)
                return
            kind, detail = await asyncio.to_thread(mm._blocker, gh, pr)
            if kind not in ("pending", "unknown", "behind"):
                raise _RevertFailed(detail)
            if time.monotonic() >= deadline:
                raise _RevertFailed(f"the checks of PR #{number} did not finish in time ({detail})")
            await asyncio.sleep(mm._WAIT_INTERVAL_S)

    # ---- the fix run -------------------------------------------------------------------------

    def _fix_runs(self, ticket: str) -> list[RunRecord]:
        out: list[RunRecord] = []
        for s in self.rt.index.list(ticket=ticket, limit=200):
            if s.kind != "feedback":
                continue
            try:
                r = self.rt.index.load(s.ticket, s.seq)
            except (OSError, ValueError):
                continue
            if r.feedback is not None and r.feedback.kind == "verify":
                out.append(r)
        return out

    async def _start_fix(self, record: RunRecord, source: RunRecord | None = None) -> None:
        """`source`: the run whose failure the Coder is told about (a group's leader when the fix belongs to a member)."""
        info = record.verify
        assert info is not None
        gh = self.rt.ports.github
        workflow_id = record.workflow_id
        if gh is None or workflow_id is None or not record.ticket.isdigit():
            if info.fix_owed:
                info.fix_owed = False
                self._save(record)
            self._notify("second_failure", record)
            return
        number = int(record.ticket)
        bundle = await self._failure_bundle(source or record)
        self.paths.run_dir(record.ticket, record.seq).joinpath(FAILURE_FILE).write_text(
            json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        feedback = FeedbackRef(
            kind="verify", pr_number=info.pr or 0, review_id=0, reviewer="mifal prod verify", submitted_at=now_iso(),
            verify_seq=record.seq,
        )
        try:
            detail = await asyncio.to_thread(gh.get_issue, number)
            async with self.rt.issue_guard(number):
                fix = self.rt.create_run("feedback", record.ticket, detail, workflow_id=workflow_id, feedback=feedback,
                                         reset=True)
        except Exception as exc:  # noqa: BLE001 - WorkflowInactive, GitHub errors: a person takes over
            info.recovery = info.recovery or "needs_you"
            info.fix_owed = False
            self._event(record, f"The fix run could not be started: {exc}")
            self._save(record)
            self._notify("second_failure", record)
            return
        info.fix_seq = fix.seq
        info.fix_owed = False
        self._audit(record, "fix_started", f"Fix run {fix.seq} started", fix_seq=fix.seq)
        self._save(record)
        self._notify("fix_started", record)

    async def _failure_bundle(self, record: RunRecord) -> dict[str, Any]:
        """What the Coder of the fix run is told (the brief embeds it): failing checks and flows, artifact paths,
        the deploy output, the service logs and what was done to prod."""
        info = record.verify
        assert info is not None
        rel = f".mifal/runtime/{record.ticket}/runs/{record.seq}/steps"
        failures: list[dict[str, Any]] = []
        in_sandbox = record.error is not None and record.error.reason == "sandbox_failed"
        smoke_step = max((s for s in record.steps if s.node_id == ("sandbox_smoke" if in_sandbox else "smoke") and s.files.smoke),
                         key=lambda s: s.index, default=None)
        errors: list[str] = []
        if smoke_step is not None:
            try:
                report = SmokeReport.model_validate_json(
                    (self.paths.step_dir(record.ticket, record.seq, smoke_step.id) / "smoke.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                report = None
            if report is not None:
                errors = list(report.errors)
                for p in report.passes:
                    for r in p.results:
                        if r.status in ("pass", "skipped"):
                            continue

                        def link(path: str | None) -> str | None:
                            return f"{rel}/{smoke_step.id}/{path}" if path else None

                        failures.append({
                            "pass": p.name, "toggle_state": p.toggle_state, "kind": r.kind, "name": r.name,
                            "status": r.status, "error": r.error, "screenshot": link(r.artifacts.screenshot),
                            "trace": link(r.artifacts.trace),
                        })
        deploy: dict[str, Any] | None = None
        deploy_step = max((s for s in record.steps if s.node_id == "deploy"), key=lambda s: s.index, default=None)
        if deploy_step is not None:
            try:
                deploy = json.loads(
                    (self.paths.step_dir(record.ticket, record.seq, deploy_step.id) / "deploy.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                deploy = None
        sb = info.sandbox if in_sandbox else None
        logs = sb.log_tail if sb is not None else await ProdService(self.rt.project).logs()
        action = {"toggled_off": "toggled_off", "rolled_back": "rolled_back"}.get(info.recovery or "", "none")
        return {
            "sha": info.sha, "pr": info.pr, "release": info.release, "toggle": info.toggle,
            "failed_pass": info.failed_pass, "error": record.error.message if record.error else "",
            "smoke_errors": errors, "failures": failures, "deploy": deploy, "logs": logs, "action": action,
            "rolled_back_to": info.rolled_back_to, "revert_pr": info.revert_pr,
            "sandbox": None if sb is None else {"name": sb.name, "hold": sb.hold, "reason": sb.reason, "checks": sb.checks},
        }

    # ---- the manual actions ------------------------------------------------------------------

    def check_rollback(self, record: RunRecord, started: bool = False) -> str:
        """The release a manual rollback goes to; RecoveryRefused when there is none."""
        info = record.verify
        if info is None or record.kind != "verify" or not is_succeeded_or_failed(record.status):
            raise RecoveryRefused("Only a finished verify run can be rolled back")
        if info.recovery in BUSY and not started:
            raise RecoveryRefused("A recovery action is already running for this run")
        if info.recovery == "rolled_back":
            raise RecoveryRefused("This change was already rolled back")
        target = last_verified_release(ProdService(self.rt.project), self.rt.index, info.release)
        if target is None:
            raise RecoveryRefused("There is no verified release to roll back to")
        return target

    def check_toggle_off(self, record: RunRecord, started: bool = False) -> str:
        info = record.verify
        if info is None or record.kind != "verify" or not is_succeeded_or_failed(record.status):
            raise RecoveryRefused("Only a finished verify run can have its toggle turned off")
        if not info.toggle:
            raise RecoveryRefused("This change has no feature toggle")
        if info.recovery in BUSY and not started:
            raise RecoveryRefused("A recovery action is already running for this run")
        if info.recovery in ("toggled_off", "rolled_back"):
            raise RecoveryRefused("Prod was already made safe for this run")
        return info.toggle

    def mark_busy(self, record: RunRecord, marker: str) -> None:
        """Set the in-progress marker (saved) so a second request is refused until the action ends."""
        assert record.verify is not None
        record.verify.recovery = marker
        self._save(record)

    async def rollback_now(self, record: RunRecord) -> None:
        target = self.check_rollback(record, started=True)
        info = record.verify
        assert info is not None
        previous = None if info.recovery in BUSY else info.recovery  # the marker is ours
        info.manual = True
        self._audit(record, "manual", f"Roll back now: requested by a person (to {target})", action="rollback")
        live_sha = live_version.read(self.rt.project, self.rt.engine).sha or info.sha  # what is live (a shared deploy's leader)
        info.revert_pending = True  # from now until the revert PR is merged, the button never ships this change again
        self._save(record)
        try:
            if await self._rollback(record, target):
                self.rt.deploy_group.reopen_after_rollback(live_sha, target, int(record.ticket))
                await self._revert(record)
            else:
                info.revert_pending = False
        finally:
            if info.recovery in BUSY:  # nothing set an outcome (a crash): back to what it was
                info.recovery = previous
            self._save(record)

    async def rollback_group(self, leader: RunRecord, pick: RunRecord | None, tickets: list[int]) -> None:
        """A person rolled back a failed Deploy all merged. Prod goes back to the last verified release; the tickets of
        the deploy wait again; only the ticket the person picked is reverted on main and gets the fix run (none picked:
        nothing is reverted). Never fixes by itself otherwise."""
        target = self.check_rollback(leader, started=True)
        info = leader.verify
        assert info is not None
        previous = None if info.recovery in BUSY else info.recovery
        info.manual = True  # the leader's own policy never starts a fix run
        self._audit(leader, "manual", f"Roll back: requested by a person (to {target})", action="rollback")
        if pick is not None and (pick.ticket, pick.seq) == (leader.ticket, leader.seq):
            pick = leader  # one object carries every write (the revert data must not be overwritten)
        if pick is not None and pick.verify is not None:
            pick.verify.revert_pending = True  # the button waits from here until the revert PR is merged
            self._save(pick)
        try:
            if not await self._rollback(leader, target):
                if pick is not None and pick.verify is not None:
                    pick.verify.revert_pending = False
                return
            self.rt.deploy_group.reopen_rolled_back(tickets, int(pick.ticket) if pick is not None else None)
            if pick is not None and pick.verify is not None:
                pick.verify.rolled_back_to = target
                if pick is not leader:
                    self.mark_busy(pick, "rolling_back")  # the button waits while its revert PR is open
                try:
                    if await self._revert(pick):
                        await self._start_fix(pick, source=leader)
                finally:
                    if pick is not leader and pick.verify.recovery in BUSY:
                        pick.verify.recovery = None
                        self._save(pick)
        finally:
            if info.recovery in BUSY:
                info.recovery = previous
            self._save(leader)

    async def keep_group(self, leader: RunRecord, pick: RunRecord | None, tickets: list[int]) -> None:
        """A person keeps a failed deploy live. The picked ticket still gets its fix run (prod is not rolled back, so
        nothing is reverted); the other failed tickets finish with the next deploy that passes. The pick is saved
        first, with the decision: a restart before the fix run starts resumes it (`resume_owed_fixes`)."""
        saved_pick = False
        if pick is not None and pick.verify is not None:
            pick.verify.picked, pick.verify.fix_owed = True, True
        for n in tickets:
            rec = pick if pick is not None and int(pick.ticket) == n else self.rt.deploy_group.latest_verify(n)
            if rec is not None and rec.verify is not None:  # the picked ticket's own object: its fix run saves it later
                rec.verify.decision = "keep"
                self.rt.deploy_group._save(rec, "Kept live after the failed deploy: decided by a person")
                saved_pick = saved_pick or rec is pick
        if pick is not None:
            if pick.verify is not None and not saved_pick:
                self._save(pick)
            await self._start_fix(pick, source=leader)

    async def toggle_off_group(self, leader: RunRecord, pick: RunRecord | None) -> None:
        """Toggle off from the failed deploy; the picked ticket then gets its fix run."""
        try:
            await self.toggle_off_now(leader)
        except RecoveryRefused:
            return  # the run's events say why; no fix run starts for a toggle that is still on
        if pick is not None:
            if pick.verify is not None:
                pick.verify.picked, pick.verify.fix_owed = True, True
                self._save(pick)  # before the fix run starts: a restart in between resumes it
            await self._start_fix(pick, source=leader)

    async def toggle_off_now(self, record: RunRecord) -> None:
        self.check_toggle_off(record, started=True)
        info = record.verify
        assert info is not None
        previous = None if info.recovery in BUSY else info.recovery  # the marker is ours
        info.manual = True
        self._audit(record, "manual", "Toggle off: requested by a person", action="toggle_off")
        ok: bool | None = None  # stays None when the call raised
        try:
            ok = await self._toggle_off(record)
        finally:
            if info.recovery in BUSY:
                # a failure stays visible on the card ("toggle_failed"); a crash goes back to what it was
                info.recovery = "toggle_failed" if ok is False else previous
            self._save(record)
        if not ok:
            self._notify("toggle_failed", record)
            raise RecoveryRefused("The toggle could not be turned off; see the run's events")

    async def resume_owed_fixes(self) -> int:
        """On runtime start: a fix run a person asked for (Keep it live, Toggle off) that the last server never started.
        A fix run that exists is only linked; a newer verify run of the ticket makes the fix pointless. Returns how many
        fix runs were started."""
        started = 0
        for stale in self.rt.index.records_of_kind("verify"):
            if stale.verify is None or not stale.verify.fix_owed:
                continue
            record = self.rt.index.load(stale.ticket, stale.seq)  # fresh: never write over a newer save
            info = record.verify
            if info is None or not info.fix_owed:
                continue
            if info.fix_seq is not None:  # started, the flag was only left behind
                info.fix_owed = False
                self._save(record)
                continue
            try:
                existing = next((f for f in self._fix_runs(record.ticket)
                                 if f.feedback is not None and f.feedback.verify_seq == record.seq), None)
                newer = any(s.kind == "verify" and s.seq > record.seq
                            for s in self.rt.index.list(ticket=record.ticket, limit=200))
                if existing is not None:
                    info.fix_seq, info.fix_owed = existing.seq, False
                    self._save(record)
                elif newer:
                    info.fix_owed = False
                    self._save(record)
                else:
                    source = None
                    if info.deploy_id and info.deploy_id != f"{record.ticket}-{record.seq}":
                        ticket, _, seq = info.deploy_id.partition("-")
                        try:
                            source = self.rt.index.load(ticket, int(seq))
                        except (LookupError, ValueError, OSError):
                            source = None
                    self._audit(record, "fix_resumed", "The fix run a person asked for was not started before the restart")
                    await self._start_fix(record, source=source)
                    started += 1
            except Exception:  # noqa: BLE001 - one run must not stop the others or the start
                log.exception("could not resume the fix run of %s/%s", record.ticket, record.seq)
        return started

    def reset_stale_markers(self) -> int:
        """On runtime start: an in-progress marker left by a server that stopped mid-action is cleared, so the
        buttons come back. Returns how many runs were reset."""
        fixed = 0
        for summary in self.rt.index.list(limit=10000):
            if summary.kind != "verify":
                continue
            record = self.rt.index.load(summary.ticket, summary.seq)
            info = record.verify
            # a pending revert with no PR is NOT cleared here: the block stays until the revert commit is on the base
            # branch (`DeployGroup._revert_state` sees one made by hand); a restart never lifts it
            if info is None or info.recovery not in BUSY:
                continue
            info.recovery = None
            self._save(record)
            self._audit(record, "interrupted", "A manual recovery action was interrupted by a restart; try it again")
            fixed += 1
        return fixed


class _RevertFailed(Exception):
    pass


def bundle_text(bundle: dict[str, Any]) -> str:
    """The failure bundle as text for the Coder's brief (capped)."""
    lines = [
        f"Prod verify failed for commit `{str(bundle.get('sha', ''))[:7]}`"
        + (f" (release {bundle['release']})" if bundle.get("release") else "") + ".",
    ]
    action = bundle.get("action")
    if action == "toggled_off":
        lines.append(f"Prod is safe: the feature toggle `{bundle.get('toggle')}` was turned **Off**; the code is still "
                     "deployed. Fix the feature and keep it behind the toggle.")
    elif action == "rolled_back":
        lines.append(f"Prod was **rolled back** to release {bundle.get('rolled_back_to')}. Your change was reverted on "
                     "the base branch"
                     + (f" (revert PR #{bundle['revert_pr']})" if bundle.get("revert_pr") else "")
                     + ": reapply it together with the fix.")
    else:
        lines.append("Prod was left as it is (there was no verified release to roll back to).")
    if bundle.get("failed_pass"):
        lines.append(f"Failed smoke pass: `{bundle['failed_pass']}`"
                     + (" (toggle Off)" if bundle["failed_pass"] == "base" else " (toggle on for testers)") + ".")
    if bundle.get("error"):
        lines += ["", f"Error: {bundle['error']}"]
    for e in bundle.get("smoke_errors") or []:
        lines.append(f"- smoke error: {e}")
    fails = bundle.get("failures") or []
    if fails:
        lines += ["", "Failing checks and flows:"]
        for f in fails:
            lines.append(f"- [{f.get('pass')}] {f.get('kind')} `{f.get('name')}`: {f.get('status')}"
                         + (f" — {f['error']}" if f.get("error") else ""))
            for key in ("screenshot", "trace"):
                if f.get(key):
                    lines.append(f"  - {key}: `{f[key]}`")
    deploy = bundle.get("deploy")
    if deploy:
        res = deploy.get("result", deploy) if isinstance(deploy, dict) else {}
        out = " ".join(x for x in (str(res.get("summary") or ""), str(res.get("logs_hint") or "")) if x)
        if out:
            lines += ["", "Deploy output:", "```", out[:_BUNDLE_CAP], "```"]
    if bundle.get("logs"):
        lines += ["", "Service logs:", "```", str(bundle["logs"])[-_BUNDLE_CAP:], "```"]
    return "\n".join(lines)


def load_bundle(project_paths: Any, ticket: str, seq: int) -> dict[str, Any] | None:
    path: Path = project_paths.run_dir(ticket, seq) / FAILURE_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None
