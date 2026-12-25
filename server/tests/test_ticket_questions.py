"""Issue #1128: a ticket's open questions: parsing, the labels, the settle pass and normalize_planner."""

from __future__ import annotations

from mifal import ticket_questions as tq
from mifal.runtime.roles import normalize_planner
from mifal.schemas import Decision, PlannerOutput, PlannerQuestion, Risk, StepReview

BODY = """Make search fast.

## Open questions
- Which cache?
- How fast must it be?
- Which format?

## Answers
- Which cache? → Redis
- How fast must it be? → Coder decides: keep it under 200 ms
"""


def review(items: list[tuple[str, str]], answers: list[str], source: str = "ui", by: str | None = None, note: str = "") -> StepReview:
    qs = [PlannerQuestion(id=i, question=t) for i, t in items]
    return StepReview(
        kind="questions", questions=[q.question for q in qs], question_items=qs, answers=answers, note=note,
        answered_at="2026-12-19T10:00:00Z", answer_source=source, answered_by=by,  # type: ignore[arg-type]
    )


def test_parse_gives_the_three_states_with_the_constraint():
    a, b, c = tq.parse(BODY)
    assert (a.id, a.state, a.answer) == ("tq1", "answered", "Redis")
    assert (b.state, b.constraint) == ("coder_decides", "keep it under 200 ms")
    assert (c.id, c.state, c.pending) == ("tq3", "open", True)


def test_a_coder_decides_without_a_constraint_and_a_body_without_the_section():
    body = "## Open questions\n- X?\n\n## Answers\n- X? → Coder decides\n"
    (x,) = tq.parse(body)
    assert x.state == "coder_decides" and x.constraint == ""
    assert tq.parse("Just a ticket.") == [] and tq.parse("") == []


def test_resolve_lays_the_owners_reply_over_an_open_question():
    rv = review([("tq3", "Which format?")], ["JSON"], source="github", by="alice")
    c = tq.resolve(tq.parse(BODY), [rv])[2]
    assert (c.asked, c.answer, c.where, c.login, c.pending) == ("owner", "JSON", "github", "alice", False)
    skipped = tq.resolve(tq.parse(BODY), [review([("tq3", "Which format?")], [""])])[2]
    assert skipped.asked == "skipped"
    by_note = tq.resolve(tq.parse(BODY), [review([("tq3", "x")], [], source="github", by="bob", note="YAML")])[2]
    assert by_note.answer == "YAML" and by_note.where == "github"


def test_settle_stamps_ticket_questions_and_the_planners_own_decisions():
    own = Decision(id="d1", title="Retry", choice="Twice")
    asked = Decision(id="d2", title="Empty input", choice="Show nothing", alternatives=["Error"])
    tickets = tq.resolve(tq.parse(BODY), [review([("tq3", "Which format?"), ("d2", "Empty input")], ["JSON", "Error"])])
    out = {d.question or d.id: d for d in tq.settle([own, asked], tickets, [review([("d2", "Empty input")], ["Error"])], now="T")}
    assert (out["Which cache?"].settled_by, out["Which cache?"].settled_where, out["Which cache?"].choice) == ("owner", "ticket", "Redis")
    cd = out["How fast must it be?"]
    assert (cd.settled_by, cd.constraint, cd.source) == ("coder_decides", "keep it under 200 ms", "ticket")
    assert (out["Which format?"].settled_by, out["Which format?"].settled_where) == ("owner", "mifal")
    assert (out["d1"].settled_by, out["d1"].source) == ("planner", "plan")
    assert (out["d2"].settled_by, out["d2"].settled_where, out["d2"].choice) == ("owner", "mifal", "Show nothing")


