"""What a step leaves running is stopped when it ends, and the run says so (#487). The process table is a fake one: no
real process is started here (the real ones are in test_leftovers.py)."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness, slow, wait_for

from mifal.runtime import leftovers
from mifal.runtime.leftovers import Proc


def run(coro):
    return asyncio.run(coro)


class Table:
    """A fake machine: `stop` removes what it is given and records it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, procs: list[Proc]) -> None:
        self.procs = procs
        self.stopped: list[int] = []
        monkeypatch.setattr(leftovers, "list_processes", lambda: list(self.procs))
        monkeypatch.setattr(leftovers, "stop", self._stop)

    def _stop(self, procs, grace_s: float = 0.0, **_kw):
        procs = list(procs)
        ids = {p.pid for p in procs}
        self.stopped += sorted(ids)
        self.procs = [p for p in self.procs if p.pid not in ids]
        return procs


def burners(h: Harness, n: int, step: str = "04-coder", count: int = 6) -> list[Proc]:
    root = str(h.project.root)
    return [Proc(9000 + i, 1, f"{n}/1", step, root, 90.0, 60, "while :; do :; done") for i in range(count)]


def warnings(h: Harness, n: int) -> list[dict]:
    return [e for e in h.events(n) if e["type"] == "warning" and "left running" in e["message"]]


def test_a_succeeded_step_stops_what_it_left_and_says_so(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        other = Proc(1234, 1, f"{n}/1", "99-nothing", str(h.project.root), 0.0, 1, "another step's process")
        await h.rt.start()
        table = Table(monkeypatch, burners(h, n) + [other])  # after the start: it stops what the last server left
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        found = warnings(h, n)
        assert found and found[0]["message"] == "Stopped 6 processes the Coder left running: `while :; do :; done` ×6"
        assert found[0]["data"]["step"] == "04-coder" and sorted(found[0]["data"]["pids"]) == [9000 + i for i in range(6)]
        assert 1234 not in table.stopped[:6]  # not a process of the step that ended
        await h.rt.stop()

    run(main())


def test_a_failed_step_stops_what_it_left(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "Coder"}, "error": "boom"}])
        n = h.issue()
        await h.rt.start()
        table = Table(monkeypatch, burners(h, n))
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        assert len(table.stopped) == 6 and not table.procs
        assert len(warnings(h, n)) == 1
        await h.rt.stop()

    run(main())


def test_a_cancelled_step_stops_what_it_left(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 30)])
        n = h.issue()
        await h.rt.start()
        table = Table(monkeypatch, burners(h, n))
        await h.rt.sync_now()
        await wait_for(lambda: any(s.node_name == "Coder" and s.status == "running" for s in h.record(n).steps))
        await h.rt.cancel_issue(n)
        assert h.record(n).status == "cancelled"
        assert len(table.stopped) == 6 and not table.procs
        assert len(warnings(h, n)) == 1
        await h.rt.stop()

    run(main())


