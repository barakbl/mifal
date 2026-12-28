from __future__ import annotations

from timing import limit

import json
from datetime import datetime, timezone

import api_helpers
import pytest
from api_helpers import StubRuntime, iso_ago, save_workflow, step, write_run
from sqlalchemy import Engine
from sqlmodel import Session

from mifal.board import WorkflowInactive, flow_columns
from mifal.board import build_board as _build_board
from mifal.config import Project
from mifal.db import IssueRow, create_tables, make_engine
from mifal.runtime.bus import EventBus
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import Overlap, PrRef, RunError, StepReview
from mifal.workflows import WorkflowNotFound, WorkflowStore


@pytest.fixture
def engine(project: Project) -> Engine:
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


@pytest.fixture
def runtime(project: Project, engine: Engine) -> StubRuntime:
    rt = StubRuntime(project, engine, EventBus())
    save_workflow(project, engine, activate=True)
    return rt


build_board = _build_board


def add_issue(engine, number, *, workflow_id: str | None = "default", needs_workflow: bool = False, **kw):
    """Like api_helpers.add_issue, but claimed by `workflow_id` (None = unclaimed)."""
    api_helpers.add_issue(engine, number, **kw)
    with Session(engine) as s:
        row = s.get(IssueRow, number)
        row.workflow_id, row.needs_workflow = workflow_id, needs_workflow
        s.add(row)
        s.commit()


def cards_by_number(board):
    return {c.number: c for c in board.cards}


def test_default_template_columns(project, engine, runtime):
    board = build_board(project, engine, runtime, "default")
    assert [c.title for c in board.columns] == [
        "Backlog", "Ready", "Planner", "Research", "Net first", "Coder", "Review", "Lint", "Typecheck", "Run tests", "Contract tests", "Safety net check", "All reviews · 7", "Merge", "Failed",
    ]
    assert [c.id for c in board.columns[:2]] == ["backlog", "ready"]
    assert (board.columns[6].id, board.columns[6].kind) == ("review", "review")
    group = board.columns[12]
    assert group.kind == "group" and group.id == "group:n_join"
    assert group.node_ids == ["n_rev_code", "n_rev_ui", "n_rev_ux", "n_rev_sec", "n_rev_docs", "n_rev_mig", "n_rev_spec"]
    coder = board.columns[5]
    assert (coder.id, coder.kind, coder.node_type) == ("node:n_code", "node", "agent")
    assert (board.columns[3].id, board.columns[3].node_type) == ("node:n_research", "research")
    assert board.columns[7].node_type == "check"
    assert (board.columns[13].id, board.columns[13].kind) == ("done", "done")
    assert board.workflow == "default" and board.workflow_version == 1 and board.repo == "acme/widgets"


def test_non_dev_board_titles_the_column_merge(project, engine):
    save_workflow(project, engine, "intake", type_id="input", activate=True)
    board = build_board(project, engine, StubRuntime(project, engine, EventBus()), "intake")
    done = [c for c in board.columns if c.kind == "done"]
    assert [(c.id, c.title) for c in done] == [("done", "Merge")]


def test_flow_columns_exclude_start_join_end(project, engine):
    factory = save_workflow(project, engine, activate=True)
    ids = [nid for c in flow_columns(factory) for nid in c.node_ids]
    assert "n_start" not in ids and "n_join" not in ids and "n_end" not in ids


def test_inactive_or_unknown_workflow_has_no_board(project, engine, runtime):
    WorkflowStore(project).set_active("default", None)
    with pytest.raises(WorkflowInactive):
        build_board(project, engine, runtime, "default")
    with pytest.raises(WorkflowNotFound):
        build_board(project, engine, runtime, "ghost")
    WorkflowStore(project).set_active("default", 1)
    (WorkflowStore(project).dir("default") / "versions" / "v1.yaml").write_text("nodes: [")
    with pytest.raises(WorkflowInactive):  # an unusable active version
        build_board(project, engine, runtime, "default")


