"""Phase 5 API + board (docs/research-review.md): review column, risk, research progress, review/answer routes,
templates endpoint, agent trace/files, default_effort."""

from __future__ import annotations

import json

import pytest
from api_helpers import (
    R,
    StubRuntime,
    add_issue,
    app_client,
    ctx_of,
    iso_ago,
    save_workflow,
    step,
    stub_factory,
    write_run,
)
from conftest import wf_body

from mifal import settings as settings_mod
from mifal import templates as templates_mod
from mifal.board import build_board, flow_columns
from mifal.runtime.bus import EventBus
from mifal.runtime.engine import NotWaiting
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import (
    GlobalSettings,
    RepoSettings,
    ResearchAgentRecord,
    Risk,
    StepReview,
    WorkflowGraph,
    WorkflowTemplateInfo,
)


def graph_with_review() -> WorkflowGraph:
    return WorkflowGraph.model_validate({
        "schema_version": 1,
        "nodes": [
            {"type": "start", "id": "s", "name": "Start", "position": {"x": 0, "y": 0}},
            {"type": "agent", "id": "plan", "name": "Planner", "position": {"x": 0, "y": 0}, "agent": "agent-planner.md"},
            {"type": "research", "id": "res", "name": "Research", "position": {"x": 0, "y": 0}},
            {"type": "review", "id": "rv1", "name": "Questions", "position": {"x": 0, "y": 0}},
            {"type": "agent", "id": "code", "name": "Coder", "position": {"x": 0, "y": 0}, "agent": "agent-coder.md"},
            {"type": "review", "id": "rv2", "name": "Verify", "position": {"x": 0, "y": 0}},
            {"type": "end", "id": "e", "name": "Done", "position": {"x": 0, "y": 0}},
        ],
        "edges": [
            {"id": "1", "source": "s", "target": "plan", "outcome": "done"},
            {"id": "2", "source": "plan", "target": "res", "outcome": "research"},
            {"id": "3", "source": "res", "target": "plan", "outcome": "done"},
            {"id": "4", "source": "plan", "target": "rv1", "outcome": "ask"},
            {"id": "5", "source": "rv1", "target": "plan", "outcome": "answered"},
            {"id": "6", "source": "plan", "target": "code", "outcome": "done"},
            {"id": "7", "source": "code", "target": "rv2", "outcome": "no_changes"},
            {"id": "8", "source": "rv2", "target": "s", "outcome": "answered"},
            {"id": "9", "source": "code", "target": "e", "outcome": "done"},
        ],
    })


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


@pytest.fixture
def engine(api):
    return ctx_of(api).engine


# -- board ---------------------------------------------------------------------------------------


def test_review_nodes_collapse_into_one_column():
    cols = flow_columns(graph_with_review())
    assert [c.id for c in cols] == ["node:plan", "node:res", "review", "node:code"]
    review = cols[2]
    assert review.kind == "review" and review.title == "Review" and review.node_ids == ["rv1", "rv2"]
    assert cols[1].kind == "node" and cols[1].node_type == "research"


def claim(engine, *numbers):
    from sqlmodel import Session

    from mifal.db import IssueRow
    with Session(engine) as s:
        for n in numbers:
            row = s.get(IssueRow, n)
            row.workflow_id = "p5"
            s.add(row)
        s.commit()


def _board_setup(project, engine):
    save_workflow(project, engine, "p5", graph=graph_with_review(), activate=True)
    return StubRuntime(project, engine, EventBus())


def _board(project, engine, rt):
    return build_board(project, engine, rt, "p5")


