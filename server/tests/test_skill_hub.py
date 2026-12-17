"""skills-hub.ai as a skill source (#158): search, import, failures leave nothing behind."""

from __future__ import annotations

import hashlib
import json
import urllib.error
from pathlib import Path

import pytest
from api_helpers import app_client
from fastapi.testclient import TestClient

from mifal import skill_hub
from mifal import skills as skills_mod
from mifal.config import Project
from mifal.runtime.agent_fake import FakeAgentRunner

MD = "---\nname: Hub PDF\ndescription: Fills PDFs\n---\n\nFill it.\n"


def _bundle(files: dict[str, str] | None = None, version: str = "1.1.0", digest: str = "dg1") -> dict:
    files = files if files is not None else {"SKILL.md": MD, "ref/a.md": "ref"}
    return {"slug": "pdf", "version": version, "contentDigest": digest,
            "files": [{"path": p, "contents": c, "sha256": hashlib.sha256(c.encode()).hexdigest()} for p, c in files.items()]}


class Hub:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.routes: dict[str, object] = {}

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        for prefix, val in self.routes.items():
            if prefix in url:
                if isinstance(val, Exception):
                    raise val
                return val if isinstance(val, bytes) else json.dumps(val).encode()
        raise AssertionError(f"unexpected {url}")


@pytest.fixture
def hub(monkeypatch) -> Hub:
    h = Hub()
    monkeypatch.setattr(skill_hub, "http_get", h)
    return h


@pytest.fixture(autouse=True)
def fake_agents(monkeypatch):
    monkeypatch.setattr(skills_mod, "agent_factory", lambda: FakeAgentRunner())


@pytest.fixture
def client(project: Project, web_dist: Path):
    with app_client(project, web_dist) as c:
        yield c


def _import(client: TestClient, *slugs: str):
    return client.post("/api/skills/import", json={"source": {"kind": "hub"}, "picks": list(slugs)})


def _ids(client: TestClient) -> set[str]:
    return {s["id"] for s in client.get("/api/skills").json()}


def test_search_maps_results(client, hub):
    hub.routes["/skills?"] = {"data": [
        {"id": "x", "slug": "pdf", "name": "pdf", "description": "Fill\nPDFs", "latestVersion": "1.0.4",
         "author": {"username": "bob"}, "externalSource": {"name": "Sci"}, "installCount": 12},
        {"id": "y", "name": "no slug"}, {"slug": "../bad"}], "cursor": "20", "hasMore": True}
    r = client.get("/api/skills/hub/search", params={"q": " pdf "})
    assert r.status_code == 200
    body = r.json()
    assert body["has_more"] is True
    assert body["results"] == [{"slug": "pdf", "name": "pdf", "description": "Fill PDFs", "version": "1.0.4",
                                "author": "bob", "source_name": "Sci", "installs": 12}]
    assert "q=pdf" in hub.urls[0]


def test_search_short_query_makes_no_request(client, hub):
    assert client.get("/api/skills/hub/search", params={"q": "p"}).json() == {"results": [], "has_more": False}
    assert hub.urls == []


def test_search_no_match(client, hub):
    hub.routes["/skills?"] = {"data": [], "cursor": None, "hasMore": False}
    assert client.get("/api/skills/hub/search", params={"q": "zzqq"}).json()["results"] == []


@pytest.mark.parametrize("failure", [
    urllib.error.URLError("down"), b"not json", b"[]", b'{"data": "x"}'])
def test_search_failures_are_readable_errors(client, hub, monkeypatch, failure):
    if isinstance(failure, Exception):  # go through the real client so the mapping is covered
        monkeypatch.setattr(skill_hub, "http_get", skill_hub._default_get)
        monkeypatch.setattr(skill_hub.urllib.request.OpenerDirector, "open", lambda *a, **k: (_ for _ in ()).throw(failure))
    else:
        hub.routes["/skills?"] = failure
    r = client.get("/api/skills/hub/search", params={"q": "pdf"})
    assert r.status_code >= 400 and "skills-hub.ai" in r.json()["detail"]


