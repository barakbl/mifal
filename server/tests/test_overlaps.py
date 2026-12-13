"""Issue #206: the planner sees the tickets in flight, reports overlaps, and a `same_change` overlap pauses before the
Coder with a User review (docs/phase2.md, "In flight and overlaps"). Fake GitHub and fake agents only."""

from __future__ import annotations

import asyncio
from typing import Any

from engine_stubs import Harness, wait_for
from test_issue_changes import PAD, Spy

from mifal.runtime.issue_watch import overlap_choice
from mifal.schemas import AnswerReviewRequest

OTHER = 50  # the ticket in flight (its PR head is mifal/issue-50)


def run(coro):
    return asyncio.run(coro)


def planner(attempt: int | None = 1, **overlap: Any) -> dict[str, Any]:
    match: dict[str, Any] = {"role": "planner"}
    if attempt is not None:
        match["attempt"] = attempt
    o = {"ticket": OTHER, "files": ["engine.py"], "kind": "touches_same_code", "note": "", **overlap}
    return {"match": match, "structured": {
        "plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": "code", "overlaps": [o]}}


def make(tmp_path, responses=None, other: bool = True) -> tuple[Harness, Spy, int]:
    h = Harness(tmp_path, responses=responses or [])
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    if other:
        h.gh.add_issue("Other ticket", number=OTHER)
        pr = h.gh.create_pr(f"mifal/issue-{OTHER}", "main", "mifal(#50): other", "## Plan\n\nMove the guard.\nSecond line.\nThird line.\n\n## Checks\n\nx")
        h.gh.set_pr_files(pr.number, ["engine.py", "tests/test_engine.py"])
    n = h.gh.add_issue("Fix the thing in engine.py and src/", labels=("mifal:ready",)).number
    return h, spy, n


def waiting_step(rec):
    return next(s for s in rec.steps if s.status == "waiting")


async def paused(tmp_path):
    h, spy, n = make(tmp_path, [planner(kind="same_change", note="the Ready-move guard")])
    await h.rt.start()
    await h.run_to_idle()
    rec = h.record(n)
    assert rec.status == "waiting"
    return h, spy, n, rec


def test_overlap_choice():
    assert overlap_choice("drop") == "drop"
    assert overlap_choice("Wait for it") == "wait"
    assert overlap_choice("", "go ahead") == "go"
    assert overlap_choice("hmm") == "go"


def test_planner_brief_lists_prs_and_runs_with_files_capped_at_ten(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, other=False)
        for k in range(20, 32):  # 12 open PRs
            h.gh.add_issue(f"T{k}", number=k)
            pr = h.gh.create_pr(f"mifal/issue-{k}", "main", f"mifal(#{k}): change {k}", "## Plan\n\nPlan of %d.\n" % k)
            h.gh.set_pr_files(pr.number, [f"src/file{k}.py"])
        await h.rt.start()
        await h.run_to_idle()
        brief = spy.prompts("planner")[0]
        assert "## In flight" in brief
        listed = [int(x) for x in __import__("re").findall(r"^- #(\d+) ", brief, __import__("re").M)]
        assert listed == list(range(31, 21, -1))  # newest first, 10 of the 12
        assert "`src/file31.py`" in brief  # #739: one line per ticket, no plan lines
        assert "file20.py" not in brief
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_brief_has_no_in_flight_section_when_nothing_is_open_and_a_listing_failure_is_harmless(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, other=False)
        await h.rt.start()
        await h.run_to_idle()
        assert "## In flight" not in spy.prompts("planner")[0]
        await h.rt.stop()

        h2, spy2, n2 = make(tmp_path / "b")
        h2.gh.list_prs = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
        await h2.rt.start()
        await h2.run_to_idle()
        assert h2.record(n2).status == "succeeded"
        await h2.rt.stop()

    run(main())