def test_settle_is_idempotent_and_keeps_the_planners_decision_for_a_ticket_question():
    mine = Decision(id="d1", title="Cache", choice="Redis (planner's idea)", question="Which cache?", reason="Fast.")
    once = tq.settle([mine], tq.parse(BODY), [], now="T")
    assert tq.settle(once, tq.parse(BODY), [], now="LATER") == once
    cache = next(d for d in once if d.question == "Which cache?")
    assert cache.id == "d1" and cache.choice == "Redis" and cache.reason == "Fast."


def test_a_skipped_question_keeps_the_planners_choice_and_cannot_ask_is_the_planners():
    skipped = tq.resolve(tq.parse(BODY), [review([("tq3", "Which format?")], [""])])
    plan = Decision(id="d1", title="Format", choice="JSON", question="Which format?")
    got = next(d for d in tq.settle([plan], skipped, [], now="T") if d.question == "Which format?")
    assert (got.settled_by, got.choice) == ("skipped", "JSON")
    stuck = next(d for d in tq.settle([], tq.parse(BODY), [], cannot_ask=True, now="T") if d.question == "Which format?")
    assert (stuck.settled_by, stuck.note, stuck.source) == ("planner", "this workflow cannot ask", "ticket")


def test_labels():
    d = Decision(id="d1", title="T", choice="C")
    assert tq.label(d) == "" and tq.describe(d) == ""  # an old decision shows no label
    assert tq.label(d.model_copy(update={"settled_by": "owner", "settled_where": "ticket"})) == "You answered in the ticket"
    assert tq.label(d.model_copy(update={"settled_by": "owner", "settled_where": "mifal"})) == "You answered in mifal"
    gh = d.model_copy(update={"settled_by": "owner", "settled_where": "github", "settled_by_login": "alice"})
    assert tq.label(gh) == "You answered on GitHub as @alice"
    cd = d.model_copy(update={"settled_by": "coder_decides", "constraint": "under 200 ms"})
    assert tq.label(cd) == "The Coder decided (you handed it over): under 200 ms"
    assert tq.label(d.model_copy(update={"settled_by": "skipped"})) == "Skipped: the Planner chose"
    planner = d.model_copy(update={"settled_by": "planner", "source": "ticket"})
    assert tq.label(planner) == "The Planner decided" and tq.describe(planner) == "The Planner decided; from the ticket"


def test_an_old_decision_dict_loads():
    d = Decision.model_validate({"id": "d1", "title": "T", "choice": "C"})
    assert d.source is None and d.settled_by is None and d.settled_at is None


# ---- normalize_planner ---------------------------------------------------------------------------------------


def plan(**kw):
    return PlannerOutput(risk=Risk(level="low", note=""), **kw)


def test_open_ticket_questions_are_asked_at_every_level_even_when_the_planner_asks_nothing():
    (open_q,) = [t for t in tq.parse(BODY) if t.pending]
    for level in (1, 2, 3):
        fixed, _ = normalize_planner(plan(next="code"), ["code", "ask"], 3, autonomy=level, ticket_open=[open_q])
        assert fixed.next == "ask"
        assert [(q.id, q.question, q.options) for q in fixed.questions] == [("tq3", "Which format?", [])]


def test_level_3_turns_only_the_planners_own_questions_into_decisions():
    (open_q,) = [t for t in tq.parse(BODY) if t.pending]
    mine = PlannerQuestion.model_validate({"id": "q1", "question": "Which transport?", "options": [{"label": "SSE"}, {"label": "WS"}]})
    theirs = PlannerQuestion.model_validate({
        "id": "q2", "question": "which format", "options": [{"label": "JSON"}, {"label": "YAML"}], "recommended": "JSON",
    })
    fixed, _ = normalize_planner(plan(next="ask", questions=[mine, theirs]), ["code", "ask"], 3, autonomy=3, ticket_open=[open_q])
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["tq3"]
    assert [o.label for o in fixed.questions[0].options] == ["JSON", "YAML"]  # the Planner's options, the ticket's id
    assert [d.title for d in fixed.decisions] == ["Which transport?"]


