"""Per-repo workflow endpoints (docs/workflows.md §6): CRUD, immutable versions, publish/activate, drafts, deletes,
per-workflow boards, move + claim."""

from __future__ import annotations

import re

import pytest
import yaml
from api_helpers import R, StubRuntime, add_issue, app_client, ctx_of, stub_factory
from conftest import minimal_graph, wf_body

from mifal.runtime.engine import IssueClaimedElsewhere, WorkflowInactive
from mifal.workflows import WorkflowStore

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)$")


def wf_dir(project, wid):
    return project.mifal_dir / "workflows" / wid


def template_graph(client) -> dict:
    """A graph that passes activation (the seeded dev template, via an API copy)."""
    return client.get(f"{R}/workflows/default").json()["latest"]


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["version"]


def test_seeded_default_listed(client):
    items = client.get(f"{R}/workflows").json()
    assert [i["meta"]["id"] for i in items] == ["default"]
    d = items[0]
    assert d["meta"]["type"] == "dev" and d["meta"]["name"] == "Development"
    assert d["latest_version"] == 1 and d["node_count"] == 22 and d["has_draft"] is False
    assert d["counts"]["workflow"] == "default"


def test_list_sorted_active_first_then_name(client):
    client.post(f"{R}/workflows", json=wf_body("zeta", "template"))
    client.post(f"{R}/workflows", json=wf_body("alpha", "template"))
    assert client.put(f"{R}/workflows/zeta/active", json={"version": 1}).status_code == 200
    ids = [(i["meta"]["id"], i["meta"]["active_version"]) for i in client.get(f"{R}/workflows").json()]
    # active ones first (default is auto-activated on add, zeta by hand), inactive after, by name
    active = [i for i, v in ids if v]
    inactive = [i for i, v in ids if not v]
    assert ids == [(i, v) for i, v in ids if v] + [(i, v) for i, v in ids if not v]
    assert "zeta" in active and inactive == ["alpha"]


def test_create_empty_has_a_draft_and_no_version(client, project):
    r = client.post(f"{R}/workflows", json=wf_body("e"))
    assert r.status_code == 201
    d = r.json()
    assert d["meta"]["id"] == "e" and d["meta"]["active_version"] is None and d["meta"]["type"] == "dev"
    assert ISO.match(d["meta"]["created_at"])
    assert d["latest_version"] is None and d["versions"] == [] and d["latest"] is None
    assert d["has_draft"] is True
    assert [n["type"] for n in d["draft"]["nodes"]] == ["start", "end"]
    assert (wf_dir(project, "e") / "workflow.yaml").is_file()
    assert not (wf_dir(project, "e") / "versions").exists() or not list((wf_dir(project, "e") / "versions").iterdir())


def test_create_template_resolves_check_ids(client):
    r = client.post(f"{R}/workflows", json=wf_body("t", "template"))
    assert r.status_code == 201
    d = r.json()
    assert d["latest_version"] == 1 and d["meta"]["active_version"] is None
    g = d["latest"]
    checks = {c["path"]: c["id"] for c in client.get(f"{R}/checks").json()}
    by_name = {n["name"]: n for n in g["nodes"]}
    assert by_name["Run tests"]["check_id"] == checks["run-tests.sh"]
    assert by_name["Lint"]["check_id"] == checks["lint.sh"]


def test_create_template_for_input_type(client):
    r = client.post(f"{R}/workflows", json={**wf_body("inp", "template"), "type": "input"})
    assert r.status_code == 201
    assert [n["type"] for n in r.json()["latest"]["nodes"]][0] == "start"


def test_create_template_for_custom_type_is_422(client):
    assert client.post("/api/workflow-types", json={"name": "Ops", "icon": "wrench", "color": "teal"}).status_code == 201
    r = client.post(f"{R}/workflows", json={**wf_body("o", "template"), "type": "ops"})
    assert r.status_code == 422 and "template" in r.json()["detail"]
    # ...but an empty workflow of a custom type is fine
    assert client.post(f"{R}/workflows", json={**wf_body("o2", "empty"), "type": "ops"}).status_code == 201


