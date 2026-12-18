"""The `ReadBrain` extra tool (#1047): what `skill_runner.apply` adds to a skill turn."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from test_brain_agents import A, B, _seed, vault  # noqa: F401  (fixture + seed)

from mifal import skill_runner
from mifal.runtime.ports import AgentRequest
from mifal.runtime.roles import brain_search_tool
from mifal.schemas import RuntimeSettings, SkillExtraTool
from mifal.schemas.skills import SKILL_EXTRA_TOOLS


def _areq(tmp_path: Path, tools=("Read",), prompt="naming") -> AgentRequest:
    return AgentRequest(
        step_dir=tmp_path / "step", cwd=tmp_path, role="orchestrator", agent_file=None, node_name="n",
        system_prompt="s", prompt=prompt, model="m", tools=list(tools), max_turns=3, timeout_s=10, max_budget_usd=1.0,
    )


def _skill(tools: list[str]) -> skill_runner.ResolvedSkill:
    view = SimpleNamespace(id="x", name="x", model=None, effort=None, budget_usd=None, builtin=False)
    return skill_runner.ResolvedSkill(view=view, args="", allowed_tools=tools)  # type: ignore[arg-type]


def _apply(tmp_path, approved, settings, **kw):
    return skill_runner.apply(_areq(tmp_path, **kw), _skill(approved), tmp_path / "scratch", settings=settings)


def test_read_brain_is_in_the_fixed_list() -> None:
    assert "ReadBrain" in SKILL_EXTRA_TOOLS and "ReadBrain" in SkillExtraTool.__args__
    assert skill_runner.EXTRA_TOOLS["ReadBrain"] == ["Read"]


def test_read_brain_adds_search_notes_and_section(vault, tmp_path) -> None:  # noqa: F811
    _seed(vault)
    out = _apply(tmp_path, ["ReadBrain"], RuntimeSettings(repo=A), tools=())
    assert brain_search_tool() in out.tools and "Read" in out.tools
    assert vault.repo_dir(A) in out.read_dirs and vault.repo_dir(B) not in out.read_dirs
    assert "Brain briefing" in out.prompt and out.prompt.rstrip().endswith("naming")
    assert not {"Write", "Edit", "NotebookEdit"} & set(out.tools)


def test_without_read_brain_nothing_is_added(vault, tmp_path) -> None:  # noqa: F811
    _seed(vault)
    out = _apply(tmp_path, [], RuntimeSettings(repo=A))
    assert brain_search_tool() not in out.tools and vault.repo_dir(A) not in out.read_dirs
    assert "Brain briefing" not in out.prompt


def test_no_vault_repo_or_note_runs_without_it(vault, tmp_path) -> None:  # noqa: F811
    for settings in (RuntimeSettings(repo=A), RuntimeSettings(), None):  # vault has no merged note yet
        out = _apply(tmp_path, ["ReadBrain"], settings)
        assert brain_search_tool() not in out.tools and "Brain briefing" not in out.prompt
    _seed(vault)
    out = _apply(tmp_path, ["ReadBrain"], RuntimeSettings())
    assert brain_search_tool() not in out.tools and vault.repo_dir(A) not in out.read_dirs


def test_missing_vault_dir_does_not_fail(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "nope"))
    out = _apply(tmp_path, ["ReadBrain"], RuntimeSettings(repo=A))
    assert brain_search_tool() not in out.tools


def test_a_chat_that_already_has_the_brain_is_not_given_the_section_twice(vault, tmp_path) -> None:  # noqa: F811
    _seed(vault)
    out = _apply(tmp_path, ["ReadBrain"], RuntimeSettings(repo=A), tools=("Read", brain_search_tool()), prompt="BRAIN naming")
    assert out.tools.count(brain_search_tool()) == 1
    assert out.prompt.count("Brain briefing") == 0
