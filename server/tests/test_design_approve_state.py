"""#1410: the screenshots are taken without being asked (a pick, a restore, an Apply), a review that starts meanwhile waits
for them, and the screens list says what the Approve step needs to know. The shooter is held with an `asyncio.Event`:
no sleeps, no browser, no model."""

from __future__ import annotations

import asyncio

import pytest
from test_design_build import built, design_of, no_shots
from test_design_options import two
from test_design_run import run

from mifal import design_approvals as da
from mifal import design_auto_review as aur
from mifal import design_build as db
from mifal import design_review as dr
from mifal import design_shots as shots
from mifal.runtime import design_state as ds
from mifal.schemas import ApplyRequest, DesignSettings, ScreenRequest


class Shooter:
    """The suite's tiny shooter, counting its calls and holding them while `gate` is set and not open."""

    def __init__(self, inner, gate: asyncio.Event | None = None) -> None:
        self.inner = inner
        self.gate = gate
        self.calls: list[tuple[str, str, object]] = []
        self.fail = False
        #: set when a pass has reached the shooter (a test waits for it instead of for a while)
        self.entered = asyncio.Event()

    async def __call__(self, design, option, version, items, out):  # noqa: ANN001
        self.calls.append((option, version, out))
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("the browser crashed")
        return await self.inner(design, option, version, items, out)

    def own(self, design, option: str, version: str) -> int:
        """The passes that took the version's own shots (the self-check and the diff shoot into folders of their own)."""
        return sum(1 for o, v, out in self.calls if (o, v) == (option, version) and out == ds.shots_dir(design, option, version))


@pytest.fixture
def shooter(monkeypatch) -> Shooter:
    made = Shooter(shots.SHOOTER)
    monkeypatch.setattr(shots, "SHOOTER", made)
    return made


def _approve_all(rv, n) -> None:
    for screen in rv.screens(n, "a").screens:
        rv.approve_screen(n, "a", ScreenRequest(screen=screen.screen))


# -- pick and restore ---------------------------------------------------------------------------------------

def test_picking_an_option_takes_its_screenshots_and_every_screen_can_be_approved_without_a_review(tmp_path, shooter):
    async def main():
        h, studio, b, n = await two(tmp_path)
        design = design_of(h, n)
        rv = dr.DesignReview(b)
        assert shooter.own(design, "a", "v1") == 0 and shots.read_index(design, "a", "v1") == {}  # a first build of two
        b.pick(n, "a")
        assert rv.screens(n, "a").shots_status == "running"  # the page hears of it at once
        await db.drain()
        state = rv.screens(n, "a")
        assert (state.shots_status, state.reviewed, state.review_running) == ("ok", False, False)
        assert shooter.own(design, "a", "v1") == 1 and shooter.own(design, "b", "v1") == 0  # the picked option only
        assert all(s.states and all(x.reached for x in s.states) for s in state.screens)
        _approve_all(rv, n)  # no review
        assert {s.status for s in rv.screens(n, "a").screens} == {"approved"}
        await h.rt.stop()

    run(main())


def test_picking_an_option_that_has_its_screenshots_takes_nothing(tmp_path, shooter):
    async def main():
        h, studio, b, n = await two(tmp_path)
        design = design_of(h, n)
        b.pick(n, "a")
        await db.drain()
        assert shooter.own(design, "a", "v1") == 1
        b.pick(n, "b")
        b.pick(n, "a")
        await db.drain()
        assert shooter.own(design, "a", "v1") == 1 and shooter.own(design, "b", "v1") == 1  # b's own, a's not again
        await h.rt.stop()

    run(main())


def test_a_failed_pass_is_tried_again_by_the_next_pick_and_says_why(tmp_path, shooter):
    async def main():
        h, studio, b, n = await two(tmp_path)
        design = design_of(h, n)
        rv = dr.DesignReview(b)
        shooter.fail = True
        b.pick(n, "a")
        await db.drain()
        state = rv.screens(n, "a")
        assert state.shots_status == "failed" and "the browser crashed" in state.shots_error
        shooter.fail = False
        b.pick(n, "a")
        await db.drain()
        assert rv.screens(n, "a").shots_status == "ok" and shooter.own(design, "a", "v1") == 2
        await h.rt.stop()

    run(main())


