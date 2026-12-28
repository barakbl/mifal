"""The Lab's store (#1385, docs/lab.md): states, the lock, completeness, replications, the count of experiments."""

from __future__ import annotations

import itertools
import json

import pytest
import yaml
from lab_helpers import FakeRunner, install
from sqlalchemy import text
from sqlmodel import Session

from mifal import lab
from mifal.db import LabExperimentRow, create_tables, make_engine

REPO = "r"


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def runner(monkeypatch):
    """A runner that starts nothing: the first real one comes with #1388. Returns the ids it was started for."""
    return install(monkeypatch).started_on


def body(**kw):
    d = yaml.safe_load(lab.TEMPLATE)
    d.update(kw)
    return d


def draft(engine, **kw) -> int:
    return lab.create(engine, REPO, body(**kw), "owner").id


def at(engine, state: str, **kw) -> int:
    """A Trial in `state`, moved there by the real writers."""
    i = draft(engine, **kw)
    lab.submit(engine, REPO, i, "owner")
    if state == "waiting":
        return i
    lab.approve(engine, REPO, i, "owner")
    if state == "running":
        return i
    if state == "paused":
        lab.pause(engine, i, "ticket", "ticket #12 is running")
        return i
    if state == "stopped":
        lab.stop(engine, REPO, i, "no", "owner")
        return i
    lab.finish(engine, i, "clear", {"n": 20})
    if state == "decided":
        lab.decide(engine, REPO, i, "rejected", "no", "owner")
    return i


def counted(engine, verdict="clear", **kw) -> int:
    i = at(engine, "running", **kw)
    lab.finish(engine, i, verdict, {})
    return i


def row_of(engine, i) -> LabExperimentRow:
    return lab.get_row(engine, i)


def refused(status: int, fn, *a, **kw) -> str:
    with pytest.raises(lab.LabError) as e:
        fn(*a, **kw)
    assert e.value.status == status and e.value.message.startswith("error: ") and " next: " in e.value.message
    return e.value.message


# -- states -----------------------------------------------------------------------------------------------------

STATES = lab.STATES
ALLOWED = {(a, b) for a, tos in lab.MOVES.items() for b in tos}


def test_the_allowed_moves_are_the_contract():
    assert ALLOWED == {("draft", "waiting"), ("waiting", "running"), ("waiting", "stopped"), ("running", "paused"), ("running", "counted"),
                       ("running", "stopped"), ("paused", "running"), ("paused", "stopped"), ("counted", "decided")}


@pytest.mark.parametrize("old,new", list(itertools.product(STATES, STATES)))
def test_every_move_pair(engine, runner, old, new):
    i = at(engine, "counted" if old == "decided" else old) if old != "draft" else draft(engine)
    if old == "decided":
        lab.decide(engine, REPO, i, "rejected", "n", "owner")
    assert row_of(engine, i).state == old
    if (old, new) in ALLOWED:
        lab._move(engine, i, new, "test")
        assert row_of(engine, i).state == new
    else:
        refused(409, lab._move, engine, i, new, "test")
        assert row_of(engine, i).state == old


def test_the_writers_follow_the_moves(engine, runner):
    i = draft(engine)
    refused(409, lab.approve, engine, REPO, i, "owner")  # a draft: names --submit
    assert "--submit" in refused(409, lab.approve, engine, REPO, i, "owner")
    refused(409, lab.stop, engine, REPO, i, "x", "owner")
    refused(409, lab.decide, engine, REPO, i, "adopted", "x", "owner")
    lab.submit(engine, REPO, i, "owner")
    refused(409, lab.submit, engine, REPO, i, "owner")
    row = lab.approve(engine, REPO, i, "owner")
    assert row.state == "running" and row.locked_at and row.plan_hash and runner == [i]
    refused(409, lab.approve, engine, REPO, i, "owner")
    lab.finish(engine, i, "clear", {})
    row, warnings = lab.decide(engine, REPO, i, "rejected", "not worth it", "owner")
    assert (row.state, row.decision, row.decision_note, warnings) == ("decided", "rejected", "not worth it", [])
    refused(409, lab.stop, engine, REPO, i, "x", "owner")


