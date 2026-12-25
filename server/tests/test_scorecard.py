"""The run scorecard (#1207): built from run files with no model, stored, rebuilt on a new builder version, served by the API."""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy
from api_helpers import app_client, ctx_of
from cli_helpers import make_git_repo
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal import features
from mifal.config import load_project
from mifal.db import ManagerEventRow, RunRow, ScorecardRow, SettingRow, create_tables, make_engine
from mifal.runtime import scorecard
from mifal.runtime.paths import BRAIN_JSON, DECISIONS_JSON, VERDICT_JSON, RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import RunError, RunRecord, StepRecord
from mifal.schemas.run_origin import RunActor, StepRerun
from mifal.schemas.stubs import Handoff

TOGGLE = "mifal-1204-challenger"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _at(minutes: int) -> str:
    return (NOW + timedelta(minutes=minutes)).isoformat()


def step(i: int, role: str | None, name: str, node: str | None = None, **kw) -> StepRecord:
    ntype = kw.pop("node_type", "agent" if role else "check")
    base = dict(id=f"{i:02d}-{name.lower()}", index=i, node_id=node or name.lower(), node_type=ntype, node_name=name,
                role=role, status="succeeded", cost_usd=1.0)
    return StepRecord(**{**base, **kw})


def run(steps: list[StepRecord], *, ticket="101", seq=1, status="succeeded", cost: float | None = None, **kw) -> RunRecord:
    return RunRecord(
        ticket=ticket, seq=seq, kind="issue", status=status, created_at=_at(0), finished_at=_at(30), steps=steps,
        cost_usd=sum(s.cost_usd for s in steps) if cost is None else cost, **kw)


def clean_steps() -> list[StepRecord]:
    return [step(1, "planner", "Planner"), step(2, "coder", "Coder"), step(3, None, "Tests"),
            step(4, "reviewer", "Code review")]


@pytest.fixture
def paths(project) -> RuntimePaths:
    return RuntimePaths(project)


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


def seed(paths: RuntimePaths, engine, record: RunRecord) -> RunRecord:
    save_record(paths, record)
    RunIndex(paths.project, engine).upsert(record)
    return record


