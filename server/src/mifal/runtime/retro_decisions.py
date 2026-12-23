"""Decisions the person makes become raw brain entries (docs/brain.md §3, "Decisions").

Three answers are a decision: the answers to a Planner's questions, a plan approval that changed the plan (the note
that says what to change), and the approval of a spec or design brief. Each is written as a raw `feedback` entry with
`kind_note: decision` and `trigger: answer` (it qualifies at once); the librarian files it under `decisions/`.
Everything here is best effort: the brain never fails an answer.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from ..schemas import RunRecord, StepRecord
from . import learning_gate, librarian
from .redact import project_redactor

log = logging.getLogger("mifal.decisions")

MAX_DECISIONS = 5
_CAP = 600
#: a reviewed step whose name says it produced a spec or a design brief
_BRIEF_RE = re.compile(r"\b(spec|specification|design|brief)\b", re.IGNORECASE)


def _clip(text: str, cap: int = _CAP) -> str:
    text = " ".join(text.split())
    return text if len(text) <= cap else text[: cap - 1].rstrip() + "…"


def _source_of(record: RunRecord, step: StepRecord) -> StepRecord | None:
    sid = step.review.source_step if step.review is not None else None
    return next((s for s in record.steps if s.id == sid), None) if sid else None


def decisions_of(record: RunRecord, step: StepRecord) -> list[tuple[str, str]]:
    """(title, body) of each decision an answered review holds; [] when it holds none."""
    rv = step.review
    if rv is None or rv.answered_at is None or rv.answer_source != "ui":
        return []  # only an answer given in mifal is the person's: the manager and GitHub comments are not
    issue = f" (ticket #{record.issue.number}: {_clip(record.issue.title, 80)})" if record.issue else ""
    out: list[tuple[str, str]] = []
    if rv.kind == "questions":
        for q, a in zip(rv.questions, rv.answers, strict=False):
            if a.strip():
                out.append((f"Decision: {_clip(q, 100)}", f"The person was asked: {_clip(q)}\n\nThey answered: {_clip(a)}{issue}"))
        if rv.note.strip():
            out.append(("Decision: note on the Planner's questions", f"The person added: {_clip(rv.note)}{issue}"))
        return out[:MAX_DECISIONS]
    if rv.kind != "approval":
        return []
    source = _source_of(record, step)
    note = rv.note.strip()
    if source is not None and source.role == "planner" and note:
        out.append(("Decision: the plan was changed on approval", f"The person approved the plan with this change: {_clip(note)}{issue}"))
    elif source is not None and _BRIEF_RE.search(source.node_name or ""):
        what = note or source.summary or source.node_name
        out.append((
            f"Decision: {_clip(source.node_name, 80)} approved",
            f"The person approved the {source.node_name}: {_clip(what)}{issue}",
        ))
    return out


def file_decisions(env: Any, record: RunRecord, step: StepRecord) -> int:
    """Write the decisions of an answered review to the brain and wake the librarian. The number written. Never raises."""
    try:
        if not learning_gate.enabled(env.project.home):
            return 0
        found = decisions_of(record, step)
        repo = librarian.repo_name(env) if found else None
        if not found or repo is None:
            return 0
        vault, redactor = librarian.vault_of(env), project_redactor(env.project)
        source = f"Source: run {record.ticket}/{record.seq}, step {step.id} {step.node_name}"
        for title, body in found:
            vault.write_raw(
                "feedback", title, f"{body}\n\n{source}", repo=repo, redactor=redactor,
                extra={"kind_note": "decision", "trigger": "answer", "qualified": True, "origin": "owner"},
            )
        env.bus.brain()
        librarian.schedule(env, repo)
        return len(found)
    except Exception as exc:  # noqa: BLE001 - the brain never fails an answer
        log.warning("could not store the decisions of %s/%s: %s", record.ticket, record.seq, exc)
        return 0
