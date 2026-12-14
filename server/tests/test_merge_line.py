"""The merge line (docs/merge-stage.md): one PR at a time per repo and base branch, in `merge_pos` order."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    board_card, fake, merge, merge_all, merge_manager, merge_on, merge_started, seed, state_of, wait_for_stages,
)
from test_merge_stage import Fixer, clean_pr, landed_pr, moving, set_resolver, shell_exits, stage, stage_env  # noqa: F401

from mifal.db import IssueRow, RunRow, ensure_columns, make_engine
from mifal.runtime.ports import GhCheck
from mifal.schemas import MergeRules  # noqa: F401


def positions(live, base: str = "main") -> list[int]:
    return [r.number for r in merge_manager.line_rows(ctx_of(live).engine, base)]


def set_pos(live, number: int, pos: float) -> None:
    with Session(ctx_of(live).engine) as s:
        row = s.get(IssueRow, number)
        row.merge_pos = pos
        s.add(row)
        s.commit()


def occupy(live, holder: int = 999, base: str = "main") -> None:
    """Somebody else's turn: the line is busy, so the cards of a run only join it."""
    ctx_of(live).runtime.line_holders[base] = holder


def free(live, base: str = "main") -> None:
    ctx_of(live).runtime.line_holders.pop(base, None)


def second_board(live) -> None:
    """A second board of the same repo: a copy of `default` v1."""
    from mifal.workflows import WorkflowStore
    from mifal.schemas import WorkflowMeta

    store = WorkflowStore(ctx_of(live).project)
    graph = store.latest("default").graph.model_copy(deep=True)
    store.create(WorkflowMeta(id="second", name="Second", description="Test workflow", type="dev",
                              created_at="2026-02-01T00:00:00+00:00"), graph)
    store.set_active("second", 1)


def seed_on(live, number: int, workflow: str) -> int:
    pr = seed(live, number, "low")
    with Session(ctx_of(live).engine) as s:
        row = s.get(IssueRow, number)
        row.workflow_id = workflow
        s.add(row)
        s.commit()
        for r in s.exec(select(RunRow).where(RunRow.ticket == str(number))):
            r.workflow_id = workflow
            s.add(r)
        s.commit()
    return pr


def merge_second(live, number: int | None = None) -> dict[int, str]:
    r = live.post(f"{R}/workflows/second/merge", json={"number": number})
    assert r.status_code == 200, r.text
    return {o["number"]: o["outcome"] for o in r.json()["outcomes"]}


def test_a_ready_card_joins_at_the_bottom_and_only_the_one_in_turn_runs_a_stage(live):
    occupy(live)
    for n in (610, 611, 612):
        seed(live, n, "low")
    out = merge_started(live)
    assert out == {610: "train", 611: "train", 612: "train"}  # in line: nobody runs a stage
    assert positions(live) == [610, 611, 612]
    assert merge_manager.stage_records(ctx_of(live).engine) == {}
    assert ctx_of(live).runtime._stages == {}
    card = board_card(live, 611)
    assert card["merge_detail"] == "In line, #3, after #610" and card["merge_step"] == "queued"
    assert card["merge_line_pos"] == 3 and card["merge_line_after"] == 610

    free(live)
    out = merge_started(live)
    assert out[610] == "merging" and out[611] == "train" and out[612] == "train"  # the turn goes to the lowest position
    wait_for_stages(live)
    assert set(merge_manager.stage_records(ctx_of(live).engine)) == {610}  # the others ran nothing
    assert positions(live) == [611, 612]  # the merged card left the line


def test_the_order_follows_merge_pos_and_a_reorder_applies_at_the_next_turn(live):
    occupy(live)
    for n in (620, 621, 622):
        seed(live, n, "low")
    merge_started(live)
    assert positions(live) == [620, 621, 622]
    set_pos(live, 622, 0.5)  # a person drags it to the top
    assert positions(live) == [622, 620, 621]
    free(live)
    out = merge_started(live)
    assert out[622] == "merging" and out[620] == "train" and out[621] == "train"
    wait_for_stages(live)
    assert merge_manager.stage_records(ctx_of(live).engine)[622]["status"] == "succeeded"
    assert positions(live) == [620, 621]


