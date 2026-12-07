"""Runaway processes and the stuck-step brief (#487, docs/manager.md): the detector, the canned decision, the
`stop_processes` action, and the processes and load in the brief. A fake process table; no real process, no sleep."""

from __future__ import annotations

import asyncio

from manager_helpers import Spy, stub_ports
from test_manager_detect import _ctx, ago, issue, problems, run, turn_on  # noqa: F401
from test_manager_detect import ctx, rt  # noqa: F401  (fixtures)
from test_manager_facts import brief, machine, problem, running_tests  # noqa: F401
from api_helpers import step

from mifal.runtime import leftovers
from mifal.runtime.leftovers import Proc
from mifal.runtime.manager import agent, detect, store
from mifal.runtime.manager.sweep import sweep_once


def go(coro):
    return asyncio.run(coro)


def burner(rt, ticket: str = "7", seq: int = 1, step_id: str = "01-coder", **over) -> Proc:
    base = dict(pid=9001, ppid=1, run=f"{ticket}/{seq}", step=step_id, root=str(rt.project.root), cpu=95.0, elapsed_s=1500,
                command="while :; do :; done")
    base.update(over)
    return Proc(**base)


def flag(rt, proc: Proc) -> None:
    """The watcher has seen `proc` busy for long enough."""
    rt.leftover_watcher.min_s = 0.0
    key = {(proc.run, proc.step)}
    rt.leftover_watcher.tick(0.0, [proc], key)
    rt.leftover_watcher.tick(1.0, [proc], key)
    assert rt.leftover_watcher.flagged()


def running_coder(ctx, number: int = 7) -> None:
    issue(ctx, number)
    run(ctx, number, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(40))])


class FakeStop:
    def __init__(self, monkeypatch, procs) -> None:
        self.procs, self.stopped = list(procs), []
        monkeypatch.setattr(leftovers, "list_processes", lambda: list(self.procs))
        monkeypatch.setattr(leftovers, "stop", self.stop)

    def stop(self, procs, grace_s=0.0, **_kw):
        procs = list(procs)
        self.stopped += [p.pid for p in procs]
        self.procs = [p for p in self.procs if p not in procs]
        return procs


# ---- the detector ----------------------------------------------------------------------------------


def test_a_flagged_process_becomes_a_runaway_problem_with_pid_command_and_cpu(ctx, rt):
    turn_on(ctx)
    running_coder(ctx)
    flag(rt, burner(rt, step_id="01-coder"))
    sweep_once(rt)
    [p] = problems(ctx, "runaway_process")
    assert p.ticket == 7 and "pid 9001" in p.summary and "while :; do :; done" in p.summary
    assert "CPU 95%" in p.summary and "running 25 min" in p.summary
    detail = store.data_of(p)
    assert detail["step"] == "01-coder" and detail["pid"] == 9001 and detail["seq"] == 1 and detail["ticket"] == "7"
    key = p.key
    sweep_once(rt)
    assert [q.key for q in problems(ctx, "runaway_process")] == [key]  # the same cause, the same problem


def test_a_long_command_is_shortened_and_a_gone_process_resolves_the_problem(ctx, rt):
    turn_on(ctx)
    running_coder(ctx)
    flag(rt, burner(rt, command="python " + "x" * 300))
    sweep_once(rt)
    [p] = problems(ctx, "runaway_process")
    assert len(store.data_of(p)["command"]) <= leftovers.CUT_COMMAND
    rt.leftover_watcher.tick(2.0, [], set())  # the process is gone
    sweep_once(rt)
    assert [q.state for q in problems(ctx, "runaway_process")] == ["resolved"]


def test_no_watcher_flags_nothing(ctx, rt):
    assert detect.detect_runaway_processes(_ctx(ctx, rt)) == []


# ---- the decision and the action ----------------------------------------------------------------------


def test_the_manager_stops_a_runaway_by_itself_without_a_model_call(ctx, rt, monkeypatch):
    turn_on(ctx)
    running_coder(ctx)  # the run is active: the processes are outside the agent's call, so that is no reason to wait
    proc = burner(rt)
    table = FakeStop(monkeypatch, [proc, burner(rt, pid=9002), burner(rt, pid=9003, step="09-other")])
    flag(rt, proc)
    spy = Spy()
    rt.ports = stub_ports(spy)
    sweep_once(rt)

    assert go(agent.decide_pending(rt)) == 1

    assert spy.calls == []
    assert sorted(table.stopped) == [9001, 9002]  # the step's processes, not another step's
    [row] = problems(ctx, "runaway_process")
    assert row.state == "handling"
    [action] = store.events_of(ctx.engine, problem_key=row.key, kinds=["action"])
    assert store.data_of(action)["action"] == "stop_processes" and store.data_of(action)["auto"] is True
    assert "Stopped 2 processes" in action.text
    events = [e for e in rt.paths.events("7", 1).read_text().splitlines() if "left running" in e]
    assert len(events) == 1


def test_at_level_suggest_the_owner_sees_the_option_and_nothing_is_stopped(ctx, rt, monkeypatch):
    from mifal.schemas import RepoSettings
    from mifal.schemas.settings import ManagerSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True, levels={"stop_processes": "suggest"})))
    running_coder(ctx)
    proc = burner(rt)
    table = FakeStop(monkeypatch, [proc])
    flag(rt, proc)
    sweep_once(rt)

    go(agent.decide_pending(rt))

    assert table.stopped == []
    [row] = problems(ctx, "runaway_process")
    assert row.state == "waiting_owner"
    decision = store.data_of(store.get_event(ctx.engine, row.last_decision_id))
    assert [o["action"] for o in decision["options"]] == ["stop_processes", "wait"] and decision["recommended"] == 0


def test_stopping_what_is_gone_already_says_so(ctx, rt, monkeypatch):
    from mifal.runtime.manager import actions

    running_coder(ctx)
    proc = burner(rt)
    FakeStop(monkeypatch, [])  # nothing left
    flag(rt, proc)
    turn_on(ctx)
    sweep_once(rt)
    [row] = problems(ctx, "runaway_process")
    out = go(actions.ACTIONS["stop_processes"].run(
        type("C", (), {"runtime": rt})(), row, actions.NoParams(), "Stop"))
    assert out.message.startswith("Nothing to stop")


# ---- the stuck_step brief --------------------------------------------------------------------------------


def test_the_stuck_step_brief_shows_the_machine_load_and_the_marked_processes(ctx, rt, monkeypatch):
    record, _ = running_tests(ctx, rt)
    st = record.steps[0]
    root = str(rt.project.root)
    monkeypatch.setattr(leftovers, "list_processes", lambda: [
        Proc(500, 400, f"{record.ticket}/{record.seq}", st.id, root, 12.0, 300, "uv run pytest -q tests"),
        Proc(9001, 1, f"{record.ticket}/{record.seq}", st.id, root, 97.0, 2400, "while :; do :; done"),
        Proc(600, 1, f"{record.ticket}/{record.seq}", "99-other-step", root, 99.0, 10, "not this step"),
    ])
    text = brief(rt)
    assert "Machine: load average 2.5 on 8 CPUs" in text
    assert "Processes of this step (2 carry its marker" in text
    assert "pid 9001, parent 1 (re-parented to pid 1: it runs on its own), running 40 min, CPU 97%: while :; do :; done" in text
    assert text.index("pid 9001") < text.index("pid 500")  # the busiest first
    assert "not this step" not in text
