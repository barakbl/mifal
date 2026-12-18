"""The built-in "Ground it" skill (#1048): seeding, the ticket chat button and the fake agent's grounded proposal."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from api_helpers import R, ctx_of, set_features
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_skill_runner import WRITE, Spy

from mifal import skills as skills_mod
from mifal.db import SkillRow, SkillRuleRow
from mifal.home import home_engine
from mifal.skill_runner import SEED_DIR

GROUND = skills_mod.GROUND_ID


def _home(live):
    return live.app.state.hub.home


def _spy(live):
    ctx = ctx_of(live)
    spy = Spy(ctx.runtime.ports.agents)
    ctx.runtime.ports.agents = spy
    return spy


def _turn(live, text="ground this [fake:exists=server/src/mifal/skills.py]"):
    return live.post(f"{R}/issues/draft/chat", json={
        "title": "Seed a skill", "messages": [{"role": "user", "content": text}], "skill": {"id": GROUND}})


def test_seeded_approved_with_read_tools_budget_and_effort(live):
    with Session(home_engine(_home(live))) as s:
        row = s.get(SkillRow, GROUND)
    assert row.builtin and row.source_kind == "builtin" and row.label == "Ground it"
    assert row.approved_at is not None and row.allowed_tools == '["ReadRepo", "ReadBrain"]'
    assert row.budget_usd == 1.0 and row.effort == "medium" and row.icon == "search"


def test_on_for_the_ticket_chat_only(live):
    home = _home(live)
    assert GROUND in [a.skill.id for a in skills_mod.active_for(home, "test", "ticket")]
    for chat in ("run", "followups", "workflow"):
        assert GROUND not in [a.skill.id for a in skills_mod.active_for(home, "test", chat)]
    set_features(home, skill_buttons=True)
    body = live.get("/api/skills/active", params={"chat": "ticket", "repo": "test"}).json()
    assert GROUND in str(body), body


def test_a_removed_rule_sticks_when_seeding_again(live):
    home = _home(live)
    with Session(home_engine(home)) as s:
        for r in s.exec(select(SkillRuleRow).where(SkillRuleRow.skill_id == GROUND)).all():
            s.delete(r)
        s.commit()
    skills_mod.seed_builtin_skills(home_engine(home))
    assert GROUND not in [a.skill.id for a in skills_mod.active_for(home, "test", "ticket")]


def test_skill_md_has_the_required_parts():
    text = (SEED_DIR / "ground-it" / "SKILL.md").read_text()
    for part in ("name: ground-it", "**Already exists**", "**Facts from the code", "**Decided before**", "**Out of scope**",
                 "`split`", "at most 2 questions", "Do not invent facts"):
        assert part in text, part


def test_a_turn_reads_but_never_writes_and_starts_with_already_exists(live):
    set_features(_home(live), skill_buttons=True)
    spy = _spy(live)
    before = datetime.now(timezone.utc).date().isoformat()
    res = _turn(live)
    after = datetime.now(timezone.utc).date().isoformat()
    assert res.status_code == 200, res.text
    req = spy.requests[0]
    assert not WRITE & set(req.tools) and {"Skill", "Read", "Grep", "Glob"} <= set(req.tools)
    assert req.max_budget_usd == 1.0
    body = res.json()
    assert body["reply"].startswith("[skill ground-it]")
    ctx = body["proposal"]["context"]
    assert ctx.startswith("**Already exists**") and "server/src/mifal/skills.py" in ctx.split("**Facts")[0]
    date = re.search(r"\*\*Facts from the code \((\d{4}-\d{2}-\d{2})\)\*\*", ctx)
    assert date and date.group(1) in (before, after)
    assert any("Out of scope" in a for a in body["proposal"]["acceptance"])
    assert not body.get("split")


def test_questions_are_cards_at_most_two(live):
    set_features(_home(live), skill_buttons=True)
    body = _turn(live, "ground this [fake:questions]").json()
    assert 1 <= len(body["questions"]) <= 2
