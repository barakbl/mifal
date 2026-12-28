"""#1480: the safety net's rounds run by themselves (`net_driver`, the engine loop `net`). Fake GitHub, a real git repo with a
bare origin, no agents: the test plays the author who merges a net ticket. Nothing calls `tick`; the loop wakes by itself."""

from __future__ import annotations

import asyncio
import threading

import pytest
from engine_stubs import Harness
from net_driver_repo import approve, make_net_repo, merge_scenario

from mifal import net_reach
from mifal.net_driver import RESULT_MARKER
from mifal.net_loop import NetLoop


def run(coro):
    return asyncio.run(coro)


def state_of(h: Harness, issue: int = 1):
    return NetLoop(h.project, h.gh, None).get(issue)  # type: ignore[arg-type]


async def restart(h: Harness) -> None:
    await h.rt.stop()
    h.rt = h.make_runtime()
    await h.rt.start()


async def merge_all(h: Harness) -> None:
    """Both tickets of the net merge; a sync pass sees the issues close and wakes the loop."""
    await h.rt.sync_now()  # the tickets are known (open) before they close
    for child in state_of(h).children:
        merge_scenario(h, child.issue, child.targets[0].rsplit("/", 1)[1])
    steps = h.rt.net_driver.steps
    for _ in range(3):  # a pass believes a closed issue only after reading it: one per pass
        await h.rt.sync_now()
    await h.rt.net_driver.wait_steps(steps)


def test_the_net_goes_from_the_approval_to_targets_met_by_itself_across_a_restart(tmp_path) -> None:
    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h)
        await h.rt.start()
        try:
            await h.rt.net_driver.wait_steps(0)  # mifal started: round 1
            first = state_of(h)
            assert first.stop.state == "running" and len(first.rounds) == 1 and first.rounds[0].gauges.surface == 0.0
            assert first.gauges.reach == 0.0, "the path outside the tree was left out, and the report was read"
            assert first.gauges.mutation is None and "no line that the tests reach" in first.unavailable["mutation"]
            assert "Next:" in first.unavailable["mutation"]
            assert len(first.children) == 2
            # the tickets were queued by the loop: each has a run waiting
            assert all(h.rt.index.list(str(c.issue)) for c in first.children)
            await restart(h)
            await h.rt.net_driver.wait_steps(0)  # the new server's first step finds the two tickets still open
            mid = state_of(h)
            assert [c.issue for c in mid.children] == [c.issue for c in first.children] and len(mid.rounds) == 1
            assert "being worked on" in mid.next_step
            await merge_all(h)
            done = state_of(h)
            assert done.stop.state == "targets_met" and len(done.rounds) == 2
            g = done.gauges
            assert (g.surface, g.reach, g.mutation) == (100.0, 100.0, 100.0)
            assert done.result_sent
            bodies = [c.body for c in h.gh.get_issue(1).comments]
            assert sum(RESULT_MARKER in b for b in bodies) == 1 and "every target is met" in bodies[-1]
        finally:
            await h.rt.stop()

    run(go())


def test_a_measurement_never_holds_a_lock_the_api_needs(tmp_path, monkeypatch) -> None:
    started, release = threading.Event(), threading.Event()
    real = net_reach.run_reach

    def blocked(*a, **kw):
        started.set()
        assert release.wait(60)
        return real(*a, **kw)

    monkeypatch.setattr(net_reach, "run_reach", blocked)

    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h)
        await h.rt.start()
        try:
            await asyncio.to_thread(started.wait, 60)
            loop = NetLoop(h.project, h.gh, None)  # type: ignore[arg-type]
            live = await asyncio.wait_for(asyncio.to_thread(loop.get, 1), 30)  # the state page: answers while measuring
            assert live.measuring and live.next_step == "Measuring the gauges now."
            paused = await asyncio.wait_for(asyncio.to_thread(loop.pause, 1), 30)  # Pause too
            assert paused.user_paused
            await asyncio.wait_for(asyncio.sleep(0), 30)  # and the event loop is free
        finally:
            release.set()
            await h.rt.stop()
        after = state_of(h)
        assert after.user_paused and not after.rounds and not after.measuring and not after.children, \
            "a round measured while the person paused is thrown away: nothing is recorded or filed"

    run(go())


