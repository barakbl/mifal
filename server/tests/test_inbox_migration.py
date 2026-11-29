"""One-time migration of the old Knowledge inbox (`.mifal/knowledge/items/`) into the brain (docs/brain.md §10)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from inbox_helpers import write_item

from mifal import brain_migration
from mifal import repo_base
from mifal.brain import Vault
from mifal.config import Project, load_project
from mifal.hub import Hub
from mifal.schemas import RepoSettings
from mifal.settings import load_settings, save_repo_settings

REPO = "acme/widgets"
PENDING, APPROVED, REJECTED, APPLIED = (f"k20261122T10000{n}-aaaa" for n in range(4))


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    return Vault(tmp_path / "vault")


@pytest.fixture
def proj(tmp_path: Path) -> Project:
    return load_project(tmp_path / "proj")


def seed(proj: Project) -> None:
    write_item(proj, PENDING, "Flaky under load", "Run with -n 4.", status="pending")
    write_item(proj, APPROVED, "Use uv", "uv sync first", status="approved", destination="claude_md")
    write_item(proj, REJECTED, "Wrong idea", "nope", status="rejected")
    write_item(proj, APPLIED, "Already in memory", "done", status="applied")


def inbox_files(vault: Vault) -> list[str]:
    return sorted(p.name for p in (vault.path / "raw" / "inbox").glob("*.md")) if (vault.path / "raw" / "inbox").is_dir() else []


def test_pending_and_approved_items_are_copied_and_the_folder_is_removed_with_a_backup(proj: Project, vault: Vault) -> None:
    seed(proj)
    changes = brain_migration.migrate_inbox(proj, vault, REPO)
    assert inbox_files(vault) == [f"{PENDING.lower()}.md", f"{APPROVED.lower()}.md"]
    raw = {e.title: e for e in vault.list_raw()}
    assert set(raw) == {"Flaky under load", "Use uv"}
    assert raw["Use uv"].repo == REPO and "uv sync first" in raw["Use uv"].body_md
    assert "(destination: claude_md, status: approved)" in raw["Use uv"].body_md
    assert not (proj.mifal_dir / "knowledge" / "items").exists()
    backups = list((proj.mifal_dir / "backups").glob("knowledge-items-*"))
    assert len(backups) == 1 and len(list(backups[0].glob("k*.json"))) == 4  # the backup keeps every item
    assert (proj.mifal_dir / ".migrations" / "brain-inbox").exists()
    assert any("backed up" in c for c in changes) and sum("-> raw/inbox" in c for c in changes) == 2


def test_the_migration_is_idempotent(proj: Project, vault: Vault) -> None:
    seed(proj)
    brain_migration.migrate_inbox(proj, vault, REPO)
    before = inbox_files(vault)
    assert brain_migration.migrate_inbox(proj, vault, REPO) == []  # the marker
    (proj.mifal_dir / ".migrations" / "brain-inbox").unlink()
    assert brain_migration.migrate_inbox(proj, vault, REPO) == []  # no folder left: nothing to copy
    assert inbox_files(vault) == before
    assert len(list((proj.mifal_dir / "backups").glob("knowledge-items-*"))) == 1


def test_an_item_that_already_has_its_raw_file_is_not_copied_twice(proj: Project, vault: Vault) -> None:
    seed(proj)
    vault.write_raw("inbox", "Flaky under load", "from the first migration", repo=REPO, stem=PENDING)
    changes = brain_migration.migrate_inbox(proj, vault, REPO)
    assert inbox_files(vault) == [f"{PENDING.lower()}.md", f"{APPROVED.lower()}.md"]
    assert sum("-> raw/inbox" in c for c in changes) == 1
    assert "from the first migration" in vault.read_raw(f"inbox/{PENDING.lower()}").body_md  # type: ignore[union-attr]


def test_nothing_but_rejected_items_still_cleans_up(proj: Project, vault: Vault) -> None:
    write_item(proj, REJECTED, "Wrong idea", "nope", status="rejected")
    brain_migration.migrate_inbox(proj, vault, REPO)
    assert inbox_files(vault) == []
    assert not (proj.mifal_dir / "knowledge" / "items").exists()
    assert (proj.mifal_dir / ".migrations" / "brain-inbox").exists()


def test_a_repo_without_an_inbox_just_gets_the_marker(proj: Project, vault: Vault) -> None:
    assert brain_migration.migrate_inbox(proj, vault, REPO) == []
    assert (proj.mifal_dir / ".migrations" / "brain-inbox").exists()
    assert not (proj.mifal_dir / "backups").exists()


def test_an_unreadable_item_keeps_the_folder_and_the_marker_unwritten(proj: Project, vault: Vault) -> None:
    seed(proj)
    broken = proj.mifal_dir / "knowledge" / "items" / "k20261122T100009-bbbb.json"
    broken.write_text("{not json", encoding="utf-8")
    brain_migration.migrate_inbox(proj, vault, REPO)
    assert broken.exists() and not (proj.mifal_dir / ".migrations" / "brain-inbox").exists()
    assert not (proj.mifal_dir / "backups").exists()
    assert len(inbox_files(vault)) == 2  # the readable ones were still copied
    broken.unlink()  # fixed by hand: the retry finishes
    brain_migration.migrate_inbox(proj, vault, REPO)
    assert not (proj.mifal_dir / "knowledge" / "items").exists() and len(inbox_files(vault)) == 2


def test_a_write_error_keeps_the_folder_and_the_rerun_completes_without_duplicates(
    proj: Project, vault: Vault, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(proj)
    real = vault.write_raw
    calls: list[str] = []

    def flaky(kind, title, body, **kw):
        calls.append(title)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(kind, title, body, **kw)

    monkeypatch.setattr(vault, "write_raw", flaky)
    with pytest.raises(OSError):
        brain_migration.migrate_inbox(proj, vault, REPO)
    assert (proj.mifal_dir / "knowledge" / "items").is_dir()
    assert not (proj.mifal_dir / ".migrations" / "brain-inbox").exists() and not (proj.mifal_dir / "backups").exists()
    monkeypatch.undo()
    brain_migration.migrate_inbox(proj, vault, REPO)
    assert inbox_files(vault) == [f"{PENDING.lower()}.md", f"{APPROVED.lower()}.md"]
    assert not (proj.mifal_dir / "knowledge" / "items").exists()


def test_migrate_brain_no_longer_reads_the_inbox(proj: Project, vault: Vault) -> None:
    seed(proj)
    brain_migration.migrate_brain(proj, vault, REPO)
    assert inbox_files(vault) == [] and (proj.mifal_dir / "knowledge" / "items").is_dir()


def test_the_hub_runs_it_for_a_repo_that_already_has_the_brain_marker(
    proj: Project, vault: Vault, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mifal.runtime import librarian

    save_repo_settings(proj, RepoSettings(repo=REPO))
    marker = proj.mifal_dir / ".migrations" / "brain"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("done", encoding="utf-8")
    seed(proj)
    env = SimpleNamespace(settings=load_settings(proj), ports=SimpleNamespace(github=None))
    ctx = SimpleNamespace(
        id="test", project=proj, runtime=SimpleNamespace(_exec_env=lambda: env),
    )
    woken: list[str | None] = []
    monkeypatch.setattr(librarian, "schedule", lambda e, repo=None, mode="ingest": woken.append(repo))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(vault.path))
    asyncio.run(Hub._migrate_brain(None, ctx))  # type: ignore[arg-type]
    assert len(inbox_files(vault)) == 2 and woken == [REPO]
    assert not (proj.mifal_dir / "knowledge" / "items").exists()


def test_base_branch_of_prefers_settings_then_profile_then_github_then_main(proj: Project) -> None:
    class Gh:
        def repo(self):
            return SimpleNamespace(default_branch="trunk")

    assert repo_base.base_branch_of(proj, None) == "main"
    assert repo_base.base_branch_of(proj, Gh()) == "trunk"  # type: ignore[arg-type]
    assert repo_base.base_branch_of(proj, Gh(), "develop") == "develop"  # type: ignore[arg-type]
    save_repo_settings(proj, RepoSettings(base_branch="release"))
    assert repo_base.base_branch_of(proj, Gh(), "develop") == "release"  # type: ignore[arg-type]
