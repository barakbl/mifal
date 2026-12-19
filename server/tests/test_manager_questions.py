"""The board manager on questions (#415, docs/manager.md, "Questions"): a draft for a product question that the owner
confirms, and automatic answers for environment problems when the owner allows them. A real runtime without loops, a
spy agent, a fake clock; no sleep."""

from __future__ import annotations

import pytest
from api_helpers import step
from manager_helpers import Spy, decision, stub_ports
from test_attention import ago, issue, run
from test_manager_agent import events, go, state_of, the_problem
from test_manager_detect import ctx, rt, turn_on  # noqa: F401  (fixtures)

from mifal.runtime.manager import agent, apply, auto, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import RepoSettings, StepReview
from mifal.schemas.settings import ManagerSettings
from mifal.settings import load_repo_settings, save_repo_settings

DRAFT = "Use Postgres: it is already in the stack."
OTHER = "Use SQLite: nothing to run."


def question_options() -> list[dict]:
    return [
        {"action": "answer", "params": {"text": DRAFT}, "label": f"Answer: {DRAFT}", "why": "The stack has it."},
        {"action": "answer", "params": {"text": OTHER}, "label": f"Answer: {OTHER}", "why": "Simpler to run."},
    ]


def environment_options() -> list[dict]:
    return [
        {"action": "answer_environment_retry", "params": {}, "label": "Retry", "why": "main passes the tests now."},
        {"action": "answer", "params": {"text": "Fix the import."}, "label": "Send back", "why": "The Coder must fix it."},
    ]


def waiting_run(ctx, kind: str = "questions", number: int = 5, **review) -> str:
    """A run that waits at a review step (`questions`, `ticket_changed`, `overlap` or `environment`)."""
    if not load_repo_settings(ctx.project).manager.enabled:
        turn_on(ctx)
    issue(ctx, number, title="Add search")
    review.setdefault("questions", ["Which db?"] if kind == "questions" else [])
    name = "Environment problem" if kind == "environment" else "Review plan"
    st = step(1, "n1", name, "review", status="waiting", review=StepReview(kind=kind, **review))  # type: ignore[arg-type]
    run(ctx, number, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))
    return st.id


def levels(**over: str) -> ManagerSettings:
    return ManagerSettings(enabled=True, levels=over)


def decided(ctx, rt, options: list[dict], **over) -> str:
    """Detect the waiting run and let the spy decide (the manager applies an `auto` recommendation right away)."""
    rt.ports = stub_ports(Spy(lambda req: decision(options=options, **over)))
    sweep_once(rt)
    assert go(agent.decide_pending(rt)) == 1
    return the_problem(ctx.engine).key


def review_of(rt, number: int = 5) -> StepReview:
    record = rt.index.latest_for_issue(number)
    return next(s.review for s in record.steps if s.review is not None)


# ---- product questions: a draft, never answered by itself ---------------------------------------------


def test_a_planner_question_gets_a_draft_with_options_and_nothing_is_answered(ctx, rt):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer="auto")))
    waiting_run(ctx)
    key = decided(ctx, rt, question_options())
    assert the_problem(ctx.engine).kind == "question" and state_of(ctx.engine, key) == "waiting_owner"
    (draft,) = events(ctx.engine, "draft", key)
    assert draft.text == DRAFT and store.data_of(draft)["text"] == DRAFT
    assert go(auto.maybe_auto(rt, key)) is False  # even at level auto
    assert not events(ctx.engine, "action", key)
    review = review_of(rt)
    assert review.answered_at is None and review.answers == [] and rt.index.latest_for_issue(5).status == "waiting"


def test_choosing_an_option_answers_the_review_with_its_text_as_the_owner(ctx, rt):
    waiting_run(ctx)
    key = decided(ctx, rt, question_options())
    c = auto._ctx(rt)  # noqa: SLF001
    assert "Answered the question of #5" in go(apply.apply_option(c, key, 1))
    review = review_of(rt)
    assert review.answers == [OTHER] and review.answer_source == "ui" and review.answered_by is None
    assert rt.index.latest_for_issue(5).status == "queued"


@pytest.mark.parametrize("kind, extra", [("ticket_changed", {"change_md": "the title changed"}), ("overlap", {})])
def test_ticket_changed_and_overlap_are_never_answered_by_the_manager(ctx, rt, kind, extra):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer="auto")))
    waiting_run(ctx, kind, **extra)
    key = decided(ctx, rt, [{"action": "answer", "params": {"text": "go"}, "label": "Answer: go", "why": "x"},
                            {"action": "answer", "params": {"text": "wait"}, "label": "Answer: wait", "why": "x"}])
    assert go(auto.maybe_auto(rt, key)) is False
    assert review_of(rt).answered_at is None and not events(ctx.engine, "action", key)


def test_the_action_itself_refuses_a_product_answer_while_automatic(ctx, rt):
    from mifal.runtime.manager import actions

    waiting_run(ctx)
    key = decided(ctx, rt, question_options())
    row = store.get_problem(ctx.engine, key)
    token = actions.AUTOMATIC.set(True)
    try:
        with pytest.raises(actions.ApplyError):
            go(actions.execute(auto._ctx(rt), actions.ACTIONS["answer"], row, {"text": "x"}, "x"))  # noqa: SLF001
    finally:
        actions.AUTOMATIC.reset(token)
    assert review_of(rt).answered_at is None


