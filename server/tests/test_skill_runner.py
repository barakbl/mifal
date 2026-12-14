"""Skills in chats (#139): the shared runner, the server checks, usage rows, and the three chat endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from api_helpers import ctx_of, R, set_features
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_run_chat import _failed_run

from mifal import skills as skills_mod
from mifal.db import SkillRow, SkillRuleRow, SkillUsageRow, SkillVersionRow
from mifal.home import home_engine, load_global_settings, save_global_settings
from mifal.runtime.agent_sdk import build_options
from mifal.runtime.roles import DENIED_TOOLS
from mifal.schemas import DraftChatMessage, WorkflowChatRequest
from mifal.workflows import empty_graph

WRITE = {"Write", "Edit", "Bash", "NotebookEdit"}


class Spy:
    """Wraps the fake agent runner; keeps every request and the SKILL.md the request's cwd held at call time."""

    def __init__(self, inner):
        self.inner, self.requests, self.files = inner, [], []

    async def run(self, req, on_trace):
        self.requests.append(req)
        found = sorted((req.cwd / ".claude" / "skills").glob("*/SKILL.md"))
        self.files.append(found[0].read_text() if found else None)
        return await self.inner.run(req, on_trace)


def _home(live):
    return live.app.state.hub.home


def _spy(live):
    ctx = ctx_of(live)
    spy = Spy(ctx.runtime.ports.agents)
    ctx.runtime.ports.agents = spy
    return spy


def _toggle(live, on=True):
    home = _home(live)
    set_features(home, skill_buttons=on)


def _add_skill(live, sid="tidy", tools=(), approved=True, on="global", **fields):
    home = _home(live)
    _toggle(live)
    body = f"---\nname: {sid}\ndescription: d\n---\nBody\n".encode()
    path = skills_mod.write_snapshot(home, sid, 1, {"SKILL.md": body, "ref.md": b"x"})
    with Session(home_engine(home)) as s:
        s.add(SkillRow(id=sid, name=sid, source_kind="local", label=sid.title(), current_version=1,
                       allowed_tools=json.dumps(list(tools)), approved_version=1 if approved else None,
                       approved_at=skills_mod.utcnow() if approved else None, **fields))
        s.add(SkillVersionRow(skill_id=sid, version=1, pin="p", path=str(path)))
        if on:
            s.add(SkillRuleRow(skill_id=sid, scope=on, state="on"))
        s.commit()


def _ticket(live, skill, text="hi"):
    return live.post(f"{R}/issues/draft/chat", json={
        "title": "T", "messages": [{"role": "user", "content": text}], "skill": skill})


def _usage(live):
    with Session(home_engine(_home(live))) as s:
        return list(s.exec(select(SkillUsageRow)).all())


def test_ticket_chat_copies_the_skill_and_adds_skill_tool(live):
    _add_skill(live, tools=["WebSearch"], model="claude-x", effort="high", budget_usd=0.9)
    spy = _spy(live)
    res = _ticket(live, {"id": "tidy", "args": "be brief"})
    assert res.status_code == 200, res.text
    assert res.json()["reply"].startswith("[skill tidy]")
    req = spy.requests[0]
    assert "Skill" in req.tools and "WebSearch" in req.tools
    assert not WRITE & set(req.tools)
    assert "WebSearch" not in req.disallowed_tools and DENIED_TOOLS[0] in req.disallowed_tools
    assert (req.cwd / ".claude" / "skills" / "tidy" / "SKILL.md").is_file()
    assert (req.cwd / ".claude" / "skills" / "tidy" / "ref.md").is_file()
    assert "be brief" in req.prompt and "<notes>" in req.prompt
    assert (req.model, req.effort, req.max_budget_usd) == ("claude-x", "high", 0.9)
    assert not req.cwd.is_relative_to(ctx_of(live).project.root)  # outside the repo: its own .claude is never loaded


def test_later_turn_keeps_skill_loaded_without_args(live):
    _add_skill(live)
    spy = _spy(live)
    assert _ticket(live, {"id": "tidy", "args": "secret notes", "resume": True}).status_code == 200
    assert "still loaded" in spy.requests[0].prompt and "secret notes" not in spy.requests[0].prompt


def test_chat_defaults_apply_when_the_skill_sets_none(live):
    _add_skill(live)
    spy = _spy(live)
    _ticket(live, {"id": "tidy"})
    live.post(f"{R}/issues/draft/chat", json={"title": "T", "messages": []})
    assert spy.requests[0].model == spy.requests[1].model
    assert spy.requests[0].effort == spy.requests[1].effort == "low"


def test_plain_turn_has_no_skill(live):
    spy = _spy(live)
    live.post(f"{R}/issues/draft/chat", json={"title": "T", "messages": []})
    assert "Skill" not in spy.requests[0].tools and spy.requests[0].disallowed_tools is None
    assert _usage(live) == []


