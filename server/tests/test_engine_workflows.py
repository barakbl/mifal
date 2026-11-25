"""Phase 4 engine behaviour: claims, bare-label routing, two workflows per repo, drain, feedback, old run dirs."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness, slow, wait_for
from sqlmodel import Session

from mifal.board import build_board
from mifal.db import IssueRow
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.engine import (
    ActivationFailed,
    IssueClaimedElsewhere,
    WorkflowInactive,
)
from mifal.schemas import MoveIssueRequest as Move
from mifal.schemas import RepoSettings, WorkflowGraph
from mifal.settings import save_repo_settings
from mifal.workflows import WorkflowNotFound, WorkflowStore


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


# ---- claims ------------------------------------------------------------------------------------


def test_ready_claims_for_workflow_and_records_version(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow="default")
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.sync_now()
        assert row(h, n).workflow_id is None and h.paths.list_seqs(str(n)) == []
        assert await h.rt.move_issue(n, Move(to="ready", workflow="second")) == "second"
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded" and rec.workflow_id == "second" and rec.workflow_version == 1
        assert row(h, n).workflow_id == "second" and "mifal:wf:second" in h.gh.labels_of(n)
        assert h.paths.run_workflow(str(n), 1).is_file()
        await h.rt.stop()

    run(main())


def test_ready_errors_claimed_elsewhere_inactive_unknown(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow="default")
        h.add_workflow("second", "mifal:go")
        h.add_workflow("idle", activate=False)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="second"))
        with pytest.raises(IssueClaimedElsewhere) as e:
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert e.value.owner == "second"
        m = h.issue(labels=())
        with pytest.raises(WorkflowInactive):
            await h.rt.move_issue(m, Move(to="ready", workflow="idle"))
        with pytest.raises(WorkflowNotFound):
            await h.rt.move_issue(m, Move(to="ready", workflow="ghost"))
        with pytest.raises(ValueError):
            await h.rt.move_issue(m, Move(to="ready"))
        assert h.paths.list_seqs(str(m)) == []
        await h.rt.stop()

    run(main())


def test_return_to_backlog_clears_claim_and_labels(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        assert await h.rt.move_issue(n, Move(to="backlog")) == "default"
        assert h.record(n).status == "cancelled"
        assert [x for x in h.gh.labels_of(n) if "risk" not in x] == []
        assert row(h, n).workflow_id is None
        await h.rt.sync_now()
        assert row(h, n).workflow_id is None and [x for x in h.gh.labels_of(n) if "risk" not in x] == []
        assert [c.number for c in build_board(h.project, h.engine, h.rt, "default").cards if c.column == "backlog"] == [n]
        await h.rt.stop()

    run(main())


def test_claim_issue_moves_to_other_workflow_without_a_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        await h.rt.claim_issue(n, "second")
        assert h.record(n).status == "cancelled" and h.paths.list_seqs(str(n)) == [1]
        assert [x for x in h.gh.labels_of(n) if "risk" not in x] == ["mifal:wf:second"]
        assert row(h, n).workflow_id == "second"
        await h.rt.sync_now()
        assert h.paths.list_seqs(str(n)) == [1] and row(h, n).workflow_id == "second"
        second = build_board(h.project, h.engine, h.rt, "second")
        card = next(c for c in second.cards if c.number == n)
        assert card.column == "backlog" and card.run is None  # the old run belongs to "default"
        assert n not in [c.number for c in build_board(h.project, h.engine, h.rt, "default").cards if c.workflow_id]
        with pytest.raises(WorkflowNotFound):
            await h.rt.claim_issue(n, "ghost")
        await h.rt.stop()

    run(main())


def test_closing_the_issue_ends_the_claim(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)
        h.gh.close_issue(n)
        await h.rt.sync_now()
        assert row(h, n).workflow_id is None and row(h, n).state == "closed"
        assert "mifal:wf:default" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_claim_labels_reconcile_both_ways(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        a = h.issue(labels=("mifal:wf:second",))  # label on GitHub sets the local claim
        b = h.issue(labels=())
        await h.rt.sync_now()
        assert row(h, a).workflow_id == "second" and h.paths.list_seqs(str(a)) == []
        with Session(h.engine) as s:  # a local claim without the label (migrated) gets the label
            r = s.get(IssueRow, b)
            r.workflow_id = "default"
            s.add(r)
            s.commit()
        await h.rt.sync_now()
        assert "mifal:wf:default" in h.gh.labels_of(b) and row(h, b).workflow_id == "default"
        assert {"mifal:wf:default", "mifal:wf:second"} <= set(h.gh.state.labels)  # created with ensure_labels
        assert h.gh.state.labels["mifal:wf:second"] == "bfdadc"
        await h.rt.stop()

    run(main())


# ---- bare trigger labels -------------------------------------------------------------------------


def test_bare_label_one_candidate_claims(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue(labels=("mifal:go",))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.workflow_id == "second" and rec.status == "succeeded"
        assert "mifal:wf:second" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_bare_label_several_candidates_use_the_default_workflow(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", created_at="2099-01-01T00:00:00+00:00")  # same trigger as default, created later
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).workflow_id == "default"  # no setting: the first active dev workflow
        save_repo_settings(h.project, RepoSettings(default_workflow="second"))
        m = h.issue()
        await h.run_to_idle()
        assert h.record(m).workflow_id == "second"  # the configured default
        await h.rt.stop()

    run(main())


def test_bare_label_several_candidates_without_default_needs_a_workflow(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None)
        h.add_workflow("alpha", type_id="input", created_at="2026-01-01T00:00:00+00:00")
        h.add_workflow("beta", type_id="input", created_at="2026-01-02T00:00:00+00:00")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == []
        assert row(h, n).needs_workflow and row(h, n).workflow_id is None
        card = next(c for c in build_board(h.project, h.engine, h.rt, "beta").cards if c.number == n)
        assert card.needs_workflow and card.column == "backlog"
        await h.rt.move_issue(n, Move(to="ready", workflow="beta"))  # choosing one resolves it
        await h.rt.run_until_idle(30)
        assert h.record(n).workflow_id == "beta" and not row(h, n).needs_workflow
        await h.rt.stop()

    run(main())


def test_bare_label_nobody_listens_is_left_alone(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=("mifal:unknown",))
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [] and not row(h, n).needs_workflow and row(h, n).workflow_id is None
        await h.rt.stop()

    run(main())


# ---- two workflows in one repo -------------------------------------------------------------------


def test_two_workflows_run_side_by_side_with_separate_boards(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 0.3)])
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        a = h.issue(labels=("mifal:ready",), taken=True)
        b = h.issue(labels=("mifal:go",), taken=True)
        c = h.issue(labels=())
        await h.rt.sync_now()
        await h.rt.run_until_idle(60)
        assert (h.record(a).workflow_id, h.record(b).workflow_id) == ("default", "second")
        d = build_board(h.project, h.engine, h.rt, "default")
        s = build_board(h.project, h.engine, h.rt, "second")
        assert {x.number: x.column for x in d.cards} == {a: "done", c: "backlog"}
        assert {x.number: x.column for x in s.cards} == {b: "done", c: "backlog"}
        assert d.workflow == "default" and s.workflow == "second"
        assert sorted(h.rt.status().active_workflows) == ["default", "second"]
        await h.rt.stop()

    run(main())


# ---- activation + drain --------------------------------------------------------------------------


def test_set_active_version_validates_and_publishes_events(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None)
        q = h.bus.subscribe()
        await h.rt.set_active_version("default", 1)
        assert [m.id for m in h.rt.active_workflows()] == ["default"]
        types = []
        while not q.empty():
            types.append(q.get_nowait()["type"])
        assert "workflows" in types and "board" in types and "runtime" in types
        store = WorkflowStore(h.project)
        v2 = store.publish("default", WorkflowGraph(), "broken")
        with pytest.raises(ActivationFailed) as e:
            await h.rt.set_active_version("default", v2.version)
        assert any(i.severity == "error" for i in e.value.issues)
        assert store.meta("default").active_version == 1  # nothing was written
        await h.rt.set_active_version("default", None)
        assert h.rt.status().needs_setup[0] == "no_active_workflow"

    run(main())


def test_deactivate_drains(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)], runtime_settings={"max_concurrent": 1})
        await h.rt.start()
        running = h.issue(labels=("mifal:ready",))
        await h.rt.sync_now()
        await wait_for(coder_running(h, running))
        queued = h.issue(labels=("mifal:ready",), taken=True)  # waits for the single slot
        await h.rt.sync_now()
        assert h.record(queued).status == "queued"
        done = h.issue(labels=())
        await h.rt.set_active_version("default", None)
        assert h.record(queued).status == "cancelled"
        assert row(h, queued).workflow_id is None and [x for x in h.gh.labels_of(queued) if "risk" not in x] == []
        assert h.record(running).status == "running" and row(h, running).workflow_id == "default"
        await h.rt.cancel_issue(running)
        await h.rt.sync_now()  # a finished/failed issue loses its claim too
        assert row(h, running).workflow_id is None and "mifal:wf:default" not in h.gh.labels_of(running)
        assert h.paths.list_seqs(str(running)) == [1]  # history stays
        assert h.paths.list_seqs(str(done)) == []
        with pytest.raises(WorkflowInactive):
            await h.rt.move_issue(done, Move(to="ready", workflow="default"))
        await h.rt.stop()

    run(main())


# ---- feedback ------------------------------------------------------------------------------------


def test_feedback_uses_current_active_version_and_its_target(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        store = WorkflowStore(h.project)
        graph = store.latest("default").graph.model_copy(deep=True)
        next(x for x in graph.nodes if x.type == "start").feedback_target = "n_plan"
        v2 = store.publish("default", graph, "feedback at the planner")
        await h.rt.set_active_version("default", v2.version)
        h.gh.add_review(h.gh.state.prs[0].number, "CHANGES_REQUESTED", author="alice", body="redo")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.seq == 2 and rec.workflow_version == 2
        assert rec.steps[0].node_name == "Planner", rec.error
        await h.rt.stop()

    run(main())


def test_feedback_skipped_with_note_when_workflow_inactive(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("second", "mifal:go")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.set_active_version("default", None)
        await h.rt.sync_now()
        h.gh.add_review(h.gh.state.prs[0].number, "CHANGES_REQUESTED", author="alice", body="redo")
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [1]
        assert any("not active" in b for b in h.gh.comment_bodies(n))
        n_comments = len(h.gh.comment_bodies(n))
        await h.run_to_idle()
        assert len(h.gh.comment_bodies(n)) == n_comments  # noted once
        await h.rt.stop()

    run(main())


# ---- phase-3 run folders -------------------------------------------------------------------------


def test_old_run_dir_with_factory_yaml_resumes_and_recovers(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "UX review"}, "error": "boom"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        # make run 1 look like a phase-3 run: factory.yaml, no workflow.yaml, no workflow ids
        wf = h.paths.run_workflow(str(n), 1)
        wf.rename(wf.with_name("factory.yaml"))
        rec = h.record(n)
        rec.workflow_id = rec.workflow_version = None
        (h.paths.run_json(str(n), 1)).write_text(rec.model_dump_json())
        assert h.paths.run_snapshot(str(n), 1).name == "factory.yaml"
        h.ports.agents = FakeAgentRunner(None)
        await h.rt.retry_issue(n, "resume")
        await h.rt.run_until_idle(30)
        new = h.record(n)
        assert new.status == "succeeded" and new.resume_of.seq == 1
        assert h.paths.run_workflow(str(n), 2).is_file()
        await h.rt.stop()

    run(main())


def test_old_run_dir_recovers_after_restart(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(coder_running(h, n))
        await h.rt.stop()
        wf = h.paths.run_workflow(str(n), 1)
        wf.rename(wf.with_name("factory.yaml"))
        h.ports.agents = FakeAgentRunner(None)
        rt2 = h.make_runtime()
        await rt2.start()
        await rt2.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        await rt2.stop()

    run(main())
