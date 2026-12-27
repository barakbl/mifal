"""A ticket's own open questions (issue #1128): the `## Open questions` the writer left undecided, and how each
decision of a plan was made. Pure: no I/O. The format is the Design Studio's (`design_brief`): `## Answers` holds
`- <question> → <answer>`, `→ Coder decides` or `→ Coder decides: <constraint>`."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Literal

from .design_brief import CODER_DECIDES, answers, clip, section_items
from .schemas import Decision, PlannerQuestion

OPEN_HEADING = "## Open questions"
ID_PREFIX = "tq"
CANNOT_ASK_NOTE = "this workflow cannot ask"
State = Literal["answered", "coder_decides", "open"]
_WHERE = {"ui": "mifal", "github": "github", "manager": "manager", "autonomous": "autonomous"}
#: the note of a decision nobody was asked about, in an autonomous umbrella (docs/autonomous-umbrella.md)
AUTONOMOUS_NOTE = "autonomous umbrella: nobody was asked"


@dataclass(frozen=True)
class TicketQuestion:
    id: str
    text: str
    state: State
    answer: str = ""  # state answered: the writer's answer; an open one the owner answered: their reply
    constraint: str = ""  # state coder_decides
    #: an open question the owner was asked in this run: "owner" (answered) or "skipped" (left empty)
    asked: Literal["owner", "skipped"] | None = None
    where: str | None = None
    login: str | None = None
    at: str | None = None

    @property
    def pending(self) -> bool:
        """Still to be asked: open and not yet answered in this run."""
        return self.state == "open" and self.asked is None


def norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def is_ticket_id(qid: str) -> bool:
    return bool(re.fullmatch(rf"{ID_PREFIX}\d+", qid or ""))


def parse(body: str) -> list[TicketQuestion]:
    """The ticket's open questions, each answered, `Coder decides` (with its constraint) or open."""
    given = answers(body or "")
    out: list[TicketQuestion] = []
    for i, text in enumerate(section_items(body or "", OPEN_HEADING), 1):
        qid, ans = f"{ID_PREFIX}{i}", given.get(text, "")
        if ans.lower().startswith(CODER_DECIDES.lower()):
            constraint = ans[len(CODER_DECIDES):].lstrip(" :").strip()
            out.append(TicketQuestion(qid, text, "coder_decides", constraint=constraint))
        elif ans:
            out.append(TicketQuestion(qid, text, "answered", answer=ans))
        else:
            out.append(TicketQuestion(qid, text, "open"))
    return out


def matches(q: PlannerQuestion, t: TicketQuestion) -> bool:
    """The Planner's question is the ticket's: the same id, or the same words."""
    return q.id == t.id or norm(q.question) == norm(t.text) or bool(q.about and norm(q.about) == norm(t.text))


def reply_for(rv: Any, i: int) -> str:
    """The owner's reply to question `i` of a review. A reply with no per-question answer (a GitHub comment) is its note:
    it answers every question of the round."""
    given = [a.strip() for a in rv.answers]
    if any(given):
        return given[i] if i < len(given) else ""
    return (rv.note or "").strip()


def _find_reply(t: TicketQuestion, reviews: list[Any]) -> tuple[str, Any] | None:
    for rv in reversed(reviews):  # the latest answered round wins
        for i, item in enumerate(rv.question_items):
            if item.id == t.id or norm(item.question) == norm(t.text) or (item.about and norm(item.about) == norm(t.text)):
                return reply_for(rv, i), rv
    return None


def resolve(questions: list[TicketQuestion], reviews: list[Any]) -> list[TicketQuestion]:
    """The open questions with the owner's replies from this run's answered `questions` reviews laid over them."""
    out: list[TicketQuestion] = []
    for t in questions:
        found = _find_reply(t, reviews) if t.state == "open" else None
        if found is None:
            out.append(t)
            continue
        reply, rv = found
        if rv.answer_source == "autonomous":  # nobody was asked: the ticket's question is handed over, with the pick as its limit
            out.append(replace(t, state="coder_decides", constraint=reply.strip(), where="autonomous", at=rv.answered_at))
            continue
        out.append(replace(
            t, answer=reply.strip(), asked="owner" if reply.strip() else "skipped",
            where=_WHERE.get(rv.answer_source or "ui", "mifal"), login=rv.answered_by, at=rv.answered_at,
        ))
    return out


def ask_items(pending: list[TicketQuestion], planner_questions: list[PlannerQuestion]) -> list[PlannerQuestion]:
    """One question per pending ticket question: the Planner's version when it asked it (its parts, options,
    recommendation), else the ticket's text with no options (free text is always allowed). The Planner's wording is
    used when it is a real question (ends with a question mark); the ticket's text stays in `about` to match the reply
    (issue #1474)."""
    out: list[PlannerQuestion] = []
    for t in pending:
        mine = next((q for q in planner_questions if matches(q, t)), None)
        if mine is None:
            out.append(PlannerQuestion(id=t.id, question=t.text, about=t.text))
            continue
        wording = mine.question.strip()
        out.append(mine.model_copy(update={
            "id": t.id, "question": wording if wording.endswith("?") else t.text, "about": t.text,
        }))
    return out


# ---- how a decision was made ---------------------------------------------------------------------------------


