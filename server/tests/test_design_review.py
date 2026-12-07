"""Feature design 6/8: the UI/UX review of a demo version, findings as pins, accept / dismiss, and the finish gate."""

from __future__ import annotations

import pytest
from test_design_build import BRIEF, FakeGithub, built, design_of, parked
from test_design_run import run

from mifal import design_build as db
from mifal import design_review as dr
from mifal import design_shots as shots
from mifal.runtime import design_state as ds
from mifal.runtime.runindex import save_record
from mifal.schemas import AddPinRequest, ApplyRequest, DecisionRequest, PatchPinRequest
from mifal.studio import StudioBudgetExceeded
from test_design_shots import _fake_shooter


@pytest.fixture(autouse=True)
def fake_shots(monkeypatch):
    monkeypatch.setattr(shots, "SHOOTER", _fake_shooter)


class RecordingGithub(FakeGithub):
    def __init__(self) -> None:
        self.updates: list[str] = []

    def update_comment(self, comment_id: int, body: str) -> None:
        self.updates.append(body)


async def reviewed(tmp_path, **kw):
    h, studio, b, n = await built(tmp_path, **kw)
    rv = dr.DesignReview(b)
    rv.start(n, "a", "v1")
    await db.drain()
    return h, studio, b, rv, n


def accept(rv, n, pin_id):
    return rv.decide(n, "a", "v1", pin_id, DecisionRequest(action="accept"))


def dismiss(rv, n, pin_id, reason="not needed here"):
    return rv.decide(n, "a", "v1", pin_id, DecisionRequest(action="dismiss", reason=reason))


