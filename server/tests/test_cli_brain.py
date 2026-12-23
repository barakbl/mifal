"""`mifal brain rebuild-usage` and `scope-notes` load the project and run (they once built Project() without config)."""

from __future__ import annotations

from pathlib import Path

from cli_helpers import make_git_repo, runner, sh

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


def _registered(tmp_path: Path, monkeypatch) -> Path:
    from cli_helpers import add_repo

    monkeypatch.setenv(brain.ENV_DIR, str(tmp_path / "vault"))
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    repo = make_git_repo(tmp_path / "repo")
    add_repo(repo, "demo")
    sh("git", "remote", "add", "origin", "https://github.com/acme/demo.git", cwd=repo)
    monkeypatch.chdir(repo)
    return repo


def _feedback_files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "vault" / "raw" / "feedback").glob("*.md"))


def test_remember_with_mifal_stopped_writes_and_says_so(tmp_path: Path, monkeypatch) -> None:
    _registered(tmp_path, monkeypatch)
    args = ["brain", "remember", "Keep the Ideas page different", "--why", "on purpose", "--path", "web/", "--url", "http://127.0.0.1:9"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "not running" in result.output and "Knowledge page" in result.output
    (f,) = _feedback_files(tmp_path)
    assert "kind_note: decision" in f.read_text() and "repo: acme/demo" in f.read_text()
    again = runner.invoke(app, args)
    assert again.exit_code == 0 and "Already in the brain" in again.output
    assert len(_feedback_files(tmp_path)) == 1


def test_remember_json_and_dry_run(tmp_path: Path, monkeypatch) -> None:
    import json

    _registered(tmp_path, monkeypatch)
    dry = runner.invoke(app, ["brain", "remember", "A thing", "--dry-run", "--url", "http://127.0.0.1:9"])
    assert dry.exit_code == 0 and "A thing" in dry.output and _feedback_files(tmp_path) == []
    res = runner.invoke(app, ["brain", "remember", "A thing", "--json", "--url", "http://127.0.0.1:9"])
    doc = json.loads(res.stdout)
    assert res.exit_code == 0 and doc["schema"] == 1 and doc["status"] == "written" and doc["mifal_running"] is False


def test_remember_is_refused_for_agents_and_outside_a_repo(tmp_path: Path, monkeypatch) -> None:
    _registered(tmp_path, monkeypatch)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    res = runner.invoke(app, ["brain", "remember", "x"])
    assert res.exit_code == 5 and "error:" in res.output and "next:" in res.output
    monkeypatch.delenv("MIFAL_AGENT")
    monkeypatch.chdir(tmp_path)
    res = runner.invoke(app, ["brain", "remember", "x"])
    assert res.exit_code != 0 and "error:" in res.output and "next:" in res.output
    assert _feedback_files(tmp_path) == []
    res = runner.invoke(app, ["brain", "remember", "x", "--repo", "nope"])
    assert res.exit_code == 4 and "error:" in res.output and "next:" in res.output
