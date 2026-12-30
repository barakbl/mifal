"""Answer first, then the picks (issue #1473). Pure: no I/O, no clock of its own, no model call.

With "answer first" on, a waiting question has an `AnswerRound` (`StepReview.picks`). Until the owner has made a first pick
(or said "not sure") for a question, nothing that is served, sent or printed says which answer mifal recommends: this module
redacts it, and the options come in the one random order stored in the round. Locks:

- mifal's pick, its reason and the facts under it are the Planner's own, stored with the question (#1474). They are shown
  word for word and never written again.
- the assistant's pick is locked by `lock_assistant` before the owner's first pick; a second lock is refused; a pick that
  comes after the owner's first pick is stored as `late` and is counted nowhere.
- the owner's first pick is never changed; the final pick is what the run gets.

Honest-client rule: the API has no login. A read that does not send `X-Mifal-Client: page` does not get the owner's first
picks while the assistant has neither locked nor said it gives none. Any local process can send the header or read
`run.json`; the lock stops a pick from being bent by this answer, it does not make it independent (docs/autonomy.md)."""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

from . import question_shape, ticket_questions
from .schemas import (
    AnswerRound, PlannerQuestion, Pick, PickReason, QuestionPicks, StepReview, Voice,
)

REASONS: tuple[str, ...] = ("unclear", "cant_choose", "dont_care")


class PickError(Exception):
    """A refused write. `code` is the machine reason (`stale_round`, `locked`, `first_set`, ...); the text is `error: ... next: ...`."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _err(code: str, what: str, nxt: str, status: int = 409) -> PickError:
    return PickError(code, f"error: {what}. next: {nxt}", status)


# ---- starting a round ------------------------------------------------------------------------------------------


def eligible(review: StepReview) -> bool:
    return review.kind == "questions" and bool(review.question_items)


def start_round(review: StepReview, now: str, rng: Any = None) -> AnswerRound | None:
    """The round of a questions review (None for any other review). Each question's options are shuffled once; a
    question's recommended option is not first more often than any other."""
    if not eligible(review):
        return None
    shuffle = (rng or secrets.SystemRandom()).shuffle
    questions: list[QuestionPicks] = []
    for q in review.question_items:
        order = [o.id for o in q.options]
        shuffle(order)
        questions.append(QuestionPicks(id=q.id, order=order, shape="new" if question_shape.is_shaped(q) else "old"))
    return AnswerRound(started_at=now, questions=questions)


def active(review: StepReview | None) -> bool:
    """A round that still waits for the owner (the recommendation may still be hidden)."""
    return review is not None and review.picks is not None and review.picks.state != "sent"


# ---- what may be seen ------------------------------------------------------------------------------------------


def revealed(qp: QuestionPicks) -> bool:
    """The owner has made a first pick, or asked to see the recommendation."""
    return qp.first is not None or qp.not_sure


def _assistant_done(rnd: AnswerRound) -> bool:
    return rnd.assistant_state != "open"


def can_see(rnd: AnswerRound, page: bool) -> bool:
    """The page sees the owner's picks; any other reader only after the assistant has locked or said it gives none."""
    return page or _assistant_done(rnd) or rnd.state == "sent"


def hidden_ids(review: StepReview | None, page: bool) -> set[str]:
    """The ids of the questions whose recommendation may not be shown to this reader."""
    if review is None or review.picks is None or review.picks.state == "sent":
        return set()
    rnd = review.picks
    return {qp.id for qp in rnd.questions if not (revealed(qp) and can_see(rnd, page))}


def _by_id(rnd: AnswerRound) -> dict[str, QuestionPicks]:
    return {qp.id: qp for qp in rnd.questions}


def redact_question(q: PlannerQuestion, qp: QuestionPicks | None, hide: bool) -> PlannerQuestion:
    """The question in the stored order; without its pick, reason and facts while `hide`."""
    out = q.model_copy(deep=True)
    if qp is not None and qp.order:
        pos = {oid: i for i, oid in enumerate(qp.order)}
        out.options = sorted(out.options, key=lambda o: pos.get(o.id, len(pos)))
    if hide:
        out.recommended, out.recommended_why, out.recommended_facts = None, "", []
    return out


