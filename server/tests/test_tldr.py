"""The built-in tldr mode skill (#173): seeded Off, a prompt addendum in each chat while On, a style setting."""

from __future__ import annotations

from api_helpers import R, ctx_of
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import skills as skills_mod
from mifal.db import SkillRow, SkillRuleRow
from mifal.home import home_engine, load_global_settings, save_global_settings
from mifal.schemas import SKILL_CHAT_TYPES, SkillRule
from mifal.skill_runner import TLDR_MARKER, tldr_addendum


def _home(live):
    return live.app.state.hub.home


def _set_rule(live, state):
    skills_mod.put_rules(_home(live), "tldr", [SkillRule(scope="global", state=state)])


def _style(live, style):
    home = _home(live)
    save_global_settings(home, load_global_settings(home).model_copy(update={"tldr_style": style}))


class Spy:
    def __init__(self, inner):
        self.inner, self.requests = inner, []

    async def run(self, req, on_trace):
        self.requests.append(req)
        return await self.inner.run(req, on_trace)


def _spy(live):
    ctx = ctx_of(live)
    spy = Spy(ctx.runtime.ports.agents)
    ctx.runtime.ports.agents = spy
    return spy


def _draft(live):
    return live.post(f"{R}/issues/draft/chat", json={"title": "T", "messages": [{"role": "user", "content": "hi"}]})


def test_tldr_is_a_seeded_approved_builtin_with_no_rule(live):  # noqa: F811
    home = _home(live)
    with Session(home_engine(home)) as s:
        row = s.get(SkillRow, "tldr")
        assert row is not None and row.builtin and row.approved_at is not None
        assert s.exec(select(SkillRuleRow).where(SkillRuleRow.skill_id == "tldr")).first() is None
    assert [a for a in skills_mod.active_for(home, "any", "run") if a.skill.id == "tldr"] == []
    assert "tldr" in [s["id"] for s in live.get("/api/skills").json()]


def test_addendum_follows_the_rule_and_the_style(live):  # noqa: F811
    home = _home(live)
    assert tldr_addendum(home, "r", "run") == "" and tldr_addendum(None, "r", "run") == ""
    _set_rule(live, "on")
    for chat in SKILL_CHAT_TYPES:
        assert TLDR_MARKER in tldr_addendum(home, "r", chat)
    technical = tldr_addendum(home, "r", "run")
    _style(live, "human")
    human = tldr_addendum(home, "r", "run")
    assert human != technical and "no jargon" in human
    _set_rule(live, "off")
    assert tldr_addendum(home, "r", "run") == ""


def test_the_draft_chat_reply_gets_a_summary_only_while_on(live):  # noqa: F811
    spy = _spy(live)
    plain = _draft(live)
    assert plain.status_code == 200 and TLDR_MARKER not in spy.requests[-1].prompt
    assert "TL;DR" not in plain.json()["reply"]
    _set_rule(live, "on")
    on = _draft(live)
    assert TLDR_MARKER in spy.requests[-1].prompt and "**TL;DR**" in on.json()["reply"]
    _set_rule(live, "off")
    _draft(live)
    assert TLDR_MARKER not in spy.requests[-1].prompt


def test_tldr_is_not_a_skill_button(live):  # noqa: F811
    home = _home(live)
    save_global_settings(home, load_global_settings(home).model_copy(update={"skill_buttons": True}))
    _set_rule(live, "on")
    r = live.get("/api/skills/active", params={"repo": "x", "chat": "ticket"})
    assert r.status_code == 200 and "tldr" not in [a["skill"]["id"] for a in r.json()]


def test_the_style_defaults_to_technical_and_rejects_unknown_values(live):  # noqa: F811
    body = live.get("/api/settings").json()
    assert body["tldr_style"] == "technical"
    ok = live.put("/api/settings", json={**body, "tldr_style": "human"})
    assert ok.status_code == 200 and live.get("/api/settings").json()["tldr_style"] == "human"
    assert live.put("/api/settings", json={**body, "tldr_style": "poem"}).status_code == 422
