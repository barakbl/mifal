"""The board manager's loop and read-only API (#410, docs/manager.md)."""

from __future__ import annotations

import asyncio
import logging

import pytest
from api_helpers import ctx_of, save_workflow
from engine_stubs import wait_for
from manager_helpers import Spy, stub_ports
from test_manager_detect import Clock, ago, issue, problems, run, turn_on

from mifal import attention as attention_mod
from mifal.runtime.engine import Runtime
from mifal.runtime.manager import sweep as sweep_mod


@pytest.fixture
def ctx(client):
    c = ctx_of(client)
    save_workflow(c.project, c.engine, "default", activate=True)
    return c


@pytest.fixture
def rt(ctx):
    r = Runtime(ctx.project, ctx.engine, ctx.bus, loops=False)
    r.manager_clock = Clock()
    r.manager_attention = lambda: attention_mod._ticket_items(ctx, "test")  # noqa: SLF001
    r.manager_tick_s = 3600  # only a kick wakes the loop inside a test
    r.ports = stub_ports(Spy())  # the loop asks the agent about what it finds: never a real one
    return r


def failed_run(ctx, number: int) -> None:
    issue(ctx, number)
    run(ctx, number, 1, "failed", finished=ago(5), error="boom")


async def stop(task: asyncio.Task) -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_the_loop_sweeps_at_once_and_wakes_on_the_attention_event(ctx, rt):
    turn_on(ctx)
    failed_run(ctx, 1)
    listeners = len(ctx.bus.parent._listeners)  # noqa: SLF001

    async def main():
        task = asyncio.create_task(rt._manager_loop())  # noqa: SLF001
        try:
            await wait_for(lambda: len(problems(ctx, "run_failed")) == 1)
            failed_run(ctx, 2)
            ctx.bus.runtime()  # not the attention event: the loop stays asleep
            ctx.bus.attention()
            await wait_for(lambda: len(problems(ctx, "run_failed")) == 2)
        finally:
            await stop(task)

    asyncio.run(main())
    assert len(ctx.bus.parent._listeners) == listeners  # noqa: SLF001 - the loop unlistened


def test_an_exception_in_a_sweep_is_logged_and_the_loop_goes_on(ctx, rt, monkeypatch, caplog):
    turn_on(ctx)
    failed_run(ctx, 1)
    real = sweep_mod.sweep_once
    calls: list[int] = []

    def flaky(runtime):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("sweep exploded")
        return real(runtime)

    monkeypatch.setattr(sweep_mod, "sweep_once", flaky)

    async def main():
        task = asyncio.create_task(rt._manager_loop())  # noqa: SLF001
        try:
            await wait_for(lambda: len(calls) == 1)
            await asyncio.sleep(0)  # let the first (failing) pass finish and the loop go to sleep
            await wait_for(lambda: "sweep exploded" in caplog.text)
            assert not task.done()
            ctx.bus.attention()
            await wait_for(lambda: len(problems(ctx, "run_failed")) == 1)
        finally:
            await stop(task)

    with caplog.at_level(logging.ERROR):
        asyncio.run(main())
    assert len(calls) >= 2


def test_the_loop_does_nothing_while_the_manager_is_off(ctx, rt, monkeypatch):
    failed_run(ctx, 1)
    calls: list[int] = []
    real = sweep_mod.sweep_once

    def counting(runtime):
        calls.append(1)
        return real(runtime)

    async def main():
        task = asyncio.create_task(rt._manager_loop())  # noqa: SLF001
        try:
            await wait_for(lambda: len(calls) == 1)
        finally:
            await stop(task)

    monkeypatch.setattr(sweep_mod, "sweep_once", counting)
    asyncio.run(main())
    assert problems(ctx) == []


# ---- the API -------------------------------------------------------------------------------------


def test_the_api_returns_problems_and_events(client, ctx, rt):
    turn_on(ctx)
    failed_run(ctx, 1)
    failed_run(ctx, 2)
    sweep_mod.sweep_once(rt)

    got = client.get("/api/repos/test/manager/problems")
    assert got.status_code == 200
    body = got.json()
    assert sorted(p["ticket"] for p in body) == [1, 2]
    assert {"key", "kind", "ticket", "first_seen", "last_seen", "state", "auto_actions", "last_decision_id"} <= set(body[0])
    assert all(p["kind"] == "run_failed" and p["state"] == "open" and p["auto_actions"] == 0 for p in body)
    assert client.get("/api/repos/test/manager/problems", params={"state": "resolved"}).json() == []

    events = client.get("/api/repos/test/manager/events").json()
    assert [e["kind"] for e in events] == ["detected", "detected"]
    assert events[0]["id"] > events[1]["id"]  # newest first
    assert {e["problem_key"] for e in events} == {p["key"] for p in body}
    assert len(client.get("/api/repos/test/manager/events", params={"limit": 1}).json()) == 1
    assert client.get("/api/repos/test/manager/events", params={"limit": 0}).status_code == 422


def test_the_api_is_empty_and_works_while_the_manager_is_off(client):
    assert client.get("/api/repos/test/manager/problems").json() == []
    assert client.get("/api/repos/test/manager/events").json() == []
    assert client.get("/api/repos/nope/manager/problems").status_code == 404
    assert client.get("/api/repos/nope/manager/events").status_code == 404


def test_prune_drops_old_events_and_settled_problems_only(ctx):
    from datetime import UTC, datetime, timedelta

    from mifal.db import ManagerProblemRow
    from mifal.runtime.manager import store
    from sqlmodel import Session

    now = datetime(2026, 12, 14, tzinfo=UTC)
    old, fresh = now - timedelta(days=100), now - timedelta(days=5)
    store.add_event(ctx.engine, "detected", "old", at=old)
    store.add_event(ctx.engine, "detected", "fresh", at=fresh)
    with Session(ctx.engine) as s:
        for key, state, seen in (("a", "resolved", old), ("b", "open", old), ("c", "ignored", old), ("d", "resolved", fresh)):
            s.add(ManagerProblemRow(key=key, kind="k", state=state, last_seen=store.stamp(seen)))
        s.commit()
    assert store.prune(ctx.engine, now) == (1, 2)
    assert [e.text for e in store.list_events(ctx.engine)] == ["fresh"]
    assert sorted(p.key for p in store.list_problems(ctx.engine)) == ["b", "d"]


def test_events_of_reads_only_the_events_after_since_id(ctx):
    from datetime import UTC, datetime

    from mifal.runtime.manager import store

    at = datetime(2026, 12, 14, tzinfo=UTC)
    ids = [store.add_event(ctx.engine, "action", f"a{i}", at=at) for i in range(3)]
    assert [e.text for e in store.events_of(ctx.engine, kinds=["action"], since_id=ids[0])] == ["a1", "a2"]
    assert len(store.events_of(ctx.engine, kinds=["action"])) == 3
