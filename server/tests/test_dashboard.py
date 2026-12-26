"""Dashboard data (issue #88): the run index columns, persisted PR state, and GET /api/dashboard."""

from __future__ import annotations

from timing import limit

import asyncio
import time
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import add_repo_dir, app_client, ctx_of, R, set_features
from engine_stubs import Harness
from sqlalchemy import event
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import merge_manager
from mifal.db import IssueRow, RunRow, create_tables, make_engine
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import (
    FeedbackRef,
    IssueRef,
    PrRef,
    Risk,
    RunError,
    RunRecord,
    StepRecord,
    TokenUsage,
)


def run(coro):
    return asyncio.run(coro)


def t(day: int, hour: int = 12, month: int = 6) -> str:
    return datetime(2026, month, day, hour, tzinfo=timezone.utc).isoformat()


def step(i: int, role: str | None, node_type: str, start: str, end: str | None, status: str = "succeeded",
         cost: float = 0.0, dur: int = 0) -> StepRecord:
    return StepRecord(
        id=f"{i:02d}-{role or node_type}", index=i, node_id=f"n{i}", node_type=node_type,  # type: ignore[arg-type]
        node_name=role or node_type, role=role, status=status,  # type: ignore[arg-type]
        started_at=start, finished_at=end, cost_usd=cost, duration_ms=dur,
    )


def mk(
    ctx, ticket: str, seq: int, status: str, start: str | None, end: str | None = None, *, kind: str = "issue",
    workflow: str | None = "default", cost: float = 0.0, error: str | None = None, pr: PrRef | None = None,
    billing: str | None = "api", tokens: TokenUsage | None = None, steps: list[StepRecord] | None = None,
    title: str | None = None, feedback: str | None = None, duration_ms: int | None = None,
    created: str | None = None,
) -> RunRecord:
    """A run file plus its index row (and the issue row for the ticket)."""
    number = int(ticket) if ticket.isdigit() else None
    rec = RunRecord(
        ticket=ticket, seq=seq, kind=kind, status=status,  # type: ignore[arg-type]
        workflow_id=workflow if kind != "explore" else None, workflow_version=1 if kind != "explore" else None,
        issue=IssueRef(number=number, title=title or f"Issue {ticket}", url=f"https://gh/{ticket}") if number else None,
        created_at=created or start or t(1), started_at=start, finished_at=end, cost_usd=cost, billing=billing,  # type: ignore[arg-type]
        tokens=tokens or TokenUsage(), pr=pr, steps=steps or [], duration_ms=duration_ms,
        error=RunError(reason=error, message="x") if error else None,
        feedback=FeedbackRef(kind=feedback, pr_number=1, review_id=1, reviewer="r", submitted_at=t(1)) if feedback else None,  # type: ignore[arg-type]
    )
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    if number:
        with Session(ctx.engine) as s:
            if s.get(IssueRow, number) is None:
                s.add(IssueRow(number=number, title=title or f"Issue {ticket}", url=f"https://gh/{ticket}"))
                s.commit()
    return rec


# ---- index columns -------------------------------------------------------------------------------


