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
        assert row.detail == "Suggested fix: call it load_x" and (row.file, row.line) == ("a.py", 3)
        assert row.created_at is not None and (row.impact, row.ranked_by) == (None, None)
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


def test_created_not_placed_keeps_the_link_whatever_the_wording(client, monkeypatch):
    from mifal.api import follow_up_routes
    from mifal.api.deps import CreatedNotPlaced

    one, a, b = seed(client), seed(client), seed(client)

    async def placed_badly(*args, **k):
        raise CreatedNotPlaced(502, "the board refused it", 77, "http://x/77", "default")

    monkeypatch.setattr(follow_up_routes, "create_ticket", placed_badly)
    assert client.post(f"{R}/follow-ups/{one}/ticket").status_code == 502
    assert client.post(f"{R}/follow-ups/ticket", json={"ids": [a, b], "title": "T", "body": "B"}).status_code == 502
    got = {r.id: r for r in rows(ctx_of(client).engine)}
    assert [(got[i].ticket_number, got[i].status) for i in (one, a, b)] == [(77, "ticket")] * 3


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


# ---- #155: rank fields, board-aware create, link, filters and sort ---------------------------------------


def test_finding_rank_fields_are_optional_and_validated():
    from pydantic import ValidationError

    from mifal.schemas import Finding

    old = Finding.model_validate({"severity": "nice_to_have", "summary": "x"})
    assert (old.impact, old.effort, old.category) == (None, None, None)
    new = Finding.model_validate({"severity": "nice_to_have", "summary": "x", "impact": "high", "effort": "S", "category": "  Tests  "})
    assert (new.impact, new.effort, new.category) == ("high", "S", "tests")
    assert Finding.model_validate({"severity": "nice_to_have", "summary": "x", "category": "a" * 60}).category == "a" * 24
    for bad in ({"impact": "huge"}, {"effort": "XL"}):
        with pytest.raises(ValidationError):
            Finding.model_validate({"severity": "nice_to_have", "summary": "x", **bad})
    verdict = VerdictOutput.model_validate({"verdict": "approve", "summary": "s", "findings": [{"severity": "nice_to_have", "summary": "x"}]})
    assert verdict.findings[0].impact is None


def test_save_copies_the_rank_the_location_and_the_run(tmp_path):
    ranked = {
        "match": {"node": "Code review"},
        "structured": {
            "verdict": "approve", "summary": "Code review approves the change after reading the whole diff and tests",
            "findings": [
                {"severity": "nice_to_have", "summary": "Rank me", "file": "a.py", "line": 3, "fix": "do it",
                 "impact": "medium", "effort": "M", "category": "tests"},
                {"severity": "nice_to_have", "summary": "Plain"},
            ],
        },
    }

    async def main():
        h = Harness(tmp_path, responses=[ranked])
        await h.rt.start()
        h.issue()
        await h.run_to_idle()
        by = {r.summary: r for r in code_review_rows(h.engine)}
        r = by["Rank me"]
        assert (r.impact, r.effort, r.category, r.ranked_by) == ("medium", "M", "tests", "reviewer")
        assert (r.file, r.line, r.workflow_id) == ("a.py", 3, "default")
        assert r.detail == "Suggested fix: do it"  # the location has its own columns
        assert (by["Plain"].impact, by["Plain"].ranked_by, by["Plain"].file) == (None, None, None)

    asyncio.run(main())


def test_columns_are_added_to_an_old_follow_ups_table(tmp_path):
    from sqlalchemy import create_engine, inspect, text

    from mifal.db import REPO_TABLES, ensure_columns

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as c:
        c.execute(text(
            "CREATE TABLE follow_ups (id INTEGER PRIMARY KEY, summary VARCHAR, detail VARCHAR, reviewer VARCHAR, "
            "run_ticket VARCHAR, run_seq INTEGER, step_id VARCHAR, status VARCHAR, ticket_number INTEGER, "
            "ticket_url VARCHAR, created_at DATETIME)"))
    ensure_columns(engine, REPO_TABLES)
    names = {col["name"] for col in inspect(engine).get_columns("follow_ups")}
    assert {"impact", "effort", "category", "file", "line", "pr_number", "workflow_id", "ranked_by", "group_ticket"} <= names


