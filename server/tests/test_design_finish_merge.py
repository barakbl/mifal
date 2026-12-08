"""#508: a finished design with a docs PR stays claimed by its design workflow, so its card shows with the PR (not in
Backlog) and the merge tick queues the normal merge stage; the docs PR carries `mifal:risk:low` (medium when it holds
a file outside the design folder)."""

from __future__ import annotations

from test_design_finish import Calls, ready, request
from test_design_review import fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run

from mifal import merge_manager
from mifal.board import build_board
from mifal.db import IssueRow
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