def test_a_stop_keeps_its_reason_and_needs_one(engine, runner):
    i = at(engine, "waiting")
    refused(422, lab.stop, engine, REPO, i, " ", "owner")
    assert lab.stop(engine, REPO, i, "too costly", "owner").stop_reason == "too costly"


def test_events_say_who_did_what(engine, runner):
    i = at(engine, "running")
    ev = lab.events_of(engine, i)
    assert [(e["kind"], e["to_state"], e["who"]) for e in ev] == [("created", "draft", "owner"), ("state", "waiting", "owner"), ("state", "running", "owner")]


def test_a_runner_that_fails_stops_the_experiment(engine, monkeypatch):
    class Boom(FakeRunner):
        def start(self, engine, row):
            raise RuntimeError("no box")

    install(monkeypatch, Boom())
    i = draft(engine)
    lab.submit(engine, REPO, i, "owner")
    assert "no box" in refused(409, lab.approve, engine, REPO, i, "owner")
    row = row_of(engine, i)
    assert row.state == "stopped" and "no box" in row.stop_reason


def test_approve_without_a_runner_is_refused(engine):
    i = draft(engine)
    lab.submit(engine, REPO, i, "owner")
    assert "only the Planner step can be replayed" in refused(409, lab.approve, engine, REPO, i, "owner")  # #1388: the advice is no longer "wait"
    assert row_of(engine, i).state == "waiting" and not row_of(engine, i).plan_hash


# -- the lock ---------------------------------------------------------------------------------------------------

SAMPLE = {
    "mode": "explore", "question": "Other?", "source": "5", "background": "x", "background_refs": ["a"], "h1": "x", "h0": "y",
    "other_explanations": "z", "change": {"field": "other", "a": "1", "b": "2"}, "step": "planner", "main_measure": "m",
    "side_measures": ["s"], "min_difference": 0.5, "tickets": 30, "looks": [10, 20, 30], "budget_usd": 10,
    "own": {"cases": {"repeat": 10}, "score": "echo 1", "unit": "s", "better": "lower"},
}


@pytest.mark.parametrize("field", [f for f in lab.PLAN_FIELDS if f != "replicates"])
def test_after_approval_no_plan_field_changes(engine, runner, field):
    i = at(engine, "running")
    before = lab.plan_of(row_of(engine, i))
    refused(409, lab.edit, engine, REPO, i, {field: SAMPLE[field]}, "owner")
    assert lab.plan_of(row_of(engine, i)) == before
    assert lab.plan_hash(row_of(engine, i)) == row_of(engine, i).plan_hash


def test_a_waiting_plan_is_also_fixed(engine, runner):
    i = at(engine, "waiting")
    refused(409, lab.edit, engine, REPO, i, {"budget_usd": 1}, "owner")


def test_the_replicates_field_cannot_be_set_by_hand(engine):
    refused(422, lab.edit, engine, REPO, draft(engine), {"replicates": 1}, "owner")


def test_a_new_version_leaves_the_old_record_as_it_was(engine, runner):
    i = at(engine, "running")
    before = lab.view(row_of(engine, i))
    events = lab.events_of(engine, i)
    new = lab.new_version(engine, REPO, i, "owner")
    assert (new.version, new.previous_id, new.state, new.plan_hash) == (2, i, "draft", "")
    assert lab.plan_of(new) == lab.plan_of(row_of(engine, i))
    assert lab.view(row_of(engine, i)) == before and lab.events_of(engine, i) == events
    refused(409, lab.new_version, engine, REPO, i, "owner")  # one newer version at a time
    refused(409, lab.new_version, engine, REPO, new.id, "owner")  # a draft is edited
    assert lab.edit(engine, REPO, new.id, {"budget_usd": 12}, "owner").budget_usd == 12


# -- completeness and values ------------------------------------------------------------------------------------


def test_an_incomplete_draft_is_saved_and_refused_with_every_missing_field(engine):
    i = lab.create(engine, REPO, {"question": "Is it?"}, "owner").id
    msg = refused(422, lab.submit, engine, REPO, i, "owner")
    for f in ("background", "h1", "h0", "change", "main_measure", "tickets", "budget_usd"):
        assert f in msg
    assert "question" not in msg.split("missing")[1]