def verdict(paths: RuntimePaths, record: RunRecord, step_id: str, findings: list[dict]) -> None:
    d = paths.step_dir(record.ticket, record.seq, step_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": findings}))


def build(paths, engine, record) -> dict:
    return scorecard.build(paths, engine, record)


# ---- fixture runs --------------------------------------------------------------------------------------------------


def test_a_clean_pass(paths, engine):
    card = build(paths, engine, run(clean_steps(), started_by=RunActor(kind="sync", actor="sync", action="ready")))
    assert card["clean_pass"] is True
    assert card["rework"] == {"steps": 0, "cost_usd": 0.0, "run_cost_usd": 4.0, "share": 0.0, "ticket_prior_runs": 0}
    assert card["rework_origin"] is None
    assert card["review"]["rounds"] == 1 and card["plan"]["planner_steps"] == 1 and card["code"]["coder_steps"] == 1
    assert card["money"]["by_role"] == {"check": 1.0, "coder": 1.0, "planner": 1.0, "reviewer": 1.0}


def test_a_pass_after_three_review_rounds(paths, engine):
    steps = [step(1, "planner", "Planner"), step(2, "coder", "Coder"), step(3, "reviewer", "Code review"),
             step(4, "coder", "Coder"), step(5, "reviewer", "Code review"),
             step(6, "coder", "Coder"), step(7, "reviewer", "Code review")]
    rec = run(steps)
    verdict(paths, rec, "03-code review", [{"severity": "blocking", "summary": "Fix a", "file": "a.py"}])
    verdict(paths, rec, "05-code review", [{"severity": "should_fix", "summary": "Fix b", "file": "b.py"}])
    card = build(paths, engine, rec)
    assert card["review"]["rounds"] == 3 and card["code"]["coder_steps"] == 3
    assert card["clean_pass"] is False
    assert card["rework"]["steps"] == 4  # coder x2 more, reviewer x2 more
    assert card["rework"]["cost_usd"] == 4.0 and card["rework"]["share"] == round(4 / 7, 4)
    assert card["rework_origin"] == "code"
    findings = card["review"]["serious_findings"]["Code review"]
    assert findings["total"] == 2 and findings["not_reached"] + findings["open_at_delivery"] + findings["fixed"] + findings["raised_again"] + findings["withdrawn"] == 2


def test_a_failure_on_a_limit(paths, engine):
    steps = [step(1, "planner", "Planner"), step(2, "coder", "Coder", status="failed", num_turns=40,
                                                  error=RunError(reason="limit:turns", message="m"))]
    card = build(paths, engine, run(steps, status="failed", error=RunError(reason="limit:turns", message="m")))
    assert card["result"] == {"status": "failed", "error_reason": "limit:turns"}
    assert card["code"]["limits_hit"] == 1 and card["code"]["turns"] == 40
    assert card["rework_origin"] == "limit" and card["clean_pass"] is False


def test_a_run_rescued_by_a_manager_action(paths, engine):
    from mifal.runtime.manager import store

    rec = run(clean_steps(), ticket="102")
    store.add_event(engine, "action", "reran the checks", at=NOW + timedelta(minutes=10), ticket=102)
    store.add_event(engine, "action", "after the run ended", at=NOW + timedelta(minutes=90), ticket=102)
    store.add_event(engine, "action", "another ticket", at=NOW + timedelta(minutes=10), ticket=7)
    card = build(paths, engine, rec)
    assert card["help"]["manager_actions"] == 1
    assert card["clean_pass"] is False


def test_a_ticket_with_two_runs(paths, engine):
    first = build(paths, engine, run(clean_steps(), status="failed", error=RunError(reason="checks", message="m")))
    second = build(paths, engine, run(clean_steps(), seq=2))
    assert first["rework"]["ticket_prior_runs"] == 0
    assert second["rework"] == {"steps": 0, "cost_usd": 4.0, "run_cost_usd": 4.0, "share": 1.0, "ticket_prior_runs": 1}
    assert second["clean_pass"] is False and second["rework_origin"] == "ticket"


# ---- determinism and unknown ---------------------------------------------------------------------------------------


def test_building_twice_gives_the_same_json_and_an_old_run_has_unknowns(paths, engine):
    rec = run(clean_steps())  # no started_by, rerun, max_turns, events, decisions: a run from before #1206
    one, two = build(paths, engine, rec), build(paths, engine, rec)
    assert json.dumps(one) == json.dumps(two)
    assert one["help"]["owner_reruns"] == "unknown" and one["help"]["inspector_notes"] == "unknown"
    assert one["plan"]["questions_asked"] == "unknown" and one["money"]["brain_bytes_per_prompt"] == "unknown"
    assert one["clean_pass"] is True


def test_a_second_planner_step_without_a_reason_is_unknown(paths, engine):
    steps = [step(1, "planner", "Planner"), step(2, "planner", "Planner"), step(3, "coder", "Coder")]
    card = build(paths, engine, run(steps))
    assert card["plan"]["planner_reruns"] == {"unknown": 1}


def test_questions_and_brain_bytes_come_from_the_step_files(paths, engine):
    rec = run(clean_steps(), started_by=RunActor(kind="owner", actor="owner", action="retry"))
    d = paths.step_dir(rec.ticket, rec.seq, "01-planner")
    d.mkdir(parents=True)
    (d / DECISIONS_JSON).write_text(json.dumps([
        {"id": "d1", "source": "ticket", "settled_by": "owner", "settled_where": "mifal"},
        {"id": "d2", "source": "ticket", "settled_by": "owner", "settled_where": "manager"},
        {"id": "d3", "source": "ticket", "settled_by": "skipped"},
        {"id": "d4", "source": "plan", "settled_by": "planner"},
    ]))
    for sid, size in (("01-planner", 100), ("02-coder", 300)):
        sd = paths.step_dir(rec.ticket, rec.seq, sid)
        sd.mkdir(parents=True, exist_ok=True)
        (sd / BRAIN_JSON).write_text(json.dumps({"bytes": size}))
    card = build(paths, engine, rec)
    assert card["plan"]["questions_asked"] == 3
    assert card["plan"]["questions_settled_by"] == {"owner": 1, "coder_decides": 0, "skipped": 1, "manager": 1}
    assert card["money"]["brain_bytes_per_prompt"] == 200
    assert card["help"]["owner_reruns"] == 1 and card["clean_pass"] is False


# ---- where the rework started --------------------------------------------------------------------------------------


def _two_coders(**coder_kw) -> list[StepRecord]:
    return [step(1, "planner", "Planner"), step(2, "coder", "Coder", **coder_kw), step(3, "coder", "Coder")]


@pytest.mark.parametrize("name,record,origin", [
    ("ticket by seq", lambda: run(_two_coders(), seq=2), "ticket"),
    ("ticket by rerun reason", lambda: run([
        step(1, "planner", "Planner"), step(2, "planner", "Planner", rerun=StepRerun(reason="ticket_changed"))]), "ticket"),
    ("limit", lambda: run(_two_coders(error=RunError(reason="limit:cost", message="m"))), "limit"),
    ("environment", lambda: run(_two_coders(failure_category="environment")), "environment"),
    ("repair is environment", lambda: run(_two_coders(), repairs={"tests": 1}), "environment"),
    ("plan by a second planner", lambda: run([step(1, "planner", "Planner"), step(2, "planner", "Planner")]), "plan"),
    ("plan by a departure", lambda: run(_two_coders(handoff=Handoff(decision_changes=[
        {"id": "d1", "new_choice": "x", "why": "y"}]))), "plan"),
    ("code", lambda: run(_two_coders()), "code"),
    ("no rework", lambda: run(clean_steps()), None),
    ("order: ticket before limit", lambda: run(_two_coders(error=RunError(reason="limit:cost", message="m")), seq=2), "ticket"),
    ("order: limit before environment", lambda: run(_two_coders(error=RunError(reason="limit:cost", message="m"),
                                                               failure_category="environment")), "limit"),
    ("order: environment before plan", lambda: run([step(1, "planner", "Planner"), step(2, "planner", "Planner"),
                                                    step(3, "coder", "Coder", failure_category="environment")]), "environment"),
])
def test_the_origin_rules(paths, engine, name, record, origin):
    assert build(paths, engine, record())["rework_origin"] == origin, name


def test_a_review_round_of_only_false_alarms_is_review_false_alarm():
    rows = [{"severity": "blocking", "outcome": "not_confirmed", "node_id": "code review", "round": 1, "reviewer": "x"}]
    assert scorecard._false_alarm(rows) is True  # noqa: SLF001
    assert scorecard._false_alarm(rows + [{**rows[0], "outcome": "fixed"}]) is False  # noqa: SLF001
    assert scorecard._false_alarm([{**rows[0], "severity": "nice_to_have"}]) is False  # noqa: SLF001


# ---- storage -------------------------------------------------------------------------------------------------------


def test_the_card_is_stored_once_and_rebuilt_on_a_new_version(paths, engine, monkeypatch):
    seed(paths, engine, run(clean_steps()))
    first = scorecard.ensure(paths, engine, "101", 1)
    assert first is not None and first.version == scorecard.VERSION
    calls: list[int] = []
    real = scorecard.build
    monkeypatch.setattr(scorecard, "build", lambda *a: calls.append(1) or real(*a))
    again = scorecard.ensure(paths, engine, "101", 1)
    assert calls == [] and again.data_json == first.data_json
    monkeypatch.setattr(scorecard, "VERSION", scorecard.VERSION + 1)
    rebuilt = scorecard.ensure(paths, engine, "101", 1)
    assert calls == [1] and rebuilt.version == scorecard.VERSION
    with Session(engine) as s:
        assert len(s.exec(select(ScorecardRow)).all()) == 1


def test_two_builds_of_one_run_at_once_both_get_the_card(paths, engine):
    seed(paths, engine, run(clean_steps()))
    both_ready = threading.Barrier(2, timeout=30)
    seen = threading.local()

    @sqlalchemy.event.listens_for(engine, "before_cursor_execute")
    def _meet(conn, cursor, statement, *a):  # both builds are past their read before either one inserts
        if statement.lstrip().upper().startswith("INSERT INTO SCORECARD") and not getattr(seen, "waited", False):
            seen.waited = True
            try:
                both_ready.wait()
            except threading.BrokenBarrierError:
                pass

    out: list = []
    errors: list[BaseException] = []

    def work() -> None:
        try:
            out.append(scorecard.ensure(paths, engine, "101", 1))
        except BaseException as exc:  # noqa: BLE001 - reported by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=work, name="run-scorecard-test") for _ in range(2)]
    try:
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)
    finally:
        sqlalchemy.event.remove(engine, "before_cursor_execute", _meet)
    assert not any(th.is_alive() for th in threads)
    assert errors == [] and len(out) == 2 and all(c is not None for c in out)
    with Session(engine) as s:
        assert len(s.exec(select(ScorecardRow)).all()) == 1


