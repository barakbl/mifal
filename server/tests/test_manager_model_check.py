"""The one-time model check (#1070, docs/manager.md, "Track record"): when it is raised, the numbers it shows and its
three options. Seeded ledger rows and events, a fake clock, no sleep, no model."""

from __future__ import annotations

from datetime import timedelta

import pytest
from manager_helpers import decision
from sqlmodel import Session, select
from test_manager_agent import events, go
from test_manager_detect import ctx  # noqa: F401  (fixture)
from test_manager_learning import lctx, raw_entries  # noqa: F401
from test_manager_track_record import items, now_of

from mifal.db import SuggestionRow
from mifal.runtime.manager import agent, apply, detect, ledger, store, track
from mifal.settings import load_manager, load_repo_settings, save_repo_settings

DAY = timedelta(days=1)
OPUS = agent.OPUS
OPTIONS = [
    {"action": "resume", "params": {}, "label": "Resume", "why": "x"},
    {"action": "retry_scratch", "params": {}, "label": "Again", "why": "x"},
]


def review_item(c, n, *, at, rec=0, first=0, chosen="resume", outcome="worked", kind="question", model=OPUS,
                first_cost=0.01, opus_cost=0.05, with_first=True):
    """A problem Sonnet looked at first and `model` decided; the person chose `chosen`."""
    key = f"rev-{n}"
    store.upsert_problem(c.engine, detect.Problem(key=key, kind=kind, ticket=n, summary=f"{kind} #{n}"), at)
    first_id = None
    if with_first:
        first_id = store.add_event(
            c.engine, "decision", "first", at=at, problem_key=key, ticket=n,
            data={"valid": True, "model": agent.SONNET, "cost_usd": first_cost, **decision(options=OPTIONS, recommended=first)})
    eid = store.add_event(
        c.engine, "decision", "second", at=at, problem_key=key, ticket=n,
        data={"valid": True, "model": model, "effort": "high", "cost_usd": opus_cost, **decision(options=OPTIONS, recommended=rec)})
    store.set_state(c.engine, key, "waiting_owner", last_decision_id=eid)
    ledger.record_decision(c.engine, store.get_problem(c.engine, key), eid, at, first_id, with_first)
    with Session(c.engine) as s:
        row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == eid)).one()
        row.chosen, row.outcome, row.agreed = chosen, outcome, chosen == row.recommended
        s.add(row)
        s.commit()
    return eid


def seed(c, count, *, start=0, days_ago=1, **kw):
    for n in range(start, start + count):
        review_item(c, 1000 + n, at=now_of(c) - days_ago * DAY + timedelta(seconds=n), **kw)


def model_items(c):
    return items(c, "track:model:")


def sweep(c, plus_days=0):
    return track.raise_offers(c.runtime, now_of(c) + plus_days * DAY)


# ---- when ------------------------------------------------------------------------------------------


def test_twenty_rows_raise_it_once(lctx):
    seed(lctx, 19)
    assert sweep(lctx) == 0
    seed(lctx, 1, start=19)
    assert sweep(lctx) == 1
    assert sweep(lctx) == 0
    (item,) = model_items(lctx)
    assert item.key == f"track:model:{load_manager(lctx.project).review_model}"
    assert item.kind == "track_record" and item.state == "waiting_owner"
    assert len(events(lctx.engine, "decision", item.key)) == 1


def test_sixty_days_with_five_rows_raise_it_fewer_or_earlier_do_not(lctx):
    seed(lctx, 4, days_ago=61)
    assert sweep(lctx) == 0
    seed(lctx, 1, start=4, days_ago=1)
    assert sweep(lctx) == 1


def test_fifty_nine_days_do_not(lctx):
    seed(lctx, 5, days_ago=59)
    assert sweep(lctx) == 0
    assert sweep(lctx, plus_days=2) == 1  # the clock moves on: now 61 days after the first row


def test_other_rows_do_not_count(lctx):
    seed(lctx, 10)
    seed(lctx, 10, start=10, kind="run_failed")
    seed(lctx, 10, start=20, model=agent.SONNET)
    seed(lctx, 10, start=30, with_first=False)
    with Session(lctx.engine) as s:  # a row the person has not answered yet
        row = s.exec(select(SuggestionRow).where(SuggestionRow.problem_key == "rev-1000")).one()
        row.chosen = None
        s.add(row)
        s.commit()
    assert sweep(lctx) == 0


# ---- what it shows ---------------------------------------------------------------------------------


