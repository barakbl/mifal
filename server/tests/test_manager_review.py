"""Problems of a run that waits for a person (#1065, docs/manager.md, "The agent"): the review model decides after
Sonnet's first opinion, the cause is validated, and "what you usually pick" is computed from the ledger. A fake agent;
no sleep; the manager's clock is a fake."""

from __future__ import annotations

import pytest
from manager_helpers import decision
from pydantic import ValidationError
from sqlmodel import Session, select
from test_manager_agent import SONNET, failing_harness, failed_ticket, go, switch_on, the_problem
from test_manager_detect import ctx  # noqa: F401  (fixture)
from test_manager_ledger import apply_it, decided, minutes, the_row

from mifal.db import ManagerProblemRow, SuggestionRow
from mifal.runtime.manager import agent, ledger, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import ManagerDecision, RepoSettings
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

OPUS_REVIEW = "claude-opus-5-6"


def as_kind(engine, key: str, kind: str) -> None:
    with Session(engine) as s:
        row = s.get(ManagerProblemRow, key)
        row.kind = kind
        s.add(row)
        s.commit()


def answer(req, cause="missing_input", confidence=0.9, **over):
    """Sonnet recommends the first option, the review model the second."""
    return decision(cause=cause, confidence=confidence, recommended=0 if req.model == SONNET else 1, **over)


async def decide_as(h, kind: str) -> str:
    await failed_ticket(h)
    switch_on(h.project)
    sweep_once(h.rt)
    key = the_problem(h.engine).key
    as_kind(h.engine, key, kind)
    return await agent.decide(h.rt, key)


@pytest.mark.parametrize("kind", ["question", "needs_review"])
def test_a_review_problem_is_decided_by_the_review_pair_after_a_first_opinion(tmp_path, kind):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=answer)
        assert await decide_as(h, kind) == "decided"
        assert [(c.model, c.effort) for c in spy.calls] == [(SONNET, "medium"), (OPUS_REVIEW, "high")]
        row = the_row(h.engine)
        assert row.escalated is True and row.first_opinion == "resume" and row.recommended == "retry_scratch"
        assert row.model == OPUS_REVIEW
        await h.rt.stop()

    go(main())


def test_the_review_pair_comes_from_the_settings(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=answer)
        await failed_ticket(h)
        save_repo_settings(h.project, RepoSettings(manager=ManagerSettings(
            enabled=True, daily_cap_usd=5, review_model="claude-fable-5-2", review_effort="low")))
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        as_kind(h.engine, key, "question")
        await agent.decide(h.rt, key)
        assert [(c.model, c.effort) for c in spy.calls] == [(SONNET, "medium"), ("claude-fable-5-2", "low")]
        await h.rt.stop()

    go(main())


def test_other_kinds_keep_the_confidence_rule(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=answer)
        assert await decide_as(h, "run_failed") == "decided"
        assert spy.models == [SONNET]  # confidence 0.9: Sonnet's answer stays
        assert the_row(h.engine).escalated is False
        await h.rt.stop()

    go(main())


def test_a_unsure_answer_of_another_kind_uses_the_escalation_pair(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: answer(r, confidence=0.4 if r.model == SONNET else 0.9))
        await decide_as(h, "run_failed")
        assert [(c.model, c.effort) for c in spy.calls] == [(SONNET, "medium"), (agent.OPUS, "medium")]
        await h.rt.stop()

    go(main())


def test_the_cap_reached_after_the_first_opinion_keeps_sonnets_answer(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=answer, cost=6.0)
        assert await decide_as(h, "question") == "decided"
        assert spy.models == [SONNET]
        row = the_row(h.engine)
        assert row.model == SONNET and row.escalated is False
        await h.rt.stop()

    go(main())


def test_an_invalid_cause_is_asked_again_once_and_then_fails(tmp_path):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=lambda r: decision(cause="because"))
        assert await decide_as(h, "question") == "failed"
        assert spy.models == [SONNET, SONNET]
        await h.rt.stop()

    go(main())