def test_placement_backlog_ready_and_closed(project, engine, runtime):
    add_issue(engine, 1, workflow_id="default")
    add_issue(engine, 2, labels=["mifal:ready"])
    add_issue(engine, 3, state="closed")
    board = build_board(project, engine, runtime, "default")
    by = cards_by_number(board)
    assert by[1].column == "backlog" and by[2].column == "ready" and 3 not in by
    assert {c.id: c.count for c in board.columns}["ready"] == 1


def test_placement_per_run_state(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 10)  # queued
    write_run(project, engine, "10", 1, status="queued", workflow=factory, workflow_id="default", workflow_version=1)
    add_issue(engine, 11)  # running in coder
    write_run(project, engine, "11", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1, active=["n_code"], started_at=iso_ago(30),
              steps=[step(1, "n_start", "Start", "start"), step(2, "n_plan", "Planner"),
                     step(3, "n_code", "Coder", status="running", started_at=iso_ago(10))])
    add_issue(engine, 12)  # succeeded
    write_run(project, engine, "12", 1, status="succeeded", workflow=factory, workflow_id="default", workflow_version=1, pr=PrRef(number=5, url="https://pr/5"),
              duration_ms=1000, cost_usd=0.5)
    add_issue(engine, 13)  # failed
    write_run(project, engine, "13", 1, status="failed", workflow=factory, workflow_id="default", workflow_version=1,
              error=RunError(reason="retries_exhausted", message="Run tests failed 4 times"))
    add_issue(engine, 14)  # cancelled after it started
    write_run(project, engine, "14", 1, status="cancelled", workflow=factory, workflow_id="default", workflow_version=1, started_at=iso_ago(60))
    add_issue(engine, 17)  # cancelled before it started (held in Backlog): the run does not decide the column
    write_run(project, engine, "17", 1, status="cancelled", workflow=factory, workflow_id="default", workflow_version=1)
    add_issue(engine, 15, labels=["mifal:ready"])  # failed before, re-queued by label
    write_run(project, engine, "15", 1, status="failed", workflow=factory, workflow_id="default", workflow_version=1)
    add_issue(engine, 16, state="closed")  # closed with a finished run
    write_run(project, engine, "16", 1, status="succeeded", workflow=factory, workflow_id="default", workflow_version=1)

    by = cards_by_number(build_board(project, engine, runtime, "default"))
    assert by[10].column == "ready"
    assert by[11].column == "node:n_code"
    assert by[12].column == "done" and by[12].run.pr == PrRef(number=5, url="https://pr/5")
    assert by[13].column == "failed" and by[13].run.error.reason == "retries_exhausted"
    assert by[13].run.error.message == "Run tests failed 4 times"
    assert by[14].column == "failed"
    assert by[17].column == "backlog" and by[17].run is None
    assert by[15].column == "ready"
    assert by[16].column == "done" and by[16].state == "closed"


def test_latest_run_wins(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 20)
    write_run(project, engine, "20", 1, status="failed", workflow=factory, workflow_id="default", workflow_version=1)
    write_run(project, engine, "20", 2, status="succeeded", workflow=factory, workflow_id="default", workflow_version=1)
    card = cards_by_number(build_board(project, engine, runtime, "default"))[20]
    assert card.column == "done" and card.run.seq == 2


def test_running_card_details(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 30)
    write_run(
        project, engine, "30", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1, active=["n_code"], started_at=iso_ago(42), cost_usd=0.3,
        steps=[step(1, "n_start", "Start", "start"), step(2, "n_plan", "Planner"),
               step(3, "n_code", "Coder"),
               step(4, "n_tests", "Run tests", "check", outcome="fail"),
               step(5, "n_code", "Coder", status="running", attempt=2, max_attempts=4, via_edge="e_tests_code")],
    )
    run = cards_by_number(build_board(project, engine, runtime, "default"))[30].run
    assert run.current == ["Coder"]
    assert run.attempt_label == "try 2/4"
    assert run.duration_ms >= 41_000  # live elapsed: started 42 s ago, so at least this much
    assert run.cost_usd == 0.3 and run.branches == []


