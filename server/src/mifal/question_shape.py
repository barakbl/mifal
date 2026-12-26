"""The shape of a question for the owner (issue #1474). Pure: no I/O.

Every question has the same parts in the same order: where we are, what, why it matters, the question, the answers (a
label, what you get, the catch), whether it can be changed later, and last what mifal would pick and why. This module owns
the limits, the check, the merge of a repair and the text in that order; GitHub, the CLI and Telegram all render through it.
A question written before has none of the new fields (`is_shaped` is False) and is shown as it always was."""

from __future__ import annotations

import json
import re

from .schemas import PlannerQuestion, QuestionOption

#: characters; checked here and only described in the JSON schema (a limit in the schema could fail the whole step)
LABEL_MAX = 60
WHERE_MAX = 120
WHAT_MAX = 200
WHY_MAX = 120
QUESTION_MAX = 120
YOU_GET_MAX = 90
CATCH_MAX = 90
CHANGE_NOTE_MAX = 100
PICK_WHY_MAX = 140

#: what Telegram drops first when a message is too long, in this order (`skip` of `lines`)
DROP_ORDER: tuple[str, ...] = ("where", "why", "change", "what")

PARTS_TEXT = (
    "Every question has the same parts, in simple words (no file names, field names or ids unless the question is about "
    "them, and never in the context):\n"
    f"- where_we_are: one sentence, what this ticket is about, for somebody who forgot it (at most {WHERE_MAX} characters).\n"
    f"- what: one or two sentences, what happens today and what has to be decided (at most {WHAT_MAX}).\n"
    f"- why_matters: one sentence, what changes for the owner or what goes wrong with a bad choice (at most {WHY_MAX}).\n"
    f"- question: one sentence that ends with a question mark (at most {QUESTION_MAX}).\n"
    f"- options: 2 to 4 answers. Each has a label of at most {LABEL_MAX} characters, `you_get` (what it gives, at most "
    f"{YOU_GET_MAX}) and `catch` (what it costs, at most {CATCH_MAX}). Every answer has a catch, also the recommended one. "
    "`you_get` and `catch` are neutral: they never say which answer is best.\n"
    "- reversible: true when it is easy to change later; `change_note` says why "
    f"(at most {CHANGE_NOTE_MAX}; required when it is hard to change).\n"
    f"- recommended: the id of your pick, and `recommended_why`, the reason (at most {PICK_WHY_MAX}). The pick is only "
    "shown last and apart from the answers, and only after the owner has answered. Before you write it, check what could "
    "decide the question (the order of the tickets, what waits for what, what can be undone) and put it into the question, "
    "also what speaks against your pick. Every fact in `recommended_why` goes in `recommended_facts` as {claim, part, quote}: "
    "`claim` is a piece of the reason, `part` the part of the question that holds the fact (where_we_are, what, why_matters, "
    "question, change_note or options) and `quote` a piece of that part. A fact that is not in the question is added to it, "
    "or left out of the reason."
)


def is_shaped(q: PlannerQuestion) -> bool:
    """The question has any of the new parts (an old question has none and is shown as before)."""
    return bool(
        q.where_we_are.strip() or q.what.strip() or q.why_matters.strip()
        or any(o.you_get.strip() or o.catch.strip() for o in q.options)
    )


def recommended_option(q: PlannerQuestion) -> QuestionOption | None:
    return next((o for o in q.options if q.recommended and q.recommended in (o.id, o.label)), None)


def _over(text: str, limit: int, name: str) -> str | None:
    n = len(text.strip())
    return f"{name} has {n} characters; at most {limit}" if n > limit else None


