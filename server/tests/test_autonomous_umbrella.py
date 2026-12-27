"""Issue #1523: the autonomous umbrella. "Run as one" with a flag, the start, the three checks and the log
(docs/autonomous-umbrella.md). Real git with a bare origin, FakeGitHub, scripted agents; nothing waits on a clock."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from sqlmodel import Session
from test_stacked_runs import make, remote

from mifal import autonomous, features
from mifal.db import IssueRow, TicketOkRow
from mifal.home import open_home
from mifal.profile import save_profile
from mifal.runtime import integration
from mifal.runtime.ports import GhCheck, GitHubError
from mifal.schemas import AutonomousStartRequest, NewTask, RepoProfile, VerifiedCommand
from mifal.workflows import WorkflowStore

GOAL = "Notes can be moved between folders"


def ctx_of(h: Any) -> Any:
    return SimpleNamespace(
        id="test", engine=h.engine, project=h.project, runtime=h.rt, bus=h.bus, workflows=WorkflowStore(h.project),
    )


def profile(h: Any, status: str = "pass", command: str = "pytest") -> None:
    commands = {"test": VerifiedCommand(kind="test", command=command, status=status)} if command else {}  # type: ignore[arg-type]
    save_profile(h.project, RepoProfile(status="verified", commands=commands))  # type: ignore[arg-type]


async def ready(tmp_path, tickets: int = 0, **kw: Any):
    """A paused runtime with `tickets` plain tickets (#1, #2, ...), a verified test command and a green base."""
    h = make(tmp_path, stack=False, **kw)
    nums = [h.issue(f"Work {i + 1}", labels=()) for i in range(tickets)]
    profile(h)
    await h.rt.pause()
    await h.rt.start()
    await h.rt.sync_now()
    return h, nums


def req(tickets: list[int] | None = None, **kw: Any) -> AutonomousStartRequest:
    return AutonomousStartRequest(goal=kw.pop("goal", GOAL), tickets=tickets or [], **kw)


def numbers(h: Any) -> list[int]:
    return sorted(i.number for i in h.gh.list_open_issues())


def log_of(h: Any, umbrella: int) -> list[Any]:
    return autonomous.read_log(h.rt, umbrella)


def test_a_start_with_only_a_goal_gives_an_umbrella_on_a_shared_branch_and_a_contract_ticket(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        out = await autonomous.start(ctx_of(h), req())
        assert out.created and out.tickets == [] and out.limit_usd == 150
        assert out.branch == f"mifal/umbrella-{out.umbrella}"
        st = integration.state(h.engine, out.umbrella)
        assert st["mode"] == "integrated" and st["autonomous"] is True and st["limit_usd"] == 150
        assert st["contract_ticket"] == out.contract_ticket
        assert remote(h, "rev-parse", out.branch)  # the branch is on origin
        assert h.gh.get_issue(out.contract_ticket).title == f"Contract: {GOAL}"
        assert h.rt.index.latest_for_issue(out.contract_ticket) is not None  # queued for the scheduler
        assert integration.target_base(h.engine, out.contract_ticket) == out.branch  # its run starts from the shared branch
        assert [s.number for s in h.gh.list_sub_issues(out.umbrella)] == [out.contract_ticket]
        assert integration.is_autonomous(h.engine, out.umbrella) and integration.is_autonomous(h.engine, out.contract_ticket)
        assert [e.kind for e in log_of(h, out.umbrella)] == ["start"]
        await h.rt.stop()

    asyncio.run(main())


def test_the_given_tickets_wait_for_the_contract_ticket(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a, b]))
        assert out.tickets == [a, b]
        assert {s.number for s in h.gh.list_sub_issues(out.umbrella)} == {a, b, out.contract_ticket}
        for n in (a, b):
            assert [x.number for x in h.gh.list_blocked_by(n)] == [out.contract_ticket]
            with Session(h.engine) as s:
                row = s.get(IssueRow, n)
            assert row.parent == out.umbrella and row.blocked_open == 1
            assert integration.target_base(h.engine, n) == out.branch
        assert h.gh.list_blocked_by(out.contract_ticket) == []
        h.gh.close_issue(out.contract_ticket, None, "completed")  # what the merge of the contract ticket ends in
        await h.rt.sync_now()
        with Session(h.engine) as s:
            assert s.get(IssueRow, a).blocked_open == 0
        await h.rt.stop()

    asyncio.run(main())


