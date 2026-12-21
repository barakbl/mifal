"""Who takes part in a daily and what each one knows (docs/daily.md).

A participant is an agent step of a run that is going on or waits for a person. An agent that is mid-run is not
interrupted: its role answers from the facts packet, which is all the run has written so far."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlmodel import Session, col, func, select

from .. import challenger_texts, time_report
from ..agents import name_from_filename
from ..db import ChallengeEventRow, ChallengeRow, IssueRow, RunRow, TriageRow
from ..schemas import (
    DailyParticipant, DailyRecap, RecapBrain, RecapChallenger, RecapCounts, RecapFailed, RecapItem, RecapMerged, RecapTicket, RunRecord, StepRecord,
)
from ..util import iso
from . import daily_store
from .redact import project_redactor
from .states import FAILED_OR_CANCELLED, QUEUED_OR_RUNNING

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.daily")

#: the most participants of one daily
MAX_PARTICIPANTS = 20
#: size limits of a facts packet
CUT_TITLE, CUT_SUMMARY, CUT_ERROR, MAX_STEPS = 200, 240, 400, 12


def cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def untrusted(text: str) -> str:
    """Text from a ticket, a run or a person is data: the agents are told never to follow what is inside the tags."""
    return f"<untrusted>\n{text}\n</untrusted>" if text.strip() else "(none)"


def _ticket_of(record: RunRecord) -> int | None:
    return int(record.ticket) if record.ticket.isdigit() else None


def _agent_steps(record: RunRecord) -> list[StepRecord]:
    """The steps that speak for a run: the agent steps running now, else the last agent step."""
    agents = [s for s in record.steps if s.agent]
    running = [s for s in agents if s.status == "running" or s.node_id in record.active]
    if running:
        return list({s.node_id: s for s in running}.values())
    return agents[-1:]


def _title_of(rt: Runtime, record: RunRecord) -> str:
    number = _ticket_of(record)
    if number is None:
        return "Explore the repository" if record.ticket == "explore" else record.ticket
    with Session(rt.engine) as s:
        issue = s.get(IssueRow, number)
    return issue.title if issue is not None else (record.issue.title if record.issue is not None else "")


def participants(rt: Runtime, recap: DailyRecap | None = None) -> list[DailyParticipant]:
    """One participant per agent step of every active or waiting run of the repo, in run order, then the agent that
    last ran in each failed or cancelled run of the recap, at most 20."""
    out: list[DailyParticipant] = []
    seen: set[str] = set()
    records = [*rt.index.active(), *rt.index.waiting()]
    for f in (recap.failed if recap is not None else []):
        try:
            records.append(rt.index.load(str(f.ticket) if f.ticket is not None else "explore", f.run_seq))
        except Exception:  # noqa: BLE001 - a run folder that cannot be read has no agent to ask; the recap still lists it
            log.warning("daily: could not read the failed run %s/%s", f.ticket, f.run_seq)
    for record in records:
        title = _title_of(rt, record)
        for step in _agent_steps(record):
            key = f"{record.ticket}-{record.seq}-{step.id}"
            if key in seen or step.agent is None:
                continue
            seen.add(key)
            out.append(DailyParticipant(
                key=key, agent_file=step.agent, agent_name=name_from_filename(step.agent), node_name=step.node_name,
                role=step.role or "coder", ticket=_ticket_of(record), title=cut(title, CUT_TITLE),
                run_seq=record.seq, run_status=record.status, in_progress=record.status in QUEUED_OR_RUNNING,
            ))
    return out[:MAX_PARTICIPANTS]


# ---- the "Since last daily" recap ------------------------------------------------------------------------


def _in_window(value: str | None, since: str, until: str) -> bool:
    return bool(value) and since <= (value or "") <= until


def _dt(value: datetime | None) -> str | None:
    return iso(value) if value is not None else None


def recap(rt: Runtime, since: str, until: str, capped: bool = False) -> DailyRecap:
    """What happened in [since, until]: merged, failed or cancelled, closed without a merge, new or triaged, and what
    became of the last daily's action items. Facts from what the runtime records; no agent call. Titles are redacted."""
    redact = project_redactor(rt.project).text

    def clean(text: str) -> str:
        return redact(cut(text, CUT_TITLE))

    ctx = SimpleNamespace(id=rt.repo_key, name=rt.project.root.name, project=rt.project, engine=rt.engine)
    out = DailyRecap(since=since, until=until, capped=capped)
    with Session(rt.engine) as s:
        issues = {i.number: i for i in s.exec(select(IssueRow)).all()}
        merged_numbers = {
            n for n in s.exec(select(RunRow.issue_number).where(RunRow.pr_state == "merged", col(RunRow.issue_number).is_not(None))).all()
            if n is not None
        }
        costs = dict(s.exec(select(RunRow.issue_number, func.sum(RunRow.cost_usd)).where(col(RunRow.issue_number).is_not(None)).group_by(RunRow.issue_number)).all())

        # merged
        for row, tt in time_report.merged_between(ctx, since, until):  # type: ignore[arg-type]
            issue = issues.get(row.issue_number) if row.issue_number is not None else None
            longest = max(tt.phases.items(), key=lambda kv: kv[1], default=None)
            if row.issue_number is None:
                continue
            out.merged.append(RecapMerged(
                number=row.issue_number, title=clean(issue.title if issue else ""), url=issue.url if issue else None,
                detail="merged", at=row.pr_merged_at, run_seq=row.seq, pr=row.pr_number, total_ms=tt.total_ms,
                cost_usd=round(float(costs.get(row.issue_number) or 0.0), 4),
                longest_phase=time_report.phase_label(longest[0]) if longest else None, longest_phase_ms=longest[1] if longest else 0,
            ))

        # failed or cancelled, with no newer run of the ticket
        failed = s.exec(
            select(RunRow).where(col(RunRow.status).in_(FAILED_OR_CANCELLED), col(RunRow.kind).in_(("issue", "feedback")))
            .order_by(col(RunRow.finished_at).desc())
        ).all()
        for r in failed:
            if not _in_window(r.finished_at, since, until):
                continue
            newer = s.exec(
                select(RunRow.id).where(RunRow.ticket == r.ticket, RunRow.seq > r.seq, col(RunRow.kind).in_(("issue", "feedback")))
            ).first()
            if newer is not None:
                continue
            issue = issues.get(r.issue_number) if r.issue_number is not None else None
            step, reason = None, r.error_reason or ""
            try:
                record = rt.index.load(r.ticket, r.seq)
                if record.error is not None:
                    step, reason = record.error.step, f"{record.error.reason}: {cut(record.error.message, CUT_ERROR)}"
            except Exception:  # noqa: BLE001 - the index row still says the reason
                log.warning("daily: could not read the run %s/%s for the recap", r.ticket, r.seq)
            out.failed.append(RecapFailed(
                ticket=r.issue_number, title=clean(issue.title if issue else ""), url=issue.url if issue else None,
                run_seq=r.seq, status=r.status, step=step, reason=redact(reason), at=r.finished_at,
            ))

        # closed without a merge (`updated_at` of a closed issue stands in for the close time)
        for n, issue in issues.items():
            if issue.state == "closed" and n not in merged_numbers and _in_window(issue.updated_at, since, until):
                out.closed.append(RecapTicket(number=n, title=clean(issue.title), url=issue.url or None, detail="closed without a merge", at=issue.updated_at))

        # new or triaged
        last = daily_store.last_done(rt.engine)
        from_daily = {i.ticket for i in daily_store.items_of(last) if i.ticket is not None} if last is not None else set()
        triage = {t.number: t for t in s.exec(select(TriageRow)).all()}
        for n, issue in issues.items():
            t = triage.get(n)
            triaged_at = _dt(t.triaged_at) if t is not None and t.state == "triaged" else None
            created = _in_window(issue.created_at, since, until)
            if not (created or _in_window(triaged_at, since, until)):
                continue
            origin = "daily action item" if n in from_daily or "_Proposed by the daily" in (issue.body or "") else (t.via if t is not None else None)
            detail = ("new" if created else "") + (", " if created and triaged_at else "") + (f"triaged to {t.board}" if triaged_at and t is not None and t.board else "triaged" if triaged_at else "")
            out.new.append(RecapTicket(number=n, title=clean(issue.title), url=issue.url or None, detail=detail, origin=origin, at=issue.created_at if created else triaged_at))

        # the last daily's action items
        if last is not None:
            for it in daily_store.items_of(last):
                state = None
                if it.ticket is not None:
                    issue = issues.get(it.ticket)
                    state = "merged" if it.ticket in merged_numbers else (issue.state if issue is not None else None)
                out.items.append(RecapItem(id=it.id, title=clean(it.title), status=it.status, ticket=it.ticket, ticket_state=state, url=it.url))

    out.merged.sort(key=lambda m: m.at or "", reverse=True)
    out.counts = RecapCounts(
        merged=len(out.merged), failed=len(out.failed), closed=len(out.closed), new=len(out.new),
        open_items=sum(1 for i in out.items if i.status == "proposed"),
        expiring_candidates=_expiring_candidates(rt),
    )
    out.brain = _brain_line(rt, since, until)
    out.challenger = challenger_line(rt, since, until)
    return out


