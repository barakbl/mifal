"""The two Dashboard blocks of the questions (issue #1473, docs/dashboard.md "Are the recommendations good?" and "Are the
questions clear?"). Counted by code from the `review.picks` of the `run.json` files; no model runs.

A question is counted when its round was measured (answered through the first-pick flow, not in one step), was not marked
"not counted" (a fact was missing / "This wasn't in the question"), and the owner's first pick was made before anything was
shown (`seen_first` = nothing), unless it is "not sure" (never agreed, never different). Late assistant picks count nowhere.
Reviews from before this change have no round: they are the marked "before" group (the owner's answer is the recommended one
or not). Every number carries the list of questions behind it."""

from __future__ import annotations

import json
import threading
from collections import Counter
from datetime import datetime
from typing import Any

from . import question_shape
from .schemas import PlannerQuestion, StepReview

MIN_QUESTIONS = 20  # fewer: "too early to say"
REASONS = ("unclear", "cant_choose", "dont_care")

_SENTENCES = {
    "unclear": "Most often it was hard because the question was not clear: the questions need clearer words.",
    "cant_choose": "Most often the owner understood the question but could not choose: the answers do not show the difference well enough.",
    "dont_care": "Most often it did not matter to the owner: the Planner should decide such things alone.",
}

_MAX = 4096
_cache: dict[tuple[str, int, int], list[StepReview]] = {}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _reviews(path: Any) -> list[StepReview]:
    """The answered or waiting `questions` reviews of a run.json (cached by file time and size)."""
    try:
        st = path.stat()
    except OSError:
        return []
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _lock:
        if key in _cache:
            return _cache[key]
    out: list[StepReview] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for s in data.get("steps") or []:
            r = s.get("review") if isinstance(s, dict) else None
            if isinstance(r, dict) and r.get("kind") == "questions" and r.get("question_items"):
                out.append(StepReview.model_validate(r))
    except (OSError, ValueError):
        out = []
    with _lock:
        if len(_cache) >= _MAX:
            _cache.clear()
        _cache[key] = out
    return out


def _item(repo: str, ticket: str, seq: int, q: PlannerQuestion, first: str, final: str, reason: str | None, extra: dict | None = None) -> dict[str, Any]:
    return {
        "repo": repo, "ticket": ticket, "seq": seq, "question_id": q.id, "question": q.question,
        "answers": [o.label for o in q.options], "reason": reason, "first": first, "final": final, **(extra or {}),
    }


def _label(q: PlannerQuestion, pick: Any) -> str:
    if pick is None or pick.skipped:
        return ""
    if pick.option:
        o = next((o for o in q.options if o.id == pick.option), None)
        return o.label if o is not None else pick.option
    return f"{pick.text} (own words)"


def _wrap(items: list[dict]) -> dict[str, Any]:
    return {"count": len(items), "items": items}


def _week(iso: str | None) -> str:
    try:
        y, w, _ = datetime.fromisoformat((iso or "").replace("Z", "+00:00")).isocalendar()
        return f"{y}-W{w:02d}"
    except ValueError:
        return ""


def _before_agreed(q: PlannerQuestion, answer: str) -> bool | None:
    rec = question_shape.recommended_option(q)
    if rec is None or not answer.strip():
        return None
    return answer.strip().lower() in (rec.id.lower(), rec.label.strip().lower())


def _own_words(q: PlannerQuestion, answer: str) -> bool:
    a = answer.strip().lower()
    return bool(a) and not any(a in (o.id.lower(), o.label.strip().lower()) for o in q.options)


