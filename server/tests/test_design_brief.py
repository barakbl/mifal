"""Feature design: the Design brief (markdown with fixed sections) saved in the run and posted on the issue."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness
from test_design_run import setup_design

from mifal.design_brief import SECTIONS, brief_markdown, parse_brief_markdown
from mifal.runtime.design_state import BRIEF_MD
from mifal.schemas import ApproveBriefRequest, BriefScreen, DesignBrief, SaveBriefRequest
from mifal.studio import NotAStudioRun, Studio, StudioClosed

BRIEF = DesignBrief(
    title="Saved searches", goals=["Keep filters"], users=["Analysts"],
    screens=[BriefScreen(name="List", purpose="Shows searches", states=["Empty", "Error"]), BriefScreen(name="Edit")],
    data_shown=["Name"], constraints=["Mobile"], out_of_scope=["Sharing"], open_questions=["Limits?"], has_ui=False,
)


def run(coro):
    return asyncio.run(coro)


def test_markdown_has_the_fixed_sections_and_round_trips():
    md = brief_markdown(BRIEF)
    for name in SECTIONS:
        assert f"## {name}\n" in md
    assert parse_brief_markdown(md) == BRIEF


def test_parse_is_lenient_and_the_marker_wins_over_the_default():
    brief = parse_brief_markdown("# T\n\n## Goals\n- a\n\n## Whatever\n- x\n")
    assert brief.goals == ["a"] and brief.has_ui is True and brief.screens == []
    assert parse_brief_markdown("# T\n<!-- has-ui: false -->\n").has_ui is False


async def _parked(tmp_path):
    h = Harness(tmp_path, workflow=None)
    setup_design(h)
    await h.rt.start()
    n = h.issue("Design saved searches")
    await h.run_to_idle()
    return h, n, Studio(h.project, h.rt.index, h.agents, h.bus, h.gh)


def test_approve_saves_the_brief_and_posts_a_marked_comment_then_updates_it_in_place(tmp_path):
    async def main():
        h, n, studio = await _parked(tmp_path)
        md = brief_markdown(BRIEF)
        state = studio.approve_brief(n, ApproveBriefRequest(markdown=md, has_ui=True))
        rec = h.record(n)
        saved = h.paths.design_dir(str(n), rec.seq) / BRIEF_MD
        assert saved.read_text().startswith("# Saved searches") and "<!-- has-ui: true -->" in saved.read_text()
        assert state.approved and state.has_ui and not state.demos_exist
        posted = [c for c in h.gh.comment_bodies(n) if "mifal:design-brief" in c]
        assert len(posted) == 1 and posted[0].startswith("<!-- mifal:design-brief -->")
        again = studio.approve_brief(n, ApproveBriefRequest(markdown=md.replace("Keep filters", "Save filters"), has_ui=True))
        posted = [c for c in h.gh.comment_bodies(n) if "mifal:design-brief" in c]
        assert len(posted) == 1 and "Save filters" in posted[0] and again.approved
        await h.rt.stop()

    run(main())


def test_a_stale_comment_id_falls_back_to_a_new_comment(tmp_path):
    async def main():
        h, n, studio = await _parked(tmp_path)
        md = brief_markdown(BRIEF)
        studio.approve_brief(n, ApproveBriefRequest(markdown=md))

        def boom(comment_id, body):
            raise RuntimeError("404 deleted")

        h.gh.update_comment = boom  # type: ignore[method-assign]
        studio.approve_brief(n, ApproveBriefRequest(markdown=md))
        assert len([c for c in h.gh.comment_bodies(n) if "mifal:design-brief" in c]) == 2
        await h.rt.stop()

    run(main())


def test_a_failed_post_leaves_the_brief_unapproved_and_a_transient_update_error_does_not_duplicate(tmp_path):
    async def main():
        h, n, studio = await _parked(tmp_path)
        md = brief_markdown(BRIEF)

        def boom(*_a, **_k):
            raise RuntimeError("GitHub returned HTTP 500")

        real_create = h.gh.create_comment
        h.gh.create_comment = boom  # type: ignore[method-assign]
        try:
            studio.approve_brief(n, ApproveBriefRequest(markdown=md))
        except RuntimeError:
            pass
        else:
            raise AssertionError("approve should fail when the post fails")
        assert not studio.get_brief(n).approved

        h.gh.create_comment = real_create  # type: ignore[method-assign]
        assert studio.approve_brief(n, ApproveBriefRequest(markdown=md)).approved
        h.gh.update_comment = boom  # type: ignore[method-assign]
        try:
            studio.approve_brief(n, ApproveBriefRequest(markdown=md))
        except RuntimeError:
            pass
        else:
            raise AssertionError("a 500 on update must not fall back to a new comment")
        assert len([c for c in h.gh.comment_bodies(n) if "mifal:design-brief" in c]) == 1
        await h.rt.stop()

    run(main())


def test_an_edit_after_approval_marks_the_brief_changed_and_the_flag_is_overridable(tmp_path):
    async def main():
        h, n, studio = await _parked(tmp_path)
        md = brief_markdown(BRIEF)
        studio.approve_brief(n, ApproveBriefRequest(markdown=md, has_ui=False))
        same = studio.save_brief(n, SaveBriefRequest(markdown=md, has_ui=False))
        assert same.approved and same.has_ui is False
        edited = studio.save_brief(n, SaveBriefRequest(markdown=md + "\n- extra\n", has_ui=True))
        assert not edited.approved and edited.has_ui is True and "<!-- has-ui: true -->" in edited.markdown
        assert studio.get_brief(n).markdown == edited.markdown
        await h.rt.stop()

    run(main())


def test_a_run_that_is_not_parked_or_not_a_design_is_refused(tmp_path):
    async def main():
        h, n, studio = await _parked(tmp_path)
        rec = h.record(n)
        rec.status = "failed"
        h.rt.index.upsert(rec)
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        try:
            studio.approve_brief(n, ApproveBriefRequest(markdown="# T"))
            raise AssertionError("expected StudioClosed")
        except StudioClosed:
            pass
        try:
            studio.get_brief(n + 99)
            raise AssertionError("expected NotAStudioRun")
        except NotAStudioRun:
            pass
        await h.rt.stop()

    run(main())


def test_add_decision_makes_a_decided_section_and_adds_lines_once():
    from mifal.design_brief import add_decision

    text = "# T\n<!-- has-ui: true -->\n\n## Goals\n- Fast\n\n## Screens\n- **Main**\n"
    once = add_decision(text, "Decided: spacing - dismissed: on purpose")
    assert once.endswith("\n## Decided\n- Decided: spacing - dismissed: on purpose\n")
    assert add_decision(once, "Decided: spacing - dismissed: on purpose") == once
    twice = add_decision(once, "Decided: colour\n - dismissed: later")
    assert twice.count("## Decided") == 1 and twice.endswith("- Decided: colour - dismissed: later\n")
    parsed = parse_brief_markdown(twice)  # the other sections read back the same
    assert parsed.goals == ["Fast"] and [s.name for s in parsed.screens] == ["Main"]
    mid = add_decision("# T\n\n## Decided\n- a\n\n## Goals\n- Fast\n", "b")
    assert mid == "# T\n\n## Decided\n- a\n- b\n\n## Goals\n- Fast\n"


def test_the_carry_section_is_separate_from_decided_and_read_back():
    from mifal.design_brief import CARRY_HEADING, add_carry, add_decision, section_items

    text = "# T\n<!-- has-ui: true -->\n\n## Goals\n- Fast\n"
    both = add_decision(add_carry(text, "Spacing is uneven — fix: use the scale"), "Decided: colour — dismissed: brand")
    assert add_carry(both, "Spacing is uneven — fix: use the scale") == both  # once
    assert section_items(both, CARRY_HEADING) == ["Spacing is uneven — fix: use the scale"]
    assert section_items(both, "## Decided") == ["Decided: colour — dismissed: brand"]
    assert section_items(both, "## Nope") == []
    assert parse_brief_markdown(both).goals == ["Fast"]  # the grill's sections read back the same



def test_remove_from_section_takes_one_line_and_keeps_the_rest():
    from mifal.design_brief import add_to_section, remove_from_section

    md = "# T\n\n## Goal\n- keep\n"
    md = add_to_section(add_to_section(md, "## Decided", "one"), "## Decided", "two")
    out = remove_from_section(md, "## Decided", "one")
    assert "- one" not in out and "- two" in out and "## Decided" in out and "- keep" in out
    assert remove_from_section(out, "## Decided", "missing") == out
    assert remove_from_section(out, "## Nowhere", "two") == out
    assert remove_from_section(md, "## Goal", "one") == md


def test_an_answer_to_a_question_with_an_arrow_round_trips():
    from mifal.design_brief import answers, set_answer, unanswered

    question = "Open the list → or the detail?"
    md = f"# T\n\n## Open questions\n- {question}\n"
    md = set_answer(md, question, "The detail")
    assert answers(md) == {question: "The detail"}
    assert unanswered(md) == []
    md = set_answer(md, question, "The list")  # replaced, not doubled
    assert answers(md) == {question: "The list"} and md.count(question) == 2  # once asked, once answered


# -- #1060: the surface is a design decision ---------------------------------------------------------------------

SURFACE_Q = "ResponsiveModal or a full /add page: the studio tries both and picks after seeing them"
OTHER_Q = "For Open it in Feature design: seed a design workflow when chosen, or hide the choice?"
SURFACE_BRIEF = (
    "# Add repo\n<!-- has-ui: true -->\n\n## Open questions\n"
    f"- {SURFACE_Q}\n- {OTHER_Q}\n\n## Answers\n- {SURFACE_Q} → Coder decides\n- {OTHER_Q} → Coder decides\n"
)


def test_a_surface_question_is_found_and_only_a_coder_decides_answer_to_it_counts():
    from mifal.design_brief import coder_decides_surface, surface_questions

    assert surface_questions(SURFACE_BRIEF) == [SURFACE_Q]  # the other question is about a seed, not a surface
    assert coder_decides_surface(SURFACE_BRIEF) == [SURFACE_Q]
    chosen = SURFACE_BRIEF.replace(f"{SURFACE_Q} → Coder decides", f"{SURFACE_Q} → A full /add page")
    assert coder_decides_surface(chosen) == []
    assert coder_decides_surface(SURFACE_BRIEF.replace(f"{SURFACE_Q} → Coder decides", f"{SURFACE_Q} → Coder decides: keep it small")) == [SURFACE_Q]


def test_the_surface_of_design_1014_is_found_in_its_brief():
    from pathlib import Path

    from mifal.design_brief import coder_decides_surface

    text = next((Path(__file__).resolve().parents[2] / "docs" / "design").glob("1014-*/brief.md")).read_text()
    assert coder_decides_surface(text) and "ResponsiveModal" in coder_decides_surface(text)[0]