def label(d: Decision) -> str:
    """The one label of a settled decision ("" for an old decision that records nothing)."""
    by = d.settled_by
    if by == "owner":
        where = {
            "ticket": " in the ticket", "mifal": " in mifal", "manager": " in mifal, from the manager's offer",
            "github": f" on GitHub as @{d.settled_by_login}" if d.settled_by_login else " on GitHub",
        }.get(d.settled_where or "", "")
        return "You answered" + where
    if by == "coder_decides":
        if d.note == AUTONOMOUS_NOTE:
            return "Yours to decide: nobody was asked" + (f"; the pick was: {d.constraint}" if d.constraint else "")
        return "The Coder decided (you handed it over)" + (f": {d.constraint}" if d.constraint else "")
    if by == "skipped":
        return "Skipped: the Planner chose"
    if by == "planner":
        return "The Planner decided" + (f" ({d.note})" if d.note else "")
    return ""


def describe(d: Decision) -> str:
    """`label` plus "from the ticket" for a question of the ticket ("" when nothing is recorded)."""
    text = label(d)
    return f"{text}; from the ticket" if text and d.source == "ticket" else text


def _new_id(decisions: list[Decision]) -> str:
    used = {d.id for d in decisions}
    n = len(decisions) + 1
    while f"d{n}" in used:
        n += 1
    return f"d{n}"


def _ticket_decision(t: TicketQuestion, d: Decision | None, decisions: list[Decision], now: str, cannot_ask: bool) -> Decision | None:
    base = d or Decision(id=_new_id(decisions), title=clip(t.text, 200), choice="", kind="product")
    upd: dict[str, Any] = {"source": "ticket", "question": t.text}
    stamp = base.settled_at or now
    if t.state == "answered":
        upd.update(choice=t.answer, settled_by="owner", settled_where="ticket", settled_at=stamp)
    elif t.state == "coder_decides":
        upd.update(
            choice=base.choice or "The Coder decides", constraint=t.constraint, settled_by="coder_decides",
            settled_where=None, settled_at=stamp,
        )
        if t.where == "autonomous":
            upd["note"] = AUTONOMOUS_NOTE
    elif t.asked == "owner":
        upd.update(
            choice=t.answer, settled_by="owner", settled_where=t.where, settled_by_login=t.login, settled_at=t.at or stamp,
        )
    elif t.asked == "skipped":
        upd.update(
            choice=base.choice or "Planner's best guess (no answer given)", settled_by="skipped", settled_at=t.at or stamp,
        )
    elif cannot_ask:
        upd.update(
            choice=base.choice or "Planner's best guess (this workflow cannot ask)", settled_by="planner", note=CANNOT_ASK_NOTE,
            settled_at=stamp,
        )
    else:
        return d.model_copy(update=upd) if d is not None else None  # being asked right now: nothing settled yet
    return base.model_copy(update=upd)


def settle(
    decisions: list[Decision], tickets: list[TicketQuestion], reviews: list[Any], *, cannot_ask: bool = False, now: str = "",
) -> list[Decision]:
    """Stamp every decision with how it was made (idempotent: run it on every plan). Ticket questions are matched to the
    Planner's decision by their text, else added; the Planner's own decisions are `owner` when the owner answered the
    question asked for them, `skipped` when they left it empty, else `planner`."""
    out = list(decisions)
    claimed: set[str] = set()
    for t in tickets:
        idx = next((i for i, d in enumerate(out) if d.question and norm(d.question) == norm(t.text)), None)
        if idx is None:
            idx = next((i for i, d in enumerate(out) if d.id not in claimed and norm(d.title) == norm(t.text)), None)
        new = _ticket_decision(t, out[idx] if idx is not None else None, out, now, cannot_ask)
        if new is None:
            continue
        if idx is None:
            out.append(new)
            claimed.add(new.id)
        else:
            out[idx] = new
            claimed.add(new.id)
    for i, d in enumerate(out):
        if d.id in claimed or d.source == "ticket":
            continue
        out[i] = _own_decision(d, reviews, now)
    return out


def _own_decision(d: Decision, reviews: list[Any], now: str) -> Decision:
    for rv in reversed(reviews):
        for i, item in enumerate(rv.question_items):
            same = item.id == d.id or (d.title and norm(item.question) == norm(d.title)) or (d.title and item.about and norm(item.about) == norm(d.title))
            if is_ticket_id(item.id) or not same:
                continue
            reply = reply_for(rv, i)
            if rv.answer_source == "autonomous":  # the Planner's own pick, nobody was asked
                return d.model_copy(update={
                    "source": "plan", "settled_by": "planner", "settled_where": None, "note": AUTONOMOUS_NOTE,
                    "settled_at": rv.answered_at or now,
                })
            if reply:
                return d.model_copy(update={
                    "source": "plan", "settled_by": "owner", "settled_where": _WHERE.get(rv.answer_source or "ui", "mifal"),
                    "settled_by_login": rv.answered_by, "settled_at": rv.answered_at or now,
                })
            return d.model_copy(update={"source": "plan", "settled_by": "skipped", "settled_where": None, "settled_at": rv.answered_at or now})
    if d.settled_by is not None and d.source == "plan":
        return d  # an earlier plan's record stands
    return d.model_copy(update={"source": "plan", "settled_by": "planner", "settled_at": d.settled_at or now})
