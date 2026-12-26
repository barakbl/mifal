"""What is live in prod, and how a commit relates to it (docs/prod.md, "Never older over newer").

`read` never runs a script: it takes the newest ok `deploy` or `rollback` of the release log. `compare` says whether a
commit is newer than the live one, already contained in it, on another line of history, or cannot be told."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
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
    return Live(False, reason="nothing was deployed through mifal yet")  # an empty log is unknown (d6), never "nothing live"


def guard_path(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "prod" / "live_guard.json"


def note_guard(project: Project, live: Live) -> None:
    """The guard (right before deploy.sh, `deploy.sh current` asked) found what the release log alone does not say: a
    release deployed outside mifal, a failing `current`, a restart mid-deploy. Kept so every screen shows the same live
    version and the typed yes is for exactly that one. It lapses as soon as the log has a newer entry."""
    from .util import atomic_write

    doc = {"known": live.known, "sha": live.sha, "release": live.release, "reason": live.reason,
           "at": datetime.now(timezone.utc).isoformat()}
    try:
        atomic_write(guard_path(project), json.dumps(doc) + "\n")
    except OSError:
        log.warning("could not save the live guard note", exc_info=True)


def clear_guard(project: Project) -> None:
    try:
        guard_path(project).unlink(missing_ok=True)
    except OSError:
        log.warning("could not remove the live guard note", exc_info=True)


def _guard_live(project: Project, logged: Live) -> Live | None:
    try:
        doc = json.loads(guard_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or not _later(str(doc.get("at", "")), logged.at):
        return None  # the log has a newer entry: the note is stale
    sha = doc.get("sha")
    reason = str(doc.get("reason") or "deploy.sh current does not match the release log")
    return Live(bool(sha), sha if isinstance(sha, str) and sha else None, str(doc.get("release") or ""), str(doc["at"]),
                "" if sha else reason)


def read(project: Project, engine: Engine | None = None, overlay: bool = True) -> Live:
    """The newest ok deploy or rollback of the release log. An empty log, or an entry without a commit, is unknown.
    With `engine`, a commit a person marked as deployed *after* that entry is the live one (the Deploy page's "Mark as
    deployed"); a baseline row never is. `overlay`: what the guard found since (see `note_guard`) replaces the log's
    answer; the guard itself reads without it."""
    live = _log_live(project)
    if overlay:
        live = _guard_live(project, live) or live
    if engine is None:
        return live
    from sqlmodel import Session, col, select

    from .db import DeploymentRow

    with Session(engine) as s:
        row = s.exec(select(DeploymentRow).where(DeploymentRow.source == "manual")
                     .order_by(col(DeploymentRow.id).desc()).limit(1)).first()
    if row is None or not _later(row.at, live.at, same_second=True):
        return live
    return Live(True, row.sha, "", row.at)


async def read_strict(svc: ProdService, engine: Engine | None = None) -> Live:
    """`read`, then ask `deploy.sh current` (a deploy or rollback made outside mifal counts). The caller holds the
    production lock. The release `current` names is mapped to a commit through the release log, failed deploys too (the
    script may have switched the code before it failed). A failed call, or a release the log does not know, is unknown.
    A commit a person marked as deployed *after* the newest log entry wins, as in `read`."""
    base = read(svc.project, engine, overlay=False)
    if base.known and not base.release:
        return base  # a newer manual mark
    from .prod import CURRENT_TIMEOUT_S

    result = await svc._run(["current"], CURRENT_TIMEOUT_S)
    if result.status != "ok":
        return Live(False, None, base.release, base.at, f"deploy.sh current failed: {result.summary}"[:300])
    release = (result.release or "").strip()
    if not release:
        return Live(False, None, "", "", "deploy.sh current names no release")
    for e in svc.history(500):
        if e.action in ("deploy", "rollback") and e.release == release and e.sha:
            return Live(True, e.sha, release, e.at)
    return Live(False, None, release, base.at, f"the live release {release} is not in the release log")


def _later(a: str, b: str, same_second: bool = False) -> bool:
    from datetime import datetime, timezone

    def parse(ts: str) -> datetime | None:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    pa, pb = parse(a), parse(b)
    if pa is None:
        return False
    # `same_second`: a mark is stamped to the second, a log entry to the microsecond: in the same second the mark wins
    if pb is None:
        return True
    if same_second:
        return pa.replace(microsecond=0) >= pb.replace(microsecond=0)
    return pa > pb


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