def test_approve_checks_completeness_again(engine, runner):
    i = at(engine, "waiting")
    with Session(engine) as s:  # a row damaged behind the store's back
        r = s.get(LabExperimentRow, i)
        r.h0 = ""
        s.add(r)
        s.commit()
    assert "h0" in refused(422, lab.approve, engine, REPO, i, "owner")


def test_a_draft_without_background_is_refused_but_nothing_known_is_fine(engine):
    i = draft(engine, background="")
    assert "background" in refused(422, lab.submit, engine, REPO, i, "owner")
    lab.edit(engine, REPO, i, {"background": "Nothing known"}, "owner")
    assert lab.submit(engine, REPO, i, "owner").state == "waiting"


def test_an_explore_draft_needs_only_question_background_and_budget(engine):
    i = lab.create(engine, REPO, {"mode": "explore", "question": "What is slow?", "background": "Nothing known", "budget_usd": 5}, "owner").id
    assert lab.submit(engine, REPO, i, "owner").state == "waiting"
    j = lab.create(engine, REPO, {"mode": "explore"}, "owner").id
    msg = refused(422, lab.submit, engine, REPO, j, "owner")
    assert "question, background, budget_usd" in msg


def test_submit_fills_in_the_default_looks(engine):
    i = draft(engine, looks=[], tickets=25)
    assert json.loads(lab.submit(engine, REPO, i, "owner").looks_json) == [10, 20]


@pytest.mark.parametrize("bad", [
    {"budget_usd": 101}, {"budget_usd": 0}, {"budget_usd": -1}, {"budget_usd": "5"}, {"budget_usd": True},
    {"tickets": 9}, {"tickets": 61}, {"tickets": 20.5}, {"looks": [15]}, {"looks": [20, 10]}, {"looks": [10, 10]}, {"tickets": 10, "looks": [10, 20]},
    {"question": "Is it"}, {"mode": "other"}, {"step": "coder"}, {"source": "someone"}, {"min_difference": 0},
    {"change": {"field": "m", "a": "x", "b": "x"}},
    {"change": {"field": "m", "a": {"model": "o", "effort": "h"}, "b": {"effort": "h", "model": "o"}}},
    {"change": [{"field": "m", "a": "x", "b": "y"}, {"field": "n", "a": "x", "b": "y"}]},
    {"change": {"field": "m", "a": "x", "b": "y", "extra": 1}}, {"change": {"field": "M x", "a": "x", "b": "y"}},
    {"change": {"field": "m", "a": "x"}}, {"change": {"field": "m", "a": {"k": [1]}, "b": "y"}},
    {"changes": [{"field": "m", "a": "x", "b": "y"}]}, {"nonsense": 1}, {"main_measure": "m", "side_measures": ["m"]},
])
def test_bad_values_are_refused_at_once(engine, bad):
    refused(422, lab.create, engine, REPO, bad, "owner")
    i = draft(engine)
    refused(422, lab.edit, engine, REPO, i, bad, "owner")


def test_a_budget_of_exactly_100_and_a_flat_side_are_accepted(engine):
    assert lab.create(engine, REPO, body(budget_usd=100), "owner").budget_usd == 100


def test_the_template_is_a_complete_trial(engine):
    parsed = yaml.safe_load(lab.TEMPLATE)
    assert parsed["change"]["a"] == {"model": "sonnet", "effort": "high"} and parsed["change"]["b"] == {"model": "opus", "effort": "high"}
    i = lab.create(engine, REPO, parsed, "owner").id
    assert lab.missing(row_of(engine, i)) == []


def test_every_glossary_word_is_in_the_contract():
    contract = (__import__("pathlib").Path(__file__).parents[2] / "docs" / "lab.md").read_text()
    for plain, science in lab.GLOSSARY.values():
        assert plain in contract, plain


# -- earlier experiments ----------------------------------------------------------------------------------------


