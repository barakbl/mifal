"""Generated files of the brain (issue #262): index.md, hub lists, per-repo logs and pending, the migration.

Real git in tmp vaults (`MIFAL_BRAIN_DIR` is a tmp dir, never ~/.mifal)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from test_brain import make_env

from mifal import brain, brain_gen, brain_index
from mifal.brain import GENERATED_MARKER, Vault
from mifal.runtime import librarian
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.ports import AgentResult
from mifal.schemas import BrainApproveRequest

A, B = "acme/app", "other/repo"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def fm(title: str, body: str = "", repo: str = A, **meta: object) -> str:
    return brain.make_note({"type": "gotcha", "kind": "convention", "repos": [repo], "sources": [], **meta}, f"# {title}\n\n{body}\n")


def put(vault: Vault, rel: str, text: str) -> None:
    p = vault.worktree / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def two_pending(vault: Vault) -> None:
    """Notes of A and of B waiting, with a hub and a log line for each."""
    vault.ensure_pending()
    put(vault, f"repos/{A}/gotchas/a1.md", fm("A one", "text of a1"))
    put(vault, f"repos/{A}/_hub.md", fm("A hub", "Hand written for A.", type="hub"))
    put(vault, f"repos/{A}/log.md", f"# Log of {A}\n\n- {A}: wrote a1\n")
    put(vault, f"repos/{B}/gotchas/b1.md", fm("B one", "text of b1", B))
    put(vault, f"repos/{B}/_hub.md", fm("B hub", "Hand written for B.", B, type="hub"))
    put(vault, f"repos/{B}/log.md", f"# Log of {B}\n\n- {B}: wrote b1\n")
    assert vault.commit_pending("both repos")


def main_notes(vault: Vault) -> set[str]:
    names = vault.git("ls-tree", "-r", "--name-only", "main").splitlines()
    return {n[:-3] for n in names if n.endswith(".md") and not brain.is_special(n)}


def test_approval_for_one_repo_leaves_the_other_pending_and_the_index_exact(vault: Vault) -> None:
    two_pending(vault)
    b_before = {r: vault.git("show", f"pending:{r}") for r in (
        f"repos/{B}/gotchas/b1.md", f"repos/{B}/_hub.md", f"repos/{B}/log.md")}
    merged = vault.approve(BrainApproveRequest(accepted=[f"repos/{A}/gotchas/a1", f"repos/{A}/_hub"]), A)
    assert set(merged) == {f"repos/{A}/gotchas/a1", f"repos/{A}/_hub"}
    index = (vault.path / "index.md").read_text()
    linked = set(re.findall(r"\[\[([^\]]+)\]\]", index.split("Generated", 1)[1]))
    assert linked == main_notes(vault) == {f"repos/{A}/gotchas/a1", f"repos/{A}/_hub"}
    assert not [p for p in brain_index.lint(vault) if "index.md" in p or "broken" in p]
    # A's log merged, B's did not
    assert "wrote a1" in (vault.path / "repos" / A / "log.md").read_text()
    assert not (vault.path / "repos" / B).exists()
    # B is still pending, byte for byte
    assert vault.has_pending()
    for rel, text in b_before.items():
        assert vault.git("show", f"pending:{rel}") == text
    assert {n.id for n in vault.pending(B).notes} == {f"repos/{B}/gotchas/b1", f"repos/{B}/_hub"}
    assert vault.pending(A).notes == []
    # B can still be approved afterwards
    vault.approve(BrainApproveRequest(accepted=[f"repos/{B}/gotchas/b1"]), B)
    assert f"repos/{B}/gotchas/b1" in (vault.path / "index.md").read_text()


def test_approving_nothing_still_merges_the_repos_log(vault: Vault) -> None:
    two_pending(vault)
    vault.approve(BrainApproveRequest(accepted=[], reasons={}), A)
    assert main_notes(vault) == set()
    assert "wrote a1" in (vault.path / "repos" / A / "log.md").read_text()
    assert "wrote b1" not in vault.git("show", "main:repos/%s/log.md" % A)
    assert {n.id for n in vault.pending(B).notes} == {f"repos/{B}/gotchas/b1", f"repos/{B}/_hub"}
    vault.approve(BrainApproveRequest(accepted=[f"repos/{B}/gotchas/b1"]), B)
    assert "wrote b1" in (vault.path / "repos" / B / "log.md").read_text()


def test_the_root_index_never_travels_with_an_approval(vault: Vault) -> None:
    two_pending(vault)
    put(vault, "index.md", "# Index\n\n- [[repos/other/repo/gotchas/b1]] about the unapproved note\n")
    vault.commit_pending("hand edited index")
    vault.approve(BrainApproveRequest(accepted=[f"repos/{A}/gotchas/a1"]), A)
    assert "b1" not in (vault.path / "index.md").read_text()


def test_hub_hand_written_part_survives_a_rebuild_byte_for_byte(vault: Vault) -> None:
    hand = "---\ntype: hub\n---\n\r\n# Hub\r\n\r\nSome *hand* text, [[link]] and trailing spaces  \n"
    for text in (hand, hand.rstrip("\n"), hand + "\n\n"):
        out = brain_gen.render_hub(text, vault.path, A)
        assert out.startswith(text.rstrip("\n") if not text.endswith("\n") else text)
        assert GENERATED_MARKER in out
        hand_part = brain.split_generated(out)[0]
        assert hand_part.startswith(text)
        assert brain_gen.render_hub(out, vault.path, A) == out  # a second run changes nothing
    again = hand + GENERATED_MARKER + "\nold list that is replaced\n"
    assert brain.split_generated(brain_gen.render_hub(again, vault.path, A))[0] == hand


def test_a_merged_hub_gets_its_list_from_code(vault: Vault) -> None:
    two_pending(vault)
    vault.approve(BrainApproveRequest(accepted=[f"repos/{A}/gotchas/a1", f"repos/{A}/_hub"]), A)
    hub = (vault.path / "repos" / A / "_hub.md").read_text()
    hand, generated = brain.split_generated(hub)
    assert "Hand written for A." in hand and f"[[repos/{A}/gotchas/a1]]" in generated
    assert "_hub]]" not in generated
    assert "Hand written for A." in brain.hub_for_repo(vault, A) and "a1" not in brain.hub_for_repo(vault, A)


def test_the_brief_lists_every_note_of_the_repo_with_200_notes(vault: Vault) -> None:
    vault.ensure_pending()
    for i in range(200):
        put(vault, f"repos/{A}/gotchas/n{i:03d}.md", fm(f"Unique title number {i:03d}", "x" * 200))
    put(vault, f"repos/{B}/gotchas/other.md", fm("Belongs to B", "", B))
    vault.commit_pending("many")
    brief = librarian.build_brief(vault, A, [], [], None, vault.worktree)
    assert all(f"Unique title number {i:03d}" in brief for i in range(200))
    assert all(f"repos/{A}/gotchas/n{i:03d}" in brief for i in range(200))
    assert "(convention)" in brief or "convention" in brief
    assert "Belongs to B" not in brief
    assert len(brief) > 8000  # not cut at the old 8,000 characters


def test_a_librarian_edit_of_generated_files_is_dropped_and_the_rest_kept(vault: Vault, tmp_path: Path) -> None:
    vault.write_raw("run", "run 1", "learned thing", repo=A, stem="r1")
    # a merged hub with a generated list
    vault.ensure_pending()
    put(vault, f"repos/{A}/_hub.md", fm("A hub", "Hand.", type="hub"))
    put(vault, f"repos/{A}/gotchas/old.md", fm("Old one"))
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[f"repos/{A}/_hub", f"repos/{A}/gotchas/old"]), A)
    index_before = (vault.path / "index.md").read_text()
    hub_before = (vault.path / "repos" / A / "_hub.md").read_text()
    gen_before = brain.split_generated(hub_before)[1]

    class Editor(FakeAgentRunner):
        async def run(self, req, on_trace):  # type: ignore[no-untyped-def]
            (req.cwd / "index.md").write_text("# Index\n\n- [[repos/other/repo/gotchas/ghost]]\n")
            (req.cwd / "log.md").write_text("# Log\n\n- root log edit\n")
            hub = req.cwd / "repos" / A / "_hub.md"
            hand, gen = brain.split_generated(hub.read_text())
            hub.write_text(hand.replace("Hand.", "Hand, improved.") + gen.replace("old", "tampered"))
            note = req.cwd / "repos" / A / "gotchas" / "new.md"
            note.write_text(fm("New fact", "kept"))
            return AgentResult(status="ok", text="done")

    env = make_env(tmp_path, Editor())
    res = asyncio.run(librarian.run_librarian(env, A))  # type: ignore[arg-type]
    assert res.status == "updated"
    wt = vault.worktree
    assert (wt / "index.md").read_text() == index_before
    assert not (wt / "log.md").exists() or "root log edit" not in (wt / "log.md").read_text()
    hand, gen = brain.split_generated((wt / "repos" / A / "_hub.md").read_text())
    assert "Hand, improved." in hand and gen == gen_before  # the hand-written edit stays, the list edit is dropped
    assert (wt / "repos" / A / "gotchas" / "new.md").is_file()
    assert [n.id for n in vault.pending(A).notes if n.id.endswith("/new")]


def test_the_fake_librarian_writes_the_repo_log_and_no_index(vault: Vault, tmp_path: Path) -> None:
    vault.write_raw("run", "run 1", "learned thing", repo=A, stem="r1")
    asyncio.run(librarian.run_librarian(make_env(tmp_path), A))  # type: ignore[arg-type]
    assert "fake librarian" in (vault.worktree / "repos" / A / "log.md").read_text()
    assert vault.git("diff", "--name-only", "main...pending").split() .count("index.md") == 0


def test_lint_flags_a_link_into_another_repos_folder_but_not_topics(vault: Vault) -> None:
    vault.ensure_pending()
    put(vault, f"repos/{B}/gotchas/b1.md", fm("B one", "", B))
    put(vault, "topics/shared.md", fm("Shared", "", type="topic"))
    put(vault, f"repos/{A}/gotchas/bad.md", fm("Bad", f"see [[repos/{B}/gotchas/b1]]"))
    put(vault, f"repos/{A}/gotchas/good.md", fm("Good", "see [[topics/shared]] and [[bad]] and [[nowhere]]"))
    vault.commit_pending("x")
    vault.approve(BrainApproveRequest(accepted=[
        f"repos/{B}/gotchas/b1", "topics/shared", f"repos/{A}/gotchas/bad", f"repos/{A}/gotchas/good"]))
    problems = "\n".join(brain_index.lint(vault))
    assert f"repos/{A}/gotchas/bad.md links into another repo's folder" in problems
    assert "good.md links into" not in problems
    assert "good.md has a broken link: [[nowhere]]" in problems  # the broken-link check stays
    assert "orphan" not in problems and "not listed" not in problems


# ---- the migration ---------------------------------------------------------------------------------------------


def old_vault(vault: Vault) -> dict[str, str]:
    """A vault shaped like the one in the issue: an index with lines about B's pending notes, a mixed log, a pending
    hub edit of B and one of A. Returns the note files by path."""
    main_files = {
        f"repos/{A}/gotchas/a1.md": fm("A one", "see [[a2]]"),
        f"repos/{A}/gotchas/a2.md": fm("A two", "see [[a1]]"),
        f"repos/{A}/_hub.md": fm("A hub", "Hand part of A.\n\n- [[a1]] old agent list", type="hub"),
        f"repos/{B}/gotchas/b0.md": fm("B zero", "", B),
        f"repos/{B}/_hub.md": fm("B hub", "Hand part of B.", B, type="hub"),
    }
    for rel, text in main_files.items():
        vault.write_main(rel, text, "seed")
    vault.write_main("index.md", "# Index\n\n- [[a1]] x\n- [[repos/other/repo/gotchas/b-pending]] BROKEN\n", "old index")
    vault.write_main(
        "log.md",
        f"# Log\n\n- 2026-11-01 ingest {A}: 2 notes\n- 2026-11-02 ingest {B}: 1 note\n- 2026-11-03 a line about nothing\n",
        "old log",
    )
    vault.ensure_pending()
    put(vault, f"repos/{B}/gotchas/b-pending.md", fm("B pending", "", B))
    put(vault, f"repos/{B}/_hub.md", fm("B hub", "Hand part of B, edited while pending.", B, type="hub"))
    put(vault, f"repos/{A}/_hub.md", fm("A hub", "Hand part of A, edited while pending.\n\n- [[a1]] old agent list", type="hub"))
    put(vault, "index.md", (vault.worktree / "index.md").read_text() + "- [[repos/other/repo/gotchas/b-pending]] pending line\n")
    put(vault, "log.md", (vault.worktree / "log.md").read_text() + f"- 2026-11-04 ingest {B}: pending line\n")
    vault.commit_pending("pending work")
    # main moves on after pending branched: the old shared files now conflict
    vault.write_main("index.md", (vault.path / "index.md").read_text() + "- [[a2]] y\n", "index moved")
    vault.write_main(f"repos/{A}/_hub.md", main_files[f"repos/{A}/_hub.md"] + "- [[a2]] added on main\n", "hub moved")
    return main_files


def test_the_migration_rebuilds_splits_keeps_notes_and_runs_once(vault: Vault) -> None:
    notes = old_vault(vault)
    pending_hub_b = (vault.worktree / "repos" / B / "_hub.md").read_text()
    assert brain_gen.migrate(vault) is True
    main = vault.path
    # every note file is as it was
    for rel, text in notes.items():
        if not rel.endswith("_hub.md"):
            assert (main / rel).read_text() == text
    assert vault.git("show", "pending:repos/other/repo/gotchas/b-pending.md") == fm("B pending", "", B)
    # the index lists exactly the merged notes, no broken link
    index = (main / "index.md").read_text()
    assert set(re.findall(r"\[\[([^\]]+)\]\]", index.split("Generated", 1)[1])) == main_notes(vault)
    assert "b-pending" not in index
    assert not [p for p in brain_index.lint(vault) if "index.md" in p]
    # hubs: hand part untouched on main (the old text), list generated below the marker
    hand, gen = brain.split_generated((main / "repos" / A / "_hub.md").read_text())
    assert hand.startswith("---") and "Hand part of A." in hand and f"[[repos/{A}/gotchas/a2]]" in gen
    # the log is split per repo; what names no repo stays
    assert "ingest %s: 2 notes" % A in (main / "repos" / A / "log.md").read_text()
    assert "ingest %s: 1 note" % B in (main / "repos" / B / "log.md").read_text()
    root = (main / "log.md").read_text()
    assert "a line about nothing" in root and "ingest" not in root.replace("nothing", "")
    # the pending hub edits are kept, with main's generated part below them
    hand_b, gen_b = brain.split_generated(vault.git("show", "pending:repos/other/repo/_hub.md"))
    assert hand_b == brain.split_generated(pending_hub_b)[0] and "Hand part of B, edited while pending." in hand_b
    assert gen_b.startswith(GENERATED_MARKER)
    hand_a = brain.split_generated(vault.git("show", "pending:repos/acme/app/_hub.md"))[0]
    assert "edited while pending" in hand_a
    assert "pending line" in vault.git("show", "pending:repos/other/repo/log.md")
    assert {n.id for n in vault.pending(B).notes} >= {f"repos/{B}/gotchas/b-pending", f"repos/{B}/_hub"}
    # the pending branch merges cleanly afterwards
    vault.approve(BrainApproveRequest(accepted=[f"repos/{B}/gotchas/b-pending", f"repos/{B}/_hub"]), B)
    assert f"repos/{B}/gotchas/b-pending" in (main / "index.md").read_text()
    assert "Hand part of B, edited while pending." in (main / "repos" / B / "_hub.md").read_text()


def test_a_second_start_changes_nothing(vault: Vault) -> None:
    old_vault(vault)
    assert brain_gen.migrate(vault) is True
    head, pend = vault.git("rev-parse", "main"), vault.git("rev-parse", "pending")
    log = vault.git("log", "--oneline", "--all")
    assert brain_gen.migrate(vault) is False
    assert (vault.git("rev-parse", "main"), vault.git("rev-parse", "pending"), vault.git("log", "--oneline", "--all")) == (head, pend, log)


def test_the_migration_skips_a_missing_vault_and_a_busy_one(vault: Vault, tmp_path: Path) -> None:
    assert brain_gen.migrate(Vault(tmp_path / "no-vault")) is False
    old_vault(vault)
    fd = vault.try_run_lock()
    assert fd is not None
    try:
        assert brain_gen.migrate(vault) is False  # a librarian run holds the vault: try again at the next start
        assert not (vault.path / "raw" / brain_gen.MIGRATION_MARKER).exists()
    finally:
        vault.release_run_lock(fd)
    assert brain_gen.migrate(vault) is True
