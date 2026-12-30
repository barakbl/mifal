"""Review loop (#213): approvals kept across fix rounds, one fix round when nothing is blocking."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness, reviewer
from mifal.runtime.status_comment import _step_line
from mifal.workflows import WorkflowStore
from test_engine_run import finding_rule


def run(coro):
    return asyncio.run(coro)


def configure(h: Harness, *, lean: bool = True, paths: dict[str, list[str]] | None = None) -> None:
    """Publish a new `default` version with the join setting and reviewer `paths`, and activate it."""
    store = WorkflowStore(h.project)
    graph = store.latest("default").graph.model_copy(deep=True)
    for node in graph.nodes:
        if node.type == "join":
            node.lean_review_rounds = lean
        if node.type == "agent" and paths and node.name in paths:
            node.paths = paths[node.name]
    store.set_active("default", store.publish("default", graph).version)


def steps_of(rec, name):
    return [s for s in rec.steps if s.node_name == name]


def test_old_workflow_without_the_key_defaults_on():
    from mifal.schemas import JoinNode

    assert JoinNode.model_validate({"id": "j", "type": "join", "name": "J", "position": {"x": 0, "y": 0}}).lean_review_rounds


def test_approvals_are_kept_in_the_fix_round(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1)])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [s.outcome for s in rec.steps if s.node_type == "join"] == ["fail", "pass"]
        code = steps_of(rec, "Code review")
        assert [s.status for s in code] == ["succeeded", "succeeded"]  # it asked for changes, so it ran again
        sec = steps_of(rec, "Security review")
        assert [s.status for s in sec] == ["succeeded", "skipped"]
        assert sec[1].summary == "Approved in round 1" and sec[1].approved_round == 1
        assert sec[1].verdict is None
        assert "Approved in round 1 (not re-run)" in _step_line(sec[1])
        body = h.gh.state.prs[0].body
        assert "Approved in round 1 (not re-run)" in body
        assert "### Nice to have" in body  # the approved round's nice-to-haves are still listed
        await h.rt.stop()

    run(main())


def test_approved_reviewer_runs_again_when_the_fix_touches_its_paths(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1)], keep_paths=True)
        configure(h, paths={"Security review": ["MIFAL_FAKE.md"], "Docs review": ["docs/**"]})
        # round 1 touches docs/ too; the round 2 fix only touches MIFAL_FAKE.md
        h.agents._rules.insert(0, {
            "match": {"node": "Coder", "attempt": 1},
            "text": "Implemented it.\n\nTouched both files.",
            "edits": [{"path": "MIFAL_FAKE.md", "append": "x\n"}, {"path": "docs/note.md", "append": "y\n"}],
        })
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [s.status for s in steps_of(rec, "Security review")] == ["succeeded", "succeeded"]  # fix touched its path
        docs = steps_of(rec, "Docs review")
        assert [s.status for s in docs] == ["succeeded", "skipped"] and docs[1].approved_round == 1
        await h.rt.stop()

    run(main())


def test_should_fix_only_gets_one_fix_round_then_delivers(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[finding_rule("Security review", "should_fix")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert [s.outcome for s in rec.steps if s.node_type == "join"] == ["fail", "fail"]
        assert len(steps_of(rec, "Coder")) == 2
        body = h.gh.state.prs[0].body
        assert "The single fix round left these should-fix items open" in body
        assert "Security review should_fix item" in body
        end = [s for s in rec.steps if s.node_type == "end"][0]
        assert "1 should-fix item open" in end.summary
        await h.rt.stop()

    run(main())


def test_blocking_keeps_the_loop(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Security review")])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.error.reason == "retries_exhausted"
        assert [s.outcome for s in rec.steps if s.node_type == "join"] == ["fail"] * 4
        await h.rt.stop()

    run(main())


def test_blocking_found_in_the_re_review_keeps_the_loop(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            finding_rule("Security review", "should_fix", attempt=1),
            reviewer("Security review", attempt=2),
            reviewer("Security review", attempt=3),
            reviewer("Security review", attempt=4),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert [s.outcome for s in rec.steps if s.node_type == "join"] == ["fail"] * 4
        assert rec.error.reason == "retries_exhausted"
        await h.rt.stop()

    run(main())


def test_setting_off_is_todays_behaviour(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1)])
        configure(h, lean=False)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert all(s.status != "skipped" and s.approved_round is None for s in steps_of(rec, "Security review"))
        assert len(steps_of(rec, "Security review")) == 2
        await h.rt.stop()

    run(main())


def test_setting_off_should_fix_runs_all_retries(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[finding_rule("Security review", "should_fix")])
        configure(h, lean=False)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert [s.outcome for s in rec.steps if s.node_type == "join"] == ["fail"] * 4
        assert "The review retries ran out" in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_rerun_reviews_runs_every_reviewer(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.rerun_reviews(n)
        await h.rt.run_until_idle()
        rec = h.record(n, 2)
        revs = [s for s in rec.steps if s.role == "reviewer"]
        assert len(revs) == 7 and all(s.status == "succeeded" and s.approved_round is None for s in revs)
        await h.rt.stop()

    run(main())


# ---- #1580: an old approval does not cover a big fix or changed criteria -------------------------------------------


def fix_rule(*edits: dict) -> dict:
    """The Coder's round 2 (the fix after Code review asked for changes) writes `edits`."""
    return {"match": {"node": "Coder", "attempt": 2}, "text": "Fixed it.\n\nDone.", "edits": list(edits)}