def test_waiting_card_in_review_column_with_risk_and_counts(project, api, engine):
    rt = _board_setup(project, engine)
    add_issue(engine, 1)
    add_issue(engine, 2)
    rev = StepReview(kind="questions", questions=["a?", "b?"], comment_id=77, comment_at=iso_ago(5))
    rec = write_run(
        project, engine, "1", 1, status="waiting", workflow_id="p5",
        steps=[step(1, "rv1", "Questions", "review", status="waiting", review=rev, started_at=iso_ago(100))],
        started_at=iso_ago(200),
    )
    rec.risk = Risk(level="high", note="careful")
    rec.waiting_step = rec.steps[0].id
    from mifal.runtime.runindex import RunIndex, save_record
    save_record(RuntimePaths(project), rec)
    RunIndex(project, engine).upsert(rec)
    claim(engine, 1, 2)
    board = _board(project, engine, rt)
    cards = {c.number: c for c in board.cards}
    assert cards[1].column == "review"
    run = cards[1].run
    assert run.risk.level == "high" and run.status == "waiting"
    assert run.review.kind == "questions" and run.review.questions == 2 and not run.review.answered
    assert run.review.since == rec.steps[0].started_at
    assert run.review.comment_url == "u#issuecomment-77"
    assert next(c for c in board.columns if c.id == "review").count == 1
    assert cards[2].column == "backlog"


def test_queued_continuation_with_answered_step_is_review_answered(project, api, engine):
    rt = _board_setup(project, engine)
    add_issue(engine, 1)
    rev = StepReview(kind="verify", answered_at=iso_ago(1), note="go")
    write_run(
        project, engine, "1", 1, status="queued", workflow_id="p5", started_at=iso_ago(50),
        steps=[step(1, "rv2", "Verify", "review", status="waiting", review=rev)],
    )
    claim(engine, 1)
    board = _board(project, engine, rt)
    card = board.cards[0]
    assert card.column == "review" and card.run.review.answered and card.run.review.kind == "verify"
    # a plain queued run (never started) stays in Ready
    add_issue(engine, 2)
    write_run(project, engine, "2", 1, status="queued", workflow_id="p5")
    claim(engine, 2)
    assert next(c for c in _board(project, engine, rt).cards if c.number == 2).column == "ready"


def test_research_progress_on_card(project, api, engine):
    rt = _board_setup(project, engine)
    add_issue(engine, 1)
    agents = [
        ResearchAgentRecord(index=1, question="q1", status="succeeded", dir="agents/01"),
        ResearchAgentRecord(index=2, question="q2", status="failed", dir="agents/02"),
        ResearchAgentRecord(index=3, question="q3", status="running", dir="agents/03"),
    ]
    write_run(
        project, engine, "1", 1, status="running", workflow_id="p5", active=["res"], started_at=iso_ago(10),
        steps=[step(1, "res", "Research", "research", status="running", agents=agents)],
    )
    claim(engine, 1)
    card = _board(project, engine, rt).cards[0]
    assert card.column == "node:res" and card.run.research == (2, 3)


def test_hub_counts_review(project, api, engine):
    save_workflow(project, engine, "p5", graph=graph_with_review(), activate=True)
    add_issue(engine, 1)
    add_issue(engine, 2)
    write_run(project, engine, "1", 1, status="waiting", workflow_id="p5", started_at=iso_ago(9))
    write_run(project, engine, "2", 1, status="queued", workflow_id="p5", started_at=iso_ago(9))
    from sqlmodel import Session

    from mifal.db import IssueRow
    with Session(engine) as s:
        for n in (1, 2):
            row = s.get(IssueRow, n)
            row.workflow_id = "p5"
            s.add(row)
        s.commit()
    hub = api.app.state.hub
    total, per = hub._counts(hub.get("test"))
    assert total.review == 2 and next(w for w in per if w.workflow == "p5").review == 2


# -- review routes -------------------------------------------------------------------------------


def _fake_review(rt: StubRuntime):
    async def answer(number, req, *, source="ui", author=None):
        rt.calls.append(("answer", (number, req, source)))
        if "answer" in rt.errors:
            raise rt.errors["answer"]
        return rt._summary(str(number))

    async def close(number, req):
        rt.calls.append(("close", (number, req)))
        if "close" in rt.errors:
            raise rt.errors["close"]
        return rt._summary(str(number))

    rt.answer_review, rt.close_review = answer, close


def test_answer_and_close_routes(api, stub):
    rt = stub[0]
    _fake_review(rt)
    r = api.post(f"{R}/issues/5/review/answer", json={"answers": ["x"], "note": "n"})
    assert r.status_code == 200 and r.json()["ticket"] == "5"
    assert rt.calls[-1][1][1].answers == ["x"] and rt.calls[-1][1][2] == "ui"
    r = api.post(f"{R}/issues/5/review/close", json={"note": "nothing"})
    assert r.status_code == 200 and rt.calls[-1][0] == "close"