def redact_review(review: StepReview | None, page: bool) -> StepReview | None:
    """`review` as this reader may see it (the same object when there is no round)."""
    if review is None or review.picks is None:
        return review
    rnd = review.picks
    hide = hidden_ids(review, page)
    qps = _by_id(rnd)
    out = review.model_copy(deep=True)
    out.question_items = [redact_question(q, qps.get(q.id), q.id in hide) for q in review.question_items]
    for qp in out.picks.questions:  # type: ignore[union-attr]
        if not can_see(rnd, page):  # the owner's picks are not for an assistant that has not locked its own
            qp.first, qp.final, qp.not_sure, qp.reason = None, None, False, None
            qp.first_at = qp.final_at = qp.revealed_at = None
        if page and rnd.state != "sent" and qp.first is None:  # the assistant's pick is for after the owner's first pick
            qp.assistant = None
    return out


def redact_decisions(decisions: list[Any], hide: set[str]) -> list[Any]:
    """The decisions of the plan, those a hidden question asks about without their choice and reason."""
    if not hide:
        return decisions
    return [
        d.model_copy(update={"choice": "", "reason": "", "alternatives": []}) if getattr(d, "id", "") in hide else d
        for d in decisions
    ]


def round_open(record: Any) -> bool:
    """A run that waits at a question whose answer round is still open: the recommendation is not for anyone yet."""
    return any(active(getattr(s, "review", None)) for s in getattr(record, "steps", []) or [])


def manager_data(data: dict[str, Any], summary: str, record: Any) -> dict[str, Any]:
    """The manager's decision as it is served (the Inbox card, Telegram, the manager chat) while the run waits at an open
    round: no recommended option, and the `answer` options say nothing of the answer (no label, reason or draft); the analysis
    is the plain summary of the problem. The stored decision stays as it is, so the manager's ledger still works (#1473)."""
    if not round_open(record):
        return data
    options = []
    for o in data.get("options") or []:
        if isinstance(o, dict) and o.get("action") in ("answer", "draft_answer"):
            o = {k: v for k, v in o.items() if k not in ("why", "note", "good", "bad", "ugly", "draft")}
            o["label"] = "Answer the question"
            o["params"] = {k: v for k, v in (o.get("params") or {}).items() if k != "text"}
        options.append(o)
    return {**data, "options": options, "recommended": None, "analysis": summary}


def manager_event(kind: str, text: str, data: dict[str, Any], summary: str, record: Any) -> tuple[str, dict[str, Any]]:
    """An activity-log event as it is served while the run waits at an open round: a decision loses its recommendation, a
    draft its answer text. The stored rows stay as they are (#1473)."""
    if not round_open(record):
        return text, data
    if kind == "decision":
        return summary, manager_data(data, summary, record)
    if kind == "draft":
        return "", {k: v for k, v in data.items() if k not in ("text", "why", "draft")}
    return text, data


def hidden_in_record(record: Any, page: bool) -> set[str]:
    """The hidden question ids over every review step of a run."""
    out: set[str] = set()
    for s in getattr(record, "steps", []) or []:
        out |= hidden_ids(getattr(s, "review", None), page)
    return out


def redact_record(record: Any, page: bool) -> Any:
    """A run record with its reviews redacted (the same object when no review has a round)."""
    steps = list(getattr(record, "steps", []) or [])
    if not any(getattr(s, "review", None) is not None and s.review.picks is not None for s in steps):
        return record
    new = [s.model_copy(update={"review": redact_review(s.review, page)}) if s.review is not None and s.review.picks is not None else s for s in steps]
    return record.model_copy(update={"steps": new})


def orders_in_record(record: Any) -> dict[str, list[str]]:
    """question id -> the option order shown, over every review step of a run that has an answer round."""
    out: dict[str, list[str]] = {}
    for s in getattr(record, "steps", []) or []:
        rv = getattr(s, "review", None)
        if rv is not None and rv.picks is not None:
            out.update({qp.id: list(qp.order) for qp in rv.picks.questions if qp.order})
    return out


