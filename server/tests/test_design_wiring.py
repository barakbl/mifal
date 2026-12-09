"""#531: the owned transitions of a design ticket: the flow map of the reviewers' brief and the plan's e2e tests."""

from __future__ import annotations

import json

from test_design_flows import two_flows

from mifal import design_flows as flows
from mifal.runtime import design_wiring as wiring

BODY = "## Goal\n\nBuild.\n\n## Acceptance criteria\n\n- It works\n\n## Out of scope\n\n- Nothing\n"


def owned_body(*owned):
    return "<!-- mifal:design 7-x -->\n" + flows.apply_flows(BODY, list(owned))


def test_the_owned_ids_come_from_the_ticket_body():
    row, esc = two_flows()
    assert wiring.owned_flow_ids(owned_body(row, esc)) == [row.id, esc.id]
    assert wiring.owned_flow_ids(BODY) == []


def test_the_map_marks_the_owned_transitions_and_lists_the_rest():
    row, esc = two_flows()
    text = wiring.render_map([esc, row], [row.id])
    first, second = text.splitlines()
    assert first.startswith("- [OWNED] " + flows.flow_title(row)) and "this ticket" in first
    assert second == f"- {flows.flow_title(esc)} · id {esc.id}"


def test_a_plan_without_a_test_for_an_owned_transition_has_that_gap():
    row, esc = two_flows()
    plan = f"## Steps\n\n1. Wire {flows.flow_title(esc)}.\n\n## Tests\n\n- e2e: {flows.flow_title(row)}\n"
    assert wiring.plan_gaps(plan, [row, esc]) == [esc]  # named in Steps only: no test
    both = plan + f"- e2e: {flows.flow_title(esc)}\n"
    assert wiring.plan_gaps(both, [row, esc]) == []
    assert wiring.plan_gaps(f"## Tests\n\n- e2e for {row.id} and {esc.id}\n", [row, esc]) == []


def test_the_gaps_section_is_replaced_not_stacked():
    row, esc = two_flows()
    once = wiring.with_plan_gaps("## Tests\n\n- none\n", [row, esc])
    assert once.count("## Plan gaps") == 1 and flows.flow_title(esc) in once
    twice = wiring.with_plan_gaps(once, [esc])
    assert twice.count("## Plan gaps") == 1 and flows.flow_title(row) not in twice
    assert "Plan gaps" not in wiring.with_plan_gaps(once, [])


def test_a_missing_or_bad_flows_file_is_an_empty_map(tmp_path):
    assert wiring.load_map(tmp_path, "7-x") == []
    d = tmp_path / "docs" / "design" / "7-x"
    d.mkdir(parents=True)
    (d / "flows.json").write_text("not json")
    assert wiring.load_map(tmp_path, "7-x") == []
    row, _ = two_flows()
    (d / "flows.json").write_bytes(flows.dump_flows([row]))
    assert [f.id for f in wiring.load_map(tmp_path, "7-x")] == [row.id]
    assert json.loads((d / "flows.json").read_text())[0]["id"] == row.id