def test_review_route_errors(api, stub):
    rt = stub[0]
    _fake_review(rt)
    rt.errors["answer"] = NotWaiting(5)
    rt.errors["close"] = NotWaiting(5)
    for path, body in (("answer", {"answers": ["x"]}), ("close", {})):
        r = api.post(f"{R}/issues/5/review/{path}", json=body)
        assert r.status_code == 409 and r.json()["reason"] == "not_waiting"
    rt.errors["answer"] = ValueError("Give at least one answer")
    r = api.post(f"{R}/issues/5/review/answer", json={})
    assert r.status_code == 422
    assert api.post(f"{R}/issues/5/review/answer", json={"answers": ["x"] * 11}).status_code == 422


# -- templates -----------------------------------------------------------------------------------


def test_templates_endpoint_passes_type_filter(api, monkeypatch):
    seen = []
    graph = graph_with_review()

    def fake(type_id=None):
        seen.append(type_id)
        return [WorkflowTemplateInfo(type="dev", id="standard", name="Development", description="d", node_count=7, graph=graph)]

    monkeypatch.setattr(templates_mod, "list_templates", fake)
    r = api.get("/api/workflow-templates?type=dev")
    assert r.status_code == 200 and r.json()[0]["id"] == "standard" and seen == ["dev"]
    assert api.get("/api/workflow-templates").status_code == 200 and seen[-1] is None


def test_create_from_template_id_and_unknown(api, monkeypatch, project):
    calls = []
    real = templates_mod.load_template

    def load(type_id, ids, template_id=None):
        if template_id == "nope":
            raise templates_mod.UnknownTemplate(type_id, template_id)
        calls.append(template_id)
        return real(type_id, ids)

    monkeypatch.setattr(templates_mod, "load_template", load)
    ensured = []
    monkeypatch.setattr(templates_mod, "ensure_template_files", lambda p, g: ensured.append(p) or [])
    body = wf_body("w1", "template", template="standard")
    assert api.post(f"{R}/workflows", json=body).status_code == 201
    assert calls == ["standard"] and len(ensured) == 1
    r = api.post(f"{R}/workflows", json={**body, "id": "w2", "template": "nope"})
    assert r.status_code == 422 and r.json()["reason"] == "unknown_template"


# -- step detail, agent trace/files ----------------------------------------------------------------


@pytest.fixture
def run(project, engine):
    return write_run(
        project, engine, "42", 1, status="running", workflow_id="p5",
        steps=[step(1, "res", "Research", "research", status="succeeded")],
    )


def _write(project, name, content, sub=""):
    d = RuntimePaths(project).step_dir("42", 1, "01-research") / sub
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(content, encoding="utf-8")


def test_step_detail_planner_research_review(api, run, project):
    _write(project, "planner.json", json.dumps({"plan_md": "p", "risk": {"level": "low", "note": "n"}, "next": "code"}))
    _write(project, "research.json", json.dumps([{"index": 1, "question": "q", "finding": None}]))
    _write(project, "review.json", json.dumps({"kind": "verify", "note": "hi"}))
    body = api.get(f"{R}/runs/42/1/steps/01-research").json()
    assert body["planner"]["risk"]["level"] == "low"
    assert body["research"] == [{"index": 1, "question": "q", "finding": None}]
    assert body["review"]["kind"] == "verify"


def test_step_detail_without_phase5_files(api, run):
    body = api.get(f"{R}/runs/42/1/steps/01-research").json()
    assert body["planner"] is None and body["research"] is None and body["review"] is None