def test_a_draft_lists_earlier_experiments_on_the_same_step_and_change(engine, runner):
    done = counted(engine, "not_proven")
    stopped = at(engine, "stopped")
    plain_draft = draft(engine)
    other = draft(engine, change={"field": "planner_prompt", "a": "x", "b": "y"})
    new = lab.create(engine, REPO, body(), "owner")
    ids = {e["id"]: e for e in lab.earlier(engine, new)}
    assert set(ids) == {done, stopped, plain_draft}
    assert ids[done]["verdict"] == "not_proven" and ids[stopped]["state"] == "stopped" and ids[plain_draft]["verdict"] is None
    assert other not in ids
    assert lab.detail(engine, new)["earlier"] and not lab.earlier(engine, row_of(engine, done))


def test_earlier_is_per_repo(engine):
    draft(engine)
    other = lab.create(engine, "other", body(), "owner")
    assert lab.earlier(engine, other) == []


# -- replication ------------------------------------------------------------------------------------------------


def replicate(engine, orig, budget=None, tickets=None, **kw):
    b = {"replicates": orig, **({"budget_usd": budget} if budget else {})}
    r = lab.create(engine, REPO, b, "owner")
    return r.id


def run_replication(engine, orig, verdict, tickets):
    r = replicate(engine, orig)
    lab.submit(engine, REPO, r, "owner")
    lab.approve(engine, REPO, r, "owner")
    lab.set_tickets(engine, r, tickets)
    lab.finish(engine, r, verdict, {})
    return r


def test_a_replication_has_the_plan_of_its_original_and_only_its_budget_changes(engine, runner):
    orig = counted(engine)
    r = lab.create(engine, REPO, {"replicates": orig, "budget_usd": 25}, "owner")
    assert r.replicates == orig and r.state == "draft" and r.budget_usd == 25
    assert {k: v for k, v in lab.plan_of(r).items() if k not in ("replicates", "budget_usd")} == {k: v for k, v in lab.plan_of(row_of(engine, orig)).items() if k not in ("replicates", "budget_usd")}
    assert lab.edit(engine, REPO, r.id, {"budget_usd": 30}, "owner").budget_usd == 30
    for field in (f for f in lab.PLAN_FIELDS if f not in ("budget_usd", "replicates")):
        refused(422, lab.edit, engine, REPO, r.id, {field: SAMPLE[field]}, "owner")
    refused(422, lab.create, engine, REPO, {"replicates": orig, "h1": "other"}, "owner")
    assert lab.create(engine, REPO, {"replicates": orig}, "owner").budget_usd == row_of(engine, orig).budget_usd


def test_a_replication_needs_approval_and_a_runner(engine, runner):
    orig = counted(engine)
    r = replicate(engine, orig)
    assert "--submit" in refused(409, lab.approve, engine, REPO, r, "owner")
    lab.submit(engine, REPO, r, "owner")
    assert lab.approve(engine, REPO, r, "owner").state == "running"


@pytest.mark.parametrize("state", ["draft", "waiting", "running", "stopped"])
def test_only_a_counted_trial_can_be_replicated(engine, runner, state):
    refused(409, lab.create, engine, REPO, {"replicates": at(engine, state) if state != "draft" else draft(engine)}, "owner")


def test_a_replication_cannot_be_replicated_or_get_a_new_version(engine, runner):
    orig = counted(engine)
    r = run_replication(engine, orig, "clear", list(range(100, 120)))
    refused(409, lab.create, engine, REPO, {"replicates": r}, "owner")
    refused(409, lab.new_version, engine, REPO, r, "owner")
    refused(404, lab.create, engine, REPO, {"replicates": 999}, "owner")


def test_a_replication_that_shares_a_ticket_is_refused(engine, runner):
    orig = counted(engine)
    lab.set_tickets  # the original's tickets were picked while it ran
    with Session(engine) as s:
        r = s.get(LabExperimentRow, orig)
        r.ticket_list_json = json.dumps(list(range(1, 21)))
        s.add(r)
        s.commit()
    first = replicate(engine, orig)
    second = replicate(engine, orig)
    for r in (first, second):
        lab.submit(engine, REPO, r, "owner")
        lab.approve(engine, REPO, r, "owner")
    assert "20" in refused(422, lab.set_tickets, engine, first, list(range(20, 40)))  # shares 20 with the original
    lab.set_tickets(engine, first, list(range(21, 41)))
    assert "40" in refused(422, lab.set_tickets, engine, second, list(range(40, 60)))  # shares 40 with the first replication
    refused(409, lab.set_tickets, engine, first, list(range(21, 41)))  # once
    refused(422, lab.set_tickets, engine, second, list(range(41, 60)))  # wrong count
    assert lab.set_tickets(engine, second, list(range(41, 61))).state == "running"


