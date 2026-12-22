"""mifal's own feature toggles (docs/toggles.md, "mifal's own toggles"): the store and its history, the registry sync,
the one-time settings migration, `is_on` and the gates that follow it, the routes and the briefs for mifal's repo."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from api_helpers import app_client, ctx_of, set_features
from sqlmodel import Session, select

from mifal import features
from mifal import home as home_mod
from mifal.db import ToggleHistoryRow, ToggleRow, make_engine
from mifal.home import Home, home_dir, home_engine
from mifal.runtime.brief import build_brief
from mifal.settings import get_setting, set_setting

NAMES = [f.name for f in features.FEATURES]
SEVEN = set(features.LEGACY_SETTINGS)


@pytest.fixture
def home() -> Home:
    return Home(home_dir())  # conftest points MIFAL_HOME at a scratch dir


def test_startup_creates_every_declared_toggle_off(home):
    rows = features.list_features(home)
    assert [r.name for r in rows] == NAMES
    assert all(r.state == "off" and r.declared for r in rows)
    r = rows[4]
    assert (r.name, r.ticket, r.pr) == ("mifal-156-followups-grouped", 156, 162)
    assert features.history(home, r.name)[0].to_state == "off"
    assert features.new_features(home) == []  # what exists on the first start is not "new"


def test_unknown_name_is_off(home):
    assert features.is_on("nope", home) is False


def test_set_state_history_and_cache(home):
    name = NAMES[0]
    assert not features.is_on(name, home)
    features.set_feature(home, name, "on", by="ui")
    assert features.is_on(name, home)  # the cache refreshed on change
    features.set_feature(home, name, "on", by="ui")  # no change: no entry
    features.set_feature(home, name, description="Edited")
    h = features.history(home, name)
    assert [(e.from_state, e.to_state, e.by) for e in h[:2]] == [("on", "on", "ui"), ("off", "on", "ui")]
    assert h[0].description == "Edited"
    row = features.get_feature(home, name)
    assert row.state == "on" and row.changed_by == "ui" and row.description == "Edited"


def test_turning_on_what_another_process_turned_on_is_seen_here(home):
    """The row is On already, so nothing changes in the DB, but this process still had its old copy: Off until a restart."""
    name = NAMES[0]
    assert features.is_on(name, home) is False  # cached
    other = make_engine(home.db_path)
    with Session(other) as s:
        row = s.get(ToggleRow, name)
        row.state = "on"
        s.add(row)
        s.commit()
    other.dispose()
    assert features.set_feature(home, name, "on").state == "on"
    assert features.is_on(name, home) is True


def test_a_path_home_sees_a_change_made_through_home(home, tmp_path):
    """`project.home` is a Path: its cache entry must be the one `set_feature(Home)` refreshes."""
    name = NAMES[0]
    assert features.is_on(name, home.root) is False  # cached as off
    features.set_feature(home, name, "on")
    assert features.is_on(name, home.root) is True
    assert features.is_on(name, str(home.root)) is True
    features.set_feature(home, name, "off")
    assert features.is_on(name, home.root) is False


def test_two_homes_do_not_share_a_cache_entry(home, tmp_path):
    name = NAMES[0]
    other = Home(tmp_path / "other")
    features.set_feature(home, name, "on")
    assert features.is_on(name, home.root) is True
    assert features.is_on(name, other.root) is False


def test_testers_state_is_refused_and_unknown_is_not_found(home):
    with pytest.raises(ValueError):
        features.set_feature(home, NAMES[0], "testers")
    with pytest.raises(features.FeatureNotFound):
        features.set_feature(home, "nope", "on")


def test_registry_sync_creates_missing_and_marks_undeclared(home):
    engine = home_engine(home)
    with Session(engine) as s:
        s.delete(s.get(ToggleRow, NAMES[1]))
        s.add(ToggleRow(name="mifal-1-gone", description="old", state="on", created_at="x", changed_at="x"))
        s.commit()
    assert features.sync_registry(engine) == [NAMES[1]]
    features.clear_cache()
    rows = {r.name: r for r in features.list_features(home)}
    assert rows[NAMES[1]].state == "off" and rows[NAMES[1]].declared
    assert not rows["mifal-1-gone"].declared
    assert list(rows)[-1] == "mifal-1-gone"  # removed-from-code ones come last
    assert features.sync_registry(engine) == []  # idempotent


def test_only_an_undeclared_toggle_can_be_deleted(home):
    with pytest.raises(features.FeatureDeclared):
        features.delete_feature(home, NAMES[0])
    with Session(home_engine(home)) as s:
        s.add(ToggleRow(name="mifal-1-gone", state="on"))
        s.commit()
    assert features.is_on("mifal-1-gone", home) is True  # warms the cache
    features.delete_feature(home, "mifal-1-gone")
    assert "mifal-1-gone" not in [r.name for r in features.list_features(home)]
    assert features.is_on("mifal-1-gone", home) is False  # the cache followed
    with pytest.raises(features.FeatureNotFound):
        features.delete_feature(home, "mifal-1-gone")


def _old_settings(home, **values):
    """A settings file from before the toggles: the seven keys sit in `global_settings`."""
    engine = home_engine(home)
    set_setting(engine, home_mod.GLOBAL_SETTINGS_KEY, {"poll_interval_s": 45, **values})
    return engine


def test_migration_keeps_current_values_and_is_idempotent(home):
    engine = home_engine(home)
    with Session(engine) as s:  # a home from before the toggles has no rows yet
        for t in s.exec(select(ToggleRow)).all():
            s.delete(t)
        for t in s.exec(select(ToggleHistoryRow)).all():
            s.delete(t)
        s.commit()
    features.clear_cache()
    _old_settings(home, **{**{k: True for k in SEVEN}, "skill_updates": False})
    assert set(features.migrate_settings(engine)) == SEVEN
    features.sync_registry(engine)
    features.clear_cache()
    assert features.is_on("mifal-139-skill-buttons", home)
    assert not features.is_on("mifal-141-skill-updates", home)
    first = features.history(home, "mifal-139-skill-buttons")
    assert [e.description for e in first] == ["migrated from the setting `skill_buttons`"]
    assert first[0].by == "migration" and first[0].from_state is None
    # the keys left the stored settings; the others stay
    raw = get_setting(engine, home_mod.GLOBAL_SETTINGS_KEY)
    assert raw == {"poll_interval_s": 45}
    assert features.migrate_settings(engine) == []  # idempotent
    assert len(features.history(home, "mifal-139-skill-buttons")) == 1
    assert home_mod.load_global_settings(home).poll_interval_s == 45


def test_migration_downgrade_round_trip(home):
    engine = _old_settings(home, skill_buttons=True)
    features.migrate_settings(engine)
    features.set_feature(home, "mifal-157-followups-chat", "on")
    written = features.downgrade_settings(engine)
    assert set(written) == SEVEN
    raw = get_setting(engine, home_mod.GLOBAL_SETTINGS_KEY)
    assert raw["skill_buttons"] is True and raw["followups_chat"] is True and raw["umbrellas"] is False
    features.set_feature(home, "mifal-157-followups-chat", "off")
    features.migrate_settings(engine)  # upgrade again: the setting is the newer value
    assert features.is_on("mifal-157-followups-chat", home)
    assert features.is_on("mifal-139-skill-buttons", home)
    assert "skill_buttons" not in get_setting(engine, home_mod.GLOBAL_SETTINGS_KEY)


def test_old_settings_with_the_keys_load_without_error(home):
    set_setting(home_engine(home), home_mod.GLOBAL_SETTINGS_KEY, {"skill_buttons": True, "poll_interval_s": 50})
    s = home_mod.load_global_settings(home)
    assert s.poll_interval_s == 50 and not hasattr(s, "skill_buttons")


def test_new_since_the_toggles_page_was_opened(home):
    assert features.new_features(home) == []
    engine = home_engine(home)
    with Session(engine) as s:
        s.delete(s.get(ToggleRow, NAMES[2]))
        s.commit()
    features.sync_registry(engine)  # a declared toggle that appears later
    assert features.new_features(home) == [NAMES[2]]
    features.mark_seen(home)
    assert features.new_features(home) == []


# ---- the gates follow the toggle ------------------------------------------------------------------------


@pytest.fixture
def client(project, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")  # the fake GitHub: the cleanup ticket opens an issue
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    with app_client(project, web_dist) as c:
        yield c


def _home_of(c) -> Home:
    return c.app.state.hub.home


def test_skills_gate_follows_the_toggle(client):
    h = _home_of(client)
    params = {"repo": "test", "chat": "ticket"}
    off = client.get("/api/skills/active", params=params).json()
    assert [a["skill"]["id"] for a in off] == ["grill-me"] or all(a["skill"]["id"] == "grill-me" for a in off)
    set_features(h, skill_buttons=True)
    assert features.is_on("mifal-139-skill-buttons", h)
    assert client.get("/api/skills/active", params=params).status_code == 200
    set_features(h, skill_buttons=False)
    assert client.get("/api/skills/active", params=params).json() == off


def test_followups_chat_404_follows_the_toggle(client):
    r = client.post("/api/repos/test/follow-ups/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 404 and "mifal-157-followups-chat" in r.text
    set_features(_home_of(client), followups_chat=True)
    r = client.post("/api/repos/test/follow-ups/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code != 404


def test_skill_updates_gate_follows_the_toggle(client):
    from mifal import skills as skills_mod

    h = _home_of(client)
    with pytest.raises(skills_mod.SkillFeatureOff):
        skills_mod.require_updates_on(h)
    set_features(h, skill_updates=True)
    skills_mod.require_updates_on(h)


def test_umbrellas_setting_follows_the_toggle(project):
    from mifal.settings import load_settings

    h = Home(home_dir())
    assert not load_settings(project).umbrellas
    set_features(h, umbrellas=True)
    assert load_settings(project).umbrellas


# ---- routes -----------------------------------------------------------------------------------------------


def test_list_set_history_and_new(client):
    view = client.get("/api/features").json()
    assert [t["name"] for t in view["toggles"]] == NAMES and view["new"] == []
    t = view["toggles"][4]
    assert t["state"] == "off" and t["ticket"] == 156 and t["pr"] == 162 and t["declared"] and not t["cleanup"]
    r = client.put(f"/api/features/{NAMES[4]}", json={"state": "on"})
    assert r.status_code == 200 and r.json()["state"] == "on"
    hist = client.get(f"/api/features/{NAMES[4]}/history").json()
    assert hist[0]["from_state"] == "off" and hist[0]["to_state"] == "on" and hist[0]["by"] == "ui"
    assert client.put(f"/api/features/{NAMES[4]}", json={"state": "testers"}).status_code == 422
    assert client.put(f"/api/features/{NAMES[4]}", json={}).status_code == 422
    assert client.put("/api/features/nope", json={"state": "on"}).status_code == 404
    assert client.get("/api/features/nope/history").status_code == 404
    assert client.post("/api/features/seen").json()["new"] == []


def test_delete_route_only_for_removed_from_code(client):
    h = _home_of(client)
    assert client.delete(f"/api/features/{NAMES[0]}").status_code == 409
    with Session(home_engine(h)) as s:
        s.add(ToggleRow(name="mifal-1-gone", state="off"))
        s.commit()
    view = client.get("/api/features").json()
    assert view["toggles"][-1]["name"] == "mifal-1-gone" and view["toggles"][-1]["declared"] is False
    assert client.delete("/api/features/mifal-1-gone").status_code == 204
    assert client.delete("/api/features/mifal-1-gone").status_code == 404


def _age(home, name: str, days: int) -> None:
    with Session(home_engine(home)) as s:
        row = s.get(ToggleRow, name)
        row.changed_at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        s.add(row)
        s.commit()


def test_cleanup_ticket_after_14_days(client):
    h = _home_of(client)
    name = NAMES[4]
    url = f"/api/features/{name}/cleanup-ticket"
    body = {"repo": "test"}
    assert client.post(url, json=body).status_code == 409  # off
    client.put(f"/api/features/{name}", json={"state": "on"})
    assert client.post(url, json=body).status_code == 409  # on, but just now
    _age(h, name, 13)
    assert client.post(url, json=body).status_code == 409
    _age(h, name, 14)
    assert next(t for t in client.get("/api/features").json()["toggles"] if t["name"] == name)["cleanup"]
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["number"] > 0 and r.json()["url"]
    assert client.post("/api/features/nope/cleanup-ticket", json=body).status_code == 404
    assert client.post(url).status_code == 409  # mifal's own checkout is not a registered repo here


# ---- the briefs -------------------------------------------------------------------------------------------


def test_briefs_for_mifals_own_repo(project, tmp_path: Path):
    from test_runner_brief import make_ctx  # noqa: PLC0415

    ctx = make_ctx(project, tmp_path)  # once per tmp_path
    toggle = ("mifal-9-thing", "UI")

    def prompt(role: str) -> str:
        return build_brief(replace(ctx, role=role, toggle=toggle)).prompt

    other = prompt("coder")
    assert 'is_on(request, "mifal-9-thing")' in other and "smoke/tickets/" in other  # not mifal: unchanged
    registry = project.root / "server" / "src" / "mifal" / "features.py"
    registry.parent.mkdir(parents=True)
    registry.write_text("FEATURES = []\n")
    coder, reviewer = prompt("coder"), prompt("reviewer")
    for text in (coder, reviewer):
        assert 'features.is_on("mifal-9-thing")' in text and 'useFeature("mifal-9-thing")' in text
        assert "features.py" in text and "smoke/tickets/<n>.spec.ts" in text and "mifal has no prod" in text
        assert "contrib/toggles-fastapi" not in text and "is_on(request" not in text
    assert "ticket=7" in coder and "old path stays the default" in coder
    assert "blocking" in reviewer
