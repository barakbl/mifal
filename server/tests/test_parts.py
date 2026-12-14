"""Parts of a repo and the coverage plan (#797). Reads files only: no command runs."""

from __future__ import annotations

import json
from pathlib import Path

from mifal import parts
from mifal.schemas import DetectedCommand

WEB_CMDS = {
    "lint": DetectedCommand(command="cd web && npm run lint", confidence="high"),
    "typecheck": DetectedCommand(command="cd web && npm run typecheck", confidence="high"),
    "test": DetectedCommand(command="(cd server && uv run pytest -q) && (cd web && npm test)", confidence="high"),
}


def make_repo(root: Path, *, ruff: bool = False, mypy: bool = False) -> Path:
    (root / "web").mkdir(parents=True)
    (root / "web" / "package.json").write_text(json.dumps({
        "scripts": {"lint": "oxlint", "typecheck": "tsc -b --noEmit", "test": "vitest"}, "devDependencies": {"typescript": "5"},
    }))
    (root / "web" / "tsconfig.json").write_text("{}")
    (root / "server").mkdir()
    extra = "\n[tool.ruff]\nline-length = 100\n" if ruff else ""
    extra += "\n[tool.mypy]\nstrict = true\n" if mypy else ""
    (root / "server" / "pyproject.toml").write_text('[project]\nname = "srv"\n' + extra)
    (root / "server" / "app.py").write_text("print('hi')\n")
    (root / "scripts").mkdir()
    (root / "scripts" / "tool.py").write_text("print(1)\n")
    (root / "scripts" / "run.sh").write_text("echo hi\n")
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("# a\n")
    return root


def row(rows, part, kind, language=None):
    return next(r for r in rows if r.part == part and r.kind == kind and (language is None or r.language == language))


def test_detects_manifest_parts_and_loose_scripts(tmp_path):
    found = {(p.dir, p.language) for p in parts.detect_parts(make_repo(tmp_path))}
    assert found == {("web", "TypeScript"), ("server", "Python"), ("scripts", "Python"), ("scripts", "Shell")}


def test_detects_go_and_rust_and_skips_vendored_folders(tmp_path):
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "go.mod").write_text("module x\n")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "Cargo.toml").write_text("[package]\nname='x'\n")
    (tmp_path / "node_modules" / "dep").mkdir(parents=True)
    (tmp_path / "node_modules" / "dep" / "package.json").write_text("{}")
    found = {(p.dir, p.language) for p in parts.detect_parts(tmp_path)}
    assert found == {("svc", "Go"), ("lib", "Rust")}
    rows = parts.plan_coverage(tmp_path, {})
    assert row(rows, "svc", "lint").command == "go vet ./..." and row(rows, "svc", "lint").source == "baseline"
    assert row(rows, "lib", "lint").command.startswith("cargo clippy")


def test_python_without_ruff_config_gets_the_pyflakes_baseline(tmp_path):
    rows = parts.plan_coverage(make_repo(tmp_path), WEB_CMDS)
    lint = row(rows, "server", "lint")
    assert (lint.source, lint.language) == ("baseline", "Python")
    assert lint.command.startswith("uvx ruff check --select F") and lint.command.endswith("server")
    assert row(rows, "scripts", "lint", "Python").source == "baseline"
    web = row(rows, "web", "lint")
    assert (web.source, web.command) == ("repo", "npm run lint")  # the agent's `cd web && ...` covers the web part
    assert row(rows, "web", "typecheck").source == "repo"


def test_repo_commands_are_split_per_part(tmp_path):
    rows = parts.plan_coverage(make_repo(tmp_path), WEB_CMDS)
    assert row(rows, "server", "test").command == "uv run pytest -q" and row(rows, "server", "test").source == "repo"
    assert row(rows, "web", "test").command == "npm test"
    assert row(rows, "scripts", "test", "Python").source == "none"


def test_ruff_config_switches_to_uv_run_ruff(tmp_path):
    rows = parts.plan_coverage(make_repo(tmp_path, ruff=True), WEB_CMDS)
    lint = row(rows, "server", "lint")
    assert lint.command.startswith("uv run ruff check") and parts.run_dir(lint) == "server"


def test_python_typecheck_only_when_mypy_or_pyright_is_configured(tmp_path):
    rows = parts.plan_coverage(make_repo(tmp_path / "a"), WEB_CMDS)
    tc = row(rows, "server", "typecheck")
    assert tc.source == "none" and tc.note == "Python: no type checker"
    rows = parts.plan_coverage(make_repo(tmp_path / "b", mypy=True), WEB_CMDS)
    assert row(rows, "server", "typecheck").command == "uv run mypy ."


def test_typescript_part_without_scripts_uses_oxlint_and_tsc(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "package.json").write_text("{}")
    (tmp_path / "app" / "tsconfig.json").write_text("{}")
    rows = parts.plan_coverage(tmp_path, {})
    assert row(rows, "app", "lint").command.startswith("npx oxlint")
    assert row(rows, "app", "typecheck").command == "npx tsc --noEmit -p tsconfig.json"


def test_manifest_scripts_count_as_repo_commands(tmp_path):
    rows = parts.plan_coverage(make_repo(tmp_path), {})
    assert (row(rows, "web", "lint").source, row(rows, "web", "lint").command) == ("repo", "npm run lint")


def test_notes_name_parts_without_a_linter_or_tests(tmp_path):
    notes = parts.coverage_notes(parts.plan_coverage(make_repo(tmp_path), WEB_CMDS))
    assert any(n.startswith("server/ (Python) has no linter configured: the Lint step uses ruff's pyflakes rules") for n in notes)
    assert any("scripts/ (Python) has no tests configured" in n for n in notes)


def test_table_lists_part_by_kind_with_sources(tmp_path):
    table = parts.coverage_table_md(parts.plan_coverage(make_repo(tmp_path), WEB_CMDS))
    assert "| server | Python | baseline | none | repo |" in table
    assert "| web | TypeScript | repo | repo | repo |" in table


def test_split_command_handles_subshells_and_prefix_flags():
    assert parts.split_command("(cd a && x) && (cd b && y)") == [("a", "x"), ("b", "y")]
    assert parts.split_command("npm --prefix web run lint") == [("web", "npm run lint")]
    assert parts.split_command("make lint") == [(".", "make lint")]
