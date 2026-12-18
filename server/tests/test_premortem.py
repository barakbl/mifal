"""The built-in Premortem skill (#1050): seeding, the 3-to-5 risks with a fixed sign, the repo's per-sign rates in the
prompt, the Risks section text, and storing the applied risks with the issue."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api_helpers import ctx_of, R, set_features
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import premortem
from mifal.db import PremortemRiskRow, SkillRow, SuggestionRow, SkillRuleRow, create_tables, make_engine
from mifal.home import home_engine
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import (
    PREMORTEM_SIGNS, FeedbackRef, PremortemRisk, PremortemSave, RunError, RunRecord, StepRecord, StepReview,
)

BASE = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _iso(i: int) -> str:
    return (BASE + timedelta(hours=i)).isoformat()


def _step(i: int, **kw) -> StepRecord:
    base = dict(id=f"{i:02d}-x", index=i, node_id=f"n{i}", node_type="agent", node_name="x", status="succeeded")
    return StepRecord(**{**base, **kw})


def _run(i: int, status="succeeded", kind="issue", steps=None, error=None, feedback=None) -> RunRecord:
    return RunRecord(
        ticket=str(100 + i), seq=1, kind=kind, status=status, created_at=_iso(i), steps=steps or [],
        error=RunError(reason=error, message="m") if error else None,
        feedback=FeedbackRef(kind=feedback, pr_number=1, review_id=1, reviewer="r", submitted_at=_iso(i)) if feedback else None,
    )


def _index(project, records):
    engine = make_engine(project.db_path)
    create_tables(engine)
    idx = RunIndex(project, engine)
    for r in records:
        save_record(RuntimePaths(project), r)
        idx.upsert(r)
    return engine


def _risk(sign="check_failed:tests", **kw) -> PremortemRisk:
    return PremortemRisk(**{**dict(
        risk="A test breaks", why_here="tests/test_x.py", likelihood="medium", sign=sign, prevention="Run it first"), **kw})


# ---- rates ---------------------------------------------------------------------------------------------------------


def test_fewer_than_ten_finished_runs_give_no_rates_and_the_prompt_says_so(project):
    engine = _index(project, [_run(i) for i in range(9)] + [_run(50, status="running")])
    assert premortem.sign_rates(project, engine) is None
    text = premortem.prompt_section(None)
    assert "fewer than 10 finished runs" in text and "no rates" in text and "%" not in text


def test_rates_count_each_sign_once_per_run_over_the_last_90_finished_runs(project):
    failing_tests = _step(1, node_type="check", status="failed", check_kind="test")
    runs = [_run(i) for i in range(100)]
    runs[99] = _run(99, steps=[failing_tests, failing_tests], error="limit:agent_timeout")
    runs[98] = _run(98, steps=[_step(1, review=StepReview(kind="questions", status="answered"))], feedback="conflict")
    runs[97] = _run(97, steps=[_step(1, failure_category="environment", flaky_known=["t::a"])], feedback="sendback")
    runs[0] = _run(0, steps=[failing_tests])  # older than the last 90: not counted
    engine = _index(project, runs)
    rates = premortem.sign_rates(project, engine)
    assert rates is not None and rates.runs == 90
    by = rates.by_sign
    assert set(by) == set(PREMORTEM_SIGNS)
    assert by["check_failed:tests"] == 1 / 90 and by["timeout"] == 1 / 90
    assert by["planner_question"] == 1 / 90 and by["merge_conflict"] == 1 / 90
    assert by["environment"] == 1 / 90 and by["flaky_test"] == 1 / 90 and by["send_back"] == 1 / 90
    assert by["after_merge"] == 0 and by["review_blocking"] == 0
    text = premortem.prompt_section(rates)
    assert "last 90 finished runs" in text and "`check_failed:tests`: 1%" in text and "no rates" not in text


def test_a_run_shows_review_blocking_after_merge_and_other_checks(project):
    reviewer = _step(1, role="reviewer", verdict="request_changes")
    build = _step(2, node_type="check", status="failed", check_kind="build")
    e2e = _step(3, node_type="check", status="failed", check_kind="test", node_name="E2E")
    assert premortem.run_signs(_run(1, steps=[reviewer, build, e2e], feedback="verify")) == {
        "review_blocking", "check_failed:other", "check_failed:e2e", "after_merge"}


# ---- the Risks section and storage -----------------------------------------------------------------------------------


def test_section_md_has_a_line_per_risk_with_likelihood_and_prevention():
    text = premortem.section_md([_risk(), _risk("send_back", risk="Scope is vague", likelihood="high", prevention="Pin scope")])
    assert text.splitlines()[0] == "## Risks (premortem)"
    assert "- [medium] A test breaks Prevention: Run it first" in text and "- [high] Scope is vague Prevention: Pin scope" in text


def test_save_risks_replaces_the_rows_of_the_same_prompt(project):
    engine = make_engine(project.db_path)
    create_tables(engine)
    save = PremortemSave(model="m", prompt_sha="abc", risks=[_risk(), _risk("timeout")])
    premortem.save_risks(engine, 7, save)
    premortem.save_risks(engine, 7, save)
    premortem.save_risks(engine, 7, None)
    premortem.save_risks(engine, 8, PremortemSave(risks=[]))
    with Session(engine) as s:
        rows = list(s.exec(select(PremortemRiskRow)).all())
    assert [(r.issue, r.sign, r.model, r.prompt_sha, r.likelihood) for r in rows] == [
        (7, "check_failed:tests", "m", "abc", "medium"), (7, "timeout", "m", "abc", "medium")]


# ---- the skill ---------------------------------------------------------------------------------------------------


def test_premortem_is_seeded_approved_on_for_the_ticket_chat_and_removal_sticks(live):
    set_features(live.app.state.hub.home, skill_buttons=True)
    skills = {s["id"]: s for s in live.get("/api/skills").json()}
    pm = skills["premortem"]
    assert pm["builtin"] and pm["icon"] == "shield" and pm["allowed_tools"] == ["ReadRepo", "ReadBrain"]
    assert pm["budget_usd"] == 1.0 and pm["effort"] == "medium" and pm["approved_at"]
    active = live.get("/api/skills/active?repo=test&chat=ticket").json()
    assert "premortem" in [a["skill"]["id"] for a in active]
    assert "premortem" not in [a["skill"]["id"] for a in live.get("/api/skills/active?repo=test&chat=run").json()]
    assert live.put("/api/skills/premortem/rules", json={"rules": []}).status_code == 200
    from mifal import skills as skills_mod

    engine = home_engine(live.app.state.hub.home)
    skills_mod.seed_builtin_skills(engine)  # a restart
    with Session(engine) as s:
        assert len(s.exec(select(SkillRow).where(SkillRow.id == "premortem")).all()) == 1
        assert s.exec(select(SkillRuleRow).where(SkillRuleRow.skill_id == "premortem")).all() == []


def _chat(live, text="hi", skill=None):
    set_features(live.app.state.hub.home, skill_buttons=True)
    return live.post(f"{R}/issues/draft/chat", json={
        "title": "T", "messages": [{"role": "user", "content": text}], "skill": skill or {"id": "premortem"}})


class _Spy:
    def __init__(self, inner):
        self.inner, self.requests = inner, []

    async def run(self, req, on_trace):
        self.requests.append(req)
        return await self.inner.run(req, on_trace)


def _spy(live) -> _Spy:
    ctx = ctx_of(live)
    spy = _Spy(ctx.runtime.ports.agents)
    ctx.runtime.ports.agents = spy
    return spy


def test_a_premortem_turn_returns_three_risks_with_signs_and_the_meta(live):
    spy = _spy(live)
    res = _chat(live)
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["risks"]) == 3 and {r["sign"] for r in body["risks"]} <= set(PREMORTEM_SIGNS)
    assert body["proposal"] is None and body["premortem"]["prompt_sha"]
    req = spy.requests[0]
    assert "fewer than 10 finished runs" in req.prompt  # a repo with no runs gets no rates
    assert req.max_budget_usd == 1.0 and req.effort == "medium"


def test_the_repos_rates_reach_the_prompt(live):
    ctx = ctx_of(live)
    idx = RunIndex(ctx.project, ctx.engine)
    for i in range(12):
        rec = _run(i, steps=[_step(1, node_type="check", status="failed", check_kind="lint")] if i < 3 else [])
        save_record(RuntimePaths(ctx.project), rec)
        idx.upsert(rec)
    spy = _spy(live)
    assert _chat(live).status_code == 200
    assert "last 12 finished runs" in spy.requests[0].prompt and "`check_failed:lint`: 25%" in spy.requests[0].prompt


def test_the_track_record_reaches_the_prompt_after_ten_scored_tickets(live):
    ctx = ctx_of(live)
    now = datetime.now(timezone.utc).isoformat()
    with Session(ctx.engine) as s:
        for i in range(10):
            s.add(SuggestionRow(at=now, role="premortem", kind="merge_conflict", problem_key=f"premortem:{i}", ticket=i,
                                outcome="hit"))
        s.commit()
    spy = _spy(live)
    assert _chat(live).status_code == 200
    assert "Your track record in this repo (10 scored tickets)" in spy.requests[0].prompt


def test_the_premortem_scoreboard_is_one_more_role_of_the_scoreboard_route(live):
    ctx = ctx_of(live)
    with Session(ctx.engine) as s:
        s.add(SuggestionRow(at=datetime.now(timezone.utc).isoformat(), role="premortem", kind="timeout", ticket=1, outcome="hit"))
        s.commit()
    body = live.get("/api/repos/test/manager/scoreboard", params={"role": "premortem"}).json()
    assert [r["sign"] for r in body["signs"]] == ["timeout"] and body["signs"][0]["hits"] == 1
    assert live.get("/api/repos/test/manager/scoreboard").json()["kinds"] == []
    assert live.get("/api/repos/test/manager/scoreboard", params={"role": "x"}).status_code == 422


def test_an_unknown_sign_is_asked_again_once(live):
    spy = _spy(live)
    res = _chat(live, "[fake:bad-sign]")
    assert res.status_code == 200, res.text
    assert len(spy.requests) == 2 and "Your last answer was invalid" in spy.requests[1].prompt
    assert all(r["sign"] in PREMORTEM_SIGNS for r in res.json()["risks"])


def test_two_risks_are_asked_again_and_a_second_bad_answer_is_a_502(live):
    spy = _spy(live)
    assert _chat(live, "[fake:two-risks]").status_code == 200 and len(spy.requests) == 2

    class Bad:
        calls = 0

        async def run(self, req, on_trace):
            from mifal.runtime.ports import AgentResult

            Bad.calls += 1
            return AgentResult(status="ok", structured={"reply": "x", "risks": []})

    ctx_of(live).runtime.ports.agents = Bad()
    res = _chat(live)
    assert res.status_code == 502 and Bad.calls == 2


def test_six_risks_are_not_a_valid_answer(live):
    assert _chat(live, "[fake:six-risks]").status_code == 502


def test_another_chat_turn_returns_no_risks(live):
    res = live.post(f"{R}/issues/draft/chat", json={"title": "x"})
    assert res.json()["risks"] == [] and res.json()["premortem"] is None


def test_the_risks_are_stored_when_the_issue_is_created_and_updated(live):
    risks = [_risk().model_dump(), _risk("timeout").model_dump()]
    created = live.post(f"{R}/issues", json={
        "title": "With risks", "workflow": "default", "premortem": {"model": "m", "prompt_sha": "s1", "risks": risks}})
    assert created.status_code == 200, created.text
    number = created.json()["number"]
    plain = live.post(f"{R}/issues", json={"title": "Plain", "workflow": "default"}).json()["number"]
    with Session(ctx_of(live).engine) as s:
        rows = list(s.exec(select(PremortemRiskRow)).all())
    assert {(r.issue, r.sign, r.prompt_sha) for r in rows} == {(number, "check_failed:tests", "s1"), (number, "timeout", "s1")}
    assert plain not in {r.issue for r in rows}
    upd = live.patch(f"{R}/issues/{number}", json={
        "title": "With risks", "body": "b", "premortem": {"model": "m", "prompt_sha": "s2", "risks": risks[:1]}})
    assert upd.status_code == 200, upd.text
    with Session(ctx_of(live).engine) as s:
        got = sorted((r.prompt_sha, r.sign) for r in s.exec(select(PremortemRiskRow).where(PremortemRiskRow.issue == number)).all())
    assert got == [("s1", "check_failed:tests"), ("s1", "timeout"), ("s2", "check_failed:tests")]


def test_an_unknown_sign_in_a_create_request_is_422(live):
    bad = _risk().model_dump() | {"sign": "vibes"}
    res = live.post(f"{R}/issues", json={"title": "x", "premortem": {"risks": [bad]}})
    assert res.status_code == 422
