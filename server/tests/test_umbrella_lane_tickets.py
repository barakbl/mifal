"""Issue #1582: one ticket for each lane of the contract, and given tickets that are steps of a lane join it (docs/autonomous-umbrella.md).
Real git with a bare origin, FakeGitHub, scripted agents. No model, no clock."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from sqlmodel import Session, select

from test_autonomous_umbrella import GOAL, ctx_of, ready, req
from test_umbrella_tickets import RED, contract, marker_issues, promise, put_contract, row

from mifal import autonomous
from mifal.db import IssueRow
from mifal.runtime import integration, lane_units, never_ask, umbrella, umbrella_contract as uc, umbrella_money as money, umbrella_tickets as ut
from mifal.runtime.engine import MoveRefused
from mifal.runtime.labels import DEFAULT_TRIGGER
from mifal.schemas import MoveIssueRequest

TESTS = {"test_move.py": RED, "test_list.py": RED, "test_extra.py": RED}


def lane(key: str, steps: str, owns: str = '["web/a/**"]', blocked: str = "[]") -> str:
    return f"  - {{key: {key}, title: Lane {key}, owns: {owns}, steps: {steps}, blocked_by: {blocked}}}\n"


def text_of(a: int, lanes: str, tickets: str, estimates: str = "") -> str:
    base = contract(
        promise("C1", [a]) + promise("C2", [], "tests/test_list.py") + promise("C3", [], "tests/test_extra.py"),
        "new_tickets:\n" + tickets, estimates,
    )
    return base + "lanes:\n" + lanes


def two_lanes(a: int, estimates: str = "", outside: bool = True) -> str:
    """L1 = T1 and the given ticket `a`; L2 = T2, after L1; T3 is outside every lane and waits for T1."""
    tickets = row("T1", promises="[C2]") + row("T2", "[T1]", "[C3]") + (row("T3", "[T1]", "[]") if outside else "")
    return text_of(a, lane("L1", f"[T1, {a}]") + lane("L2", "[T2]", '["api/**"]', "[L1]"), tickets, estimates)


async def opened_scenario(tmp_path, monkeypatch, text_fn=two_lanes, **kw: Any):
    h, (a,) = await ready(tmp_path, 1)
    out = await autonomous.start(ctx_of(h), req([a]))
    await put_contract(h, out, text_fn(a, **kw), TESTS, monkeypatch)
    await uc.on_pass(h.rt, out.umbrella, out.branch)
    return h, out, a, uc.read(h.engine, out.umbrella)


def started_run(h, monkeypatch, number: int) -> None:
    """The ticket's runs (the latest and the list) say that one started."""
    real, real_list = h.rt.index.latest_for_issue, h.rt.index.list

    def mark(r):
        return r.model_copy(update={"started_at": "2026-12-30T10:00:00Z"}) if r is not None and r.ticket == str(number) else r

    monkeypatch.setattr(h.rt.index, "latest_for_issue", lambda n: mark(real(n)))
    monkeypatch.setattr(h.rt.index, "list", lambda ticket=None, limit=200: [mark(r) for r in real_list(ticket, limit)])


# -- one ticket for each lane -----------------------------------------------------------------------


