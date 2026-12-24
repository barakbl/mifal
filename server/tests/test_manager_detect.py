"""The board manager's detection (#410, docs/manager.md): problems, stable keys, resolving, the setting."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import add_issue, ctx_of, save_workflow, step, write_run
from sqlmodel import Session, select

from mifal import attention as attention_mod
from mifal import merge_manager as mm
from mifal.db import IssueRow, ManagerEventRow, ManagerProblemRow
from mifal.runtime.engine import Runtime
from mifal.runtime.manager import detect, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import MergeOutcome, PrRef, RepoSettings, RunError, StepReview
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

NOW = datetime.now(timezone.utc)


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def ctx(client):
    c = ctx_of(client)
    save_workflow(c.project, c.engine, "default", activate=True)
    return c


@pytest.fixture
def rt(ctx):
    """A real Runtime with no loops: the test drives `sweep_once` itself, with a fake clock and the attention list."""
    r = Runtime(ctx.project, ctx.engine, ctx.bus, loops=False)
    r.manager_clock = Clock()
    r.manager_attention = lambda: attention_mod._ticket_items(ctx, "test")  # noqa: SLF001
    return r


def turn_on(ctx, on: bool = True) -> None:
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=on)))


def issue(ctx, number: int, *, ready_since: datetime | None = None, **kw) -> None:
    add_issue(ctx.engine, number, ready_since=ready_since)
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, number)
        row.author, row.workflow_id = "owner", "default"
        for k, v in kw.items():
            setattr(row, k, v)
        s.add(row)
        s.commit()


def run(ctx, number: int, seq: int, status: str, *, pr: int | None = None, error: str | None = None, steps=None,
        started: str | None = None, finished: str | None = None, waiting_step: str | None = None,
        waiting_since: str | None = None):
    rec = write_run(
        ctx.project, ctx.engine, str(number), seq, status=status, workflow_id="default", workflow_version=1,
        error=RunError(reason=error, message="x") if error else None, started_at=started or ago(60), steps=steps,
        pr=PrRef(number=pr, url="u", state="open") if pr else None,
    )
    rec.finished_at = finished
    rec.waiting_step, rec.waiting_since = waiting_step, waiting_since
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    return rec


def problems(ctx, kind: str | None = None, state: str | None = None) -> list[ManagerProblemRow]:
    return [p for p in store.list_problems(ctx.engine, state) if kind is None or p.kind == kind]


def event_kinds(ctx) -> list[str]:
    return [e.kind for e in reversed(store.list_events(ctx.engine))]


# ---- attention items -----------------------------------------------------------------------------


def test_attention_items_become_problems_with_stable_keys(ctx, rt, monkeypatch):
    monkeypatch.setattr(mm, "enabled", lambda project: True)
    turn_on(ctx)
    issue(ctx, 1)
    run(ctx, 1, 1, "failed", finished=ago(5), error="boom")
    issue(ctx, 2)
    run(ctx, 2, 1, "waiting", waiting_step="01-review-plan", waiting_since=ago(3),
        steps=[step(1, "n1", "Review plan", "review", status="waiting", review=StepReview(kind="questions"))])
    issue(ctx, 3)
    run(ctx, 3, 1, "succeeded", finished=ago(30), pr=42)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="merge_failed", detail="boom")])
    mm.write_stage(ctx.engine, 3, {"status": "failed", "pr": 42, "head": "h1", "n": 2, "run_seq": 1,
                                   "detail": "boom", "summary": "Tests failed on the merge", "finished_at": ago(10)})

    sweep_once(rt)
    first = {p.kind: p for p in problems(ctx)}
    assert set(first) == {"run_failed", "question", "merge_failed"}
    assert {k: p.ticket for k, p in first.items()} == {"run_failed": 1, "question": 2, "merge_failed": 3}
    assert all(p.state == "open" for p in first.values())

    rt.manager_clock.now = NOW + timedelta(minutes=5)
    sweep_once(rt)
    again = problems(ctx)
    assert sorted(p.key for p in again) == sorted(p.key for p in first.values())  # no duplicates, same keys
    assert all(p.last_seen > first[p.kind].last_seen and p.first_seen == first[p.kind].first_seen for p in again)
    assert event_kinds(ctx).count("detected") == 3  # the second sweep logged nothing new


def test_problem_resolves_when_the_cause_is_gone(ctx, rt):
    turn_on(ctx)
    issue(ctx, 1)
    run(ctx, 1, 1, "failed", finished=ago(5), error="boom")
    sweep_once(rt)
    [p] = problems(ctx, "run_failed")
    assert p.state == "open"
    run(ctx, 1, 1, "running")  # the run resumed
    sweep_once(rt)
    [p] = problems(ctx, "run_failed")
    assert p.state == "resolved"
    assert event_kinds(ctx) == ["detected", "resolved"]
    run(ctx, 1, 1, "failed", finished=ago(1), error="boom")  # the same cause comes back: same key, open again
    sweep_once(rt)
    assert [(q.key, q.state) for q in problems(ctx)] == [(p.key, "open")]


def test_an_ignored_problem_stays_ignored(ctx, rt):
    turn_on(ctx)
    issue(ctx, 1)
    run(ctx, 1, 1, "failed", finished=ago(5), error="boom")
    sweep_once(rt)
    with Session(ctx.engine) as s:
        row = s.exec(select(ManagerProblemRow)).one()
        row.state = "ignored"
        s.add(row)
        s.commit()
    sweep_once(rt)
    assert [p.state for p in problems(ctx)] == ["ignored"]


# ---- the new detectors ---------------------------------------------------------------------------


def test_red_ci_pr_with_no_active_run_is_detected(ctx, rt):
    turn_on(ctx)
    issue(ctx, 5)
    run(ctx, 5, 1, "succeeded", finished=ago(30), pr=50)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=5, pr=50, outcome="checks", detail="CI failed: lint, unit.")],
                         head="abc123")
    sweep_once(rt)
    [p] = problems(ctx, "red_ci")
    assert p.ticket == 5 and "lint, unit" in p.summary
    key = p.key
    sweep_once(rt)
    assert [q.key for q in problems(ctx, "red_ci")] == [key]
    # a merge stage is running: the merge manager is on it
    mm.write_stage(ctx.engine, 5, {"status": "running", "pr": 50, "head": "abc123", "n": 1, "run_seq": 1})
    sweep_once(rt)
    assert [q.state for q in problems(ctx, "red_ci")] == ["resolved"]


def test_red_ci_is_not_a_problem_while_a_run_is_active(ctx, rt):
    turn_on(ctx)
    issue(ctx, 5)
    run(ctx, 5, 1, "succeeded", finished=ago(30), pr=50)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=5, pr=50, outcome="checks", detail="CI failed: lint.")])
    run(ctx, 5, 2, "running")  # the feedback run
    assert detect.detect_red_ci(_ctx(ctx, rt)) == []


def _ctx(ctx, rt, free: int = 1) -> detect.DetectCtx:
    return detect.DetectCtx(repo_id="test", engine=ctx.engine, index=rt.index, now=rt.manager_clock(), free_slots=free)


def history(ctx, node_id: str, name: str, minutes: float) -> None:
    run(ctx, 90, 1, "succeeded", finished=ago(100),
        steps=[step(1, node_id, name, "agent", duration_ms=int(minutes * 60_000))])


def test_a_step_running_three_times_its_usual_time_is_stuck(ctx, rt):
    turn_on(ctx)
    issue(ctx, 7)
    history(ctx, "n2", "Coder", 10)
    run(ctx, 7, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(31))])
    sweep_once(rt)
    [p] = problems(ctx, "stuck_step")
    assert p.ticket == 7 and "Coder" in p.summary


def test_a_step_under_twenty_minutes_or_under_three_times_is_not_stuck(ctx, rt):
    issue(ctx, 7)
    history(ctx, "n2", "Coder", 1)
    run(ctx, 7, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(19))])
    assert detect.detect_stuck_steps(_ctx(ctx, rt)) == []  # 19 x the usual time, but under 20 minutes
    issue(ctx, 8)
    history(ctx, "n3", "Tests", 10)
    run(ctx, 8, 1, "running", steps=[step(1, "n3", "Tests", "agent", status="running", started_at=ago(25))])
    assert detect.detect_stuck_steps(_ctx(ctx, rt)) == []  # 25 min, but under 3 x 10 min


def test_a_step_without_history_is_not_stuck(ctx, rt):
    issue(ctx, 7)
    run(ctx, 7, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(300))])
    assert detect.detect_stuck_steps(_ctx(ctx, rt)) == []


def _stalled_ctx(ctx, rt, snap):
    c = _ctx(ctx, rt)
    c.progress_of = (lambda record, st: snap) if snap is not None else None
    return c


def _running_tests(ctx, number: int = 11) -> None:
    issue(ctx, number)
    run(ctx, number, 1, "running", steps=[step(1, "n3", "Tests", "agent", status="running", started_at=ago(40))])


def _snap(minutes: float, **kw):
    return {"state": "running", "has_counts": True, "last_move_at": ago(minutes), "current": "tests/x.py::t",
            "done": 2400, "failed": 0, "total": 2462, **kw}


def test_a_tests_step_with_no_finished_test_for_ten_minutes_is_stalled(ctx, rt):
    _running_tests(ctx)
    assert detect.detect_stalled_tests(_stalled_ctx(ctx, rt, _snap(9))) == []
    [p] = detect.detect_stalled_tests(_stalled_ctx(ctx, rt, _snap(11)))
    assert p.kind == "stuck_step" and p.ticket == 11
    assert "tests/x.py::t" in p.summary and "11 min" in p.summary


def test_a_waiting_or_countless_or_unknown_progress_is_not_stalled(ctx, rt):
    _running_tests(ctx)
    assert detect.detect_stalled_tests(_stalled_ctx(ctx, rt, _snap(30, state="waiting"))) == []
    assert detect.detect_stalled_tests(_stalled_ctx(ctx, rt, _snap(30, has_counts=False))) == []
    assert detect.detect_stalled_tests(_stalled_ctx(ctx, rt, None)) == []


def test_sweep_raises_a_stalled_tests_problem(ctx, rt, monkeypatch):
    from mifal.runtime import progress

    turn_on(ctx)
    _running_tests(ctx)
    monkeypatch.setattr(progress, "snapshot", lambda *a, **k: _snap(12))
    sweep_once(rt)
    assert any("no test finished" in p.summary for p in problems(ctx, "stuck_step"))


def test_a_ready_card_idle_for_two_hours_with_free_slots_is_detected(ctx, rt):
    turn_on(ctx)
    issue(ctx, 9, ready_since=NOW - timedelta(hours=3))
    issue(ctx, 10, ready_since=NOW - timedelta(hours=1))
    sweep_once(rt)
    assert [p.ticket for p in problems(ctx, "idle_card")] == [9]
    assert detect.detect_idle_cards(_ctx(ctx, rt, free=0)) == []  # no free slot: the card waits for a good reason


def test_a_waiting_card_older_than_twelve_hours_is_idle(ctx, rt):
    issue(ctx, 11)
    run(ctx, 11, 1, "waiting", waiting_step="01-review-plan", waiting_since=(NOW - timedelta(hours=13)).isoformat(),
        started=(NOW - timedelta(hours=14)).isoformat())
    issue(ctx, 12)
    run(ctx, 12, 1, "waiting", waiting_step="01-review-plan", waiting_since=(NOW - timedelta(hours=11)).isoformat())
    assert [p.ticket for p in detect.detect_idle_cards(_ctx(ctx, rt, free=0))] == [11]


def failing(i: int, ids: list[str], node: str = "n4"):
    return step(i, node, "Run tests", "check", status="failed", new_failed_tests=ids, summary="failed")


def test_three_identical_failures_in_one_run_are_a_loop(ctx, rt):
    turn_on(ctx)
    issue(ctx, 13)
    run(ctx, 13, 1, "running", steps=[failing(1, ["t::a"]), failing(2, ["t::a"]), failing(3, ["t::a"])])
    sweep_once(rt)
    [p] = problems(ctx, "loop")
    assert p.ticket == 13 and "t::a" in p.summary


def test_different_failures_are_not_a_loop(ctx, rt):
    issue(ctx, 13)
    run(ctx, 13, 1, "running", steps=[failing(1, ["t::a"]), failing(2, ["t::b"]), failing(3, ["t::a"])])
    assert detect.detect_loops(_ctx(ctx, rt)) == []


def test_the_same_failure_reason_on_two_runs_is_a_loop(ctx, rt):
    issue(ctx, 14)
    run(ctx, 14, 1, "failed", finished=ago(50), error="no_changes")
    run(ctx, 14, 2, "failed", finished=ago(5), error="no_changes")
    [p] = detect.detect_loops(_ctx(ctx, rt))
    assert p.ticket == 14 and p.detail["reason"] == "same_reason"


def test_cause_key_is_stable_and_depends_on_each_part():
    base = detect.cause_key("loop", 1, 2, "h", ["b", "a"])
    assert base == detect.cause_key("loop", 1, 2, "h", ["a", "b"])
    assert len({base, detect.cause_key("red_ci", 1, 2, "h", ["a", "b"]), detect.cause_key("loop", 2, 2, "h", ["a", "b"]),
                detect.cause_key("loop", 1, 3, "h", ["a", "b"]), detect.cause_key("loop", 1, 2, "x", ["a", "b"]),
                detect.cause_key("loop", 1, 2, "h", ["a"])}) == 6


# ---- the setting ---------------------------------------------------------------------------------


def test_with_the_manager_off_nothing_is_detected_or_written(ctx, rt):
    issue(ctx, 1)
    run(ctx, 1, 1, "failed", finished=ago(5), error="boom")
    assert sweep_once(rt) is None
    with Session(ctx.engine) as s:
        assert s.exec(select(ManagerProblemRow)).all() == [] and s.exec(select(ManagerEventRow)).all() == []
    turn_on(ctx)
    assert sweep_once(rt) is not None
    assert len(problems(ctx)) == 1
    turn_on(ctx, False)  # off again: no more writes
    rt.manager_clock.now = NOW + timedelta(hours=1)
    run(ctx, 1, 1, "running")
    assert sweep_once(rt) is None
    assert [p.state for p in problems(ctx)] == ["open"]


def test_the_default_is_off_and_not_written_to_config(ctx):
    from mifal.settings import load_repo_settings, manager_enabled

    assert manager_enabled(ctx.project) is False
    turn_on(ctx)
    assert manager_enabled(ctx.project) is True and load_repo_settings(ctx.project).manager.enabled
    save_repo_settings(ctx.project, RepoSettings())
    assert manager_enabled(ctx.project) is False
    assert "manager" not in (ctx.project.config_path.read_text(encoding="utf-8"))


# ---- a broken detector ---------------------------------------------------------------------------


def test_a_broken_detector_is_logged_and_the_others_still_run(ctx, rt, monkeypatch, caplog):
    turn_on(ctx)
    issue(ctx, 1)
    run(ctx, 1, 1, "failed", finished=ago(5), error="boom")
    issue(ctx, 9, ready_since=NOW - timedelta(hours=3))
    sweep_once(rt)
    assert len(problems(ctx, "run_failed")) == 1 and len(problems(ctx, "idle_card")) == 1

    def broken(_ctx):
        raise RuntimeError("detector is broken")

    patched = [(n, broken if n == "idle_card" else fn, k) for n, fn, k in detect.DETECTORS]
    monkeypatch.setattr(detect, "DETECTORS", patched)
    run(ctx, 1, 1, "running")  # the failed run's cause is gone: still resolved
    with caplog.at_level(logging.ERROR, logger="mifal.manager"):
        found = sweep_once(rt)  # does not raise
    assert found is not None
    assert "idle_card" in caplog.text and "detector is broken" in caplog.text
    assert [p.state for p in problems(ctx, "run_failed")] == ["resolved"]
    assert [p.state for p in problems(ctx, "idle_card")] == ["open"]  # not resolved by a detector that did not run
    assert "error" in event_kinds(ctx)



# ---- #1405: a long step that asks for more time ------------------------------------------------------------------


def test_a_step_that_asks_for_time_or_was_extended_is_not_offered_a_wait_or_cancel(ctx, rt):
    from mifal.schemas import StepTime, StepTimeAsk

    turn_on(ctx)
    for number, state in (
        (7, StepTime(step_id="01-coder", base_s=1200, limit_s=1200, ask=StepTimeAsk(asked_at=ago(1), until=ago(-29)))),
        (8, StepTime(step_id="01-coder", base_s=1200, limit_s=2400, extra_s=1200, extensions=1)),
    ):
        issue(ctx, number)
        history(ctx, "n2", "Coder", 10)
        rec = run(ctx, number, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(31))])
        rec.step_time = {"n2": state.model_copy(update={"step_id": rec.steps[0].id})}
        save_record(RuntimePaths(ctx.project), rec)
        RunIndex(ctx.project, ctx.engine).upsert(rec)
    issue(ctx, 9)
    run(ctx, 9, 1, "running", steps=[step(1, "n2", "Coder", "agent", status="running", started_at=ago(31))])
    assert [p.ticket for p in detect.detect_stuck_steps(_ctx(ctx, rt))] == [9]  # only the step with no extension question


def test_a_run_that_waits_at_more_time_is_no_idle_card_and_has_its_own_attention_item(ctx, rt):
    issue(ctx, 11)
    review = StepReview(kind="more_time", source_step="01-coder", target="n2")
    since = (NOW - timedelta(hours=13)).isoformat()
    run(ctx, 11, 1, "waiting", waiting_step="02-more-time", waiting_since=since,
        steps=[step(1, "n2", "Coder", "agent", status="interrupted"),
               step(2, "n2", "More time", "review", status="waiting", review=review)])
    assert detect.detect_idle_cards(_ctx(ctx, rt, free=0)) == []  # the owner is asked; the manager adds nothing
    items = attention_mod._ticket_items(ctx, "test")  # noqa: SLF001
    assert [i.kind for i in items if i.issue_number == 11] == ["more_time"]  # not also a plain question
    [item] = [i for i in items if i.issue_number == 11]
    assert item.action == "more_time" and item.since == since