def test_a_card_that_stops_passing_the_gates_leaves_the_line_and_rejoins_at_the_bottom(live):
    occupy(live)
    seed(live, 630, "low")
    pr = seed(live, 631, "low")
    seed(live, 632, "low")
    merge_started(live)
    assert positions(live) == [630, 631, 632]
    fake(live).set_checks(fake(live).get_pr(pr).head_sha, [GhCheck(name="test", state="failure")])
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "unstable"
    merge_started(live)
    assert positions(live) == [630, 632]  # CI went red: out of the line, no position kept
    fake(live).set_checks(fake(live).get_pr(pr).head_sha, [GhCheck(name="test", state="success")])
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "clean"
    merge_started(live)
    assert positions(live) == [630, 632, 631]  # back at the bottom


def test_two_boards_of_one_repo_share_one_line(live):
    second_board(live)
    seed(live, 640, "low")
    seed_on(live, 641, "second")
    occupy(live)
    assert merge_started(live) == {640: "train"}
    assert merge_second(live) == {641: "train"}
    assert positions(live) == [640, 641]  # one line for both boards
    assert board_card(live, 640)["merge_line_pos"] == 2
    free(live)
    # the second board's card has to wait for the first board's card, which has the lower position
    assert merge_second(live) == {641: "train"}
    assert ctx_of(live).runtime._stages == {}
    assert merge(live) == {640: "merged"}
    assert merge_second(live) == {641: "merging"}
    wait_for_stages(live)
    assert state_of(live, fake(live).list_prs(state="merged")[0].number) == "merged"
    assert positions(live) == []


def test_a_stacked_card_waits_in_place_while_the_next_one_goes(live):
    occupy(live)
    seed(live, 650, "low")
    seed(live, 651, "low")
    with Session(ctx_of(live).engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == "650")).one()
        run.stack_on = 699  # its base PR has not merged
        s.add(run)
        s.commit()
    out = merge_started(live)
    assert out[650] == "train" and out[651] == "train"
    assert positions(live) == [650, 651]
    free(live)
    out = merge_started(live)
    assert out[651] == "merging" and out[650] == "train"
    assert board_card(live, 650)["merge_detail"] == "after #699, stacked"
    wait_for_stages(live)
    assert state_of(live, fake(live).list_prs(state="merged")[0].number) == "merged"
    assert positions(live) == [650]  # it kept its place


def test_a_stacked_card_whose_base_merged_is_not_stacked_on_it_any_more(live):
    occupy(live)
    seed(live, 652, "low")
    base_pr = seed(live, 653, "low")  # the base: its PR merged
    with Session(ctx_of(live).engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == "652")).one()
        run.stack_on = 653
        s.add(run)
        base = s.exec(select(RunRow).where(RunRow.ticket == "653")).one()
        base.pr_state = "merged"
        s.add(base)
        s.commit()
    fake(live).merge_pr(base_pr)
    merge_started(live)
    detail = board_card(live, 652)["merge_detail"]
    assert detail == "#653 merged: moving onto main" and "stacked" not in detail


def test_a_retarget_conflict_with_no_fix_is_cant_merge_and_the_card_behind_moves_up(live):
    occupy(live)
    seed(live, 654, "low")
    seed(live, 655, "low")
    with Session(ctx_of(live).engine) as s:  # the stack was cleared by the stacker; no Fix could start
        run = s.exec(select(RunRow).where(RunRow.ticket == "654")).one()
        run.stack_on = None
        s.add(run)
        s.commit()
        seq = run.seq
    merge_manager.remember_retarget_conflict(
        ctx_of(live).engine, 654, seq, "Can't merge: moving onto main conflicts in f.txt")
    out = merge_started(live)
    assert out[654] == "conflict" and out[655] == "train"
    card = board_card(live, 654)
    assert card["merge_group"] == "blocked" and card["merge_detail"] == "Can't merge: moving onto main conflicts in f.txt"
    assert positions(live) == [655]  # it left the line: the card behind is first


def test_a_retarget_conflict_is_dropped_when_the_pr_head_changes(live):
    occupy(live)
    pr = seed(live, 656, "low")
    with Session(ctx_of(live).engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == "656")).one()
        run.stack_on = None
        s.add(run)
        s.commit()
        seq = run.seq
    merge_manager.remember_retarget_conflict(
        ctx_of(live).engine, 656, seq, "Can't merge: moving onto main conflicts in f.txt", head="0ldhead")  # a hand-made rebase since
    assert merge_started(live)[656] != "conflict"
    assert board_card(live, 656)["merge_detail"] != "Can't merge: moving onto main conflicts in f.txt"
    assert pr


