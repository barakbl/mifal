"""The observe view: "What these rules would have done" (docs/merge-stage.md, "Risk from the diff").

The merged PRs of the last 30 days, each scored with the rules given (saved or not). A run that stored its diff facts is
re-scored locally, with no GitHub call. For older PRs the file list is read from GitHub only when asked (`refresh`), at
most `MAX_GITHUB_READS` PRs per call, and kept on the run so the next view makes no call."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import merge_manager as mm
from . import risk_diff
from .config import Project
from .db import IssueRow, RunRow
from .runtime.ports import GitHub, GitHubError
from .runtime.runindex import RunIndex
from .schemas import DiffFile, Risk, RiskPreview, RiskPreviewItem, RiskRules

log = logging.getLogger(__name__)

DAYS = 30
MAX_GITHUB_READS = 100


def _planner(row: RunRow) -> Risk | None:
    if not row.risk_json:
        return None
    try:
        return Risk.model_validate_json(row.risk_json)
    except ValueError:
        return None


def _merged_runs(engine: Engine, cutoff: str) -> list[tuple[RunRow, str]]:
    """The latest run per merged PR with the issue's title, newest merge first."""
    with Session(engine) as s:
        rows = s.exec(
            select(RunRow).where(
                RunRow.pr_state == "merged", col(RunRow.pr_number).is_not(None), col(RunRow.pr_merged_at) >= cutoff,
                RunRow.kind != "verify",
            ).order_by(col(RunRow.seq).desc())
        ).all()
        titles = {i.number: i.title for i in s.exec(select(IssueRow)).all()}
    latest: dict[int, RunRow] = {}
    for row in rows:
        if row.pr_number is not None and row.pr_number not in latest:
            latest[row.pr_number] = row
    out = sorted(latest.values(), key=lambda r: r.pr_merged_at or "", reverse=True)
    return [(r, titles.get(r.issue_number or -1, "")) for r in out]


def _read_from_github(
    project: Project, engine: Engine, github: GitHub, row: RunRow, saved: RiskRules,
) -> list[DiffFile] | None:
    try:
        stats = github.list_pr_file_stats(row.pr_number or 0)
    except GitHubError as exc:
        log.warning("risk preview: could not read the files of PR #%s: %s", row.pr_number, exc)
        return None
    files = [DiffFile(path=p, added=a, deleted=d, removed=r) for p, a, d, r in stats]
    # keep the facts on the run: the next view makes no call
    cached = risk_diff.score(files, saved.model_copy(update={"mode": "observe"}), False)
    with Session(engine) as s:
        stored = s.exec(select(RunRow).where(RunRow.ticket == row.ticket, RunRow.seq == row.seq)).first()
        if stored is not None:
            stored.risk_diff_json = cached.model_dump_json()
            s.add(stored)
            s.commit()
    try:  # and in run.json, so a reindex keeps them
        RunIndex(project, engine).set_diff_risk(row.ticket, row.seq, cached)
    except (OSError, ValueError) as exc:
        log.info("risk preview: the run file of PR #%s was not updated: %s", row.pr_number, exc)
    return files


def build(
    project: Project, engine: Engine, github: GitHub | None, rules: RiskRules, refresh: bool = False,
    now: datetime | None = None,
) -> RiskPreview:
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=DAYS)).isoformat(timespec="seconds")
    saved = mm.get_risk_rules(engine)
    levels_by_board: dict[str | None, dict[str, str]] = {}
    items: list[RiskPreviewItem] = []
    reads = 0
    for row, title in _merged_runs(engine, cutoff):
        planner = _planner(row)
        stored = risk_diff.row_diff_risk(row)
        files = stored.files if stored is not None else None
        source = "stored"
        if files is None and refresh and github is not None and reads < MAX_GITHUB_READS:
            reads += 1
            files = _read_from_github(project, engine, github, row, saved)
            source = "github"
        diff = risk_diff.score(files, rules, stored.migration if stored else False) if files is not None else None
        if diff is None:
            source = "missing"
        level = risk_diff.max_level(planner.level if planner else "high", diff.level if diff else None)
        if row.workflow_id not in levels_by_board:
            levels_by_board[row.workflow_id] = dict(mm.get_rules(engine, row.workflow_id or "default", None, mm.global_defaults(project)).levels)
        items.append(RiskPreviewItem(
            number=row.issue_number or 0, pr=row.pr_number, title=title, merged_at=row.pr_merged_at,
            planner_level=planner.level if planner else None, diff_level=diff.level if diff else None,
            reasons=diff.reasons if diff else [], effective_level=level,
            would_wait=levels_by_board[row.workflow_id].get(level, "review") == "review", source=source,
        ))
    return RiskPreview(
        items=items, total=len(items), would_wait=sum(1 for i in items if i.would_wait),
        missing=sum(1 for i in items if i.source == "missing"), days=DAYS,
    )