def test_create_unknown_type_422(client):
    r = client.post(f"{R}/workflows", json={**wf_body("x"), "type": "nope"})
    assert r.status_code == 422 and "type" in r.json()["detail"]


def test_create_copy_uses_latest_version(client):
    r = client.post(f"{R}/workflows", json=wf_body("c", "copy", copy_from="default"))
    assert r.status_code == 201
    d = r.json()
    assert d["latest_version"] == 1 and d["meta"]["active_version"] is None
    assert d["latest"] == template_graph(client)


def test_create_content(client):
    r = client.post(f"{R}/workflows", json=wf_body("k", "content", graph=minimal_graph()))
    assert r.status_code == 201
    d = r.json()
    assert d["latest_version"] == 1 and len(d["latest"]["nodes"]) == 4 and d["node_count"] == 4


def test_create_conflict_and_missing_copy(client):
    r = client.post(f"{R}/workflows", json=wf_body("default"))
    assert r.status_code == 409
    r = client.post(f"{R}/workflows", json=wf_body("z", "copy", copy_from="nope"))
    assert r.status_code == 404 and isinstance(r.json()["detail"], str)


@pytest.mark.parametrize("bad", ["", ".x", "-x", "a/b", "a b", "x" * 65, "..", "é", "UP"])
def test_create_invalid_id_422(client, bad):
    r = client.post(f"{R}/workflows", json=wf_body(bad))
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_create_validation_422(client):
    assert client.post(f"{R}/workflows", json={**wf_body("a"), "source": "wat"}).status_code == 422
    assert client.post(f"{R}/workflows", json=wf_body("a", "copy")).status_code == 422
    assert client.post(f"{R}/workflows", json=wf_body("a", "content")).status_code == 422
    assert client.post(f"{R}/workflows", json={**wf_body("a"), "description": ""}).status_code == 422
    assert client.post(f"{R}/workflows", json={**wf_body("a"), "name": "n" * 81}).status_code == 422
    body = wf_body("a")
    del body["description"]
    assert client.post(f"{R}/workflows", json=body).status_code == 422


def test_invalid_url_id_422_and_get_404(client):
    assert client.get(f"{R}/workflows/-bad").status_code == 422
    assert client.get(f"{R}/workflows/nope").status_code == 404
    assert client.delete(f"{R}/workflows/nope").status_code == 404
    assert client.patch(f"{R}/workflows/nope", json={"name": "x"}).status_code == 404
    assert client.put(f"{R}/workflows/nope/draft", json=minimal_graph()).status_code == 404
    assert client.get(f"{R}/workflows/nope/versions/1").status_code == 404
    assert client.put(f"{R}/workflows/nope/active", json={"version": 1}).status_code == 404


def test_patch_meta(client, project):
    client.post(f"{R}/workflows", json=wf_body("p", "template"))
    assert client.post("/api/workflow-types", json={"name": "Ops", "icon": "wrench", "color": "teal"}).status_code == 201
    r = client.patch(f"{R}/workflows/p", json={
        "name": "Renamed", "description": "New one-liner", "type": "ops", "filter_labels": ["bug", "p1"],
    })
    assert r.status_code == 200
    m = r.json()["meta"]
    assert (m["id"], m["name"], m["description"], m["type"], m["filter_labels"]) == (
        "p", "Renamed", "New one-liner", "ops", ["bug", "p1"]
    )
    on_disk = yaml.safe_load((wf_dir(project, "p") / "workflow.yaml").read_text())
    assert on_disk["name"] == "Renamed" and on_disk["filter_labels"] == ["bug", "p1"]
    # partial patch leaves the rest alone
    r = client.patch(f"{R}/workflows/p", json={"name": "Again"})
    assert r.json()["meta"]["description"] == "New one-liner" and r.json()["meta"]["filter_labels"] == ["bug", "p1"]
    assert r.json()["meta"]["backlog"] == "labeled"  # the default: only tickets claimed for the board (#522)
    r = client.patch(f"{R}/workflows/p", json={"backlog": "all"})
    assert r.json()["meta"]["backlog"] == "all" and r.json()["meta"]["name"] == "Again"
    assert client.patch(f"{R}/workflows/p", json={"backlog": "some"}).status_code == 422
    assert client.patch(f"{R}/workflows/p", json={"type": "nope"}).status_code == 422
    assert client.patch(f"{R}/workflows/p", json={"name": ""}).status_code == 422
    # versions are untouched by meta edits
    assert client.get(f"{R}/workflows/p").json()["latest_version"] == 1