def compute(reviews: list[tuple[str, str, int, StepReview]]) -> dict[str, Any]:
    """`reviews`: (repo, ticket, seq, review). Returns {recommendations, clarity}."""
    same: list[dict] = []
    measured = 0
    random_sum = 0.0
    changed = {"mifal": [], "assistant": []}
    kept_diff: list[dict] = []
    who: dict[str, list[dict]] = {"only_owner": [], "only_mifal": [], "only_assistant": [], "all": []}
    not_counted: list[dict] = []
    before_total = before_agreed = 0
    not_sure: list[dict] = []
    reasons: dict[str, list[dict]] = {r: [] for r in (*REASONS, "not_given")}
    own_words: list[dict] = []
    weeks: dict[str, list[dict]] = {}
    total_by_shape: dict[str, list[dict]] = {"old": [], "new": []}
    sure_by_shape: dict[str, list[dict]] = {"old": [], "new": []}
    own_by_shape: dict[str, list[dict]] = {"old": [], "new": []}
    asked = 0
    for repo, ticket, seq, review in reviews:
        rnd = review.picks
        items = {q.id: q for q in review.question_items}
        if rnd is None:  # from before this change: the owner's answer against the recommended one
            if not review.answered_at or review.answer_source == "manager":  # the owner's own answers only
                continue
            for i, q in enumerate(review.question_items):
                a = review.answers[i] if i < len(review.answers) else ""
                shape = "new" if question_shape.is_shaped(q) else "old"
                agreed = _before_agreed(q, a)
                if agreed is not None:
                    before_total += 1
                    before_agreed += 1 if agreed else 0
                if a.strip():
                    it = _item(repo, ticket, seq, q, a, a, None)
                    total_by_shape[shape].append(it)
                    if _own_words(q, a):
                        own_by_shape[shape].append(it)
                        own_words.append(it)
            continue
        if rnd.state != "sent":  # an open round holds first picks an assistant may not read yet, and moves no number
            continue
        for e in rnd.earlier:
            if e.id in items:
                not_counted.append(_item(repo, ticket, seq, items[e.id], _label(items[e.id], e.first), _label(items[e.id], e.final), None, {"why": e.not_counted}))
        for qp in rnd.questions:
            q = items.get(qp.id)
            if q is None:
                continue
            if qp.not_counted:
                not_counted.append(_item(repo, ticket, seq, q, _label(q, qp.first), _label(q, qp.final), qp.reason, {"why": qp.not_counted}))
                continue
            if not rnd.measured or qp.first is None or qp.first.skipped:
                continue
            asked += 1
            shape = qp.shape
            first, final = _label(q, qp.first), _label(q, qp.final)
            it = _item(repo, ticket, seq, q, first, final, qp.reason)
            total_by_shape[shape].append(it)
            if qp.first.text:
                own_words.append(it)
                own_by_shape[shape].append(it)
            if qp.not_sure:
                not_sure.append(it)
                sure_by_shape[shape].append(it)
                weeks.setdefault(_week(rnd.started_at), []).append(it)
                reasons[qp.reason or "not_given"].append(it)
                continue
            rec = question_shape.recommended_option(q)
            if rec is None or qp.seen_first != "nothing":
                continue
            measured += 1
            random_sum += 1 / max(len(q.options), 2)
            agreed = qp.first.option == rec.id
            if agreed:
                same.append(it)
            # a pick the assistant made after it had seen mifal's pick is anchored: shown, never counted
            a = qp.assistant if qp.assistant is not None and not qp.assistant.late and qp.seen_assistant == "nothing" else None
            if qp.changed_by in changed:
                changed[qp.changed_by].append(it)  # type: ignore[index]
            elif qp.final is not None and (qp.final.option, qp.final.text) == (qp.first.option, qp.first.text) and (not agreed or (a and a.option != qp.first.option)):
                kept_diff.append(it)
            if a is not None and a.option:
                o, m, x = qp.first.option, rec.id, a.option
                if o == m == x:
                    pass
                elif m == x:
                    who["only_owner"].append(it)
                elif o == x:
                    who["only_mifal"].append(it)
                elif o == m:
                    who["only_assistant"].append(it)
                else:
                    who["all"].append(it)
    recs = {
        "too_early": measured < MIN_QUESTIONS, "measured": measured, "same_as_mifal": _wrap(same),
        "random_share": round(random_sum / measured, 3) if measured else None,
        "before": {"count": before_agreed, "total": before_total, "marked": "answered with mifal's pick shown first"},
        "mifal_changed_mind": _wrap(changed["mifal"]), "assistant_changed_mind": _wrap(changed["assistant"]),
        "kept_different": _wrap(kept_diff), "who_differed": {k: _wrap(v) for k, v in who.items()},
        "not_counted": _wrap(not_counted),
    }
    given = Counter({r: len(v) for r, v in reasons.items() if r != "not_given" and v})
    top = given.most_common(1)
    too_early = asked < MIN_QUESTIONS
    sentence = "too early to say" if too_early else (_SENTENCES[top[0][0]] if top else "No reason was given yet.")
    clarity = {
        "too_early": too_early, "asked": asked,
        "not_sure": {**_wrap(not_sure), "share": round(len(not_sure) / asked, 3) if asked else None, "per_week": [{"week": w, **_wrap(v)} for w, v in sorted(weeks.items()) if w]},
        "reasons": {r: _wrap(v) for r, v in reasons.items()}, "own_words": _wrap(own_words),
        "sentence": sentence, "not_counted": _wrap(not_counted),
        "by_shape": {s: {"questions": _wrap(total_by_shape[s]), "not_sure": _wrap(sure_by_shape[s]), "own_words": _wrap(own_by_shape[s])} for s in ("old", "new")},
    }
    return {"recommendations": recs, "clarity": clarity}


def build(hub: Any, q: Any, rows_of: Any) -> dict[str, Any]:
    """`rows_of(ctx)`: the run rows of a repo in the window (`.run.ticket`, `.run.seq`)."""
    from .runtime.paths import RuntimePaths

    reviews: list[tuple[str, str, int, StepReview]] = []
    for ctx in hub.contexts():
        if q.repos and ctx.id not in q.repos:
            continue
        paths = RuntimePaths(ctx.project)
        for row in rows_of(ctx):
            for r in _reviews(paths.run_json(row.run.ticket, row.run.seq)):
                reviews.append((ctx.id, row.run.ticket, row.run.seq, r))
    return compute(reviews)
