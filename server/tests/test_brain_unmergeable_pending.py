"""Issue #883: approve, reject and remove stay safe when the pending branch cannot merge into main, and a retire (a
deleted path plus an added retired/ file) is approved or refused as one unit."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from mifal import brain, brain_recheck
from mifal.brain import Vault
from mifal.schemas import BrainApproveRequest, BrainRefusal

REPO = "acme/app"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
A, B = f"repos/{REPO}/gotchas/a", f"repos/{REPO}/gotchas/b"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def text(title: str, body: str, **meta: object) -> str:
    return brain.make_note({"type": "gotcha", "repos": [REPO], "sources": [], "kind": "test-howto", **meta}, f"# {title}\n\n{body}")


def pend(vault: Vault, files: dict[str, str]) -> None:
    vault.ensure_pending()
    for rel, body in files.items():
        p = vault.worktree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    assert vault.commit_pending("librarian")


def conflicting(vault: Vault) -> None:
    """`a` is merged, then changed on pending and, differently, on main: pending cannot merge."""
    pend(vault, {f"{A}.md": text("A", "one")})
    vault.approve(BrainApproveRequest(accepted=[A]))
    pend(vault, {f"{A}.md": text("A", "pending edit"), f"{B}.md": text("B", "waiting")})
    vault.write_main(f"{A}.md", text("A", "main edit"), "edit a on main")


def test_reject_reraises_a_merge_conflict_and_keeps_the_pending_branch(vault: Vault, monkeypatch: pytest.MonkeyPatch) -> None:
    conflicting(vault)
    before = {n.id for n in vault.pending().notes}

    def conflict(*_a: object, **_k: object) -> list[str]:
        raise brain.BrainError("the approved notes cannot be merged into main (merge conflict)")

    monkeypatch.setattr(vault, "approve", conflict)
    with pytest.raises(brain.BrainError, match="merge conflict"):
        vault.reject()
    assert vault.has_pending() and {n.id for n in vault.pending().notes} == before


def test_reject_with_nothing_pending_returns_quietly(vault: Vault) -> None:
    vault.reject()
    assert not vault.has_pending()


def test_a_failed_automatic_merge_keeps_the_other_waiting_notes(vault: Vault) -> None:
    conflicting(vault)
    before = {n.id for n in vault.pending().notes}
    assert B in before
    with pytest.raises(brain.BrainError, match="merge conflict"):
        vault.approve(BrainApproveRequest(accepted=[A]), REPO, keep_rest=True)
    assert {n.id for n in vault.pending().notes} == before
    assert (vault.worktree / f"{B}.md").is_file()


def test_remove_refuses_when_pending_touches_the_path(vault: Vault) -> None:
    pend(vault, {f"{A}.md": text("A", "one")})
    vault.approve(BrainApproveRequest(accepted=[A]))
    pend(vault, {f"{B}.md": text("B", "x", kind="test-howto")})
    assert vault.auto_merge(REPO, None, NOW) == []  # no evidence: stays pending; set the record by hand instead
    head = vault.git("rev-parse", "main").strip()
    rec = {
        "id": A, "path": f"{A}.md", "title": "A", "kind": "test-howto", "repo": REPO, "change": "modified",
        "merged_at": NOW.isoformat(), "before_sha": head, "blob": vault.git("rev-parse", f"main:{A}.md").strip(),
    }
    import json

    vault._auto_path().write_text(json.dumps([rec]), encoding="utf-8")
    pend(vault, {f"{A}.md": text("A", "pending edit")})
    with pytest.raises(brain.BrainError, match="pending"):
        vault.remove_auto_merged(A, BrainRefusal(), REPO, NOW)
    assert vault.git("rev-parse", "main").strip() == head and (vault.path / f"{A}.md").is_file()


def retire_pending(vault: Vault) -> tuple[str, str]:
    pend(vault, {f"{A}.md": text("A", "one")})
    vault.approve(BrainApproveRequest(accepted=[A]))
    vault.ensure_pending()
    new = brain_recheck.retire_note(vault, vault.worktree, f"{A}.md", "unused", "2026-12-01")
    assert vault.commit_pending("retire")
    return A, new[:-3]


def test_half_a_retire_is_refused_and_both_halves_merge_together(vault: Vault) -> None:
    old, new = retire_pending(vault)
    assert {n.change for n in vault.pending().notes} == {"deleted", "added"}
    for one in (old, new):
        with pytest.raises(brain.BrainError, match="retire"):
            vault.approve(BrainApproveRequest(accepted=[one]), REPO)
    assert vault.has_pending()
    vault.approve(BrainApproveRequest(accepted=[old, new]), REPO)
    assert not (vault.path / f"{old}.md").exists() and (vault.path / f"{new}.md").is_file()


def test_both_halves_of_a_retire_can_be_refused(vault: Vault) -> None:
    old, new = retire_pending(vault)
    vault.reject(repo=REPO)
    assert not vault.has_pending() and (vault.path / f"{old}.md").is_file()