def test_a_run_that_is_not_finished_gets_no_card(paths, engine):
    seed(paths, engine, run(clean_steps(), status="waiting"))
    assert scorecard.ensure(paths, engine, "101", 1) is None
    assert scorecard.ensure(paths, engine, "999", 1) is None  # no run.json
    with Session(engine) as s:
        assert s.exec(select(ScorecardRow)).all() == []


def test_the_backfill_builds_the_last_30_days_once(paths, engine):
    old = run(clean_steps(), ticket="1")
    old.finished_at = (NOW - timedelta(days=31)).isoformat()
    new = run(clean_steps(), ticket="2")
    new.finished_at = (NOW - timedelta(days=2)).isoformat()
    parked = run(clean_steps(), ticket="3", status="waiting")
    for r in (old, new, parked):
        seed(paths, engine, r)
    assert scorecard.backfill(paths, engine, NOW) == 1
    with Session(engine) as s:
        assert [r.ticket for r in s.exec(select(ScorecardRow)).all()] == ["2"]
        assert s.get(SettingRow, scorecard.BACKFILL_KEY) is not None
    seed(paths, engine, run(clean_steps(), ticket="4"))
    assert scorecard.backfill(paths, engine, NOW) == 0  # once


# ---- the side job --------------------------------------------------------------------------------------------------


