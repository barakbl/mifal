"""Repeated environment problems (docs/repo-knowledge.md §6): the same problem three times in 14 days gets one ticket.

DB-only logic with no GitHub calls, like `flaky.py`; the executor feeds it from `_environment_problem` and acts on what
it says. A problem's signature is its target (the check's kind, or `setup`), the Repair step's cause and the first error
line with paths, numbers, temp folders and hashes removed. Flaky tests are not counted here: the flaky registry owns them."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db import EnvOccurrence, EnvProblemTicket

WINDOW = timedelta(days=14)
THRESHOLD = 3  # occurrences within the window that open the ticket
COMMENT_EVERY = timedelta(days=1)
SETUP = "setup"
MARKER = "<!-- mifal:env-problem:{} -->"
TITLE = "Fix the cause: "
LABELS = ["bug"]
_SAMPLE_CAP = 600
_DIAGNOSIS_CAP = 1500
_BODY_OCCURRENCES = 10

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_TMP = re.compile(r"(?:/private)?/(?:var/folders|tmp)(?:/\S*)?|\btmp[a-z0-9_]{6,}\b", re.I)
_PATH = re.compile(r"(?:~|\.{1,2})?(?:/[^\s/'\"`:()\[\]<>,;]+)+/?|[A-Za-z]:\\[^\s'\"`]+")
_HASH = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,}\b|\b[0-9a-f]{12,}\b", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)*")
_ERROR = re.compile(r"error|fail|not found|cannot|can't|no such|missing|traceback|exception|denied|refused|timed out", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


def normalize(line: str) -> str:
    """The line without what changes between two runs of the same problem. Order matters: temp folders and UUIDs
    first, then paths, then hashes, then numbers."""
    s = _TMP.sub("<tmp>", line)
    s = _UUID.sub("<hash>", s)
    s = _PATH.sub("<path>", s)
    s = _HASH.sub("<hash>", s)
    s = _NUMBER.sub("<n>", s)
    return " ".join(s.split())[:200].lower()


def first_error_line(text: str) -> str:
    """The first line that looks like an error, else the first line with text (fences and rules skipped)."""
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln and not ln.startswith("```") and not set(ln) <= set("-=_*# ")]
    return next((ln for ln in lines if _ERROR.search(ln)), lines[0] if lines else "")


def target_of(kind: str | None, name: str | None, *, is_setup: bool) -> str:
    return SETUP if is_setup else (kind or name or "check")


def signature(target: str, cause: str, line: str) -> str:
    return hashlib.sha1(f"{target}|{cause}|{normalize(line)}".encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Seen:
    count: int
    ticket: int | None = None

    def text(self) -> str:
        """The line for the question and the Repair brief; empty until a ticket exists."""
        if not self.ticket:
            return ""
        return f"Seen {self.count} times in {WINDOW.days} days · fix ticket #{self.ticket} (in Backlog, not started)"


def _counted(s: Session, sig: str, now: datetime) -> list[EnvOccurrence]:
    row = s.get(EnvProblemTicket, sig)
    cutoff = now - WINDOW
    if row is not None and row.since is not None:
        cutoff = max(cutoff, _aware(row.since))
    rows = s.exec(select(EnvOccurrence).where(EnvOccurrence.signature == sig).order_by(EnvOccurrence.at)).all()  # type: ignore[arg-type]
    return [o for o in rows if _aware(o.at) > cutoff]


def lookup(engine: Engine, target: str, line: str, now: datetime | None = None) -> Seen:
    """Before the repair, when the cause is not known yet: what was seen for this target and first line, whatever the cause."""
    now = now or _now()
    norm = normalize(line)
    with Session(engine) as s:
        rows = s.exec(select(EnvOccurrence).where(EnvOccurrence.target == target, EnvOccurrence.line == norm)).all()
        for sig in sorted({o.signature for o in rows}):
            tk = s.get(EnvProblemTicket, sig)
            if tk is not None and tk.number:
                return Seen(len(_counted(s, sig, now)), tk.number)
    return Seen(0)


@dataclass(frozen=True)
class Recorded:
    signature: str
    seen: Seen
    open_ticket: bool  # the count reached the threshold and no ticket is open: open one
    comment: bool  # a ticket is open and today's comment is still due


def record(
    engine: Engine, *, target: str, cause: str, error_text: str, ticket: int, run_seq: int, step_id: str,
    repair: str, diagnosis: str, now: datetime | None = None,
) -> Recorded:
    """Add this occurrence (once per run step) and say what to do about it."""
    now = now or _now()
    first = first_error_line(error_text)
    sig = signature(target, cause, first)
    sample = "\n".join(ln for ln in error_text.splitlines() if ln.strip())[:_SAMPLE_CAP]
    with Session(engine) as s:
        dup = s.exec(select(EnvOccurrence).where(
            EnvOccurrence.signature == sig, EnvOccurrence.ticket == ticket, EnvOccurrence.run_seq == run_seq,
            EnvOccurrence.step_id == step_id,
        )).first()
        if dup is None:
            s.add(EnvOccurrence(
                signature=sig, target=target, cause=cause, line=normalize(first), sample=sample, ticket=ticket,
                run_seq=run_seq, step_id=step_id, at=now, repair=repair[:300], diagnosis=diagnosis[:_DIAGNOSIS_CAP],
            ))
            s.commit()
        count = len(_counted(s, sig, now))
        tk = s.get(EnvProblemTicket, sig)
        has = tk is not None and tk.number > 0
        due = has and (tk.last_comment_at is None or now - _aware(tk.last_comment_at) >= COMMENT_EVERY)  # type: ignore[union-attr]
        return Recorded(sig, Seen(count, tk.number if has and tk else None), count >= THRESHOLD and not has,  # type: ignore[union-attr]
                        bool(due) and dup is None)


def occurrences(engine: Engine, sig: str, now: datetime | None = None) -> list[EnvOccurrence]:
    with Session(engine) as s:
        return _counted(s, sig, now or _now())


def set_ticket(engine: Engine, sig: str, number: int, now: datetime | None = None) -> None:
    now = now or _now()
    with Session(engine) as s:
        tk = s.get(EnvProblemTicket, sig) or EnvProblemTicket(signature=sig)
        tk.number, tk.opened_at, tk.last_comment_at, tk.since = number, now, None, tk.since
        s.add(tk)
        s.commit()


def mark_comment(engine: Engine, sig: str, now: datetime | None = None) -> None:
    with Session(engine) as s:
        tk = s.get(EnvProblemTicket, sig)
        if tk is not None:
            tk.last_comment_at = now or _now()
            s.add(tk)
            s.commit()


def ticket_number(engine: Engine, sig: str) -> int | None:
    with Session(engine) as s:
        tk = s.get(EnvProblemTicket, sig)
        return tk.number if tk is not None and tk.number else None


def ticket_closed(engine: Engine, sig: str, since: datetime) -> None:
    """The fix ticket was closed: occurrences up to `since` stop counting, so three new ones open a new ticket."""
    with Session(engine) as s:
        tk = s.get(EnvProblemTicket, sig) or EnvProblemTicket(signature=sig)
        tk.number, tk.since, tk.last_comment_at = 0, since, None
        s.add(tk)
        s.commit()


def short(target: str, line: str) -> str:
    text = " ".join(line.split()) or "environment problem"
    text = text if len(text) <= 70 else text[:69].rstrip() + "…"
    return f"{text} ({target})"


def ticket_title(target: str, line: str) -> str:
    return TITLE + short(target, line)


def _row(o: EnvOccurrence) -> str:
    when = _aware(o.at).strftime("%Y-%m-%d %H:%M")
    did = o.repair or "no fix"
    return f"- **{when} UTC** · run #{o.ticket}/{o.run_seq}, step `{o.step_id}`: cause `{o.cause}`. The repair: {did}."


def ticket_body(sig: str, occs: list[EnvOccurrence]) -> str:
    last = occs[-1]
    shown = occs[-_BODY_OCCURRENCES:]
    parts = [
        MARKER.format(sig), "",
        f"The same environment problem happened {len(occs)} times in {WINDOW.days} days "
        f"(target `{last.target}`, the kind of check that failed, such as `setup` or a test run; cause `{last.cause}`). Each repeat costs a Repair step and often a wait for the owner, "
        "so this ticket asks for the cause to be fixed. It is in Backlog and mifal does not start it.", "",
        "## Error text (latest occurrence)", "", "```", last.sample.strip() or last.line, "```", "", "## Occurrences", "",
        *[_row(o) for o in shown],
    ]
    diagnoses = [o for o in shown if o.diagnosis.strip()]
    if diagnoses:
        parts += ["", "## Diagnoses", ""]
        for o in diagnoses:
            parts += [f"### run #{o.ticket}/{o.run_seq}", "", o.diagnosis.strip(), ""]
    if last.target == SETUP:
        parts += ["", "A problem in worktree setup may belong in the repo profile: a person decides."]
    return "\n".join(parts).rstrip() + "\n"


def comment_body(o: EnvOccurrence, count: int) -> str:
    return f"Again ({count} times in {WINDOW.days} days):\n\n{_row(o)}"
