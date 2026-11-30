"""`Vault.counts` is cached per vault and repo, keyed by the files it comes from: no git on a repeat read, and a
change shows at once."""

from __future__ import annotations

from pathlib import Path

import pytest

from mifal import brain
from mifal.brain import Vault
from mifal.schemas import BrainApproveRequest

A = "acme/app"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def put(vault: Vault, rel: str) -> str:
    p = vault.worktree / "repos" / A / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(brain.make_note({"type": "gotcha", "repos": [A], "sources": []}, "# T\n\nbody"), encoding="utf-8")
    return f"repos/{A}/{rel[:-3]}"


def spy(monkeypatch: pytest.MonkeyPatch, vault: Vault) -> list[tuple]:
    calls: list[tuple] = []
    real_git, real_list = Vault.git, Vault.list_raw
    monkeypatch.setattr(Vault, "git", lambda self, *a, **kw: (calls.append(a), real_git(self, *a, **kw))[1])
    monkeypatch.setattr(Vault, "list_raw", lambda self: (calls.append(("list_raw",)), real_list(self))[1])
    return calls


def test_a_repeat_read_runs_no_git_and_reads_no_raw_entry(vault, monkeypatch):
    vault.write_raw("run", "A run", "body", repo=A)
    assert vault.counts(A) == (0, 1)
    calls = spy(monkeypatch, vault)
    assert vault.counts(A) == (0, 1)
    assert Vault(vault.path).counts(A) == (0, 1)  # a new Vault object for the same folder shares the cache
    assert calls == []


def test_a_new_raw_entry_and_an_ingest_show_at_once(vault):
    first = vault.write_raw("run", "One", "body", repo=A)
    assert vault.counts(A) == (0, 1)
    second = vault.write_raw("run", "Two", "body", repo=A)
    assert vault.counts(A) == (0, 2)
    vault.mark_ingested([first.id])
    assert vault.counts(A) == (0, 1)
    vault.mark_ingested([second.id])
    assert vault.counts(A) == (0, 0)


def test_pending_commit_approve_and_reject_show_at_once(vault):
    assert vault.counts(A) == (0, 0)
    vault.ensure_pending()
    a1, a2 = put(vault, "gotchas/a1.md"), put(vault, "gotchas/a2.md")
    vault.commit_pending("seed")
    assert vault.counts(A)[0] == 2
    vault.approve(BrainApproveRequest(accepted=[a1], reasons={a2: "no"}), A)
    assert vault.counts(A)[0] == 0
    vault.ensure_pending()
    put(vault, "gotchas/a3.md")
    vault.commit_pending("more")
    assert vault.counts(A)[0] == 1
    vault.reject({}, A)
    assert vault.counts(A)[0] == 0
