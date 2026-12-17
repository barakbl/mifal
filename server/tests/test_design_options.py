"""Several options of a design (docs/design-studio.md, "Several options"): directions, parallel builds, budget, pick,
bring over, rebuild. The fake agent stands in for the Designer; jobs are awaited with `db.drain()`."""

from __future__ import annotations

import asyncio

import pytest
from test_design_build import BRIEF, _wait, design_of, parked
from test_design_run import run

from mifal import design_build as db
from mifal import design_review as dr
from mifal.runtime import design_state as ds
from mifal.runtime.runindex import save_record
from mifal.schemas import AddPinRequest, ApplyRequest, ApproveBriefRequest, BringFrom, DecisionRequest, DirectionDraft
from mifal.studio import StudioBudgetExceeded

DIRS = [
    DirectionDraft(name="Dense table", direction="One compact sortable table."),
    DirectionDraft(name="Cards and drawer", direction="Cards; details in a drawer."),
    DirectionDraft(name="Step wizard", direction="One decision per screen."),
]


def set_budget(h, n: int, usd: float) -> None:
    rec = h.rt.index.load(str(n), 1)
    rec.studio_budget_usd = usd
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


def html(h, n: int, option: str, version: str = "v1") -> str:
    return (design_of(h, n) / "options" / option / version / "index.html").read_text()


async def two(tmp_path, **kw):
    h, studio, n = await parked(tmp_path, **kw)
    b = db.DesignBuilder(studio)
    b.start_options(n, DIRS[:2])
    await db.drain()
    return h, studio, b, n


@pytest.mark.parametrize("count", [1, 2, 3])
def test_one_to_three_options_build_in_parallel_with_their_directions(tmp_path, count):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        jobs = b.start_options(n, DIRS[:count])
        assert [j.option for j in jobs] == ["a", "b", "c"][:count]
        # every hold is recorded before the first job finishes
        rec = h.record(n)
        assert [j.status for j in rec.studio_jobs] == ["running"] * count
        assert studio.state(n).spent_usd == pytest.approx(count * jobs[0].cap_usd)
        await db.drain()
        pages = [html(h, n, o) for o in ["a", "b", "c"][:count]]
        assert len(set(pages)) == count
        for page, d in zip(pages, DIRS, strict=False):
            assert f'<h1 class="direction">{d.name}</h1>' in page
        plan = b.plan_state(n)
        assert plan.current == 1 and [o.id for o in plan.rounds[0].options] == ["a", "b", "c"][:count]
        assert plan.picked == ("a" if count == 1 else None)
        await h.rt.stop()

    run(main())