def test_a_finished_start_repeated_creates_nothing_and_another_limit_is_refused(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        first = await autonomous.start(ctx_of(h), req([a]))
        before = numbers(h)
        again = await autonomous.start(ctx_of(h), req([a]))
        assert not again.created and (again.umbrella, again.contract_ticket) == (first.umbrella, first.contract_ticket)
        assert numbers(h) == before and [e.kind for e in log_of(h, first.umbrella)] == ["start"]
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req([a], limit_usd=300))
        assert (exc.value.status, exc.value.reason) == (409, "start_differs")
        await h.rt.stop()

    asyncio.run(main())


def test_two_starts_at_once_make_one_umbrella(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        one, two = await asyncio.gather(autonomous.start(ctx_of(h), req()), autonomous.start(ctx_of(h), req()))
        assert one.umbrella == two.umbrella and sorted([one.created, two.created]) == [False, True]
        assert len(numbers(h)) == 2  # the umbrella and the contract ticket
        await h.rt.stop()

    asyncio.run(main())


CRASH_AFTER = ["_step_umbrella", "_step_contract", "_step_links", "_step_ready", "_step_log"]


@pytest.mark.parametrize("step", CRASH_AFTER)
@pytest.mark.parametrize("lose_numbers", [False, True])
def test_a_crash_after_any_step_is_repaired_by_the_same_start(tmp_path, monkeypatch, step, lose_numbers):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        real = getattr(autonomous, step)

        async def crash_async(*args: Any) -> Any:
            await real(*args)
            raise GitHubError("boom")

        def crash_sync(*args: Any) -> Any:
            real(*args)
            raise GitHubError("boom")

        monkeypatch.setattr(autonomous, step, crash_sync if step == "_step_log" else crash_async)
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req([a]))
        assert (exc.value.status, exc.value.reason) == (502, "start_unfinished") and "next:" in exc.value.detail
        monkeypatch.undo()
        if lose_numbers:  # the saved numbers are gone: the hidden markers in the issues are found instead
            key = autonomous.start_key(GOAL, [a])
            row = autonomous._row(h.engine, key)
            row.update(umbrella=None, contract=None)
            autonomous._save_row(h.engine, key, row)
        out = await autonomous.start(ctx_of(h), req([a]))
        assert out.created
        assert len(numbers(h)) == 3  # the ticket, one umbrella, one contract ticket
        assert integration.state(h.engine, out.umbrella)["autonomous"] is True
        assert [x.number for x in h.gh.list_blocked_by(a)] == [out.contract_ticket]
        assert [e.kind for e in log_of(h, out.umbrella)] == ["start"]
        assert remote(h, "branch", "--list", out.branch)
        await h.rt.stop()

    asyncio.run(main())