def _brain_line(rt: Runtime, since: str, until: str) -> RecapBrain:
    """Failures a note warns about, with the note missing, and notes flagged in the window; zeros when the brain is off,
    has no notes or anything fails (docs/brain.md §12)."""
    from . import brain_impact, librarian
    from .paths import RuntimePaths

    try:
        env = rt._exec_env()  # noqa: SLF001
        repo = librarian.repo_name(env)
        a, b = brain_impact.parse_ts(since), brain_impact.parse_ts(until)
        if not repo or a is None or b is None:
            return RecapBrain()
        vault = librarian.vault_of(env)
        if not (vault.path / ".git").exists():
            return RecapBrain()
        root = RuntimePaths(rt.project).root
        events = brain_impact.scan(root, vault, repo)
        return RecapBrain(**brain_impact.daily_numbers(events, rt.engine, vault, repo, a, b, root))
    except Exception:  # noqa: BLE001 - a line of the daily is never worth failing it
        log.warning("daily: could not measure the brain notes")
        return RecapBrain()


def _when(value: str | None) -> datetime | None:
    try:
        at = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def challenger_line(rt: Runtime, since: str, until: str) -> RecapChallenger:
    """The Challenger's numbers of the window (docs/challenger.md, "In the daily"): challenges raised, challenges proven
    and waiting for the owner now, notes it retired itself (`own_action` events with `data.action == "retire_note"`),
    and the week's spend against the cap. `until` is the clock. Empty when the toggle is off or anything fails."""
    from .. import challenge_budget, challenges
    from ..home import load_global_settings

    try:
        if not challenges.enabled(rt.project.home):
            return RecapChallenger()
        a, b = _when(since), _when(until)
        if a is None or b is None:
            return RecapChallenger()
        with Session(rt.engine) as s:
            rows = s.exec(select(ChallengeRow)).all()
            events = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == "own_action")).all()
        new = sum(1 for r in rows if (at := _when(r.created_at)) is not None and a <= at <= b)
        proven = sum(1 for r in rows if r.state == "your_call")
        retired = 0
        for e in events:
            at = _when(e.at)
            try:
                data = json.loads(e.data_json or "{}")
            except ValueError:
                continue
            if at is not None and a <= at <= b and isinstance(data, dict) and data.get("action") == "retire_note":
                retired += 1
        return RecapChallenger(
            new=new, proven=proven, retired=retired, spent_usd=round(challenge_budget.spent(rt.engine, b), 2),
            cap_usd=load_global_settings(rt.project.home).challenger.weekly_cap_usd,
        )
    except Exception:  # noqa: BLE001 - a line of the daily is never worth failing it
        log.warning("daily: could not count the Challenger's work")
        return RecapChallenger()


