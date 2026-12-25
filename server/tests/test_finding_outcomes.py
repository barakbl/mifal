"""What happened to every reviewer finding: the `findings` table, its outcomes and the follow-up link (#251)."""

from __future__ import annotations

import asyncio
import json

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal.config import load_project
from mifal.db import FindingRow, FollowUp, create_tables, make_engine
from mifal.runtime import finding_outcomes as fo
from mifal.runtime.finding_outcomes import changed_files, compute, normalise, record_run, sync_follow_up_outcomes
from mifal.runtime.paths import DIFF_PATCH, VERDICT_JSON, RuntimePaths
from mifal.schemas import RunRecord, StepRecord


def _f(severity: str, summary: str, file: str = "a.py") -> dict:
    return {"severity": severity, "summary": summary, "file": file, "line": 3}


def _review(attempt: int, findings: list[dict], verdict: str = "request_changes") -> dict:
    return {
        "match": {"node": "Code review", "attempt": attempt},
        "structured": {"verdict": verdict, "summary": "Code review read the whole diff and the tests", "findings": findings},
    }


def rows_of(engine, reviewer: str = "Code review") -> list[FindingRow]:
    with Session(engine) as s:
        return list(s.exec(select(FindingRow).where(FindingRow.reviewer == reviewer).order_by(
            FindingRow.round, FindingRow.ordinal)).all())


def test_normalise_and_changed_files():
    assert normalise("  The  Parser, drops   input!! ") == "the parser drops input"
    assert len(normalise("x" * 500)) == 120
    patch = "diff --git a/src/a.py b/src/a.py\nindex 1..2\n--- a/src/a.py\n+++ b/src/a.py\ndiff --git a/b.md b/b.md\n"
    assert changed_files(patch) == {"src/a.py", "b.md"}
    assert changed_files("") == set()


