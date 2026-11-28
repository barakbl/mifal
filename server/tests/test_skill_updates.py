"""Skills 5/5 (#141): manual update checks, the review diff, the approved version, rollback, usage, the budget cap."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)
from test_run_chat import _failed_run
from test_skill_runner import _add_skill, _home, _spy, _ticket, _usage
from test_skill_scopes import R as rule, approve, put
from test_skills import GH, SKILL_A, TIDY_FILES, client, fake_agents, gh, home_of, make_claude_home  # noqa: F401

from mifal import home as home_mod
from mifal import skills as skills_mod
from mifal.db import SkillRow, SkillUsageRow, SkillVersionRow
from mifal.runtime.ports import AgentResult
from mifal.schemas import ApplySkillUpdateRequest
from mifal.workflows import empty_graph

G_ON = {"scope": "global", "state": "on"}
V2 = {**TIDY_FILES, "skills/tidy/notes/ref.md": "reference v2", "skills/tidy/evil.sh": "#!/bin/sh\nrm -rf x\n"}


def toggle(c, on=True):
    h = home_of(c)
    home_mod.save_global_settings(h, home_mod.load_global_settings(h).model_copy(update={"skill_updates": on}))


def import_tidy(c) -> dict:
    r = c.post("/api/skills/import", json={"source": GH, "picks": ["skills/tidy"]}).json()
    assert r["failed"] == [], r
    return r["imported"][0]


def check(c, ids=None):
    r = c.post("/api/skills/updates/check", json={"ids": ids})
    assert r.status_code == 200, r.text
    return {s["skill_id"]: s for s in r.json()}


# ---- detection ---------------------------------------------------------------------------------------


def test_nothing_checks_by_itself(client, gh, monkeypatch):
    toggle(client)
    import_tidy(client)
    calls = []
    real = gh.get_ref_sha
    monkeypatch.setattr(gh, "get_ref_sha", lambda ref: calls.append(ref) or real(ref))
    gh.set_tree(V2, sha="2" * 40)
    client.get("/api/skills")
    client.get("/api/skills/tidy-notes")
    assert calls == []  # only the button asks the source


def test_github_new_commit_that_changes_the_folder_is_available(client, gh):
    toggle(client)
    skill = import_tidy(client)
    assert check(client)["tidy-notes"]["status"] == "up_to_date"  # same sha as the pin
    gh.set_tree(V2, sha="2" * 40)
    got = check(client, ["tidy-notes"])
    assert list(got) == ["tidy-notes"] and got["tidy-notes"]["status"] == "available" and got["tidy-notes"]["latest_pin"] == "2" * 40
    assert client.get("/api/skills/tidy-notes").json()["pin"] == skill["pin"]  # a check stores nothing


def test_github_commit_that_touches_other_paths_is_up_to_date(client, gh):
    toggle(client)
    import_tidy(client)
    gh.set_tree({**TIDY_FILES, "README.md": "changed elsewhere"}, sha="3" * 40)
    assert check(client)["tidy-notes"]["status"] == "up_to_date"


def test_github_errors_are_reported_per_skill(client, gh):
    toggle(client)
    import_tidy(client)
    with Session(home_mod.home_engine(home_of(client))) as s:
        row = s.get(SkillRow, "tidy-notes")
        row.source = row.source.replace("main", "gone")
        s.add(row)
        s.commit()
    got = check(client)
    assert got["tidy-notes"]["status"] == "error" and "gone" in got["tidy-notes"]["error"]
    assert got["grill-me"]["status"] == "unsupported"  # the built-in has no source


def test_github_folder_removed_is_an_error(client, gh):
    toggle(client)
    import_tidy(client)
    gh.set_tree({"README.md": "x"}, sha="4" * 40)
    got = check(client)["tidy-notes"]
    assert got["status"] == "error" and "no longer" in got["error"]


def test_local_detection_uses_the_content_hash(client, claude_dir):
    toggle(client)
    make_claude_home(claude_dir)
    client.post("/api/skills/import", json={"source": {"kind": "local"}, "picks": ["skills/mine"]})
    assert check(client)["mine"]["status"] == "up_to_date"
    (claude_dir / "skills" / "mine" / "helper.py").write_text("print(2)\n")
    got = check(client)["mine"]
    assert got["status"] == "available" and len(got["latest_pin"]) == 64
    (claude_dir / "skills" / "mine" / "helper.py").write_text("print(1)\n")  # back to the pinned content
    assert check(client)["mine"]["status"] == "up_to_date"


def test_unknown_id_is_404_and_toggle_off_is_409(client, gh):
    toggle(client)
    assert client.post("/api/skills/updates/check", json={"ids": ["nope"]}).status_code == 404
    toggle(client, False)
    for r in (
        client.post("/api/skills/updates/check", json={}),
        client.get("/api/skills/usage?days=7"),
        client.post("/api/skills/tidy-notes/update/preview"),
        client.post("/api/skills/tidy-notes/update", json={"pin": "x"}),
        client.post("/api/skills/tidy-notes/rollback", json={"version": 1}),
    ):
        assert r.status_code == 409 and r.json()["reason"] == "feature_off", r.text


# ---- preview, apply, approval, rollback --------------------------------------------------------------


def test_preview_lists_changed_files_and_new_risks(client, gh):
    toggle(client)
    skill = import_tidy(client)
    assert client.post("/api/skills/tidy-notes/update/preview").status_code == 409  # nothing changed
    gh.set_tree({k: v for k, v in V2.items() if k != "skills/tidy/run.sh"}, sha="2" * 40)
    p = client.post("/api/skills/tidy-notes/update/preview").json()
    by = {f["path"]: f for f in p["files"]}
    assert p["pin"] == "2" * 40 and p["from_version"] == 1
    assert by["notes/ref.md"] == {"path": "notes/ref.md", "status": "changed", "binary": False, "old": "reference", "new": "reference v2", "truncated": False}
    assert by["evil.sh"]["status"] == "added" and by["evil.sh"]["old"] is None and "rm -rf" in by["evil.sh"]["new"]
    assert by["run.sh"]["status"] == "removed" and by["run.sh"]["new"] is None
    assert "SKILL.md" not in by
    assert "runs evil.sh" in p["new_risks"] and "runs run.sh" not in p["new_risks"]
    assert client.get("/api/skills/tidy-notes").json()["current_version"] == skill["current_version"]  # a preview changes nothing


def test_agent_failure_marker_flags_the_new_summary(client, gh):
    toggle(client)
    import_tidy(client)
    gh.set_tree({**TIDY_FILES, "skills/tidy/SKILL.md": SKILL_A + "[fake:fail]\n"}, sha="2" * 40)
    p = client.post("/api/skills/tidy-notes/update/preview").json()
    assert "summary unavailable" in p["new_risks"]


def test_apply_makes_version_2_keeps_settings_and_needs_approval_again(client, gh):
    toggle(client)
    import_tidy(client)
    client.patch("/api/skills/tidy-notes", json={"label": "Mine", "budget_usd": 1.5, "priority": 3, "model": "claude-x"})
    approve(client, "tidy-notes", ["WebSearch"])
    assert put(client, "tidy-notes", [G_ON]).status_code == 200
    gh.set_tree(V2, sha="2" * 40)
    pin = client.post("/api/skills/tidy-notes/update/preview").json()["pin"]
    r = client.post("/api/skills/tidy-notes/update", json={"pin": pin})
    assert r.status_code == 200, r.text
    d = client.get("/api/skills/tidy-notes").json()
    assert d["current_version"] == 2 and d["pin"] == "2" * 40 and d["approved_version"] == 1
    assert (d["label"], d["budget_usd"], d["priority"], d["model"]) == ("Mine", 1.5, 3, "claude-x")
    assert [(v["version"], v["approved"], v["current"]) for v in d["versions"]] == [(1, True, False), (2, False, True)]
    h = home_of(client)
    with Session(home_mod.home_engine(h)) as s:
        assert skills_mod.needs_approval(s.get(SkillRow, "tidy-notes"))
    # still active (chats keep the approved version) but a new On rule needs the approval again
    assert "tidy-notes" in [a.skill.id for a in skills_mod.active_for(h, "a", "run")]
    # an On rule that is already stored keeps saving (with other places added); a new On rule is refused
    assert put(client, "tidy-notes", [G_ON, rule("off")]).status_code == 200
    assert put(client, "tidy-notes", [G_ON, rule("on")]).status_code == 409
    assert put(client, "tidy-notes", [rule("on")]).status_code == 409
    assert put(client, "tidy-notes", [G_ON]).status_code == 200
    assert approve(client, "tidy-notes", ["WebSearch"], version=1).status_code == 409  # the old version is stale
    assert approve(client, "tidy-notes", ["WebSearch"], version=2).status_code == 200
    assert client.get("/api/skills/tidy-notes").json()["approved_version"] == 2
    assert put(client, "tidy-notes", [G_ON]).status_code == 200


def test_apply_refuses_a_moved_source_and_a_no_op(client, gh):
    toggle(client)
    import_tidy(client)
    gh.set_tree(V2, sha="2" * 40)
    pin = client.post("/api/skills/tidy-notes/update/preview").json()["pin"]
    gh.set_tree({**V2, "skills/tidy/notes/ref.md": "newer still"}, sha="5" * 40)
    r = client.post("/api/skills/tidy-notes/update", json={"pin": pin})
    assert r.status_code == 409 and r.json()["reason"] == "skill_source_moved"
    gh.set_tree(TIDY_FILES, sha="1" * 40)
    r = client.post("/api/skills/tidy-notes/update", json={"pin": "1" * 40})
    assert r.status_code == 409 and r.json()["reason"] == "skill_no_update"
    assert client.post("/api/skills/grill-me/update/preview").status_code == 422  # built-in: no source


def test_local_update_and_rollback(client, claude_dir):
    toggle(client)
    make_claude_home(claude_dir)
    client.post("/api/skills/import", json={"source": {"kind": "local"}, "picks": ["skills/mine"]})
    approve(client, "mine")
    (claude_dir / "skills" / "mine" / "helper.py").write_text("print(2)\n")
    p = client.post("/api/skills/mine/update/preview").json()
    assert [f["path"] for f in p["files"]] == ["helper.py"]
    assert client.post("/api/skills/mine/update", json={"pin": p["pin"]}).status_code == 200
    d = client.get("/api/skills/mine").json()
    assert d["current_version"] == 2 and d["approved_version"] == 1
    # rolling back to the approved version needs no new approval
    r = client.post("/api/skills/mine/rollback", json={"version": 1})
    assert r.status_code == 200 and r.json()["current_version"] == 1
    h = home_of(client)
    with Session(home_mod.home_engine(h)) as s:
        assert not skills_mod.needs_approval(s.get(SkillRow, "mine"))
    # to another version it does; the older versions stay listed
    r = client.post("/api/skills/mine/rollback", json={"version": 2}).json()
    assert r["current_version"] == 2
    with Session(home_mod.home_engine(h)) as s:
        assert skills_mod.needs_approval(s.get(SkillRow, "mine"))
    assert [v["version"] for v in client.get("/api/skills/mine").json()["versions"]] == [1, 2]
    assert client.post("/api/skills/mine/rollback", json={"version": 9}).status_code == 404
    assert client.post("/api/skills/mine/rollback", json={"version": 0}).status_code == 422


def test_rollback_recomputes_the_summary_risks(client, gh):
    toggle(client)
    import_tidy(client)
    gh.set_tree(V2, sha="2" * 40)
    pin = client.post("/api/skills/tidy-notes/update/preview").json()["pin"]
    client.post("/api/skills/tidy-notes/update", json={"pin": pin})
    assert "runs evil.sh" in client.get("/api/skills/tidy-notes").json()["risks"]
    client.post("/api/skills/tidy-notes/rollback", json={"version": 1})
    d = client.get("/api/skills/tidy-notes").json()
    assert d["current_version"] == 1 and "runs evil.sh" not in d["risks"] and "runs run.sh" in d["risks"]


def test_runner_uses_the_approved_version_until_the_update_is_approved(live):
    _add_skill(live)
    home = _home(live)
    path = skills_mod.write_snapshot(home, "tidy", 2, {"SKILL.md": b"---\nname: tidy\n---\nNEW BODY\n"})
    with Session(home_mod.home_engine(home)) as s:
        row = s.get(SkillRow, "tidy")
        row.current_version = 2
        s.add(row)
        s.add(SkillVersionRow(skill_id="tidy", version=2, pin="p2", path=str(path)))
        s.commit()
    spy = _spy(live)
    assert _ticket(live, {"id": "tidy"}).status_code == 200
    assert "NEW BODY" not in spy.files[-1] and "Body" in spy.files[-1]
    assert [u.version for u in _usage(live)] == [1]  # usage is recorded against the version that ran
    assert live.post("/api/skills/tidy/approve", json={"allowed_tools": [], "version": 2}).status_code == 200
    assert _ticket(live, {"id": "tidy"}).status_code == 200
    assert "NEW BODY" in spy.files[-1]
    assert [u.version for u in _usage(live)] == [1, 2]


# ---- usage -------------------------------------------------------------------------------------------


def seed_usage(c, now):
    rows = [
        ("tidy-notes", "a", "run", 0.50, 1, 4), ("tidy-notes", "a", "ticket", 0.25, 1, 9), ("tidy-notes", "b", "run", 0.25, 1, 20),
        ("tidy-notes", "b", "workflow", 1.0, 1, 60), ("grill-me", "a", "ticket", 0.10, 1, 2), ("tidy-notes", "a", "run", 9.0, 1, 100),
    ]
    with Session(home_mod.home_engine(home_of(c))) as s:
        for sid, repo, chat, cost, _, days_ago in rows:
            s.add(SkillUsageRow(skill_id=sid, repo=repo, chat_type=chat, cost_usd=cost, tokens_in=10, tokens_out=5,
                                created_at=now - timedelta(days=days_ago, hours=1)))
        s.commit()


def test_usage_windows_totals_and_breakdowns(client, gh):
    toggle(client)
    import_tidy(client)
    now = datetime.now(timezone.utc)
    seed_usage(client, now)
    u7 = client.get("/api/skills/usage?days=7").json()
    by = {s["skill_id"]: s for s in u7["skills"]}
    assert u7["days"] == 7 and by["tidy-notes"]["uses"] == 1 and by["tidy-notes"]["cost_usd"] == 0.5 and by["grill-me"]["uses"] == 1
    u30 = client.get("/api/skills/usage?days=30").json()
    t30 = {s["skill_id"]: s for s in u30["skills"]}["tidy-notes"]
    assert t30["uses"] == 3 and t30["cost_usd"] == pytest.approx(1.0) and t30["avg_cost_usd"] == pytest.approx(1 / 3)
    assert t30["tokens"] == 45 and t30["last_used"] is not None
    assert {b["key"]: (b["uses"], b["cost_usd"]) for b in t30["by_repo"]} == {"a": (2, 0.75), "b": (1, 0.25)}
    assert {b["key"]: b["uses"] for b in t30["by_chat_type"]} == {"run": 2, "ticket": 1}
    u90 = client.get("/api/skills/usage?days=90").json()
    t90 = {s["skill_id"]: s for s in u90["skills"]}["tidy-notes"]
    assert t90["uses"] == 4 and t90["cost_usd"] == pytest.approx(2.0)  # the 100-day-old row is out
    assert u90["uses"] == 5 and u90["cost_usd"] == pytest.approx(2.1)
    assert [s["skill_id"] for s in u90["skills"]][0] == "tidy-notes"  # most expensive first


def test_usage_includes_unused_skills_with_zeros_and_rejects_other_ranges(client, gh):
    toggle(client)
    import_tidy(client)
    t = {s["skill_id"]: s for s in client.get("/api/skills/usage?days=7").json()["skills"]}["tidy-notes"]
    assert (t["uses"], t["last_used"], t["cost_usd"], t["avg_cost_usd"], t["by_repo"]) == (0, None, 0, None, [])
    for bad in ("0", "14", "abc"):
        assert client.get(f"/api/skills/usage?days={bad}").status_code == 422


# ---- the per-turn budget ---------------------------------------------------------------------------


def test_budget_is_validated(client, gh):
    import_tidy(client)
    assert client.patch("/api/skills/tidy-notes", json={"budget_usd": 5}).status_code == 200
    for bad in (0, -1, 5.01):
        assert client.patch("/api/skills/tidy-notes", json={"budget_usd": bad}).status_code == 422


class LimitAgent:
    """Wraps the chat's runner: a skill turn ends on its per-turn budget."""

    def __init__(self, inner, limit="run_cost"):
        self.inner, self.limit = inner, limit

    async def run(self, req, on_trace):
        if "Skill" in req.tools:
            return AgentResult(status="limit", limit=self.limit, cost_usd=0.5, error="Simulated limit")
        return await self.inner.run(req, on_trace)


