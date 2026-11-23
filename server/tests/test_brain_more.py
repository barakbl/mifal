"""Repo-scoped approval, migration, hub-loop scheduling, the search CLI and team-note promotion (docs/brain.md)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from mifal import brain, brain_index, brain_migration
from mifal import claude_memory as cm
from mifal.brain import Vault
from mifal.cli import app
from mifal.config import load_project
from mifal.knowledge import KnowledgeStore
from mifal.runtime import engine as engine_mod
from mifal.runtime import librarian
from mifal.schemas import BrainApproveRequest, LearningDraft, RepoProfile, VerifiedCommand

A, B = "acme/app", "globex/gadgets"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def put(vault: Vault, repo: str, rel: str, title: str, **meta: object) -> str:
    p = vault.worktree / "repos" / repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brain.make_note({"type": "gotcha", "repos": [repo], "sources": [], **meta}, f"# {title}\n\nbody"), encoding="utf-8")
    return f"repos/{repo}/{rel[:-3]}"


def test_pending_and_approve_are_scoped_to_the_repo(vault: Vault) -> None:
    vault.ensure_pending()
    a1 = put(vault, A, "gotchas/a1.md", "A one")
    a2 = put(vault, A, "gotchas/a2.md", "A two")
    b1 = put(vault, B, "gotchas/b1.md", "B one")
    vault.commit_pending("seed")
    assert {n.id for n in vault.pending().notes} == {a1, a2, b1}
    assert {n.id for n in vault.pending(A).notes} == {a1, a2}
    assert vault.pending_count(A) == 2 and vault.pending_count(B) == 1

    merged = vault.approve(BrainApproveRequest(accepted=[a1], reasons={a2: "too vague", b1: "not mine to say"}), A)
    assert merged == [a1]
    assert (vault.path / f"{a1}.md").is_file() and not (vault.path / f"{a2}.md").exists()
    assert not (vault.path / f"{b1}.md").exists()  # the other repo's note was NOT merged...
    assert {n.id for n in vault.pending().notes} == {b1}  # ...it is still pending, untouched
    assert [n.id for n in vault.pending(B).notes] == [b1]
    feedback = "\n".join(e.body_md for e in vault.list_raw() if e.kind == "feedback")
    assert "too vague" in feedback and "not mine to say" not in feedback

    vault.reject({b1: "wrong"}, B)
    assert not vault.has_pending() and not (vault.path / f"{b1}.md").exists()
    assert "wrong" in "\n".join(e.body_md for e in vault.list_raw() if e.kind == "feedback")
    vault.reject({}, B)  # nothing pending: a no-op


def test_scoped_approve_keeps_other_repos_deletions(vault: Vault) -> None:
    vault.ensure_pending()
    b1 = put(vault, B, "gotchas/b1.md", "B one")
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[b1]), B)
    vault.ensure_pending()
    (vault.worktree / f"{b1}.md").unlink()
    a1 = put(vault, A, "gotchas/a1.md", "A one")
    vault.commit_pending("delete b1, add a1")
    vault.approve(BrainApproveRequest(accepted=[a1]), A)
    assert (vault.path / f"{b1}.md").exists()  # B's deletion is still pending
    assert [(n.id, n.change) for n in vault.pending(B).notes] == [(b1, "deleted")]


def test_migration_is_idempotent_and_never_touches_user_notes(vault: Vault, tmp_path: Path) -> None:
    project = load_project(tmp_path / "proj")
    KnowledgeStore(project).add_drafts([LearningDraft(title="Use uv", body_md="Run `uv sync`.", destination="claude_md")], None)
    memdir = cm.memory_dir(project.root)
    memdir.mkdir(parents=True)
    (memdir / "mifal-deploys.md").write_text("---\nname: deploys\ntype: reference\n---\nDeploy from staging.\n", encoding="utf-8")
    mine = memdir / "my-own-note.md"
    mine.write_text("mine\n", encoding="utf-8")
    (memdir / "MEMORY.md").write_text("- [mine](my-own-note.md) — keep\n", encoding="utf-8")

    changes = brain_migration.migrate_brain(project, vault, A)
    assert any("inbox" in c for c in changes) and any("memory note" in c for c in changes)
    assert {e.kind for e in vault.list_raw()} >= {"inbox", "memory"}
    index = (memdir / "MEMORY.md").read_text(encoding="utf-8")
    assert "- [mine](my-own-note.md) — keep" in index and index.count("brain") >= 1
    assert mine.read_text(encoding="utf-8") == "mine\n" and (memdir / "mifal-deploys.md").exists()
    assert (project.mifal_dir / ".migrations" / "brain").exists()
    before = (memdir / "MEMORY.md").read_text(encoding="utf-8")
    assert brain_migration.migrate_brain(project, vault, A) == []  # the marker
    assert (memdir / "MEMORY.md").read_text(encoding="utf-8") == before


def test_migration_generates_how_to_run_for_a_profiled_repo(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = load_project(tmp_path / "proj")
    prof = RepoProfile(
        status="verified", base_branch="main", setup_fingerprint="f1",
        install=VerifiedCommand(kind="install", command="uv sync", status="pass"),
        commands={"test": VerifiedCommand(kind="test", command="uv run pytest -q", status="pass")},
    )
    monkeypatch.setattr(brain_migration.profile_mod, "load_profile", lambda _p: prof)
    brain_migration.migrate_brain(project, vault, A)
    text = (vault.path / "repos" / A / "how-to-run.md").read_text(encoding="utf-8")
    assert "uv run pytest -q" in text and "uv sync" in text


class _Runtime(SimpleNamespace):
    maybe_brain = engine_mod.Runtime.maybe_brain


def make_runtime(tmp_path: Path, vault: Vault, monkeypatch: pytest.MonkeyPatch) -> tuple[_Runtime, list[tuple[str, str]]]:
    calls: list[tuple[str, str]] = []
    root = tmp_path / "rt"
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(librarian, "repo_name", lambda _env: A)
    monkeypatch.setattr(librarian, "vault_of", lambda _env: vault)
    monkeypatch.setattr(librarian, "schedule", lambda _env, repo, mode="ingest": calls.append((repo, mode)) or object())
    prof = RepoProfile(status="verified", base_branch="main", setup_fingerprint="fp1")
    monkeypatch.setattr(engine_mod.repo_profile, "load_profile", lambda _p: prof)
    rt = _Runtime(_external=None, _started=True, project=SimpleNamespace(), paths=SimpleNamespace(root=root), _exec_env=lambda: object())
    return rt, calls


def test_hub_loop_does_not_lint_a_repo_without_merged_notes(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rt, calls = make_runtime(tmp_path, vault, monkeypatch)
    assert not vault.has_notes(A)
    assert asyncio.run(rt.maybe_brain()) == [] and calls == []  # nothing merged yet: nothing to lint
    assert (vault.path / "repos" / A / "how-to-run.md").is_file()  # but the generated page is still kept up


def test_hub_loop_lints_on_fingerprint_weekly_and_sweeps_once_a_day(vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rt, calls = make_runtime(tmp_path, vault, monkeypatch)
    (vault.path / "repos" / A / "gotchas").mkdir(parents=True, exist_ok=True)
    (vault.path / "repos" / A / "gotchas" / "g.md").write_text("# G\n", encoding="utf-8")
    vault.write_raw("session", "a session", "worked on the thing", repo=A)
    first = asyncio.run(rt.maybe_brain())
    assert "lint:setup" in first and "lint:weekly" in first and "sweep" in first
    assert (A, "lint") in calls and (A, "ingest") in calls
    calls.clear()
    assert asyncio.run(rt.maybe_brain()) == [] and calls == []  # de-duplicated: nothing runs twice

    marker = tmp_path / "rt" / engine_mod.BRAIN_MARKER
    data = json.loads(marker.read_text(encoding="utf-8"))
    data["sweep:daily"] -= 25 * 3600
    marker.write_text(json.dumps(data), encoding="utf-8")
    assert asyncio.run(rt.maybe_brain()) == ["sweep"]  # a day later, with a session note still waiting
    data["sweep:daily"] -= 25 * 3600
    marker.write_text(json.dumps(data), encoding="utf-8")
    vault.mark_ingested([e.id for e in vault.waiting(A)])
    assert asyncio.run(rt.maybe_brain()) == []  # nothing waiting: no agent

    data["lint:weekly"] -= 8 * 86400
    marker.write_text(json.dumps(data), encoding="utf-8")
    assert asyncio.run(rt.maybe_brain()) == ["lint:weekly"]


def test_search_cli_respects_the_repo_scope(vault: Vault) -> None:
    vault.ensure_pending()
    a = put(vault, A, "gotchas/a.md", "Zebra gotcha")
    b = put(vault, B, "gotchas/b.md", "Zebra elsewhere")
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[a, b]))
    res = CliRunner().invoke(app, ["brain", "search", "zebra", "--repo", A])
    assert res.exit_code == 0, res.output
    assert f"{a}.md" in res.output and f"{b}.md" not in res.output
    assert "index.db" not in res.output
    assert {h.id for h in brain_index.search(vault, "zebra")} >= {a, b}


def test_promote_team_notes_feeds_the_claude_md_flow(tmp_path: Path) -> None:
    project = load_project(tmp_path / "proj")
    store = KnowledgeStore(project)
    items = store.promote_team_notes([("Run tests with uv", "Use `uv run pytest`."), ("", "no title"), ("Empty", " ")])
    assert [i.title for i in items] == ["Run tests with uv"]
    assert items[0].status == "approved" and items[0].destination == "claude_md"
    assert store.promote_team_notes([("Run tests with uv", "again")]) == []  # known titles are skipped