def test_tickets_are_picked_only_while_running(engine, runner):
    refused(409, lab.set_tickets, engine, draft(engine), list(range(20)))


def test_the_original_is_not_repeated_until_a_replication_finishes(engine, runner):
    orig = counted(engine)
    assert lab.detail(engine, row_of(engine, orig))["replication"] == "not_repeated"
    r = replicate(engine, orig)
    assert lab.detail(engine, row_of(engine, orig))["replication"] == "not_repeated"
    assert [x["id"] for x in lab.detail(engine, row_of(engine, orig))["replications"]] == [r]
    assert lab.detail(engine, row_of(engine, r))["replication"] is None
    assert lab.detail(engine, row_of(engine, draft(engine)))["replication"] is None


@pytest.mark.parametrize("original,again,expected", [
    ("clear", "clear", "confirmed"), ("worse", "worse", "confirmed"),
    ("clear", "worse", "not_confirmed"), ("clear", "leaning", "not_confirmed"), ("clear", "no_difference_seen", "not_confirmed"),
    ("clear", "not_proven", "not_confirmed"), ("worse", "clear", "not_confirmed"), ("leaning", "leaning", "not_confirmed"),
])
def test_every_verdict_of_a_replication(engine, runner, original, again, expected):
    orig = counted(engine, original)
    run_replication(engine, orig, again, list(range(100, 120)))
    assert lab.detail(engine, row_of(engine, orig))["replication"] == expected
    assert lab.view(row_of(engine, orig))["verdict"] == original  # both stay visible, never added together


def test_the_newest_finished_replication_wins(engine, runner):
    orig = counted(engine)
    run_replication(engine, orig, "clear", list(range(100, 120)))
    assert lab.detail(engine, row_of(engine, orig))["replication"] == "confirmed"
    run_replication(engine, orig, "not_proven", list(range(200, 220)))
    assert lab.detail(engine, row_of(engine, orig))["replication"] == "not_confirmed"
    replicate(engine, orig)  # an unfinished one does not count
    assert lab.detail(engine, row_of(engine, orig))["replication"] == "not_confirmed"


def test_nothing_is_written_to_the_original(engine, runner):
    orig = counted(engine)
    before = lab.view(row_of(engine, orig))
    run_replication(engine, orig, "clear", list(range(100, 120)))
    assert lab.view(row_of(engine, orig)) == before


def test_adopting_a_clear_trial_that_is_not_confirmed_warns_and_works(engine, runner):
    orig = counted(engine, "clear")
    row, warnings = lab.decide(engine, REPO, orig, "adopted", "good", "owner")
    assert row.state == "decided" and row.decision == "adopted" and len(warnings) == 1 and "not confirmed" in warnings[0]


def test_adopting_a_confirmed_trial_does_not_warn(engine, runner):
    orig = counted(engine, "clear")
    run_replication(engine, orig, "clear", list(range(100, 120)))
    assert lab.decide(engine, REPO, orig, "adopted", "good", "owner")[1] == []


def test_only_adopting_a_clear_trial_warns(engine, runner):
    assert lab.decide(engine, REPO, counted(engine, "clear"), "rejected", "n", "owner")[1] == []
    assert lab.decide(engine, REPO, counted(engine, "leaning"), "adopted", "n", "owner")[1] == []


def test_a_decision_is_one_of_three_and_its_note_is_optional_text(engine, runner):
    i = counted(engine)
    refused(422, lab.decide, engine, REPO, i, "maybe", "n", "owner")
    refused(422, lab.decide, engine, REPO, i, "adopted", 5, "owner")  # #1422: a note may be missing or blank, but it is text
    assert row_of(engine, i).state == "counted"
    moved, _warnings = lab.decide(engine, REPO, i, "adopted", "", "owner")
    assert (moved.state, moved.decision, moved.decision_note) == ("decided", "adopted", "")


