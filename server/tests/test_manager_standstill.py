"""The whole line stands still (#1486, docs/manager.md, `no_progress`): tickets run and nothing merges for longer than usual.
The merges are those of 25 Dec 2026; the run intervals around them are made up (only the merges were recorded)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from api_helpers import write_run
from manager_circles_helpers import at, recorded, step_of
from test_manager_detect import issue, problems, turn_on  # noqa: F401
from test_manager_loop import ctx, rt  # noqa: F401  (fixtures)

from mifal.runtime.manager import detect, standstill, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import PrRef

RUNNING = [1471, 1474, 1479, 1481]


def work(index: int, start: str, end: str | None) -> dict:
    return {"index": index, "id": f"{index:02d}-coder", "node_id": "n_coder", "node_type": "agent", "name": "Coder", "role": "coder",
            "status": "running" if end is None else "succeeded", "started_at": start, "finished_at": end}


def merged(ctx, pr: int, merged_at: str, start: str, end: str) -> None:
    write_run(ctx.project, ctx.engine, str(500 + pr), 1, status="succeeded", workflow_id="default", started_at=start,
              steps=[step_of(work(1, start, end))], pr=PrRef(number=pr, url="u", state="merged", merged_at=merged_at))


def running(ctx, ticket: int, start: str, status: str = "running") -> None:
    issue(ctx, ticket)
    write_run(ctx.project, ctx.engine, str(ticket), 1, status=status, workflow_id="default", started_at=start,
              steps=[step_of(work(1, start, None))])


@pytest.fixture
def on(ctx):
    turn_on(ctx)
    return ctx


def day_of_merges(on, upto: int = 6) -> None:
    """The first `upto` merges of the recorded day, and work around the clock since 13:00 (one run is always busy)."""
    for m in recorded("standstill")["merges"][:upto]:
        merged(on, m["pr"], m["at"], "2026-12-25T13:00:00+00:00", "2026-12-25T13:01:00+00:00")


def sweep_at(rt, hms: str):
    rt.manager_clock.now = at(hms)
    return sweep_once(rt)


def cards(ctx):
    return [p for p in problems(ctx, "no_progress") if store.data_of(p).get("cause_card")]


def test_three_hours_without_a_merge_with_four_running_tickets_is_noticed(on, rt):
    day_of_merges(on)
    for t in RUNNING:
        running(on, t, "2026-12-25T13:00:00+00:00")
    sweep_at(rt, "19:15:00")
    assert cards(on) == []  # 2 h of work since the last merge (17:15:34) are not reached yet
    sweep_at(rt, "19:16:00")
    [card] = cards(on)
    detail = store.data_of(card)
    assert detail["sigs"] == ["standstill:line"] and "17:15" in " ".join(detail["evidence"])
    assert all(f"#{t}" in " ".join(detail["evidence"]) for t in RUNNING)
    assert card.ticket is None and detail["minutes"] >= 120
    sweep_at(rt, "19:30:00")  # the same cause: the same row, not a new one
    assert [c.key for c in cards(on)] == [card.key]


def test_a_merge_ends_the_standstill(on, rt):
    day_of_merges(on)
    for t in RUNNING:
        running(on, t, "2026-12-25T13:00:00+00:00")
    sweep_at(rt, "19:16:00")
    [card] = cards(on)
    merged(on, 7, "2026-12-25T19:20:00+00:00", "2026-12-25T13:00:00+00:00", "2026-12-25T13:01:00+00:00")
    sweep_at(rt, "19:21:00")
    assert [(c.key, c.state) for c in cards(on)] == [(card.key, "resolved")]


def test_the_usual_gap_is_the_median_of_the_work_between_merges(on, rt):
    day_of_merges(on)
    running(on, 1479, "2026-12-25T13:00:00+00:00")
    dctx = detect.DetectCtx(repo_id="test", engine=on.engine, index=rt.index, now=at("19:00:00"), free_slots=1, project=on.project)
    usual = standstill.usual_gap_s(dctx)
    assert usual is not None and round(usual) == 32 * 60 + 25  # 26:48, 30:44, 32:25, 42:21 and 83:14 -> the median


def test_a_night_without_running_tickets_does_not_count(on, rt):
    # four merges the evening before, then one at 04:12:36, then nothing runs until a ticket starts at 13:30
    for n, (start, end) in enumerate((("19:30", "20:00"), ("20:00", "20:30"), ("20:30", "21:00"), ("21:00", "21:30"))):
        merged(on, 10 + n, f"2026-12-24T{end}:00+00:00", f"2026-12-24T{start}:00+00:00", f"2026-12-24T{end}:00+00:00")
    merged(on, 20, "2026-12-25T04:12:36+00:00", "2026-12-25T03:30:00+00:00", "2026-12-25T04:12:00+00:00")
    running(on, 1479, "2026-12-25T13:30:00+00:00")
    sweep_at(rt, "13:41:00")  # 9.5 hours after the last merge, 11 minutes of work
    assert cards(on) == []


def test_waiting_for_the_owner_is_not_a_standstill(on, rt):
    day_of_merges(on)
    for t in RUNNING:
        running(on, t, "2026-12-25T13:00:00+00:00", status="waiting")
    sweep_at(rt, "21:00:00")
    assert cards(on) == []


def test_the_usage_limit_is_not_a_standstill(on, rt, monkeypatch):
    day_of_merges(on)
    for t in RUNNING:
        running(on, t, "2026-12-25T13:00:00+00:00")
    monkeypatch.setattr(rt.usage_limit, "active", lambda: True)
    sweep_at(rt, "21:00:00")
    assert cards(on) == []


def test_fewer_than_three_gaps_raise_nothing(on, rt):
    day_of_merges(on, upto=3)  # two gaps only
    for t in RUNNING:
        running(on, t, "2026-12-25T13:00:00+00:00")
    sweep_at(rt, "21:00:00")
    assert cards(on) == []


def test_no_running_ticket_no_standstill(on, rt):
    day_of_merges(on)
    sweep_at(rt, "21:00:00")
    assert cards(on) == []
    assert timedelta(hours=2) == standstill.MIN_LIMIT


def test_a_circle_and_a_standstill_together_are_two_cards_and_the_card_says_nothing_merges(on, rt):
    from manager_circles_helpers import write_gathering_workflow, write_recorded

    write_gathering_workflow(on)
    day_of_merges(on)
    for t in RUNNING[1:]:
        running(on, t, "2026-12-25T13:00:00+00:00")
    write_recorded(on, "1471", upto=22)  # 1471 goes in circles in the same hours
    sweep_at(rt, "19:16:00")
    [stand] = cards(on)
    [circle] = [p for p in problems(on, "loop") if store.data_of(p).get("cause_card")]
    assert stand.key != circle.key and stand.ticket is None and circle.ticket == 1471
    assert stand.summary.startswith("Nothing has merged since 2026-12-25 17:15") and "#1474" in stand.summary
    assert store.data_of(stand)["sigs"] == ["standstill:line"] and store.data_of(circle)["sigs"] == ["job:phone-audit-run"]
    merged(on, 7, "2026-12-25T19:20:00+00:00", "2026-12-25T13:00:00+00:00", "2026-12-25T13:01:00+00:00")
    sweep_at(rt, "19:21:00")  # the merge ends the standstill; the circle of 1471 goes on with its own card
    assert [(c.key, c.state) for c in cards(on)] == [(stand.key, "resolved")]
    assert [(c.key, c.state) for c in problems(on, "loop") if store.data_of(c).get("cause_card")] == [(circle.key, "open")]


def _standstill_signal(last_merge_at: str):
    from mifal.runtime.manager.signals import Signal

    return Signal(sig=standstill.SIG, kind=standstill.STANDSTILL, rounds=1, first_at=last_merge_at, started_at=last_merge_at,
                  extra={"last_pr": 6})


def test_a_second_standstill_after_the_fix_merged_is_a_cause_that_came_back(on):
    from datetime import datetime, timezone

    from mifal.runtime.manager import causes

    assert standstill.SIG == "standstill:line"  # no PR number in it: that changes with every merge
    causes.update(on.engine, [_standstill_signal("2026-12-25T17:15:34+00:00")], datetime(2026, 12, 25, 19, 16, tzinfo=timezone.utc), set())
    [first] = causes.load(on.engine)
    first.update(ticket_no=1500, merged_at="2026-12-26T10:00:00+00:00", watch_until="2027-01-09T10:00:00+00:00")
    causes.save(on.engine, [first])
    # the fix is the last merge: the new standstill starts at that merge
    again = causes.update(on.engine, [_standstill_signal("2026-12-26T10:00:00+00:00")], datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc), set())
    [new] = [p for p in again if p.key != first["key"]]
    assert new.detail["episode"] == 2 and new.detail["came_back_of"]["ticket"] == 1500
    assert causes.get(on.engine, first["key"])["outcome"] == "came_back"


def test_a_standstill_of_a_later_stretch_is_a_new_episode_while_the_same_stretch_is_one_cause(on):
    from datetime import datetime, timezone

    from mifal.runtime.manager import causes

    now = datetime(2026, 12, 25, 19, 16, tzinfo=timezone.utc)
    causes.update(on.engine, [_standstill_signal("2026-12-25T17:15:34+00:00")], now, set())
    causes.update(on.engine, [_standstill_signal("2026-12-25T17:15:34+00:00")], now + timedelta(minutes=10), set())
    assert len(causes.load(on.engine)) == 1
    causes.update(on.engine, [_standstill_signal("2026-12-25T20:00:00+00:00")], now + timedelta(hours=5), set())
    assert [c["episode"] for c in causes.load(on.engine)] == [1, 2]
