"""What is live in prod, and how a commit relates to it (docs/prod.md, "Never older over newer").

`read` never runs a script: it takes the newest ok `deploy` or `rollback` of the release log. `compare` says whether a
commit is newer than the live one, already contained in it, on another line of history, or cannot be told."""

from __future__ import annotations

import logging
from typing import Literal, NamedTuple

from sqlalchemy.engine import Engine

from .config import Project
from .prod import ProdService
from .vcs.git import GitCli, GitError

log = logging.getLogger("mifal.prod")

Relation = Literal["newer", "contained", "diverged", "unknown"]


class Live(NamedTuple):
    known: bool
    sha: str | None = None
    release: str = ""
    at: str = ""
    reason: str = ""


def _log_live(project: Project) -> Live:
    for e in ProdService(project).history(200):
        if e.action in ("deploy", "rollback") and e.result == "ok":
            if e.sha:
                return Live(True, e.sha, e.release, e.at)
            return Live(False, None, e.release, e.at, "the newest release has no commit recorded")
    return Live(False, reason="nothing was deployed through mifal yet")


def read(project: Project, engine: Engine | None = None) -> Live:
    """The newest ok deploy or rollback of the release log. An empty log, or an entry without a commit, is unknown.
    With `engine`, a commit a person marked as deployed *after* that entry is the live one (the Deploy page's "Mark as
    deployed"); a baseline row never is."""
    live = _log_live(project)
    if engine is None:
        return live
    from sqlmodel import Session, col, select

    from .db import DeploymentRow

    with Session(engine) as s:
        row = s.exec(select(DeploymentRow).where(DeploymentRow.source == "manual")
                     .order_by(col(DeploymentRow.id).desc()).limit(1)).first()
    if row is None or not _later(row.at, live.at):
        return live
    return Live(True, row.sha, "", row.at)


def _later(a: str, b: str) -> bool:
    from datetime import datetime, timezone

    def parse(ts: str) -> datetime | None:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    pa, pb = parse(a), parse(b)
    return pa is not None and (pb is None or pa > pb)


def compare(git: GitCli, live_sha: str | None, target: str) -> Relation:
    """`newer`: live is an ancestor of target. `contained`: target is live or reachable from it. `diverged`: both
    exist, neither contains the other. `unknown`: no live commit, or git cannot tell (a missing commit is fetched once)."""
    if not live_sha:
        return "unknown"
    if live_sha == target:
        return "contained"
    for attempt in (0, 1):
        try:
            if git.is_ancestor(target, live_sha):
                return "contained"
            if git.is_ancestor(live_sha, target):
                return "newer"
            return "diverged"
        except GitError:
            if attempt == 1:
                return "unknown"
            try:
                git._run(["fetch", "origin"])  # a commit git does not have yet: one fetch
            except Exception:  # noqa: BLE001 - offline: the answer stays unknown
                return "unknown"
    return "unknown"


def lost(git: GitCli, live_sha: str, target: str, limit: int = 20) -> list[tuple[str, str]]:
    """[(sha, subject)] of the live commits `target` does not contain, newest first."""
    try:
        return [(s, subj) for s, subj in git.behind_commits(live_sha, target)][:limit]
    except GitError:
        return []