# -- versions ----------------------------------------------------------------------------------


def test_publish_numbers_versions_and_never_rewrites(client, project):
    client.post(f"{R}/workflows", json=wf_body("v", "content", graph=minimal_graph()))
    v1_file = wf_dir(project, "v") / "versions" / "v1.yaml"
    v1_text = v1_file.read_text()
    g2 = minimal_graph()
    g2["nodes"][1]["name"] = "Second"
    r = client.post(f"{R}/workflows/v/versions", json={"graph": g2, "note": "second", "activate": False})
    assert r.status_code == 201
    d = r.json()
    assert [(v["version"], v["note"]) for v in d["versions"]] == [(1, None), (2, "second")]
    assert d["latest_version"] == 2 and d["latest"]["nodes"][1]["name"] == "Second"
    assert d["meta"]["active_version"] is None  # not activated
    assert v1_file.read_text() == v1_text  # immutable
    assert (wf_dir(project, "v") / "versions" / "v2.yaml").is_file()
    # old versions stay readable, unchanged
    v1 = client.get(f"{R}/workflows/v/versions/1").json()
    assert v1["version"] == 1 and v1["graph"]["nodes"][1]["name"] == "A"
    assert client.get(f"{R}/workflows/v/versions/2").json()["note"] == "second"
    assert client.get(f"{R}/workflows/v/versions/3").status_code == 404
    assert client.get(f"{R}/workflows/v/versions/0").status_code == 422


def test_publish_deletes_the_draft(client, project):
    client.post(f"{R}/workflows", json=wf_body("v", "content", graph=minimal_graph()))
    assert client.put(f"{R}/workflows/v/draft", json=minimal_graph()).status_code == 200
    assert (wf_dir(project, "v") / ".draft.yaml").is_file()
    d = client.post(f"{R}/workflows/v/versions", json={"graph": minimal_graph()}).json()
    assert d["has_draft"] is False and d["draft"] is None
    assert not (wf_dir(project, "v") / ".draft.yaml").exists()


def test_publish_first_version_of_an_empty_workflow(client):
    client.post(f"{R}/workflows", json=wf_body("e"))
    d = client.post(f"{R}/workflows/e/versions", json={"graph": minimal_graph()}).json()
    assert d["latest_version"] == 1 and d["has_draft"] is False


def test_publish_and_activate_valid_graph(client, project):
    client.post(f"{R}/workflows", json=wf_body("a", "template"))
    d = client.post(
        f"{R}/workflows/a/versions", json={"graph": template_graph(client), "note": "go", "activate": True}
    ).json()
    assert d["latest_version"] == 2 and d["meta"]["active_version"] == 2
    assert WorkflowStore(project).meta("a").active_version == 2


def test_publish_activate_invalid_is_422_and_writes_nothing(client, project):
    client.post(f"{R}/workflows", json=wf_body("a", "template"))
    client.put(f"{R}/workflows/a/draft", json=minimal_graph())  # an unsaved draft must survive too
    r = client.post(f"{R}/workflows/a/versions", json={"graph": minimal_graph(), "activate": True})
    assert r.status_code == 422
    body = r.json()
    assert isinstance(body["detail"], str) and body["issues"]
    assert any(i["severity"] == "error" for i in body["issues"])
    d = client.get(f"{R}/workflows/a").json()
    assert d["latest_version"] == 1 and d["meta"]["active_version"] is None and d["has_draft"] is True
    assert not (wf_dir(project, "a") / "versions" / "v2.yaml").exists()
    # without `activate` the same graph publishes fine (a work in progress is allowed)
    assert client.post(f"{R}/workflows/a/versions", json={"graph": minimal_graph()}).status_code == 201