def test_each_outcome_over_review_rounds(tmp_path):
    """Round 1: one finding fixed, one raised again, a nice-to-have. The last round delivers with a should-fix open."""
    async def main():
        h = Harness(tmp_path, responses=[
            _review(1, [_f("blocking", "Fix the parser", "a.py"), _f("blocking", "Keep failing", "b.py"),
                        _f("nice_to_have", "Rename the helper", "c.py")]),
            {"match": {"node": "Coder", "attempt": 2}, "edits": [{"path": "a.py", "content": "fixed = 1\n"}]},
            _review(2, [_f("blocking", "Keep failing.", "b.py"), _f("should_fix", "Left open", "d.py")]),
            _review(3, [_f("should_fix", "Left open", "d.py")], verdict="approve"),
            _review(4, [_f("should_fix", "Left open", "d.py")], verdict="approve"),
        ])
        from mifal.workflows import WorkflowStore

        store = WorkflowStore(h.project)  # the lean review loop is off: the retries run out and the run delivers
        graph = store.latest("default").graph.model_copy(deep=True)
        for node in graph.nodes:
            if node.type == "join":
                node.lean_review_rounds = False
        store.set_active("default", store.publish("default", graph).version)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        got = [(r.round, r.summary, r.outcome) for r in rows_of(h.engine)]
        assert (1, "Fix the parser", "fixed") in got
        assert (1, "Keep failing", "raised_again") in got
        assert (1, "Rename the helper", "follow_up") in got
        assert (2, "Left open", "raised_again") in got
        last = max(r.round for r in rows_of(h.engine))
        assert [(r.summary, r.outcome) for r in rows_of(h.engine) if r.round == last] == [("Left open", "open_at_delivery")]
        # the nice-to-have is one row (the loop repeats it) linked to its follow-up
        nice = [r for r in rows_of(h.engine) if r.severity == "nice_to_have"]
        assert len(nice) == 1 and nice[0].follow_up_id is not None
        assert all(r.outcome_at is not None for r in rows_of(h.engine) if r.outcome)
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_run_leaves_findings_not_reached(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            _review(1, [_f("blocking", "Never fixed")]),
            {"match": {"node": "Coder", "attempt": 2}, "error": "boom"},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        assert ("Never fixed", "not_reached") in [(r.summary, r.outcome) for r in rows_of(h.engine)]
        await h.rt.stop()

    asyncio.run(main())


def test_the_findings_are_recorded_before_the_labels_are_touched_at_the_end_of_a_run(tmp_path, monkeypatch):
    """A label update that raises must not skip the record (the backfill is one-time): `_finish` records first."""
    from mifal.runtime.executor import RunExecutor

    order: list[str] = []
    real_labels, real_record = RunExecutor._apply_labels, fo.record_run

    async def labels(self, make_change):
        if self.record.status == "failed":  # `_finish` has set the final status
            order.append("labels")
        await real_labels(self, make_change)

    def record(engine, paths, rec):
        if rec.status == "failed":
            order.append("record")
        return real_record(engine, paths, rec)

    monkeypatch.setattr(RunExecutor, "_apply_labels", labels)
    monkeypatch.setattr(fo, "record_run", record)

    async def main():
        h = Harness(tmp_path, responses=[
            _review(1, [_f("blocking", "Never fixed")]),
            {"match": {"node": "Coder", "attempt": 2}, "error": "boom"},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        assert order and order[0] == "record" and "labels" in order
        assert ("Never fixed", "not_reached") in [(r.summary, r.outcome) for r in rows_of(h.engine)]
        await h.rt.stop()

    asyncio.run(main())


def make_run(tmp_path, status: str, steps: list[tuple[str, str, str, list[dict]]]) -> tuple[RunRecord, RuntimePaths]:
    """steps: (id, role, node, items). A reviewer's items are its findings, a coder's the files its diff changed."""
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    paths = RuntimePaths(project)
    recs = []
    for i, (sid, role, node, items) in enumerate(steps, 1):
        d = paths.step_dir("5", 1, sid)
        d.mkdir(parents=True, exist_ok=True)
        if role == "reviewer":
            (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": items}))
        elif items:
            (d / DIFF_PATCH).write_text("".join(f"diff --git a/{x['file']} b/{x['file']}\n" for x in items))
        recs.append(StepRecord(id=sid, index=i, node_id=node.lower().replace(" ", "-"), node_type="agent",
                               node_name=node, role=role, status="succeeded"))  # type: ignore[arg-type]
    return RunRecord(ticket="5", seq=1, kind="issue", status=status, steps=recs,
                     created_at="2026-12-01T00:00:00+00:00"), paths  # type: ignore[arg-type]


def test_compute_skips_missing_verdicts_and_matches_by_file_and_summary(tmp_path):
    rec, paths = make_run(tmp_path, "succeeded", [
        ("01-code-review", "reviewer", "Code review", [_f("blocking", "Fix A"), _f("should_fix", "No file", "")]),
        ("02-coder", "coder", "Coder", [{"file": "a.py"}]),
        ("03-code-review", "reviewer", "Code review", [_f("should_fix", "no  file!", "")]),
        ("04-ui-review", "reviewer", "UI review", []),
    ])
    (paths.step_dir("5", 1, "04-ui-review") / VERDICT_JSON).unlink()  # an old run: no verdict file
    rows = compute(rec, paths)
    by = {(r["round"], r["summary"]): r["outcome"] for r in rows}
    assert by[(1, "Fix A")] == "fixed"
    assert by[(1, "No file")] == "raised_again"  # same file (none) and normalised summary
    assert by[(2, "no  file!")] == "open_at_delivery"
    assert not [r for r in rows if r["reviewer"] == "UI review"]


def test_compute_open_run_has_no_outcome_yet(tmp_path):
    rec, paths = make_run(tmp_path, "running", [("01-code-review", "reviewer", "Code review", [_f("blocking", "Open")])])
    assert [r["outcome"] for r in compute(rec, paths)] == [None]
    rec.status = "cancelled"
    assert [r["outcome"] for r in compute(rec, paths)] == ["not_reached"]


def test_record_run_is_repeatable_and_keeps_outcome_time(tmp_path):
    rec, paths = make_run(tmp_path, "succeeded", [("01-code-review", "reviewer", "Code review", [_f("blocking", "X")])])
    engine = make_engine(paths.project.db_path)
    create_tables(engine)
    assert record_run(engine, paths, rec) == 1
    first = rows_of(engine)[0]
    assert record_run(engine, paths, rec) == 1
    again = rows_of(engine)
    assert len(again) == 1 and again[0].outcome_at == first.outcome_at and again[0].id == first.id


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def _seed_pair(c, summary: str) -> tuple[int, int]:
    with Session(ctx_of(c).engine) as s:
        fu = FollowUp(summary=summary, reviewer="Code review", run_ticket="7", run_seq=1, step_id="01-code-review")
        s.add(fu)
        s.commit()
        s.refresh(fu)
        f = FindingRow(run_ticket="7", run_seq=1, round=1, step_id="01-code-review", reviewer="Code review", ordinal=0,
                       severity="nice_to_have", summary=summary, outcome="follow_up", follow_up_id=fu.id)
        s.add(f)
        s.commit()
        s.refresh(f)
        return fu.id, f.id


def _outcome(c, finding_id: int) -> str | None:
    with Session(ctx_of(c).engine) as s:
        return s.get(FindingRow, finding_id).outcome


def test_closing_a_follow_up_updates_its_finding(client):
    fu, f = _seed_pair(client, "close me")
    assert client.post(f"{R}/follow-ups/{fu}/close").status_code == 200
    assert _outcome(client, f) == "closed"


def test_a_follow_up_linked_to_a_ticket_updates_its_finding(client):
    fu, f = _seed_pair(client, "ticket me")
    body = {"ids": [fu], "issue_number": 12, "issue_url": "https://example.test/12"}
    assert client.post(f"{R}/follow-ups/link", json=body).status_code == 200
    assert _outcome(client, f) == "ticket"


def test_sync_follows_a_follow_up_state(client):
    fu, f = _seed_pair(client, "sync me")
    with Session(ctx_of(client).engine) as s:
        row = s.get(FollowUp, fu)
        row.status = "ticket"
        s.add(row)
        s.commit()
    sync_follow_up_outcomes(ctx_of(client).engine, [fu])
    assert _outcome(client, f) == "ticket"
    sync_follow_up_outcomes(ctx_of(client).engine, [])  # nothing to do, no error
    assert fo.ACCEPTED_OUTCOMES == ("fixed", "ticket")


def test_a_ticket_that_closes_stays_accepted(client):
    fu, f = _seed_pair(client, "ticket then done")
    with Session(ctx_of(client).engine) as s:
        row = s.get(FollowUp, fu)
        row.status, row.ticket_number = "closed", 12  # sync.py closes the follow-up when its ticket closes
        s.add(row)
        s.commit()
    sync_follow_up_outcomes(ctx_of(client).engine, [fu])
    assert _outcome(client, f) == "ticket"
    assert fo.follow_up_state("closed", None) == "closed"
    assert fo.follow_up_state("closed", 12) == "ticket"


def _outcomes(tmp_path, steps, status="succeeded"):
    rec, paths = make_run(tmp_path, status, steps)
    return {(r["round"], r["summary"]): r["outcome"] for r in compute(rec, paths)}, rec, paths


def test_fixed_in_another_file_and_in_the_same_file(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("blocking", "Parser drops input", "a.py"), _f("should_fix", "Config is ignored", "b.py")]),
        ("02-c", "coder", "Coder", [{"file": "a.py"}, {"file": "z.py"}]),
        ("03-r", "reviewer", "Code review", []),
    ])
    assert by[(1, "Parser drops input")] == "fixed"
    assert by[(1, "Config is ignored")] == "fixed"  # the Coder changed other files only


def test_repeated_by_number_counts_the_severity_order(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("nice_to_have", "Rename it", "c.py"), _f("should_fix", "Retry is unbounded", "a.py"),
                                              _f("blocking", "Crash on empty input", "b.py")]),
        ("02-c", "coder", "Coder", [{"file": "z.py"}]),
        ("03-r", "reviewer", "Code review", [{**_f("blocking", "Something else entirely", "q.py"), "repeats": 1}]),
        ("04-r", "reviewer", "Code review", []),
    ])
    # "Your previous review" lists blocking first: number 1 is the crash, 2 the retry
    assert by[(1, "Crash on empty input")] == "raised_again"
    assert by[(1, "Retry is unbounded")] == "fixed"