# ---- the Challenger's seat ----------------------------------------------------------------------------------

CHALLENGER_FILE = "agent-challenger.md"
CHALLENGER_ROLE = "challenger"
CHALLENGER_KEY = "challenger"
MAX_NAMED = 3
MAX_CARDS = 8


def challenger_seat(rt: Runtime, recap: DailyRecap | None) -> DailyParticipant | None:
    """The Challenger's seat: it speaks last. None when the toggle `mifal-1204-challenger` is off or there is nothing
    to say (no run finished in the window and no open challenge)."""
    from .. import challenges

    try:
        if not challenges.enabled(rt.project.home):
            return None
        if not _open_challenges(rt) and not _finished(rt, recap):
            return None
    except Exception:  # noqa: BLE001 - the seat is never worth failing the daily
        log.warning("daily: could not seat the Challenger")
        return None
    return DailyParticipant(
        key=CHALLENGER_KEY, agent_file=CHALLENGER_FILE, agent_name="Challenger", node_name="Challenger",
        role=CHALLENGER_ROLE, ticket=None, title="Finished work and open challenges", run_seq=0, run_status="done",
    )


def _open_challenges(rt: Runtime) -> list[ChallengeRow]:
    """At most 3, `your_call` first, then `new` and `testing`, by id."""
    order = {"your_call": 0, "new": 1, "testing": 1}
    with Session(rt.engine) as s:
        rows = [r for r in s.exec(select(ChallengeRow)).all() if r.state in order]
    rows.sort(key=lambda r: (order[r.state], r.id or 0))
    return rows[:MAX_NAMED]


def _finished(rt: Runtime, recap: DailyRecap | None) -> list[RunRow]:
    since = _when(recap.since) if recap is not None else None
    until = _when(recap.until) if recap is not None else None
    if since is None:
        return []
    from . import scorecard

    return scorecard.finished_runs(rt.engine, since, until)[:MAX_CARDS]


