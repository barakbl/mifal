from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import types
from dataclasses import dataclass

import pytest
from sqlmodel import Session

from mifal.agents import parse_frontmatter
from mifal.checks import scan_checks
from mifal.config import load_project
from mifal.db import make_engine
from mifal.explorer import EXPLORER_AGENT, explorer_brief, materialize, repo_slug
from mifal.initialize import seed_repo
from mifal.schemas import DetectedCommand, ExplorerOutput
from mifal.workflows import WorkflowStore


@pytest.fixture(autouse=True)
def _brief_module():
    """S3 owns runtime/brief.py; provide a stand-in only while it does not exist yet."""
    try:
        import mifal.runtime.brief  # noqa: F401
        yield
        return
    except ImportError:
        pass

    @dataclass
    class Brief:
        system_prompt: str
        prompt: str

    mod = types.ModuleType("mifal.runtime.brief")
    mod.Brief = Brief  # type: ignore[attr-defined]
    sys.modules["mifal.runtime.brief"] = mod
    yield
    sys.modules.pop("mifal.runtime.brief", None)


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "widgets"
    root.mkdir()
    seed_repo(load_project(root))
    return load_project(root)


@pytest.fixture
def engine(proj):
    e = make_engine(proj.db_path)
    yield e
    e.dispose()


def sample_output(**kw) -> ExplorerOutput:
    base = dict(
        summary_md="# widgets\n\nA widget shop.",
        stack=["typescript"],
        commands={
            "test": DetectedCommand(command="npm test --silent", confidence="high"),
            "lint": DetectedCommand(command="npm run lint", confidence="medium"),
            "typecheck": DetectedCommand(command="npx tsc --noEmit", confidence="medium"),
        },
        conventions_md="Use named exports.",
        role_notes={"planner": "- tests live in test/", "coder": "- run prettier", "reviewer": "- check a11y"},
        reviewers=["code", "security"],
    )
    base.update(kw)
    return ExplorerOutput(**base)


def run_materialize(proj, engine, tmp_path, out=None):
    step = tmp_path / "step"
    step.mkdir(exist_ok=True)
    return materialize(proj, out or sample_output(), engine, step), step


def test_brief_has_repo_facts(proj):
    root = proj.root
    (root / "package.json").write_text(json.dumps({"name": "widgets", "scripts": {"test": "vitest", "lint": "eslint ."}}))
    (root / "Makefile").write_text("build:\n\techo\ntest:\n\techo\n")
    (root / "pyproject.toml").write_text('[project]\nname="w"\nrequires-python=">=3.11"\n[tool.ruff]\nline-length=100\n')
    (root / "README.md").write_text("# Widgets\nhello")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text("name: CI\njobs:\n  t:\n    steps:\n      - run: npm test\n")
    (root / "src").mkdir()
    (root / "src" / "a.ts").write_text("x")
    (root / "node_modules").mkdir()
    b = explorer_brief(proj)
    assert b.system_prompt.startswith("You are the **Explorer**")
    assert "---" not in b.system_prompt.splitlines()[0]
    for needle in ("vitest", "eslint .", "targets: build, test", "ruff", "requires-python", "CI",
                   "run: npm test", "# Widgets", "src/", "ExplorerOutput"):
        assert needle in b.prompt, needle
    # The absolute `path:` line may itself contain ".mifal" when the temp dir lives under a mifal runtime.
    facts = b.prompt.split("## Your task")[0].replace(str(root), "<root>")
    assert "node_modules" not in b.prompt and ".mifal" not in facts


def test_brief_falls_back_to_seed_when_agent_deleted(proj):
    (proj.agents_dir / EXPLORER_AGENT).unlink()
    assert "Explorer" in explorer_brief(proj).system_prompt


def test_materialize_writes_files(proj, engine, tmp_path):
    res, step = run_materialize(proj, engine, tmp_path)
    assert res.workflow_id == "explored"
    root = proj.root
    for rel in res.files:
        assert (root / rel).is_file(), rel
    assert ".mifal/context/repo.md" in res.files
    repo_md = (root / ".mifal/context/repo.md").read_text()
    assert "A widget shop." in repo_md and "Use named exports." in repo_md and "npm test --silent" in repo_md
    assert (step / "output.md").is_file()
    # checks executable and registered
    with Session(engine) as s:
        paths = {c.path for c in scan_checks(proj, s)}
    assert {"widgets-test.sh", "widgets-lint.sh", "widgets-typecheck.sh"} <= paths
    assert not (proj.checks_dir / "widgets-build.sh").exists()
    for kind in ("test", "lint", "typecheck"):
        assert (proj.checks_dir / f"widgets-{kind}.sh").stat().st_mode & stat.S_IXUSR


@pytest.mark.parametrize("kind,env", [("test", "MIFAL_TEST_CMD"), ("lint", "MIFAL_LINT_CMD"),
                                      ("typecheck", "MIFAL_TYPECHECK_CMD")])
def test_check_scripts_emit_json(proj, engine, tmp_path, kind, env):
    run_materialize(proj, engine, tmp_path)
    script = proj.checks_dir / f"widgets-{kind}.sh"
    for cmd, status in (("true", "pass"), ("echo boom \"q\"; false", "fail"), ("nonexistent-tool-xyz", "fail")):
        r = subprocess.run([str(script)], capture_output=True, text=True, cwd=tmp_path,
                           env={**os.environ, env: cmd})
        data = json.loads(r.stdout)
        assert data["status"] == status and data["summary"]
        assert data["details"]["command"] == cmd and "output_tail" in data["details"]
    assert "not found" in data["summary"]