def test_an_invalid_repeats_number_is_ignored(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("blocking", "Parser drops input", "a.py")]),
        ("02-c", "coder", "Coder", [{"file": "z.py"}]),
        ("03-r", "reviewer", "Code review", [{**_f("blocking", "Other thing", "q.py"), "repeats": 7}]),
    ])
    assert by[(1, "Parser drops input")] == "fixed"


def test_still_not_fixed_without_a_number_is_a_repeat(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("should_fix", "The retry loop in http.py is unbounded", "a.py")]),
        ("02-c", "coder", "Coder", [{"file": "z.py"}]),
        ("03-r", "reviewer", "Code review", [_f("should_fix", "Still not fixed: the retry loop in http.py is unbounded", "a.py")]),
    ])
    assert by[(1, "The retry loop in http.py is unbounded")] == "raised_again"


def test_an_opening_with_unrelated_wording_is_raised_again(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("should_fix", "The retry loop is unbounded", "a.py")]),
        ("02-c", "coder", "Coder", [{"file": "a.py"}]),
        ("03-r", "reviewer", "Code review", [_f("should_fix", "Not fixed: guard missing around the lock", "a.py")]),
    ])
    assert by[(1, "The retry loop is unbounded")] == "raised_again"


def test_a_different_spec_requirement_is_not_a_repeat(tmp_path):
    tpl = "[%s] Cannot verify. Name the evidence that would show it is met."
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Spec review", [{**_f("should_fix", tpl % "R3"), "file": None}]),
        ("02-c", "coder", "Coder", [{"file": "z.py"}]),
        ("03-r", "reviewer", "Spec review", [{**_f("should_fix", tpl % "R5"), "file": None}]),
    ])
    assert by[(1, tpl % "R3")] == "fixed"


