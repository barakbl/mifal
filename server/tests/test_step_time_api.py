"""#1405: `mifal issue extend` and `POST .../step-time` against the real app (stub runtime): who may give a step more time."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest
from test_issue_cli_api import served  # noqa: F401 - the fixture
from cli_helpers import runner

from mifal.cli import app
from mifal.runtime.engine import NotWaiting, TimeNotAllowed


def post(url: str, path: str, body: dict, headers: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(
        f"{url}/api/repos/proj{path}", data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as res:  # noqa: S310 - the test's own server on 127.0.0.1
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def seen(served):  # noqa: F811
    url, _project, rt = served
    calls: list[tuple] = []

    async def extend(number, choice, minutes=None, step_id=None, *, source="ui"):
        calls.append((number, choice, minutes, step_id, source))
        return rt._summary(str(number))

    async def refuse(number, choice, minutes=None, step_id=None, *, source="ui"):
        raise NotWaiting(number)

    rt.extend_step = extend
    rt.waiting_review_kind = lambda number: "more_time"
    rt._refuse = refuse
    return url, rt, calls


def test_the_command_gives_time_or_stops_and_has_a_dry_run(seen):
    url, rt, calls = seen
    res = runner.invoke(app, ["issue", "extend", "12", "--minutes", "60", "--url", url])
    assert res.exit_code == 0 and calls == [(12, "extend", 60, None, "ui")], res.output
    res = runner.invoke(app, ["issue", "extend", "12", "--stop", "--url", url])
    assert res.exit_code == 0 and calls[-1] == (12, "stop", None, None, "ui")
    res = runner.invoke(app, ["issue", "extend", "12", "--minutes", "120", "--json", "--url", url])
    doc = json.loads(res.output)
    assert doc["ok"] is True and doc["ticket"] == "12" and "schema" in doc
    before = len(calls)
    res = runner.invoke(app, ["issue", "extend", "12", "--minutes", "60", "--dry-run", "--url", url])
    assert res.exit_code == 0 and "step-time" in res.output and len(calls) == before


def test_the_command_wants_one_choice_and_a_sane_number(seen):
    url, _rt, calls = seen
    for argv in (["issue", "extend", "12"], ["issue", "extend", "12", "--minutes", "5", "--stop"], ["issue", "extend", "12", "--minutes", "0"]):
        assert runner.invoke(app, [*argv, "--url", url]).exit_code == 2, argv
    assert not calls


def test_a_step_that_asks_nothing_is_a_409_and_exit_5(seen):
    url, rt, _calls = seen
    rt.extend_step = rt._refuse
    res = runner.invoke(app, ["issue", "extend", "12", "--minutes", "60", "--url", url])
    assert res.exit_code == 5, res.output
    status, body = post(url, "/issues/12/step-time", {"choice": "extend", "minutes": 60})
    assert status == 409 and body["detail"] == "No step is asking for time"

    async def over_cost(*a, **k):
        raise TimeNotAllowed("The run's cost limit of $5.00 is reached")

    rt.extend_step = over_cost
    status, body = post(url, "/issues/12/step-time", {"choice": "extend", "minutes": 60})
    assert status == 409 and "cost limit" in body["detail"]


def test_a_mifal_agent_is_refused_by_the_command_and_by_the_routes(seen, monkeypatch):
    url, rt, calls = seen
    monkeypatch.setenv("MIFAL_AGENT", "1")
    res = runner.invoke(app, ["issue", "extend", "12", "--minutes", "60", "--url", url])
    assert res.exit_code == 5 and "refused inside a mifal agent" in res.output
    monkeypatch.delenv("MIFAL_AGENT")
    agent = {"X-Mifal-Agent": "1"}
    status, body = post(url, "/issues/12/step-time", {"choice": "extend", "minutes": 60}, agent)
    assert status == 403 and body["reason"] == "agent_refused" and "cannot approve time" in body["detail"]
    status, body = post(url, "/issues/12/review/answer", {"answers": ["extend:60"]}, agent)  # the same answer by the review route
    assert status == 403 and body["reason"] == "agent_refused"
    assert not calls and not any(c[0] == "answer" for c in rt.calls)


def test_the_route_checks_its_input(seen):
    url, _rt, calls = seen
    status, body = post(url, "/issues/12/step-time", {"choice": "extend"})
    assert status == 422 and body["detail"] == "minutes is required to extend"
    status, _ = post(url, "/issues/12/step-time", {"choice": "extend", "minutes": 241})
    assert status == 422
    status, body = post(url, "/issues/12/step-time", {"choice": "extend", "minutes": 60})
    assert status == 200 and body["ticket"] == "12" and calls == [(12, "extend", 60, None, "ui")]
