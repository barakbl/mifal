"""Issue #1563: an autonomous umbrella is never lost. Its ticket numbers are kept in its stored state, so a ticket whose `parent` was
emptied (a sync that got an old list of sub-issues) still has its umbrella, answers its waits itself and starts from the shared
branch. Real git with a bare origin, FakeGitHub; no clock, no model."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from sqlmodel import Session
from test_autonomous_umbrella import ctx_of, ready, req

from mifal import autonomous
from mifal.db import IssueRow
from mifal.runtime import integration, never_ask, umbrella
from mifal.runtime.executor import RunExecutor
from mifal.runtime.ports import GhSubIssue


def set_parent(h, number: int, parent: int | None) -> None:
    with Session(h.engine) as s:
        row = s.get(IssueRow, number)
        row.parent = parent
        s.add(row)
        s.commit()


def test_the_start_saves_the_ticket_numbers_and_a_ticket_without_a_parent_keeps_its_umbrella(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        want = sorted([a, b, out.contract_ticket])
        assert integration.state(h.engine, out.umbrella)["tickets"] == want
        for n in want:
            set_parent(h, n, None)  # the row as an old list of sub-issues leaves it
        assert integration.parent_of(h.engine, a) == out.umbrella
        assert integration.is_autonomous(h.engine, a) and integration.target_base(h.engine, a) == integration.branch_name(out.umbrella)
        assert integration.sub_numbers(h.engine, out.umbrella) == want
        assert never_ask.applies(h.engine, SimpleNamespace(ticket=str(a)))
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_nobody_listed_and_a_closed_umbrella_claim_nothing(tmp_path):
    async def main():
        h, (a, b, c) = await ready(tmp_path, 3)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        set_parent(h, a, None)
        set_parent(h, c, None)
        assert integration.parent_of(h.engine, c) is None and not integration.is_autonomous(h.engine, c)
        with Session(h.engine) as s:
            row = s.get(IssueRow, out.umbrella)
            row.state = "closed"
            s.add(row)
            s.commit()
        assert integration.parent_of(h.engine, a) is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_phase_save_from_an_old_copy_keeps_the_numbers_added_meanwhile(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a]))
        old = integration.state(h.engine, out.umbrella)
        integration.add_tickets(h.engine, out.umbrella, [b])
        integration.save_state(h.engine, out.umbrella, {**old, "phase": "pr"})  # the copy was read before `b` was added
        saved = integration.state(h.engine, out.umbrella)
        assert b in saved["tickets"] and saved["phase"] == "pr"
        integration.add_tickets(h.engine, 999, [1])  # no stored mode: nothing is written
        assert integration.state(h.engine, 999) == {"mode": "separate"}
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_without_the_flag_does_not_claim_tickets(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        integration.save_state(h.engine, 77, {"mode": "integrated", "tickets": [a]})  # not autonomous
        assert integration.parent_of(h.engine, a) is None
        await h.rt.stop()

    asyncio.run(main())


class Gh:
    def __init__(self, subs=None, fail=False):
        self.subs, self.fail = subs or {}, fail

    def list_sub_issues(self, number):
        if self.fail:
            raise RuntimeError("GitHub could not be read")
        return [GhSubIssue(number=n) for n in self.subs.get(number, [])]


def umbrella_issue(number: int, total: int = 1):
    return SimpleNamespace(number=number, body="", sub_issues_total=total, labels=[])


def test_a_ticket_keeps_its_parent_when_the_umbrella_could_not_be_read_or_was_not_ours_to_touch(tmp_path):
    async def main():
        h, (u, t) = await ready(tmp_path, 2)
        set_parent(h, t, u)
        issues = [umbrella_issue(u), umbrella_issue(t, 0)]
        await umbrella._detect(h.rt, Gh(fail=True), issues, lambda n: True)  # noqa: SLF001
        assert integration.parent_of(h.engine, t) == u
        await umbrella._detect(h.rt, Gh(), issues, lambda n: n != u)  # noqa: SLF001
        assert integration.parent_of(h.engine, t) == u
        # a good read that does not list the ticket clears it
        await umbrella._detect(h.rt, Gh({u: [999]}), issues, lambda n: True)  # noqa: SLF001
        assert integration.parent_of(h.engine, t) is None
        # and a good read that lists it sets it
        await umbrella._detect(h.rt, Gh({u: [t]}), issues, lambda n: True)  # noqa: SLF001
        assert integration.parent_of(h.engine, t) == u
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_that_starts_with_an_empty_parent_still_never_asks_and_a_first_no_is_not_kept(tmp_path, monkeypatch):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        record = SimpleNamespace(ticket=str(a))
        ex = RunExecutor.__new__(RunExecutor)
        ex.record, ex.env, ex._autonomous_cache = record, SimpleNamespace(engine=h.engine), None
        set_parent(h, a, None)
        assert ex._autonomous is True  # the saved numbers answer
        set_parent(h, a, None)
        # a no is not kept: the umbrella is not found now, and found the next time
        ex._autonomous_cache = None
        answers = iter([False, True])
        monkeypatch.setattr(never_ask, "applies", lambda *args: next(answers))
        assert ex._autonomous is False and ex._autonomous is True and ex._autonomous is True
        assert out.umbrella
        await h.rt.stop()

    asyncio.run(main())