def test_old_db_is_migrated_and_backfilled_from_run_json(project):
    engine = make_engine(project.db_path)
    create_tables(engine)
    # an old DB: the runs table without any of the dashboard columns
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE runs")
        conn.exec_driver_sql(
            "CREATE TABLE runs (id INTEGER PRIMARY KEY, ticket VARCHAR NOT NULL, seq INTEGER NOT NULL, kind VARCHAR NOT NULL,"
            " status VARCHAR NOT NULL, issue_number INTEGER, workflow_id VARCHAR, created_at VARCHAR NOT NULL,"
            " started_at VARCHAR, finished_at VARCHAR, duration_ms INTEGER, cost_usd FLOAT NOT NULL, error_reason VARCHAR,"
            " pr_number INTEGER, pr_url VARCHAR, branch VARCHAR, current_json VARCHAR NOT NULL, risk_json VARCHAR,"
            " updated_at DATETIME NOT NULL, UNIQUE (ticket, seq))"
        )
    rec = RunRecord(
        ticket="7", seq=1, kind="issue", status="succeeded", workflow_id="default", workflow_version=1, created_at=t(1),
        started_at=t(1), finished_at=t(1, 13), cost_usd=0.5, billing="subscription",
        tokens=TokenUsage(input=10, output=20, cache_read=30, cache_write=40),
        feedback=FeedbackRef(kind="conflict", pr_number=3, review_id=1, reviewer="r", submitted_at=t(1)),
        issue=IssueRef(number=7, title="x", url="u"), pr=PrRef(number=3, url="u", state="merged", merged_at=t(2)),
    )
    save_record(RuntimePaths(project), rec)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO runs (ticket, seq, kind, status, created_at, cost_usd, current_json, updated_at)"
            " VALUES ('7', 1, 'issue', 'succeeded', '', 0, '[]', '2026-01-01 00:00:00')"
        )
    create_tables(engine)  # the upgrade: ensure_columns adds the new columns
    with engine.connect() as conn:
        cols = {r[1] for r in conn.exec_driver_sql('PRAGMA table_info("runs")')}
    assert {"tokens_input", "tokens_cache_write", "billing", "workflow_version", "pr_state", "pr_merged_at",
            "feedback_kind", "waited_ms"} <= cols
    RunIndex(project, engine).reindex()
    with Session(engine) as s:
        row = s.exec(select(RunRow)).one()
    assert (row.tokens_input, row.tokens_output, row.tokens_cache_read, row.tokens_cache_write) == (10, 20, 30, 40)
    assert row.billing == "subscription" and row.workflow_version == 1 and row.feedback_kind == "conflict"
    assert row.pr_state == "merged" and row.pr_merged_at == t(2) and row.waited_ms == 0
    assert rec.tokens.input == 10


def test_set_pr_state_updates_every_run_of_the_issue_with_that_pr(project):
    engine = make_engine(project.db_path)
    create_tables(engine)
    ctx = type("C", (), {"project": project, "engine": engine})
    mk(ctx, "5", 1, "succeeded", t(1), t(1, 13), pr=PrRef(number=9, url="u"))
    mk(ctx, "5", 2, "succeeded", t(2), t(2, 13), pr=PrRef(number=9, url="u"))
    mk(ctx, "5", 3, "succeeded", t(3), t(3, 13), pr=PrRef(number=10, url="u"))
    mk(ctx, "6", 1, "succeeded", t(3), t(3, 13), pr=PrRef(number=9, url="u"))
    index = RunIndex(project, engine)
    changed = index.set_pr_state(5, 9, "merged", t(4))
    assert sorted(r.seq for r in changed) == [1, 2]
    assert [index.load("5", s).pr.state for s in (1, 2, 3)] == ["merged", "merged", None]  # files
    assert index.load("5", 1).pr.merged_at == t(4) and index.load("6", 1).pr.state is None
    with Session(engine) as s:  # the index agrees with the files
        rows = {(r.ticket, r.seq): (r.pr_state, r.pr_merged_at) for r in s.exec(select(RunRow)).all()}
    assert rows[("5", 1)] == ("merged", t(4)) and rows[("5", 3)] == (None, None) and rows[("6", 1)] == (None, None)
    assert index.set_pr_state(5, 9, "merged", t(4)) == []  # nothing new: nothing written
    assert [r.seq for r in index.set_pr_state(5, 10, "closed")] == [3]


# ---- who learns a PR's state ------------------------------------------------------------------------


def _seed_run_file(live, number: int, pr: int) -> None:
    ctx = ctx_of(live)
    save_record(RuntimePaths(ctx.project), RunRecord(
        ticket=str(number), seq=1, kind="issue", status="succeeded", workflow_id="default", created_at=t(1),
        issue=IssueRef(number=number, title=f"Task {number}", url="u"), pr=PrRef(number=pr, url="u"),
        risk=Risk(level="low"),
    ))


