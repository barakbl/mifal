from __future__ import annotations

import os
import stat
import subprocess
import sys

import yaml
from typer.testing import CliRunner

from mifal.cli import app
from mifal.config import load_project
from mifal.initialize import init_project
from mifal.schemas import Factory


def test_init_layout(tmp_path):
    p = init_project(tmp_path)
    m = tmp_path / ".mifal"
    assert (m / "config.yaml").is_file()
    assert (m / "mifal.db").is_file()
    assert (m / "agents" / "agent-planner.md").is_file()
    assert (m / "factories" / "default" / "factory.yaml").is_file()
    cfg = yaml.safe_load((m / "config.yaml").read_text())
    assert cfg["db_path"] == ".mifal/mifal.db"
    assert cfg["server"] == {"host": "127.0.0.1", "port": 8765}
    assert p.db_path == tmp_path.resolve() / ".mifal" / "mifal.db"


def test_seed_checks_executable_and_emit_valid_json(tmp_path):
    import json

    init_project(tmp_path)
    for name, env in (("run-tests.sh", "MIFAL_TEST_CMD"), ("lint.sh", "MIFAL_LINT_CMD")):
        f = tmp_path / ".mifal" / "checks" / name
        assert f.stat().st_mode & stat.S_IXUSR
        for cmd, status in (("true", "pass"), ("echo boom \"q\"; false", "fail")):
            out = subprocess.run(
                [str(f)], capture_output=True, text=True, cwd=tmp_path, env={**os.environ, env: cmd}
            )
            data = json.loads(out.stdout)
            assert data["status"] == status
            assert isinstance(data["summary"], str) and isinstance(data["details"], dict)


def test_seed_agents_have_frontmatter(tmp_path):
    from mifal.agents import list_agents

    p = init_project(tmp_path)
    ags = {a.file: a for a in list_agents(p)}
    assert {a.name for a in ags.values()} == {
        "Planner", "Coder", "Code Reviewer", "UI Reviewer", "UX Reviewer", "Security Reviewer", "Explorer",
    }
    assert all(a.model == "claude-sonnet-5-5" and a.description for a in ags.values())


def test_seed_agent_roles(tmp_path):
    from mifal.agents import parse_frontmatter

    p = init_project(tmp_path)
    roles = {
        f.name: parse_frontmatter(f.read_text())["role"] for f in p.agents_dir.glob("agent-*.md")
    }
    assert roles == {
        "agent-planner.md": "planner", "agent-coder.md": "coder", "agent-reviewer.md": "reviewer",
        "agent-ui.md": "reviewer", "agent-ux.md": "reviewer", "agent-security.md": "reviewer",
        "agent-explorer.md": "explorer",
    }
    for name in ("reviewer", "ui", "ux", "security"):
        text = (p.agents_dir / f"agent-{name}.md").read_text()
        assert "request_changes" in text and "blocking" in text and "verdict line" not in text


def test_gitignore_and_context_dir(tmp_path):
    p = init_project(tmp_path)
    gi = p.mifal_dir / ".gitignore"
    lines = {ln for ln in gi.read_text().splitlines() if ln and not ln.startswith("#")}
    assert lines == {"runtime/", ".core/", "mifal.db", "mifal.db-*", "factories/*/.draft.yaml"}
    assert (p.mifal_dir / "context").is_dir()
    gi.write_text("mine\n")
    init_project(tmp_path)
    assert gi.read_text() == "mine\n"


def test_default_template_shape(tmp_path):
    from mifal.store import FactoryStore

    p = init_project(tmp_path)
    f: Factory = FactoryStore(p).get("default").factory
    assert [n.name for n in f.nodes] == [
        "Start", "Planner", "Coder", "Run tests", "Lint",
        "Code review", "UI review", "UX review", "Security review", "All reviews", "Done",
    ]
    # one column per layer, 448px apart; the four reviewers share a column (parallel)
    cols = sorted({n.position.x for n in f.nodes})
    assert all(b - a == 448 for a, b in zip(cols, cols[1:]))
    reviewers = [n for n in f.nodes if n.name.endswith(" review")]
    assert len({n.position.x for n in reviewers}) == 1
    by_id = {n.id: n for n in f.nodes}
    lint = next(n for n in f.nodes if n.name == "Lint")
    join = next(n for n in f.nodes if n.type == "join")
    fan_out = [e for e in f.edges if e.source == lint.id and e.outcome == "pass"]
    assert {by_id[e.target].name for e in fan_out} == {r.name for r in reviewers}
    assert {e.source for e in f.edges if e.target == join.id} == {r.id for r in reviewers}
    assert {e.outcome for e in f.edges if e.source == join.id} == {"pass", "fail"}
    start = next(n for n in f.nodes if n.type == "start")
    assert start.feedback_target == "n_code"
    assert all(isinstance(n.check_id, int) for n in f.nodes if n.type == "check")
    ids = {n.id for n in f.nodes}
    assert all(e.source in ids and e.target in ids for e in f.edges)


def test_init_idempotent_preserves_user_edits(tmp_path):
    p = init_project(tmp_path)
    planner = p.agents_dir / "agent-planner.md"
    planner.write_text("custom")
    fy = p.factories_dir / "default" / "factory.yaml"
    mtime = fy.stat().st_mtime_ns
    cfg = p.config_path
    cfg.write_text("db_path: .mifal/mifal.db\nserver: {host: 127.0.0.1, port: 9000}\n")
    init_project(tmp_path)
    assert planner.read_text() == "custom"
    assert fy.stat().st_mtime_ns == mtime
    assert load_project(tmp_path).port == 9000


def test_init_reseeds_only_missing(tmp_path):
    p = init_project(tmp_path)
    (p.agents_dir / "agent-coder.md").unlink()
    init_project(tmp_path)
    assert (p.agents_dir / "agent-coder.md").is_file()


def test_custom_db_path(tmp_path):
    (tmp_path / ".mifal").mkdir()
    (tmp_path / ".mifal" / "config.yaml").write_text("db_path: data/x.db\n")
    p = init_project(tmp_path)
    assert (tmp_path / "data" / "x.db").is_file()
    assert p.host == "127.0.0.1" and p.port == 8765


def test_cli_init(tmp_path):
    r = CliRunner().invoke(app, ["init", "--project", str(tmp_path)])
    assert r.exit_code == 0, r.output
    assert (tmp_path / ".mifal" / "factories" / "default" / "factory.yaml").is_file()


def test_cli_help_lists_commands():
    r = CliRunner().invoke(app, ["--help"])
    assert r.exit_code == 0 and "init" in r.output and "ui" in r.output
    r = CliRunner().invoke(app, ["ui", "--help"])
    assert "--no-open" in r.output and "--reload" in r.output and "--port" in r.output


def test_python_m_entry(tmp_path):
    out = subprocess.run(
        [sys.executable, "-m", "mifal.cli", "version"], capture_output=True, text=True
    )
    assert out.returncode == 0 and out.stdout.strip()
