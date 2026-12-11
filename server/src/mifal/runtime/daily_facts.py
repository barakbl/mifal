"""Who takes part in a daily and what each one knows (docs/daily.md).

A participant is an agent step of a run that is going on or waits for a person. An agent that is mid-run is not
interrupted: its role answers from the facts packet, which is all the run has written so far."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlmodel import Session

from ..agents import name_from_filename
from ..db import IssueRow
from ..schemas import DailyParticipant, RunRecord, StepRecord
from .redact import project_redactor
from .states import QUEUED_OR_RUNNING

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


def participants(rt: Runtime) -> list[DailyParticipant]:
    """One participant per agent step of every active or waiting run of the repo, in run order, at most 20."""
    out: list[DailyParticipant] = []
    seen: set[str] = set()
    for record in [*rt.index.active(), *rt.index.waiting()]:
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


def _step_line(step: StepRecord) -> str:
    outcome = f" -> {step.outcome}" if step.outcome else ""
    summary = f": {cut(step.summary, CUT_SUMMARY)}" if step.summary else ""
    return f"- {step.id} {step.node_name} [{step.status}{outcome}]{summary}"


def packet(rt: Runtime, p: DailyParticipant) -> str:
    """What a participant knows about its run, wrapped as untrusted data and redacted. Never raises."""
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
