"""Baseline checks on the base commit, cached per commit (docs/repo-knowledge.md §7).

OWNER: S2. Contract stub: signatures and docstrings are binding.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from pydantic import BaseModel, Field

from ..config import Project
from ..schemas import CheckRunResult
from .paths import RuntimePaths
from .ports import Ports
from .redact import Redactor

KEEP_FILES = 20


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

    def __init__(self, project: Project, ports: Ports, paths: RuntimePaths, redactor: Redactor | None = None) -> None:
        self.project = project
        self.ports = ports
        self.paths = paths
        self.redactor = redactor or Redactor()
        self._lock = asyncio.Lock()

    @property
    def worktree(self) -> Path:
        return self.paths.root / "baseline" / "worktree"

    def cached(self, base_sha: str, check_path: str, script_hash: str) -> CheckRunResult | None:
        """The cached result when script hash and install fingerprint match, else None (never computes)."""
        raise NotImplementedError

    async def get(
        self, base_sha: str, check_path: str, script_hash: str, *, env: dict[str, str], timeout_s: int,
    ) -> CheckRunResult | None:
        """Cached result, or compute it (detached worktree at base_sha, install once per sha, run the script).
        None when unavailable (no git, worktree/install failure, timeout)."""
        raise NotImplementedError

    def prefetch(self, base_sha: str, check_paths: list[str], *, env: dict[str, str], timeout_s: int) -> None:
        """Compute missing entries in a background task (never raises, never blocks)."""
        raise NotImplementedError

    def seed(self, base_sha: str, check_path: str, script_hash: str, result: CheckRunResult) -> None:
        """Store a result computed elsewhere (explorer verify)."""
        raise NotImplementedError