def test_publish_schema_validation_422(client):
    client.post(f"{R}/workflows", json=wf_body("p"))
    bad = minimal_graph()
    bad["nodes"][1]["type"] = "bogus"
    assert client.post(f"{R}/workflows/p/versions", json={"graph": bad}).status_code == 422
    bad = minimal_graph()
    bad["edges"][0]["outcome"] = "maybe"
    assert client.post(f"{R}/workflows/p/versions", json={"graph": bad}).status_code == 422
    bad = minimal_graph()
    del bad["nodes"][0]["position"]
    assert client.post(f"{R}/workflows/p/versions", json={"graph": bad}).status_code == 422
    assert client.post(f"{R}/workflows/p/versions", json={"graph": minimal_graph(), "note": "n" * 501}).status_code == 422
    assert client.get(f"{R}/workflows/p").json()["latest_version"] is None


def test_publish_to_unknown_workflow_404(client):
    assert client.post(f"{R}/workflows/nope/versions", json={"graph": minimal_graph()}).status_code == 404


def test_restore_copies_a_version_into_the_draft(client, project):
    client.post(f"{R}/workflows", json=wf_body("r", "content", graph=minimal_graph()))
    g2 = minimal_graph()
    g2["nodes"][1]["name"] = "Second"
    client.post(f"{R}/workflows/r/versions", json={"graph": g2})
    r = client.post(f"{R}/workflows/r/versions/1/restore")
    assert r.status_code == 200
    d = r.json()
    assert d["has_draft"] is True and ISO.match(d["draft_updated_at"])
    assert d["draft"]["nodes"][1]["name"] == "A"
    assert d["latest_version"] == 2 and d["latest"]["nodes"][1]["name"] == "Second"  # the versions themselves unchanged
    assert (wf_dir(project, "r") / ".draft.yaml").is_file()
    assert client.post(f"{R}/workflows/r/versions/9/restore").status_code == 404


def test_set_active_and_deactivate(client, project):
    client.post(f"{R}/workflows", json=wf_body("s", "template"))
    r = client.put(f"{R}/workflows/s/active", json={"version": 1})
    assert r.status_code == 200 and r.json()["meta"]["active_version"] == 1
    assert WorkflowStore(project).meta("s").active_version == 1
    r = client.put(f"{R}/workflows/s/active", json={"version": None})
    assert r.status_code == 200 and r.json()["meta"]["active_version"] is None
    assert WorkflowStore(project).meta("s").active_version is None
    assert client.put(f"{R}/workflows/s/active", json={"version": 5}).status_code == 404
    assert client.put(f"{R}/workflows/s/active", json={"version": 0}).status_code == 422
    assert client.put(f"{R}/workflows/s/active", json={}).status_code in (200, 422)  # omitted = null: deactivate


def test_set_active_invalid_version_is_422_with_issues(client):
    client.post(f"{R}/workflows", json=wf_body("s", "content", graph=minimal_graph()))
    r = client.put(f"{R}/workflows/s/active", json={"version": 1})
    assert r.status_code == 422
    assert r.json()["issues"] and isinstance(r.json()["detail"], str)
    assert client.get(f"{R}/workflows/s").json()["meta"]["active_version"] is None


# -- drafts ------------------------------------------------------------------------------------


def test_draft_lifecycle(client, project):
    client.post(f"{R}/workflows", json=wf_body("dr", "content", graph=minimal_graph()))
    draft = minimal_graph()
    draft["nodes"][1]["name"] = "Edited"
    r = client.put(f"{R}/workflows/dr/draft", json=draft)
    assert r.status_code == 200 and ISO.match(r.json()["draft_updated_at"])
    assert (wf_dir(project, "dr") / ".draft.yaml").is_file()
    d = client.get(f"{R}/workflows/dr").json()
    assert d["draft"]["nodes"][1]["name"] == "Edited"
    assert d["draft_updated_at"] == r.json()["draft_updated_at"]
    assert d["latest"]["nodes"][1]["name"] == "A"
    summ = {i["meta"]["id"]: i for i in client.get(f"{R}/workflows").json()}
    assert summ["dr"]["has_draft"] is True and summ["dr"]["latest_version"] == 1


