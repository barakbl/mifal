"""Skill scopes (#138): rules, the enable review, the resolver, Grill me's seeded rule."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import app_client, set_features
from sqlalchemy import event
from sqlmodel import Session, select

from mifal import home as home_mod
from mifal import skills as skills_mod
from mifal.config import Project
from mifal.db import SkillRow, SkillRuleRow, create_home_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.runtime.agent_fake import FakeAgentRunner

FILES = {
    "skills/tidy/SKILL.md": "---\nname: Tidy\ndescription: Tidies\n---\n\nTidy.\n",
    "skills/pdf/SKILL.md": "---\nname: pdf-filler\ndescription: Fills\n---\n\nFill.\n",
}
GH = {"kind": "github", "url": "https://github.com/acme/skills"}


@pytest.fixture
def client(project: Project, web_dist: Path, monkeypatch):
    fake = FakeGitHub()
    fake.set_tree(FILES, sha="1" * 40)
    monkeypatch.setattr(skills_mod, "github_factory", lambda repo: fake)
    monkeypatch.setattr(skills_mod, "agent_factory", lambda: FakeAgentRunner())
    with app_client(project, web_dist) as c:
        r = c.post("/api/skills/import", json={"source": GH, "picks": ["skills/tidy", "skills/pdf"]})
        assert len(r.json()["imported"]) == 2, r.text
        h = home_of(c)  # the toggle mifal-139-skill-buttons: on, so the rules decide
        set_features(h, skill_buttons=True)
        yield c


def home_of(c):
    return c.app.state.hub.home


def put(c, sid, rules):
    return c.put(f"/api/skills/{sid}/rules", json={"rules": rules})


def approve(c, sid, tools=(), version=1):
    return c.post(f"/api/skills/{sid}/approve", json={"allowed_tools": list(tools), "version": version})


G_ON = {"scope": "global", "state": "on"}
G_OFF = {"scope": "global", "state": "off"}


def R(state, repo="a"):
    return {"scope": "repo", "repo": repo, "state": state}


def C(state, chat="run", repo="a"):
    return {"scope": "chat", "repo": repo, "chat_type": chat, "state": state}


def GC(state, chat):
    return {"scope": "global", "chat_type": chat, "state": state}


def active_ids(c, repo="a", chat="run"):
    return [a["skill"]["id"] for a in c.get(f"/api/skills/active?repo={repo}&chat={chat}").json()]


@pytest.mark.parametrize("rules, repo, chat, expect", [
    ([G_ON], "a", "run", True),
    ([], "a", "run", False),
    ([G_ON, R("off")], "a", "run", False),
    ([G_ON, R("off")], "b", "run", True),
    ([R("on")], "a", "ticket", True),
    ([R("on"), C("off")], "a", "run", False),
    ([R("on"), C("off")], "a", "ticket", True),
    ([G_OFF, R("off"), C("on", "telegram")], "a", "telegram", True),
    ([G_OFF, R("off"), C("on", "telegram")], "a", "run", False),
    ([C("on")], "b", "run", False),
    ([G_ON, R("off"), C("on")], "a", "run", True),
    ([GC("on", "followups")], "a", "followups", True),  # a global rule for one chat type
    ([GC("on", "followups")], "a", "run", False),
    ([GC("on", "followups")], "b", "followups", True),  # in every repo
    ([G_OFF, GC("on", "followups")], "a", "followups", True),  # beats a plain global rule
    ([G_ON, GC("off", "followups")], "a", "followups", False),
    ([G_ON, GC("off", "followups")], "a", "run", True),
    ([GC("on", "followups"), R("off")], "a", "followups", False),  # a repo rule beats it
])
def test_precedence(client, rules, repo, chat, expect):
    assert approve(client, "tidy").status_code == 200
    assert put(client, "tidy", rules).status_code == 200
    assert ("tidy" in active_ids(client, repo, chat)) is expect


def test_result_carries_the_deciding_rule_and_sorts_by_priority(client):
    for sid in ("tidy", "pdf-filler"):
        approve(client, sid)
        put(client, sid, [G_ON, R("on")])
    client.patch("/api/skills/pdf-filler", json={"priority": 5})
    out = client.get("/api/skills/active?repo=a&chat=run").json()
    # the two seeded global built-ins sort by label between them: "Good, bad & ugly", then "Grill me"
    assert [a["skill"]["id"] for a in out] == ["pdf-filler", "good-bad-ugly", "grill-me", "tidy"]
    assert out[0]["rule"] == {"scope": "repo", "repo": "a", "chat_type": None, "state": "on"}
    assert out[1]["rule"]["scope"] == "global"


def test_on_needs_the_enable_review(client):
    r = put(client, "tidy", [G_ON])
    assert r.status_code == 409 and r.json()["reason"] == "skill_not_approved"
    assert put(client, "tidy", [G_OFF]).status_code == 200  # off never needs approval
    a = approve(client, "tidy", ["WebSearch", "ReadRepo"])
    assert a.status_code == 200
    body = a.json()
    assert body["allowed_tools"] == ["ReadRepo", "WebSearch"] and body["approved_version"] == 1 and body["approved_at"]
    assert put(client, "tidy", [G_ON]).status_code == 200
    assert next(s for s in client.get("/api/skills").json() if s["id"] == "tidy")["active"] is True


def test_approve_validates(client):
    assert approve(client, "tidy", ["Bash"]).status_code == 422
    r = approve(client, "tidy", version=9)
    assert r.status_code == 409 and r.json()["reason"] == "skill_version_mismatch"
    assert approve(client, "nope").status_code == 404


def test_new_version_needs_approval_again_but_the_approved_one_stays_active(client):
    approve(client, "tidy")
    put(client, "tidy", [G_ON])
    assert "tidy" in active_ids(client)
    with Session(home_mod.home_engine(home_of(client))) as s:
        row = s.get(SkillRow, "tidy")
        row.current_version = 2
        s.add(row)
        s.commit()
    assert "tidy" in active_ids(client)  # chats keep using the approved version (#141)
    assert put(client, "tidy", [G_ON]).status_code == 200  # an On rule that already exists keeps saving
    assert put(client, "tidy", [G_ON, R("on")]).status_code == 409  # a new one needs the approval


def test_put_replaces_and_validates(client):
    approve(client, "tidy")
    put(client, "tidy", [G_ON, R("off")])
    assert put(client, "tidy", [R("on", "b")]).status_code == 200
    rules = [r for r in client.get("/api/skills/rules").json() if r["skill_id"] == "tidy"]
    assert rules == [{"skill_id": "tidy", "scope": "repo", "repo": "b", "chat_type": None, "state": "on"}]
    assert put(client, "tidy", [G_OFF, G_ON]).status_code == 422  # two rules for one place
    assert put(client, "tidy", [GC("on", "followups"), G_ON]).status_code == 200  # a chat type narrows a global rule
    assert put(client, "tidy", [{"scope": "global", "repo": "a", "chat_type": "run", "state": "on"}]).status_code == 422
    for bad in ({"scope": "global", "repo": "a", "state": "on"}, {"scope": "repo", "state": "on"},
                {"scope": "chat", "repo": "a", "state": "on"}, {"scope": "repo", "repo": "a", "chat_type": "run", "state": "on"},
                {"scope": "chat", "repo": "a", "chat_type": "nope", "state": "on"}):
        assert put(client, "tidy", [bad]).status_code == 422, bad
    assert put(client, "nope", []).status_code == 404


def test_delete_removes_rules(client):
    approve(client, "pdf-filler")
    put(client, "pdf-filler", [G_ON, R("off")])
    assert client.delete("/api/skills/pdf-filler").status_code == 204
    with Session(home_mod.home_engine(home_of(client))) as s:
        assert [r for r in s.exec(select(SkillRuleRow)).all() if r.skill_id == "pdf-filler"] == []


def test_routes_are_not_swallowed_by_skill_id(client):
    assert client.get("/api/skills/rules").status_code == 200
    assert client.get("/api/skills/active?repo=a&chat=run").status_code == 200
    assert client.get("/api/skills/active?repo=a&chat=nope").status_code == 422
    assert client.get("/api/skills/active?chat=run").status_code == 422


def test_active_for_query_count_does_not_grow_with_skills(client):
    engine = home_mod.home_engine(home_of(client))
    for sid in ("tidy", "pdf-filler"):
        approve(client, sid)
        put(client, sid, [G_ON])
    counts = [0]

    def count(*_a):
        counts[0] += 1

    event.listen(engine, "before_cursor_execute", count)
    try:
        skills_mod.active_for(home_of(client), "a", "run")
        before = counts[0]
        with Session(engine) as s:
            for i in range(5):
                s.add(SkillRow(id=f"extra-{i}", name="x", source_kind="local", label="x", approved_at=skills_mod.utcnow(), approved_version=0))
                s.add(SkillRuleRow(skill_id=f"extra-{i}", scope="global", state="on"))
            s.commit()
        counts[0] = 0
        assert len(skills_mod.active_for(home_of(client), "a", "run")) == 9  # 2 seeded built-ins + 2 + 5
        assert counts[0] == before
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_grill_me_is_on_globally_and_removal_sticks(client):
    assert "grill-me" in active_ids(client, "any", "telegram")
    put(client, "grill-me", [])
    skills_mod.seed_builtin_skills(home_mod.home_engine(home_of(client)))  # a restart
    assert "grill-me" not in active_ids(client)


def test_old_home_with_grill_me_gets_the_rule_and_approval(tmp_path):
    engine = make_engine(tmp_path / "old.db")
    with engine.begin() as conn:  # ticket 1's skills table: no approved_* columns
        conn.exec_driver_sql("CREATE TABLE skills (id VARCHAR PRIMARY KEY, name VARCHAR, source_kind VARCHAR, source VARCHAR, label VARCHAR,"
                             " icon VARCHAR, purpose VARCHAR, when_to_use VARCHAR, does VARCHAR, risks VARCHAR, model VARCHAR, effort VARCHAR,"
                             " budget_usd FLOAT, allowed_tools VARCHAR, priority INTEGER, current_version INTEGER, builtin BOOLEAN,"
                             " created_at DATETIME, updated_at DATETIME)")
        conn.exec_driver_sql("INSERT INTO skills VALUES ('grill-me','grill-me','builtin','{}','Grill me','flame','','','[]','[]',NULL,NULL,0.5,'[]',0,0,1,"
                             "'2026-01-01','2026-01-01')")
    create_home_tables(engine)
    skills_mod.seed_builtin_skills(engine)
    with Session(engine) as s:
        row = s.get(SkillRow, "grill-me")
        assert row.approved_at is not None and row.approved_version == 0
        assert s.get(SkillRuleRow, ("grill-me", "global", "", "")).state == "on"


def test_rollback_round_trip(tmp_path):
    """Dropping skill_rules (the rollback) is safe; recreating and re-seeding restores Grill me's rule only."""
    engine = make_engine(tmp_path / "rt.db")
    create_home_tables(engine)
    skills_mod.seed_builtin_skills(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE skill_rules")
    create_home_tables(engine)
    with Session(engine) as s:
        assert s.exec(select(SkillRuleRow)).all() == []