def test_touches_same_code_adds_a_note_to_the_plan_and_the_pr_body_without_pausing(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(attempt=None)])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded"
        assert [o.ticket for o in rec.overlaps] == [OTHER]
        assert not any(s.node_type == "review" for s in rec.steps)
        pl = next(s for s in rec.steps if s.role == "planner")
        plan = (h.paths.step_dir(str(n), 1, pl.id) / "output.md").read_text()
        assert f"May conflict with #{OTHER} in `engine.py`" in plan
        assert '"overlaps"' in (h.paths.step_dir(str(n), 1, pl.id) / "planner.json").read_text()
        body = next(p for p in h.gh.list_prs(state="all") if p.head == f"mifal/issue-{n}").body
        assert f"May conflict with #{OTHER} in `engine.py`" in body
        await h.rt.stop()

    run(main())


def test_an_overlap_with_a_ticket_not_in_flight_is_dropped(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(attempt=None, ticket=999, kind="same_change")])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and rec.overlaps == []
        await h.rt.stop()

    run(main())


def test_same_change_pauses_before_the_coder_with_a_review_and_a_comment(tmp_path):
    async def main():
        h, spy, n, rec = await paused(tmp_path)
        step = waiting_step(rec)
        assert step.review.kind == "overlap" and step.node_name == "Overlap"
        assert [o.ticket for o in step.review.overlaps] == [OTHER] and step.review.held
        assert spy.prompts("coder") == []
        text = (h.paths.step_dir(str(n), 1, step.id) / "output.md").read_text()
        assert f"#{OTHER} already does the Ready-move guard" in text and "drop" in text and "wait" in text
        assert any(f"#{OTHER} already does" in c.body for c in h.gh.get_issue(n).comments)
        await h.rt.stop()

    run(main())


def test_answer_go_continues_to_the_coder(tmp_path):
    async def main():
        h, spy, n, rec = await paused(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["go"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert len(spy.prompts("coder")) == 1 and len(spy.prompts("planner")) == 1
        assert sum(1 for s in h.record(n).steps if s.node_name == "Overlap") == 1
        await h.rt.stop()

    run(main())


def test_answer_drop_plans_again_with_the_note_and_does_not_ask_twice(tmp_path):
    async def main():
        h, spy, n, rec = await paused(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["drop"]))
        await wait_for(lambda: h.record(n).status in ("succeeded", "waiting") and len(spy.prompts("planner")) == 2)
        await wait_for(lambda: h.record(n).status == "succeeded")
        planners = spy.prompts("planner")
        assert len(planners) == 2 and "**drop**" in planners[1] and f"#{OTHER}" in planners[1]
        assert len(spy.prompts("coder")) == 1
        assert sum(1 for s in h.record(n).steps if s.node_name == "Overlap") == 1
        await h.rt.stop()

    run(main())


def test_answer_drop_with_the_same_overlap_again_goes_on(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(attempt=None, kind="same_change")])
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["drop"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert sum(1 for s in h.record(n).steps if s.node_name == "Overlap") == 1
        await h.rt.stop()

    run(main())


def test_answer_wait_for_a_ticket_that_already_waits_for_this_one_goes_on_instead_of_deadlocking(tmp_path):
    async def main():
        h, spy, n, rec = await paused(tmp_path)
        h.gh.set_blockers(OTHER, [n])  # the other ticket answered Wait first: it is blocked by this one
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["wait"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert h.gh.list_blocked_by(n) == []
        assert len(spy.prompts("coder")) == 1
        warnings = [e for e in h.events(n) if e["type"] == "warning" and f"#{OTHER} already waits for #{n}" in e["message"]]
        assert len(warnings) == 1
        await h.rt.stop()

    run(main())


def test_answer_wait_adds_blocked_by_and_returns_the_ticket_to_ready(tmp_path):
    async def main():
        h, spy, n, rec = await paused(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["wait"]))
        await wait_for(lambda: h.record(n).status == "cancelled")
        rec = h.record(n)
        assert rec.error is not None and f"Waiting for #{OTHER}" in rec.error.message
        assert spy.prompts("coder") == []
        assert [b.number for b in h.gh.list_blocked_by(n)] == [OTHER]
        labels = h.gh.get_issue(n).labels
        assert "mifal:ready" in labels and "mifal:failed" not in labels
        await h.rt.stop()

    run(main())
