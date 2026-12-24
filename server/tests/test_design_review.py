"""Feature design 6/8: the UI/UX review of a demo version, findings as pins, accept / dismiss, and the finish gate."""

from __future__ import annotations

import pytest
from mifal.design_brief import parse_brief_markdown
from test_design_build import BRIEF, FakeGithub, built, design_of, no_shots, parked
from test_design_run import run

from mifal import design_build as db
from mifal import design_changes as dc
from mifal import design_flows as flows
from mifal import design_review as dr
from mifal import design_shots as shots
from mifal.runtime import design_state as ds
from mifal.runtime.runindex import save_record
from mifal.schemas import AddPinRequest, ApplyRequest, BulkDecisionRequest, DecisionRequest, PatchPinRequest, ScreenRequest
from mifal.studio import StudioBudgetExceeded, StudioClosed
from test_design_shots import _fake_shooter


#: version → the colour its fake shots are painted in (a version not listed is painted the same as the others)
COLORS: dict[str, tuple[int, int, int]] = {}


#: (version, screen slug) → a colour for that one screen (over COLORS)
SCREEN_COLORS: dict[tuple[str, str], tuple[int, int, int]] = {}


async def _painting_shooter(design, option, version, items, out):
    made = await _fake_shooter(design, option, version, items, out)
    for f in out.rglob("*.png"):
        slug = f.name.split("--")[0]
        f.write_bytes(_png(SCREEN_COLORS.get((version, slug)) or COLORS.get(version, (1, 2, 3))))
    return made


@pytest.fixture(autouse=True)
def fake_shots(monkeypatch):
    COLORS.clear()
    SCREEN_COLORS.clear()
    monkeypatch.setattr(shots, "SHOOTER", _painting_shooter)

    async def no_walk(*_args):  # no browser: the flow map holds what the static scan finds
        return []

    monkeypatch.setattr(flows, "WALKER", no_walk)


def asked(question: str) -> str:
    """The brief with one open question (the fake agents read their cues from it), answered so that it blocks nothing."""
    return BRIEF + f"\n## Open questions\n- {question}\n\n## Answers\n- {question} → Coder decides\n"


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


def _png(rgb: tuple[int, int, int]) -> bytes:
    """A 1x1 RGB PNG of that colour (the fake shooter's shots; a different colour is a changed screen)."""
    import struct
    import zlib

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"\x00" + bytes(rgb)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


async def again(b, rv, n, version="v1", rgb=(200, 10, 10)):
    """A later review round: a new version whose screens look different (a restore of `version`), reviewed. Returns it."""
    new = b.restore(n, "a", version).id
    COLORS[new] = rgb
    rv.start(n, "a", new)
    await db.drain()
    return new


def accept(rv, n, pin_id):
    return rv.decide(n, "a", "v1", pin_id, DecisionRequest(action="approve"))


def dismiss(rv, n, pin_id, reason="not needed here"):
    return rv.decide(n, "a", "v1", pin_id, DecisionRequest(action="reject", reason=reason))


