"""The ideas API: capture, notes, patch, search and filters, one repo at a time (R72)."""

from __future__ import annotations

import pytest
from api_helpers import R, add_repo_dir, app_client
from cli_helpers import make_git_repo

from mifal.config import load_project


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def add(c, text, **kw):
    r = c.post(f"{R}/ideas", json={"text": text, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_capture_stores_the_text_as_the_first_note_and_suggests_tags(client):
    out = add(client, "Fix the broken phone button")
    idea = out["idea"]
    assert idea["title"] == "Fix the broken phone button"
    assert idea["maturity"] == "spark" and idea["status"] == "active" and idea["source_kind"] == "page"
    assert [n["text"] for n in idea["notes"]] == ["Fix the broken phone button"]
    assert out["suggested_tags"] and idea["tags"] == out["suggested_tags"]


def test_explicit_tags_replace_the_suggestions(client):
    out = add(client, "Fix the broken phone button", tags=["Mine"], source_kind="cli")
    assert out["idea"]["tags"] == ["mine"] and out["suggested_tags"] == []
    assert out["idea"]["source_kind"] == "cli"


def test_blank_text_is_422_with_a_message(client):
    r = client.post(f"{R}/ideas", json={"text": "   "})
    assert r.status_code == 422 and "write something" in r.json()["detail"]
    assert client.get(f"{R}/ideas").json()["ideas"] == []


def test_notes_are_appended_and_unknown_idea_is_404(client):
    n = add(client, "one")["idea"]["id"]
    r = client.post(f"{R}/ideas/{n}/notes", json={"text": "two"})
    assert r.status_code == 201
    assert [x["text"] for x in client.get(f"{R}/ideas/{n}").json()["notes"]] == ["one", "two"]
    assert client.get(f"{R}/ideas/999").status_code == 404
    assert client.post(f"{R}/ideas/999/notes", json={"text": "x"}).status_code == 404
    assert client.patch(f"{R}/ideas/999", json={"status": "parked"}).status_code == 404


def test_patch_changes_maturity_status_tags_and_ticket(client):
    n = add(client, "one", tags=[])["idea"]["id"]
    r = client.patch(f"{R}/ideas/{n}", json={"maturity": "in_work", "ticket_number": 123, "status": "needs_you", "tags": ["UI", "ui", "x"]})
    assert r.status_code == 200
    got = r.json()
    assert (got["maturity"], got["ticket_number"], got["status"], got["tags"]) == ("in_work", 123, "needs_you", ["ui", "x"])
    assert client.patch(f"{R}/ideas/{n}", json={"maturity": "bogus"}).status_code == 422


def test_search_filters_and_closed(client):
    a = add(client, "Dark mode for the board", tags=["ui"])["idea"]["id"]
    add(client, "Backup the database", tags=["infra"])
    client.post(f"{R}/ideas/{a}/notes", json={"text": "maybe a purple theme"})
    ids = lambda q: [i["title"] for i in client.get(f"{R}/ideas", params=q).json()["ideas"]]  # noqa: E731
    assert ids({"q": "PURPLE dark"}) == ["Dark mode for the board"]
    assert ids({"q": "infra"}) == ["Backup the database"]
    assert ids({"tag": "ui"}) == ["Dark mode for the board"]
    assert ids({"q": "nothing like it"}) == []
    client.patch(f"{R}/ideas/{a}", json={"maturity": "closed"})
    assert ids({}) == ["Backup the database"]
    assert len(ids({"include_closed": "true"})) == 2
    assert client.get(f"{R}/ideas").json()["starter_tags"][0] == "ui"


def test_ideas_never_cross_repos(client, tmp_path):
    add(client, "only in test")
    add_repo_dir(client, make_git_repo(tmp_path / "other"), "other")
    assert client.get("/api/repos/other/ideas").json()["ideas"] == []
    assert len(client.get(f"{R}/ideas").json()["ideas"]) == 1


def test_two_hundred_ideas_come_back_in_one_call(client):
    for i in range(200):
        add(client, f"idea number {i}", tags=[])
    ideas = client.get(f"{R}/ideas").json()["ideas"]
    assert len(ideas) == 200 and ideas[0]["title"] == "idea number 199"


def test_ready_is_suggested_after_three_notes_and_the_owner_confirms_it(client):
    idea = add(client, "Offline mode")["idea"]
    assert idea["ready_suggested"] is False
    for t in ("works on a plane", "cache the board"):
        r = client.post(f"{R}/ideas/{idea['id']}/notes", json={"text": t})
    assert r.json()["ready_suggested"] is True
    done = client.patch(f"{R}/ideas/{idea['id']}", json={"maturity": "ready"}).json()
    assert done["maturity"] == "ready" and done["ready_suggested"] is False


def test_close_reopen_and_blank_title(client):
    idea = add(client, "Dark mode")["idea"]
    url = f"{R}/ideas/{idea['id']}"
    assert client.patch(url, json={"maturity": "closed"}).json()["maturity"] == "closed"
    assert client.patch(url, json={"maturity": "spark"}).json()["maturity"] == "spark"
    assert client.patch(url, json={"title": "   "}).status_code == 422


def test_delete_is_permanent_and_takes_the_notes(client):
    idea = add(client, "Throwaway")["idea"]
    url = f"{R}/ideas/{idea['id']}"
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(f"{R}/ideas").json()["ideas"] == []
