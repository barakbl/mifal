"""Both branches of the vault changed a note: what mifal merges itself, and what it leaves to a person."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mifal import brain, brain_merge, brain_recheck
from mifal.brain import BrainError, Vault
from mifal.schemas import BrainApproveRequest

REPO = "acme/app"
A, B = f"repos/{REPO}/gotchas/a", f"repos/{REPO}/gotchas/b"
#: the frontmatter of the two notes that stopped the librarian on 21 Dec 2026, shortened
META: dict[str, Any] = {
    "type": "gotcha", "kind": "convention", "repos": [REPO], "sources": ["runs/1"], "verified": "2026-12-19",
    "updated": "2026-12-03", "team": True, "why": "It failed.", "runs": 1,
}
PATHS = ["server/src/**", "server/tests/test_a.py"]
LINES = "\n\n".join(f"Line {n}." for n in range(1, 8))


def note(body: str = LINES, drop: tuple[str, ...] = (), **meta: Any) -> str:
    merged = {**META, **meta}
    order = [k for k in (*list(META)[:6], "paths", *list(META)[6:], *meta) if k in merged and k not in drop]
    return brain.make_note({k: merged[k] for k in dict.fromkeys(order)}, f"# A\n\n{body}")


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    v = Vault(brain_dir).ensure()
    v.write_main(f"{A}.md", note(), "a")
    v.ensure_pending()
    return v


def pend(vault: Vault, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = vault.worktree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    assert vault.commit_pending("librarian")


def meta_of(folder: Path, note_id: str = A) -> dict[str, Any]:
    return brain.split_frontmatter((folder / f"{note_id}.md").read_text(encoding="utf-8"))[0]


def clean(vault: Vault, folder: Path) -> bool:
    return not vault.git("status", "--porcelain", "--untracked-files=no", cwd=folder).strip()


# ---- the vault ----------------------------------------------------------------------------------------------


def stamped_beside_an_edit(vault: Vault) -> None:
    pend(vault, {f"{A}.md": note(paths=PATHS, updated="2026-12-21"), f"{B}.md": note("new")})
    vault.write_main(f"{A}.md", note(verified="2026-12-22"), "Verified a")


def test_a_stamp_on_main_beside_a_waiting_edit_does_not_stop_the_librarian(vault: Vault) -> None:
    stamped_beside_an_edit(vault)
    assert vault.git_rc("merge", "--no-edit", brain.MAIN, cwd=vault.worktree) != 0  # git alone calls it a conflict
    vault.git("merge", "--abort", cwd=vault.worktree)

    wt = vault.ensure_pending()

    assert (wt / f"{A}.md").read_text(encoding="utf-8") == note(paths=PATHS, updated="2026-12-21", verified="2026-12-22")
    assert vault.git("rev-list", "--count", f"{brain.PENDING}..{brain.MAIN}").strip() == "0" and clean(vault, wt)
    assert vault.git("log", "-1", "--format=%B", brain.PENDING).strip() == "Merge branch 'main' into pending"
    assert {n.id for n in vault.pending(REPO).notes} == {A, B}


def test_the_same_note_can_be_approved(vault: Vault) -> None:
    stamped_beside_an_edit(vault)
    assert set(vault.approve(BrainApproveRequest(accepted=[A, B]), REPO)) == {A, B}
    meta = meta_of(vault.path)
    assert (meta["verified"], meta["updated"], meta["paths"]) == ("2026-12-22", "2026-12-21", PATHS)
    assert not vault.has_pending() and clean(vault, vault.path)


def test_two_different_sentences_stay_a_conflict_that_names_the_note(vault: Vault) -> None:
    pend(vault, {f"{A}.md": note(LINES.replace("Line 3.", "Pending.")), f"{B}.md": note("new")})
    vault.write_main(f"{A}.md", note(LINES.replace("Line 3.", "Main.")), "edit")
    tip = vault.git("rev-parse", brain.PENDING)
    for call in (vault.ensure_pending, lambda: vault.approve(BrainApproveRequest(accepted=[A]), REPO)):
        with pytest.raises(BrainError, match=rf"merge conflict in {A}\.md"):
            call()
        assert vault.git("rev-parse", brain.PENDING) == tip
        assert clean(vault, vault.worktree) and clean(vault, vault.path)


def test_refusing_the_waiting_edit_settles_a_conflict(vault: Vault) -> None:
    pend(vault, {f"{A}.md": note(why="Pending."), f"{B}.md": note("new")})
    vault.write_main(f"{A}.md", note(why="Main."), "edit")
    assert vault.approve(BrainApproveRequest(accepted=[B]), REPO) == [B]
    assert meta_of(vault.path)["why"] == "Main." and (vault.path / f"{B}.md").is_file()
    vault.ensure_pending()


def test_one_real_conflict_keeps_the_whole_merge_out(vault: Vault) -> None:
    vault.write_main(f"{B}.md", note(), "b")
    vault.ensure_pending()
    pend(vault, {f"{A}.md": note(paths=PATHS, updated="2026-12-21"), f"{B}.md": note(why="Pending.")})
    vault.write_main(f"{A}.md", note(verified="2026-12-22"), "Verified a")
    vault.write_main(f"{B}.md", note(why="Main."), "edit b")
    with pytest.raises(BrainError) as e:
        vault.ensure_pending()
    assert f"{B}.md" in str(e.value) and f"{A}.md" not in str(e.value)
    assert meta_of(vault.worktree)["verified"] == "2026-12-19" and clean(vault, vault.worktree)


def test_a_stamp_does_not_bring_back_a_note_that_waits_to_be_retired(vault: Vault) -> None:
    new = brain_recheck.retire_note(vault, vault.worktree, f"{A}.md", "unused", "2026-12-20")
    assert vault.commit_pending("retire")
    vault.write_main(f"{A}.md", note(verified="2026-12-22", last_confirmed="2026-12-22", confirmed_commit="abc"), "Re-checked a")

    wt = vault.ensure_pending()

    assert not (wt / f"{A}.md").exists() and meta_of(wt, new[:-3])["retired_from"] == f"{A}.md"
    vault.approve(BrainApproveRequest(accepted=[A, new[:-3]]), REPO)
    assert not (vault.path / f"{A}.md").exists() and (vault.path / new).is_file()


@pytest.mark.parametrize(("change", "gone"), [({"verified": "2026-12-22"}, True), ({"why": "Rewritten."}, False)])
def test_a_deleted_note_stays_deleted_unless_the_other_side_rewrote_it(vault: Vault, change: dict[str, str], gone: bool) -> None:
    (vault.worktree / f"{A}.md").unlink()
    assert vault.commit_pending("delete")
    vault.write_main(f"{A}.md", note(**change), "change")
    if gone:
        assert not (vault.ensure_pending() / f"{A}.md").exists()
    else:
        with pytest.raises(BrainError, match="merge conflict"):
            vault.ensure_pending()


# ---- the fields ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("base", "ours", "theirs", "want"),
    [
        ({"a": 1}, {"a": 1, "b": 2}, {"a": 3}, {"a": 3, "b": 2}),
        ({"a": 1, "b": 2}, {"a": 1}, {"a": 1, "b": 2, "c": 3}, {"a": 1, "c": 3}),
        ({"verified": "2026-12-01"}, {"verified": "2026-12-05"}, {"verified": "2026-12-03"}, {"verified": "2026-12-05"}),
        ({"paths": ["a", "b"]}, {"paths": ["a", "b", "c"]}, {"paths": ["b", "d"]}, {"paths": ["b", "c", "d"]}),
        ({"runs": 2}, {"runs": 3}, {"runs": 4}, {"runs": 5}),  # one more sighting here, two more there
        ({}, {"runs": 2}, {"runs": 3}, {"runs": 4}),
        # the day and the commit stay a pair: both from the side that looked last
        (
            {"last_confirmed": "2026-12-01", "confirmed_commit": "a"}, {"last_confirmed": "2026-12-05", "confirmed_commit": "b"},
            {"last_confirmed": "2026-12-03", "confirmed_commit": "c"}, {"last_confirmed": "2026-12-05", "confirmed_commit": "b"},
        ),
        ({"why": "x"}, {"why": "y"}, {"why": "z"}, None),
        ({"kind": "x"}, {}, {"kind": "z"}, None),  # removed here, changed there
        ({"verified": "2026-12-01"}, {}, {"verified": "2026-12-03"}, None),
    ],
)
def test_fields_merge_by_key(base: dict[str, Any], ours: dict[str, Any], theirs: dict[str, Any], want: dict[str, Any] | None) -> None:
    assert brain_merge.merge_meta(base, ours, theirs) == want
    assert brain_merge.merge_meta(base, theirs, ours) == want or isinstance((want or {}).get("paths"), list)  # a list: our order


def test_text_changed_in_two_places_merges_with_the_fields(vault: Vault) -> None:
    pend(vault, {f"{A}.md": note(LINES.replace("Line 1.", "First."), paths=PATHS, updated="2026-12-21")})
    vault.write_main(f"{A}.md", note(LINES.replace("Line 7.", "Last."), verified="2026-12-22"), "edit")
    text = (vault.ensure_pending() / f"{A}.md").read_text(encoding="utf-8")
    assert "First." in text and "Last." in text and "Line 1." not in text and "Line 7." not in text


def test_a_note_without_readable_frontmatter_is_left_alone() -> None:
    def never(*_a: str) -> str:
        raise AssertionError("not asked")

    assert brain_merge.merge_note("# A\n", note(), note(), never) is None
    assert brain_merge.merge_note(note(), "---\n[oops\n---\n# A\n", note(), never) is None
    assert not brain_merge.only_stamped("# A\n", "# A\n")
