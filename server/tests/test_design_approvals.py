"""#612: approving a screen (frozen, reopened by screenshot diff), the designer's self-check, and reviews of what changed."""

from __future__ import annotations

import json

import pytest
from PIL import Image
from test_design_build import built, design_of, no_shots
from test_design_review import COLORS, SCREEN_COLORS, _png, again, asked, fake_shots, reviewed  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import design_approvals as da
from mifal import design_build as db
from mifal import design_changes as dc
from mifal import design_review as dr
from mifal import design_selfcheck as sc
from mifal import design_shots as shots
from mifal.design_build import PinClosed
from mifal.runtime.runindex import save_record
from mifal.schemas import AddPinRequest, ApplyRequest, DecisionRequest, PatchPinRequest, ScreenRequest
from mifal.studio import StudioBudgetExceeded


def _wide(path, width: int, bad: set[int] = frozenset(), delta: int = 100):
    """A `width` x 1 RGB PNG, grey 50; the pixels in `bad` are brighter by `delta`."""
    img = Image.new("RGB", (width, 1), (50, 50, 50))
    for x in bad:
        img.putpixel((x, 0), (50 + delta,) * 3)
    img.save(path)
    return path


def test_the_pixel_diff_has_a_small_tolerance(tmp_path):
    a = _wide(tmp_path / "a.png", 1000)
    assert not da.png_changed(a, _wide(tmp_path / "same.png", 1000))
    assert not da.png_changed(a, _wide(tmp_path / "faint.png", 1000, set(range(1000)), delta=da.TOLERANCE))  # within tolerance
    assert not da.png_changed(a, _wide(tmp_path / "one.png", 1000, {5}))  # 0.1% of the pixels: noise
    assert da.png_changed(a, _wide(tmp_path / "few.png", 1000, {1, 2, 3}))  # 0.3%: a change
    assert da.png_changed(a, _wide(tmp_path / "all.png", 1000, set(range(1000)), delta=da.TOLERANCE + 1))
    assert da.png_changed(a, _wide(tmp_path / "wider.png", 1001))  # another size
    (tmp_path / "junk.png").write_bytes(b"junk")
    assert da.png_changed(a, tmp_path / "junk.png") and da.png_changed(a, tmp_path / "missing.png")
    (tmp_path / "junk2.png").write_bytes(b"junk")
    assert not da.png_changed(tmp_path / "junk.png", tmp_path / "junk2.png")  # the same bytes are the same


def _block(path, mode: str, rows: int, delta: int):
    """A 100 x 100 image, grey 100, whose first `rows` rows are brighter by `delta` in every channel."""
    color = (100,) * len(mode)
    img = Image.new(mode, (100, 100), color)
    if rows:
        img.paste(tuple(100 + delta for _ in mode), (0, 0, 100, rows))
    img.save(path)
    return path


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_the_diff_counts_a_block_of_pixels_for_rgb_and_rgba(tmp_path, mode):
    base = _block(tmp_path / "base.png", mode, 0, 0)
    assert not da.png_changed(base, _block(tmp_path / "same.png", mode, 0, 0))
    assert not da.png_changed(base, _block(tmp_path / "noise.png", mode, 100, da.TOLERANCE))  # every pixel, within tolerance
    assert da.png_changed(base, _block(tmp_path / "big.png", mode, 1, da.TOLERANCE + 1))  # 1% of the pixels
    assert not da.png_changed(base, _block(tmp_path / "small.png", mode, 0, 0))  # nothing
    # 10 000 pixels * MAX_DIFF_SHARE = 20: a block of 20 pixels is under the share, 30 is over
    under, over = tmp_path / "under.png", tmp_path / "over.png"
    for path, n in ((under, 20), (over, 30)):
        img = Image.new(mode, (100, 100), (100,) * len(mode))
        img.paste((120,) * len(mode), (0, 0, n, 1))
        img.save(path)
    assert not da.png_changed(base, under)
    assert da.png_changed(base, over)


def test_a_different_mode_is_changed(tmp_path):
    rgb = _block(tmp_path / "rgb.png", "RGB", 0, 0)
    assert da.png_changed(rgb, _block(tmp_path / "rgba.png", "RGBA", 0, 0))


def test_the_pure_python_decoder_is_gone():
    assert not hasattr(da, "_decode")


def _approve(rv, n, *screens):
    for name in screens:
        rv.approve_screen(n, "a", ScreenRequest(screen=name))


def _by_name(rv, n):
    return {x.screen: x for x in rv.screens(n, "a").screens}


def test_screens_are_listed_with_four_statuses_and_a_state_can_be_not_needed(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path, brief=asked("[fake:blocking]"))
        rv = dr.DesignReview(b)
        assert {x.status for x in rv.screens(n, "a").screens} == {"not reviewed"}
        no_shots(h, n)  # the build took them: the review below takes them again
        with pytest.raises(dr.BadPin, match="Detail has no screenshots yet: run the review first, or take the screenshots"):
            _approve(rv, n, "Detail")
        rv.start(n, "a", "v1")
        await db.drain()
        states = _by_name(rv, n)
        assert states["Main screen"].status == "has open items" and states["Main screen"].open_items == 4
        assert [s.state for s in states["Main screen"].states] == ["Empty", "Error"]
        _approve(rv, n, "Detail")
        assert _by_name(rv, n)["Detail"].status == "approved" and _by_name(rv, n)["Detail"].version == "v1"
        assert ds_read(h, n)["a"]["Detail"]["version"] == "v1" and ds_read(h, n)["a"]["Detail"]["shots"]
        rv.set_shot_override(n, "a", "Main screen", "Empty", "not needed here")
        assert _by_name(rv, n)["Main screen"].status == "has open items"  # one state overridden is not the whole screen
        rv.set_shot_override(n, "a", "Main screen", "Error", "not needed either")
        assert _by_name(rv, n)["Main screen"].status == "not needed"  # every state is overridden
        rv.reopen_screen(n, "a", ScreenRequest(screen="Detail"))
        assert _by_name(rv, n)["Detail"].status != "approved"
        with pytest.raises(dr.BadPin):
            rv.reopen_screen(n, "a", ScreenRequest(screen="Detail"))
        await h.rt.stop()

    run(main())