def test_a_hand_made_pr_is_never_in_a_line(live):
    seed(live, 660, "low")
    hand = fake(live).create_pr("someone/branch", "main", "By hand", "").number
    out = merge_started(live)
    assert set(out) == {660}
    assert positions(live) == [660]
    wait_for_stages(live)
    assert state_of(live, hand) == "open"


def test_red_main_pauses_the_line(live):
    from test_base_health import set_base

    prs = {670: seed(live, 670, "low"), 671: seed(live, 671, "low")}
    with fake(live)._mutate() as s:
        if not s.trees:
            s.trees[fake(live).DEMO_SHA] = dict(fake(live).DEMO_TREE)
            s.refs["main"] = fake(live).DEMO_SHA
    set_base(live, "failure")
    assert merge_started(live) == {670: "base_red", 671: "base_red"}
    assert positions(live) == [670, 671]  # they keep their places
    assert ctx_of(live).runtime._stages == {} and ctx_of(live).runtime.line_holder("main") is None
    assert board_card(live, 670)["merge_step"] == "paused"
    set_base(live, "success")
    for n in (670, 671):
        fake(live).set_checks(fake(live).get_pr(prs[n]).head_sha, [GhCheck(name="test", state="success")])
    assert merge_all(live) == {670: "merged", 671: "merged"}


def test_a_failing_test_sends_the_pr_to_fix_and_the_turn_passes_on_and_it_keeps_its_place(live, moving, stage_env, monkeypatch):
    pr, merged = landed_pr(live, 680)
    seed(live, 681, "low")
    shell_exits(monkeypatch, [1, 1, 1, 1])  # the tests fail, again on the rerun, and in both Fix rounds
    set_resolver(live, Fixer())
    sent: list[tuple[int, int, str]] = []

    async def feedback(number, pr_number, text):  # the Coder's Fix run (its own tests: tests/test_merge_ci.py)
        sent.append((number, pr_number, text))
        return True

    monkeypatch.setattr(ctx_of(live).runtime, "start_checks_feedback_run", feedback)
    occupy(live)
    merge_started(live)  # 680 and 681 join, in this order
    assert positions(live) == [680, 681]
    free(live)

    out = merge_all(live)

    rec = stage(live, 680)
    assert rec["category"] == "tests" and rec["status"] == "failed"
    assert out[681] == "merged"  # the turn passed on to the next card
    assert ctx_of(live).runtime.line_holder("main") is None
    assert [n for n, _, _ in sent] == [680] and "fail after the rebase" in sent[0][2]
    assert rec.get("fix") is True  # sent to the Coder: it keeps its position for when the fix is done
    assert positions(live) == [680]
    assert merge_manager.keeps_place(ctx_of(live).engine, 680)

    engine = ctx_of(live).engine
    run_seq = int(rec["run_seq"])
    merge_manager.line_rejoin(engine, 680, run_seq)  # the Fix run is not done yet: still out of the line view
    assert merge_manager.keeps_place(engine, 680)
    merge_manager.line_rejoin(engine, 680, run_seq + 1)  # the Fix run succeeded
    assert not merge_manager.keeps_place(engine, 680)
    assert positions(live) == [680]  # the same place
    assert 680 in merge_manager.line_view(engine, ctx_of(live).runtime)


