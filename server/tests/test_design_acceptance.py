"""Design acceptance (issue #533): a design umbrella does not close when its last sub-ticket does; the flow map is walked
in the app and the shots are compared with the design's first. A fake walker and reviewer stand for the browser and the
model; no real clock."""

from __future__ import annotations

import asyncio
import json
import subprocess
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


def _sh(*args: str, cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def publish_design(h: Harness, files: dict[str, str]) -> None:
    """Commit `docs/design/<REF>/<name>` files to `origin/main` from a second clone: the harness's working copy stays behind."""
    other = h.tmp / "other"
    if not other.exists():
        _sh("git", "clone", "-q", str(h.bare), str(other), cwd=h.tmp)
        _sh("git", "config", "user.email", "t@example.com", cwd=other)
        _sh("git", "config", "user.name", "T", cwd=other)
    _sh("git", "pull", "-q", "origin", "main", cwd=other)
    for name, text in files.items():
        f = other / "docs" / "design" / REF / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    _sh("git", "add", "-A", cwd=other)
    _sh("git", "commit", "-q", "-m", "design", cwd=other)
    _sh("git", "push", "-q", "origin", "main", cwd=other)


WALK_SETTINGS = {"acceptance_command": "fake-app", "acceptance_url": "http://127.0.0.1:59999"}


def make(tmp_path, flows_file: str = "flows_499.json", design: bool = True, walk: bool = True) -> Harness:
    """`walk`: the repo sets an `acceptance_command` and `acceptance_url` (the walk only runs then)."""
    h = Harness(tmp_path, defaults={}, runtime_settings=WALK_SETTINGS if walk else {})
    object.__setattr__(h.project, "home", open_home().root)
    set_features(open_home(), umbrellas=True)
    if design:  # on origin/main only: the working copy does not have it
        publish_design(h, {"flows.json": (DATA / flows_file).read_text()})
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
    async def review(rt, pairs, design, out, max_cost):
        return findings

    return review


def comments(h: Harness, n: int) -> list[str]:
    return [c.body for c in h.gh.get_issue(n).comments]


async def finish(h: Harness, u: int) -> dict:
    # the whole side job, not only its status: "failed" is saved before the fix ticket is linked under the umbrella
    await wait_for(lambda: (da.state(h.rt, u) or {}).get("status") not in (None, da.RUNNING)
                   and (str(h.rt.project.root), u) not in da._ACTIVE)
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


def test_layout_findings_of_the_built_app_are_should_fix_with_size_and_element_and_do_not_block(tmp_path):
    """#1377: `off-center`, `overlap` and `popup-outside` of the walk join the findings after the model's, naming size and element."""
    check = {
        "rule": "off-center", "screen": "Triage list", "state": "default", "size": "iphone-open",
        "element": 'button "Save"', "detail": 'button "Save": the visible text is 20.5 px off the middle of its box',
    }

    async def main():
        h = make(tmp_path)
        plain = walker(set())

        async def with_checks(ctx):
            walk = await plain(ctx)
            walk.checks = [check]
            return walk

        da.WALKER, da.REVIEWER = with_checks, reviewer([da.Finding("nice_to_have", "x", "", "polish")])
        _, u = await last_child_closes(h)
        await wait_for(lambda: h.gh.get_issue(u).state == "closed")  # a layout finding never fails the check
        saved = da.state(h.rt, u)
        assert saved["status"] == da.PASSED
        found = [f for f in saved["findings"] if f["text"].startswith("Layout check")]
        assert len(found) == 1 and found[0]["severity"] == "should_fix" and found[0]["screen"] == "Triage list"
        assert "iphone-open" in found[0]["text"] and 'button "Save"' in found[0]["text"] and "off-center" in found[0]["text"]
        assert saved["findings"].index(found[0]) == 1  # after the model's finding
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


def test_design_ref_on_and_the_flow_map(tmp_path):
    h = make(tmp_path)
    h.git.fetch("main")
    sha = h.git.rev_parse("origin/main")
    assert da.design_ref_on(h.git, sha, 12) == REF
    assert da.design_ref_on(h.git, sha, 13) is None
    assert da.design_ref_on(h.git, sha, 1) is None  # `1-*` does not match `12-*`
    assert not (h.root / "docs" / "design").exists()
    h.git.ensure_detached_worktree(h.tmp / "wt", sha)
    assert [f.id for f in load_map(h.tmp / "wt", REF)] == ["f1", "f2", "f3", "f4"]
    h.git.remove_worktree(h.tmp / "wt")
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

        async def review(rt, pairs, design, out, max_cost):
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
    publish_design(h, {"screenshots/index.json": "[]"})


def test_design_ref_on_accepts_screenshots_without_flows(tmp_path):
    h = make(tmp_path, design=False)
    h.git.fetch("main")
    assert da.design_ref_on(h.git, h.git.rev_parse("origin/main"), 12) is None
    _one_screen_design(h)
    h.git.fetch("main")
    assert da.design_ref_on(h.git, h.git.rev_parse("origin/main"), 12) == REF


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


def test_an_umbrella_with_the_setting_off_says_so_and_a_plain_one_says_nothing():
    found = da.DesignSource("main", "7d0e491d" + "0" * 32, REF)
    lacking = da.DesignSource("main", "7d0e491d" + "0" * 32, None)
    assert da.unchecked_reason(found, "Design: #12\n", False) == "design acceptance is off in the settings"
    assert da.unchecked_reason(found, "Design: #12\n", True) is None
    assert da.unchecked_reason(lacking, "Design: #13\n", True) == (
        "there is no `docs/design/13-*` folder with screenshots or flows on origin/main at 7d0e491d"
    )
    assert "could not read `origin/main` (boom)" in da.unchecked_reason(da.DesignSource("main", None, None, "boom"), "Design: #12\n", True)
    assert da.unchecked_reason(None, "no marker", False) is None


def test_a_design_only_in_the_working_copy_is_not_checked_and_the_comment_names_ref_and_commit(tmp_path):
    async def main():
        h = make(tmp_path, design=False)
        folder = h.root / "docs" / "design" / REF
        folder.mkdir(parents=True)
        (folder / "flows.json").write_text((DATA / "flows_499.json").read_text())
        seen: list = []
        da.WALKER, da.REVIEWER = walker(set(), seen), reviewer([])
        _, u = await last_child_closes(h)
        assert h.gh.get_issue(u).state == "closed" and seen == []
        sha = h.git.rev_parse("origin/main")
        said = [c for c in comments(h, u) if da.NOT_CHECKED_MARKER in c]
        assert len(said) == 1 and f"on origin/main at {sha[:8]}" in said[0]
        await h.rt.stop()

    asyncio.run(main())


def _worktrees(h: Harness) -> list[str]:
    return [l for l in _sh("git", "worktree", "list", "--porcelain", cwd=h.root).splitlines() if l.startswith("worktree ")]


def _recording(h: Harness, paths: list, mode: str):
    """A walker that notes the worktree it runs in, and that it is a clean checkout of origin/main."""
    async def walk(ctx):
        paths.append(ctx.cwd)
        assert ctx.cwd != h.root and ctx.cwd.is_dir()
        assert _sh("git", "rev-parse", "HEAD", cwd=ctx.cwd) == h.git.rev_parse("origin/main")
        assert (ctx.design / "flows.json").is_file() and ctx.design.is_relative_to(ctx.cwd)
        if mode == "error":
            raise RuntimeError("the app fell over")
        return await walker({"f1"} if mode == "fail" else set())(ctx)

    return walk


@pytest.mark.parametrize("mode", ["pass", "fail", "error"])
def test_the_walk_runs_in_a_worktree_at_origin_main_that_is_removed_afterwards(tmp_path, mode):
    async def main():
        h = make(tmp_path)  # the design is on origin/main only; the working copy is behind
        before = (_sh("git", "rev-parse", "HEAD", cwd=h.root), _sh("git", "status", "--porcelain", cwd=h.root))
        paths: list[Path] = []
        da.WALKER, da.REVIEWER = _recording(h, paths, mode), reviewer([])
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == {"pass": da.PASSED, "fail": da.FAILED, "error": da.ERROR}[mode]
        if mode != "error":
            assert st["base"] == "main" and st["sha"] == h.git.rev_parse("origin/main")
        assert paths  # an error is tried again on a later sync: every try's worktree goes
        await wait_for(lambda: not any(p.exists() for p in paths))  # removed once the check is over, not when its verdict is saved
        await wait_for(lambda: all("worktree-" not in w for w in _worktrees(h)))
        assert (_sh("git", "rev-parse", "HEAD", cwd=h.root), _sh("git", "status", "--porcelain", cwd=h.root)) == before
        assert not (h.root / "docs" / "design").exists()
        await h.rt.stop()

    asyncio.run(main())


def test_an_app_shot_pairs_with_a_design_shot_in_either_format(tmp_path):
    from mifal import design_acceptance as acc

    design, out = tmp_path / "design", tmp_path / "out"
    (design / "screenshots").mkdir(parents=True)
    out.mkdir()
    for name in ("a.png", "b.png"):
        (out / name).write_bytes(b"x")
    (design / "screenshots" / "a.webp").write_bytes(b"x")
    (design / "screenshots" / "b.png").write_bytes(b"x")
    walk = type("W", (), {"shots": [{"file": "a.png", "reached": True}, {"file": "b.png", "reached": True}]})()
    pairs = acc._pairs(walk, design, out)
    assert [(s["file"], d.name) for s, _a, d in pairs] == [("a.png", "a.webp"), ("b.png", "b.png")]
    assert acc.design_shot(design, "zzz.png") is None


# -- #1303: a visual review that saw nothing could not run -------------------------------------------------------------


def test_a_visual_review_that_saw_nothing_is_could_not_run_and_never_passed(tmp_path):
    async def main():
        h = make(tmp_path)
        da.WALKER = walker(set())

        async def saw_nothing(rt, pairs, design, out, max_cost):
            raise da.SawNothing("the visual review opened no screenshot of the app or of the design")

        da.REVIEWER = saw_nothing
        _, u = await last_child_closes(h)
        st = await finish(h, u)
        assert st["status"] == da.UNAVAILABLE and "opened no screenshot" in st["note"]
        assert any("could not run" in c for c in comments(h, u))
        assert not any("passed" in c for c in comments(h, u) if da.ACCEPTANCE_MARKER in c)
        await h.rt.stop()

    asyncio.run(main())


def pair_files(tmp_path):
    app, design = tmp_path / "app.png", tmp_path / "design.webp"
    app.write_bytes(b"png")
    design.write_bytes(b"webp")
    return [{"screen": "Triage list", "state": "", "viewport": "360", "theme": "light", "file": "360-light/x.png", "app": app, "design": design}]


def fake_rt(agents):
    return type("Rt", (), {"ports": type("P", (), {"agents": agents})()})()


class OneAgent:
    """An agent that answers with no findings; `reads` are the files it opens first, `supports_images` its capability."""

    def __init__(self, supports_images: bool, reads: list[str]) -> None:
        self.supports_images, self.reads, self.request = supports_images, reads, None

    async def run(self, req, sink):
        from mifal.runtime.ports import AgentResult
        from mifal.runtime.trace import TraceEntry

        self.request = req
        for path in self.reads:
            sink(TraceEntry(seq=1, ts="t", kind="tool_use", tool="Read", input={"file_path": path}))
        return AgentResult(status="ok", structured={"findings": []}, text="")


def test_the_visual_review_gets_both_pictures_attached_and_a_review_that_opened_none_is_refused(tmp_path):
    pairs = pair_files(tmp_path)
    agent = OneAgent(True, [])
    assert asyncio.run(da._agent_reviewer(fake_rt(agent), pairs, tmp_path / "a" / "b" / "design", tmp_path, 1.0)) == []
    assert agent.request.images == [pairs[0]["app"], pairs[0]["design"]]  # attached, so it saw them
    blind = OneAgent(False, [])  # cannot take pictures and read none
    with pytest.raises(da.SawNothing):
        asyncio.run(da._agent_reviewer(fake_rt(blind), pairs, tmp_path / "a" / "b" / "design", tmp_path, 1.0))
    reader = OneAgent(False, [str(pairs[0]["app"])])
    assert asyncio.run(da._agent_reviewer(fake_rt(reader), pairs, tmp_path / "a" / "b" / "design", tmp_path, 1.0)) == []
