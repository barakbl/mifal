"""Feature design 3/8: build option a from the approved brief, pins, chat, change requests and versions."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

import pytest
from engine_stubs import Harness
from test_design_run import run, setup_design, studio_of

from mifal import design_build as db
from mifal import design_shots as shots
from mifal.design_brief import parse_brief_markdown
from mifal.design_profile import DesignProfileStore
from mifal.design_profile import drain as dp_drain
from mifal.design_selector import parse_selector, selector_matches
from mifal.runtime import design_state as ds
from mifal.runtime.runindex import save_record
from mifal.schemas import AddPinRequest, ApplyRequest, ApproveBriefRequest, ChatElement, PatchPinRequest
from mifal.studio import StudioBudgetExceeded, StudioClosed

BRIEF = (
    "# Settings\n<!-- has-ui: true -->\n\n## Goals\n- Fast\n\n## Screens\n"
    "- **Main screen**: the list\n  - Empty\n  - Error\n- **Detail**: one item\n\n## Constraints\n- Mobile\n"
)


class FakeGithub:
    def create_comment(self, number: int, body: str) -> int:
        return 1

    def update_comment(self, comment_id: int, body: str) -> None:
        return None


async def parked(tmp_path, *, approved: bool = True, brief: str = BRIEF, **kw):
    h = Harness(tmp_path, workflow=None, **kw)
    setup_design(h)
    await h.rt.start()
    n = h.issue("Design the settings page")
    await h.run_to_idle()
    studio = studio_of(h)
    studio.github = FakeGithub()
    if approved:
        studio.approve_brief(n, ApproveBriefRequest(markdown=brief, has_ui=True))
    return h, studio, n


def design_of(h: Harness, n: int):
    return h.paths.design_dir(str(n), 1)


async def built(tmp_path, **kw):
    h, studio, n = await parked(tmp_path, **kw)
    b = db.DesignBuilder(studio)
    b.build(n, "a")
    await db.drain()
    return h, studio, b, n


def no_shots(h, n, option="a", version="v1"):
    """A version nobody shot: a build, a pick and a restore take the screenshots by themselves (#1410), so a test that
    needs the older state removes them."""
    shutil.rmtree(ds.shots_dir(design_of(h, n), option, version))


# -- build ---------------------------------------------------------------------------------------------------

def test_build_writes_v1_from_the_approved_brief_and_counts_its_cost(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        state = b.state(n, "a")
        assert [v.id for v in state.versions] == ["v1"] and state.versions[0].kind == "build"
        assert state.building is None and state.failed is None
        v1 = design_of(h, n) / "options" / "a" / "v1"
        assert (v1 / "index.html").is_file() and (v1 / "app.js").is_file()
        assert 'data-screen="Main screen"' in (v1 / "index.html").read_text()
        job = h.record(n).studio_jobs[0]
        assert (job.kind, job.option, job.version, job.status) == ("build", "a", "v1", "succeeded")
        assert job.model == "claude-opus-5-6" and job.cost_usd > 0
        assert state.versions[0].cost_usd == job.cost_usd and studio.state(n).spent_usd == job.cost_usd
        assert state.versions[0].unreached == [] and state.versions[0].shots_checked  # a round of one is picked: its shots were taken
        assert not list((design_of(h, n) / "options" / "a").glob(".build-*"))  # the staging folder is gone
        await h.rt.stop()

    run(main())


def test_build_needs_an_approved_brief_with_a_ui_and_one_job_at_a_time(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path, approved=False)
        b = db.DesignBuilder(studio)
        with pytest.raises(db.BriefNotApproved):
            b.build(n, "a")
        studio.approve_brief(n, ApproveBriefRequest(markdown=BRIEF, has_ui=False))
        with pytest.raises(db.NoUi):
            b.build(n, "a")
        studio.approve_brief(n, ApproveBriefRequest(markdown=BRIEF, has_ui=True))
        with pytest.raises(db.NotFound):
            b.build(n, "b")  # one option in this ticket
        b.build(n, "a")
        with pytest.raises(db.OptionBusy):
            b.build(n, "a")
        assert b.state(n, "a").building is not None
        await db.drain()
        with pytest.raises(db.AlreadyBuilt):
            b.build(n, "a")
        await h.rt.stop()

    run(main())


def test_a_second_build_is_refused_while_the_first_is_finishing(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path, approved=False)
        b = db.DesignBuilder(studio)
        studio.approve_brief(n, ApproveBriefRequest(markdown=BRIEF, has_ui=True))
        job = b.build(n, "a")
        await db.drain()
        rec = h.record(n)
        before = len(rec.studio_jobs)
        key = (rec.ticket, rec.seq, job.id)  # the job says succeeded while its self-check still runs
        db._ACTIVE.add(key)
        try:
            assert b.state(n, "a").finishing is True
            with pytest.raises(db.OptionBusy, match="still finishing"):
                b.build(n, "a")
        finally:
            db._ACTIVE.discard(key)
        assert len(h.record(n).studio_jobs) == before and b.state(n, "a").finishing is False
        await h.rt.stop()

    run(main())


def test_the_build_prompt_names_the_short_screen_and_state_values():
    brief = db.parse_brief_markdown("## Screens\n- Daily start\n  - no active agents (Start disabled, with explanation)\n")
    text = "\n".join(db.DesignBuilder._names_rule(brief))
    assert 'data-screen="daily-start"' in text and "`no-active-agents`" in text and "Start disabled" not in text


def test_a_name_longer_than_the_slug_limit_shows_its_exact_cut_value():
    long_state = "open questions: Answer, Ask me when it runs, or Coder decides"
    brief = db.parse_brief_markdown(f"## Screens\n- Daily start\n  - {long_state}\n")
    text = "\n".join(db.DesignBuilder._names_rule(brief))
    exact = db.dc_shots.slug(long_state)
    assert len(exact) == 40 and f"`{exact}` (cut: use exactly this value" in text


def test_the_apply_and_the_first_build_prompts_list_the_exact_names(tmp_path):
    long_state = "open questions: Answer, Ask me when it runs, or Coder decides"
    brief = BRIEF.replace("  - Error\n", f"  - Error\n  - {long_state}\n")

    async def main():
        h, studio, b, n = await built(tmp_path, brief=brief)
        exact = db.dc_shots.slug(long_state)
        first = [p for p in (design_of(h, n) / "jobs").glob("*/prompt.md")]
        assert first and all(f"`{exact}`" in p.read_text() for p in first)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Bigger"))
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "## Names" in prompt and f"`{exact}` (cut: use exactly this value" in prompt and 'data-screen="main-screen"' in prompt
        await h.rt.stop()

    run(main())


def test_ask_the_designer_is_a_pin_without_a_spot_that_apply_sends(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        pin = b.add_pin(n, "a", "v1", AddPinRequest(
            selector="body", rx=0.5, ry=0.5, screen="Main screen", state="Error", viewport="desktop",
            text="Make the state Error of Main screen open from #screen=main-screen&state=error",
        ))
        assert (pin.status, pin.source, pin.state) == ("approved", "you", "Error") and b.state(n, "a").approved == 1
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        assert "#screen=main-screen&state=error" in (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("flag", ["[fake:bad-demo]", "[fake:inline-script]", "[fake:no-index]"])
def test_an_unsafe_or_incomplete_demo_is_not_kept_but_its_cost_counts(tmp_path, flag):
    async def main():
        h, studio, n = await parked(tmp_path, brief=BRIEF + f"\n## Open questions\n- {flag}\n")
        b = db.DesignBuilder(studio)
        b.build(n, "a")
        await db.drain()
        state = b.state(n, "a")
        assert state.versions == [] and state.building is None
        assert state.failed is not None and state.failed.status == "failed" and state.failed.cost_usd > 0
        assert "not accepted" in (state.failed.error or "")
        assert not list((design_of(h, n) / "options" / "a").glob(".build-*")) and not (design_of(h, n) / "options" / "a" / "v1").exists()
        assert studio.state(n).spent_usd == state.failed.cost_usd
        b.build(n, "a")  # a retry is allowed
        await db.drain()
        await h.rt.stop()

    run(main())


def _shot(screen, state, reached, why=""):
    return {"screen": screen, "state": state, "viewport": "360", "theme": "light", "file": "x.png", "reached": reached, "why": why}


def test_the_box_lists_only_what_the_shots_could_not_reach_and_agrees_with_the_gate(tmp_path):
    from mifal import design_shots as dsh
    from mifal.design_review import DesignReview

    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        no_shots(h, n)  # the build took them (#1410); the box starts from none
        v = lambda: b.state(n, "a").versions[0]  # noqa: E731
        assert v().unreached == [] and v().shots_checked is False  # no shots yet: nothing listed
        brief = parse_brief_markdown((design / "briefs" / "a-v1.md").read_text())
        items = dsh.plan_shots(brief)
        assert items
        # every state reached: no box
        dsh.write_index(design, "a", "v1", {"status": "ok", "shots": [_shot(i.screen, i.state, True) for i in items]})
        assert v().shots_checked is True and v().unreached == []
        # one screen not reached: its states only, with the why (shortened), and the gate lists the same
        bad = items[0].screen
        dsh.write_index(design, "a", "v1", {"status": "ok", "shots": [
            _shot(i.screen, i.state, i.screen != bad, "the page showed Home " * 20 if i.screen == bad else "") for i in items
        ]})
        want = [(i.screen, i.state) for i in items if i.screen == bad]
        assert [(m.screen, m.state) for m in v().unreached] == want
        assert all(len(m.why) <= 120 and m.why.startswith("the page showed Home") for m in v().unreached)
        gate = DesignReview(b).missing_shots(design, "a", "v1")
        assert [(m.screen, m.state) for m in gate] == want
        # an override takes the state off the box
        ds.write_json(design / ds.SHOT_OVERRIDES_JSON, {"a": {f"{want[0][0]}::{want[0][1]}": "drawn on request"}})
        assert [(m.screen, m.state) for m in v().unreached] == want[1:]
        # no Chromium / a failed pass: nothing listed
        dsh.write_index(design, "a", "v1", {"status": "unavailable", "shots": []})
        assert v().unreached == [] and v().shots_checked is False
        await h.rt.stop()

    run(main())


def test_missing_brief_states_are_not_failures(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        html = design_of(h, n) / "options" / "a" / "v1" / "index.html"
        # an option made by hand whose screens are not marked
        assert b.state(n, "a").versions[0].unreached == []
        meta = ds.read_json(design_of(h, n) / ds.VERSIONS_JSON, {})
        assert meta["a"]["v1"]["brief_sha"]
        assert html.is_file()
        await h.rt.stop()

    run(main())


def test_jobs_hold_their_cap_and_stop_at_the_budget(tmp_path, monkeypatch):
    async def no_browser(*_a):
        raise shots.ChromiumMissing("no browser")  # no self-check pass: this test is about the first pass's cost

    monkeypatch.setattr(shots, "SHOOTER", no_browser)

    async def main():
        h, studio, n = await parked(tmp_path, defaults={"cost_usd": 4.0})
        b = db.DesignBuilder(studio)
        job = b.build(n, "a")
        assert studio.state(n).spent_usd == job.cap_usd == 5.0  # the cap is held back while it runs
        await db.drain()
        assert studio.state(n).spent_usd == 4.0 and b.state(n, "a").versions[0].cost_usd == 4.0
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Change"))
        studio.raise_budget(n, 11)
        rec = h.rt.index.load(str(n), 1)
        rec.studio_budget_usd = 4.0  # used up
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(StudioBudgetExceeded):
            b.apply(n, "a", ApplyRequest(version="v1"))
        reply = await b.send_chat(n, "a", "v1", "still there?")
        assert reply.paused and [m.role for m in reply.messages] == ["user"]  # kept, not answered
        assert len(h.record(n).studio_jobs) == 1
        await h.rt.stop()

    run(main())


def test_a_job_that_the_process_does_not_run_is_interrupted_and_frees_its_hold(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        job, _ = studio.begin_job(n, kind="build", prompt="x", system_prompt="", model=None, max_budget_usd=5, option="a", version="v1")
        assert studio.state(n).spent_usd == 5.0
        state = b.state(n, "a")  # nothing runs it: a restart left it behind
        assert state.building is None and state.failed is not None and "interrupted" in (state.failed.error or "")
        assert studio.state(n).spent_usd == 0.0
        await h.rt.stop()

    run(main())


# -- pins ----------------------------------------------------------------------------------------------------

def test_your_pins_start_approved_and_can_be_held_back(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        p1 = b.add_pin(n, "a", "v1", AddPinRequest(selector="#switcher > button:nth-of-type(1)", rx=0.2, ry=0.9, text="  Make it bigger "))
        p2 = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main"))
        assert (p1.id, p2.id, p1.text, p1.status) == ("p1", "p2", "Make it bigger", "approved")
        assert [p.id for p in b.list_pins(n, "a", "v1")] == ["p1", "p2"]
        assert b.patch_pin(n, "a", "v1", "p2", PatchPinRequest(status="proposed")).status == "proposed"
        assert b.patch_pin(n, "a", "v1", "p2", PatchPinRequest(status="approved")).status == "approved"
        for bad in ("div[onclick]", "div > > p", "", "x" * 400, "#a b", "div:hover"):
            with pytest.raises(db.BadPin if bad and len(bad) < 301 else Exception):
                b.add_pin(n, "a", "v1", AddPinRequest(selector=bad))
        with pytest.raises(db.NotFound):
            b.add_pin(n, "a", "v9", AddPinRequest(selector="#main"))
        with pytest.raises(db.NotFound):
            b.patch_pin(n, "a", "v1", "p99", PatchPinRequest(status="proposed"))
        await h.rt.stop()

    run(main())


def test_the_selector_subset_and_its_matcher():
    assert parse_selector("#a > div.card.big:nth-of-type(2) > span") is not None
    for bad in ("div span", "a[href]", "div:first-child", "*", "div,p", "#1a"):
        assert parse_selector(bad) is None, bad
    html = '<body><div id="app"><ul class="list"><li>a</li><li class="x">b</li></ul><img src="i.png"><p>t</p></div></body>'
    assert selector_matches(html, "#app")
    assert selector_matches(html, "#app > ul.list > li:nth-of-type(2)")
    assert selector_matches(html, "li.x")
    assert selector_matches(html, "#app > p")  # a void tag does not swallow the next sibling
    assert not selector_matches(html, "#app > li")  # a child, not a descendant
    assert not selector_matches(html, "li:nth-of-type(3)")
    assert not selector_matches(html, "#gone")
    assert not selector_matches(html, "div span")


# -- change requests --------------------------------------------------------------------------------------

def test_apply_sends_the_approved_changes_only(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#switcher", text="Wider"))
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="resolved one"))
        b.patch_pin(n, "a", "v1", "p2", PatchPinRequest(status="proposed"))
        reply = await b.send_chat(n, "a", "v1", "Use a calmer colour [fake:suggest]")
        assert [m.role for m in reply.messages] == ["user", "assistant"] and not reply.paused
        assert [p.source for p in b.list_pins(n, "a", "v1")] == ["you", "you"]  # a message adds nothing by itself
        sugg = reply.messages[1].suggestions[0]
        assert sugg.added is None
        suggestion = b.add_pin(n, "a", "v1", AddPinRequest(
            selector="h1", text="Use a calmer colour", source="chat", screen="Home", from_suggestion={"message": "m2", "index": 0},
        ))
        assert (suggestion.status, suggestion.source, suggestion.screen) == ("proposed", "chat", "Home")  # not yet sent
        assert b.get_chat(n, "a", "v1").messages[1].suggestions[0].added == suggestion.id
        assert (b.state(n, "a").pending_messages, b.state(n, "a").approved) == (1, 1)
        b.patch_pin(n, "a", "v1", suggestion.id, PatchPinRequest(status="approved"))
        assert (b.state(n, "a").pending_messages, b.state(n, "a").approved) == (0, 2)
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        assert (job.kind, job.model, job.version) == ("apply", "claude-sonnet-5-6", "v2")
        with pytest.raises(db.OptionBusy):
            b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        state = b.state(n, "a")
        assert [v.id for v in state.versions] == ["v1", "v2"] and state.versions[1].kind == "apply"
        assert state.versions[1].from_version == "v1" and state.versions[1].summary
        assert state.pending_messages == 0 and state.approved == 0
        v1, v2 = (design_of(h, n) / "options" / "a" / v for v in ("v1", "v2"))
        assert "changed by the change request" in (v2 / "index.html").read_text()
        assert "changed by the change request" not in (v1 / "index.html").read_text()  # v1 is untouched
        assert (v2 / "app.js").read_text() == (v1 / "app.js").read_text()  # what was not asked stays
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "# Design change request" in prompt and "Wider" in prompt and "calmer colour" in prompt
        assert "resolved one" not in prompt  # a change that was not approved is not sent
        done = {p.id: p for p in b.list_pins(n, "a", "v2")}  # the list is the option's: the same one on every version
        assert (done["p1"].status, done["p2"].status, done[suggestion.id].status) == ("applied", "proposed", "applied")
        assert done["p1"].applied_in == "v2" and done["p1"].version == "v1"
        await h.rt.stop()

    run(main())


def test_skipped_changes_stay_approved_when_their_target_exists_and_are_rejected_when_it_does_not(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", rx=0.3, ry=0.4, text="[fake:skip-pins] keep"))
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#gone > p", text="gone"))
        b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        items = {p.id: p for p in b.list_pins(n, "a", "v2")}
        assert items["p1"].status == "approved"  # still to do: the next apply sends it again
        assert (items["p1"].selector, items["p1"].rx, items["p1"].ry) == ("#main", 0.3, 0.4)
        assert items["p2"].status == "rejected" and "no longer exists in v2" in items["p2"].reason
        with pytest.raises(db.PinClosed):
            b.patch_pin(n, "a", "v1", "p2", PatchPinRequest(status="approved"))
        await h.rt.stop()

    run(main())


def test_apply_is_refused_without_changes_or_from_an_old_version(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        with pytest.raises(db.NothingToApply):
            b.apply(n, "a", ApplyRequest(version="v1"))
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="x"))
        b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        with pytest.raises(db.NotLatest):
            b.apply(n, "a", ApplyRequest(version="v1"))
        await h.rt.stop()

    run(main())


def test_a_bad_change_keeps_the_old_version_and_leaves_no_new_one(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="[fake:inline-script]"))
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        state = b.state(n, "a")
        assert [v.id for v in state.versions] == ["v1"] and state.failed is not None and state.failed.id == job.id
        assert "inline <script>" in (state.failed.error or "") and state.failed.cost_usd > 0
        assert not list((design_of(h, n) / "options" / "a").glob(".build-*"))
        assert b.list_pins(n, "a", "v1")[0].status == "approved"  # the change is still there for another try
        await h.rt.stop()

    run(main())


def test_a_brief_edit_is_a_change_request(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        assert b.state(n, "a").brief_changed is False
        with pytest.raises(db.NothingToApply):
            b.apply(n, "a", ApplyRequest(version="v1"))
        edited = BRIEF.replace("- Mobile", "- Mobile\n- Works offline")
        studio.save_brief(n, __import__("mifal.schemas", fromlist=["SaveBriefRequest"]).SaveBriefRequest(markdown=edited, has_ui=True))
        assert b.state(n, "a").brief_changed is False  # not approved yet: not a change request
        studio.approve_brief(n, ApproveBriefRequest(markdown=edited, has_ui=True))
        assert b.state(n, "a").brief_changed is True
        job = b.apply(n, "a", ApplyRequest(version="v1"))  # no pins, no messages
        await db.drain()
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "## Brief changes" in prompt and "+- Works offline" in prompt
        assert b.state(n, "a").brief_changed is False
        await h.rt.stop()

    run(main())


def test_an_unapproved_brief_edit_is_not_marked_as_applied(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        edited = BRIEF.replace("- Mobile", "- Mobile\n- Works offline")
        studio.save_brief(n, __import__("mifal.schemas", fromlist=["SaveBriefRequest"]).SaveBriefRequest(markdown=edited, has_ui=True))
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="x"))
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "## Brief changes" not in prompt
        studio.approve_brief(n, ApproveBriefRequest(markdown=edited, has_ui=True))
        assert b.state(n, "a").brief_changed is True  # the edit was never applied, so re-approving still offers it
        await h.rt.stop()

    run(main())


# -- versions ---------------------------------------------------------------------------------------------

def test_restore_copies_an_old_version_as_a_new_one_for_free(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="x"))
        b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        spent = studio.state(n).spent_usd
        v = b.restore(n, "a", "v1")
        assert (v.id, v.kind, v.from_version, v.cost_usd) == ("v3", "restore", "v1", 0.0)
        root = design_of(h, n) / "options" / "a"
        assert (root / "v3" / "index.html").read_text() == (root / "v1" / "index.html").read_text()
        assert [x.id for x in b.state(n, "a").versions] == ["v1", "v2", "v3"]
        assert studio.state(n).spent_usd == spent and len(h.record(n).studio_jobs) == 2
        assert [p.status for p in b.list_pins(n, "a", "v3")] == ["applied"]  # the list is the option's: a restore leaves it as it is
        with pytest.raises(db.NotFound):
            b.restore(n, "a", "v9")
        b.add_pin(n, "a", "v3", AddPinRequest(selector="#main", text="y"))
        b.apply(n, "a", ApplyRequest(version="v3"))
        await db.drain()
        assert [x.id for x in b.state(n, "a").versions][-1] == "v4"
        await h.rt.stop()

    run(main())


def test_chat_suggestions_are_added_once_and_a_plain_reply_has_none(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        plain = await b.send_chat(n, "a", "v1", "hello")
        assert plain.messages[1].suggestions == [] and b.list_pins(n, "a", "v1") == []
        await b.send_chat(n, "a", "v1", "bigger heading [fake:suggest]")
        ref = {"message": "m4", "index": 0}
        req = AddPinRequest(selector="h1", text="Bigger", source="chat", from_suggestion=ref)
        pin = b.add_pin(n, "a", "v1", req)
        assert pin.status == "proposed"
        with pytest.raises(db.SuggestionAdded) as err:
            b.add_pin(n, "a", "v1", req)
        assert err.value.status == 409
        with pytest.raises(db.NotFound):
            b.add_pin(n, "a", "v1", AddPinRequest(selector="h1", source="chat", from_suggestion={"message": "m4", "index": 3}))
        assert len(b.list_pins(n, "a", "v1")) == 1
        bare = b.add_pin(n, "a", "v1", AddPinRequest(text="No element", source="chat"))  # a suggestion with no selector
        assert (bare.selector, bare.status) == ("", "proposed")
        with pytest.raises(db.BadPin):
            b.add_pin(n, "a", "v1", AddPinRequest(text="No element"))  # your own request needs a spot
        await h.rt.stop()

    run(main())


def test_an_element_in_chat_hands_the_agent_the_matching_screenshot(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        base = ds.shots_dir(design, "a", "v1")
        (base / "360-dark").mkdir(parents=True, exist_ok=True)  # the build took shots already (#1410)
        (base / "360-dark" / "main-screen--empty.png").write_bytes(b"\x89PNG")
        index = {"status": "ok", "shots": [
            {"screen": "Main screen", "state": "Empty", "viewport": "360", "theme": "dark", "file": "main-screen--empty.png", "reached": True},
        ]}
        ds.write_json(base / "index.json", index)
        el = dict(selector="#main > p", text="Nothing here", label="empty", screen="Main screen", state="Empty", viewport="360", theme="dark")
        await b.send_chat(n, "a", "v1", "why this text?", element=ChatElement(**el))
        prompts = [(design / "jobs" / j.id / "prompt.md").read_text() for j in studio.state(n).jobs if j.kind == "chat"]
        assert str(base.resolve() / "360-dark" / "main-screen--empty.png") in prompts[-1] and "Nothing here" in prompts[-1]
        msg = b.get_chat(n, "a", "v1").messages[0]
        assert msg.element is not None and msg.element.screen == "Main screen"
        await b.send_chat(n, "a", "v1", "and light?", element=ChatElement(**{**el, "theme": "light"}))  # no such shot: text only
        last = [(design / "jobs" / j.id / "prompt.md").read_text() for j in studio.state(n).jobs if j.kind == "chat"][-1]
        assert "Read this screenshot" not in last and "Nothing here" in last
        with pytest.raises(db.BadPin):
            await b.send_chat(n, "a", "v1", "x", element=ChatElement(**{**el, "selector": "div span"}))
        await h.rt.stop()

    run(main())


def test_a_closed_design_takes_no_builds_pins_or_chat(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rec = h.rt.index.load(str(n), 1)
        rec.status = "cancelled"
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(StudioClosed):
            b.add_pin(n, "a", "v1", AddPinRequest(selector="#main"))
        with pytest.raises(StudioClosed):
            await b.send_chat(n, "a", "v1", "hi")
        with pytest.raises(StudioClosed):
            b.restore(n, "a", "v1")
        await h.rt.stop()

    run(main())


def test_the_agent_file_is_editable_and_never_gets_bash(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        assert b._designer()[0] == db.DESIGNER_FILE  # seeded with the repo
        (h.project.agents_dir / db.DESIGNER_FILE).unlink()  # an older repo has none: the packaged seed is used
        file, body, model, tools = b._designer()
        assert (file, model) == (None, "claude-opus-5-6") and "Designer" in body and not any(t.startswith("Bash") for t in tools)
        (h.project.agents_dir).mkdir(parents=True, exist_ok=True)
        (h.project.agents_dir / db.DESIGNER_FILE).write_text(
            "---\nname: Designer\nrole: coder\nmodel: claude-sonnet-5-6\ntools: Read, Write, Bash\n---\nMy house style.\n", encoding="utf-8",
        )
        file, body, model, tools = b._designer()
        assert (file, model, body) == (db.DESIGNER_FILE, "claude-sonnet-5-6", "My house style.") and tools == ["Read", "Write"]
        seen = []
        real = h.agents.run

        async def spy(request, on_trace):
            seen.append(request)
            return await real(request, on_trace)

        h.agents.run = spy  # type: ignore[method-assign]
        b.build(n, "a")
        await db.drain()
        r = seen[0]
        assert (r.role, r.model, r.system_prompt, r.max_turns) == ("coder", "claude-sonnet-5-6", "My house style.", 40)
        assert r.cwd.name.startswith(".build-") and r.tools == ["Read", "Write"]
        await h.rt.stop()

    run(main())


def test_no_task_is_left_running_after_a_job(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        assert not db._TASKS and not db._ACTIVE
        await h.rt.stop()

    run(main())


# -- over HTTP ----------------------------------------------------------------------------------------------

def test_the_http_flow_build_pin_chat_apply_restore(tmp_path, project, web_dist):
    from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run

    from mifal.runtime.agent_fake import FakeAgentRunner
    from mifal.runtime.paths import RuntimePaths
    from mifal.schemas import StepReview

    stub: list[StubRuntime] = []
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as api:
        waiting = step(2, "n_studio", "Design studio", "studio", "waiting", review=StepReview(kind="studio"))
        write_run(project, ctx_of(api).engine, "5", 1, status="waiting", steps=[step(1, "n_start", "Start", "start"), waiting])
        design = RuntimePaths(project).design_dir("5", 1)
        ds.ensure_design_dirs(design)
        stub[0].ports.agents = FakeAgentRunner()
        o = f"{R}/issues/5/design/options/a"

        refused = api.post(f"{o}/build")
        assert refused.status_code == 409 and refused.json()["reason"] == "brief_not_approved"
        (design / ds.BRIEF_MD).write_text(BRIEF, encoding="utf-8")
        (design / ds.BRIEF_META_JSON).write_text('{"approved": true, "has_ui": true}', encoding="utf-8")

        # the app runs on its own loop; wait for its job by polling the state with a deadline
        r = api.post(f"{o}/build")
        assert r.status_code == 202, r.text
        assert api.post(f"{o}/build").status_code == 409  # one job at a time
        state = asyncio.run(_wait(api, o))
        assert state["versions"][0]["id"] == "v1" and state["building"] is None
        page = api.get(f"{R}/issues/5/design/demo/a/v1/index.html")
        assert page.status_code == 200 and "pin.js" in page.text and 'data-screen="Detail"' in page.text

        pin = api.post(f"{o}/versions/v1/pins", json={"selector": "#main", "rx": 0.5, "ry": 0.1, "text": "Bigger"})
        assert pin.status_code == 201 and pin.json()["id"] == "p1"
        assert api.post(f"{o}/versions/v1/pins", json={"selector": "div span"}).status_code == 422
        assert api.patch(f"{o}/versions/v1/pins/p1", json={"status": "proposed"}).json()["status"] == "proposed"
        assert api.patch(f"{o}/versions/v1/pins/p1", json={"status": "approved"}).json()["status"] == "approved"
        assert [p["id"] for p in api.get(f"{o}/versions/v1/pins").json()] == ["p1"]
        wrong = api.patch(f"{o}/versions/v1/pins/p1", json={"screen": "Nowhere"})  # #1412: only a screen of the brief
        assert wrong.status_code == 422 and wrong.json()["reason"] == "bad_pin"
        chosen = api.patch(f"{o}/versions/v1/pins/p1", json={"screen": "Detail"}).json()
        assert chosen["screen"] == "Detail" and chosen["screen_unknown"] is False
        chat = api.post(f"{o}/versions/v1/chat", json={"text": "hello"}).json()
        assert [m["role"] for m in chat["messages"]] == ["user", "assistant"]
        assert api.get(f"{o}/versions/v1/chat").json()["messages"][1]["text"].startswith("Fake chat reply")
        assert api.patch(f"{o}/versions/v1/pins/p1", json={"status": "proposed"}).status_code == 200
        nothing = api.post(f"{o}/apply", json={"version": "v1"})  # the pin is held back and the chat message only proposed
        assert nothing.status_code == 409 and nothing.json()["reason"] == "nothing_to_apply"
        assert api.patch(f"{o}/versions/v1/pins/p1", json={"status": "approved"}).status_code == 200
        bad = api.post(f"{o}/versions/v1/chat", json={"text": "hi", "element": {"selector": "div span"}})
        assert bad.status_code == 422

        assert api.post(f"{o}/apply", json={"version": "v0"}).status_code == 422
        assert api.post(f"{o}/apply", json={"version": "v3"}).json()["reason"] == "not_latest"
        assert api.post(f"{o}/apply", json={"version": "v1"}).status_code == 202
        state = asyncio.run(_wait(api, o, versions=2))
        assert [v["id"] for v in state["versions"]] == ["v1", "v2"]
        assert api.get(f"{R}/issues/5/design").json()["options"] == [{"id": "a", "versions": ["v1", "v2"]}]
        restored = api.post(f"{o}/restore", json={"version": "v1"})
        assert restored.status_code == 200 and restored.json()["id"] == "v3" and restored.json()["kind"] == "restore"
        # #612: the screens list and approving a screen. The restore takes its screenshots by itself (#1410): wait for them
        screens = asyncio.run(_wait_shots(api, o))
        assert screens["version"] == "v3" and {x["status"] for x in screens["screens"]} == {"not reviewed"}
        assert screens["shots_status"] == "ok" and screens["reviewed"] is False
        assert api.post(f"{o}/screens/approve", json={"screen": "Detail"}).status_code == 200  # no review needed
        assert api.post(f"{o}/screens/reopen", json={"screen": "Main screen"}).status_code == 422  # not approved
        assert api.post(f"{o}/screens/approve", json={"screen": ""}).status_code == 422
        assert api.get(f"{R}/issues/5/design/options/%2e%2e").status_code in (404, 422)
        assert api.post(f"{R}/issues/5/design/options/A/restore", json={"version": "v1"}).status_code == 404
        costs = [j["cost_usd"] for j in api.get(f"{R}/issues/5/design").json()["jobs"]]
        assert len(costs) == 3 and all(c > 0 for c in costs)  # build, chat, apply


async def _poll(api, url: str, done) -> dict:
    """GET `url` until `done(answer)` holds (a deadline, no fixed sleep)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + 60
    while True:
        answer = (await asyncio.to_thread(api.get, url)).json()
        if done(answer):
            return answer
        assert loop.time() < end, answer
        await asyncio.sleep(0.05)


async def _wait_shots(api, url: str) -> dict:
    """Poll the screens list until the screenshots of the newest version are taken."""
    return await _poll(api, f"{url}/screens", lambda a: a["shots_status"] not in ("running", "none"))


async def _wait(api, url: str, versions: int = 1) -> dict:
    """Poll the option state until it shows `versions` versions and no running job."""
    return await _poll(api, url, lambda a: len(a["versions"]) >= versions and a["building"] is None)


# -- design profile and fake data (feature design 4/8) ----------------------------------------------------------

DATA_BRIEF = BRIEF.replace("## Constraints", "## Data shown\n- Invoices with the customer name, total and status\n\n## Constraints")
MODELS = (
    "from sqlmodel import SQLModel\n\nclass Invoice(SQLModel, table=True):\n    id: int\n    customer_name: str\n"
    "    total_cents: int\n    due_date: str | None = None\n"
)


def recording(h):
    """Wrap the fake runner: keep every request."""
    seen = []
    inner = h.agents.run

    async def run_(req, on_trace):
        seen.append(req)
        return await inner(req, on_trace)

    h.agents.run = run_
    return seen


def prepare_repo(h) -> Path:
    root = h.project.root
    (root / "app/models").mkdir(parents=True)
    (root / "app/models/billing.py").write_text(MODELS)
    (root / "web/src").mkdir(parents=True)
    (root / "web/src/index.css").write_text(":root{--primary:#2563eb}\n.dark{--primary:#3b82f6}\n")
    return root


def test_the_build_prompt_carries_profile_fake_data_rules_and_types(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path, brief=DATA_BRIEF)
        root = prepare_repo(h)
        store = DesignProfileStore(h.project)
        shot = store.add_screenshot("home.png", b"\x89PNG\r\n\x1a\n" + b"0" * 16, "image/png")
        store.refresh(h.agents)
        await dp_drain()
        assert store.status()["status"] == "ok"
        seen = recording(h)
        b = db.DesignBuilder(studio)
        job = b.build(n, "a")
        await db.drain()
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "## Design profile" in prompt and "--primary: #2563eb" in prompt  # the profile text
        assert "design-profile.css" in prompt and str(store.shots_dir / shot["id"]) in prompt
        assert "## Fake data" in prompt and "class Invoice(SQLModel" in prompt
        for field in ("customer_name", "total_cents", "due_date"):
            assert field in prompt
        assert "app/models/billing.py" in prompt and "never copy real or production data" in prompt.lower()
        for edge in ("empty list", "very long text", "many items", "missing or null", "error payload"):
            assert edge in prompt
        assert seen[0].read_dirs == [store.shots_dir]
        v1 = design_of(h, n) / "options" / "a" / "v1"
        assert "--primary" in (v1 / "design-profile.css").read_text()
        meta = ds.read_json(design_of(h, n) / ds.VERSIONS_JSON, {})["a"]["v1"]
        assert meta["profile_fingerprint"] == store.fingerprint() != ""
        # a refreshed profile reaches the change request
        (root / "web/src/index.css").write_text(":root{--primary:#ff0000}\n")
        store.refresh(h.agents)
        await dp_drain()
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Bigger"))
        job2 = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        prompt2 = (design_of(h, n) / "jobs" / job2.id / "prompt.md").read_text()
        assert "# Design change request" in prompt2 and "## Fake data" in prompt2 and "customer_name" in prompt2
        assert "--primary: #ff0000" in prompt2
        assert "--primary:#ff0000" in (design_of(h, n) / "options" / "a" / "v2" / "design-profile.css").read_text()
        assert [r for r in seen if r.prompt.startswith("# Design change request")][-1].read_dirs == [store.shots_dir]
        await h.rt.stop()

    run(main())


def test_without_a_profile_the_build_works_with_the_neutral_look_and_no_types(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)  # BRIEF has no data section
        job = h.record(n).studio_jobs[0]
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "neutral look" in prompt and "design-profile.css" in prompt
        assert "No matching types were found" in prompt
        v1 = design_of(h, n) / "options" / "a" / "v1"
        assert "prefers-color-scheme" in (v1 / "design-profile.css").read_text()
        assert b.state(n, "a").versions[0].unreached == []
        await h.rt.stop()

    run(main())


def test_the_studio_state_carries_the_issue_body_cut_at_60k_and_survives_a_github_error(tmp_path):
    from types import SimpleNamespace

    async def main():
        h, studio, n = await parked(tmp_path)
        studio.github = SimpleNamespace(get_issue=lambda number: SimpleNamespace(body="Out of scope: X\n" + "y" * 70_000))
        body = studio.state(n).body
        assert body.startswith("Out of scope: X") and len(body) == 60_000

        def boom(number):
            raise RuntimeError("offline")

        # read again within the TTL: served from the cache, GitHub is not asked
        studio.github = SimpleNamespace(get_issue=boom)
        assert studio.state(n).body == body

        studio._bodies.clear()
        assert studio.state(n).body == ""
        await h.rt.stop()

    run(main())


def test_a_change_the_designer_never_reports_gets_a_reason_and_stays_approved(tmp_path):
    from mifal import design_changes as dc

    async def main():
        h, studio, b, n = await built(tmp_path)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="keep"))
        design = design_of(h, n)
        target = design / "options" / "a" / "v1"
        b._settle_changes(design, "a", "v2", target, {}, {"p1"})  # the designer reported nothing
        (item,) = dc.items(design, "a")
        assert item["status"] == "approved" and "did not report" in item["reason"]
        await h.rt.stop()

    run(main())