def test_merge_manager_persists_the_merge_it_does(live):
    from test_merge_manager import merge, seed, set_merge

    set_merge(live, True)
    pr = seed(live, 60, "low", author="mifal-bot")
    _seed_run_file(live, 60, pr)
    assert merge(live, 60) == {60: "merged"}
    ctx = ctx_of(live)
    rec = RunIndex(ctx.project, ctx.engine).load("60", 1)
    assert rec.pr.state == "merged" and rec.pr.merged_at
    with Session(ctx.engine) as s:
        row = s.exec(select(RunRow).where(RunRow.ticket == "60")).one()
    assert row.pr_state == "merged" and row.pr_merged_at == rec.pr.merged_at


def test_merge_manager_persists_a_merge_or_close_done_by_hand(live):
    from test_merge_manager import fake, merge, seed, set_merge

    set_merge(live, True)
    done, shut = seed(live, 61, "low", author="mifal-bot"), seed(live, 62, "low", author="mifal-bot")
    _seed_run_file(live, 61, done)
    _seed_run_file(live, 62, shut)
    fake(live).merge_pr(done)
    fake(live).close_pr(shut)
    merge(live)
    ctx = ctx_of(live)
    index = RunIndex(ctx.project, ctx.engine)
    assert index.load("61", 1).pr.state == "merged" and index.load("61", 1).pr.merged_at
    assert index.load("62", 1).pr.state == "closed" and index.load("62", 1).pr.merged_at is None