def ds_read(h, n):
    return da.read(design_of(h, n))


def test_a_screen_whose_states_are_all_overridden_is_not_needed(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        rv.set_shot_override(n, "a", "Detail", "", "a plain page")
        item = _by_name(rv, n)["Detail"]
        assert item.status == "not needed" and "a plain page" in item.reason
        await h.rt.stop()

    run(main())


def test_an_approved_screen_that_a_later_version_changes_is_reopened_with_the_reason(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        _approve(rv, n, "Main screen", "Detail")
        pin = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Make the heading bigger"))
        SCREEN_COLORS[("v2", "detail")] = (9, 9, 200)  # only Detail looks different on v2
        b.apply(n, "a", ApplyRequest(version="v1"))
        await db.drain()
        got = _by_name(rv, n)
        assert got["Main screen"].status == "approved" and got["Main screen"].version == "v2"  # unchanged: moved to v2
        assert got["Detail"].status == "has open items"
        assert got["Detail"].reason.startswith("changed by v2: ") and pin.id in got["Detail"].reason
        assert "Make the heading bigger" in got["Detail"].reason
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and gate.unapproved == ["Detail"]
        _approve(rv, n, "Detail")  # approved again, on v2
        assert rv.finish_gate(n, "a").can_finish
        await h.rt.stop()

    run(main())


def test_an_approved_screen_is_frozen_for_apply_and_for_approving_a_change(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        on_main = next(p for p in found if p.screen == "Main screen")
        _approve(rv, n, "Main screen")
        with pytest.raises(db.ScreenFrozen, match="reopen the screen first"):
            rv.decide(n, "a", "v1", on_main.id, DecisionRequest(action="approve"))
        # an item that was approved first blocks approving the screen (Apply would fail on screen_frozen)
        rv.reopen_screen(n, "a", ScreenRequest(screen="Main screen"))
        rv.decide(n, "a", "v1", on_main.id, DecisionRequest(action="approve"))
        with pytest.raises(dr.BadPin, match="apply or reject the approved changes"):
            _approve(rv, n, "Main screen")
        # the Apply prompt names the approved screens: do not change
        _approve(rv, n, "Detail")
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        prompt = (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()
        assert "## Do not change" in prompt and "- Detail" in prompt and "- Main screen" not in prompt
        await db.drain()
        await h.rt.stop()

    run(main())


def _open_ids(rv, n, screen):
    return [p.id for p in rv.review_state(n, "a", "v1").findings if p.screen == screen and p.status in ("proposed", "approved")]


def test_approving_a_screen_with_a_list_drops_its_open_changes_with_the_reason(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        mine = [p for p in found if p.screen == "Main screen"]
        other = [p for p in found if p.screen != "Main screen"]
        assert mine
        rv.decide(n, "a", "v1", mine[0].id, DecisionRequest(action="approve"))  # an approved one blocks a plain approval
        with pytest.raises(dr.BadPin, match="apply or reject the approved changes"):
            _approve(rv, n, "Main screen")
        state = rv.screens(n, "a")
        assert next(x for x in state.screens if x.screen == "Main screen").approved_items == 1
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", drop=_open_ids(rv, n, "Main screen"), batch="b1"))
        after = {p.id: p for p in rv.review_state(n, "a", "v1").findings}
        for p in mine:
            assert after[p.id].status == "rejected" and after[p.id].reason == "approved as is"
        for p in other:
            assert after[p.id].status == p.status  # the other screens' changes are untouched
        assert _by_name(rv, n)["Main screen"].status == "approved"
        dropped = rv.screens(n, "a").dropped
        assert dropped is not None and dropped.batch == "b1" and dropped.count == len(mine) and dropped.screens == ["Main screen"]
        brief = (design_of(h, n) / "brief.md").read_text()
        assert "left as is (screen approved): " in brief and "rejected: approved as is" not in brief
        await h.rt.stop()

    run(main())


def test_no_request_without_the_list_can_reject_a_change(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        mine = [p for p in found if p.screen == "Main screen"]
        rv.decide(n, "a", "v1", mine[0].id, DecisionRequest(action="approve"))
        before = {p.id: p.status for p in rv.review_state(n, "a", "v1").findings}
        for req in (
            ScreenRequest(screen="Main screen", leave_out_open=True),
            ScreenRequest(screen="Main screen"),
            ScreenRequest(screen="Main screen", drop=[mine[0].id]),  # a change added after the list was built
            ScreenRequest(screen="Main screen", carry=[]),
        ):
            with pytest.raises(dr.DesignError):
                rv.approve_screen(n, "a", req)
        ids = _open_ids(rv, n, "Main screen")
        with pytest.raises(dr.BadPin, match="not both"):
            rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", drop=ids, carry=ids))
        assert {p.id: p.status for p in rv.review_state(n, "a", "v1").findings} == before
        assert _by_name(rv, n)["Main screen"].status != "approved"
        assert rv.screens(n, "a").dropped is None
        with pytest.raises(dr.OpenChangesMoved):
            rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", drop=[*ids, "p999"]))
        await h.rt.stop()

    run(main())


def test_carry_to_dev_puts_the_open_changes_under_carry_into_implementation(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        mine = [p for p in rv.review_state(n, "a", "v1").findings if p.screen == "Main screen"]
        rv.decide(n, "a", "v1", mine[0].id, DecisionRequest(action="approve"))
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", carry=_open_ids(rv, n, "Main screen")))
        after = {p.id: p for p in rv.review_state(n, "a", "v1").findings}
        assert all(after[p.id].status == "carried" for p in mine)
        assert _by_name(rv, n)["Main screen"].status == "approved"
        brief = (design_of(h, n) / "brief.md").read_text()
        carry = brief.split("## Carry into implementation", 1)[1]
        assert mine[0].text[:30] in carry
        assert "left as is" not in brief
        assert rv.screens(n, "a").dropped is None
        await h.rt.stop()

    run(main())


def test_undo_gives_back_the_states_reopens_the_screens_and_cleans_the_brief(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        before_brief = (design_of(h, n) / "brief.md").read_text()
        screens = sorted({p.screen for p in found})
        rv.decide(n, "a", "v1", next(p.id for p in found if p.screen == screens[0]), DecisionRequest(action="approve"))
        states = {p.id: (p.status, p.reason) for p in rv.review_state(n, "a", "v1").findings}
        for name in screens:
            rv.approve_screen(n, "a", ScreenRequest(screen=name, drop=_open_ids(rv, n, name), batch="b9"))
        assert rv.screens(n, "a").dropped.count == len([p for p in found if p.screen in screens])  # type: ignore[union-attr]
        state = rv.undo_drop(n, "a", "b9")
        assert state.dropped is None
        assert {p.id: (p.status, p.reason) for p in rv.review_state(n, "a", "v1").findings} == states
        assert any(p.status == "approved" for p in rv.review_state(n, "a", "v1").findings)
        assert all(_by_name(rv, n)[name].status != "approved" for name in screens)
        for text in [(design_of(h, n) / "brief.md").read_text(), *(f.read_text() for f in (design_of(h, n) / "briefs").glob("*.md"))]:
            assert "left as is" not in text
        assert (design_of(h, n) / "brief.md").read_text().replace("\n## Decided\n", "").strip() == before_brief.strip()
        again_state = rv.undo_drop(n, "a", "b9")  # a second undo changes nothing
        assert {p.id: (p.status, p.reason) for p in rv.review_state(n, "a", "v1").findings} == states and again_state.dropped is None
        await h.rt.stop()

    run(main())


def test_undo_leaves_a_change_the_owner_decided_again(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        ids = _open_ids(rv, n, "Main screen")
        assert ids
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", drop=ids, batch="b2"))
        rv.decide(n, "a", "v1", ids[0], DecisionRequest(action="reopen"))
        rv.decide(n, "a", "v1", ids[0], DecisionRequest(action="reject", reason="on purpose"))
        rv.undo_drop(n, "a", "b2")
        after = {p.id: p for p in rv.review_state(n, "a", "v1").findings}
        assert after[ids[0]].status == "rejected" and after[ids[0]].reason == "on purpose"
        await h.rt.stop()

    run(main())


def test_approving_anyway_a_screen_that_cannot_be_approved_leaves_the_changes_alone(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        with pytest.raises(dr.BadPin):
            rv.approve_screen(n, "a", ScreenRequest(screen="No such screen", drop=[]))
        after = {p.id: p.status for p in rv.review_state(n, "a", "v1").findings}
        assert after == {p.id: p.status for p in found}
        await h.rt.stop()

    run(main())


def _review_jobs(h, n):
    return [j for j in h.record(n).studio_jobs if j.kind == "review"]


def test_a_later_round_reviews_only_changed_unapproved_screens_and_none_when_nothing_changed(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        first = rv.review_state(n, "a", "v1").review
        assert first.scope == ["Main screen", "Detail"] and not first.nothing_changed
        jobs = len(_review_jobs(h, n))
        # nothing changed in the shots: the review says so and starts no job
        rv.start(n, "a", "v1")
        await db.drain()
        again_ = rv.review_state(n, "a", "v1").review
        assert again_.id == "r2" and again_.nothing_changed and again_.previous == "r1" and again_.scope == []
        assert len(_review_jobs(h, n)) == jobs
        # a new version where only Detail changed
        b.restore(n, "a", "v1")
        SCREEN_COLORS[("v2", "detail")] = (200, 9, 9)
        rv.start(n, "a", "v2")
        await db.drain()
        r3 = rv.review_state(n, "a", "v2").review
        assert r3.scope == ["Detail"] and r3.previous == "r1" and len(_review_jobs(h, n)) == jobs + 2
        prompt = "\n".join((design_of(h, n) / j.prompt_file).read_text() for j in _review_jobs(h, n)[-2:])
        assert "### Detail" in prompt and "### Main screen" not in prompt and "LATER round" in prompt
        # an approved screen is skipped even when it changed
        _approve(rv, n, "Detail")
        SCREEN_COLORS[("v3", "detail")] = (200, 9, 9)  # the restore of v2 looks like v2 on Detail: it stays approved
        SCREEN_COLORS[("v3", "main-screen")] = (90, 90, 90)  # and Main screen changed
        b.restore(n, "a", "v2")
        await db.drain()  # the restore is compared with the approved screens in the background
        rv.start(n, "a", "v3")
        await db.drain()
        r4 = rv.review_state(n, "a", "v3").review
        assert r4.scope == ["Main screen"]
        assert "Approved screens, frozen: do not review or mention them: Detail" in (design_of(h, n) / _review_jobs(h, n)[-1].prompt_file).read_text()
        await h.rt.stop()

    run(main())


def test_after_round_one_only_blocking_and_should_fix_findings_are_kept_and_a_finding_without_a_shot_is_dropped(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-shot]"))
        r1 = rv.review_state(n, "a", "v1")
        assert r1.review.no_shot == 2 and r1.review.skipped_nice == 0  # one per reviewer; round 1 keeps every severity
        assert len(r1.findings) == 4 and {p.severity for p in r1.findings} == {"should_fix", "nice_to_have"}
        v2 = await again(b, rv, n)
        r2 = rv.review_state(n, "a", v2).review
        assert r2.skipped_nice == 2 and r2.no_shot == 2
        assert all(p.severity != "nice_to_have" for p in rv.review_state(n, "a", v2).findings)
        await h.rt.stop()

    run(main())


def test_the_changed_screens_shots_are_attached_as_images(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        seen = [i for i in h.agents.images_seen if "shots-check" not in str(i[0])]  # (the designer's self-check has some too)
        assert len(seen) == 2 and all(1 <= len(imgs) <= dr.MAX_REVIEW_IMAGES for imgs in seen)  # both reviewers got them
        assert all(p.suffix == ".png" and p.is_file() for p in seen[0])
        assert "attached to this message as images" in (design_of(h, n) / _review_jobs(h, n)[0].prompt_file).read_text()
        await h.rt.stop()

    run(main())


def test_without_image_support_a_review_that_opened_no_shot_is_failed_and_retried_once(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        h.agents.supports_images = False  # the fake opens nothing: no Read in its trace
        rv = dr.DesignReview(b)
        rv.start(n, "a", "v1")
        await db.drain()
        review = rv.review_state(n, "a", "v1").review
        assert review.status == "failed" and "opened none of the screenshots" in review.error
        jobs = _review_jobs(h, n)
        assert len(jobs) == 4 and [j.status for j in jobs].count("failed") == 4  # each reviewer: tried, retried once
        assert [i for i in h.agents.images_seen if "shots-check" not in str(i[0])] == []
        await h.rt.stop()

    run(main())


def test_opened_shot_reads_the_trace_of_the_job(tmp_path):
    (tmp_path / "trace.jsonl").write_text(
        '{"seq":0,"ts":"","kind":"tool_use","tool":"Read","input":{"file_path":"/x/a.png"}}\n'
        '{"seq":1,"ts":"","kind":"tool_use","tool":"Grep","input":{"file_path":"/x/b.png"}}\n'
    )
    assert dr.opened_shot(tmp_path, {"/x/a.png"}) and not dr.opened_shot(tmp_path, {"/x/b.png"})


def _apply_with_pin(b, n, text):
    pin = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text=text))
    return pin, b.apply(n, "a", ApplyRequest(version="v1"))


def test_the_designer_names_the_after_shot_for_every_applied_item(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        no_shots(h, n)  # the self-check compares with v1's shots when it has some: these are tiny and all alike
        pin, job = _apply_with_pin(b, n, "Make the heading bigger")
        await db.drain()
        item = next(c for c in b.list_pins(n, "a", "v2") if c.id == pin.id)
        assert item.status == "applied" and item.applied_in == "v2"
        run_job = next(j for j in h.record(n).studio_jobs if j.id == job.id)
        assert run_job.cost_usd == pytest.approx(0.02)  # the correction pass is in the same job
        assert not (design_of(h, n) / "shots-check").exists()  # its shots are gone
        await h.rt.stop()

    run(main())


def test_an_item_the_designer_shows_in_no_shot_is_applied_unverified_with_a_reason(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        no_shots(h, n)
        pin, job = _apply_with_pin(b, n, "Make the heading bigger [fake:selfcheck-noshot]")
        await db.drain()
        item = next(c for c in b.list_pins(n, "a", "v2") if c.id == pin.id)
        assert item.status == "applied" and item.unverified and item.applied_in == "v2" and item.reason  # never approved + empty reason
        assert b._approved(design_of(h, n), "a") == []  # the next Apply does not send it again
        run_job = next(j for j in h.record(n).studio_jobs if j.id == job.id)
        assert [(x["id"], x["unverified"]) for x in run_job.selfcheck] == [(pin.id, True)] and run_job.selfcheck[0]["reason"]
        assert (design_of(h, n) / "jobs" / job.id / "selfcheck" / "output.json").is_file()
        # "Verify / Apply again": back to approved, flag cleared; a verified applied pin stays closed
        back = b.patch_pin(n, "a", "v2", pin.id, PatchPinRequest(status="approved"))
        assert back.status == "approved" and not back.unverified and back.applied_in is None and back.reason == ""
        await h.rt.stop()

    run(main())


def test_a_verified_applied_pin_cannot_be_patched(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        no_shots(h, n)
        pin, _job = _apply_with_pin(b, n, "Make the heading bigger")
        await db.drain()
        assert next(c for c in b.list_pins(n, "a", "v2") if c.id == pin.id).unverified is False
        with pytest.raises(PinClosed):
            b.patch_pin(n, "a", "v2", pin.id, PatchPinRequest(status="approved"))
        await h.rt.stop()

    run(main())


SHOTS = [{"screen": "Main screen", "state": "Regression flagged", "viewport": "360", "theme": "light"}]


def test_names_shot_is_tolerant_and_says_which_field_failed():
    ok = {"screen": "main-screen", "state": "regression-flagged", "viewport": 360, "theme": "Light"}
    assert sc.names_shot(ok, SHOTS) and sc.shot_mismatch(ok, SHOTS) == ""
    assert sc.names_shot({**ok, "viewport": "360px"}, SHOTS)
    assert "viewport" in sc.shot_mismatch({**ok, "viewport": "desktop"}, SHOTS)
    assert "state" in sc.shot_mismatch({**ok, "state": "loading"}, SHOTS)
    assert not sc.names_shot(None, SHOTS) and sc.shot_mismatch(ok, []) == "no shots taken"


def test_settle_keeps_a_named_shot_applied_and_downgrades_the_rest_to_unverified():
    class R:
        structured = None

    reported = [{"id": "p1", "outcome": "applied"}, {"id": "p2", "outcome": "applied"}, {"id": "p3", "outcome": "skipped", "reason": "x"}]
    second = [
        {"id": "p1", "outcome": "applied", "shot": {"screen": "main-screen", "state": "regression-flagged", "viewport": 360, "theme": "LIGHT"}},
        {"id": "p2", "outcome": "applied"},
    ]
    res = sc._settle(R(), reported, SHOTS, second)
    p1, p2, p3 = res.structured["pins"]
    assert p1["outcome"] == "applied" and not p1.get("unverified")
    assert p2["outcome"] == "applied" and p2["unverified"] is True and p2["reason"] == sc.NO_SHOT_REASON
    assert p3["outcome"] == "skipped"


def test_the_self_check_is_skipped_without_a_browser_and_nothing_is_penalised(tmp_path, monkeypatch):
    async def missing(*_a):
        raise shots.ChromiumMissing("no browser")

    monkeypatch.setattr(shots, "SHOOTER", missing)

    async def main():
        h, studio, b, n = await built(tmp_path)
        pin, job = _apply_with_pin(b, n, "Make the heading bigger [fake:selfcheck-noshot]")
        await db.drain()
        assert next(c for c in b.list_pins(n, "a", "v2") if c.id == pin.id).status == "applied"
        assert next(j for j in h.record(n).studio_jobs if j.id == job.id).cost_usd == pytest.approx(0.01)
        await h.rt.stop()

    run(main())


def test_finish_writes_the_approved_screenshots_of_each_screen(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        _approve(rv, n, "Main screen", "Detail")
        entry = da.approved(design_of(h, n), "a")["Detail"]
        assert entry["version"] == "v1" and set(entry["shots"]) == {
            "360-light/detail--default.png", "360-dark/detail--default.png", "desktop-light/detail--default.png",
            "desktop-dark/detail--default.png", "iphone-open-light/detail--default.png",
        }
        assert da.missing_files(design_of(h, n), "a") == []
        (design_of(h, n) / "shots" / "a" / "v1" / "360-light" / "detail--default.png").unlink()
        assert da.missing_files(design_of(h, n), "a") == ["Detail"]
        assert any("approved screenshots of Detail are gone" in x for x in rv.finish_gate(n, "a").blockers)
        record = rv.b._record(n)
        key = (record.ticket, record.seq, "a", "v1")
        da.SHOTS_ACTIVE.add(key)  # a retake is running: the files come back, so "gone" is not said
        try:
            blockers = rv.finish_gate(n, "a").blockers
        finally:
            da.SHOTS_ACTIVE.discard(key)
        assert not any("are gone" in x for x in blockers) and "Screenshots are being taken." in blockers
        assert any("approved screenshots of Detail are gone" in x for x in rv.finish_gate(n, "a").blockers)  # the retake ended
        await h.rt.stop()

    run(main())


# -- #1060: a review sees every screen at both sizes ---------------------------------------------------------------

def _shot(screen, viewport, theme="light", state="", reached=True):
    return {"screen": screen, "state": state, "viewport": viewport, "theme": theme, "file": f"{screen}.png", "reached": reached}


def test_the_open_iphone_shot_comes_after_the_other_two_and_a_gap_on_it_is_named(tmp_path):
    shots_ = [_shot("A", "iphone-open"), _shot("A", "360", "dark"), _shot("A", "desktop"), _shot("A", "360")]
    assert [(s["viewport"], s["theme"]) for s in dr.coverage_first(shots_)][:3] == [("desktop", "light"), ("360", "light"), ("iphone-open", "light")]
    assert dr.coverage_gaps(shots_, tmp_path, set()) == [("A", "desktop"), ("A", "360"), ("A", "iphone-open")]


def test_coverage_gaps_name_the_screens_with_no_seen_shot_per_viewport(tmp_path):
    shots_ = [_shot("A", "360"), _shot("A", "desktop"), _shot("B", "360"), _shot("B", "desktop"), _shot("C", "360", reached=False)]
    root = tmp_path
    seen = {str(dr.shot_path(root, s)) for s in shots_ if s["screen"] == "A"} | {str(dr.shot_path(root, shots_[2]))}
    assert dr.coverage_gaps(shots_, root, seen) == [("B", "desktop")]  # C has no reached shot: nothing to see
    assert dr.coverage_gaps(shots_, root, set()) == [("A", "desktop"), ("B", "desktop"), ("A", "360"), ("B", "360")]
    assert dr.coverage_gaps(shots_, root, {str(dr.shot_path(root, s)) for s in shots_}) == []


def test_the_attached_images_start_with_a_desktop_shot_of_every_screen_then_a_360_shot():
    shots_ = [_shot(s, vp, th) for s in ("A", "B") for th in ("dark", "light") for vp in ("desktop", "360")]
    first = dr.coverage_first(shots_)[:4]
    assert [(s["screen"], s["viewport"], s["theme"]) for s in first] == [
        ("A", "desktop", "light"), ("B", "desktop", "light"), ("A", "360", "light"), ("B", "360", "light"),
    ]
    assert len(dr.coverage_first(shots_)) == len(shots_)


def test_fourteen_screens_each_get_a_desktop_shot_in_the_attached_images():
    # #1197: 14 screens, and the old order (desktop and 360 per screen) attached both sizes of the first 12 only
    screens = [f"S{i:02}" for i in range(14)]
    shots_ = [_shot(s, vp, th) for s in screens for th in ("light", "dark") for vp in ("desktop", "360")]
    attached = dr.coverage_first(shots_)[: dr.MAX_REVIEW_IMAGES]
    assert {s["screen"] for s in attached if s["viewport"] == "desktop"} == set(screens)


def test_the_second_run_names_every_desktop_shot_it_does_not_attach(tmp_path):
    # 3 screens and room for 2 images: the first run saw A and B on desktop, not C. The second run attaches C first, so B
    # falls off the end: B must be named, or the second run fails on a screen the first one saw (#1197).
    root = tmp_path
    shots_ = [{**_shot(s, vp), "file": f"{s}-{vp}.png"} for s in ("A", "B", "C") for vp in ("desktop", "360")]
    path = {(s["screen"], s["viewport"]): str(dr.shot_path(root, s)) for s in shots_}
    images = [dr.shot_path(root, s) for s in dr.coverage_first(shots_)][:2]
    assert [str(p) for p in images] == [path["A", "desktop"], path["B", "desktop"]]
    attach, must = dr.retry_shots(shots_, root, images, [("C", "desktop")], 2)
    assert [str(p) for p in attach] == [path["C", "desktop"], path["A", "desktop"]]
    assert must == [path["C", "desktop"], path["B", "desktop"]]
    assert {path[sc, "desktop"] for sc in "ABC"} <= {str(p) for p in attach} | set(must)
    # without images the reviewer has to open a desktop shot of every screen, the missing one first
    attach, must = dr.retry_shots(shots_, root, [], [("C", "desktop")], 2)
    assert attach == [] and must == [path["C", "desktop"], path["A", "desktop"], path["B", "desktop"]]


def test_the_review_brief_asks_for_both_sizes_of_every_screen_and_the_schema_has_shots_opened(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        prompt = (design_of(h, n) / _review_jobs(h, n)[0].prompt_file).read_text()
        assert "## Coverage" in prompt and "at least one desktop shot and one 360 shot of every screen" in prompt
        assert "shots_opened" in dr.REVIEW_SCHEMA["properties"]
        for screen in ("Main screen", "Detail"):  # every screen is in the prompt at both sizes
            block = prompt.split(f"### {screen}")[1].split("###")[0]
            assert "- 360 light:" in block and "- desktop light:" in block
        review = rv.review_state(n, "a", "v1").review
        assert review.opened["ui"] and any("desktop" in x for x in review.opened["ui"]) and any("360" in x for x in review.opened["ui"])
        await h.rt.stop()

    run(main())


def _obeying_reviewer(jdir, wanted):
    """A reviewer that opens exactly the shots its prompt says it must open (the fake agent opens none)."""
    text = (jdir / "prompt.md").read_text()
    block = text.split("## Shots you must open", 1)[1] if "## Shots you must open" in text else ""
    return {line[2:].strip() for line in block.splitlines() if line.startswith("- ") and line[2:].strip() in wanted}


def test_a_review_that_saw_no_desktop_shot_of_a_screen_is_run_again_with_the_missing_shots(tmp_path, monkeypatch):
    async def main():
        h, studio, b, n = await built(tmp_path)
        monkeypatch.setattr(dr, "MAX_REVIEW_IMAGES", 1)  # only the first screen's desktop shot is attached: the other's is not seen
        monkeypatch.setattr(dr, "opened_shots", _obeying_reviewer)
        rv = dr.DesignReview(b)
        rv.start(n, "a", "v1")
        await db.drain()
        jobs = _review_jobs(h, n)
        assert len(jobs) == 4 and [j.status for j in jobs].count("failed") == 2  # each reviewer: tried, run again
        assert all("saw no desktop shot" in j.error for j in jobs if j.status == "failed")
        again_prompt = (design_of(h, n) / jobs[-1].prompt_file).read_text()
        assert "## Shots you must open" in again_prompt
        must = again_prompt.split("## Shots you must open", 1)[1]
        # the second run attaches the missing shot, so the first screen's desktop shot no longer fits: it is named too
        assert "desktop-light/detail" in must and "desktop-light/main-screen" in must
        review = rv.review_state(n, "a", "v1").review
        assert review.status == "done" and sorted(review.opened) == ["ui", "ux"]
        await h.rt.stop()

    run(main())


# -- #1377: a version shot before the open iPhone existed --------------------------------------------------------

def _version_shots(design, version: str, *, touch: bool, iphone: bool, brighter: bool = False) -> None:
    """The shots of one version of option `a`: 360 and desktop in light (and an iPhone one), an index with or without `touch`."""
    base = shots.ds.shots_dir(design, "a", version)
    keys = ["360-light", "desktop-light", *(["iphone-open-light"] if iphone else [])]
    made = []
    for key in keys:
        (base / key).mkdir(parents=True, exist_ok=True)
        _block(base / key / "main--default.png", "RGB", 40 if brighter and key == "360-light" else 0, 60)
        viewport = key.rsplit("-light", 1)[0]
        made.append({"screen": "Main", "state": "", "viewport": viewport, "theme": "light", "file": "main--default.png", "reached": True})
    index = {"status": "ok", "error": "", "shots": made, "made_at": "t"}
    if touch:
        index["touch"] = True
    shots.write_index(design, "a", version, index)


def _approved_on(design, version: str) -> None:
    index = shots.read_index(design, "a", version)
    da.write(design, {"a": {"Main": {"version": version, "shots": da._hashes(design, "a", version, index, "Main"), "at": "t"}}})


def test_a_missing_iphone_open_shot_is_not_a_change(tmp_path):
    design = tmp_path / "design"
    _version_shots(design, "v1", touch=True, iphone=False)
    _version_shots(design, "v2", touch=True, iphone=True)
    old, new = shots.ds.shots_dir(design, "a", "v1"), shots.ds.shots_dir(design, "a", "v2")
    assert not da.shot_changed(old, new, "iphone-open-light/main--default.png")
    assert da.shot_changed(old, new, "360-light/nothing.png")  # any other missing shot is a change


def test_an_unchanged_screen_of_a_version_without_the_iphone_size_keeps_its_approval(tmp_path):
    design = tmp_path / "design"
    _version_shots(design, "v1", touch=False, iphone=False)
    _approved_on(design, "v1")
    _version_shots(design, "v2", touch=True, iphone=True)
    assert da.compare_after_apply(design, "a", "v2", "") == []
    entry = da.approved(design, "a")["Main"]
    assert entry["version"] == "v2" and "iphone-open-light/main--default.png" in entry["shots"]


def test_a_real_change_still_reopens_the_screen_of_an_old_version(tmp_path):
    design = tmp_path / "design"
    _version_shots(design, "v1", touch=False, iphone=False)
    _approved_on(design, "v1")
    _version_shots(design, "v2", touch=True, iphone=True, brighter=True)
    assert da.compare_after_apply(design, "a", "v2", "bigger title") == ["Main"]
    assert da.read(design)["a"]["Main"]["reopened"]["version"] == "v2"


def test_an_old_baseline_is_shot_again_with_todays_settings_before_the_comparison(tmp_path, monkeypatch):
    design = tmp_path / "design"
    _version_shots(design, "v1", touch=False, iphone=False)
    from mifal.design_brief import parse_brief_markdown

    brief = parse_brief_markdown("# T\n\n## Screens\n- **Main**\n")
    monkeypatch.setattr(shots, "SHOOTER", shots_fake)
    scratch = tmp_path / "scratch"
    base = run(da.comparable_base(design, "a", "v1", brief, scratch))
    assert base == scratch / "v1" and (base / "iphone-open-light" / "main--default.png").is_file()
    assert shots.read_index(design, "a", "v1").get("touch") is None  # the version's own folder is untouched
    _version_shots(design, "v3", touch=True, iphone=True)
    assert run(da.comparable_base(design, "a", "v3", brief, scratch)) is None  # a current version is used as it is


async def shots_fake(design, option, version, items, out):
    made = []
    for item, viewport, theme in shots.matrix(items):
        folder = out / f"{viewport}-{theme}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / item.file).write_bytes(shots.TINY_PNG)
        made.append({"screen": item.screen, "state": item.state, "viewport": viewport, "theme": theme, "file": item.file, "reached": True})
    return made


# -- #1412: a reviewer's name for a screen is matched to the brief; Apply asks to reopen -----------------------

SLUG_BRIEF = asked("[fake:ux-slug-names]")


def _add(h, n, *, screen: str, status: str = "approved", source: str = "ux", state: str = ""):
    """An open change as an older design (or a reviewer) wrote it: the screen is stored as written, no matching."""
    design = design_of(h, n)
    data = dc.read(design)
    pid = f"p{dc.next_number(data)}"
    data["a"].append({
        "id": pid, "status": status, "source": source, "text": f"change on {screen}", "screen": screen, "state": state,
        "selector": "#main", "version": "v1",
    })
    dc.write(design, data)
    return pid


def _prompt_of(h, n, job):
    return (design_of(h, n) / "jobs" / job.id / "prompt.md").read_text()


def _do_not_change(prompt: str) -> list[str]:
    if "## Do not change" not in prompt:
        return []
    section = prompt.split("## Do not change", 1)[1].split("\n## ", 1)[0]
    return [line[2:].strip() for line in section.splitlines() if line.startswith("- ")]


def _asked_to_change(prompt: str) -> set[str]:
    section = prompt.split("## Approved changes", 1)[1].split("\n## ", 1)[0]
    out = set()
    for line in section.splitlines():
        if line.startswith("- id: ") and " · on: " in line:
            out.add(line.split(" · on: ", 1)[1].split(" · ")[0].strip())
    return out


def test_the_ux_reviewers_screen_name_is_stored_as_the_briefs_name_and_approve_counts_both_reviewers(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=SLUG_BRIEF)
        found = rv.review_state(n, "a", "v1").findings
        assert {p.source for p in found} == {"ui", "ux"}
        assert {p.screen for p in found} == {"Main screen"} and not any(p.screen_unknown for p in found)
        stored = json.loads((design_of(h, n) / "changes.json").read_text())["a"]
        assert {c["screen"] for c in stored if c["source"] == "ux"} == {"Main screen"}  # saved right, not only read right
        main = _by_name(rv, n)["Main screen"]
        assert main.open_items == len([p for p in found if p.status in ("proposed", "approved")])
        assert {c["source"] for c in da.open_items(design_of(h, n), "a", "Main screen")} == {"ui", "ux"}
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen", drop=_open_ids(rv, n, "Main screen"), batch="b1"))
        after = rv.review_state(n, "a", "v1").findings
        assert {p.status for p in after if p.screen == "Main screen"} == {"rejected"}  # both reviewers' findings left out
        assert {p.source for p in after if p.reason == "approved as is"} == {"ui", "ux"}
        await h.rt.stop()

    run(main())


def test_a_screen_renamed_in_the_brief_before_an_apply_still_counts_by_its_card_name(tmp_path):
    async def main():
        from mifal.schemas import SaveBriefRequest
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        design = design_of(h, n)
        pid = _add(h, n, screen="detail", status="proposed")
        studio.save_brief(n, SaveBriefRequest(markdown=(design / "brief.md").read_text().replace("Detail", "Details"), has_ui=True))
        got = next(c for c in dc.read(design)["a"] if c["id"] == pid)
        assert got["screen"] == "Detail" and not got.get("screen_unknown")  # the card (the version's brief) still says Detail
        pin = b.patch_pin(n, "a", "v1", pid, PatchPinRequest(screen="Detail"))  # and the card's name is accepted
        assert pin.screen == "Detail" and not pin.screen_unknown
        assert b.patch_pin(n, "a", "v1", pid, PatchPinRequest(screen="Details")).screen == "Details"  # as is the brief's new one
        with pytest.raises(db.BadPin):
            b.patch_pin(n, "a", "v1", pid, PatchPinRequest(screen="Nowhere"))
        await h.rt.stop()

    run(main())


def test_both_reviewers_prompts_hold_the_exact_names(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=SLUG_BRIEF)
        prompts = [p.read_text() for p in sorted((design_of(h, n) / "jobs").glob("*/prompt.md")) if "# Design review" in p.read_text()]
        assert {("Reviewer: ui" in p, "Reviewer: ux" in p) for p in prompts} == {(True, False), (False, True)}
        for p in prompts:
            names = p.split("## Names", 1)[1].split("## Coverage", 1)[0]
            assert "screen “Main screen”; states: “Empty”, “Error”" in names and "screen “Detail”" in names
        await h.rt.stop()

    run(main())


def test_apply_asks_to_reopen_an_approved_screen_and_after_reopen_it_runs_without_forbidding_it(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        _approve(rv, n, "Main screen", "Detail")
        pid = _add(h, n, screen="main-screen")  # the UX reviewer's way of writing it
        assert next(c for c in dc.read(design_of(h, n))["a"] if c["id"] == pid)["screen"] == "Main screen"
        jobs = len(h.record(n).studio_jobs)
        with pytest.raises(db.ScreenFrozen, match="reopen the screen first") as err:
            b.apply(n, "a", ApplyRequest(version="v1"))
        assert err.value.screens == ["Main screen"] and len(h.record(n).studio_jobs) == jobs  # nothing started
        assert set(da.approved(design_of(h, n), "a")) == {"Main screen", "Detail"}  # and nothing was reopened
        job = b.apply(n, "a", ApplyRequest(version="v1", reopen=["main screen", "Not a screen"]))
        prompt = _prompt_of(h, n, job)
        assert _do_not_change(prompt) == ["Detail"]
        assert _asked_to_change(prompt) == {"Main screen"}
        assert set(da.approved(design_of(h, n), "a")) == {"Detail"}
        entry = da.of_option(design_of(h, n), "a")["Main screen"]
        assert entry["reopened"]["reason"] == "reopened to apply changes"
        await db.drain()
        await h.rt.stop()

    run(main())


def test_no_apply_prompt_asks_to_change_a_screen_it_forbids(tmp_path):
    async def main():
        for i, (approved_screens, written, reopen) in enumerate([
            (("Main screen",), ["main-screen"], ["Main screen"]),
            (("Main screen", "Detail"), ["main-screen", "DETAIL"], ["Main screen", "Detail"]),
            (("Main screen", "Detail"), ["detail"], ["Detail"]),
            (("Detail",), ["main-screen"], []),  # a screen that is not approved is not forbidden
        ]):
            h, studio, b, rv, n = await reviewed(tmp_path / str(i), brief=asked("[fake:no-findings]"))
            _approve(rv, n, *approved_screens)
            for w in written:
                _add(h, n, screen=w)
            job = b.apply(n, "a", ApplyRequest(version="v1", reopen=reopen))
            prompt = _prompt_of(h, n, job)
            assert not set(_do_not_change(prompt)) & _asked_to_change(prompt), prompt
            await db.drain()
            await h.rt.stop()

    run(main())


def test_a_partial_reopen_is_refused_and_a_refused_job_reopens_nothing(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        _approve(rv, n, "Main screen", "Detail")
        _add(h, n, screen="main-screen")
        _add(h, n, screen="detail")
        with pytest.raises(db.ScreenFrozen) as err:
            b.apply(n, "a", ApplyRequest(version="v1", reopen=["Main screen"]))
        assert err.value.screens == ["Detail"]
        rec = h.rt.index.load(str(n), 1)
        rec.studio_budget_usd = 0.0  # used up
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(StudioBudgetExceeded):
            b.apply(n, "a", ApplyRequest(version="v1", reopen=["Main screen", "Detail"]))
        assert set(da.approved(design_of(h, n), "a")) == {"Main screen", "Detail"}
        await h.rt.stop()

    run(main())


def test_a_change_on_no_known_screen_is_open_for_the_design_and_stops_an_apply_while_a_screen_is_approved(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        pid = _add(h, n, screen="Nowhere", status="proposed", source="you")
        got = b.list_pins(n, "a", "v1")
        assert [p.screen_unknown for p in got if p.id == pid] == [True]
        assert all(s.open_items == 0 for s in rv.screens(n, "a").screens)  # on no screen: no screen's open items hide it
        # approving every screen, "Approve anyway" or not, leaves it open
        _approve(rv, n, "Main screen", "Detail")
        assert next(p for p in b.list_pins(n, "a", "v1") if p.id == pid).status == "proposed"
        b.patch_pin(n, "a", "v1", pid, PatchPinRequest(status="approved"))
        with pytest.raises(db.ScreenUnknown, match=f"{pid} is not on a known screen"):
            b.apply(n, "a", ApplyRequest(version="v1"))
        # choosing the screen is the way out: it must be a screen of the brief
        with pytest.raises(db.BadPin, match="not a screen of the brief"):
            b.patch_pin(n, "a", "v1", pid, PatchPinRequest(screen="Nowhere"))
        fixed = b.patch_pin(n, "a", "v1", pid, PatchPinRequest(screen="Detail"))
        assert fixed.screen == "Detail" and not fixed.screen_unknown and fixed.state == ""
        with pytest.raises(db.ScreenFrozen) as err:
            b.apply(n, "a", ApplyRequest(version="v1"))
        assert err.value.screens == ["Detail"]
        await h.rt.stop()

    run(main())


def test_a_change_on_no_known_screen_does_not_apply_without_an_approved_screen_blocking_it(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        _add(h, n, screen="Nowhere")
        job = b.apply(n, "a", ApplyRequest(version="v1"))  # no screen is approved: nothing can be frozen
        assert "Nowhere" in _prompt_of(h, n, job)
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_review_with_an_open_change_on_no_screen_is_not_clean_and_the_hint_is_not_given(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        before = _by_name(rv, n)
        assert before["Detail"].review == "clean" and before["Detail"].reason == "reviewed, nothing open: approve it"
        design = design_of(h, n)
        data = dc.read(design)
        data["a"].append({"id": "p90", "status": "proposed", "source": "ux", "text": "t", "screen": "Nowhere", "review": "r1", "version": "v1", "selector": "#x"})
        dc.write(design, data)
        after = _by_name(rv, n)
        assert after["Detail"].review == "reviewed" and after["Detail"].reason == ""
        await h.rt.stop()

    run(main())


def test_a_frozen_refusal_of_an_apply_carries_the_screens_in_its_body():
    from mifal.api.design_routes import _api_error

    frozen = _api_error(db.ScreenFrozen("p1 is about Main screen, which is approved: reopen the screen first", ["Main screen", "Detail"]))
    assert frozen.status == 409 and frozen.body["reason"] == "screen_frozen" and frozen.body["screens"] == ["Main screen", "Detail"]
    plain = _api_error(db.ScreenFrozen("p1 is about Detail, which is approved: reopen the screen first"))
    assert "screens" not in plain.body  # approving a change names no list
    unknown = _api_error(db.ScreenUnknown("p7 is not on a known screen: choose its screen first"))
    assert unknown.status == 409 and unknown.body["reason"] == "screen_unknown" and "screens" not in unknown.body