def test_a_review_runs_both_reviewers_and_the_findings_become_pins(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        state = rv.review_state(n, "a", "v1")
        assert state.review is not None and state.review.status == "done" and state.review.id == "r1"
        assert [(r.agent, r.status) for r in state.review.reviewers] == [("ui", "succeeded"), ("ux", "succeeded")]
        assert state.shots.status == "ok" and len(state.shots.shots) == 15  # 3 screens x states x (360 light and dark, desktop light and dark, iphone-open light)
        assert len(state.findings) == 4
        assert {p.source for p in state.findings} == {"ui", "ux"}
        assert all(p.status == "proposed" and p.review == "r1" and p.severity for p in state.findings)
        assert {p.severity for p in state.findings} == {"should_fix", "nice_to_have"}
        # a finding with a selector outside the pin subset falls back to the page, and keeps where it was seen
        bad = next(p for p in state.findings if "bad selector" in p.text)
        assert bad.selector == "body" and bad.viewport == "desktop" and bad.screen and "desktop" not in bad.text
        assert state.review.findings == 4 and state.review.bumped == 0 and state.review.merge == "ai"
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
        # #1377: the open iPhone is listed with its shot, and a finding may name it
        assert str(root / "iphone-open-light" / "detail--default.png") in prompt
        assert "`iphone-open`" in prompt and "951 x 669" in prompt and "pointer: coarse" in prompt
        assert "`360`, `iphone-open` or `desktop`" in prompt
        assert dr.REVIEW_SCHEMA["properties"]["findings"]["items"]["properties"]["viewport"]["enum"] == ["360", "iphone-open", "desktop"]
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
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:review-fail]"))
        state = rv.review_state(n, "a", "v1")
        assert state.review.status == "failed" and "ux" in state.review.error
        assert [r.status for r in state.review.reviewers] == ["succeeded", "failed"]
        assert state.findings == []  # nothing is kept from a review that did not finish
        jobs = [j for j in h.record(n).studio_jobs if j.kind == "review"]
        assert sorted(j.status for j in jobs) == ["failed", "succeeded"]
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and any("not approved" in x for x in gate.blockers)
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
        no_shots(h, n)  # the build took them already; a version with none is what the review then tries to shoot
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
        assert rv.shots_state(n, "a", "v1").status == "ok"  # the build of a one-option round took them (#1410)
        no_shots(h, n)
        assert rv.shots_state(n, "a", "v1").status == "none"
        assert rv.take_shots(n, "a", "v1").status == "running"
        assert rv.take_shots(n, "a", "v1").status == "running"  # one at a time
        await db.drain()
        first = rv.shots_state(n, "a", "v1")
        assert first.status == "ok" and len(first.shots) == 15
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
        assert accept(rv, n, pin.id).status == "approved"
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
        assert done.status == "rejected" and done.reason == "The spacing is on purpose"
        design = design_of(h, n)
        brief = (design / "brief.md").read_text()
        assert "## Decided" in brief and "Decided: " in brief and "rejected (The spacing is on purpose): " in brief
        assert pin.text[:60] in brief
        # the version's snapshot got the same line, so this is no brief change and asks for no "Apply brief edit"
        assert "rejected (The spacing is on purpose): " in (design / "briefs" / "a-v1.md").read_text()
        assert b.state(n, "a").brief_changed is False
        assert studio.get_brief(n).approved is True
        assert len(gh.updates) == 1 and "rejected (The spacing is on purpose): " in gh.updates[0]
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
        assert dismiss(rv, n, pin.id).status == "rejected"
        assert "rejected (not needed here): " in (design_of(h, n) / "brief.md").read_text()
        await h.rt.stop()

    run(main())


