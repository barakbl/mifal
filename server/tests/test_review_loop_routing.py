"""#1243: the review loop stops spending rounds on findings the Coder can't fix. A stub the Coder declared counts in
the Spec review, a plan gap is caught at the Planner step, each finding goes to whoever can fix it, and a round that
changes nothing asks the owner. Fake GitHub and fake agents only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from engine_stubs import Harness, reviewer
from test_issue_changes import Spy
from test_spec_review import body_of, design_1014_body, layout_body, plan_with, reqs, spec_verdicts

from mifal.design_spec import apply_requirements
from mifal.db import StubRow, create_tables, make_engine
from mifal.runtime import no_change, spec_review
from mifal.runtime import stubs as stubs_mod
from mifal.runtime.where_to_look import render_markdown
from mifal.schemas import AnswerReviewRequest, Finding, SpecRow, VerdictOutput
from mifal.schemas.runs import FeedbackRef
from sqlmodel import Session


def run(coro):
    return asyncio.run(coro)


def handoff(*stubs: dict[str, Any]) -> str:
    return "Done.\n\n```mifal-handoff\n" + json.dumps({"stubs": list(stubs)}) + "\n```\n"


def stub(waits_on: int, requirement: str | None = "R1") -> dict[str, Any]:
    out: dict[str, Any] = {"file": "web/src/ChallengeCard.tsx", "line": 37, "waits_on": waits_on, "what": "enable the Undo button"}
    if requirement:
        out["requirement"] = requirement
    return out


def make(tmp_path, responses, body: str, waits: tuple[int, ...] = (), **kw: Any) -> tuple[Harness, Spy, int]:
    h = Harness(tmp_path, responses=responses, **kw)
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    n = h.gh.add_issue("Build", body=body, labels=("mifal:ready",)).number
    for number in waits:
        h.gh.add_issue(f"blocker {number}", labels=(), number=number)
    return h, spy, n


def coder_rule(text: str, attempt: int | None = None, edits: list | None = None) -> dict[str, Any]:
    match: dict[str, Any] = {"role": "coder"}
    if attempt is not None:
        match["attempt"] = attempt
    rule: dict[str, Any] = {"match": match, "text": text}
    if edits is not None:
        rule["edits"] = edits
    return rule


def requested(prompt: str) -> str:
    """The `## Requested changes` section of a Coder prompt: what it is asked to fix."""
    head = prompt.split("## Requested changes", 1)
    return head[1].split("\n## ", 1)[0] if len(head) == 2 else ""


def prompts(spy: Spy, node: str) -> list[str]:
    return [r.prompt for r in spy.requests if r.node_name == node]


# ---- 1. a stub the Coder declared counts in the Spec review ---------------------------------------------------------


MISSING = "\n[fake:spec-missing]\n"  # the Spec review says R1 is missing, with a blocking finding


def test_a_stub_the_coder_declared_for_a_requirement_is_a_declared_stub_and_blocks_nothing(tmp_path):
    async def main():
        blocker = 9100
        h, spy, n = make(
            tmp_path, [plan_with("- unit R1 and R2"), coder_rule(handoff(stub(blocker)), edits=[{"path": "src/a.py", "content": "a\n"}])],
            body_of(("R1", "e2e"), ("R2", "unit")) + MISSING, waits=(blocker,),
        )
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        v = spec_verdicts(h, rec, n)[0]
        row = v["spec"][0]
        assert (row["verdict"], row["why"]) == ("cant_verify", f"Declared stub (#{blocker})")
        assert not any(f["severity"] == "blocking" for f in v["findings"])
        assert [j.outcome for j in rec.steps if j.node_type == "join"] == ["pass"]
        # the pull request text says which requirement is a stub, who declared it and what it waits for
        pr_body = h.gh.find_pr(rec.branch).body
        assert f"waits on #{blocker}" in pr_body and "requirement R1, declared by the Coder" in pr_body
        assert "requirement R1, declared by the Coder" in render_markdown(rec.where_to_look, markers=False)
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("case", ["closed", "own", "no_requirement"])
def test_the_same_stub_blocks_when_its_ticket_is_closed_or_the_ticket_itself_or_it_names_no_requirement(tmp_path, case):
    async def main():
        blocker = 9101
        number_of_own = 1  # the first issue of the fake GitHub is the ticket
        waits = number_of_own if case == "own" else blocker
        s = stub(waits, None if case == "no_requirement" else "R1")
        h, spy, n = make(
            tmp_path, [plan_with("- unit R1 and R2"), coder_rule(handoff(s), edits=[{"path": "src/a.py", "content": "a\n"}])],
            body_of(("R1", "e2e"), ("R2", "unit")) + MISSING, waits=(blocker,),
        )
        assert n == number_of_own or case != "own"
        if case == "closed":
            h.gh.close_issue(blocker)
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert v["spec"][0]["verdict"] == "missing"
        assert any(f["severity"] == "blocking" and f["summary"].startswith("[R1]") for f in v["findings"])
        assert [j.outcome for j in rec.steps if j.node_type == "join"][0] == "fail"
        await h.rt.stop()

    run(main())


def test_enforce_counts_a_declared_requirement_only_from_the_declared_map():
    v = VerdictOutput(
        verdict="approve", summary="Checked the spec against the change.", spec=[SpecRow(requirement="R1", verdict="missing", why="x")],
        findings=[Finding(severity="blocking", summary="[R1] Not met. x")],
    )
    body = body_of(("R1", "e2e"))
    out = spec_review.enforce(v, body, [], "", declared={"r1": 1217})
    assert (out.spec[0].verdict, out.spec[0].why) == ("cant_verify", "Declared stub (#1217)")
    assert not any(f.severity == "blocking" for f in out.findings)
    assert any(f.severity == "blocking" for f in spec_review.enforce(v, body, [], "", declared={}).findings)
    assert any(f.severity == "blocking" for f in spec_review.enforce(v, body, [], "", declared={"r2": 1217}).findings)


def test_open_requirements_skip_orphaned_stubs_the_ticket_itself_and_its_umbrella(tmp_path):
    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    with Session(engine) as s:
        for waits, req, status in [(10, "R1", "open"), (11, "R2", "orphaned"), (12, "R3", "open"), (13, "", "open"), (14, "R5", "open")]:
            s.add(StubRow(run_ticket="14", run_seq=1, waits_on=waits, what="x", requirement=req, status=status))
        s.commit()
    assert stubs_mod.open_requirements(engine, "14", 1, exclude_waits_on=12) == {"r1": 10}


# ---- 2. a plan gap is caught at the Planner step ---------------------------------------------------------------------


def planner_steps_before_the_coder(rec) -> list:
    first_coder = min(s.index for s in rec.steps if s.node_name == "Coder")
    return [s for s in rec.steps if s.node_name == "Planner" and s.index < first_coder]


def test_a_design_plan_without_a_layout_is_sent_back_once_to_the_planner_before_the_coder_and_the_second_plan_is_good(tmp_path):
    async def main():
        no_layout = {**plan_with("- unit"), "match": {"role": "planner", "attempt": 1}}
        h, spy, n = make(tmp_path, [no_layout], layout_body())
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert len(planner_steps_before_the_coder(rec)) == 2
        second = prompts(spy, "Planner")[1]
        assert "no `## Layout` section" in second
        for v in spec_verdicts(h, rec, n):
            assert not any(f["summary"].startswith("[Layout]") for f in v["findings"])
        await h.rt.stop()

    run(main())


def test_a_second_bad_plan_is_not_asked_for_a_third_time_before_the_coder_and_the_warning_is_recorded(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [], layout_body("[fake:layout-none]"))
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert len(planner_steps_before_the_coder(rec)) == 2
        assert rec.plan_gap_asked is True
        assert any(e["type"] == "warning" and "plan has gaps" in e["message"] for e in h.events(n))
        assert any(e["type"] == "warning" and "still has no `## Layout`" in e["message"] for e in h.events(n))
        assert "## Plan gaps" not in prompts(spy, "Planner")[0]
        await h.rt.stop()

    run(main())


def test_a_send_back_run_whose_second_plan_still_has_no_layout_asks_the_planner_once_more_and_then_warns(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [], layout_body("[fake:layout-none]"))
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        make_send_back(h, n)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.plan_gap_asked and rec.plan_gap_rechecked
        before = planner_steps_before_the_coder(rec)
        assert len(before) == 2  # the Planner first, then once more: never a third time before the Coder
        assert "no `## Layout` section" in prompts(spy, "Planner")[-1]
        assert any(
            e["type"] == "warning" and "still has no `## Layout`" in e["message"] for e in h.events(n)
        )
        await h.rt.stop()

    run(main())


# ---- 3. each finding goes to whoever can fix it ----------------------------------------------------------------------


def test_a_join_with_a_layout_finding_and_a_code_finding_runs_the_planner_then_the_coder_with_the_code_finding_only(tmp_path):
    async def main():
        layout = {"match": {"node": "Spec review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "The plan has no layout, so the spec cannot be compared.",
            "spec": [], "findings": [{"severity": "blocking", "summary": "[Layout] The plan has no layout for this screen."}]}}
        h, spy, n = make(tmp_path, [layout, reviewer("Code review", attempt=1)], "Please fix.")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [s.node_name for s in rec.steps if s.node_name in ("Planner", "Coder")] == ["Planner", "Coder", "Planner", "Coder"]
        planner2 = prompts(spy, "Planner")[1]
        assert "[Layout] The plan has no layout for this screen." in planner2
        coder2 = prompts(spy, "Coder")[1]
        assert "Code review found a problem" in requested(coder2) and "[Layout]" not in requested(coder2)
        await h.rt.stop()

    run(main())


def make_send_back(h: Harness, n: int) -> None:
    pr = h.gh.find_pr(f"mifal/issue-{n}")
    fb = FeedbackRef(kind="sendback", pr_number=pr.number, review_id=0, reviewer="owner", submitted_at="2026-12-21T00:00:00Z", note="again")
    h.rt.create_run("feedback", str(n), h.gh.get_issue(n), workflow_id="default", feedback=fb)


def test_a_send_back_run_that_continues_a_plan_without_a_layout_fixes_the_plan_first_and_succeeds(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [], layout_body("[fake:layout-none]"))
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")  # the draft the `ci` step opens
        await h.rt.start()
        await h.run_to_idle()
        first = h.record(n)
        assert first.status == "failed"  # the Spec review blocked every round: no Layout
        issue = h.gh.get_issue(n)
        h.gh.update_issue(n, issue.title, issue.body.replace("[fake:layout-none]", ""))  # the Planner can write it now
        make_send_back(h, n)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.seq == 2 and rec.kind == "feedback" and rec.status == "succeeded", rec.error
        assert [s.node_name for s in rec.steps if s.node_name in ("Planner", "Coder")][:2] == ["Planner", "Coder"]
        planner = (h.paths.step_dir(str(n), 2, rec.steps[0].id) / "prompt.md").read_text()
        assert "This is the plan to correct" in planner and "no `## Layout` section" in planner
        for v in spec_verdicts(h, rec, n):
            assert not any(f["summary"].startswith("[Layout]") for f in v["findings"])
        assert not any("still has no `## Layout`" in e["message"] for e in h.events(n))
        await h.rt.stop()

    run(main())


# ---- 4. a round that changes nothing asks the owner ------------------------------------------------------------------

CHANGED_NOTHING = "I looked again and the code already handles this; I changed nothing."
NO_EDIT = coder_rule(CHANGED_NOTHING, attempt=2, edits=[])


def nothing_changed(tmp_path, blocks_always: bool = False, extra: list | None = None, coder_text: str = CHANGED_NOTHING):
    rules = [reviewer("Code review") if blocks_always else reviewer("Code review", attempt=1), coder_rule(coder_text, attempt=2, edits=[])]
    return make(tmp_path, [*rules, *(extra or [])], "Please fix.")


def stub_rows(h: Harness) -> list[StubRow]:
    from sqlmodel import select

    with Session(h.engine) as s:
        return list(s.exec(select(StubRow)).all())


def waiting_review(rec):
    return next(s for s in rec.steps if s.status == "waiting" and s.review is not None)


def reviewer_runs(spy: Spy) -> int:
    return len(prompts(spy, "Code review"))


def test_a_coder_round_that_commits_nothing_after_a_confirmed_finding_holds_the_run_and_runs_no_reviewer(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path)
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting"
        review = waiting_review(rec).review
        assert review.kind == "no_change" and review.coder_says.startswith("I looked again")
        assert any("Code review found a problem" in x for x in review.reasons) and review.held
        assert reviewer_runs(spy) == 1  # the reviews did not run again
        await h.rt.stop()

    run(main())


def ui_rules(blocks_always: bool) -> list:
    return [
        reviewer("UI review") if blocks_always else reviewer("UI review", attempt=1),
        coder_rule(CHANGED_NOTHING, attempt=2, edits=[]), coder_rule("Still nothing to change in the code.", attempt=3, edits=[]),
    ]


def test_a_first_no_change_answer_to_a_picture_finding_runs_the_review_again_with_the_answer_in_its_brief(tmp_path):
    """#1485: the UI reviewer judges pictures, which may be the wrong ones: it is not the owner who is asked first."""
    async def main():
        h, spy, n = make(tmp_path, ui_rules(False), "Please fix.")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert not any(s.review is not None and s.review.kind == "no_change" for s in rec.steps)
        first, second = prompts(spy, "UI review")
        assert "## The Coder's answer" not in first
        assert "## The Coder's answer" in second and CHANGED_NOTHING in second
        assert "what you checked" in second
        await h.rt.stop()

    run(main())


