"""The hub: every registered repo in one process (docs/multirepo.md §4–5, §8).

SHARED CONTRACT. Signatures and semantics here are fixed; bodies marked `NotImplementedError` are filled in by
the phase-3 build. The API layer (`app.py`, `api/*`) and the CLI only talk to repos through this module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from sqlalchemy import Engine

from .config import Project
from .home import Home
from .runtime.bus import EventBus, ScopedBus
from .runtime.slots import RunSlots
from .schemas import (
    AddRepoRequest,
    AddRepoResult,
    PathCompletion,
    PathInspection,
    RepoList,
    RepoState,
    RepoSummary,
    UpdateRepoRequest,
)
from .store import FactoryStore

if TYPE_CHECKING:
    from .api.runtime_routes import RuntimeLike

HubMode = Literal["ui", "headless"]
HEALTH_INTERVAL_S = 30.0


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


class RepoInvalid(ValueError):
    """The path can't be a repo (HTTP 422): not a directory, not a git top level, …"""


@dataclass
class RepoContext:
    """An open, healthy repo."""

    id: str
    name: str
    project: Project  # project.home is the hub's home
    engine: Engine  # per-repo SQLite (<repo>/.mifal/mifal.db)
    store: FactoryStore
    bus: ScopedBus
    runtime: RuntimeLike | None = None  # None when the hub runs without runtimes (start_runtime=False)
    extra: dict[str, object] = field(default_factory=dict)


#: builds a repo's runtime; the default is `Runtime(project, engine, bus, mode=mode, slots=slots, repo_id=id)`
RuntimeFactory = Callable[[RepoContext, RunSlots, HubMode], "RuntimeLike"]


def suggest_repo_id(folder_name: str, taken: set[str]) -> str:
    """Slug of the folder name (REPO_ID_PATTERN, ≤40 chars, "repo" if empty), deduped with -2, -3, …"""
    raise NotImplementedError


def inspect_path(raw: str, hub: Hub | None = None) -> PathInspection:
    """`GET /api/fs/inspect`. Pure inspection (no writes). `hub` supplies conflicts and taken ids."""
    raise NotImplementedError


def complete_path(prefix: str, limit: int = 50) -> PathCompletion:
    """`GET /api/fs/complete`: directories matching `prefix` (`~` expanded; the last segment is a
    case-insensitive prefix filter; dot-dirs only when that segment starts with "."; sorted git-repos-first then
    by name). A prefix ending in "/" lists that directory. Unreadable/missing → empty list, never an error."""
    raise NotImplementedError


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
    ) -> None:
        self.home = home
        self.mode = mode
        self.bus = bus or EventBus()
        self.start_runtime = start_runtime
        self.only = only
        self.runtime_factory = runtime_factory
        self.slots = RunSlots(self._total_slots)
        self._contexts: dict[str, RepoContext] = {}
        raise NotImplementedError  # (build continues the constructor)

    def _total_slots(self) -> int:
        raise NotImplementedError

    # ---- lifecycle -----------------------------------------------------------------------------

    async def start(self) -> None:
        """Open every registered (and `only`-selected) repo that is ok, start its runtime; start the health loop."""
        raise NotImplementedError

    async def stop(self) -> None:
        """Stop every runtime (runs become `interrupted` and resume next start) and dispose per-repo engines."""
        raise NotImplementedError

    async def check_health(self) -> None:
        """Mark vanished repos missing (stop runtime, drop context) and revive ones whose path is back."""
        raise NotImplementedError

    # ---- lookup --------------------------------------------------------------------------------

    def ids(self) -> list[str]:
        """Registered ids in `position` order (healthy or not)."""
        raise NotImplementedError

    def get(self, repo_id: str) -> RepoContext:
        """The open context; RepoNotFound / RepoUnavailable otherwise."""
        raise NotImplementedError

    def contexts(self) -> list[RepoContext]:
        """Open contexts in `position` order."""
        raise NotImplementedError

    def state(self, repo_id: str) -> tuple[RepoState, str | None]:
        raise NotImplementedError

    def summary(self, repo_id: str) -> RepoSummary:
        raise NotImplementedError

    def summaries(self) -> RepoList:
        raise NotImplementedError

    # ---- registry ------------------------------------------------------------------------------

    async def add(self, req: AddRepoRequest) -> AddRepoResult:
        """Validate (git top level, no path/github duplicate), seed `.mifal/`, migrate a phase-2 install, register,
        open + start the runtime, optionally start the explorer. Publishes `repos`."""
        raise NotImplementedError

    async def update(self, repo_id: str, req: UpdateRepoRequest) -> RepoSummary:
        """Rename id / display name / relocate / reorder. Publishes `repos`."""
        raise NotImplementedError

    async def remove(self, repo_id: str) -> None:
        """Unregister (files untouched). RepoConflictError("runs_active") while runs are queued/running."""
        raise NotImplementedError

    def set_last_repo(self, repo_id: str) -> None:
        raise NotImplementedError
