"""Self-update: pull a merged `main` into mifal's own checkout, rebuild what changed and restart when idle.

Only the git checkout `mifal` runs from is ever updated (never a registered repo), and only with a fast-forward:
nothing is reset, stashed or checked out. Runs are not interrupted by a plain update. It drains: every runtime is paused (queued runs do not start, runs
park at their next step boundary), the update waits for the steps in flight and the merge stages to end (parked runs
and runs at a User review do not hold it), the server restarts, and the parked runs continue. "Restart now" does not
wait: it stops everything gracefully and the runs resume after the restart.
See docs/self-update.md.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from .home import load_global_settings
from .schemas import UpdateCommit, UpdateState
from .util import atomic_write
from .vcs import git_safe

if TYPE_CHECKING:
    from .hub import Hub

log = logging.getLogger("mifal.self_update")

#: set by `mifal serve` in the server process: only then does the hub run the self-update loop (and may re-exec)
HOST_ENV = "MIFAL_UI_PROCESS"
#: set by `mifal serve --reload`: uvicorn reloads the code itself, so self-update stays off
RELOAD_ENV = "MIFAL_RELOAD"
MARKER_NAME = "self-update.json"
GIT_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 900
DEFAULT_POLL_S = 2.0

#: one per process: a client that sees it change knows the restarted server is up
BOOT_ID = uuid.uuid4().hex

#: the user's own commit subjects shown in the banner are capped
MAX_COMMITS = 50


class UpdateError(RuntimeError):
    """A step of the update failed; the message is shown in the banner."""


class Changes(BaseModel):
    """What a range of commits touched, and so what has to be redone."""

    files: list[str] = Field(default_factory=list)
    lock_changed: bool = False  # web/package-lock.json -> npm ci
    web_changed: bool = False  # anything in web/ -> npm run build
    deps_changed: bool = False  # server/pyproject.toml or server/uv.lock -> reinstall
    server_changed: bool = False  # anything in server/ -> restart

    @property
    def needs_restart(self) -> bool:
        return self.server_changed or self.deps_changed


def classify(files: list[str]) -> Changes:
    return Changes(
        files=files,
        lock_changed="web/package-lock.json" in files,
        web_changed=any(f.startswith("web/") for f in files),
        deps_changed=any(f in ("server/pyproject.toml", "server/uv.lock") for f in files),
        server_changed=any(f.startswith("server/") for f in files),
    )


def _run(args: list[str], cwd: Path, *, timeout: float = GIT_TIMEOUT_S) -> str:
    """stdout of a command; raises `UpdateError` with its stderr on a non-zero exit."""
    try:
        proc = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise UpdateError(f"{args[0]} not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError(f"`{' '.join(args)}` timed out after {int(timeout)}s") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise UpdateError(f"`{' '.join(args)}` failed: {detail[-1] if detail else f'exit {proc.returncode}'}")
    return proc.stdout


def _git(root: Path, *args: str, timeout: float = GIT_TIMEOUT_S) -> str:
    try:
        argv = git_safe.harden(["git", *args], root)  # no hooks, none of the repo's program settings (#1472)
    except git_safe.HardenError as exc:
        raise UpdateError(str(exc)) from exc
    return _run(argv, root, timeout=timeout)


def find_checkout() -> Path | None:
    """The git top-level of the running `mifal` package, or None when it is not a source checkout."""
    import mifal

    here = Path(mifal.__file__).resolve().parent
    try:
        proc = git_safe.run(
            ["git", "-C", str(here), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    top = proc.stdout.strip()
    return Path(top).resolve() if proc.returncode == 0 and top else None


def detect_install(root: Path) -> tuple[list[str], Path] | None:
    """The command (and its cwd) that reinstalls the dependencies the way this install was made, or None."""
    prefix = Path(sys.prefix).resolve()
    if (root / "server" / ".venv").resolve() == prefix:
        return ["uv", "sync"], root / "server"
    parts = prefix.parts
    if "uv" in parts and "tools" in parts:  # <uv data dir>/tools/<name>
        return ["uv", "tool", "install", "--editable", "./server", "--force"], root
    return None


def install_hint(root: Path) -> str:
    return "cd server && uv sync   (or: uv tool install --editable ./server --force)"


def request_restart() -> None:
    """Ask uvicorn to shut down gracefully (what Ctrl+C does); `mifal serve` then re-execs (see `reexec_if_requested`)."""
    global _restart_requested
    _restart_requested = True
    os.kill(os.getpid(), signal.SIGINT)


_restart_requested = False


def restart_requested() -> bool:
    return _restart_requested


def reexec() -> None:  # pragma: no cover - replaces the process
    argv = list(getattr(sys, "orig_argv", None) or [sys.executable, *sys.argv])
    os.execv(sys.executable, [sys.executable, *argv[1:]])


def reexec_if_requested() -> None:
    """Called by `mifal serve` after uvicorn returned: replace the process when an update asked for a restart."""
    if _restart_requested:
        reexec()


class SelfUpdater:
    """The state machine behind `GET /api/update`. One per hub."""

    def __init__(
        self,
        hub: Hub,
        *,
        root: Path | None = None,
        restart: Callable[[], None] | None = None,
        smoke: Callable[[Path], None] | None = None,
        reload: bool | None = None,
        poll_s: float = DEFAULT_POLL_S,
    ) -> None:
        self.hub = hub
        self._root = root
        self._injected = root is not None
        self._restart = restart or request_restart
        self._smoke = smoke or self._smoke_check
        self._reload = reload
        self.poll_s = poll_s
        self._state = UpdateState(status="up_to_date")
        self._available: UpdateState | None = None  # the last detection result, restored after a failed apply
        self._task: asyncio.Task[None] | None = None
        self._loop_task: asyncio.Task[None] | None = None
        self._force = asyncio.Event()
        self._wake = asyncio.Event()
        self._stopping = False
        #: (changes, old sha, new sha) after a build/smoke failure that happened once the code was pulled: a retry
        #: redoes the rebuild instead of seeing "nothing new"
        self._carry: tuple[Changes, str, str] | None = None
        #: "restart now": restart even when nothing new was pulled or only web/ changed
        self._restart_always = False

    # ---- environment ------------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self._injected or os.environ.get(HOST_ENV) == "1"

    def _is_reload(self) -> bool:
        return self._reload if self._reload is not None else os.environ.get(RELOAD_ENV) == "1"

    def _checkout(self) -> Path | None:
        if self._root is None:
            self._root = find_checkout()
        return self._root

    def mode(self) -> str:
        return load_global_settings(self.hub.home).self_update

    def _unavailable(self) -> str | None:
        if not self.enabled:
            return "mifal is not running under `mifal serve`"
        if self._is_reload():
            return "the server runs with --reload, which already reloads on code changes"
        if self.mode() == "off":
            return "self-update is off (Settings → Self-update)"
        if self._checkout() is None:
            return "mifal is not running from a git checkout (a regular install is updated with your package manager)"
        return None

    # ---- state ------------------------------------------------------------------------------

    def state(self) -> UpdateState:
        return self._state.model_copy(update={"mode": self.mode(), "boot_id": BOOT_ID})

    def _set(self, state: UpdateState) -> None:
        self._state = state
        self.hub.bus.publish({"type": "update"})

    # ---- detection --------------------------------------------------------------------------

    def _base(self, root: Path) -> str:
        try:
            ref = _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").strip()
            if ref.startswith("origin/"):
                return ref[len("origin/"):]
        except UpdateError:
            pass
        return "main"

    def detect(self, *, fetch: bool = True) -> UpdateState:
        """Blocking: fetch the base branch and describe the checkout (all git work happens here)."""
        reason = self._unavailable()
        if reason is not None:
            return UpdateState(status="unavailable", reason=reason)
        root = self._checkout()
        assert root is not None
        try:
            base = self._base(root)
            if fetch:
                _git(root, "fetch", "origin", base)
            current = _git(root, "rev-parse", "HEAD").strip()
            ahead_s, behind_s = _git(root, "rev-list", "--left-right", "--count", f"HEAD...origin/{base}").split()
            ahead, behind = int(ahead_s), int(behind_s)
            if behind == 0:
                return UpdateState(status="up_to_date", current=current[:9])
            log_out = _git(root, "log", f"--max-count={MAX_COMMITS}", "--format=%h%x00%s", f"HEAD..origin/{base}")
            commits = [UpdateCommit(sha=a, subject=b) for a, _, b in (ln.partition("\0") for ln in log_out.splitlines())]
            target = _git(root, "rev-parse", f"origin/{base}").strip()
            changes = classify([f for f in _git(root, "diff", "--name-only", "HEAD", f"origin/{base}").splitlines() if f])
        except UpdateError as exc:
            return UpdateState(status="failed", error=str(exc))
        base_state = UpdateState(
            status="available", behind=behind, commits=commits, current=current[:9], target=target[:9],
            needs_restart=changes.needs_restart, needs_reload=changes.web_changed and not changes.needs_restart,
        )
        blocker = self._blocker(root, base, ahead, changes)
        if blocker is not None:
            code, text, command = blocker
            return base_state.model_copy(update={"status": "blocked", "blocker": code, "reason": text, "command": command})
        return base_state

    def _blocker(self, root: Path, base: str, ahead: int, changes: Changes) -> tuple[str, str, str | None] | None:
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        if branch != base:
            return "not_on_base", f"the checkout is on '{branch}', not '{base}'", None
        if _git(root, "status", "--porcelain", "--untracked-files=no").strip():
            return "dirty", "tracked files have uncommitted changes", None
        if ahead > 0:
            return "local_commits", f"local {base} has {ahead} commit(s) that origin/{base} lacks", None
        if changes.deps_changed and detect_install(root) is None:
            return (
                "manual_deps",
                "the server dependencies changed and this install method is not recognised: update by hand",
                install_hint(root),
            )
        return None

    async def check(self) -> UpdateState:
        """Detect (fetching) and publish the result. Does not run while an update is being applied."""
        if self._task is not None and not self._task.done():
            return self._state
        found = await asyncio.to_thread(self.detect)
        if found.status == "failed":  # offline / no remote: keep the last state, try again next time
            log.info("self-update: check failed: %s", found.error)
            return self._state
        if self._task is not None and not self._task.done():
            return self._state
        failed = self._state.status == "failed"
        keep_failure = failed and (
            self._carry is not None  # the code is pulled already, only the rebuild is left
            or (found.status in ("available", "blocked") and found.target == self._state.target)
        )
        if not keep_failure and found.model_dump() != self._state.model_dump():  # a failed apply stays visible
            self._set(found)
        if not keep_failure:
            self._available = found if found.status in ("available", "blocked") else None
        if found.status == "available" and not keep_failure and self.mode() == "auto":
            await self.apply(force=False)
        return self._state

    def kick(self) -> None:
        """Check soon (a sync pass saw an issue close, which usually means its PR merged)."""
        if self._loop_task is not None:
            self._wake.set()

    def issue_closed(self, repo_root: Path) -> None:
        if self._root is None or Path(repo_root).resolve() == self._root:
            self.kick()

    async def _loop(self) -> None:
        await asyncio.sleep(1)
        while not self._stopping:
            try:
                await self.check()
            except Exception:
                log.exception("self-update check failed")
            interval = load_global_settings(self.hub.home).self_update_interval_s
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    def start(self) -> None:
        if self.enabled and self._loop_task is None:
            self._loop_task = asyncio.create_task(self._loop(), name="mifal-self-update")

    async def stop(self) -> None:
        self._stopping = True
        for task in (self._loop_task, self._task):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self._loop_task = self._task = None

    # ---- applying ---------------------------------------------------------------------------

    class NotApplicable(Exception):
        pass

    async def apply(self, *, force: bool = False, restart: bool = False) -> UpdateState:
        """Start applying (or, when already waiting, force it). Raises `NotApplicable` when there is nothing to apply.

        `restart`: "update & restart now": fetch the latest base, pull and rebuild when there is something new, stop
        the running runs gracefully (the restart interrupts them, they resume on start) and always restart."""
        if self._task is not None and not self._task.done():
            if force or restart:
                self._force.set()
            return self._state
        if restart:
            found = await asyncio.to_thread(self.detect)
            if found.status not in ("available", "up_to_date"):
                raise self.NotApplicable(found.reason or found.error or f"cannot restart ({found.status})")
            if self._task is not None and not self._task.done():  # raced with another apply
                return self._state
            self._available = found
            self._carry = None
            self._restart_always = True
            self._force = asyncio.Event()
            self._force.set()
            self._task = asyncio.create_task(self._apply(), name="mifal-self-update-apply")
            return self._state
        self._restart_always = False
        if self._state.status == "failed" and self._available is not None and self._available.status == "available":
            pass  # try again
        elif self._state.status != "available":
            raise self.NotApplicable(self._state.reason or f"nothing to apply ({self._state.status})")
        self._force = asyncio.Event()
        if force:
            self._force.set()
        self._task = asyncio.create_task(self._apply(), name="mifal-self-update-apply")
        return self._state

    def _running(self) -> tuple[int, int]:
        """(steps in flight, running merge stages) over every repo: both are work the restart would interrupt.

        A run parked between steps by the pause (status `running`, no step in flight) loses nothing and does not count."""
        runs = merges = 0
        for ctx in self.hub.contexts():
            if ctx.runtime is not None:
                counter = getattr(ctx.runtime, "steps_running", None)
                runs += counter() if callable(counter) else ctx.runtime.status().running
                counter = getattr(ctx.runtime, "merge_stages_running", None)
                merges += counter() if callable(counter) else 0
        return runs, merges

    async def _pause_all(self) -> list[str]:
        """Pause every runtime; returns the ids this update paused (the ones that were not paused already)."""
        paused: list[str] = []
        for ctx in self.hub.contexts():
            rt = ctx.runtime
            if rt is None:
                continue
            was_paused = bool(getattr(rt, "is_paused", lambda: False)())
            rt.update_waiting = True  # #1405: a step pauses at its next time check, and goes on after the restart
            await rt.pause()
            if not was_paused:
                paused.append(ctx.id)
        return paused

    async def _resume(self, repo_ids: list[str]) -> None:
        for repo_id in repo_ids:
            try:
                rt = self.hub.get(repo_id).runtime
            except Exception:  # the repo went away meanwhile
                continue
            if rt is None:
                continue
            try:
                await rt.resume()
            except Exception:
                log.exception("self-update: could not resume repo %s", repo_id)

    def _marker(self) -> Path:
        return self.hub.home.root / MARKER_NAME

    def _write_marker(self, paused: list[str], old: str | None = None, new: str | None = None) -> None:
        atomic_write(self._marker(), json.dumps({"paused": paused, "from": old, "to": new}))

    def _clear_marker(self) -> None:
        self._marker().unlink(missing_ok=True)

    async def _apply(self) -> None:
        avail = self._available or self._state
        always = self._restart_always
        paused: list[str] = []
        loop = asyncio.get_running_loop()

        def progress(step: str) -> None:  # called from the build thread
            loop.call_soon_threadsafe(
                lambda: self._set(avail.model_copy(update={"status": "applying", "step": step, "running": 0, "merging": 0}))
            )

        try:
            self._set(avail.model_copy(update={"status": "applying", "step": "pausing runs", "reason": None}))
            paused = await self._pause_all()
            self._write_marker(paused)
            if not self._force.is_set():
                while True:
                    running, merging = self._running()
                    if (running == 0 and merging == 0) or self._force.is_set():
                        break
                    if (self._state.status != "waiting" or self._state.running != running
                            or self._state.merging != merging):
                        self._set(avail.model_copy(update={"status": "waiting", "running": running,
                                                           "merging": merging}))
                    await asyncio.sleep(self.poll_s)
            self._set(avail.model_copy(update={"status": "applying", "step": "updating", "running": 0, "merging": 0}))
            if avail.status == "up_to_date":  # restart only: nothing to pull
                changes, old, new = Changes(), avail.current or "", avail.current or ""
            else:
                changes, old, new = await asyncio.to_thread(self._pull_and_build, avail, progress)
            if changes.needs_restart or always:
                self._write_marker(paused, old, new)
                self._set(avail.model_copy(update={"status": "applying", "step": "restarting"}))
                self._restart()
                return
            await self._resume(paused)
            self._clear_marker()
            log.info("self-update: %s -> %s", old[:9], new[:9])
            self._set(UpdateState(status="done", current=new[:9], needs_reload=changes.web_changed))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("self-update failed")
            await self._resume(paused)
            self._clear_marker()
            self._set(avail.model_copy(update={"status": "failed", "error": str(exc), "step": None, "running": 0, "merging": 0}))
        finally:
            self._update_over()

    def _update_over(self) -> None:
        """#1405: no update waits for the steps any more (a Pause by hand stays)."""
        for ctx in self.hub.contexts():
            if ctx.runtime is not None:
                ctx.runtime.update_waiting = False

    def _pull_and_build(
        self, avail: UpdateState, progress: Callable[[str], None] | None = None
    ) -> tuple[Changes, str, str]:
        """Blocking: re-check the preconditions, fast-forward, rebuild what changed, smoke-check the server code."""
        root = self._checkout()
        assert root is not None
        say = progress or (lambda _step: None)
        base = self._base(root)
        carry, self._carry = self._carry, None
        if carry is not None and _git(root, "rev-parse", "HEAD").strip() == carry[2]:
            changes, old, new = carry
        else:
            old = _git(root, "rev-parse", "HEAD").strip()
            changes = classify([f for f in _git(root, "diff", "--name-only", "HEAD", f"origin/{base}").splitlines() if f])
            ahead = int(_git(root, "rev-list", "--count", f"origin/{base}..HEAD").strip())
            blocker = self._blocker(root, base, ahead, changes)
            if blocker is not None:
                raise UpdateError(blocker[1])
            say("pulling main")
            self.fast_forward(root, base)
            new = _git(root, "rev-parse", "HEAD").strip()
        self._carry = (changes, old, new)
        try:
            self.build(root, changes, say)
        except UpdateError as exc:
            raise UpdateError(f"{exc} (the code is updated to {new[:9]})") from exc
        if changes.needs_restart:
            say("checking new code")
            try:
                self._smoke(root)
            except UpdateError as exc:
                raise UpdateError(
                    f"the updated code failed its smoke check, so the server was not restarted "
                    f"(code is at {new[:9]}): {exc}"
                ) from exc
        self._carry = None
        return changes, old, new

    @staticmethod
    def fast_forward(root: Path, base: str) -> None:
        if git_safe.run(
            ["git", "merge-base", "--is-ancestor", "HEAD", f"origin/{base}"], cwd=root, stdin=subprocess.DEVNULL
        ).returncode != 0:
            raise UpdateError(f"local {base} is not a fast-forward of origin/{base}")
        _git(root, "merge", "--ff-only", f"origin/{base}")

    def build(self, root: Path, changes: Changes, say: Callable[[str], None] | None = None) -> None:
        say = say or (lambda _step: None)
        web = root / "web"
        if changes.deps_changed:
            found = detect_install(root)
            if found is None:
                raise UpdateError(f"cannot reinstall dependencies automatically; run: {install_hint(root)}")
            cmd, cwd = found
            say("installing dependencies")
            _run(cmd, cwd, timeout=BUILD_TIMEOUT_S)
        if changes.lock_changed:
            say("installing web packages")
            _run(["npm", "ci"], web, timeout=BUILD_TIMEOUT_S)
        if changes.web_changed:
            say("building UI")
            out = web / ".dist-next"
            shutil.rmtree(out, ignore_errors=True)
            try:
                _run(["npm", "run", "build", "--", "--outDir", str(out), "--emptyOutDir"], web, timeout=BUILD_TIMEOUT_S)
                if not (out / "index.html").is_file():
                    raise UpdateError("the web build produced no index.html")
            except UpdateError:
                shutil.rmtree(out, ignore_errors=True)
                raise
            dist, old = web / "dist", web / ".dist-old"
            shutil.rmtree(old, ignore_errors=True)
            if dist.exists():
                dist.rename(old)
            out.rename(dist)
            shutil.rmtree(old, ignore_errors=True)

    @staticmethod
    def _smoke_check(root: Path) -> None:
        _run([sys.executable, "-c", "import mifal.app"], root, timeout=120)

    # ---- startup ----------------------------------------------------------------------------

    async def finish_restart(self) -> None:
        """On start: resume the runtimes a previous (possibly crashed) update paused, then log the transition."""
        marker = self._marker()
        if not marker.is_file():
            return
        try:
            data = json.loads(marker.read_text())
        except (OSError, ValueError):
            data = {}
        paused = [p for p in data.get("paused", []) if isinstance(p, str)]
        await self._resume(paused)
        self._clear_marker()
        if data.get("from") and data.get("to"):
            log.info("self-update: %s -> %s", str(data["from"])[:9], str(data["to"])[:9])
            self._state = UpdateState(status="up_to_date", current=str(data["to"])[:9])
