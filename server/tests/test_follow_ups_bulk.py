"""Follow-ups page (#156): enriched view, bulk close, one ticket from several, the "already fixed" check."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session, select

from mifal.config import load_project
from mifal.db import FollowUp, IssueRow
from mifal.runtime.ports import GitHubError
from mifal.runtime.sync import Syncer


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")

    async def keep_rows(*_a):  # the seeded issues are not in the fake GitHub: a sync pass would delete their rows
        return None

    monkeypatch.setattr(Syncer, "_refresh_closed", keep_rows)
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def seed(c, summary="Rename the helper", **kw) -> int:
    fields = dict(detail="", reviewer="Code review", run_ticket="7", run_seq=2, step_id="05-code-review")
    fields.update(kw)
    with Session(ctx_of(c).engine) as s:
        row = FollowUp(summary=summary, **fields)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def statuses(c) -> dict[int, str]:
    with Session(ctx_of(c).engine) as s:
        return {r.id: r.status for r in s.exec(select(FollowUp)).all()}


def test_view_carries_the_ticket_title_and_the_pr_and_file_links(client):
    github = ctx_of(client).runtime.ports.github
    pr = github.create_pr("mifal/issue-7", "main", "t", "b")
    with Session(ctx_of(client).engine) as s:
        s.add(IssueRow(number=7, title="Add the widget", url="https://github.com/acme/widgets/issues/7"))
        s.commit()
    i = seed(client, pr_number=pr.number, file="src/a.py", line=3)
    client.post(f"{R}/sync")  # a pass between seeding and reading, as happens on a slow machine
    assert client.get(f"{R}/follow-ups").json()[0]["file_url"] is None  # no host lookup unless asked
    no_pr = seed(client, "no pr", run_ticket="99")
    by_id = {v["id"]: v for v in client.get(f"{R}/follow-ups?links=1").json()}
    v = by_id[i]
    assert v["ticket_title"] == "Add the widget"
    assert v["pr_url"] == f"https://github.com/acme/widgets/pull/{pr.number}"
    assert v["file_url"] == f"https://github.com/acme/widgets/blob/{pr.head_sha}/src/a.py#L3"
    assert (by_id[no_pr]["ticket_title"], by_id[no_pr]["pr_url"], by_id[no_pr]["file_url"]) == (None, None, None)


def test_file_link_is_null_when_the_host_cannot_find_the_pr(client):
    with Session(ctx_of(client).engine) as s:
        s.add(IssueRow(number=7, title="T", url="https://github.com/acme/widgets/issues/7"))
        s.commit()
    i = seed(client, pr_number=4040, file="a.py", line=1)
    client.post(f"{R}/sync")  # a pass between seeding and reading, as happens on a slow machine
    v = client.get(f"{R}/follow-ups?links=1").json()[0]
    assert v["id"] == i and v["file_url"] is None and v["pr_url"].endswith("/pull/4040")


def test_bulk_close_is_all_or_nothing(client):
    a, b, done = seed(client, "a"), seed(client, "b"), seed(client, "c", status="closed")
    assert client.post(f"{R}/follow-ups/close", json={"ids": [a, done]}).status_code == 409
    assert client.post(f"{R}/follow-ups/close", json={"ids": [a, 999]}).status_code == 404
    assert statuses(client)[a] == "pending"
    resp = client.post(f"{R}/follow-ups/close", json={"ids": [a, b, a]})
    assert resp.status_code == 200, resp.text
    assert [v["id"] for v in resp.json()] == [a, b] and {v["status"] for v in resp.json()} == {"closed"}
    assert client.get(f"{R}/follow-ups").json() == []
    assert client.post(f"{R}/follow-ups/close", json={"ids": []}).status_code == 422


def test_one_ticket_from_several_lands_in_backlog_and_links_every_item(client):
    a, b = seed(client, "a"), seed(client, "b")
    patched = client.patch(f"{R}/workflows/default", json={"filter_labels": ["tech-debt"]})
    assert patched.status_code == 200, patched.text
    resp = client.post(f"{R}/follow-ups/ticket", json={
        "ids": [a, b], "title": "Tidy up a and b", "body": "- a\n- b <!-- mifal:x -->", "workflow": "default",
    })
    assert resp.status_code == 200, resp.text
    out = resp.json()
    assert out["started"] is False and out["workflow"] == "default"
    cards = {c["number"]: c for c in client.get(f"{R}/workflows/default/board").json()["cards"]}
    assert cards[out["number"]]["column"] == "backlog"
    issue = ctx_of(client).runtime.ports.github.get_issue(out["number"])
    assert issue.title == "Tidy up a and b" and "tech-debt" in issue.labels
    assert "<!--" not in issue.body  # reviewer text cannot pose as a marker
    with Session(ctx_of(client).engine) as s:
        rows = s.exec(select(FollowUp)).all()
    assert {(r.status, r.ticket_number, r.group_ticket) for r in rows} == {("ticket", out["number"], out["number"])}
    assert client.post(f"{R}/follow-ups/ticket", json={"ids": [a], "title": "again"}).status_code == 409


def test_one_ticket_rejects_unknown_and_taken_items_without_touching_the_rest(client):
    a, taken = seed(client, "a"), seed(client, "b", status="ticket")
    assert client.post(f"{R}/follow-ups/ticket", json={"ids": [a, 999], "title": "t"}).status_code == 404
    assert client.post(f"{R}/follow-ups/ticket", json={"ids": [a, taken], "title": "t"}).status_code == 409
    assert statuses(client)[a] == "pending"


def test_one_ticket_failure_puts_every_item_back_to_pending(client, monkeypatch):
    a, b = seed(client, "a"), seed(client, "b")

    def boom(*_a, **_k):
        raise GitHubError("down")

    monkeypatch.setattr(ctx_of(client).runtime.ports.github, "create_issue", boom)
    assert client.post(f"{R}/follow-ups/ticket", json={"ids": [a, b], "title": "t"}).status_code >= 400
    assert statuses(client) == {a: "pending", b: "pending"}


def test_check_fixed_flags_a_missing_file_or_a_line_past_the_end(client):
    root = ctx_of(client).project.root
    (root / "big.py").write_text("one\ntwo\nthree\n")
    import subprocess

    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "add big"], cwd=root, check=True)
    with Session(ctx_of(client).engine) as s:
        s.add(IssueRow(number=7, title="T", state="closed", url="https://github.com/acme/widgets/issues/7"))
        s.add(IssueRow(number=8, title="In flight", state="open", url="https://github.com/acme/widgets/issues/8"))
        s.commit()
    in_flight = seed(client, "in flight", run_ticket="8", file="new-in-pr.py", line=1)
    gone = seed(client, "gone", file="deleted.py", line=4)
    short = seed(client, "short", file="big.py", line=9)
    last = seed(client, "last", file="big.py", line=3)
    present = seed(client, "present", file="README.md", line=1)
    no_file = seed(client, "no file")
    traversal = seed(client, "outside", file="../secret.txt", line=1)
    closed = seed(client, "closed", file="deleted.py", status="closed")
    before = statuses(client)
    resp = client.post(f"{R}/follow-ups/check-fixed", json={"ids": [in_flight, gone, short, last, present, no_file, traversal, closed, 999]})
    assert resp.status_code == 200, resp.text
    flagged = {f["id"]: f["reason"] for f in resp.json()}
    assert set(flagged) == {gone, short}  # not in_flight: its PR may not be merged
    assert "deleted.py" in flagged[gone] and "no longer exists" in flagged[gone]
    assert "3 lines" in flagged[short] and "line 9" in flagged[short]
    assert statuses(client) == before  # the check changes nothing
