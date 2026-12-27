"""Run files (`run.json`, `events.jsonl`) and their SQLite index (the `runs` table)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Engine, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select

from .states import FAILED_OR_CANCELLED, LISTED_ACTIVE, LIVE, QUEUED_OR_RUNNING, is_failed_or_cancelled
from ..config import Project
from ..db import RunRow, utcnow
from ..ids import entry_id
from ..risk_diff import effective_risk
from ..schemas import DiffRisk, RunEvent, RunRecord, RunSummary
from ..util import atomic_write, iso
from . import step_time
from .paths import STEP_JSON, RuntimePaths
from .redact import project_redactor

log = logging.getLogger("mifal.runtime")
event_log = logging.getLogger("mifal.run")
_WARN_EVENTS = frozenset({"error", "warning", "limit.hit"})


def now_iso() -> str:
    return iso(datetime.now(timezone.utc))


def save_record(paths: RuntimePaths, record: RunRecord) -> None:
    # summaries and error messages come from agents, checks and GitHub: redact like every other runtime file
    atomic_write(paths.run_json(record.ticket, record.seq), project_redactor(paths.project).text(record.model_dump_json(indent=1)))


def save_step(paths: RuntimePaths, record: RunRecord, step_index: int) -> None:
    step = next(s for s in record.steps if s.index == step_index)
    text = project_redactor(paths.project).text(step.model_dump_json(indent=1))
    atomic_write(paths.step_dir(record.ticket, record.seq, step.id) / STEP_JSON, text)


def append_event(
    paths: RuntimePaths, ticket: str, seq: int, type_: str, message: str, *, refs: list[str] | None = None,
    **data: object,
) -> str:
    """Append a run event (and its log line); returns the event's ID. `refs` link it to related entries."""
    ts = now_iso()
    redactor = project_redactor(paths.project)
    id_ = entry_id("ev", paths.project.root, ticket, seq, ts, type_, redactor.text(message))  # only what is stored
    ev = RunEvent(ts=ts, type=type_, message=message, data=data, id=id_, refs=refs or [])  # type: ignore[arg-type]
    path = paths.events(ticket, seq)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(redactor.text(ev.model_dump_json()) + "\n")
    # the repo's log gets one line per run event (the repo comes from the caller's log context)
    level = logging.WARNING if type_ in _WARN_EVENTS else logging.INFO
    event_log.log(
        level, "#%s run %s: %s: %s", ticket, seq, type_, redactor.text(message),
        extra={"refs": [f"ev:{id_}", *(refs or [])]},
    )
    return id_


def is_review_run(status: str, started_at: object, wait_reason: str | None = None) -> bool:
    """The Review column rule, shared with the hub counts: a waiting run, or a queued continuation.

    A run paused by the Claude usage limit (`wait_reason == "usage_limit"`) waits for the engine, not for the owner,
    so it is not a review run when the caller passes the reason (sync and cancel leave it out: they treat any
    waiting run as parked, so a paused run of a closed issue is still cancelled).

    A queued run with `started_at` set only exists after `Runtime.answer_review` (a new or resumed run is queued
    with no start; a run the engine stopped is `interrupted`), so this needs no run.json."""
    if status == "waiting" and wait_reason == "usage_limit":
        return False
    return status == "waiting" or (status == "queued" and bool(started_at))


def is_withdrawn_feedback(kind: str, status: str, started_at: object) -> bool:
    """A feedback run cancelled, or failed, before it started: it never changed the ticket, so it is not its latest run."""
    return kind == "feedback" and is_failed_or_cancelled(status) and not started_at


def is_cancelled_unstarted(kind: str, status: str, started_at: object) -> bool:
    """An issue run cancelled before it started (a queued ticket held in Backlog): it never did anything, so it does
    not decide the card's column. The record stays for history."""
    return kind == "issue" and status == "cancelled" and not started_at


