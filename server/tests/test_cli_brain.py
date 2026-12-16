"""`mifal brain rebuild-usage` and `scope-notes` load the project and run (they once built Project() without config)."""

from __future__ import annotations

from pathlib import Path

from cli_helpers import make_git_repo, runner

from mifal import brain
from mifal.cli import app


def test_rebuild_usage_counts_steps(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "vault"))
    repo = make_git_repo(tmp_path / "repo")
    (repo / ".mifal").mkdir(exist_ok=True)
    home = tmp_path / "home"
    result = runner.invoke(app, ["brain", "rebuild-usage", "--repo-dir", str(repo), "--home", str(home)])
    assert result.exit_code == 0, result.output
    assert result.exception is None
    assert "Counted 0 step(s)." in result.output


def test_scope_notes_gets_past_project_loading(tmp_path: Path) -> None:
    repo = make_git_repo(tmp_path / "repo")
    (repo / ".mifal").mkdir(exist_ok=True)
    vault = tmp_path / "vault"
    brain.Vault(vault).ensure()
    result = runner.invoke(
        app,
        ["brain", "scope-notes", "--repo", "o/n", "--repo-dir", str(repo), "--vault", str(vault), "--home", str(tmp_path / "home")],
    )
    assert result.exit_code == 0, result.output
    assert result.exception is None
    assert "Nothing to scope." in result.output
