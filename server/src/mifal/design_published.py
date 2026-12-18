"""The published demo versions of a design (docs/design-studio.md, "Published demos").

A version is a publish of the target `demos/<issue>-<slug>/<option>/<version>` (the publish workflow, docs/publish.md).
The folder `demos/<issue>-<slug>/` also holds the option index pages and the design's list page: they are a second
publish of that folder in `merge` mode, which adds the pages and leaves the version folders alone.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from . import publish as pub
from .config import Project
from .design_package import write_indexes
from .schemas import PublishedDemo, PublishSettings

if TYPE_CHECKING:
    from .hub import RepoContext

ROOT = "demos"
_PART = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def design_target(ref: str) -> str:
    return f"{ROOT}/{ref}"


def version_target(ref: str, option: str, version: int) -> str:
    return f"{ROOT}/{ref}/{option}/{version}"


def parse_target(target: str) -> tuple[str, str, int] | None:
    """`demos/<ref>/<option>/<n>` → (ref, option, n); None for any other target."""
    parts = target.split("/")
    if len(parts) != 4 or parts[0] != ROOT or not parts[3].isdigit() or not _PART.match(parts[2]):
        return None
    return parts[1], parts[2], int(parts[3])


def parse_version(raw: str) -> int | None:
    """`3` or `v3` → 3."""
    m = re.fullmatch(r"v?([1-9][0-9]{0,3})", raw)
    return int(m.group(1)) if m else None


def _last_json(folder: Path, pattern: str) -> dict:
    files = sorted(folder.glob(pattern), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    try:
        data = json.loads(files[-1].read_text(encoding="utf-8")) if files else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def failure_reason(project: Project, issue: int | None) -> str:
    """Why the publish issue failed, in a sentence: the last run's error, else the last merge stage's detail."""
    if issue is None:
        return "The publish did not start."
    ticket = project.mifal_dir / "runtime" / str(issue)
    run = _last_json(ticket / "runs", "*/run.json")
    error = run.get("error")
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])[:300]
    stage = _last_json(ticket / "merge" / "stages", "*.json")
    detail = stage.get("detail") or stage.get("summary")
    return str(detail)[:300] if detail else "The publish failed."


def list_published(ctx: "RepoContext", settings: PublishSettings, ref: str) -> list[PublishedDemo]:
    """The versions of the design that are published, being published, failed or being removed. A removed one is not there."""
    mine: dict[tuple[str, int], list[pub.PublishRecord]] = {}
    for rec in pub.records(ctx.project):  # oldest first
        parsed = parse_target(rec.target)
        if parsed is not None and parsed[0] == ref:
            mine.setdefault((parsed[1], parsed[2]), []).append(rec)
    out: list[PublishedDemo] = []
    for (option, number), recs in sorted(mine.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        shown: PublishedDemo | None = None
        for rec in reversed(recs):  # newest first
            state = pub.state_of(ctx, rec)
            if rec.remove:
                if state == "removed":
                    break
                if state == "publishing":
                    shown = PublishedDemo(option=option, version=str(number), url=pub.url_for(settings, rec.target),
                                          state="live", publish_id=rec.id, removing=True)
                    break
                continue  # a failed unpublish: the version is as it was before
            error = failure_reason(ctx.project, rec.issue) if state == "failed" else None
            shown = PublishedDemo(option=option, version=str(number), url=pub.url_for(settings, rec.target),
                                  state=state, publish_id=rec.id, error=error)
            break
        if shown is not None:
            out.append(shown)
    return out


def index_versions(published: list[PublishedDemo]) -> dict[str, list[int]]:
    """{option: [version numbers]} the index pages list: the ones live or going live, not failed or being removed."""
    out: dict[str, list[int]] = {}
    for p in published:
        if p.state in ("live", "publishing") and not p.removing:
            out.setdefault(p.option, []).append(int(p.version))
    return out


def has_active_target(ctx: "RepoContext", target: str) -> bool:
    return pub.has_active(ctx, target)


def build_indexes(ctx: "RepoContext", settings: PublishSettings, ref: str, out: Path) -> None:
    """The index pages of the design into `out`, from the versions listed now (call it after the version's own publish
    is reserved, so the list already has it)."""
    published = list_published(ctx, settings, ref)
    options = sorted({p.option for p in published} | {
        parsed[1] for rec in pub.records(ctx.project) if (parsed := parse_target(rec.target)) is not None and parsed[0] == ref})
    write_indexes(out, ref, index_versions(published), options)