def redact_planner(out: Any, hide: set[str], orders: dict[str, list[str]] | None = None) -> Any:
    """A PlannerOutput without the pick of a hidden question (and the choice of the decision it asks about), its options
    in the order the round shows them (the Planner's own order often puts the recommended one first)."""
    if out is None or not hide:
        return out
    qs = []
    for q in getattr(out, "questions", []):
        if getattr(q, "id", "") in hide:
            q = redact_question(q, QuestionPicks(id=q.id, order=(orders or {}).get(q.id, [])), True)
        qs.append(q)
    update: dict[str, Any] = {"questions": qs, "decisions": redact_decisions(list(getattr(out, "decisions", [])), hide)}
    if getattr(out, "plan_md", ""):  # the plan text holds the pick and its reason too
        update["plan_md"] = HIDDEN_TEXT
    return out.model_copy(update=update)


# ---- reading answers -------------------------------------------------------------------------------------------


def _find(rnd: AnswerRound, qid: str) -> QuestionPicks:
    qp = _by_id(rnd).get(qid)
    if qp is None:
        raise _err("no_question", f"this round has no question {qid!r}", "read the round again", 422)
    return qp


def _item(review: StepReview, qid: str) -> PlannerQuestion:
    return next(q for q in review.question_items if q.id == qid)


def normalize(q: PlannerQuestion, option: str | None, text: str | None) -> Pick:
    """An option id (or label), else own words. A text that is an option's id or label is that option."""
    for raw in (option, text):
        if raw is None or not raw.strip():
            continue
        low = raw.strip().lower()
        hit = next((o for o in q.options if o.id.lower() == low or o.label.strip().lower() == low), None)
        if hit is not None:
            return Pick(question=q.id, option=hit.id)
        if raw is option:
            raise _err("bad_pick", f"{raw!r} is not an answer of {q.id}", "pick one of its answers, or write your own words", 422)
        return Pick(question=q.id, text=raw.strip())
    raise _err("bad_pick", f"no pick for {q.id}", "give an answer or your own words", 422)


def answer_of(p: Pick | None, q: PlannerQuestion | None = None) -> str:
    """The text the run and every reader of `review.answers` get for a pick: the option's label (what the page and Telegram
    always sent), or the owner's own words. Without the question, the option id."""
    if p is None or p.skipped:
        return ""
    if p.option:
        o = next((o for o in q.options if o.id == p.option), None) if q is not None else None
        return o.label.strip() if o is not None else p.option
    return p.text or ""


def _rec_id(q: PlannerQuestion) -> str | None:
    o = question_shape.recommended_option(q)
    return o.id if o is not None else None


def _check_round(rnd: AnswerRound, number: int) -> None:
    if rnd.round != number:
        raise _err("stale_round", "this round changed", "reload the question")


def _need(review: StepReview) -> AnswerRound:
    if review.picks is None:
        raise _err("no_round", "this question has no answer round (answer first is off)", "answer it as before")
    return review.picks


# ---- writes ----------------------------------------------------------------------------------------------------


def put_first(review: StepReview, round_no: int, picks: list[tuple[str, str | None, str | None]], now: str, *, seen: str = "nothing", source: str = "ui") -> str:
    """The owner's first picks (question, option, text). A first pick is never changed: the same pick again is a no-op, a
    different one is refused. Returns what happens next: `wait` (a question has none yet), `compare` or `send`."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state == "sent":
        raise _err("sent", "this question was answered", "read the run")
    staged: list[tuple[QuestionPicks, Pick]] = []
    for qid, option, text in picks:
        qp = _find(rnd, qid)
        if option is None and text is not None and not text.strip() and ticket_questions.is_ticket_id(qid):
            pick = Pick(question=qid, skipped=True)  # #1128: a question of the ticket may be left empty
        else:
            pick = normalize(_item(review, qid), option, text)
        if qp.first is not None:
            if (qp.first.option, qp.first.text, qp.first.skipped) != (pick.option, pick.text, pick.skipped):
                raise _err("first_set", f"{qid} already has a first pick", "reload the question")
            continue
        staged.append((qp, pick))
    for qp, pick in staged:
        qp.first, qp.first_at = pick, now
        qp.seen_first = "mifal_pick" if qp.not_sure or qp.saw_mifal else seen  # type: ignore[assignment]
    rnd.source = source  # type: ignore[assignment]
    return advance(review, now)


def advance(review: StepReview, now: str) -> str:
    """After a first pick: `send` when nobody differs (the first picks are the final ones), `compare` when somebody does."""
    rnd = review.picks
    assert rnd is not None
    if any(qp.first is None for qp in rnd.questions):
        return "wait"
    if any(differing(review, qp) for qp in rnd.questions):
        rnd.state = "compare"
        return "compare"
    for qp in rnd.questions:
        qp.final, qp.final_at, qp.changed_by = qp.first, now, None
    rnd.state = "sent"
    return "send"


def _voices(review: StepReview, qp: QuestionPicks) -> list[tuple[str, str | None]]:
    """(who, option id) of every counted voice that is not the owner: mifal when it has a pick, the assistant when not late."""
    q = _item(review, qp.id)
    out: list[tuple[str, str | None]] = []
    if (rec := _rec_id(q)) is not None:
        out.append(("mifal", rec))
    if qp.assistant is not None and not qp.assistant.late and qp.assistant.option:
        out.append(("assistant", qp.assistant.option))
    return out


def differing(review: StepReview, qp: QuestionPicks) -> bool:
    """Some voice picked another answer than the owner's first (own words are always another)."""
    if qp.first is None or qp.first.skipped:
        return False
    if _rec_id(_item(review, qp.id)) is None:  # a question without a recommendation has no second screen
        return False
    return any(opt != qp.first.option for _, opt in _voices(review, qp))