@pytest.mark.perf
def test_running_card_duration_is_live_elapsed(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 30)
    write_run(project, engine, "30", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1,
              active=["n_code"], started_at=iso_ago(42), steps=[step(1, "n_code", "Coder", status="running")])
    run = cards_by_number(build_board(project, engine, runtime, "default"))[30].run
    assert 41_000 <= run.duration_ms <= limit(60_000)


def test_group_column_branches_use_latest_wave(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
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
    write_run(project, engine, "40", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1, active=["n_rev_ui"], steps=steps,
              started_at=iso_ago(5))
    card = cards_by_number(build_board(project, engine, runtime, "default"))[40]
    assert card.column == "group:n_join"
    got = {b.node_id: (b.status, b.verdict) for b in card.run.branches}
    assert got == {
        "n_rev_code": ("succeeded", "approve"),
        "n_rev_ui": ("running", None),
        "n_rev_ux": ("failed", None),
        "n_rev_sec": ("pending", None),
        "n_rev_docs": ("pending", None),
        "n_rev_mig": ("pending", None),
        "n_rev_spec": ("pending", None),
    }
    assert [b.name for b in card.run.branches][3] == "Security review"


def test_active_join_falls_back_to_last_column_step(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 50)
    write_run(project, engine, "50", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1, active=["n_join"], started_at=iso_ago(5),
              steps=[step(1, "n_tests", "Run tests", "check"), step(2, "n_rev_sec", "Security review", group="g")])
    assert cards_by_number(build_board(project, engine, runtime, "default"))[50].column == "group:n_join"


def test_feedback_pending_and_ordering(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 60)
    write_run(project, engine, "60", 1, status="succeeded", workflow=factory, workflow_id="default", workflow_version=1)
    write_run(project, engine, "60", 2, status="queued", workflow=factory, workflow_id="default", workflow_version=1, kind="feedback")
    assert cards_by_number(build_board(project, engine, runtime, "default"))[60].feedback_pending is True

    since = lambda s: datetime(2026, 1, 1, 0, 0, s, tzinfo=timezone.utc)  # noqa: E731
    add_issue(engine, 71, labels=["mifal:ready"], ready_since=since(30))
    add_issue(engine, 72, labels=["mifal:ready"], ready_since=since(10))
    add_issue(engine, 73, labels=["mifal:ready"], queue_pos=2.0)
    add_issue(engine, 74, labels=["mifal:ready"], queue_pos=1.0)
    ready = [c.number for c in build_board(project, engine, runtime, "default").cards if c.column == "ready"]
    assert ready[:4] == [74, 73, 72, 71]

    add_issue(engine, 81, updated_at="2026-03-01T00:00:00+00:00")
    add_issue(engine, 82, updated_at="2026-05-01T00:00:00+00:00")
    backlog = [c.number for c in build_board(project, engine, runtime, "default").cards if c.column == "backlog"]
    assert backlog == [82, 81]


#: 4 measured, with slack; far below 300 issues, so a query per issue fails it
STATEMENT_BOUND = 6


def test_board_with_many_issues_runs_a_bounded_number_of_statements(project, engine, runtime):
    """Not seconds: the number of SQL statements must not grow with the issues (no N+1)."""
    from sqlalchemy import event

    for n in range(1, 301):
        add_issue(engine, n, labels=["bug"])
    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        board = build_board(project, engine, runtime, "default")
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(board.cards) == 300
    assert len(statements) <= STATEMENT_BOUND, f"{len(statements)} statements for 300 issues"


@pytest.mark.perf
def test_board_with_many_issues_is_fast(project, engine, runtime):
    import time

    for n in range(1, 301):
        add_issue(engine, n, labels=["bug"])
    t = time.perf_counter()
    board = build_board(project, engine, runtime, "default")
    assert len(board.cards) == 300 and time.perf_counter() - t < limit(1.0)


def test_two_workflows_have_separate_boards(project, engine, runtime):
    save_workflow(project, engine, "second", activate=True)
    wf = save_workflow(project, engine, "default", activate=True)
    add_issue(engine, 1, workflow_id="default", labels=["mifal:ready"])
    add_issue(engine, 2, workflow_id="second")  # claimed, no run yet: its Backlog
    add_issue(engine, 3, workflow_id=None)  # unclaimed: on the Triage page only (#522)
    add_issue(engine, 4, workflow_id="second", state="closed")  # closed, no run: gone
    write_run(project, engine, "5", 1, status="succeeded", workflow=wf, workflow_id="second", workflow_version=1)
    add_issue(engine, 5, workflow_id="second")
    a = cards_by_number(build_board(project, engine, runtime, "default"))
    b = cards_by_number(build_board(project, engine, runtime, "second"))
    assert set(a) == {1} and a[1].column == "ready" and a[1].workflow_id == "default"
    assert set(b) == {2, 5} and b[2].column == "backlog" and b[5].column == "done" and b[2].workflow_id == "second"


def test_run_of_another_workflow_is_not_this_boards_history(project, engine, runtime):
    wf = save_workflow(project, engine, "default", activate=True)
    save_workflow(project, engine, "second", activate=True)
    add_issue(engine, 7, workflow_id="second")  # moved here after failing in "default"
    write_run(project, engine, "7", 1, status="failed", workflow=wf, workflow_id="default", workflow_version=1)
    card = cards_by_number(build_board(project, engine, runtime, "second"))[7]
    assert card.column == "backlog" and card.run is None


def test_an_unclaimed_ticket_is_in_no_backlog_unless_the_board_says_backlog_all(project, engine, runtime):
    save_workflow(project, engine, "second", activate=True)
    add_issue(engine, 1, workflow_id=None)
    add_issue(engine, 2, workflow_id="default")
    assert set(cards_by_number(build_board(project, engine, runtime, "default"))) == {2}
    assert cards_by_number(build_board(project, engine, runtime, "second")) == {}
    WorkflowStore(project).update_meta("second", backlog="all")
    assert set(cards_by_number(build_board(project, engine, runtime, "second"))) == {1}
    assert set(cards_by_number(build_board(project, engine, runtime, "default"))) == {2}


def test_filter_labels_narrow_unclaimed_backlog_only(project, engine, runtime):
    WorkflowStore(project).update_meta("default", filter_labels=["area:ui"], backlog="all")
    add_issue(engine, 1, workflow_id=None, labels=["area:ui", "bug"])
    add_issue(engine, 2, workflow_id=None, labels=["bug"])
    add_issue(engine, 3, workflow_id="default", labels=["bug"])  # claimed: always shown
    assert set(cards_by_number(build_board(project, engine, runtime, "default"))) == {1, 3}


def test_needs_workflow_flag_on_unclaimed_card(project, engine, runtime):
    add_issue(engine, 1, workflow_id=None, labels=["mifal:ready"], needs_workflow=True)
    card = cards_by_number(build_board(project, engine, runtime, "default"))[1]
    assert card.needs_workflow and card.column == "backlog"


def _block(engine, number: int, blockers: list[dict]) -> None:
    with Session(engine) as s:
        row = s.get(IssueRow, number)
        row.blocked_by_json = json.dumps(blockers)
        row.blocked_open = sum(1 for b in blockers if b["state"] == "open")
        s.add(row)
        s.commit()


def _ref(number: int, state: str = "open", repo: str = "acme/widgets") -> dict:
    return {"repo": repo, "number": number, "state": state, "url": f"https://github.com/{repo}/issues/{number}", "title": f"B{number}"}


def test_blocked_cards_show_open_blockers_and_waiting_state(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 90, labels=["mifal:ready"])
    write_run(project, engine, "90", 1, status="queued", workflow=factory, workflow_id="default", workflow_version=1)
    _block(engine, 90, [_ref(5), _ref(6, "closed"), _ref(3, repo="other/repo")])
    add_issue(engine, 91)  # a Backlog issue shows the chip but is not "waiting"
    _block(engine, 91, [_ref(5)])
    add_issue(engine, 92, labels=["mifal:ready"])
    write_run(project, engine, "92", 1, status="queued", workflow=factory, workflow_id="default", workflow_version=1)
    _block(engine, 92, [_ref(6, "closed")])  # all closed: nothing to show
    cards = cards_by_number(build_board(project, engine, runtime, "default"))
    assert cards[90].column == "ready" and cards[90].blocked_waiting is True
    assert [(b.repo, b.number) for b in cards[90].blocked_by] == [("acme/widgets", 5), ("other/repo", 3)]
    assert cards[91].blocked_by[0].number == 5 and cards[91].blocked_waiting is False
    assert cards[92].blocked_by == [] and cards[92].blocked_waiting is False
    assert cards[90].dependency_loop is False


def test_a_started_run_is_not_waiting_on_its_blockers(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 93, labels=["mifal:ready"])
    write_run(project, engine, "93", 1, status="running", workflow=factory, workflow_id="default", workflow_version=1,
              active=["n_code"], started_at=iso_ago(5))
    _block(engine, 93, [_ref(5)])
    card = cards_by_number(build_board(project, engine, runtime, "default"))[93]
    assert card.blocked_by and card.blocked_waiting is False


def test_dependency_loop_flags_both_cards(project, engine, runtime):
    save_workflow(project, engine, activate=True)
    for n in (70, 71, 72):
        add_issue(engine, n)
    _block(engine, 70, [_ref(71)])
    _block(engine, 71, [_ref(70)])
    _block(engine, 72, [_ref(70)])  # blocked by a loop member, but not part of it
    cards = cards_by_number(build_board(project, engine, runtime, "default"))
    assert cards[70].dependency_loop and cards[71].dependency_loop
    assert not cards[72].dependency_loop
    # a closed blocker is no loop
    _block(engine, 71, [_ref(70, "closed")])
    cards = cards_by_number(build_board(project, engine, runtime, "default"))
    assert not cards[70].dependency_loop and not cards[71].dependency_loop


def test_overlap_badge_shows_on_both_cards_while_both_are_open(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 80, labels=["mifal:ready"])
    add_issue(engine, 81, labels=["mifal:ready"])
    rec = write_run(project, engine, "80", 1, status="running", workflow=factory, workflow_id="default",
                    workflow_version=1, active=["n_code"], started_at=iso_ago(5))
    rec.overlaps = [Overlap(ticket=81, files=["engine.py"], kind="touches_same_code")]
    save_record(RuntimePaths(project), rec)
    write_run(project, engine, "81", 1, status="running", workflow=factory, workflow_id="default",
              workflow_version=1, active=["n_code"], started_at=iso_ago(5))
    cards = cards_by_number(build_board(project, engine, runtime, "default"))
    assert cards[80].overlaps == [81] and cards[81].overlaps == [80]
    with Session(engine) as s:  # the other ticket closes: no badge any more
        row = s.get(IssueRow, 81)
        row.state = "closed"
        s.add(row)
        s.commit()
    cards = cards_by_number(build_board(project, engine, runtime, "default"))
    assert cards[80].overlaps == []


def test_a_card_at_planner_questions_says_why_net_first_failed(project, engine, runtime):
    factory = save_workflow(project, engine, activate=True)
    add_issue(engine, 60)
    steps = [
        step(1, "n_net_first", "Net first", "check", status="failed", check_kind="net_first", summary="Two surfaces have no test"),
        step(2, "n_ask", "Planner questions", "review", status="waiting", review=StepReview(kind="questions", questions=["Which?"])),
    ]
    write_run(project, engine, "60", 1, status="waiting", workflow=factory, workflow_id="default", workflow_version=1, active=["n_ask"],
              steps=steps, started_at=iso_ago(5))
    card = cards_by_number(build_board(project, engine, runtime, "default"))[60]
    assert card.run.review.kind == "questions"
    assert card.run.review.net_first == "Two surfaces have no test"
    steps[0].status = "succeeded"
    write_run(project, engine, "60", 1, status="waiting", workflow=factory, workflow_id="default", workflow_version=1, active=["n_ask"],
              steps=steps, started_at=iso_ago(5))
    card = cards_by_number(build_board(project, engine, runtime, "default"))[60]
    assert card.run.review.net_first is None


# --- #852: tests_in: ci -> no Tests node column, GitHub CI and "Merge" stay -------------------------------


def _ci_graph(project, engine):
    from mifal.schemas import CheckNode
    from mifal.templates import add_ci_node

    graph = api_helpers.default_graph(project, engine)
    graph = add_ci_node(graph) or graph
    for n in graph.nodes:
        if isinstance(n, CheckNode) and n.id == "n_tests":
            n.check_kind = "test"
    return graph


def _set_tests_in(project, value):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(project, RepoSettings(tests_in=value))


def test_tests_in_ci_hides_only_the_tests_column(project, engine, runtime):
    graph = _ci_graph(project, engine)
    save_workflow(project, engine, "cigraph", graph=graph, activate=True)
    _set_tests_in(project, "local")
    local = build_board(project, engine, runtime, "cigraph")
    assert {"node:n_ci", "node:n_tests"} <= {c.id for c in local.columns}
    assert [c.title for c in local.columns if c.kind == "done"] == ["Merge"]
    assert local.tests_in == "local"

    _set_tests_in(project, "ci")
    board = build_board(project, engine, runtime, "cigraph")
    ids = {c.id for c in board.columns}
    assert "node:n_ci" in ids and "node:n_tests" not in ids
    assert board.tests_in == "ci"
    done = [c for c in board.columns if c.kind == "done"]
    assert [c.title for c in done] == ["Merge"]
    assert board.columns[-2] is done[0] and board.columns[-1].kind == "failed"
    # agents and groups stay
    assert "node:n_code" in ids and any(c.kind == "group" for c in board.columns)


def test_a_card_in_a_hidden_column_brings_the_column_back(project, engine, runtime):
    graph = _ci_graph(project, engine)
    save_workflow(project, engine, "cigraph", graph=graph, activate=True)
    _set_tests_in(project, "ci")
    add_issue(engine, 31, workflow_id="cigraph")
    write_run(project, engine, "31", 1, status="running", workflow=graph, workflow_id="cigraph", workflow_version=1, active=["n_tests"],
              started_at=iso_ago(30),
              steps=[step(1, "n_start", "Start", "start"), step(2, "n_tests", "Run tests", "check", status="running", started_at=iso_ago(5))])
    board = build_board(project, engine, runtime, "cigraph")
    assert "node:n_tests" in {c.id for c in board.columns}
    assert cards_by_number(board)[31].column == "node:n_tests"
    assert next(c for c in board.columns if c.id == "node:n_tests").count == 1


def test_the_card_of_a_ci_step_that_waits_for_main_says_so():
    from mifal.board import _ci_line
    from mifal.schemas import StepRecord, WaitingOn

    ci = StepRecord(id="09-ci", index=9, node_id="ci", node_type="check", node_name="GitHub CI", check_kind="ci", status="running",
                    ci_checks=[3, 3])
    assert _ci_line(ci) == "Waiting for CI, 3 of 3"
    ci.waiting_on = WaitingOn(kind="main", sha="7aec988", since="2026-12-26T10:00:00+00:00")
    assert _ci_line(ci) == "Waiting for main: it has the same failure"