def test_the_same_picture_finding_on_an_unchanged_commit_goes_to_the_owner_not_to_a_third_review(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, ui_rules(True), "Please fix.")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting", rec.error
        review = waiting_review(rec).review
        assert review.kind == "no_change" and any("UI review found a problem" in x for x in review.reasons)
        assert len(prompts(spy, "UI review")) == 2  # raised twice, never a third time
        assert "Still nothing to change" in review.coder_says
        await h.rt.stop()

    run(main())


def ui_finding_rule(summary: str, severity: str = "blocking", attempt: int | None = None) -> dict[str, Any]:
    match: dict[str, Any] = {"node": "UI review"}
    if attempt is not None:
        match["attempt"] = attempt
    return {"match": match, "structured": {
        "verdict": "request_changes", "summary": "UI review says request_changes after reading the whole diff and the pictures",
        "findings": [{"severity": severity, "summary": summary, "file": "a.py", "line": 3}],
    }}


def test_a_reworded_picture_finding_in_the_second_round_still_goes_to_the_owner_not_to_a_third_review(tmp_path):
    """#1485: a repeat is not only found by similar words: the second round without a commit asks about what is open."""
    async def main():
        rules = [
            ui_finding_rule("The Undo button overlaps the title at 360 px", attempt=1),
            ui_finding_rule("Completely different wording: the footer sits under the keyboard"),
            coder_rule(CHANGED_NOTHING, attempt=2, edits=[]), coder_rule("Still nothing to change in the code.", attempt=3, edits=[]),
        ]
        h, spy, n = make(tmp_path, rules, "Please fix.")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting", rec.error
        review = waiting_review(rec).review
        assert review.kind == "no_change" and any("footer sits under the keyboard" in x for x in review.reasons)
        assert len(prompts(spy, "UI review")) == 2
        await h.rt.stop()

    run(main())


