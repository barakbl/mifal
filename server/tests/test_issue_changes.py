"""Issue #205: edits and comments made while a run goes reach the agents; a changed acceptance criteria list pauses
before the reviewers (docs/phase2.md, "Issue changes during a run"). Fake GitHub and fake agents only."""

from __future__ import annotations

import asyncio
from typing import Any

from engine_stubs import Harness, reviewer, wait_for

from mifal.runtime.issue_watch import (
    criteria_of,
    diff_issue,
    render_change_md,
    ticket_changed_choice,
)
from mifal.runtime.ports import GhComment, GhIssueDetail
from mifal.schemas import AnswerReviewRequest

BODY = "Do the thing.\n\n## Acceptance criteria\n\n- [ ] it works\n- [ ] it is tested\n"
DONE_WHEN = "Do the thing.\n\n## Done when\n\n- [ ] it works\n- [ ] it is tested\n"
DONE_WHEN_CHANGED = "Do the thing.\n\n## Done when:\n\n- [ ] it works\n- [ ] it is tested\n- [ ] it is fast\n"
CHANGED_CRITERIA = "Do the thing.\n\n## Acceptance criteria\n\n- [ ] it works\n- [ ] it is tested\n- [ ] it is fast\n"
PAD = "\n\n" + "Detail of the plan. " * 20  # plans under 300 chars are stubs
HEADING = "The issue changed during this run"


def run(coro):
    return asyncio.run(coro)


class Spy:
    """Agent runner wrapper: records every request and runs `hook(req)` before the inner runner answers."""

    def __init__(self, inner: Any, hook=None) -> None:
        self.inner, self.hook, self.requests = inner, hook, []

    async def run(self, req: Any, on_trace: Any) -> Any:
        self.requests.append(req)
        if self.hook is not None:
            self.hook(req)
        return await self.inner.run(req, on_trace)

    def prompts(self, role: str) -> list[str]:
        return [r.prompt for r in self.requests if r.role == role]


def make(tmp_path, hook=None, body: str = BODY, **kw: Any) -> tuple[Harness, Spy, int]:
    h = Harness(tmp_path, **kw)
    h.rt.issue_check_s = 0.0
    spy = Spy(h.agents, hook)
    h.ports.agents = spy  # type: ignore[assignment]
    n = h.gh.add_issue("Fix the thing", body=body, labels=("mifal:ready",)).number
    return h, spy, n


def once(role: str, action):
    """A hook that runs `action()` the first time an agent of `role` starts."""
    done: list[bool] = []

    def hook(req: Any) -> None:
        if req.role == role and not done:
            done.append(True)
            action()
    return hook


def test_body_edit_between_planner_and_coder_reaches_the_coder(tmp_path):
    async def main():
        holder: dict[str, Any] = {}
        h, spy, n = make(tmp_path, once("planner", lambda: holder["h"].gh.update_issue(
            holder["n"], "Fix the thing", BODY + "\nAlso support Windows.\n")))
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        coder = spy.prompts("coder")[0]
        assert HEADING in coder and "+Also support Windows." in coder
        assert "replaces the earlier version" in coder
        assert HEADING not in spy.prompts("planner")[0]
        assert "Also support Windows." in h.paths.issue_json(str(n)).read_text()  # the snapshot was refreshed
        await h.rt.stop()

    run(main())


def test_human_comment_reaches_the_coder_but_mifal_comments_and_labels_do_not(tmp_path):
    async def main():
        holder: dict[str, Any] = {}

        def act():
            gh, num = holder["h"].gh, holder["n"]
            gh.add_comment(num, "<!-- mifal:run 1/1 -->\nstatus line")
            gh.add_comment(num, "<!-- mifal:review 1/1/02-planner -->\nquestion?")
            gh.add_labels(num, ["priority"])

        h, spy, n = make(tmp_path, once("planner", act))
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        assert all(HEADING not in p for p in spy.prompts("coder")), "mifal comments and labels are no change"
        await h.rt.stop()

        holder2: dict[str, Any] = {}
        h2, spy2, n2 = make(tmp_path / "b", once("planner", lambda: holder2["h"].gh.add_comment(
            holder2["n"], "Please also handle empty input", author="alice")))
        holder2.update(h=h2, n=n2)
        await h2.rt.start()
        await h2.run_to_idle()
        coder = spy2.prompts("coder")[0]
        assert HEADING in coder and "New comments (1)" in coder and "alice" in coder
        assert "Please also handle empty input" in coder
        await h2.rt.stop()

    run(main())


def criteria_changer(holder: dict[str, Any]):
    return once("coder", lambda: holder["h"].gh.update_issue(holder["n"], "Fix the thing", CHANGED_CRITERIA))


async def paused_run(tmp_path, **kw):
    holder: dict[str, Any] = {}
    h, spy, n = make(tmp_path, criteria_changer(holder), **kw)
    holder.update(h=h, n=n)
    await h.rt.start()
    await h.run_to_idle()
    rec = h.record(n)
    assert rec.status == "waiting"
    return h, spy, n, rec


