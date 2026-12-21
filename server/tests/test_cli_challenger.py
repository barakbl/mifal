"""`mifal challenger` against a fake client (the routes are covered by test_challenge_api)."""

from __future__ import annotations

from typing import Any

import pytest
from cli_helpers import runner

from mifal import cli
from mifal import issue_client as ic
from mifal.cli import app

ROW = {"id": 7, "target": "brain", "kind": "B1", "title": "Can the cause be fixed?", "state": "your_call", "created_at": "2020-01-01T00:00:00+00:00"}


class Fake:
    repo = "o-r"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.error: ic.ApiError | None = None

    def _url(self, path: str) -> str:
        return "http://x/api/repos/o-r" + path

    base = "http://x"

    def get(self, path: str) -> Any:
        self.calls.append(("GET", path, None))
        if self.error:
            raise self.error
        if path.startswith("/challenges/"):
            return {**ROW, "evidence": [{"type": "run", "ref": "5/1", "fact": "3 rounds"}], "events": [
                {"id": 1, "at": "2020-01-01T00:00:00+00:00", "kind": "state", "from_state": "new", "to_state": "your_call", "who": "challenger", "why": "tested"}]}
        return [ROW]

    def post(self, path: str, body: Any = None) -> Any:
        self.calls.append(("POST", path, body))
        if self.error:
            raise self.error
        return {"id": 7, "state": "applied" if path.endswith("accept") else "closed", "outcome": None if path.endswith("accept") else "dismissed"}


@pytest.fixture
def fake(monkeypatch) -> Fake:
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    client = Fake()
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    return client


def test_list_and_show(fake):
    out = runner.invoke(app, ["challenger", "list", "--state", "your_call", "--target", "brain"])
    assert out.exit_code == 0 and "#7" in out.stdout and "Can the cause be fixed?" in out.stdout
    assert fake.calls[-1][1] == "/challenges?target=brain&state=your_call"
    out = runner.invoke(app, ["challenger", "show", "7"])
    assert out.exit_code == 0 and "run 5/1 - 3 rounds" in out.stdout and "new -> your_call by challenger" in out.stdout


def test_accept_and_dismiss_post(fake):
    assert runner.invoke(app, ["challenger", "accept", "7"]).exit_code == 0
    out = runner.invoke(app, ["challenger", "dismiss", "7", "--reason", "already decided"])
    assert out.exit_code == 0 and "Dismissed challenge #7" in out.stdout
    assert fake.calls == [("POST", "/challenges/7/accept", None), ("POST", "/challenges/7/dismiss", {"reason": "already decided"})]


def test_show_prints_the_expected_effect_and_undo_posts(fake):
    eff = {"text": "the rework share down 15% within 14 days", "status": "pending", "due_at": "2020-01-15T00:00:00+00:00"}
    orig = fake.get
    fake.get = lambda path: {**orig(path), "effect": eff} if path.startswith("/challenges/") else orig(path)
    out = runner.invoke(app, ["challenger", "show", "7"])
    assert "expected: the rework share down 15% within 14 days - pending, due 2020-01-15" in out.stdout
    out = runner.invoke(app, ["challenger", "undo", "7"])
    assert out.exit_code == 0 and "Marked challenge #7 as undone" in out.stdout
    assert fake.calls[-1] == ("POST", "/challenges/7/undo", None)
    assert runner.invoke(app, ["challenger", "undo", "7", "--dry-run"]).exit_code == 0
    assert fake.calls[-1] == ("POST", "/challenges/7/undo", None)  # the dry run called nothing more


def test_dismiss_without_a_reason_is_a_usage_error_and_posts_nothing(fake):
    out = runner.invoke(app, ["challenger", "dismiss", "7"])
    assert out.exit_code == 2
    assert out.stderr.strip() == 'error: --reason must say why. next: pass --reason "..."'
    assert fake.calls == []


def test_dry_run_posts_nothing(fake):
    out = runner.invoke(app, ["challenger", "accept", "7", "--dry-run"])
    assert out.exit_code == 0 and "accept challenge #7" in out.stdout and fake.calls == []


def test_a_server_refusal_keeps_its_error_line(fake):
    fake.error = ic.ApiError(409, "error: challenge 7 is new, only a challenge in your_call can be accepted. next: mifal challenger show 7", "challenge_refused")
    out = runner.invoke(app, ["challenger", "accept", "7"])
    assert out.exit_code == 5
    assert out.stderr.strip() == "error: challenge 7 is new, only a challenge in your_call can be accepted. next: mifal challenger show 7"


def test_toggle_off_says_how_to_turn_it_on(fake):
    fake.error = ic.ApiError(404, "error: the Challenger is off. next: x", "feature_off")
    out = runner.invoke(app, ["challenger", "list"])
    assert out.exit_code == 5
    assert out.stderr.strip() == "error: the Challenger is off. next: turn on mifal-1204-challenger on the Toggles page"


def test_an_unknown_challenge_is_exit_4(fake):
    fake.error = ic.ApiError(404, "error: there is no challenge 9. next: mifal challenger list", "challenge_refused")
    out = runner.invoke(app, ["challenger", "show", "9"])
    assert out.exit_code == 4 and "there is no challenge 9" in out.stderr


def test_a_mifal_agent_cannot_decide(fake, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    out = runner.invoke(app, ["challenger", "dismiss", "7", "--reason", "x"])
    assert out.exit_code == 5 and fake.calls == []