async def run_with_fix(tmp_path, *edits: dict):
    h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1), fix_rule(*edits)])
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    rec = h.record(n)
    assert rec.status == "succeeded", rec.error
    return h, n, rec


def test_a_big_fix_runs_the_approved_reviewers_again(tmp_path):
    async def main():
        h, n, rec = await run_with_fix(tmp_path, {"path": "src/big.py", "content": "x = 1\n" * 200})
        # Code review asked for changes in round 1, so it ran again anyway; Security review approved and would be kept
        second = steps_of(rec, "Security review")[1]
        assert second.status == "succeeded" and second.approved_round is None
        assert second.summary.startswith("Runs again: 200 lines changed since round 1 · "), second.summary
        events = [e["message"] for e in h.events(n) if e["type"] == "info"]
        assert any("Security review: Runs again: 200 lines changed since round 1" in m for m in events)
        await h.rt.stop()

    run(main())


def test_a_small_fix_is_still_skipped(tmp_path):
    async def main():
        h, n, rec = await run_with_fix(tmp_path, {"path": "src/small.py", "content": "x = 1\n" * 100})
        sec = steps_of(rec, "Security review")
        assert [s.status for s in sec] == ["succeeded", "skipped"] and sec[1].summary == "Approved in round 1"
        await h.rt.stop()

    run(main())


def test_tests_and_docs_do_not_make_a_fix_big(tmp_path):
    async def main():
        h, n, rec = await run_with_fix(
            tmp_path, {"path": "server/tests/test_big.py", "content": "x = 1\n" * 400},
            {"path": "docs/big.md", "content": "text\n" * 400}, {"path": "src/small.py", "content": "x = 1\n" * 10},
        )
        assert [s.status for s in steps_of(rec, "Security review")] == ["succeeded", "skipped"]
        await h.rt.stop()

    run(main())


def test_a_reviewer_with_paths_keeps_its_rule_for_a_big_fix(tmp_path):
    async def main():
        first = {"match": {"node": "Coder", "attempt": 1}, "text": "Implemented it.\n\nDone.", "edits": [{"path": "docs/note.md", "append": "y\n"}]}
        h = Harness(
            tmp_path, keep_paths=True,
            responses=[reviewer("Code review", attempt=1), first, fix_rule({"path": "src/big.py", "content": "x = 1\n" * 400})],
        )
        configure(h, paths={"Security review": ["docs/**"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        sec = steps_of(rec, "Security review")
        assert [s.status for s in sec] == ["succeeded", "skipped"]  # no change under its paths: kept, however big
        await h.rt.stop()

    run(main())


def test_a_big_fix_does_not_re_run_when_the_setting_is_off(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1), fix_rule({"path": "src/big.py", "content": "x = 1\n" * 400})])
        configure(h, lean=False)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        sec = steps_of(h.record(n), "Security review")
        assert [s.status for s in sec] == ["succeeded", "succeeded"] and not any(s.summary.startswith("Runs again") for s in sec)
        await h.rt.stop()

    run(main())
