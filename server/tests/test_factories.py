from __future__ import annotations

import re

import pytest
import yaml

from api_helpers import R
from conftest import minimal_factory

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)$")


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["version"]


def test_default_listed(client):
    r = client.get(f"{R}/factories")
    assert r.status_code == 200
    items = r.json()
    assert [i["name"] for i in items] == ["default"]
    assert items[0]["node_count"] == 11
    assert items[0]["has_draft"] is False
    assert ISO.match(items[0]["updated_at"])


def test_create_empty(client):
    r = client.post(f"{R}/factories", json={"name": "e", "source": "empty"})
    assert r.status_code == 201
    d = r.json()
    assert d["name"] == "e"
    assert d["factory"]["name"] == "e"
    assert d["factory"]["nodes"] == [] and d["factory"]["schema_version"] == 1
    assert d["draft"] is None and d["draft_updated_at"] is None


def test_create_template_resolves_check_ids(client):
    r = client.post(f"{R}/factories", json={"name": "t", "source": "template"})
    assert r.status_code == 201
    f = r.json()["factory"]
    assert f["name"] == "t"
    checks = {c["path"]: c["id"] for c in client.get(f"{R}/checks").json()}
    by_name = {n["name"]: n for n in f["nodes"]}
    assert by_name["Run tests"]["check_id"] == checks["run-tests.sh"]
    assert by_name["Lint"]["check_id"] == checks["lint.sh"]
    fails = [e for e in f["edges"] if e["outcome"] == "fail"]
    assert len(fails) == 3  # Run tests, Lint and the reviewers' Join all loop back to Coder
    assert all(e["target"] == by_name["Coder"]["id"] and e["max_retries"] == 3 for e in fails)


def test_create_copy(client):
    r = client.post(
        f"{R}/factories", json={"name": "c", "source": "copy", "copy_from": "default"}
    )
    assert r.status_code == 201
    d = r.json()
    assert d["factory"]["name"] == "c"
    orig = client.get(f"{R}/factories/default").json()["factory"]
    assert d["factory"]["nodes"] == orig["nodes"] and d["factory"]["edges"] == orig["edges"]


def test_create_content_forces_name(client):
    r = client.post(
        f"{R}/factories",
        json={"name": "k", "source": "content", "factory": minimal_factory("other")},
    )
    assert r.status_code == 201
    assert r.json()["factory"]["name"] == "k"
    assert len(r.json()["factory"]["nodes"]) == 4


def test_create_conflict_and_missing_copy(client):
    assert client.post(f"{R}/factories", json={"name": "default", "source": "empty"}).status_code == 409
    r = client.post(f"{R}/factories", json={"name": "z", "source": "copy", "copy_from": "nope"})
    assert r.status_code == 404
    assert isinstance(r.json()["detail"], str)


@pytest.mark.parametrize("bad", ["", ".x", "-x", "a/b", "a b", "x" * 65, "..", "é"])
def test_create_invalid_name_422(client, bad):
    r = client.post(f"{R}/factories", json={"name": bad, "source": "empty"})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str)


def test_create_bad_source_and_missing_fields_422(client):
    assert client.post(f"{R}/factories", json={"name": "a", "source": "wat"}).status_code == 422
    assert client.post(f"{R}/factories", json={"name": "a", "source": "copy"}).status_code == 422
    assert client.post(f"{R}/factories", json={"name": "a", "source": "content"}).status_code == 422


def test_invalid_url_name_422(client):
    assert client.get(f"{R}/factories/-bad").status_code == 422
    assert client.delete(f"{R}/factories/-bad").status_code == 422
    assert client.put(f"{R}/factories/-bad", json=minimal_factory()).status_code == 422


def test_get_404(client):
    assert client.get(f"{R}/factories/nope").status_code == 404
    assert client.delete(f"{R}/factories/nope").status_code == 404
    assert client.put(f"{R}/factories/nope", json=minimal_factory()).status_code == 404
    assert client.put(f"{R}/factories/nope/draft", json=minimal_factory()).status_code == 404
    assert client.delete(f"{R}/factories/nope/draft").status_code == 404


def test_put_forces_name_and_persists(client, project):
    client.post(f"{R}/factories", json={"name": "p", "source": "empty"})
    r = client.put(f"{R}/factories/p", json=minimal_factory("WRONG", "hello"))
    assert r.status_code == 200
    assert r.json()["factory"]["name"] == "p"
    assert r.json()["factory"]["description"] == "hello"
    on_disk = yaml.safe_load((project.factories_dir / "p" / "factory.yaml").read_text())
    assert on_disk["name"] == "p" and on_disk["schema_version"] == 1
    again = client.get(f"{R}/factories/p").json()["factory"]
    assert again == r.json()["factory"]


def test_put_schema_validation_422(client):
    client.post(f"{R}/factories", json={"name": "p", "source": "empty"})
    bad = minimal_factory()
    bad["nodes"][1]["type"] = "bogus"
    assert client.put(f"{R}/factories/p", json=bad).status_code == 422
    bad = minimal_factory()
    bad["edges"][0]["outcome"] = "maybe"
    assert client.put(f"{R}/factories/p", json=bad).status_code == 422
    bad = minimal_factory()
    bad["schema_version"] = 2
    assert client.put(f"{R}/factories/p", json=bad).status_code == 422
    bad = minimal_factory()
    del bad["nodes"][0]["position"]
    assert client.put(f"{R}/factories/p", json=bad).status_code == 422


