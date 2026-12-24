"""#606 Spec review: the pure rules (requirement list, built shots, enforcement), the seed refresh, and the node through
the engine with fake agents."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from engine_stubs import Harness, ScriptedChecks
from test_phase6_runtime import PAD, run, steps

from mifal.design_spec import apply_requirements
from mifal.initialize import OLD_AGENT_SEED_HASHES, refresh_seed_agents, seed_repo
from mifal.runtime import spec_review, spec_shots
from mifal.runtime.paths import VERDICT_JSON
from mifal.runtime.roles import render_verdict_md
from mifal.schemas import Finding, Requirement, SpecRow, VerdictOutput

REF = "7-settings"


def reqs(*items: tuple[str, str]) -> list[Requirement]:
    return [Requirement(id=i, text=f"Requirement {i}", kind="state", verify=v) for i, v in items]  # type: ignore[arg-type]


def body_of(*items: tuple[str, str], design: bool = False) -> str:
    head = f"<!-- mifal:design {REF} -->\n" if design else ""
    return head + apply_requirements("## Goal\n\nBuild it.\n", reqs(*items))


def verdict(*rows: SpecRow, findings: list[Finding] | None = None) -> VerdictOutput:
    return VerdictOutput(verdict="approve", summary="Checked the spec against the change.", spec=list(rows), findings=findings or [])


def met(rid: str) -> SpecRow:
    return SpecRow(requirement=rid, verdict="met", evidence=["a.py:1"], why="done")


def write_shots(run_dir: Path, *items: tuple[str, str, str]) -> None:
    """items: (requirement, screen, state) at 360 light."""
    root = run_dir / spec_review.SHOTS_DIR
    shots = []
    for rid, screen, state in items:
        f = f"{screen}--{state}/360-light.png"
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes(b"png")
        shots.append({"requirement": rid, "screen": screen, "state": state, "viewport": "360", "theme": "light", "file": f})
    (root / "index.json").write_text(json.dumps({"shots": shots}))


# ---- pure ------------------------------------------------------------------------------------------------------------


def test_requirements_are_read_from_the_ticket_body() -> None:
    body = body_of(("R1", "screenshot"), ("R2", "e2e"))
    assert [(r.id, r.verify) for r in spec_review.parse_requirements(body)] == [("R1", "screenshot"), ("R2", "e2e")]
    assert spec_review.spec_items(body) == [("R1", "Requirement R1"), ("R2", "Requirement R2")]
    assert spec_review.parse_requirements("## Goal\n\nNothing.") == []


def test_a_ticket_without_requirements_falls_back_to_its_acceptance_bullets() -> None:
    body = "## Goal\n\nx\n\n## Acceptance criteria\n\n- [ ] First thing works\n- Second thing works\n\n## Notes\n\n- not a criterion\n"
    assert spec_review.acceptance_bullets(body) == ["First thing works", "Second thing works"]
    assert spec_review.spec_items(body) == [("1", "First thing works"), ("2", "Second thing works")]
    # with `## Requirements` the criteria are covered by it: the pointer line is not a bullet of its own
    assert [k for k, _ in spec_review.spec_items(body_of(("R1", "e2e")))] == ["R1"]
    assert spec_review.acceptance_bullets(body_of(("R1", "e2e"))) == []


def test_built_shots_come_from_the_index_and_ignore_missing_files(tmp_path: Path) -> None:
    assert spec_review.built_shots(tmp_path) == []
    write_shots(tmp_path, ("R1", "inbox", "empty"))
    index = tmp_path / "spec-shots" / "index.json"
    data = json.loads(index.read_text())
    data["shots"].append({"requirement": "R2", "screen": "inbox", "state": "gone", "viewport": "360", "theme": "light", "file": "inbox--gone/360-light.png"})
    data["shots"].append({"requirement": "R3", "file": "../../outside.png"})
    index.write_text(json.dumps(data))
    got = spec_review.built_shots(tmp_path)
    assert [s["requirements"] for s in got] == [["R1"]] and got[0]["path"].is_file()


def test_pairs_are_capped_at_forty_images_and_light_comes_first() -> None:
    design = [{"screen": f"S{i}", "state": "", "viewport": v, "theme": t, "path": Path(f"/d/{i}-{v}-{t}.png")}
              for i in range(12) for v in ("360", "desktop") for t in ("light", "dark")]
    built = [{**d, "path": Path(str(d["path"]).replace("/d/", "/b/"))} for d in design]
    pairs = spec_review.pair_shots(design, built)
    images = sum((p["design"] is not None) + (p["built"] is not None) for p in pairs)
    assert images == 40 and len(pairs) == 20
    assert all(p["theme"] == "light" for p in pairs[:20]) and all(p["theme"] == "light" for p in pairs)  # 24 light pairs fit first


def test_screens_with_colons_in_their_names_pair_a_design_and_a_built_shot_each() -> None:
    from mifal.runtime import layout_spec

    names = [("Challenge card", "Closed: worked / did not work"), ("Settings: Challenger section", "on"),
             ("Settings: Challenger section", "off"), ("Challenge detail", "applied: expected effect, deadline")]
    body = "## Screens and states\n\n" + "\n".join(
        f"- {s} · {st}: [360](docs/design/x/screenshots/360-light/{i}.png)" for i, (s, st) in enumerate(names)) + "\n"
    owned = layout_spec.owned_screens(body)
    shots = lambda kind: [{"screen": o["screen"], "state": o["state"], "viewport": "360", "theme": "light", "path": Path(f"/{kind}/{i}.png")}
                          for i, o in enumerate(owned)]
    pairs = spec_review.pair_shots(shots("d"), shots("b"))
    assert len(pairs) == 4 and all(p["design"] is not None and p["built"] is not None for p in pairs)


def test_pair_shots_report_gives_four_paired_rows_for_the_four_colon_lines_of_1201_and_1202() -> None:
    from mifal.runtime import layout_spec

    links = "[360](docs/design/x/screenshots/360-light/a.png)"
    body = "## Screens and states\n\n" + "\n".join([
        f"- Challenge card · Closed: worked / did not work / dismissed / not proven: {links}",
        f"- Settings: Challenger section · on: {links}",
        f"- Settings: Challenger section · off: {links}",
        f"- Challenge detail · applied: expected effect, deadline, standing, end result: {links}",
    ]) + "\n"
    owned = layout_spec.owned_screens(body)
    assert len(owned) == 4
    shots = lambda kind: [{"screen": o["screen"], "state": o["state"], "viewport": "360", "theme": "light", "path": Path(f"/{kind}/{i}.png")}
                          for i, o in enumerate(owned)]
    rows, omitted = spec_review.pair_shots_report(shots("d"), shots("b"), owned=owned)
    assert omitted == [] and len(rows) == 4
    assert all(r["design"] is not None and r["built"] is not None for r in rows)


def test_a_design_shot_of_the_open_iphone_without_a_built_one_is_no_row() -> None:
    """#1377: old designs and the repo's own screenshot tests have no `iphone-open` shot: it is not a missing screen."""
    def shot(kind: str, viewport: str) -> dict:
        return {"screen": "Main", "state": "", "viewport": viewport, "theme": "light", "path": Path(f"/{kind}/{viewport}.png")}

    rows, omitted = spec_review.pair_shots_report([shot("d", "360"), shot("d", "iphone-open")], [shot("b", "360")])
    assert omitted == [] and [(r["viewport"], r["built"] is not None) for r in rows] == [("360", True)]
    rows, _ = spec_review.pair_shots_report([shot("d", "iphone-open")], [shot("b", "iphone-open")])
    assert [(r["viewport"], r["design"] is not None and r["built"] is not None) for r in rows] == [("iphone-open", True)]


