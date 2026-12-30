"""The pure side of the autonomy dial (issue #622): the rule each level gives the Planner, and the conversion between
decisions and questions that `normalize_planner` applies. No I/O (see `autonomy.py` for storage and the merge hold)."""

from __future__ import annotations

import re

from .schemas import Decision, PlannerQuestion, QuestionOption

#: what each level tells the Planner (the brief adds the field shapes)
RULES: dict[int, str] = {
    3: (
        "Autonomy 3, decide for me: never stop to ask the owner. Decide everything yourself and record each "
        "decision, with the choice you recommend, in `decisions`; the run goes on. A `high` risk decision does not stop "
        "the run: it holds the merge until the owner approves it."
    ),
    2: (
        "Autonomy 2, ask when it matters: choose `ask` only for the `product` decisions the ticket leaves open and for "
        "decisions that are `high` risk or not reversible. Decide the rest yourself and record them in `decisions`. "
        "Write the question of each decision you want answered in that decision's `ask` and set `next` to `ask` with "
        "`questions` empty (mifal asks them from the decisions), in the shape of a question "
        "(where we are, what, why it matters, 2 to 4 answers with what you get and the catch, the pick with its "
        "reason). When you cannot say why a question matters to the owner, decide it yourself and list it in the plan."
    ),
    1: (
        "Autonomy 1, ask me everything: put every decision of the plan to the owner before the Coder starts. List them "
        "in `decisions` and set `next` to `ask` with `questions` empty: the question of each decision is written in "
        "that decision's `ask`, in the shape of a question (where we are, what, why it matters, 2 to 4 answers with what you get and the catch, "
        "the pick with its reason; the options are the choice and the alternatives, the pick is your choice). "
        "When you cannot say why a question matters to the owner, decide it yourself and list it in the plan."
    ),
}


# ---- questions and decisions ---------------------------------------------------------------------------------


def matters(d: Decision) -> bool:
    """Level 2 asks about these: a product decision, a high risk one, one that cannot be undone."""
    return d.kind == "product" or d.risk == "high" or not d.reversible


def options_of(d: Decision) -> list[QuestionOption]:
    """The choice and its alternatives as options (2 to 4; a lone choice gets a "something else" option)."""
    labels = [d.choice, *d.alternatives][:4]
    if len(labels) < 2:
        labels.append("Something else (say it in the note)")
    return [QuestionOption(id=f"o{i}", label=label) for i, label in enumerate(labels, 1)]


def _plain(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def question_for(d: Decision) -> PlannerQuestion:
    """The question asked about a decision (autonomy 1 and 2). The Planner writes it in `d.ask`, in the shape of a
    question; without a usable one it is a plain sentence built from the title. The bare title is never the question."""
    ask = d.ask
    if ask is not None and ask.question.strip() and (d.title_from_question or _plain(ask.question) != _plain(d.title)):
        opts = list(ask.options) if len(ask.options) >= 2 else options_of(d)
        rec = ask.recommended if any(ask.recommended in (o.id, o.label) for o in opts) else opts[0].id
        return ask.model_copy(update={
            "id": d.id, "options": opts, "recommended": rec, "about": d.title or d.choice, "reversible": d.reversible,
        })
    opts = options_of(d)
    return PlannerQuestion(
        id=d.id, question=f'Which choice should the plan make for "{(d.title or d.choice).strip()}"?', options=opts,
        recommended=opts[0].id, about=d.title or d.choice, reversible=d.reversible,
    )


def decision_for(q: PlannerQuestion, index: int) -> Decision:
    """Level 3: a question the Planner wanted to ask becomes a decision with its recommended choice."""
    opts = q.options
    pick = next((o for o in opts if q.recommended in (o.id, o.label)), opts[0] if opts else None)
    choice = pick.label if pick is not None else "Planner's best guess (no option offered)"
    return Decision(
        id=q.id or f"q{index}", title=q.question, choice=choice,
        alternatives=[o.label for o in opts if o is not pick][:3], risk="medium", kind="product",
        reason=q.recommended_why.strip() or "A question the Planner would have asked; decided at autonomy 3.",
        reversible=True if q.reversible is None else q.reversible,
    )


def question_text(q: PlannerQuestion) -> str:
    return q.question.strip()


def label_of(q: PlannerQuestion, answer: str) -> str:
    """The option label an answer names (by option id, or the label itself); free text stays as it is."""
    a = answer.strip()
    for o in q.options:
        if a in (o.id, o.label):
            return o.label
    return a
