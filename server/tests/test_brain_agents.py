"""Issue #19: agents use the brain beyond the hub: note menu, real path and command, role guidance, repair brief,
`python -m mifal`, and the "Brain use" lines of the run digest."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mifal import brain, brain_index
from mifal.brain import Vault
from mifal.config import Project
from mifal.runtime.agent_sdk import bash_denial, path_denial
from mifal.runtime.brief import RepairBriefContext, brain_section, build_brief, build_repair_brief
from mifal.runtime.roles import brain_search_prefix, brain_search_tool, can_search, tools_for
from mifal.runtime.retro import brain_use, run_digest
from mifal.schemas import RunRecord

from test_runner_brief import make_ctx, step

A = "acme/app"
B = "other/repo"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def _note(repo: str, title: str, kind: str = "gotcha") -> str:
    return brain.make_note({"type": kind, "repos": [repo], "sources": []}, f"# {title}\n\n{title} summary line.")


def _merge(vault: Vault, files: dict[str, str]) -> None:
    """Put the notes on main in one commit (what an approved pending branch ends as, without the per-note git
    processes `approve` spends on a 200-note branch; `approve` itself is covered in test_brain.py)."""
    for rel, text in files.items():
        p = vault.path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    vault._commit_all("seed notes")
    brain_index.rebuild(vault)


def _seed(vault: Vault, n_gotchas: int = 2) -> None:
    files = {
        f"repos/{A}/_hub.md": brain.make_note({"type": "hub", "repos": [A], "sources": []}, "# hub\n\nThe hub."),
        f"repos/{A}/how-to-run.md": _note(A, "How to run", "how-to-run"),
        f"repos/{A}/decisions/use-uv.md": _note(A, "Use uv", "decision"),
        f"repos/{A}/conventions/naming.md": _note(A, "Naming", "convention"),
        "topics/pytest.md": _note(A, "Pytest tips", "topic"),
        f"repos/{B}/gotchas/secret.md": _note(B, "Other repo secret"),
        f"repos/{B}/_hub.md": brain.make_note({"type": "hub", "repos": [B], "sources": []}, "# hub\n\nOther hub."),
    }
    for i in range(n_gotchas):
        files[f"repos/{A}/gotchas/g{i:03d}.md"] = _note(A, f"Gotcha number {i}")
    _merge(vault, files)


def test_menu_lists_scoped_notes_in_order_with_vault_relative_paths(vault: Vault) -> None:
    _seed(vault)
    menu = brain_index.note_menu(vault, A)
    lines = menu.splitlines()
    kinds = [ln.split("]]")[0] for ln in lines]
    assert kinds == [
        f"- [[repos/{A}/gotchas/g000", f"- [[repos/{A}/gotchas/g001", f"- [[repos/{A}/decisions/use-uv",
        f"- [[repos/{A}/conventions/naming", "- [[topics/pytest",
    ]
    assert all(str(vault.path) not in ln and " · " not in ln for ln in lines)
    for banned in ("_hub", "how-to-run", B, "raw/", "Other repo"):
        assert banned not in menu


def test_menu_cap_lines_and_chars(vault: Vault) -> None:
    _seed(vault, n_gotchas=200)
    menu = brain_index.note_menu(vault, A)
    lines = menu.splitlines()
    assert len(lines) <= brain_index.MENU_MAX_LINES and len(menu) <= brain_index.MENU_MAX_CHARS
    assert lines[-1].startswith("…and ") and "more: search with" in lines[-1]
    shown = len(lines) - 1
    assert f"…and {203 - shown} more" in lines[-1]  # 200 gotchas + decision + convention + topic + (hub excluded)
    assert brain_index.note_menu(vault, "nobody/none") == ""


def test_empty_vault_has_no_menu(vault: Vault) -> None:
    assert brain_index.note_menu(vault, A) == ""


def _ctx(project: Project, tmp_path: Path, vault: Vault, role: str = "coder", **kw):
    return make_ctx(
        project, tmp_path, role=role, brain_hub="The hub text.", brain_menu=brain_index.note_menu(vault, A),
        brain_vault=str(vault.path), brain_repo=A, **kw,
    )


def test_brief_has_hub_menu_path_and_command(project: Project, tmp_path: Path, vault: Vault) -> None:
    _seed(vault)
    prompt = build_brief(_ctx(project, tmp_path, vault, brain_search=True)).prompt
    assert "The hub text." in prompt and "### Notes" in prompt
    assert f"`{vault.path}`" in prompt and f"`repos/{A}/`" in prompt
    assert f'{brain_search_prefix()} "<words>" --repo {A} --vault "{vault.path}"' in prompt
    assert "[[topics/pytest]]" in prompt
    assert str(vault.path) not in prompt.split("### Notes", 1)[1]  # the base path is stated once, not per line


def test_no_brain_section_without_vault_or_notes(project: Project, tmp_path: Path, vault: Vault) -> None:
    assert "Brain briefing" not in build_brief(make_ctx(project, tmp_path)).prompt
    assert brain_index.note_menu(vault, A) == ""
    assert brain_section(role="coder", hub="", menu="", vault=str(vault.path), repo=A) == ""
    other = tmp_path / "other"
    other.mkdir()
    assert "Brain briefing" not in build_brief(make_ctx(project, other, brain_vault=str(vault.path), brain_repo=A)).prompt


_GUIDANCE = {
    "planner": "Before asking the person", "coder": "read the gotchas in the menu",
    "repairer": "search the brain for the failing command", "reviewer": "match the changed files",
}
_MENU = f"- [[repos/{A}/decisions/x]] (decision): s\n- [[repos/{A}/gotchas/y]] (gotcha): s"


@pytest.mark.parametrize("role", ["planner", "coder", "repairer", "reviewer", "researcher", "explorer"])
def test_guidance_per_role(role: str) -> None:
    text = brain_section(role=role, hub="hub", menu=_MENU, vault="/v", repo=A)
    for name, marker in _GUIDANCE.items():
        assert (marker in text) == (name == role), (role, name)


def test_reviewer_brief_gets_one_line_of_guidance(project: Project, tmp_path: Path, vault: Vault) -> None:
    _seed(vault)
    prompt = build_brief(_ctx(project, tmp_path, vault, role="reviewer")).prompt
    assert "The hub text." in prompt and "### Notes" in prompt and "match the changed files" in prompt
    for marker in ("Before asking the person", "gotchas in the menu that match the files", "failing command"):
        assert marker not in prompt


def test_planner_guidance_names_only_folders_with_notes() -> None:
    gotchas_only = f"- [[repos/{A}/gotchas/y]] (gotcha): s"
    assert "Before asking" not in brain_section(role="planner", hub="h", menu=gotchas_only, vault="/v", repo=A)
    text = brain_section(role="planner", hub="h", menu=_MENU, vault="/v", repo=A)
    assert "`decisions/`" in text and "`conventions/`" not in text
    both = _MENU + f"\n- [[repos/{A}/conventions/z]] (convention): s"
    assert "`decisions/` and `conventions/`" in brain_section(role="planner", hub="h", menu=both, vault="/v", repo=A)


def test_repair_brief_has_brain_and_guidance(project: Project, tmp_path: Path, vault: Vault) -> None:
    _seed(vault)
    run = RunRecord(ticket="7", seq=1, kind="issue", created_at="t")
    ctx = RepairBriefContext(
        project=project, run=run, target="n1", name="Run tests", reason="boom", brain_hub="The hub text.",
        brain_menu=brain_index.note_menu(vault, A), brain_vault=str(vault.path), brain_repo=A,
    )
    prompt = build_repair_brief(ctx).prompt
    assert "The hub text." in prompt and "### Notes" in prompt and "-m mifal brain search" in prompt
    assert "search the brain for the failing command" in prompt and "cite the note" in prompt
    bare = build_repair_brief(RepairBriefContext(project=project, run=run, target="n1", name="t", reason="r")).prompt
    assert "Brain briefing" not in bare


def test_size_budget_with_200_notes(vault: Vault) -> None:
    _seed(vault, n_gotchas=200)
    menu = brain_index.note_menu(vault, A)
    for role in ("planner", "coder", "repairer", "reviewer"):
        with_hub = brain_section(role=role, hub="HUBTEXT", menu=menu, vault=str(vault.path), repo=A, search=True)
        added = len(with_hub) - len("## Brain briefing (what earlier runs learned about this repo)\n\nHUBTEXT\n\n") + 0
        assert added < 7500, (role, added)


def test_python_dash_m_mifal_brain_search(vault: Vault, brain_dir: Path) -> None:
    _seed(vault)
    env = {k: v for k, v in os.environ.items() if k != "MIFAL_BIND_HOST"}
    env["MIFAL_BRAIN_DIR"] = str(brain_dir)
    cmd = [sys.executable, "-m", "mifal", "brain", "search", "pytest", "--repo", A]
    res = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    assert res.returncode == 0, res.stderr
    assert "topics/pytest.md" in res.stdout and B not in res.stdout


def test_path_guard_allows_search_and_menu_reads_but_not_other_repos(vault: Vault, tmp_path: Path) -> None:
    _seed(vault)
    cwd = tmp_path / "wt"
    cwd.mkdir()
    scope = vault.read_scope(A)
    cmd = f'{brain_search_prefix()} "x y" --repo {A} --vault "{vault.path}"'
    assert bash_denial(cmd, cwd) is None
    for line in brain_index.note_menu(vault, A).splitlines():
        path = str(vault.path / (line.split("[[", 1)[1].split("]]")[0] + ".md"))
        assert path_denial("Read", {"file_path": path}, cwd, scope) is None
    other = str(vault.path / "repos" / B / "gotchas" / "secret.md")
    assert path_denial("Read", {"file_path": other}, cwd, scope) is not None
    assert path_denial("Read", {"file_path": str(vault.path / "raw" / "x.md")}, cwd, scope) is not None
    assert path_denial("Write", {"file_path": str(vault.path / "topics" / "pytest.md")}, cwd, scope) is not None


def _trace(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps({"seq": i, "ts": "t", **e}) for i, e in enumerate(entries)) + "\n")


def test_brain_use_counts_reads_and_searches(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    t = tmp_path / "trace.jsonl"
    _trace(t, [
        {"kind": "tool_use", "tool": "Read", "input": {"file_path": f"{vault}/repos/a/b/gotchas/x.md"}},
        {"kind": "tool_use", "tool": "Read", "input": {"file_path": f"{vault}/topics/uv.md"}},
        {"kind": "tool_use", "tool": "Read", "input": {"file_path": f"{vault}/topics/uv.md"}},
        {"kind": "tool_use", "tool": "Read", "input": {"file_path": "/work/src/a.py"}},
        {"kind": "tool_use", "tool": "Bash", "input": {"command": 'python -m mifal brain search "uv" --repo a/b'}},
        {"kind": "tool_result", "tool": "Read", "text": f"{vault}/topics/uv.md"},
    ])
    reads, searches, notes = brain_use(t, vault)
    assert (reads, searches) == (3, 1)
    assert notes == ["repos/a/b/gotchas/x.md", "topics/uv.md"]
    assert brain_use(tmp_path / "missing.jsonl", vault) == (0, 0, [])


def test_run_digest_brain_use_lines(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    run_dir = tmp_path / "run"
    s1 = step(1, "Coder", "agent", role="coder")
    s2 = step(2, "Review", "agent", role="reviewer")
    _trace(run_dir / "steps" / s1.id / "trace.jsonl", [
        {"kind": "tool_use", "tool": "Read", "input": {"file_path": f"{vault}/topics/uv.md"}},
    ])
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", status="succeeded", steps=[s1, s2])
    digest = run_digest(rec, run_dir, [], vault)
    assert "## Brain use" in digest
    assert "- Coder: 1 vault read(s), 0 brain search(es); notes: topics/uv.md" in digest
    assert "- Review: 0 vault read(s), 0 brain search(es)" in digest


def test_search_offered_only_to_roles_that_can_run_it(project: Project, tmp_path: Path, vault: Vault) -> None:
    _seed(vault)
    for role in ("planner", "coder", "reviewer", "researcher", "explorer", "repairer"):
        for brain_on in (False, True):
            tools = tools_for(role, None, brain=brain_on)  # type: ignore[arg-type]
            searchable = can_search(tools)
            text = brain_section(role=role, hub="h", menu=_MENU, vault=str(vault.path), repo=A, search=searchable)
            assert ("brain search" in text) == searchable, (role, brain_on)
    # read-only roles get exactly the one search pattern, and only with the brain on
    for role in ("planner", "reviewer", "researcher"):
        assert brain_search_tool() not in tools_for(role, None)  # type: ignore[arg-type]
        assert brain_search_tool() in tools_for(role, None, brain=True)  # type: ignore[arg-type]
    assert brain_search_tool() not in tools_for("coder", None, brain=True)
    # a custom agent with limited tools and no brain pattern gets no search line
    assert not can_search(["Read", "Grep", "Bash(git log:*)"])


def test_menu_ranks_by_relevance_and_fits_46_notes(vault: Vault) -> None:
    files = {f"repos/{A}/gotchas/note-{i:02d}.md": _note(A, f"Alpha gotcha {i}") for i in range(45)}
    files[f"repos/{A}/gotchas/zzz-timeout.md"] = _note(A, "Test timeout of 600s kills the suite")
    _merge(vault, files)
    menu = brain_index.note_menu(vault, A, "the pytest timeout kills the suite")
    lines = menu.splitlines()
    assert len(lines) == 46 and "more:" not in menu
    assert "zzz-timeout" in lines[0]
    assert "zzz-timeout" in brain_index.note_menu(vault, A).splitlines()[-1]  # without relevance: by path


def test_failure_notes_hit_and_miss(vault: Vault) -> None:
    _merge(vault, {
        f"repos/{A}/gotchas/test-timeout.md": _note(A, "The 600s pytest timeout kills the server suite"),
        f"repos/{A}/gotchas/other.md": _note(A, "Unrelated css thing"),
    })
    hits = brain_index.failure_notes(vault, A, "uv run pytest -q", "Timeout: pytest killed after 600s timeout\n")
    assert hits and hits[0][0].endswith("test-timeout") and "600s pytest timeout" in hits[0][1]
    assert len(hits) <= 3 and all(len(body) <= 1501 for _, body in hits)
    assert brain_index.failure_notes(vault, A, "make zzqx", "qqqq wwww eeee") == []
    assert brain_index.failure_notes(vault, A, "", "") == []


def test_repair_and_fix_briefs_inline_matching_notes(project: Project, tmp_path: Path, vault: Vault) -> None:
    notes = [("repos/a/b/gotchas/t", "# Timeout\n\nUse -n 4 under 600s.")]
    repair = build_repair_brief(RepairBriefContext(
        project=project, run=RunRecord(ticket="1", seq=1, kind="issue", created_at="t"), target="t", name="Tests",
        reason="failed", failure_notes=notes,
    )).prompt
    assert "## Notes that match this failure" in repair and "Use -n 4 under 600s." in repair
    ctx = make_ctx(project, tmp_path, failure_notes=notes)
    fix = build_brief(ctx).prompt
    assert "## Notes that match this failure" in fix and "Use -n 4 under 600s." in fix
    ctx.failure_notes = []
    assert "Notes that match this failure" not in build_brief(ctx).prompt


def test_stray_notes_are_flagged_and_removed(vault: Vault) -> None:
    _seed(vault)
    wt = vault.ensure_pending()
    (wt / "root-note.md").write_text("x", encoding="utf-8")
    (wt / "gotchas").mkdir()
    (wt / "gotchas" / "g.md").write_text("x", encoding="utf-8")
    good = wt / "repos" / A / "gotchas" / "ok.md"
    good.write_text("x", encoding="utf-8")
    (wt / "topics" / "t.md").write_text("x", encoding="utf-8")
    assert brain.stray_notes(vault, wt, A) == ["gotchas/g.md", "root-note.md"]
    assert brain.remove_strays(vault, wt, A) == ["gotchas/g.md", "root-note.md"]
    assert brain.stray_notes(vault, wt, A) == [] and good.exists() and not (wt / "root-note.md").exists()


def test_run_chat_gets_hub_menu_and_search(vault: Vault) -> None:
    from mifal.run_chat import _brain_for_chat
    from mifal.schemas import RuntimeSettings

    assert _brain_for_chat(RuntimeSettings(repo=A), "x") == ("", [])  # no merged notes yet
    _seed(vault)
    text, dirs = _brain_for_chat(RuntimeSettings(repo=A), "naming")
    assert "Brain briefing" in text and "brain search" in text and f"repos/{A}/conventions/naming]]" in text
    assert vault.path / "topics" in dirs
    assert _brain_for_chat(RuntimeSettings(), "x") == ("", [])


def test_search_rule_is_a_literal_prefix_of_the_prompt_command() -> None:
    cmd = f'{brain_search_prefix()} "<words>" --repo r'
    assert brain_search_tool() == f"Bash({brain_search_prefix()}:*)"
    assert cmd.startswith(brain_search_tool()[len("Bash("):-len(":*)")])


def test_failure_notes_need_two_shared_words(vault: Vault) -> None:
    _seed(vault)
    # only one common word ("pytest") overlaps with any note: no match
    assert brain_index.failure_notes(vault, A, "uv run pytest", "pytest zzqx") == []


def test_brain_use_ignores_text_that_only_mentions_a_search(tmp_path: Path) -> None:
    """The 18 phantom searches of runs 19, 98 and 157: edits and greps of the words `mifal brain search`."""
    vault = tmp_path / "vault"
    t = tmp_path / "trace.jsonl"
    _trace(t, [
        {"kind": "tool_use", "tool": "Edit", "input": {"file_path": "/r/brief.py", "new_string": "mifal brain search"}},
        {"kind": "tool_use", "tool": "Bash", "input": {"command": 'grep -rn "mifal brain search" server/'}},
        {"kind": "tool_use", "tool": "Grep", "input": {"pattern": "brain search", "path": "/r/mifal"}},
    ])
    assert brain_use(t, vault) == (0, 0, [])
    _trace(t, [{"kind": "tool_use", "tool": "Bash", "input": {"command": "mifal brain search uv --repo a/b"}}])
    assert brain_use(t, vault)[1] == 1
