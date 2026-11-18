"""One GitHub sync pass (docs/phase2.md §4): issues, Ready queue, review feedback, worktree cleanup."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING

from sqlmodel import Session, select

from ..db import HandledReview, IssueRow, utcnow
from ..schemas import FeedbackRef, Factory
from ..util import atomic_write
from .labels import required_labels, trigger_label
from .paths import issue_branch
from .redact import default_redactor
from .ports import GhIssue, GhIssueDetail, GitHub, GitError

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

#: a run in one of these states still owns its issue (nothing new is queued for it)
ACTIVE_STATUSES = ("queued", "running", "interrupted")

_BRANCH_RE = re.compile(r"^mifal/issue-(\d+)$")


def apply_issue(row: IssueRow, issue: GhIssue) -> None:
    row.title, row.body, row.state, row.url = issue.title, issue.body, issue.state, issue.url
    row.author = issue.author
    row.labels_json = json.dumps(issue.labels)
    row.assignees_json = json.dumps(issue.assignees)
    row.comments_count = issue.comments_count
    row.created_at, row.updated_at = issue.created_at, issue.updated_at
    row.synced_at = utcnow()


class Syncer:
    def __init__(self, runtime: Runtime) -> None:
        self.rt = runtime
        self._ensured: set[str] = set()

    async def run(self) -> None:
        """Raises on GitHub / git failures; the caller records them as the sync error."""
        rt = self.rt
        gh = rt.ports.github
        if gh is None:
            return
        factory = rt.try_active_factory()
        await self._ensure_labels(gh, factory)
        issues = await asyncio.to_thread(gh.list_open_issues, 200)
        trigger = trigger_label(factory)
        self._upsert(issues, trigger)
        await self._refresh_closed(gh, {i.number for i in issues})
        self._refresh_snapshots(issues)
        if factory is not None:
            await self._queue_ready(gh, issues, trigger)
            await self._queue_feedback(gh)
        await self._cleanup(gh)

    async def _ensure_labels(self, gh: GitHub, factory: Factory | None) -> None:
        missing = [spec for spec in required_labels(factory) if spec[0] not in self._ensured]
        if missing:
            await asyncio.to_thread(gh.ensure_labels, missing)
            self._ensured.update(spec[0] for spec in missing)

    def _upsert(self, issues: list[GhIssue], trigger: str) -> None:
        with Session(self.rt.engine) as s:
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
            for issue in issues:
                row = rows.get(issue.number) or IssueRow(number=issue.number)
                apply_issue(row, issue)
                if trigger in issue.labels:
                    row.ready_since = row.ready_since or utcnow()
                else:
                    row.ready_since = None
                    row.queue_pos = None
                s.add(row)
            s.commit()

    async def _refresh_closed(self, gh: GitHub, open_numbers: set[int]) -> None:
        """Cached rows that are no longer open: keep them (as closed) only when they have runs."""
        with Session(self.rt.engine) as s:
            stale = [r.number for r in s.exec(select(IssueRow)).all() if r.number not in open_numbers]
        for number in stale:
            has_runs = bool(self.rt.paths.list_seqs(str(number)))
            detail: GhIssueDetail | None = None
            if has_runs:
                try:
                    detail = await asyncio.to_thread(gh.get_issue, number)
                except Exception as exc:  # not found / transient: fall back to marking it closed locally
                    log.info("could not refresh issue #%s: %s", number, exc)
            with Session(self.rt.engine) as s:
                row = s.get(IssueRow, number)
                if row is None:
                    continue
                if not has_runs:
                    s.delete(row)
                else:
                    if detail is not None:
                        apply_issue(row, detail)
                    row.state = "closed"
                    row.ready_since = None
                    row.queue_pos = None
                    s.add(row)
                s.commit()

    def _refresh_snapshots(self, issues: list[GhIssue]) -> None:
        """Update issue.json of tickets that have runs, keeping the comments saved at run creation."""
        for issue in issues:
            ticket = str(issue.number)
            if not self.rt.paths.list_seqs(ticket):
                continue
            path = self.rt.paths.issue_json(ticket)
            comments = []
            try:
                comments = GhIssueDetail.model_validate_json(path.read_text(encoding="utf-8")).comments
            except (OSError, ValueError):
                pass
            atomic_write(path, default_redactor().text(GhIssueDetail(**issue.model_dump(), comments=comments).model_dump_json(indent=1)))

    async def _queue_ready(self, gh: GitHub, issues: list[GhIssue], trigger: str) -> None:
        for issue in issues:
            if trigger not in issue.labels:
                continue
            latest = self.rt.index.latest_for_issue(issue.number)
            if latest is not None and latest.status in ACTIVE_STATUSES:
                continue
            detail = await asyncio.to_thread(gh.get_issue, issue.number)
            reset = latest is not None and latest.status in ("failed", "cancelled")
            self.rt.create_run("issue", str(issue.number), detail, reset=reset)

    async def _queue_feedback(self, gh: GitHub) -> None:
        viewer = (await asyncio.to_thread(gh.repo)).viewer_login
        prs = await asyncio.to_thread(gh.list_prs, "mifal/issue-", "open")
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if not m:
                continue
            number = int(m.group(1))
            reviews = await asyncio.to_thread(gh.list_reviews, pr.number)
            with Session(self.rt.engine) as s:
                handled = {h.review_id for h in s.exec(select(HandledReview).where(HandledReview.pr_number == pr.number)).all()}
            new = [r for r in reviews if r.state == "CHANGES_REQUESTED" and r.author != viewer and r.id not in handled]
            if not new:
                continue
            latest = self.rt.index.latest_for_issue(number)
            if latest is not None and latest.status in ACTIVE_STATUSES:
                continue  # picked up on a later pass, once the active run is done
            newest = max(new, key=lambda r: (r.submitted_at, r.id))
            detail = await asyncio.to_thread(gh.get_issue, number)
            feedback = FeedbackRef(
                pr_number=pr.number, review_id=newest.id, reviewer=newest.author or "reviewer",
                submitted_at=newest.submitted_at,
            )
            record = self.rt.create_run("feedback", str(number), detail, feedback=feedback)
            with Session(self.rt.engine) as s:
                for r in new:
                    s.merge(HandledReview(
                        review_id=r.id, pr_number=pr.number, issue_number=number,
                        run_ticket=record.ticket, run_seq=record.seq,
                    ))
                s.commit()

    async def _cleanup(self, gh: GitHub) -> None:
        git = self.rt.ports.git
        if git is None:
            return
        prs = await asyncio.to_thread(gh.list_prs, "mifal/issue-", "all")
        open_heads = {p.head for p in prs if p.state == "open"}
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if not m or pr.state == "open" or pr.head in open_heads:
                continue
            number = int(m.group(1))
            worktree = self.rt.paths.worktree(str(number))
            latest = self.rt.index.latest_for_issue(number)
            if not worktree.exists() or (latest is not None and latest.status in ACTIVE_STATUSES):
                continue
            try:
                await asyncio.to_thread(git.remove_worktree, worktree, issue_branch(number))
                log.info("removed worktree of #%s (PR #%s %s)", number, pr.number, pr.state)
            except GitError as exc:
                log.warning("could not remove worktree of #%s: %s", number, exc)