def test_a_closed_net_stops_and_says_so_once(tmp_path) -> None:
    from mifal.net_service import NetService

    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h)
        await h.rt.start()
        try:
            await h.rt.net_driver.wait_steps(0)
            steps = h.rt.net_driver.steps
            NetService(h.project, h.gh).close(1)
            h.rt.net_driver.kick()
            await h.rt.net_driver.wait_steps(steps)
            s = state_of(h)
            assert s.result_sent and len(s.rounds) == 1
            bodies = [c.body for c in h.gh.get_issue(1).comments]
            assert sum(RESULT_MARKER in b for b in bodies) == 1 and "was closed" in bodies[-1]
            steps = h.rt.net_driver.steps
            h.rt.net_driver.kick()
            await h.rt.net_driver.wait_steps(steps)
            assert sum(RESULT_MARKER in c.body for c in h.gh.get_issue(1).comments) == 1  # not again
        finally:
            await h.rt.stop()

    run(go())


def test_two_repos_measure_at_the_same_time(tmp_path, monkeypatch) -> None:
    both = threading.Barrier(2, timeout=60)  # each repo's measuring waits for the other: one thread for both would never meet
    real = net_reach.run_reach

    def meet(*a, **kw):
        both.wait()
        return real(*a, **kw)

    monkeypatch.setattr(net_reach, "run_reach", meet)

    async def go() -> None:
        a, b = Harness(tmp_path / "a", loops=("net",)), Harness(tmp_path / "b", loops=("net",))
        make_net_repo(a)
        make_net_repo(b)
        await a.rt.start()
        await b.rt.start()
        try:
            await asyncio.gather(a.rt.net_driver.wait_steps(0), b.rt.net_driver.wait_steps(0))
            assert len(state_of(a).rounds) == 1 and len(state_of(b).rounds) == 1
        finally:
            await a.rt.stop()
            await b.rt.stop()

    run(go())


def test_the_loop_leaves_no_thread_behind(tmp_path) -> None:
    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h)
        await h.rt.start()
        await h.rt.net_driver.wait_steps(0)
        await h.rt.stop()
        assert not [t for t in threading.enumerate() if t.name.startswith("mifal-net")]

    run(go())


def _pr_with_scenario(h: Harness, issue: int, files: list[str]) -> tuple[int, str]:
    """A net ticket's PR: a commit with one scenario on its branch (never on main), the PR open with that head."""
    from engine_stubs import sh

    sh("git", "checkout", "-q", "-b", f"mifal/issue-{issue}", cwd=h.root)
    (h.root / "e2e" / "net" / "a.spec.ts").write_text("// @surface:http_route:/a\n", encoding="utf-8")
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", "scenario", cwd=h.root)
    sha = sh("git", "rev-parse", "HEAD", cwd=h.root)
    sh("git", "checkout", "-q", "main", cwd=h.root)
    pr = h.gh.create_pr(f"mifal/issue-{issue}", "main", "A scenario", "")
    h.gh.set_head_sha(pr.number, sha)
    h.gh.set_pr_files(pr.number, files)
    return pr.number, sha


@pytest.mark.parametrize(("command", "passes"), [("true", 3), ("false", 0)])
def test_the_net_writes_the_three_passes_file_for_the_head_it_ran_on(tmp_path, command, passes) -> None:
    from mifal.net_gate import read_passes
    from mifal.net_loop_env import HubLoopEnv

    h = Harness(tmp_path)
    make_net_repo(h, harness_command=command)
    h.gh.add_issue("A scenario", number=5)
    pr, sha = _pr_with_scenario(h, 5, ["e2e/net/a.spec.ts"])
    HubLoopEnv(h.project, h.gh, h.rt, h.engine).record_passes(5, pr)
    assert read_passes(h.project, 5, sha) == passes
    assert read_passes(h.project, 5, "another-head") == 0  # bound to the head it ran on


