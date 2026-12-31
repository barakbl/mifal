"""One GitHub sync pass (docs/phase2.md §4): issues, Ready queue, review feedback, worktree cleanup."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from . import origin
from .states import is_active, is_failed_or_cancelled
from .. import ticket_ok
from ..config import Project
from ..db import FollowUp, HandledReview, IssueRow, utcnow
from ..schemas import AnswerReviewRequest, FeedbackRef, MoveIssueRequest, WorkflowMeta, WorkflowVersion
from ..settings import load_repo_settings, load_settings
from ..util import atomic_write
from ..workflows import WorkflowNotFound, claim_label, claimed_workflow
from .finding_outcomes import sync_follow_up_outcomes
from . import lane_units, net_intake
from .label_requests import ClaimRequest, LabelReconciler, claim_ids
from .labels import required_labels, trigger_label
from .nodes import claim_issue, may_auto_take, node_claim_state
from .paths import issue_branch
from .ports import GhBlocker, GhComment, GhIssue, GhIssueDetail, GhPr, GitError, GitHub
from .redact import project_redactor
from .runindex import is_review_run
from .status_comment import is_mifal_comment
from . import umbrella as umbrella_mod
from .housekeeping import idle_worktrees

if TYPE_CHECKING:
    from ..schemas import RunRecord
    from .engine import Runtime

log = logging.getLogger("mifal.runtime")

#: a run in one of these states still owns its issue (nothing new is queued for it)

#: a new run after one of these starts on a fresh branch from the base: the old `mifal/issue-N` is stale (after a
#: success the base moved on, and the review diff `base..HEAD` would show its later commits as deletions)

_BRANCH_RE = re.compile(r"^mifal/issue-(\d+)$")

#: worktree cleanup lists every PR of the repo, so it runs this often (and right after an issue closes)
CLEANUP_INTERVAL_S = 600

#: an open list that would close more than this many rows at once (or more than this share of the cached open rows)
#: is not believed: nothing is closed that pass, then at most one issue per pass is confirmed by a per-issue read
MASS_CLOSE_MAX = 3
MASS_CLOSE_FRACTION = 0.2


def apply_issue(row: IssueRow, issue: GhIssue) -> None:
    row.title, row.body, row.state, row.url = issue.title, issue.body, issue.state, issue.url
    row.author = issue.author
    row.labels_json = json.dumps(issue.labels)
    row.assignees_json = json.dumps(issue.assignees)
    row.comments_count = issue.comments_count
    row.created_at, row.updated_at = issue.created_at, issue.updated_at
    row.synced_at = utcnow()


def seed_issue(engine: Any, issue: GhIssue) -> None:
    """Stores a just-created issue in the cache (GitHub's list lags behind a create). The next sync overwrites it."""
    with Session(engine) as s:
        row = s.get(IssueRow, issue.number) or IssueRow(number=issue.number)
        apply_issue(row, issue)
        s.add(row)
        s.commit()


def pick_default_workflow(project: Project, active: list[WorkflowMeta]) -> str | None:
    """The repo's default workflow among the active ones (docs/workflows.md §4): `runtime.default_workflow` when it
    is active, else the first active `dev` workflow by `created_at`, else None."""
    chosen = load_repo_settings(project).default_workflow
    if chosen and any(m.id == chosen for m in active):
        return chosen
    dev = sorted((m for m in active if m.type == "dev"), key=lambda m: (m.created_at, m.id))
    return dev[0].id if dev else None


def _begin_immediate(s: Session) -> None:
    """Take SQLite's write lock now (waiting for it here), before the session reads or checks anything. The check
    "may the sync touch this ticket?" must come after the wait: a move that starts during it is then seen (#1328)."""
    s.connection().exec_driver_sql("BEGIN IMMEDIATE")


class Syncer:
    def __init__(self, runtime: Runtime) -> None:
        self.rt = runtime
        self._ensured: set[str] = set()
        #: monotonic time the current pass took its GitHub snapshot; issues changed by a mutation since are skipped
        self._started = float("-inf")
        #: open PR number -> its `updated_at` when its reviews were last handled; reviews are only fetched on a change
        #: (empty after a restart, so every PR is read once)
        self._pr_seen: dict[int, str] = {}
        self._last_cleanup = float("-inf")
        #: an issue closed: the next pass cleans up worktrees without waiting for the interval
        self._cleanup_due = False
        #: tickets whose dirty worktree was already logged (once per process)
        self._dirty_warned: set[int] = set()
        #: hand edits of mifal labels seen by the last `_upsert`, for the `LabelReconciler` (docs/workflows.md §4)
        self._claim_requests: list[ClaimRequest] = []
        self._trigger_removed: list[int] = []
        #: issues whose trigger label was added on GitHub (not in the cached labels): reverted while a run is active
        self._trigger_added: list[int] = []
        #: issues the last `_upsert` saw for the first time (triage intake, docs/triage.md)
        self._first_seen: list[GhIssue] = []
        self._labels = LabelReconciler(self)
        #: the last pass tripped the mass-disappearance guard: confirm one issue per pass until it is within limits
        self._mass_pending = False
        #: issues confirmed closed by a per-issue read in the current pass, with what GitHub answered
        self._confirmed_detail: dict[int, GhIssueDetail] = {}
        #: pass counter and the pass in which each missing issue was last read (the guard rotates through them)
        self._pass = 0
        self._read_pass: dict[int, int] = {}

    def _cache_viewer(self, login: str | None) -> None:
        """Keep the account mifal runs as for the attention list, which makes no GitHub call."""
        from .. import merge_manager as mm

        try:
            mm.cache_viewer(self.rt.engine, login)
        except Exception:  # noqa: BLE001 - a cache write must not stop the sync
            log.exception("sync: could not cache the GitHub account")

    def _may_touch(self, number: int) -> bool:
        return self.rt.sync_may_touch(number, self._started)

    async def run(self) -> None:
        """Raises on GitHub / git failures; the caller records them as the sync error."""
        rt = self.rt
        gh = rt.ports.github
        if gh is None:
            return
        active = rt.active_graphs()
        await self._ensure_labels(gh, active)
        self._started = time.monotonic()
        issues = await asyncio.to_thread(gh.list_open_issues, 200)
        claim_adds = await asyncio.to_thread(self._upsert, issues, active)  # a write may wait for the lock (#1307)
        self._triage_intake()  # not in a thread: it spawns asyncio side jobs
        await self._refresh_blockers(gh, issues)
        await umbrella_mod.sync_pass(rt, gh, issues, self._may_touch)
        await net_intake.sync_pass(rt, gh, issues, self._may_touch)
        closed = await self._confirm_closed(gh, issues)
        await self._cancel_closed_waiting(closed, len(issues))
        await self._cancel_closed_queued(gh, closed, len(issues))
        await self._refresh_closed(gh, closed, len(issues))
        await self._close_ticketed_follow_ups(gh, {i.number for i in issues})
        await asyncio.to_thread(self._refresh_snapshots, issues)
        await self._collect_answers(gh)
        await rt._release_inactive()
        for number, workflow_id in claim_adds:
            if self._may_touch(number):
                await self._label_claim(gh, number, workflow_id)
        await self._labels.run(gh, issues, active, self._claim_requests, self._trigger_removed, self._trigger_added)
        if active:
            await self._queue_ready(gh, issues, active)
            await self._queue_feedback(gh, active)
        if self._cleanup_due or time.monotonic() - self._last_cleanup >= CLEANUP_INTERVAL_S:
            await self._cleanup(gh)  # raising keeps it due: the next pass retries
            self._last_cleanup = time.monotonic()
            self._cleanup_due = False

    def _triage_intake(self) -> None:
        """Issues first seen by this pass become untriaged tickets (docs/triage.md). Never fails the pass."""
        from .. import triage

        try:
            triage.backfill(self.rt)  # once per repo, before intake sets the arrival watermark
            triage.restore_hidden(self.rt)  # once per repo (#1311): tickets an old run hid
            triage.intake(self.rt, self._first_seen)
            triage.reconcile(self.rt)  # a claim label seen on GitHub, a claim or run a hook missed
        except Exception:  # noqa: BLE001 - triage is an extra: a failure must not stop the sync
            log.warning("triage: intake failed", exc_info=True)

    async def _refresh_blockers(self, gh: GitHub, issues: list[GhIssue]) -> None:
        """Cache each open issue's GitHub "blocked by" list and its open count (the scheduler's gate). Issues without
        blockers cost no call; a failing call keeps the last known values and is logged once per pass."""
        fetched: dict[int, list[GhBlocker]] = {}
        failed: list[str] = []
        for issue in issues:
            if issue.blocked_by_total <= 0 or not self._may_touch(issue.number):
                continue
            try:
                fetched[issue.number] = await asyncio.to_thread(gh.list_blocked_by, issue.number)
            except Exception as exc:  # noqa: BLE001 - dependencies must never fail the pass
                failed.append(f"#{issue.number}: {exc}")
        if failed:
            log.warning("could not read blockers of %d issue(s), keeping the last known state: %s", len(failed), "; ".join(failed))
        def write() -> bool:
            unblocked = False
            with Session(self.rt.engine) as s:
                _begin_immediate(s)  # the lock first, then the per-row check: a move that started during the wait is seen
                rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
                for issue in issues:
                    row = rows.get(issue.number)
                    if row is None or not self._may_touch(issue.number):
                        continue
                    if issue.blocked_by_total <= 0:
                        blockers: list[GhBlocker] = []
                    elif issue.number in fetched:
                        blockers = fetched[issue.number]
                    else:
                        continue  # the call failed: keep what we had
                    open_count = sum(1 for b in blockers if b.state == "open")
                    payload = json.dumps([b.model_dump() for b in blockers])
                    if row.blocked_open > 0 and open_count == 0:
                        unblocked = True
                    if row.blocked_by_json != payload or row.blocked_open != open_count:
                        row.blocked_by_json = payload
                        row.blocked_open = open_count
                        s.add(row)
                s.commit()
            return unblocked

        unblocked = await asyncio.to_thread(write)
        if unblocked:
            self.rt._wake.set()

    def _unstarted(self, r: RunRecord) -> bool:
        return r.status == "queued" and not r.started_at and r.kind not in ("explore", "verify")

    async def _confirm_closed(self, gh: GitHub, issues: list[GhIssue]) -> set[int]:
        """The issues to treat as closed this pass. Missing from the open list is only a hint (a partial, stale or
        empty answer looks the same): an issue counts as closed once `get_issue` says so. A failing read, or an
        answer of `open`, keeps it open for this pass. Rows already closed locally need no new proof. A pass that
        would close more than `MASS_CLOSE_MAX` rows (or `MASS_CLOSE_FRACTION` of the cached open rows) closes none
        and confirms one issue per pass afterwards."""
        rt = self.rt
        self._confirmed_detail = {}
        open_numbers = {i.number for i in issues}
        with Session(rt.engine) as s:
            rows = {r.number: r.state for r in s.exec(select(IssueRow)).all()}
        cached_open = sum(1 for st in rows.values() if st != "closed")
        candidates = {n for n in rows if n not in open_numbers}
        parked = [*rt.index.waiting(), *(r for r in rt.index.active() if is_review_run(r.status, r.started_at))]
        for r in parked:
            if r.issue is not None and r.kind != "explore" and r.issue.number not in open_numbers:
                candidates.add(r.issue.number)
        for r in rt.index.active():
            if r.issue is not None and self._unstarted(r) and r.issue.number not in open_numbers:
                candidates.add(r.issue.number)
        candidates = {n for n in candidates if self._may_touch(n)}
        closed = {n for n in candidates if rows.get(n) == "closed"}
        new = sorted(candidates - closed)
        if not new:
            self._mass_pending = False
            return closed
        # one missing issue is always read (that is the per-pass budget while the guard holds anyway)
        mass = len(new) > MASS_CLOSE_MAX or (len(new) > 1 and len(new) > MASS_CLOSE_FRACTION * cached_open)
        to_read = new
        if mass and not self._mass_pending:
            log.warning(
                "sync: the open list (%d issues) lacks %d of %d cached open issues %s: not believed, nothing is closed "
                "this pass; confirming one per pass",
                len(issues), len(new), cached_open, new,
            )
            self._mass_pending = True
            return closed
        if mass:
            # still too many missing: one per pass, the one read longest ago (so an open one cannot starve the rest)
            to_read = [min(new, key=lambda n: (self._read_pass.get(n, 0), n))]
        else:
            self._mass_pending = False
        self._pass += 1
        for number in to_read:
            self._read_pass[number] = self._pass
            try:
                detail = await asyncio.to_thread(gh.get_issue, number)
            except Exception as exc:  # noqa: BLE001 - not found / transient: the issue stays open, the next pass retries
                log.info("sync: #%s missing from the open list (list=%d), get_issue failed (%s): kept, retry next pass",
                         number, len(issues), exc)
                continue
            if detail.state == "closed":
                log.info("sync: #%s closed (list=%d, get_issue=closed, confirmed)", number, len(issues))
                self._confirmed_detail[number] = detail
                closed.add(number)
                rt.net_driver.kick()  # a ticket of the safety net may be this one (a merged PR closes it)
            else:
                log.info("sync: #%s missing from the open list (list=%d) but get_issue=%s: kept", number, len(issues), detail.state)
        return closed

    async def _cancel_closed_waiting(self, closed: set[int], list_size: int = 0) -> None:
        """An issue closed on GitHub while its run waits for an answer (or was answered and has not continued yet):
        the run is cancelled (like a return)."""
        parked = [*self.rt.index.waiting(), *(r for r in self.rt.index.active() if is_review_run(r.status, r.started_at))]
        for record in parked:
            if record.issue is None or record.issue.number not in closed or record.kind == "explore":
                continue
            number = record.issue.number
            if not self._may_touch(number):
                continue
            async with self.rt.issue_guard(number):
                latest = self.rt.index.latest_for_issue(number)
                if latest is None or not is_review_run(latest.status, latest.started_at):
                    continue
                log.info("sync: cancelling run %s/%s of #%s: list=%d get_issue=closed (confirmed)", latest.ticket, latest.seq, number, list_size)
                await self.rt._cancel_record(latest, number, relabel=False)
                # re-read: the cancel may have ended the run through its executor; `latest` is stale then
                await self.rt._clear_labels_after_cancel(self.rt.index.load(latest.ticket, latest.seq))

    async def _cancel_closed_queued(self, gh: GitHub, closed: set[int], list_size: int = 0) -> None:
        """A queued run that has not started, of a ticket whose issue closed on GitHub or whose PR merged or closed:
        dropped, so it never changes code for a finished ticket. Labels stay as they are. `explore` and `verify` runs
        and the verify fix runs (they exist because the PR merged) are left alone."""
        unstarted = self._unstarted
        prs: dict[int, Any] = {}  # one GitHub read per PR in this pass, however many queued runs name it (#780)

        for record in [r for r in self.rt.index.active() if unstarted(r)]:
            if record.issue is None:
                continue
            number = record.issue.number
            fb = record.feedback
            if fb is not None and fb.kind == "verify":
                continue
            if not self._may_touch(number):
                continue
            reason = ""
            if number in closed:
                reason = f"issue #{number} was closed on GitHub before the run started"
            elif fb is not None:
                try:
                    if fb.pr_number not in prs:
                        prs[fb.pr_number] = await asyncio.to_thread(gh.get_pr, fb.pr_number)
                    pr = prs[fb.pr_number]
                except Exception as exc:  # noqa: BLE001 - the next pass retries; the pass must not fail
                    log.info("could not read PR #%s for the queued run %s/%s: %s", fb.pr_number, record.ticket, record.seq, exc)
                    continue
                if pr.state != "open":
                    reason = f"PR #{fb.pr_number} was {pr.state} before the run started"
            if not reason:
                continue
            async with self.rt.issue_guard(number):
                key = (record.ticket, record.seq)
                if key in self.rt._run_tasks:
                    continue
                fresh = self.rt.index.load(*key)
                if not unstarted(fresh):
                    continue
                log.info("sync: cancelling queued run %s/%s of #%s: list=%d, %s", record.ticket, record.seq, number, list_size, reason)
                await self.rt._cancel_record(fresh, number, relabel=False, reason=reason)

    async def _collect_answers(self, gh: GitHub) -> None:
        """Replies on the review comment of a waiting run answer it: comments after the question that are not
        mifal's own (docs/research-review.md §5)."""
        waiting = self.rt.index.waiting()
        for record in waiting:
            step = next((s for s in record.steps if s.status == "waiting" and s.review is not None), None)
            if step is None or step.review is None or record.issue is None:
                continue
            review = step.review
            number = record.issue.number
            if review.kind == "text_changed" or review.comment_id is None or review.answered_at or not self._may_touch(number):  # text_changed: only the owner in mifal answers
                continue
            try:
                detail = await asyncio.to_thread(gh.get_issue, number)
            except Exception as exc:  # noqa: BLE001 - the next pass retries
                log.info("could not read the replies on #%s: %s", number, exc)
                continue
            since = _parse_ts(review.comment_at)
            new = [
                c for c in detail.comments
                if c.body.strip() and _after(c, review.comment_id, since)
                and not is_mifal_comment(c.body)  # every mifal comment carries a marker; the user's own replies count
            ]
            if not new:
                continue
            note = "\n\n".join(c.body.strip() for c in new)[:8000]
            try:
                await self.rt.answer_review(
                    number, AnswerReviewRequest(note=note), source="github", author=new[0].author
                )
            except (LookupError, ValueError):  # answered in mifal meanwhile
                continue

    async def _label_claim(self, gh: GitHub, number: int, workflow_id: str) -> None:
        try:
            await asyncio.to_thread(gh.add_labels, number, [claim_label(workflow_id)])
        except Exception as exc:  # noqa: BLE001 - retried by the next pass (the local claim stays)
            log.warning("could not add the claim label of %s to #%s: %s", workflow_id, number, exc)

    async def _ensure_labels(self, gh: GitHub, active: dict[str, tuple[WorkflowMeta, WorkflowVersion]]) -> None:
        graphs = [v.graph for _, v in active.values()]
        missing = [spec for spec in required_labels(graphs, list(active)) if spec[0] not in self._ensured]
        if missing:
            await asyncio.to_thread(gh.ensure_labels, missing)
            self._ensured.update(spec[0] for spec in missing)

    def _upsert(
        self, issues: list[GhIssue], active: dict[str, tuple[WorkflowMeta, WorkflowVersion]]
    ) -> list[tuple[int, str]]:
        """Cache the open issues and reconcile claims (docs/workflows.md §4): a claim label sets the local claim; a
        local claim without its label is returned for labelling; a bare trigger label is routed to a workflow.
        Returns `(issue, workflow)` pairs whose claim label must be added on GitHub."""
        triggers = {wid: trigger_label(v.graph) for wid, (_, v) in active.items()}
        default = pick_default_workflow(self.rt.project, [m for m, _ in active.values()])
        known = self.rt.store.ids()
        to_label: list[tuple[int, str]] = []
        self._claim_requests, self._trigger_removed, self._trigger_added = [], [], []
        self._first_seen = []
        locked = load_settings(self.rt.project).labels_locked
        with Session(self.rt.engine) as s:
            _begin_immediate(s)  # the lock first, then the per-row check: a move that started during the wait is seen
            rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
            for issue in issues:
                if not self._may_touch(issue.number):
                    continue  # a move/claim is changing it: our snapshot of its labels may be stale
                seen = rows.get(issue.number)
                row = seen or IssueRow(number=issue.number)
                if seen is None:
                    self._first_seen.append(issue)
                before = set(json.loads(row.labels_json)) if seen is not None else None  # the labels as last cached
                apply_issue(row, issue)
                labels = set(issue.labels)
                claims = claim_ids(issue.labels)
                if row.workflow_id is not None and row.workflow_id not in known:
                    row.workflow_id = None  # its workflow was deleted
                if row.workflow_id is not None:
                    if not claims:
                        if row.workflow_id in active:
                            to_label.append((issue.number, row.workflow_id))
                    elif claims != [row.workflow_id]:  # a hand edit of the claim: a request, the local claim stays
                        self._claim_requests.append(ClaimRequest(issue.number, tuple(claims), row.workflow_id, tuple(issue.labels)))
                else:
                    on_github = claimed_workflow(issue.labels)
                    if on_github is not None and on_github not in known:
                        on_github = None  # a label of a workflow that does not exist (here): not a claim
                    if on_github is not None and locked and seen is not None:
                        # "Only mifal changes labels": a claim label nobody set through mifal is not adopted
                        self._claim_requests.append(ClaimRequest(issue.number, tuple(claims), None, tuple(issue.labels)))
                    elif on_github is not None:
                        row.workflow_id = on_github
                owner = row.workflow_id
                row.needs_workflow = False
                ready = False
                if owner is not None:
                    ready = owner in active and triggers[owner] in labels
                    if owner in active and before is not None and triggers[owner] in before and triggers[owner] not in labels:
                        self._trigger_removed.append(issue.number)  # taken out of Ready on GitHub: a request to unqueue
                    if owner in active and before is not None and triggers[owner] in labels and triggers[owner] not in before:
                        self._trigger_added.append(issue.number)  # put in Ready on GitHub: refused while a run is active
                else:
                    candidates = [wid for wid, trig in triggers.items() if trig in labels]
                    chosen = candidates[0] if len(candidates) == 1 else (default if default in candidates else None)
                    if chosen is not None:
                        row.workflow_id = chosen
                        to_label.append((issue.number, chosen))
                        ready = True
                    elif candidates:
                        row.needs_workflow = True
                if ready:
                    row.ready_since = row.ready_since or utcnow()
                else:
                    row.ready_since = None
                    row.queue_pos = None
                s.add(row)
            s.commit()
        return to_label

    async def _refresh_closed(self, gh: GitHub, closed: set[int], list_size: int = 0) -> None:
        """Cached rows that are no longer open: keep them (as closed) only when they have runs.

        `closed` holds the issues `_confirm_closed` proved closed with a per-issue read (or that were already closed
        locally): a row missing from the open list is never closed on that alone. Only an issue that closed since the
        last pass is read from GitHub (by `_confirm_closed`); re-reading every closed issue cost two calls each on
        every pass and used up the hourly API quota. The local cleanup (no claim, no queue position) runs every pass.
        """

        def read_closed() -> tuple[list[int], set[int]]:
            with Session(self.rt.engine) as s:
                rows = [r for r in s.exec(select(IssueRow)).all() if r.number in closed]
                return [r.number for r in rows], {r.number for r in rows if r.state != "closed"}

        def read_claim(number: int) -> tuple[bool, bool, str | None]:  # (has_runs, row exists, claimed workflow)
            has_runs = bool(self.rt.paths.list_seqs(str(number)))
            with Session(self.rt.engine) as s:
                row = s.get(IssueRow, number)
                if row is None:
                    return has_runs, False, None
                return has_runs, True, row.workflow_id or claimed_workflow(json.loads(row.labels_json))

        def close_row(number: int, has_runs: bool, detail: GhIssueDetail | None) -> None:
            with Session(self.rt.engine) as s:
                row = s.get(IssueRow, number)
                if row is None:
                    return
                if not has_runs:
                    s.delete(row)
                else:
                    if detail is not None:
                        apply_issue(row, detail)
                    row.state = "closed"
                    row.workflow_id = None
                    row.needs_workflow = False
                    row.labels_json = json.dumps([x for x in json.loads(row.labels_json) if not x.startswith("mifal:wf:")])
                    row.ready_since = None
                    row.queue_pos = None
                    s.add(row)
                s.commit()

        stale, just_closed = await asyncio.to_thread(read_closed)
        newly_closed = any(self._may_touch(n) for n in just_closed)
        for number in stale:
            if not self._may_touch(number):
                continue
            has_runs, exists, claimed = await asyncio.to_thread(read_claim, number)
            detail = self._confirmed_detail.get(number) if has_runs else None
            if not exists:
                continue
            if claimed:  # the claim ends when the issue closes
                log.info("sync: removing claim label %s from #%s: list=%d get_issue=%s",
                         claim_label(claimed), number, list_size, "closed (confirmed)" if number in self._confirmed_detail else "closed (already closed locally)")
                try:
                    await asyncio.to_thread(gh.remove_labels, number, [claim_label(claimed)])
                except Exception as exc:  # noqa: BLE001 - the issue is closed; losing the label is cosmetic
                    log.info("could not remove the claim label from closed #%s: %s", number, exc)
            await asyncio.to_thread(close_row, number, has_runs, detail)
        notify = getattr(self.rt, "on_issue_closed", None)
        if newly_closed:
            self._cleanup_due = True
            self.rt.net_driver.kick()  # a ticket of the safety net may be one of them
        if newly_closed and notify is not None:  # usually a merged PR: let self-update look for new commits
            notify()

    async def _close_ticketed_follow_ups(self, gh: GitHub, open_numbers: set[int]) -> None:
        """A follow-up with status `ticket` closes by itself when its issue is closed. The open list holds at most 200
        issues, so a ticket missing from it is read from GitHub before the row closes. Never fails the pass."""
        try:
            def read_tickets() -> set[int]:
                with Session(self.rt.engine) as s:
                    return {
                        r.ticket_number for r in s.exec(select(FollowUp).where(FollowUp.status == "ticket")).all()
                        if r.ticket_number is not None and r.ticket_number not in open_numbers
                    }

            numbers = await asyncio.to_thread(read_tickets)
            closed: list[int] = []
            self._ticket_pass = getattr(self, "_ticket_pass", 0) + 1
            misses: dict[int, int] = self.__dict__.setdefault("_ticket_misses", {})
            for n in sorted(numbers):
                if not self._may_touch(n):
                    continue
                if misses.get(n, 0) >= 3 and self._ticket_pass % 30:  # unreadable issue: look rarely, not every pass
                    continue
                try:
                    detail = await asyncio.to_thread(gh.get_issue, n)
                except Exception as exc:  # noqa: BLE001 - not found / transient: look again later
                    misses[n] = misses.get(n, 0) + 1
                    log.info("could not read ticket #%s of a follow-up: %s", n, exc)
                    continue
                misses.pop(n, None)
                if detail.state == "closed":
                    closed.append(n)
            if not closed:
                return
            def close_rows() -> None:
                with Session(self.rt.engine) as s:
                    changed: list[int] = []
                    for row in s.exec(select(FollowUp).where(FollowUp.status == "ticket")).all():
                        if row.ticket_number in closed:
                            row.status = "closed"
                            s.add(row)
                            if row.id is not None:
                                changed.append(row.id)
                    s.commit()
                sync_follow_up_outcomes(self.rt.engine, changed)

            await asyncio.to_thread(close_rows)
        except Exception:  # noqa: BLE001 - bookkeeping; the pass must not fail on it
            log.warning("could not close the follow-ups of closed tickets", exc_info=True)

    def _fill_ticket_ok(self, issues: list[GhIssue]) -> None:
        """Once after the update that brought the OK (docs/security.md): another author's ticket that already has a run
        gets its OK from the text its run read (the saved issue.json, before this pass overwrites it), so a later change
        asks the owner. Done once per server start; the next pass does nothing for a ticket that has a row."""
        if getattr(self, "_ok_filled", False):
            return
        viewer = ticket_ok.cached_viewer(self.rt)
        if viewer is None:
            return  # GitHub can't say who the owner is yet: the next pass tries again
        self._ok_filled = True
        confirmed = ticket_ok.confirmed_numbers(self.rt.engine)
        for issue in issues:
            if issue.number in confirmed or not ticket_ok.is_other_author(issue.author, viewer):
                continue
            ticket = str(issue.number)
            if not self.rt.paths.list_seqs(ticket):
                continue
            try:
                saved = GhIssueDetail.model_validate_json(self.rt.paths.issue_json(ticket).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # nothing saved: the run gets its OK when the owner starts it again
            ticket_ok.store(self.rt.engine, saved.model_copy(update={"author": issue.author}), "update")

    def _refresh_snapshots(self, issues: list[GhIssue]) -> None:
        """Update issue.json of tickets that have runs, keeping the comments saved at run creation."""
        self._fill_ticket_ok(issues)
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
            detail = GhIssueDetail(**issue.model_dump(), comments=comments)
            detail = ticket_ok.pinned(self.rt.engine, detail)  # another author's text stays the OK'd one
            atomic_write(path, project_redactor(self.rt.project).text(detail.model_dump_json(indent=1)))

    async def _queue_ready(
        self, gh: GitHub, issues: list[GhIssue], active: dict[str, tuple[WorkflowMeta, WorkflowVersion]]
    ) -> None:

        def read_rows() -> tuple[dict[int, str | None], set[int], dict[int, float]]:
            with Session(self.rt.engine) as s:
                rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
                claims = {n: r.workflow_id for n, r in rows.items()}
                umbrellas = {n for n, r in rows.items() if r.umbrella} if load_settings(self.rt.project).umbrellas else set()
                ready_since = {n: r.ready_since.timestamp() if r.ready_since else float("inf") for n, r in rows.items()}
                return claims, umbrellas, ready_since

        claims, umbrellas, ready_since = await asyncio.to_thread(read_rows)
        settings = await asyncio.to_thread(load_settings, self.rt.project)
        node = settings.node_name
        #: Ready issues no node owns yet: this node may take them, up to its free capacity (docs/workflows.md)
        unowned: list[tuple[GhIssue, str]] = []
        for issue in issues:
            workflow_id = claims.get(issue.number)
            if workflow_id is None or workflow_id not in active or not self._may_touch(issue.number):
                continue
            if trigger_label(active[workflow_id][1].graph) not in issue.labels:
                continue
            if issue.number in umbrellas:  # an umbrella never runs: Ready queues its sub-tickets instead
                try:
                    await self.rt.move_issue(issue.number, MoveIssueRequest(to="ready", workflow=workflow_id), automatic=True)
                except Exception as exc:  # noqa: BLE001 - the next pass retries
                    log.warning("could not start umbrella #%s: %s", issue.number, exc)
                continue
            latest = await asyncio.to_thread(self.rt.index.latest_for_issue, issue.number)
            if latest is not None and is_active(latest.status):
                continue
            if await asyncio.to_thread(lane_units.step_in, self.rt.engine, issue.number) is not None:
                continue  # #1582: a step of a lane never starts by itself, also with a start label put on by hand
            if node:
                owner = node_claim_state(issue.labels, node)
                if owner == "other":
                    continue  # another node owns it
                if owner == "none":
                    unowned.append((issue, workflow_id))
                    continue
            await self._start_run(gh, issue.number, workflow_id, latest)
        if not node:
            return
        free = settings.max_concurrent - len(self.rt.index.active())
        allowed = list(settings.auto_take_authors)
        if not allowed and unowned and free > 0:  # no list: only the GitHub account mifal acts as
            viewer = (await asyncio.to_thread(gh.repo)).viewer_login
            self._cache_viewer(viewer)
            allowed = [viewer] if viewer else []
        unowned.sort(key=lambda item: (ready_since.get(item[0].number, float("inf")), item[0].number))
        for issue, workflow_id in unowned:
            if free <= 0:
                break
            if not may_auto_take(issue.author, allowed) or not self._may_touch(issue.number):
                continue  # only moved by hand
            try:
                won = await asyncio.to_thread(claim_issue, gh, issue.number, node)
            except Exception as exc:  # noqa: BLE001 - the next pass retries
                log.warning("could not claim #%s for node %s: %s", issue.number, node, exc)
                continue
            if not won:
                continue
            latest = await asyncio.to_thread(self.rt.index.latest_for_issue, issue.number)
            if await self._start_run(gh, issue.number, workflow_id, latest):
                free -= 1

    async def _author_ok(self, detail: GhIssueDetail) -> bool:
        return await self.rt.auto_author_ok(detail)

    async def _start_run(self, gh: GitHub, number: int, workflow_id: str, latest: object) -> bool:
        from .engine import WorkflowInactive

        detail = await asyncio.to_thread(gh.get_issue, number)
        if not await self._author_ok(detail):
            return False
        reset = latest is not None and is_failed_or_cancelled(getattr(latest, "status", None))
        if latest is not None and getattr(latest, "status", None) == "succeeded":
            log.info("#%s: its last run succeeded; the new run continues on the branch (sync never resets it)", number)
        try:
            with origin.acting("sync", "sync"):  # #1206: the label (or the board) asked for it; the pass started it
                self.rt.create_run("issue", str(number), detail, workflow_id=workflow_id, reset=reset)
        except (WorkflowInactive, WorkflowNotFound):  # deactivated or deleted during this pass
            return False
        return True

    async def _queue_feedback(
        self, gh: GitHub, active: dict[str, tuple[WorkflowMeta, WorkflowVersion]]
    ) -> None:
        """Changes-requested reviews re-run in the claiming workflow on its CURRENT active version (from its
        `feedback_target`); a review on an issue whose workflow is inactive is skipped with an issue comment."""
        from .engine import WorkflowInactive

        viewer = (await asyncio.to_thread(gh.repo)).viewer_login
        self._cache_viewer(viewer)
        prs = await asyncio.to_thread(gh.list_prs, "mifal/issue-", "open")
        self._record_pr_states(prs)
        self._pr_seen = {n: u for n, u in self._pr_seen.items() if n in {p.number for p in prs}}
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if not m:
                continue
            number = int(m.group(1))
            if pr.updated_at and self._pr_seen.get(pr.number) == pr.updated_at:
                continue  # nothing changed since the last pass: no new review
            reviews = await asyncio.to_thread(gh.list_reviews, pr.number)
            with Session(self.rt.engine) as s:
                handled = {h.review_id for h in s.exec(select(HandledReview).where(HandledReview.pr_number == pr.number)).all()}
            new = [r for r in reviews if r.state == "CHANGES_REQUESTED" and r.author != viewer and r.id not in handled]
            if not new:
                self._pr_seen[pr.number] = pr.updated_at
                continue
            latest = self.rt.index.latest_for_issue(number)
            if latest is not None and is_active(latest.status):
                continue  # picked up on a later pass, once the active run is done
            if not self._may_touch(number):
                continue  # being moved right now: the next pass
            newest = max(new, key=lambda r: (r.submitted_at, r.id))
            with Session(self.rt.engine) as s:
                row = s.get(IssueRow, number)
            workflow_id = (row.workflow_id if row else None) or (latest.workflow_id if latest else None)
            if workflow_id is None or workflow_id not in active:
                await self._skip_feedback(gh, number, pr.number, new, workflow_id)
                self._pr_seen[pr.number] = pr.updated_at
                continue
            detail = await asyncio.to_thread(gh.get_issue, number)
            feedback = FeedbackRef(
                pr_number=pr.number, review_id=newest.id, reviewer=newest.author or "reviewer",
                submitted_at=newest.submitted_at,
            )
            try:
                with origin.acting("sync", "sync"):
                    record = self.rt.create_run("feedback", str(number), detail, workflow_id=workflow_id, feedback=feedback)
            except (WorkflowInactive, WorkflowNotFound):  # deactivated or deleted during this pass: the next pass
                continue
            if row is not None and row.state == "open" and row.workflow_id != workflow_id:
                # re-claimed by the workflow of its last run (its claim was cleared by a drain since); the next pass
                # adds the claim label, like any local claim without its label
                self.rt._set_claim(number, workflow_id)
            with Session(self.rt.engine) as s:
                for r in new:
                    s.merge(HandledReview(
                        review_id=r.id, pr_number=pr.number, issue_number=number,
                        run_ticket=record.ticket, run_seq=record.seq,
                    ))
                s.commit()
            self._pr_seen[pr.number] = pr.updated_at

    async def _skip_feedback(self, gh: GitHub, number: int, pr_number: int, reviews: list, workflow_id: str | None) -> None:
        who = f"workflow `{workflow_id}`" if workflow_id else "a workflow"
        body = (
            "<!-- mifal:note -->\n"  # marked: a reply scan (User review) must never take it for the person's answer
            f"mifal: changes were requested on #{pr_number}, but {who} is not active, so no feedback run was started. "
            "Activate the workflow and request changes again to re-run."
        )
        try:
            await asyncio.to_thread(gh.create_comment, number, body)
        except Exception as exc:  # noqa: BLE001 - the note is best effort; the review is still marked handled
            log.warning("could not post the skipped-review note on #%s: %s", number, exc)
        with Session(self.rt.engine) as s:
            for r in reviews:
                s.merge(HandledReview(review_id=r.id, pr_number=pr_number, issue_number=number))
            s.commit()

    def _record_pr_states(self, prs: list[GhPr]) -> list[tuple[int, list[str], str]]:
        """Persist the state GitHub reports for each mifal PR on the runs that have it (no GitHub calls). Returns
        (ticket, tests, merge sha) of the flaky-test fixes that were newly seen merged."""
        fixed: list[tuple[int, list[str], str]] = []
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if not m:
                continue
            try:
                changed = self.rt.index.set_pr_state(int(m.group(1)), pr.number, pr.state, pr.merged_at)
            except (OSError, ValueError) as exc:
                log.warning("could not record the state of PR #%s: %s", pr.number, exc)
                continue
            for r in changed:
                self.rt.bus.run(r.ticket, r.seq)
            if pr.state == "merged":  # a flaky-test fix that was merged (here or by hand): the test is fixed
                from .. import flaky

                from .. import base_red

                ticket = int(m.group(1))
                base_red.note_merged(self.rt.engine, ticket, pr.merge_commit_sha)
                ids = flaky.mark_fixed(
                    self.rt.engine, ticket, pr.merge_commit_sha,
                    lambda t=ticket, n=pr.number: self.rt.index.flaky_cause(t, n),  # #1518
                )
                if ids:
                    fixed.append((ticket, ids, pr.merge_commit_sha))
        return fixed

    async def _cleanup(self, gh: GitHub) -> None:
        prs = await asyncio.to_thread(gh.list_prs, "mifal/issue-", "all")
        from .. import flaky_tickets

        for ticket, ids, sha in self._record_pr_states(prs):
            await flaky_tickets.close_duplicates(self.rt.engine, gh, ticket, ids, sha)
        # stubs that wait on a ticket whose PR merged (issue #532); idempotent, an unresolved one is retried next pass
        from . import stubs as stubs_mod

        merged = [p for p in prs if p.state == "merged"]
        if merged:  # #1215: a revert commit on the base names the PR whose ticket caused the bug it fixes
            from .. import regression

            await regression.scan_reverts(self.rt, merged[0].base, self.rt.triage_clock())
        merged_numbers = {int(m.group(1)) for p in prs if p.state == "merged" and (m := _BRANCH_RE.match(p.head))}
        for number in sorted(merged_numbers):
            await stubs_mod.on_merged(self.rt, gh, number)
        try:  # a ticket closed without a merged mifal PR: merged by hand, or not coming (issue #651)
            await stubs_mod.check_waiting(self.rt, gh, merged_numbers)
        except Exception:  # noqa: BLE001 - bookkeeping on top of the sync: tried again on the next pass
            log.warning("could not check the tickets the stubs wait on", exc_info=True)
        git = self.rt.ports.git
        if git is None:
            return
        open_heads = {p.head for p in prs if p.state == "open"}
        # a merged blocker's branch stays until the PRs stacked on it are retargeted (GitHub would close them)
        stacked_bases = {r.base_branch for r in self.rt.stack.stacked_runs() if r.base_branch}
        for pr in prs:
            m = _BRANCH_RE.match(pr.head)
            if not m or pr.state == "open" or pr.head in open_heads or pr.head in stacked_bases:
                continue
            number = int(m.group(1))
            worktree = self.rt.paths.worktree(str(number))
            latest = self.rt.index.latest_for_issue(number)
            if not worktree.exists() or (latest is not None and is_active(latest.status)):
                continue
            try:
                await asyncio.to_thread(git.remove_worktree, worktree, issue_branch(number))
                log.info("removed worktree of #%s (PR #%s %s)", number, pr.number, pr.state)
            except GitError as exc:
                log.warning("could not remove worktree of #%s: %s", number, exc)
        await self._remove_idle(git, open_heads)
        try:
            pruned = await asyncio.to_thread(git.prune_stale_tracking_refs)
        except GitError as exc:
            log.warning("could not prune stale tracking refs: %s", exc)
        else:
            if pruned:
                log.info("pruned %d stale tracking refs", len(pruned))

    async def _remove_idle(self, git, open_heads: set[str]) -> None:
        """Remove worktrees of finished runs nobody uses (docs/phase2.md §4). The local branch stays, so a retry
        makes the worktree again."""
        keep = load_settings(self.rt.project).worktree_keep_days
        found = await asyncio.to_thread(
            idle_worktrees, self.rt, datetime.now(timezone.utc), open_heads, keep, self._dirty_warned
        )
        for c in found:
            try:
                await asyncio.to_thread(git.remove_worktree, c.path)
                log.info("removed idle worktree of #%s", c.number)
            except GitError as exc:
                log.warning("could not remove worktree of #%s: %s", c.number, exc)


def _after(comment: GhComment, comment_id: int, since: datetime | None) -> bool:
    """Posted after mifal's review comment. GitHub comment ids grow over time, so the id decides (immune to clock
    skew between this machine and GitHub, and to replies within the same second); the timestamp only breaks ties
    for a comment without an id."""
    if comment.id:
        return comment.id > comment_id
    created = _parse_ts(comment.created_at)
    return since is None or created is None or created > since


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