def test_the_numbers_match_the_rows(lctx):
    at = now_of(lctx) - DAY
    # 3 agree; 2 differ: the person took Opus's option once (worked) and Sonnet's once (failed)
    for n in range(3):
        review_item(lctx, n, at=at + timedelta(seconds=n), rec=0, first=0, chosen="resume", first_cost=0.01, opus_cost=0.03)
    review_item(lctx, 10, at=at + timedelta(seconds=10), rec=1, first=0, chosen="retry_scratch", outcome="worked",
                first_cost=0.03, opus_cost=0.07)
    review_item(lctx, 11, at=at + timedelta(seconds=11), rec=1, first=0, chosen="resume", outcome="failed",
                first_cost=0.03, opus_cost=0.07)
    rows = track.model_check_rows(lctx.engine, OPUS)
    stats = track.model_check_stats(lctx.engine, rows)
    assert (stats["items"], stats["agreed"], stats["took_review"], stats["took_first"]) == (5, 3, 1, 1)
    assert stats["differing"] == [
        {"ticket": 10, "first_opinion": "resume", "first_label": "Resume", "recommended": "retry_scratch",
         "recommended_label": "Again", "chosen": "retry_scratch", "outcome": "worked"},
        {"ticket": 11, "first_opinion": "resume", "first_label": "Resume", "recommended": "retry_scratch",
         "recommended_label": "Again", "chosen": "resume", "outcome": "failed"},
    ]
    assert stats["cost_items"] == 5
    assert stats["cost_first"] == pytest.approx((3 * 0.01 + 2 * 0.03) / 5)
    assert stats["cost_both"] == pytest.approx((3 * 0.04 + 2 * 0.10) / 5)
    text = track.model_check_text(OPUS, stats)
    assert "same option in 3 of 5" in text and '#11: Sonnet resume "Resume" / ' + OPUS + ' retry_scratch "Again" / you chose resume / failed' in text
    assert f"took {OPUS}'s option 1 times and Sonnet's 1 times" in text.replace("You ", "")


def test_same_action_with_another_label_is_a_difference(lctx):
    at = now_of(lctx) - DAY
    two = [{"action": "answer", "params": {}, "label": "Done, continue", "why": "x"},
           {"action": "answer", "params": {}, "label": "Not done", "why": "x"}]
    key = "same-action"
    store.upsert_problem(lctx.engine, detect.Problem(key=key, kind="question", ticket=77, summary="q"), at)
    f = store.add_event(lctx.engine, "decision", "first", at=at, problem_key=key, ticket=77,
                        data={"valid": True, "model": agent.SONNET, "cost_usd": 0.01, **decision(options=two, recommended=0)})
    e = store.add_event(lctx.engine, "decision", "second", at=at, problem_key=key, ticket=77,
                        data={"valid": True, "model": OPUS, "cost_usd": 0.05, **decision(options=two, recommended=1)})
    store.set_state(lctx.engine, key, "waiting_owner", last_decision_id=e)
    ledger.record_decision(lctx.engine, store.get_problem(lctx.engine, key), e, at, f, True)
    with Session(lctx.engine) as s:
        row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == e)).one()
        row.chosen, row.outcome = "answer", "worked"
        s.add(row)
        s.commit()
    stats = track.model_check_stats(lctx.engine, track.model_check_rows(lctx.engine, OPUS))
    assert stats["agreed"] == 0 and stats["differing"][0]["ticket"] == 77
    assert "#77: Sonnet answer \"Done, continue\"" in track.model_check_text(OPUS, stats)


def test_an_item_without_sonnets_event_is_left_out_of_the_cost(lctx):
    seed(lctx, 2, first_cost=0.02, opus_cost=0.04)
    review_item(lctx, 50, at=now_of(lctx) - DAY, with_first=True)
    with Session(lctx.engine) as s:
        row = s.exec(select(SuggestionRow).where(SuggestionRow.problem_key == "rev-50")).one()
        row.decision_event_id = None
        s.add(row)
        s.commit()
    stats = track.model_check_stats(lctx.engine, track.model_check_rows(lctx.engine, OPUS))
    assert stats["items"] == 3 and stats["cost_items"] == 2 and stats["cost_both"] == pytest.approx(0.06)


def test_the_item_carries_three_options_and_the_numbers(lctx):
    seed(lctx, 20)
    sweep(lctx)
    (item,) = model_items(lctx)
    (event,) = events(lctx.engine, "decision", item.key)
    data = store.data_of(event)
    assert [o["action"] for o in data["options"]] == ["keep_review_model", "review_back_to_sonnet", "ask_again_later"]
    assert data["track_record"] is True and data["model_check"]["items"] == 20
    assert "same option in 20 of 20" in data["analysis"]


# ---- the options -----------------------------------------------------------------------------------


def raised(c):
    seed(c, 20)
    sweep(c)
    (item,) = model_items(c)
    return item


