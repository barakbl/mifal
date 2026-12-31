"""The hub: every registered repo in one process (docs/multirepo.md §4–5, §8).

SHARED CONTRACT. Signatures and semantics here are fixed; bodies marked `NotImplementedError` are filled in by
the phase-3 build. The API layer (`app.py`, `api/*`) and the CLI only talk to repos through this module.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import subprocess
import time
import weakref
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar

import yaml
from sqlalchemy import Engine, delete, update
from sqlmodel import Session, col, select

from . import attention as attention_mod
from . import toggles as toggles_mod
from . import toggles_setup
from .config import Project, load_project
from .db import IssueRow, RepoRow, RunRow, create_tables, make_engine, utcnow
from .home import Home, get_last_repo, home_engine, load_global_settings
from .home import set_last_repo as _set_last_repo
from .initialize import refreshed_seed_agent_names, seed_repo, write_missing_seed_agents
from .old_layout import old_layout_problem
from .repo_base import base_branch_of, refresh_staleness
from .runtime.bus import EventBus, ScopedBus
from .runtime.labels import trigger_label
from .runtime.paths import RuntimePaths
from .runtime.requests import lock_is_alive, read_lock
from .runtime.runindex import RunIndex, is_review_run
from .runtime.slots import RunSlots
from .runtime.first_sync import FirstSyncGate
from .runtime.usage_limit import UsageLimit
from .shared_calc import SharedCalc
from .runtime.states import is_failed_ticket, is_queued_or_running, ticket_state
from .self_update import SelfUpdater
from .schemas import (
    REPO_ID_RE,
    AddRepoRequest,
    AddRepoResult,
    AttentionList,
    PathCompletion,
    PathEntry,
    PathInspection,
    RepoConflict,
    RepoCounts,
    RepoList,
    RepoState,
    RepoSummary,
    RunSummary,
    TypeUsage,
    UpdateRepoRequest,
    WorkflowCounts,
    WorkflowMeta,
)
from . import shutdown
from .settings import load_repo_settings
from .util import iso
from .vcs.git import parse_github_remote
from .workflows import WorkflowNotFound, WorkflowStore
from .vcs import git_safe

if TYPE_CHECKING:
    from .api.runtime_routes import RuntimeLike

HubMode = Literal["ui", "headless"]
T = TypeVar("T")
#: event loops whose default executor the hub already enlarged (once per loop), with that executor (#1365: the
#: shutdown waits for its threads for a limited time; uvloop has no `_default_executor` to read)
_sized_loops: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, ThreadPoolExecutor] = weakref.WeakKeyDictionary()
HEALTH_INTERVAL_S = 30.0
#: the events that can change the attention list; it is rebuilt a moment after the last of a burst, and on a slow tick
ATTENTION_EVENTS = frozenset({"board", "run", "runtime", "repos", "workflows", "knowledge", "brain", "profile"})
ATTENTION_POLL_S = 0.3  # how often the flag set by the events is looked at: a burst is one rebuild
ATTENTION_TICK_S = 60.0
#: at most one rebuild of the attention list (and so of the repo counts) per this many seconds (#1118)
ATTENTION_MIN_S = 2.0
#: phase 6: how often an owning runtime fetches its base branch and checks whether the setup files changed
REVERIFY_INTERVAL_S = 15 * 60.0
REVERIFY_FIRST_S = 30.0
TOGGLES_FIRST_S = 15.0
TOGGLES_INTERVAL_S = 3600.0
#: threads for blocking work (git, gh, file and DB I/O via `asyncio.to_thread`). asyncio's default is cpu+4: a few
#: busy repos (each run doing git/gh calls in threads, which can wait seconds on gh or a file lock) used to fill it,
#: and every API call that needed a thread queued behind them (adding/renaming a repo answered after 30-90 s).
IO_WORKERS = 64
#: registry operations (add / rename / remove: inspect, migrate, seed) get their own threads so runtime work can
#: never delay them
HUB_WORKERS = 4
DEFAULT_WORKFLOW = "default"  # the workflow `seed_repo` creates
COMPLETE_SCAN_MAX = 5000  # directory entries `complete_path` looks at per call
log = logging.getLogger("mifal.hub")


class RepoNotFound(LookupError):
    """No repo with that id (HTTP 404)."""

    def __init__(self, repo_id: str) -> None:
        super().__init__(f"no repo {repo_id!r}")
        self.repo_id = repo_id


class RepoUnavailable(RuntimeError):
    """The repo is registered but its folder is missing / not a git work tree (HTTP 409, reason=repo_missing)."""

    reason = "repo_missing"

    def __init__(self, repo_id: str, detail: str) -> None:
        super().__init__(detail)
        self.repo_id = repo_id


class RepoConflictError(ValueError):
    """Add/rename/relocate refused (HTTP 409): `reason` in {"path", "github", "id", "runs_active"}."""

    def __init__(self, reason: str, message: str, repo_id: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.repo_id = repo_id


class OldLayoutError(RuntimeError):
    """The repo's state folder has the old layout; the message is the one sentence shown as its state."""


class RepoInvalid(ValueError):
    """The path can't be a repo (HTTP 422): not a directory, not a git top level, …"""


@dataclass
class RepoContext:
    """An open, healthy repo."""

    id: str
    name: str
    project: Project  # project.home is the hub's home
    engine: Engine  # per-repo SQLite (<repo>/.mifal/mifal.db)
    workflows: WorkflowStore
    bus: ScopedBus
    runtime: RuntimeLike | None = None  # None when the hub runs without runtimes (start_runtime=False)
    extra: dict[str, object] = field(default_factory=dict)


#: builds a repo's runtime; the default is `Runtime(project, engine, bus, mode=mode, slots=slots, repo_id=id)`
RuntimeFactory = Callable[[RepoContext, RunSlots, HubMode], "RuntimeLike"]


def _display(path: str | Path) -> str:
    p = str(path)
    home = str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


