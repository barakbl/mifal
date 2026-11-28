"""Follow-ups chat (#157): the brief, the built-in "Top 5 worth doing" skill, picks, usage, refusals, the toggle."""

from __future__ import annotations

import re

from api_helpers import R, ctx_of
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_skill_runner import WRITE, Spy

from mifal import skills as skills_mod
from mifal.db import FollowUp, SkillRuleRow, SkillUsageRow
from mifal.followups_chat import MAX_BRIEF_ITEMS, build_brief
from mifal.home import home_engine, load_global_settings, save_global_settings

TOP5 = "top-5-follow-ups"


def _items(text):
    return [ln for ln in text.splitlines() if re.match(r"#\d+ \|", ln)]


def _home(live):
    return live.app.state.hub.home


def _settings(live, **kw):
    home = _home(live)
    save_global_settings(home, load_global_settings(home).model_copy(update=kw))


def _on(live):
    _settings(live, skill_buttons=True, followups_chat=True)


def _spy(live):
    ctx = ctx_of(live)
    spy = Spy(ctx.runtime.ports.agents)
    ctx.runtime.ports.agents = spy
    return spy


def _seed(live, summary, **kw) -> int:
    fields = dict(detail="", reviewer="Code review", run_ticket="7", run_seq=2, step_id="05-code-review")
    fields.update(kw)
    with Session(ctx_of(live).engine) as s:
        row = FollowUp(summary=summary, **fields)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def _chat(live, skill=None, text="what are the security ones about?"):
    return live.post(f"{R}/follow-ups/chat", json={"messages": [{"role": "user", "content": text}], "skill": skill})


def _top5(live, text="pick"):
    return _chat(live, {"id": TOP5}, text)


def _usage(live):
    with Session(home_engine(_home(live))) as s:
        return list(s.exec(select(SkillUsageRow)).all())


def test_brief_lists_open_follow_ups_ranked_and_capped():
    rows = [
        FollowUp(id=1, summary="first\nline two", run_ticket="7", run_seq=2, impact="high", effort="S", file="a.py", line=3),
        FollowUp(id=2, summary="done", run_ticket="7", run_seq=2, status="closed"),
        FollowUp(id=3, summary="ticketed", run_ticket="7", run_seq=2, status="ticket"),
        FollowUp(id=4, summary="low one", run_ticket="8", run_seq=1, reviewer="Security"),
    ]
    brief = build_brief(rows, {"7": "Add the widget"})
    lines = _items(brief)
    assert [ln.split(" |")[0] for ln in lines] == ["#1", "#4"]
    assert "a.py:3" in lines[0] and "high/S" in lines[0] and "Add the widget" in lines[0] and "first line two" in lines[0]
    assert "by Security" in lines[1] and "unranked" in lines[1]
    many = [FollowUp(id=i, summary=f"s{i}", run_ticket="1", run_seq=1) for i in range(1, MAX_BRIEF_ITEMS + 6)]
    capped = build_brief(many)
    assert len(_items(capped)) == MAX_BRIEF_ITEMS
    assert "5 more are not" in capped


def test_the_skill_is_active_only_for_the_followups_chat(live):
    home = _home(live)
    for chat in ("run", "ticket", "workflow", "telegram"):
        assert TOP5 not in [a.skill.id for a in skills_mod.active_for(home, "test", chat)]
    active = skills_mod.active_for(home, "test", "followups")
    top = next(a for a in active if a.skill.id == TOP5)
    assert top.skill.builtin and top.skill.label == "Top 5 worth doing" and top.rule.chat_type == "followups"
    assert top.skill.allowed_tools == ["ReadRepo"]


def test_a_removed_rule_sticks_when_seeding_again(live):
    home = _home(live)
    with Session(home_engine(home)) as s:
        for r in s.exec(select(SkillRuleRow).where(SkillRuleRow.skill_id == TOP5)).all():
            s.delete(r)
        s.commit()
    skills_mod.seed_builtin_skills(home_engine(home))
    assert TOP5 not in [a.skill.id for a in skills_mod.active_for(home, "test", "followups")]


def test_the_chat_is_off_by_default(live):
    _settings(live, skill_buttons=True)
    assert _chat(live).status_code == 404


def test_free_question_has_no_skill_and_no_write_tools(live):
    _on(live)
    spy = _spy(live)
    _seed(live, "one", file="a.py", line=1)
    res = _chat(live)
    assert res.status_code == 200, res.text
    req = spy.requests[0]
    assert "Skill" not in req.tools and not WRITE & set(req.tools)
    assert req.cwd == ctx_of(live).project.root
    assert "#1 |" in req.prompt and "what are the security ones about?" in req.prompt
    assert _usage(live) == []


