"""Issue #1529: the estimates and the limit of an autonomous umbrella (docs/autonomous-umbrella.md). The cost of a run is
written into its row by the test; no model, no clock, no sleep."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlmodel import Session, select

from test_autonomous_umbrella import ctx_of, ready, req
from test_umbrella_tickets import RED, contract, marker_issues, promise, put_contract, row

from mifal import autonomous
from mifal.api import autonomous_routes
from mifal.api.deps import ApiError
from mifal.attention import _umbrella_items
from mifal.db import IssueRow, RunRow
from mifal.runtime import integration, umbrella_contract as uc, umbrella_money as money
from mifal.runtime.runindex import save_record
from mifal.runtime.umbrella_tickets import open_missing
from mifal.schemas import MoveIssueRequest, RaiseLimitRequest
from mifal.settings import load_settings


def spend(h: Any, ticket: int, usd: float) -> None:
    """The real cost of a ticket's runs: the first row of the ticket carries it."""
    with Session(h.engine) as s:
        run = s.exec(select(RunRow).where(RunRow.ticket == str(ticket)).order_by(RunRow.seq)).first()
        assert run is not None, f"#{ticket} has no run"
        run.cost_usd = usd
        s.add(run)
        s.commit()


def candidates(h: Any) -> set[int]:
    """The tickets the scheduler would start now (`Runtime._candidates`, the rule it uses)."""
    with Session(h.engine) as s:
        rows = {r.number: r for r in s.exec(select(IssueRow)).all()}
    got, _ = h.rt._candidates(h.rt.index.active(), rows, load_settings(h.project), False)  # noqa: SLF001
    return {int(r.ticket) for r in got if r.ticket.isdigit()}


async def started(tmp_path, monkeypatch, limit: float = 100.0):
    """An autonomous umbrella with its contract opened: the contract ticket, a given ticket `a` and a listed one `t`."""
    h, (a,) = await ready(tmp_path, 1)
    out = await autonomous.start(ctx_of(h), req([a], limit_usd=limit))
    text = contract(promise("C1", [a]) + promise("C2", []), "new_tickets:\n" + row("T1", promises="[C2]"))
    await put_contract(h, out, text, {"test_move.py": RED}, monkeypatch)
    uc.ensure_lock(h.engine, h.rt.index, h.rt.ports.git, out.umbrella, h.rt.paths.worktree(str(out.umbrella)))
    assert await open_missing(h.rt, out.umbrella)
    [t] = [i.number for i in marker_issues(h, out.umbrella)]
    return h, out, a, t