def test_sync_persists_a_pr_merged_by_hand(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.record(n).pr
        assert pr is not None
        h.gh.merge_pr(pr.number)  # someone merges it on GitHub
        # The PR listing is refreshed every 10 minutes. A background pass that began before the merge stamps
        # `_last_cleanup` when it ends, so one forced pass can be skipped as "not due": force it until it lands.
        for _ in range(10):
            h.rt._syncer._last_cleanup = float("-inf")
            await h.rt.sync_now()
            if h.record(n).pr.state == "merged":
                break
        rec = h.record(n)
        assert rec.pr.state == "merged" and rec.pr.merged_at
        with Session(h.engine) as s:
            assert s.exec(select(RunRow.pr_state).where(RunRow.ticket == str(n))).one() == "merged"
        await h.rt.stop()

    run(main())


# ---- GET /api/dashboard -----------------------------------------------------------------------------


@pytest.fixture
def two(client, tmp_path):
    """Two repos: `test` and `other`."""
    add_repo_dir(client, tmp_path / "other", "other")
    return ctx_of(client, "test"), ctx_of(client, "other")


def dash(client, **params):
    params = {"from": t(8), "to": t(15), "tz": "UTC", **params}
    r = client.get("/api/dashboard", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def lane_ids(d) -> list[str]:
    return [l["key"] for l in d["lanes"]]


def test_empty_window(client, two):
    d = dash(client)
    assert d["lanes"] == [] and d["truncated"] is False and d["total_lanes"] == 0
    k = d["kpis"]["current"]
    assert k["finished"] == 0 and k["success_pct"] is None and k["merge_rate_pct"] is None
    assert k["median_lead_time_ms"] is None and k["cost_usd"] == 0
    assert d["kpis"]["live"] == {"running": 0, "queued": 0, "waiting": 0}
    assert len(d["series"]) == 8 and all(x["succeeded"] == 0 and x["cost_usd"] == 0 for x in d["series"])
    assert d["from"] == t(8) and d["breakdowns"]["attention"] == []


def test_default_window_is_the_last_seven_days(client, two):
    d = client.get("/api/dashboard").json()
    start, end = (datetime.fromisoformat(d[k]) for k in ("from", "to"))
    assert (end - start).days == 7 and abs((datetime.now(timezone.utc) - end).total_seconds()) < 60


def test_window_edges_lanes_and_step_segments(client, two):
    a, b = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0, steps=[
        step(1, "planner", "agent", t(9), t(9, 12, ), cost=0.4, dur=1000),
        step(2, "coder", "agent", t(9, 12), t(9, 13), cost=0.6, dur=2000),
    ])
    mk(a, "2", 1, "running", t(5), None, steps=[step(1, "coder", "agent", t(5), None, status="running")])  # began before
    mk(a, "3", 1, "succeeded", t(2), t(3))  # finished before `from`
    mk(a, "4", 1, "queued", None, created=t(20))  # created after `to`
    mk(b, "1", 1, "failed", t(10), t(10, 13), error="step_error")  # same number, other repo: its own lane
    mk(a, "explore", 1, "succeeded", t(11), t(11, 13), kind="explore", workflow=None)
    d = dash(client)
    assert set(lane_ids(d)) == {"test:1", "test:2", "other:1", "test:explore"}
    assert lane_ids(d)[0] == "test:2" and d["lanes"][0]["running"]  # running lanes first
    assert lane_ids(d)[1:] == ["test:explore", "other:1", "test:1"]  # then by latest activity
    one = next(l for l in d["lanes"] if l["key"] == "test:1")
    assert one["issue_number"] == 1 and one["title"] == "Issue 1" and one["url"] == "https://gh/1"
    assert one["workflow"]["id"] == "default" and one["workflow"]["name"] and one["workflow"]["color"]
    run1 = one["runs"][0]
    assert run1["seq"] == 1 and run1["cost_usd"] == 1.0 and run1["billing"] == "api"
    assert [(s["id"], s["role"], s["node_type"], s["status"]) for s in run1["steps"]] == [
        ("01-planner", "planner", "agent", "succeeded"), ("02-coder", "coder", "agent", "succeeded")]
    assert run1["steps"][0]["started_at"] == t(9) and run1["steps"][1]["finished_at"] == t(9, 13)
    explore = next(l for l in d["lanes"] if l["explore"])
    assert explore["title"] == "Repo exploration" and explore["issue_number"] is None and explore["workflow"]["id"] is None
    running = d["lanes"][0]["runs"][0]
    assert running["steps"][0]["finished_at"] is None
    assert d["kpis"]["live"]["running"] == 1 and d["kpis"]["live"]["queued"] == 1


def test_filters(client, two):
    a, b = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), title="Fix the login form")
    mk(a, "2", 1, "failed", t(9), t(9, 13), error="step_error", workflow="other-wf", title="Update docs")
    mk(a, "3", 1, "succeeded", t(9), t(9, 13), feedback="review", kind="feedback", title="Third")
    mk(b, "12", 1, "succeeded", t(9), t(9, 13), title="Other repo task")
    assert set(lane_ids(dash(client, repo="other"))) == {"other:12"}
    assert set(lane_ids(dash(client, repo=["test", "other"]))) == {"test:1", "test:2", "test:3", "other:12"}
    assert set(lane_ids(dash(client, workflow="other-wf"))) == {"test:2"}
    assert set(lane_ids(dash(client, status="failed"))) == {"test:2"}
    assert set(lane_ids(dash(client, kind="feedback"))) == {"test:3"}
    assert set(lane_ids(dash(client, q="login"))) == {"test:1"}
    assert set(lane_ids(dash(client, q="LOGIN"))) == {"test:1"}
    assert set(lane_ids(dash(client, q="#12"))) == {"other:12"}
    assert set(lane_ids(dash(client, q="12"))) == {"other:12"}
    lane3 = next(l for l in dash(client)["lanes"] if l["key"] == "test:3")
    assert lane3["runs"][0]["feedback_kind"] == "review" and lane3["runs"][0]["kind"] == "feedback"


def test_a_sent_back_run_is_on_the_dashboard(client, two):
    a, _ = two
    mk(a, "5", 1, "succeeded", t(9), t(9, 13), feedback="sendback", kind="feedback", title="Fifth")
    lane = next(l for l in dash(client)["lanes"] if l["key"] == "test:5")
    assert lane["runs"][0]["feedback_kind"] == "sendback" and lane["runs"][0]["kind"] == "feedback"


def test_reason_filter_keeps_only_failed_runs_with_that_reason(client, two):
    a, _ = two
    mk(a, "1", 1, "failed", t(9), t(9, 13), error="step_error")
    mk(a, "2", 1, "failed", t(9), t(9, 13), error="limit:run_cost")
    mk(a, "3", 1, "succeeded", t(9), t(9, 13))
    assert set(lane_ids(dash(client, reason="step_error"))) == {"test:1"}
    d = dash(client, reason="limit:run_cost")
    assert set(lane_ids(d)) == {"test:2"}
    assert d["breakdowns"]["failure_reasons"] == [{"reason": "limit:run_cost", "count": 1}]
    assert set(lane_ids(dash(client, reason="nope"))) == set()


