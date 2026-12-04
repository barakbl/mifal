"""Baseline checks on the base commit, cached per commit (docs/repo-knowledge.md §7).

"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from .. import disk
from ..config import Project
from ..schemas import CheckRunResult
from ..util import atomic_write, utc_now_iso
from .base_compare import JUNIT_ENV, JUNIT_FILE, failed_ids
from .check_slots import check_env, slots_dir
from . import progress
from .paths import RuntimePaths
from .ports import CheckRequest, Ports
from .redact import Redactor

log = logging.getLogger("mifal.baseline")

KEEP_FILES = 20
#: the `progress` events of a baseline run carry this as their ticket, the commit (12 characters) as their step
BASELINE_TICKET = "baseline"
_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,64}$")


class BaselineEntry(BaseModel):
    script_hash: str
    install_fingerprint: str = ""  # profile.install command + setup fingerprint it ran with
    result: CheckRunResult
    ran_at: str


class BaselineFile(BaseModel):
    """`.mifal/context/baseline/<base_sha>.json`"""

    base_sha: str
    results: dict[str, BaselineEntry] = Field(default_factory=dict)  # check path -> entry


class BaselineService:
    """One per Runtime (`Runtime.baseline`). Computations are serialised per repo; results are cached on disk."""

    def __init__(self, project: Project, ports: Ports, paths: RuntimePaths, redactor: Redactor | None = None, bus: Any = None,
    ) -> None:
        self.bus = bus  # #303: live progress of a baseline run
        self.project = project
        self.ports = ports
        self.paths = paths
        self.redactor = redactor or Redactor()
        self._lock = asyncio.Lock()
        self._ready_sha: str | None = None  # the sha the worktree currently holds, installed
        self._install_failed: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def worktree(self) -> Path:
        return self.paths.root / "baseline" / "worktree"

    @property
    def cache_dir(self) -> Path:
        return self.project.mifal_dir / "context" / "baseline"

    def _file(self, base_sha: str) -> Path | None:
        return self.cache_dir / f"{base_sha}.json" if _SHA_RE.match(base_sha) else None

    def _install_fingerprint(self) -> str:
        from .. import profile as profile_mod

        prof = profile_mod.load_profile(self.project)
        if prof is None or prof.install is None:
            return ""
        return f"{prof.install.command}|{prof.setup_fingerprint}"

    def _load(self, base_sha: str) -> BaselineFile:
        path = self._file(base_sha)
        if path is not None:
            try:
                return BaselineFile.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, ValidationError):
                pass
        return BaselineFile(base_sha=base_sha)

    def _store(self, base_sha: str, check_path: str, entry: BaselineEntry) -> None:
        path = self._file(base_sha)
        if path is None:
            return
        data = self._load(base_sha)
        data.results[check_path] = entry
        atomic_write(path, data.model_dump_json(indent=2) + "\n")
        self._prune()

    def _prune(self) -> None:
        try:
            files = sorted(self.cache_dir.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
            for old in files[KEEP_FILES:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass

    def cached(self, base_sha: str, check_path: str, script_hash: str) -> CheckRunResult | None:
        """The cached result when script hash and install fingerprint match, else None (never computes)."""
        entry = self._load(base_sha).results.get(check_path)
        if entry is None or entry.script_hash != script_hash or entry.install_fingerprint != self._install_fingerprint():
            return None
        return entry.result

    async def get(
        self, base_sha: str, check_path: str, script_hash: str, *, env: dict[str, str], timeout_s: int,
        use_slot: bool = True,
    ) -> CheckRunResult | None:
        """Cached result, or compute it (detached worktree at base_sha, install once per sha, run the script).
        None when unavailable (no git, worktree/install failure, timeout)."""
        if not base_sha or self._file(base_sha) is None:
            return None
        hit = self.cached(base_sha, check_path, script_hash)
        if hit is not None:
            return hit
        try:
            async with self._lock:
                hit = self.cached(base_sha, check_path, script_hash)  # a prefetch may have finished meanwhile
                if hit is not None:
                    return hit
                return await self._compute(base_sha, check_path, script_hash, env, timeout_s, use_slot)
        except asyncio.CancelledError:
            self._ready_sha = None
            raise
        except Exception as exc:  # noqa: BLE001 - the baseline is best effort
            log.warning("baseline for %s at %s unavailable: %s", check_path, base_sha[:7], exc)
            self._ready_sha = None
            return None

    async def _compute(
        self, base_sha: str, check_path: str, script_hash: str, env: dict[str, str], timeout_s: int,
        use_slot: bool = True,
    ) -> CheckRunResult | None:
        from .. import profile as profile_mod
        from ..explorer import run_install

        git = self.ports.git
        script = self.project.checks_dir / check_path
        if git is None or not script.is_file() or base_sha in self._install_failed:
            return None
        if self._ready_sha != base_sha or not self.worktree.is_dir():
            self._ready_sha = None  # stays None when anything below is cancelled or fails
            await asyncio.to_thread(git.ensure_detached_worktree, self.worktree, base_sha)
            prof = profile_mod.load_profile(self.project)
            if prof is not None and prof.install is not None and prof.install.command.strip():
                code, output, error = await run_install(prof.install.command.strip(), self.worktree, env, timeout_s)
                logs = self.paths.root / "baseline" / "logs" / base_sha[:12]
                self.redactor.write_text(logs / "install.log", output)
                if code != 0 or error:
                    log.info("baseline install failed at %s: %s", base_sha[:7], error or f"exit {code}")
                    self._install_failed.add(base_sha)
                    return None
            self._ready_sha = base_sha
        step_dir = self.paths.root / "baseline" / "logs" / base_sha[:12] / re.sub(r"[^A-Za-z0-9._-]", "_", check_path)
        step_dir.mkdir(parents=True, exist_ok=True)
        from ..settings import load_settings

        slots = load_settings(self.project).max_concurrent_checks
        # the baseline always runs everything: never hand it the changed-files variables
        run_env = {k: v for k, v in env.items() if k not in ("MIFAL_BASE_SHA", "MIFAL_CHANGED_FILES", "MIFAL_SELECTED_TESTS")}
        (step_dir / JUNIT_FILE).unlink(missing_ok=True)  # a report of an earlier run of this script
        run_env[JUNIT_ENV] = str(step_dir / JUNIT_FILE)
        request = CheckRequest(
            script=script, cwd=self.worktree, step_dir=step_dir, timeout_s=timeout_s,
            env={**run_env, **check_env(run_env, check_slots=slots)},
            slots_dir=slots_dir(self.project.home), max_parallel=slots, use_slot=use_slot)
        tracker: progress.Tracker | None = None
        if use_slot:  # a test run (lint and typecheck take no slot): live counts, key `baseline/<sha12>`
            tracker = progress.begin(self.project.root, BASELINE_TICKET, 0, base_sha[:12], self.bus, self.redactor)
            request.env.update(progress.plugin_env(request.env, step_dir / progress.PROGRESS_FILE, self.worktree))
            request.progress_file, request.on_progress, request.on_queue = (
                step_dir / progress.PROGRESS_FILE, tracker.on_progress, tracker.on_queue)
        try:
            with disk.bounded_pytest_temp(step_dir, run_env) as temp_env:  # #359: gone when the baseline run ends
                request.env.update(temp_env)
                result = await self.ports.checks.run(request)
        finally:
            if tracker is not None:
                progress.finish(self.project.root, BASELINE_TICKET, 0, base_sha[:12])

        if result.error and result.error.startswith("timeout"):
            return None
        if result.failed_tests is None:
            result.failed_tests = failed_ids(result, step_dir)
        result = CheckRunResult.model_validate(self.redactor.obj(result.model_dump(mode="json")))
        self._store(base_sha, check_path, BaselineEntry(
            script_hash=script_hash, install_fingerprint=self._install_fingerprint(), result=result,
            ran_at=utc_now_iso(),
        ))
        return result

    def prefetch(
        self, base_sha: str, check_paths: list[str], *, env: dict[str, str], timeout_s: int, use_slot: bool = True,
    ) -> None:
        """Compute missing entries in a background task (never raises, never blocks)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if not base_sha or self._file(base_sha) is None:
            return

        async def run() -> None:
            for path in check_paths:
                try:
                    h = _script_hash(self.project, path)
                    if h and self.cached(base_sha, path, h) is None:
                        await self.get(base_sha, path, h, env=env, timeout_s=timeout_s, use_slot=use_slot)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.warning("baseline prefetch of %s failed: %s", path, exc)

        task = loop.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def background_tasks(self) -> list[asyncio.Task[None]]:
        """The running prefetches (the runtime cancels them on stop)."""
        return [t for t in self._tasks if not t.done()]

    def seed(self, base_sha: str, check_path: str, script_hash: str, result: CheckRunResult) -> None:
        """Store a result computed elsewhere (explorer verify)."""
        if not base_sha or self._file(base_sha) is None:
            return
        redacted = CheckRunResult.model_validate(self.redactor.obj(result.model_dump(mode="json")))
        self._store(base_sha, check_path, BaselineEntry(
            script_hash=script_hash, install_fingerprint=self._install_fingerprint(), result=redacted,
            ran_at=utc_now_iso(),
        ))


def _script_hash(project: Project, check_path: str) -> str:
    from .. import profile as profile_mod

    return profile_mod.script_hash(project.checks_dir / check_path)
