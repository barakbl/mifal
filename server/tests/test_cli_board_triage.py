"""`mifal board / triage / merged` against a fake client (the HTTP layer is covered by test_issue_cli)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from cli_helpers import runner

from mifal import cli
from mifal import issue_client as ic
from mifal.cli import app


class FakeClient:
    repo = "o-r"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.down = False

    def _answer(self, path: str) -> Any:
        if self.down:
            raise ic.ServerUnreachable("connection refused")
        if path == "/workflows":
            return [{"meta": {"id": "default", "name": "Default", "active_version": 1}, "counts": {"ready": 1}}]
        if path == "/workflows/default/board":
            return {
                "columns": [{"id": "ready", "kind": "ready", "title": "Ready"}],
                "cards": [{"number": 3, "title": "Fix it", "column": "ready"}],
            }
        if path == "/triage" or path.startswith("/api/triage"):
            return {"items": [{"number": 7, "title": "Crash", "arrived_at": "2020-01-01T00:00:00+00:00", "suggestion": None}], "recent": []}
        if path.startswith("/api/time-report"):
            return {"tickets": [{"number": 9, "title": "Done", "pr": 12, "merged_at": None, "total_ms": 1000, "repo": "o-r"}]}
        raise AssertionError(path)

    def get(self, path: str) -> Any:
        self.calls.append(("GET", path, None))
        return self._answer(path)

    get_global = get

    def post(self, path: str, body: Any = None) -> Any:
        self.calls.append(("POST", path, body))
        if self.down:
            raise ic.ServerUnreachable("connection refused")
        if path == "/triage/apply":
            return {"batch": "b", "applied": body["numbers"][:1], "skipped": [{"number": n, "reason": "no suggestion"} for n in body["numbers"][1:]]}
        return {}


@pytest.fixture
def fake(monkeypatch) -> FakeClient:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    client = FakeClient()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    monkeypatch.setattr(cli, "_server_client", lambda url, home: client)
    return client


def test_board_list_and_show(fake):
    out = runner.invoke(app, ["board", "list"])
    assert out.exit_code == 0 and "default" in out.output and "ready 1" in out.output
    out = runner.invoke(app, ["board", "show"])  # the one active workflow is the default
    assert out.exit_code == 0 and "Ready (1)" in out.output and "#3 Fix it" in out.output
    assert ("GET", "/workflows/default/board", None) in fake.calls
    assert json.loads(runner.invoke(app, ["board", "show", "default", "--json"]).output)["cards"][0]["number"] == 3
    assert "\033[" not in out.output  # not a TTY: no colour


def test_force_color_and_no_color(fake, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    assert "\033[" in runner.invoke(app, ["board", "show"], color=True).output
    monkeypatch.setenv("NO_COLOR", "1")
    assert "\033[" not in runner.invoke(app, ["board", "show"], color=True).output


def test_triage_list_set_apply_undo(fake):
    assert "#7 Crash" in runner.invoke(app, ["triage", "list"]).output
    assert runner.invoke(app, ["triage", "list", "--all-repos", "--repo", "o-r"]).exit_code == 0
    assert ("GET", "/api/triage?repo=o-r", None) in fake.calls
    assert runner.invoke(app, ["triage", "set", "7", "--board", "default", "-p", "high", "-l", "bug"]).exit_code == 0
    assert ("POST", "/triage/7", {"board": "default", "priority": "high", "labels": ["bug"]}) in fake.calls
    assert runner.invoke(app, ["triage", "set", "7", "--board", "default", "-p", "urgent"]).exit_code == 2
    out = runner.invoke(app, ["triage", "apply", "7", "8"])
    assert out.exit_code == 1 and "Applied: #7" in out.output and "Skipped #8" in out.output
    assert runner.invoke(app, ["triage", "undo", "7", "--yes"]).exit_code == 0
    assert ("POST", "/triage/7/undo", None) in fake.calls


def test_merged(fake):
    out = runner.invoke(app, ["merged", "--last", "3", "-r", "o-r"])
    assert out.exit_code == 0 and "#9 Done" in out.output and "PR #12" in out.output
    assert ("GET", "/api/time-report?last=3&repo=o-r", None) in fake.calls
    assert json.loads(runner.invoke(app, ["merged", "--json"]).output)["tickets"][0]["number"] == 9


def test_server_down_exits_3(fake):
    fake.down = True
    for argv in (["board", "list"], ["triage", "list"], ["merged"], ["triage", "undo", "1", "--yes"]):
        out = runner.invoke(app, argv)
        assert out.exit_code == 3 and "mifal serve" in out.output, argv


def test_writes_are_refused_inside_an_agent(fake, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    for argv in (["triage", "set", "1", "--board", "b"], ["triage", "apply", "1"], ["triage", "undo", "1"]):
        assert runner.invoke(app, argv).exit_code == cli.EXIT_AGENT_REFUSED
    assert not any(c[0] == "POST" for c in fake.calls)
    assert runner.invoke(app, ["board", "list"]).exit_code == 0  # reads stay open


def test_tui_refuses_without_a_terminal(fake):
    out = runner.invoke(app, ["tui"])
    assert out.exit_code == 1 and "terminal" in out.output
