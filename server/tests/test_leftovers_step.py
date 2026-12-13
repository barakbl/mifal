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