def test_enforce_adds_a_missing_row_and_a_blocking_finding_for_a_requirement_without_a_verdict() -> None:
    body = body_of(("R1", "e2e"), ("R2", "e2e"))
    out = spec_review.enforce(verdict(met("R1")), body, [], "")
    assert [(r.requirement, r.verdict) for r in out.spec] == [("R1", "met"), ("R2", "missing")]
    assert [(f.severity, f.summary.startswith("[R2]")) for f in out.findings] == [("blocking", True)]


def test_enforce_marks_a_screenshot_requirement_without_a_built_shot_missing_unless_the_plan_stubs_it() -> None:
    body = body_of(("R1", "screenshot"), ("R2", "screenshot"), ("R3", "unit"))
    shots = [{"requirements": ["R1"], "screen": "a", "state": "", "viewport": "360", "theme": "light", "path": Path("/x.png")}]
    ran = {"state": "ran", "reason": "", "specs": ["web/e2e/a.spec.ts"]}
    out = spec_review.enforce(verdict(met("R1"), met("R2"), met("R3")), body, shots, "", ran)
    assert [r.verdict for r in out.spec] == ["met", "missing", "met"]
    assert "No built screenshot" in out.spec[1].why
    assert [f.severity for f in out.findings] == ["blocking"] and out.findings[0].summary.startswith("[R2]")
    stub = spec_review.enforce(verdict(met("R1"), met("R2"), met("R3")), body, shots, "## Plan\n\nStub: R2 (the screen is built in #9)\n", ran)
    assert [r.verdict for r in stub.spec] == ["met", "met", "met"] and stub.findings == []


def test_enforce_marks_a_screenshot_requirement_cant_verify_when_the_tests_did_not_run() -> None:
    body = body_of(("R1", "screenshot"), ("R2", "e2e"))
    for state in (None, {"state": "not_run", "reason": "no_chromium", "specs": []}):
        out = spec_review.enforce(verdict(met("R1"), met("R2")), body, [], "", state)
        assert [r.verdict for r in out.spec] == ["cant_verify", "met"]
        assert "did not run" in out.spec[0].why and "evidence needed" in out.spec[0].why
        assert [f.severity for f in out.findings] == ["should_fix"] and all(spec_review.exempt_finding(f) for f in out.findings)
    assert "Chromium is missing" in out.spec[0].why
    # the reviewer's own blocking finding about the missing shot is the same finding: should-fix and exempt
    own = Finding(severity="blocking", summary="[R1] No built screenshot")
    v = verdict(SpecRow(requirement="R1", verdict="missing", why="none"), met("R2"), findings=[own])
    got = spec_review.enforce(v, body, [], "", None)
    assert [f.severity for f in got.findings] == ["should_fix"] and spec_review.exempt_finding(got.findings[0])


def test_a_declared_stub_is_never_missing_or_partial_whatever_the_reviewer_wrote() -> None:
    body = body_of(("R63", "screenshot"), ("R76", "e2e"), ("R1", "e2e"))
    own = Finding(severity="blocking", summary="[R63] Not there")
    v = verdict(
        SpecRow(requirement="R63", verdict="missing", why="gone"), SpecRow(requirement="R76", verdict="partial", why="half"),
        met("R1"), findings=[own],
    )
    ran = {"state": "ran", "reason": "", "specs": []}
    out = spec_review.enforce(v, body, [], "Stub: R63 (waits for #950)\nStub: R76 (later)\n", ran)
    assert [(r.verdict, r.stub) for r in out.spec] == [("cant_verify", "#950"), ("cant_verify", ""), ("met", None)]
    assert out.spec[0].why == "Declared stub (#950)"
    assert not any(f.severity in ("blocking", "should_fix") for f in out.findings)


def test_enforce_synthesizes_findings_for_rows_without_one_and_keeps_the_reviewers_own() -> None:
    body = body_of(("R1", "e2e"), ("R2", "e2e"), ("R3", "e2e"))
    own = Finding(severity="blocking", summary="[R1] The filter is missing", file="a.py", line=3)
    v = verdict(
        SpecRow(requirement="R1", verdict="missing", why="no filter"), SpecRow(requirement="R2", verdict="partial", why="no undo"),
        SpecRow(requirement="[R3] Requirement R3", verdict="cant_verify", why="needs a screenshot"), findings=[own],
    )
    out = spec_review.enforce(v, body, [], "")
    by_id = {f.summary[:4]: f.severity for f in out.findings}
    assert by_id == {"[R1]": "blocking", "[R2]": "blocking", "[R3]": "should_fix"} and len(out.findings) == 3
    assert out.findings[0] is own