def reveal(review: StepReview, round_no: int, qid: str, reason: str | None, now: str) -> None:
    """"I'm not sure, show me": the recommendation is shown before the pick. A reason may come with it, or later, once."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state == "sent":
        raise _err("sent", "this question was answered", "read the run")
    if reason is not None and reason not in REASONS:
        raise _err("bad_reason", f"{reason!r} is not a reason", f"use one of {', '.join(REASONS)}", 422)
    qp = _find(rnd, qid)
    if qp.first is not None and not qp.not_sure:
        raise _err("first_set", f"{qid} already has a first pick", "reload the question")
    if not qp.not_sure:
        qp.not_sure, qp.revealed_at = True, now
    if reason is not None and qp.reason is None:
        qp.reason = reason  # type: ignore[assignment]


def lock_assistant(review: StepReview, round_no: int, picks: list[dict[str, Any]] | None, no_pick: bool, now: str) -> None:
    """Lock the assistant's picks (or "gives none"). Once: a second call, with any picks, is refused. A pick for a question
    the owner already picked is stored as `late`."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state == "sent":
        raise _err("sent", "this question was answered", "read the run")
    reopened = rnd.assistant_state != "open"
    if reopened and (no_pick or not picks or any(
        not (qp := _by_id(rnd).get(str(p.get("question", "")))) or not qp.reasked or qp.assistant is not None or qp.first is not None
        for p in picks
    )):  # after "ask again" only the re-asked question may get its own lock; every other lock stays as it is
        raise _err("locked", "the assistant's picks are locked and cannot be changed", "go on with the answers")
    if no_pick:
        rnd.assistant_state = "none"
        return
    if not picks:
        raise _err("bad_pick", "no picks and no --no-pick", "give a pick for each question, or say you give none", 422)
    staged: list[tuple[QuestionPicks, Voice]] = []
    for p in picks:
        qp = _find(rnd, str(p.get("question", "")))
        q = _item(review, qp.id)
        pick = normalize(q, str(p.get("option") or ""), None)
        why = " ".join(str(p.get("why") or "").split())
        if not why:
            raise _err("bad_pick", f"the pick for {qp.id} has no reason", "say why with --why", 422)
        catches = {normalize(q, k, None).option or "": " ".join(str(v).split()) for k, v in (p.get("catches") or {}).items()}
        staged.append((qp, Voice(option=pick.option, why=why, catches=catches, locked_at=now, late=qp.first is not None)))
    for qp, v in staged:
        qp.assistant = v
        qp.seen_assistant = "not_known" if v.late else ("mifal_pick" if qp.not_sure or qp.saw_mifal else "nothing")  # type: ignore[assignment]
    rnd.assistant_state = "locked"