def test_a_head_whose_scenarios_failed_is_not_run_again_but_a_new_head_is(tmp_path) -> None:
    from mifal.net_gate import read_passes, recorded_passes
    from mifal.net_loop_env import HubLoopEnv
    from mifal.net_tree import TreeError

    h = Harness(tmp_path)
    log = tmp_path / "runs.log"
    make_net_repo(h, harness_command=f"sh -c 'echo run >> {log}; false'")
    h.gh.add_issue("A scenario", number=5)
    pr, sha = _pr_with_scenario(h, 5, ["e2e/net/a.spec.ts"])
    env = HubLoopEnv(h.project, h.gh, h.rt, h.engine)
    assert env.record_passes(5, pr) == (0, sha)
    assert env.record_passes(5, pr) == (0, sha)  # known: the result is returned, nothing runs
    assert log.read_text(encoding="utf-8").count("run") == 1
    assert recorded_passes(h.project, 5, sha) == 0 and recorded_passes(h.project, 5, "another-head") is None
    h.gh.set_head_sha(pr, "b" * 40)  # a push is a new head: it is looked at again (this one is not a commit, so its copy cannot be made)
    with pytest.raises(TreeError):
        env.record_passes(5, pr)
    assert read_passes(h.project, 5, sha) == 0


def test_a_pr_that_touches_more_than_the_net_folder_gets_no_passes_file(tmp_path) -> None:
    from mifal.net_loop_env import HubLoopEnv

    h = Harness(tmp_path)
    make_net_repo(h, harness_command="true")
    h.gh.add_issue("A scenario", number=5)
    pr, _sha = _pr_with_scenario(h, 5, ["e2e/net/a.spec.ts", "app/a/api.py"])
    HubLoopEnv(h.project, h.gh, h.rt, h.engine).record_passes(5, pr)
    assert not (h.project.mifal_dir / "net" / "5.passes").exists()


def test_the_round_writes_the_reach_of_each_scenario(tmp_path) -> None:
    """The reach recipe holds `{scenarios}`: each scenario runs alone and `.mifal/net/reach.json` records what it reaches."""
    import json

    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h, scenario_reach=True)
        h.gh.add_issue("Earlier", number=7)
        merge_scenario(h, 7, "a")
        await h.rt.start()
        try:
            await h.rt.net_driver.wait_steps(0)
            got = json.loads((h.project.mifal_dir / "net" / "reach.json").read_text(encoding="utf-8"))
            assert got == {"a.spec.ts": {"files": ["app/a/api.py"], "surfaces": ["http_route:/a"]}}
        finally:
            await h.rt.stop()

    run(go())


def test_the_harness_ticket_is_queued_by_the_loop_but_not_while_the_net_is_paused(tmp_path) -> None:
    from mifal.net_service import HARNESS_LABEL

    async def go() -> None:
        h = Harness(tmp_path, loops=("net",))
        make_net_repo(h)
        h.gh.add_issue("Safety net harness", labels=(HARNESS_LABEL,), number=8)
        approve(h, harness_issue=8)
        NetLoop(h.project, h.gh, None).pause(1)  # type: ignore[arg-type]
        await h.rt.start()
        try:
            await h.rt.net_driver.wait_steps(0)
            assert not h.rt.index.list("8"), "a paused net starts nothing"
            NetLoop(h.project, h.gh, None).resume(1)  # type: ignore[arg-type]
            steps = h.rt.net_driver.steps
            h.rt.net_driver.kick()
            await h.rt.net_driver.wait_steps(steps)
            assert h.rt.index.list("8"), "the loop queued the harness ticket"
            assert state_of(h).stop.state == "building_harness" and not state_of(h).rounds
        finally:
            await h.rt.stop()

    run(go())