def _rows(engine) -> list[ScorecardRow]:
    with Session(engine) as s:
        return list(s.exec(select(ScorecardRow)).all())


def _done(h: Harness, key=("101", 1)) -> None:
    async def go():
        h.rt._run_done(key)  # noqa: SLF001
        await asyncio.gather(*list(h.rt._background))  # noqa: SLF001 - the side job the run end spawned

    asyncio.run(go())


def test_the_side_job_builds_a_finished_run_once(tmp_path):
    h = Harness(tmp_path)
    features.set_feature(h.project.home, TOGGLE, "on")
    seed(h.paths, h.engine, run(clean_steps()))
    _done(h)
    assert [(r.ticket, r.seq) for r in _rows(h.engine)] == [("101", 1)]
    built = _rows(h.engine)[0].built_at
    _done(h)  # the hook fires again: the row is at the current version
    assert [r.built_at for r in _rows(h.engine)] == [built]


def test_the_side_job_skips_a_parked_run_and_the_toggle_off(tmp_path):
    h = Harness(tmp_path)
    seed(h.paths, h.engine, run(clean_steps(), ticket="101"))
    seed(h.paths, h.engine, run(clean_steps(), ticket="102", status="waiting"))
    _done(h, ("101", 1))  # toggle off (the default)
    assert _rows(h.engine) == []
    features.set_feature(h.project.home, TOGGLE, "on")
    _done(h, ("102", 1))  # parked
    assert _rows(h.engine) == []


# ---- the API -------------------------------------------------------------------------------------------------------