def test_skill_turn_brief_is_ranked_and_picks_are_cards_with_drafts(live):
    _on(live)
    spy = _spy(live)
    low = _seed(live, "low priority", impact="low", effort="L")
    best = _seed(live, "best one", impact="high", effort="S", file="src/app.py", line=4, workflow_id="default")
    mid = _seed(live, "middle", impact="medium", effort="M")
    _seed(live, "closed already", status="closed")
    res = _top5(live)
    assert res.status_code == 200, res.text
    req = spy.requests[0]
    assert not WRITE & set(req.tools) and {"Skill", "Read", "Grep", "Glob"} <= set(req.tools)
    ids = [int(ln[1:].split(" ")[0]) for ln in _items(req.prompt)]
    assert ids == [best, mid, low]
    body = res.json()
    assert body["reply"].startswith("[skill top-5-follow-ups]")
    assert [p["source_ids"] for p in body["picks"]] == [[best], [mid], [low]], (body, req.prompt)
    draft = body["picks"][0]["draft"]
    assert draft["title"] == f"Fix follow-up {best}"
    assert "## Acceptance criteria" in draft["body"] and "- [ ] A test covers it" in draft["body"]
    assert f"Follow-up #{best}" in draft["body"] and "/r/test/runs/7/2" in draft["body"]
    assert "<!--" not in draft["body"]


def test_picks_are_validated_merged_and_already_fixed_listed(live):
    _on(live)
    for i in range(7):
        _seed(live, f"item {i}", impact="high")
    body = _top5(live, "pick [fake:merge] [fake:fixed] [fake:bad-ids]").json()
    assert len(body["picks"]) <= 5
    assert len(body["picks"][0]["source_ids"]) == 2  # two follow-ups merged into one pick
    assert all(999_999 not in p["source_ids"] for p in body["picks"])  # an id outside the brief is dropped
    assert len(body["already_fixed"]) == 1 and body["already_fixed"][0]["reason"]
    used = {i for p in body["picks"] for i in p["source_ids"]}
    assert not used & {f["id"] for f in body["already_fixed"]}


def test_usage_is_recorded_with_chat_type_followups(live):
    _on(live)
    _seed(live, "one")
    assert _top5(live).status_code == 200
    assert [(r.skill_id, r.chat_type, r.status) for r in _usage(live)] == [(TOP5, "followups", "ok")]


def test_an_inactive_or_unknown_skill_is_refused(live):
    _on(live)
    assert _chat(live, {"id": "nope"}).status_code == 409
    with Session(home_engine(_home(live))) as s:  # turned off for this repo and chat
        s.add(SkillRuleRow(skill_id=TOP5, scope="chat", repo="test", chat_type="followups", state="off"))
        s.commit()
    res = _top5(live)
    assert res.status_code == 409 and res.json()["reason"] == "skill_refused"


def test_the_skill_is_refused_in_other_chats(live):
    _on(live)
    res = live.post(f"{R}/issues/draft/chat", json={"title": "T", "messages": [], "skill": {"id": TOP5}})
    assert res.status_code == 409


def test_create_in_ready_on_the_chosen_board_then_link_the_sources(live):
    _on(live)
    a, b = _seed(live, "a", impact="high"), _seed(live, "b", impact="high")
    pick = _top5(live, "pick [fake:merge]").json()["picks"][0]
    assert sorted(pick["source_ids"]) == sorted([a, b])
    created = live.post(f"{R}/issues", json={
        "title": pick["draft"]["title"], "body": pick["draft"]["body"], "workflow": "default", "start": True,
    })
    assert created.status_code == 200, created.text
    out = created.json()
    assert out["started"] is True and out["workflow"] == "default"
    cards = {c["number"]: c for c in live.get(f"{R}/workflows/default/board").json()["cards"]}
    assert cards[out["number"]]["column"] != "backlog"
    linked = live.post(f"{R}/follow-ups/link", json={"ids": pick["source_ids"], "issue_number": out["number"], "issue_url": out["url"]})
    assert linked.status_code == 200, linked.text
    with Session(ctx_of(live).engine) as s:
        rows = {r.id: r for r in s.exec(select(FollowUp)).all()}
    assert {rows[a].status, rows[b].status} == {"ticket"}
    assert {rows[a].group_ticket, rows[b].group_ticket} == {out["number"]}


def test_close_these_closes_the_already_fixed_ones(live):
    _on(live)
    for i in range(3):
        _seed(live, f"item {i}")
    fixed = [f["id"] for f in _top5(live, "pick [fake:fixed]").json()["already_fixed"]]
    assert len(fixed) == 1
    assert live.post(f"{R}/follow-ups/close", json={"ids": fixed}).status_code == 200
    with Session(ctx_of(live).engine) as s:
        assert s.get(FollowUp, fixed[0]).status == "closed"
