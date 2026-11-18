"""`POST /api/repos/{repo}/factories` with `source: import`: copy a factory (+ its agents and checks) between repos."""

from __future__ import annotations

import pytest

from api_helpers import R, add_repo_dir, app_client, ctx_of, stub_factory
from conftest import minimal_factory

OTHER = "/api/repos/other"


@pytest.fixture
def api(project, web_dist, tmp_path):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        add_repo_dir(c, tmp_path / "other", "other", github="acme/other")
        yield c


def make_source_factory(api, name: str = "shipit") -> dict:
    """In repo `test`: a custom agent + check and a factory using both."""
    ctx = ctx_of(api)
    (ctx.project.agents_dir / "agent-custom.md").write_text("---\nname: Custom\n---\ncustom prompt\n")
    (ctx.project.checks_dir / "custom.sh").write_text("#!/bin/sh\nexit 0\n")
    check_id = {c["path"]: c["id"] for c in api.get(f"{R}/checks").json()}["custom.sh"]
    body = minimal_factory(name)
    body["nodes"][1]["agent"] = "agent-custom.md"
    body["nodes"][2]["check_id"] = check_id
    assert api.post(f"{R}/factories", json={"name": name, "source": "content", "factory": body}).status_code == 201
    return body


def import_req(**kw):
    return {"name": "imported", "source": "import", "from_repo": "test", "from_factory": "shipit", **kw}


def test_import_copies_factory_agents_and_checks_and_remaps_ids(api):
    make_source_factory(api)
    # shift the target's check ids so a naive copy of check_id would point at the wrong file
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.checks_dir / "aaa-first.sh").write_text("#!/bin/sh\n")
    (ctx_b.project.checks_dir / "bbb-second.sh").write_text("#!/bin/sh\n")
    api.get(f"{OTHER}/checks")

    r = api.post(f"{OTHER}/factories", json=import_req())
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "imported" and body["factory"]["name"] == "imported" and body["import_skipped"] == []
    assert (ctx_b.project.agents_dir / "agent-custom.md").read_text() == "---\nname: Custom\n---\ncustom prompt\n"
    assert (ctx_b.project.checks_dir / "custom.sh").read_text() == "#!/bin/sh\nexit 0\n"
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    check_node = next(n for n in body["factory"]["nodes"] if n["type"] == "check")
    agent_node = next(n for n in body["factory"]["nodes"] if n["type"] == "agent")
    assert check_node["check_id"] == target_ids["custom.sh"] and agent_node["agent"] == "agent-custom.md"
    assert "imported" in {f["name"] for f in api.get(f"{OTHER}/factories").json()}
    assert "imported" not in {f["name"] for f in api.get(f"{R}/factories").json()}  # the source is untouched


def test_import_keeps_existing_files_with_different_content(api):
    make_source_factory(api)
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.agents_dir / "agent-custom.md").write_text("target's own version\n")
    (ctx_b.project.checks_dir / "custom.sh").write_text("#!/bin/sh\nexit 1\n")
    body = api.post(f"{OTHER}/factories", json=import_req()).json()
    assert sorted(body["import_skipped"]) == ["agents/agent-custom.md", "checks/custom.sh"]
    assert (ctx_b.project.agents_dir / "agent-custom.md").read_text() == "target's own version\n"
    assert (ctx_b.project.checks_dir / "custom.sh").read_text() == "#!/bin/sh\nexit 1\n"
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    check_node = next(n for n in body["factory"]["nodes"] if n["type"] == "check")
    assert check_node["check_id"] == target_ids["custom.sh"]  # still remapped to the target's file


def test_import_identical_files_are_not_skipped(api):
    make_source_factory(api)
    ctx_b = ctx_of(api, "other")
    (ctx_b.project.agents_dir / "agent-custom.md").write_text("---\nname: Custom\n---\ncustom prompt\n")
    assert api.post(f"{OTHER}/factories", json=import_req()).json()["import_skipped"] == []


def test_import_default_template_between_seeded_repos(api):
    assert api.post(f"{R}/factories", json={"name": "tpl", "source": "template"}).status_code == 201
    r = api.post(f"{OTHER}/factories", json=import_req(name="tpl2", from_factory="tpl"))
    assert r.status_code == 201 and r.json()["import_skipped"] == []
    target_ids = {c["path"]: c["id"] for c in api.get(f"{OTHER}/checks").json()}
    ids = {n["check_id"] for n in r.json()["factory"]["nodes"] if n["type"] == "check"}
    assert ids == {target_ids["run-tests.sh"], target_ids["lint.sh"]}


def test_import_errors(api):
    make_source_factory(api)
    r = api.post(f"{OTHER}/factories", json=import_req(from_repo="nope"))
    assert r.status_code == 404 and "nope" in r.json()["detail"]
    r = api.post(f"{OTHER}/factories", json=import_req(from_factory="ghost"))
    assert r.status_code == 404 and "ghost" in r.json()["detail"]
    assert api.post(f"{OTHER}/factories", json=import_req()).status_code == 201
    assert api.post(f"{OTHER}/factories", json=import_req()).status_code == 409
    assert api.post(f"{OTHER}/factories", json=import_req(from_repo="Bad Id")).status_code == 422
    assert api.post("/api/repos/nope/factories", json=import_req()).status_code == 404


def test_other_modes_report_no_skipped_files(api):
    r = api.post(f"{R}/factories", json={"name": "e", "source": "empty"})
    assert r.json()["import_skipped"] == []