def test_dropped_without_a_change_is_withdrawn(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("should_fix", "Naming is odd", "a.py")]),
        ("02-r", "reviewer", "Code review", []),
    ])
    assert by[(1, "Naming is odd")] == "withdrawn"


def test_raised_in_the_last_round_is_open_at_delivery(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("should_fix", "Naming is odd", "a.py")]),
    ])
    assert by[(1, "Naming is odd")] == "open_at_delivery"


def test_a_finding_without_a_file_is_fixed_when_code_changed(tmp_path):
    by, *_ = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("blocking", "Docs are missing", "")]),
        ("02-c", "coder", "Coder", [{"file": "z.py"}]),
        ("03-r", "reviewer", "Code review", []),
    ])
    assert by[(1, "Docs are missing")] == "fixed"


def test_run_1356_two_findings_fixed_in_other_files_then_approved(tmp_path):
    by, rec, paths = _outcomes(tmp_path, [
        ("01-r", "reviewer", "Code review", [_f("should_fix", "Cap is not applied", "server/a.py"),
                                              _f("should_fix", "Docs say the old thing", "docs/x.md")]),
        ("02-c", "coder", "Coder", [{"file": "server/b.py"}]),
        ("03-r", "reviewer", "Code review", [_f("should_fix", "Cap is still not applied in the new path", "server/b.py")]),
        ("04-c", "coder", "Coder", [{"file": "server/c.py"}]),
        ("05-r", "reviewer", "Code review", []),
    ])
    assert by[(1, "Cap is not applied")] == "fixed"
    assert by[(1, "Docs say the old thing")] == "fixed"
    assert not [v for k, v in by.items() if v == "open_at_delivery"]
