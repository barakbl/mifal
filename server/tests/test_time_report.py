"""Where the time goes (#351): phase split, medians, throughput, load flags, the API and the CLI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import ctx_of
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)
from typer.testing import CliRunner

from mifal import merge_manager, time_report
from mifal.db import IssueRow
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import FeedbackRef, IssueRef, PrRef, RunRecord, StepRecord

BASE = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def at(minutes: float) -> str:
    return (BASE + timedelta(minutes=minutes)).isoformat()


def step(i: int, role: str | None, node_type: str, a: float, b: float, **kw) -> StepRecord:
    return StepRecord(
        id=f"{i:02d}-{role or node_type}", index=i, node_id=f"n{i}", node_type=node_type, node_name=role or node_type,  # type: ignore[arg-type]
        role=role, status="succeeded", started_at=at(a), finished_at=at(b), duration_ms=int((b - a) * 60_000), **kw,  # type: ignore[arg-type]
    )


def seed_run(ctx, number: int, seq: int, created: float, started: float, ended: float, steps: list[StepRecord], *,
             merged: float | None = None, kind: str = "issue", feedback: bool = False, waited_ms: int = 0) -> None:
    rec = RunRecord(
        ticket=str(number), seq=seq, kind=kind, status="succeeded", workflow_id="default",  # type: ignore[arg-type]
        issue=IssueRef(number=number, title=f"Task {number}", url="u"),
        pr=PrRef(number=100 + number, url="u", state="merged" if merged is not None else None,
                 merged_at=at(merged) if merged is not None else None),
        created_at=at(created), started_at=at(started), finished_at=at(ended), steps=steps, waited_ms=waited_ms,
        duration_ms=int((ended - started) * 60_000),
        feedback=FeedbackRef(kind="review", pr_number=1, review_id=1, reviewer="r", submitted_at=at(0)) if feedback else None,
    )
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    with Session(ctx.engine) as s:
        if s.get(IssueRow, number) is None:
            s.add(IssueRow(number=number, title=f"Task {number}", url="u"))
            s.commit()


def seed_stage(ctx, number: int, n: int, a: float, b: float, steps: list[dict], run_seq: int = 1) -> None:
    rec = {"n": n, "status": "succeeded", "pr": 100 + number, "started_at": at(a), "finished_at": at(b), "run_seq": run_seq,
           "steps": [{"status": "succeeded", "started_at": at(s["a"]), "finished_at": at(s["b"]),
                      **{k: v for k, v in s.items() if k not in ("a", "b")}} for s in steps]}
    merge_manager.write_stage_file(RuntimePaths(ctx.project), str(number), n, rec)


def clean_ticket(ctx, number: int, shift: float = 0.0, merged: float | None = None) -> None:
    """Every phase non-zero: queue 2, plan 3, code 10, lint 1, typecheck 1, tests 6 (+ slot wait 4, baseline 1.5), two
    reviewers in parallel (5 and 3 inside the same 5), an answer wait of 7, then a merge turn."""
    s = shift
    steps = [
        step(1, "planner", "agent", s + 2, s + 5),
        step(2, "coder", "agent", s + 5, s + 15),
        step(3, None, "check", s + 15, s + 16, check_kind="lint"),
        step(4, None, "check", s + 16, s + 17, check_kind="typecheck"),
        step(5, None, "check", s + 17, s + 28.5, check_kind="test", slot_wait_ms=240_000,
             baseline={"base_sha": "x", "status": "pass", "duration_ms": 90_000}, load_start=4.0, load_end=12.0, cpus=8),
        step(6, "reviewer", "agent", s + 28.5, s + 33.5),
        step(7, "reviewer", "agent", s + 29, s + 32),
    ]
    seed_run(ctx, number, 1, s + 0, s + 2, s + 40, steps, merged=merged if merged is not None else s + 70, waited_ms=7 * 60_000)
    seed_stage(ctx, number, 1, s + 50, s + 70, [
        dict(name="Rebase", a=s + 50, b=s + 51),
        dict(name="Resolve conflict (Coder)", a=s + 51, b=s + 54),
        dict(name="Tests", a=s + 54, b=s + 62, slot_wait_ms=60_000, load_start=3.0, load_end=5.0, cpus=8),
        dict(name="Push", a=s + 62, b=s + 63),
        dict(name="Checks", a=s + 63, b=s + 68),
        dict(name="Merge", a=s + 68, b=s + 70),
    ])


def ms(minutes: float) -> int:
    return int(minutes * 60_000)


def report(live, last: int = 20, now: datetime | None = None):
    return time_report.build(live.app.state.hub, [], last, now or BASE + timedelta(days=1))


def test_phase_split_of_a_clean_ticket(live):
    clean_ticket(ctx_of(live), 5)
    t = report(live).tickets[0]
    assert t.phases == {
        "run_wait": ms(2), "planning": ms(3), "coding": ms(10), "lint": ms(1), "typecheck": ms(1), "test_wait": ms(4) + ms(1),
        "tests": ms(11.5 - 4 - 1.5), "baseline": ms(1.5), "review": ms(5), "needs_input": ms(7), "merge_wait": ms(10),
        "rebase": ms(1), "conflict_fix": ms(3), "merge_tests": ms(7), "ci": ms(5), "merge": ms(3),
    }
    assert t.total_ms == sum(t.phases.values())
    assert (t.number, t.pr, t.title) == (5, 105, "Task 5")


def test_load_above_the_core_count_flags_the_phase(live):
    clean_ticket(ctx_of(live), 5)
    t = report(live).tickets[0]
    assert t.high_load == ["tests"]  # 12 on 8 cpus; the merge tests at 3 and 5 are not flagged


def test_medians_totals_and_shares(live):
    ctx = ctx_of(live)
    clean_ticket(ctx, 5, 0)
    clean_ticket(ctx, 6, 100)
    seed_run(ctx, 7, 1, 200, 200, 230, [step(1, "coder", "agent", 200, 230)], merged=240)  # coding 30 only
    r = report(live, now=BASE + timedelta(days=1))
    stat = {p.id: p for p in r.phases}
    assert stat["coding"].total_ms == ms(10 + 10 + 30) and stat["coding"].median_ms == ms(10)
    assert stat["planning"].median_ms == ms(3)
    assert stat["ci"].median_ms == ms(5)  # tickets without the phase count as 0: median of (5, 5, 0)
    assert stat["lint"].median_ms == ms(1)
    assert stat["tests"].high_load_tickets == 2
    assert r.total_ms == sum(t.total_ms for t in r.tickets)
    assert sum(p.share for p in r.phases) == pytest.approx(1.0, abs=0.01)
    assert [t.number for t in r.tickets] == [7, 6, 5]  # newest merge first
    assert [t.number for t in report(live, last=2).tickets] == [7, 6]


def test_throughput_counts_only_the_last_seven_days(live):
    ctx = ctx_of(live)
    for number, day in ((1, 0.5), (2, 0.6), (3, 3.2), (4, 9.0)):
        seed_run(ctx, number, 1, 0, 0, 5, [], merged=day * 24 * 60)
    tp = report(live, now=BASE + timedelta(days=9.5)).throughput
    assert tp.merged == 2  # #3 (day 3.2) and #4 (day 9.0); the two of day 0.5 are older than 7 days
    tp = report(live, now=BASE + timedelta(days=4)).throughput
    assert tp.merged == 3
    assert tp.per_day == pytest.approx(3 / 7, abs=0.01) and tp.per_hour == pytest.approx(3 / 168, abs=0.001)
    assert len(tp.series) == 7 and sum(d.merged for d in tp.series) == 3


def test_feedback_rounds_and_a_re_rebase(live):
    ctx = ctx_of(live)
    seed_run(ctx, 8, 1, 0, 1, 20, [step(1, "coder", "agent", 1, 20)], merged=200)
    seed_stage(ctx, 8, 1, 30, 40, [dict(name="Rebase", a=30, b=31), dict(name="Tests", a=31, b=40)], run_seq=1)
    # two feedback rounds; the second queued 2 minutes
    seed_run(ctx, 8, 2, 45, 45, 55, [step(1, "coder", "agent", 45, 55)], kind="feedback", feedback=True)
    seed_run(ctx, 8, 3, 56, 58, 70, [step(1, "coder", "agent", 58, 70)], kind="feedback", feedback=True)
    # the second turn: a re-rebase (Rebase, Rebase (2)) after the second round
    seed_stage(ctx, 8, 2, 100, 120, [
        dict(name="Rebase", a=100, b=102), dict(name="Rebase (2)", a=102, b=105), dict(name="Tests", a=105, b=115),
        dict(name="Merge", a=115, b=120),
    ], run_seq=3)
    t = report(live).tickets[0]
    assert t.phases["coding"] == ms(19)  # the first run only
    assert t.phases["feedback"] == ms(10 + 12)
    assert t.phases["run_wait"] == ms(1 + 0 + 2)
    assert t.phases["rebase"] == ms(1 + 2 + 3)  # both turns, and the re-rebase inside the second
    assert t.phases["merge_tests"] == ms(9 + 10)
    # the first turn waited from the delivery (20) to 30; the second from the last feedback run (70), later than the
    # end of the previous turn (40): 70 -> 100
    assert t.phases["merge_wait"] == ms(10 + 30)


def test_parallel_reviewers_are_not_counted_twice(live):
    seed_run(ctx_of(live), 9, 1, 0, 0, 10, [step(1, "reviewer", "agent", 0, 6), step(2, "reviewer", "agent", 2, 4),
                                             step(3, "reviewer", "agent", 5, 9)], merged=30)
    assert report(live).tickets[0].phases["review"] == ms(9)


def test_load_below_the_core_count_is_not_flagged_and_old_steps_have_no_flag(live):
    seed_run(ctx_of(live), 10, 1, 0, 0, 10, [
        step(1, None, "check", 0, 5, check_kind="test", load_start=8.0, load_end=2.0, cpus=8),
        step(2, None, "check", 5, 9, check_kind="test"),
    ], merged=30)
    t = report(live).tickets[0]
    assert t.high_load == [] and t.phases["tests"] == ms(9)


def test_summary_names_the_top_three_phases(live):
    seed_run(ctx_of(live), 11, 1, 0, 0, 100, [
        step(1, None, "check", 0, 60, check_kind="test", slot_wait_ms=ms(24)),
        step(2, "coder", "agent", 60, 81), step(3, "planner", "agent", 81, 100),
    ], merged=200)
    assert report(live).summary == "Tests took 36% of the time; waiting for a check slot 24%; coding 21%."


def test_unreadable_run_json_is_skipped(live):
    ctx = ctx_of(live)
    seed_run(ctx, 12, 1, 0, 0, 10, [step(1, "coder", "agent", 0, 10)], merged=30)
    seed_run(ctx, 12, 2, 11, 11, 20, [step(1, "coder", "agent", 11, 20)], kind="feedback", feedback=True)
    RuntimePaths(ctx.project).run_json("12", 2).write_text("{broken")
    t = report(live).tickets[0]
    assert t.phases["coding"] == ms(10) and "feedback" not in t.phases


def test_unmerged_tickets_are_not_listed(live):
    seed_run(ctx_of(live), 13, 1, 0, 0, 10, [step(1, "coder", "agent", 0, 10)])
    r = report(live)
    assert r.tickets == [] and r.summary == "" and r.throughput.merged == 0


def test_api_returns_the_report_and_validates_last(live):
    clean_ticket(ctx_of(live), 5, merged=1)
    body = live.get("/api/time-report", params={"last": 5}).json()
    assert body["last"] == 5 and body["tickets"][0]["number"] == 5
    assert [p["id"] for p in body["phases"]] == time_report.PHASE_IDS
    assert live.get("/api/time-report", params={"last": 0}).status_code == 422
    assert live.get("/api/time-report", params={"last": 201}).status_code == 422


def test_cli_prints_the_table(live, monkeypatch):
    from mifal import cli

    clean_ticket(ctx_of(live), 5)
    monkeypatch.setattr(cli, "Hub", lambda *a, **k: live.app.state.hub)
    res = CliRunner().invoke(cli.app, ["report", "time", "--last", "2"])
    assert res.exit_code == 0, res.output
    assert "test#5" in res.output and "Median" in res.output and " took " in res.output and "Tests*" in res.output
    bad = CliRunner().invoke(cli.app, ["report", "time", "--repo", "nope"])
    assert bad.exit_code == 2
