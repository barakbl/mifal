"""A hand edit of a mifal label on GitHub is a request (docs/workflows.md §4, docs/phase2.md §4): sync applies it like
the same UI action, or reverts it with a `<!-- mifal:label-reverted -->` comment. Local run state is the truth."""

from __future__ import annotations

import asyncio
import json
import subprocess

from engine_stubs import Harness, slow, wait_for
from sqlmodel import Session

from mifal.board import build_board
from mifal.db import IssueRow
from mifal.schemas import MoveIssueRequest as Move

MARKER = "<!-- mifal:label-reverted -->"


def run(coro):
    return asyncio.run(coro)


def row(h: Harness, n: int) -> IssueRow:
    with Session(h.engine) as s:
        r = s.get(IssueRow, n)
        s.expunge(r)
        return r


def coder_running(h: Harness, n: int):
    def pred():
        try:
            rec = h.record(n)
        except (FileNotFoundError, IndexError):
            return None
        return next((s for s in rec.steps if s.node_name == "Coder" and s.status == "running"), None)

    return pred


def cards(h: Harness, wf: str) -> dict[int, str]:
    return {c.number: c.column for c in build_board(h.project, h.engine, h.rt, wf).cards}


def comments(h: Harness, n: int) -> list[str]:
    return [c.body for c in h.gh.get_issue(n).comments if MARKER in c.body]


def label_calls(h: Harness, n: int) -> list[str]:
    return [c for c in h.gh._state.calls if c.startswith(("add_labels", "remove_labels")) and f" {n} " in c + " "]


def events(h: Harness, n: int, type_: str) -> list[dict]:
    return [e for e in h.events(n) if e["type"] == type_]


def test_claim_swap_during_a_run_is_reverted_with_one_comment(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))

        h.gh.remove_labels(n, ["mifal:wf:default"])
        h.gh.add_labels(n, ["mifal:wf:second"])
        await h.rt.sync_now()
        await h.rt.sync_now()

        labels = h.gh.labels_of(n)
        assert "mifal:wf:default" in labels and "mifal:wf:second" not in labels
        assert row(h, n).workflow_id == "default"
        assert cards(h, "default").get(n) is not None and cards(h, "second").get(n) is None
        found = comments(h, n)
        assert len(found) == 1
        assert f"#{n} is running in default" in found[0]
        assert "cancel the run or move it from the board" in found[0]
        ev = events(h, n, "label.request")
        assert len(ev) == 1 and "mifal:wf:second" in ev[0]["message"] and "reverted" in ev[0]["message"]

        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        assert "mifal:done" in h.gh.labels_of(n) and "mifal:wf:default" in h.gh.labels_of(n)
        assert cards(h, "second").get(n) is None
        await h.rt.stop()

    run(main())