def test_check_script_default_command_with_quotes(proj, engine, tmp_path):
    out = sample_output(commands={"test": DetectedCommand(command="echo 'it''s' \"ok\"", confidence="high")})
    run_materialize(proj, engine, tmp_path, out)
    r = subprocess.run([str(proj.checks_dir / "widgets-test.sh")], capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if k != "MIFAL_TEST_CMD"})
    data = json.loads(r.stdout)
    assert data["status"] == "pass" and "its" in data["details"]["output_tail"]


def test_tailored_agents(proj, engine, tmp_path):
    res, _ = run_materialize(proj, engine, tmp_path)
    expected = {"agent-planner-widgets.md", "agent-coder-widgets.md", "agent-reviewer-widgets.md",
                "agent-security-widgets.md"}
    assert {p.name for p in proj.agents_dir.glob("*-widgets.md")} == expected
    coder = (proj.agents_dir / "agent-coder-widgets.md").read_text()
    fm = parse_frontmatter(coder)
    assert fm["name"] == "Coder (widgets)" and fm["role"] == "coder" and fm["model"]
    assert "## Repository notes" in coder and "run prettier" in coder
    assert "check a11y" in (proj.agents_dir / "agent-security-widgets.md").read_text()
    assert not (proj.agents_dir / "agent-ui-widgets.md").exists()
    # base file untouched
    assert "Repository notes" not in (proj.agents_dir / "agent-coder.md").read_text()


def test_suggested_workflow_is_inactive_v1(proj, engine, tmp_path):
    res, _ = run_materialize(proj, engine, tmp_path)
    store = WorkflowStore(proj)
    meta = store.meta("explored")
    assert (meta.type, meta.description, meta.active_version) == ("dev", "Suggested by the explorer", None)
    assert [v.version for v in store.versions("explored")] == [1] and store.draft("explored") is None
    assert ".mifal/workflows/explored/versions/v1.yaml" in res.files
    assert store.meta("default").active_version is None  # nothing is ever activated
    draft = store.version("explored", 1).graph
    names = [n.name for n in draft.nodes]
    assert names == ["Start", "Planner", "Coder", "Run tests", "Lint", "Typecheck",
                     "Code review", "Security review", "All reviews", "Done"]
    by_id = {n.id: n for n in draft.nodes}
    ids = set(by_id)
    assert all(e.source in ids and e.target in ids for e in draft.edges)
    assert len({e.id for e in draft.edges}) == len(draft.edges)
    start = by_id["n_start"]
    assert start.feedback_target == "n_code"
    cols = sorted({n.position.x for n in draft.nodes})
    assert all(b - a == 448 for a, b in zip(cols, cols[1:]))
    revs = [n for n in draft.nodes if n.name.endswith(" review")]
    assert len({n.position.x for n in revs}) == 1 and len({n.position.y for n in revs}) == 2
    join = next(n for n in draft.nodes if n.type == "join")
    assert {e.source for e in draft.edges if e.target == join.id} == {r.id for r in revs}
    typecheck = by_id["n_typecheck"]
    assert {by_id[e.target].name for e in draft.edges if e.source == typecheck.id and e.outcome == "pass"} == {
        r.name for r in revs}
    # checks resolved to ids, agents are the tailored ones
    with Session(engine) as s:
        idmap = {c.path: c.id for c in scan_checks(proj, s)}
    assert by_id["n_test"].check_kind == "test" and by_id["n_test"].check_id is None
    assert {"widgets-test.sh", "widgets-lint.sh", "widgets-typecheck.sh"} <= set(idmap)
    assert by_id["n_code"].agent == "agent-coder-widgets.md"
    assert by_id["n_rev_sec"].agent == "agent-security-widgets.md"
    # each check's fail goes back to the coder, with retries
    fails = [e for e in draft.edges if e.outcome == "fail"]
    assert all(e.target == "n_code" and e.max_retries == 3 for e in fails) and len(fails) == 4


def test_draft_without_checks_and_not_activated(proj, engine, tmp_path):
    out = sample_output(commands={}, reviewers=["code"])
    run_materialize(proj, engine, tmp_path, out)
    draft = WorkflowStore(proj).version("explored", 1).graph
    assert [n.name for n in draft.nodes] == ["Start", "Planner", "Coder", "Code review", "All reviews", "Done"]
    assert any(e.source == "n_code" and e.target == "n_rev_code" and e.outcome == "done" for e in draft.edges)
    # never activated: no settings row / active factory mention anywhere
    assert not (proj.mifal_dir / "runtime").exists()


def test_slug_collision_and_overwrite(proj, engine, tmp_path):
    (proj.root / ".mifal" / "context" / "repo.md").write_text("old")
    r1, _ = run_materialize(proj, engine, tmp_path)
    r2, _ = run_materialize(proj, engine, tmp_path)
    r3, _ = run_materialize(proj, engine, tmp_path)
    assert [r1.workflow_id, r2.workflow_id, r3.workflow_id] == ["explored", "explored-2", "explored-3"]
    assert (proj.checks_dir / "widgets-2-test.sh").is_file()
    assert (proj.agents_dir / "agent-coder-widgets-2.md").is_file()
    assert "old" not in (proj.root / ".mifal/context/repo.md").read_text()


def test_slug_from_git_origin(proj):
    subprocess.run(["git", "init", "-q", str(proj.root)], check=True)
    subprocess.run(["git", "-C", str(proj.root), "remote", "add", "origin", "git@github.com:acme/My_Cool.Repo.git"],
                   check=True)
    assert repo_slug(proj) == "my-cool-repo"
