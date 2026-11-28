"""Reviewer "nice to fix" items are saved as follow-ups; the API lists, closes and turns them into tickets (#129)."""

from __future__ import annotations

import asyncio

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from engine_stubs import Harness, reviewer
from sqlmodel import Session, select

from mifal.config import load_project
from mifal.db import FollowUp
from mifal.runtime import executor
from mifal.runtime.ports import GitHubError
from mifal.schemas import VerdictOutput

NICE = {
    "match": {"node": "Code review"},
    "structured": {
        "verdict": "approve", "summary": "Code review approves the change after reading the whole diff and tests",
        "findings": [
            {"severity": "nice_to_have", "summary": "Rename the helper", "file": "a.py", "line": 3, "fix": "call it load_x"},
            {"severity": "should_fix", "summary": "Not saved: should fix"},
        ],
    },
}


def rows(engine) -> list[FollowUp]:
    with Session(engine) as s:
        return list(s.exec(select(FollowUp)).all())


def code_review_rows(engine) -> list[FollowUp]:
    # the fake agent's default verdicts also carry nice-to-have items; look at the scripted reviewer only
    return [r for r in rows(engine) if r.reviewer == "Code review"]


def test_nice_to_have_findings_are_saved_once(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[NICE])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        saved = code_review_rows(h.engine)
        # the review loop runs the reviewer once per pass but re-reports the same item: saved once per run
        assert [r.summary for r in saved] == ["Rename the helper"]
        row = saved[0]
        assert (row.status, row.run_ticket, row.run_seq, row.reviewer) == ("pending", str(n), 1, "Code review")
        assert "load_x" in row.detail and "a.py:3" in row.detail and row.created_at is not None
        # saving the same verdict again (a resumed step) does not duplicate
        rec = h.record(n)
        step = next(s for s in rec.steps if s.node_name == "Code review")
        ex = executor.RunExecutor.__new__(executor.RunExecutor)
        ex.record, ex.env = rec, type("E", (), {"engine": h.engine})()
        ex.redactor = executor.redactor_for({})
        ex._save_follow_ups(step, VerdictOutput.model_validate(NICE["structured"]))
        assert len(code_review_rows(h.engine)) == len(saved)

    asyncio.run(main())


def test_blocking_only_review_saves_nothing(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1)])
        await h.rt.start()
        h.issue()
        await h.run_to_idle()
        assert not [r for r in code_review_rows(h.engine) if "found a problem" in r.summary]

    asyncio.run(main())


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def seed(c, summary="Rename the helper", status="pending") -> int:
    with Session(ctx_of(c).engine) as s:
        row = FollowUp(summary=summary, detail="Where: a.py:3", reviewer="Code review", run_ticket="7", run_seq=2,
                       step_id="05-code-review", status=status)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def test_list_shows_only_pending(client):
    a = seed(client, "a")
    seed(client, "b", "closed")
    seed(client, "c", "ticket")
    items = client.get(f"{R}/follow-ups").json()
    assert [i["id"] for i in items] == [a]
    assert items[0]["run_ticket"] == "7" and items[0]["run_seq"] == 2 and items[0]["created_at"]


def test_close_removes_it(client):
    i = seed(client)
    assert client.post(f"{R}/follow-ups/{i}/close").json()["status"] == "closed"
    assert client.get(f"{R}/follow-ups").json() == []
    assert client.post(f"{R}/follow-ups/{i}/close").status_code == 409
    assert client.post(f"{R}/follow-ups/999/close").status_code == 404


def test_ticket_is_prefilled_and_removes_it(client, monkeypatch):
    i = seed(client)
    remote = ctx_of(client).runtime.ports.github
    calls = []
    real = remote.create_issue

    def spy(title, body, labels):
        calls.append((title, body))
        return real(title, body, labels)

    monkeypatch.setattr(remote, "create_issue", spy)
    resp = client.post(f"{R}/follow-ups/{i}/ticket")
    assert resp.status_code == 200, resp.text
    (title, body), = calls
    assert title == "Rename the helper"
    assert "a.py:3" in body and "Created:" in body and "runs/2" in body
    assert client.get(f"{R}/follow-ups").json() == []
    saved = rows(ctx_of(client).engine)[0]
    assert saved.status == "ticket" and saved.ticket_number == resp.json()["number"]
    assert client.post(f"{R}/follow-ups/{i}/ticket").status_code == 409


def test_github_failure_keeps_it_pending(client, monkeypatch):
    i = seed(client)
    remote = ctx_of(client).runtime.ports.github

    def boom(*a, **k):
        raise GitHubError("nope")

    monkeypatch.setattr(remote, "create_issue", boom)
    assert client.post(f"{R}/follow-ups/{i}/ticket").status_code == 502
    assert [x["id"] for x in client.get(f"{R}/follow-ups").json()] == [i]


def test_failure_before_issue_exists_keeps_it_pending(client, monkeypatch):
    from fastapi import HTTPException

    from mifal.api import follow_up_routes

    i = seed(client)

    async def no_github(*a, **k):
        raise HTTPException(409, "no GitHub remote")

    monkeypatch.setattr(follow_up_routes, "create_ticket", no_github)
    assert client.post(f"{R}/follow-ups/{i}/ticket").status_code == 409
    assert [x["id"] for x in client.get(f"{R}/follow-ups").json()] == [i]


def test_late_non_http_failure_keeps_ticket_claim(client, monkeypatch):
    from mifal.api import follow_up_routes

    i = seed(client)

    async def late(*a, **k):
        raise RuntimeError("sync failed after the issue was created")

    monkeypatch.setattr(follow_up_routes, "create_ticket", late)
    with pytest.raises(RuntimeError):
        client.post(f"{R}/follow-ups/{i}/ticket")
    assert client.get(f"{R}/follow-ups").json() == []
    assert rows(ctx_of(client).engine)[0].status == "ticket"