def latest_runs(rows: Iterable[RunRow], issues: Mapping[int, Any]) -> dict[int, RunRow]:
    """Issue number -> its latest run, over the open `issues` (number -> row with `workflow_id`). The board's rule: a
    withdrawn feedback run is skipped, so is a run of another workflow than the issue's, and a run older than the newest
    cancelled-unstarted run (a retry held in Backlog) is dropped with it."""
    latest: dict[int, RunRow] = {}
    held_seq: dict[int, int] = {}
    for r in rows:
        number = r.issue_number
        issue = issues.get(number) if number is not None else None
        if number is None or issue is None:
            continue
        if is_withdrawn_feedback(r.kind, r.status, r.started_at):
            continue
        if issue.workflow_id is not None and r.workflow_id not in (None, issue.workflow_id):
            continue  # a run from before the issue was moved to this workflow
        if is_cancelled_unstarted(r.kind, r.status, r.started_at):
            held_seq[number] = max(held_seq.get(number, 0), r.seq)
            continue
        if number not in latest or r.seq > latest[number].seq:
            latest[number] = r
    for number, seq in held_seq.items():
        if number in latest and latest[number].seq < seq:
            del latest[number]  # held after that run: the old failure does not decide the card
    return latest


def _iso_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    dt = datetime.fromisoformat(ts)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def end_wait(record: RunRecord, now: datetime | None = None) -> None:
    """The run leaves a User review wait (answered, closed, cancelled): add the wait to `waited_ms`."""
    since = _iso_dt(record.waiting_since)
    if since is not None:
        now = now or datetime.now(timezone.utc)
        record.waited_ms += max(0, int((now - since).total_seconds() * 1000))
    record.waiting_since = None


def run_duration_ms(record: RunRecord, now: datetime | None = None) -> int | None:
    """Working time: started → finished (or now), minus the time spent waiting at User reviews."""
    started = _iso_dt(record.started_at)
    if started is None:
        return None
    now = now or datetime.now(timezone.utc)
    end = _iso_dt(record.finished_at) or now
    waited = record.waited_ms
    since = _iso_dt(record.waiting_since)
    if since is not None and record.finished_at is None:
        waited += max(0, int((now - since).total_seconds() * 1000))
    return max(0, int((end - started).total_seconds() * 1000) - waited)


def summarize(record: RunRecord) -> RunSummary:
    running = sorted((s for s in record.steps if s.status == "running"), key=lambda s: s.index)
    return RunSummary(
        ticket=record.ticket, seq=record.seq, kind=record.kind, status=record.status,
        workflow_id=record.workflow_id, workflow_version=record.workflow_version,
        issue=record.issue, created_at=record.created_at,
        started_at=record.started_at, finished_at=record.finished_at, duration_ms=record.duration_ms,
        cost_usd=record.cost_usd, error=record.error, pr=record.pr, current=[s.node_name for s in running],
        risk=record.risk, risk_diff=record.risk_diff, risk_effective=effective_risk(record.risk, record.risk_diff),
        waiting_step=record.waiting_step, waited_ms=record.waited_ms, verify=record.verify,
        stack_on=record.stack_on, stack_hold=record.stack_hold,
        wait_reason=record.wait_reason, wait_until=record.wait_until, step_time=step_time.view_for(record),
    )


def _row(record: RunRecord) -> RunRow:
    return RunRow(
        ticket=record.ticket, seq=record.seq, kind=record.kind, status=record.status,
        issue_number=record.issue.number if record.issue else None, workflow_id=record.workflow_id,
        created_at=record.created_at, started_at=record.started_at, finished_at=record.finished_at,
        duration_ms=record.duration_ms, cost_usd=record.cost_usd,
        error_reason=record.error.reason if record.error else None,
        pr_number=record.pr.number if record.pr else None, pr_url=record.pr.url if record.pr else None,
        branch=record.branch, current_json=json.dumps(record.active),
        risk_json=record.risk.model_dump_json() if record.risk else None,
        risk_diff_json=record.risk_diff.model_dump_json() if record.risk_diff else None,
        tokens_input=record.tokens.input, tokens_output=record.tokens.output,
        tokens_cache_read=record.tokens.cache_read, tokens_cache_write=record.tokens.cache_write,
        billing=record.billing, workflow_version=record.workflow_version,
        pr_state=record.pr.state if record.pr else None, pr_merged_at=record.pr.merged_at if record.pr else None,
        feedback_kind=record.feedback.kind if record.feedback else None, waited_ms=record.waited_ms,
        stack_on=record.stack_on, stack_held=record.stack_hold is not None, wait_reason=record.wait_reason,
        updated_at=utcnow(),
    )


