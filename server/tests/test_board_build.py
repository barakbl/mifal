from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import Engine

from api_helpers import StubRuntime, add_issue, iso_ago, save_default_factory, step, write_run
from mifal.board import build_board, flow_columns
from mifal.config import Project
from mifal.db import create_tables, make_engine
from mifal.runtime.bus import EventBus
from mifal.schemas import PrRef, RunError


@pytest.fixture
def engine(project: Project) -> Engine:
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


@pytest.fixture
def runtime(project: Project, engine: Engine) -> StubRuntime:
    rt = StubRuntime(project, engine, EventBus())
    save_default_factory(project, engine)
    rt.active = "default"
    return rt


def cards_by_number(board):
    return {c.number: c for c in board.cards}


def test_default_template_columns(project, engine, runtime):
    board = build_board(project, engine, runtime)
    assert [c.title for c in board.columns] == [
        "Backlog", "Ready", "Planner", "Coder", "Run tests", "Lint", "All reviews · 4", "Done", "Failed",
    ]
    assert [c.id for c in board.columns[:2]] == ["backlog", "ready"]
    group = board.columns[6]
    assert group.kind == "group" and group.id == "group:n_join"
    assert group.node_ids == ["n_rev_code", "n_rev_ui", "n_rev_ux", "n_rev_sec"]
    coder = board.columns[3]
    assert (coder.id, coder.kind, coder.node_type) == ("node:n_code", "node", "agent")
    assert board.columns[4].node_type == "check"
    assert board.active_factory == "default" and board.repo == "acme/widgets"


def test_flow_columns_exclude_start_join_end(project, engine):
    factory = save_default_factory(project, engine)
    ids = [nid for c in flow_columns(factory) for nid in c.node_ids]
    assert "n_start" not in ids and "n_join" not in ids and "n_end" not in ids


def test_no_active_factory_only_fixed_columns(project, engine, runtime):
    runtime.active = None
    add_issue(engine, 1)
    board = build_board(project, engine, runtime)
    assert [c.id for c in board.columns] == ["backlog", "ready", "done", "failed"]
    assert board.active_factory is None and cards_by_number(board)[1].column == "backlog"


def test_missing_or_corrupt_active_factory_is_graceful(project, engine, runtime):
    runtime.active = "ghost"
    assert [c.id for c in build_board(project, engine, runtime).columns] == ["backlog", "ready", "done", "failed"]
    (project.factories_dir / "bad").mkdir()
    (project.factories_dir / "bad" / "factory.yaml").write_text("nodes: [")
    runtime.active = "bad"
    assert build_board(project, engine, runtime).active_factory is None


def test_placement_backlog_ready_and_closed(project, engine, runtime):
    add_issue(engine, 1)
    add_issue(engine, 2, labels=["mifal:ready"])
    add_issue(engine, 3, state="closed")
    board = build_board(project, engine, runtime)
    by = cards_by_number(board)
    assert by[1].column == "backlog" and by[2].column == "ready" and 3 not in by
    assert {c.id: c.count for c in board.columns}["ready"] == 1


def test_placement_per_run_state(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 10)  # queued
    write_run(project, engine, "10", 1, status="queued", factory=factory)
    add_issue(engine, 11)  # running in coder
    write_run(project, engine, "11", 1, status="running", factory=factory, active=["n_code"], started_at=iso_ago(30),
              steps=[step(1, "n_start", "Start", "start"), step(2, "n_plan", "Planner"),
                     step(3, "n_code", "Coder", status="running", started_at=iso_ago(10))])
    add_issue(engine, 12)  # succeeded
    write_run(project, engine, "12", 1, status="succeeded", factory=factory, pr=PrRef(number=5, url="https://pr/5"),
              duration_ms=1000, cost_usd=0.5)
    add_issue(engine, 13)  # failed
    write_run(project, engine, "13", 1, status="failed", factory=factory,
              error=RunError(reason="retries_exhausted", message="Run tests failed 4 times"))
    add_issue(engine, 14)  # cancelled
    write_run(project, engine, "14", 1, status="cancelled", factory=factory)
    add_issue(engine, 15, labels=["mifal:ready"])  # failed before, re-queued by label
    write_run(project, engine, "15", 1, status="failed", factory=factory)
    add_issue(engine, 16, state="closed")  # closed with a finished run
    write_run(project, engine, "16", 1, status="succeeded", factory=factory)

    by = cards_by_number(build_board(project, engine, runtime))
    assert by[10].column == "ready"
    assert by[11].column == "node:n_code"
    assert by[12].column == "done" and by[12].run.pr == PrRef(number=5, url="https://pr/5")
    assert by[13].column == "failed" and by[13].run.error.reason == "retries_exhausted"
    assert by[13].run.error.message == "Run tests failed 4 times"
    assert by[14].column == "failed"
    assert by[15].column == "ready"
    assert by[16].column == "done" and by[16].state == "closed"