# -- model and effort of a job (#1112) --------------------------------------------------------------------------

def publish_studio(h: Harness, **fields) -> int:
    """Publish a new version of the design workflow whose studio step has these fields, and activate it."""
    from mifal.workflows import WorkflowStore

    store = WorkflowStore(h.project)
    graph = store.active("design").graph.model_copy(deep=True)
    node = next(n for n in graph.nodes if n.type == "studio")
    for key, value in fields.items():
        setattr(node, key, value)
    version = store.publish("design", graph)
    store.set_active("design", version.version)
    return version.version


def write_designer(h: Harness, extra: str = "") -> None:
    (h.project.agents_dir / db.DESIGNER_FILE).write_text(
        f"---\nname: Designer\nrole: coder\ntools: Read, Write\n{extra}---\nMy house style.\n", encoding="utf-8",
    )


async def build_then_apply(tmp_path, before=None):
    h, studio, n = await parked(tmp_path)
    if before:
        before(h)
    seen = recording(h)
    b = db.DesignBuilder(studio)
    b.build(n, "a")
    await db.drain()
    b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Wider"))
    b.apply(n, "a", ApplyRequest(version="v1"))
    await db.drain()
    jobs = h.record(n).studio_jobs
    return h, b, n, seen, jobs


def test_a_build_runs_at_high_effort_and_an_apply_at_the_model_default(tmp_path):
    async def main():
        h, b, n, seen, jobs = await build_then_apply(tmp_path)
        assert [(r.model, r.effort) for r in (seen[0], seen[2])] == [("claude-opus-5-6", "high"), ("claude-sonnet-5-6", None)]
        assert [(j.model, j.effort) for j in jobs] == [("claude-opus-5-6", "high"), ("claude-sonnet-5-6", None)]
        await h.rt.stop()

    run(main())