def reviewer_steps(rec):
    return [s for s in rec.steps if s.role == "reviewer"]


def test_criteria_change_after_the_coder_pauses_before_review(tmp_path):
    async def main():
        h, spy, n, rec = await paused_run(tmp_path)
        waiting = next(s for s in rec.steps if s.status == "waiting")
        assert waiting.review.kind == "ticket_changed" and waiting.node_name == "Ticket changed"
        assert len(waiting.review.held) >= 1 and "it is fast" in waiting.review.change_md
        assert reviewer_steps(rec) == [] and spy.prompts("reviewer") == []
        assert "re-plan, continue with the new text, or ignore" in (
            h.paths.step_dir(str(n), 1, waiting.id) / "output.md"
        ).read_text() or "re-plan" in (h.paths.step_dir(str(n), 1, waiting.id) / "output.md").read_text()
        await h.rt.stop()

    run(main())


def test_done_when_change_after_the_coder_pauses_like_acceptance_criteria(tmp_path):
    async def main():
        holder: dict[str, Any] = {}
        hook = once("coder", lambda: holder["h"].gh.update_issue(holder["n"], "Fix the thing", DONE_WHEN_CHANGED))
        h, spy, n = make(tmp_path, hook, body=DONE_WHEN)
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        waiting = next(s for s in rec.steps if s.status == "waiting")
        assert waiting.review.kind == "ticket_changed" and "it is fast" in waiting.review.change_md
        assert reviewer_steps(rec) == []
        await h.rt.stop()

    run(main())