def test_latest_run_wins(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 20)
    write_run(project, engine, "20", 1, status="failed", factory=factory)
    write_run(project, engine, "20", 2, status="succeeded", factory=factory)
    card = cards_by_number(build_board(project, engine, runtime))[20]
    assert card.column == "done" and card.run.seq == 2


def test_running_card_details(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 30)
    write_run(
        project, engine, "30", 1, status="running", factory=factory, active=["n_code"], started_at=iso_ago(42), cost_usd=0.3,
        steps=[step(1, "n_start", "Start", "start"), step(2, "n_plan", "Planner"),
               step(3, "n_code", "Coder"),
               step(4, "n_tests", "Run tests", "check", outcome="fail"),
               step(5, "n_code", "Coder", status="running", attempt=2, max_attempts=4, via_edge="e_tests_code")],
    )
    run = cards_by_number(build_board(project, engine, runtime))[30].run
    assert run.current == ["Coder"]
    assert run.attempt_label == "try 2/4"
    assert 41_000 <= run.duration_ms <= 60_000  # live elapsed
    assert run.cost_usd == 0.3 and run.branches == []


def test_group_column_branches_use_latest_wave(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 40)
    old = dict(group="g1")
    new = dict(group="g2")
    steps = [
        step(1, "n_rev_code", "Code review", verdict="request_changes", **old),
        step(2, "n_rev_ui", "UI review", verdict="approve", **old),
        step(3, "n_rev_ux", "UX review", verdict="approve", **old),
        step(4, "n_rev_sec", "Security review", verdict="approve", **old),
        step(5, "n_code", "Coder"),
        step(6, "n_rev_code", "Code review", verdict="approve", **new),
        step(7, "n_rev_ui", "UI review", status="running", **new),
        step(8, "n_rev_ux", "UX review", status="failed", **new),
    ]
    write_run(project, engine, "40", 1, status="running", factory=factory, active=["n_rev_ui"], steps=steps,
              started_at=iso_ago(5))
    card = cards_by_number(build_board(project, engine, runtime))[40]
    assert card.column == "group:n_join"
    got = {b.node_id: (b.status, b.verdict) for b in card.run.branches}
    assert got == {
        "n_rev_code": ("succeeded", "approve"),
        "n_rev_ui": ("running", None),
        "n_rev_ux": ("failed", None),
        "n_rev_sec": ("pending", None),
    }
    assert [b.name for b in card.run.branches][3] == "Security review"


def test_active_join_falls_back_to_last_column_step(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 50)
    write_run(project, engine, "50", 1, status="running", factory=factory, active=["n_join"], started_at=iso_ago(5),
              steps=[step(1, "n_tests", "Run tests", "check"), step(2, "n_rev_sec", "Security review", group="g")])
    assert cards_by_number(build_board(project, engine, runtime))[50].column == "group:n_join"


def test_feedback_pending_and_ordering(project, engine, runtime):
    factory = save_default_factory(project, engine)
    add_issue(engine, 60)
    write_run(project, engine, "60", 1, status="succeeded", factory=factory)
    write_run(project, engine, "60", 2, status="queued", factory=factory, kind="feedback")
    assert cards_by_number(build_board(project, engine, runtime))[60].feedback_pending is True

    since = lambda s: datetime(2026, 1, 1, 0, 0, s, tzinfo=timezone.utc)  # noqa: E731
    add_issue(engine, 71, labels=["mifal:ready"], ready_since=since(30))
    add_issue(engine, 72, labels=["mifal:ready"], ready_since=since(10))
    add_issue(engine, 73, labels=["mifal:ready"], queue_pos=2.0)
    add_issue(engine, 74, labels=["mifal:ready"], queue_pos=1.0)
    ready = [c.number for c in build_board(project, engine, runtime).cards if c.column == "ready"]
    assert ready[:4] == [74, 73, 72, 71]

    add_issue(engine, 81, updated_at="2026-03-01T00:00:00+00:00")
    add_issue(engine, 82, updated_at="2026-05-01T00:00:00+00:00")
    backlog = [c.number for c in build_board(project, engine, runtime).cards if c.column == "backlog"]
    assert backlog == [82, 81]


def test_board_with_many_issues_is_fast(project, engine, runtime):
    import time

    for n in range(1, 301):
        add_issue(engine, n, labels=["bug"])
    t = time.perf_counter()
    board = build_board(project, engine, runtime)
    assert len(board.cards) == 300 and time.perf_counter() - t < 1.0