def test_the_designer_file_sets_the_build_effort_and_the_studio_step_wins(tmp_path):
    async def main():
        h, b, n, seen, jobs = await build_then_apply(tmp_path, lambda h: write_designer(h, "effort: medium\nmodel: claude-sonnet-5-6\n"))
        assert (seen[0].model, seen[0].effort) == ("claude-sonnet-5-6", "medium")
        assert seen[2].effort is None  # the file never sets the Apply job
        await h.rt.stop()
        h, b, n, seen, jobs = await build_then_apply(
            tmp_path / "two", lambda h: (write_designer(h, "effort: medium\nmodel: claude-sonnet-5-6\n"),
                                         publish_studio(h, build_effort="xhigh", build_model="claude-haiku-5-5")),
        )
        assert (seen[0].model, seen[0].effort) == ("claude-haiku-5-5", "xhigh")
        await h.rt.stop()

    run(main())


def test_the_studio_step_sets_the_apply_model_and_effort(tmp_path):
    async def main():
        h, b, n, seen, jobs = await build_then_apply(
            tmp_path, lambda h: publish_studio(h, apply_model="claude-opus-5-6", apply_effort="max"),
        )
        assert (seen[2].model, seen[2].effort) == ("claude-opus-5-6", "max")
        assert (jobs[1].model, jobs[1].effort) == ("claude-opus-5-6", "max")
        assert (seen[0].model, seen[0].effort) == ("claude-opus-5-6", "high")
        await h.rt.stop()

    run(main())


def test_a_newly_published_version_reaches_the_next_build_of_an_open_run(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)  # the run started on version 1
        assert h.record(n).workflow_version == 1
        seen = recording(h)
        publish_studio(h, build_effort="low")
        b = db.DesignBuilder(studio)
        b.build(n, "a")
        await db.drain()
        assert seen[0].effort == "low" and h.record(n).studio_jobs[0].effort == "low"
        await h.rt.stop()

    run(main())


def test_a_change_at_the_open_iphone_keeps_its_size_and_the_apply_prompt_gives_its_pixels(tmp_path):
    """#1377: the focus view's iPhone sizes: the item keeps `iphone-open` and the designer is told its pixels and touch."""
    async def main():
        h, studio, b, n = await built(tmp_path)
        pin = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Centre the label", viewport="iphone-open"))
        assert pin.viewport == "iphone-open" and pin.status == "approved"
        assert [p.viewport for p in b.list_pins(n, "a", "v1")] == ["iphone-open"]
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "iphone-open (951 x 669 px, touch)" in prompt
        await h.rt.stop()

    run(main())