def test_the_manager_cannot_answer_a_question_from_the_ticket_by_itself(ctx, rt):
    """#1128: an open question of the ticket is the owner's, whatever the level."""
    from mifal.runtime.manager import actions
    from mifal.schemas import PlannerQuestion

    waiting_run(ctx, question_items=[PlannerQuestion(id="tq1", question="Which db?")])
    key = decided(ctx, rt, question_options())
    row = store.get_problem(ctx.engine, key)
    token = actions.AUTOMATIC.set(True)
    try:
        with pytest.raises(actions.ApplyError) as err:
            go(actions.execute(auto._ctx(rt), actions.ACTIONS["answer"], row, {"text": "x"}, "x"))  # noqa: SLF001
    finally:
        actions.AUTOMATIC.reset(token)
    assert err.value.status == 409
    assert review_of(rt).answered_at is None


def test_the_inbox_option_of_an_answer_carries_its_draft(ctx, rt):
    from mifal import attention as attention_mod

    waiting_run(ctx)
    decided(ctx, rt, question_options())
    items, _keys = attention_mod._manager_items(ctx, "test")  # noqa: SLF001
    (item,) = items
    assert [o.draft for o in item.options] == [DRAFT, OTHER] and item.options[0].recommended


# ---- environment problems -----------------------------------------------------------------------------


def test_environment_auto_and_the_cause_is_gone_presses_retry_and_logs_why(ctx, rt):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer_environment_retry="auto")))
    waiting_run(ctx, "environment", diagnosis_md="Tests fail on main", target="n2")
    key = decided(ctx, rt, environment_options())
    assert the_problem(ctx.engine).kind == "environment" and state_of(ctx.engine, key) == "handling"
    review = review_of(rt)
    assert review.answered_by is None and review.answer_source == "manager" and review.note == ""
    assert rt.index.latest_for_issue(5).status == "queued"
    (event,) = events(ctx.engine, "action", key)
    data = store.data_of(event)
    assert data["auto"] is True and data["why"] == "main passes the tests now." and "main passes the tests now." in event.text


def test_the_brief_of_an_environment_problem_says_whether_the_base_is_red(ctx, rt):
    waiting_run(ctx, "environment", diagnosis_md="Tests fail on main", target="n2", env_needed=["PGHOST"])
    sweep_once(rt)
    row = the_problem(ctx.engine)
    brief = agent.build_brief(rt, row)
    assert "## The question" in brief and "The base branch is red now: no" in brief and "PGHOST" in brief
    assert "Tests fail on main" in brief


def test_environment_auto_answer_sends_the_coder_a_note(ctx, rt):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer="auto")))
    waiting_run(ctx, "environment", diagnosis_md="ImportError", target="n2")
    decided(ctx, rt, [environment_options()[1], environment_options()[0]])
    review = review_of(rt)
    assert review.note == "Fix the import." and review.answers == [] and review.answer_source == "manager"


def test_environment_with_an_unclear_cause_is_a_suggestion_for_the_owner(ctx, rt):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer_environment_retry="auto", answer="suggest",
                                                                draft_answer="suggest")))
    waiting_run(ctx, "environment", diagnosis_md="?", target="n2")
    key = decided(ctx, rt, [
        {"action": "draft_answer", "params": {"text": "Maybe the token expired"}, "label": "Note it", "why": "unclear"},
        environment_options()[0],
    ], confidence=0.3)
    assert go(auto.maybe_auto(rt, key)) is False
    assert state_of(ctx.engine, key) == "waiting_owner" and review_of(rt).answered_at is None


def test_an_owner_click_on_an_environment_option_records_ui(ctx, rt):
    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer_environment_retry="suggest")))
    waiting_run(ctx, "environment", diagnosis_md="x", target="n2")
    key = decided(ctx, rt, environment_options())
    go(apply.apply_option(auto._ctx(rt), key, 0))  # noqa: SLF001
    assert review_of(rt).answer_source == "ui"


def test_the_manager_source_round_trips_and_reads_as_the_manager():
    review = StepReview(kind="environment", answer_source="manager")
    assert StepReview.model_validate_json(review.model_dump_json()).answer_source == "manager"


def test_environment_retry_is_not_applied_while_the_base_is_red(ctx, rt):
    from mifal import base_red

    save_repo_settings(ctx.project, RepoSettings(manager=levels(answer_environment_retry="auto")))
    waiting_run(ctx, "environment", diagnosis_md="Tests fail on main", target="n2")
    base_red.store(ctx.engine, "abc1234def", ["tests/test_x.py::test_a"])
    key = decided(ctx, rt, environment_options())
    assert state_of(ctx.engine, key) == "waiting_owner" and review_of(rt).answered_at is None


def test_a_manager_answer_goes_through_the_request_file_in_external_mode(ctx, rt):
    from mifal.runtime.requests import take_requests
    from mifal.schemas import AnswerReviewRequest

    waiting_run(ctx, "environment", diagnosis_md="x", target="n2")
    rt._external = object()  # type: ignore[assignment]  # behave as an observer without taking a lock
    try:
        go(rt.answer_review(5, AnswerReviewRequest(answers=[], note=""), source="manager"))
    finally:
        rt._external = None
    (req,) = take_requests(rt.paths)
    assert req.action == "answer" and req.source == "manager"