def test_the_line_state_is_in_the_db_and_the_column_is_added_to_an_old_database(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE issues (number INTEGER PRIMARY KEY, title TEXT)")
    added = ensure_columns(engine, [IssueRow.__table__])
    assert "issues.merge_pos" in added and "issues.merge_base" in added


def test_the_turn_history_keeps_the_last_twenty_turns(live):
    engine = ctx_of(live).engine
    for i in range(25):
        merge_manager.record_turn(engine, i, i + 100, float(i))
    history = merge_manager.turn_history(engine)
    assert len(history) == merge_manager.TURN_HISTORY_MAX and history[-1]["seconds"] == 24.0
    assert live.get(f"{R}/workflows/default/board").json()["merge_turn_seconds"][-1] == 24.0


def test_a_test_that_fails_and_passes_on_its_rerun_is_a_flake_not_a_failure(live, moving, stage_env, monkeypatch):
    from mifal import flaky

    pr = clean_pr(live, 690)
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "behind"  # the stage rebases and runs the tests of the PR's files
    ran = shell_exits(monkeypatch, [1, 0])  # fails once, passes on the rerun of the failed test
    assert merge(live, 690) == {690: "merged"}
    assert len(ran) == 2 and ran[1].endswith("tests/test_move_rules.py::test_x")  # only the failed test, once
    row = flaky.get(ctx_of(live).engine, "tests/test_move_rules.py::test_x")
    assert row is not None and row.count == 1


def test_the_cards_in_line_follow_the_queue_when_the_first_merges_and_none_runs_a_checks_step(live):
    occupy(live)
    for n in (700, 701, 702):
        seed(live, n, "low")
    merge_started(live)
    assert [(n, board_card(live, n)["merge_line_pos"], board_card(live, n)["merge_line_after"]) for n in (700, 701, 702)] \
        == [(700, 2, 999), (701, 3, 700), (702, 4, 701)]  # 999 holds the turn
    free(live)
    merge_started(live)  # 700 takes the turn; 701 and 702 only wait
    wait_for_stages(live)
    records = merge_manager.stage_records(ctx_of(live).engine)
    assert set(records) == {700}  # a waiting card has no stage, so no running "Checks" step
    card = board_card(live, 701)
    assert card["merge_line_pos"] == 1 and card["merge_line_after"] is None
    assert "700" not in (card["merge_detail"] or "")
    card = board_card(live, 702)
    assert card["merge_line_pos"] == 2 and card["merge_line_after"] == 701
    assert "700" not in (card["merge_detail"] or "")


def test_a_card_that_leaves_the_line_moves_the_ones_behind_it_up(live):
    occupy(live)
    prs = {n: seed(live, n, "low") for n in (710, 711, 712)}
    merge_started(live)
    fake(live).set_checks(fake(live).get_pr(prs[710]).head_sha, [GhCheck(name="test", state="failure")])
    with fake(live)._mutate() as s:
        s.pr_checks[str(prs[710])] = "unstable"
    merge_started(live)  # 710 stops passing the gates and leaves the line
    assert positions(live) == [711, 712]
    assert board_card(live, 711)["merge_line_pos"] == 2 and board_card(live, 711)["merge_line_after"] == 999
    assert board_card(live, 712)["merge_line_pos"] == 3 and board_card(live, 712)["merge_line_after"] == 711
    free(live)  # the holder is gone: 711 is next
    assert board_card(live, 711)["merge_line_pos"] == 1 and board_card(live, 711)["merge_line_after"] is None
    assert board_card(live, 712)["merge_line_pos"] == 2 and board_card(live, 712)["merge_line_after"] == 711


def test_the_card_gets_how_each_finished_step_ended():
    from mifal import board

    stage_rec = {"steps": [
        {"name": "Rebase", "status": "skipped"}, {"name": "Tests", "status": "failed"},
        {"name": "Fix after rebase (Coder)", "status": "succeeded"}, {"name": "Checks", "status": "running"}]}
    assert board._merge_steps(stage_rec) == {"rebase": "skipped", "tests": "done"}
    assert board._merge_steps(None) is None and board._merge_steps({"steps": []}) is None


@pytest.mark.parametrize("case", ["cancelled holder", "red base"])
def test_the_cards_keep_their_place_when_the_holder_is_cancelled_or_main_is_red(live, case):
    """The cards behind the turn: a holder that is cancelled releases it (the next card is first), a red base only
    pauses the line (the cards keep their places and the holder, if any, stays)."""
    from test_base_health import set_base

    occupy(live)
    for n in (720, 721):
        seed(live, n, "low")
    merge_started(live)
    assert [(board_card(live, n)["merge_line_pos"], board_card(live, n)["merge_line_after"]) for n in (720, 721)] \
        == [(2, 999), (3, 720)]
    if case == "cancelled holder":
        ctx_of(live).runtime.release_turn("main", 999)  # the cancelled stage's `finally`
        assert ctx_of(live).runtime.line_holder("main") is None
        assert (board_card(live, 720)["merge_line_pos"], board_card(live, 720)["merge_line_after"]) == (1, None)
        assert (board_card(live, 721)["merge_line_pos"], board_card(live, 721)["merge_line_after"]) == (2, 720)
    else:
        with fake(live)._mutate() as s:
            if not s.trees:
                s.trees[fake(live).DEMO_SHA] = dict(fake(live).DEMO_TREE)
                s.refs["main"] = fake(live).DEMO_SHA
        set_base(live, "failure")
        merge_started(live)
        assert positions(live) == [720, 721]
        assert [(board_card(live, n)["merge_line_pos"], board_card(live, n)["merge_line_after"]) for n in (720, 721)] \
            == [(2, 999), (3, 720)]