def test_the_build_budget_is_split_between_the_parallel_jobs(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        set_budget(h, n, 4.0)
        jobs = b.start_options(n, DIRS)
        assert [j.cap_usd for j in jobs] == [1.33] * 3 and studio.state(n).spent_usd <= 4.0
        await db.drain()
        await h.rt.stop()

    run(main())


def test_three_options_under_the_minimum_each_are_refused_and_hold_nothing(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        set_budget(h, n, 2.5)  # 2.5 / 3 = 0.83 < 1
        with pytest.raises(StudioBudgetExceeded):
            b.start_options(n, DIRS)
        assert h.record(n).studio_jobs == [] and not (design_of(h, n) / ds.OPTIONS_JSON).exists()
        set_budget(h, n, 10.0)
        jobs = b.start_options(n, DIRS)
        assert [j.cap_usd for j in jobs] == [3.33] * 3
        assert studio.state(n).spent_usd <= 10.0
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_failed_option_leaves_the_others_and_can_be_retried(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        drafts = [DIRS[0], DirectionDraft(name="Broken", direction="[fake:bad-demo] cards")]
        b.start_options(n, drafts)
        await db.drain()
        assert [v.id for v in b.state(n, "a").versions] == ["v1"]
        s = b.state(n, "b")
        assert s.versions == [] and s.failed is not None and s.failed.cost_usd > 0
        assert studio.state(n).spent_usd == pytest.approx(sum(j.cost_usd for j in h.record(n).studio_jobs))
        # the retry builds the same option with the same direction
        plan = db.ds.read_json(design_of(h, n) / ds.OPTIONS_JSON, {})
        plan["rounds"][0]["options"][1]["direction"] = "cards"
        ds.write_json(design_of(h, n) / ds.OPTIONS_JSON, plan)
        b.build(n, "b")
        await db.drain()
        assert [v.id for v in b.state(n, "b").versions] == ["v1"]
        assert "Broken" in html(h, n, "b")
        await h.rt.stop()

    run(main())


def test_a_start_that_fails_half_way_releases_the_holds(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        real = studio.begin_job
        calls = []

        def flaky(*a, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise StudioBudgetExceeded("no")
            return real(*a, **kw)

        studio.begin_job = flaky
        with pytest.raises(StudioBudgetExceeded):
            b.start_options(n, DIRS[:2])
        rec = h.record(n)
        assert [j.status for j in rec.studio_jobs] == ["failed"] and studio.state(n).spent_usd == 0
        assert not (design_of(h, n) / ds.OPTIONS_JSON).exists()
        await h.rt.stop()

    run(main())


def test_directions_are_proposed_by_a_job_and_must_be_distinct(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        for count in (1, 2, 3):
            got = await b.propose_directions(n, count)
            assert len(got.options) == count
            assert len({o.name for o in got.options}) == count and len({o.direction for o in got.options}) == count
        job = h.record(n).studio_jobs[0]
        assert job.kind == "directions" and job.cost_usd > 0 and job.option is None
        for bad in (
            [DIRS[0], DirectionDraft(name=" dense  TABLE ", direction="other")],
            [DIRS[0], DirectionDraft(name="Other", direction="one COMPACT sortable   table.")],
            [DIRS[0], DirectionDraft(name="Other", direction="")],
        ):
            with pytest.raises(db.BadDirections):
                b.start_options(n, bad)
        b.start_options(n, [DirectionDraft(name="Only", direction="")])  # a single option needs no direction text
        await db.drain()
        await h.rt.stop()

    run(main())


def test_directions_need_an_approved_brief(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path, approved=False)
        b = db.DesignBuilder(studio)
        with pytest.raises(db.BriefNotApproved):
            await b.propose_directions(n, 2)
        with pytest.raises(db.BriefNotApproved):
            b.start_options(n, DIRS[:2])
        assert h.record(n).studio_jobs == []
        await h.rt.stop()

    run(main())


def test_changes_go_to_the_picked_option_only(tmp_path):
    async def main():
        h, studio, b, n = await two(tmp_path)
        pin = AddPinRequest(selector="#main", text="Bigger")
        with pytest.raises(db.NotPicked):
            b.add_pin(n, "a", "v1", pin)
        with pytest.raises(db.NotPicked):
            b.restore(n, "a", "v1")
        with pytest.raises(db.NotPicked):
            b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        plan = b.pick(n, "b")
        assert plan.picked == "b" and b.state(n, "b").picked and not b.state(n, "a").picked
        b.add_pin(n, "b", "v1", pin)
        b.apply(n, "b", ApplyRequest(version="v1"))
        await db.drain()
        assert [v.id for v in b.state(n, "b").versions] == ["v1", "v2"]
        with pytest.raises(db.NotPicked):
            b.add_pin(n, "a", "v1", pin)
        reply = await b.send_chat(n, "a", "v1", "chat stays open")  # chat is read-only about the option
        assert [m.role for m in reply.messages] == ["user", "assistant"]
        await h.rt.stop()

    run(main())


def test_an_unbuilt_option_cannot_be_picked(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        b.start_options(n, [DIRS[0], DirectionDraft(name="Broken", direction="[fake:bad-demo] x")])
        await db.drain()
        with pytest.raises(db.NotBuilt):
            b.pick(n, "b")
        with pytest.raises(db.NotFound):
            b.pick(n, "c")
        assert b.pick(n, "a").picked == "a"
        await h.rt.stop()

    run(main())


def test_an_idea_can_be_brought_over_from_another_option(tmp_path):
    async def main():
        h, studio, b, n = await two(tmp_path)
        b.pick(n, "a")
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Use B's filter bar", bring_from=BringFrom(option="b")))
        await b.send_chat(n, "a", "v1", "and its header", BringFrom(option="b", version="v1"))
        assert b.get_chat(n, "a", "v1").messages[0].bring_from == BringFrom(option="b", version="v1")
        assert b.list_pins(n, "a", "v1")[0].bring_from == BringFrom(option="b", version="v1")
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "bring over an idea from option b (v1)" in prompt and "_ref/b/" in prompt
        await db.drain()
        v2 = design_of(h, n) / "options" / "a" / "v2"
        assert "<!-- brought over from b -->" in (v2 / "index.html").read_text()
        assert not (v2 / "_ref").exists()
        assert not list((design_of(h, n) / "options" / "a").glob(".build-*"))
        await h.rt.stop()

    run(main())


def test_a_chat_bring_over_reaches_the_agent_and_the_change_it_suggests(tmp_path):
    """The chat agent reads the other option's files, and "Add to changes" on its suggestion keeps the bring-over for Apply."""
    async def main():
        h, studio, b, n = await two(tmp_path)
        b.pick(n, "a")
        state = await b.send_chat(n, "a", "v1", "take B's header [fake:suggest]", BringFrom(option="b"))
        design = design_of(h, n)
        chat_job = [j for j in studio.state(n).jobs if j.kind == "chat"][-1]
        prompt = (design / "jobs" / chat_job.id / "prompt.md").read_text()
        assert "bring an idea over from option b (v1)" in prompt
        assert str((design / "options" / "b" / "v1").resolve()) in prompt
        reply = state.messages[-1]
        assert reply.role == "assistant" and [s.bring_from for s in reply.suggestions] == [BringFrom(option="b", version="v1")]
        pin = b.add_pin(n, "a", "v1", AddPinRequest(
            selector="h1", text="Bigger, like B", source="chat", from_suggestion={"message": reply.id, "index": 0},
        ))
        assert pin.bring_from == BringFrom(option="b", version="v1")
        # a suggestion from a plain message brings nothing over
        plain = await b.send_chat(n, "a", "v1", "and the footer [fake:suggest]")
        assert plain.messages[-1].suggestions[0].bring_from is None
        dr.DesignReview(b).decide(n, "a", "v1", pin.id, DecisionRequest(action="approve"))
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        apply_prompt = (design / "jobs" / job.id / "prompt.md").read_text()
        assert "bring over an idea from option b (v1)" in apply_prompt and "_ref/b/" in apply_prompt
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_bad_bring_over_source_is_refused(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        b.start_options(n, [DIRS[0], DirectionDraft(name="Broken", direction="[fake:bad-demo] x")])
        await db.drain()
        b.pick(n, "a")
        for src in (BringFrom(option="a"), BringFrom(option="b"), BringFrom(option="z"), BringFrom(option="a", version="v9")):
            with pytest.raises(db.BadBringOver):
                b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", bring_from=src))
        assert b.list_pins(n, "a", "v1") == []
        await h.rt.stop()

    run(main())


def test_a_rebuild_starts_a_new_round_and_keeps_the_old_ones(tmp_path):
    async def main():
        h, studio, b, n = await two(tmp_path)
        b.pick(n, "a")
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Keep me"))
        studio.save_brief(n, db_save(BRIEF + "\n- Extra\n"))
        studio.approve_brief(n, ApproveBriefRequest(markdown=BRIEF + "\n- Extra\n", has_ui=True))
        assert b.plan_state(n).brief_changed
        with pytest.raises(db.AlreadyBuilt):
            b.start_options(n, DIRS[:2])
        jobs = b.start_options(n, DIRS[1:], rebuild=True)
        assert [j.option for j in jobs] == ["c", "d"]
        with pytest.raises(db.OptionBusy):
            b.start_options(n, DIRS[:2], rebuild=True)
        await db.drain()
        plan = b.plan_state(n)
        assert plan.current == 2 and plan.picked is None and not plan.brief_changed
        assert [[o.id for o in r.options] for r in plan.rounds] == [["a", "b"], ["c", "d"]]
        old = b.state(n, "a")
        assert old.archived and old.round == 1 and [v.id for v in old.versions] == ["v1"] and not b.state(n, "c").archived
        assert [p.text for p in b.list_pins(n, "a", "v1")] == ["Keep me"]
        with pytest.raises(db.OptionArchived):
            b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        with pytest.raises(db.OptionArchived):
            b.pick(n, "a")
        with pytest.raises(db.OptionArchived):
            b.add_pin(n, "a", "v1", AddPinRequest(selector="#main"))
        assert b.pick(n, "c").picked == "c"
        with pytest.raises(db.BadBringOver):  # an earlier round is no source
            b.add_pin(n, "c", "v1", AddPinRequest(selector="#main", bring_from=BringFrom(option="a")))
        assert studio.state(n).options == ds.list_options(design_of(h, n))
        await h.rt.stop()

    run(main())


def db_save(markdown: str):
    from mifal.schemas import SaveBriefRequest

    return SaveBriefRequest(markdown=markdown, has_ui=True)


def test_a_rebuild_needs_a_first_round_and_a_first_start_only_once(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        with pytest.raises(db.NotBuilt):
            b.start_options(n, DIRS[:2], rebuild=True)
        with pytest.raises(db.BadDirections):
            b.start_options(n, [])
        b.start_options(n, DIRS[:2])
        with pytest.raises(db.AlreadyBuilt):
            b.start_options(n, DIRS[:2])
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_design_built_before_options_gets_a_plan_with_a_picked_option(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path)
        b = db.DesignBuilder(studio)
        assert b.plan_state(n).rounds == []
        b.build(n, "a")
        await db.drain()
        (design_of(h, n) / ds.OPTIONS_JSON).unlink()  # as #455 left it
        plan = b.plan_state(n)
        assert plan.current == 1 and plan.picked == "a" and [o.id for o in plan.rounds[0].options] == ["a"]
        assert b.state(n, "a").picked and not b.state(n, "a").archived
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main"))
        with pytest.raises(db.AlreadyBuilt):
            b.build(n, "a")
        with pytest.raises(db.NotFound):
            b.build(n, "b")
        await h.rt.stop()

    run(main())


def test_next_option_ids_skip_what_is_on_disk_and_in_the_plan(tmp_path):
    design = tmp_path / "design"
    (design / "options" / "a" / "v1").mkdir(parents=True)
    assert ds.next_option_ids(design, 2) == ["b", "c"]
    assert ds.next_option_ids(design, 2, ["b"]) == ["c", "d"]
    with pytest.raises(ValueError):
        ds.next_option_ids(design, 26)


def test_the_http_flow_directions_options_pick_rebuild(tmp_path, project, web_dist):
    from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run
    from test_design_build import BRIEF as BRIEF_TEXT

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
        base = f"{R}/issues/5/design"
        assert api.post(f"{base}/directions", json={"count": 2}).json()["reason"] == "brief_not_approved"
        (design / ds.BRIEF_MD).write_text(BRIEF_TEXT, encoding="utf-8")
        (design / ds.BRIEF_META_JSON).write_text('{"approved": true, "has_ui": true}', encoding="utf-8")
        assert api.get(f"{base}/options").json()["rounds"] == []

        proposal = api.post(f"{base}/directions", json={"count": 2})
        assert proposal.status_code == 200 and len(proposal.json()["options"]) == 2
        assert api.post(f"{base}/directions", json={"count": 4}).status_code == 422
        drafts = proposal.json()["options"]
        assert api.post(f"{base}/options", json={"options": [drafts[0], drafts[0]]}).json()["reason"] == "bad_directions"
        started = api.post(f"{base}/options", json={"options": drafts})
        assert started.status_code == 202 and [j["option"] for j in started.json()] == ["a", "b"]
        assert api.post(f"{base}/options", json={"options": drafts}).status_code == 409
        asyncio.run(_wait(api, f"{base}/options/a"))
        asyncio.run(_wait(api, f"{base}/options/b"))
        o = f"{base}/options"
        assert api.post(f"{o}/a/apply", json={"version": "v1", "note": "x"}).json()["reason"] == "not_picked"
        assert api.post(f"{o}/c/pick").status_code == 404
        picked = api.post(f"{o}/b/pick")
        assert picked.status_code == 200 and picked.json()["picked"] == "b"
        assert api.post(f"{o}/b/apply", json={"version": "v1", "note": "x"}).status_code == 202
        asyncio.run(_wait(api, f"{o}/b", versions=2))
        rebuilt = api.post(f"{o}/rebuild", json={"options": drafts[:1]})
        assert rebuilt.status_code == 202 and [j["option"] for j in rebuilt.json()] == ["c"]
        asyncio.run(_wait(api, f"{o}/c"))
        plan = api.get(o).json()
        assert plan["current"] == 2 and plan["picked"] == "c"
        assert api.post(f"{o}/b/pick").json()["reason"] == "option_archived"
        assert api.get(f"{o}/b").json()["archived"] is True