def test_reason_filter_unknown_matches_failed_runs_without_a_reason(client, two):
    a, _ = two
    mk(a, "1", 1, "failed", t(9), t(9, 13))
    mk(a, "2", 1, "failed", t(9), t(9, 13), error="step_error")
    assert set(lane_ids(dash(client, reason="unknown"))) == {"test:1"}


def test_kpis_previous_window_and_success_pct(client, two):
    a, b = two
    # current window t(8)-t(15): 2 succeeded, 1 failed, 1 cancelled, 1 still running
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0, billing="api", tokens=TokenUsage(input=100, output=10))
    mk(a, "2", 1, "succeeded", t(10), t(10, 13), cost=2.0, billing="subscription",
       tokens=TokenUsage(input=1, output=2, cache_read=3, cache_write=4))
    mk(a, "3", 1, "failed", t(11), t(11, 13), cost=0.5, error="step_error")
    mk(b, "4", 1, "cancelled", t(12), t(12, 13), cost=0.25)
    mk(b, "5", 1, "running", t(13), None)
    # previous window t(1)-t(8): 1 succeeded, 1 failed
    mk(a, "6", 1, "succeeded", t(3), t(3, 13), cost=4.0)
    mk(a, "7", 1, "failed", t(4), t(4, 13), cost=1.0, error="limit")
    k = dash(client)["kpis"]
    cur, prev = k["current"], k["previous"]
    assert (cur["finished"], cur["succeeded"], cur["failed"], cur["cancelled"]) == (4, 2, 1, 1)
    assert cur["success_pct"] == pytest.approx(66.7, abs=0.1)  # cancelled runs are not in the ratio
    assert cur["cost_usd"] == pytest.approx(3.75)
    assert cur["tokens"] == {"input": 101, "output": 12, "cache_read": 3, "cache_write": 4}
    assert (cur["billing_api"], cur["billing_subscription"]) == (4, 1)  # the running run counts too
    assert (prev["finished"], prev["succeeded"], prev["failed"]) == (2, 1, 1)
    assert prev["success_pct"] == 50 and prev["cost_usd"] == pytest.approx(5.0)
    assert prev["from"] == t(1) and prev["to"] == t(8) and cur["from"] == t(8)
    assert k["live"]["running"] == 1


def test_pr_merge_rate_and_lead_time(client, two):
    a, _ = two
    # first run of #1 starts day 9 12:00, PR merged day 10 12:00 -> lead 24h; #2: day 9 -> day 12 = 72h
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), pr=PrRef(number=1, url="u", state="merged", merged_at=t(10)))
    mk(a, "1", 2, "succeeded", t(9, 14), t(9, 15), kind="review",
       pr=PrRef(number=1, url="u", state="merged", merged_at=t(10)))  # same PR on a second run: counted once
    mk(a, "2", 1, "succeeded", t(9), t(9, 13), pr=PrRef(number=2, url="u", state="merged", merged_at=t(12)))
    mk(a, "3", 1, "succeeded", t(9), t(9, 13), pr=PrRef(number=3, url="u", state="closed"))
    mk(a, "4", 1, "succeeded", t(9), t(9, 13), pr=PrRef(number=4, url="u", state="open"))  # not terminal: not counted
    cur = dash(client)["kpis"]["current"]
    assert (cur["prs_merged"], cur["prs_closed"]) == (2, 1)
    assert cur["merge_rate_pct"] == pytest.approx(66.7, abs=0.1)
    assert cur["median_lead_time_ms"] == 48 * 3600 * 1000  # median of 24h and 72h


