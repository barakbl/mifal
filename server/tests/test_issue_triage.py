"""New tickets get a board decision (#519): created without a board they are untriaged with a suggestion, created with
one they are triaged there and show on that board only; machine-made tickets skip triage."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of, save_workflow
from engine_stubs import wait_for_sync
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import triage as triage_mod
from mifal.db import TriageRow
from mifal.github.fake import FakeGitHub
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import CreateIssueRequest, TriageSuggestion


@pytest.fixture
def suggested(monkeypatch) -> list[int]:
    """The numbers the suggestion job ran for (the job itself is replaced: Haiku is not called)."""
    seen: list[int] = []

    async def fake_suggest(rt, number: int) -> None:
        seen.append(number)

    monkeypatch.setattr(triage_mod, "suggest", fake_suggest)
    return seen


@pytest.fixture
def two_boards(live):  # noqa: F811
    ctx = ctx_of(live)
    save_workflow(ctx.project, ctx.engine, "other")
    assert live.put(f"{R}/workflows/other/active", json={"version": 1}).status_code == 200
    return live


def _fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def _on_board(live, wf: str) -> dict[int, str]:
    return {c["number"]: c["column"] for c in live.get(f"{R}/workflows/{wf}/board").json()["cards"]}


def _row(live, number: int) -> TriageRow | None:
    with Session(ctx_of(live).engine) as s:
        return s.get(TriageRow, number)


def test_no_board_makes_an_untriaged_ticket_and_runs_the_suggestion(two_boards, suggested):
    res = two_boards.post(f"{R}/issues", json={"title": "Fix the login"})
    assert res.status_code == 200, res.text
    n = res.json()["number"]
    row = _row(two_boards, n)
    assert row is not None and row.state == "untriaged"
    wait_for_sync(lambda: n in suggested)
    assert [t["number"] for t in two_boards.get(f"{R}/triage").json()["items"]] == [n]
    assert not any(label.startswith("mifal:wf:") for label in _fake(two_boards).labels_of(n))


def test_a_board_triages_it_there_and_it_shows_on_that_board_only(two_boards, suggested):
    n = two_boards.post(f"{R}/issues", json={"title": "Fix it", "workflow": "default"}).json()["number"]
    assert "mifal:wf:default" in _fake(two_boards).labels_of(n)
    assert _on_board(two_boards, "default")[n] == "backlog" and n not in _on_board(two_boards, "other")
    row = _row(two_boards, n)
    assert row is not None and row.state == "triaged" and row.board == "default" and row.priority == "normal"
    assert two_boards.get(f"{R}/triage").json()["untriaged_count"] == 0
    assert n not in suggested  # triaged at once: no suggestion needed
    recent = two_boards.get(f"{R}/triage").json()["recent"]
    assert [r["number"] for r in recent] == [n]


def test_save_and_start_lands_in_ready_on_the_chosen_board_in_one_request(two_boards, suggested):
    out = two_boards.post(f"{R}/issues", json={"title": "Go", "workflow": "other", "start": True}).json()
    n = out["number"]
    assert out["started"] and "mifal:wf:other" in _fake(two_boards).labels_of(n)
    assert _on_board(two_boards, "other")[n] != "backlog" and n not in _on_board(two_boards, "default")


def test_batch_with_a_board_triages_every_task_and_the_umbrella_there(two_boards, suggested):
    res = two_boards.post(f"{R}/issues/batch", json={
        "workflow": "other", "tasks": [{"key": "a", "title": "A"}, {"key": "b", "title": "B"}],
    })
    assert res.status_code == 200, res.text
    out = res.json()
    numbers = [i["number"] for i in out["items"]] + [out["umbrella"]["number"]]
    for n in numbers:
        row = _row(two_boards, n)
        assert row is not None and row.state == "triaged" and row.board == "other"
    assert not set(numbers) & set(_on_board(two_boards, "default"))


def test_batch_without_a_board_leaves_the_tasks_and_the_umbrella_untriaged(two_boards, suggested):
    res = two_boards.post(f"{R}/issues/batch", json={"tasks": [{"key": "a", "title": "A"}, {"key": "b", "title": "B"}]})
    assert res.status_code == 200, res.text
    out = res.json()
    numbers = [i["number"] for i in out["items"]] + [out["umbrella"]["number"]]
    assert all((r := _row(two_boards, n)) is not None and r.state == "untriaged" for n in numbers)
    wait_for_sync(lambda: set(numbers) <= set(suggested))


def test_an_umbrella_goes_to_the_board_all_its_tasks_share(two_boards, suggested):
    res = two_boards.post(f"{R}/issues/batch", json={"tasks": [
        {"key": "a", "title": "A", "workflow": "other"}, {"key": "b", "title": "B", "workflow": "other"},
    ]})
    assert res.status_code == 200, res.text
    out = res.json()
    umbrella = out["umbrella"]["number"]
    assert out["umbrella"]["workflow"] == "other"
    row = _row(two_boards, umbrella)
    assert row is not None and row.state == "triaged" and row.board == "other"
    assert umbrella in _on_board(two_boards, "other") and umbrella not in _on_board(two_boards, "default")
    assert "mifal:wf:other" in _fake(two_boards).labels_of(umbrella)
    assert umbrella not in suggested


def test_an_umbrella_of_tasks_on_different_boards_is_untriaged_with_a_suggestion(two_boards, suggested):
    res = two_boards.post(f"{R}/issues/batch", json={"tasks": [
        {"key": "a", "title": "A", "workflow": "other"}, {"key": "b", "title": "B", "workflow": "default"},
    ]})
    assert res.status_code == 200, res.text
    umbrella = res.json()["umbrella"]["number"]
    row = _row(two_boards, umbrella)
    assert row is not None and row.state == "untriaged"
    wait_for_sync(lambda: umbrella in suggested)


def test_an_umbrella_is_in_the_issues_cache_when_the_suggestion_starts(two_boards, monkeypatch):
    from mifal.db import IssueRow

    cached: dict[int, bool] = {}

    async def fake_suggest(rt, number: int) -> None:
        with Session(rt.engine) as s:
            cached[number] = s.get(IssueRow, number) is not None

    monkeypatch.setattr(triage_mod, "suggest", fake_suggest)
    res = two_boards.post(f"{R}/issues/batch", json={"tasks": [
        {"key": "a", "title": "A", "workflow": "other"}, {"key": "b", "title": "B", "workflow": "default"},
    ]})
    umbrella = res.json()["umbrella"]["number"]
    wait_for_sync(lambda: umbrella in cached)
    assert cached[umbrella]


def test_a_chat_ticket_is_untriaged_but_a_machine_ticket_is_not(live, suggested):  # noqa: F811
    from mifal.api.workflow_routes import create_ticket

    ctx = ctx_of(live)
    chat = live.portal.call(create_ticket, ctx, CreateIssueRequest(title="From the run chat", start=False)).number
    assert (r := _row(live, chat)) is not None and r.state == "untriaged"
    flaky = live.portal.call(
        lambda: create_ticket(ctx, CreateIssueRequest(title="Flaky test", workflow="default"), machine=True),
    ).number
    assert _row(live, flaky) is None  # machine-made tickets keep skipping triage
    assert _on_board(live, "default")[flaky] == "backlog"
    wait_for_sync(lambda: chat in suggested)


def test_suggest_board_returns_the_suggestion_or_null(live, monkeypatch):  # noqa: F811
    async def sure(rt, title, body):
        assert title == "Fix login" and body == "details"
        return TriageSuggestion(board="default", reason="fits", confidence=0.9)

    monkeypatch.setattr(triage_mod, "suggest_text", sure)
    out = live.post(f"{R}/issues/suggest-board", json={"title": "Fix login", "body": "details"}).json()
    assert out["suggestion"]["board"] == "default" and out["suggestion"]["reason"] == "fits"

    async def unsure(rt, title, body):
        return None

    monkeypatch.setattr(triage_mod, "suggest_text", unsure)
    assert live.post(f"{R}/issues/suggest-board", json={"title": "x"}).json() == {"suggestion": None}


def test_returning_to_backlog_puts_the_ticket_back_on_the_triage_page(two_boards, suggested):
    n = two_boards.post(f"{R}/issues", json={"title": "Fix it", "workflow": "default"}).json()["number"]
    assert two_boards.get(f"{R}/triage").json()["untriaged_count"] == 0
    res = two_boards.post(f"{R}/issues/{n}/move", json={"to": "backlog"})
    assert res.status_code == 200, res.text
    row = _row(two_boards, n)
    assert row is not None and row.state == "untriaged" and row.board is None and row.via is None
    assert [t["number"] for t in two_boards.get(f"{R}/triage").json()["items"]] == [n]
    assert n not in _on_board(two_boards, "default")