def test_without_a_browser_the_screens_say_unavailable_with_the_hint(tmp_path, monkeypatch):
    async def missing(*_a):
        raise shots.ChromiumMissing("Chromium is not installed")

    async def main():
        h, studio, b, n = await two(tmp_path)
        monkeypatch.setattr(shots, "SHOOTER", missing)
        b.pick(n, "a")
        await db.drain()
        state = dr.DesignReview(b).screens(n, "a")
        assert state.shots_status == "unavailable" and state.shots_error == "Chromium is not installed"
        await h.rt.stop()

    run(main())


def test_approving_while_they_are_taken_is_refused_and_works_when_they_are_there(tmp_path, shooter):
    async def main():
        h, studio, b, n = await two(tmp_path)
        shooter.gate = asyncio.Event()
        rv = dr.DesignReview(b)
        b.pick(n, "a")
        state = rv.screens(n, "a")
        assert state.shots_status == "running" and all(not x.reached for s in state.screens for x in s.states)
        with pytest.raises(dr.ShotsRunning):
            rv.approve_screen(n, "a", ScreenRequest(screen=state.screens[0].screen))
        shooter.gate.set()
        await db.drain()
        assert rv.screens(n, "a").shots_status == "ok"
        _approve_all(rv, n)
        await h.rt.stop()

    run(main())


def test_a_restore_takes_the_screenshots_of_the_new_version(tmp_path, shooter):
    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        await db.drain()
        new = b.restore(n, "a", "v1").id
        await db.drain()
        assert shots.has_shots(shots.read_index(design, "a", new)) and shooter.own(design, "a", new) == 1
        await h.rt.stop()

    run(main())


def test_a_restore_with_an_approved_screen_takes_them_once(tmp_path, shooter):
    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        rv = dr.DesignReview(b)
        _approve_all(rv, n)
        new = b.restore(n, "a", "v1").id
        await db.drain()
        assert shots.has_shots(shots.read_index(design, "a", new)) and shooter.own(design, "a", new) == 1
        await h.rt.stop()

    run(main())


def test_a_restart_in_the_middle_leaves_none_and_the_step_can_take_them_again(tmp_path, shooter):
    async def main():
        h, studio, b, n = await two(tmp_path)
        design = design_of(h, n)
        rv = dr.DesignReview(b)
        b.pick(n, "a")
        await db.drain()
        (ds.shots_dir(design, "a", "v1") / shots.INDEX_JSON).unlink()  # the index is written at the end: pictures, no index
        assert (ds.shots_dir(design, "a", "v1") / "360-light").is_dir()
        record = h.record(n)
        assert (record.ticket, record.seq, "a", "v1") not in da.SHOTS_ACTIVE
        state = rv.screens(n, "a")
        assert state.shots_status == "none" and state.review_running is False  # nothing waits for ever
        assert rv.take_shots(n, "a", "v1").status == "running"
        await db.drain()
        assert rv.screens(n, "a").shots_status == "ok"
        await h.rt.stop()

    run(main())


# -- a review meanwhile -----------------------------------------------------------------------------------------

def test_a_review_that_starts_while_they_are_taken_waits_for_them_and_they_are_taken_once(tmp_path, shooter, monkeypatch):
    async def main():
        waiting = asyncio.Event()
        real_wait = da.shots_wait

        async def noting(key):
            waiting.set()
            await real_wait(key)

        monkeypatch.setattr(da, "shots_wait", noting)
        h, studio, b, n = await two(tmp_path)
        shooter.gate = asyncio.Event()
        design = design_of(h, n)
        rv = dr.DesignReview(b)
        b.pick(n, "a")
        info = rv.start(n, "a", "v1")  # was refused with 409 shots_running
        assert info.status == "running"
        await waiting.wait()  # the review is waiting for the pass
        state = rv.screens(n, "a")
        assert state.review_running and state.shots_status == "running"
        shooter.gate.set()
        await db.drain()
        assert rv.review_state(n, "a", "v1").review.status == "done"
        assert shooter.own(design, "a", "v1") == 1
        state = rv.screens(n, "a")
        assert (state.reviewed, state.review_running, state.review_error, state.shots_status) == (True, False, "", "ok")
        await h.rt.stop()

    run(main())