def test_series_buckets_by_local_day(client, two):
    a, _ = two
    # 2026-06-09 23:30 UTC is already the 10th in Asia/Jerusalem (UTC+3)
    late = datetime(2026, 6, 9, 23, 30, tzinfo=timezone.utc).isoformat()
    mk(a, "1", 1, "succeeded", t(9, 22), late, cost=1.5)
    mk(a, "2", 1, "failed", t(9, 10), t(9, 11), cost=0.5, error="x")
    utc = {x["date"]: x for x in dash(client)["series"]}
    assert utc["2026-06-09"]["succeeded"] == 1 and utc["2026-06-09"]["failed"] == 1 and utc["2026-06-10"]["succeeded"] == 0
    assert utc["2026-06-09"]["cost_usd"] == pytest.approx(2.0)
    local = {x["date"]: x for x in dash(client, tz="Asia/Jerusalem")["series"]}
    assert local["2026-06-09"]["succeeded"] == 0 and local["2026-06-10"]["succeeded"] == 1
    assert local["2026-06-10"]["cost_usd"] == pytest.approx(1.5)


def test_breakdowns_and_attention(client, two):
    a, b = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0, duration_ms=1000, steps=[
        step(1, "coder", "agent", t(9), t(9, 12), cost=0.7, dur=500),
        step(2, None, "check", t(9, 12), t(9, 13), cost=0.0, dur=100),
    ])
    mk(b, "2", 1, "failed", t(10), t(10, 13), cost=0.2, error="limit:budget", duration_ms=300,
       steps=[step(1, "coder", "agent", t(10), t(10, 13), status="failed", cost=0.2, dur=300)])
    mk(b, "3", 1, "failed", t(11), t(11, 13), error="limit:budget")
    mk(b, "4", 1, "failed", t(12), t(12, 13), error="step_error")
    mk(a, "5", 1, "waiting", t(13))
    mk(a, "6", 1, "interrupted", t(14), None)
    b_ = dash(client)["breakdowns"]
    role = {r["key"]: r for r in b_["by_role"]}
    assert role["coder"]["count"] == 2 and role["coder"]["cost_usd"] == pytest.approx(0.9)
    assert role["coder"]["duration_ms"] == 800 and role["check"]["count"] == 1
    assert {r["key"]: r["cost_usd"] for r in b_["by_repo"]}["test"] == pytest.approx(1.0)
    assert {r["key"]: r["count"] for r in b_["by_repo"]}["other"] == 3
    assert any(r["key"] == "other:default" for r in b_["by_board"])
    assert b_["failure_reasons"] == [{"reason": "limit:budget", "count": 2}, {"reason": "step_error", "count": 1}]
    att = b_["attention"]
    assert [(x["ticket"], x["status"]) for x in att] == [
        ("6", "interrupted"), ("5", "waiting"), ("4", "failed"), ("3", "failed"), ("2", "failed")]
    assert att[1]["repo"] == "test" and att[1]["title"] == "Issue 5"
    assert att[1]["reason"] and "waits" in att[1]["reason"]  # a question row keeps its summary


def test_lane_cap_sets_truncated(client, two):
    a, _ = two
    for n in range(1, 6):
        mk(a, str(n), 1, "succeeded", t(9, 10 + n), t(9, 11 + n))
    d = dash(client, limit=3)
    assert len(d["lanes"]) == 3 and d["truncated"] is True and d["total_lanes"] == 5
    assert [l["key"] for l in d["lanes"]] == ["test:5", "test:4", "test:3"]  # the latest activity survives
    full = dash(client)
    assert len(full["lanes"]) == 5 and full["truncated"] is False


def test_bad_input_is_422(client):
    for params in ({"from": "not-a-time"}, {"to": "x"}, {"tz": "Mars/Base"}, {"from": t(15), "to": t(8)},
                   {"from": "2020-01-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"}):
        assert client.get("/api/dashboard", params=params).status_code == 422, params
    assert client.get("/api/dashboard", params={"from": "2026-06-08T00:00:00Z", "to": "2026-06-09T00:00:00Z"}).status_code == 200


#: 26 measured, with slack for a statement or two more; far below the 2000 rows, so a query per run fails it
STATEMENT_BOUND = 52  # +1 per repo for the issue list and +1 for the OKs of other authors (#1471), +1 per repo for the orphaned-stub attention query (#651), +2 per repo for the cached viewer and stuck umbrellas (#891), +1 per repo for the design checks that could not run (#1268), +3 per repo for the effort comparison reminder (#1309)