def test_agent_trace_and_files(api, run, project):
    line = json.dumps({"seq": 1, "ts": "2026-01-01T00:00:00+00:00", "kind": "text", "data": {"text": "a"}}) + "\n"
    _write(project, "trace.jsonl", line * 2)
    _write(project, "trace.jsonl", line * 3, sub="agents/02")
    _write(project, "output.md", "agent two", sub="agents/02")
    base = f"{R}/runs/42/1/steps/01-research"
    assert len(api.get(f"{base}/trace?agent=2").json()["entries"]) == 3
    assert len(api.get(f"{base}/trace").json()["entries"]) == 2
    assert api.get(f"{base}/files/output.md?agent=2").text == "agent two"
    for bad in ("3", "0", "11", "x"):
        assert api.get(f"{base}/trace?agent={bad}").status_code in (404, 422)
        assert api.get(f"{base}/files/output.md?agent={bad}").status_code in (404, 422)
    assert api.get(f"{base}/trace?agent=3").status_code == 404
    assert api.get(f"{base}/files/..%2Foutput.md?agent=2").status_code == 404


# -- settings ------------------------------------------------------------------------------------


def test_default_effort_merge_and_save(api, project):
    assert settings_mod.effective_settings(GlobalSettings(default_effort="low"), RepoSettings()).default_effort == "low"
    eff = settings_mod.effective_settings(GlobalSettings(default_effort="low"), RepoSettings(default_effort="max"))
    assert eff.default_effort == "max"
    assert settings_mod.effective_settings(GlobalSettings(), RepoSettings()).default_effort is None
    r = api.put(f"{R}/settings", json={"default_effort": "high"})
    assert r.status_code == 200 and r.json()["effective"]["default_effort"] == "high"
    assert r.json()["overrides"]["default_effort"] == "high"
    r = api.put(f"{R}/settings", json={"default_effort": None})
    assert r.json()["effective"]["default_effort"] is None


# -- QA additions --------------------------------------------------------------------------------


def _plain_graph() -> WorkflowGraph:
    """A version with no User review node (the run's snapshot may still have one)."""
    return WorkflowGraph.model_validate({
        "schema_version": 1,
        "nodes": [
            {"type": "start", "id": "s", "name": "Start", "position": {"x": 0, "y": 0}},
            {"type": "agent", "id": "code", "name": "Coder", "position": {"x": 0, "y": 0}, "agent": "agent-coder.md"},
            {"type": "end", "id": "e", "name": "Done", "position": {"x": 0, "y": 0}},
        ],
        "edges": [
            {"id": "1", "source": "s", "target": "code", "outcome": "done"},
            {"id": "2", "source": "code", "target": "e", "outcome": "done"},
        ],
    })


def test_waiting_run_gets_a_review_column_when_the_active_version_has_none(project, api, engine):
    """A run waits at a review node of its snapshot; the active version dropped it. The card must not land in Failed."""
    save_workflow(project, engine, "p5", graph=_plain_graph(), activate=True)
    rt = StubRuntime(project, engine, EventBus())
    add_issue(engine, 1)
    rev = StepReview(kind="questions", questions=["a?"], comment_id=5)
    rec = write_run(
        project, engine, "1", 1, status="waiting", workflow_id="p5", started_at=iso_ago(30),
        steps=[step(1, "rv1", "Questions", "review", status="waiting", review=rev, started_at=iso_ago(20))],
    )
    rec.waiting_step = rec.steps[0].id
    from mifal.runtime.runindex import save_record
    save_record(RuntimePaths(project), rec)
    claim(engine, 1)
    board = _board(project, engine, rt)
    ids = [c.id for c in board.columns]
    assert board.cards[0].column == "review" and board.cards[0].run.review.questions == 1
    assert ids.index("review") == ids.index("done") - 1 and next(c for c in board.columns if c.id == "review").count == 1
    # without a waiting run the plain version has no Review column
    write_run(project, engine, "1", 2, status="succeeded", workflow_id="p5")
    assert "review" not in [c.id for c in _board(project, engine, rt).columns]


