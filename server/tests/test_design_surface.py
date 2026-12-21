"""#1282: the split keeps the surface of the picked option (a drawer is not a full-window page), Finish warns when no
ticket has it, and the Spec review gets the surface as a requirement."""

from __future__ import annotations

from test_design_finish import ready  # noqa: F401  (autouse fixture)
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_finish as df
from mifal.design_brief import SURFACES, surfaces_named
from mifal.runtime import layout_spec
from mifal.schemas import FinishTicket

NAME = "Kanban board with drawer"
DIRECTION = "Clicking a card opens a side drawer (a full-screen sheet on a phone)"


def ticket(surface: str, key: str = "t1") -> FinishTicket:
    body = (
        "## Layout\n\n### Challenge detail\n\n"
        f"- Surface (design decision): {surface}\n- Desktop: two columns\n- Phone (360): one column\n\n## Tests\n\nx\n"
    )
    return FinishTicket(key=key, title=key, body=body)


def test_1197_a_full_window_page_for_a_drawer_is_reported_and_a_drawer_is_not():
    found = df.check_surface(DIRECTION, [ticket("full-window page")])
    assert len(found) == 1
    assert "side drawer" in found[0] and "t1" in found[0] and "full-window page" in found[0]
    assert df.check_surface(DIRECTION, [ticket("drawer over the board")]) == []


def test_an_option_that_names_no_surface_reports_nothing():
    assert df.check_surface("Cards in three columns, filters on top", [ticket("full-window page")]) == []


def test_a_surface_in_another_option_does_not_count_and_a_ticket_without_layout_is_reported():
    assert df.check_surface("Cards in three columns", [ticket("full-window page")]) == []
    assert len(df.check_surface(DIRECTION, [FinishTicket(key="t2", title="t2", body="no layout")])) == 1


def test_surfaces_are_named():
    assert surfaces_named("a bottom sheet on a phone") == {"sheet"}
    assert {"drawer", "page"} <= surfaces_named("drawer, or a full-window page")
    assert set(SURFACES) == {"drawer", "modal", "sheet", "popover", "panel", "page"}


def test_the_split_prompt_holds_the_picked_option_and_all_the_surfaces(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        c = fin._ctx(n, "a", None, gate=False)
        plan = fin.b._plan(c.design)
        opt = df._planned(plan, "a")[1]
        opt["name"], opt["direction"] = NAME, DIRECTION
        fin.b._write_plan(c.design, plan)
        prompt = fin._split_prompt(c)
        assert "## The picked option" in prompt and NAME in prompt and DIRECTION in prompt
        for word in ("full-window page", "modal", "drawer", "panel in a page", "popover", "bottom sheet"):
            assert word in prompt
        await h.rt.stop()

    run(main())


def test_surface_lines_read_the_layout_of_the_ticket():
    assert layout_spec.surface_lines(ticket("a side drawer").body) == [("Challenge detail", "a side drawer")]
    assert layout_spec.surface_lines("no layout") == []