# -- the count of experiments ---------------------------------------------------------------------------------


def test_the_count_with_0_1_and_20_counted_trials(engine, runner):
    assert lab.list_experiments(engine, REPO)["count"] == {
        "counted": 0, "with_difference": 0, "expected_false": 0.0,
        "text": "0 Trials counted, 0 with a difference. Expected false results: 0.0. If nothing really differed, about 1 in 20 Trials would still show a difference by chance.",
        "chance_text": ""}
    counted(engine, "clear")
    one = lab.list_experiments(engine, REPO)["count"]
    assert (one["counted"], one["with_difference"], one["expected_false"]) == (1, 1, 0.1)
    assert one["text"].startswith("1 Trial counted, 1 with a difference. Expected false results: 0.1.")
    for i in range(19):
        counted(engine, "worse" if i < 3 else "no_difference_seen")
    c = lab.list_experiments(engine, REPO)["count"]
    assert c["text"] == ("20 Trials counted, 4 with a difference. Expected false results: 1.0. "
                         "If nothing really differed, about 1 in 20 Trials would still show a difference by chance.")
    assert "expect up to" not in c["text"] and (c["counted"], c["with_difference"], c["expected_false"]) == (20, 4, 1.0)


def test_the_count_leaves_out_self_checks_drafts_and_stopped_ones(engine, runner):
    counted(engine, "clear")
    check = counted(engine, "clear")
    with Session(engine) as s:
        r = s.get(LabExperimentRow, check)
        r.self_check = "same_against_same"
        s.add(r)
        s.commit()
    draft(engine)
    at(engine, "waiting")
    at(engine, "running")
    at(engine, "stopped")
    done = at(engine, "decided")
    c = lab.list_experiments(engine, REPO)["count"]
    assert (c["counted"], c["with_difference"]) == (2, 2)  # the first one and the decided one
    assert done  # a decided Trial still counts
    other = lab.list_experiments(engine, "elsewhere")["count"]
    assert other["counted"] == 0


def test_the_expected_false_results_round_half_up_without_floats(engine):
    rows = lambda n: [LabExperimentRow(mode="trial", state="counted", verdict="clear") for _ in range(n)]  # noqa: E731
    assert [lab.count(rows(n))["expected_false"] for n in (0, 1, 2, 3, 10, 20, 30)] == [0.0, 0.1, 0.1, 0.2, 0.5, 1.0, 1.5]


def test_the_chance_sentence_for_the_page(engine):
    rows = lambda n: [LabExperimentRow(mode="trial", state="counted", verdict="clear") for _ in range(n)]  # noqa: E731
    text_of = lambda n: lab.count(rows(n))["chance_text"]  # noqa: E731
    tail = "to show a difference that is not real."
    assert text_of(0) == ""
    assert text_of(1) == "1 Trial counted. By chance alone, about 1 in 20 Trials shows a difference that is not real."
    assert text_of(7) == f"7 Trials counted. By chance alone, expect 0 or 1 of them {tail}"
    assert text_of(19) == f"19 Trials counted. By chance alone, expect 0 or 1 of them {tail}"
    assert text_of(20) == f"20 Trials counted. By chance alone, expect about 1 of them {tail}"
    assert text_of(30) == f"30 Trials counted. By chance alone, expect about 2 of them {tail}"  # 1.5 rounds half up
    assert text_of(63) == f"63 Trials counted. By chance alone, expect about 3 of them {tail}"


def test_the_list_filters_by_state_newest_first(engine, runner):
    a, b = draft(engine), at(engine, "waiting")
    assert [i["id"] for i in lab.list_experiments(engine, REPO)["items"]] == [b, a]
    assert [i["id"] for i in lab.list_experiments(engine, REPO, "draft")["items"]] == [a]
    refused(422, lab.list_experiments, engine, REPO, "nope")


# -- the database -----------------------------------------------------------------------------------------------


