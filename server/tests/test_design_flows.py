"""The flow map of a demo (design_flows.py): the static scan of the #499 demo, the merge with a walk, the cache, the
one-screen design and the ticket body. No browser: the walk is swapped for a function."""

from __future__ import annotations

import shutil
from pathlib import Path

from test_design_run import run

from mifal import design_flows as flows
from mifal.design_brief import parse_brief_markdown
from mifal.design_shots import ChromiumMissing

DESIGN = next((Path(__file__).resolve().parents[2] / "docs" / "design").glob("499-*"))
BRIEF = parse_brief_markdown((DESIGN / "brief.md").read_text(encoding="utf-8"))


def titles(found):
    return {flows.flow_title(f): f for f in found}


#: what a browser walk of the demo adds: Esc on the detail screen. The code scan cannot see key presses (the #499 demo
#: binds no Esc to the list), so an Esc transition only ever comes from a walk that sees a key binding.
ESC = [{
    "from": {"screen": "ticket-detail-triage", "state": "suggestion-present"},
    "to": {"screen": "triage-list", "state": "default"},
    "element": {"selector": "", "label": "Esc", "action": ""}, "trigger": "key",
}]


async def esc_walk(*_args):
    return list(ESC)


def test_the_499_demo_gives_its_transitions_between_screens():
    found = flows.merge(flows.static_scan(DESIGN / "demo"), ESC, BRIEF)
    got = titles(found)
    assert "Triage list · row → Ticket detail" in got and got["Triage list · row → Ticket detail"].kind == "open"
    queue = {t: f for t, f in got.items() if t.endswith("Triage all one by one → Ticket detail (queue)")}
    assert queue and next(iter(queue.values())).kind == "queue"
    assert any(t.endswith("Triage selected → Ticket detail (queue)") for t in got)
    esc = got["Ticket detail · Esc → Triage list"]
    assert esc.kind == "back" and esc.from_.state == "suggestion present"
    assert [f.id for f in found] == [f"f{i}" for i in range(1, len(found) + 1)]
    # the demo's own switcher is scaffolding; a screen the brief does not have is flagged for the owner
    assert not any("switcher" in f.from_.element.selector for f in found)
    assert titles(found)["Any screen · Boards → board-view"].ambiguous


def test_the_code_scan_alone_finds_the_way_back_to_the_list_by_its_button():
    got = titles(flows.merge(flows.static_scan(DESIGN / "demo"), [], BRIEF))
    assert "Ticket detail · Back to the list → Triage list" in got
    assert not any("Esc" in t for t in got)


def test_a_walk_that_never_ends_is_cut_off_and_the_static_scan_stands(tmp_path, monkeypatch):
    import asyncio

    async def stuck(*_args):
        await asyncio.Event().wait()

    monkeypatch.setattr(flows, "WALKER", stuck)
    monkeypatch.setattr(flows, "WALK_TIMEOUT_S", 0.05)
    got, note = run(flows.extract(demo_copy(tmp_path), "a", "v1", BRIEF))
    assert got and all(f.ambiguous for f in got) and "timed out" in note


def test_a_design_of_one_screen_has_an_empty_map_and_nothing_is_walked(tmp_path, monkeypatch):
    called = []

    async def walk(*args):
        called.append(args)
        return []

    monkeypatch.setattr(flows, "WALKER", walk)
    one = parse_brief_markdown("# Solo\n<!-- has-ui: true -->\n\n## Screens\n- **Only**: it\n")
    got, note = run(flows.extract(tmp_path, "a", "v1", one))
    assert got == [] and note == "" and called == []


def demo_copy(tmp_path: Path) -> Path:
    shutil.copytree(DESIGN / "demo", tmp_path / "options" / "a" / "v1")
    return tmp_path


def test_a_missing_browser_lists_every_transition_for_confirmation_and_is_not_cached(tmp_path, monkeypatch):
    async def missing(*_args):
        raise ChromiumMissing("no chromium")

    monkeypatch.setattr(flows, "WALKER", missing)
    design = demo_copy(tmp_path)
    got, note = run(flows.extract(design, "a", "v1", BRIEF))
    assert got and all(f.ambiguous for f in got) and "no chromium" in note
    assert flows.read_flows(design, "a", "v1") == {}  # a later run with a browser walks the demo


def test_the_map_is_cached_per_version(tmp_path, monkeypatch):
    runs = []

    async def walk(*_args):
        runs.append(1)
        return list(ESC)

    monkeypatch.setattr(flows, "WALKER", walk)
    design = demo_copy(tmp_path)
    first, _ = run(flows.extract(design, "a", "v1", BRIEF))
    second, _ = run(flows.extract(design, "a", "v1", BRIEF))
    assert runs == [1] and [f.model_dump() for f in first] == [f.model_dump() for f in second]
    assert flows.dump_flows(first).decode().count('"from"') == len(first)  # the file spells the key `from`


def two_flows():
    found = flows.merge(flows.static_scan(DESIGN / "demo"), ESC, BRIEF)
    row = next(f for f in found if f.kind == "open")
    esc = next(f for f in found if f.from_.element.label == "Esc")
    return row, esc


def test_a_ticket_lists_the_transitions_it_owns_and_applying_twice_changes_nothing():
    row, esc = two_flows()
    body = "## Goal\n\nBuild.\n\n## Acceptance criteria\n\n- It works\n\n## Out of scope\n\n- Nothing\n"
    once = flows.apply_flows(body, [row, esc])
    assert flows.apply_flows(once, [row, esc]) == once
    assert "## Flows this ticket wires" in once
    assert "- Triage list · row → Ticket detail (open)" in once
    assert "Clicking row on Triage list opens Ticket detail" in once
    assert "Pressing Esc on Ticket detail returns to Triage list" in once
    # the acceptance line sits in the acceptance section, before the next one
    assert once.index("Clicking row") < once.index("## Out of scope")
    only_esc = flows.apply_flows(once, [esc])
    assert "Clicking row" not in only_esc and "row → Ticket detail" not in only_esc and "Esc" in only_esc
    assert flows.apply_flows(once, []) == body


def test_a_body_without_acceptance_criteria_gets_the_section():
    row, _ = two_flows()
    out = flows.apply_flows("## Goal\n\nBuild.\n", [row])
    assert "## Acceptance criteria\n\n- Clicking row on Triage list opens Ticket detail" in out