def test_a_draft_keeps_in_autonomous_on_agent_and_check_nodes_and_refuses_another_value(client):
    """#1526: an optional field; a workflow without it loads with the default (null)."""
    client.post(f"{R}/workflows", json=wf_body("ia", "content", graph=minimal_graph()))
    plain = client.get(f"{R}/workflows/ia").json()["latest"]
    assert all(n.get("in_autonomous") is None for n in plain["nodes"] if n["type"] in ("agent", "check"))
    draft = minimal_graph()
    draft["nodes"][1]["in_autonomous"] = "ticket"
    draft["nodes"][2]["in_autonomous"] = "gate"
    assert client.put(f"{R}/workflows/ia/draft", json=draft).status_code == 200
    saved = client.get(f"{R}/workflows/ia").json()["draft"]["nodes"]
    assert (saved[1]["in_autonomous"], saved[2]["in_autonomous"]) == ("ticket", "gate")
    draft["nodes"][1]["in_autonomous"] = "later"
    bad = client.put(f"{R}/workflows/ia/draft", json=draft)
    assert bad.status_code == 422 and "in_autonomous" in str(bad.json()["detail"])


def test_draft_delete_is_idempotent(client, project):
    client.post(f"{R}/workflows", json=wf_body("dr"))
    client.put(f"{R}/workflows/dr/draft", json=minimal_graph())
    assert client.delete(f"{R}/workflows/dr/draft").status_code == 204
    assert not (wf_dir(project, "dr") / ".draft.yaml").exists()
    assert client.delete(f"{R}/workflows/dr/draft").status_code == 204
    assert client.get(f"{R}/workflows/dr").json()["draft"] is None


def test_draft_may_be_a_graph_invalid_for_activation(client):
    client.post(f"{R}/workflows", json=wf_body("dr"))
    g = minimal_graph()
    g["nodes"] = [n for n in g["nodes"] if n["type"] != "start"]
    assert client.put(f"{R}/workflows/dr/draft", json=g).status_code == 200


def test_draft_schema_validation_422(client):
    client.post(f"{R}/workflows", json=wf_body("dr"))
    bad = minimal_graph()
    bad["nodes"][1]["type"] = "bogus"
    assert client.put(f"{R}/workflows/dr/draft", json=bad).status_code == 422


def test_atomic_writes_leave_no_tmp(client, project):
    client.post(f"{R}/workflows", json=wf_body("a", "content", graph=minimal_graph()))
    client.put(f"{R}/workflows/a/draft", json=minimal_graph())
    client.post(f"{R}/workflows/a/versions", json={"graph": minimal_graph()})
    names = {p.name for p in (wf_dir(project, "a")).iterdir()}
    assert names == {"workflow.yaml", "versions"}
    assert {p.name for p in (wf_dir(project, "a") / "versions").iterdir()} == {"v1.yaml", "v2.yaml"}


def test_yaml_round_trip(client, project):
    g = minimal_graph()
    g["nodes"][1]["name"] = "Plan → code ✓"
    client.post(f"{R}/workflows", json=wf_body("rt", "content", graph=g))
    got = client.get(f"{R}/workflows/rt/versions/1").json()["graph"]
    assert got["nodes"][1]["name"] == "Plan → code ✓"
    assert got["edges"][1]["label"] == "mifal:fixing" and got["edges"][1]["max_retries"] == 3
    assert got["nodes"][2]["check_id"] is None
    assert "Plan → code ✓" in (wf_dir(project, "rt") / "versions" / "v1.yaml").read_text(encoding="utf-8")


def test_corrupt_workflow_skipped_in_list(client, project):
    d = wf_dir(project, "bad")
    d.mkdir(parents=True)
    (d / "workflow.yaml").write_text("not: [valid")
    assert "bad" not in [i["meta"]["id"] for i in client.get(f"{R}/workflows").json()]