def test_without_requirements_the_acceptance_rows_get_findings_but_no_screenshot_rule() -> None:
    body = "## Acceptance criteria\n\n- Bulk undo works\n"
    out = spec_review.enforce(verdict(SpecRow(requirement="Bulk undo works", verdict="missing", why="gone")), body, [], "")
    assert len(out.findings) == 1 and out.findings[0].severity == "blocking" and "Bulk undo works" in out.findings[0].summary


def test_plan_gaps_name_screenshot_requirements_the_tests_section_lacks() -> None:
    rs = spec_review.parse_requirements(body_of(("R1", "screenshot"), ("R2", "screenshot"), ("R3", "e2e"), ("R4", "screenshot")))
    plan = "## Goal\n\nx\n\n## Tests\n\n- e2e R1: inbox empty state\n\n## Notes\n\nR2 is mentioned here only\n\nStub: R4 (not built yet)\n"
    assert [r.id for r in spec_review.plan_gaps(plan, rs)] == ["R2"]


def test_the_verdict_table_is_rendered_in_the_markdown() -> None:
    md = render_verdict_md(verdict(met("R1"), SpecRow(requirement="R2", verdict="missing", why="gone")))
    assert "### Spec coverage (2)" in md and "**R1**: met (a.py:1) - done" in md and "**R2**: missing - gone" in md


# ---- seeds -----------------------------------------------------------------------------------------------------------


def test_seed_agent_is_written_when_absent_and_a_persons_edits_to_ui_ux_are_kept(project) -> None:
    assert (project.agents_dir / "agent-spec.md").is_file()
    ui, ux = project.agents_dir / "agent-ui.md", project.agents_dir / "agent-ux.md"
    for p in (ui, ux):
        assert "Spec review owns the comparison" in p.read_text()
    ui.write_text("my own UI rules\n")
    ux.write_text(ux.read_text() + "\n- my extra rule\n")
    (project.agents_dir / "agent-spec.md").unlink()
    seed_repo(project)
    assert (project.agents_dir / "agent-spec.md").is_file()
    assert ui.read_text() == "my own UI rules\n" and "my extra rule" in ux.read_text()
    assert refresh_seed_agents(project) == []


def test_an_unedited_old_prompt_is_replaced_by_the_current_seed(project, monkeypatch) -> None:
    ui = project.agents_dir / "agent-ui.md"
    old_text = "an older seed\n"
    monkeypatch.setitem(OLD_AGENT_SEED_HASHES, "agent-ui.md", frozenset({hashlib.sha256(old_text.encode()).hexdigest()}))
    ui.write_text(old_text)
    assert refresh_seed_agents(project) == ["Updated agents/agent-ui.md (the Spec review compares with the design)"]
    assert "Spec review owns the comparison" in ui.read_text()
    assert refresh_seed_agents(project) == []


# ---- through the engine ----------------------------------------------------------------------------------------------


def plan_with(tests: str) -> dict:
    return {"match": {"role": "planner"}, "structured": {
        "plan_md": "## Goal\n\nBuild it." + PAD + f"\n## Tests\n\n{tests}\n", "risk": {"level": "low", "note": ""}, "next": "code"}}


def spec_verdicts(h: Harness, rec, n: int) -> list[dict]:
    out = []
    for s in steps(rec, "Spec review"):
        out.append(json.loads((h.paths.step_dir(str(n), rec.seq, s.id) / VERDICT_JSON).read_text()))
    return out