def test_the_screens_say_reviewed_running_and_the_review_error(tmp_path, shooter, monkeypatch):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        before = rv.screens(n, "a")
        assert (before.reviewed, before.review_running, before.review_error) == (False, False, "")
        no_shots(h, n)
        shooter.gate = asyncio.Event()
        shooter.entered.clear()
        rv.start(n, "a", "v1")  # takes the shots itself: held
        await shooter.entered.wait()
        during = rv.screens(n, "a")
        assert during.review_running and not during.reviewed and during.shots_status == "running"
        shooter.gate.set()
        await db.drain()
        after = rv.screens(n, "a")
        assert (after.reviewed, after.review_running, after.review_error) == (True, False, "")

        async def missing(*_a):
            raise shots.ChromiumMissing("Chromium is not installed")

        no_shots(h, n)
        monkeypatch.setattr(shots, "SHOOTER", missing)
        rv.start(n, "a", "v1")
        await db.drain()
        failed = rv.screens(n, "a")
        assert not failed.review_running and "no screenshots to review: Chromium is not installed" in failed.review_error
        assert failed.reviewed is True  # the first review ended normally
        assert (failed.shots_status, failed.shots_error) == ("unavailable", "Chromium is not installed")
        await h.rt.stop()

    run(main())


# -- the message of an approval that fails ---------------------------------------------------------------------

def test_approving_without_screenshots_says_to_run_the_review_first(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        no_shots(h, n)
        rv = dr.DesignReview(b)
        with pytest.raises(dr.BadPin) as err:
            rv.approve_screen(n, "a", ScreenRequest(screen="Detail"))
        assert str(err.value) == "Detail has no screenshots yet: run the review first, or take the screenshots"
        await h.rt.stop()

    run(main())


def test_a_failed_pass_puts_its_reason_in_the_message(tmp_path, monkeypatch):
    async def missing(*_a):
        raise shots.ChromiumMissing("Chromium is not installed")

    async def main():
        h, studio, b, n = await built(tmp_path)
        monkeypatch.setattr(shots, "SHOOTER", missing)
        rv = dr.DesignReview(b)
        rv.take_shots(n, "a", "v1")
        await db.drain()
        with pytest.raises(dr.BadPin, match=r"Detail has no screenshots yet: .*take the screenshots \(Chromium is not installed\)"):
            rv.approve_screen(n, "a", ScreenRequest(screen="Detail"))
        await h.rt.stop()

    run(main())


def test_an_approved_change_that_waits_is_another_reason(tmp_path):
    from mifal.schemas import AddPinRequest

    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Make it bigger", screen="Detail"))
        with pytest.raises(dr.BadPin, match="apply or reject the approved changes for this screen first"):
            rv.approve_screen(n, "a", ScreenRequest(screen="Detail"))
        await h.rt.stop()

    run(main())


# -- every Apply ends with screenshots (d8) ------------------------------------------------------------------------

@pytest.mark.usefixtures("real_auto_review")
class TestApply:
    def test_with_the_review_off_an_apply_still_takes_its_shots(self, tmp_path, shooter):
        async def main():
            h, studio, b, n = await built(tmp_path)
            design = design_of(h, n)
            aur.write_settings(design, DesignSettings(auto_review=False))
            b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
            await db.drain()
            assert shots.has_shots(shots.read_index(design, "a", "v2")) and shooter.own(design, "a", "v2") == 1
            assert list((design / "reviews").glob("a-v2.json")) == []
            await h.rt.stop()

        run(main())

    def test_with_the_budget_used_up_an_apply_still_takes_its_shots(self, tmp_path, shooter):
        async def main():
            h, studio, b, n = await built(tmp_path)
            design = design_of(h, n)
            b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
            rec = h.rt.index.load(str(n), 1)
            rec.studio_budget_usd = 0.0001
            from mifal.runtime.runindex import save_record

            save_record(h.paths, rec)
            await db.drain()
            assert shots.has_shots(shots.read_index(design, "a", "v2")) and shooter.own(design, "a", "v2") == 1
            assert ds.read_json(design / "reviews" / "a-v2.json", []) == []
            await h.rt.stop()

        run(main())

    def test_with_the_review_on_one_review_runs_and_the_version_is_shot_once(self, tmp_path, shooter):
        async def main():
            h, studio, b, n = await built(tmp_path)
            design = design_of(h, n)
            b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
            await db.drain()
            reviews = ds.read_json(design / "reviews" / "a-v2.json", [])
            assert len(reviews) == 1 and reviews[0]["status"] == "done"
            assert shooter.own(design, "a", "v2") == 1
            await h.rt.stop()

        run(main())

    def test_with_an_approved_screen_the_retake_is_the_only_pass(self, tmp_path, shooter):
        async def main():
            h, studio, b, n = await built(tmp_path)
            design = design_of(h, n)
            rv = dr.DesignReview(b)
            _approve_all(rv, n)
            b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
            await db.drain()
            assert shooter.own(design, "a", "v2") == 1
            assert len(ds.read_json(design / "reviews" / "a-v2.json", [])) == 1
            await h.rt.stop()

        run(main())
