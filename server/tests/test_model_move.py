"""Issue #1349: unedited seeds move to 5.6 by themselves; what a person changed moves only with the Move button."""

from __future__ import annotations

import hashlib
import re

import pytest
from api_helpers import ctx_of, save_workflow

from mifal import initialize, model_move, models
from mifal.agents import get_agent
from mifal.config import Project
from mifal.initialize import _seed_files
from mifal.workflows import WorkflowStore

R = "/api/repos/test/models/move"
OLD_S, OLD_O = "claude-sonnet-5-5", "claude-opus-5-5"


def _as_shipped_before(text: str) -> str:
    return text.replace(models.SONNET, OLD_S).replace(models.OPUS, OLD_O)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_the_hashes_of_todays_seeds_are_registered():
    """Every seed that moved to 5.6 was shipped before with the 5.5 ids: its hash is in OLD_AGENT_SEED_HASHES."""
    seeds = dict(_seed_files("agents"))
    moved = [n for n, t in seeds.items() if re.search(r"^model: claude-(sonnet|opus)-5-6$", t, re.M)]
    assert moved
    for name in moved:
        assert _sha(_as_shipped_before(seeds[name])) in initialize.OLD_AGENT_SEED_HASHES[name], name


def test_an_unedited_agent_moves_an_edited_one_and_an_unknown_model_stay(project: Project):
    seeds = dict(_seed_files("agents"))
    agents = project.agents_dir
    agents.mkdir(parents=True, exist_ok=True)
    (agents / "agent-coder.md").write_text(_as_shipped_before(seeds["agent-coder.md"]))  # nobody edited it
    edited = _as_shipped_before(seeds["agent-reviewer.md"]) + "\nMy own rule.\n"
    (agents / "agent-reviewer.md").write_text(edited)
    fable = seeds["agent-manager.md"].replace(models.SONNET, "claude-fable-5-2")
    (agents / "agent-manager.md").write_text(fable)
    assert initialize._refresh_seed_agents(project)
    assert (agents / "agent-coder.md").read_text() == seeds["agent-coder.md"]
    assert get_agent(project, "agent-coder.md").model == models.SONNET
    assert (agents / "agent-reviewer.md").read_text() == edited
    assert (agents / "agent-manager.md").read_text() == fable


def _repo(project: Project) -> None:
    agents = project.agents_dir
    agents.mkdir(parents=True, exist_ok=True)
    (agents / "agent-a.md").write_text(f"---\nname: A\nmodel: {OLD_S}\neffort: high\n---\nmodel: {OLD_S} in the body stays\n")
    (agents / "agent-b.md").write_text(f"---\nname: B\nmodel: '{OLD_O}'\n---\nbody\n")
    (agents / "agent-c.md").write_text("---\nname: C\nmodel: claude-fable-5-2\n---\nbody\n")
    (agents / "agent-d.md").write_text(f"---\nname: D\nmodel: {models.SONNET}\n---\nbody\n")


def test_scan_lists_the_older_models_only(project: Project):
    _repo(project)
    items = model_move.scan(project)
    assert [(i.where, i.from_, i.to) for i in items] == [
        ("agent-a.md", OLD_S, models.SONNET), ("agent-b.md", OLD_O, models.OPUS),
    ]
    p = model_move.preview(project)
    assert p.count == 2 and p.summary == "2 agents still use Opus 5.5 and Sonnet 5.5"


def test_apply_changes_only_the_model_value_and_a_second_apply_changes_nothing(project: Project):
    _repo(project)
    before = {p.name: p.read_text() for p in project.agents_dir.glob("*.md")}
    changed = model_move.apply(project)
    assert len(changed) == 2
    for name, text in before.items():
        now = (project.agents_dir / name).read_text()
        want = text.replace(f"model: {OLD_S}\neffort", f"model: {models.SONNET}\neffort").replace(f"model: '{OLD_O}'", f"model: '{models.OPUS}'")
        assert now == want, name  # nothing else in the file moved, not even the body
    assert model_move.apply(project) == []
    assert model_move.scan(project) == []


def test_a_workflow_node_and_the_repo_setting_move_too(project: Project, client):
    ctx = ctx_of(client)
    save_workflow(ctx.project, ctx.engine, "wf", activate=True)
    store = WorkflowStore(ctx.project)
    path = store.dir("wf") / "versions" / "v1.yaml"
    text = path.read_text()
    assert "model: null" in text
    path.write_text(text.replace("model: null", f"model: {OLD_O}", 1))
    ctx.project.config_path.write_text(f"runtime:\n  default_model: {OLD_S}\n")
    items = model_move.scan(ctx.project)
    assert {(i.kind, i.from_) for i in items} == {("workflow", OLD_O), ("setting", OLD_S)}
    model_move.apply(ctx.project)
    assert path.read_text() == text.replace("model: null", f"model: {models.OPUS}", 1)
    assert ctx.project.config_path.read_text() == f"runtime:\n  default_model: {models.SONNET}\n"
    assert model_move.scan(ctx.project) == []


def test_the_api_lists_first_then_changes_then_finds_nothing(project: Project, client):
    _repo(ctx_of(client).project)
    first = client.get(R).json()
    assert first["count"] == 2 and first["target"] == "Sonnet 5.6 and Opus 5.6"
    assert client.get(R).json()["count"] == 2  # the preview changed nothing
    done = client.post(R).json()
    assert done["count"] == 2
    again = client.post(R).json()
    assert again["count"] == 0 and again["items"] == []
    assert client.get(R).json()["count"] == 0


def test_an_unedited_designer_of_before_the_iphone_rules_is_replaced(project: Project, monkeypatch):
    """#1377: the designer's new layout rules reach repos that use the built-in designer, like other seed changes."""
    seeds = dict(_seed_files("agents"))
    text = seeds["agent-designer.md"]
    assert "Layout rules" in text and "safe-area-inset" in text and "pointer: coarse" in text and "768 and 1100" in text
    # the file as shipped just before this change is registered (its hash was taken from the commit before)
    assert "4ca6c0a62c15d94c92fec803157fb7784ae75aca21aaf26dffc02be810e059ef" in initialize.OLD_AGENT_SEED_HASHES["agent-designer.md"]
    previous = "---\nmodel: claude-opus-5-6\n---\nthe designer before the foldable iPhone rules\n"
    monkeypatch.setitem(
        initialize.OLD_AGENT_SEED_HASHES, "agent-designer.md",
        initialize.OLD_AGENT_SEED_HASHES["agent-designer.md"] | {_sha(previous)},
    )
    agents = project.agents_dir
    agents.mkdir(parents=True, exist_ok=True)
    (agents / "agent-designer.md").write_text(previous)  # nobody edited it
    assert "agent-designer.md" in initialize._refresh_seed_agents(project)
    assert (agents / "agent-designer.md").read_text() == text
    edited = previous + "My own rule.\n"
    (agents / "agent-designer.md").write_text(edited)  # an edited copy stays
    assert "agent-designer.md" not in initialize._refresh_seed_agents(project)
    assert (agents / "agent-designer.md").read_text() == edited