# -- delete ------------------------------------------------------------------------------------


def test_delete_inactive_unclaimed(client, project):
    client.post(f"{R}/workflows", json=wf_body("d", "template"))
    client.put(f"{R}/workflows/d/draft", json=minimal_graph())
    assert client.delete(f"{R}/workflows/d").status_code == 204
    assert not wf_dir(project, "d").exists()
    assert client.get(f"{R}/workflows/d").status_code == 404
    assert "d" not in [i["meta"]["id"] for i in client.get(f"{R}/workflows").json()]


def test_delete_active_is_409_workflow_active(client, project):
    client.post(f"{R}/workflows", json=wf_body("d", "template"))
    client.put(f"{R}/workflows/d/active", json={"version": 1})
    r = client.delete(f"{R}/workflows/d")
    assert r.status_code == 409 and r.json()["reason"] == "workflow_active"
    assert wf_dir(project, "d").exists()
    client.put(f"{R}/workflows/d/active", json={"version": None})
    assert client.delete(f"{R}/workflows/d").status_code == 204


def test_delete_claimed_is_409_workflow_claimed(client, project):
    from sqlmodel import Session

    from mifal.db import IssueRow

    client.post(f"{R}/workflows", json=wf_body("d", "template"))
    ctx = ctx_of(client)
    add_issue(ctx.engine, 5)
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, 5)
        row.workflow_id = "d"
        s.add(row)
        s.commit()
    r = client.delete(f"{R}/workflows/d")
    assert r.status_code == 409 and r.json()["reason"] == "workflow_claimed"
    assert wf_dir(project, "d").exists()
    # a closed issue's leftover claim does not block deleting
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, 5)
        row.state = "closed"
        s.add(row)
        s.commit()
    assert client.delete(f"{R}/workflows/d").status_code == 204


# -- repo settings -----------------------------------------------------------------------------


def test_settings_default_workflow_must_exist(client):
    r = client.put(f"{R}/settings", json={"default_workflow": "nope"})
    assert r.status_code == 422 and "nope" in r.json()["detail"]
    r = client.put(f"{R}/settings", json={"default_workflow": "default"})
    assert r.status_code == 200 and r.json()["overrides"]["default_workflow"] == "default"
    r = client.put(f"{R}/settings", json={"default_workflow": None})
    assert r.status_code == 200 and r.json()["overrides"]["default_workflow"] is None


def test_removed_endpoints_are_gone(client):
    assert client.get(f"{R}/factories").status_code == 404
    assert client.get(f"{R}/board").status_code == 404
    assert client.put(f"{R}/runtime/active-factory", json={"name": "default"}).status_code == 404