def test_skill_that_is_not_active_is_refused_every_turn(live):
    _add_skill(live, on=None)
    assert _ticket(live, {"id": "tidy"}).status_code == 409
    assert _ticket(live, {"id": "nope"}).status_code == 409
    with Session(home_engine(_home(live))) as s:
        s.add(SkillRuleRow(skill_id="tidy", scope="chat", repo="test", chat_type="run", state="on"))
        s.commit()
    assert _ticket(live, {"id": "tidy"}).status_code == 409  # on for run chats only
    with Session(home_engine(_home(live))) as s:
        s.add(SkillRuleRow(skill_id="tidy", scope="repo", repo="test", state="on"))
        s.commit()
    assert _ticket(live, {"id": "tidy", "resume": True}).status_code == 200
    with Session(home_engine(_home(live))) as s:  # turned off after it was loaded: the next turn is refused
        s.add(SkillRuleRow(skill_id="tidy", scope="chat", repo="test", chat_type="ticket", state="off"))
        s.commit()
    assert _ticket(live, {"id": "tidy", "resume": True}).status_code == 409


def test_unapproved_skill_is_refused_and_an_unapproved_update_keeps_the_approved_version(live):
    _add_skill(live, approved=False)
    assert _ticket(live, {"id": "tidy"}).status_code == 409
    _add_skill(live, sid="other")
    assert _ticket(live, {"id": "other"}).status_code == 200
    spy = _spy(live)
    with Session(home_engine(_home(live))) as s:  # a new version needs a new approval, but v1 keeps running meanwhile
        row = s.get(SkillRow, "other")
        row.current_version = 2
        s.add(row)
        s.commit()
    assert _ticket(live, {"id": "other"}).status_code == 200
    assert "Body" in spy.files[-1]


def test_write_tools_are_never_added_even_for_all_extras(live):
    _add_skill(live, tools=["WebSearch", "WebFetch", "ReadRepo"])
    spy = _spy(live)
    _ticket(live, {"id": "tidy"})
    tools = set(spy.requests[0].tools)
    assert tools >= {"Skill", "WebSearch", "WebFetch", "Read", "Grep", "Glob"}
    assert not WRITE & tools
    assert set(DENIED_TOOLS) - {"WebSearch", "WebFetch"} <= set(spy.requests[0].disallowed_tools)


def test_usage_row_is_written_per_skill_turn(live):
    _add_skill(live)
    _ticket(live, {"id": "tidy"})
    _ticket(live, {"id": "tidy", "resume": True})
    rows = _usage(live)
    assert len(rows) == 2
    r = rows[0]
    assert (r.skill_id, r.version, r.repo, r.chat_type, r.status) == ("tidy", 1, "test", "ticket", "ok")
    assert r.cost_usd > 0 and r.tokens_in > 0 and r.tokens_out > 0 and r.created_at is not None


def test_failed_skill_turn_still_writes_usage(live):
    from mifal.runtime.ports import AgentResult

    class Boom:
        async def run(self, req, on_trace):
            return AgentResult(status="error", error="boom", cost_usd=0.01)

    _add_skill(live)
    ctx_of(live).runtime.ports.agents = Boom()
    assert _ticket(live, {"id": "tidy"}).status_code == 502
    rows = _usage(live)
    assert len(rows) == 1 and rows[0].status == "error"


def test_questions_come_back_as_cards_and_proposal_still_validates(live):
    _add_skill(live)
    body = _ticket(live, {"id": "tidy"}, "[fake:questions] go").json()
    assert body["questions"][0]["options"][0]["label"] == "Small"
    assert body["proposal"] is not None and body["proposal"]["title"]
    plain = live.post(f"{R}/issues/draft/chat", json={
        "title": "T", "messages": [{"role": "user", "content": "[fake:questions]"}]})
    assert plain.json()["questions"] == []


