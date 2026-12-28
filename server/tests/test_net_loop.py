"""Gauge loop (R29, R31, R32, R44, R46, R47, R48): rounds, cap, pausing, stop, children, findings. Fakes only."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from mifal.net_loop import ChildInfo, NetLoop
from mifal.net_service import NetError
from mifal.schemas import LanguageGauges, Mutant, NetTargets, NetView, StopStatus, Survey


class FakeGh:
    def __init__(self) -> None:
        self.issues: list[tuple[int, str, list[str]]] = []
        self.links: list[tuple[int, int]] = []
        self.next = 100
        self.labels: list[str] = []

    def ensure_labels(self, labels: list) -> None:
        self.labels += [name for name, _, _ in labels]

    def create_issue(self, title: str, body: str, labels: list[str]):
        self.next += 1
        self.issues.append((self.next, title, labels))
        return SimpleNamespace(number=self.next)

    def add_sub_issue(self, umbrella: int, child: int) -> None:
        self.links.append((umbrella, child))


class FakeEnv:
    def __init__(self) -> None:
        self.clock = 0
        self.pressure_value: str | None = None
        self.info: dict[int, ChildInfo] = {}
        self.costs: dict[int, float] = {}
        self.report: dict | None = None
        self.mutants_survive = False
        self.last_reach_error: str | None = None

    def now(self) -> str:
        self.clock += 1
        return f"t{self.clock}"

    def pressure(self):
        return self.pressure_value

    def child_info(self, issue: int) -> ChildInfo:
        return self.info.get(issue, ChildInfo())

    def cost_of(self, issue: int) -> float:
        return self.costs.get(issue, 0.0)

    def run_reach(self, language: str):
        return self.report

    def run_mutants(self, mutants: list[Mutant]) -> list[Mutant]:
        return [m.model_copy(update={"killed": not self.mutants_survive, "reached_by": ["http_route:/a"]}) for m in mutants]


def _approve(project, harness: int | None = None, budget: float = 50.0, plateau: int = 2) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    survey = Survey(languages=[LanguageGauges(language="python", reach_available=True, mutation_available=True, tool="coverage.py")],
                    targets=NetTargets(surface=100, reach=90, mutation=80), budget_usd=budget, plateau_rounds=plateau)
    view = NetView(issue=1, state="approved", scope="repo", harness_issue=harness, survey=survey)
    (d / "1.json").write_text(view.model_dump_json(), encoding="utf-8")


def _routes(project, names: list[tuple[str, str]]) -> None:
    app = project.root / "app"
    app.mkdir(exist_ok=True)
    (app / "api.py").write_text("".join(f'@r.get("/{n}")\ndef {n}(): ...\n' for n, _ in names), encoding="utf-8")


def _tag(project, ids: list[str]) -> None:
    d = project.root / "e2e" / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / "s.spec.ts").write_text("".join(f"// @surface:{i}\n" for i in ids), encoding="utf-8")


@pytest.fixture
def env() -> FakeEnv:
    return FakeEnv()


@pytest.fixture
def gh() -> FakeGh:
    return FakeGh()


def _loop(project, gh, env) -> NetLoop:
    return NetLoop(project, gh, env)


def test_a_net_that_is_not_approved_cannot_tick(project, gh, env) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / "1.json").write_text(NetView(issue=1, state="ready", scope="repo").model_dump_json(), encoding="utf-8")
    with pytest.raises(NetError) as e:
        _loop(project, gh, env).tick(1)
    assert e.value.reason == "not_approved"


def test_waits_for_the_harness_then_measures_round_one_and_files_up_to_the_cap(project, gh, env) -> None:
    _approve(project, harness=50)
    _routes(project, [(c, "") for c in "abcde"])
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    assert s.stop.state == "building_harness" and not s.rounds and not gh.issues
    env.info[50] = ChildInfo(status="merged", pr=9)
    s = loop.tick(1)
    assert s.stop.state == "running" and len(s.rounds) == 1 and s.rounds[0].gauges.surface == 0.0
    scen = [c for c in s.children if c.kind == "scenario"]
    assert len(scen) == 1 and len(scen[0].targets) == 5  # one ticket per area, here all in `app`
    assert gh.issues[0][2] == ["safety-net-scenario"] and (1, scen[0].issue) in gh.links
    assert loop.tick(1).children == s.children  # idempotent: the round is open, the child in flight
    assert len(gh.issues) == 1


def test_the_cap_limits_children_in_flight(project, gh, env) -> None:
    (project.mifal_dir / "config.yaml").write_text("net:\n  cap: 2\n", encoding="utf-8")
    _approve(project)
    for area in ("a", "b", "c"):
        d = project.root / area / "x"
        d.mkdir(parents=True)
        (d / "api.py").write_text(f'@r.get("/{area}")\ndef f(): ...\n', encoding="utf-8")
    s = _loop(project, gh, env).tick(1)
    assert len([c for c in s.children if c.status == "open"]) == 2 and len(gh.issues) == 2


def test_rounds_record_the_change_and_children_carry_status_pr_and_cost(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", ""), ("b", "")])
    loop = _loop(project, gh, env)
    first = loop.tick(1)
    child = first.children[0]
    env.info[child.issue] = ChildInfo(status="in_progress", pr=12, passes_on_base=1)
    env.costs[child.issue] = 1.5
    mid = loop.tick(1)
    c = mid.children[0]
    assert (c.status, c.pr, c.cost_usd, c.passes_on_base) == ("in_progress", 12, 1.5, 1) and mid.spent_usd == 1.5 and len(mid.rounds) == 1
    _tag(project, ["http_route:/a"])
    env.info[child.issue] = ChildInfo(status="merged", pr=12, passes_on_base=3, approvals=1)
    s = loop.tick(1)
    assert len(s.rounds) == 2 and s.rounds[1].gauges.surface == 50.0 and s.rounds[1].delta.surface == 50.0
    assert s.rounds[1].scenarios_added == 1 and s.rounds[1].cost_usd == 1.5 and s.rounds[1].at == "t2"


def test_targets_met_stops_with_a_final_report(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    s = _loop(project, gh, env).tick(1)
    assert s.stop.state == "targets_met" and s.uncovered == [] and not gh.issues


def test_plateau_and_budget_stop_the_loop(project, gh, env) -> None:
    _approve(project, plateau=1)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    child = s.children[0].issue
    env.info[child] = ChildInfo(status="merged")  # merged, but the surface is still not tagged: no gain
    s = loop.tick(1)
    assert s.stop.state == "plateau" and s.uncovered == ["http_route:/a (missing)"]
    assert loop.tick(1).stop.state == "plateau"  # terminal: nothing more is filed
    n = len(gh.issues)
    assert len(gh.issues) == n

    _approve(project, budget=2.0)
    (project.mifal_dir / "net" / "1.loop.json").unlink()
    s = loop.tick(1)
    env.info[s.children[0].issue] = ChildInfo(status="closed")
    env.costs[s.children[0].issue] = 2.5
    assert loop.tick(1).stop.state == "budget"


def test_a_net_with_nothing_left_to_file_settles_instead_of_stalling(project, gh, env) -> None:
    """Surface at 100%, reach under target: nothing to file, nothing in flight: the loop ends (plateau), it does not run forever."""
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    (project.root / "app" / "api.py").write_text('@r.get("/a")\ndef a(x):\n    return x\n', encoding="utf-8")
    env.report = {"files": {"app/api.py": {"executed_lines": [1, 2], "missing_lines": [3, 4]}}}
    s = _loop(project, gh, env).tick(1)
    assert s.stop.state == "plateau" and not gh.issues and not s.round_open and s.gauges.reach == 50.0


def test_a_blank_gauge_says_why_and_the_labels_exist_before_filing(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    s = _loop(project, gh, env).tick(1)  # the fake env has no coverage report: the reach tool "could not run"
    assert s.gauges.reach is None and "reach tool" in s.unavailable["reach"] and "mutation" in s.unavailable
    assert "not wired" not in s.unavailable["reach"]
    assert gh.issues and "safety-net-scenario" in gh.labels


def test_pausing_on_queued_tickets_or_the_usage_limit_then_resuming(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    env.pressure_value = "queued"
    s = loop.tick(1)
    assert s.stop.state == "paused" and s.paused_reason == "queued" and not s.rounds and not gh.issues
    env.pressure_value = "usage_limit"
    assert loop.tick(1).paused_reason == "usage_limit"
    env.pressure_value = None
    s = loop.tick(1)
    assert s.stop.state == "running" and s.paused_reason is None and len(s.rounds) == 1 and len(gh.issues) == 1
    env.pressure_value = "queued"  # in the middle of a round: nothing new is filed, the round does not close
    env.info[s.children[0].issue] = ChildInfo(status="merged")
    s = loop.tick(1)
    assert s.stop.state == "paused" and len(s.rounds) == 1 and len(gh.issues) == 1


def test_reach_and_mutation_gauges_and_weak_surfaces_become_gaps(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    src = project.root / "app" / "api.py"
    src.write_text('@r.get("/a")\ndef a(x):\n    if x == 1:\n        return 2\n', encoding="utf-8")
    env.report = {"files": {"app/api.py": {"executed_lines": [1, 2, 3, 4], "missing_lines": [5, 6]}}}
    env.mutants_survive = True
    s = _loop(project, gh, env).tick(1)
    g = s.rounds[0].gauges
    assert g.reach == round(100 * 4 / 6, 1) and g.mutation == 0.0 and g.surface == 0.0  # the tagged surface is weak
    assert s.weak == ["http_route:/a"] and s.survivors
    assert [c.kind for c in s.children] == ["gap"] and gh.issues[0][2] == ["safety-net-gap"]
    assert src.read_text(encoding="utf-8").count("== 1") == 1  # the original tree is untouched


def test_findings_are_captured_and_dead_code_leaves_the_reach_denominator(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    d = project.root / "e2e" / "net"
    (d / "findings.json").write_text(json.dumps({
        "suspected_bugs": [{"id": "b1", "scenario": "s", "observed": "500 on empty", "why": "should be 400"}],
        "dead_code": [{"id": "d1", "file": "app/api.py", "lines": [5, 6], "reason": "no caller"}]}), encoding="utf-8")
    env.report = {"files": {"app/api.py": {"executed_lines": [1, 2, 3, 4], "missing_lines": [5, 6]}}}
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    assert [b.id for b in s.bugs] == ["b1"] and s.dead_code[0].status == "waiting"
    assert s.rounds[0].gauges.reach == 100.0

    s = loop.file_bug_ticket(1, "b1")
    ticket = s.bugs[0].ticket
    assert ticket is not None and loop.file_bug_ticket(1, "b1").bugs[0].ticket == ticket
    assert len([i for i in gh.issues if i[2] == ["suspected-bug"]]) == 1

    assert loop.confirm_dead_code(1, "d1").dead_code[0].status == "confirmed"
    assert s.stop.state == "targets_met"
    with pytest.raises(NetError):  # a finished net files no more tickets
        loop.reject_dead_code(1, "d1")
    running = loop.get(1)
    running.stop = StopStatus(state="running")
    loop._save(running)
    s = loop.reject_dead_code(1, "d1")
    assert s.dead_code[0].status == "rejected" and s.children[-1].kind == "gap" and s.children[-1].targets == ["file:app/api.py"]
    assert len(loop.reject_dead_code(1, "d1").children) == len(s.children)  # idempotent
    with pytest.raises(NetError):
        loop.confirm_dead_code(1, "nope")


def test_ticks_never_duplicate_a_ticket_when_the_link_fails(project, env) -> None:
    class Flaky(FakeGh):
        def add_sub_issue(self, umbrella: int, child: int) -> None:
            raise RuntimeError("no sub-issues")

    gh = Flaky()
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    loop.tick(1)
    loop.tick(1)
    assert len(gh.issues) == 1


def test_the_surface_map_lists_scenarios_and_surviving_mutants_of_a_weak_item(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", ""), ("b", "")])
    _tag(project, ["http_route:/a"])
    (project.root / "app" / "api.py").write_text('@r.get("/a")\ndef a(x):\n    if x == 1:\n        return 2\n@r.get("/b")\ndef b(): ...\n', encoding="utf-8")
    env.report = {"files": {"app/api.py": {"executed_lines": [1, 2, 3, 4], "missing_lines": [5, 6]}}}
    env.mutants_survive = True
    loop = _loop(project, gh, env)
    loop.tick(1)
    by_id = {i.id: i for i in loop.surface_map(1).items}
    assert by_id["http_route:/a"].status == "weak" and by_id["http_route:/b"].status == "missing"
    assert by_id["http_route:/a"].scenarios == ["e2e/net/s.spec.ts"] and by_id["http_route:/b"].scenarios == []
    assert by_id["http_route:/a"].reach == ["app/api.py"] and by_id["http_route:/a"].survivors
    assert by_id["http_route:/b"].survivors == []


def test_the_surface_map_needs_an_approved_net(project, gh, env) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / "1.json").write_text(NetView(issue=1, state="ready", scope="repo").model_dump_json(), encoding="utf-8")
    with pytest.raises(NetError) as err:
        _loop(project, gh, env).surface_map(1)
    assert err.value.status == 409


def _kinds(version) -> set[str]:
    return {n.check_kind for n in version.graph.nodes if getattr(n, "check_kind", None)} & {"net", "net_first"}


def test_add_check_step_publishes_the_steps_once_and_files_no_ticket(project, gh, env) -> None:
    from contract_helpers import without_net
    from mifal.workflows import WorkflowStore

    _approve(project)
    store = WorkflowStore(project)
    store.publish("default", without_net(store.latest("default").graph), "old shape")
    store.set_active("default", 2)
    loop = _loop(project, gh, env)
    first = loop.add_check_step(1)
    assert first.check_step is not None and len(first.check_step) == 1 and "(active)" in first.check_step[0]
    assert store.meta("default").active_version == 3 and _kinds(store.active("default")) == {"net", "net_first"}
    again = loop.add_check_step(1)
    assert again.check_step == first.check_step and store.latest("default").version == 3
    assert gh.issues == [] and loop.get(1).check_step == first.check_step


def test_add_check_step_with_the_steps_already_there_changes_nothing(project, gh, env) -> None:
    from mifal.workflows import WorkflowStore

    _approve(project)
    store = WorkflowStore(project)
    before = store.latest("default").version
    assert _loop(project, gh, env).add_check_step(1).check_step == []
    assert store.latest("default").version == before


def test_add_check_step_that_fails_to_publish_errors_and_saves_nothing(project, gh, env, monkeypatch) -> None:
    from contract_helpers import without_net
    from mifal.workflows import WorkflowStore

    _approve(project)
    store = WorkflowStore(project)
    store.publish("default", without_net(store.latest("default").graph), "old shape")

    def boom(self, *a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(WorkflowStore, "publish", boom)
    loop = _loop(project, gh, env)
    with pytest.raises(NetError) as err:
        loop.add_check_step(1)
    assert err.value.status == 500 and "disk full" in str(err.value)
    assert loop.get(1).check_step is None


def test_add_check_step_needs_an_approved_net(project, gh, env) -> None:
    d = project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    (d / "1.json").write_text(NetView(issue=1, state="ready", scope="repo").model_dump_json(), encoding="utf-8")
    with pytest.raises(NetError) as err:
        _loop(project, gh, env).add_check_step(1)
    assert err.value.status == 409


def test_a_saved_loop_record_with_the_old_check_ticket_key_loads(project, gh, env) -> None:
    _approve(project)
    loop = _loop(project, gh, env)
    state = loop.get(1)
    path = next(project.mifal_dir.rglob("1.loop.json"), None) or loop._save(state) and next(project.mifal_dir.rglob("1.loop.json"))
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["check_ticket"] = 55
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert loop.get(1).check_step is None


def test_a_blank_reach_gauge_carries_the_env_reason(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    env.last_reach_error = "the reach command failed (exit 3): boom"
    s = _loop(project, gh, env).tick(1)
    assert s.unavailable["reach"].startswith("the reach tool could not run: the reach command failed (exit 3): boom. Next: ")


def test_a_failed_second_create_keeps_the_round_open_for_the_first_child(project, env) -> None:
    class FailsSecond(FakeGh):
        def create_issue(self, title: str, body: str, labels: list[str]):
            if self.issues:
                raise RuntimeError("github is down")
            return super().create_issue(title, body, labels)

    gh = FailsSecond()
    _approve(project)
    loop = _loop(project, gh, env)
    state, view = loop.get(1), loop.service.get(1)
    assert not state.round_open
    loop._file(state, view, "scenario", "one", "body", ["a"], "safety-net-scenario")
    with pytest.raises(RuntimeError):
        loop._file(state, view, "scenario", "two", "body", ["b"], "safety-net-scenario")
    saved = loop.get(1)
    assert saved.round_open and len(saved.children) == 1


@pytest.mark.parametrize("terminal", ["targets_met", "plateau", "budget"])
def test_rejecting_dead_code_on_a_finished_net_is_refused(project, gh, env, terminal) -> None:
    from mifal.schemas.net_loop import DeadCode

    _approve(project)
    loop = _loop(project, gh, env)
    state = loop.get(1)
    state.stop = StopStatus(state=terminal, reason="done")
    state.dead_code = [DeadCode(id="d1", file="app/api.py", lines=[5], reason="no caller")]
    loop._save(state)
    with pytest.raises(NetError) as e:
        loop.reject_dead_code(1, "d1")
    assert e.value.status == 409
    assert not gh.issues and loop.get(1).dead_code[0].status == "waiting"


# -- #1480: the loop moves by itself: why it waits, Pause, a measurement that fails, two starts of one step -----------------


def test_the_page_says_why_the_net_waits_and_what_comes_next(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    env.pressure_value = "usage_limit"
    s = loop.tick(1)
    assert s.paused_reason == "usage_limit" and "Claude usage limit" in s.stop.reason and "Claude limit is over" in s.next_step
    env.pressure_value = "queued"
    s = loop.tick(1)
    assert "run slot" in s.stop.reason and "have a slot" in s.next_step
    env.pressure_value = None
    s = loop.tick(1)
    assert "being written" in s.next_step and s.measured_on == ""


def test_pause_stops_the_net_and_go_on_continues_it(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    paused = loop.pause(1)
    assert paused.user_paused and paused.paused_reason == "user" and paused.stop.state == "paused" and "Go on" in paused.next_step
    s = loop.tick(1)
    assert s.stop.state == "paused" and not s.rounds and not gh.issues  # nothing measured or filed
    s = loop.resume(1)
    assert not s.user_paused and s.paused_reason is None and s.stop.state == "running"
    s = loop.tick(1)
    assert len(s.rounds) == 1 and len(gh.issues) == 1
    # a person's pause beats the Claude limit: the page says it was the person
    env.pressure_value = "usage_limit"
    assert loop.pause(1).paused_reason == "user" and loop.tick(1).paused_reason == "user"


def test_pause_and_go_on_need_a_running_net(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    loop = _loop(project, gh, env)
    assert loop.tick(1).stop.state == "targets_met"
    for call in (loop.pause, loop.resume):
        with pytest.raises(NetError) as e:
            call(1)
        assert e.value.status == 409 and e.value.reason == "net_finished"


def test_a_net_that_cannot_be_measured_says_so_on_every_gauge_and_goes_on_after_go_on(project, gh, env) -> None:
    _approve(project)  # no routes at all and no reach report
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    assert s.stop.state == "cannot_measure" and not gh.issues
    assert set(s.unavailable) == {"surface", "reach", "mutation"}
    assert all("Next:" in why for why in s.unavailable.values())
    assert "check the folders under Check new routes in" in s.unavailable["surface"]
    assert loop.tick(1).stop.state == "cannot_measure"  # a tick does not keep trying
    _routes(project, [("a", "")])
    assert loop.resume(1).stop.state == "running"
    assert len(loop.tick(1).rounds) == 2  # measured again


def test_a_measuring_copy_that_cannot_be_made_stops_with_the_reason(project, gh, env) -> None:
    from mifal.net_tree import TreeError

    _approve(project)
    _routes(project, [("a", "")])

    def broken():
        raise TreeError("the base branch main was not found in the repo")

    env.measure_tree = broken
    s = _loop(project, gh, env).tick(1)
    assert s.stop.state == "cannot_measure" and "base branch main was not found" in s.stop.reason
    assert all("Next: fix it, then press Go on" in why for why in s.unavailable.values()) and not s.rounds and not s.measuring


def test_a_bad_net_setting_says_so_on_every_gauge_and_goes_on_after_go_on(project, gh, env, monkeypatch) -> None:
    from mifal.net_service import NetService

    _approve(project)
    _routes(project, [("a", "")])
    good = NetService._config

    def bad(self):
        raise NetError(422, "net.cap must be at least 1", "bad_net_config")

    monkeypatch.setattr(NetService, "_config", bad)
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    assert s.stop.state == "cannot_measure" and not s.rounds and not s.measuring
    assert set(s.unavailable) == {"surface", "reach", "mutation"}
    assert all("net.cap must be at least 1" in why and "Next: fix `net:` in .mifal/config.yaml" in why for why in s.unavailable.values())
    monkeypatch.setattr(NetService, "_config", good)
    assert loop.resume(1).stop.state == "running"
    assert len(loop.tick(1).rounds) == 1


def test_an_unexpected_measuring_error_reaches_the_page_as_a_reason(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])

    def broken(language):
        raise RuntimeError("node_modules could not be linked")

    env.run_reach = broken
    loop = _loop(project, gh, env)
    s = loop.tick(1)
    assert s.stop.state == "cannot_measure" and not s.measuring and not s.rounds
    assert all("node_modules could not be linked" in why and "Next: fix it, then press Go on" in why for why in s.unavailable.values())
    assert set(s.unavailable) == {"surface", "reach", "mutation"}
    del env.run_reach  # the instance attribute goes: the class method answers again
    assert loop.resume(1).stop.state == "running"


def test_a_ticket_of_the_net_that_needs_a_person_is_named_on_the_page(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    child = loop.tick(1).children[0].issue
    env.info[child] = ChildInfo(status="open")
    env.child_problem = lambda issue: f"#{issue} failed: open it and retry, or close it"
    s = loop.tick(1)
    assert s.stop.state == "running" and f"Needs you: #{child} failed: open it and retry, or close it" in s.next_step
    assert "1 ticket is being worked on" in s.next_step


def test_the_scenarios_of_a_net_pr_run_while_tickets_wait_for_a_slot_and_a_failure_is_on_the_page(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    child = loop.tick(1).children[0].issue
    env.info[child] = ChildInfo(status="in_progress", pr=9)
    ran: list[tuple[int, int]] = []

    def record(issue: int, pr: int):
        ran.append((issue, pr))
        return 0, "abcdef1234"

    env.record_passes = record
    env.pressure_value = "queued"
    s = loop.tick(1)
    assert ran == [(child, 9)] and s.paused_reason == "queued" and "have a slot" in s.next_step  # the hold's text stays
    env.pressure_value = "usage_limit"
    loop.tick(1)
    assert len(ran) == 1  # the Claude limit holds everything
    env.pressure_value = None
    s = loop.tick(1)
    assert f"the scenarios of #{child} failed at abcdef1" in s.next_step and "being worked on" in s.next_step


def test_a_pr_whose_scenarios_cannot_be_run_is_on_the_page(project, gh, env) -> None:
    from mifal.net_tree import TreeError

    _approve(project)
    _routes(project, [("a", "")])
    loop = _loop(project, gh, env)
    child = loop.tick(1).children[0].issue
    env.info[child] = ChildInfo(status="in_progress", pr=9)

    def record(issue: int, pr: int):
        raise TreeError("the PR's commit is not on GitHub")

    env.record_passes = record
    assert f"the scenarios of #{child} could not be run (the PR's commit is not on GitHub)" in loop.tick(1).next_step


def test_a_failed_mutation_run_names_the_reason_and_the_next_step(project, gh, env) -> None:
    _approve(project)
    _routes(project, [("a", "")])
    _tag(project, ["http_route:/a"])
    (project.root / "app" / "api.py").write_text('@r.get("/a")\ndef a(x):\n    if x == 1:\n        return 2\n', encoding="utf-8")
    env.report = {"files": {"app/api.py": {"executed_lines": [1, 2, 3, 4], "missing_lines": []}}}
    env.run_mutants = lambda mutants: []
    env.last_mutation_error = "the test command failed on the untouched code (exit 1)"
    s = _loop(project, gh, env).tick(1)
    assert s.gauges.mutation is None
    assert s.unavailable["mutation"].startswith("the test command failed on the untouched code (exit 1). Next: ")


def test_check_new_routes_in_limits_which_surfaces_the_net_judges(project, gh, env) -> None:
    _approve(project)
    for folder in ("server", "rewrite"):
        d = project.root / folder
        d.mkdir()
        (d / "api.py").write_text(f'@r.get("/{folder}")\ndef f(): ...\n', encoding="utf-8")
    path = project.mifal_dir / "net" / "1.json"
    view = NetView.model_validate_json(path.read_text(encoding="utf-8"))
    path.write_text(view.model_copy(update={"check_folders": ["server"]}).model_dump_json(), encoding="utf-8")
    s = _loop(project, gh, env).tick(1)
    assert [c.targets for c in s.children] == [["http_route:/server"]]  # the program in `rewrite` is left out until it is ready


def test_two_starts_of_one_step_measure_once(project, gh, env) -> None:
    import threading

    _approve(project)
    _routes(project, [("a", "")])
    inside, release = threading.Event(), threading.Event()
    calls: list[int] = []

    def blocked(language):
        calls.append(1)
        inside.set()
        assert release.wait(60)
        return None

    env.run_reach = blocked
    loop = _loop(project, gh, env)
    first: list = []
    t = threading.Thread(target=lambda: first.append(loop.tick(1)), name="run-first-tick")
    t.start()
    try:
        assert inside.wait(60)
        second = _loop(project, gh, env).tick(1)  # another start of the same step: it does not wait and does not measure
        assert second.measuring and not second.rounds and calls == [1]
        assert loop.get(1).measuring  # the state is readable while it measures
    finally:
        release.set()
        t.join(60)
    assert len(first[0].rounds) == 1 and len(gh.issues) == 1 and calls == [1]


def test_two_repos_do_not_share_a_step(project, tmp_path, gh, env) -> None:
    from mifal.net_loop import step_lock

    other = tmp_path / "other"
    assert step_lock(project.root) is not step_lock(other) and step_lock(project.root) is step_lock(project.root)


def test_the_result_text_names_the_stop(project, gh, env) -> None:
    from mifal.net_driver import result_text
    from mifal.schemas import Gauges, NetLoopState

    view = NetView(issue=1, state="approved", scope="repo")
    for stop, words in (("targets_met", "every target is met"), ("plateau", "almost nothing new"), ("budget", "budget is used")):
        state = NetLoopState(issue=1, stop=StopStatus(state=stop), gauges=Gauges(surface=90, reach=None), missing=["1 of 3 surfaces still need a test"])
        text = result_text(view, state, False)
        assert words in text and "Things it does 90%" in text and "Code the tests run not measured" in text
    assert "was closed" in result_text(view, NetLoopState(issue=1), True)