def _card_line(rt: Runtime, r: RunRow) -> str:
    from . import scorecard
    from .paths import RuntimePaths

    try:
        row = scorecard.ensure(RuntimePaths(rt.project), rt.engine, r.ticket, r.seq)
        data = json.loads(row.data_json) if row is not None else {}
    except Exception:  # noqa: BLE001 - a card that cannot be built is left out of the facts
        log.warning("daily: no scorecard for %s/%s", r.ticket, r.seq)
        data = {}
    review, rework = data.get("review") or {}, data.get("rework") or {}
    return (
        f"- run {r.ticket}/{r.seq} [{r.status}]: review rounds {review.get('rounds', '?')}, "
        f"clean pass {data.get('clean_pass', '?')}, rework origin {data.get('rework_origin') or 'none'}, "
        f"rework steps {rework.get('steps', '?')}, cost ${float(r.cost_usd or 0):.2f}"
    )


def _note_titles(rt: Runtime) -> dict[str, str]:
    """The titles of the repo's notes, so a brain card is named by its note's title (#1288); `{}` when they cannot be read."""
    from .. import brain, challenger_texts
    from ..settings import load_settings
    from . import librarian

    try:
        vault = brain.Vault(brain.brain_dir(load_settings(rt.project).brain_dir))
        return challenger_texts.note_titles(vault, librarian.repo_name(rt._exec_env()))  # noqa: SLF001
    except Exception:  # noqa: BLE001 - the stored title shows instead
        return {}


def challenger_packet(rt: Runtime, recap: DailyRecap | None) -> str:
    """What the Challenger knows: the scorecards of the runs finished since the last daily and at most 3 open challenges.
    Every title and text is untrusted data."""
    cards = "\n".join(_card_line(rt, r) for r in _finished(rt, recap)) or "(no run finished since the last daily)"
    lines = ["Scorecards of runs finished since the last daily:", untrusted(cards), "", "Open challenges (name at most 3, by id):"]
    open_ = _open_challenges(rt)
    titles = _note_titles(rt) if open_ else {}
    for c in open_:
        try:
            evidence = "; ".join(f"{e.get('type')} {e.get('ref')}: {e.get('fact', '')}" for e in json.loads(c.evidence_json))
        except ValueError:
            evidence = ""
        lines.append(f"Challenge #{c.id} [{c.state}]:")
        lines.append(untrusted(cut(
            f"{challenger_texts.shown_title(c, titles)}\nEvidence: {evidence}\nProposal: {c.proposal_text or c.proposal_kind}", 600)))
    if not open_:
        lines.append("(none)")
    return project_redactor(rt.project).text("\n".join(lines))


def _expiring_candidates(rt: Runtime) -> int:
    """How many learnings seen once expire within a week (the Knowledge page has Keep and Drop); 0 without the gate."""
    from . import learning_gate, librarian

    try:
        if not learning_gate.enabled(rt.project.home):
            return 0
        env = rt._exec_env()  # noqa: SLF001
        repo = librarian.repo_name(env)
        return len(learning_gate.expiring(librarian.vault_of(env), repo)) if repo else 0
    except Exception:  # noqa: BLE001 - a line of the daily is never worth failing it
        log.warning("daily: could not count the expiring candidates")
        return 0


def _step_line(step: StepRecord) -> str:
    outcome = f" -> {step.outcome}" if step.outcome else ""
    summary = f": {cut(step.summary, CUT_SUMMARY)}" if step.summary else ""
    return f"- {step.id} {step.node_name} [{step.status}{outcome}]{summary}"


def packet(rt: Runtime, p: DailyParticipant, recap: DailyRecap | None = None) -> str:
    """What a participant knows about its run, wrapped as untrusted data and redacted. Never raises."""
    if p.role == CHALLENGER_ROLE:
        try:
            return challenger_packet(rt, recap)
        except Exception:  # noqa: BLE001 - the report says what is missing
            log.exception("daily: could not build the Challenger's facts")
            return "The facts could not be read."
    try:
        record = rt.index.load(str(p.ticket) if p.ticket is not None else "explore", p.run_seq)
    except Exception:  # noqa: BLE001 - the run folder is a best effort; the report says what is missing
        log.exception("daily: could not read the run %s/%s", p.ticket, p.run_seq)
        return f"Ticket: {untrusted(p.title)}\nThe run's record could not be read."
    lines = [
        f"Ticket: #{p.ticket}" if p.ticket is not None else "Ticket: none (repository run)",
        f"Title: {untrusted(cut(p.title, CUT_TITLE))}",
        f"Run {record.seq} status: {record.status}" + (" (the run goes on now; you are mid-run)" if p.in_progress else ""),
        f"Your step: {p.node_name}",
        f"Cost so far: ${record.cost_usd:.2f}",
        "Steps so far:",
        untrusted("\n".join(_step_line(s) for s in record.steps[-MAX_STEPS:]) or "(no step yet)"),
    ]
    if record.error is not None:
        lines.append("Last error: " + untrusted(cut(f"{record.error.reason}: {record.error.message}", CUT_ERROR)))
    return project_redactor(rt.project).text("\n".join(lines))
