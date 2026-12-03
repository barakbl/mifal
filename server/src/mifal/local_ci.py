"""Local CI (docs/ci.md, "Local CI"): mifal runs the repo's full test suite itself, in a clean detached worktree of the
exact commit, and posts the result to GitHub as the commit status `test`. The merge stage's check wait, `required_checks`,
red `main` and branch protection read that status like any other check (`GitHub.list_checks`).

Opt-in per repo (the `local_ci` setting). The runs of the queue (a person's PR head, the merge commit on `main`) go one at
a time; the merge stage runs the suite itself, in its Tests step, and publishes the result once the head is on GitHub."""

from __future__ import annotations

import asyncio
import logging
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from . import flaky, test_time
from . import merge_manager as mm
from . import profile as repo_profile
from .runtime import junit, targeted_tests
from .runtime.check_slots import check_slot, slots_dir, worker_env
from .runtime.checks_runner import run_shell
from .runtime.executor import load_allowed_env
from .runtime.ports import GitError, GitHub, GitHubError
from .settings import load_settings

if TYPE_CHECKING:
    from .runtime.engine import Runtime

log = logging.getLogger(__name__)

CONTEXT = "test"
CONTEXT_LINT = "lint"  # lint and typecheck together (the merge stage asks for them)
STATE_KEY = "local_ci"  # settings row: {sha: {"ref", "pr", "kind"}} for every status left `pending`
SOURCE = "ci-local"  # the flaky registry's source of a flake seen by a local run
_MIN_TIMEOUT_S = 1800  # the whole suite, not one check script
_TAIL_LINES = 200
PYTEST_FLAGS = '--reruns 1 --reruns-delay 1 -m "not quarantine"'  # the same retry rule as the Actions CI


class LocalCiError(RuntimeError):
    """The suite cannot be run at all (no test command, no git): reported as an `error` status."""


@dataclass
class LocalResult:
    sha: str
    ok: bool
    description: str  # one line for the status ("1,834 passed, 2 flaky, 6m12s")
    output: str = ""  # the end of the log (for a failure)
    command: str = ""  # the command that failed
    exit_code: int | None = None
    timed_out: bool = False
    passed: int = 0
    failed: int = 0
    flaky: list[str] = field(default_factory=list)
    seconds: float = 0.0
    report: Path | None = None  # the JUnit report kept at <runtime>/ci/<sha>/junit.xml
    stage: str = "test"  # "lint" when lint or typecheck failed (the tests did not run)
    lint_ok: bool | None = None  # None: lint was not asked for, or the profile has no lint and no typecheck command
    lint_description: str = ""  # the `lint` status line ("lint + typecheck passed, 41s")


@dataclass
class Job:
    sha: str
    kind: str  # "pr" | "main"
    branch: str | None  # fetched when the commit is not in the local repository
    pr: int | None = None
    superseded: bool = False
    task: asyncio.Task[Any] | None = None