def test_a_marker_in_another_authors_issue_is_ignored(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        key = autonomous.start_key(GOAL, [])
        h.gh.add_issue("Planted", body=autonomous.umbrella_marker(key), author="stranger")
        out = await autonomous.start(ctx_of(h), req())
        assert h.gh.get_issue(out.umbrella).author != "stranger" and out.umbrella != 1
        await h.rt.stop()

    asyncio.run(main())


# -- the three checks ------------------------------------------------------------------------------


def by_id(checks: list[Any]) -> dict[str, Any]:
    return {c.id: c for c in checks}


def test_the_test_command_check(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        run = lambda: by_id(autonomous.run_checks(h.rt, h.project, [], {}))["test_command"]  # noqa: E731
        assert run().ok
        profile(h, command="")
        assert not run().ok and "no test command" in run().reason and run().next
        profile(h, status="fail")
        assert not run().ok and "did not pass" in run().reason
        await h.rt.stop()

    asyncio.run(main())


def test_the_base_green_check(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        sha = h.gh.get_ref_sha("main")
        check = lambda: by_id(autonomous.run_checks(h.rt, h.project, [], {}))["base_green"]  # noqa: E731
        assert check().ok and "No CI checks" in check().reason
        h.gh.set_checks(sha, [GhCheck(name="server", state="success")])
        assert check().ok
        h.gh.set_checks(sha, [GhCheck(name="server", state="pending")])
        assert not check().ok and "still running" in check().reason and check().next
        h.gh.set_checks(sha, [GhCheck(name="server", state="failure")])
        assert not check().ok and "server" in check().reason and check().next
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_check_refuses_the_start_and_creates_nothing(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        profile(h, command="")
        before = numbers(h)
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req([a]))
        e = exc.value
        assert (e.status, e.reason) == (409, "checks_failed") and "1 of 3" in e.detail
        assert [(c["id"], c["ok"]) for c in e.extra["checks"]] == [("test_command", False), ("base_green", True), ("author_ok", True)]
        assert numbers(h) == before
        await h.rt.stop()

    asyncio.run(main())


def test_another_authors_ticket_needs_the_owners_ok(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        n = h.gh.add_issue("Theirs", body="Please fix.", author="stranger").number
        await h.rt.sync_now()
        c = by_id(autonomous.run_checks(h.rt, h.project, [n], {}))["author_ok"]
        assert not c.ok and c.next and [t.number for t in c.tickets] == [n] and c.tickets[0].author == "stranger"
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req([n]))
        assert exc.value.reason == "checks_failed"
        with Session(h.engine) as s:
            assert s.get(TicketOkRow, n) is None  # reading the facts stored no OK
        assert not by_id(autonomous.run_checks(h.rt, h.project, [n], {str(n): "0000"}))["author_ok"].ok  # an old hash
        sha = c.tickets[0].text_sha
        assert by_id(autonomous.run_checks(h.rt, h.project, [n], {str(n): sha}))["author_ok"].ok
        out = await autonomous.start(ctx_of(h), req([n], ok_texts={str(n): sha}))
        assert out.tickets == [n]
        with Session(h.engine) as s:
            assert s.get(TicketOkRow, n) is not None
        await h.rt.stop()

    asyncio.run(main())


def test_tickets_that_cannot_join_are_refused_with_a_reason_each(tmp_path):
    async def main():
        h, (closed, other, claimed, done) = await ready(tmp_path, 4)
        h.gh.close_issue(closed, None, "completed")
        mine = await autonomous.start(ctx_of(h), req(goal="First one"))
        child = h.gh.add_issue("Child").number
        h.gh.add_sub_issue(mine.umbrella, child)
        await h.rt.sync_now()
        with Session(h.engine) as s:
            for n, wf in ((claimed, "other-board"),):
                row = s.get(IssueRow, n)
                row.workflow_id = wf
                s.add(row)
            s.commit()
        cases = {closed: "closed", mine.umbrella: "umbrella", child: "belongs to umbrella", claimed: "belongs to the board"}
        for n, text in cases.items():
            with pytest.raises(autonomous.StartError) as exc:
                await autonomous.start(ctx_of(h), req([n], goal=f"Goal {n}"))
            (item,) = exc.value.extra["tickets"]
            assert exc.value.reason == "tickets_cannot_join" and item["number"] == n and text in item["reason"], (n, item)
        with pytest.raises(autonomous.StartError) as exc:  # the contract ticket of the first start is running
            await autonomous.start(ctx_of(h), req([mine.contract_ticket], goal="Goal running"))
        assert "is running" in exc.value.extra["tickets"][0]["reason"] or "belongs to umbrella" in exc.value.extra["tickets"][0]["reason"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_refused_new_issue_is_a_502_start_unfinished_and_the_repeat_goes_on(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        h.gh.fail_next("create_issue", GitHubError("GitHub said no"))
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req())
        assert (exc.value.status, exc.value.reason) == (502, "start_unfinished") and "next:" in exc.value.detail
        out = await autonomous.start(ctx_of(h), req())
        assert out.created and len(numbers(h)) == 2
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_with_an_open_pr_cannot_join(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        h.gh.create_pr(f"mifal/issue-{a}", "main", "Work", "body")
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req([a]))
        (item,) = exc.value.extra["tickets"]
        assert exc.value.reason == "tickets_cannot_join" and item["number"] == a and "open PR" in item["reason"]
        assert numbers(h) == [a]
        await h.rt.stop()

    asyncio.run(main())


def test_a_start_whose_umbrella_was_closed_starts_fresh(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)

        async def crash(*args: Any) -> Any:
            raise GitHubError("boom")

        monkeypatch.setattr(autonomous, "_step_contract", crash)
        with pytest.raises(autonomous.StartError):
            await autonomous.start(ctx_of(h), req())
        monkeypatch.undo()
        half = autonomous._row(h.engine, autonomous.start_key(GOAL, []))["umbrella"]
        h.gh.close_issue(half, None, "completed")
        out = await autonomous.start(ctx_of(h), req())
        assert out.created and out.umbrella != half
        await h.rt.stop()

    asyncio.run(main())


def test_the_base_check_reads_the_configured_base_branch(tmp_path, monkeypatch):
    seen: list[Any] = []
    real = autonomous.base_health.read

    def spy(gh: Any, branch: Any = None) -> Any:
        seen.append(branch)
        return real(gh, branch)

    async def main():
        h, _ = await ready(tmp_path)
        monkeypatch.setattr(autonomous, "load_settings", lambda project: SimpleNamespace(base_branch="main"))
        monkeypatch.setattr(autonomous.base_health, "read", spy)
        autonomous.run_checks(h.rt, h.project, [], {})
        assert seen == ["main"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_board_that_is_not_a_dev_board_is_refused_before_anything_is_created(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        ctx = ctx_of(h)
        meta = h.rt.active_workflows()[0]
        h.rt.active_workflows = lambda: [meta.model_copy(update={"type": "net"})]  # type: ignore[method-assign]
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx, req(workflow=meta.id))
        assert exc.value.status == 409 and exc.value.reason == "workflow_not_dev" and "next:" in exc.value.detail
        assert numbers(h) == []
        await h.rt.stop()

    asyncio.run(main())


# -- stop and continue, the flag ---------------------------------------------------------------------


def test_backlog_holds_and_ready_goes_on_with_the_flag_and_the_log_kept(tmp_path):
    from mifal.schemas import MoveIssueRequest

    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a]))
        before = numbers(h)
        await h.rt.move_issue(out.umbrella, MoveIssueRequest(to="backlog", workflow="default", hold_sub_tickets=True))
        assert integration.is_autonomous(h.engine, out.umbrella)
        await h.rt.move_issue(out.umbrella, MoveIssueRequest(to="ready", workflow="default"))
        assert integration.is_autonomous(h.engine, out.umbrella) and numbers(h) == before
        assert [e.kind for e in log_of(h, out.umbrella)] == ["start"]
        await h.rt.stop()

    asyncio.run(main())


def test_is_autonomous_only_for_the_flagged_umbrella_and_its_tickets(tmp_path):
    async def main():
        h, (a, b) = await ready(tmp_path, 2)
        out = await autonomous.start(ctx_of(h), req([a]))
        assert integration.is_autonomous(h.engine, out.umbrella) and integration.is_autonomous(h.engine, a)
        assert not integration.is_autonomous(h.engine, b) and not integration.is_autonomous(h.engine, 999)
        plain = h.gh.add_issue("Plain umbrella").number
        await integration.switch(h.rt, plain, "why")  # a plain "Run as one"
        assert integration.mode_of(h.engine, plain) == "integrated" and not integration.is_autonomous(h.engine, plain)
        integration.switch_back(h.rt, out.umbrella)
        assert not integration.is_autonomous(h.engine, out.umbrella)
        await h.rt.stop()

    asyncio.run(main())


def test_the_log_has_one_writer_and_kinds(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        with pytest.raises(LookupError):
            autonomous.log_event(h.rt, 99, "decided", "no run yet")
        out = await autonomous.start(ctx_of(h), req())
        autonomous.log_event(h.rt, out.umbrella, "estimate", "Ticket costs more: it touches two parts", ticket=out.contract_ticket, usd=12.5)
        with pytest.raises(ValueError):
            autonomous.log_event(h.rt, out.umbrella, "bogus", "x")
        first, second = log_of(h, out.umbrella)
        assert (first.kind, first.usd) == ("start", 150) and first.id
        assert (second.kind, second.ticket, second.usd) == ("estimate", out.contract_ticket, 12.5)
        await h.rt.stop()

    asyncio.run(main())


# -- the routes ----------------------------------------------------------------------------------------


def test_an_agent_gets_403_on_the_start(client):
    r = client.post("/api/repos/test/umbrella/autonomous", json={"goal": GOAL}, headers={"x-mifal-agent": "1"})
    assert (r.status_code, r.json()["reason"]) == (403, "agent_refused")


def test_the_start_is_404_while_the_toggle_is_off(client):
    r = client.post("/api/repos/test/umbrella/autonomous", json={"goal": GOAL})
    assert (r.status_code, r.json()["reason"]) == (404, "feature_off") and "next:" in r.json()["detail"]


def test_a_bad_request_is_422(client):
    features.set_feature(open_home(), "mifal-1522-autonomous-umbrella", "on", by="test")
    assert client.post("/api/repos/test/umbrella/autonomous", json={"goal": "  "}).status_code == 422
    assert client.post("/api/repos/test/umbrella/autonomous", json={"goal": "x", "tickets": [3, 3]}).status_code == 422
    assert client.post("/api/repos/test/umbrella/autonomous", json={"goal": "x", "limit_usd": 0}).status_code == 422


def test_the_log_route_answers_with_the_toggle_off(client):
    r = client.get("/api/repos/test/umbrella/5/log")
    assert r.status_code in (200, 503)
    if r.status_code == 200:
        assert r.json() == {"autonomous": False, "limit_usd": None, "spent_usd": None, "estimates": [], "entries": []}
    assert client.get("/api/repos/nope/umbrella/5/log").status_code == 404


def test_the_toggle_is_declared_and_off_by_default():
    assert any(f.name == "mifal-1522-autonomous-umbrella" and f.ticket == 1523 for f in features.FEATURES)
    assert not features.is_on("mifal-1522-autonomous-umbrella")


# ------------------------------------------------------------------ the page of an autonomous umbrella (#1535)


def drafts() -> list[NewTask]:
    return [
        NewTask(key="a", title="Move a note in the store", body="The store can move a note."),
        NewTask(key="b", title="A Move button", body="The page has a Move button.", blocked_by=["a"]),
    ]


def test_drafts_become_tickets_that_wait_for_the_contract_ticket_and_keep_their_links(tmp_path):
    async def main():
        h, (a,) = await ready(tmp_path, 1)
        out = await autonomous.start(ctx_of(h), req([a], new_tickets=drafts()))
        assert out.tickets[0] == a and len(out.tickets) == 3 and out.run_seq is not None
        first, second = out.tickets[1:]
        assert {s.number for s in h.gh.list_sub_issues(out.umbrella)} == {a, first, second, out.contract_ticket}
        assert {x.number for x in h.gh.list_blocked_by(first)} == {out.contract_ticket}
        assert {x.number for x in h.gh.list_blocked_by(second)} == {out.contract_ticket, first}
        before = numbers(h)
        again = await autonomous.start(ctx_of(h), req([a], new_tickets=[NewTask(key="x", title=d.title, body=d.body, blocked_by=["y"] if d.key == "b" else []) for d in drafts()][:1] + [NewTask(key="y", title="A Move button", body="The page has a Move button.", blocked_by=["x"])]))
        assert not again.created and numbers(h) == before  # the client's own keys are random: they do not make a new start
        await h.rt.stop()

    asyncio.run(main())


def test_the_start_key_of_a_start_without_drafts_is_the_old_one():
    assert autonomous.start_key(GOAL, [3, 1]) == autonomous.start_key(GOAL, [1, 3], [])
    assert autonomous.start_key(GOAL, [1], drafts()) != autonomous.start_key(GOAL, [1])


def test_a_red_check_creates_no_draft(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        profile(h, status="fail")
        before = numbers(h)
        with pytest.raises(autonomous.StartError) as exc:
            await autonomous.start(ctx_of(h), req(new_tickets=drafts()))
        assert exc.value.reason == "checks_failed" and numbers(h) == before
        await h.rt.stop()

    asyncio.run(main())


def test_a_crash_after_the_drafts_is_repaired_by_the_same_start(tmp_path, monkeypatch):
    async def main():
        h, _ = await ready(tmp_path)
        real = autonomous._step_tickets

        async def crash(*args: Any) -> Any:
            await real(*args)
            raise GitHubError("boom")

        monkeypatch.setattr(autonomous, "_step_tickets", crash)
        with pytest.raises(autonomous.StartError):
            await autonomous.start(ctx_of(h), req(new_tickets=drafts()))
        monkeypatch.undo()
        out = await autonomous.start(ctx_of(h), req(new_tickets=drafts()))
        assert len(numbers(h)) == 4 and len(out.tickets) == 2  # two drafts, the umbrella and the contract ticket
        await h.rt.stop()

    asyncio.run(main())


def test_the_checks_route_shows_all_three_and_creates_nothing(tmp_path):
    async def main():
        h, _ = await ready(tmp_path)
        before = numbers(h)
        view = await asyncio.to_thread(autonomous.checks_view, ctx_of(h))
        assert [c.id for c in view.checks] == ["test_command", "base_green", "author_ok"] and view.workflow
        assert numbers(h) == before
        profile(h, status="fail")
        view = await asyncio.to_thread(autonomous.checks_view, ctx_of(h))
        red = [c for c in view.checks if not c.ok]
        assert [c.id for c in red] == ["test_command"] and red[0].next
        await h.rt.stop()

    asyncio.run(main())


def test_the_checks_route_is_404_while_the_toggle_is_off_and_the_drafts_are_checked(client):
    r = client.get("/api/repos/test/umbrella/autonomous/checks")
    assert (r.status_code, r.json()["reason"]) == (404, "feature_off")
    features.set_feature(open_home(), "mifal-1522-autonomous-umbrella", "on", by="test")
    twice = [{"key": "a", "title": "x"}, {"key": "a", "title": "y"}]
    assert client.post("/api/repos/test/umbrella/autonomous", json={"goal": "x", "new_tickets": twice}).status_code == 422