def test_an_old_database_opens_and_keeps_its_data(tmp_path):
    e = make_engine(tmp_path / "old.db")
    create_tables(e)
    with e.begin() as c:
        c.execute(text("INSERT INTO settings (key, value_json) VALUES ('kept', '1')"))
        for t in ("lab_events", "lab_experiments"):
            c.execute(text(f"DROP TABLE {t}"))
    e2 = make_engine(tmp_path / "old.db")
    create_tables(e2)
    with e2.connect() as c:
        assert c.execute(text("SELECT value_json FROM settings WHERE key = 'kept'")).scalar() == '1'
        assert c.execute(text("SELECT count(*) FROM lab_experiments")).scalar() == 0
    assert lab.create(e2, REPO, body(), "owner").id == 1
    create_tables(e2)  # again: keeps the experiment
    assert len(lab.list_experiments(e2, REPO)["items"]) == 1


def test_the_lab_tables_are_the_only_new_ones(tmp_path):
    """#1385 made the experiment and its events; #1386 adds the ledger and the jobs."""
    e = make_engine(tmp_path / "x.db")
    create_tables(e)
    with e.connect() as c:
        names = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'lab_%'"))}
    assert names == {"lab_experiments", "lab_events", "lab_spend", "lab_jobs"}


# -- does not wait for tickets (#1409) --------------------------------------------------------------------------------


def no_wait_events(engine, i) -> list[tuple[str, str]]:
    return [(e["who"], e["note"]) for e in lab.events_of(engine, i) if e["kind"] == "no_wait"]


def test_approve_can_set_no_wait_and_the_default_is_off(engine, runner):
    plain = at(engine, "running")
    assert row_of(engine, plain).no_wait is False and no_wait_events(engine, plain) == []
    i = draft(engine)
    lab.submit(engine, REPO, i, "owner")
    assert lab.approve(engine, REPO, i, "owner", no_wait=True).no_wait is True
    assert lab.view(row_of(engine, i))["no_wait"] is True and no_wait_events(engine, i) == [("owner", "on")]


def test_a_switch_leaves_the_plan_hash_alone_and_the_event_says_who(engine, runner):
    i = at(engine, "running")
    before = row_of(engine, i).plan_hash
    assert lab.set_no_wait(engine, REPO, i, True, "owner").no_wait is True
    assert lab.set_no_wait(engine, REPO, i, False, "other-person").no_wait is False
    row = row_of(engine, i)
    assert row.plan_hash == before == lab.plan_hash(row) and row.state == "running"
    assert no_wait_events(engine, i) == [("owner", "on"), ("other-person", "off")]
    assert "no_wait" not in lab.PLAN_FIELDS


def test_the_same_value_again_writes_no_event(engine, runner):
    i = at(engine, "running")
    lab.set_no_wait(engine, REPO, i, False, "owner")
    lab.set_no_wait(engine, REPO, i, True, "owner")
    lab.set_no_wait(engine, REPO, i, True, "owner")
    assert no_wait_events(engine, i) == [("owner", "on")]


def test_a_paused_experiment_can_be_switched_and_stays_paused(engine, runner):
    i = at(engine, "paused")
    assert lab.set_no_wait(engine, REPO, i, True, "owner").state == "paused"
    assert row_of(engine, i).pause_code == "ticket"


@pytest.mark.parametrize("state,next_", [
    ("draft", "mifal lab edit {i} --submit"), ("waiting", "mifal lab approve {i} --no-wait"),
    ("counted", "mifal lab show {i}"), ("decided", "mifal lab show {i}"), ("stopped", "mifal lab show {i}"),
])
def test_only_a_running_or_paused_experiment_can_be_switched(engine, runner, state, next_):
    i = draft(engine) if state == "draft" else at(engine, state)
    message = refused(409, lab.set_no_wait, engine, REPO, i, True, "owner")
    assert message.endswith(f"next: {next_.format(i=i)}")
    assert row_of(engine, i).no_wait is False and no_wait_events(engine, i) == []