def _duration(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


def lint_commands(profile: Any) -> list[tuple[str, str]]:
    """The profile's `lint` then `typecheck` commands that are set (a missing or blank one is skipped)."""
    out: list[tuple[str, str]] = []
    for name in ("lint", "typecheck"):
        cmd = profile.commands.get(name) if profile is not None else None
        if cmd is not None and cmd.command.strip():
            out.append((name, cmd.command))
    return out


def describe(passed: int, failed: int, flaky_n: int, seconds: float) -> str:
    parts = ([f"{failed:,} failed"] if failed else []) + [f"{passed:,} passed"] + ([f"{flaky_n} flaky"] if flaky_n else [])
    return ", ".join(parts) + f", {_duration(seconds)}"


class LocalCi:
    def __init__(self, rt: "Runtime") -> None:
        self.rt = rt
        self._queue: list[Job] = []
        self._current: Job | None = None
        self._worker: asyncio.Task[None] | None = None
        self._has_status: set[str] = set()  # heads a sync pass saw with a `test` status: not asked about again

    # ---- settings and GitHub -------------------------------------------------------------

    def enabled(self) -> bool:
        return bool(load_settings(self.rt.project).local_ci)

    @property
    def _gh(self) -> GitHub | None:
        return self.rt.ports.github

    async def post(self, sha: str, state: str, description: str, target_url: str | None = None,
                   context: str = CONTEXT) -> bool:
        """Post the `test` status (or `lint`); a failing call is logged and reported as False, never raised."""
        gh = self._gh
        if gh is None:
            return False
        try:
            await asyncio.to_thread(gh.post_status, sha, state, description, target_url, context)
        except GitHubError as exc:
            log.warning("local CI: could not post %s on %s: %s", state, sha[:12], exc)
            return False
        return True

    # ---- pending markers (a crash must not leave `pending` forever) ------------------------

    def _pending(self) -> dict[str, dict[str, Any]]:
        raw = mm.get_setting(self.rt.engine, STATE_KEY, {})
        return raw if isinstance(raw, dict) else {}

    def _mark(self, job: Job, lint: bool = False) -> None:
        data = self._pending()
        data[job.sha] = {"ref": job.branch, "pr": job.pr, "kind": job.kind, **({"lint": True} if lint else {})}
        mm.set_setting(self.rt.engine, STATE_KEY, data)

    def _unmark(self, sha: str) -> None:
        data = self._pending()
        if data.pop(sha, None) is not None:
            mm.set_setting(self.rt.engine, STATE_KEY, data)

    async def begin(self, job: Job, text: str = "Running the full test suite", lint: bool = False) -> None:
        """Post `pending` on the commit and remember it until a final status is posted. With `lint`, the `lint` status
        goes `pending` too when the profile has a lint or typecheck command."""
        lint = lint and bool(lint_commands(repo_profile.load_profile(self.rt.project)))
        await asyncio.to_thread(self._mark, job, lint)
        await self.post(job.sha, "pending", text)
        if lint:
            await self.post(job.sha, "pending", "Running lint and typecheck", context=CONTEXT_LINT)

    async def finish(self, sha: str, state: str, description: str, close_lint: bool = True) -> None:
        """Post the final status. A `lint` left pending by `begin` is closed with the same state (an error path)."""
        marker = (await asyncio.to_thread(self._pending)).get(sha)
        if close_lint and isinstance(marker, dict) and marker.get("lint"):
            await self.post(sha, state, description, context=CONTEXT_LINT)
        if await self.post(sha, state, description):
            await asyncio.to_thread(self._unmark, sha)

    async def publish(self, sha: str, result: LocalResult) -> None:
        """Post the result of a run on `sha` (a commit GitHub has): `lint` when lint or typecheck ran, then `test`."""
        if result.lint_ok is not None:
            await self.post(sha, "success" if result.lint_ok else "failure", result.lint_description or result.description,
                            context=CONTEXT_LINT)
        if result.stage == "lint":
            if sha in await asyncio.to_thread(self._pending):  # a `test` pending was posted: close it
                await self.finish(sha, "failure", "Not run: lint failed", close_lint=False)
            return
        await self.finish(sha, "success" if result.ok else "failure", result.description, close_lint=False)

    # ---- one run -----------------------------------------------------------------------------

    def _report_path(self, sha: str) -> Path:
        return self.rt.paths.root / "ci" / sha[:12] / "junit.xml"

    async def run(self, sha: str, *, branch: str | None = None, pr: int | None = None, record_times: bool = False,
                  on_wait: Callable[[], None] | None = None, lint: bool = False) -> LocalResult:
        """The full suite on `sha`, in a detached worktree of its own (never the Coder's), one check slot at a time. Raises
        LocalCiError when there is nothing to run. A failing suite is a result, not an exception."""
        rt = self.rt
        git = rt.ports.git
        if git is None:
            raise LocalCiError("this repo has no git")
        profile = repo_profile.load_profile(rt.project)
        command = profile.commands.get("test") if profile is not None else None
        if command is None:
            raise LocalCiError("the repo profile has no test command")
        wt = rt.paths.root / "ci" / sha[:12] / "worktree"
        async with rt.git_lock:
            try:
                await asyncio.to_thread(git.add_detached_worktree, wt, sha, branch)
            except GitError as exc:
                raise LocalCiError(f"cannot check out {sha[:12]}: {exc}") from exc
        try:
            return await self._run_in(wt, sha, profile, command.command, pr, record_times, on_wait, lint)
        finally:
            async with rt.git_lock:
                try:
                    await asyncio.to_thread(git.remove_worktree, wt)
                except GitError as exc:
                    log.warning("local CI: could not remove %s: %s", wt, exc)

    async def _run_in(self, wt: Path, sha: str, profile: Any, command: str, pr: int | None, record_times: bool,
                      on_wait: Callable[[], None] | None, lint: bool = False) -> LocalResult:
        rt = self.rt
        settings = load_settings(rt.project)
        slots = settings.max_concurrent_checks
        allowed = load_allowed_env(rt.project)
        env = {**allowed, **worker_env(allowed, check_slots=slots),
               "MIFAL_PROJECT": str(rt.project.root), "MIFAL_WORKTREE": str(wt)}
        timeout_s = max(settings.limits.check_timeout_s, _MIN_TIMEOUT_S)
        report = self._report_path(sha)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.unlink(missing_ok=True)
        extra = allowed.get("PYTEST_ADDOPTS", "")
        started = time.monotonic()
        async with check_slot(slots_dir(rt.project.home), slots, on_wait):
            if profile.install is not None and profile.install.command.strip():
                done = await run_shell(profile.install.command, cwd=wt, env=env, timeout_s=timeout_s)
                if done.timed_out or done.exit_code != 0:
                    why = "timed out" if done.timed_out else f"exit {done.exit_code}"
                    return self._failed(sha, profile.install.command, done.output, done.exit_code, done.timed_out,
                                        f"install failed ({why}), {_duration(time.monotonic() - started)}", started)
            lint_ok: bool | None = None
            lint_text = ""
            steps = lint_commands(profile) if lint else []
            if steps:
                lint_started = time.monotonic()
                for name, cmd in steps:
                    done = await run_shell(cmd, cwd=wt, env=env, timeout_s=timeout_s)
                    if done.timed_out or done.exit_code != 0:
                        why = f"timed out after {timeout_s}s" if done.timed_out else f"failed (exit {done.exit_code})"
                        failed = self._failed(sha, cmd, done.output, done.exit_code, done.timed_out,
                                              f"{name} {why}, {_duration(time.monotonic() - lint_started)}", started)
                        failed.stage, failed.lint_ok = "lint", False
                        failed.lint_description = failed.description
                        return failed
                lint_ok = True
                lint_text = f"{' + '.join(n for n, _ in steps)} passed, {_duration(time.monotonic() - lint_started)}"
            env["PYTEST_ADDOPTS"] = " ".join(
                x for x in (extra, f"{PYTEST_FLAGS} --junitxml={shlex.quote(str(report))}") if x)
            res = await run_shell(command, cwd=wt, env=env, timeout_s=timeout_s)
            quarantine = await self._quarantine_run(wt, command, env, extra, timeout_s, sha)
        seconds = time.monotonic() - started
        results: list[junit.TestResult] = []
        if report.exists():
            try:
                results = junit.parse_junit(report.read_bytes())
            except ValueError as exc:
                log.warning("local CI: unreadable JUnit report for %s: %s", sha[:12], exc)
        failed = sum(1 for r in results if r.failed)
        flaky_ids = [r.nodeid for r in results if r.flaky]
        passed = len(results) - failed
        ok = not res.timed_out and res.exit_code == 0
        if res.timed_out:
            text = f"timed out after {timeout_s}s, {_duration(seconds)}"
        elif results:
            text = describe(passed, failed, len(flaky_ids), seconds)
        else:
            text = f"tests {'passed' if ok else f'failed (exit {res.exit_code})'}, {_duration(seconds)}"
        await self._record(sha, pr, results, flaky_ids, quarantine, record_times, report)
        return LocalResult(
            sha=sha, ok=ok, description=text, output=_tail(res.output) if not ok else "", command=command,
            exit_code=res.exit_code, timed_out=res.timed_out, passed=passed, failed=failed, flaky=flaky_ids,
            seconds=seconds, report=report if report.exists() else None, lint_ok=lint_ok, lint_description=lint_text)

    def _failed(self, sha: str, command: str, output: str, code: int | None, timed_out: bool, text: str,
                started: float) -> LocalResult:
        return LocalResult(sha=sha, ok=False, description=text, output=_tail(output), command=command, exit_code=code,
                           timed_out=timed_out, seconds=time.monotonic() - started)

    async def _quarantine_run(self, wt: Path, command: str, env: dict[str, str], extra: str, timeout_s: int,
                              sha: str) -> dict[str, bool]:
        """The quarantined tests run once, apart and non-blocking (docs/flaky-tests.md): a failure never fails the suite."""
        rt = self.rt
        ids = sorted(await asyncio.to_thread(flaky.quarantined_ids, rt.engine))
        cmds = targeted_tests.build_node_commands(command, ids) if ids else []
        if not cmds:
            return {}
        qreport = self._report_path(sha).with_name("quarantine.xml")
        qreport.unlink(missing_ok=True)
        qenv = {**env, "PYTEST_ADDOPTS": " ".join(x for x in (extra, f"--junitxml={shlex.quote(str(qreport))}") if x)}
        for cmd in cmds:
            done = await run_shell(cmd.command, cwd=wt / cmd.cwd if cmd.cwd else wt, env=qenv, timeout_s=timeout_s)
            if done.timed_out:
                break
        if not qreport.exists():
            return {}
        try:
            return {r.nodeid: not r.failed for r in junit.parse_junit(qreport.read_bytes())}
        except ValueError:
            return {}

    async def _record(self, sha: str, pr: int | None, results: list[junit.TestResult], flaky_ids: list[str],
                      quarantine: dict[str, bool], record_times: bool, report: Path) -> None:
        """Feed the flaky registry, the quarantine streaks and (for `main`) the test durations from the JUnit report."""
        engine = self.rt.engine
        try:
            for tid in flaky_ids:
                await asyncio.to_thread(flaky.record_flake, engine, tid, pr=pr, head=sha, run_url="", source=SOURCE)
            if quarantine:
                await asyncio.to_thread(flaky.record_quarantine_run, engine, sha, quarantine)
            if record_times and report.exists():
                await asyncio.to_thread(test_time.record, engine, sha, junit.parse_times(report.read_bytes()))
        except Exception:  # noqa: BLE001 - the registry never fails the run
            log.exception("local CI: could not record the results of %s", sha[:12])

    def reset(self) -> None:
        """The runtime stopped: its tasks are cancelled; the queue is forgotten (pending markers stay for `resume`)."""
        self._queue.clear()
        self._current = None
        self._worker = None

    # ---- the queue: one run at a time ----------------------------------------------------------

    def _known(self, sha: str) -> bool:
        return any(j.sha == sha for j in self._queue) or (self._current is not None and self._current.sha == sha)

    async def enqueue(self, sha: str, kind: str, branch: str | None, pr: int | None = None) -> bool:
        """Queue a run of `sha` (pending is posted now). A newer head of the same PR (or of `main`) cancels the older
        one's run. False when the commit is already queued or running."""
        if not sha or self._known(sha):
            return False
        job = Job(sha=sha, kind=kind, branch=branch, pr=pr)
        for old in [j for j in [*self._queue, self._current] if j is not None and j.kind == kind and j.pr == pr]:
            await self._supersede(old)
        self._queue.append(job)
        await self.begin(job, "Waiting for the local CI queue")
        self._ensure_worker()
        return True

    async def enqueue_main(self, sha: str) -> bool:
        branch = await asyncio.to_thread(self._gh.default_branch) if self._gh is not None else None
        return await self.enqueue(sha, "main", branch)

    async def _supersede(self, job: Job) -> None:
        job.superseded = True
        if job in self._queue:
            self._queue.remove(job)
            await self.finish(job.sha, "error", "Superseded by a newer commit")
        elif job.task is not None:  # running: its own handler posts the error
            job.task.cancel()

    def _ensure_worker(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        self._worker = asyncio.create_task(self._work(), name="local-ci")
        self.rt._background.add(self._worker)
        self._worker.add_done_callback(self.rt._background.discard)

    async def _work(self) -> None:
        while self._queue:
            job = self._queue.pop(0)
            self._current = job
            job.task = asyncio.create_task(self._execute(job))
            try:
                await job.task
            except asyncio.CancelledError:
                if not job.superseded:
                    raise  # the runtime is stopping; the pending marker stays for `resume`
            except Exception:  # noqa: BLE001 - _execute posts the error; the queue goes on
                log.exception("local CI: run of %s failed", job.sha[:12])
            finally:
                self._current = None

    async def _execute(self, job: Job) -> None:
        try:
            result = await self.run(job.sha, branch=job.branch, pr=job.pr, record_times=job.kind == "main")
        except asyncio.CancelledError:
            if job.superseded:
                await self.finish(job.sha, "error", "Superseded by a newer commit")
            raise
        except LocalCiError as exc:
            await self.finish(job.sha, "error", f"Local CI could not run: {exc}")
            return
        except Exception as exc:  # noqa: BLE001
            log.exception("local CI: run of %s crashed", job.sha[:12])
            await self.finish(job.sha, "error", f"Local CI crashed: {type(exc).__name__}")
            return
        await self.publish(job.sha, result)

    # ---- commits mifal did not make, and a restart -------------------------------------------------

    async def sync(self, gh: GitHub) -> None:
        """A head on an open PR (not a `mifal/*` branch: the merge stage tests those) or on `main` that has no `test`
        status gets a queued run."""
        if not self.enabled():
            return
        heads: list[tuple[str, str, str, int | None]] = []  # (sha, kind, branch, pr)
        for pr in await asyncio.to_thread(gh.list_prs, "", "open", 100):
            if pr.head_sha and not pr.head.startswith("mifal/"):
                heads.append((pr.head_sha, "pr", pr.head, pr.number))
        base = await asyncio.to_thread(gh.default_branch)
        try:
            heads.append((await asyncio.to_thread(gh.get_ref_sha, base), "main", base, None))
        except GitHubError as exc:
            log.warning("local CI: could not read the head of %s: %s", base, exc)
        for sha, kind, branch, pr in heads:
            if sha in self._has_status or self._known(sha):
                continue
            checks = await asyncio.to_thread(gh.list_checks, sha)
            if any(c.name == CONTEXT for c in checks):
                self._has_status.add(sha)
                continue
            await self.enqueue(sha, kind, branch, pr)

    async def resume(self) -> None:
        """At startup: a `pending` status this process left behind is run again when its commit is still a head, and
        closed with an `error` otherwise."""
        pending = await asyncio.to_thread(self._pending)
        gh = self._gh
        if not pending or gh is None:
            return
        try:
            prs = await asyncio.to_thread(gh.list_prs, "", "open", 100)
            base = await asyncio.to_thread(gh.default_branch)
            main = await asyncio.to_thread(gh.get_ref_sha, base)
        except GitHubError as exc:
            log.warning("local CI: could not resume the pending statuses: %s", exc)
            return
        by_head = {p.head_sha: p for p in prs if p.head_sha}
        for sha, info in pending.items():
            pr = by_head.get(sha)
            if self.enabled() and pr is not None:
                await self.enqueue(sha, "pr", pr.head, pr.number)
            elif self.enabled() and sha == main:
                await self.enqueue(sha, "main", base)
            else:
                await self.finish(sha, "error", "Interrupted by a restart; superseded")

    async def ensure_published(self, job: Job, lint: bool = False) -> LocalResult | None:
        """For a commit that is on GitHub (the merge stage's head when no rebase happened): the full run, with `pending`
        before and the result after. None when a `success` `test` status is already there (nothing to run again).
        A `failure` or `error` status is run again."""
        gh = self._gh
        if gh is not None:
            checks = await asyncio.to_thread(gh.list_checks, job.sha)
            test_ok = any(c.name == CONTEXT and c.state == "success" for c in checks)
            lint_ok = (not lint or not lint_commands(repo_profile.load_profile(self.rt.project))
                       or any(c.name == CONTEXT_LINT and c.state == "success" for c in checks))
            if test_ok and lint_ok:
                return None
        await self.begin(job, lint=lint)
        try:
            result = await self.run(job.sha, branch=job.branch, pr=job.pr, lint=lint)
        except asyncio.CancelledError:
            raise  # the marker stays: `resume` closes it
        except LocalCiError as exc:
            await self.finish(job.sha, "error", f"Local CI could not run: {exc}")
            raise
        await self.publish(job.sha, result)
        return result


def _tail(text: str, lines: int = _TAIL_LINES) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


__all__ = ["CONTEXT", "CONTEXT_LINT", "Job", "LocalCi", "LocalCiError", "LocalResult", "describe", "lint_commands"]