def test_workflow_chat_skill_turn(live):
    _add_skill(live)
    spy = _spy(live)
    graph = empty_graph().model_dump(mode="json")
    res = live.post(f"{R}/workflows/default/chat", json={
        "graph": graph, "skill": {"id": "tidy"}, "messages": [{"role": "user", "content": "[fake:questions]"}]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["proposal"] is not None and body["questions"][0]["id"] == "q1"
    assert "Skill" in spy.requests[0].tools and not WRITE & set(spy.requests[0].tools)
    assert _usage(live)[0].chat_type == "workflow"
    assert live.post(f"{R}/workflows/default/chat", json={"graph": graph, "skill": {"id": "zzz"}}).status_code == 409


def test_run_chat_turn_whose_first_run_raises_records_an_error_row(live):
    _failed_run(live)
    _add_skill(live)

    class Boom:
        async def run(self, req, on_trace):
            raise RuntimeError("first run exploded")

    ctx_of(live).runtime.ports.agents = Boom()
    try:
        live.post(f"{R}/runs/3/1/chat", json={"messages": [{"role": "user", "content": "hi"}], "skill": {"id": "tidy"}})
    except RuntimeError:
        pass  # the test client re-raises server errors; the usage row is what matters here
    assert [(r.skill_id, r.chat_type, r.status) for r in _usage(live)] == [("tidy", "run", "error")]


def test_an_unapproved_skill_with_an_on_rule_is_not_active(live):
    _add_skill(live, approved=False)
    assert next(s for s in skills_mod.list_skills(_home(live)) if s.id == "tidy").active is False
    assert skills_mod.get_skill(_home(live), "tidy").active is False
    _add_skill(live, sid="ok")
    assert next(s for s in skills_mod.list_skills(_home(live)) if s.id == "ok").active is True


def test_run_chat_skill_turn_keeps_read_only_tools(live):
    _failed_run(live)
    _add_skill(live)
    spy = _spy(live)
    res = live.post(f"{R}/runs/3/1/chat", json={
        "messages": [{"role": "user", "content": "[fake:questions] hi"}], "skill": {"id": "tidy"}})
    assert res.status_code == 200, res.text
    assert res.json()["questions"][0]["id"] == "q1"
    req = spy.requests[0]
    assert "Skill" in req.tools and "Read" in req.tools and not WRITE & set(req.tools)
    assert (req.cwd / ".claude" / "skills" / "tidy" / "SKILL.md").is_file()
    assert _usage(live)[0].chat_type == "run"
    off = live.post(f"{R}/runs/3/1/chat", json={"messages": [{"role": "user", "content": "x"}], "skill": {"id": "nope"}})
    assert off.status_code == 409


def test_grill_me_builtin_prepares_from_the_seed(live):
    _toggle(live)
    spy = _spy(live)
    res = _ticket(live, {"id": "grill-me", "args": "focus on edge cases"})
    assert res.status_code == 200, res.text
    assert "grill-me" in spy.files[0] and "probing questions" in spy.files[0]
    # the seeded global rule also makes it available to the run chat
    assert [a.skill.id for a in skills_mod.active_for(_home(live), "test", "run")] == ["grill-me"]


def test_build_options_for_a_skill_turn_only_sees_the_scratch_dir(live):
    _add_skill(live)
    spy = _spy(live)
    _ticket(live, {"id": "tidy"})
    req = spy.requests[0]
    opts = build_options(req)
    assert opts.setting_sources == ["project"]
    assert opts.cwd == str(req.cwd)
    assert not any(p.name == ".claude" for p in req.cwd.parents)  # nothing above the scratch dir is a project config
    assert not (ctx_of(live).project.root / ".claude").is_relative_to(req.cwd)
    assert "Skill" in opts.allowed_tools and not WRITE & set(opts.allowed_tools)


def test_request_models_accept_skill():
    from mifal.schemas import DraftChatRequest
    req = WorkflowChatRequest(graph=empty_graph(), messages=[DraftChatMessage(role="user", content="x")],
                              skill={"id": "a", "args": "b"})
    assert req.skill.args == "b" and req.skill.resume is False
    assert DraftChatRequest().skill is None
    assert Path  # keep the import used


def test_skill_usage_table_is_added_to_an_existing_home_db_and_can_be_dropped(tmp_path):
    """Upgrade (create_home_tables on an old file), downgrade (the documented DROP TABLE), upgrade again."""
    from sqlalchemy import inspect, text

    from mifal.db import HOME_TABLES, SkillUsageRow, create_home_tables, make_engine

    engine = make_engine(tmp_path / "old.db")
    SkillUsageRow.metadata.create_all(engine, tables=[t for t in HOME_TABLES if t.name != "skill_usage"])
    assert "skill_usage" not in inspect(engine).get_table_names()
    create_home_tables(engine)
    assert "skill_usage" in inspect(engine).get_table_names()
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE skill_usage"))
    assert "skill_usage" not in inspect(engine).get_table_names()
    create_home_tables(engine)
    assert "skill_usage" in inspect(engine).get_table_names()


def test_toggle_off_refuses_skills_and_lists_only_plain_grill_me(live):
    _add_skill(live)
    _toggle(live, on=False)
    spy = _spy(live)
    r = _ticket(live, {"id": "tidy"})
    assert r.status_code == 409 and spy.requests == []
    assert _usage(live) == []
    ticket = live.get(f"/api/skills/active?repo={'test'}&chat=ticket").json()
    assert [a["skill"]["id"] for a in ticket] == ["grill-me"]
    run = live.get(f"/api/skills/active?repo={'test'}&chat=run").json()
    assert run == []


def test_toggle_on_lists_active_skills(live):
    _add_skill(live)
    ids = [a["skill"]["id"] for a in live.get(f"/api/skills/active?repo={'test'}&chat=run").json()]
    assert "tidy" in ids


def test_skill_budget_is_capped_and_falls_back_to_the_chat_budget(live):
    from mifal.skill_runner import MAX_SKILL_BUDGET_USD
    _add_skill(live, "big", budget_usd=500.0)
    _add_skill(live, "plain")
    spy = _spy(live)
    assert _ticket(live, {"id": "big"}).status_code == 200
    assert _ticket(live, {"id": "plain"}).status_code == 200
    assert spy.requests[0].max_budget_usd == MAX_SKILL_BUDGET_USD
    assert spy.requests[1].max_budget_usd == 0.5