def test_without_an_ask_option_or_after_research_nothing_is_forced():
    (open_q,) = [t for t in tq.parse(BODY) if t.pending]
    fixed, _ = normalize_planner(plan(next="code"), ["code"], 3, autonomy=3, ticket_open=[open_q])
    assert fixed.next == "code" and fixed.questions == []
    out = plan(next="research", research_questions=["Why?"])
    fixed, _ = normalize_planner(out, ["code", "research", "ask"], 3, autonomy=3, ticket_open=[open_q])
    assert fixed.next == "research"


def test_the_ticket_questions_come_first_and_the_cap_does_not_trim_them():
    many = [tq.TicketQuestion(f"tq{i}", f"Ticket question {i}?", "open") for i in range(1, 13)]
    own = [PlannerQuestion(id=f"q{i}", question=f"Own {i}?") for i in range(1, 6)]
    fixed, _ = normalize_planner(plan(next="ask", questions=own), ["code", "ask"], 3, autonomy=2, ticket_open=many)
    assert [q.id for q in fixed.questions] == [t.id for t in many]


def shaped_question(question: str, qid: str = "q2") -> PlannerQuestion:
    return PlannerQuestion.model_validate({
        "id": qid, "where_we_are": "A search page is being made fast.", "what": "The ticket does not say which format the export has.",
        "why_matters": "Other tools read the export.", "question": question,
        "options": [
            {"id": "json", "label": "JSON", "you_get": "easy to read by tools.", "catch": "long for people."},
            {"id": "yaml", "label": "YAML", "you_get": "easy to read by people.", "catch": "tools read it less well."},
        ],
        "recommended": "json", "recommended_why": "tools read it.", "reversible": True, "change_note": "only new exports.",
    })


def test_the_planners_shape_is_copied_and_its_wording_used_when_it_is_a_question():
    (open_q,) = [t for t in tq.parse(BODY) if t.pending]
    mine = shaped_question("Which format should the export have?", qid="tq3")
    (q,) = tq.ask_items([open_q], [mine])
    assert q.id == "tq3" and q.question == "Which format should the export have?" and q.about == "Which format?"
    assert q.where_we_are == mine.where_we_are and q.options[0].you_get == "easy to read by tools." and q.recommended_why == "tools read it."
    assert q.reversible is True and q.change_note == "only new exports."


def test_the_tickets_text_is_used_when_the_planners_wording_is_not_a_question():
    (open_q,) = [t for t in tq.parse(BODY) if t.pending]
    (q,) = tq.ask_items([open_q], [shaped_question("Which format", qid="tq3")])
    assert q.question == "Which format?" and q.about == "Which format?" and q.where_we_are
    (plain,) = tq.ask_items([open_q], [])
    assert (plain.question, plain.about, plain.options) == ("Which format?", "Which format?", [])


def test_a_reply_is_still_found_after_the_wording_changed():
    asked_q = shaped_question("Which format should the export have?", qid="tq3").model_copy(update={"about": "Which format?"})
    rv = StepReview(
        kind="questions", questions=[asked_q.question], question_items=[asked_q], answers=["JSON"],
        answered_at="2026-12-19T10:00:00Z", answer_source="ui",
    )
    renamed = rv.model_copy(update={"question_items": [asked_q.model_copy(update={"id": "q9"})]})  # not even the id matches
    c = tq.resolve(tq.parse(BODY), [renamed])[2]
    assert (c.asked, c.answer) == ("owner", "JSON")
    own = Decision(id="d1", title="Behaviour when empty", choice="x")
    item = shaped_question("What should it show when empty?", qid="d1").model_copy(update={"about": "Behaviour when empty"})
    rv2 = rv.model_copy(update={"question_items": [item.model_copy(update={"id": "q7"})], "questions": [item.question]})
    (settled,) = tq.settle([own], [], [rv2], now="2026-12-19T10:00:00Z")
    assert settled.settled_by == "owner"