def test_an_earlier_no_change_round_that_answered_a_failed_check_is_not_a_second_round_on_findings():
    """#1485: the Coder said "nothing to change" to a flaky check, then a first UI finding arrives: re-review, no question."""
    from types import SimpleNamespace

    from mifal.runtime.executor import RunExecutor

    group = SimpleNamespace(finding=SimpleNamespace(severity="should_fix", summary="x", file=None, line=None))
    prior = SimpleNamespace(id="check-round")
    me = SimpleNamespace(
        _repeated_groups=lambda c: [],
        _confirmed_groups=lambda c: [group],
        _earlier_no_change_round=lambda c: prior,
        _round_join=lambda c: None if c is prior else object(),  # the earlier round answered a check, not a join
        _only_picture_findings=lambda gs: True,
    )
    assert RunExecutor._no_change_findings(me, SimpleNamespace(id="now")) == []


def test_an_accepted_should_fix_finding_is_marked_not_confirmed_so_the_join_no_longer_counts_it():
    """#1485: "accept" in the Nothing changed? question covers should-fix findings too, or the owner is asked again."""
    from types import SimpleNamespace

    from mifal.runtime import finding_merge
    from mifal.runtime.executor import RunExecutor
    from mifal.schemas.shots import AcceptedFinding

    text = "The Undo button overlaps the title at 360 px"
    accepted = AcceptedFinding(by="ui", why="old server", at="2026-12-26T00:00:00Z", file="a.py", line=3, summary=text)
    groups = [
        finding_merge.MergedFinding(finding=Finding(severity="should_fix", summary=text, file="a.py", line=3), members=[]),
        finding_merge.MergedFinding(finding=Finding(severity="nice_to_have", summary=text, file="a.py", line=3), members=[]),
    ]
    me = SimpleNamespace(record=SimpleNamespace(accepted_findings=[accepted]))
    assert RunExecutor._mark_accepted(me, groups) is True
    assert not finding_merge.is_active(groups[0]) and "Accepted by ui" in groups[0].finding.check.reason
    assert finding_merge.is_active(groups[1])