def test_an_overrun_adds_a_row_and_keeps_the_old_one(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        money.pass_(h.rt, out.umbrella)
        assert [r["usd"] for r in money.estimates_of(h.engine, out.umbrella)[a]] == [5]
        spend(h, a, 5.3)  # inside the margin: nothing
        money.pass_(h.rt, out.umbrella)
        assert len(money.estimates_of(h.engine, out.umbrella)[a]) == 1
        over = h.record(a).model_copy(update={"status": "failed"})  # the run is over: only then is the ticket judged
        save_record(h.rt.paths, over)
        h.rt.index.upsert(over)
        spend(h, a, 12.0)
        money.pass_(h.rt, out.umbrella)
        rows = money.estimates_of(h.engine, out.umbrella)[a]
        assert [r["usd"] for r in rows] == [5, 7] and money.estimate_total(rows) == 12  # the first row is still there
        assert "cost more than expected" in rows[1]["why"]
        texts = [(e.ticket, e.text) for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "estimate" and e.ticket == a]
        assert texts[1][1].startswith("+$7, cost more than expected")
        money.pass_(h.rt, out.umbrella)
        assert len(money.estimates_of(h.engine, out.umbrella)[a]) == 2  # once
        await h.rt.stop()

    asyncio.run(main())


def test_at_80_percent_one_message_over_two_passes_and_another_after_a_raise(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        spend(h, out.umbrella, 79)
        money.pass_(h.rt, out.umbrella)
        assert [n["id"] for n in money.read(h.engine, out.umbrella)["notes"]] == ["start"]
        spend(h, out.umbrella, 81)
        money.pass_(h.rt, out.umbrella)
        money.pass_(h.rt, out.umbrella)
        notes = money.read(h.engine, out.umbrella)["notes"]
        assert [n["id"] for n in notes] == ["start", "p80:100"] and "$81 of $100" in notes[1]["text"]
        assert len([e for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "limit"]) == 1
        money.raise_limit(h.rt, out.umbrella, 200)
        spend(h, out.umbrella, 170)
        money.pass_(h.rt, out.umbrella)
        assert [n["id"] for n in money.read(h.engine, out.umbrella)["notes"]][-1] == "p80:200"  # a new limit, a new message
        await h.rt.stop()

    asyncio.run(main())


def test_the_start_message_has_the_count_the_money_the_limit_and_the_promises(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch, limit=150)
        money.pass_(h.rt, out.umbrella)
        [note] = money.read(h.engine, out.umbrella)["notes"]
        assert note["text"] == "2 tickets, about $10, limit $150, 2 promises"
        await h.rt.stop()

    asyncio.run(main())


def test_at_85_percent_a_work_ticket_does_not_start_a_fix_ticket_does_and_a_raise_lets_it_go(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        fix = h.issue("Fix what the gate found", labels=())
        h.gh.add_sub_issue(out.umbrella, fix)
        await h.rt.sync_now()
        await h.rt.move_issue(fix, MoveIssueRequest(to="ready", workflow=h.rt.active_workflows()[0].id))
        money.mark_fix_ticket(h.engine, out.umbrella, fix)
        assert {a, t, fix} <= candidates(h)
        spend(h, out.umbrella, 84)
        assert {a, t, fix} <= candidates(h)  # 84%: everything starts
        spend(h, out.umbrella, 85)
        now = candidates(h)
        assert a not in now and t not in now and fix in now  # 85%: no new work ticket, the fix goes on
        held = [e for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "limit" and e.ticket in (a, t)]
        assert sorted(e.ticket for e in held) == sorted([a, t])
        candidates(h)
        assert len([e for e in autonomous.read_log(h.rt, out.umbrella) if e.kind == "limit" and e.ticket == a]) == 1  # logged once
        money.raise_limit(h.rt, out.umbrella, 200)  # the owner raises it
        assert {a, t, fix} <= candidates(h)
        await h.rt.stop()

    asyncio.run(main())


def test_at_100_percent_nothing_new_starts_and_the_umbrella_goes_to_the_owner(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        fix = h.issue("Fix what the gate found", labels=())
        money.mark_fix_ticket(h.engine, out.umbrella, fix)
        spend(h, out.umbrella, 99)
        assert _umbrella_items(ctx_of(h), "test") == []
        spend(h, out.umbrella, 100)
        assert candidates(h).isdisjoint({a, t, out.contract_ticket})
        [item] = _umbrella_items(ctx_of(h), "test")
        assert item.kind == "umbrella_stuck" and item.issue_number == out.umbrella and "reached its limit: $100.00 of $100" in item.summary
        money.raise_limit(h.rt, out.umbrella, 150)
        assert _umbrella_items(ctx_of(h), "test") == []
        assert {a, t} <= candidates(h)
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_that_is_not_autonomous_is_never_held(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        plain = h.gh.add_issue("Plain umbrella").number
        h.gh.add_sub_issue(plain, a)
        await integration.switch(h.rt, plain, "why")  # a plain "Run as one" with a limit-like state
        integration.save_state(h.engine, plain, {**integration.state(h.engine, plain), "limit_usd": 1})
        await h.rt.sync_now()
        await h.rt.move_issue(a, MoveIssueRequest(to="ready", workflow=h.rt.active_workflows()[0].id))
        with Session(h.engine) as s:
            run = s.exec(select(RunRow).where(RunRow.ticket == str(a))).first()
            run.cost_usd = 50
            s.add(run)
            s.commit()
        assert a in candidates(h) and money.level(h.engine, plain).name == "all"
        assert not money.is_autonomous(h.engine, plain) and _umbrella_items(ctx_of(h), "test") == []
        await h.rt.stop()

    asyncio.run(main())


# -- raising the limit -------------------------------------------------------------------------------------------


def fake_request(h: Any, agent: bool = False) -> Any:
    return SimpleNamespace(headers={"x-mifal-agent": "1"} if agent else {}, state=SimpleNamespace(ctx=ctx_of(h)))


def test_the_owner_raises_the_limit_and_it_is_a_row_in_the_log(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        spend(h, out.umbrella, 12.5)
        view = await autonomous_routes.raise_limit(out.umbrella, RaiseLimitRequest(limit_usd=200), fake_request(h))
        assert (view.limit_usd, view.spent_usd) == (200, 12.5)
        assert [(e.kind, e.text, e.usd) for e in view.entries if e.kind == "limit"] == [("limit", "Limit raised from $100 to $200", 200)]
        assert integration.state(h.engine, out.umbrella)["limit_usd"] == 100  # the start state is not rewritten
        assert money.limit_of(h.engine, out.umbrella) == 200
        for bad, reason in ((200, "limit_not_higher"), (150, "limit_not_higher")):
            with pytest.raises(ApiError) as exc:
                await autonomous_routes.raise_limit(out.umbrella, RaiseLimitRequest(limit_usd=bad), fake_request(h))
            assert (exc.value.status, exc.value.body['reason']) == (409, reason) and "next:" in exc.value.detail
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.raise_limit(a, RaiseLimitRequest(limit_usd=999), fake_request(h))
        assert (exc.value.status, exc.value.body['reason']) == (409, "not_autonomous")
        await h.rt.stop()

    asyncio.run(main())


def test_an_agent_session_gets_403_when_it_raises_the_limit(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        with pytest.raises(ApiError) as exc:
            await autonomous_routes.raise_limit(out.umbrella, RaiseLimitRequest(limit_usd=999), fake_request(h, agent=True))
        assert (exc.value.status, exc.value.body['reason']) == (403, "agent_refused")
        assert money.limit_of(h.engine, out.umbrella) == 100
        await h.rt.stop()

    asyncio.run(main())


def test_the_route_refuses_an_agent_over_http_and_is_on_the_owner_list(client):
    r = client.post("/api/repos/test/umbrella/5/limit", json={"limit_usd": 300}, headers={"x-mifal-agent": "1"})
    assert (r.status_code, r.json()["reason"]) == (403, "agent_refused")
    assert client.post("/api/repos/test/umbrella/5/limit", json={"limit_usd": 0}).status_code == 422


def test_the_log_view_shows_the_limit_the_spent_money_and_the_estimates(tmp_path, monkeypatch):
    async def main():
        h, out, a, t = await started(tmp_path, monkeypatch)
        money.pass_(h.rt, out.umbrella)
        spend(h, a, 2.5)
        view = autonomous.log_view(h.rt, out.umbrella)
        assert view.limit_usd == 100 and view.spent_usd == 2.5
        assert sorted((e.ticket, e.usd, e.spent_usd) for e in view.estimates) == sorted([(a, 5, 2.5), (t, 5, 0)])
        assert not autonomous.log_view(h.rt, 999).autonomous
        await h.rt.stop()

    asyncio.run(main())


def test_the_80_percent_message_comes_without_a_locked_contract(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a], limit_usd=100.0))
        spend(h, out.umbrella, 81)
        money.pass_(h.rt, out.umbrella)
        assert [n["id"] for n in money.read(h.engine, out.umbrella)["notes"]] == ["p80:100"]
        await h.rt.stop()

    asyncio.run(main())