def test_yaml_round_trip(client, project):
    f = minimal_factory("rt", "Plan → code ✓")
    client.post(f"{R}/factories", json={"name": "rt", "source": "content", "factory": f})
    got = client.get(f"{R}/factories/rt").json()["factory"]
    assert got["description"] == "Plan → code ✓"
    assert got["nodes"][2]["check_id"] is None
    assert got["nodes"][1]["agent"] is None
    assert got["edges"][1]["label"] == "mifal:fixing" and got["edges"][1]["max_retries"] == 3
    assert got["edges"][0]["max_retries"] is None
    assert got == {**f, "name": "rt"}
    text = (project.factories_dir / "rt" / "factory.yaml").read_text(encoding="utf-8")
    assert "Plan → code ✓" in text  # not escaped


def test_atomic_write_leaves_no_tmp(client, project):
    client.post(f"{R}/factories", json={"name": "a", "source": "empty"})
    client.put(f"{R}/factories/a", json=minimal_factory())
    names = {p.name for p in (project.factories_dir / "a").iterdir()}
    assert names == {"factory.yaml"}


def test_delete(client, project):
    client.post(f"{R}/factories", json={"name": "d", "source": "empty"})
    assert client.delete(f"{R}/factories/d").status_code == 204
    assert not (project.factories_dir / "d").exists()
    assert client.get(f"{R}/factories/d").status_code == 404


def test_list_sorted_by_updated_desc(client, project):
    import os

    for n in ("a", "b"):
        client.post(f"{R}/factories", json={"name": n, "source": "empty"})
    os.utime(project.factories_dir / "a" / "factory.yaml", (1_000_000_000, 1_000_000_000))
    os.utime(project.factories_dir / "b" / "factory.yaml", (1_500_000_000, 1_500_000_000))
    os.utime(project.factories_dir / "default" / "factory.yaml", (1_200_000_000, 1_200_000_000))
    names = [i["name"] for i in client.get(f"{R}/factories").json()]
    assert names == ["b", "default", "a"]
    assert client.get(f"{R}/factories").json()[0]["updated_at"].startswith("2017-07-14")


def test_updated_at_is_file_mtime(client, project):
    import os
    from datetime import datetime, timezone

    ts = 1_700_000_000
    os.utime(project.factories_dir / "default" / "factory.yaml", (ts, ts))
    got = client.get(f"{R}/factories/default").json()["updated_at"]
    assert datetime.fromisoformat(got) == datetime.fromtimestamp(ts, tz=timezone.utc)


def test_corrupt_factory_skipped_in_list_422_on_get(client, project):
    d = project.factories_dir / "bad"
    d.mkdir()
    (d / "factory.yaml").write_text("not: [valid")
    assert "bad" not in [i["name"] for i in client.get(f"{R}/factories").json()]
    assert client.get(f"{R}/factories/bad").status_code == 422


def test_draft_lifecycle(client, project):
    client.post(f"{R}/factories", json={"name": "dr", "source": "empty"})
    draft = minimal_factory("ignored", "draft desc")
    r = client.put(f"{R}/factories/dr/draft", json=draft)
    assert r.status_code == 200
    assert ISO.match(r.json()["draft_updated_at"])
    assert (project.factories_dir / "dr" / ".draft.yaml").is_file()

    d = client.get(f"{R}/factories/dr").json()
    assert d["draft"]["description"] == "draft desc"
    assert d["draft"]["name"] == "dr"
    assert d["draft_updated_at"] == r.json()["draft_updated_at"]
    assert d["factory"]["description"] == ""
    summ = {i["name"]: i for i in client.get(f"{R}/factories").json()}
    assert summ["dr"]["has_draft"] is True and summ["dr"]["node_count"] == 0

    # save promotes: draft deleted
    assert client.put(f"{R}/factories/dr", json=draft).status_code == 200
    assert not (project.factories_dir / "dr" / ".draft.yaml").exists()
    d = client.get(f"{R}/factories/dr").json()
    assert d["draft"] is None and d["draft_updated_at"] is None


def test_draft_delete(client, project):
    client.post(f"{R}/factories", json={"name": "dr", "source": "empty"})
    client.put(f"{R}/factories/dr/draft", json=minimal_factory())
    assert client.delete(f"{R}/factories/dr/draft").status_code == 204
    assert not (project.factories_dir / "dr" / ".draft.yaml").exists()
    assert client.delete(f"{R}/factories/dr/draft").status_code == 204  # idempotent
    assert client.get(f"{R}/factories/dr").json()["draft"] is None


def test_draft_may_be_invalid_graph(client):
    client.post(f"{R}/factories", json={"name": "dr", "source": "empty"})
    f = minimal_factory()
    f["nodes"] = [n for n in f["nodes"] if n["type"] != "start"]  # no start: graph-invalid
    assert client.put(f"{R}/factories/dr/draft", json=f).status_code == 200


def test_delete_factory_removes_draft(client, project):
    client.post(f"{R}/factories", json={"name": "dr", "source": "empty"})
    client.put(f"{R}/factories/dr/draft", json=minimal_factory())
    client.delete(f"{R}/factories/dr")
    assert not (project.factories_dir / "dr").exists()


def test_cors(client):
    r = client.options(
        f"{R}/factories",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    r = client.get("/api/health", headers={"Origin": "http://127.0.0.1:5173"})
    assert r.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    r = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_unknown_api_path_404_json(client):
    r = client.get(f"{R}/nope")
    assert r.status_code == 404 and "detail" in r.json()