def put_final(review: StepReview, round_no: int, picks: list[tuple[str, str | None, str | None]], now: str) -> list[str]:
    """The final picks, at the second screen: a question not named keeps the first pick. Returns the answers the run gets."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state != "compare":
        raise _err("not_comparing", "there is nothing to decide yet" if rnd.state == "first" else "this question was answered", "answer the questions first" if rnd.state == "first" else "read the run")
    given = {qid: normalize(_item(review, qid), opt, txt) for qid, opt, txt in picks if _find(rnd, qid) and (opt or (txt or "").strip())}  # an empty one keeps the first pick
    for qp in rnd.questions:
        qp.final = given.get(qp.id, qp.first)
        qp.final_at = now
        qp.changed_by = _changed_by(review, qp)
    rnd.state = "sent"
    return answers(review)


def resend(review: StepReview, round_no: int, picks: list[tuple[str, str | None, str | None]], now: str, *, first: bool) -> list[str]:
    """#1570: a round that is `sent` while its review still waits (the answer never reached the run) is sent again. With
    `first`, the first picks must be the stored ones (a first pick is never changed). Otherwise a final pick that is given
    replaces the stored one, and one that is not given stays. Returns the answers the run gets."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state != "sent":
        raise _err("not_sent", "this question was not sent yet", "answer it as before")
    given: dict[str, Pick] = {}
    for qid, option, text in picks:
        qp = _find(rnd, qid)
        if option is None and text is not None and not text.strip() and ticket_questions.is_ticket_id(qid):
            pick = Pick(question=qid, skipped=True)
        elif option or (text or "").strip():
            pick = normalize(_item(review, qid), option, text)
        else:
            continue  # an empty one keeps the stored pick
        if first and (qp.first is None or (qp.first.option, qp.first.text, qp.first.skipped) != (pick.option, pick.text, pick.skipped)):
            raise _err("first_set", f"{qid} already has a first pick", "reload the question")
        given[qid] = pick
    if not first:
        for qp in rnd.questions:
            if qp.id in given:
                qp.final, qp.final_at = given[qp.id], now
                qp.changed_by = _changed_by(review, qp)
    return answers(review)


def _changed_by(review: StepReview, qp: QuestionPicks) -> Any:
    if qp.final is None or qp.first is None or (qp.final.option, qp.final.text) == (qp.first.option, qp.first.text):
        return None
    for who, opt in _voices(review, qp):
        if opt is not None and opt == qp.final.option:
            return who
    return None


def answers(review: StepReview) -> list[str]:
    """What the run gets: exactly the final picks, in the order of the questions (whatever order was shown)."""
    rnd = _need(review)
    by = _by_id(rnd)
    return [answer_of(by[q.id].final, q) if q.id in by else "" for q in review.question_items]


