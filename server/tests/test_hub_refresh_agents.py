"""#1287: opening a repo replaces an unedited earlier built-in agent file before its runtime starts."""

from __future__ import annotations

import asyncio
import hashlib
import logging

import pytest
from api_helpers import StubRuntime
from test_hub import add, home, make_hub, mk_repo  # noqa: F401  (home is a fixture)

from mifal import attention as attention_mod
from mifal import initialize
from mifal.agents import get_agent
from mifal.config import load_project
from mifal.hub import Hub
from mifal.initialize import _seed_files

REFRESHED = ("agent-challenger.md", "agent-planner.md", "agent-spec.md")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _old(name: str) -> str:
    return f"---\nname: Old\n---\nan earlier shipped {name}\n"


@pytest.fixture
def old_versions(monkeypatch):
    """Register an 'earlier shipped' text for three agents, as `OLD_AGENT_SEED_HASHES` would list it."""
    table = dict(initialize.OLD_AGENT_SEED_HASHES)
    for name in REFRESHED:
        table[name] = frozenset({*table.get(name, frozenset()), _sha(_old(name))})
    monkeypatch.setattr(initialize, "OLD_AGENT_SEED_HASHES", table)


def _set_up_repo(home, tmp_path):  # noqa: F811
    path = mk_repo(tmp_path / "a")
    add(make_hub(home), path)
    agents = path / ".mifal" / "agents"
    for name in REFRESHED:
        (agents / name).write_text(_old(name))
    return agents


def _open(home, seen, runtime_cls=StubRuntime) -> Hub:
    def factory(ctx, slots, mode):
        rt = runtime_cls(ctx.project, ctx.engine, ctx.bus)
        orig = rt.start

        async def start():
            seen.append({n: (ctx.project.agents_dir / n).read_text() for n in REFRESHED})
            await orig()

        rt.start = start  # type: ignore[method-assign]
        return rt

    return Hub(home, runtime_factory=factory)


def _run(hub: Hub):
    async def main():
        await hub.start()
        items = [i for i in attention_mod.build(hub).items if i.id.startswith("agents_updated") or "built-in agent" in i.summary]
        await hub.stop()
        return items

    return asyncio.run(main())


def test_old_files_are_current_before_the_runtime_starts_and_the_owner_is_told_once(tmp_path, home, old_versions, caplog):  # noqa: F811
    agents = _set_up_repo(home, tmp_path)
    seeds = dict(_seed_files("agents"))
    seen: list[dict[str, str]] = []
    with caplog.at_level(logging.INFO, logger="mifal"):
        items = _run(_open(home, seen))
    assert len(seen) == 1 and all(seen[0][n] == seeds[n] for n in REFRESHED)
    assert len(items) == 1 and items[0].kind == "setup" and items[0].repo == "a"
    assert items[0].summary.startswith("Updated 3 built-in agents: ") and "Planner" in items[0].summary
    assert sum("replaced the unedited built-in agent" in r.getMessage() for r in caplog.records) == 3
    # opening it again changes nothing and shows no message
    items = _run(_open(home, []))
    assert items == [] and all((agents / n).read_text() == seeds[n] for n in REFRESHED)


def test_an_edited_file_and_a_custom_file_stay_byte_for_byte(tmp_path, home, old_versions):  # noqa: F811
    agents = _set_up_repo(home, tmp_path)
    edited = b"---\nname: Mine\n---\nmy own planner \xc3\xa9\n"
    (agents / "agent-planner.md").write_bytes(edited)
    (agents / "agent-ui-ux.md").write_bytes(b"custom agent\n")
    items = _run(_open(home, []))
    assert (agents / "agent-planner.md").read_bytes() == edited
    assert (agents / "agent-ui-ux.md").read_bytes() == b"custom agent\n"
    assert len(items) == 1 and "Updated 2 built-in agents" in items[0].summary


def test_a_write_error_is_logged_and_the_runtime_still_starts(tmp_path, home, old_versions, monkeypatch, caplog):  # noqa: F811
    agents = _set_up_repo(home, tmp_path)

    def boom(project):
        raise OSError("disk full")

    monkeypatch.setattr("mifal.hub.refreshed_seed_agent_names", boom)
    seen: list[dict[str, str]] = []
    with caplog.at_level(logging.ERROR, logger="mifal"):
        items = _run(_open(home, seen))
    assert len(seen) == 1 and items == []
    assert any("could not refresh the built-in agents" in r.getMessage() for r in caplog.records)
    assert (agents / "agent-planner.md").read_text() == _old("agent-planner.md")


def test_one_failing_write_still_reports_the_files_already_replaced(tmp_path, home, old_versions, monkeypatch, caplog):  # noqa: F811
    agents = _set_up_repo(home, tmp_path)
    real = initialize.atomic_write
    calls: list[str] = []

    def second_fails(path, text):
        calls.append(path.name)
        if len(calls) == 2:
            raise OSError("disk full")
        real(path, text)

    monkeypatch.setattr(initialize, "atomic_write", second_fails)
    seen: list[dict[str, str]] = []
    with caplog.at_level(logging.ERROR, logger="mifal"):
        items = _run(_open(home, seen))
    assert len(seen) == 1 and len(calls) == 3
    assert any("could not refresh the built-in agent " in r.getMessage() for r in caplog.records)
    assert len(items) == 1 and items[0].summary.startswith("Updated 2 built-in agents: ")
    assert sum((agents / n).read_text() == _old(n) for n in REFRESHED) == 1


def test_get_agent_says_when_an_edited_built_in_has_a_newer_version(tmp_path, home, old_versions):  # noqa: F811
    agents = _set_up_repo(home, tmp_path)
    project = load_project(agents.parent.parent)
    seeds = dict(_seed_files("agents"))
    assert get_agent(project, "agent-planner.md").newer_builtin is False  # an unedited earlier copy: it is refreshed at open
    (agents / "agent-planner.md").write_text("mine\n")
    assert get_agent(project, "agent-planner.md").newer_builtin is True
    (agents / "agent-planner.md").write_text(seeds["agent-planner.md"])
    assert get_agent(project, "agent-planner.md").newer_builtin is False
    (agents / "agent-ui-ux.md").write_text("custom\n")
    assert get_agent(project, "agent-ui-ux.md").newer_builtin is False
