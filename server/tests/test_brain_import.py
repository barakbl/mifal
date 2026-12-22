"""`mifal brain import-vault` (#715): the notes an older vault has and the live one lacks go to the pending branch."""

from __future__ import annotations

from pathlib import Path

import pytest
from brain_vault_helpers import REPO, make_vault, merge_pending, note
from cli_helpers import runner

from mifal import brain, brain_import
from mifal.brain import Vault
from mifal.cli import app
from mifal.schemas import BrainRefusal

A = f"repos/{REPO}/gotchas/a.md"
B = f"repos/{REPO}/gotchas/b.md"
C = f"repos/{REPO}/conventions/c.md"
T = "topics/uv.md"


@pytest.fixture
def old(tmp_path: Path) -> Path:
    return make_vault(tmp_path / "old", {A: note("Alpha"), B: note("Beta"), C: note("Gamma"), T: note("Uv topic")}).path


@pytest.fixture
def live(tmp_path: Path) -> Vault:
    return make_vault(tmp_path / "live", {})


def test_missing_notes_are_the_merged_ones_the_live_vault_lacks(old: Path, live: Vault) -> None:
    assert brain_import.missing_notes(live.path, old) == sorted([A, B, C, T])
    assert brain_import.missing_notes(old, old) == []


def test_import_goes_to_pending_never_to_main(old: Path, live: Vault) -> None:
    res = brain_import.import_vault(live.path, old)
    assert res.imported == sorted([A, B, C, T])
    assert not (live.path / A).exists()  # main is untouched
    assert live.git("ls-tree", "-r", "--name-only", brain.MAIN).count("gotchas") == 0
    assert (live.worktree / A).is_file()
    pending = {n.path for n in live.pending().notes}
    assert {A, B, C, T} <= pending
    meta, _ = brain.split_frontmatter((live.worktree / A).read_text(encoding="utf-8"))
    assert meta["sources"] == [f"imported from {old.resolve()}"]


def test_a_second_run_adds_nothing(old: Path, live: Vault) -> None:
    brain_import.import_vault(live.path, old)
    before = live.git("rev-parse", brain.PENDING).strip()
    again = brain_import.import_vault(live.path, old)
    assert again.imported == [] and not again.moved  # still pending: not merged yet
    assert live.git("rev-parse", brain.PENDING).strip() == before
    assert not (old / brain_import.MOVED).exists()


def test_after_approval_nothing_is_missing_and_a_rerun_writes_moved(old: Path, live: Vault) -> None:
    brain_import.import_vault(live.path, old)
    assert merge_pending(live)
    assert brain_import.missing_notes(live.path, old) == []
    res = brain_import.import_vault(live.path, old)
    assert res.imported == [] and res.moved
    assert str(live.path) in (old / brain_import.MOVED).read_text(encoding="utf-8")
    assert (old / A).is_file()  # nothing is deleted from the old vault


def test_notes_the_live_vault_has_by_path_or_title_are_skipped(tmp_path: Path, old: Path) -> None:
    live = make_vault(tmp_path / "live", {A: note("Different title"), f"repos/{REPO}/gotchas/z.md": note("Beta")})
    res = brain_import.import_vault(live.path, old)
    assert res.imported == sorted([C, T])
    assert "path" in res.skipped[A] and "title" in res.skipped[B]


def test_retired_and_refused_notes_are_skipped(tmp_path: Path) -> None:
    retired = f"repos/{REPO}/retired/gone.md"
    old = make_vault(tmp_path / "old", {A: note("Alpha"), B: note("Refused one"), retired: note("Old")}).path
    live = make_vault(tmp_path / "live", {})
    live.record_refusal("repos/x/y/gotchas/r.md", "Refused one", "decision", note("Refused one"), BrainRefusal(code="trivial"), REPO)
    res = brain_import.import_vault(live.path, old)
    assert res.imported == [A]
    assert res.skipped[B] == "its title was refused" and res.skipped[retired] == "retired"


def test_session_notes_are_copied_to_raw_sessions(old: Path, live: Vault) -> None:
    sessions = old / "raw" / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / "s1.md").write_text("---\nrepo: acme/app\n---\nsession\n", encoding="utf-8")
    res = brain_import.import_vault(live.path, old)
    assert res.sessions == ["raw/sessions/s1.md"]
    assert (live.path / "raw" / "sessions" / "s1.md").read_text(encoding="utf-8").endswith("session\n")
    assert brain_import.import_vault(live.path, old).sessions == []


def test_dry_run_writes_nothing(old: Path, tmp_path: Path) -> None:
    live = tmp_path / "live-new"
    res = brain_import.import_vault(live, old, dry_run=True)
    assert res.imported == sorted([A, B, C, T]) and not live.exists()


def test_an_old_vault_without_git_is_read_from_disk(tmp_path: Path, live: Vault) -> None:
    plain = tmp_path / "plain"
    (plain / "repos" / REPO / "gotchas").mkdir(parents=True)
    (plain / A).write_text(note("Alpha"), encoding="utf-8")
    assert brain_import.import_vault(live.path, plain).imported == [A]


def test_errors(tmp_path: Path, live: Vault) -> None:
    with pytest.raises(brain.BrainError):
        brain_import.import_vault(live.path, tmp_path / "nope")
    with pytest.raises(brain.BrainError):
        brain_import.import_vault(live.path, live.path)


def test_cli_import_vault(old: Path, tmp_path: Path) -> None:
    live = make_vault(tmp_path / "live", {}).path
    dry = runner.invoke(app, ["brain", "import-vault", str(old), "--vault", str(live), "--dry-run"])
    assert dry.exit_code == 0 and "would import the note" in dry.output and not (live / ".pending" / "wt" / A).exists()
    out = runner.invoke(app, ["brain", "import-vault", str(old), "--vault", str(live), "--home", str(tmp_path / "home")])
    assert out.exit_code == 0, out.output
    assert "Imported 4 note(s)" in out.output and (live / ".pending" / "wt" / A).is_file()
    bad = runner.invoke(app, ["brain", "import-vault", str(tmp_path / "none"), "--vault", str(live)])
    assert bad.exit_code == 1 and "error:" in bad.output and "next:" in bad.output