class RunIndex:
    """Files under `runtime/` are the truth; the `runs` table is rebuilt from them."""

    def __init__(self, project: Project, engine: Engine) -> None:
        self.project = project
        self.engine = engine
        self.paths = RuntimePaths(project)

    def upsert(self, record: RunRecord) -> None:
        # Read-then-insert on UNIQUE(ticket, seq): a second writer can insert the row between the read and the insert.
        # The loser rolls back and goes again; the second read finds the row, so it takes the merge branch.
        for attempt in (1, 2):
            new = _row(record)
            try:
                with Session(self.engine) as s:
                    old = s.exec(
                        select(RunRow).where(RunRow.ticket == record.ticket, RunRow.seq == record.seq)).first()
                    if old is not None:
                        new.id = old.id
                        s.merge(new)
                    else:
                        s.add(new)
                    s.commit()
                return
            except IntegrityError:
                if attempt == 2:
                    raise

    def reindex(self) -> None:
        records: list[RunRecord] = []
        for ticket in self.paths.list_tickets():
            for seq in self.paths.list_seqs(ticket):
                try:
                    records.append(self.load(ticket, seq))
                except (OSError, ValueError):
                    log.warning("skipping unreadable run %s/%s", ticket, seq)
        with Session(self.engine) as s:
            s.exec(delete(RunRow))  # type: ignore[call-overload]
            for r in records:
                s.add(_row(r))
            s.commit()

    def set_pr_state(
        self, issue: int, pr_number: int, state: str, merged_at: str | None = None
    ) -> list[RunRecord]:
        """Record what GitHub says about a PR on every run of the issue that has it (run.json and the index).
        Returns the records that changed; nothing is written when the state is already known."""
        with Session(self.engine) as s:
            rows = list(s.exec(select(RunRow).where(RunRow.ticket == str(issue), RunRow.pr_number == pr_number)).all())
        changed: list[RunRecord] = []
        for record in self._load_rows(rows):
            pr = record.pr
            if pr is None or pr.number != pr_number:
                continue
            new_merged = merged_at if state == "merged" else None
            if pr.state == state and (state != "merged" or pr.merged_at == new_merged or new_merged is None):
                continue
            pr.state = state  # type: ignore[assignment]
            if state == "merged":
                pr.merged_at = new_merged or pr.merged_at or now_iso()
            else:
                pr.merged_at = None
            save_record(self.paths, record)
            self.upsert(record)
            changed.append(record)
        return changed

    def flaky_cause(self, ticket: int, pr: int) -> str:
        """#1518: the `Flaky cause:` line of the latest Coder step with one, over the runs of `ticket` that opened PR `pr`
        (newest run first); "" when there is none. A later round without the line does not lose an earlier one."""
        with Session(self.engine) as s:
            rows = list(s.exec(
                select(RunRow).where(RunRow.ticket == str(ticket), RunRow.pr_number == pr).order_by(col(RunRow.seq).desc())
            ).all())
        for record in self._load_rows(rows):
            for step in reversed(record.steps):
                if step.role == "coder" and step.flaky_cause:
                    return step.flaky_cause
        return ""

    def set_verified_sha(self, ticket: str, seq: int, sha: str) -> None:
        """Record the commit the run's checks now vouch for (after the merge stage rebased and re-tested it)."""
        record = self.load(ticket, seq)
        if record.verified_sha == sha:
            return
        record.verified_sha = sha
        save_record(self.paths, record)
        self.upsert(record)

    def set_diff_risk(self, ticket: str, seq: int, diff_risk: DiffRisk, labels: list[str] | None = None) -> RunRecord:
        """Store a new risk from the diff on the run (after the merge stage pushed a commit with Coder changes)."""
        record = self.load(ticket, seq)
        record.risk_diff = diff_risk
        if labels is not None:
            record.labels = labels
        save_record(self.paths, record)
        self.upsert(record)
        return record

    def remove_ticket(self, ticket: str) -> None:
        """Forget every run of the ticket (the files are the caller's to delete)."""
        with Session(self.engine) as s:
            s.exec(delete(RunRow).where(col(RunRow.ticket) == ticket))  # type: ignore[call-overload]
            s.commit()

    def load(self, ticket: str, seq: int) -> RunRecord:
        try:
            return RunRecord.model_validate_json(self.paths.run_json(ticket, seq).read_text(encoding="utf-8"))
        except ValueError as exc:  # includes pydantic.ValidationError and JSON errors
            raise ValueError(f"invalid run.json for {ticket}/{seq}: {exc}") from exc

    def _load_rows(self, rows: list[RunRow]) -> list[RunRecord]:
        out: list[RunRecord] = []
        for row in rows:
            try:
                out.append(self.load(row.ticket, row.seq))
            except (OSError, ValueError):
                log.warning("indexed run %s/%s has no readable run.json", row.ticket, row.seq)
        return out

    def list(self, ticket: str | None = None, limit: int = 200) -> list[RunSummary]:
        q = select(RunRow).order_by(col(RunRow.created_at).desc(), col(RunRow.seq).desc()).limit(limit)
        if ticket is not None:
            q = q.where(RunRow.ticket == ticket)
        with Session(self.engine) as s:
            rows = list(s.exec(q).all())
        return [summarize(r) for r in self._load_rows(rows)]

    def records_of_kind(self, kind: str, limit: int = 100000, status: str | None = None) -> list[RunRecord]:
        """Every run of one kind (and status), newest first, loaded (not bounded by recency like `list`)."""
        q = select(RunRow).where(RunRow.kind == kind)
        if status is not None:
            q = q.where(RunRow.status == status)
        q = q.order_by(col(RunRow.created_at).desc(), col(RunRow.seq).desc()).limit(limit)
        with Session(self.engine) as s:
            rows = list(s.exec(q).all())
        return self._load_rows(rows)

    def stacked_on(self, number: int) -> list[RunRow]:
        """The latest run row of each issue whose run is stacked on issue `number` (oldest issue first)."""
        q = select(RunRow).where(RunRow.stack_on == number, col(RunRow.kind).not_in(("review", "verify", "umbrella")))
        with Session(self.engine) as s:
            rows = list(s.exec(q).all())
        latest: dict[str, RunRow] = {}
        for r in rows:
            if r.ticket not in latest or r.seq > latest[r.ticket].seq:
                latest[r.ticket] = r
        return sorted(latest.values(), key=lambda r: (int(r.ticket) if r.ticket.isdigit() else 0, r.seq))

    def step_estimate_ms(self, node_id: str, current: RunRecord, limit: int = 5) -> int | None:
        """Median duration of the last `limit` finished, passing test-check steps of `node_id`: this run's earlier
        attempts first, then the repo's most recent runs. None without history."""
        return self._median_step_ms(node_id, current, limit, test_checks_only=True)

    def usual_step_ms(self, node_id: str, current: RunRecord, limit: int = 5) -> int | None:
        """Like `step_estimate_ms` for any kind of step (the board manager's "stuck step" rule)."""
        return self._median_step_ms(node_id, current, limit, test_checks_only=False)

    def fresh_run_estimate(self, ticket: str, limit: int = 5) -> dict[str, float | int] | None:
        """The usual time and cost of a whole run: the median of the last `limit` succeeded issue runs of the repo
        (`duration_ms`, `cost_usd`); None without history."""
        done = [
            s for s in self.list(limit=50)
            if s.kind == "issue" and s.status == "succeeded" and s.duration_ms
        ][:limit]
        if not done:
            return None

        def median(values: list[float]) -> float:
            values = sorted(values)
            mid = len(values) // 2
            return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2

        out: dict[str, float | int] = {"duration_ms": int(median([s.duration_ms or 0 for s in done]))}
        cost = median([s.cost_usd for s in done])
        if cost > 0:
            out["cost_usd"] = round(cost, 2)
        return out

    def _median_step_ms(self, node_id: str, current: RunRecord, limit: int, *, test_checks_only: bool) -> int | None:
        def durations(rec: RunRecord) -> list[int]:
            return [
                st.duration_ms for st in rec.steps
                if st.node_id == node_id and st.status == "succeeded" and st.duration_ms is not None
                and (not test_checks_only or (st.node_type == "check" and st.check_kind == "test"))
            ]

        found = durations(current)[::-1]  # newest first
        if len(found) < limit:
            for summary in self.list(limit=10):
                if (summary.ticket, summary.seq) == (current.ticket, current.seq):
                    continue
                try:
                    rec = self.load(summary.ticket, summary.seq)
                except (OSError, ValueError):
                    continue
                found.extend(durations(rec)[::-1])
                if len(found) >= limit:
                    break
        found = sorted(found[:limit])
        if not found:
            return None
        mid = len(found) // 2
        return found[mid] if len(found) % 2 else (found[mid - 1] + found[mid]) // 2

    def latest_for_issue(self, number: int) -> RunRecord | None:
        """The issue's latest run that carries its state. A `review` run (rerun reviews) never does: it leaves the
        issue's status, board column and retry eligibility as they were. A `verify` run (Prod verify, after the merge)
        does not either: it has its own card state (`BoardCard.verify`). Nor does a feedback run cancelled before it
        started (`is_withdrawn_feedback`): the issue is as it was before that run."""
        q = select(RunRow).where(RunRow.ticket == str(number), col(RunRow.kind).not_in(("review", "verify", "umbrella")))
        q = q.where(or_(
            RunRow.kind != "feedback", col(RunRow.status).not_in(FAILED_OR_CANCELLED),
            col(RunRow.started_at).is_not(None) & (RunRow.started_at != ""),
        ))
        q = q.order_by(col(RunRow.seq).desc()).limit(1)
        with Session(self.engine) as s:
            row = s.exec(q).first()
        return self._load_rows([row])[0] if row else None

    def active_review(self, number: int) -> RunRecord | None:
        """The issue's queued, running or interrupted `review` run, if any."""
        q = select(RunRow).where(
            RunRow.ticket == str(number), RunRow.kind == "review",
            col(RunRow.status).in_(LIVE),
        ).order_by(col(RunRow.seq).desc()).limit(1)
        with Session(self.engine) as s:
            row = s.exec(q).first()
        return self._load_rows([row])[0] if row else None

    def active(self) -> list[RunRecord]:
        """Runs an engine still owns: queued, running, or interrupted by a stopped engine (resumed on restart)."""
        q = select(RunRow).where(col(RunRow.status).in_(LIVE)).order_by(col(RunRow.id))
        with Session(self.engine) as s:
            rows = list(s.exec(q).all())
        return self._load_rows(rows)

    def waiting(self) -> list[RunRecord]:
        """Runs parked at a User review (no executor, no slot; not part of `active`)."""
        q = select(RunRow).where(RunRow.status == "waiting").order_by(col(RunRow.id))
        with Session(self.engine) as s:
            rows = list(s.exec(q).all())
        return self._load_rows(rows)

    def counts(self) -> tuple[int, int]:
        """(running, queued) without reading files."""
        with Session(self.engine) as s:
            rows = s.exec(
                select(RunRow.status, func.count()).where(col(RunRow.status).in_(QUEUED_OR_RUNNING))
                .group_by(RunRow.status)
            ).all()
        by = {status: n for status, n in rows}
        return by.get("running", 0), by.get("queued", 0)

    def active_count(self) -> int:
        """Runs that are queued, running or waiting (for an answer)."""
        with Session(self.engine) as s:
            return int(s.exec(
                select(func.count()).select_from(RunRow).where(col(RunRow.status).in_(LISTED_ACTIVE))
            ).one())

    def has_open_pr(self) -> bool:
        """Some run's PR is open: mifal may still be waiting to merge it."""
        with Session(self.engine) as s:
            return s.exec(select(RunRow.ticket).where(RunRow.pr_state == "open").limit(1)).first() is not None

    def last_update(self) -> str | None:
        with Session(self.engine) as s:
            value = s.exec(select(func.max(RunRow.updated_at))).one()
        return str(value) if value else None