@pytest.mark.parametrize("code,text", [(500, "HTTP 500"), (429, "rate limiting")])
def test_http_errors(monkeypatch, code, text):
    def boom(*a, **k):
        raise urllib.error.HTTPError("u", code, "x", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(skill_hub.urllib.request.OpenerDirector, "open", boom)
    with pytest.raises(skills_mod.SkillSourceError, match=text):
        skill_hub._default_get(skill_hub.HUB_BASE + "/skills?q=pdf")


def test_import_stores_a_hub_skill(client, hub):
    hub.routes["/skills/pdf/install-bundle"] = _bundle()
    r = _import(client, "pdf")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["failed"] == [] and len(out["imported"]) == 1
    view = out["imported"][0]
    assert view["source_kind"] == "hub" and view["source"] == {"slug": "pdf"} and view["pin"].startswith("1.1.0:")
    detail = client.get(f"/api/skills/{view['id']}").json()
    assert {f["path"] for f in detail["files"]} == {"SKILL.md", "ref/a.md"}
    assert view["id"] in _ids(client)
    # importing the same bundle again changes nothing
    again = _import(client, "pdf").json()
    assert again["imported"] == [] and len(again["unchanged"]) == 1


def _bad_sha() -> dict:
    b = _bundle()
    b["files"][0]["sha256"] = "0" * 64
    return b


def _bundles():
    big = {"SKILL.md": MD, "big.bin": "x" * (skills_mod.MAX_SKILL_BYTES + 1)}
    return [
        ("no skill md", _bundle({"README.md": "x"})),
        ("traversal", _bundle({"SKILL.md": MD, "../evil": "x"})),
        ("oversize", _bundle(big)),
        ("bad sha", _bad_sha()),
        ("no files", {"version": "1", "files": []}),
        ("not an object", [1]),
    ]


@pytest.mark.parametrize("name,bundle", _bundles(), ids=[n for n, _ in _bundles()])
def test_import_failures_change_nothing(client, hub, name, bundle):
    before = _ids(client)
    hub.routes["/install-bundle"] = bundle
    r = _import(client, "pdf")
    assert r.status_code >= 400 or r.json()["failed"], r.text
    if r.status_code == 200:
        assert r.json()["imported"] == [] and r.json()["failed"][0]["error"]
    assert _ids(client) == before



def test_import_of_a_hub_copy_of_a_builtin_is_refused_without_a_request(client, hub):
    before = _ids(client)
    r = _import(client, "good-bad-ugly")
    assert r.status_code == 200 and r.json()["imported"] == []
    assert "already built in" in r.json()["failed"][0]["error"]
    assert hub.urls == [] and _ids(client) == before


def test_import_unreachable_and_bad_slug(client, hub):
    before = _ids(client)
    hub.routes["/install-bundle"] = skills_mod.SkillSourceError("skills-hub.ai could not be reached. Nothing was changed.")
    r = _import(client, "pdf", "bad slug!")
    assert r.status_code == 200 and r.json()["imported"] == [] and len(r.json()["failed"]) == 2
    assert "could not be reached" in r.json()["failed"][0]["error"]
    assert _ids(client) == before


def test_update_check_and_refetch(client, hub):
    hub.routes["/install-bundle"] = _bundle()
    sid = _import(client, "pdf").json()["imported"][0]["id"]
    first = skills_mod.refetch("hub", {"slug": "pdf"}).pin
    assert first.startswith("1.1.0:")
    hub.routes["/install-bundle"] = _bundle(version="1.2.0")
    second = skills_mod.refetch("hub", {"slug": "pdf"}).pin
    assert second.startswith("1.2.0:") and second != first
    home = client.app.state.hub.home
    status = skills_mod.check_updates(home, [sid])[0]
    assert status.status == "available" and status.latest_pin == second


def test_fake_mode(client, monkeypatch):
    from mifal.runtime.build import FAKE_ENV

    monkeypatch.setenv(FAKE_ENV, "1")
    hits = client.get("/api/skills/hub/search", params={"q": "pdf"}).json()["results"]
    assert [h["slug"] for h in hits] == ["hub-pdf-helper"]
    assert _import(client, "hub-pdf-helper").json()["imported"][0]["source_kind"] == "hub"
