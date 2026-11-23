"""Fixes from the reviews of the brain PR: search scope before LIMIT, migration redaction, hooks skip mifal's agents."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mifal import brain, brain_index, brain_migration
from mifal.brain import Vault
from mifal.config import load_project
from mifal.knowledge import KnowledgeStore
from mifal.runtime import agent_sdk
from mifal.schemas import BrainApproveRequest, LearningDraft

from test_runner_sdk import agent_request

A = "acme/app"
PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "mifal-brain" / "scripts"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def _merge(vault: Vault, files: dict[str, str]) -> None:
    vault.ensure_pending()
    for rel, text in files.items():
        p = vault.worktree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    vault.commit_pending("x")
    vault.approve(BrainApproveRequest(accepted=[r[:-3] for r in files]))


def _note(repo: str, title: str, body: str) -> str:
    return brain.make_note({"type": "gotcha", "repos": [repo], "sources": []}, f"# {title}\n\n{body}")


def test_scoped_search_is_not_crowded_out_by_other_repos(vault: Vault) -> None:
    files = {f"repos/other/repo/gotchas/n{i}.md": _note("other/repo", f"Timeout {i}", "timeout timeout timeout") for i in range(60)}
    files[f"repos/{A}/gotchas/mine.md"] = _note(A, "Mine", "a long text that mentions a timeout only once among many words")
    _merge(vault, files)
    hits = brain_index.search(vault, "timeout", A, limit=5)
    assert [h.path for h in hits] == [f"repos/{A}/gotchas/mine.md"]
    assert len(brain_index.search(vault, "timeout", limit=5)) == 5  # unscoped still honours the limit


def test_scoped_search_treats_like_wildcards_literally(vault: Vault) -> None:
    _merge(vault, {
        "repos/acme/a_b/x.md": _note("acme/a_b", "Mine", "needle"),
        "repos/acme/aXb/x.md": _note("acme/aXb", "Not mine", "needle"),
    })
    assert [h.path for h in brain_index.search(vault, "needle", "acme/a_b")] == ["repos/acme/a_b/x.md"]


def test_migration_redacts_allowed_env_values(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal import envvars

    secret = "super-secret-value-123"
    monkeypatch.setattr(envvars, "allowed_env", lambda project: {"MY_VAR": secret})
    project = load_project(tmp_path / "proj")
    KnowledgeStore(project).add_drafts([LearningDraft(title=f"Token {secret}", body_md=f"use {secret}", destination="memory")], None)
    brain_migration.migrate_brain(project, vault, A)
    raw = "".join(p.read_text(encoding="utf-8") for p in (vault.path / "raw").rglob("*.md"))
    assert raw and secret not in raw


def test_mifal_agents_are_marked_for_the_brain_hooks(tmp_path: Path) -> None:
    env = agent_sdk.build_options(agent_request(tmp_path)).env
    assert env["MIFAL_AGENT"] == "1"


def _git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{A}.git"], cwd=path, check=True)
    return path


@pytest.mark.parametrize("script", ["session_start.py", "session_end.py"])
def test_brain_hooks_do_nothing_for_mifal_agents(tmp_path: Path, brain_dir: Path, script: str) -> None:
    hub = brain_dir / "repos" / A / "_hub.md"
    hub.parent.mkdir(parents=True)
    hub.write_text("# Hub\n\nUse uv.\n", encoding="utf-8")
    repo = _git_repo(tmp_path / "work")
    event = json.dumps({"cwd": str(repo), "session_id": "abc123", "transcript_path": str(tmp_path / "t.jsonl")})
    base = {k: v for k, v in os.environ.items() if k != "MIFAL_AGENT"} | {"MIFAL_BRAIN_DIR": str(brain_dir)}

    def run(env: dict[str, str]) -> str:
        return subprocess.run([sys.executable, str(PLUGIN / script)], input=event, env=env, capture_output=True,
                              text=True, check=True, cwd=repo).stdout

    def sessions() -> list[Path]:
        return sorted((brain_dir / "raw").rglob("*.md")) if (brain_dir / "raw").exists() else []

    assert run(base | {"MIFAL_AGENT": "1"}) == "" and sessions() == []
    out = run(base)  # the user's own Claude Code: the hook does its job
    if script == "session_start.py":
        assert "Use uv." in out
    else:
        assert len(sessions()) == 1