def test_no_such_experiment_or_another_repo_is_a_404(engine, runner):
    i = at(engine, "running")
    refused(404, lab.set_no_wait, engine, REPO, 99, True, "owner")
    refused(404, lab.set_no_wait, engine, "other", i, True, "owner")


def test_a_new_version_and_a_replication_start_with_it_off(engine, runner):
    i = at(engine, "running")
    lab.set_no_wait(engine, REPO, i, True, "owner")
    assert lab.new_version(engine, REPO, i, "owner").no_wait is False
    done = counted(engine)
    # a counted one cannot be switched: set the column the way an earlier run left it
    with Session(engine) as s:
        row = s.get(LabExperimentRow, done)
        row.no_wait = True
        s.add(row)
        s.commit()
    assert lab.create(engine, REPO, {"replicates": done}, "owner").no_wait is False


def test_the_wizard_limits_file_is_the_one_of_the_server():
    from pathlib import Path

    limits = json.loads((Path(__file__).resolve().parents[2] / "web" / "src" / "features" / "lab" / "limits.json").read_text())
    assert limits == {"tickets_min": lab.TICKETS_MIN, "tickets_max": lab.TICKETS_MAX, "budget_max_usd": lab.BUDGET_MAX_USD, "looks": list(lab.LOOKS)}


# -- #1462: a plan checked without being saved, and the earlier experiment with the same blocks ----------------------------------


def test_check_plan_agrees_with_create_and_submit_and_saves_nothing(engine, runner):
    row = lab.check_plan(REPO, body())
    assert row.id is None and row.mode == "trial" and json.loads(row.looks_json) == [10, 20]
    assert lab.repo_rows(engine, REPO) == []
    i = draft(engine)  # the same plan goes through create and submit
    lab.submit(engine, REPO, i, "owner")
    for bad in (
        {"tickets": 5}, {"question": "no question mark"}, {"main_measure": "file_match", "side_measures": ["file_match"]},
        {"looks": [10, 20, 30], "tickets": 20}, {"budget_usd": 0}, {"change": None}, {"h1": ""}, {"mode": "explore"},
    ):
        with pytest.raises(lab.LabError) as e:
            lab.check_plan(REPO, body(**bad))
        assert e.value.status in (409, 422) and e.value.message.startswith("error: ") and " next: " in e.value.message


def test_check_plan_names_what_the_plan_lacks_and_wants_a_runner(engine, runner, monkeypatch):
    with pytest.raises(lab.LabError, match="lacks h0"):
        lab.check_plan(REPO, {k: v for k, v in body().items() if k != "h0"})
    monkeypatch.delitem(lab.RUNNERS, ("trial", "planner"))
    with pytest.raises(lab.LabError) as e:
        lab.check_plan(REPO, body())
    assert e.value.status == 409 and "no runner" in e.value.message


def test_check_plan_fills_the_looks_like_submit_does(engine, runner):
    plan = {k: v for k, v in body(tickets=30).items() if k != "looks"}
    assert json.loads(lab.check_plan(REPO, plan).looks_json) == [10, 20, 30]


def test_the_newest_other_experiment_with_the_same_blocks_is_found_and_one_with_a_verdict_first(engine, runner):
    same = lab.check_plan(REPO, body())
    assert lab.same_blocks(engine, REPO, same) is None
    drafts_only = draft(engine)
    assert lab.same_blocks(engine, REPO, same) is None  # a draft is not an experiment that was run
    one, two = at(engine, "counted"), at(engine, "counted")
    assert lab.same_blocks(engine, REPO, same).id == two  # both have a verdict: the newest
    with Session(engine) as s:
        s.get(LabExperimentRow, two).verdict = None
        s.commit()
    assert lab.same_blocks(engine, REPO, same).id == one  # the one with a verdict comes first
    other_change = lab.check_plan(REPO, body(change={"field": "planner_effort", "a": "low", "b": "high"}))
    assert lab.same_blocks(engine, REPO, other_change) is None and drafts_only


def test_self_checks_do_not_count_as_an_earlier_experiment(engine, runner):
    lab.create(engine, REPO, {"template": "same-against-same"}, "owner")
    assert lab.same_blocks(engine, REPO, lab.check_plan(REPO, body())) is None
