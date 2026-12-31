"""#1348: every step that can start an app gets its own block of 10 ports and its own temp folder
(`MIFAL_PORT_BASE`, `MIFAL_TEST_TMP`): leases, the executor's steps, the baseline run. No sleeps, no real clock."""

from __future__ import annotations

import asyncio
import dataclasses
import socket
from pathlib import Path

import pytest
from engine_stubs import Harness, wait_for

from mifal.config import load_project
from mifal.runtime import port_blocks
from mifal.runtime.baseline import BaselineService
from mifal.runtime.port_blocks import BASE_ENV, BLOCK_SIZE, FIRST_PORT, TMP_ENV, Lease, held, lease, sweep
from mifal.schemas import CheckRunResult


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A home where no port counts as busy (a machine's real ports must not decide a test) and no service runs."""
    monkeypatch.setattr(port_blocks, "port_busy", lambda port: False)
    monkeypatch.setattr(port_blocks, "_service_ports", lambda: {8765})
    h = tmp_path / "home"
    h.mkdir()
    return h


def ports_of(env: dict[str, str]) -> range:
    base = int(env[BASE_ENV])
    return range(base, base + BLOCK_SIZE)


# ---- the lease --------------------------------------------------------------------------------------------------------


def test_two_leases_at_once_get_different_ports_and_folders(home) -> None:
    with lease(home, "a") as a, lease(home, "b") as b:
        assert a.held and b.held
        assert not set(ports_of(a.env)) & set(ports_of(b.env))
        assert a.env[TMP_ENV] != b.env[TMP_ENV]
        assert Path(a.env[TMP_ENV]).is_dir() and Path(b.env[TMP_ENV]).is_dir()
        assert set(a.env) == {BASE_ENV, TMP_ENV}
        assert (int(a.env[BASE_ENV]) - FIRST_PORT) % BLOCK_SIZE == 0


def test_the_block_and_the_folder_are_given_back(home) -> None:
    first = lease(home, "a")
    base, folder = first.env[BASE_ENV], Path(first.env[TMP_ENV])
    (folder / "leftover.txt").write_text("x")
    first.release()
    first.release()  # twice is fine
    assert not folder.exists()
    with lease(home, "b") as again:
        assert again.env[BASE_ENV] == base  # the lowest free block comes first
        assert not (Path(again.env[TMP_ENV]) / "leftover.txt").exists()


def test_a_block_with_a_busy_port_is_skipped(home, monkeypatch) -> None:
    with socket.socket() as taken:  # a real listener on a real port
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        busy = taken.getsockname()[1]
        monkeypatch.undo()  # the fixture's stand-ins: here the real check runs
        monkeypatch.setattr(port_blocks, "FIRST_PORT", busy - 3)  # block 0 holds the busy port
        monkeypatch.setattr(port_blocks, "_service_ports", lambda: {8765})
        with lease(home, "a") as got:
            assert got.held and busy not in ports_of(got.env) and got.index != 0


def test_the_port_of_the_running_service_is_skipped(home, monkeypatch) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(port_blocks, "port_busy", lambda port: False)
    monkeypatch.setenv("MIFAL_PORT", str(FIRST_PORT + 3))  # `mifal serve --port`: inside block 0
    with lease(home, "a") as got:
        assert got.index == 1 and FIRST_PORT + 3 not in ports_of(got.env)
    monkeypatch.setenv("MIFAL_PORT", "x")
    monkeypatch.setattr(port_blocks, "FIRST_PORT", 8765 - 4)  # the installed service's port, 8765
    with lease(home, "b") as got:
        assert got.index == 1 and 8765 not in ports_of(got.env)


def test_no_free_block_gives_an_empty_lease_and_no_variables(home) -> None:
    with lease(home, "a", blocks=2), lease(home, "b", blocks=2):
        none = lease(home, "c", blocks=2)
        assert not none.held and none.env == {}
        none.release()  # nothing to give back
    assert lease(home, "d", blocks=0).env == {}


def test_without_a_home_there_is_no_block() -> None:
    assert lease(None, "a").env == {}


def test_two_repos_of_one_home_never_get_the_same_block(home) -> None:
    # the lock files live in the home, not in a repo
    with lease(home, "repo-a #1 Coder") as a, lease(home, "repo-b #1 Coder") as b:
        assert a.env[BASE_ENV] != b.env[BASE_ENV]
    assert (home / "locks" / port_blocks.LOCKS).is_dir()


def test_a_restart_frees_the_blocks_and_the_sweep_removes_the_folders(home) -> None:
    import os

    dead = lease(home, "died")
    gone_folder = Path(dead.env[TMP_ENV])
    live = lease(home, "alive")
    os.close(dead._fd)  # what the OS does when mifal dies: the lock goes, the folder stays
    dead._fd = None
    assert gone_folder.is_dir()
    removed = sweep(home)
    assert removed == [gone_folder] and not gone_folder.exists()
    assert Path(live.env[TMP_ENV]).is_dir()  # a step that still holds its block keeps its folder
    live.release()
    with lease(home, "next") as again:
        assert again.env[BASE_ENV] == dead.env[BASE_ENV]


def test_a_stray_folder_nobody_holds_is_swept_and_other_folders_are_left(home) -> None:
    stray = home / "tmp" / "port-block-7"
    stray.mkdir(parents=True)
    other = home / "tmp" / "something-else"
    other.mkdir()
    assert sweep(home) == [stray] and other.is_dir()
    assert sweep(None) == []


def test_released_after_success_failure_and_cancel(home) -> None:
    async def main() -> None:
        async with held(home, "ok") as ok:
            ok_base, ok_folder = ok.env[BASE_ENV], Path(ok.env[TMP_ENV])
        assert not ok_folder.exists()

        with pytest.raises(RuntimeError):
            async with held(home, "boom") as bad:
                bad_folder = Path(bad.env[TMP_ENV])
                raise RuntimeError("the tests failed")
        assert not bad_folder.exists()

        started, folders = asyncio.Event(), []

        async def step() -> None:
            async with held(home, "cancelled") as cancelled:
                folders.append(Path(cancelled.env[TMP_ENV]))
                started.set()
                await asyncio.Event().wait()

        task = asyncio.ensure_future(step())
        await started.wait()
        assert folders[0].is_dir()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not folders[0].exists()
        async with held(home, "after") as after:  # all three blocks are free again
            assert after.env[BASE_ENV] == ok_base

    asyncio.run(main())


def test_held_without_a_free_block_runs_the_body_with_an_empty_lease(home, monkeypatch) -> None:
    monkeypatch.setattr(port_blocks, "lease", lambda home, label="": Lease())

    async def main() -> None:
        async with held(home, "x") as got:
            assert got.env == {}

    asyncio.run(main())


# ---- the executor's steps -----------------------------------------------------------------------------------------------


class Seen:
    """What each agent request saw: its variables, whether the folder existed while it ran, and which blocks were held
    at the same moment. Requests of `gate_role` wait until `count` of them run together (a deadline, no sleep)."""

    def __init__(self, gate_role: str, count: int) -> None:
        self.agents: list[tuple[str, str, dict[str, str], bool]] = []
        self.gate_role, self.count = gate_role, count
        self.together = asyncio.Event()
        self.waiting: list[dict[str, str]] = []
        self.live: list[dict[str, str]] = []
        self.clashes: list[dict[str, str]] = []
        self.peak = 0

    def wrap(self, h: Harness) -> None:
        inner = h.agents.run
        seen = self

        async def run(req, on_trace):
            env = {k: v for k, v in req.env.items() if k in (BASE_ENV, TMP_ENV)}
            seen.agents.append((req.role, req.node_name, env, bool(env) and Path(env[TMP_ENV]).is_dir()))
            if env:
                seen.clashes += [env for other in seen.live if other[BASE_ENV] == env[BASE_ENV] or other[TMP_ENV] == env[TMP_ENV]]
                seen.live.append(env)
                seen.peak = max(seen.peak, len(seen.live))
            try:
                if req.role == seen.gate_role:
                    seen.waiting.append(env)
                    if len(seen.waiting) >= seen.count:
                        seen.together.set()
                    await asyncio.wait_for(seen.together.wait(), 60)
                return await inner(req, on_trace)
            finally:
                if env:
                    seen.live.remove(env)

        h.agents.run = run  # type: ignore[method-assign]


def with_home(h: Harness, home: Path) -> None:
    h.project = dataclasses.replace(h.project, home=home)
    h.rt = h.make_runtime()


def test_parallel_reviewers_of_one_run_each_get_their_own_block(tmp_path, home) -> None:
    async def main() -> None:
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        with_home(h, home)
        seen = Seen("reviewer", 2)
        seen.wrap(h)
        n = h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert seen.peak >= 2, "the reviewers did not run at the same time"
        assert seen.clashes == []  # no two steps that overlap share a block or a folder
        steps = [a for a in seen.agents if a[0] in ("coder", "reviewer", "planner")]  # not the sync's background triage
        assert steps and all(env and folder for _, _, env, folder in steps), [(r, n, bool(e)) for r, n, e, _ in seen.agents]
        # every check script has them too, in a folder of the home
        assert h.checks.calls and all(BASE_ENV in c.env and TMP_ENV in c.env for c in h.checks.calls)
        assert all(Path(c.env[TMP_ENV]).parent == home / "tmp" for c in h.checks.calls)
        await h.rt.stop()
        assert list(port_blocks.folders(home)) == []  # everything given back
        with lease(home, "after") as got:
            assert got.env[BASE_ENV] == str(FIRST_PORT)

    asyncio.run(main())


def test_two_runs_at_the_same_time_get_different_blocks(tmp_path, home) -> None:
    async def main() -> None:
        h = Harness(tmp_path, runtime_settings={"max_concurrent": 2},
                    responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        with_home(h, home)
        seen = Seen("coder", 2)
        seen.wrap(h)
        h.issue("First")
        h.issue("Second")
        await h.rt.start()
        await h.run_to_idle()
        coders = [env for role, _, env, _ in seen.agents if role == "coder"][:2]
        assert len(coders) == 2 and seen.together.is_set()
        a, b = coders
        assert not set(ports_of(a)) & set(ports_of(b)) and a[TMP_ENV] != b[TMP_ENV]
        assert seen.clashes == []
        await h.rt.stop()
        assert list(port_blocks.folders(home)) == []

    asyncio.run(main())


def test_no_free_block_starts_the_step_without_the_variables_and_says_so(tmp_path, home, monkeypatch) -> None:
    monkeypatch.setattr(port_blocks, "lease", lambda home, label="": Lease())

    async def main() -> None:
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        with_home(h, home)
        seen = Seen("none", 0)
        seen.wrap(h)
        n = h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"  # not failed
        assert seen.agents and all(env == {} for _, _, env, _ in seen.agents)
        assert all(BASE_ENV not in c.env and TMP_ENV not in c.env for c in h.checks.calls)
        warnings = [e for e in h.events(n) if e["type"] == "warning" and "No free port block" in e["message"]]
        assert any("Coder starts without MIFAL_PORT_BASE" in e["message"] for e in warnings)
        await h.rt.stop()

    asyncio.run(main())


def test_a_cancelled_step_gives_its_block_back(tmp_path, home) -> None:
    async def main() -> None:
        h = Harness(tmp_path, responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        with_home(h, home)
        seen = Seen("coder", 99)  # the Coder waits for a partner that never comes
        seen.wrap(h)
        h.issue("Fix it")
        await h.rt.start()
        await h.rt.sync_now()
        await wait_for(lambda: bool(seen.waiting))
        folder = Path(seen.waiting[0][TMP_ENV])
        assert folder.is_dir()
        await h.rt.stop()  # cancels the running step
        assert not folder.exists() and list(port_blocks.folders(home)) == []

    asyncio.run(main())


# ---- the baseline run -----------------------------------------------------------------------------------------------------


def test_the_baseline_test_run_has_a_block_and_gives_it_back(home) -> None:
    # the baseline service leases around the run itself, after the worktree is set up; a stand-in for the run shows what it was handed
    (home / ".mifal" / "checks").mkdir(parents=True)
    for name in ("run-tests.sh", "lint.sh"):
        (home / ".mifal" / "checks" / name).write_text("#!/bin/sh\n")

    class Probe(BaselineService):
        def __init__(self) -> None:
            self.project = load_project(home, home=home)
            self.ports = type("Ports", (), {"git": object(), "fake": True})()
            self.paths = type("Paths", (), {"root": home})()
            self._ready_sha: str | None = "abc"
            self._install_failed: set[str] = set()
            self.seen: list[tuple[dict[str, str], bool]] = []

        @property
        def worktree(self) -> Path:  # a worktree that is already set up at the sha
            return home

        async def _run_baseline(self, base_sha, check_path, script_hash, env, timeout_s, use_slot):
            self.seen.append((dict(env), use_slot))
            if use_slot:
                assert Path(env[TMP_ENV]).is_dir()
            return CheckRunResult(status="pass", summary="ok", exit_code=0)

    async def main() -> None:
        probe = Probe()
        await probe._compute("abc", "run-tests.sh", "h", {"A": "1"}, 30, True)
        await probe._compute("abc", "lint.sh", "h", {"A": "1"}, 30, False)
        (with_ports, _), (lint, _) = probe.seen
        assert with_ports["A"] == "1" and BASE_ENV in with_ports and TMP_ENV in with_ports
        assert BASE_ENV not in lint  # lint and typecheck start no app
        assert list(port_blocks.folders(home)) == []

    asyncio.run(main())