def _seed_thirty_days(a, b, now):
    """1000 runs in each of two repos, spread over 700 hours."""
    with Session(a.engine) as sa, Session(b.engine) as sb:
        for ctx_s in (sa, sb):
            for i in range(1000):
                start = now.replace(microsecond=0) - timedelta(hours=i % 700)
                ctx_s.add(RunRow(
                    ticket=str(i + 1), seq=1, kind="issue", status="succeeded" if i % 5 else "failed",
                    issue_number=i + 1, workflow_id="default", created_at=start.isoformat(),
                    started_at=start.isoformat(), finished_at=(start + timedelta(minutes=5)).isoformat(),
                    cost_usd=0.1,
                ))
        sa.commit()
        sb.commit()


def _thirty_days(client, now):
    return client.get("/api/dashboard", params={"from": (now - timedelta(days=30)).isoformat(),
                                                "to": now.isoformat(), "limit": 20})


def test_thirty_days_across_repos_runs_a_bounded_number_of_statements(client, two):
    """Not seconds: the number of SQL statements must not grow with the rows (no query per run)."""
    a, b = two
    now = datetime.now(timezone.utc)
    _seed_thirty_days(a, b, now)
    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    for ctx in (a, b):
        event.listen(ctx.engine, "before_cursor_execute", count)
    try:
        r = _thirty_days(client, now)
    finally:
        for ctx in (a, b):
            event.remove(ctx.engine, "before_cursor_execute", count)
    assert r.status_code == 200 and r.json()["truncated"] is True
    assert len(statements) <= STATEMENT_BOUND, f"{len(statements)} statements for 2000 runs"


@pytest.mark.perf
def test_thirty_days_across_repos_is_fast(client, two):
    a, b = two
    now = datetime.now(timezone.utc)
    _seed_thirty_days(a, b, now)
    began = time.perf_counter()
    r = _thirty_days(client, now)
    elapsed = time.perf_counter() - began
    assert r.status_code == 200 and r.json()["truncated"] is True
    assert elapsed < limit(1.0), elapsed  # the spec is 300 ms on a real machine; measured, never blocking


def _stage(n: int, status: str, start: str, end: str | None, cost: float = 0.0, pr: int = 7, run_seq: int = 1) -> dict:
    steps = [
        {"name": "Rebase", "status": "succeeded", "detail": "Rebased.", "started_at": start, "finished_at": start},
        {"name": "Checks", "status": status, "detail": "why",
         "started_at": start, "finished_at": end},
    ]
    return {"status": status, "pr": pr, "head": "abc", "category": None, "detail": "", "cost_usd": cost,
            "tokens": {"input": 10, "output": 5, "cache_read": 0, "cache_write": 0}, "started_at": start,
            "finished_at": end, "run_seq": run_seq, "steps": steps, "resolve_dirs": ["merge/resolve-1"]}


def test_merge_stages_are_segments_on_the_lane_and_their_cost_counts_but_they_are_not_runs(client, two):
    a, _ = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0)
    paths = RuntimePaths(a.project)
    merge_manager.write_stage_file(paths, "1", 1, _stage(1, "failed", t(10), t(10, 2), cost=0.08))
    merge_manager.write_stage_file(paths, "1", 2, _stage(2, "running", t(11), None))
    d = dash(client)
    [lane] = d["lanes"]
    assert [(s["n"], s["status"]) for s in lane["stages"]] == [(1, "failed"), (2, "running")]
    assert lane["stages"][0]["steps"][1]["finished_at"] == t(10, 2) and lane["running"] is True
    k = d["kpis"]["current"]
    assert k["cost_usd"] == pytest.approx(1.08) and k["tokens"]["input"] == 20
    assert k["finished"] == 1 and k["succeeded"] == 1 and k["success_pct"] == 100.0  # a stage is not a run
    role = {r["key"]: r for r in d["breakdowns"]["by_role"]}
    assert role["merge"]["cost_usd"] == pytest.approx(0.08) and role["merge"]["count"] == 2
    assert {r["key"]: r["cost_usd"] for r in d["breakdowns"]["by_repo"]}["test"] == pytest.approx(1.08)
    assert {r["key"]: r["count"] for r in d["breakdowns"]["by_repo"]}["test"] == 1
    assert sum(x["cost_usd"] for x in d["series"]) == pytest.approx(1.08)