def test_accept_needs_a_reason_and_is_logged_with_the_name_then_the_run_goes_on_to_the_end(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path, blocks_always=True)
        await h.rt.start()
        await h.run_to_idle()
        with pytest.raises(ValueError, match="Say why you accept"):
            await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"]))
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="The guard is in the caller"))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert reviewer_runs(spy) == 2  # the reviews ran once more, and the accepted finding no longer blocks
        assert rec.accepted_findings and rec.accepted_findings[0].why == "The guard is in the caller"
        assert rec.accepted_findings[0].by == "ui"
        later = prompts(spy, "Code review")[1]  # #1351: the review after the answer is told what was accepted, and why
        assert "Do not raise these again, unless the code has changed there." in later
        assert "The guard is in the caller" in later
        assert "Do not raise these again" not in prompts(spy, "Code review")[0]
        assert any("Accepted 1 finding(s) by ui: The guard is in the caller" in e["message"] for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_github_reply_or_the_manager_never_accepts_it_asks_the_coder_again(tmp_path):
    assert no_change.pick("accept", "github") == "again" and no_change.pick("stop", "manager") == "again"
    assert no_change.pick("accept", "ui") == "accept" and no_change.pick("ticket changed", "github") == "ticket_changed"
    assert no_change.no_change_choice("please try harder") == "again"


def test_again_runs_the_coder_once_more_with_the_note_and_the_findings(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path)
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["again"], note="Look at the retry path"))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        third = prompts(spy, "Coder")[2]
        assert "Look at the retry path" in third and "Code review found a problem" in third
        await h.rt.stop()

    run(main())