def test_a_review_runs_both_reviewers_and_the_findings_become_pins(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        state = rv.review_state(n, "a", "v1")
        assert state.review is not None and state.review.status == "done" and state.review.id == "r1"
        assert [(r.agent, r.status) for r in state.review.reviewers] == [("ui", "succeeded"), ("ux", "succeeded")]
        assert state.shots.status == "ok" and len(state.shots.shots) == 12  # three screens x states x 2 x 2: 2 + 1 states
        assert len(state.findings) == 4
        assert {p.source for p in state.findings} == {"ui", "ux"}
        assert all(p.status == "proposed" and p.review == "r1" and p.severity for p in state.findings)
        assert {p.severity for p in state.findings} == {"should_fix", "nice_to_have"}
        # a finding with a selector outside the pin subset falls back to the page, and keeps where it was seen in its text
        bad = next(p for p in state.findings if "bad selector" in p.text)
        assert bad.selector == "body" and "desktop" in bad.text
        good = next(p for p in state.findings if "spacing" in p.text and p.source == "ui")
        assert good.selector == "#main" and good.fix
        jobs = [j for j in h.record(n).studio_jobs if j.kind == "review"]
        assert len(jobs) == 2 and all(j.status == "succeeded" and j.option == "a" and j.version == "v1" for j in jobs)
        assert studio.state(n).spent_usd == sum(j.cost_usd for j in h.record(n).studio_jobs)
        # the pins list (the frame and the pins panel) has them too
        assert len(b.list_pins(n, "a", "v1")) == 4
        await h.rt.stop()

    run(main())


def test_the_reviewers_get_the_screenshots_the_brief_and_no_browser(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        job = next(j for j in h.record(n).studio_jobs if j.kind == "review")
        prompt = (design_of(h, n) / job.prompt_file).read_text()
        assert dr.REVIEW_HEADER in prompt and "There is no browser here" in prompt
        root = design_of(h, n) / "shots" / "a" / "v1"
        assert str(root / "360-dark" / "main-screen--empty.png") in prompt
        assert str(root / "desktop-light" / "detail--default.png") in prompt
        assert "## Brief" in prompt and "Main screen" in prompt and "`Decided:`" in prompt
        await h.rt.stop()

    run(main())


def test_reviewing_is_for_the_latest_version_one_at_a_time_and_not_during_an_apply(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        with pytest.raises(db.NotFound):
            rv.start(n, "a", "v9")
        rv.start(n, "a", "v1")
        with pytest.raises(dr.ReviewRunning):
            rv.start(n, "a", "v1")
        assert rv.review_state(n, "a", "v1").review.status == "running"
        assert not rv.finish_gate(n, "a").can_finish
        await db.drain()
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
        with pytest.raises(db.OptionBusy):
            rv.start(n, "a", "v1")
        await db.drain()
        with pytest.raises(db.NotLatest):
            rv.start(n, "a", "v1")
        rv.start(n, "a", "v2")
        await db.drain()
        assert rv.review_state(n, "a", "v2").review.id == "r2"  # ids run on through the option
        await h.rt.stop()

    run(main())


def test_the_review_is_refused_at_the_budget_cap(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rec = h.rt.index.load(str(n), 1)
        rec.studio_budget_usd = 0.0001
        save_record(h.paths, rec)
        with pytest.raises(StudioBudgetExceeded):
            dr.DesignReview(b).start(n, "a", "v1")
        assert not (design_of(h, n) / "reviews" / "a-v1.json").exists()
        await h.rt.stop()

    run(main())


def test_a_failed_reviewer_fails_the_review_and_a_retry_is_allowed(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:review-fail]\n")
        state = rv.review_state(n, "a", "v1")
        assert state.review.status == "failed" and "ux" in state.review.error
        assert [r.status for r in state.review.reviewers] == ["succeeded", "failed"]
        assert state.findings == []  # nothing is kept from a review that did not finish
        jobs = [j for j in h.record(n).studio_jobs if j.kind == "review"]
        assert sorted(j.status for j in jobs) == ["failed", "succeeded"]
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and any("did not finish" in x for x in gate.blockers)
        rv.start(n, "a", "v1")
        await db.drain()
        assert rv.review_state(n, "a", "v1").review.id == "r2"
        await h.rt.stop()

    run(main())


def test_without_chromium_the_review_fails_with_the_hint_and_costs_nothing(tmp_path, monkeypatch):
    async def missing(*_a):
        raise shots.ChromiumMissing(f"Chromium is not installed ({shots.INSTALL_HINT})")

    async def main():
        h, studio, b, n = await built(tmp_path)
        monkeypatch.setattr(shots, "SHOOTER", missing)
        rv = dr.DesignReview(b)
        rv.start(n, "a", "v1")
        await db.drain()
        review = rv.review_state(n, "a", "v1").review
        assert review.status == "failed" and "playwright install chromium" in review.error
        assert [j.kind for j in h.record(n).studio_jobs] == ["build"]
        await h.rt.stop()

    run(main())


def test_a_review_that_was_running_when_mifal_stopped_is_failed(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        ds.write_json(design / "reviews" / "a-v1.json", [{"id": "r1", "version": "v1", "status": "running", "started_at": "x"}])
        rv = dr.DesignReview(b)
        review = rv.review_state(n, "a", "v1").review
        assert review.status == "failed" and "interrupted" in review.error
        await h.rt.stop()

    run(main())


def test_taking_the_shots_on_demand_and_retaking(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        assert rv.shots_state(n, "a", "v1").status == "none"
        assert rv.take_shots(n, "a", "v1").status == "running"
        assert rv.take_shots(n, "a", "v1").status == "running"  # one at a time
        await db.drain()
        first = rv.shots_state(n, "a", "v1")
        assert first.status == "ok" and len(first.shots) == 12
        rv.take_shots(n, "a", "v1")
        await db.drain()
        assert rv.shots_state(n, "a", "v1").made_at >= first.made_at
        await h.rt.stop()

    run(main())


# -- accept and dismiss -----------------------------------------------------------------------------------------

def test_accepting_makes_the_finding_part_of_the_next_change_request(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        findings = rv.review_state(n, "a", "v1").findings
        pin = next(p for p in findings if p.source == "ui" and p.selector == "#main")
        assert accept(rv, n, pin.id).status == "open"
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        prompt = (design_of(h, n) / job.prompt_file).read_text()
        assert f"id: {pin.id}" in prompt and "suggested fix" in prompt and "Use the spacing scale" in prompt
        await db.drain()
        applied = next(p for p in b.list_pins(n, "a", "v1") if p.id == pin.id)
        assert applied.status == "applied"  # the existing apply flow closes it
        await h.rt.stop()

    run(main())


def test_dismissing_needs_a_one_line_reason_and_writes_it_into_the_brief(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        gh = RecordingGithub()
        studio.github = gh
        pin = rv.review_state(n, "a", "v1").findings[0]
        for reason in ("", "   ", "two\nlines"):
            with pytest.raises(db.BadPin):
                dismiss(rv, n, pin.id, reason)
        assert b.list_pins(n, "a", "v1")[0].status == "proposed"
        done = dismiss(rv, n, pin.id, "The spacing is on purpose")
        assert done.status == "dismissed" and done.reason == "The spacing is on purpose"
        design = design_of(h, n)
        brief = (design / "brief.md").read_text()
        assert "## Decided" in brief and "Decided: " in brief and "dismissed: The spacing is on purpose" in brief
        assert pin.text.split(" (")[0] in brief
        # the version's snapshot got the same line, so this is no brief change and asks for no "Apply brief edit"
        assert "dismissed: The spacing is on purpose" in (design / "briefs" / "a-v1.md").read_text()
        assert b.state(n, "a").brief_changed is False
        assert studio.get_brief(n).approved is True
        assert len(gh.updates) == 1 and "dismissed: The spacing is on purpose" in gh.updates[0]
        with pytest.raises(db.PinClosed):
            dismiss(rv, n, pin.id)
        with pytest.raises(db.PinClosed):
            b.patch_pin(n, "a", "v1", pin.id, PatchPinRequest(text="x"))
        await h.rt.stop()

    run(main())


def test_a_failing_comment_update_never_fails_the_dismissal(tmp_path):
    class Broken(FakeGithub):
        def update_comment(self, comment_id: int, body: str) -> None:
            raise RuntimeError("github is down")

    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        studio.github = Broken()
        pin = rv.review_state(n, "a", "v1").findings[0]
        assert dismiss(rv, n, pin.id).status == "dismissed"
        assert "dismissed: not needed here" in (design_of(h, n) / "brief.md").read_text()
        await h.rt.stop()

    run(main())


def test_only_findings_are_decided_and_a_finding_is_not_resolved_by_hand(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        mine = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Mine"))
        with pytest.raises(db.BadPin):
            accept(rv, n, mine.id)
        finding = rv.review_state(n, "a", "v1").findings[0]
        with pytest.raises(db.BadPin):
            b.patch_pin(n, "a", "v1", finding.id, PatchPinRequest(status="resolved"))
        with pytest.raises(db.NotFound):
            accept(rv, n, "p999")
        await h.rt.stop()

    run(main())


def test_the_brief_edit_flow_ignores_the_decided_section(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        dismiss(rv, n, rv.review_state(n, "a", "v1").findings[0].id)
        job = b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        assert "Brief changes" not in (design_of(h, n) / job.prompt_file).read_text()
        await db.drain()
        assert "dismissed: not needed here" in (design_of(h, n) / "briefs" / "a-v2.md").read_text()
        await h.rt.stop()

    run(main())


# -- the finish gate --------------------------------------------------------------------------------------------

def test_the_gate_waits_for_a_review_then_for_every_finding(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish is False and gate.review_version is None and gate.blockers == ["No review yet: press Review."]
        rv.start(n, "a", "v1")
        await db.drain()
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and gate.review_version == "v1" and "4 findings not decided yet" in gate.blockers[0]
        ids = [p.id for p in rv.review_state(n, "a", "v1").findings]
        accept(rv, n, ids[0])
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and any("not applied yet" in x for x in gate.blockers)  # accepted is not done
        dismiss(rv, n, ids[0])
        for i in ids[1:3]:
            dismiss(rv, n, i)
        assert not rv.finish_gate(n, "a").can_finish  # one is left
        dismiss(rv, n, ids[3])
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish is True and gate.blockers == [] and gate.review_version == "v1"
        assert rv.review_state(n, "a", "v1").gate.can_finish is True
        await h.rt.stop()

    run(main())


def test_a_later_change_makes_the_review_stale(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:no-findings]\n")
        assert rv.review_state(n, "a", "v1").findings == []
        assert rv.finish_gate(n, "a").can_finish is True  # a clean review needs no decisions
        b.apply(n, "a", ApplyRequest(version="v1", note="Another tweak"))
        await db.drain()
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish is False and gate.blockers == ["The demo changed after the last review: review it again."]
        b.restore(n, "a", "v1")  # a restore is a new version too
        assert not rv.finish_gate(n, "a").can_finish
        rv.start(n, "a", "v3")
        await db.drain()
        assert rv.finish_gate(n, "a").can_finish is True
        await h.rt.stop()

    run(main())


def test_the_gate_is_closed_while_a_change_runs(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:no-findings]\n")
        b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        assert any("running" in x for x in rv.finish_gate(n, "a").blockers)
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_new_review_replaces_the_undecided_findings_of_the_old_one(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        old = [p.id for p in rv.review_state(n, "a", "v1").findings]
        rv.start(n, "a", "v1")
        await db.drain()
        state = rv.review_state(n, "a", "v1")
        assert state.review.id == "r2" and len(state.findings) == 4 and not set(old) & {p.id for p in state.findings}
        assert {p.status for p in b.list_pins(n, "a", "v1") if p.id in old} == {"lost"}
        assert "4 findings not decided yet" in rv.finish_gate(n, "a").blockers[0]
        await h.rt.stop()

    run(main())
