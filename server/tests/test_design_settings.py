"""#948: the design's settings, the automatic review after an Apply, and the per-screen review badge."""

from __future__ import annotations

import pytest
from test_design_build import built, design_of
from test_design_review import fake_shots  # noqa: F401 - autouse: no browser
from test_design_run import run

from mifal import design_auto_review as aur
from mifal import design_build as db
from mifal import design_changes as dc
from mifal import design_review as dr
from mifal.runtime import design_state as ds
from mifal.runtime.runindex import save_record
from mifal.schemas import ApplyRequest, DesignSettings

pytestmark = pytest.mark.usefixtures("real_auto_review")


def _reviews(h, n, version):
    return ds.read_json(design_of(h, n) / "reviews" / f"a-{version}.json", [])


def test_the_default_is_on_and_a_change_is_stored_per_design(tmp_path):
    async def main():
        h, _studio, _b, n = await built(tmp_path)
        design = design_of(h, n)
        assert aur.read_settings(design) == DesignSettings(auto_review=True)
        aur.write_settings(design, DesignSettings(auto_review=False))
        assert aur.read_settings(design).auto_review is False
        assert (design / ds.SETTINGS_JSON).is_file()
        await h.rt.stop()

    run(main())


def test_an_apply_reviews_its_new_version_but_a_build_and_a_restore_do_not(tmp_path):
    async def main():
        h, _studio, b, n = await built(tmp_path)
        assert _reviews(h, n, "v1") == []  # the build
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
        await db.drain()
        v2 = _reviews(h, n, "v2")
        assert len(v2) == 1 and v2[0]["status"] == "done" and v2[0]["version"] == "v2"
        assert dr.DesignReview(b).review_state(n, "a", "v2").auto is True
        restored = b.restore(n, "a", "v1").id
        await db.drain()
        assert _reviews(h, n, restored) == []
        await h.rt.stop()

    run(main())


def test_with_the_setting_off_an_apply_starts_no_review(tmp_path):
    async def main():
        h, _studio, b, n = await built(tmp_path)
        aur.write_settings(design_of(h, n), DesignSettings(auto_review=False))
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
        await db.drain()
        assert _reviews(h, n, "v2") == []
        assert dr.DesignReview(b).review_state(n, "a", "v2").auto is False
        await h.rt.stop()

    run(main())


def test_a_budget_that_ran_out_skips_the_review_and_the_apply_still_lands(tmp_path):
    async def main():
        h, _studio, b, n = await built(tmp_path)
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
        rec = h.rt.index.load(str(n), 1)
        rec.studio_budget_usd = 0.0001
        save_record(h.paths, rec)
        await db.drain()
        assert [v.id for v in b.state(n, "a").versions] == ["v1", "v2"]
        assert _reviews(h, n, "v2") == []
        await h.rt.stop()

    run(main())


def test_the_badge_says_reviewed_clean_or_changed_since_the_last_review(tmp_path):
    async def main():
        h, _studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        rv.start(n, "a", "v1")
        await db.drain()
        screens = rv.screens(n, "a").screens
        assert screens and {s.review for s in screens} <= {"reviewed", "clean"}
        assert all(s.reviewed_in == "v1" for s in screens)
        first = screens[0].screen
        data = dc.read(design_of(h, n))
        data.setdefault("a", []).append({
            "id": "p99", "selector": "body", "text": "tweak", "status": "applied", "source": "user", "screen": first, "applied_in": "v2",
        })
        dc.write(design_of(h, n), data)
        again = {s.screen: s.review for s in rv.screens(n, "a").screens}
        assert again[first] == "changed"
        await h.rt.stop()

    run(main())


def test_a_screen_nobody_reviewed_has_no_badge(tmp_path):
    async def main():
        h, _studio, b, n = await built(tmp_path)
        screens = dr.DesignReview(b).screens(n, "a").screens
        assert screens and all(s.review is None and s.reviewed_in == "" for s in screens)
        await h.rt.stop()

    run(main())


def test_the_settings_routes_read_and_change_the_flag(tmp_path, project, web_dist):
    from api_helpers import R, StubRuntime, app_client, ctx_of, step, stub_factory, write_run

    from mifal.runtime.paths import RuntimePaths
    from mifal.schemas import StepReview

    stub: list[StubRuntime] = []
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as api:
        waiting = step(2, "n_studio", "Design studio", "studio", "waiting", review=StepReview(kind="studio"))
        write_run(project, ctx_of(api).engine, "5", 1, status="waiting", steps=[step(1, "n_start", "Start", "start"), waiting])
        ds.ensure_design_dirs(RuntimePaths(project).design_dir("5", 1))
        url = f"{R}/issues/5/design/settings"
        assert api.get(url).json() == {"auto_review": True}
        assert api.put(url, json={"auto_review": False}).json() == {"auto_review": False}
        assert api.get(url).json() == {"auto_review": False}
        assert api.put(url, json={}).json() == {"auto_review": False}  # nothing to change
        assert api.put(f"{R}/issues/9/design/settings", json={"auto_review": True}).status_code == 404
