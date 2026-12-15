"""Design acceptance (issue #533): a design umbrella does not close when its last sub-ticket does; the flow map is walked
in the app and the shots are compared with the design's first. A fake walker and reviewer stand for the browser and the
model; no real clock."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from api_helpers import set_features
from engine_stubs import Harness, limit, wait_for
from pydantic import ValidationError

from mifal import design_acceptance as da
from mifal.api.workflow_routes import _umbrella_body
from mifal.design_flows import flow_title
from mifal.home import open_home
from mifal.runtime.design_wiring import load_map, owned_flow_ids
from mifal.schemas import AcceptDesignRequest

DATA = Path(__file__).parent / "data"
REF = "12-saved-filters"


@pytest.fixture(autouse=True)
def _hooks():
    old = (da.WALKER, da.REVIEWER, da.WAIT_FOR)
    yield
    da.WALKER, da.REVIEWER, da.WAIT_FOR = old
    da._ACTIVE.clear()


def make(tmp_path, flows_file: str = "flows_499.json", design: bool = True) -> Harness:
    h = Harness(tmp_path, defaults={})
    object.__setattr__(h.project, "home", open_home().root)
    set_features(open_home(), umbrellas=True)
    if design:
        folder = h.root / "docs" / "design" / REF
        folder.mkdir(parents=True)
        (folder / "flows.json").write_text((DATA / flows_file).read_text())
    return h


def umbrella(h: Harness, children: list[int], design: bool = True) -> int:
    body = _umbrella_body([(n, f"Task {n}") for n in children], [12] if design else None)
    return h.gh.add_issue("Design: saved filters", body=body, labels=("mifal:wf:default",)).number


def walker(broken: set[str], seen: list | None = None):
    async def walk(ctx):
        if seen is not None:
            seen.append(ctx)
        return da.Walk(
            flows=[da.FlowResult(f.id, flow_title(f), f.id not in broken, "" if f.id not in broken else "the `to` screen was not reached")
                   for f in ctx.flows],
            shots=[{"screen": "Triage list", "state": "default", "viewport": "360", "theme": "light", "file": "360-light/x.png", "reached": True}],
        )

    return walk


def reviewer(findings: list[da.Finding]):
    async def review(rt, walk, design, out, max_cost):
        return findings

    return review


def comments(h: Harness, n: int) -> list[str]:
    return [c.body for c in h.gh.get_issue(n).comments]


async def finish(h: Harness, u: int) -> dict:
    await wait_for(lambda: (da.state(h.rt, u) or {}).get("status") not in (None, da.RUNNING))
    return da.state(h.rt, u)


async def last_child_closes(h: Harness):
    a = h.issue("a", labels=())
    u = umbrella(h, [a])
    await h.rt.start()
    await h.rt.sync_now()
    h.gh.close_issue(a)
    await h.rt.sync_now()
    return a, u


def test_the_last_child_starts_the_acceptance_run_and_does_not_close(tmp_path):
    async def main():
        h = make(tmp_path)
        gate = asyncio.Event()

        async def slow(ctx):
            await gate.wait()
            return await walker(set())(ctx)

        da.WALKER, da.REVIEWER = slow, reviewer([])
        _, u = await last_child_closes(h)
        assert h.gh.get_issue(u).state == "open"
        assert da.state(h.rt, u)["status"] == da.RUNNING
        await h.rt.sync_now()  # a second pass starts no second run
        assert h.gh.get_issue(u).state == "open"
        gate.set()
        await finish(h, u)
        await h.rt.stop()

    asyncio.run(main())


def test_a_missing_transition_gives_one_fix_ticket_and_the_umbrella_stays_open(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER, da.REVIEWER = walker({"f1"}), reviewer([])
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.FAILED
        fix = st["fix_ticket"]
        issue = h.gh.get_issue(fix)
        assert "Triage list · row → Ticket detail" in issue.body and "mifal:wf:default" in issue.labels
        assert issue.body.startswith(f"<!-- mifal:design {REF} -->") and owned_flow_ids(issue.body) == ["f1"]
        assert fix in {s.number for s in h.gh.list_sub_issues(u)}
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"
        assert sum(1 for i in h.gh._state.issues if i.title == f"Fix design acceptance of #{u}") == 1
        await h.rt.stop()

    asyncio.run(main())


def test_after_the_fix_ticket_closes_the_rerun_passes_and_the_umbrella_closes_with_the_comment(tmp_path):
    async def main():
        h = make(tmp_path)
        seen: list = []
        da.WALKER, da.REVIEWER = walker({"f1"}, seen), reviewer([])
        _, u = await last_child_closes(h)
        fix = (await finish(h, u))["fix_ticket"]
        da.WALKER = walker(set(), seen)
        da.REVIEWER = reviewer([da.Finding("should_fix", "Triage list", "default", "spacing"), da.Finding("nice_to_have", "x", "", "icon")])
        h.gh.close_issue(fix)
        await h.rt.sync_now()
        await wait_for(lambda: (da.state(h.rt, u) or {}).get("status") == da.PASSED)
        assert da.state(h.rt, u)["round"] == 2
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        mine = [c for c in comments(h, u) if da.ACCEPTANCE_MARKER in c and "passed" in c]
        assert len(mine) == 1 and ".mifal/runtime/acceptance/" in mine[0] and "should_fix" in mine[0]
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocking_visual_finding_fails_although_every_flow_is_reached(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER = walker(set())
        da.REVIEWER = reviewer([da.Finding("blocking", "Triage list", "default", "the queue button is missing", "360-light/x.png", "screenshots/360-light/x.png")])
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.FAILED
        body = h.gh.get_issue(st["fix_ticket"]).body
        assert "the queue button is missing" in body and "app:" in body and "design:" in body
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_all_flows_reached_and_nothing_blocking_closes_the_umbrella_with_the_comment(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER, da.REVIEWER = walker(set()), reviewer([da.Finding("nice_to_have", "x", "", "polish")])
        _, u = await last_child_closes(h)
        await wait_for(lambda: h.gh.get_issue(u).state == "closed")
        assert da.state(h.rt, u)["status"] == da.PASSED
        text = next(c for c in comments(h, u) if da.ACCEPTANCE_MARKER in c)
        assert "All 4 transition(s)" in text and "Screenshots (files on the machine" in text
        assert any("Design acceptance:** passed" in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


def test_accept_as_is_needs_a_reason_and_closes_the_umbrella(tmp_path):
    async def main():
        h = make(tmp_path)
        gate = asyncio.Event()

        async def slow(ctx):
            await gate.wait()
            return await walker(set())(ctx)

        da.WALKER, da.REVIEWER = slow, reviewer([])
        _, u = await last_child_closes(h)
        with pytest.raises(ValidationError):
            AcceptDesignRequest(reason="  ")
        with pytest.raises(ValueError):
            await da.accept_as_is(h.rt, h.gh, u, "")
        await h.rt.accept_design(u, AcceptDesignRequest(reason="the wizard moves to a later ticket"))
        assert h.gh.get_issue(u).state == "closed"
        assert any("accepted as it is" in c and "the wizard moves" in c for c in comments(h, u))
        assert da.state(h.rt, u)["status"] == da.ACCEPTED
        gate.set()
        await h.rt.stop()

    asyncio.run(main())


def test_a_walk_that_times_out_leaves_the_umbrella_open_in_error(tmp_path):
    async def main():
        h = make(tmp_path)

        async def never(ctx):
            await asyncio.Event().wait()

        async def timed_out(coro, timeout):  # the fake clock: the limit is over at once
            coro.close()
            raise asyncio.TimeoutError

        da.WALKER, da.WAIT_FOR = never, timed_out
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.ERROR and "took longer" in st["error"] and st["errors"] >= 1  # the sync loop retries it up to MAX_ERRORS times
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_an_unavailable_check_lets_the_umbrella_close_with_a_note(tmp_path):
    async def main():
        h = make(tmp_path)

        async def none(ctx):
            return da.Walk(status="unavailable", note="no `acceptance_command` is set")

        da.WALKER = none
        _, u = await last_child_closes(h)
        await wait_for(lambda: h.gh.get_issue(u).state == "closed")
        assert any("could not run" in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


def test_a_plain_umbrella_still_closes_at_once(tmp_path):
    async def main():
        h = make(tmp_path, design=False)
        _, u = await last_child_closes(h)
        assert h.gh.get_issue(u).state == "closed" and da.state(h.rt, u) is None
        await h.rt.stop()

    asyncio.run(main())


def test_replay_of_499_names_the_row_and_the_two_queue_buttons(tmp_path):
    async def main():
        h = make(tmp_path)
        # the app before the triage list fix: the row and both queue buttons lead nowhere
        da.WALKER, da.REVIEWER = walker({"f1", "f2", "f3"}), reviewer([])
        _, u = await last_child_closes(h)
        body = h.gh.get_issue((await finish(h, u))["fix_ticket"]).body
        assert "Triage list · row → Ticket detail" in body
        assert "Triage list · Triage all one by one → Ticket detail (queue)" in body
        assert "Triage list · Triage selected → Ticket detail (queue)" in body
        assert "Back" not in body
        await h.rt.stop()

    asyncio.run(main())


def test_design_ref_of_and_the_flow_map(tmp_path):
    h = make(tmp_path)
    assert da.design_ref_of(h.rt, "Design: #12\n\n## Tasks") == REF
    assert da.design_ref_of(h.rt, "Design: #13\n") is None
    assert da.design_ref_of(h.rt, "no design here") is None
    assert [f.id for f in load_map(h.root, REF)] == ["f1", "f2", "f3", "f4"]
    body = da.fix_body(h.rt, 5, REF, [da.FlowResult("f1", "T", False, "gone")], [], h.root, h.root)
    assert "<!-- mifal:flow f1 -->" in body and "(gone)" in body and json.loads(json.dumps(body)) == body


def test_a_failure_after_the_fix_ticket_is_made_does_not_make_a_second_one(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER, da.REVIEWER = walker({"f1"}), reviewer([])
        real = h.gh.add_sub_issue
        calls: list[int] = []

        def flaky(parent, child):
            if h.gh.get_issue(child).title.startswith("Fix design") and not calls:
                calls.append(child)
                raise RuntimeError("GitHub is down")
            return real(parent, child)

        h.gh.add_sub_issue = flaky
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.FAILED and calls
        await h.rt.sync_now()  # decide links the loose ticket
        await wait_for(lambda: da.state(h.rt, u)["linked"] is True)
        assert st["fix_ticket"] in {s.number for s in h.gh.list_sub_issues(u)}
        assert sum(1 for i in h.gh._state.issues if i.title == f"Fix design acceptance of #{u}") == 1
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_a_verdict_is_for_the_sub_tickets_it_was_made_for(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER, da.REVIEWER = walker(set()), reviewer([])
        a, u = await last_child_closes(h)
        await wait_for(lambda: h.gh.get_issue(u).state == "closed")
        assert da.state(h.rt, u)["status"] == da.PASSED
        b = h.issue("b", labels=())
        h.gh.add_sub_issue(u, b)  # a later child: the old verdict does not cover it
        h.gh.reopen_issue(u) if hasattr(h.gh, "reopen_issue") else None
        h.gh.close_issue(b)
        umb = h.gh.get_issue(u)
        assert await da.decide(h.rt, h.gh, umb, h.gh.list_sub_issues(u)) is False
        assert da.state(h.rt, u)["status"] == da.RUNNING
        await finish(h, u)
        await h.rt.stop()

    asyncio.run(main())


def test_the_last_error_is_commented_once_and_the_umbrella_stays_open(tmp_path):
    async def main():
        h = make(tmp_path)

        async def boom(ctx):
            raise RuntimeError("the app crashed")

        da.WALKER = boom
        _, u = await last_child_closes(h)
        # A retry starts only when a sync reaches decide(), and decide() skips while a run is in flight:
        # drive the syncs ourselves instead of relying on the background loop.
        loop = asyncio.get_running_loop()
        end = loop.time() + limit(30)
        while not ((da.state(h.rt, u) or {}).get("errors", 0) >= da.MAX_ERRORS and not da._ACTIVE):
            if loop.time() >= end:
                raise TimeoutError("the design acceptance did not reach its last error")
            await h.rt.sync_now()
            await asyncio.sleep(0.005)
        await wait_for(lambda: any("not tried again" in c for c in comments(h, u)))
        for _ in range(3):
            await h.rt.sync_now()
        mine = [c for c in comments(h, u) if "not tried again" in c]
        assert len(mine) == 1 and "the app crashed" in mine[0] and "mifal issue accept-design" in mine[0]
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_a_missing_chromium_keeps_the_umbrella_open_and_says_how_to_accept(tmp_path):
    async def main():
        h = make(tmp_path)

        async def nobrowser(ctx):
            raise da.ChromiumMissing("no chromium")

        da.WALKER = nobrowser
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.BLOCKED
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"
        assert any("needs Chromium" in c and "accept-design" in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


def test_the_walker_kills_an_app_that_ignores_sigterm(tmp_path, monkeypatch):
    import os
    import time

    pid_file = tmp_path / "app.pid"

    def up(url, deadline_s):  # the app has started when it wrote its pid (polled with a deadline)
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if pid_file.is_file() and pid_file.read_text().strip():
                return True
            time.sleep(0.05)
        return False

    async def walked(ctx):
        return da.Walk(status="ok")

    monkeypatch.setattr(da, "_wait_up", up)
    monkeypatch.setattr(da, "_walk_app", walked)
    monkeypatch.setattr(da, "TEARDOWN_GRACE_S", 0.2)
    ctx = da.Ctx([], [], tmp_path, tmp_path, f"echo $$ > {pid_file}; trap '' TERM; sleep 60", "http://127.0.0.1:1", tmp_path)

    async def main():
        await da._playwright_walker(ctx)

    asyncio.run(main())
    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # the shell was killed and reaped by the walker

    # The orphaned `sleep` is killed too, but stays a zombie (still in the group) until init reaps it,
    # which can take a moment: poll with a deadline.
    end = time.monotonic() + 10
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            break  # the whole group is gone, `sleep` included
        if time.monotonic() >= end:
            pytest.fail("the app's process group is still alive")
        time.sleep(0.05)


def test_an_accept_as_is_made_during_the_check_is_not_overwritten_and_opens_no_ticket(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER = walker({"f1"})
        accepted = []

        async def review(rt, walk, design, out, max_cost):
            if not accepted:  # the owner accepts as is while the check reviews
                accepted.append(1)
                await da.accept_as_is(rt, h.gh, _u[0], "the owner takes it")
            return []

        da.REVIEWER = review
        a = h.issue("a", labels=())
        _u = [umbrella(h, [a])]
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(a)
        await h.rt.sync_now()
        await wait_for(lambda: bool(accepted) and da._ACTIVE == set())
        u = _u[0]
        assert da.state(h.rt, u)["status"] == da.ACCEPTED
        assert not any(i.title == f"Fix design acceptance of #{u}" for i in h.gh._state.issues)
        assert not any("failed" in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


def _one_screen_design(h: Harness) -> None:
    folder = h.root / "docs" / "design" / REF
    folder.mkdir(parents=True)
    (folder / "screenshots").mkdir()
    (folder / "screenshots" / "index.json").write_text("[]")


def test_design_ref_of_accepts_screenshots_without_flows(tmp_path):
    h = make(tmp_path, design=False)
    assert da.design_ref_of(h.rt, "Design: #12\n") is None
    _one_screen_design(h)
    assert da.design_ref_of(h.rt, "Design: #12\n") == REF
    assert load_map(h.root, REF) == []


def test_a_design_without_flows_is_checked_on_its_screenshots_only(tmp_path):
    async def main():
        h = make(tmp_path, design=False)
        _one_screen_design(h)
        seen: list = []
        da.WALKER, da.REVIEWER = walker(set(), seen), reviewer([])
        _, u = await last_child_closes(h)
        await wait_for(lambda: h.gh.get_issue(u).state == "closed")
        assert [ctx.flows for ctx in seen] == [[]]
        assert da.state(h.rt, u)["status"] == da.PASSED
        text = next(c for c in comments(h, u) if da.ACCEPTANCE_MARKER in c)
        assert "No flow map: only the 1 screenshot(s)" in text
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_that_is_not_checked_says_why_once_and_closes(tmp_path):
    async def main():
        h = make(tmp_path, design=False)
        _, u = await last_child_closes(h)
        assert h.gh.get_issue(u).state == "closed"
        said = [c for c in comments(h, u) if da.NOT_CHECKED_MARKER in c]
        assert len(said) == 1 and "no `docs/design/12-*` folder" in said[0]
        await h.rt.sync_now()
        assert len([c for c in comments(h, u) if da.NOT_CHECKED_MARKER in c]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_with_the_setting_off_says_so_and_a_plain_one_says_nothing(tmp_path):
    h = make(tmp_path)
    assert da.unchecked_reason(h.rt, "Design: #12\n", False) == "design acceptance is off in the settings"
    assert da.unchecked_reason(h.rt, "Design: #12\n", True) is None
    assert da.unchecked_reason(h.rt, "Design: #13\n", True) is not None
    assert da.unchecked_reason(h.rt, "no marker", False) is None