def test_every_change_is_decided_on_one_list_and_a_finding_is_not_approved_by_a_patch(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        mine = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Mine"))
        assert mine.status == "approved" and mine.source == "you"  # your own request starts approved
        assert accept(rv, n, mine.id).status == "approved"  # any change is decided on the one list
        finding = rv.review_state(n, "a", "v1").findings[0]
        with pytest.raises(db.BadPin):
            b.patch_pin(n, "a", "v1", finding.id, PatchPinRequest(status="approved"))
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
        assert "rejected (not needed here): " in (design_of(h, n) / "briefs" / "a-v2.md").read_text()
        await h.rt.stop()

    run(main())


# -- the finish gate --------------------------------------------------------------------------------------------

def _approve_all(rv, n):
    from mifal.schemas import ScreenRequest

    for sc in rv.screens(n, "a").screens:
        rv.approve_screen(n, "a", ScreenRequest(screen=sc.screen))


def test_the_gate_wants_every_screen_approved_and_no_approved_change_waiting(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path, brief=asked("[fake:blocking]"))
        rv = dr.DesignReview(b)
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish is False and gate.unapproved == ["Main screen", "Detail"]
        rv.start(n, "a", "v1")
        await db.drain()
        found = rv.review_state(n, "a", "v1").findings
        blocking = [p.id for p in found if p.severity == "blocking"]
        assert len(found) == 4 and len(blocking) == 2
        accept(rv, n, blocking[0])
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish and any("not applied yet" in x for x in gate.blockers)  # accepted is not done
        dismiss(rv, n, blocking[0])
        _approve_all(rv, n)  # no fresh review is needed: the screens are approved
        gate = rv.finish_gate(n, "a")
        assert gate.can_finish is True and gate.blockers == [] and gate.unapproved == [] and gate.carried == 3
        assert rv.review_state(n, "a", "v1").gate.can_finish is True
        await h.rt.stop()

    run(main())


def test_approvals_carry_later_versions_so_no_fresh_review_is_needed(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        assert rv.review_state(n, "a", "v1").findings == []
        _approve_all(rv, n)
        assert rv.finish_gate(n, "a").can_finish is True
        b.apply(n, "a", ApplyRequest(version="v1", note="Another tweak"))
        await db.drain()
        assert rv.finish_gate(n, "a").can_finish is True  # the shots did not change: still approved, now on v2
        b.restore(n, "a", "v1")  # a restore is a new version too, compared with the approved screens
        await db.drain()
        assert rv.finish_gate(n, "a").can_finish is True
        assert {x.version for x in rv.screens(n, "a").screens} == {"v3"}
        await h.rt.stop()

    run(main())


def test_the_gate_is_closed_while_a_change_runs(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        assert any("running" in x for x in rv.finish_gate(n, "a").blockers)
        await db.drain()
        await h.rt.stop()

    run(main())


def test_a_repeated_finding_bumps_the_item_instead_of_adding_a_new_one(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        old = [p.id for p in rv.review_state(n, "a", "v1").findings]
        v2 = await again(b, rv, n)
        state = rv.review_state(n, "a", v2)
        assert state.review.id == "r2" and state.findings == []  # nothing new
        assert (state.review.findings, state.review.bumped, state.review.dropped) == (0, 2, 0)
        assert state.review.skipped_nice == 2  # after round 1 the nice-to-haves are dropped (and counted)
        items = b.list_pins(n, "a", "v1")
        assert [p.id for p in items] == old and [p.bumps for p in items] == [1, 0, 1, 0]
        await h.rt.stop()

    run(main())


# -- #500: a review that converges ----------------------------------------------------------------------------

def _review_prompts(h, n, rid_jobs: int = 2) -> str:
    jobs = [j for j in h.record(n).studio_jobs if j.kind == "review"][-rid_jobs:]
    return "\n".join((design_of(h, n) / j.prompt_file).read_text() for j in jobs)


def test_a_second_review_is_told_what_the_first_found_and_how_each_finding_was_decided(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        dismiss(rv, n, found[0].id, "The spacing is on purpose")
        rv.decide(n, "a", "v1", found[1].id, DecisionRequest(action="carry"))
        await again(b, rv, n)
        prompt = _review_prompts(h, n)
        assert "## Earlier reviews" in prompt and "## What changed since the last reviewed version" in prompt
        assert found[0].text[:60] in prompt and "→ rejected: The spacing is on purpose" in prompt
        assert "→ carried into implementation (not rejected)" in prompt and "→ undecided" in prompt
        assert "do not raise one again" in prompt and "never report a screen or state as unreachable" in prompt
        assert "data-mifal-scaffold" in prompt and "no text file changed between v1 and v2" in prompt
        # a third review still sees the undecided findings of the first one: they stay on the list
        await again(b, rv, n, "v2", rgb=(10, 200, 10))
        assert "→ undecided" in _review_prompts(h, n)
        # the first review of an option has nothing to compare with
        first = (design_of(h, n) / [j for j in h.record(n).studio_jobs if j.kind == "review"][0].prompt_file).read_text()
        assert "(none: this is the first review of this option)" in first and "first review: nothing to compare" in first
        await h.rt.stop()

    run(main())


def test_a_review_after_an_apply_gets_the_diff_of_the_versions(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        COLORS["v2"] = (9, 9, 200)  # the Apply takes v2's shots by itself (#1410): paint them before
        b.apply(n, "a", ApplyRequest(version="v1", note="Make it bigger"))
        await db.drain()
        new = design_of(h, n) / "options" / "a" / "v2" / "index.html"
        new.write_text(new.read_text() + "\n<!-- a new line in v2 -->\n")
        rv.start(n, "a", "v2")
        await db.drain()
        prompt = _review_prompts(h, n)
        assert "→ v2" in prompt and "+<!-- a new line in v2 -->" in prompt and "v1/index.html" in prompt
        await h.rt.stop()

    run(main())


def test_similarity_flags_a_finding_in_other_words_but_not_a_different_one():
    a = "The state switcher covers the header and the count badge (Main screen · 360)"
    assert dr.similarity(a, a) == 1.0
    assert dr.similarity(a, "State switcher covers the header and count badge (Main screen · desktop)") >= dr.REPEAT_THRESHOLD
    assert dr.similarity(a, "Empty state has no call to action") < dr.REPEAT_THRESHOLD
    assert dr.similarity("", a) == 0.0


@pytest.mark.parametrize("text, scaffold", [
    ("The Error state is not reached from the demo link", True),
    ("Detail · Default is unreachable", True),
    ("The #screen=detail&state=empty hash link does nothing", True),
    ("States are never reached by the demo links", True),
    ("The primary button is hard to reach with a thumb", False),
    ("The empty state has no call to action", False),
    ("The Delete button is unreachable by keyboard", False),
    ("The Save button is not reachable with a screen reader", False),
    ("No deep link to the detail screen", False),
    ("Users need a deep link to share a ticket", False),
])
def test_a_finding_about_an_unreachable_screen_or_state_is_recognised(text, scaffold):
    assert dr.is_scaffold_finding(text) is scaffold


def test_an_unreachable_state_becomes_a_warning_and_never_a_finding(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:unreachable]"))
        state = rv.review_state(n, "a", "v1")
        assert len(state.findings) == 4 and not any("reached" in p.text for p in state.findings)
        assert state.review.findings == 4 and len(state.review.warnings) == 1  # both reviewers said it: listed once
        assert "not reached from the demo link" in state.review.warnings[0] and "retake" in state.review.warnings[0]
        assert [x for x in rv.finish_gate(n, "a").blockers if "not approved" not in x] == []  # a warning never blocks
        await h.rt.stop()

    run(main())


def test_shots_that_did_not_reach_their_state_are_warnings_and_listed_for_a_retake(tmp_path, monkeypatch):
    async def unreached(design, option, version, items, out):
        made = await _fake_shooter(design, option, version, items, out)
        for s in made:
            s["reached"] = s["state"] != "Error"
        return made

    monkeypatch.setattr(shots, "SHOOTER", unreached)

    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        state = rv.review_state(n, "a", "v1")
        assert state.shots.unreached == [{"screen": "Main screen", "state": "Error"}]
        assert any("Main screen · Error" in w for w in state.review.warnings)
        assert "(not reached: ignore)" in _review_prompts(h, n)
        await h.rt.stop()

    run(main())


def test_the_499_case_the_loop_repeats_itself_and_counts_say_so(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        r1 = rv.review_state(n, "a", "v1")
        assert (r1.review.findings, r1.review.bumped, r1.review.dropped, r1.review.previous) == (4, 0, 0, None)
        v2 = await again(b, rv, n)
        r2 = rv.review_state(n, "a", v2)
        assert r2.review.id == "r2" and (r2.review.findings, r2.review.bumped, r2.review.dropped) == (0, 2, 0)
        assert r2.review.previous == "r1"
        v3 = await again(b, rv, n, v2, rgb=(10, 200, 10))
        r3 = rv.review_state(n, "a", v3)
        assert (r3.review.findings, r3.review.bumped) == (0, 2) and r3.review.previous == "r2"
        assert [p.bumps for p in b.list_pins(n, "a", "v1")] == [2, 0, 2, 0]  # the list did not grow
        gate = rv.finish_gate(n, "a")
        assert gate.carried == 4 and [x for x in gate.blockers if "not approved" not in x] == []
        await h.rt.stop()

    run(main())


def test_previous_is_the_newest_earlier_review_even_when_it_found_nothing(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        design = design_of(h, n)
        file = design / "reviews" / "a-v1.json"
        reviews = ds.read_json(file, [])
        ds.write_json(file, [*reviews, {"id": "r2", "version": "v1", "status": "done"}, {"id": "r3", "version": "v1", "status": "done"}])
        assert rv._previous_review(design, "a", "r4") == "r3"
        assert rv._previous_review(design, "a", "r1") is None
        await h.rt.stop()

    run(main())


def _found(summary: str, **kw):
    return ("ui", {"severity": "should_fix", "summary": summary, "fix": "", "screen": "Main screen", "state": "Empty",
                   "viewport": "360", "selector": "#main", **kw})


async def _merge(rv, h, b, n, found, matches=None, fail=False, in_scope=None):
    """Run the merge step on `found` with the merge job's answer fixed (`matches`), or failing."""
    record = h.record(n)
    design = design_of(h, n)

    async def job(*_a):
        if fail:
            raise db.DesignError("the merge job failed")
        return matches or {}

    rv._merge_job = job
    return await rv._add_findings(n, record, design, "a", "v1", "r9", found, in_scope=in_scope)


def test_a_finding_in_slug_form_about_an_approved_screen_is_dropped_and_one_on_no_screen_is_kept(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen"))
        found = [
            _found("About the approved screen", screen="main-screen", state="empty", theme="light"),
            _found("About a screen nobody has", screen="Nowhere", state=""),
            _found("About the other screen", screen="detail", state=""),
        ]
        counts = await _merge(rv, h, b, n, found)
        assert counts["findings"] == 2
        mine = {p.text: p for p in b.list_pins(n, "a", "v1") if p.review == "r9"}
        assert set(mine) == {"About a screen nobody has", "About the other screen"}
        assert mine["About the other screen"].screen == "Detail" and not mine["About the other screen"].screen_unknown
        assert mine["About a screen nobody has"].screen == "Nowhere" and mine["About a screen nobody has"].screen_unknown
        await h.rt.stop()

    run(main())


def test_with_shots_in_scope_a_name_written_differently_or_on_no_screen_is_kept_and_a_finding_without_a_shot_is_dropped(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path, brief=asked("[fake:no-findings]"))
        in_scope = [{"screen": "Main screen", "state": "Empty", "viewport": "360", "theme": "light"}]
        found = [
            _found("Written without spaces", screen="MainScreen", state="empty", theme="light"),
            _found("Written as the data-screen value", screen="main-screen", state="empty", theme="light"),
            _found("About a screen nobody has", screen="Nowhere", state="", viewport="360px", theme="Light"),
            _found("On a viewport no shot has", screen="Nowhere", state="", viewport="1280", theme="light"),
            _found("About a known screen out of scope", screen="Detail", state="", theme="light"),
        ]
        counts = await _merge(rv, h, b, n, found, in_scope=in_scope)
        assert counts["findings"] == 3 and counts["no_shot"] == 2
        mine = {p.text: p for p in b.list_pins(n, "a", "v1") if p.review == "r9"}
        assert mine["Written without spaces"].screen == "Main screen" and mine["Written without spaces"].state == "Empty"
        assert mine["Written as the data-screen value"].screen == "Main screen"
        assert mine["About a screen nobody has"].screen == "Nowhere" and mine["About a screen nobody has"].screen_unknown
        await h.rt.stop()

    run(main())


def test_the_merge_step_bumps_a_duplicate_drops_one_of_a_rejected_item_and_reopens_an_applied_one(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        open_item, rejected, applied = rv.review_state(n, "a", "v1").findings[:3]
        dismiss(rv, n, rejected.id, "On purpose")
        design = design_of(h, n)
        data = dc.read(design)
        next(c for c in data["a"] if c["id"] == applied.id).update(status="applied", applied_in="v1")
        dc.write(design, data)
        found = [_found("The same point in other words"), _found("Again, said differently"), _found("And once more"), _found("Brand new")]
        counts = await _merge(rv, h, b, n, found, {"n0": open_item.id, "n1": rejected.id, "n2": applied.id})
        assert (counts["findings"], counts["bumped"], counts["dropped"], counts["reopened"], counts["merge"]) == (1, 1, 1, 1, "ai")
        by_id = {p.id: p for p in b.list_pins(n, "a", "v1")}
        assert by_id[open_item.id].bumps == 1 and by_id[open_item.id].notes == ["The same point in other words"]
        assert by_id[rejected.id].status == "rejected" and by_id[rejected.id].bumps == 0  # dropped: counted, not bumped
        assert by_id[applied.id].status == "proposed" and by_id[applied.id].reason == "raised again after v1"
        assert len(by_id) == 5 and next(p for p in by_id.values() if p.text == "Brand new").review == "r9"
        await h.rt.stop()

    run(main())


def test_new_findings_that_repeat_each_other_become_one_item(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        counts = await _merge(rv, h, b, n, [_found("Badge hidden"), _found("The badge is hidden", severity="blocking")], {"n1": "n0"})
        assert (counts["findings"], counts["bumped"]) == (1, 1)
        (item,) = b.list_pins(n, "a", "v1")
        assert item.bumps == 1 and item.severity == "blocking" and item.notes == ["The badge is hidden"]
        await h.rt.stop()

    run(main())


def test_a_failed_merge_job_falls_back_to_word_overlap_and_never_blocks_the_review(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        first = rv.review_state(n, "a", "v1").findings[0]
        counts = await _merge(rv, h, b, n, [_found(first.text + " badly"), _found("Nothing alike zebra")], fail=True)
        assert (counts["findings"], counts["bumped"], counts["merge"]) == (1, 1, "fallback")
        await h.rt.stop()

    run(main())


def test_a_decision_made_while_the_merge_job_runs_survives_the_review(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        open_item, other = rv.review_state(n, "a", "v1").findings[:2]
        design = design_of(h, n)

        async def job(*_a):
            # a decision and a new item land while the job is awaited
            data = dc.read(design)
            next(c for c in data["a"] if c["id"] == other.id)["status"] = "approved"
            data["a"].append({**next(c for c in data["a"] if c["id"] == other.id), "id": "p99", "text": "Added meanwhile", "status": "approved"})
            dc.write(design, data)
            return {"n0": open_item.id}

        rv._merge_job = job
        counts = await rv._add_findings(n, h.record(n), design, "a", "v1", "r9", [_found("Same point"), _found("Brand new")])
        assert (counts["findings"], counts["bumped"]) == (1, 1)
        by_id = {p.id: p for p in b.list_pins(n, "a", "v1")}
        assert by_id[other.id].status == "approved" and by_id["p99"].text == "Added meanwhile"
        assert by_id[open_item.id].bumps == 1
        assert len({p.id for p in by_id.values()}) == len(by_id)  # no id collision with the item added meanwhile
        await h.rt.stop()

    run(main())


def test_a_merge_job_that_fails_in_a_real_review_leaves_the_review_done(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)

        async def broken(*_a):
            raise RuntimeError("no model")

        rv._merge_job = broken
        v2 = await again(b, rv, n)
        state = rv.review_state(n, "a", v2)
        assert state.review.status == "done" and state.review.merge == "fallback" and state.review.bumped == 2
        await h.rt.stop()

    run(main())


def test_deciding_many_findings_is_one_write_and_one_comment_update(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        hub = RecordingGithub()
        studio.github = hub
        ids = [p.id for p in rv.review_state(n, "a", "v1").findings]
        with pytest.raises(db.BadPin):
            rv.decide_many(n, "a", "v1", BulkDecisionRequest(action="reject", pin_ids=ids, reason=""))
        dismiss(rv, n, ids[3])  # already decided: the bulk call skips it
        before = len(hub.updates)
        req = BulkDecisionRequest(action="reject", pin_ids=[*ids, "p999", ids[0]], reason="Polish: later")
        res = rv.decide_many(n, "a", "v1", req)
        assert [p.id for p in res.decided] == ids[:3]
        assert all(p.status == "rejected" and p.reason == "Polish: later" for p in res.decided)
        assert {s["id"] for s in res.skipped} == {ids[3], "p999"}  # the decided one and the unknown one
        brief = (design_of(h, n) / "brief.md").read_text()
        assert brief.count("rejected (Polish: later): ") == 3 and brief.count("rejected (not needed here): ") == 1
        assert len(hub.updates) == before + 1 and hub.updates[-1].count("rejected (Polish: later): ") == 3
        await h.rt.stop()

    run(main())


def test_a_deferred_finding_is_carried_not_decided_and_a_dismissed_one_is_the_reverse(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        done = rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="carry"))
        assert done.status == "carried"
        dismiss(rv, n, found[1].id, "Rejected for good")
        brief = (design_of(h, n) / "brief.md").read_text()
        carry = brief.split("## Carry into implementation")[1].split("## Decided")[0]
        decided = brief.split("## Decided")[1].split("## Carry into implementation")[0]
        assert found[0].text[:60] in carry and "Decided:" not in carry and "fix: Use the spacing scale" in carry
        assert found[1].text[:60] in decided and "Rejected for good" in decided
        assert found[0].text[:60] not in decided
        assert "## Carry into implementation" in (design_of(h, n) / "briefs" / "a-v1.md").read_text()
        with pytest.raises(db.PinClosed):
            rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="approve"))
        # deferring in bulk, with an optional note
        req = BulkDecisionRequest(action="carry", pin_ids=[found[2].id, found[3].id], reason="after launch")
        res = rv.decide_many(n, "a", "v1", req)
        assert [p.status for p in res.decided] == ["carried", "carried"]
        assert "— note: after launch" in (design_of(h, n) / "brief.md").read_text()
        await h.rt.stop()

    run(main())


def test_the_brief_edit_flow_ignores_the_carry_section_too(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        rv.decide(n, "a", "v1", rv.review_state(n, "a", "v1").findings[0].id, DecisionRequest(action="carry"))
        job = b.apply(n, "a", ApplyRequest(version="v1", note="x"))
        assert "Brief changes" not in (design_of(h, n) / job.prompt_file).read_text()
        await db.drain()
        assert "## Carry into implementation" in (design_of(h, n) / "briefs" / "a-v2.md").read_text()
        assert b.state(n, "a").brief_changed is False
        await h.rt.stop()

    run(main())


# -- a required state without a screenshot blocks Finish (#530) ----------------------------------------------------


def _unreached_error(monkeypatch):
    async def unreached(design, option, version, items, out):
        made = await _fake_shooter(design, option, version, items, out)
        for s in made:
            s["reached"] = s["state"] != "Error"
            s["why"] = "" if s["reached"] else "url http://demo.invalid/index.html#screen=main-screen&state=error; found screen=[main-screen] state=[empty]"
        return made

    monkeypatch.setattr(shots, "SHOOTER", unreached)


def test_a_state_no_shot_reached_blocks_finish_names_it_and_a_retake_after_a_fix_passes(tmp_path, monkeypatch):
    _unreached_error(monkeypatch)

    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        gate = rv.finish_gate(n, "a")
        assert not gate.can_finish
        assert any("1 state has no screenshot: Main screen · Error" in x for x in gate.blockers)
        assert [(m.screen, m.state) for m in gate.missing_shots] == [("Main screen", "Error")]
        assert "found screen=[main-screen]" in gate.missing_shots[0].why
        assert any("found screen=[main-screen]" in w for w in rv.review_state(n, "a", "v1").review.warnings)
        monkeypatch.setattr(shots, "SHOOTER", _fake_shooter)  # the build was fixed
        rv.take_shots(n, "a", "v1")  # Retake
        await db.drain()
        gate = rv.finish_gate(n, "a")
        assert not gate.missing_shots and not any("no screenshot" in x for x in gate.blockers)
        await h.rt.stop()

    run(main())


def test_a_brief_over_the_cap_gets_one_blocker_not_one_per_state(tmp_path, monkeypatch):
    monkeypatch.setattr(shots, "MAX_ITEMS", 5)
    brief = parse_brief_markdown(
        "# T\n<!-- has-ui: true -->\n\n## Screens\n- **Main screen**: x\n" + "".join(f"  - st{k}\n" for k in range(8))
    )

    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        monkeypatch.setattr(rv, "_brief_for", lambda design, option, version: brief)
        rv.take_shots(n, "a", "v1")
        await db.drain()
        gate = rv.finish_gate(n, "a")
        assert [x for x in gate.blockers if "studio shoots at most 5" in x] == [
            "the brief has 8 states and the studio shoots at most 5: split the design or override the rest"
        ]
        assert not any("no screenshot" in x for x in gate.blockers)
        assert len(rv.missing_shots(design_of(h, n), "a", "v1")) <= 5
        for k in range(5, 8):
            rv.set_shot_override(n, "a", "Main screen", f"st{k}", "not needed")
        gate = rv.finish_gate(n, "a")
        assert not any("studio shoots at most" in x for x in gate.blockers)
        await h.rt.stop()

    run(main())


def test_an_override_with_a_reason_lets_the_gate_pass_and_can_be_taken_back(tmp_path, monkeypatch):
    _unreached_error(monkeypatch)

    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        with pytest.raises(dr.BadPin):
            rv.set_shot_override(n, "a", "Main screen", "Error", "  ")
        with pytest.raises(dr.BadPin):
            rv.set_shot_override(n, "a", "Main screen", "Nope", "not needed")
        gate = rv.set_shot_override(n, "a", "Main screen", "Error", "not needed")
        assert not gate.missing_shots and gate.overrides == {"Main screen · Error": "not needed"}
        assert rv.clear_shot_override(n, "a", "Main screen", "Error").overrides == {}
        await h.rt.stop()

    run(main())



# -- undo a decision (#662) ---------------------------------------------------------------------------------------


def test_reopen_puts_a_carried_or_rejected_finding_back_and_takes_its_line_out_of_every_brief(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        hub = RecordingGithub()
        studio.github = hub
        found = rv.review_state(n, "a", "v1").findings
        rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="carry", reason="later"))
        dismiss(rv, n, found[1].id, "On purpose")
        design = design_of(h, n)
        assert found[0].text[:60] in (design / "brief.md").read_text()
        before = len(hub.updates)
        pin = rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="reopen"))
        assert pin.status == "proposed" and pin.reason == ""
        pin = rv.decide(n, "a", "v1", found[1].id, DecisionRequest(action="reopen"))
        assert pin.status == "proposed" and pin.reason == ""
        for path in [design / "brief.md", *sorted((design / "briefs").glob("*.md"))]:
            text = path.read_text()
            assert found[0].text[:60] not in text and found[1].text[:60] not in text, path
        assert len(hub.updates) == before + 2 and found[0].text[:60] not in hub.updates[-1]
        assert b.state(n, "a").brief_changed is False
        assert rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="approve")).status == "approved"
        await h.rt.stop()

    run(main())


def test_reopen_in_bulk_skips_what_cannot_be_reopened_and_survives_a_comment_failure(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)

        class Failing(RecordingGithub):
            def update_comment(self, comment_id, body):
                raise RuntimeError("github is down")

        studio.github = Failing()
        found = rv.review_state(n, "a", "v1").findings
        ids = [p.id for p in found[:3]]
        rv.decide_many(n, "a", "v1", BulkDecisionRequest(action="carry", pin_ids=ids[:2]))
        res = rv.decide_many(n, "a", "v1", BulkDecisionRequest(action="reopen", pin_ids=ids))
        assert [p.id for p in res.decided] == ids[:2] and [s["id"] for s in res.skipped] == [ids[2]]
        assert all(p.status == "proposed" for p in res.decided)
        assert found[0].text[:60] not in (design_of(h, n) / "brief.md").read_text()
        data = dc.read(design_of(h, n))
        for p in data["a"]:
            if p["id"] == ids[2]:
                p["status"] = "applied"
        dc.write(design_of(h, n), data)
        with pytest.raises(db.PinClosed):
            rv.decide(n, "a", "v1", ids[2], DecisionRequest(action="reopen"))
        await h.rt.stop()

    run(main())


def test_reopen_is_refused_when_the_design_is_closed(tmp_path):
    async def main():
        h, studio, b, rv, n = await reviewed(tmp_path)
        found = rv.review_state(n, "a", "v1").findings
        rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="carry"))
        rec = h.rt.index.load(str(n), 1)
        rec.status = "cancelled"
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(StudioClosed):
            rv.decide(n, "a", "v1", found[0].id, DecisionRequest(action="reopen"))
        await h.rt.stop()

    run(main())


def test_approving_a_screen_is_refused_while_an_approved_change_for_it_waits(tmp_path):
    from mifal.schemas import AddPinRequest, ScreenRequest

    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Wider", screen="Main screen"))
        with pytest.raises(dr.BadPin, match="apply or reject the approved changes"):
            rv.approve_screen(n, "a", ScreenRequest(screen="Main screen"))
        await h.rt.stop()

    run(main())
