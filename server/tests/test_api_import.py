"""`POST /api/repos/{repo}/workflows` with `source: import`: copy a workflow (+ its agents and checks) between repos."""

from __future__ import annotations

import pytest
from api_helpers import R, add_repo_dir, app_client, ctx_of, stub_factory
from conftest import minimal_graph, wf_body

OTHER = "/api/repos/other"


@pytest.fixture
def api(project, web_dist, tmp_path):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        add_repo_dir(c, tmp_path / "other", "other", github="acme/other")
        yield c


def make_source_workflow(api, wid: str = "shipit") -> dict:
    """In repo `test`: a custom agent + check and a workflow using both."""
    ctx = ctx_of(api)
    (ctx.project.agents_dir / "agent-custom.md").write_text("---\nname: Custom\n---\ncustom prompt\n")
    (ctx.project.checks_dir / "custom.sh").write_text("#!/bin/sh\nexit 0\n")
    check_id = {c["path"]: c["id"] for c in api.get(f"{R}/checks").json()}["custom.sh"]
    body = minimal_graph()
    body["nodes"][1]["agent"] = "agent-custom.md"
    body["nodes"][2]["check_id"] = check_id
    assert api.post(f"{R}/workflows", json=wf_body(wid, "content", graph=body)).status_code == 201
    return body


def import_req(**kw):
    return wf_body(kw.pop("id", "imported"), "import", **{"from_repo": "test", "from_workflow": "shipit", **kw})


def test_import_copies_factory_agents_and_checks_and_remaps_ids(api):
    make_source_workflow(api)
    # shift the target's check ids so a naive copy of check_id would point at the wrong file
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.checks_dir / "aaa-first.sh").write_text("#!/bin/sh\n")
    (ctx_b.project.checks_dir / "bbb-second.sh").write_text("#!/bin/sh\n")
    api.get(f"{OTHER}/checks")

    r = api.post(f"{OTHER}/workflows", json=import_req())
    assert r.status_code == 201
    body = r.json()
    assert body["meta"]["id"] == "imported" and body["latest_version"] == 1 and body["meta"]["active_version"] is None and body["import_skipped"] == []
    assert (ctx_b.project.agents_dir / "agent-custom.md").read_text() == "---\nname: Custom\n---\ncustom prompt\n"
    assert (ctx_b.project.checks_dir / "custom.sh").read_text() == "#!/bin/sh\nexit 0\n"
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    check_node = next(n for n in body["latest"]["nodes"] if n["type"] == "check")
    agent_node = next(n for n in body["latest"]["nodes"] if n["type"] == "agent")
    assert check_node["check_id"] == target_ids["custom.sh"] and agent_node["agent"] == "agent-custom.md"
    assert "imported" in {f["meta"]["id"] for f in api.get(f"{OTHER}/workflows").json()}
    assert "imported" not in {f["meta"]["id"] for f in api.get(f"{R}/workflows").json()}  # the source is untouched


def test_import_keeps_existing_files_with_different_content(api):
    make_source_workflow(api)
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.agents_dir / "agent-custom.md").write_text("target's own version\n")
    (ctx_b.project.checks_dir / "custom.sh").write_text("#!/bin/sh\nexit 1\n")
    body = api.post(f"{OTHER}/workflows", json=import_req()).json()
    assert sorted(body["import_skipped"]) == ["agents/agent-custom.md", "checks/custom.sh"]
    assert (ctx_b.project.agents_dir / "agent-custom.md").read_text() == "target's own version\n"
    assert (ctx_b.project.checks_dir / "custom.sh").read_text() == "#!/bin/sh\nexit 1\n"
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    check_node = next(n for n in body["latest"]["nodes"] if n["type"] == "check")
    assert check_node["check_id"] == target_ids["custom.sh"]  # still remapped to the target's file


def test_import_identical_files_are_not_skipped(api):
    make_source_workflow(api)
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.agents_dir / "agent-custom.md").write_text("---\nname: Custom\n---\ncustom prompt\n")
    assert api.post(f"{OTHER}/workflows", json=import_req()).json()["import_skipped"] == []


def test_import_default_template_between_seeded_repos(api):
    assert api.post(f"{R}/workflows", json=wf_body("tpl", "template")).status_code == 201
    r = api.post(f"{OTHER}/workflows", json=import_req(id="tpl2", from_workflow="tpl"))
    assert r.status_code == 201 and r.json()["import_skipped"] == []
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    ids = {n["check_id"] for n in r.json()["latest"]["nodes"] if n["type"] == "check"}
    assert ids == {target_ids["run-tests.sh"], target_ids["lint.sh"], None}


def test_import_errors(api):
    make_source_workflow(api)
    r = api.post(f"{OTHER}/workflows", json=import_req(from_repo="nope"))
    assert r.status_code == 404 and "nope" in r.json()["detail"]
    r = api.post(f"{OTHER}/workflows", json=import_req(from_workflow="ghost"))
    assert r.status_code == 404 and "ghost" in r.json()["detail"]
    assert api.post(f"{OTHER}/workflows", json=import_req()).status_code == 201
    assert api.post(f"{OTHER}/workflows", json=import_req()).status_code == 409
    assert api.post(f"{OTHER}/workflows", json=import_req(from_repo="Bad Id")).status_code == 422
    assert api.post("/api/repos/nope/workflows", json=import_req()).status_code == 404


def test_other_modes_report_no_skipped_files(api):
    r = api.post(f"{R}/workflows", json=wf_body("e"))
    assert r.json()["import_skipped"] == []


def test_import_a_specific_version(api):
    make_source_workflow(api)
    g2 = minimal_graph()
    g2["nodes"][1]["name"] = "Second"
    assert api.post(f"{R}/workflows/shipit/versions", json={"graph": g2}).status_code == 201
    latest = api.post(f"{OTHER}/workflows", json=import_req(id="from-latest")).json()
    pinned = api.post(f"{OTHER}/workflows", json=import_req(id="from-v1", from_version=1)).json()
    assert latest["latest"]["nodes"][1]["name"] == "Second"
    assert pinned["latest"]["nodes"][1]["name"] == "A" and pinned["latest_version"] == 1
    assert api.post(f"{OTHER}/workflows", json=import_req(id="bad-v", from_version=9)).status_code == 404
