"""The Merge column and the reorder of the merge line (docs/merge-stage.md, "Where it shows")."""

from __future__ import annotations

from api_helpers import R
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_line import free, occupy, positions  # noqa: F401
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    board_card, fake, merge_on, merge_started, seed,
)

from api_helpers import ctx_of
from mifal.db import RunRow


def board(live) -> dict:
    return live.get(f"{R}/workflows/default/board").json()


def move(live, number: int, before: int | None, **extra):
    return live.post(f"{R}/issues/{number}/move", json={"to": "merge", "workflow": "default", "before": before, **extra})


def line_of(live) -> list[int]:
    return [c["number"] for c in board(live)["cards"] if c.get("merge_group") == "line"]


def in_line(live, count: int = 4, first: int = 700) -> list[int]:
    occupy(live)
    numbers = list(range(first, first + count))
    for n in numbers:
        seed(live, n, "low")
    merge_started(live)
    free(live)  # nobody holds the turn: the lowest place is in turn
    return numbers


def test_the_column_is_titled_merge_and_groups_the_line_first(live):
    numbers = in_line(live, 3)
    seed(live, 790, "high", author="someone-else")  # nobody reviewed it: Can't merge yet
    merge_started(live)
    b = board(live)
    assert [c["title"] for c in b["columns"] if c["kind"] == "done"] == ["Merge"]
    done = [c for c in b["cards"] if c["column"] == "done"]
    assert [(c["number"], c["merge_group"]) for c in done] == [(700, "line"), (701, "line"), (702, "line"), (790, "blocked")]
    assert [c["merge_line_pos"] for c in done[:3]] == [1, 2, 3]
    assert numbers == [700, 701, 702]
    assert board_card(live, 790)["merge_gate"] == "Needs your review"
    assert board_card(live, 700)["merge_gate"] is None


def test_a_move_reorders_and_renumbers_the_line(live):
    in_line(live, 4)
    r = move(live, 703, 701)
    assert r.status_code == 200, r.text
    assert line_of(live) == [700, 703, 701, 702]
    assert positions(live) == [700, 703, 701, 702]
    assert [c["merge_line_pos"] for c in r.json()["cards"] if c.get("merge_group") == "line"] == [1, 2, 3, 4]
    assert move(live, 700 + 1, None).status_code == 200  # to the end
    assert line_of(live) == [700, 703, 702, 701]


def test_the_card_in_turn_cannot_move_and_nothing_goes_above_it(live):
    in_line(live, 3)
    r = move(live, 700, 702)
    assert r.status_code == 409 and r.json()["code"] == "in_turn"
    r = move(live, 702, 700)
    assert r.status_code == 409 and r.json()["code"] == "above_turn"
    assert line_of(live) == [700, 701, 702]


def test_a_sub_ticket_cannot_go_above_its_base_pr(live):
    in_line(live, 3)
    with Session(ctx_of(live).engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == "701")).one()
        run.stack_on = 700
        s.add(run)
        s.commit()
    # 702 is the base of nothing; 701 is stacked on 700 (in turn): 701 can't go above, and 700 can't go below it
    r = move(live, 702, 701)
    assert r.status_code == 200, r.text
    assert line_of(live) == [700, 702, 701]
    with Session(ctx_of(live).engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == "702")).one()
        run.stack_on = 701
        s.add(run)
        s.commit()
    r = move(live, 702, 701)  # 702 is stacked on 701: it can't go above it
    assert r.status_code == 409 and r.json()["code"] == "above_base"
    assert line_of(live) == [700, 702, 701]


def test_a_card_that_left_the_line_is_stale(live):
    in_line(live, 3)
    occupy(live)  # a held turn: the press must not start #700's merge in the background
    seed(live, 790, "high", author="someone-else")
    merge_started(live)
    r = move(live, 790, 701, expect={"column": "done", "run_seq": 1})
    assert r.status_code == 409 and r.json()["code"] == "stale"
    r = move(live, 701, 790)  # the card it goes before is not in the line
    assert r.status_code == 409 and r.json()["code"] == "stale"
    r = move(live, 999, None)
    assert r.status_code == 409
    assert line_of(live) == [700, 701, 702]


def test_a_merge_move_needs_a_workflow(live):
    in_line(live, 2)
    r = live.post(f"{R}/issues/701/move", json={"to": "merge"})
    assert r.status_code == 422
