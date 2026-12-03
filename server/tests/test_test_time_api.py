"""The Test time panel's API (docs/ci.md): the empty state, the series, and the "Run tests" duration next to its timeout."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run

from mifal import test_time
from mifal.runtime import junit


@pytest.fixture
def api(project, web_dist):
    with app_client(project, web_dist, runtime_factory=stub_factory([])) as c:
        yield c


def cases(*rows: tuple[str, float]) -> list[junit.CaseTime]:
    return [junit.CaseTime(f"tests/{f}.py::t", s) for f, s in rows]


def test_no_ci_data_is_the_empty_state(api):
    assert api.get(f"{R}/test-time").json() == {"totals": [], "slowest": [], "growth": [], "check": None}


def test_the_series_and_growth(api):
    engine = ctx_of(api).engine
    now = datetime.now(timezone.utc)
    test_time.record(engine, "c1", cases(("a", 10.0), ("b", 5.0)), now - timedelta(days=9))
    test_time.record(engine, "c2", cases(("a", 12.0), ("b", 25.0)), now)
    body = api.get(f"{R}/test-time").json()
    assert [p["seconds"] for p in body["totals"]] == [15.0, 37.0]
    assert body["totals"][1]["short_sha"] == "c2"
    assert body["slowest"][0] == {"file": "tests/b.py", "seconds": 25.0, "delta_s": None}
    assert body["growth"][0] == {"file": "tests/b.py", "seconds": 25.0, "delta_s": 20.0}


def test_the_check_hint_is_the_last_passing_run_tests_duration_and_its_timeout(api, project):
    engine = ctx_of(api).engine
    write_run(project, engine, "11", 1, status="succeeded",
              steps=[step(1, "n_tests", "Run tests", "check", "succeeded", check_kind="test", duration_ms=183_000)])
    body = api.get(f"{R}/test-time").json()
    assert body["check"] == {"name": "Run tests", "duration_s": 183.0, "timeout_s": 600}


def test_a_failed_check_gives_no_hint(api, project):
    write_run(project, ctx_of(api).engine, "12", 1, status="failed",
              steps=[step(1, "n_tests", "Run tests", "check", "failed", check_kind="test", duration_ms=5_000)])
    assert api.get(f"{R}/test-time").json()["check"] is None
