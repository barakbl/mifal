"""Issue #710: a run that fixed nothing parks for the person before it is delivered, and the four answers do what they
say. Fake GitHub and fake agents only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from engine_stubs import Harness, wait_for
from test_issue_changes import Spy

from mifal.board import _card_review, is_review_card
from mifal.schemas import AnswerReviewRequest

DOESNT_APPLY = "Done.\n\nAcceptance criterion 2 doesn't apply to this ticket."
HANDOFF = (
    'Done.\n\n```mifal-handoff\n{"deviations": [{"text": "Skipped the live probe", "affects_criterion": 2}], '
    '"unsure": []}\n```'
)
DOUBTS = 'Done.\n\n```mifal-handoff\n{"deviations": ["Used a flex gap"], "unsure": ["real iOS not tested"]}\n```'


def run(coro):
    return asyncio.run(coro)


def coder(text: str, attempt: int | None = 1, **kw: Any) -> dict[str, Any]:
    match: dict[str, Any] = {"role": "coder"}
    if attempt is not None:
        match["attempt"] = attempt
    return {"match": match, "text": text, **kw}


def make(tmp_path, responses=None, title: str = "Fix the scraper", pr: bool = True) -> tuple[Harness, Spy, int]:
    h = Harness(tmp_path, responses=responses or [])
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    n = h.gh.add_issue(title, labels=("mifal:ready",)).number
    if pr:  # a PR the run already opened (the `ci` step does it as a draft)
        h.gh.create_pr(f"mifal/issue-{n}", "main", f"mifal(#{n}): x", f"Closes #{n}\n\nbody\n")
    return h, spy, n


def pr_of(h: Harness, n: int):
    return next(p for p in h.gh.list_prs(state="all") if p.head == f"mifal/issue-{n}")


def waiting(rec):
    return next(s for s in rec.steps if s.status == "waiting")


async def parked(tmp_path, responses=None, **kw):
    h, spy, n = make(tmp_path, responses if responses is not None else [coder(DOESNT_APPLY)], **kw)
    await h.rt.start()
    await h.run_to_idle()
    rec = h.record(n)
    assert rec.status == "waiting"
    return h, spy, n, rec


def test_a_criterion_that_does_not_apply_parks_with_the_reason_and_the_pr_says_refs(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        step = waiting(rec)
        assert step.review.kind == "not_done" and step.node_name == "Not done?"
        assert any("criterion 2 doesn't apply" in r for r in step.review.reasons)
        assert not any(s.node_type == "end" and s.status != "waiting" for s in rec.steps)  # never reached Merge
        assert rec.not_done == "hold" and rec.pr is None
        assert pr_of(h, n).body.startswith(f"Refs #{n}")
        assert "doesn't apply" in (h.paths.step_dir(str(n), 1, step.id) / "output.md").read_text()
        assert not any(c.startswith("merge_pr") for c in h.gh.state.calls)
        assert is_review_card(rec, rec.status)  # the Review column
        card = _card_review(rec)
        assert card is not None and card.kind == "not_done" and card.reasons == step.review.reasons
        await h.rt.stop()

    run(main())


def test_merge_anyway_delivers_and_restores_closes(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["merge"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert pr_of(h, n).body.startswith(f"Closes #{n}")
        assert sum(1 for s in h.record(n).steps if s.node_name == "Not done?") == 1  # it does not ask twice
        await h.rt.stop()

    run(main())


def test_send_back_to_the_coder_runs_it_again_with_the_note(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["coder"], note="Probe the page with curl"))
        await wait_for(lambda: h.record(n).status == "succeeded")  # the second round is clean
        coders = spy.prompts("coder")
        assert len(coders) == 2 and "Probe the page with curl" in coders[1] and "looked unfinished" in coders[1]
        assert pr_of(h, n).body.startswith(f"Closes #{n}")
        await h.rt.stop()

    run(main())


def test_send_back_to_the_planner_plans_again_with_the_note(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["planner"], note="The symptom is a 403"))
        await wait_for(lambda: h.record(n).status == "succeeded")
        planners = spy.prompts("planner")
        assert len(planners) == 2 and "The symptom is a 403" in planners[1]
        await h.rt.stop()

    run(main())


def test_wont_fix_closes_the_pr_and_the_issue_as_not_planned_with_the_reason(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["wontfix"], note="The site is gone"))
        calls = h.gh.state.calls
        pr = pr_of(h, n)
        assert f"close_pr {pr.number}" in calls and f"close_issue {n}" in calls
        assert pr.state == "closed"
        issue = h.gh.get_issue(n)
        assert issue.state == "closed" and issue.state_reason == "not_planned"
        assert any("The site is gone" in c.body for c in issue.comments)
        assert h.record(n).status == "succeeded"
        assert not any(c.startswith("merge_pr") for c in calls)
        await h.rt.stop()

    run(main())


def test_return_to_backlog_closes_the_pr_and_leaves_the_issue_open(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["backlog"], note="Needs the web-access ticket"))
        pr = pr_of(h, n)
        assert f"close_pr {pr.number}" in h.gh.state.calls and pr.state == "closed"
        issue = h.gh.get_issue(n)
        assert issue.state == "open" and f"close_issue {n}" not in h.gh.state.calls
        assert any("Needs the web-access ticket" in c.body for c in issue.comments)
        assert h.record(n).status == "cancelled"
        assert "mifal:ready" not in h.gh.labels_of(n) and any(x.startswith("mifal:wf:") for x in h.gh.labels_of(n))
        await h.rt.stop()

    run(main())


def test_a_github_reply_can_only_send_the_run_back_never_merge_or_close(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        for text in ("merge", "wontfix", "Please don't merge this, close later"):
            h2, _s, n2, _r = await parked(tmp_path / text[:5].strip(), [coder(DOESNT_APPLY)])
            await h2.rt.answer_review(n2, AnswerReviewRequest(answers=[text]), source="github", author="octocat")
            step = next(s for s in h2.record(n2).steps if s.node_name == "Not done?")
            assert step.review.answers == ["coder"]
            assert not any(c.startswith(("merge_pr", "close_pr", "close_issue")) for c in h2.gh.state.calls)
            await h2.rt.stop()
        await h.rt.stop()

    run(main())


def test_doubts_and_plain_deviations_go_on_to_the_end_and_show_in_the_pr(tmp_path):
    async def main():
        h, _spy, n = make(tmp_path, [coder(DOUBTS)])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and not any(s.node_name == "Not done?" for s in rec.steps)
        body = pr_of(h, n).body
        assert "Not verified" in body and "real iOS not tested" in body and "Deviations" in body and "Used a flex gap" in body
        await h.rt.stop()

    run(main())


def test_send_back_without_a_note_passes_the_parked_items_as_the_note(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["coder"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        coders = spy.prompts("coder")
        assert "Finish these, or explain why each can't be done" in coders[1] and "doesn't apply" in coders[1]
        await h.rt.stop()

        h2, spy2, n2, _rec2 = await parked(tmp_path / "p")
        await h2.rt.answer_review(n2, AnswerReviewRequest(answers=["planner"]))
        await wait_for(lambda: h2.record(n2).status == "succeeded")
        planners = spy2.prompts("planner")
        assert "Finish these" in planners[1] and "already exists on the branch" in planners[1]
        assert "Do not plan from scratch" in planners[1]
        await h2.rt.stop()

    run(main())


def test_wording_follows_the_signal(tmp_path):
    async def main():
        h, _spy, _n, rec = await parked(tmp_path)  # signal 2
        assert waiting(rec).review.nothing_fixed is False
        await h.rt.stop()
        only_tests = [{"match": {"role": "coder"}, "edits": [{"path": "tests/test_scraper.py", "content": "def test_x():\n    pass\n"}]}]
        h2, _spy2, _n2, rec2 = await parked(tmp_path / "b", only_tests, pr=False)  # signal 3
        assert waiting(rec2).review.nothing_fixed is True
        await h2.rt.stop()

    run(main())


def test_handoff_deviations_that_affect_a_criterion_park_and_an_empty_handoff_does_not(tmp_path):
    async def main():
        h, spy, n, rec = await parked(tmp_path, [coder(HANDOFF)])
        assert any("Skipped the live probe" in r for r in waiting(rec).review.reasons)
        assert waiting(rec).review.nothing_fixed is False
        await h.rt.stop()

        h2, _spy, n2 = make(tmp_path / "b", [coder('Done.\n\n```mifal-handoff\n{"deviations": [], "unsure": []}\n```')])
        await h2.rt.start()
        await h2.run_to_idle()
        assert h2.record(n2).status == "succeeded"
        assert not any(s.node_name == "Not done?" for s in h2.record(n2).steps)
        await h2.rt.stop()

    run(main())


def test_a_fix_ticket_with_a_tests_only_diff_parks_a_feature_ticket_does_not(tmp_path):
    only_tests = [{"match": {"role": "coder"}, "edits": [{"path": "tests/test_scraper.py", "content": "def test_x():\n    pass\n"}]}]

    async def main():
        h, spy, n, rec = await parked(tmp_path, only_tests, pr=False)
        assert any("only touches tests" in r for r in waiting(rec).review.reasons)
        await h.rt.stop()

        h2, _spy, n2 = make(tmp_path / "b", only_tests, title="Add tests for the scraper", pr=False)
        await h2.rt.start()
        await h2.run_to_idle()
        assert h2.record(n2).status == "succeeded"
        await h2.rt.stop()

    run(main())


# ---- #1066: sending back with a model and effort -----------------------------------------------------------


def coder_models(rec) -> list[tuple[str | None, str | None]]:
    return [(s.model, s.effort) for s in rec.steps if s.role == "coder"]


def test_a_coder_answer_with_a_model_sets_the_override_and_the_next_coder_step_runs_with_it(tmp_path):
    from mifal import model_override as mo

    async def main():
        h, spy, n, rec = await parked(tmp_path)
        assert mo.get_ticket(h.engine, n) == (None, None)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["coder"], note="Probe it", model="opus", effort="high"))
        assert mo.get_ticket(h.engine, n) == ("opus", "high")  # set before the run goes on
        await wait_for(lambda: h.record(n).status == "succeeded")
        rec = h.record(n)
        models = coder_models(rec)
        assert models[0][0] == "claude-sonnet-5-5" and models[-1] == ("claude-opus-5-5", "high") and len(models) == 2
        [change] = rec.model_changes
        assert change.by == "owner" and change.to.model == "opus" and change.to.effort == "high"
        assert change.first_step == [s for s in rec.steps if s.role == "coder"][-1].id
        assert "model_changes" in json.loads(h.paths.run_json(str(n), rec.seq).read_text())
        assert mo.take_pending(h.engine, n) == []  # consumed by that step
        await h.rt.stop()

    run(main())


def test_a_coder_answer_without_a_model_changes_nothing(tmp_path):
    from mifal import model_override as mo

    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["coder"], note="Probe it"))
        assert mo.get_ticket(h.engine, n) == (None, None) and mo.take_pending(h.engine, n) == []
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert h.record(n).model_changes == []
        assert len({m for m, _ in coder_models(h.record(n))}) == 1
        await h.rt.stop()

    run(main())


def test_a_model_on_another_choice_is_ignored(tmp_path):
    from mifal import model_override as mo

    async def main():
        h, spy, n, rec = await parked(tmp_path)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["merge"], model="opus", effort="max"))
        assert mo.get_ticket(h.engine, n) == (None, None) and mo.take_pending(h.engine, n) == []
        await h.rt.stop()

    run(main())


def test_send_back_with_a_model_sets_it_and_a_refused_send_back_leaves_none(tmp_path):
    from mifal import model_override as mo
    from mifal.runtime.engine import MoveRefused

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        await h.rt.pause()
        await h.rt.send_back(n, "change X <!-- mifal:fake -->", model="opus", effort="max")
        assert mo.get_ticket(h.engine, n) == ("opus", "max")
        [pending] = mo.take_pending(h.engine, n)
        assert pending.by == "owner" and pending.to.model == "opus" and pending.to.effort == "max"
        assert any(e["type"] == "model.changed" for e in h.events(n, 1))
        # a second send-back is refused (the first run is still queued): no override, no pending change
        with pytest.raises(MoveRefused):
            await h.rt.send_back(n, "again <!-- mifal:fake -->", model="sonnet", effort="low")
        assert mo.get_ticket(h.engine, n) == ("opus", "max") and mo.take_pending(h.engine, n) == []
        await h.rt.stop()

    run(main())
