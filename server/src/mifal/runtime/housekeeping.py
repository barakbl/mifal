"""Worktree housekeeping (docs/phase2.md §4): which worktrees of finished runs the cleanup pass may remove.

One decision function shared by the cleanup pass (which removes) and the health check (which only counts).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .. import merge_manager
from .paths import issue_branch
from .ports import GitError

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

_ENDED = ("succeeded", "failed", "cancelled")


@dataclass(frozen=True)
class Candidate:
    number: int
    path: Path


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def stored_open_heads(rt: Runtime) -> set[str]:
    """Branches of tickets whose latest run's PR was last seen open (no GitHub call; the sync pass keeps it fresh)."""
    heads: set[str] = set()
    for t in rt.paths.list_tickets():
        if not t.isdigit():
            continue
        latest = rt.index.latest_for_issue(int(t))
        if latest is not None and latest.pr is not None and latest.pr.state == "open":
            heads.add(issue_branch(int(t)))
    return heads


def idle_worktrees(
    rt: Runtime, now: datetime, open_heads: set[str], keep_days: int, warned: set[int] | None = None
) -> list[Candidate]:
    """Worktrees of tickets whose latest run ended more than `keep_days` ago and that nothing uses any more: no run
    queued, running or waiting, no open PR on the branch, no merge stage running, no uncommitted changes. A dirty
    worktree is left alone and logged once (`warned` remembers which)."""
    git = rt.ports.git
    if git is None:
        return []
    busy = {r.ticket for r in rt.index.active()} | {r.ticket for r in rt.index.waiting()}
    stages = merge_manager.stage_records(rt.engine)
    cutoff = now - timedelta(days=keep_days)
    found: list[Candidate] = []
    for t in rt.paths.list_tickets():
        if not t.isdigit():
            continue
        number = int(t)
        path = rt.paths.worktree(t)
        if not path.exists() or t in busy:
            continue
        latest = rt.index.latest_for_issue(number)
        if latest is None or latest.status not in _ENDED or rt.index.active_review(number) is not None:
            continue
        ended = _parse_ts(latest.finished_at)
        if ended is None or ended > cutoff:
            continue
        if issue_branch(number) in open_heads or stages.get(number, {}).get("status") == "running":
            continue
        try:
            dirty = git.worktree_dirty(path)
        except GitError as exc:
            log.warning("could not check the worktree of #%s: %s", number, exc)
            continue
        if dirty:
            if warned is None or number not in warned:
                log.info("worktree of #%s has uncommitted changes, left alone", number)
                if warned is not None:
                    warned.add(number)
            continue
        found.append(Candidate(number, path))
    return found
