"""Production verify: runs the repo's local `.mifal/prod/deploy.sh` and keeps the release log (docs/prod.md).

`.mifal/prod/` is the operator's: it is git-excluded and agents cannot read or write it (runtime/agent_sdk.py). The
script prints one JSON object on stdout. Tokens and hosts reach it only through the repo's `env_allow` names, and every
string that leaves this module is redacted with the repo's redactor (the values of those names are hidden).
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import logging
import os
import re
import secrets
import signal
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from mifal import yamlio
from pydantic import ValidationError

from . import envvars
from .config import Project
from .runtime import wall, wall_scope
from .runtime.redact import Redactor, project_redactor
from .schemas import PROD_RELEASE_PATTERN, PROD_SHA_PATTERN, ProdConfig, ProdRelease, ProdResult, ProdStatus
from .util import atomic_write, iso

log = logging.getLogger("mifal.prod")

SCRIPT = "deploy.sh"
CONFIG = "prod.yaml"
CURRENT_TIMEOUT_S = 30
HISTORY_CAP = 200
LOGS_TIMEOUT_S = 30
LOGS_CAP = 12000
_TAIL = 2000
WALL_DEPLOY_HINT = "The wall of agent programs blocked it on purpose. To go on, set the wall of this repo to `off` (Settings)."
#: a wall that cannot count (an old Linux kernel) cannot say what it stopped, so a failed deploy only may have been the wall
WALL_DEPLOY_MAYBE = "If it failed because it could not read a login folder or reach mifal, that is the wall (on purpose): set the wall of this repo to `off` (Settings) to go on."
_SHA_RE = re.compile(PROD_SHA_PATTERN)
_RELEASE_RE = re.compile(PROD_RELEASE_PATTERN)

#: the only variables the script inherits from mifal's own environment; everything else comes from env_allow
_BASE_ENV = frozenset({"PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR", "SHELL", "SSH_AUTH_SOCK"})

SEEDS_DIR = Path(__file__).resolve().parent / "seeds" / "prod"

SETUP_STEPS = [
    "mkdir -p .mifal/prod",
    f"cp '{SEEDS_DIR}/deploy.sh.example' .mifal/prod/deploy.sh",
    f"cp '{SEEDS_DIR}/prod.yaml.example' .mifal/prod/prod.yaml",
    "Edit both files, then add the token and host names they use to env_allow (Environment settings).",
]


class ProdError(Exception):
    """A request the service refuses (bad sha / release name, no setup)."""


class ProdBusy(ProdError):
    """Another production action is running for this repo."""


class AlreadyLive(ProdError):
    """The commit is the live one or contained in it: deploying it would put an older version over a newer one."""

    def __init__(self, message: str, live_sha: str = "", release: str = "") -> None:
        super().__init__(message)
        self.live_sha, self.release = live_sha, release


class LiveUnknown(ProdError):
    """What is live cannot be compared with the commit (unknown, or on another line of history): a person decides."""

    def __init__(self, message: str, live_sha: str | None = None, relation: str = "unknown") -> None:
        super().__init__(message)
        self.live_sha, self.relation = live_sha, relation


#: one non-blocking lock per repo in this process (threads: the Deploy page deploys from its own thread) plus a
#: `flock` on a file, so another mifal process (the CLI, an observer) cannot run a second action at the same time
_tlocks: dict[str, threading.Lock] = {}
_tlocks_guard = threading.Lock()


def _thread_lock(project: Project) -> threading.Lock:
    with _tlocks_guard:
        return _tlocks.setdefault(str(project.root), threading.Lock())


def lock_path(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "prod" / "deploy.lock"


def prod_dir(project: Project) -> Path:
    return project.mifal_dir / "prod"


def releases_path(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "prod" / "releases.json"


def load_config(project: Project) -> ProdConfig:
    """Parse prod.yaml; raises ProdError with a readable reason."""
    path = prod_dir(project) / CONFIG
    try:
        raw = yamlio.load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, yaml.YAMLError) as exc:
        raise ProdError(f"{CONFIG} could not be read: {exc}") from exc
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ProdError(f"{CONFIG} must be a mapping")
    try:
        return ProdConfig.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ProdError(f"{CONFIG}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from exc


def _json_objects(stdout: str) -> list[Any]:
    out: list[Any] = []
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            with contextlib.suppress(ValueError):
                out.append(json.loads(line))
    with contextlib.suppress(ValueError):
        out.append(json.loads(stdout))
    return out


class ProdService:
    def __init__(self, project: Project, engine: Any = None) -> None:
        self.project = project
        #: the repo's database: with it "live" also counts a commit a person marked as deployed (live_version.read)
        self.engine = engine

    # -- setup -------------------------------------------------------------------------------

    def problems(self) -> list[str]:
        d = prod_dir(self.project)
        if not d.is_dir():
            return [".mifal/prod/ does not exist"]
        out: list[str] = []
        if not (d / SCRIPT).is_file():
            out.append(f".mifal/prod/{SCRIPT} is missing")
        if not (d / CONFIG).is_file():
            out.append(f".mifal/prod/{CONFIG} is missing")
        else:
            try:
                load_config(self.project)
            except ProdError as exc:
                out.append(str(exc))
        return out

    def configured(self) -> bool:
        return not self.problems()

    def busy(self) -> bool:
        """A deploy, rollback or restore is running for this repo right now."""
        if _thread_lock(self.project).locked():
            return True
        try:
            fd = self._flock()
        except ProdBusy:
            return True
        os.close(fd)  # closing the descriptor releases the flock
        return False

    def _flock(self) -> int:
        path = lock_path(self.project)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)  # not inherited by the script (close-on-exec)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise ProdBusy("another production action is running for this repo") from exc
        return fd

    @contextlib.contextmanager
    def _held(self):
        """The repo's production lock, taken without waiting: `ProdBusy` when something else holds it."""
        tlock = _thread_lock(self.project)
        if not tlock.acquire(blocking=False):
            raise ProdBusy("another production action is running for this repo")
        fd: int | None = None
        try:
            fd = self._flock()
            yield
        finally:
            if fd is not None:
                os.close(fd)
            tlock.release()

    def redactor(self) -> Redactor:
        return project_redactor(self.project)

    def _ensure_excluded(self) -> None:
        from .vcs.git import GitCli

        try:
            GitCli(self.project.root)._ensure_excluded()
        except Exception:  # noqa: BLE001 - not a git repo / git missing: the settings page must still load
            log.warning("could not git-exclude .mifal/prod/", exc_info=True)

    # -- running the script ------------------------------------------------------------------

    def _env(self, cfg: ProdConfig) -> dict[str, str]:
        extra = dict(envvars.allowed_env(self.project))
        extra["MIFAL_PROD_DIR"] = str(prod_dir(self.project))
        extra["MIFAL_PROD_CONFIG"] = str(prod_dir(self.project) / CONFIG)
        extra["MIFAL_PROD_URL"] = cfg.url
        base = {k: v for k, v in os.environ.items() if k in _BASE_ENV}
        base.update(extra)
        return base

    def _failed(self, summary: str, tail: str = "") -> ProdResult:
        red = self.redactor()
        return ProdResult(status="failed", summary=red.text(summary), logs_hint=red.text(tail[-_TAIL:]) or None)

    async def _run(self, args: list[str], timeout_s: float | None = None) -> ProdResult:
        """Run `bash deploy.sh <args>`; always returns a ProdResult (failed on timeout, bad JSON, non-zero exit)."""
        cfg = load_config(self.project)
        script = prod_dir(self.project) / SCRIPT
        timeout = timeout_s if timeout_s is not None else cfg.deploy_timeout_s
        # #1472: the script is code of the repo: it runs inside the repo's wall. `on` and the wall cannot start: a failed
        # result with the refusal text, the script never runs without it.
        try:
            async with wall_scope.ensure(self.project, f"deploy-{secrets.token_hex(4)}", fake=False) as w:
                before = w.blocked() if w is not None and w.counts else 0
                result = await self._run_walled(args, cfg, script, timeout)
                if w is not None and w.mode == "on" and result.status != "ok":
                    note = await wall.note_after(w, before, True)
                    if note:  # a block is certain only when the system counts; else it may have been anything
                        hint = WALL_DEPLOY_HINT if w.counts else WALL_DEPLOY_MAYBE
                        result = result.model_copy(update={
                            "summary": f"{result.summary} {hint}",
                            "logs_hint": ((result.logs_hint or "") + "\n" + note).strip()})
        except wall_scope.WallRefused as refused:
            return self._failed(f"{refused} {WALL_DEPLOY_HINT}")
        # `report` (and `on`): the tries counted while it ran, read when the wall was left. The status is not changed.
        line = w.report_line() if w is not None and w.mode == "report" else ""
        if line:
            result = result.model_copy(update={"logs_hint": ((result.logs_hint or "") + "\n" + self.redactor().text(line)).strip()})
        return result

    async def _run_walled(self, args: list[str], cfg: ProdConfig, script: Path, timeout: float) -> ProdResult:
        try:
            proc = await asyncio.create_subprocess_exec(
                *wall.wrapped(["bash", str(script), *args]), cwd=self.project.root, env=self._env(cfg),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            return self._failed(f"could not start deploy.sh: {exc}")
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(Exception):
                await proc.wait()
            return self._failed(f"deploy.sh {args[0]} timed out after {timeout:g}s and was killed")
        stdout = out_b.decode("utf-8", errors="replace")
        stderr = err_b.decode("utf-8", errors="replace")
        tail = (stdout + ("\n" + stderr if stderr.strip() else ""))
        parsed: ProdResult | None = None
        for obj in _json_objects(stdout):
            if isinstance(obj, dict):
                try:
                    parsed = ProdResult.model_validate(obj)
                    break
                except ValidationError:
                    continue
        if parsed is None:
            code = proc.returncode
            reason = "exited with code %s and printed no JSON result" % code if code else "printed no valid JSON result"
            return self._failed(f"deploy.sh {args[0]} {reason}", tail)
        red = self.redactor()
        result = ProdResult.model_validate(red.obj(parsed.model_dump()))
        if proc.returncode and result.status == "ok":
            failed = self._failed(f"deploy.sh {args[0]} exited with code {proc.returncode}: {result.summary}", tail)
            failed.release = result.release  # the script may have switched the code: the release log must name it
            return failed
        return result

    async def _exclusive(self, args: list[str], timeout_s: float | None = None, guard: str | None = None,
                         confirm_live: str | None = None, on_start: Callable[[], None] | None = None) -> ProdResult:
        """Run the script under the repo's lock. `guard`: the commit about to be deployed; under the same lock it is
        compared with the live one and nothing runs when the live one contains it (or cannot be compared)."""
        if not self.configured():
            raise ProdError("production is not set up for this repo")
        with self._held():
            if guard is not None:
                await self._guard(guard, confirm_live)
            if on_start is not None:
                on_start()  # after the guard: AlreadyLive / LiveUnknown never get here
            return await self._run(args, timeout_s)

    async def _guard(self, sha: str, confirm_live: str | None) -> None:
        """Never older over newer: raises `AlreadyLive` / `LiveUnknown`. Runs under the lock, right before the script,
        and asks `deploy.sh current`. An empty release log is unknown too: the first deploy needs a typed yes."""
        from . import live_version
        from .vcs.git import GitCli

        live = await live_version.read_strict(self, self.engine)
        if live.sha is None:
            if confirm_live == "unknown":
                return  # the person saw that it is not known and typed "yes"
            live_version.note_guard(self.project, live)
            raise LiveUnknown(f"mifal cannot tell what is live ({live.reason})", None, "unknown")
        relation = await asyncio.to_thread(live_version.compare, GitCli(self.project.root), live.sha, sha)
        if relation == "newer":
            live_version.clear_guard(self.project)
            return
        if relation == "contained":
            raise AlreadyLive(
                f"{sha[:7]} is already live (release {live.release or 'unnamed'}, commit {live.sha[:7]}): nothing deployed",
                live.sha, live.release)
        if confirm_live and confirm_live == live.sha:
            return  # the person saw exactly this live version and typed "yes"
        live_version.note_guard(self.project, live)
        why = "is on another line of history than" if relation == "diverged" else "cannot be compared with"
        raise LiveUnknown(f"{sha[:7]} {why} the live commit {live.sha[:7]}: nothing deployed", live.sha, relation)

    # -- actions -----------------------------------------------------------------------------

    async def current(self) -> ProdResult:
        if not self.configured():
            raise ProdError("production is not set up for this repo")
        return await self._run(["current"], CURRENT_TIMEOUT_S)

    async def deploy(self, sha: str, ticket: str | None = None, run: int | None = None, dry_run: bool = False,
                     sandbox: tuple[str, str] | None = None,
                     confirm_live: str | None = None,
                     on_start: Callable[[], None] | None = None) -> tuple[ProdRelease, ProdResult]:
        """`on_start`: called right before the script runs (not when the guard refuses), so a caller can save that it tried.
        `sandbox`: (name, result) of the sandbox the commit went through, written on the release log entry.
        `confirm_live`: the live commit a person saw and confirmed when it could not be compared (never lets a commit
        the live one contains through). Raises `AlreadyLive` / `LiveUnknown` before the script runs."""
        if not _SHA_RE.match(sha):
            raise ProdError(f"not a commit sha: {sha!r}")
        result = await self._exclusive(["deploy", sha, *(["--dry-run"] if dry_run else [])],
                                       guard=None if dry_run else sha, confirm_live=confirm_live,
                                       on_start=None if dry_run else on_start)
        return self._record("dry_run" if dry_run else "deploy", result, sha=sha, ticket=ticket, run=run, sandbox=sandbox), result

    async def rollback(self, release: str, ticket: str | None = None, run: int | None = None) -> tuple[ProdRelease, ProdResult]:
        self._check_release(release)
        result = await self._exclusive(["rollback", release])
        sha = next((e.sha for e in self.history() if e.release == release and e.sha), None)
        return self._record("rollback", result, sha=sha, ticket=ticket, run=run, fallback_release=release), result

    async def restore_backup(self, release: str) -> tuple[ProdRelease, ProdResult]:
        self._check_release(release)
        result = await self._exclusive(["restore-backup", release])
        return self._record("restore", result, fallback_release=release), result

    async def logs(self, timeout_s: float = LOGS_TIMEOUT_S) -> str:
        """Recent production logs: the output of prod.yaml's `logs` command (redacted, capped), "" when there is none.
        Never raises: a broken command is reported in the text, the failure policy goes on without logs."""
        try:
            cfg = load_config(self.project)
        except ProdError as exc:
            return f"(logs unavailable: {exc})"
        if not cfg.logs or not cfg.logs.strip():
            return ""
        # #1472: the logs command is code of the repo: inside the wall, never without it when it is `on`.
        try:
            async with wall_scope.ensure(self.project, f"logs-{secrets.token_hex(4)}", fake=False):
                try:
                    proc = await asyncio.create_subprocess_exec(
                        *wall.wrapped(["bash", "-c", cfg.logs]), cwd=self.project.root, env=self._env(cfg), stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True,
                    )
                except OSError as exc:
                    return f"(logs unavailable: could not start the command: {exc})"
                try:
                    out_b, _ = await asyncio.wait_for(proc.communicate(), timeout_s)
                except asyncio.TimeoutError:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    with contextlib.suppress(Exception):
                        await proc.wait()
                    return f"(logs unavailable: the command timed out after {timeout_s:g}s)"
                return self.redactor().text(out_b.decode("utf-8", errors="replace"))[-LOGS_CAP:]
        except wall_scope.WallRefused as refused:
            return f"(logs unavailable: {refused})"

    def record_toggle(self, toggle: str, state: str, ticket: str | None = None, run: int | None = None,
                      ok: bool = True, summary: str = "") -> ProdRelease:
        """Audit: a toggle change made by mifal goes in the release log (the Production tab shows it)."""
        current = next((e.release for e in self.history(HISTORY_CAP) if e.action in ("deploy", "rollback") and e.result == "ok"), "")
        result = ProdResult(status="ok" if ok else "failed", release=current,
                            summary=summary or f"toggle {toggle} set to {state}")
        return self._record("toggle", result, ticket=ticket, run=run, fallback_release=current)

    @staticmethod
    def _check_release(release: str) -> None:
        if not _RELEASE_RE.match(release):
            raise ProdError(f"not a release name: {release!r}")

    # -- release log -------------------------------------------------------------------------

    def history(self, limit: int = 50) -> list[ProdRelease]:
        """Newest first."""
        try:
            raw = json.loads(releases_path(self.project).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        out: list[ProdRelease] = []
        for item in raw if isinstance(raw, list) else []:
            with contextlib.suppress(ValidationError):
                out.append(ProdRelease.model_validate(item))
        return list(reversed(out))[:limit]

    def _record(self, action: str, result: ProdResult, sha: str | None = None, ticket: str | None = None,
                run: int | None = None, fallback_release: str = "",
                sandbox: tuple[str, str] | None = None) -> ProdRelease:
        entry = ProdRelease(
            at=iso(datetime.now(timezone.utc)), action=action,  # type: ignore[arg-type]
            release=result.release or fallback_release, sha=sha, db_revision=result.db_revision, result=result.status,
            summary=result.summary, ticket=ticket, run=run,
            sandbox=sandbox[0] if sandbox else None, sandbox_result=sandbox[1] if sandbox else None,
        )
        existing = list(reversed(self.history(HISTORY_CAP)))
        existing.append(entry)
        atomic_write(
            releases_path(self.project),
            json.dumps([e.model_dump() for e in existing[-HISTORY_CAP:]], indent=2) + "\n",
        )
        return entry

    # -- view --------------------------------------------------------------------------------

    async def status(self) -> ProdStatus:
        problems = self.problems()
        if problems:
            return ProdStatus(prod="none", problems=problems, setup_steps=SETUP_STEPS)
        await asyncio.to_thread(self._ensure_excluded)
        cfg = load_config(self.project)
        current = await self._run(["current"], CURRENT_TIMEOUT_S)
        return ProdStatus(
            prod="configured", url=self.redactor().text(current.url or cfg.url) or None, current=current,
            history=self.history(),
        )
