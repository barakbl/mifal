"""#1303 (A): the split sees the design, the picked option and the Look and Interactions lines are the contract, a line of the
brief can be "not a requirement" (with an undo), and Finish compares the Layout with the facts of the demo."""

from __future__ import annotations

import json

import pytest
from test_design_build import BRIEF
from test_design_finish import Calls, ready, request  # noqa: F401
from test_design_review import dismiss, fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_finish as df
from mifal import design_spec as spec
from mifal.runtime import design_state as ds
from mifal.schemas import FinishRequest, FinishTicket


def split_prompts(h, n) -> list[str]:
    return [p for _, p, _ in h.agents.prompts_seen if p.startswith(df.SPLIT_HEADER)]


def test_the_split_gets_a_desktop_and_a_360_picture_of_every_screen_attached(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        await fin.propose(n)
        attached = h.agents.images_seen[-1]
        screens = {"Main screen", "Detail"}
        names = [(p.parent.name, p.name) for p in attached]
        assert {vp for vp, _ in names} == {"desktop-light", "360-light"}
        for screen in screens:
            slug = screen.lower().replace(" ", "-")
            assert sum(1 for _, name in names if name.startswith(slug)) >= 2  # desktop and 360 (a screen may have states)
        assert "The first " in split_prompts(h, n)[-1] and "pictures of this message" in split_prompts(h, n)[-1]
        assert len(split_prompts(h, n)) == 1  # it saw every screen: no second job
        await h.rt.stop()

    run(main())


def test_a_split_that_saw_too_few_screens_runs_once_more_and_not_more_often(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        studio.agents.supports_images = False  # nothing is attached and the fake opens no file: it saw nothing
        prop = await fin.propose(n)
        prompts = split_prompts(h, n)
        assert len(prompts) == 2 and "## Shots you must open" in prompts[1] and "## Shots you must open" not in prompts[0]
        assert any("the split still saw no picture of" in w for w in prop.warnings)
        jobs = [j for j in h.record(n).studio_jobs if j.kind == "split"]
        assert [j.status for j in jobs][0] == "failed"  # the first try is failed, the second one counts
        await h.rt.stop()

    run(main())


def test_the_picked_option_is_in_the_readme_and_in_the_ticket_word_for_word(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        c = fin._ctx(n, "a", None, gate=False)
        monkey = pytest.MonkeyPatch()
        monkey.setattr(fin, "_option_info", lambda _c: ("Maturity board", "Sticky notes dragged between five columns"))
        try:
            line = "Option A: Maturity board. Direction: Sticky notes dragged between five columns"
            assert fin._picked_line(c) == line
            assert f"Picked option: {line}" in fin._readme(c)
            body = (await fin.propose(n)).tickets[0].body
            assert f"## The picked option\n\n{line}" in body
        finally:
            monkey.undo()
        await h.rt.stop()

    run(main())


def test_a_repo_without_a_design_profile_says_the_demos_colors_and_fonts_are_neutral(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        body = (await fin.propose(n)).tickets[0].body
        assert df.NEUTRAL_LOOK in body  # the test repo has no profile
        c = fin._ctx(n, "a", None, gate=False)
        assert fin._neutral_look() is True
        body_ok = df.ticket_body(
            goal="g", acceptance=[], screens=[], out_of_scope=[], decided=[], design_path=c.path, shots=[], has_ui=True,
        )
        assert df.NEUTRAL_LOOK not in body_ok  # asked for by the caller only
        await h.rt.stop()

    run(main())


LAYOUT = [{
    "screen": "Main screen", "surface": "full-window page", "desktop": "one column", "phone": "one list",
    "look": ["Sticky notes in pastel colors"], "interactions": ["Drag a note to another column", "Arrow keys move the focus"],
}]


def test_look_and_interactions_lines_are_requirements_with_one_owner_each(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        c = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c)
        base = len(c.requirements)
        drafts = fin._drafts_from(c, {"tickets": [{
            "key": "t1", "title": "Main", "goal": "g", "screens": [{"screen": "Main screen", "state": "Empty"}], "layout": LAYOUT,
        }, {
            "key": "t2", "title": "Detail", "goal": "g", "screens": [{"screen": "Detail"}],
            "layout": [{"screen": "Detail", "desktop": "one pane", "phone": "one pane", "look": ["A paper card"]}],
        }]}, [])
        fin._own(c, drafts)
        layout = [r for r in c.requirements if r.kind == "layout"]
        assert [r.id for r in layout] == [f"R{base + i}" for i in range(1, 5)]
        owners = {r.id: [d.key for d in drafts if r.id in d.requirements] for r in layout}
        assert all(len(v) == 1 for v in owners.values())  # one owner each
        assert owners[layout[0].id] == ["t1"] and owners[layout[3].id] == ["t2"]
        assert [r.verify for r in layout] == ["screenshot", "e2e", "e2e", "screenshot"]
        assert f"[{layout[1].id}] Main screen interactions: Drag a note to another column" in drafts[0].body
        await h.rt.stop()

    run(main())


def test_finish_makes_the_layout_requirements_again_from_the_bodies_the_owner_edited(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        body = prop.tickets[0].body
        assert "- Look:" not in body  # the fake split writes none
        edited = body.replace("### Main screen\n", "### Main screen\n- Look: Sticky notes\n- Interactions: Drag a note\n", 1)
        t = FinishTicket(key="t1", title="T", body=edited, requirements=list(prop.tickets[0].requirements) + ["R999", "R998"])
        c = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c)
        saved = ds.read_json(c.design / df.SPLIT_JSON, {})
        saved["requirements"] = [*saved["requirements"], {"id": "R999", "kind": "layout", "text": "old line"}]  # the proposal had it
        ds.write_json(c.design / df.SPLIT_JSON, saved)
        fin._finish_requirements(c, FinishRequest(tickets=[t]))
        assert "R999" not in t.requirements  # a layout id of the proposal that no longer has a line is gone
        assert "R998" in t.requirements  # an id nobody knows stays: Finish refuses it (bad_requirements)
        added = [r for r in c.requirements if r.kind == "layout"]
        assert len(added) == 2 and set(r.id for r in added) <= set(t.requirements)
        await h.rt.stop()

    run(main())


def test_a_line_marked_not_a_requirement_is_shown_with_its_reason_and_kept_out_until_undone(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        c = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c)
        goal = next(r for r in c.requirements if r.kind == "constraint")
        warnings: list[str] = []
        drafts = fin._drafts_from(c, {"tickets": [{"key": "t1", "title": "Main", "goal": "g", "screens": [{"screen": "Main screen", "state": "Empty"}, {"screen": "Main screen", "state": "Error"}, {"screen": "Detail"}]}],
                                      "not_requirements": [{"id": goal.id, "reason": "a note about the process"}, {"id": "R1", "reason": "a screen is no note"}, {"id": goal.id.lower(), "reason": ""}]}, warnings)
        assert c.dropped == {goal.id: "a note about the process"}
        assert any("R1: not a requirement was ignored" in w for w in warnings)
        fin._own(c, drafts)
        assert goal.id not in {i for d in drafts for i in d.requirements}  # nobody owns it
        assert goal.id in {r.id for r in c.requirements}  # it is still listed (the dialog shows it)
        await h.rt.stop()

    run(main())


def test_finish_drops_a_not_a_requirement_line_unless_a_ticket_owns_it_again(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        c = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c)
        goal = next(r for r in c.requirements if r.kind == "constraint")
        saved = ds.read_json(c.design / df.SPLIT_JSON, {})
        saved["not_requirements"] = [{"id": goal.id, "reason": "process note"}]
        ds.write_json(c.design / df.SPLIT_JSON, saved)
        t = FinishTicket(key="t1", title="T", body=prop.tickets[0].body, requirements=[i for i in prop.tickets[0].requirements if i != goal.id])
        fin._finish_requirements(c, FinishRequest(tickets=[t]))
        assert goal.id not in {r.id for r in c.requirements}
        c2 = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c2)
        t.requirements.append(goal.id)  # the undo: a ticket owns it again
        fin._finish_requirements(c2, FinishRequest(tickets=[t]))
        assert goal.id in {r.id for r in c2.requirements}
        await h.rt.stop()

    run(main())


def test_layout_lines_of_a_screen_that_points_at_another_ticket_are_not_counted_twice():
    body = "## Layout\n\n### A\n- From: t1 (same screen)\n- Desktop: x\n- Look: shared\n\n### B\n- Look: mine\n"
    assert spec.layout_lines(body) == [("B", "Look", "mine")]


def board_facts(columns):
    cell = {"columns": columns, "tabs": [], "panes": [], "dialogs": [], "draggable": 0}
    return {"version": 1, "screens": {"Main screen": {"states": {
        "Empty": {"desktop": cell, "phone": cell}, "Error": {"desktop": cell, "phone": cell},
    }}}}


def test_finish_compares_the_layout_with_the_facts_and_a_written_reason_lets_it_pass(tmp_path, monkeypatch):
    from mifal import design_facts

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)

        async def extractor(*_args):
            return board_facts(["Todo", "Doing", "Done"])

        monkeypatch.setattr(design_facts, "EXTRACTOR", extractor)
        prop = await fin.propose(n)
        assert any("Todo, Doing, Done" in w for ws in prop.layout_problems.values() for w in ws)  # the proposal says it too
        assert not any("Todo, Doing, Done" in w for w in prop.warnings)  # it is a blocker (#1416), listed by the check
        tickets = [FinishTicket(**t.model_dump()) for t in prop.tickets]
        with pytest.raises(df.BadLayout) as err:
            await fin.finish(n, FinishRequest(tickets=tickets), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert "Todo, Doing, Done" in str(err.value) and "Main screen" in str(err.value)
        res = await fin.finish(
            n, FinishRequest(tickets=tickets, layout_overrides={"Main screen": "the owner wants one column"}),
            create_tickets=Calls(h.gh), end_run=h.rt.finish_design,
        )
        assert res.closed
        await h.rt.stop()

    run(main())


def test_the_facts_go_into_the_docs_folder_as_layout_json(tmp_path, monkeypatch):
    from mifal import design_facts

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)

        async def extractor(*_args):
            return board_facts(["Todo", "Doing", "Done"])

        monkeypatch.setattr(design_facts, "EXTRACTOR", extractor)
        c = fin._ctx(n, "a", None, gate=False)
        await fin._load_flows(c)
        files = dict(fin.collect(c, False))
        assert df.LAYOUT_JSON in files
        assert json.loads(fin.collect(c)[[r for r, _ in fin.collect(c)].index(df.LAYOUT_JSON)][1])["screens"]["Main screen"]
        await h.rt.stop()

    run(main())


def test_finish_without_facts_takes_the_old_path(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        tickets = [FinishTicket(**t.model_dump()) for t in prop.tickets]
        res = await fin.finish(n, FinishRequest(tickets=tickets), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed
        await h.rt.stop()

    run(main())