def not_in_question(review: StepReview, round_no: int, qid: str) -> None:
    """"This wasn't in the question": the round of this question is left out of both Dashboard blocks."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state == "sent":
        raise _err("sent", "this question was answered", "read the run")
    _find(rnd, qid).not_counted = "not_in_question"


def ask_again(review: StepReview, round_no: int, qid: str, fact: str, now: str) -> None:
    """The assistant found a fact the question did not hold: the question is asked again with the fact in it. The round of
    this question is kept in `earlier`, marked "not counted, a fact was missing"."""
    rnd = _need(review)
    _check_round(rnd, round_no)
    if rnd.state == "sent":
        raise _err("sent", "this question was answered", "read the run")
    fact = " ".join(fact.split())
    if not fact:
        raise _err("bad_pick", "the new fact is empty", "say what the question did not tell", 422)
    qp = _find(rnd, qid)
    old = qp.model_copy(deep=True)
    old.not_counted = "missing_fact"
    rnd.earlier.append(old)
    q = _item(review, qid)
    q.what = f"{q.what.strip()} New fact: {fact}".strip()
    q.recommended_facts = []
    # the owner may have seen mifal's pick already (a first pick, or "not sure"): the new first pick is then anchored, not blind
    fresh = QuestionPicks(id=qid, order=qp.order, shape=qp.shape, reasked=True, saw_mifal=qp.saw_mifal or qp.not_sure or qp.first is not None)
    rnd.questions[rnd.questions.index(qp)] = fresh
    rnd.round += 1
    rnd.state = "first"


def mark_unmeasured(review: StepReview, answers_: list[str], source: str, now: str) -> None:
    """A one-step answer (a script, a GitHub reply, the manager, `answer --final`): the round is stored as "not measured"."""
    rnd = review.picks
    if rnd is None or rnd.state == "sent":
        return
    rnd.measured, rnd.state, rnd.source = False, "sent", source  # type: ignore[assignment]
    for i, q in enumerate(review.question_items):
        qp = _by_id(rnd).get(q.id)
        if qp is None:
            continue
        if qp.first is None:
            qp.seen_first = "not_known"  # a GitHub reply: nobody can tell what the writer had seen
        a = answers_[i].strip() if i < len(answers_) else ""
        if not a:
            continue
        try:
            pick = normalize(q, None, a)
        except PickError:
            continue
        qp.final, qp.final_at = pick, now


# ---- what is served --------------------------------------------------------------------------------------------


def _pick_json(p: Pick | None) -> dict[str, Any] | None:
    return None if p is None else {"question": p.question, "option": p.option, "text": p.text, "skipped": p.skipped}


def view(review: StepReview, page: bool, *, show_mifal: bool | str = False) -> dict[str, Any]:
    """The round as the API serves it, for this reader. `show_mifal`: the answer of the assistant's lock, which is the only
    place that says mifal's pick before the owner's first pick."""
    rnd = _need(review)
    see = can_see(rnd, page)
    out: list[dict[str, Any]] = []
    for qp in rnd.questions:
        q = _item(review, qp.id)
        shown = (revealed(qp) and see) or show_mifal is True or show_mifal == qp.id
        rec = question_shape.recommended_option(q) if shown else None
        first = qp.first if see else None
        owner = next((o for o in q.options if first is not None and o.id == first.option), None)
        mifal = None
        if rec is not None:
            catch = owner.catch if owner is not None and owner.id != rec.id else ""
            mifal = {"option": rec.id, "why": q.recommended_why, "catch": catch}
        asst = None
        if qp.assistant is not None and (first is not None or (not page and rnd.assistant_state == "locked")):
            a = qp.assistant
            catch = (a.catches.get(owner.id, "") or owner.catch) if owner is not None and owner.id != a.option else ""
            asst = {"option": a.option, "why": a.why, "catch": catch, "locked_at": a.locked_at, "late": a.late}
        out.append({
            "id": qp.id, "question": q.question.strip(), "order": list(qp.order),
            "options": [{"id": o.id, "label": o.label.strip(), "you_get": o.you_get, "catch": o.catch} for o in sorted(q.options, key=lambda o: qp.order.index(o.id) if o.id in qp.order else len(qp.order))],
            "first": _pick_json(first), "final": _pick_json(qp.final) if see else None,
            "mifal": mifal, "assistant": asst, "not_sure": qp.not_sure if see else False, "reason": qp.reason if see else None,
            "not_counted": qp.not_counted, "owner_you_get": owner.you_get if owner is not None else "",
            "differs": bool(see and first is not None and differing(review, qp)),
        })
    return {
        "round": rnd.round, "state": rnd.state, "assistant_state": rnd.assistant_state, "measured": rnd.measured,
        "questions": out, "earlier": [{"id": e.id, "not_counted": e.not_counted} for e in rnd.earlier],
    }


def hhmm(iso: str | None) -> str:
    """"17:20" of an ISO time (the page and the CLI say when a pick was locked)."""
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


# ---- text for GitHub, Telegram and the CLI ---------------------------------------------------------------------


def same_model_note() -> str:
    return "mifal and your assistant agree, but both may be the same kind of model, so this is not proof."


def reason_text(r: PickReason | str | None) -> str:
    return {"unclear": "I don't understand the question", "cant_choose": "I understand it, but can't choose", "dont_care": "It doesn't matter to me"}.get(r or "", "Not given")


HIDDEN_TEXT = "[hidden until you have made your pick]"


def redact_trace(entries: list[Any]) -> list[Any]:
    """The trace of the Planner step that asked, while a pick is hidden: what it said and wrote is not served."""
    return [
        e.model_copy(update={"text": HIDDEN_TEXT if e.text else e.text, "input": None, "data": None, "blob": None, "truncated": False})
        for e in entries
    ]


# ---- the second screen as text (CLI, Telegram) -----------------------------------------------------------------


def _label(qv: dict[str, Any], pick: dict[str, Any] | None) -> str:
    if not pick:
        return ""
    if pick.get("option"):
        o = next((o for o in qv["options"] if o["id"] == pick["option"]), None)
        return o["label"] if o is not None else str(pick["option"])
    return f"{pick.get('text')} (own words)"


def compare_lines(review: StepReview, page: bool = True, *, only_differing: bool = True) -> list[str]:
    return lines_of_view(view(review, page), only_differing=only_differing)


def lines_of_view(v: dict[str, Any], *, only_differing: bool = True) -> list[str]:
    """The picks of every voice, one block per question; where somebody differs, mifal's one try to convince (its stored
    reason and the catch of the owner's pick, word for word), the assistant's own, and what the owner's pick gives. Where all
    voices agree: one line. Nothing here is written by a model."""
    lines: list[str] = []
    for qv in v["questions"]:
        mine = _label(qv, qv["first"])
        mifal, asst = qv["mifal"], qv["assistant"]
        mine_opt = (qv["first"] or {}).get("option")
        if not qv["differs"] and only_differing:
            if mifal is not None:
                lines.append(f"{qv['id']}: mifal picked the same ({mine}).")
            elif asst is not None and not asst["late"]:  # no recommendation, so no second screen: the assistant's pick is a note
                lines.append(f"{qv['id']}: your assistant picked {_label(qv, {'option': asst['option']})} (locked at {hhmm(asst['locked_at'])}, before your answer).")
            continue
        lines.append(f"{qv['id']}: {qv['question']}")
        lines.append(f"  You picked: {mine}" + (" (after \"not sure\")" if qv["not_sure"] else ""))
        if qv["owner_you_get"]:
            lines.append(f"  You get: {qv['owner_you_get'].strip()}")
        if mifal is not None:
            same = mifal["option"] == mine_opt
            lines.append(f"  mifal picked: {_label(qv, {'option': mifal['option']})}" + (" (the same)" if same else ""))
            if not same:
                lines.append(f"    Why: {mifal['why']}" if mifal["why"] else "    (no reason was stored)")
                if mifal["catch"]:
                    lines.append(f"    The catch of your pick: {mifal['catch']}")
        if asst is not None:
            same = asst["option"] == mine_opt
            tag = "late, not counted" if asst["late"] else f"locked at {hhmm(asst['locked_at'])}, before your answer"
            lines.append(f"  Your assistant picked: {_label(qv, {'option': asst['option']})} ({tag})")
            if not same and not asst["late"]:
                lines.append(f"    Why: {asst['why']}")
                if asst["catch"]:
                    lines.append(f"    The catch of your pick: {asst['catch']}")
            if mifal is not None and mifal["option"] == asst["option"] and not asst["late"]:
                lines.append(f"  {same_model_note()}")
    return lines


def switch_targets(review: StepReview, page: bool = True) -> list[tuple[str, str]]:
    """The distinct picks other than the owner's across the questions: ("mifal" | "assistant", label of the voice)."""
    v = view(review, page)
    out: list[tuple[str, str]] = []
    for qv in v["questions"]:
        if not qv["differs"]:
            continue
        if qv["mifal"] and qv["mifal"]["option"] != (qv["first"] or {}).get("option") and ("mifal", "mifal") not in out:
            out.append(("mifal", "mifal"))
        a = qv["assistant"]
        if a and not a["late"] and a["option"] != (qv["first"] or {}).get("option") and ("assistant", "your assistant") not in out:
            out.append(("assistant", "your assistant"))
    return out


def final_for(review: StepReview, who: str | None) -> list[tuple[str, str | None, str | None]]:
    """The final picks of "keep mine" (who None) or "switch to" mifal / the assistant: where that voice differs it wins."""
    v = view(review, True)
    out: list[tuple[str, str | None, str | None]] = []
    for qv in v["questions"]:
        first = qv["first"] or {}
        voice = qv.get(who) if who else None
        if voice and voice["option"] and voice["option"] != first.get("option") and not voice.get("late"):
            out.append((qv["id"], voice["option"], None))
        else:
            out.append((qv["id"], first.get("option"), first.get("text")))
    return out