def test_keep_resolves_and_it_is_not_asked_again(lctx):
    item = raised(lctx)
    go(apply.apply_option(lctx, item.key, 0))
    assert store.get_problem(lctx.engine, item.key).state == "resolved"
    seed(lctx, 20, start=100)
    assert sweep(lctx) == 0
    assert len(model_items(lctx)) == 1


def test_a_new_review_model_raises_again(lctx):
    item = raised(lctx)
    go(apply.apply_option(lctx, item.key, 0))
    settings = load_repo_settings(lctx.project)
    save_repo_settings(lctx.project, settings.model_copy(update={
        "manager": settings.manager.model_copy(update={"review_model": "claude-fable-5-2"})}))
    seed(lctx, 20, start=100, model="claude-fable-5-2")
    assert sweep(lctx) == 1
    assert {p.key for p in model_items(lctx)} == {item.key, "track:model:claude-fable-5-2"}


def test_dismiss_ends_it_for_that_model(lctx):
    item = raised(lctx)
    apply.dismiss(lctx, item.key)
    seed(lctx, 20, start=100)
    assert sweep(lctx) == 0


def test_back_to_sonnet_changes_only_this_repo_and_undo_restores(lctx):
    item = raised(lctx)
    before = load_repo_settings(lctx.project)
    assert before.manager.review_model is None
    effective = load_manager(lctx.project)
    go(apply.apply_option(lctx, item.key, 1))
    after = load_repo_settings(lctx.project)
    assert (after.manager.review_model, after.manager.review_effort) == (effective.model, effective.effort)
    assert after.manager.model_copy(update={"review_model": None, "review_effort": None}) == before.manager
    assert store.get_problem(lctx.engine, item.key).state == "resolved"
    (choice,) = events(lctx.engine, "owner_choice", item.key)
    assert store.data_of(choice)["action"] == "review_back_to_sonnet" and store.data_of(choice)["undo"]["undoable"]
    assert any("Back to Sonnet" in e for e in raw_entries())
    go(apply.undo_event(lctx, choice.id))
    restored = load_repo_settings(lctx.project)
    assert (restored.manager.review_model, restored.manager.review_effort) == (None, None)
    assert load_manager(lctx.project).review_model == effective.review_model
    with pytest.raises(Exception) as err:
        go(apply.undo_event(lctx, choice.id))
    assert getattr(err.value, "status", None) == 409
    assert sweep(lctx) == 0  # an Undo settles it too


def test_undo_puts_back_values_the_repo_had(lctx):
    settings = load_repo_settings(lctx.project)
    save_repo_settings(lctx.project, settings.model_copy(update={
        "manager": settings.manager.model_copy(update={"review_model": OPUS, "review_effort": "medium"})}))
    item = raised(lctx)
    go(apply.apply_option(lctx, item.key, 1))
    (choice,) = events(lctx.engine, "owner_choice", item.key)
    go(apply.undo_event(lctx, choice.id))
    again = load_repo_settings(lctx.project).manager
    assert (again.review_model, again.review_effort) == (OPUS, "medium")


def test_back_to_sonnet_refuses_when_the_review_model_changed(lctx):
    item = raised(lctx)
    settings = load_repo_settings(lctx.project)
    save_repo_settings(lctx.project, settings.model_copy(update={
        "manager": settings.manager.model_copy(update={"review_model": "claude-fable-5-2"})}))
    with pytest.raises(Exception) as err:
        go(apply.apply_option(lctx, item.key, 1))
    assert getattr(err.value, "status", None) == 409


def test_ask_again_counts_twenty_more_from_now(lctx):
    item = raised(lctx)
    go(apply.apply_option(lctx, item.key, 2))
    assert store.get_problem(lctx.engine, item.key).state == "resolved"
    (choice,) = events(lctx.engine, "owner_choice", item.key)
    assert store.data_of(choice)["model_check_model"] == OPUS
    # the 20 rows from before do not count; 19 new ones raise nothing, the 20th does
    later = now_of(lctx) + DAY
    for n in range(19):
        review_item(lctx, 2000 + n, at=later + timedelta(seconds=n))
    assert track.raise_offers(lctx.runtime, later + DAY) == 0
    review_item(lctx, 2019, at=later + timedelta(seconds=19))
    assert track.raise_offers(lctx.runtime, later + DAY) == 1
    assert {p.key for p in model_items(lctx)} == {item.key, f"{item.key}:1"}


def test_it_is_never_automatic_or_offered_to_the_agent(lctx):
    from mifal.runtime.manager import actions

    item = raised(lctx)
    row = store.get_problem(lctx.engine, item.key)
    assert row.kind == "track_record"
    assert {"keep_review_model", "review_back_to_sonnet", "ask_again_later"} <= set(actions.TRACK_ONLY)
