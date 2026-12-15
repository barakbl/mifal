"""#508: a finished design with a docs PR stays claimed by its design workflow, so its card shows with the PR (not in
Backlog) and the merge tick queues the normal merge stage; the docs PR carries `mifal:risk:low` (medium when it holds
a file outside the design folder)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from test_design_finish import Calls, own_requirements, ready, request  # noqa: F401  (autouse fixture)
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from engine_stubs import wait_for

from mifal import merge_manager
from mifal.api import design_routes
from mifal.schemas import MergeRules
from mifal.board import build_board
from mifal.db import IssueRow
from mifal.workflows import claim_label
from mifal import templates
from sqlmodel import Session


async def finished(tmp_path, outside: list[str] | None = None):
    h, studio, rv, fin, n = await ready(tmp_path)
    h.pr_labels = []  # the fake GitHub has no "issue" behind a PR number: record what is asked of it
    real_add = h.gh.add_labels

    def add_labels(number, labels):
        h.pr_labels.append((number, list(labels)))
        real_add(number, labels)

    h.gh.add_labels = add_labels
    if outside:
        orig = h.gh.list_pr_files
        h.gh.list_pr_files = lambda num: [*orig(num), *outside]
    res = await fin.finish(n, request("t1"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
    assert res.closed and res.pr is not None
    return h, n, res


def test_the_finished_design_stays_claimed_and_its_card_is_not_in_backlog(tmp_path):
    async def main():
        h, n, res = await finished(tmp_path)
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id == "design"
        board = build_board(h.project, h.engine, h.rt, "design")
        card = next(c for c in board.cards if c.number == n)
        assert card.column != "backlog" and card.column == "done"
        assert card.run is not None and card.run.pr is not None and card.run.pr.number == res.pr.number
        assert merge_manager._has_finished_pr(h.engine, n)
        await h.rt.stop()

    run(main())


def test_the_docs_pr_carries_the_low_risk_label(tmp_path):
    async def main():
        h, n, res = await finished(tmp_path)
        assert (res.pr.number, ["mifal:risk:low"]) in h.pr_labels
        assert "mifal:risk:low" in h.gh.labels_of(n)
        assert h.record(n).risk.level == "low"
        await h.rt.stop()

    run(main())


def test_a_file_outside_the_design_folder_makes_it_medium(tmp_path):
    async def main():
        h, n, res = await finished(tmp_path, outside=["server/src/x.py"])
        assert (res.pr.number, ["mifal:risk:medium"]) in h.pr_labels
        assert (res.pr.number, ["mifal:risk:low"]) not in h.pr_labels
        assert h.record(n).risk.level == "medium"
        await h.rt.stop()

    run(main())


def test_the_claim_label_stays_on_the_github_issue(tmp_path):
    async def main():
        h, n, res = await finished(tmp_path)
        assert claim_label("design") in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def blocked_open(h, number: int) -> int:
    with Session(h.engine) as s:
        return s.get(IssueRow, number).blocked_open


def test_the_merge_tick_queues_the_stage_and_the_merged_design_unblocks_its_tickets(tmp_path, monkeypatch):
    async def main():
        monkeypatch.setattr(merge_manager, "enabled", lambda project: True)
        h, n, res = await finished(tmp_path)
        merge_manager.set_rules(h.engine, "design", MergeRules(auto_authors=[h.gh.get_issue(n).author]))
        out = await asyncio.to_thread(merge_manager.run, h.project, h.engine, h.rt, "design")
        assert [(o.number, o.outcome) for o in out.outcomes] == [(n, "merging")]
        await wait_for(lambda: not h.rt._stages)
        assert merge_manager.merge_states(h.engine) == {n: "merged"}
        assert next(p for p in h.gh._state.prs if p.number == res.pr.number).state == "merged"
        (ticket,) = [t for t, blockers in h.gh._state.blocked_by.items() if n in blockers]
        await h.rt.sync_now()
        assert blocked_open(h, ticket) == 1
        h.gh.close_issue(n)  # GitHub closes the design issue on the merge (`Closes #n`); the fake does not
        await h.rt.sync_now()
        assert blocked_open(h, ticket) == 0  # the ticket's gate is lifted, so its run can start
        await h.rt.stop()

    run(main())


def test_a_review_rule_shows_the_card_as_waiting_to_be_marked_reviewed_never_in_backlog(tmp_path, monkeypatch):
    async def main():
        monkeypatch.setattr(merge_manager, "enabled", lambda project: True)
        h, n, res = await finished(tmp_path)
        author = h.gh.get_issue(n).author
        merge_manager.set_rules(h.engine, "design", MergeRules(levels={"low": "review"}, auto_authors=[author]))
        out = await asyncio.to_thread(merge_manager.run, h.project, h.engine, h.rt, "design")
        assert [(o.number, o.outcome) for o in out.outcomes] == [(n, "needs_review")]
        assert "waiting for a person to mark the task reviewed" in out.outcomes[0].detail
        card = next(c for c in build_board(h.project, h.engine, h.rt, "design").cards if c.number == n)
        assert card.column != "backlog" and card.run is not None and card.run.pr is not None
        assert not h.rt._stages  # no stage starts until someone marks it reviewed
        await h.rt.stop()

    run(main())


def test_a_design_workflow_from_the_template_behaves_the_same_without_delivering(tmp_path):
    """The fix lives in the finish code, not in the template: the end node still has `deliver: false`, so a design
    workflow made before this change (an unchanged copy of the template) is covered by the tests above."""

    async def main():
        h, n, res = await finished(tmp_path)
        end = next(node for node in templates.load_template("design", {}).nodes if node.type == "end")
        assert end.deliver is False
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id == "design"
        await h.rt.stop()

    run(main())


def test_the_split_editor_offers_only_dev_workflows_and_defaults_to_the_first(monkeypatch):
    def metas(*pairs):
        return [SimpleNamespace(id=i, type=t) for i, t in pairs]

    def finisher(active):
        runtime = SimpleNamespace(active_workflows=lambda: active, ports=SimpleNamespace(git=None))
        store = SimpleNamespace(active=lambda i: None, latest=lambda i: None)
        request = SimpleNamespace(state=SimpleNamespace(ctx=SimpleNamespace(runtime=runtime, workflows=store)))
        monkeypatch.setattr(design_routes, "_reviewer", lambda r: SimpleNamespace(b=None, studio=None))
        return design_routes._finisher(request)

    f = finisher(metas(("design", "design"), ("dev1", "dev"), ("dev2", "dev")))
    assert f.workflows == ["dev1", "dev2"] and f.default_workflow == "dev1"
    f = finisher(metas(("design", "design"), ("other", "research")))  # no dev workflow: all active ones
    assert f.workflows == ["design", "other"]