def test_ticket_changed_runs_the_reviews_again_and_they_read_the_new_text(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path)
        await h.rt.start()
        await h.run_to_idle()
        issue = h.gh.get_issue(n)
        h.gh.update_issue(n, issue.title, "Please fix.\n\nThe retry path moved to ticket 77: it is not part of this one.\n")
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["ticket_changed"]))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert reviewer_runs(spy) == 2
        assert "The retry path moved to ticket 77" in prompts(spy, "Code review")[1]
        await h.rt.stop()

    run(main())


def test_stop_ends_the_run_as_failed_with_the_findings_left(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path)
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["stop"], note="Not now"))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error is not None and rec.error.reason == "retries_exhausted"
        assert "Stopped by the person" in rec.error.message
        assert reviewer_runs(spy) == 1
        await h.rt.stop()

    run(main())


def test_a_round_that_commits_nothing_after_an_unconfirmed_finding_runs_the_reviews_and_asks_nothing(tmp_path):
    async def main():
        marked = {"match": {"node": "Code review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "Code review says request_changes after reading the whole diff",
            "findings": [{"severity": "blocking", "summary": "A problem [fake:check:unclear]", "file": "a.py", "line": 3}]}}
        h, spy, n = make(tmp_path, [marked, NO_EDIT], "Please fix.")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert not any(s.review is not None and s.review.kind == "no_change" for s in rec.steps)
        assert reviewer_runs(spy) == 2
        await h.rt.stop()

    run(main())