def _git(path: Path, *args: str) -> str | None:
    """stdout of `git -C path …`, or None on any failure (not a repo, git missing, timeout)."""
    try:
        proc = git_safe.run(
            ["git", "-C", str(path), *args], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def suggest_repo_id(folder_name: str, taken: set[str]) -> str:
    """Slug of the folder name (REPO_ID_PATTERN, ≤40 chars, "repo" if empty), deduped with -2, -3, …"""
    base = re.sub(r"[^a-z0-9]+", "-", folder_name.lower()).strip("-")[:36].strip("-") or "repo"
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def _inspect(raw: str, rows: list[RepoRow], ignore: str | None = None) -> PathInspection:
    path = Path(raw.strip()).expanduser()
    path = (Path.cwd() / path if not path.is_absolute() else path).resolve()
    exists, is_dir = path.exists(), path.is_dir()
    out = PathInspection(input=raw, path=str(path), exists=exists, is_dir=is_dir, is_git=False)
    mifal = path / ".mifal"
    out.has_mifal = mifal.is_dir()
    out.suggested_name = path.name or str(path)
    out.suggested_id = suggest_repo_id(path.name, {r.id for r in rows})
    if not exists:
        out.error = f"{_display(path)} does not exist"
        return out
    if not is_dir:
        out.error = f"{_display(path)} is not a folder"
        return out
    top = _git(path, "rev-parse", "--show-toplevel")
    root = Path(top).resolve() if top else None
    out.is_git = root is not None
    out.git_root = str(root) if root else None
    if root is not None:
        origin = _git(root, "remote", "get-url", "origin")
        out.github = parse_github_remote(origin) if origin else None
    for r in rows:
        if r.id == ignore:
            continue
        if Path(r.path) == path:
            out.conflict = RepoConflict(kind="path", repo_id=r.id)
            break
        if root == path and out.github and r.github and r.github.lower() == out.github.lower():
            out.conflict = RepoConflict(kind="github", repo_id=r.id)
    if out.conflict is not None:
        what = "This folder is" if out.conflict.kind == "path" else f"{out.github} is"
        out.error = f"{what} already added as '{out.conflict.repo_id}'"
    elif root is None:
        out.error = f"{_display(path)} is not a git repository"
    elif root != path:
        out.error = f"{_display(path)} is inside the git repository {_display(root)}; add that folder instead"
    else:
        out.error = old_layout_problem(path)
    return out


def inspect_path(raw: str, hub: Hub | None = None) -> PathInspection:
    """`GET /api/fs/inspect`. Pure inspection (no writes). `hub` supplies conflicts and taken ids."""
    return _inspect(raw, hub._all_rows() if hub is not None else [])


def complete_path(prefix: str, limit: int = 50) -> PathCompletion:
    """`GET /api/fs/complete`: directories matching `prefix` (`~` expanded; the last segment is a
    case-insensitive prefix filter; dot-dirs only when that segment starts with "."; sorted git-repos-first then
    by name). A prefix ending in "/" lists that directory. Unreadable/missing → empty list, never an error."""
    expanded = os.path.expanduser(prefix + "/" if prefix.strip() == "~" else prefix)
    if not expanded or not os.path.isabs(expanded):
        return PathCompletion(prefix=prefix, entries=[])
    if expanded.endswith("/"):
        parent, frag = Path(expanded), ""
    else:
        parent, frag = Path(expanded).parent, Path(expanded).name
    entries: list[PathEntry] = []
    try:
        with os.scandir(parent) as it:
            for seen, e in enumerate(it):
                if seen >= COMPLETE_SCAN_MAX:  # a huge folder (node_modules, ~/Library/…): answer fast, not fully
                    break
                if not (frag.startswith(".") or not e.name.startswith(".")):
                    continue
                if frag and not e.name.lower().startswith(frag.lower()):
                    continue
                try:
                    if not e.is_dir():
                        continue
                except OSError:
                    continue
                full = Path(parent) / e.name
                entries.append(
                    PathEntry(name=e.name, path=str(full), display=_display(full), is_git=(full / ".git").exists())
                )
    except OSError:
        return PathCompletion(prefix=prefix, entries=[])
    entries.sort(key=lambda x: (not x.is_git, x.name.lower()))
    return PathCompletion(prefix=prefix, entries=entries[:limit])


class Hub:
    def __init__(
        self,
        home: Home,
        *,
        mode: HubMode = "ui",
        runtime_factory: RuntimeFactory | None = None,
        start_runtime: bool = True,
        only: set[str] | None = None,
        bus: EventBus | None = None,
        updater: SelfUpdater | None = None,
        background: bool = True,
        runtime_loops: bool | Collection[str] | None = None,
    ) -> None:
        #: False (tests): `start` runs no loop of its own and the default runtimes run none either
        self.background = background
        #: the loops of the default runtimes (`runtime.engine.LOOPS`): all or none with `background`, unless named here
        self.runtime_loops: bool | Collection[str] = background if runtime_loops is None else runtime_loops
        self.home = home
        self.mode = mode
        self.bus = bus or EventBus()
        self.start_runtime = start_runtime
        self.only = only
        self.runtime_factory = runtime_factory
        self.slots = RunSlots(self._total_slots)
        #: #398: the account's Claude usage limit, one for every repo (the agents share the account)
        self.usage_limit = UsageLimit()
        #: #1275: the first GitHub syncs after a start run two at a time
        self.first_sync_gate = FirstSyncGate()
        #: #1275: one calculation of the repo and attention lists for everyone who asks at the same time
        self._shared: SharedCalc[Any] = SharedCalc(self._io)
        self._contexts: dict[str, RepoContext] = {}
        self._states: dict[str, tuple[RepoState, str | None]] = {}
        self._lock = asyncio.Lock()
        self._health_task: asyncio.Task[None] | None = None
        self._profile_task: asyncio.Task[None] | None = None
        self._toggles_task: asyncio.Task[None] | None = None
        self._attention_task: asyncio.Task[None] | None = None
        #: the chat push of the latest attention list runs here, so a slow chat never delays the refresh (#780)
        self._chat_push_task: asyncio.Task[None] | None = None
        self._chat_push_next: AttentionList | None = None
        #: per-repo counts of the last list built; `GET /api/repos` serves these and never rebuilds (#1118)
        self._attn_counts: dict[str, int] | None = None
        self._repos_shown: str | None = None  # the repo list as last seen by the refresh: `repos` goes out on a change
        self._clock: Callable[[], float] = time.monotonic  # injectable: tests drive the debounce with a fake clock
        self._attention_last = float("-inf")  # when the loop last rebuilt
        self._attention_idle = 0.0
        self._own_repos = False  # True while the hub publishes the `repos` event of changed counts itself
        self._attention_dirty = False  # set by `_on_bus_event` from any thread
        self._attention_silent = False
        self._attention_sig: str | None = None  # signature of the last list the `attention` event announced
        self._started = False  # start() ran (and stop() did not): the hub opens every healthy repo
        self.agents_updated: dict[str, list[str]] = {}  # repo id -> agents refreshed at the last start (#1287)
        self._open_errors: dict[str, str] = {}  # repo id -> why opening it failed (retried by the health loop)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._kick: asyncio.Task[None] | None = None
        self._home_engine = home_engine(home)
        #: "Add repo" (#1019): the GitHub account (None = made on first use; tests set a fake) and the job runner
        self.github_account: Any = None
        self.add_jobs: Any = None
        self.add_jobs_loop: asyncio.AbstractEventLoop | None = None
        self.updater = updater or SelfUpdater(self)
        from .chat.manager import ChatManager  # chat.core imports this module

        self.chat = ChatManager(self)

    def _total_slots(self) -> int:
        return load_global_settings(self.home).max_concurrent_total

    # ---- registry rows -------------------------------------------------------------------------

    def _all_rows(self) -> list[RepoRow]:
        """Every registered repo, ignoring `only` (conflict checks, taken ids and ordering need all of them)."""
        with Session(self._home_engine) as s:
            return list(s.exec(select(RepoRow).order_by(col(RepoRow.position), col(RepoRow.added_at))).all())

    def _rows(self) -> list[RepoRow]:
        """The repos this hub manages (`only`-selected)."""
        return [r for r in self._all_rows() if self.only is None or r.id in self.only]

    def _row(self, repo_id: str) -> RepoRow:
        row = next((r for r in self._rows() if r.id == repo_id), None)
        if row is None:
            raise RepoNotFound(repo_id)
        return row

    @staticmethod
    def _probe(path: str) -> tuple[RepoState, str | None]:
        p = Path(path)
        if not p.is_dir():
            return "missing", f"{_display(p)} no longer exists"
        if not (p / ".git").exists():
            return "not_git", f"{_display(p)} is no longer a git repository"
        return "ok", None

    # ---- opening / closing ---------------------------------------------------------------------

    def _open(self, row: RepoRow) -> RepoContext:
        problem = old_layout_problem(row.path)  # before anything is created: mifal.db is written below
        if problem is not None:
            raise OldLayoutError(problem)
        project = load_project(row.path, home=self.home.root)
        engine = make_engine(project.db_path)
        create_tables(engine)
        try:
            from . import sandbox

            sandbox.migrate_sandbox_start(project, engine)  # once: `sandbox_start` of the prod settings -> sandbox `local`
        except Exception:  # noqa: BLE001 - never blocks opening a repo
            log.exception("sandbox migration failed for %s", row.path)
        ctx = RepoContext(
            id=row.id, name=row.name, project=project, engine=engine, workflows=WorkflowStore(project),
            bus=self.bus.scoped(row.id),
        )
        if self.start_runtime:
            if self.runtime_factory is not None:
                ctx.runtime = self.runtime_factory(ctx, self.slots, self.mode)
            else:
                from .runtime.engine import Runtime

                ctx.runtime = Runtime(
                    ctx.project, ctx.engine, ctx.bus, mode=self.mode, slots=self.slots, repo_id=ctx.id,
                    loops=self.runtime_loops,
                )
            if ctx.runtime is not None and hasattr(ctx.runtime, "usage_limit"):
                ctx.runtime.usage_limit = self.usage_limit  # type: ignore[union-attr]
            if ctx.runtime is not None and hasattr(ctx.runtime, "first_sync_gate"):
                ctx.runtime.first_sync_gate = self.first_sync_gate  # type: ignore[union-attr]
            if ctx.runtime is not None and hasattr(ctx.runtime, "lab_peers"):  # #1386: the Lab's gate asks every open repo
                ctx.runtime.lab_peers = lambda: [c.runtime for c in list(self._contexts.values()) if c.runtime is not None]  # type: ignore[union-attr]
            if ctx.runtime is not None and hasattr(ctx.runtime, "manager_attention"):  # the board manager reads the list
                ctx.runtime.manager_attention = lambda: self._manager_attention(ctx, row)  # type: ignore[union-attr]
            if ctx.runtime is not None and hasattr(ctx.runtime, "manager_ctx"):  # the manager's actions run in it
                ctx.runtime.manager_ctx = lambda: ctx  # type: ignore[union-attr]
            if ctx.runtime is not None:  # a closed issue usually means a merged PR: look for a self-update
                ctx.runtime.on_issue_closed = lambda: self.updater.issue_closed(ctx.project.root)  # type: ignore[attr-defined]
                ctx.runtime.on_verify_event = lambda event, record: self.chat.notify_verify(ctx.id, event, record)  # type: ignore[attr-defined]
        return ctx

    def _manager_attention(self, ctx: RepoContext, row: RepoRow) -> list[Any]:
        """The repo's attention items, for the board manager (docs/manager.md)."""
        from .settings import load_repo_settings

        try:
            github = load_repo_settings(ctx.project).repo or row.github
        except Exception:  # noqa: BLE001 - same fallback as `attention.build`
            github = row.github
        return attention_mod.build_repo(self, ctx, row.name, github, raw=True)

    async def _activate(self, row: RepoRow) -> RepoContext | None:
        """Open the repo, register the context and start its runtime. Neither a repo that cannot be opened (a broken
        `.mifal/config.yaml`, an unreadable DB) nor a failing runtime ever blocks the hub: the former is reported as
        the repo's state and retried by the health loop."""
        try:
            ctx = self._open(row)
        except OldLayoutError as exc:
            if self._open_errors.get(row.id) != str(exc):
                log.warning("repo %s: %s", row.id, exc, extra={"repo": row.id})
            self._open_errors[row.id] = str(exc)
            return None
        except Exception as exc:
            log.exception("repo %s could not be opened", row.id, extra={"repo": row.id})
            self._open_errors[row.id] = f"{_display(row.path)} could not be opened: {exc}"
            return None
        self._open_errors.pop(row.id, None)
        self._contexts[row.id] = ctx
        self._states[row.id] = ("ok", None)
        if ctx.runtime is not None:
            try:  # #940: a built-in agent added after the repo was set up reaches it (write-if-absent)
                for name in await self._io(write_missing_seed_agents, ctx.project):
                    log.info("repo %s: wrote the built-in agent %s", row.id, name, extra={"repo": row.id})
            except Exception:  # a failed write never keeps the runtime from starting
                log.exception("repo %s: could not write the missing built-in agents", row.id, extra={"repo": row.id})
            await self._refresh_agents(row, ctx)
            await self._migrate_phase6(ctx)
            try:
                await ctx.runtime.start()
            except Exception:
                log.exception("runtime of repo %s failed to start", row.id, extra={"repo": row.id})
        return ctx

    async def _refresh_agents(self, row: RepoRow, ctx: RepoContext) -> None:
        """#1287: an unedited earlier built-in agent file is replaced by the current one before the runtime starts. The
        owner sees one notice per repo and start (`agents_updated`); a failure is logged and never blocks the start."""
        self.agents_updated.pop(row.id, None)
        try:
            files = await self._io(refreshed_seed_agent_names, ctx.project)
        except Exception:
            log.exception("repo %s: could not refresh the built-in agents", row.id, extra={"repo": row.id})
            return
        if not files:
            return
        from .agents import get_agent

        for f in files:
            log.info("repo %s: replaced the unedited built-in agent %s with the current version", row.id, f, extra={"repo": row.id})
        names = []
        for f in files:
            try:
                detail = get_agent(ctx.project, f)
            except Exception:  # the name is only for the message
                detail = None
            names.append(detail.name if detail is not None else f)
        self.agents_updated[row.id] = names

    async def _migrate_phase6(self, ctx: RepoContext) -> None:
        """Phase 6 (docs/repo-knowledge.md §3): idempotent profile/check/workflow migration at every runtime start."""
        from . import profile as profile_mod

        try:
            changes = await asyncio.to_thread(profile_mod.migrate_phase6, ctx.project, ctx.workflows, ctx.engine)
            changes = [*(changes or []), *await asyncio.to_thread(profile_mod.migrate_ci_node, ctx.project, ctx.workflows)]
            changes = [*changes, *await asyncio.to_thread(profile_mod.migrate_contract_node, ctx.project, ctx.workflows)]
            changes = [*changes, *await asyncio.to_thread(profile_mod.migrate_net_nodes, ctx.project, ctx.workflows)]
            changes = [*changes, *await asyncio.to_thread(profile_mod.migrate_manager, ctx.project)]
            changes = [*changes, *await asyncio.to_thread(profile_mod.migrate_check_parts, ctx.project)]
        except Exception:  # a failed migration must never keep the runtime from starting
            log.exception("repo %s: phase 6 migration failed", ctx.id, extra={"repo": ctx.id})
            return
        for change in changes or []:
            log.info("repo %s: %s", ctx.id, change, extra={"repo": ctx.id})

    @staticmethod
    def _brain_pending(ctx: RepoContext, repo: str | None) -> int:
        """What the Knowledge page offers for review: the brain's pending notes under this repo's folder plus the raw
        entries the librarian has not compiled yet (the nav badge; same as `BrainView.raw_waiting`)."""
        from . import brain
        from .settings import load_settings

        if not repo:
            return 0
        vault = brain.Vault(brain.brain_dir(load_settings(ctx.project).brain_dir))
        if not (vault.path / ".git").exists():
            return 0
        return sum(vault.counts(repo))

    async def _profile_loop(self) -> None:
        """Every REVERIFY_INTERVAL_S, per repo this process owns: fetch the base branch, refresh the cached stale
        flag and let the runtime re-verify when the setup files changed."""
        await asyncio.sleep(REVERIFY_FIRST_S)
        while True:
            for ctx in self.contexts():
                try:
                    await self._check_profile(ctx)
                except Exception:
                    log.exception("repo %s: profile check failed", ctx.id, extra={"repo": ctx.id})
            await asyncio.sleep(REVERIFY_INTERVAL_S)

    async def _toggles_loop(self) -> None:
        """Every TOGGLES_INTERVAL_S: update the "this machine" testers entry of every service with a prod."""
        await asyncio.sleep(TOGGLES_FIRST_S)
        while True:
            try:
                await toggles_mod.refresh_all_machine_ips(self)
            except Exception:
                log.exception("toggles machine-IP refresh failed")
            try:
                await toggles_setup.check_all(self)
            except Exception:
                log.exception("toggle setup check failed")
            await asyncio.sleep(TOGGLES_INTERVAL_S)

    async def refresh_machine_ip(self, repo_id: str) -> str | None:
        """Update one service's "this machine" testers entry now. None: no prod config or the service is unreachable.
        The hourly job and the first toggles list use it; the verify stage does not call it yet."""
        ctx = self.get(repo_id)
        return await asyncio.to_thread(toggles_mod.refresh_machine_ip, ctx)

    async def _check_profile(self, ctx: RepoContext) -> None:
        runtime = ctx.runtime
        if runtime is None or not getattr(runtime, "is_owner", False):
            return
        ports = runtime.ports
        if ports.git is None:
            return
        git = ports.git
        base = await asyncio.to_thread(base_branch_of, ctx.project, ports.github)
        lock = getattr(runtime, "git_lock", None)
        named = getattr(runtime, "git", None)
        try:
            if isinstance(lock, asyncio.Lock):  # a run may be fetching or adding a worktree right now
                async with (named("fetching the base after a profile refresh") if callable(named) else lock):
                    await asyncio.to_thread(git.fetch, base)
            else:
                await asyncio.to_thread(git.fetch, base)
        except Exception as exc:  # offline / no remote: the stale flag keeps its last value
            log.info("repo %s: could not fetch %s: %s", ctx.id, base, exc, extra={"repo": ctx.id})
            return
        await asyncio.to_thread(refresh_staleness, ctx.extra, ctx.project, git, ports.github, force=True)
        ctx.bus.profile()
        reverify = getattr(runtime, "maybe_reverify", None)
        if reverify is not None:
            await reverify(git_fetched=True)
        upkeep = getattr(runtime, "maybe_brain", None)
        if upkeep is not None:
            await upkeep()

    async def _close(self, repo_id: str) -> None:
        ctx = self._contexts.pop(repo_id, None)
        self.agents_updated.pop(repo_id, None)
        if ctx is None:
            return
        if ctx.runtime is not None:
            try:
                await ctx.runtime.stop()
            except Exception:
                log.exception("runtime of repo %s failed to stop", repo_id, extra={"repo": repo_id})
        ctx.engine.dispose()
        self.slots.forget(repo_id)

    # ---- lifecycle -----------------------------------------------------------------------------

    async def _io(self, fn: Callable[..., T], *args: object) -> T:
        """Run blocking `fn(*args)` on the hub's own threads (never queued behind runtime work)."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=HUB_WORKERS, thread_name_prefix="mifal-hub")
        return await asyncio.get_running_loop().run_in_executor(self._pool, functools.partial(fn, *args))

    async def _migrate_brain(self) -> None:
        """Once per vault (docs/brain.md "Generated files"): rebuild the index and the hub lists, split the log per
        repo. Best effort: a failure is logged and retried at the next start."""
        from . import brain, brain_gen

        def run() -> None:
            vault = brain.Vault(brain.brain_dir(load_global_settings(self.home).brain_dir, self.home.root))
            if brain_gen.migrate(vault):
                log.info("brain: rebuilt the generated index and hub lists and split the log per repo")

        try:
            await asyncio.to_thread(run)
        except Exception:  # noqa: BLE001 - never block the start
            log.exception("brain migration failed")

    async def _clean_lab_copies(self) -> None:
        """#1387: remove the clean copies a crash left in the temp folder (only the Lab's own, marked ones), while the Lab
        toggle is on. Best effort: a failure is logged and never blocks the start."""
        from . import lab, lab_copy, lab_files

        try:
            if not await asyncio.to_thread(lab.enabled, self.home.root):
                return
            removed = await asyncio.to_thread(lab_copy.clean_up)
            if removed:
                log.info("lab: removed %d left-over copies", len(removed))
            roots = [Path(row.path) / ".mifal" / "runtime" for row in self._rows()]  # #1463: staging folders of collected results
            staged = [p for root in roots for p in await asyncio.to_thread(lab_files.clean_incoming, root)]
            if staged:
                log.info("lab: removed %d left-over staging folders", len(staged))
        except Exception:  # noqa: BLE001 - never block the start
            log.exception("clean-up of the Lab's copies failed")

    async def start(self) -> None:
        """Open every registered (and `only`-selected) repo that is ok, start its runtime; start the health loop."""
        self._loop = asyncio.get_running_loop()
        self.first_sync_gate.begin()
        await self._migrate_brain()
        await self._clean_lab_copies()
        if self._loop not in _sized_loops:
            executor = ThreadPoolExecutor(max_workers=IO_WORKERS, thread_name_prefix="mifal-io")
            self._loop.set_default_executor(executor)
            _sized_loops[self._loop] = executor
        try:
            async with self._lock:
                self._started = True
                for row in self._rows():
                    state = self._probe(row.path)
                    self._states[row.id] = state
                    if state[0] == "ok" and row.id not in self._contexts:  # `add` before `start` already opened it
                        await self._activate(row)
        finally:  # a failing activation must not keep the "first syncs done" line from ever being logged
            self.first_sync_gate.seal()
        if self.background:
            if self._health_task is None:
                self._health_task = asyncio.create_task(self._health_loop(), name="mifal-hub-health")
            if self._profile_task is None:
                self._profile_task = asyncio.create_task(self._profile_loop(), name="mifal-hub-profile")
            if self._toggles_task is None:
                self._toggles_task = asyncio.create_task(self._toggles_loop(), name="mifal-hub-toggles")
            if self._attention_task is None:
                self._attention_task = asyncio.create_task(self._attention_loop(), name="mifal-hub-attention")
        if (self.home.root / "add-jobs").is_dir():  # a job a stopped server left running is resumable (#1019)
            from .add_repo import jobs_of

            await asyncio.to_thread(jobs_of(self, self._loop).recover)
        self.bus.repos()
        await self.updater.finish_restart()
        if self.background:
            self.updater.start()
        if self.mode == "ui":
            await self.chat.reload()

    def attention(self, repo: str | None = None) -> AttentionList:
        """What waits for the owner (docs/attention.md). Local state only: no GitHub call."""
        return attention_mod.build(self, repo)

    async def attention_shared(self, repo: str | None = None) -> AttentionList:
        """`attention` for a request: calculated once for everyone who asks at the same time (#1275)."""
        return await self._shared.get(f"attention:{repo or ''}", lambda: attention_mod.build(self, repo))

    async def summaries_shared(self) -> RepoList:
        """`summaries` for a request: calculated once for everyone who asks at the same time (#1275)."""
        return await self._shared.get("repos", self.summaries)

    async def refresh_attention(self, silent: bool = False) -> bool:
        """Rebuild the list and publish `attention` when it differs from the last one announced."""
        try:
            lst = await self.attention_shared()
        except Exception:
            log.exception("could not build the attention list")
            return False
        if self.mode == "ui":  # every pass, not only a changed one: failed sends are retried and switches re-read
            self._push_to_chat(lst)
        by_repo = dict(lst.counts.by_repo)
        self._attn_counts = by_repo
        try:  # the list shows more than the counts (live runs, column counts, runtime): publish on any change
            shown = (await self.summaries_shared()).model_dump_json(exclude={"last_repo"})
        except Exception:
            log.exception("could not build the repo list")
            shown = None
        previous, self._repos_shown = self._repos_shown, shown
        if previous is not None and previous != shown:
            self._own_repos = True  # synchronous listeners: `_on_bus_event` skips this one, it is no new change
            try:
                self.bus.repos()  # the repos list is refetched; it serves these counts
            finally:
                self._own_repos = False
        sig = attention_mod.signature(lst)
        if sig == self._attention_sig:
            return False
        first = silent or self._attention_sig is None
        self._attention_sig = sig
        if not first:
            self.bus.attention()
        return not first

    def _push_to_chat(self, lst: AttentionList) -> None:
        """Send `lst` to the chats in a background task (a send can take 15 s). One push runs at a time; a list that
        arrives meanwhile waits and replaces any older one waiting."""
        self._chat_push_next = lst
        if self._chat_push_task is not None and not self._chat_push_task.done():
            return
        self._chat_push_task = asyncio.create_task(self._chat_push_loop(), name="mifal-hub-chat-push")

    async def flush_chat_push(self) -> None:
        """Wait until the chat push in flight (and the list waiting behind it) is done."""
        task = self._chat_push_task
        if task is not None and not task.done():
            await asyncio.gather(task, return_exceptions=True)

    async def _chat_push_loop(self) -> None:
        while self._chat_push_next is not None:
            lst, self._chat_push_next = self._chat_push_next, None
            try:
                await self.chat.on_attention(lst)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("could not push the attention list to the chats")

    def _on_bus_event(self, event: dict[str, Any]) -> None:
        """Runs on whichever thread publishes: only marks the list as possibly changed (it wakes no loop)."""
        kind = event.get("type")
        if kind == "repos" and self._own_repos:
            return
        if kind in ATTENTION_EVENTS and not event.get("light"):
            self._attention_dirty = True
            if kind == "repos":
                self._attention_silent = True  # clients refetch on `repos` anyway: a new baseline

    async def _attention_loop(self) -> None:
        """Rebuild after the events that can change the list (a burst is one rebuild); a slow tick catches changes
        that publish none (the brain, the release log)."""
        self.bus.listen(self._on_bus_event)
        try:
            await self.refresh_attention(silent=True)  # the baseline: the first change after start is announced
            self._attention_last = self._clock()
            while True:
                await asyncio.sleep(ATTENTION_POLL_S)
                await self._attention_tick(ATTENTION_POLL_S)
        finally:
            self.bus.unlisten(self._on_bus_event)

    async def _attention_tick(self, elapsed: float) -> bool:
        """One look at the flag set by the events: rebuild when it is set (or the slow tick came), at most once per
        `ATTENTION_MIN_S`; a burst inside the window is rebuilt when the window ends."""
        self._attention_idle += elapsed
        if not self._attention_dirty and self._attention_idle < ATTENTION_TICK_S:
            return False
        if self._clock() - self._attention_last < ATTENTION_MIN_S:
            return False
        silent = self._attention_silent
        self._attention_dirty = self._attention_silent = False
        self._attention_idle = 0.0
        self._attention_last = self._clock()
        await self.refresh_attention(silent)
        return True

    async def _health_loop(self) -> None:
        while True:
            await asyncio.sleep(HEALTH_INTERVAL_S)
            try:
                await self.check_health()
            except Exception:
                log.exception("repo health check failed")

    def release_threads(self) -> None:
        """Join the hub's own I/O threads. For a short-lived hub (a CLI command) that never ran `start`/`stop`."""
        if self._pool is not None:
            self._pool.shutdown(wait=True)
            self._pool = None

    async def drain_workers(self, since: float | None = None) -> None:
        """After `stop`: wait (at most `shutdown.LIMIT_S`) for the busy threads of the loop's default executor, so
        `asyncio.run` does not wait for them without a limit. A fresh, empty executor takes its place (#1365)."""
        loop = asyncio.get_running_loop()
        old = _sized_loops.pop(loop, None)
        if old is None:
            return
        loop.set_default_executor(ThreadPoolExecutor(max_workers=IO_WORKERS, thread_name_prefix="mifal-io"))
        await shutdown.drain(old, since=since)

    async def stop(self) -> None:
        """Stop every runtime (runs become `interrupted` and resume next start) and dispose per-repo engines."""
        self._started = False
        await self.updater.stop()
        await self.chat.stop()
        if self.add_jobs is not None:
            await asyncio.to_thread(self.add_jobs.stop)
        for task in (self._health_task, self._profile_task, self._toggles_task, self._attention_task, self._kick,
                     self._chat_push_task):
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self._health_task = self._profile_task = self._toggles_task = self._attention_task = self._kick = None
        self._chat_push_task = self._chat_push_next = None
        async with self._lock:
            self._started = False
            for repo_id in list(self._contexts):
                await self._close(repo_id)
        if self._pool is not None:
            self._pool.shutdown(wait=False)
            self._pool = None

    async def check_health(self) -> None:
        """Mark vanished repos missing (stop runtime, drop context) and revive ones whose path is back."""
        changed = False
        async with self._lock:
            rows = self._rows()
            by_id = {r.id: r for r in rows}
            # the registry can change under a running server (`mifal repo remove/rename` in another process):
            # close contexts whose row is gone or now points elsewhere, so a repo never runs twice
            for repo_id, ctx in list(self._contexts.items()):
                row = by_id.get(repo_id)
                root = ctx.project.root.resolve()
                if row is None:  # renamed elsewhere (same folder, new id): keep it running under the new id
                    row = next(
                        (r for r in rows if r.id not in self._contexts and Path(r.path).resolve() == root), None
                    )
                    if row is not None:
                        self._rekey(repo_id, row.id)
                        changed = True
                if row is None or Path(row.path).resolve() != root:
                    await self._close(repo_id)
                    changed = True
                elif row.name != ctx.name:
                    ctx.name = row.name
                    changed = True
            for row in rows:
                before = (self._states.get(row.id), row.id in self._contexts, self._open_errors.get(row.id))
                state = self._probe(row.path)
                self._states[row.id] = state
                if state[0] == "ok" and row.id not in self._contexts:
                    await self._activate(row)
                elif state[0] != "ok" and row.id in self._contexts:
                    await self._close(row.id)
                if state[0] != "ok":
                    self._open_errors.pop(row.id, None)
                if before != (state, row.id in self._contexts, self._open_errors.get(row.id)):
                    changed = True
            for gone in set(self._states) - {r.id for r in rows}:
                self._states.pop(gone, None)
                self._open_errors.pop(gone, None)
        if changed:
            self.bus.repos()

    # ---- lookup --------------------------------------------------------------------------------

    def ids(self) -> list[str]:
        """Registered ids in `position` order (healthy or not)."""
        return [r.id for r in self._rows()]

    def get(self, repo_id: str) -> RepoContext:
        """The open context; RepoNotFound / RepoUnavailable otherwise."""
        ctx = self._contexts.get(repo_id)
        if ctx is not None:
            state, detail = self._probe(str(ctx.project.root))  # two stats: the folder may vanish between ticks
            if state == "ok":
                return ctx
            self.request_health_check()  # close it now (stop its runtime) instead of on the next tick
            raise RepoUnavailable(repo_id, detail or f"{_display(ctx.project.root)} is unavailable")
        row = self._row(repo_id)
        state, detail = self._state_of(row)
        if state == "ok" and self._started:
            self.request_health_check()  # the folder is back (or was relocated): reopen it now, not in 30 s
            detail = f"{_display(row.path)} is being reopened; try again in a moment"
        raise RepoUnavailable(repo_id, detail or f"{_display(row.path)} is unavailable")

    def request_health_check(self) -> None:
        """Run `check_health` soon on the hub's loop (callable from any thread; coalesced)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def go() -> None:
            if self._started and (self._kick is None or self._kick.done()):
                self._kick = loop.create_task(self.check_health(), name="mifal-hub-health-now")

        try:
            loop.call_soon_threadsafe(go)
        except RuntimeError:  # loop closed meanwhile
            pass

    def contexts(self) -> list[RepoContext]:
        """Open contexts in `position` order."""
        return [self._contexts[i] for i in self.ids() if i in self._contexts]

    def state(self, repo_id: str) -> tuple[RepoState, str | None]:
        return self._state_of(self._row(repo_id))

    def _state_of(self, row: RepoRow) -> tuple[RepoState, str | None]:
        """From a row already read (no second registry lookup: a concurrent rename/remove must not make a read
        of the list fail)."""
        state = self._probe(row.path)  # always live: cheap, and valid on a hub that was never started
        error = self._open_errors.get(row.id)
        if state[0] == "ok" and error is not None and row.id not in self._contexts:
            return "missing", error
        return state

    def _counts(self, ctx: RepoContext) -> tuple[RepoCounts, list[WorkflowCounts]]:
        """Per active workflow (claimed issues + its backlog) and the repo sum (+ the unclaimed backlog once)."""
        active: list[tuple[WorkflowMeta, str]] = []  # (meta, trigger label), oldest first
        for meta in sorted(ctx.workflows.list(), key=lambda m: (m.created_at, m.id)):
            if meta.active_version is None:
                continue
            try:
                version = ctx.workflows.active(meta.id)
            except WorkflowNotFound:  # deleted while we counted
                continue
            active.append((meta, trigger_label(version.graph if version else None)))
        with Session(ctx.engine) as s:
            issues = list(
                s.exec(
                    select(IssueRow.number, IssueRow.state, IssueRow.labels_json, IssueRow.workflow_id, IssueRow.author)
                ).all()
            )
            run_rows = s.exec(
                select(
                    RunRow.issue_number, RunRow.seq, RunRow.status, RunRow.pr_number, RunRow.workflow_id,
                    RunRow.started_at, RunRow.risk_json, RunRow.risk_diff_json, RunRow.wait_reason,
                ).where(
                    col(RunRow.issue_number).is_not(None), RunRow.kind != "verify"  # after the merge: not a task state
                )
            ).all()
        # latest run per (issue, workflow); like the board, a claimed issue only counts runs of its own workflow
        # (or pre-workflow runs, workflow None): a run from before it was moved here is not this board's history
        latest_by: dict[tuple[int, str | None], tuple[int, str, int | None, str | None]] = {}
        for number, seq, status, pr, wid, started_at, risk_json, risk_diff_json, wait_reason in run_rows:
            if number is None:
                continue
            key = (number, wid)
            if is_review_run(status, started_at, wait_reason):  # the board's Review column rule (waiting or continuing)
                status = "waiting"
            if key not in latest_by or seq > latest_by[key][0]:
                latest_by[key] = (seq, status, pr, risk_json, risk_diff_json, wait_reason)

        def latest_of(number: int, claim: str) -> tuple[int, str, int | None, str | None] | None:
            runs = [r for r in (latest_by.get((number, claim)), latest_by.get((number, None))) if r is not None]
            return max(runs, key=lambda r: r[0]) if runs else None
        per = {
            m.id: WorkflowCounts(workflow=m.id, name=m.name, type=m.type, active_version=m.active_version)
            for m, _ in active
        }
        triggers = {m.id: t for m, t in active}
        filters = {m.id: set(m.filter_labels) for m, _ in active}
        backlog_all = {m.id: m.backlog == "all" for m, _ in active}
        claimed_backlog = dict.fromkeys(per, 0)
        merge_view = attention_mod.MergeView(ctx)  # read once per repo, not per issue
        for number, state, labels_json, claim, author in issues:
            try:
                labels = json.loads(labels_json)
            except ValueError:
                labels = []
            if claim is None or claim not in per:
                if claim is None and state == "open":
                    for wid, c in per.items():
                        if backlog_all[wid] and filters[wid] <= set(labels):  # `backlog: all` boards list it too
                            c.backlog += 1
                continue
            c = per[claim]
            run = latest_of(number, claim)
            if state == "closed" and run is None:
                continue
            facts: dict[str, Any] = dict(  # a closed issue is counted by its run like an open one (closed_is_final)
                issue_state=state, run_status=run[1] if run else None, pr_number=run[2] if run else None,
                trigger=triggers[claim] in labels, closed_is_final=False, wait_reason=run[5] if run else None,
            )
            ticket = ticket_state(**facts)
            if ticket == "needs_review":  # a succeeded run with an open PR: the merge view says which bucket
                bucket = attention_mod.classify_open_pr(merge_view, number, run[0], run[2], run[3], author, claim, run[4])
                ticket = ticket_state(**facts, merge=bucket)
            if ticket == "waiting_owner":
                c.review += 1
            elif ticket in ("ready", "waiting_slot"):
                c.ready += 1
            elif ticket == "running":
                c.running += 1
            elif ticket in ("needs_review", "merging", "merge_failed"):
                setattr(c, ticket, getattr(c, ticket) + 1)
                c.in_review += 1
            elif ticket == "merged":
                c.done += 1
            elif is_failed_ticket(ticket):
                c.failed += 1
            else:  # backlog: an open issue with no run
                c.backlog += 1
                claimed_backlog[claim] += 1
        total = RepoCounts(backlog=sum(claimed_backlog.values()))
        for c in per.values():
            total.ready += c.ready
            total.running += c.running
            total.failed += c.failed
            total.in_review += c.in_review
            total.needs_review += c.needs_review
            total.merging += c.merging
            total.merge_failed += c.merge_failed
            total.review += c.review
            total.done += c.done
        return total, list(per.values())

    def _live(self, ctx: RepoContext) -> list[RunSummary]:
        from .runtime.runindex import summarize

        records = [r for r in RunIndex(ctx.project, ctx.engine).active() if is_queued_or_running(r.status)]
        records.sort(key=lambda r: (r.created_at, r.seq), reverse=True)
        return [summarize(r) for r in records[:5]]

    def _summary(self, row: RepoRow, attention_by_repo: dict[str, int] | None = None) -> RepoSummary:
        state, detail = self._state_of(row)
        out = RepoSummary(
            id=row.id, name=row.name, path=row.path, github=row.github, position=row.position,
            added_at=iso(row.added_at), state=state, state_detail=detail,
        )
        ctx = self._contexts.get(row.id)
        if ctx is None or state != "ok":
            return out
        try:  # never fail the list: the repo may be closed, renamed or removed while we read it
            out.github = load_repo_settings(ctx.project).repo or row.github
            out.counts, out.workflows = self._counts(ctx)
            out.live = self._live(ctx)
            out.knowledge_pending = self._brain_pending(ctx, out.github)
            if attention_by_repo is None:
                attention_by_repo = attention_mod.build(self, row.id).counts.by_repo
            out.attention = attention_by_repo.get(row.id, 0)
        except Exception:
            log.exception("could not summarize repo %s", row.id, extra={"repo": row.id})
        if ctx.runtime is not None:
            try:
                out.runtime = ctx.runtime.status()
            except Exception:
                log.exception("could not read the runtime status of repo %s", row.id, extra={"repo": row.id})
            # what the engine actually talks to (e.g. the fake GitHub of `dev.sh --fake`, whose origin is a path)
            out.github = out.github or (out.runtime.repo if out.runtime else None)
        return out

    def summary(self, repo_id: str) -> RepoSummary:
        return self._summary(self._row(repo_id))

    def _attention_counts(self) -> dict[str, int]:
        """Per-repo attention counts for the repos list. A running server serves the last counts the background loop
        built (`refresh_attention`) and builds them on the request only the first time, before any pass ran (#1118).
        A hub without background loops (CLI, tests) builds fresh ones every time."""
        if self.background and self._attn_counts is not None:
            return self._attn_counts
        counts = attention_mod.build(self).counts.by_repo
        if self.background:
            self._attn_counts = counts
        return counts

    def summaries(self) -> RepoList:
        rows = self._rows()
        last = get_last_repo(self.home)
        try:  # one pass for every repo: the list stays cheap
            by_repo = self._attention_counts()
        except Exception:
            log.exception("could not build the attention list")
            by_repo = {}
        return RepoList(
            repos=[self._summary(r, by_repo) for r in rows],
            last_repo=last if last in {r.id for r in rows} else None,
            running_total=self.slots.running(),
            max_concurrent_total=self.slots.total(),
        )

    # ---- registry ------------------------------------------------------------------------------

    def _publish(self) -> None:
        self.bus.repos()

    async def _validate_add(self, req: AddRepoRequest, rows: list[RepoRow]) -> tuple[PathInspection, str]:
        insp = await self._io(_inspect, req.path, rows)
        if insp.conflict is not None:
            raise RepoConflictError(insp.conflict.kind, insp.error or "already added", insp.conflict.repo_id)
        if insp.error:
            raise RepoInvalid(insp.error)
        repo_id = req.id or insp.suggested_id or "repo"
        if repo_id in {r.id for r in rows}:
            raise RepoConflictError("id", f"The id '{repo_id}' is already used", repo_id)
        return insp, repo_id

    async def check_add(self, req: AddRepoRequest) -> tuple[PathInspection, str]:
        """What `add` checks first, with no side effect (`mifal repo add --dry-run`): the inspection and the id it would
        get. Raises what `add` raises."""
        async with self._lock:
            return await self._validate_add(req, self._all_rows())

    async def add(self, req: AddRepoRequest) -> AddRepoResult:
        """Validate (git top level, no path/github duplicate), seed `.mifal/`, migrate a phase-2 install, register,
        open + start the runtime, optionally start the explorer. Publishes `repos`."""
        async with self._lock:
            rows = self._all_rows()
            insp, repo_id = await self._validate_add(req, rows)
            path = Path(insp.path)
            try:
                project = load_project(path, home=self.home.root)
            except yaml.YAMLError as exc:
                raise RepoInvalid(f"{_display(path / '.mifal' / 'config.yaml')} is not valid YAML: {exc}") from exc
            problem = await self._io(old_layout_problem, path)
            if problem is not None:
                raise RepoInvalid(problem)
            notes: list[str] = await self._io(seed_repo, project)
            row = RepoRow(
                id=repo_id, name=req.name or insp.suggested_name or repo_id, path=str(path), github=insp.github,
                position=max((r.position for r in rows), default=-1) + 1, added_at=utcnow(),
            )
            with Session(self._home_engine) as s:
                s.add(row)
                s.commit()
                s.refresh(row)
            if self.only is not None:  # a repo added through this hub is always opened
                self.only = {*self.only, repo_id}
            ctx = await self._activate(row)
            explore_run: RunSummary | None = None
            if ctx is not None and await self._io(self._activate_default, ctx):
                notes.append(f"Activated the '{DEFAULT_WORKFLOW}' workflow")
            if ctx is None:
                notes.append(self._open_errors.get(repo_id, "The repo could not be opened"))
            elif req.explore:
                if ctx.runtime is None:
                    notes.append("Skipped the explorer run (the runtime is disabled)")
                else:
                    try:
                        explore_run = await ctx.runtime.start_explore()
                    except Exception as exc:
                        log.exception("explorer of repo %s failed to start", repo_id, extra={"repo": repo_id})
                        notes.append(f"Could not start the explorer run: {exc}")
        self._publish()
        return AddRepoResult(repo=self.summary(repo_id), explore_run=explore_run, notes=notes)

    @staticmethod
    def _activate_default(ctx: RepoContext) -> bool:
        """A repo without an active workflow gets the seeded `default` v1 when it validates, so its board works right
        away. Never replaces a choice. Publishes `workflows` and `board` when it activates."""
        from . import graph
        from .workflows import VersionNotFound, WorkflowInvalid, WorkflowNotFound

        try:
            if any(m.active_version is not None for m in ctx.workflows.list()):
                return False
            version = ctx.workflows.version(DEFAULT_WORKFLOW, 1)
            issues = graph.validate_for_activation(ctx.project, ctx.engine, version.graph)
            if any(i.severity == "error" for i in issues):
                return False
            ctx.workflows.set_active(DEFAULT_WORKFLOW, 1)
        except (WorkflowNotFound, VersionNotFound, WorkflowInvalid):
            return False
        ctx.bus.workflows()
        ctx.bus.board(None)
        ctx.bus.runtime()  # `needs_setup: no_active_workflow` is gone
        return True

    async def update(self, repo_id: str, req: UpdateRepoRequest) -> RepoSummary:
        """Rename id / display name / relocate / reorder. Publishes `repos`."""
        async with self._lock:
            row = self._row(repo_id)
            rows = self._all_rows()
            new_id, new_path, new_github = row.id, row.path, row.github
            if req.id is not None and req.id != row.id:
                if not REPO_ID_RE.match(req.id):
                    raise RepoInvalid(f"'{req.id}' is not a valid repo id")
                if any(r.id == req.id for r in rows):
                    raise RepoConflictError("id", f"The id '{req.id}' is already used", req.id)
                new_id = req.id
            if req.path is not None:
                insp = await self._io(_inspect, req.path, rows, repo_id)
                if insp.path != row.path:
                    if insp.conflict is not None:
                        raise RepoConflictError(insp.conflict.kind, insp.error or "already added", insp.conflict.repo_id)
                    if insp.error:
                        raise RepoInvalid(insp.error)
                    if row.github and (insp.github or "").lower() != row.github.lower():
                        raise RepoInvalid(
                            f"{_display(insp.path)} has the GitHub remote {insp.github or 'none'}, expected {row.github}"
                        )
                    new_path, new_github = insp.path, row.github or insp.github
                    if not (Path(new_path) / ".mifal").exists():
                        await self._io(seed_repo, load_project(new_path, home=self.home.root))
            # a relocation reopens the repo; a pure rename re-keys the open context in place, so runs in flight
            # (real agent work) are not interrupted just because the URL slug changed
            reopen = new_path != row.path
            was_open = repo_id in self._contexts
            if reopen:
                await self._close(repo_id)
            with Session(self._home_engine) as s:
                if new_id != row.id:
                    s.exec(update(RepoRow).where(col(RepoRow.id) == row.id).values(id=new_id))  # type: ignore[call-overload]
                    s.commit()
                    if get_last_repo(self.home) == row.id:
                        _set_last_repo(self.home, new_id)
                    if self.only is not None and row.id in self.only:
                        self.only = (self.only - {row.id}) | {new_id}
                current = s.get(RepoRow, new_id)
                assert current is not None
                current.path, current.github = new_path, new_github
                if req.name is not None:
                    current.name = req.name
                s.add(current)
                s.commit()
                if req.position is not None:
                    order = [r for r in self._all_rows() if r.id != new_id]
                    mine = s.get(RepoRow, new_id)
                    assert mine is not None
                    order.insert(min(req.position, len(order)), mine)
                    for i, r in enumerate(order):
                        s.exec(update(RepoRow).where(col(RepoRow.id) == r.id).values(position=i))  # type: ignore[call-overload]
                    s.commit()
            if reopen:
                fresh = self._row(new_id)
                self._states.pop(repo_id, None)
                self._open_errors.pop(repo_id, None)
                state = self._probe(fresh.path)
                self._states[new_id] = state
                if (was_open or self._started) and state[0] == "ok":  # a relocated missing repo comes back now
                    await self._activate(fresh)
            else:
                if new_id != repo_id:
                    self._rekey(repo_id, new_id)
                if req.name is not None and new_id in self._contexts:
                    self._contexts[new_id].name = req.name
        self._publish()
        return self.summary(new_id)

    def _active_counts(self, row: RepoRow) -> tuple[int, int]:
        """(running, queued) of a repo, read from its index even when this hub has not opened it (the CLI)."""
        ctx = self._contexts.get(row.id)
        if ctx is not None:
            return RunIndex(ctx.project, ctx.engine).counts()
        if self._probe(row.path)[0] != "ok":
            return 0, 0
        try:
            project = load_project(row.path, home=self.home.root)
        except (OSError, yaml.YAMLError):
            return 0, 0  # cannot be opened, so no engine of ours runs it
        owner = read_lock(RuntimePaths(project))
        if owner is None or not lock_is_alive(owner) or not project.db_path.is_file():
            return 0, 0  # no live engine owns the repo, so nothing is running (stale rows recover on next start)
        engine = make_engine(project.db_path)
        try:
            create_tables(engine)
            return RunIndex(project, engine).counts()
        finally:
            engine.dispose()

    def _rekey(self, old: str, new: str) -> None:
        """Rename an open repo without restarting it: its bus tags events with the new id from now on, its runtime
        and slots move to the new key."""
        for d in (self._states, self._open_errors):
            if old in d:
                d[new] = d.pop(old)  # type: ignore[assignment]
        ctx = self._contexts.pop(old, None)
        if ctx is None:
            return
        ctx.id = new
        ctx.bus.repo_id = new  # the same ScopedBus object the runtime and its executors publish through
        runtime = ctx.runtime
        if runtime is not None and getattr(runtime, "repo_key", None) == old:
            runtime.repo_key = new  # type: ignore[union-attr]
        self.slots.rename(old, new)
        self._contexts[new] = ctx

    async def remove(self, repo_id: str) -> None:
        """Unregister (files untouched). RepoConflictError("runs_active") while runs are queued/running."""
        async with self._lock:
            row = self._row(repo_id)
            running, queued = await self._io(self._active_counts, row)
            if running or queued:
                raise RepoConflictError(
                    "runs_active", f"'{repo_id}' has {running + queued} queued or running runs", repo_id
                )
            await self._close(repo_id)
            self._states.pop(repo_id, None)
            with Session(self._home_engine) as s:
                s.exec(delete(RepoRow).where(col(RepoRow.id) == repo_id))  # type: ignore[call-overload]
                s.commit()
                for i, r in enumerate(self._all_rows()):  # keep positions contiguous (= list index)
                    if r.position != i:
                        s.exec(update(RepoRow).where(col(RepoRow.id) == r.id).values(position=i))  # type: ignore[call-overload]
                s.commit()
            if get_last_repo(self.home) == repo_id:
                _set_last_repo(self.home, None)
        self._publish()

    def set_last_repo(self, repo_id: str) -> None:
        self._row(repo_id)
        _set_last_repo(self.home, repo_id)


def type_usage(hub: Hub, type_id: str) -> list[TypeUsage]:
    """Every workflow of every registered repo (open or not) that has this type."""
    out: list[TypeUsage] = []
    for row in hub._all_rows():
        ctx = hub._contexts.get(row.id)
        try:
            if ctx is not None:
                metas = ctx.workflows.list()
            elif Path(row.path).is_dir():
                metas = WorkflowStore(load_project(row.path, home=hub.home.root)).list()
            else:
                continue
        except (OSError, yaml.YAMLError):
            continue
        out.extend(TypeUsage(repo=row.id, workflow=m.id) for m in metas if m.type == type_id)
    return out
