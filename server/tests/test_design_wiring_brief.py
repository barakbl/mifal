"""#531: the briefs of a design ticket with owned transitions: the reviewers' flow map and the e2e rule of the
planner and the Coder."""

from __future__ import annotations

from pathlib import Path

from test_design_flows import two_flows
from test_runner_brief import _design_issue, make_ctx

from mifal import design_flows
from mifal.config import Project
from mifal.runtime import design_wiring
from mifal.runtime.brief import build_brief
from mifal.runtime.ports import GhIssueDetail

REF = "7-settings"


def ticket(project: Project, tmp_path: Path, role: str):
    row, esc = two_flows()
    d = tmp_path / "wt" / "docs" / "design" / REF
    d.mkdir(parents=True)
    (d / "flows.json").write_bytes(design_flows.dump_flows([row, esc]))
    body = f"<!-- mifal:design {REF} -->\n" + design_flows.apply_flows("## Goal\n\nBuild it.\n", [row])
    issue = GhIssueDetail(number=7, title="Build settings", body=body, comments=[])
    assert design_wiring.owned_flow_ids(body) == [row.id]
    return build_brief(make_ctx(project, tmp_path, role=role, issue=issue)).prompt, row, esc


def test_reviewers_get_the_flow_map_with_the_tickets_transitions_marked(project: Project, tmp_path: Path) -> None:
    title = design_flows.flow_title
    p, row, esc = ticket(project, tmp_path, "reviewer")
    assert "### Flow map" in p and f"- [OWNED] {title(row)}" in p and f"- {title(esc)} · id {esc.id}" in p
    assert "`blocking`" in p and "real route" in p and "placeholder tracking ticket" in p
    assert "[OWNED] " + title(esc) not in p


def test_the_flow_map_needs_no_screenshots_and_a_missing_flows_file_is_a_note(project: Project, tmp_path: Path) -> None:
    p, _, _ = ticket(project, tmp_path, "reviewer")
    assert "### Flow map" in p and "## Design" not in p  # no screenshots folder: still the map; the shots are the Spec review's
    (tmp_path / "wt" / "docs" / "design" / REF / "flows.json").unlink()
    issue = GhIssueDetail(number=7, title="x", body=f"<!-- mifal:design {REF} -->\n- x <!-- mifal:flow f1 -->\n", comments=[])
    p2 = build_brief(make_ctx(project, tmp_path / "again", role="reviewer", issue=issue)).prompt
    assert "### Flow map" in p2 and "no flow map to check" in p2


def test_planner_and_coder_get_the_e2e_per_transition_rule_and_others_do_not(project: Project, tmp_path: Path) -> None:
    for role in ("planner", "coder"):
        p, _, _ = ticket(project, tmp_path / role, role)
        assert "one Playwright e2e test per transition" in p and "assert the `to` route and a landmark" in p
    plain = build_brief(make_ctx(project, tmp_path / "plain", role="coder", issue=_design_issue())).prompt
    assert "Playwright e2e" not in plain
    rev, _, _ = ticket(project, tmp_path / "rev", "reviewer")
    assert "e2e test per transition" not in rev