def test_the_cause_is_stored_with_the_decision(tmp_path):
    async def main():
        h, _, _, _ = failing_harness(tmp_path, reply=lambda r: answer(r, cause="not_doable_in_run"))
        await decide_as(h, "question")
        row = store.get_problem(h.engine, the_problem(h.engine).key)
        assert store.data_of(store.get_event(h.engine, row.last_decision_id))["cause"] == "not_doable_in_run"
        await h.rt.stop()

    go(main())


def test_an_owner_choice_on_a_review_kind_goes_straight_to_the_review_pair(tmp_path, monkeypatch):
    async def main():
        h, _, spy, _ = failing_harness(tmp_path, reply=answer)
        await failed_ticket(h)
        switch_on(h.project)
        sweep_once(h.rt)
        key = the_problem(h.engine).key
        as_kind(h.engine, key, "question")
        monkeypatch.setattr(agent, "had_owner_choice", lambda rt, k: True)
        await agent.decide(h.rt, key)
        assert [(c.model, c.effort) for c in spy.calls] == [(OPUS_REVIEW, "high")]
        await h.rt.stop()

    go(main())


def test_a_decision_without_a_cause_still_loads_and_a_bad_one_is_refused():
    assert ManagerDecision(**decision()).cause is None
    assert ManagerDecision(**decision(cause="skill")).cause == "skill"
    with pytest.raises(ValidationError):
        ManagerDecision(**decision(cause="laziness"))


# ---- what the owner usually picks: computed by code ------------------------------------------------


def pick(ctx, n: int, action: str, kind: str = "question", source: str = "inbox") -> None:
    eid = decided(ctx, key=f"k{n}", kind=kind, ticket=n, at=minutes(n))
    apply_it(ctx, eid, action=action, at=minutes(n + 1), source=source)


def test_the_usual_choice_needs_three_earlier_items(ctx):  # noqa: F811
    pick(ctx, 1, "resume")
    pick(ctx, 2, "resume")
    assert ledger.usual_choice(ctx.engine, "question") is None
    pick(ctx, 3, "park")
    assert ledger.usual_choice(ctx.engine, "question") == "You picked resume in 2 of the last 3 items of this kind"


def test_the_usual_choice_ignores_other_kinds_automatic_picks_and_the_problem_itself(ctx):  # noqa: F811
    for n in (1, 2, 3):
        pick(ctx, n, "resume")
    pick(ctx, 4, "park", kind="run_failed")
    pick(ctx, 5, "park", source="auto")
    assert ledger.usual_choice(ctx.engine, "question") == "You picked resume in 3 of the last 3 items of this kind"
    assert ledger.usual_choice(ctx.engine, "question", exclude_key="k3") is None


def test_the_usual_choice_looks_at_the_last_ten_only(ctx):  # noqa: F811
    for n in range(1, 4):
        pick(ctx, n, "park")
    for n in range(4, 14):
        pick(ctx, n, "resume")
    assert ledger.usual_choice(ctx.engine, "question") == "You picked resume in 10 of the last 10 items of this kind"


def test_the_attention_item_carries_the_cause_and_the_usual_choice_only_for_review_kinds(ctx):  # noqa: F811
    from mifal import attention as attention_mod

    switch_on(ctx.project)
    for n in (1, 2, 3):
        pick(ctx, n, "resume")
    eid = decided(ctx, key="k9", kind="question", ticket=9, at=minutes(9))
    decided(ctx, key="k10", kind="run_failed", ticket=10, at=minutes(10))
    items, _ = attention_mod._manager_items(ctx, "proj")  # noqa: SLF001
    by_key = {i.problem_key: i for i in items}
    assert by_key["k9"].usual_choice == "You picked resume in 3 of the last 3 items of this kind"
    assert by_key["k10"].usual_choice is None
    assert eid


def test_a_send_back_option_carries_its_note_for_the_review_card():
    from mifal import attention as attention_mod

    note = attention_mod._note_of  # noqa: SLF001
    assert note({"action": "send_back", "params": {"note": "Fix the failing test"}}) == "Fix the failing test"
    assert note({"action": "send_back", "params": {"note": "  "}}) is None
    assert note({"action": "resume", "params": {"note": "x"}}) is None
    assert note({"action": "send_back"}) is None
