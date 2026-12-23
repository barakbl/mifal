from __future__ import annotations

import pytest
from mifal.models import current_id
from api_helpers import R


def test_seed_agents_listed(client):
    r = client.get(f"{R}/agents")
    assert r.status_code == 200
    by_file = {a["file"]: a for a in r.json()}
    assert set(by_file) == {
        "agent-planner.md", "agent-coder.md", "agent-reviewer.md",
        "agent-ui.md", "agent-ux.md", "agent-security.md", "agent-explorer.md", "agent-researcher.md", "agent-data.md", "agent-docs.md",
        "agent-einstein.md", "agent-research-planner.md", "agent-researcher-solo.md", "agent-researcher-writer.md",
        "agent-release.md", "agent-migration.md", "agent-spec.md", "agent-manager.md", "agent-designer.md", "agent-scrum-master.md", "agent-challenger.md",
        "agent-challenger.md",
    }
    p = by_file["agent-planner.md"]
    assert p["name"] == "Planner" and p["model"] == current_id("sonnet") and p["description"]


def test_agent_detail(client):
    r = client.get(f"{R}/agents/agent-coder.md")
    assert r.status_code == 200
    d = r.json()
    assert d["file"] == "agent-coder.md" and d["name"] == "Coder"
    assert d["content"].startswith("---\nname: Coder")
    assert "Coder" in d["content"]


def test_agent_fallback_name_and_no_frontmatter(client, project):
    (project.agents_dir / "agent-code-fixer.md").write_text("Just a prompt.\n")
    (project.agents_dir / "agent-broken.md").write_text("---\n: [oops\n---\nbody")
    (project.agents_dir / "agent-partial.md").write_text("---\ndescription: hi\n---\nbody")
    (project.agents_dir / "notes.txt").write_text("ignored")
    by_file = {a["file"]: a for a in client.get(f"{R}/agents").json()}
    assert by_file["agent-code-fixer.md"]["name"] == "Code Fixer"
    assert by_file["agent-code-fixer.md"]["model"] is None
    assert by_file["agent-code-fixer.md"]["description"] == ""
    assert by_file["agent-broken.md"]["name"] == "Broken"
    assert by_file["agent-partial.md"]["name"] == "Partial"
    assert by_file["agent-partial.md"]["description"] == "hi"
    assert "notes.txt" not in by_file


def test_agent_404(client):
    assert client.get(f"{R}/agents/agent-ghost.md").status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "../config.yaml",
        "..%2Fconfig.yaml",
        "%2e%2e/config.yaml",
        "sub/agent-x.md",
        "..%2f..%2f..%2fetc%2fpasswd",
        "agent-planner.txt",
        ".hidden.md",
        "..\\config.yaml",
    ],
)
def test_agent_path_traversal_rejected(client, path):
    r = client.get(f"{R}/agents/{path}")
    assert r.status_code in (400, 404)
    assert "detail" in r.json()
    assert "mifal" not in r.text.lower() or r.status_code != 200


def test_traversal_does_not_leak_file(client, project):
    (project.mifal_dir / "secret.md").write_text("TOP SECRET")
    for p in ("../secret.md", "..%2Fsecret.md"):
        r = client.get(f"{R}/agents/{p}")
        assert "TOP SECRET" not in r.text


def test_agent_symlink_escape_rejected(client, project, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("OUTSIDE")
    (project.agents_dir / "agent-link.md").symlink_to(outside)
    r = client.get(f"{R}/agents/agent-link.md")
    assert r.status_code == 400
    assert "OUTSIDE" not in r.text


def test_checks_seeded(client):
    r = client.get(f"{R}/checks")
    assert r.status_code == 200
    items = r.json()
    assert {c["path"] for c in items} == {"lint.sh", "publish-guard.sh", "publish-stage.sh", "release.sh", "run-tests.sh"}
    c = next(c for c in items if c["path"] == "run-tests.sh")
    assert c["name"] == "run-tests" and c["missing"] is False and c["created_at"]
    assert isinstance(c["id"], int)


def test_check_detail(client):
    items = {c["path"]: c for c in client.get(f"{R}/checks").json()}
    r = client.get(f"{R}/checks/{items['lint.sh']['id']}")
    assert r.status_code == 200
    d = r.json()
    assert d["content"].startswith("#!/usr/bin/env bash")
    assert d["missing"] is False
    assert client.get(f"{R}/checks/99999").status_code == 404
    assert client.get(f"{R}/checks/abc").status_code == 422


def test_checks_scan_new_py_and_sh_ignores_others(client, project):
    before = {c["path"]: c["id"] for c in client.get(f"{R}/checks").json()}
    (project.checks_dir / "types.py").write_text("print('{}')")
    (project.checks_dir / "extra.sh").write_text("echo")
    (project.checks_dir / "README.md").write_text("x")
    (project.checks_dir / ".hidden.sh").write_text("x")
    after = {c["path"]: c["id"] for c in client.get(f"{R}/checks").json()}
    assert set(after) == set(before) | {"types.py", "extra.sh"}
    for k, v in before.items():
        assert after[k] == v  # ids are stable
    # idempotent
    assert {c["path"]: c["id"] for c in client.get(f"{R}/checks").json()} == after


def test_checks_missing_and_reappear(client, project):
    items = {c["path"]: c for c in client.get(f"{R}/checks").json()}
    cid = items["lint.sh"]["id"]
    f = project.checks_dir / "lint.sh"
    content = f.read_text()
    f.unlink()

    items = {c["path"]: c for c in client.get(f"{R}/checks").json()}
    assert items["lint.sh"]["missing"] is True  # never deleted
    assert items["lint.sh"]["id"] == cid
    d = client.get(f"{R}/checks/{cid}").json()
    assert d["missing"] is True and d["content"] is None

    f.write_text(content)
    items = {c["path"]: c for c in client.get(f"{R}/checks").json()}
    assert items["lint.sh"]["missing"] is False and items["lint.sh"]["id"] == cid
    assert client.get(f"{R}/checks/{cid}").json()["content"] == content


def test_check_runs_table_exists(project):
    from sqlalchemy import inspect

    from mifal.db import make_engine

    eng = make_engine(project.db_path)
    assert {"checks", "check_runs"} <= set(inspect(eng).get_table_names())
    eng.dispose()


def test_docs_reviewer_seed_and_release_owns_docs(client):
    docs = client.get(f"{R}/agents/agent-docs.md").json()
    assert docs["name"] == "Docs Reviewer" and docs["content"].startswith("---\nname: Docs Reviewer")
    assert "role: reviewer" in docs["content"] and "nice_to_have" in docs["content"]
    coder = client.get(f"{R}/agents/agent-coder.md").json()
    assert "update those files" not in coder["content"]
    assert "Do not edit `README.md` or `docs/`" in coder["content"]
    release = client.get(f"{R}/agents/agent-release.md").json()
    assert "README.md" in release["content"] and "docs/" in release["content"]