def test_step_detail_review_carries_the_comment_url(api, project, engine):
    rev = StepReview(kind="questions", questions=["q?"], comment_id=99)
    write_run(
        project, engine, "42", 1, status="waiting", workflow_id="p5",
        steps=[step(1, "rv1", "Questions", "review", status="waiting", review=rev)],
    )
    d = RuntimePaths(project).step_dir("42", 1, "01-questions")
    d.mkdir(parents=True, exist_ok=True)
    (d / "review.json").write_text(rev.model_dump_json(), encoding="utf-8")
    body = api.get(f"{R}/runs/42/1/steps/01-questions").json()
    assert body["review"]["comment_url"] == "u#issuecomment-99"
    assert body["step"]["review"]["comment_url"] == "u#issuecomment-99"
    # never stored: run.json keeps no link
    raw = json.loads(RuntimePaths(project).run_json("42", 1).read_text())
    assert raw["steps"][0]["review"].get("comment_url") is None


def test_review_without_comment_has_no_url(api, project, engine):
    write_run(
        project, engine, "43", 1, status="waiting", workflow_id="p5",
        steps=[step(1, "rv1", "Questions", "review", status="waiting", review=StepReview(kind="verify"))],
    )
    body = api.get(f"{R}/runs/43/1/steps/01-questions").json()
    assert body["review"]["kind"] == "verify" and body["review"]["comment_url"] is None  # falls back to step.review


def test_agent_trace_is_done_when_that_agent_finished(api, project, engine):
    agents = [
        ResearchAgentRecord(index=1, question="q1", status="succeeded", dir="agents/01"),
        ResearchAgentRecord(index=2, question="q2", status="running", dir="agents/02"),
    ]
    write_run(
        project, engine, "44", 1, status="running", workflow_id="p5",
        steps=[step(1, "res", "Research", "research", status="running", agents=agents)],
    )
    line = json.dumps({"seq": 1, "ts": "2026-01-01T00:00:00+00:00", "kind": "text", "data": {"text": "a"}}) + "\n"
    for sub in ("agents/01", "agents/02"):
        d = RuntimePaths(project).step_dir("44", 1, "01-research") / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / "trace.jsonl").write_text(line, encoding="utf-8")
    base = f"{R}/runs/44/1/steps/01-research/trace"
    assert api.get(f"{base}?agent=1").json()["done"] is True
    assert api.get(f"{base}?agent=2").json()["done"] is False


def test_close_review_github_failure_is_502(api, stub):
    from mifal.runtime.ports import GitHubError

    rt = stub[0]
    _fake_review(rt)
    rt.errors["close"] = GitHubError("boom")
    r = api.post(f"{R}/issues/5/review/close", json={})
    assert r.status_code == 502 and "boom" in r.json()["detail"]


def test_hub_counts_match_the_board(project, api, engine):
    """Every card the board puts in Review is counted as review by the hub, and nothing else is."""
    rt = _board_setup(project, engine)
    for n in (1, 2, 3):
        add_issue(engine, n)
    write_run(project, engine, "1", 1, status="waiting", workflow_id="p5", started_at=iso_ago(9),
              steps=[step(1, "rv1", "Questions", "review", status="waiting", review=StepReview(kind="questions"))])
    write_run(project, engine, "2", 1, status="queued", workflow_id="p5", started_at=iso_ago(9),
              steps=[step(1, "rv1", "Questions", "review", status="waiting",
                          review=StepReview(kind="questions", answered_at=iso_ago(1)))])
    write_run(project, engine, "3", 1, status="queued", workflow_id="p5")
    claim(engine, 1, 2, 3)
    board = _board(project, engine, rt)
    in_review = sorted(c.number for c in board.cards if c.column == "review")
    hub = api.app.state.hub
    _, per = hub._counts(hub.get("test"))
    counts = next(w for w in per if w.workflow == "p5")
    assert in_review == [1, 2] and counts.review == 2 and counts.ready == 1


def test_finished_card_keeps_its_risk_without_reading_run_json(project, api, engine):
    rt = _board_setup(project, engine)
    add_issue(engine, 1)
    rec = write_run(project, engine, "1", 1, status="succeeded", workflow_id="p5")
    rec.risk = Risk(level="high", note="migrations")
    from mifal.runtime.runindex import RunIndex
    RunIndex(project, engine).upsert(rec)  # the index row carries the risk; run.json on disk has none
    claim(engine, 1)
    card = _board(project, engine, rt).cards[0]
    assert card.column == "done" and card.run.risk.level == "high" and card.run.risk.note == "migrations"