def test_changed_criteria_run_an_approved_reviewer_again_whatever_the_answer(tmp_path):
    """#1580: Security review approved in round 1 and would be kept; the criteria change in round 2: it runs again."""
    async def main():
        holder: dict[str, Any] = {}
        coders: list[bool] = []

        def hook(req: Any) -> None:
            if req.role == "coder":
                coders.append(True)
                if len(coders) == 2:
                    holder["h"].gh.update_issue(holder["n"], "Fix the thing", CHANGED_CRITERIA)

        h, spy, n = make(tmp_path, hook, responses=[reviewer("Code review", attempt=1)])
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["ignore"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        sec = [s for s in h.record(n).steps if s.node_name == "Security review"]
        assert [s.status for s in sec] == ["succeeded", "succeeded"]
        assert sec[1].summary.startswith("Runs again: the acceptance criteria changed since round 1 · "), sec[1].summary
        await h.rt.stop()

    run(main())


def test_answer_continue_runs_the_reviewers_with_the_new_text(tmp_path):
    async def main():
        h, spy, n, rec = await paused_run(tmp_path)
        held = len(next(s for s in rec.steps if s.status == "waiting").review.held)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["continue"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        rec = h.record(n)
        assert len(reviewer_steps(rec)) >= held
        reviewers = spy.prompts("reviewer")
        assert reviewers and all(HEADING in p and "it is fast" in p for p in reviewers[:held])
        assert sum(1 for s in rec.steps if s.node_name == "Ticket changed") == 1
        await h.rt.stop()

    run(main())


def test_answer_ignore_runs_the_reviewers_without_the_section_and_asks_once(tmp_path):
    async def main():
        h, spy, n, rec = await paused_run(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["ignore"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        rec = h.record(n)
        assert reviewer_steps(rec) and all(HEADING not in p for p in spy.prompts("reviewer"))
        assert all("it is fast" in p for p in spy.prompts("reviewer"))  # the issue section is current
        assert sum(1 for s in rec.steps if s.node_name == "Ticket changed") == 1
        await h.rt.stop()

    run(main())


def test_answer_replan_runs_the_planner_again_with_the_change(tmp_path):
    async def main():
        h, spy, n, rec = await paused_run(tmp_path)
        assert len(spy.prompts("planner")) == 1
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["replan"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        planners = spy.prompts("planner")
        assert len(planners) == 2 and HEADING in planners[1] and "it is fast" in planners[1]
        assert len(spy.prompts("coder")) == 2
        rec = h.record(n)
        assert sum(1 for s in rec.steps if s.node_name == "Ticket changed") == 1  # the new Coder saw the new criteria
        await h.rt.stop()

    run(main())


def test_a_github_reply_is_mapped_to_a_choice(tmp_path):
    async def main():
        h, spy, n, rec = await paused_run(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["Please re-plan this"]), source="github", author="bob")
        await wait_for(lambda: h.record(n).status == "succeeded")
        waited = next(s for s in h.record(n).steps if s.node_name == "Ticket changed")
        assert waited.review.answers == ["replan"]
        await h.rt.stop()

    run(main())


def test_ticking_a_criteria_box_is_no_pause(tmp_path):
    ticked = BODY.replace("- [ ] it works", "- [x] it works")

    async def main():
        holder: dict[str, Any] = {}
        h, spy, n = make(tmp_path, once("coder", lambda: holder["h"].gh.update_issue(holder["n"], "Fix the thing", ticked)))
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert not any(s.node_name == "Ticket changed" for s in h.record(n).steps)
        await h.rt.stop()

    run(main())


def test_github_is_read_at_most_once_a_minute_per_run(tmp_path):
    async def main():
        now = [1000.0]
        reads: list[int] = []
        h, spy, n = make(tmp_path)
        h.rt.issue_check_s = 60.0
        h.rt.issue_clock = lambda: now[0]
        real = h.gh.get_issue
        counting = {"on": False}

        def get_issue(number: int):
            if counting["on"]:
                reads.append(number)
            return real(number)

        h.gh.get_issue = get_issue  # type: ignore[method-assign]

        def hook(req: Any) -> None:
            if req.role == "planner" and not counting["on"]:
                counting["on"] = True  # from here on every read comes from the run's own gate
            if req.role == "coder":
                now[0] = 1061.0  # a minute and a second later, once

        spy.hook = hook
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert len(reads) == 1, reads  # the clock stood still except once: one read, not one per agent step
        await h.rt.stop()

    run(main())


def test_default_interval_does_not_read_github_at_the_start_of_a_run(tmp_path):
    async def main():
        h, spy, n = make(tmp_path)
        h.rt.issue_check_s = 60.0
        reads: list[int] = []
        real = h.gh.get_issue
        h.gh.get_issue = lambda number: (reads.append(number), real(number))[1]  # type: ignore[method-assign]
        spy.hook = lambda req: reads.clear() if req.role == "planner" else None
        await h.rt.start()
        await h.run_to_idle()
        assert reads == []
        await h.rt.stop()

    run(main())


# ---- the pure helpers ----------------------------------------------------------------------


def test_criteria_of_ignores_checkbox_state_and_spacing():
    a = "Intro\n\n## Acceptance criteria\n\n- [ ] one\n- [x]   two  words\n\n## Next\nmore"
    b = "Intro changed\n\n### Acceptance criteria:\n- [x] one\n- [ ] two words\n"
    assert criteria_of(a) == criteria_of(b) == "- one\n- two words"
    assert criteria_of("no heading here") is None
    assert criteria_of("## Acceptance criteria\n- [ ] a") != criteria_of("## Acceptance criteria\n- [ ] b")


def test_criteria_of_reads_done_when_as_the_acceptance_criteria():
    ticked = "Intro\n\n## Done when\n\n- [x] one\n- [ ] two\n\n## Next\nmore"
    assert criteria_of(ticked) == criteria_of("# DONE WHEN:\n- [ ] one\n- [ ] two") == "- one\n- two"
    assert criteria_of("## Acceptance criteria\n- [ ] a") == criteria_of("### done when:\n- [ ] a") == "- a"
    assert criteria_of("## Done whenever\n- [ ] a") is None


def test_cap_ticket_keeps_a_done_when_section():
    from mifal.runtime.brief import cap_ticket

    body = "## Goal\nthe goal\n\n## Notes\n" + "padding line\n" * 400 + "\n## Done when\n- [ ] it works\n"
    capped = cap_ticket(body, 1500)
    assert "## Done when" in capped and "it works" in capped and "padding line" not in capped


def issue(body: str, *comments: GhComment) -> GhIssueDetail:
    return GhIssueDetail(number=1, title="t", body=body, comments=list(comments))


def test_diff_issue_counts_body_and_human_comments_only():
    old = issue("a\n", GhComment(id=1, author="x", body="first"))
    assert diff_issue(old, issue("a\n", GhComment(id=1, author="x", body="first"))) is None
    labelled = issue("a\n", GhComment(id=1, author="x", body="first"))
    labelled.labels, labelled.updated_at, labelled.title = ["bug"], "later", "new title"
    assert diff_issue(old, labelled) is None
    mifal = issue("a\n", GhComment(id=1, author="x", body="first"), GhComment(id=2, body="<!-- mifal:run 1/1 -->\nx"))
    assert diff_issue(old, mifal) is None
    edited = diff_issue(old, issue("b\n", GhComment(id=1, author="x", body="first, edited"), GhComment(id=3, body="new")))
    assert edited is not None and "-a" in edited.body_diff and "+b" in edited.body_diff
    assert [c.id for c in edited.comments] == [1, 3]
    md = render_change_md(edited)
    assert "The description changed" in md and "New comments (2)" in md


def test_ticket_changed_choice():
    assert ticket_changed_choice("replan") == "replan"
    assert ticket_changed_choice("Re-plan please") == "replan"
    assert ticket_changed_choice("re plan") == "replan"
    assert ticket_changed_choice("ignore it") == "ignore"
    assert ticket_changed_choice("", "Ignore") == "ignore"
    assert ticket_changed_choice("looks good, go on") == "continue"