def ranked(c, summary, impact=None, effort=None, **kw) -> int:
    with Session(ctx_of(c).engine) as s:
        row = FollowUp(summary=summary, reviewer=kw.pop("reviewer", "Code review"), run_ticket="7", run_seq=2,
                       impact=impact, effort=effort, **kw)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def test_filters_and_rank_sort(client):
    old_low = ranked(client, "old low", "low", "S", category="naming")
    high_l = ranked(client, "high L", "high", "L", category="tests", reviewer="Security review")
    high_s = ranked(client, "high S", "high", "S", category="tests")
    med = ranked(client, "med", "medium", "M", category="a11y")
    none = ranked(client, "unranked")
    ids = lambda **q: [i["id"] for i in client.get(f"{R}/follow-ups", params=q).json()]  # noqa: E731
    assert ids() == [none, med, high_s, high_l, old_low]  # newest first, as before
    assert ids(sort="rank") == [high_s, high_l, med, old_low, none]
    assert ids(impact="high", sort="rank") == [high_s, high_l]
    assert ids(reviewer="Security review") == [high_l]
    assert ids(category="Tests", sort="rank") == [high_s, high_l]
    assert ids(impact="low", category="tests") == []
    assert client.get(f"{R}/follow-ups", params={"impact": "huge"}).status_code == 422
    first = client.get(f"{R}/follow-ups", params={"sort": "rank"}).json()[0]
    assert (first["impact"], first["effort"], first["category"]) == ("high", "S", "tests")


def board_cards(client, workflow="default") -> dict[int, dict]:
    return {c["number"]: c for c in client.get(f"{R}/workflows/{workflow}/board").json()["cards"]}


def issue_labels(client, number) -> list[str]:
    return list(ctx_of(client).runtime.ports.github.get_issue(number).labels)


def test_ticket_lands_in_backlog_of_the_chosen_board(client):
    i = seed(client)
    with Session(ctx_of(client).engine) as s:
        row = s.get(FollowUp, i)
        row.pr_number, row.workflow_id = 12, "default"
        s.add(row)
        s.commit()
    patched = client.patch(f"{R}/workflows/default", json={"filter_labels": ["tech-debt"]})
    assert patched.status_code == 200, patched.text
    resp = client.post(f"{R}/follow-ups/{i}/ticket", json={"workflow": "default"})
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["workflow"] == "default" and out["started"] is False
    assert board_cards(client)[out["number"]]["column"] == "backlog"
    labels = issue_labels(client, out["number"])
    assert "tech-debt" in labels and "mifal:wf:default" in labels  # Backlog: the board's label, claimed (no run)
    body = ctx_of(client).runtime.ports.github.get_issue(out["number"]).body
    assert "Pull request: " in body and "#12" in body and "/runs/7/2" in body
    saved = rows(ctx_of(client).engine)[0]
    assert (saved.status, saved.group_ticket) == ("ticket", out["number"])


def test_ticket_with_start_lands_in_ready(client):
    i = seed(client)
    out = client.post(f"{R}/follow-ups/{i}/ticket", json={"workflow": "default", "start": True}).json()
    assert out["started"] is True and out["workflow"] == "default"
    assert board_cards(client)[out["number"]]["column"] == "ready"
    assert "mifal:wf:default" in issue_labels(client, out["number"])  # started: claimed for the board


def test_ticket_workflow_falls_back_to_the_rows_then_the_repo_default(client):
    a, b = seed(client, "a"), seed(client, "b")
    with Session(ctx_of(client).engine) as s:
        s.get(FollowUp, a).workflow_id = "default"
        s.get(FollowUp, b).workflow_id = "gone"  # no longer exists: the repo default
        s.commit()
    assert client.post(f"{R}/follow-ups/{a}/ticket").json()["workflow"] == "default"
    assert client.post(f"{R}/follow-ups/{b}/ticket").json()["workflow"] == "default"
    assert client.post(f"{R}/follow-ups/{seed(client, 'c')}/ticket", json={"workflow": "nope"}).status_code == 404


def test_link_marks_all_or_none(client):
    a, b, closed = seed(client, "a"), seed(client, "b"), seed(client, "c", "closed")
    body = {"ids": [a, b], "issue_number": 41, "issue_url": "https://example.test/issues/41"}
    assert client.post(f"{R}/follow-ups/link", json={**body, "ids": [a, closed]}).status_code == 409
    assert client.post(f"{R}/follow-ups/link", json={**body, "ids": [a, 999]}).status_code == 404
    assert [r.status for r in rows(ctx_of(client).engine) if r.id in (a, b)] == ["pending", "pending"]
    resp = client.post(f"{R}/follow-ups/link", json=body)
    assert resp.status_code == 200, resp.text
    assert [(v["status"], v["ticket_number"], v["group_ticket"]) for v in resp.json()] == [("ticket", 41, 41)] * 2
    assert client.post(f"{R}/follow-ups/link", json=body).status_code == 409


def test_a_ticketed_row_closes_when_its_issue_closes(client):
    a = seed(client, "a")
    out = client.post(f"{R}/follow-ups/{a}/ticket", json={"workflow": "default"}).json()
    linked = seed(client, "b")
    client.post(f"{R}/follow-ups/link", json={"ids": [linked], "issue_number": out["number"]})
    client.post(f"{R}/sync")
    assert {r.status for r in rows(ctx_of(client).engine)} == {"ticket"}  # still open
    ctx_of(client).runtime.ports.github.close_issue(out["number"])
    client.post(f"{R}/sync")
    assert {r.status for r in rows(ctx_of(client).engine)} == {"closed"}