def problems(q: PlannerQuestion) -> list[str]:
    """What is wrong with the shape of `q`, one short line each, written for the Planner ([] = fine)."""
    out: list[str] = []
    for text, limit, name in (
        (q.where_we_are, WHERE_MAX, "where_we_are"), (q.what, WHAT_MAX, "what"), (q.why_matters, WHY_MAX, "why_matters"),
    ):
        if not text.strip():
            out.append(f"{name} is missing")
        elif (m := _over(text, limit, name)):
            out.append(m)
    question = q.question.strip()
    if not question.endswith("?"):
        out.append("question does not end with a question mark")
    if (m := _over(question, QUESTION_MAX, "question")):
        out.append(m)
    if len(q.options) < 2:
        out.append("fewer than 2 answers")
    for o in q.options:
        who = f'answer "{o.label.strip()[:30]}"'
        if (m := _over(o.label, LABEL_MAX, f"{who} label")):
            out.append(m)
        for text, limit, name in ((o.you_get, YOU_GET_MAX, "you_get"), (o.catch, CATCH_MAX, "catch")):
            if not text.strip():
                out.append(f"{who}: {name} is missing")
            elif (m := _over(text, limit, f"{who}: {name}")):
                out.append(m)
    if q.reversible is None:
        out.append("reversible is missing")
    elif not q.reversible and not q.change_note.strip():
        out.append("change_note is missing (it is hard to change later, say why)")
    if (m := _over(q.change_note, CHANGE_NOTE_MAX, "change_note")):
        out.append(m)
    if recommended_option(q) is None:
        out.append("recommended does not name one of the answers")
    if not q.recommended_why.strip():
        out.append("recommended_why is missing")
    elif (m := _over(q.recommended_why, PICK_WHY_MAX, "recommended_why")):
        out.append(m)
    out += fact_problems(q)
    return out


FACT_PARTS = ("where_we_are", "what", "why_matters", "question", "change_note", "options")


def _part_text(q: PlannerQuestion, part: str) -> str | None:
    """The text of the named part of a question the owner reads (None: not a part)."""
    if part == "options":
        return "\n".join(f"{o.label}\n{o.you_get}\n{o.catch}" for o in q.options)
    return getattr(q, part) if part in FACT_PARTS else None


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def fact_problems(q: PlannerQuestion) -> list[str]:
    """#1473: every fact the reason of the pick uses must stand in the question the owner reads. Each marked fact names the
    part and quotes it; a claim that is not in `recommended_why`, a quote that is not in the part, or a part that does not
    exist is a problem (one line each, starting with "fact:")."""
    out: list[str] = []
    why = _norm(q.recommended_why)
    for i, f in enumerate(q.recommended_facts, 1):
        who = f"fact: fact {i}"
        if not f.claim.strip() or _norm(f.claim) not in why:
            out.append(f"{who}: its claim is not a piece of recommended_why")
            continue
        text = _part_text(q, f.part.strip())
        if text is None:
            out.append(f"{who}: part must be one of {', '.join(FACT_PARTS)}")
        elif not f.quote.strip() or _norm(f.quote) not in _norm(text):
            out.append(f'{who}: "{f.claim.strip()[:40]}" is not in the {f.part.strip()} of the question; add it there, or leave it out of recommended_why')
    return out


def drop_unproven(questions: list[PlannerQuestion]) -> list[PlannerQuestion]:
    """After the one repair: a question whose facts are still not in it loses `recommended_why` and its facts. The pick stays
    (the Planner's pick is still its pick; only the try to convince is left out, #1473)."""
    return [
        q.model_copy(update={"recommended_why": "", "recommended_facts": []}) if fact_problems(q) else q
        for q in questions
    ]


# ---- the text, in order ----------------------------------------------------------------------------------------


def _sentence(text: str) -> str:
    t = text.strip()
    return t if not t or t[-1] in ".!?" else t + "."


def change_line(q: PlannerQuestion) -> str:
    """"Easy to change later[: note]." or "Hard to change later, because note." ("" when it is not known)."""
    note = q.change_note.strip().rstrip(".")
    if q.reversible is None:
        return ""
    if q.reversible:
        return f"Easy to change later: {note}." if note else "Easy to change later."
    return f"Hard to change later, because {re.sub(r'^because\s+', '', note, flags=re.I)}." if note else "Hard to change later."


