"""The idea detail API (#1144): the brief and its versions, files, links, close and reopen, the sketch."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session

from mifal import ideas
from mifal.config import load_project
from mifal.db import IdeaRow, IssueRow, RunRow


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def add(c, text="Offline mode", **kw) -> int:
    r = c.post(f"{R}/ideas", json={"text": text, **kw})
    assert r.status_code == 201, r.text
    return r.json()["idea"]["id"]


def url(n: int, tail: str = "") -> str:
    return f"{R}/ideas/{n}{tail}"


def test_brief_saves_make_versions_and_an_unchanged_save_makes_none(client):
    n = add(client)
    first = client.put(url(n, "/brief"), json={"text": "## Problem\nOne", "by": "grill"}).json()
    assert first["brief"].startswith("## Problem") and first["brief_versions"] == 1
    same = client.put(url(n, "/brief"), json={"text": "## Problem\nOne"}).json()
    assert same["brief_versions"] == 1
    edited = client.put(url(n, "/brief"), json={"text": "## Problem\nTwo"}).json()
    assert edited["brief_versions"] == 2
    versions = client.get(url(n, "/brief/versions")).json()["versions"]
    assert [(v["version"], v["by"]) for v in versions] == [(1, "grill"), (2, "you")]


def test_restore_brings_an_old_version_back_as_a_new_one(client):
    n = add(client)
    client.put(url(n, "/brief"), json={"text": "A"})
    client.put(url(n, "/brief"), json={"text": "B"})
    got = client.post(url(n, "/brief/restore/1")).json()
    assert got["brief"] == "A" and got["brief_versions"] == 3
    assert client.post(url(n, "/brief/restore/9")).status_code == 404


def test_file_upload_serve_and_delete(client):
    n = add(client)
    r = client.post(url(n, "/files"), params={"name": "shot.png"}, content=b"\x89PNG-bytes", headers={"content-type": "image/png"})
    assert r.status_code == 201
    f = r.json()
    assert f["is_image"] is True and f["size"] == 10 and f["name"] == "shot.png"
    got = client.get(url(n, f"/files/{f['id']}"))
    assert got.content == b"\x89PNG-bytes" and got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-type"] == "image/png"
    assert [x["name"] for x in client.get(url(n)).json()["files"]] == ["shot.png"]
    assert client.delete(url(n, f"/files/{f['id']}")).status_code == 204
    assert client.get(url(n, f"/files/{f['id']}")).status_code == 404


def test_a_non_image_downloads_and_the_client_path_is_never_used(client, tmp_path):
    n = add(client)
    f = client.post(url(n, "/files"), params={"name": "../../etc/evil.html"}, content=b"<script>", headers={"content-type": "text/html"}).json()
    assert f["name"] == "evil.html" and f["is_image"] is False
    got = client.get(url(n, f"/files/{f['id']}"))
    assert got.headers["content-type"] == "application/octet-stream"
    assert "attachment" in got.headers["content-disposition"]
    project = ctx_of(client).project
    assert [p.name for p in ideas.ideas_dir(project, n).iterdir() if p.is_file()] and all(
        p.resolve().is_relative_to(ideas.ideas_dir(project, n).resolve()) for p in ideas.ideas_dir(project, n).iterdir()
    )


def test_a_file_over_the_limit_is_413_with_a_next_step(client, monkeypatch):
    monkeypatch.setattr(ideas, "MAX_FILE_BYTES", 100)
    n = add(client)
    r = client.post(url(n, "/files"), params={"name": "big.bin"}, content=b"x" * 101)
    assert r.status_code == 413
    assert "the limit is" in r.json()["detail"] and "next:" in r.json()["detail"]
    assert client.get(url(n)).json()["files"] == []
    assert client.post(url(n, "/files"), params={"name": "e.txt"}, content=b"").status_code == 422


def test_links_are_checked_per_kind(client):
    n, other = add(client), add(client, "Other idea")
    ctx = ctx_of(client)
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=77, title="t", state="open"))
        s.commit()
    ok = lambda body: client.post(url(n, "/links"), json=body)  # noqa: E731
    assert ok({"kind": "url", "target": "https://example.com/x"}).status_code == 201
    assert ok({"kind": "url", "target": "javascript:alert(1)"}).status_code == 422
    assert ok({"kind": "ticket", "target": "#77"}).status_code == 201
    assert ok({"kind": "ticket", "target": "5"}).status_code == 422
    assert ok({"kind": "idea", "target": str(other)}).status_code == 201
    assert ok({"kind": "idea", "target": str(n)}).status_code == 422
    assert ok({"kind": "idea", "target": "999"}).status_code == 422
    assert ok({"kind": "brain", "target": "repos/a/b/note"}).status_code == 201
    assert ok({"kind": "brain", "target": "../secret"}).status_code == 422
    got = ok({"kind": "ticket", "target": "77"}).json()  # a repeat is not stored twice
    assert [(x["kind"], x["target"]) for x in got["links"]] == [("url", "https://example.com/x"), ("ticket", "77"), ("idea", str(other)), ("brain", "repos/a/b/note")]
    assert client.delete(url(n, f"/links/{got['links'][0]['id']}")).status_code == 204
    assert len(client.get(url(n)).json()["links"]) == 3


def test_ticket_state_comes_from_the_issue_cache(client):
    n = add(client)
    client.patch(url(n), json={"maturity": "in_work", "ticket_number": 12})
    assert client.get(url(n)).json()["ticket_state"] is None
    ctx = ctx_of(client)
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=12, title="t", state="open"))
        s.commit()
    assert client.get(url(n)).json()["ticket_state"] == "open"
    with Session(ctx.engine) as s:
        s.get(IssueRow, 12).state = "closed"  # type: ignore[union-attr]
        s.commit()
    got = client.get(url(n)).json()
    assert got["ticket_state"] == "closed" and got["ticket_closed_unmerged"] is True and got["maturity"] == "in_work"  # no auto reopen
    with Session(ctx.engine) as s:
        s.add(RunRow(ticket=12, seq=1, status="succeeded", kind="issue", issue_number=12, pr_state="merged"))
        s.commit()
    got = client.get(url(n)).json()
    assert got["ticket_state"] == "merged" and got["ticket_closed_unmerged"] is False


def test_close_keeps_the_idea_and_reopen_goes_back(client):
    n = add(client)
    closed = client.post(url(n, "/close"), json={"reason": "not now"}).json()
    assert closed["maturity"] == "closed" and closed["closed_reason"] == "not now"
    assert [i["id"] for i in client.get(f"{R}/ideas", params={"include_closed": "true", "q": "offline"}).json()["ideas"]] == [n]
    assert client.post(url(n, "/reopen")).json()["maturity"] == "shaping"
    client.put(url(n, "/brief"), json={"text": "x"})
    client.post(url(n, "/close"), json={})
    again = client.post(url(n, "/reopen")).json()
    assert again["maturity"] == "ready" and again["closed_reason"] is None


def test_reopen_only_a_closed_idea(client):
    n = add(client)
    r = client.post(url(n, "/reopen"))
    assert r.status_code == 409 and "next:" in r.text


def test_idea_link_cli_takes_link_not_url(client):
    from typer.testing import CliRunner

    from mifal.cli import app

    out = CliRunner().invoke(app, ["idea", "link", "--help"]).output
    assert "--link" in out and "--url" in out and "LINK_URL" not in out.split("--url")[1].split("--")[0]


def test_delete_removes_files_links_and_the_folder(client):
    n = add(client)
    client.post(url(n, "/files"), params={"name": "a.txt"}, content=b"hi")
    client.post(url(n, "/links"), json={"kind": "url", "target": "https://example.com"})
    folder = ideas.ideas_dir(ctx_of(client).project, n)
    assert folder.is_dir()
    assert client.delete(url(n)).status_code == 204
    assert not folder.exists()
    ctx = ctx_of(client)
    with Session(ctx.engine) as s:
        assert ideas.files_of(s, n) == [] and ideas.links_of(s, n) == [] and s.get(IdeaRow, n) is None


def test_sketch_round_trip_and_ops_ids_increase(client):
    n = add(client)
    assert client.get(url(n, "/sketch")).json() == {"scene": [], "has_png": False, "drawing": False, "ops_id": 0, "ops": []}
    scene = [{"id": "a", "type": "rectangle", "x": 1, "y": 2}]
    got = client.put(url(n, "/sketch"), json={"scene": scene, "png_b64": "iVBORw0KGgo="}).json()
    assert got["scene"] == scene and got["has_png"] is True
    assert client.get(url(n, "/sketch.png")).headers["content-type"] == "image/png"
    assert client.get(url(n)).json()["has_sketch"] is True
    assert client.put(url(n, "/sketch"), json={"scene": [], "png_b64": "!!"}).json()["has_png"] is False
    assert client.put(url(n, "/sketch"), json={"scene": scene, "png_b64": "!!"}).status_code == 422
    op = {"kind": "rect", "id": "r", "x": 0, "y": 0, "text": "Cart"}
    a = client.post(url(n, "/sketch/ops"), json={"ops": [op], "drawing": True}).json()
    b = client.post(url(n, "/sketch/ops"), json={"ops": [op], "drawing": True}).json()
    assert (a["ops_id"], b["ops_id"], b["drawing"]) == (1, 2, True) and b["ops"][0]["text"] == "Cart"
    done = client.post(url(n, "/sketch/ops"), json={"ops": [], "drawing": False}).json()
    assert done["drawing"] is False and done["ops_id"] == 2


def test_unknown_idea_is_404_everywhere(client):
    for method, tail in (("get", "/brief/versions"), ("post", "/close"), ("post", "/reopen"), ("get", "/sketch")):
        r = getattr(client, method)(url(999, tail), **({"json": {}} if method == "post" else {}))
        assert r.status_code == 404, tail


def test_the_detail_gives_the_ticket_progress_per_ticket(client):
    n = add(client)
    client.patch(url(n), json={"maturity": "in_work", "ticket_number": 123})
    ctx = ctx_of(client)
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=123, title="Address autocomplete", state="open", workflow_id="development"))
        s.add(IssueRow(number=124, title="Second half", state="open"))
        s.add(RunRow(ticket=123, seq=1, status="succeeded", kind="issue", issue_number=123, pr_number=131, pr_state="open"))
        s.commit()
    got = client.get(url(n)).json()
    assert (got["ticket_column"], got["ticket_board"]) == ("In review", "development")
    one = got["tickets"][0]
    assert (one["number"], one["step"], one["pr_number"], one["title"]) == (123, "pr", 131, "Address autocomplete")
    with Session(ctx.engine) as s:
        s.get(IdeaRow, n).ticket_numbers_json = "[123, 124]"  # type: ignore[union-attr]
        s.commit()
    got = client.get(url(n)).json()
    assert [(t["number"], t["step"]) for t in got["tickets"]] == [(123, "pr"), (124, "ticket")]


def test_the_list_carries_file_counts_and_the_ticket_column(client):
    n = add(client)
    client.post(url(n, "/files"), params={"name": "a.png"}, content=b"\x89PNG", headers={"content-type": "image/png"})
    client.post(url(n, "/files"), params={"name": "b.csv"}, content=b"x,y", headers={"content-type": "text/csv"})
    client.patch(url(n), json={"maturity": "in_work", "ticket_number": 5})
    with Session(ctx_of(client).engine) as s:
        s.add(IssueRow(number=5, title="t", state="open"))
        s.commit()
    got = client.get(f"{R}/ideas").json()["ideas"][0]
    assert got["file_count"] == 2 and got["image_count"] == 1
    assert got["ticket_column"] == "Backlog" and got["ticket_state"] == "open"


def test_the_list_costs_the_same_queries_for_one_and_two_hundred_ideas(client):
    from sqlalchemy import event

    def count_queries() -> int:
        engine, seen = ctx_of(client).engine, []
        listener = lambda *a: seen.append(1)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            assert client.get(f"{R}/ideas", params={"include_closed": "true"}).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    first = add(client)
    client.patch(url(first), json={"maturity": "in_work", "ticket_number": 9})
    one = count_queries()
    for i in range(199):
        n = add(client, f"idea {i}")
        client.post(url(n, "/files"), params={"name": "a.txt"}, content=b"x", headers={"content-type": "text/plain"})
        client.patch(url(n), json={"maturity": "in_work", "ticket_number": 100 + i})
    assert count_queries() == one


def test_patch_back_to_closed_can_restore_the_reason(client):
    n = add(client)
    client.post(url(n, "/close"), json={"reason": "not now"})
    out = client.patch(url(n), json={"maturity": "shaping"}).json()
    assert out["maturity"] == "shaping" and out["closed_reason"] is None
    back = client.patch(url(n), json={"maturity": "closed", "closed_reason": "not now"}).json()
    assert back["maturity"] == "closed" and back["closed_reason"] == "not now"
