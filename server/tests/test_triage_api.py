"""Triage HTTP API (docs/triage.md) against a stub runtime with real SQLite and a fake clock."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from api_helpers import R, StubRuntime, add_issue, app_client, ctx_of, save_workflow
from sqlmodel import Session, SQLModel, create_engine, inspect

from mifal import triage
from mifal.db import REPO_TABLES, IssueRow, TriageRow, create_tables
from mifal.schemas import MoveIssueRequest, RecentTriage, TriageList

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


class TriageStub(StubRuntime):
    """The stub plus what triage needs of a runtime: a clock, and claims that reach the issue cache."""

    def __init__(self, *args, **kw) -> None:
        super().__init__(*args, **kw)
        self.engine = args[1]
        self.triage_clock = lambda: NOW

    async def author_gate(self, numbers: list[int], ok_texts: dict[str, str] | None = None) -> None:
        pass  # every ticket here is the owner's own

    async def claim_issue(self, number: int, workflow_id: str) -> None:
        await super().claim_issue(number, workflow_id)
        self._set(number, workflow_id)

    async def move_issue(self, number: int, req: MoveIssueRequest) -> str | None:
        out = await super().move_issue(number, req)
        if req.to == "backlog":
            self._set(number, None)
        return out

    def _set(self, number: int, workflow_id: str | None) -> None:
        with Session(self.engine) as s:
            row = s.get(IssueRow, number)
            row.workflow_id = workflow_id  # type: ignore[union-attr]
            s.add(row)
            s.commit()


@pytest.fixture
def stub() -> list[TriageStub]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    def make(ctx, slots, mode):
        rt = TriageStub(ctx.project, ctx.engine, ctx.bus)
        stub.append(rt)
        return rt

    with app_client(project, web_dist, runtime_factory=make) as c:
        engine = ctx_of(c).engine
        save_workflow(project, engine, "default", activate=True)
        for n in (1, 2):
            add_issue(engine, n, title=f"Ticket {n}")
            stub[0].ports.github.add_issue(f"Ticket {n}", number=n)
        with Session(engine) as s:
            s.add(TriageRow(
                number=1, arrived_at=NOW - timedelta(days=3),
                suggestion_json=json.dumps({"board": "default", "reason": "fits", "confidence": 0.9, "runner_ups": []}),
            ))
            s.add(TriageRow(number=2, arrived_at=NOW - timedelta(hours=1)))
            s.commit()
        yield c


def test_list_returns_the_count_the_suggestion_and_the_age_filters(api):
    body = api.get(f"{R}/triage").json()
    assert body["untriaged_count"] == 2 and [t["number"] for t in body["items"]] == [1, 2]
    assert body["items"][0]["suggestion"]["board"] == "default" and body["items"][1]["suggestion"] is None
    assert [t["number"] for t in api.get(f"{R}/triage", params={"min_age_days": 2}).json()["items"]] == [1]
    assert [t["number"] for t in api.get(f"{R}/triage", params={"max_age_days": 2}).json()["items"]] == [2]
    assert api.get(f"{R}/triage", params={"min_age_days": -1}).status_code == 422


def test_the_global_list_has_the_repo_and_a_repo_filter(api):
    body = api.get("/api/triage").json()
    assert body["untriaged_count"] == 2 and {t["repo"] for t in body["items"]} == {"test"}
    assert api.get("/api/triage", params={"repo": "test"}).json()["untriaged_count"] == 2
    assert api.get("/api/triage", params={"repo": "nope"}).status_code == 404


def test_the_global_list_keeps_the_last_recent_ones_of_all_repos_together(api, monkeypatch):
    def one_repo(rt, repo, **_kw):
        old = [
            RecentTriage(repo=repo, number=n, title="T", triaged_at=NOW - timedelta(days=n), undo_available=False, seconds_left=0)
            for n in range(2, 2 + triage.MIN_RECENT)
        ]
        return TriageList(untriaged_count=0, recent=old)

    ctx = ctx_of(api)
    other = SimpleNamespace(id="other", runtime=ctx.runtime)
    monkeypatch.setattr(triage, "list_tickets", one_repo)
    monkeypatch.setattr(type(api.app.state.hub), "contexts", lambda self: [ctx, other])
    recent = api.get("/api/triage").json()["recent"]
    assert len(recent) == triage.MIN_RECENT
    assert [r["number"] for r in recent] == [n for n in range(2, 2 + triage.MIN_RECENT // 2) for _ in range(2)]
    assert {r["repo"] for r in recent} == {"test", "other"}


def test_triage_then_undo_and_the_errors(api, stub):
    ok = api.post(f"{R}/triage/1", json={"board": "default", "priority": "high", "labels": ["bug"]})
    assert ok.status_code == 200
    assert ok.json() | {"batch": None} == {
        "number": 1, "state": "triaged", "board": "default", "priority": "high", "labels": ["bug"], "batch": None,
        "undo_available": True, "seconds_left": 600, "via": None, "ready": False, "ready_error": None,
    }
    assert ("claim", (1, "default")) in stub[0].calls
    assert api.post(f"{R}/triage/1", json={"board": "default"}).status_code == 409
    assert api.post(f"{R}/triage/2", json={"board": "nowhere"}).status_code == 422
    assert api.post(f"{R}/triage/2", json={"board": "default", "priority": "urgent"}).status_code == 422
    assert api.post(f"{R}/triage/2", json={"board": "default", "labels": ["mifal:ready"]}).status_code == 422
    assert api.post(f"{R}/triage/99", json={"board": "default"}).status_code == 404
    recent = api.get(f"{R}/triage").json()["recent"]
    assert [r["number"] for r in recent] == [1] and recent[0]["undo_available"] and recent[0]["seconds_left"] == 600
    assert api.post(f"{R}/triage/1/undo").json()["state"] == "untriaged"
    assert api.post(f"{R}/triage/1/undo").status_code == 409
    assert api.get(f"{R}/triage").json()["untriaged_count"] == 2


def test_the_ready_flag_moves_to_ready_and_blocks_undo(api, stub):
    res = api.post(f"{R}/triage/1", json={"board": "default", "ready": True}).json()
    assert res["ready"] is True and res["undo_available"] is False
    assert [(n, r.to, r.workflow) for k, (n, r) in stub[0].calls if k == "move"] == [(1, "ready", "default")]
    assert api.post(f"{R}/triage/1/undo").status_code == 409


def test_the_labels_route_comes_before_a_ticket_number(api, stub):
    res = api.get(f"{R}/triage/labels")
    assert res.status_code == 200 and "labels" in res.json()


def test_apply_and_undo_batch(api):
    res = api.post(f"{R}/triage/apply", json={"numbers": [1, 2]}).json()
    assert res["applied"] == [1] and res["skipped"] == [{"number": 2, "reason": "no suggestion"}]
    assert api.post(f"{R}/triage/apply", json={"numbers": []}).status_code == 422
    assert api.post(f"{R}/triage/apply", json={"numbers": [1], "autonomy": 4}).status_code == 422
    undone = api.post(f"{R}/triage/undo-batch", json={"batch": res["batch"]}).json()
    assert undone["undone"] == [1] and undone["skipped"] == []
    assert api.post(f"{R}/triage/undo-batch", json={"batch": res["batch"]}).status_code == 404


def test_undo_after_the_window_is_a_409_with_a_reason(api, stub):
    api.post(f"{R}/triage/1", json={"board": "default"})
    stub[0].triage_clock = lambda: NOW + timedelta(minutes=10, seconds=1)
    r = api.post(f"{R}/triage/1/undo")
    assert r.status_code == 409 and r.json()["reason"] == "undo_expired"
    item = api.get(f"{R}/triage").json()["recent"][0]
    assert item["undo_available"] is False and item["seconds_left"] == 0


def _remote(stub, number):
    return next(i for i in stub[0].ports.github._state.issues if i.number == number)


def _comments(stub, number):
    return [c.body for c in _remote(stub, number).comments]


def test_close_comments_closes_with_the_reason_and_leaves_triage(api, stub):
    r = api.post(f"{R}/triage/1/close", json={"reason": "completed", "comment": "done elsewhere"})
    assert r.status_code == 200
    assert r.json()["state"] == "triaged" and r.json()["via"] == "closed" and r.json()["undo_available"] is True
    remote = _remote(stub, 1)
    assert remote.state == "closed" and remote.state_reason == "completed"
    assert _comments(stub, 1) == ["done elsewhere"]
    body = api.get(f"{R}/triage").json()
    assert [t["number"] for t in body["items"]] == [2] and body["untriaged_count"] == 1
    assert body["recent"][0]["via"] == "closed" and body["recent"][0]["undo_available"] is True


def test_close_as_duplicate_links_the_original_in_the_comment(api, stub):
    assert api.post(f"{R}/triage/1/close", json={"reason": "duplicate", "duplicate_of": 1}).status_code == 422
    assert api.post(f"{R}/triage/1/close", json={"reason": "completed", "duplicate_of": 2}).status_code == 422
    done = api.post(f"{R}/triage/1/close", json={"reason": "duplicate", "comment": "same", "duplicate_of": 2})
    assert done.status_code == 200
    assert _remote(stub, 1).state_reason == "duplicate"
    assert _comments(stub, 1) == ["same\n\nDuplicate of #2"]


def test_close_defaults_to_not_planned_without_a_comment(api, stub):
    assert api.post(f"{R}/triage/2/close", json={}).status_code == 200
    assert _remote(stub, 2).state_reason == "not_planned"
    assert _comments(stub, 2) == []


def test_close_of_a_ticket_triaged_or_started_meanwhile_is_a_409_and_nothing_closes(api, stub):
    assert api.post(f"{R}/triage/1", json={"board": "default"}).status_code == 200
    r = api.post(f"{R}/triage/1/close", json={"comment": "x"})
    assert r.status_code == 409 and r.json()["reason"] == "already_triaged"
    stub[0]._set(2, "default")  # claimed (a run or a board took it)
    r = api.post(f"{R}/triage/2/close", json={"comment": "x"})
    assert r.status_code == 409 and r.json()["reason"] == "moved_on"
    assert api.post(f"{R}/triage/99/close", json={}).status_code == 404
    assert _remote(stub, 1).state == "open" and _remote(stub, 2).state == "open"
    assert _comments(stub, 1) == [] and _comments(stub, 2) == []


def test_close_refused_by_github_is_a_502_and_changes_nothing(api, stub, monkeypatch):
    def boom(number, comment=None, reason="completed"):
        raise RuntimeError("GitHub said no")

    monkeypatch.setattr(stub[0].ports.github, "close_issue", boom)
    r = api.post(f"{R}/triage/1/close", json={})
    assert r.status_code == 502 and "GitHub said no" in r.json()["detail"]
    body = api.get(f"{R}/triage").json()
    assert [t["number"] for t in body["items"]] == [1, 2] and body["recent"] == []


def test_undo_of_a_close_reopens_the_issue_and_keeps_the_suggestion_and_the_comment(api, stub):
    api.post(f"{R}/triage/1/close", json={"reason": "completed", "comment": "why"})
    r = api.post(f"{R}/triage/1/undo")
    assert r.status_code == 200 and r.json()["state"] == "untriaged"
    assert _remote(stub, 1).state == "open"
    assert _comments(stub, 1) == ["why"]
    body = api.get(f"{R}/triage").json()
    assert [t["number"] for t in body["items"]] == [1, 2] and body["items"][0]["suggestion"]["board"] == "default"
    assert body["recent"] == []


def test_undo_of_a_close_after_the_window_is_a_409(api, stub):
    api.post(f"{R}/triage/1/close", json={})
    stub[0].triage_clock = lambda: NOW + timedelta(minutes=10, seconds=1)
    r = api.post(f"{R}/triage/1/undo")
    assert r.status_code == 409 and r.json()["reason"] == "undo_expired"
    assert _remote(stub, 1).state == "closed"


def test_the_triage_table_is_created_on_an_existing_database(tmp_path):
    """The migration is additive: `create_tables` adds `triage` to a database that has none, and is repeatable."""
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    SQLModel.metadata.create_all(engine, tables=[t for t in REPO_TABLES if t.name != "triage"])
    assert "triage" not in inspect(engine).get_table_names()
    create_tables(engine)
    create_tables(engine)
    assert "triage" in inspect(engine).get_table_names()
    with Session(engine) as s:
        s.add(TriageRow(number=5))
        s.commit()
        assert s.get(TriageRow, 5).state == "untriaged"  # type: ignore[union-attr]