def pick_line(q: PlannerQuestion, *, blind: bool = False) -> str:
    """"mifal would pick: LABEL, because WHY." ("" when there is no recommendation)."""
    pick = recommended_option(q)
    if pick is None or blind:  # #1473: answer first, no pick before the owner's
        return ""
    why = re.sub(r"^because\s+", "", q.recommended_why.strip(), flags=re.I).rstrip(".")
    return f"mifal would pick: {pick.label.strip()}, because {why}." if why else f"mifal would pick: {pick.label.strip()}."


def lines(q: PlannerQuestion, *, skip: tuple[str, ...] | list[str] = (), blind: bool = False) -> list[str]:
    """The parts as plain text lines, in order. `skip` leaves out parts by name (`DROP_ORDER`)."""
    out: list[str] = []
    for key, head, text in (("where", "Where we are", q.where_we_are), ("what", "What", q.what), ("why", "Why it matters", q.why_matters)):
        if key not in skip and text.strip():
            out.append(f"{head}: {_sentence(text)}")
    out.append(q.question.strip())
    for o in q.options:
        out.append(f"- {o.label.strip()}")
        if o.you_get.strip():
            out.append(f"  You get: {_sentence(o.you_get)}")
        if o.catch.strip():
            out.append(f"  The catch: {_sentence(o.catch)}")
        if not o.you_get.strip() and not o.catch.strip() and o.description.strip():
            out.append(f"  {o.description.strip()}")
    if "change" not in skip and (c := change_line(q)):
        out.append(c)
    if (p := pick_line(q, blind=blind)):
        out.append(p)
    return out


def markdown(q: PlannerQuestion, *, skip: tuple[str, ...] | list[str] = (), blind: bool = False) -> str:
    """The same as `lines`, with bold headings, for GitHub and Telegram."""
    out: list[str] = []
    for key, head, text in (("where", "Where we are", q.where_we_are), ("what", "What", q.what), ("why", "Why it matters", q.why_matters)):
        if key not in skip and text.strip():
            out.append(f"**{head}:** {_sentence(text)}")
    out += ["", f"**{q.question.strip()}**", ""]
    for o in q.options:
        out.append(f"- **{o.label.strip()}**")
        if o.you_get.strip():
            out.append(f"  You get: {_sentence(o.you_get)}")
        if o.catch.strip():
            out.append(f"  The catch: {_sentence(o.catch)}")
    if "change" not in skip and (c := change_line(q)):
        out += ["", c]
    if (p := pick_line(q, blind=blind)):
        out += ["", p]
    return "\n".join(out).strip()


# ---- the repair ------------------------------------------------------------------------------------------------


def merge_repair(questions: list[PlannerQuestion], repaired: list[PlannerQuestion]) -> list[PlannerQuestion]:
    """`questions` with each one replaced by its repaired version (matched by id) when that has fewer problems. mifal's
    `id` and `about` stay, and so does a `reversible` that is already known (it may come from a decision of the plan)."""
    by_id = {q.id: q for q in repaired}
    out: list[PlannerQuestion] = []
    for q in questions:
        new = by_id.get(q.id)
        if new is None or len(problems(new)) >= len(problems(q)):
            out.append(q)
            continue
        out.append(new.model_copy(update={
            "id": q.id, "about": q.about or new.about, "reversible": q.reversible if q.reversible is not None else new.reversible,
        }))
    return out


def bad(questions: list[PlannerQuestion]) -> dict[str, list[str]]:
    """The problems by question id (only questions that have some)."""
    return {q.id: p for q in questions if (p := problems(q))}


def repair_prompt(questions: list[PlannerQuestion], found: dict[str, list[str]]) -> str:
    """The one repair request: the questions as JSON, what is wrong with each, the rules. Questions only."""
    shown = [q.model_dump(exclude={"about"}) for q in questions]
    listing = "\n".join(f"- {qid}: " + "; ".join(p) for qid, p in found.items())
    return (
        "Your questions for the owner do not have the required shape. Rewrite every question below and send them back "
        "in `questions` only, with the same ids and the same meaning. Do not change the plan.\n\n"
        f"What is wrong:\n{listing}\n\n{PARTS_TEXT}\n\nThe questions as you wrote them:\n```json\n"
        f"{json.dumps(shown, indent=1, ensure_ascii=False)}\n```\n"
    )