def test_the_api_serves_one_card_and_a_list_behind_the_toggle(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        ctx = ctx_of(c)
        paths = RuntimePaths(ctx.project)
        recent = datetime.now(timezone.utc)
        rec = run(clean_steps(), ticket="55")
        rec.finished_at = recent.isoformat()
        seed(paths, ctx.engine, rec)
        seed(paths, ctx.engine, run(clean_steps(), ticket="56", status="waiting"))
        assert c.get("/api/repos/test/scorecards/55/1").status_code == 404  # off
        assert c.get("/api/repos/test/scorecards").json()["scorecards"] == []
        features.set_feature(ctx.project.home, TOGGLE, "on")
        body = c.get("/api/repos/test/scorecards/55/1").json()
        assert body["ticket"] == "55" and body["scorecard"]["clean_pass"] is True
        assert c.get("/api/repos/test/scorecards/56/1").status_code == 404  # parked
        assert c.get("/api/repos/test/scorecards/9/9").status_code == 404
        listed = c.get("/api/repos/test/scorecards").json()["scorecards"]
        assert [(s["ticket"], s["seq"]) for s in listed] == [("55", 1)]
        far = (recent - timedelta(days=60)).isoformat()
        assert c.get("/api/repos/test/scorecards", params={"until": far}).json()["scorecards"] == []
        assert c.get("/api/repos/test/scorecards", params={"since": "nope"}).status_code == 422


# ---- "Seen before" (#1312 D22) -------------------------------------------------------------------------------------


def _failed(paths, engine, ticket: str, minutes_ago: float, reason: str = "checks-timeout", seq: int = 1) -> RunRecord:
    rec = run(clean_steps(), ticket=ticket, seq=seq, status="failed", error=RunError(reason=reason, message="m"))
    rec.finished_at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return seed(paths, engine, rec)


def test_seen_before_counts_other_failed_runs_with_the_same_reason(paths, engine):
    day = 24 * 60
    _failed(paths, engine, "200", 0)  # this run
    for i, t in enumerate(["201", "202", "203", "204", "205", "206", "207"]):
        _failed(paths, engine, t, (i + 1) * day)  # 1..7 days ago: seven in the window
    _failed(paths, engine, "208", 31 * day)  # too old
    _failed(paths, engine, "209", 2 * day, reason="other")  # another reason
    _failed(paths, engine, "200", 3.5 * day, seq=2)  # a run of the same ticket counts like any other
    seen = scorecard.seen_before(engine, "200", 1, NOW)
    assert seen is not None and seen["count"] == 8 and seen["days"] == 30
    assert len(seen["runs"]) == 6
    assert [r["ticket"] for r in seen["runs"]] == ["201", "202", "203", "200", "204", "205"]  # newest first; 200/2 is the same ticket


def test_seen_before_is_none_for_a_run_that_did_not_fail(paths, engine):
    seed(paths, engine, run(clean_steps(), ticket="300"))
    assert scorecard.seen_before(engine, "300", 1, NOW) is None
    assert scorecard.seen_before(engine, "999", 1, NOW) is None


def test_make_keeps_the_stored_card_when_the_rebuild_fails(paths, engine, monkeypatch):
    """#1312 D23: "Make scorecard" never leaves a run without a card: the old row stays when the build raises."""
    seed(paths, engine, run(clean_steps(), ticket="400"))
    before = scorecard.ensure(paths, engine, "400", 1)
    assert before is not None

    def boom(*_a, **_k):
        raise RuntimeError("build failed")

    monkeypatch.setattr(scorecard, "build", boom)
    with pytest.raises(RuntimeError):
        scorecard.make(paths, engine, "400", 1)
    kept = _rows(engine)
    assert [(r.ticket, r.seq, r.data_json) for r in kept] == [("400", 1, before.data_json)]


def test_the_api_makes_a_scorecard_on_demand_and_serves_seen_before(tmp_path, web_dist):
    """#1312 D23, D22: POST builds the card now (free); a failed run's card says how often the reason was seen before."""
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        ctx = ctx_of(c)
        paths = RuntimePaths(ctx.project)
        now = datetime.now(timezone.utc)
        for ticket, ago in (("70", 0), ("71", 1), ("72", 2)):
            rec = run(clean_steps(), ticket=ticket, status="failed", error=RunError(reason="checks-timeout", message="m"))
            rec.finished_at = (now - timedelta(days=ago)).isoformat()
            seed(paths, ctx.engine, rec)
        url = "/api/repos/test/scorecards"
        assert c.post(f"{url}/70/1").status_code == 404  # off
        features.set_feature(ctx.project.home, TOGGLE, "on")
        made = c.post(f"{url}/70/1")
        assert made.status_code == 200 and made.json()["scorecard"]["ticket"] == "70"
        assert made.json()["seen_before"]["count"] == 2
        assert [r["ticket"] for r in c.get(f"{url}/70/1").json()["seen_before"]["runs"]] == ["71", "72"]
        assert c.post(f"{url}/9/9").status_code == 404
