"""The merge tables (`merge_store.py`): marks per commit, a clean second run, stage history, two writers."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlmodel import Session

from mifal import merge_store as store
from mifal.db import RunRow, create_tables, make_engine
from mifal.schemas import MergeOutcome


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "mifal.db")
    create_tables(e)
    return e


def _run(engine, ticket: int, seq: int, kind: str = "issue") -> None:
    with Session(engine) as s:
        s.add(RunRow(ticket=str(ticket), seq=seq, kind=kind, status="done", issue_number=ticket))
        s.commit()


def _outcome(number: int, outcome: str, pr: int = 9) -> MergeOutcome:
    return MergeOutcome(number=number, pr=pr, outcome=outcome, detail="d")


def test_a_mark_belongs_to_its_commit(engine):
    store.write_mark(engine, 5, pr=9, run_seq=1, head_sha="aaa")
    mark = store.review_marks(engine)[5]
    assert mark == {"pr": 9, "sha": "aaa", "run": 1}
    store.write_mark(engine, 5, pr=9, run_seq=1, head_sha="bbb")  # a new commit is a new mark
    assert store.review_marks(engine)[5]["sha"] == "bbb"
    store.clear_mark(engine, 5)
    assert store.review_marks(engine) == {}


def test_a_clean_rebase_moves_the_mark_and_a_conflict_clears_it(engine):
    store.write_mark(engine, 5, pr=9, run_seq=2, head_sha="aaa")
    store.move_mark(engine, 5, 9, 2, "ccc")
    assert store.review_marks(engine)[5] == {"pr": 9, "sha": "ccc", "run": 2}
    store.clear_mark(engine, 5)
    assert 5 not in store.review_marks(engine)


def test_a_second_run_does_not_see_the_first_runs_outcome(engine):
    _run(engine, 7, 1)
    store.remember_outcomes(engine, [_outcome(7, "merge_failed")])
    assert store.merge_states(engine) == {7: "merge_failed"}
    _run(engine, 7, 2)  # the new run: nothing of run 1 shows, by the run in the key
    assert store.merge_states(engine) == {}
    store.remember_outcomes(engine, [_outcome(7, "merging")])
    assert store.merge_states(engine) == {7: "merging"}


def test_a_review_run_does_not_start_a_new_run(engine):
    _run(engine, 7, 1)
    store.remember_outcomes(engine, [_outcome(7, "needs_review")])
    _run(engine, 7, 2, kind="review")
    assert store.merge_states(engine) == {7: "needs_review"}


def test_a_merged_outcome_stays_through_a_new_run(engine):
    _run(engine, 7, 1)
    store.remember_outcomes(engine, [_outcome(7, "merged")])
    _run(engine, 7, 2)
    assert store.merge_states(engine) == {7: "merged"}
    store.clear_merge_state(engine, 7)  # a merged PR stays merged
    assert store.merge_states(engine) == {7: "merged"}


def test_clear_merge_state_drops_the_outcome_and_the_stage_view_but_keeps_the_rows(engine):
    store.remember_outcomes(engine, [_outcome(8, "merge_failed")])
    store.write_stage(engine, 8, {"status": "failed", "pr": 9, "n": 1, "run_seq": 0})
    store.clear_merge_state(engine, 8)
    assert store.merge_states(engine) == {} and store.stage_records(engine) == {}
    assert [r["n"] for r in store.stage_history(engine, 8)] == [1]


def test_three_stages_are_three_rows_and_the_latest_is_shown(engine):
    for n, status in ((1, "failed"), (2, "failed"), (3, "running")):
        store.write_stage(engine, 4, {"status": status, "pr": 9, "head": f"h{n}", "n": n, "run_seq": 1,
                                      "category": "tests" if n < 3 else None, "detail": f"stage {n}"})
    history = store.stage_history(engine, 4)
    assert [r["n"] for r in history] == [1, 2, 3]
    assert store.stage_records(engine)[4]["head"] == "h3"
    assert store.next_stage_number(engine, 4, on_disk=0) == 4
    assert [t for t, _ in store.running_stages(engine)] == [4]


def test_a_queued_stage_shows_first_and_gives_way_to_its_numbered_row(engine):
    store.write_stage(engine, 4, {"status": "failed", "pr": 9, "n": 1, "detail": "old"})
    store.write_stage(engine, 4, {"status": "running", "pr": 9, "detail": "Starting the merge."})  # no file yet
    assert store.stage_records(engine)[4]["detail"] == "Starting the merge."
    store.write_stage(engine, 4, {"status": "running", "pr": 9, "n": 2, "detail": "going"})
    assert store.stage_records(engine)[4]["detail"] == "going"
    assert [r["n"] for r in store.stage_history(engine, 4)] == [1, 2]


def test_clearing_the_stage_view_keeps_the_history(engine):
    store.write_stage(engine, 4, {"status": "failed", "pr": 9, "n": 1})
    store.write_stage(engine, 4, None)
    assert store.stage_records(engine) == {}
    assert len(store.stage_history(engine, 4)) == 1


def test_two_writers_do_not_lose_each_others_rows(engine):
    def stage(i: int) -> None:
        number = 100 + i % 4  # several writers per ticket, several tickets
        store.write_stage(engine, number, {"status": "running", "pr": i, "n": i // 4 + 1, "run_seq": 1})
        store.remember_outcomes(engine, [_outcome(number, "merging", pr=i)])
        store.write_mark(engine, 200 + i, pr=i, run_seq=1, head_sha=f"s{i}")
        store.save_ci_state(engine, number, {"head": f"h{i}", "rerun": 1, "failed": {"t": 1}})

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(stage, range(24)))
    assert sum(len(store.stage_history(engine, 100 + k)) for k in range(4)) == 24
    assert len(store.review_marks(engine)) == 24
    assert all(store.ci_state(engine, 100 + i % 4, f"h{i}")["rerun"] == 1 for i in range(24))


def test_ci_recovery_is_per_head(engine):
    store.save_ci_state(engine, 3, {"head": "h1", "rerun": 1, "feedback": 0, "failed": {"a::b": 2}, "commented": True})
    assert store.ci_state(engine, 3, "h1")["failed"] == {"a::b": 2}
    fresh = store.ci_state(engine, 3, "h2")  # a new commit starts clean
    assert fresh["rerun"] == 0 and fresh["failed"] == {} and fresh["commented"] is False


def test_a_mismatch_notice_is_posted_once_per_head(engine):
    assert store.note_mismatch(engine, 3, "h1") is True
    assert store.note_mismatch(engine, 3, "h1") is False
    assert store.note_mismatch(engine, 3, "h2") is True