def test_cors(client):
    r = client.options(
        f"{R}/workflows",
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


# -- events ------------------------------------------------------------------------------------


def _events(client, fn):
    """Events published on the bus while `fn()` runs."""
    bus = client.app.state.hub.bus
    q = bus.subscribe()
    try:
        fn()
        out = []
        while not q.empty():
            out.append(q.get_nowait())
        return out
    finally:
        bus.unsubscribe(q)


def test_workflow_changes_publish_events(client):
    ev = _events(client, lambda: client.post(f"{R}/workflows", json=wf_body("ev")))
    assert {"type": "workflows", "repo": "test"} in ev
    ev = _events(client, lambda: client.patch(f"{R}/workflows/ev", json={"name": "N"}))
    assert {"type": "workflows", "repo": "test"} in ev
    ev = _events(client, lambda: client.post(f"{R}/workflows/ev/versions", json={"graph": minimal_graph()}))
    assert {"type": "workflows", "repo": "test"} in ev
    ev = _events(client, lambda: client.delete(f"{R}/workflows/ev"))
    assert {"type": "workflows", "repo": "test"} in ev


# -- boards, move, claim (stub engine) ---------------------------------------------------------


@pytest.fixture
def stub(project, web_dist):
    holder: list[StubRuntime] = []
    with app_client(project, web_dist, runtime_factory=stub_factory(holder)) as c:
        yield c, holder[-1]


def test_move_ready_needs_a_workflow(stub):
    c, rt = stub
    r = c.post(f"{R}/issues/5/move", json={"to": "ready"})
    assert r.status_code == 422
    assert c.post(f"{R}/issues/5/move", json={"to": "ready", "workflow": "nope"}).status_code == 404
    assert rt.calls == []


def test_move_and_claim_call_the_engine(stub):
    c, rt = stub
    c.post(f"{R}/workflows", json=wf_body("other", "template"))
    c.put(f"{R}/workflows/other/active", json={"version": 1})
    add_issue(ctx_of(c).engine, 5)
    r = c.post(f"{R}/issues/5/move", json={"to": "ready", "workflow": "default", "before": 3})
    assert r.status_code == 200 and r.json()["workflow"] == "default"
    kind, (number, req) = rt.calls[-1]
    assert kind == "move" and number == 5 and (req.to, req.workflow, req.before) == ("ready", "default", 3)
    assert c.post(f"{R}/issues/5/claim", json={"workflow": "other"}).status_code == 204
    assert rt.calls[-1] == ("claim", (5, "other"))
    assert c.post(f"{R}/issues/5/claim", json={"workflow": "nope"}).status_code == 404
    assert c.post(f"{R}/issues/5/claim", json={}).status_code == 422


def test_claim_and_move_conflicts_map_to_409(stub):
    c, rt = stub
    rt.errors["move"] = IssueClaimedElsewhere("other")
    r = c.post(f"{R}/issues/5/move", json={"to": "ready", "workflow": "default"})
    assert r.status_code == 409 and r.json()["reason"] == "claimed" and r.json()["owner"] == "other"
    rt.errors["move"] = WorkflowInactive("default")
    r = c.post(f"{R}/issues/5/move", json={"to": "ready", "workflow": "default"})
    assert r.status_code == 409 and r.json()["reason"] == "workflow_inactive"
    rt.errors["claim"] = WorkflowInactive("default")
    r = c.post(f"{R}/issues/5/claim", json={"workflow": "default"})
    assert r.status_code == 409 and r.json()["reason"] == "workflow_inactive"
    rt.errors["claim"] = LookupError("issue #5 not found")
    assert c.post(f"{R}/issues/5/claim", json={"workflow": "default"}).status_code == 404


def test_board_of_inactive_workflow_is_409(stub):
    c, _ = stub
    c.post(f"{R}/workflows", json=wf_body("off", "template"))
    r = c.get(f"{R}/workflows/off/board")
    assert r.status_code == 409 and r.json()["reason"] == "workflow_inactive"
    assert c.get(f"{R}/workflows/nope/board").status_code == 404


def test_two_workflows_have_isolated_boards(stub):
    c, _ = stub
    ctx = ctx_of(c)
    c.post(f"{R}/workflows", json=wf_body("second", "template"))
    c.put(f"{R}/workflows/second/active", json={"version": 1})
    from sqlmodel import Session

    from mifal.db import IssueRow

    add_issue(ctx.engine, 1, labels=["mifal:ready"])
    add_issue(ctx.engine, 2, labels=["mifal:ready"])
    add_issue(ctx.engine, 3)
    with Session(ctx.engine) as s:
        for n, wf in ((1, "default"), (2, "second")):
            row = s.get(IssueRow, n)
            row.workflow_id = wf
            s.add(row)
        s.commit()

    def cards(wf):
        board = c.get(f"{R}/workflows/{wf}/board").json()
        assert board["workflow"] == wf
        return {card["number"] for card in board["cards"]}

    first, second = cards("default"), cards("second")
    assert 1 in first and 2 not in first
    assert 2 in second and 1 not in second
    assert 3 not in first and 3 not in second  # unclaimed: on the Triage page only
    summ = {i["meta"]["id"]: i for i in c.get(f"{R}/workflows").json()}
    assert summ["default"]["counts"]["workflow"] == "default" and summ["second"]["counts"]["workflow"] == "second"