def test_a_round_that_only_adds_a_valid_stub_for_the_finding_runs_the_reviews_and_asks_nothing(tmp_path):
    async def main():
        blocker = 9102
        body = body_of(("R1", "e2e")) + "\n"
        spec_blocks = {"match": {"node": "Spec review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "R1 is not done.", "spec": [],
            "findings": [{"severity": "blocking", "summary": "[R1] Not met. Undo is disabled."}]}}
        stub_only = coder_rule(handoff(stub(blocker)), attempt=2, edits=[])
        h, spy, n = make(tmp_path, [plan_with("- unit R1"), spec_blocks, stub_only], body, waits=(blocker,))
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert not any(s.review is not None and s.review.kind == "no_change" for s in rec.steps)
        assert len(spec_verdicts(h, rec, n)) == 2  # the Spec review ran again, and nothing was asked
        assert [(r.requirement, r.status) for r in stub_rows(h)] == [("R1", "open")]
        await h.rt.stop()

    run(main())


# ---- the run shaped like #1201's second run ------------------------------------------------------------------------


def test_a_run_shaped_like_1201_run_2_succeeds_without_using_up_its_retries(tmp_path):
    """R11 waits on another ticket (declared by the Coder), the plan has no Layout, and six of seven reviewers approve."""
    async def main():
        blocker = 9103
        body = apply_requirements(design_1014_body(), reqs(("R1", "unit"))) + MISSING
        first_no_layout = {**plan_with("- unit"), "match": {"role": "planner", "attempt": 1}}
        h, spy, n = make(
            tmp_path, [first_no_layout, coder_rule(handoff(stub(blocker, "R1")), edits=[{"path": "src/a.py", "content": "a\n"}])],
            body, waits=(blocker,),
        )
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert not any(rec.retries.values())  # no round was spent
        assert [j.outcome for j in rec.steps if j.node_type == "join"] == ["pass"]
        await h.rt.stop()

    run(main())


def test_a_send_back_run_that_commits_nothing_after_a_confirmed_finding_asks_and_stop_fails_it(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path, blocks_always=True)
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="fine"))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        make_send_back(h, n)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.status == "waiting"
        assert waiting_review(rec).review.kind == "no_change"
        runs = reviewer_runs(spy)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["stop"]))
        await h.run_to_idle()
        assert h.record(n).status == "failed" and reviewer_runs(spy) == runs
        await h.rt.stop()

    run(main())


def test_a_send_back_run_accept_with_a_reason_lets_it_go_on_to_the_end(tmp_path):
    async def main():
        h, spy, n = nothing_changed(tmp_path, blocks_always=True)
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="fine"))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        make_send_back(h, n)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.status == "waiting"
        runs = reviewer_runs(spy)
        with pytest.raises(ValueError, match="Say why you accept"):
            await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"]))
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="The guard is in the caller"))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert reviewer_runs(spy) > runs  # the reviews ran once more, the accepted finding no longer blocks
        assert any(a.why == "The guard is in the caller" for a in rec.accepted_findings)
        await h.rt.stop()

    run(main())


def test_a_send_back_run_that_commits_nothing_after_an_unconfirmed_finding_runs_the_reviews_and_asks_nothing(tmp_path):
    async def main():
        marked = {"match": {"node": "Code review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "Code review says request_changes after reading the whole diff",
            "findings": [{"severity": "blocking", "summary": "A problem [fake:check:unclear]", "file": "a.py", "line": 3}]}}
        h, spy, n = make(tmp_path, [marked, NO_EDIT], "Please fix.")
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        make_send_back(h, n)
        runs = reviewer_runs(spy)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.status == "succeeded", rec.error
        assert not any(s.review is not None and s.review.kind == "no_change" for s in rec.steps)
        assert reviewer_runs(spy) > runs
        await h.rt.stop()

    run(main())
