"""Progress estimate for a running test check: median duration of earlier passing runs of the same node."""
from __future__ import annotations

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def _tests(index: int, status: str = "succeeded", ms: int | None = 1000, node: str = "n_tests"):
    return step(index, node, "Run tests", "check", status, check_kind="test", duration_ms=ms)


def _seed_history(project, engine, durations: list[int]) -> None:
    for i, ms in enumerate(durations, start=1):
        write_run(project, engine, str(100 + i), 1, status="succeeded", steps=[_tests(1, ms=ms)])


def _current(project, engine, extra=None):
    return write_run(project, engine, "7", 1, status="running", steps=[*(extra or []), _tests(2, "running", None)], active=["02-run-tests"])


def test_estimate_is_median_of_last_five(api, project):
    engine = ctx_of(api).engine
    _seed_history(project, engine, [9000, 10, 20, 30, 40, 50])  # oldest first: the 9000 falls outside the last five
    _current(project, engine)
    assert api.get(f"{R}/runs/7/1").json()["step_estimates"] == {"n_tests": 30}


def test_ignores_failed_and_running_steps_and_other_nodes(api, project):
    engine = ctx_of(api).engine
    write_run(project, engine, "101", 1, status="failed", steps=[_tests(1, "failed", 99999)])
    write_run(project, engine, "102", 1, status="running", steps=[_tests(1, "running", None)])
    write_run(project, engine, "103", 1, status="succeeded", steps=[_tests(1, ms=5000, node="other")])
    write_run(project, engine, "104", 1, status="succeeded", steps=[_tests(1, ms=2000)])
    _current(project, engine)
    assert api.get(f"{R}/runs/7/1").json()["step_estimates"] == {"n_tests": 2000}


def test_no_history_gives_empty_estimates(api, project):
    _current(project, ctx_of(api).engine)
    assert api.get(f"{R}/runs/7/1").json()["step_estimates"] == {}


def test_earlier_attempts_in_this_run_count(api, project):
    engine = ctx_of(api).engine
    _current(project, engine, extra=[_tests(1, ms=4000)])
    assert api.get(f"{R}/runs/7/1").json()["step_estimates"] == {"n_tests": 4000}


def test_estimates_only_while_a_test_check_runs(api, project):
    engine = ctx_of(api).engine
    _seed_history(project, engine, [1000, 2000])
    write_run(project, engine, "8", 1, status="succeeded", steps=[_tests(1, ms=3000)])
    assert api.get(f"{R}/runs/8/1").json()["step_estimates"] == {}