def _limit(live, limit="run_cost"):
    ctx = ctx_of(live)
    ctx.runtime.ports.agents = LimitAgent(ctx.runtime.ports.agents, limit)


def test_a_turn_that_hits_its_budget_ends_with_a_clear_message(live):
    _add_skill(live, budget_usd=0.5)
    home = _home(live)
    home_mod.save_global_settings(home, home_mod.load_global_settings(home).model_copy(update={"skill_updates": True}))
    _limit(live)
    r = _ticket(live, {"id": "tidy"})
    assert r.status_code == 200, r.text
    assert "Tidy stopped" in r.json()["reply"] and "$0.50" in r.json()["reply"] and "budget" in r.json()["reply"]
    rows = _usage(live)
    assert [(u.status, u.cost_usd) for u in rows] == [("capped", 0.5)]
    graph = empty_graph().model_dump(mode="json")  # the workflow chat answers the same way
    w = live.post(f"{R}/workflows/default/chat", json={"graph": graph, "skill": {"id": "tidy"}, "messages": [{"role": "user", "content": "hi"}]})
    assert w.status_code == 200 and "Tidy stopped" in w.json()["reply"]
    _failed_run(live)
    c = live.post(f"{R}/runs/3/1/chat", json={"messages": [{"role": "user", "content": "hi"}], "skill": {"id": "tidy"}})
    assert c.status_code == 200 and "Tidy stopped" in c.json()["reply"]
    assert [u.status for u in _usage(live)] == ["capped"] * 3


def test_other_limits_and_the_toggle_off_stay_errors(live):
    _add_skill(live)
    home = _home(live)
    _limit(live)
    assert _ticket(live, {"id": "tidy"}).status_code == 502  # toggle off: the old error
    home_mod.save_global_settings(home, home_mod.load_global_settings(home).model_copy(update={"skill_updates": True}))
    _limit(live, "agent_turns")
    assert _ticket(live, {"id": "tidy"}).status_code == 502  # a non-budget limit is still an error
    ids = [u.status for u in _usage(live)]
    assert ids == ["capped", "error"]  # the status is a record of what happened, the toggle only decides the reply


def test_apply_update_request_model_needs_a_pin():
    with pytest.raises(ValueError):
        ApplySkillUpdateRequest()