def test_a_stage_outside_the_window_is_not_on_the_lane(client, two):
    a, _ = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0)
    merge_manager.write_stage_file(RuntimePaths(a.project), "1", 1, _stage(1, "succeeded", t(1), t(1, 2), cost=0.5))
    d = dash(client)
    assert d["lanes"][0]["stages"] == [] and d["kpis"]["current"]["cost_usd"] == pytest.approx(1.0)


# ---- skill turns (#141, toggle mifal-141-skill-updates) -----------------------------------------------


def _skill_turn(client, repo: str, cost: float, at: str, chat: str = "run") -> None:
    from mifal import home as home_mod
    from mifal.db import SkillUsageRow

    with Session(home_mod.home_engine(client.app.state.hub.home)) as s:
        s.add(SkillUsageRow(skill_id="grill-me", repo=repo, chat_type=chat, cost_usd=cost, tokens_in=7, tokens_out=3,
                            created_at=datetime.fromisoformat(at)))
        s.commit()


def _skills_toggle(client, on: bool = True) -> None:
    from mifal import home as home_mod

    h = client.app.state.hub.home
    set_features(h, skill_updates=on)


def _seed_skill_spend(client, two):
    a, b = two
    mk(a, "1", 1, "succeeded", t(9), t(9, 13), cost=1.0)
    _skill_turn(client, "test", 0.5, t(9, 14))
    _skill_turn(client, "other", 0.25, t(10), "ticket")
    _skill_turn(client, "test", 2.0, t(3))  # the previous window


def test_skill_turns_are_spend_but_not_runs(client, two):
    _skills_toggle(client)
    _seed_skill_spend(client, two)
    d = dash(client)
    cur, prev = d["kpis"]["current"], d["kpis"]["previous"]
    assert cur["cost_usd"] == pytest.approx(1.75) and prev["cost_usd"] == pytest.approx(2.0)
    assert cur["tokens"]["input"] == 14 and cur["tokens"]["output"] == 6
    assert (cur["finished"], cur["succeeded"], cur["failed"]) == (1, 1, 0) and cur["success_pct"] == 100  # runs only
    assert len(d["lanes"]) == 1  # a skill turn is no lane
    assert {x["date"]: x["cost_usd"] for x in d["series"]}["2026-06-09"] == pytest.approx(1.5)
    assert {x["date"]: x["cost_usd"] for x in d["series"]}["2026-06-10"] == pytest.approx(0.25)
    b = d["breakdowns"]
    role = {r["key"]: r for r in b["by_role"]}["skills"]
    board = {r["key"]: r for r in b["by_board"]}["skills"]
    assert (role["count"], role["cost_usd"]) == (2, pytest.approx(0.75)) and board["label"] == "Skills"
    assert (board["count"], board["cost_usd"]) == (2, pytest.approx(0.75))
    repos = {r["key"]: r for r in b["by_repo"]}
    assert repos["test"]["cost_usd"] == pytest.approx(1.5) and repos["test"]["count"] == 1  # the count stays runs
    assert repos["other"]["cost_usd"] == pytest.approx(0.25) and repos["other"]["count"] == 0


def test_skill_turns_follow_the_repo_filter_and_a_workflow_filter_drops_them(client, two):
    _skills_toggle(client)
    _seed_skill_spend(client, two)
    d = dash(client, repo="other")
    assert d["kpis"]["current"]["cost_usd"] == pytest.approx(0.25)
    assert {r["key"]: r for r in d["breakdowns"]["by_role"]}["skills"]["count"] == 1
    d = dash(client, workflow="default")
    assert d["kpis"]["current"]["cost_usd"] == pytest.approx(1.0)
    assert "skills" not in {r["key"] for r in d["breakdowns"]["by_role"]}


def test_skill_turns_are_left_out_while_the_toggle_is_off(client, two):
    _seed_skill_spend(client, two)
    d = dash(client)
    assert d["kpis"]["current"]["cost_usd"] == pytest.approx(1.0)
    assert "skills" not in {r["key"] for r in d["breakdowns"]["by_role"]} | {r["key"] for r in d["breakdowns"]["by_board"]}
