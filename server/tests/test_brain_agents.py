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
from mifal.runtime.retro import brain_use, run_digest
from mifal.schemas import BrainApproveRequest, RunRecord

from test_runner_brief import make_ctx, step

A = "acme/app"
B = "other/repo"


@pytest.fixture
def vault(brain_dir: Path) -> Vault:
    return Vault(brain_dir).ensure()


def _note(repo: str, title: str, kind: str = "gotcha") -> str:
    return brain.make_note({"type": kind, "repos": [repo], "sources": []}, f"# {title}\n\n{title} summary line.")


def _merge(vault: Vault, files: dict[str, str]) -> None:
    vault.ensure_pending()
    for rel, text in files.items():
        p = vault.worktree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    vault.commit_pending("x")
    vault.approve(BrainApproveRequest(accepted=[r[:-3] for r in files]))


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


def test_menu_lists_scoped_notes_in_order_with_absolute_paths(vault: Vault) -> None:
    _seed(vault)
    menu = brain_index.note_menu(vault, A)
    lines = menu.splitlines()
    kinds = [ln.split("]]")[0] for ln in lines]
    assert kinds == [
        f"- [[repos/{A}/gotchas/g000", f"- [[repos/{A}/gotchas/g001", f"- [[repos/{A}/decisions/use-uv",
        f"- [[repos/{A}/conventions/naming", "- [[topics/pytest",
    ]
    assert all(str(vault.path) in ln and ln.rstrip().endswith(".md") for ln in lines)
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
    prompt = build_brief(_ctx(project, tmp_path, vault)).prompt
    assert "The hub text." in prompt and "### Notes" in prompt
    assert f"`{vault.path}/repos/{A}/`" in prompt
    assert f'"{sys.executable}" -m mifal brain search "<words>" --repo {A}' in prompt
    assert f'MIFAL_BRAIN_DIR="{vault.path}"' in prompt
    assert str(vault.path / "topics" / "pytest.md") in prompt


def test_no_brain_section_without_vault_or_notes(project: Project, tmp_path: Path, vault: Vault) -> None:
    assert "Brain briefing" not in build_brief(make_ctx(project, tmp_path)).prompt
    assert brain_index.note_menu(vault, A) == ""
    assert brain_section(role="coder", hub="", menu="", vault=str(vault.path), repo=A) == ""
    other = tmp_path / "other"
    other.mkdir()
    assert "Brain briefing" not in build_brief(make_ctx(project, other, brain_vault=str(vault.path), brain_repo=A)).prompt


_GUIDANCE = {
    "planner": "Before asking the person", "coder": "read the gotchas in the menu",
    "repairer": "search the brain for the failing command",
}


@pytest.mark.parametrize("role", ["planner", "coder", "repairer", "reviewer", "researcher", "explorer"])
def test_guidance_per_role(role: str) -> None:
    text = brain_section(role=role, hub="hub", menu="- [[x]] (gotcha): s", vault="/v", repo=A)
    for name, marker in _GUIDANCE.items():
        assert (marker in text) == (name == role), (role, name)


def test_reviewer_brief_gets_no_guidance(project: Project, tmp_path: Path, vault: Vault) -> None:
    _seed(vault)
    prompt = build_brief(_ctx(project, tmp_path, vault, role="reviewer")).prompt
    assert "The hub text." in prompt and "### Notes" in prompt
    for marker in ("Before asking the person", "gotchas in the menu", "failing command"):
        assert marker not in prompt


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
        with_hub = brain_section(role=role, hub="HUBTEXT", menu=menu, vault=str(vault.path), repo=A)
        added = len(with_hub) - len("## Brain briefing (what earlier runs learned about this repo)\n\nHUBTEXT\n\n") + 0
        assert added < 4000, (role, added)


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
    cmd = f'MIFAL_BRAIN_DIR="{vault.path}" "{sys.executable}" -m mifal brain search "x y" --repo {A}'
    assert bash_denial(cmd, cwd) is None
    for line in brain_index.note_menu(vault, A).splitlines():
        path = line.rsplit(" · ", 1)[1]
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