def test_nothing_is_logged_when_nothing_was_left(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        Table(monkeypatch, [])
        await h.rt.start()
        await h.run_to_idle()
        assert warnings(h, n) == []
        await h.rt.stop()

    run(main())


def test_the_agent_gets_the_run_step_and_root_markers(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        seen: list[dict[str, str]] = []
        real = h.agents.run

        async def spy(req, sink):
            if req.role == "coder":
                seen.append(dict(req.env))
            return await real(req, sink)

        h.agents.run = spy  # type: ignore[method-assign]
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.stop()
        assert seen and seen[0]["MIFAL_RUN"] == f"{n}/1" and seen[0]["MIFAL_STEP"] == "04-coder"
        assert seen[0]["MIFAL_ROOT"] == str(h.project.root)

    run(main())


def test_the_runtime_start_stops_what_the_last_server_left(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        foreign = [Proc(7777, 1, f"{n}/1", "04-coder", "/some/other/repo", 90.0, 60, "other repo")]
        table = Table(monkeypatch, burners(h, n, count=2) + foreign)
        h.paths.events(str(n), 1).parent.mkdir(parents=True, exist_ok=True)
        await h.rt.start()
        assert table.stopped == [9000, 9001]
        assert [p.pid for p in table.procs] == [7777]
        assert "left running" in h.events(n, 1)[-1]["message"]
        await h.rt.stop()

    run(main())


def test_the_watcher_tick_logs_a_runaway_once(tmp_path, monkeypatch):
    class Step:
        id, status = "04-coder", "running"

    class Record:
        seq = 1
        steps = [Step()]

        def __init__(self, ticket: str) -> None:
            self.ticket = ticket

    class Executor:
        def __init__(self, ticket: str) -> None:
            self.record = Record(ticket)

    async def main():
        h = Harness(tmp_path)
        n = h.issue()  # no `start()`: the loops would tick by the real clock too
        monkeypatch.setattr(h.rt, "_executors", {(str(n), 1): Executor(str(n))})
        Table(monkeypatch, burners(h, n, count=1))
        h.paths.events(str(n), 1).parent.mkdir(parents=True, exist_ok=True)
        await h.rt._leftover_tick(0.0)
        assert h.rt.leftover_watcher.flagged() == []
        await h.rt._leftover_tick(leftovers.RUNAWAY_MIN_S)
        await h.rt._leftover_tick(leftovers.RUNAWAY_MIN_S + 30)
        assert [r.pid for r in h.rt.leftover_watcher.flagged()] == [9000]
        runaway = [e for e in h.events(n, 1) if e["type"] == "warning" and "runs on its own" in e["message"]]
        assert len(runaway) == 1 and "pid 9000" in runaway[0]["message"] and "while :; do :; done" in runaway[0]["message"]

    run(main())


def test_the_runaway_warning_says_the_board_manager_will_stop_it_only_at_level_auto(tmp_path, monkeypatch):
    from mifal.schemas.settings import ManagerSettings, RepoSettings
    from mifal.settings import save_repo_settings

    class Step:
        id, status = "04-coder", "running"

    class Record:
        seq = 1
        steps = [Step()]

        def __init__(self, ticket: str) -> None:
            self.ticket = ticket

    class Executor:
        def __init__(self, ticket: str) -> None:
            self.record = Record(ticket)

    async def main(level):
        h = Harness(tmp_path / level)
        n = h.issue()
        save_repo_settings(h.rt.project, RepoSettings(manager=ManagerSettings(enabled=True, levels={"stop_processes": level})))
        monkeypatch.setattr(h.rt, "_executors", {(str(n), 1): Executor(str(n))})
        Table(monkeypatch, burners(h, n, count=1))
        h.paths.events(str(n), 1).parent.mkdir(parents=True, exist_ok=True)
        await h.rt._leftover_tick(0.0)
        await h.rt._leftover_tick(leftovers.RUNAWAY_MIN_S)
        await h.rt._leftover_tick(leftovers.RUNAWAY_MIN_S + 30)
        return [e["message"] for e in h.events(n, 1) if e["type"] == "warning" and "runs on its own" in e["message"]]

    assert run(main("auto"))[0].endswith("The board manager will stop it.")
    assert "board manager" not in run(main("suggest"))[0]


# ---- marked programs that nobody owns any more (#1482): real processes ----------------------------------------------

import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

SLEEP = "import time; time.sleep(1000)"


def _poll(check, what: str, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.02)  # flaky-ok: polling with a deadline
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture
def real_machine(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)
    monkeypatch.setattr(leftovers, "read_table", lambda: leftovers._table(str(os.getuid())))
    spawned: list[subprocess.Popen] = []
    yield spawned
    for p in spawned:
        p.kill()
        p.wait()


def _spawn(spawned: list[subprocess.Popen], env: dict[str, str]) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-c", SLEEP], env={**os.environ, **env})
    spawned.append(p)
    return p


def _seen(pid: int) -> bool:
    return any(p.pid == pid for p in leftovers.read_processes())


def _dead_owner_mark(h: Harness) -> str:
    """The mark of a program whose owner (a mifal that was restarted) is gone."""
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    home = h.project.home or leftovers.home_path()
    return f"{gone.pid}:{leftovers._read_starts([os.getpid()])[os.getpid()] - 100}:{leftovers.path_id(home)}:{leftovers.path_id(h.project.root)}"


def test_a_restart_stops_a_marked_program_and_leaves_the_others(tmp_path, real_machine):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        root = str(h.project.root)
        env = {"MIFAL_RUN": f"{n}/1", "MIFAL_STEP": "05-ui-review", "MIFAL_ROOT": root, "MIFAL_MARK": _dead_owner_mark(h)}
        left = _spawn(real_machine, env)
        plain = _spawn(real_machine, {})  # no mark: a person's own program
        elsewhere = _spawn(real_machine, {**env, "MIFAL_MARK": env["MIFAL_MARK"].rsplit(":", 2)[0] + ":" + leftovers.path_id("/another/home") + ":" + leftovers.path_id(root)})
        _poll(lambda: _seen(left.pid) and _seen(elsewhere.pid), "the marked programs to show up")
        h.paths.events(str(n), 1).parent.mkdir(parents=True, exist_ok=True)
        await h.rt.start()  # "restarts mifal"
        _poll(lambda: left.poll() is not None, "the leftover to be stopped")
        assert plain.poll() is None and elsewhere.poll() is None  # not marked / another mifal home
        assert any("left running by 05-ui-review" in e["message"] for e in h.events(n, 1))
        await h.rt.stop()

    run(main())


def test_a_program_of_a_running_step_stays_and_one_of_an_ended_step_goes(tmp_path, real_machine):
    class Step:
        def __init__(self, id: str, status: str) -> None:
            self.id, self.status = id, status

    class Record:
        seq = 1

        def __init__(self, ticket: str) -> None:
            self.ticket, self.steps = ticket, [Step("04-coder", "running"), Step("03-planner", "succeeded")]

    class Executor:
        def __init__(self, ticket: str) -> None:
            self.record = Record(ticket)

    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        h.rt._executors = {(str(n), 1): Executor(str(n))}  # no `start()`: the loops would run by the real clock too
        home, root = h.project.home, h.project.root
        running = _spawn(real_machine, leftovers.marker_env(str(n), 1, "04-coder", root, home))  # owner: this process
        ended = _spawn(real_machine, leftovers.marker_env(str(n), 1, "03-planner", root, home))
        _poll(lambda: _seen(running.pid) and _seen(ended.pid), "the programs to show up")
        h.paths.run_dir(str(n), 1).mkdir(parents=True, exist_ok=True)
        await h.rt._reap_leftovers("test")
        _poll(lambda: ended.poll() is not None, "the program of the ended step to be stopped")
        assert running.poll() is None
        warn = [e for e in h.events(n, 1) if e["type"] == "warning" and "left running by 03-planner" in e["message"]]
        assert len(warn) == 1 and "old" in warn[0]["message"] and "MB" in warn[0]["message"]
        h.rt._executors = {}

    run(main())


def test_the_programs_of_a_run_that_is_gone_are_stopped_without_making_its_folder(tmp_path, real_machine):
    async def main():
        h = Harness(tmp_path)
        env = {"MIFAL_RUN": "99999/1", "MIFAL_STEP": "04-coder", "MIFAL_ROOT": str(h.project.root), "MIFAL_MARK": _dead_owner_mark(h)}
        left = _spawn(real_machine, env)
        _poll(lambda: _seen(left.pid), "the program to show up")
        await h.rt._reap_leftovers("test")
        _poll(lambda: left.poll() is not None, "the program to be stopped")
        assert not h.paths.run_dir("99999", 1).exists()  # `append_event` would have made it

    run(main())


def test_the_hourly_look_runs_the_sweep(tmp_path, monkeypatch):
    from mifal.runtime import engine as engine_mod

    async def main():
        h = Harness(tmp_path)
        h.issue()
        looked = asyncio.Event()

        async def reap(what: str) -> None:
            assert "hourly" in what
            looked.set()

        monkeypatch.setattr(engine_mod, "LEFTOVER_SWEEP_S", 0.0)
        monkeypatch.setattr(engine_mod, "LEFTOVER_POLL_S", 0.001)
        monkeypatch.setattr(h.rt, "_reap_leftovers", reap)
        task = asyncio.ensure_future(h.rt._leftover_loop())
        try:
            await asyncio.wait_for(looked.wait(), 30)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(main())


def test_a_check_step_is_reaped_like_an_agent_step(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        root = str(h.project.root)
        stopped: list[int] = []

        def listing():
            return [
                Proc(8000 + i, 1, f"{n}/1", s.id, root, 0.0, 60, "vite dev")
                for i, s in enumerate(h.record(n).steps) if s.node_type == "check" and 8000 + i not in stopped
            ]

        def fake_stop(procs, grace_s=0.0, **_kw):
            procs = list(procs)
            stopped.extend(p.pid for p in procs)
            return procs

        monkeypatch.setattr(leftovers, "list_processes", listing)
        monkeypatch.setattr(leftovers, "stop", fake_stop)
        await h.rt.start()
        await h.run_to_idle()
        assert stopped, "a check step left a program running and nothing stopped it"
        assert any(e["type"] == "warning" and "left running" in e["message"] for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_step_that_ends_removes_the_temp_folders_its_programs_named(tmp_path, monkeypatch):
    """#1482: the programs a step left go, and the `mifal-*` folders in their command lines go with them (not a repo)."""
    from mifal import doctor
    from mifal.runtime import temp_folders

    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        root = str(h.project.root)
        scratch = tmp_path / "mifal-design-check-abc"
        scratch.mkdir()
        (scratch / "e2e.txt").write_text("x")
        removed: list[list[str]] = []
        left = [True]

        def listing():
            return [Proc(8100, 1, f"{n}/1", s.id, root, 0.0, 60, f"node {scratch}/server.js")
                    for s in h.record(n).steps if s.node_type == "check"][:1] if left[0] else []

        def fake_stop(procs, grace_s=0.0, **_kw):
            left[0] = False
            return list(procs)

        monkeypatch.setattr(leftovers, "list_processes", listing)
        monkeypatch.setattr(leftovers, "stop", fake_stop)
        monkeypatch.setattr(doctor, "registered_roots", lambda home: [h.project.root])
        monkeypatch.setattr(temp_folders, "remove_named", lambda commands, **kw: removed.append(list(commands)) or [])
        await h.rt.start()
        await h.run_to_idle()
        assert any(f"{scratch}/server.js" in c for batch in removed for c in batch), "the folder of a stopped program stayed"
        await h.rt.stop()

    run(main())
