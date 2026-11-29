"""Repo base branch and the cached profile staleness check (docs/repo-knowledge.md §3)."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from .config import Project
from .runtime.ports import Git, GitHub

log = logging.getLogger("mifal.repo_base")

STALE_TTL_S = 15 * 60
_STALE_KEY = "profile_stale"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def base_branch_of(project: Project, github: GitHub | None, profile_base: str | None = None) -> str:
    """The branch the runtime works from: settings, else the profile's, else the GitHub default, else main."""
    from .settings import load_repo_settings

    configured = load_repo_settings(project).base_branch or profile_base
    if configured:
        return configured
    if github is not None:
        try:
            return github.repo().default_branch or "main"
        except Exception:  # noqa: BLE001 - GitHub unreachable: main is the best guess
            pass
    return "main"


def refresh_staleness(
    cache: dict[str, object], project: Project, git: Git | None, github: GitHub | None, *, force: bool = False,
) -> tuple[bool, str | None]:
    """(stale, checked_at): the profile's setup fingerprint against the one at origin/<base>, as last computed.
    Recomputed at most every STALE_TTL_S (or when the profile changed, or `force`); never fetches."""
    from . import profile as profile_mod

    try:
        prof = profile_mod.load_profile(project)
    except Exception:  # noqa: BLE001
        log.exception("could not read the repo profile")
        prof = None
    if prof is None or git is None or not prof.setup_fingerprint:  # never verified: nothing to be stale against
        return False, None
    key = (prof.verified_at, prof.setup_fingerprint, tuple(prof.setup_files))
    cached = cache.get(_STALE_KEY)
    if isinstance(cached, dict) and not force and cached["key"] == key and (
        time.monotonic() - float(cached["mono"]) < STALE_TTL_S
    ):
        return bool(cached["stale"]), str(cached["checked_at"])
    base = base_branch_of(project, github, prof.base_branch)
    try:
        current = profile_mod.setup_fingerprint(git, f"origin/{base}", profile_mod.setup_globs(prof))
    except Exception as exc:  # noqa: BLE001 - unknown ref (never fetched) or a stub: not stale, not cached
        log.info("could not compute the setup fingerprint at origin/%s: %s", base, exc)
        return False, None
    stale = current != prof.setup_fingerprint
    checked_at = _iso_now()
    cache[_STALE_KEY] = {"key": key, "stale": stale, "checked_at": checked_at, "mono": time.monotonic()}
    return stale, checked_at


__all__ = ["STALE_TTL_S", "base_branch_of", "refresh_staleness"]