def test_claim_swap_without_an_active_run_moves_like_the_ui(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"

        h.gh.remove_labels(n, ["mifal:wf:default"])
        h.gh.add_labels(n, ["mifal:wf:second"])
        await h.rt.sync_now()

        assert row(h, n).workflow_id == "second"
        labels = h.gh.labels_of(n)
        assert "mifal:wf:second" in labels and "mifal:wf:default" not in labels
        assert cards(h, "second").get(n) == "backlog"
        assert comments(h, n) == []
        ev = events(h, n, "label.request")
        assert len(ev) == 1 and "applied" in ev[0]["message"]
        await h.rt.stop()

    run(main())


def test_unknown_or_double_claim_label_keeps_the_local_claim(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)

        h.gh.add_labels(n, ["mifal:wf:ghost"])
        await h.rt.sync_now()
        assert "mifal:wf:ghost" not in h.gh.labels_of(n) and "mifal:wf:default" in h.gh.labels_of(n)
        assert len(comments(h, n)) == 1
        assert row(h, n).workflow_id == "default"

        h.gh.add_labels(n, ["mifal:wf:second"])  # two claim labels
        await h.rt.sync_now()
        labels = h.gh.labels_of(n)
        assert "mifal:wf:second" not in labels and "mifal:wf:default" in labels
        assert len(comments(h, n)) == 2
        assert row(h, n).workflow_id == "default"
        await h.rt.stop()

    run(main())


def test_removing_ready_cancels_a_queued_unstarted_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        a = h.issue(labels=())
        await h.rt.move_issue(a, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, a))
        b = h.issue(labels=())
        await h.rt.move_issue(b, Move(to="ready", workflow="default"))
        assert h.record(b).status == "queued"

        h.gh.remove_labels(b, ["mifal:ready"])
        await h.rt.sync_now()

        assert h.record(b).status == "cancelled"
        assert b not in cards(h, "default")  # no board now: it waits on the Triage page
        assert not any(x.startswith("mifal:wf:") for x in h.gh.labels_of(b))
        await h.rt.run_until_idle(60)
        assert h.record(b).status == "cancelled"
        assert h.record(a).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_removing_ready_does_not_touch_a_started_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        h.gh.remove_labels(n, ["mifal:ready"])  # already gone once the run started
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_status_labels_edited_by_hand_are_put_back(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        good = sorted(h.gh.labels_of(n))
        assert "mifal:done" in good

        h.gh.remove_labels(n, ["mifal:done"])
        h.gh.add_labels(n, ["mifal:failed", "mifal:in-progress"])
        before = len(label_calls(h, n))
        await h.rt.sync_now()
        assert sorted(h.gh.labels_of(n)) != good  # a first sighting waits one pass (the run may have just settled)
        await h.rt.sync_now()
        assert sorted(h.gh.labels_of(n)) == good
        assert len(label_calls(h, n)) - before == 2  # one add, one remove
        again = len(label_calls(h, n))
        await h.rt.sync_now()
        assert len(label_calls(h, n)) == again  # nothing differs: no call
        await h.rt.stop()

    run(main())


def test_status_labels_of_a_closed_issue_are_left_alone(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        h.gh.remove_labels(n, ["mifal:done"])
        h.gh.close_issue(n)
        before = len(label_calls(h, n))
        await h.rt.sync_now()
        assert "mifal:done" not in h.gh.labels_of(n)
        assert not any("mifal:done" in c for c in label_calls(h, n)[before:])  # only the claim label goes
        await h.rt.stop()

    run(main())


def test_labels_locked_reverts_hand_edits_but_honours_ready(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"labels_locked": True})
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)

        h.gh.add_labels(n, ["mifal:failed"])
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert "mifal:failed" not in h.gh.labels_of(n)
        assert len(comments(h, n)) == 1

        h.gh.add_labels(n, ["mifal:ready"])  # still a request to start
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)
        assert len(h.paths.list_seqs(str(n))) == 2
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_mifals_own_label_changes_are_not_reverted(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        for _ in range(3):
            await h.rt.sync_now()
        assert comments(h, n) == []
        assert events(h, n, "label.request") == []
        # a mutation in flight: its stale snapshot must not be corrected
        h.gh.add_labels(n, ["mifal:failed"])
        async with h.rt.issue_guard(n):
            await h.rt.sync_now()
        assert "mifal:failed" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_node_label_removed_or_swapped_by_hand_is_put_back(tmp_path):
    async def main():
        from mifal.home import open_home, save_global_settings
        from mifal.schemas import GlobalSettings

        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        home = open_home()  # the harness project has no home: give it the test's scratch one
        object.__setattr__(h.project, "home", home)
        save_global_settings(home, GlobalSettings(node_name="me", auto_take_authors=["x"]))
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        assert "mifal:node:me" in h.gh.labels_of(n)

        h.gh.remove_labels(n, ["mifal:node:me"])  # removed by hand
        h.gh.add_labels(n, ["mifal:node:other"])  # another node's label put on
        await h.rt.sync_now()
        nodes = [x for x in h.gh.labels_of(n) if x.startswith("mifal:node:")]
        assert nodes == ["mifal:node:me"]
        assert len(events(h, n, "label.request")) == 1
        await h.rt.stop()

    run(main())


def test_ensure_node_label_adds_mine_and_removes_foreign():
    from mifal.runtime.nodes import ensure_node_label

    class Gh:
        def __init__(self):
            self.calls = []

        def add_labels(self, n, labels):
            self.calls.append(("add", n, list(labels)))

        def remove_labels(self, n, labels):
            self.calls.append(("remove", n, list(labels)))

        def ensure_labels(self, labels):
            self.calls.append(("ensure",))

    g = Gh()
    assert ensure_node_label(g, 4, "a", ["mifal:node:a", "x"]) is False
    assert g.calls == []
    assert ensure_node_label(g, 4, "a", ["mifal:node:b", "x"]) is True
    assert ("remove", 4, ["mifal:node:b"]) in g.calls and ("add", 4, ["mifal:node:a"]) in g.calls


def _commit_on_main(h: Harness, name: str) -> None:
    def sh(*args):
        subprocess.run(args, cwd=h.root, check=True, capture_output=True)

    (h.root / name).write_text("later main commit\n")
    sh("git", "add", name)
    sh("git", "commit", "-m", f"add {name}")
    sh("git", "push", "origin", "main")


def test_rerun_of_a_finished_ticket_diffs_only_its_own_changes(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"

        _commit_on_main(h, "later.txt")
        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)

        rec = h.record(n)
        assert rec.seq == 2 and rec.status == "succeeded"
        diff = h.git.diff_patch(h.paths.worktree(str(n)), rec.base_sha)
        assert "later.txt" not in diff, diff
        await h.rt.stop()

    run(main())


def test_locked_does_not_adopt_a_claim_label_added_by_hand(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"labels_locked": True})
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.sync_now()  # the issue is known, unclaimed
        assert row(h, n).workflow_id is None
        h.gh.add_labels(n, ["mifal:wf:second"])
        await h.rt.sync_now()
        assert row(h, n).workflow_id is None
        assert "mifal:wf:second" not in h.gh.labels_of(n)
        assert len(comments(h, n)) == 1
        await h.rt.stop()

    run(main())


def test_unlocked_adopts_a_claim_label_added_by_hand(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.sync_now()
        h.gh.add_labels(n, ["mifal:wf:second"])
        await h.rt.sync_now()
        assert row(h, n).workflow_id == "second"
        assert comments(h, n) == []
        await h.rt.stop()

    run(main())


def test_label_revert_column_is_added_to_an_older_database(tmp_path):
    from sqlalchemy import text

    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "old.db")
    create_tables(engine)
    with engine.begin() as conn:  # an older file: the column does not exist yet
        conn.execute(text("ALTER TABLE issues DROP COLUMN label_revert_sig"))
    create_tables(engine)
    create_tables(engine)  # idempotent
    with engine.begin() as conn:
        cols = {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("issues")')}
    assert "label_revert_sig" in cols