def test_a_missing_requirement_blocks_and_goes_back_to_the_coder(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit R1 and R2")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "e2e"), ("R2", "unit")) + "\n[fake:spec-missing]\n", labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        joins = [s for s in rec.steps if s.node_type == "join"]
        assert joins[0].outcome == "fail"
        coders = steps(rec, "Coder")
        assert len(coders) >= 2 and coders[1].via_edge == "e_join_code"
        v = spec_verdicts(h, rec, n)[0]
        assert v["verdict"] == "request_changes" and [r["verdict"] for r in v["spec"]] == ["missing", "met"]
        assert any(f["severity"] == "blocking" and f["summary"].startswith("[R1]") for f in v["findings"])
        prompt = (h.paths.step_dir(str(n), 1, coders[1].id) / "prompt.md").read_text()
        assert "[R1]" in prompt and "Not met" in prompt
        await h.rt.stop()

    run(main())


def test_every_requirement_met_approves(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit R1 and R2")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "e2e"), ("R2", "unit")), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        v = spec_verdicts(h, rec, n)[0]
        assert v["verdict"] == "approve" and [r["verdict"] for r in v["spec"]] == ["met", "met"]
        assert [j.outcome for j in rec.steps if j.node_type == "join"] == ["pass"]
        await h.rt.stop()

    run(main())


class ShotChecks(ScriptedChecks):
    """The fake checks port: the screenshot script saves a shot for R1 (`shoot`) and says `reason` (the script's
    `details.reason`) like the real script; no browser. `failing`: the spec files whose tests fail, printed the way
    Playwright's line reporter does."""

    def __init__(self, shoot: bool = True, reason: str = "", failing: list[str] | None = None) -> None:
        super().__init__()
        self.shoot, self.reason, self.failing = shoot, reason, failing or []

    async def run(self, req):
        res = await super().run(req)
        if req.script.name == spec_shots.SCRIPT_NAME:
            if self.shoot:
                write_shots(Path(req.env[spec_review.SHOTS_ENV]).parent, ("R1", "inbox", "empty"))
            res.details = {"reason": self.reason}
            if self.failing:
                lines = [f"  {i}) [desktop-chromium] › {f}:{10 + i}:5 › the inbox › shows a shot" for i, f in enumerate(self.failing, 1)]
                (req.step_dir / "stdout.log").write_text("\n".join(lines) + f"\n  {len(lines)} failed\n")
                res.status, res.exit_code = "fail", 1
        return res


def shot_calls(h: Harness) -> list:
    return [c for c in h.checks.calls if c.script.name == spec_shots.SCRIPT_NAME]


def with_spec(monkeypatch) -> None:
    monkeypatch.setattr(spec_shots, "screenshot_specs", lambda worktree, plan_md, changed: ["web/e2e/inbox.spec.ts"])


def test_a_design_tickets_run_tests_runs_the_planned_screenshot_specs_and_the_shots_land_in_the_run(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- e2e R1 in web/e2e/inbox.spec.ts")], checks=ShotChecks())
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        (call,) = shot_calls(h)
        run_dir = Path(call.env[spec_review.SHOTS_ENV])
        assert run_dir.name == "spec-shots" and call.env[spec_shots.SPECS_ENV] == "web/e2e/inbox.spec.ts"
        assert (run_dir / "index.json").is_file() and spec_review.built_shots(run_dir.parent)[0]["requirements"] == ["R1"]
        assert spec_shots.read_status(run_dir.parent, "spec-shots")["state"] == "ran"
        assert "Design screenshots: 1 shot from 1 spec" in steps(rec, "Run tests")[0].summary
        v = spec_verdicts(h, rec, n)[0]
        assert v["spec"][0]["verdict"] == "met" and v["verdict"] == "approve"
        await h.rt.stop()

    run(main())


def failing_summary(tmp_path, monkeypatch, failing: list[str]) -> str:
    with_spec(monkeypatch)

    async def main() -> str:
        h = Harness(tmp_path, responses=[plan_with("- e2e R1 in web/e2e/inbox.spec.ts")], checks=ShotChecks(failing=failing))
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        text = steps(h.record(n), "Run tests")[0].summary
        events = " ".join(e["message"] for e in h.events(n))
        assert "Design screenshots" in events and "CI runs" not in events
        await h.rt.stop()
        return text

    return run(main())


def test_a_failed_design_spec_is_named_in_the_summary_and_the_summary_does_not_mention_ci(tmp_path, monkeypatch) -> None:
    text = failing_summary(tmp_path, monkeypatch, ["e2e/inbox.spec.ts"])
    assert "Design screenshots: 1 shot from 1 spec; failed: e2e/inbox.spec.ts" in text
    assert "CI" not in text


def test_the_summary_names_at_most_three_failed_specs_and_counts_the_rest(tmp_path, monkeypatch) -> None:
    text = failing_summary(tmp_path, monkeypatch, [f"e2e/s{i}.spec.ts" for i in range(1, 6)])
    assert "failed: e2e/s1.spec.ts, e2e/s2.spec.ts, e2e/s3.spec.ts and 2 more" in text
    assert "s4.spec.ts" not in text and "CI" not in text


def test_failed_specs_are_read_from_the_playwright_output() -> None:
    out = (
        "Running 4 tests using 2 workers\n\x1b[31m  1) [desktop-chromium] › e2e/a.spec.ts:12:5 › one\x1b[0m\n"
        "  2) [phone-audit] › e2e/a.spec.ts:30:5 › two\n  3) [mobile] › e2e/sub/b.spec.mts:3:1 › three\n"
        "  3 failed\n    [desktop-chromium] › e2e/a.spec.ts:12:5 › one\n"
    )
    assert spec_shots.failed_specs(out) == ["e2e/a.spec.ts", "e2e/sub/b.spec.mts"]
    assert spec_shots.failed_specs("") == [] and spec_shots.failed_specs("Error: browser crashed") == []
    assert spec_shots.summarize_failed([]) == "a spec failed"
    assert spec_shots.summarize_failed(["a.spec.ts", "b.spec.ts", "c.spec.ts"]) == "failed: a.spec.ts, b.spec.ts, c.spec.ts"
    assert spec_shots.summarize_failed(list("abcd")) == "failed: a, b, c and 1 more"


def test_with_the_screenshot_tests_run_and_no_shot_the_requirement_is_missing_and_blocks(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- e2e R1: inbox empty state, saves screenshots")], checks=ShotChecks(shoot=False))
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert v["spec"][0]["verdict"] == "missing" and "No built screenshot" in v["spec"][0]["why"]
        assert v["verdict"] == "request_changes" and any(f["severity"] == "blocking" and f["summary"].startswith("[R1]") for f in v["findings"])
        assert [j.outcome for j in rec.steps if j.node_type == "join"][0] == "fail"
        await h.rt.stop()

    run(main())


def test_without_chromium_the_requirement_is_cant_verify_and_the_run_waits_for_the_person(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- e2e R1")], checks=ShotChecks(shoot=False, reason="no_chromium"))
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        assert "Chromium is missing" in steps(rec, "Run tests")[0].summary
        v = spec_verdicts(h, rec, n)[0]
        assert v["spec"][0]["verdict"] == "cant_verify" and "Chromium is missing" in v["spec"][0]["why"]
        blocking = [f for f in v["findings"] if f["severity"] != "nice_to_have"]
        assert [f["severity"] for f in blocking] == ["should_fix"] and "(screenshot tests not run)" in blocking[0]["summary"]
        assert v["verdict"] == "approve"
        assert [j.outcome for j in rec.steps if j.node_type == "join"] == ["pass"]
        assert rec.status == "waiting" and [x.review.kind for x in rec.steps if x.review is not None] == ["screenshots"]  # #1059
        assert len(steps(rec, "Coder")) == 1
        await h.rt.stop()

    run(main())


def test_a_plan_with_no_spec_files_takes_no_shots_and_says_why(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- e2e R1: inbox empty state, saves screenshots")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        assert shot_calls(h) == []
        assert "Design screenshots not taken" in steps(rec, "Run tests")[0].summary
        v = spec_verdicts(h, rec, n)[0]  # #1059: the plan names no spec: blocking, and the Planner is asked again
        assert v["spec"][0]["verdict"] == "missing" and v["verdict"] == "request_changes"
        assert any(spec_review.PLANNER_MARK in f["summary"] for f in v["findings"])
        assert len(steps(rec, "Planner")) >= 2
        await h.rt.stop()

    run(main())


def test_a_ticket_that_is_not_a_design_takes_no_screenshots(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit")], checks=ShotChecks())
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "unit")), labels=("mifal:ready",)).number
        await h.run_to_idle()
        assert shot_calls(h) == [] and not (h.paths.run_dir(str(n), 1) / "spec-shots").exists()
        await h.rt.stop()

    run(main())


def test_a_screenshot_requirement_with_a_built_shot_or_a_declared_stub_does_not_block(tmp_path, monkeypatch) -> None:
    # the run folder does not exist before the run (a folder made first moves the run to seq 2): the shots are faked
    shot = {"requirements": ["R1"], "screen": "inbox", "state": "empty", "viewport": "360", "theme": "light", "path": tmp_path / "x.png"}
    monkeypatch.setattr(spec_review, "built_shots", lambda run_dir: [shot])
    monkeypatch.setattr(spec_shots, "screenshot_specs", lambda worktree, plan_md, changed: [])

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- e2e R1: inbox empty state\n\nStub: R2 (the screen waits for #9)")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), ("R2", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert [r["verdict"] for r in v["spec"]] == ["met", "met"] and v["verdict"] == "approve", v
        assert rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_a_plan_without_a_screenshot_test_gets_a_plan_gap(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit: something else")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        out = (h.paths.step_dir(str(n), 1, steps(rec, "Planner")[0].id) / "output.md").read_text()
        assert "## Plan gaps" in out and "No screenshot test planned for: R1" in out
        assert any("no screenshot test planned" in str(e) for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_ticket_without_requirements_is_judged_on_its_acceptance_bullets(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit tests")])
        await h.rt.start()
        n = h.gh.add_issue("Build", body="## Goal\n\nx\n\n## Acceptance criteria\n\n- Bulk undo works\n- Filters work\n", labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert [r["requirement"] for r in v["spec"]] == ["1", "2"] and v["verdict"] == "approve"
        await h.rt.stop()

    run(main())


# ---- briefs and collection -------------------------------------------------------------------------------------------


def test_planner_and_coder_get_the_screenshot_test_rule_only_for_design_tickets_with_screenshot_requirements(project, tmp_path) -> None:
    from test_runner_brief import make_ctx

    from mifal.runtime.brief import build_brief
    from mifal.runtime.ports import GhIssueDetail

    def issue(body: str) -> GhIssueDetail:
        return GhIssueDetail(number=7, title="Build", body=body, comments=[])

    design = issue(body_of(("R1", "screenshot"), ("R2", "unit"), design=True))
    plan = build_brief(make_ctx(project, tmp_path / "p", role="planner", issue=design)).prompt
    assert "one Playwright e2e test per requirement with `verify: screenshot` (R1)" in plan and "Stub: R7" in plan
    code = build_brief(make_ctx(project, tmp_path / "c", role="coder", issue=design)).prompt
    assert "$MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png" in code and "360 px and desktop, light and dark" in code
    assert "test-results/spec-shots/" in code
    for name, i in (("plain", issue("## Goal\n\nx")), ("unit", issue(body_of(("R2", "unit"), design=True))), ("nodesign", issue(body_of(("R1", "screenshot"))))):
        assert "Requirements to verify by screenshot" not in build_brief(make_ctx(project, tmp_path / name, role="coder", issue=i)).prompt
    rev = build_brief(make_ctx(project, tmp_path / "rev", role="reviewer", issue=design)).prompt
    assert "Requirements to verify by screenshot" not in rev


def test_screenshots_a_test_wrote_to_the_fallback_folder_are_copied_into_the_run(tmp_path) -> None:
    wt, run_dir = tmp_path / "wt", tmp_path / "run"
    assert spec_review.copy_fallback_shots(wt, run_dir) is False
    write_shots(wt / "test-results", ("R1", "inbox", "empty"))  # -> wt/test-results/spec-shots/
    assert spec_review.copy_fallback_shots(wt, run_dir) is True
    assert [s["requirements"] for s in spec_review.built_shots(run_dir)] == [["R1"]]
    assert spec_review.copy_fallback_shots(wt, run_dir) is False  # the run already has its index


def test_effective_verdict_approves_when_only_screenshot_not_run_findings_are_open() -> None:
    from mifal.runtime.executor import _effective_verdict

    tagged = Finding(severity="should_fix", summary=f"[R1] no shot {spec_review.NOT_RUN_MARK}", detail="x")
    v = verdict(findings=[tagged]).model_copy(update={"verdict": "request_changes"})
    assert _effective_verdict(v) == "approve"
    real = Finding(severity="should_fix", summary="[R2] real", detail="x")
    assert _effective_verdict(v.model_copy(update={"findings": [tagged, real]})) == "request_changes"


# ---- #1061: the plan's layout is checked against the design's shots -----------------------------------------------------

REF_1014 = "1014-add-repo-browse-folders-create-folders-s"
#: line 15 of #1021's plan (`.mifal/runtime/1021/runs/1/steps/02-planner/output.md`), which the shots do not show
PLAN_1021_LAYOUT = "Layout: desktop = list + side verdict panel inside a wider modal (`sm:max-w-3xl`)"


def design_1014_body() -> str:
    import json as _json

    from mifal.design_finish import ticket_body
    from mifal.schemas.studio import SplitScreen

    root = Path(__file__).resolve().parents[2]
    index = _json.loads((root / "docs" / "design" / REF_1014 / "screenshots" / "index.json").read_text(encoding="utf-8"))
    light = [s for s in index["shots"] if s["theme"] == "light"]
    first = light[0]["screen"]
    shots = [s for s in light if s["screen"] == first]
    screens = [SplitScreen(screen=a, state=b) for a, b in sorted({(s["screen"], s["state"]) for s in shots})]
    return f"<!-- mifal:design {REF_1014} -->\n" + ticket_body(
        goal="Browse folders", acceptance=["It works"], screens=screens, out_of_scope=[], decided=[],
        design_path=f"docs/design/{REF_1014}/", shots=shots, has_ui=True,
    )


def test_the_spec_reviews_brief_has_the_1021_layout_and_the_shot_paths_with_no_built_shots(project, tmp_path) -> None:
    from test_runner_brief import make_ctx, spec_node

    from mifal.runtime.brief import build_brief
    from mifal.runtime.ports import GhIssueDetail

    root = Path(__file__).resolve().parents[2]
    body = design_1014_body()
    plan = f"## Goal\n\nx\n\n## Layout\n\n{PLAN_1021_LAYOUT}\n\n## Tests\n\ny\n"
    ctx = make_ctx(
        project, tmp_path, role="reviewer", issue=GhIssueDetail(number=7, title="Build", body=body, comments=[]),
        worktree=root, plan_md=plan, node=spec_node(),
    )
    assert not (ctx.run_dir / "spec-shots").exists()
    prompt = build_brief(ctx).prompt
    assert "### Plan layout" in prompt and PLAN_1021_LAYOUT in prompt
    assert f"{root}/docs/design/{REF_1014}/screenshots/desktop-light/" in prompt
    assert f"{root}/docs/design/{REF_1014}/screenshots/360-light/" in prompt
    assert "starts with `[Layout]`" in prompt
    missing = build_brief(ctx.__class__(**{**ctx.__dict__, "plan_md": "## Goal\n\nx\n"})).prompt
    assert "The plan has no `## Layout` section." in missing


def test_the_planner_brief_lists_the_shots_per_screen_for_a_design_ticket_only(project, tmp_path) -> None:
    from test_runner_brief import make_ctx

    from mifal.runtime.brief import build_brief
    from mifal.runtime.ports import GhIssueDetail

    root = Path(__file__).resolve().parents[2]
    design = GhIssueDetail(number=7, title="Build", body=design_1014_body(), comments=[])
    prompt = build_brief(make_ctx(project, tmp_path / "d", role="planner", issue=design, worktree=root)).prompt
    assert "## Layout rule" in prompt and "`## Layout` section" in prompt and "`kind: product` and `risk: high`" in prompt
    assert f"{root}/docs/design/{REF_1014}/screenshots/desktop-light/" in prompt and "360-light/" in prompt
    plain = GhIssueDetail(number=7, title="Build", body="## Goal\n\nx", comments=[])
    assert "## Layout rule" not in build_brief(make_ctx(project, tmp_path / "p", role="planner", issue=plain, worktree=root)).prompt


def test_enforce_blocks_a_plan_without_a_layout_even_with_no_shots_and_no_requirements() -> None:
    out = spec_review.enforce(verdict(), "## Goal\n\nx\n", [], "", layout_gap=True)
    layout = [f for f in out.findings if f.summary.startswith("[Layout]")]
    assert len(layout) == 1 and layout[0].severity == "blocking" and spec_review.LAYOUT_MARK in layout[0].summary
    again = spec_review.enforce(out, "## Goal\n\nx\n", [], "", layout_gap=True)
    assert len([f for f in again.findings if f.summary.startswith("[Layout]")]) == 1
    assert spec_review.enforce(verdict(), "## Goal\n\nx\n", [], "").findings == []
    assert spec_review.planner_findings(layout) is True
    assert spec_review.planner_findings([*layout, Finding(severity="blocking", summary="[R1] Not met")]) is False


def layout_body(marker: str = "") -> str:
    return design_1014_body() + f"\n{marker}\n"


def test_a_design_plan_with_a_layout_section_is_approved(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.gh.add_issue("Build", body=layout_body(), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [j.outcome for j in rec.steps if j.node_type == "join"] == ["pass"]
        await h.rt.stop()

    run(main())


def test_a_design_plan_without_a_layout_section_goes_back_to_the_planner_not_the_coder(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.gh.add_issue("Build", body=layout_body("[fake:layout-none]"), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        joins = [s for s in rec.steps if s.node_type == "join"]
        assert joins and joins[0].outcome == "fail"
        v = spec_verdicts(h, rec, n)[0]
        assert any(f["severity"] == "blocking" and f["summary"].startswith("[Layout]") for f in v["findings"])
        planners = steps(rec, "Planner")
        assert len(planners) >= 2 and all(c.via_edge != "e_join_code" for c in steps(rec, "Coder"))
        # #1243: the Planner is asked once more at its own step (the gap named), then again by the join's finding
        assert len(planners) >= 3
        gap = (h.paths.step_dir(str(n), 1, planners[1].id) / "prompt.md").read_text()
        assert "no `## Layout` section" in gap and "[Layout]" not in gap
        prompt = (h.paths.step_dir(str(n), 1, planners[2].id) / "prompt.md").read_text()
        assert "[Layout]" in prompt and "## Layout" in prompt
        await h.rt.stop()

    run(main())


def test_a_layout_the_reviewer_finds_different_from_the_shots_blocks(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.gh.add_issue("Build", body=layout_body("[fake:layout-mismatch]"), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert v["verdict"] == "request_changes"
        assert any(f["severity"] == "blocking" and f["summary"].startswith("[Layout]") for f in v["findings"])
        assert [j.outcome for j in rec.steps if j.node_type == "join"][0] == "fail"
        await h.rt.stop()

    run(main())


def test_an_unedited_pre_1061_spec_prompt_is_refreshed_and_an_edited_one_is_not(project) -> None:
    path = project.agents_dir / "agent-spec.md"
    old = frozenset(OLD_AGENT_SEED_HASHES["agent-spec.md"])
    assert "e4998bcc9f764ce61063de6ab2c72396ee2c869dc71491b3e0df99a3e8e47241" in old
    path.write_text("my own spec prompt\n")
    assert refresh_seed_agents(project) == [] and path.read_text() == "my own spec prompt\n"
    assert "### Plan layout" in (Path(spec_review.__file__).parents[1] / "seeds" / "agents" / "agent-spec.md").read_text()


def test_a_reviewers_layout_mismatch_goes_back_to_the_planner() -> None:
    mismatch = Finding(severity="blocking", summary="[Layout] The plan's desktop layout differs from the shots.")
    assert spec_review.planner_findings([mismatch]) is True
    assert spec_review.planner_findings([mismatch, Finding(severity="blocking", summary="[R1] Not met")]) is False


# ---- #1255: matching names, the ticket's own screens first, the Spec review reads its run's shots ----------------------


def shot(screen: str, state: str, kind: str, vp: str = "desktop", theme: str = "light") -> dict:
    return {"screen": screen, "state": state, "viewport": vp, "theme": theme, "path": Path(f"/{kind}/{slug_of(screen)}--{slug_of(state)}-{vp}-{theme}.png")}


def slug_of(text: str) -> str:
    return spec_review.slug(text)


def test_a_design_name_with_an_address_pairs_with_the_built_file_name() -> None:
    design = [shot("Challenger page (/r/<repo>/challenger)", "a few challenges", "d")]
    built = [shot("challenger-page", "a-few-challenges", "b")]
    (row,) = spec_review.pair_shots(design, built)
    assert row["design"] is not None and row["built"] is not None


def test_a_long_design_state_pairs_with_the_full_and_the_cut_built_name() -> None:
    state = "the list with a very long state name that goes past forty characters"
    cut = spec_review._cut(state)
    assert len(cut) == 40
    for built_state in (spec_review.slug(state), cut):
        (row,) = spec_review.pair_shots([shot("Inbox", state, "d")], [shot("inbox", built_state, "b")])
        assert row["design"] is not None and row["built"] is not None


def test_two_states_sharing_forty_characters_never_mix() -> None:
    a = "a state whose first forty characters are the same one"
    b = "a state whose first forty characters are the same two"
    assert spec_review._cut(a) == spec_review._cut(b)
    design = [shot("Inbox", a, "d"), shot("Inbox", b, "d")]
    rows = spec_review.pair_shots(design, [shot("inbox", spec_review.slug(b), "b")])
    paired = [r for r in rows if r["built"] is not None]
    assert len(paired) == 1 and paired[0]["state"] == b and len(rows) == 2
    # the cut name fits both: only an exact match counts, so it pairs with neither
    rows = spec_review.pair_shots(design, [shot("inbox", spec_review._cut(a), "b")])
    assert [r["design"] is not None and r["built"] is not None for r in rows] == [False, False, False]


def owned_body(*states: tuple[str, str]) -> str:
    lines = [f"- {s} · {st}: [desktop](docs/design/x/screenshots/desktop-light/{slug_of(s)}--{slug_of(st)}.webp)" for s, st in states]
    return "## Screens and states\n\n" + "\n".join(lines) + "\n\n## Goal\n\nx\n"


def test_a_ticket_lists_its_own_screens_first_and_names_what_it_left_out() -> None:
    from mifal.runtime import layout_spec

    main = [("Challenger page (/r/<repo>/challenger)", f"state {i}") for i in range(19)]
    others = [(f"Other {j}", f"s{k}") for j in range(12) for k in range(8)]
    design = [shot(s, st, "d", vp, th) for s, st in main + others for vp in ("360", "desktop") for th in ("light", "dark")]
    assert len(design) // 4 + 1 >= 100
    built = [shot("challenger-page", f"state {i}", "b", vp, "light") for i in range(0, 19, 4) for vp in ("360", "desktop")]
    built += [shot("other-3", "s1", "b")]  # a built shot of a screen the ticket does not own
    owned = layout_spec.owned_screens(owned_body(*main))
    assert len(owned) == 19
    rows, omitted = spec_review.pair_shots_report(design, built, 40, owned)
    assert all(r["design"] is None or r["screen"].startswith("Challenger") for r in rows + omitted)
    both = [r for r in rows if r["design"] and r["built"]]
    assert len(both) == 10 and rows[:10] == both  # pairs first
    assert rows[10]["built"] is None and rows[10]["design"] is not None  # NOT BUILT next
    assert omitted and any(r["design"] is None for r in omitted)  # built without design come last, so they fall off first
    shown = {(r["screen"], r["state"], r["viewport"], r["theme"]) for r in rows + omitted if r["design"]}
    wanted = {(s, st, vp, "light") for s, st in main for vp in ("360", "desktop")}
    assert wanted <= shown  # every owned state is listed or named as left out
    assert not [r for r in rows + omitted if r["design"] and not r["built"] and not r["screen"].startswith("Challenger")]
    assert sum((r["design"] is not None) + (r["built"] is not None) for r in rows) <= 40


def test_a_ticket_without_the_section_gets_the_list_as_today() -> None:
    design = [shot(f"S{i}", "", "d") for i in range(3)]
    built = [shot("s1", "", "b")]
    assert spec_review.pair_shots(design, built, 40, None) == spec_review.pair_shots(design, built)
    assert [r["screen"] for r in spec_review.pair_shots(design, built)] == ["S0", "S1", "S2"]


def test_the_brief_says_how_many_rows_it_left_out(tmp_path) -> None:
    async def main():
        from mifal.runtime.brief import _design_shots

        h = Harness(tmp_path)
        design_dir = h.root / "docs" / "design" / REF / "screenshots" / "desktop-light"
        design_dir.mkdir(parents=True)
        items = []
        for i in range(45):
            (design_dir / f"s{i}.png").write_bytes(b"x")
            items.append({"screen": f"Screen {i}", "state": "", "viewport": "desktop", "theme": "light", "file": f"s{i}.png"})
        (design_dir.parent / "index.json").write_text(json.dumps({"shots": items}))
        issue = type("I", (), {"body": body_of(("R1", "e2e"), design=True)})()
        ctx = type("C", (), {"issue": issue, "role": "reviewer", "node": type("N", (), {"agent": "agent-spec.md"})(), "worktree": h.root,
                             "run_dir": tmp_path / "run", "plan_md": "", "plan_files": []})()
        text = _design_shots(ctx)
        left = int(re.search(r"(\d+) rows left out", text).group(1))
        assert left >= 5 and left + sum(1 for ln in text.splitlines() if ln.startswith("- ")) == 45
        assert "Screen 44" in text.split("rows left out")[1]

    run(main())


def test_the_left_out_line_counts_the_names_it_cuts(tmp_path) -> None:
    async def main():
        from mifal.runtime.brief import _design_shots

        h = Harness(tmp_path)
        design_dir = h.root / "docs" / "design" / REF / "screenshots" / "desktop-light"
        design_dir.mkdir(parents=True)
        items = []
        for i in range(45):
            (design_dir / f"s{i}.png").write_bytes(b"x")
            items.append({"screen": f"Long screen name number {i:02d} " + "x" * 40, "state": "", "viewport": "desktop", "theme": "light", "file": f"s{i}.png"})
        (design_dir.parent / "index.json").write_text(json.dumps({"shots": items}))
        issue = type("I", (), {"body": body_of(("R1", "e2e"), design=True)})()
        ctx = type("C", (), {"issue": issue, "role": "reviewer", "node": type("N", (), {"agent": "agent-spec.md"})(), "worktree": h.root,
                             "run_dir": tmp_path / "run", "plan_md": "", "plan_files": []})()
        text = _design_shots(ctx)
        left = int(re.search(r"(\d+) rows left out", text).group(1))
        tail = text.split("rows left out")[1]
        names = re.search(r"screens and states: (.*?)\.\s*(?:\n|$)", tail, re.S).group(1)
        more = int(re.search(r"; and (\d+) more$", names).group(1))
        kept = names.rsplit("; and ", 1)[0].split("; ")
        assert more > 0 and len(kept) + more == left

    run(main())


def test_only_the_spec_review_step_reads_the_runs_shots(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit R1 and R2")])
        seen = []
        inner = h.agents.run

        async def run_(req, on_trace):
            seen.append(req)
            return await inner(req, on_trace)

        h.agents.run = run_
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "e2e"), ("R2", "unit")), labels=("mifal:ready",)).number
        await h.run_to_idle()
        shots = (h.paths.run_dir(str(n), h.record(n).seq) / spec_review.SHOTS_DIR).resolve()
        spec = [r for r in seen if spec_review.is_spec_agent(r.agent_file)]
        assert spec and all(shots in [d.resolve() for d in r.read_dirs] for r in spec)
        assert all(shots not in [d.resolve() for d in r.read_dirs] for r in seen if r not in spec)
        await h.rt.stop()

    run(main())


def test_the_spec_reviews_brief_lists_the_tickets_surface_as_a_requirement(project, tmp_path) -> None:
    from test_runner_brief import make_ctx, spec_node

    from mifal.runtime.brief import build_brief
    from mifal.runtime.ports import GhIssueDetail

    root = Path(__file__).resolve().parents[2]
    body = design_1014_body().replace(
        "### New repo form\n- Desktop", "### New repo form\n- Surface (design decision): side drawer over the board\n- Desktop", 1,
    )
    ctx = make_ctx(
        project, tmp_path, role="reviewer", issue=GhIssueDetail(number=7, title="Build", body=body, comments=[]),
        worktree=root, plan_md="## Goal\n\nx\n", node=spec_node(),
    )
    prompt = build_brief(ctx).prompt
    assert "- [S1] New repo form: surface is side drawer over the board" in prompt
    assert "`should_fix` or worse" in prompt


# ---- #1303: the review must have seen a picture of every screen of the ticket ----------------------------------------


def seen_body() -> str:
    """The 1014 ticket with a requirement for each screen it owns (`<screen>: <state>`), as Finish writes them."""
    from mifal.runtime import layout_spec

    body = layout_body()
    owned = layout_spec.owned_screens(body)
    items = [Requirement(id=f"R{i}", text=f"{o['screen']}: {o['state']}" if o["state"] else o["screen"], kind="state", verify="screenshot")
             for i, o in enumerate(owned, 1)]
    return apply_requirements(body, items)


def commit_design(h: Harness) -> None:
    """The docs of design 1014 in the harness repo and its origin, so the run's worktree has the pictures of the ticket."""
    import shutil
    import subprocess

    src = Path(__file__).resolve().parents[2] / "docs" / "design" / REF_1014 / "screenshots"
    dst = h.root / "docs" / "design" / REF_1014 / "screenshots"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)
    for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "design docs"], ["push", "origin", "HEAD"]):
        subprocess.run(["git", "-C", str(h.root), *args], check=True, capture_output=True)


def spec_prompts(h: Harness) -> list[str]:
    return [p for name, p, _ in h.agents.prompts_seen if name == "Spec review" and "**Spec reviewer**" in p]


def test_a_spec_review_that_saw_no_picture_runs_once_more_and_then_the_rows_are_cant_verify(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        commit_design(h)
        h.agents.supports_images = False  # nothing is attached: the review must open the files itself, and the fake does not
        await h.rt.start()
        n = h.gh.add_issue("Build", body=seen_body(), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        asked = [p for p in spec_prompts(h) if "## Pictures you did not open" in p]
        assert 1 <= len(asked) <= len(steps(rec, "Spec review"))  # once more per review, never more often
        v = spec_verdicts(h, rec, n)[0]
        shot_rows = [r for r in v["spec"] if r["verdict"] == "cant_verify"]
        assert v["verdict"] == "request_changes" and shot_rows and all("no picture seen" in r["why"] for r in shot_rows)
        assert not any(r["verdict"] == "met" and r["requirement"].startswith("R") for r in v["spec"])
        await h.rt.stop()

    run(main())


def test_a_spec_review_with_the_pictures_attached_is_not_asked_again(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        commit_design(h)
        await h.rt.start()
        h.gh.add_issue("Build", body=seen_body(), labels=("mifal:ready",)).number
        await h.run_to_idle()
        assert not [p for p in spec_prompts(h) if "## Pictures you did not open" in p]
        assert any(p.suffix == ".png" and p.parent.name == "spec-pairs" for imgs in h.agents.images_seen for p in imgs)
        await h.rt.stop()

    run(main())


def test_mark_unseen_downgrades_the_surface_row_of_an_unseen_screen() -> None:
    body = "## Layout\n\n### Ideas\n- Surface: modal\n"
    reqs = spec_review.surface_reqs(body)
    assert reqs, "the ticket body must give an [S1] row"
    out = spec_review.mark_unseen(verdict(met("S1")), body, ["Ideas"])
    assert [r.verdict for r in out.spec] == ["cant_verify"]
    kept = spec_review.mark_unseen(verdict(met("S1")), body, ["Other"])
    assert [r.verdict for r in kept.spec] == ["met"]