def test_two_lanes_and_a_ticket_outside_them_open_three_tickets_and_a_second_pass_opens_nothing(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        opened = data["opened"]
        assert sorted(opened) == ["L1", "L2", "T3"] and data["opened_done"] is True
        assert data["lanes"] == {"L1": ["T1", a], "L2": ["T2"]}
        assert len(marker_issues(h, out.umbrella)) == 3
        l1, l2, t3 = opened["L1"], opened["L2"], opened["T3"]
        assert {s.number for s in h.gh.list_sub_issues(out.umbrella)} == {out.contract_ticket, a, l1, l2, t3}
        body = h.gh.get_issue(l1).body
        order = [body.index(x) for x in ("## Step 1 of 2: Ticket T1", "Do the work of T1", f"## Step 2 of 2: Work 1 (#{a})", "Please fix.", "## Files this lane owns", "`web/a/**`")]
        assert order == sorted(order) and ut.LANE_MARK in body and f"autonomous ticket {out.umbrella} L1" in body
        assert [lane_units.part_mark(1), lane_units.part_mark(2)] == [m for m in (lane_units.part_mark(i) for i in (1, 2)) if m in body]  # #1583
        assert [(p.n, p.title) for p in __import__("mifal.runtime.umbrella_lanes", fromlist=["x"]).parse(body)[0]][0] == (1, "Ticket T1")
        assert [b.number for b in h.gh.list_blocked_by(l2)] == [l1]  # L2 waits for L1
        assert [b.number for b in h.gh.list_blocked_by(t3)] == [l1]  # T1 is a step of L1: the ticket outside waits for the lane
        assert h.gh.list_blocked_by(l1) == []
        again = await ut.open_missing(h.rt, out.umbrella)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        assert again and len(marker_issues(h, out.umbrella)) == 3 and uc.read(h.engine, out.umbrella)["opened"] == opened
        await h.rt.stop()

    asyncio.run(main())


def test_a_promise_of_a_step_is_covered_by_the_ticket_of_its_lane(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        opened = data["opened"]
        got = uc.contract_of(data)
        assert got is not None
        assert [p.tickets for p in got.promises] == [[opened["L1"]], [opened["L1"]], [opened["L2"]]]  # the given step #a and the row T1 are L1
        assert uc.check_rules(got, [opened["L1"], opened["L2"], opened["T3"], a]) == []
        before = uc.contract_of({"lock": data["lock"]})
        assert before is not None and before.promises[0].tickets == [a]  # nothing is swapped before the lane has a number
        await h.rt.stop()

    asyncio.run(main())


def test_a_crash_between_two_creations_opens_nothing_twice_and_keeps_the_saved_steps(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        wt = await put_contract(h, out, two_lanes(a), TESTS, monkeypatch)
        assert uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, wt)
        real = h.gh.create_issue
        calls: list[str] = []

        def flaky(title: str, body: str, labels: list[str]):
            if len(calls) == 1:
                raise ConnectionError("the machine went down")
            calls.append(title)
            return real(title, body, labels)

        monkeypatch.setattr(h.gh, "create_issue", flaky)
        with pytest.raises(ConnectionError):
            await ut.open_missing(h.rt, out.umbrella)
        saved = uc.read(h.engine, out.umbrella)["lanes"]
        assert saved == {"L1": ["T1", a], "L2": ["T2"]} and len(marker_issues(h, out.umbrella)) == 1
        assert lane_units.step_in(h.engine, a) is not None  # held after the crash
        monkeypatch.setattr(h.gh, "create_issue", real)
        assert await ut.open_missing(h.rt, out.umbrella)
        assert sorted(i.title for i in marker_issues(h, out.umbrella)) == ["Lane L1", "Lane L2", "Ticket T3"]
        assert uc.read(h.engine, out.umbrella)["lanes"] == saved
        await h.rt.stop()

    asyncio.run(main())


def test_a_contract_without_lanes_opens_the_same_tickets_as_before(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        text = contract(promise("C1", [a]) + promise("C2", []), "new_tickets:\n" + row("T1", promises="[C2]") + row("T2", "[T1]", "[]"))
        await put_contract(h, out, text, TESTS, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        data = uc.read(h.engine, out.umbrella)
        assert sorted(data["opened"]) == ["T1", "T2"] and "lanes" not in data and data["opened_done"] is True
        assert lane_units.held_steps(data) == set()
        await h.rt.stop()

    asyncio.run(main())


# -- the pure part -----------------------------------------------------------------------------------


def parsed(a: int = 72) -> Any:
    return uc.parse(two_lanes(a))


def test_blockers_that_are_steps_name_their_lane_and_a_lane_with_no_step_taken_names_its_steps():
    c = parsed()
    units = {u.key: u for u in lane_units.lane_units(c)}
    assert sorted(units) == ["L1", "L2", "T3"]
    assert units["L2"].blocked_by == ["L1"] and units["T3"].blocked_by == ["L1"] and units["L1"].blocked_by == []
    assert units["L1"].promises == ["C2", "C1"] and units["L2"].promises == ["C3"]  # the row's promise, and the one that names #72
    none = lane_units.lane_units(c, {"L1": ["T1"], "L2": ["T2"]})
    assert {u.key: u.promises for u in none}["L1"] == ["C2"]
    c2 = uc.parse(text_of(72, lane("L1", "[72]") + lane("L2", "[T2]", '["api/**"]', "[L1]"), row("T1", promises="[C2]") + row("T2", promises="[C3]") + row("T3", "[72]", "[]")))
    left = {u.key: u for u in lane_units.lane_units(c2, {"L1": [], "L2": ["T2"]})}
    assert sorted(left) == ["L2", "T1", "T3"]  # L1 has no step taken: no ticket
    assert left["L2"].blocked_by == [72] and left["T3"].blocked_by == [72]  # what waited for L1 waits for its steps now
    assert [u.key for u in lane_units.lane_units(uc.parse(contract(promise("C1", [5]), "new_tickets:\n" + row("T1", promises="[C1]"))))] == ["T1"]


def test_a_lane_that_waits_for_a_ticket_that_waits_for_one_of_its_own_steps_is_an_error_with_its_line():
    src = text_of(72, lane("L1", "[T1, T2]", blocked="[T3]"), row("T1", promises="[C2]") + row("T2", promises="[C3]") + row("T3", "[T1]", "[]"))
    c = uc.parse(src)  # the file itself reads: only the links of lane to lane are checked there
    errors = uc.check_rules(c, [72])
    line = next(i for i, ln in enumerate(src.splitlines(), 1) if "key: L1" in ln)
    assert len(errors) == 1 and errors[0].startswith(f"contract.yaml line {line}: lane L1 waits for itself")
    assert uc.check_rules(parsed(), [72]) == []


def test_steps_are_known_by_their_state_and_nothing_is_held_after_the_opening_without_lanes():
    lock = {"contract": parsed(72).model_dump(mode="json")}
    assert lane_units.steps_of({"lock": lock}) == {72: lane_units.Step("L1", None, 0, 0)}  # not decided yet: the whole contract counts
    assert lane_units.steps_of({"lock": lock, "opened_done": True}) == {}  # opened without `lanes`: an old row, nothing is held
    saved = {"lock": lock, "lanes": {"L1": ["T1", 72, 80]}, "opened": {"L1": 123}}
    assert lane_units.steps_of(saved) == {72: lane_units.Step("L1", 123, 2, 3), 80: lane_units.Step("L1", 123, 3, 3)}
    assert lane_units.refusal(72, lane_units.Step("L1", 123, 2, 3)) == "#72 is step 2 of lane #123, which builds it. It does not run by itself."


# -- a given ticket that is a step never starts -------------------------------------------------------


def test_a_given_step_does_not_start_whatever_moves_it(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        l1 = data["opened"]["L1"]
        assert lane_units.step_in(h.engine, a) == lane_units.Step("L1", l1, 2, 2)
        labels = h.gh.get_issue(a).labels
        last = h.rt.index.latest_for_issue(a)
        with pytest.raises(MoveRefused) as moved:
            await h.rt.move_issue(a, MoveIssueRequest(to="ready", workflow="default"))
        assert moved.value.code == "in_lane" and str(moved.value) == f"#{a} is step 2 of lane #{l1}, which builds it. It does not run by itself."
        with pytest.raises(MoveRefused) as retried:
            await h.rt.retry_issue(a, "scratch")
        assert retried.value.code == "in_lane"
        with pytest.raises(MoveRefused) as made:
            h.rt.create_run("issue", str(a), h.gh.get_issue(a), workflow_id="default")
        assert made.value.code == "in_lane"
        assert h.gh.get_issue(a).labels == labels and h.rt.index.latest_for_issue(a).seq == last.seq
        h.gh.add_labels(a, [DEFAULT_TRIGGER])  # a start label put on by hand
        await h.rt.sync_now()
        assert h.rt.index.latest_for_issue(a).seq == last.seq
        assert umbrella._queueable(h.rt, a, "default") is False  # Backlog -> Ready of the umbrella does not queue it
        await h.rt.stop()

    asyncio.run(main())


def test_the_scheduler_holds_a_given_ticket_in_every_gap_before_its_lane_has_a_number(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        wt = await put_contract(h, out, two_lanes(a), TESTS, monkeypatch)  # the contract ticket is merged, no lock yet

        def held() -> bool:
            with Session(h.engine) as s:
                rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
            record = h.rt.index.latest_for_issue(a)
            assert record is not None and record.status == "queued"
            return money.Gate(h.rt, rows).holds(record)

        assert held()  # merged, no lock, nothing decided: any ticket may be a step
        assert uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, wt)
        assert held()  # locked, lanes not saved: the steps of the contract file
        assert await ut.open_missing(h.rt, out.umbrella)
        assert lane_units.held_steps(uc.read(h.engine, out.umbrella)) == {a}
        assert uc.read(h.engine, out.umbrella)["opened_done"] is True
        await h.rt.stop()

    asyncio.run(main())


def test_the_given_step_closes_with_one_comment_when_its_lane_merges_and_the_umbrella_does_not_wait_for_it(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        opened = data["opened"]
        assert a not in await integration._open_subs(h.rt, out.umbrella)  # noqa: SLF001 - no run: it is not waited for
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert h.gh.get_issue(a).state == "open"  # the lane is not merged
        merged = {out.contract_ticket, *opened.values()}
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket in merged)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        await ut.close_steps(h.rt, out.umbrella, out.branch)  # nothing more at the next pass
        detail = h.gh.get_issue(a)
        mine = [c for c in detail.comments if ut.lane_step_marker(out.umbrella, a) in c.body]
        assert detail.state == "closed" and len(mine) == 1 and f"lane #{opened['L1']}" in mine[0].body
        assert money.left(h.rt, out.umbrella, out.branch) == "done"  # the lanes are merged: the final check starts
        await h.rt.stop()

    asyncio.run(main())


def test_a_step_a_person_reopened_is_not_closed_again(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        merged = {out.contract_ticket, *data["opened"].values()}
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket in merged)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert h.gh.get_issue(a).state == "closed" and uc.read(h.engine, out.umbrella)["closed_steps"] == [a]
        h.gh.reopen_issue(a)
        with Session(h.engine) as s:
            r = s.get(IssueRow, a)
            r.state = "open"
            s.add(r)
            s.commit()
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        detail = h.gh.get_issue(a)
        assert detail.state == "open" and len([c for c in detail.comments if ut.lane_step_marker(out.umbrella, a) in c.body]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_close_that_failed_after_its_comment_closes_without_a_second_comment(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        merged = {out.contract_ticket, *data["opened"].values()}
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket in merged)
        real = h.gh.close_issue

        def comment_then_fail(number, comment=None, reason="completed"):
            h.gh.create_comment(number, comment)  # what the real adapter does first
            raise ut.GitHubError("PATCH failed")

        monkeypatch.setattr(h.gh, "close_issue", comment_then_fail)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert h.gh.get_issue(a).state == "open" and "closed_steps" not in uc.read(h.engine, out.umbrella)
        monkeypatch.setattr(h.gh, "close_issue", real)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        detail = h.gh.get_issue(a)
        assert detail.state == "closed" and len([c for c in detail.comments if ut.lane_step_marker(out.umbrella, a) in c.body]) == 1
        assert uc.read(h.engine, out.umbrella)["closed_steps"] == [a]
        await h.rt.stop()

    asyncio.run(main())


def test_a_lane_that_is_set_aside_leaves_its_step_open_and_what_waits_behind_it_stays_on_hold(tmp_path, monkeypatch):
    """#1584: the base of what waits for a lane that failed is missing, so it does not go on (it did, before this ticket)."""
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        l1, l2, t3 = data["opened"]["L1"], data["opened"]["L2"], data["opened"]["T3"]
        assert integration.sub_unblocked(h.engine, h.rt.index, t3, [a]) is False
        monkeypatch.setattr(never_ask, "is_set_aside", lambda engine, n: n == l1)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert h.gh.get_issue(a).state == "open" and lane_units.step_in(h.engine, a) is not None
        assert integration.sub_unblocked(h.engine, h.rt.index, t3, [a]) is False  # its step is not built
        assert integration.sub_unblocked(h.engine, h.rt.index, l2, [l1]) is False  # nor is the lane that waits for the lane
        await h.rt.stop()

    asyncio.run(main())


def test_a_step_left_open_by_a_lane_set_aside_may_start_once_the_umbrella_is_done(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        l1 = data["opened"]["L1"]
        monkeypatch.setattr(never_ask, "is_set_aside", lambda engine, n: n == l1)

        def held() -> bool:
            with Session(h.engine) as s:
                rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
            record = h.rt.index.latest_for_issue(a)
            assert record is not None
            queued = record.model_copy(update={"status": "queued", "started_at": None})  # what a move to Ready or a retry queues
            return money.Gate(h.rt, rows).holds(queued)

        assert held() is True  # the umbrella is still working: the lane builds it
        integration.save_state(h.engine, out.umbrella, {**integration.state(h.engine, out.umbrella), "phase": "done"})
        assert lane_units.umbrella_over(h.engine, out.umbrella) and lane_units.step_in(h.engine, a) is None
        assert held() is False  # same rule as step_in: nothing waits for the lane any more
        await h.rt.stop()

    asyncio.run(main())


def test_a_lane_closed_after_a_run_that_succeeded_also_closes_its_steps(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        l1 = data["opened"]["L1"]
        record = h.rt.index.latest_for_issue(l1)
        assert record is not None
        monkeypatch.setattr(h.rt.index, "latest_for_issue", lambda n: record.model_copy(update={"status": "succeeded"}) if n == l1 else None)
        h.gh.close_issue(l1)
        with Session(h.engine) as s:
            r = s.get(IssueRow, l1)
            r.state = "closed"
            s.add(r)
            s.commit()
        assert ut.lane_done(h.rt, l1, out.branch)
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert h.gh.get_issue(a).state == "closed"
        await h.rt.stop()

    asyncio.run(main())


# -- given tickets that are not taken -----------------------------------------------------------------


def test_a_given_ticket_with_a_run_that_started_is_not_taken_and_keeps_its_promise(tmp_path, monkeypatch):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        started_run(h, monkeypatch, b)
        text = text_of(a, lane("L1", f"[T1, {a}, {b}]"), row("T1", promises="[C2]") + row("T2", promises="[C3]")) .replace(f"tickets: [{a}]", f"tickets: [{b}]")
        await put_contract(h, out, text, TESTS, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        data = uc.read(h.engine, out.umbrella)
        assert data["lanes"] == {"L1": ["T1", a]} and lane_units.held_steps(data) == {a}
        said = [e for e in autonomous.read_log(h.rt, out.umbrella) if e.ticket == b and "not taken into lane L1" in e.text]
        assert len(said) == 1 and "it already has a run" in said[0].text and said[0].kind == "decided"
        got = uc.contract_of(data)
        assert got is not None and got.promises[0].tickets == [b]  # it keeps its own promise
        await h.rt.stop()

    asyncio.run(main())


def test_an_earlier_run_that_started_keeps_a_ticket_out_of_a_lane_though_its_latest_run_is_queued(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        queued = h.rt.index.latest_for_issue(a)
        assert queued is not None and not queued.started_at and queued.pr is None
        detail = h.gh.get_issue(a)
        me = detail.author
        assert ut._why_not_taken(h.rt, a, detail, me) is None  # never ran: it is taken  # noqa: SLF001
        earlier = queued.model_copy(update={"seq": queued.seq - 1, "status": "succeeded", "started_at": "2026-12-30T10:00:00Z"})
        monkeypatch.setattr(h.rt.index, "list", lambda ticket=None, limit=200: [queued, earlier])
        assert "already has a run" in str(ut._why_not_taken(h.rt, a, detail, me))  # noqa: SLF001
        review = earlier.model_copy(update={"kind": "review"})  # a review run is not the ticket's own work
        monkeypatch.setattr(h.rt.index, "list", lambda ticket=None, limit=200: [queued, review])
        assert ut._why_not_taken(h.rt, a, detail, me) is None  # noqa: SLF001
        assert out.umbrella
        await h.rt.stop()

    asyncio.run(main())


def test_a_lane_of_tickets_that_are_all_left_alone_opens_no_ticket_and_what_waited_for_it_waits_for_them(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        started_run(h, monkeypatch, a)
        text = text_of(a, lane("L1", f"[{a}]"), row("T1", f"[{a}]", "[C2, C3]"))
        await put_contract(h, out, text, TESTS, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        data = uc.read(h.engine, out.umbrella)
        assert data["lanes"] == {"L1": []} and sorted(data["opened"]) == ["T1"] and data["opened_done"] is True
        [t1] = marker_issues(h, out.umbrella)
        assert [b.number for b in h.gh.list_blocked_by(t1.number)] == [a]
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_of_another_author_without_an_ok_and_a_closed_one_are_left_alone(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        stranger = h.gh.get_issue(a).model_copy(update={"author": "stranger"})
        assert "someone else" in str(ut._why_not_taken(h.rt, a, stranger, "me"))  # noqa: SLF001
        assert ut._why_not_taken(h.rt, a, stranger.model_copy(update={"author": "me"}), "me") is None  # noqa: SLF001
        assert ut._why_not_taken(h.rt, b, h.gh.get_issue(b).model_copy(update={"state": "closed"}), "me") == "it is closed"  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


# -- the text of a lane --------------------------------------------------------------------------------


def test_mifal_markers_are_taken_out_of_the_text_of_a_step_and_a_very_long_lane_stays_under_the_limit(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        big = "x" * 40_000
        rows = (row("T1", promises="[C2]").replace("Do the work of T1", f"<!-- mifal:autonomous umbrella 9 -->Start {big}") + row("T2", promises="[C3]").replace("Do the work of T2", big))
        c = uc.parse(text_of(a, lane("L1", f"[T1, T2, {a}]"), rows))
        body = await ut._lane_text(h.rt, h.gh, 7, c, "L1", {"L1": ["T1", "T2", a]})  # noqa: SLF001
        whole = ut._body(7, lane_units.lane_units(c)[0].model_copy(update={"text": body}))  # noqa: SLF001
        assert len(whole) < 65_000 and "mifal:autonomous umbrella" not in body
        assert body.count("[Cut here: the rest is in the contract file") == 2 and "## Step 3 of 3" in body and "## Files this lane owns" in body
        assert ut._fit(["a" * 10, "b" * 10], 100) == [False, False]  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


# -- the money -------------------------------------------------------------------------------------------


def test_a_lane_costs_the_sum_of_its_steps_and_the_start_message_counts_lanes_and_tickets(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        text = two_lanes(a, f"estimates:\n  - {{ticket: {a}, usd: 9, why: it is a big one}}\n").replace(
            "    promises: [C2]\n", "    promises: [C2]\n    estimate_usd: 8\n    why: touches the store\n", 1)
        await put_contract(h, out, text, TESTS, monkeypatch)
        await uc.on_pass(h.rt, out.umbrella, out.branch)
        data = uc.read(h.engine, out.umbrella)
        money.pass_(h.rt, out.umbrella)
        money.pass_(h.rt, out.umbrella)
        est = money.estimates_of(h.engine, out.umbrella)
        l1, l2, t3 = (data["opened"][k] for k in ("L1", "L2", "T3"))
        assert a not in est and est[l1][0]["usd"] == 17 and est[l1][0]["why"] == f"2 steps: T1 $8, #{a} $9"
        assert est[l2][0]["usd"] == 5 and est[t3][0]["usd"] == 5  # no typical cost yet
        assert [n["text"] for n in money.read(h.engine, out.umbrella)["notes"]] == ["2 lanes and 1 ticket, about $27, limit $150, 3 promises"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_start_message_with_only_lanes_says_so(tmp_path, monkeypatch):
    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch, outside=False)
        money.pass_(h.rt, out.umbrella)
        assert [n["text"] for n in money.read(h.engine, out.umbrella)["notes"]] == ["2 lanes, about $15, limit $150, 3 promises"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_estimate_of_a_lane_with_one_step_and_a_row_estimate_is_that_number():
    c = uc.parse(two_lanes(72).replace("    promises: [C3]\n", "    promises: [C3]\n    estimate_usd: 6\n    why: small\n", 1))
    assert money.first_estimate(None, c, {"L2": 41}, 41, "Lane L2", {"L2": ["T2"]}) == (6.0, "1 step: T2 $6")


# -- the board and the page ------------------------------------------------------------------------------


def test_a_step_sits_in_backlog_with_its_lane_and_the_umbrella_card_does_not_count_it(tmp_path, monkeypatch):
    from mifal.board import build_board
    from mifal.runtime import umbrella_result
    from mifal.schemas import CardLane

    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch)
        l1 = data["opened"]["L1"]
        board = build_board(h.project, h.engine, h.rt, "default")
        card = next(c for c in board.cards if c.number == a)
        assert card.column == "backlog" and card.lane == CardLane(ticket=l1, step=2, steps=2)
        assert next(c for c in board.cards if c.number == l1).lane is None
        umb = next(c for c in board.cards if c.number == out.umbrella)
        states = {t.number: t.stack_state for t in umb.sub_tickets}
        assert states[a] == "in_lane" and states[l1] != "in_lane"
        counted = [t for t in umb.sub_tickets if t.stack_state not in ("in_lane", "closed_not_planned")]
        assert umb.branch_total == len(counted) and a not in {t.number for t in counted}
        doing = {t["number"]: t["doing"] for t in umbrella_result._tickets(h.rt, out.umbrella, out.branch)}  # noqa: SLF001
        assert doing[a] == "in_lane" and doing[l1] != "in_lane"
        monkeypatch.setattr(integration, "merged_into_branch", lambda index, ticket, branch: ticket in {out.contract_ticket, *data["opened"].values()})
        await ut.close_steps(h.rt, out.umbrella, out.branch)
        assert a not in {c.number for c in build_board(h.project, h.engine, h.rt, "default").cards}  # closed: no card
        await h.rt.stop()

    asyncio.run(main())


def test_the_brief_reads_the_ticket_of_a_lane_whole_and_a_normal_ticket_is_still_cut():
    from mifal.runtime.brief import _ISSUE_BODY_CAP, _issue_section
    from mifal.runtime.ports import GhIssueDetail

    steps = "".join(f"## Step {i} of 3: Title {i}\n\n" + f"line of step {i}\n" * 1000 + "\n" for i in (1, 2, 3))
    lane_body = f"{ut.LANE_MARK}\nA lane.\n\n{steps}## Files this lane owns\n\n- `web/a/**`\n"
    assert len(lane_body.encode()) > 3 * _ISSUE_BODY_CAP
    whole = _issue_section(GhIssueDetail(number=5, title="Lane", body=lane_body))
    assert "## Step 3 of 3: Title 3" in whole and "## Files this lane owns" in whole and "Left out to fit" not in whole
    plain = _issue_section(GhIssueDetail(number=6, title="Plain", body=lane_body.replace(ut.LANE_MARK, "")))
    assert "Left out to fit the limit" in plain


def test_a_long_lane_ticket_fits_the_whole_prompt_with_the_plan_and_its_last_step(tmp_path, project):
    from test_phase5_support import _ctx, _step

    from mifal.runtime.brief import _ISSUE_BODY_CAP, MAX_PROMPT_BYTES, build_brief, prompt_limit
    from mifal.runtime.ports import GhIssueDetail

    steps = "".join(f"## Step {i} of 3: Title {i}\n\n" + f"line of step {i} of the lane\n" * 600 + "\n" for i in (1, 2, 3))
    body = f"{ut.LANE_MARK}\nA lane.\n\n{steps}## Files this lane owns\n\n- `web/a/**`\n"
    assert _ISSUE_BODY_CAP < len(body.encode()) < ut.MAX_LANE_BODY
    issue = GhIssueDetail(number=5, title="Lane", body=body)
    assert prompt_limit(MAX_PROMPT_BYTES, GhIssueDetail(number=6, title="Plain", body=body.replace(ut.LANE_MARK, ""))) == MAX_PROMPT_BYTES
    assert prompt_limit(MAX_PROMPT_BYTES, issue) > MAX_PROMPT_BYTES
    plan = _step(2, "Planner", "agent", role="planner", summary="the plan of the lane")
    cur = _step(3, "Coder", "agent", role="coder", status="running", node_id="n_code")
    ctx = _ctx(project, tmp_path, [plan], cur, issue=issue)
    (ctx.run_dir / "steps" / plan.id / "output.md").write_text("PLAN-OF-THE-LANE-TEXT\n")
    prompt = build_brief(ctx).prompt
    assert "## Step 3 of 3: Title 3" in prompt and "line of step 3 of the lane" in prompt and "## Files this lane owns" in prompt
    assert "Left out to fit" not in prompt and "to fit the prompt limit" not in prompt
    assert "## Progress so far" in prompt
    assert "PLAN-OF-THE-LANE-TEXT" in prompt
    assert "## Your step" in prompt


def test_a_long_lane_in_a_two_byte_language_reaches_the_coder_whole(tmp_path, project):
    from test_phase5_support import _ctx, _step

    from mifal.runtime.brief import MAX_PROMPT_BYTES, build_brief, prompt_limit
    from mifal.runtime.ports import GhIssueDetail

    line = "שורה של השלב בנתיב\n"
    head = f"{ut.LANE_MARK}\nA lane.\n\n"
    tail = "## Files this lane owns\n\n- `web/a/**`\n"
    per = (ut.MAX_LANE_BODY - len(head) - len(tail) - 200) // 3 // len(line)
    steps = "".join(f"## Step {i} of 3: Title {i}\n\n" + line * per + (f"LAST-LINE-{i}\n" if i == 3 else "") + "\n" for i in (1, 2, 3))
    body = head + steps + tail
    assert len(body) <= ut.MAX_LANE_BODY < len(body.encode()) - 40_000
    issue = GhIssueDetail(number=5, title="Lane", body=body)
    assert prompt_limit(MAX_PROMPT_BYTES, issue) > MAX_PROMPT_BYTES
    plan = _step(2, "Planner", "agent", role="planner")
    cur = _step(3, "Coder", "agent", role="coder", status="running", node_id="n_code")
    prompt = build_brief(_ctx(project, tmp_path, [plan], cur, issue=issue)).prompt
    assert "LAST-LINE-3" in prompt and "## Files this lane owns" in prompt
    assert "Left out to fit" not in prompt


# -- #1585: the helpers a lane must use ---------------------------------------------------------------


def test_a_lane_with_helpers_gets_them_in_the_owns_section_that_every_session_reads(tmp_path, monkeypatch):
    from mifal.runtime import umbrella_lanes

    def with_helpers(a: int) -> str:
        lanes = f'  - {{key: L1, title: Lane L1, owns: ["web/a/**"], steps: [T1, {a}], blocked_by: [], helpers: ["web/lib/date.ts (ticket T3)"]}}\n'
        return text_of(a, lanes, row("T1", promises="[C2]") + row("T2", "[]", "[C3]") + row("T3", "[]", "[]"))

    async def main():
        h, out, a, data = await opened_scenario(tmp_path, monkeypatch, text_fn=with_helpers)
        body = h.gh.get_issue(data["opened"]["L1"]).body
        parts, owns = umbrella_lanes.parse(body)
        assert "### Shared helpers to use" in owns and "web/lib/date.ts (ticket T3)" in owns and "`web/a/**`" in owns
        assert len(parts) == 2
        await h.rt.stop()

    asyncio.run(main())
