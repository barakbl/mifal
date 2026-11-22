"""Repo profile: how a repo installs and runs its checks, verified on the base commit (docs/repo-knowledge.md §1, §3).

OWNER: S2. This file is a contract stub: signatures and docstrings are binding, bodies are to be written.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sqlmodel import Session

from .config import Project
from .db import Check
from .schemas import CheckKind, CheckSource, RepoProfile, RuntimeLimits

if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy import Engine

    from .runtime.ports import Git
    from .workflows import WorkflowStore

PROFILE_FILE = "profile.json"  # under .mifal/context/
MIGRATION_MARKER = "phase6"  # .mifal/.migrations/phase6
GENERIC_CHECKS: dict[str, str] = {"test": "run-tests.sh", "lint": "lint.sh"}
DEFAULT_SETUP_GLOBS: tuple[str, ...] = (
    "uv.lock", "poetry.lock", "requirements*.txt", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
    "Cargo.lock", "go.sum", "Gemfile.lock", "pyproject.toml", "**/pyproject.toml", "package.json", "Cargo.toml",
    "go.mod", "Makefile", "Dockerfile", ".github/workflows/*", ".tool-versions", ".python-version", ".nvmrc",
)
#: sha256 of every previously shipped seed `run-tests.sh` / `lint.sh` (migration replaces unmodified copies)
OLD_SEED_HASHES: dict[str, set[str]] = {"run-tests.sh": set(), "lint.sh": set()}


@dataclass(frozen=True)
class ResolvedCheck:
    check: Check | None  # None: no script for this kind (the step is skipped)
    source: CheckSource | None
    kind: CheckKind | None = None


def profile_path(project: Project) -> Path:
    return project.mifal_dir / "context" / PROFILE_FILE


def load_profile(project: Project) -> RepoProfile | None:
    """The repo's profile, fresh from disk; None when missing or invalid."""
    raise NotImplementedError


def save_profile(project: Project, profile: RepoProfile) -> None:
    """Atomic write of profile.json (allowed env values redacted)."""
    raise NotImplementedError


def fingerprint(entries: list[tuple[str, str]]) -> str:
    """sha256 hex over sorted (path, blob sha) pairs; "" for no entries is NOT used: empty input hashes too."""
    raise NotImplementedError


def setup_globs(profile: RepoProfile | None) -> list[str]:
    """DEFAULT_SETUP_GLOBS ∪ profile.setup_files, de-duplicated, order kept."""
    raise NotImplementedError


def setup_fingerprint(git: Git, ref: str, globs: list[str]) -> str:
    """`fingerprint(git.ls_tree(ref, globs))`. Raises GitError for an unknown ref."""
    raise NotImplementedError


def script_hash(path: Path) -> str:
    """sha256 hex of a check script's bytes ("" when unreadable)."""
    raise NotImplementedError


def bash_timeouts(profile: RepoProfile | None, limits: RuntimeLimits) -> tuple[int, int]:
    """(BASH_DEFAULT_TIMEOUT_MS, BASH_MAX_TIMEOUT_MS), §1."""
    raise NotImplementedError


def resolve_check(project: Project, session: Session, kind: CheckKind) -> ResolvedCheck:
    """profile.commands[kind].check_path → its Check row (scan_checks first); else the generic seed for test/lint
    when present on disk; else ResolvedCheck(None, None, kind)."""
    raise NotImplementedError


def apply_check_fix(
    project: Project, session: Session, kind: CheckKind | None, check_path: str | None, command: str,
    source: CheckSource | None, repo: str,
) -> tuple[str, str]:
    """Write the repaired check command (§6). Returns (check path written, unified diff old → new script).

    profile/pinned script: overwrite in place (old copy in .mifal/checks/.history/<path>.<n>);
    generic (or None): write `<slug>-<kind>.sh` and set profile.commands[kind] (status unverified) — creates a
    minimal `unverified` profile when none exists. Never edits the generic seed itself."""
    raise NotImplementedError


def set_install(project: Project, command: str) -> None:
    """Set/replace profile.install (status unverified), creating a minimal unverified profile when none exists."""
    raise NotImplementedError


def migrate_phase6(project: Project, store: WorkflowStore, engine: Engine) -> list[str]:
    """Idempotent (marker): refresh unmodified generic seeds, bootstrap an unverified profile from explorer scripts,
    rebind pinned check nodes to `check_kind` as new workflow versions (§3). Returns human change lines."""
    raise NotImplementedError
