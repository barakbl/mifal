"""The board manager's settings (#413): global defaults, per-repo overrides, the effective value, the migration, the
API's 422s and the catalog endpoint. No sleep, no runtime loop."""

from __future__ import annotations

import pytest
from api_helpers import ctx_of
from pydantic import ValidationError

from mifal.home import save_global_settings
from mifal.profile import MANAGER_MARKER, migrate_manager
from mifal.runtime.manager import agent, auto, levels
from mifal.schemas import ACTION_NAMES, GlobalSettings, ManagerDefaults, ManagerSettings, RepoSettings
from mifal.settings import (
    effective_manager, load_global_settings, load_manager, load_repo_settings, manager_enabled, save_repo_settings,
)

R = "/api/repos/test"


def test_the_defaults_are_off_with_the_built_in_values():
    d = GlobalSettings().manager
    assert d.enabled is False and d.paused is False and d.levels == {}
    assert (d.daily_cap_usd, d.sweep_interval_s, d.stuck_factor, d.max_auto_per_cause) == (5.0, 300, 3, 2)
    assert d.model == "claude-sonnet-5-6" and d.escalation_model == "claude-opus-5-6"
    assert (d.effort, d.escalation_effort) == ("medium", "medium")
    assert (d.review_model, d.review_effort) == ("claude-opus-5-6", "high")
    assert ManagerSettings().model_dump(exclude={"levels"}) == dict.fromkeys(
        ["enabled", "model", "escalation_model", "effort", "escalation_effort", "review_model", "review_effort", "daily_cap_usd", "sweep_interval_s", "stuck_factor",
         "max_auto_per_cause", "paused", "digest", "report_misses"])
    assert d.digest is False


def test_a_repo_that_overrides_nothing_has_the_global_values():
    g = GlobalSettings(manager=ManagerDefaults(enabled=True, daily_cap_usd=9, levels={"park": "off"}))
    e = effective_manager(g, RepoSettings())
    assert e.enabled is True and e.daily_cap_usd == 9 and e.levels == {"park": "off"}


def test_a_repo_override_wins_field_by_field():
    g = GlobalSettings(manager=ManagerDefaults(enabled=True, daily_cap_usd=9, stuck_factor=4, model="claude-haiku-5-5"))
    repo = RepoSettings(manager=ManagerSettings(daily_cap_usd=0, escalation_model="claude-fable-5-2"))
    e = effective_manager(g, repo)
    assert e.daily_cap_usd == 0  # zero is a value, not "empty"
    assert e.escalation_model == "claude-fable-5-2"
    assert (e.enabled, e.stuck_factor, e.model) == (True, 4, "claude-haiku-5-5")  # the rest inherits
    assert (e.review_model, e.review_effort) == ("claude-opus-5-6", "high")
    over = effective_manager(g, RepoSettings(manager=ManagerSettings(review_model="claude-fable-5-2", review_effort="low")))
    assert (over.review_model, over.review_effort) == ("claude-fable-5-2", "low")


def test_a_repo_can_switch_off_what_the_global_settings_switch_on():
    g = GlobalSettings(manager=ManagerDefaults(enabled=True))
    assert effective_manager(g, RepoSettings(manager=ManagerSettings(enabled=False))).enabled is False
    assert effective_manager(GlobalSettings(), RepoSettings(manager=ManagerSettings(enabled=True))).enabled is True


def test_levels_merge_the_repo_over_the_global_ones():
    g = GlobalSettings(manager=ManagerDefaults(levels={"park": "off", "resume": "suggest"}))
    e = effective_manager(g, RepoSettings(manager=ManagerSettings(levels={"resume": "auto", "close_issue": "auto"})))
    assert e.levels == {"park": "off", "resume": "auto", "close_issue": "auto"}
    assert levels.level_of(e, "park") == "off" and levels.level_of(e, "rebase") == "suggest"
    assert levels.risky_auto(e) == ["close_issue"]


def test_the_engine_reads_the_effective_values(client):
    c = ctx_of(client)
    save_global_settings(c.project.home, GlobalSettings(manager=ManagerDefaults(
        enabled=True, daily_cap_usd=7, max_auto_per_cause=1)))
    assert manager_enabled(c.project) is True
    assert agent.cap_usd(c) == 7  # `cap_usd` only needs `.project`
    save_repo_settings(c.project, RepoSettings(manager=ManagerSettings(daily_cap_usd=1.5, enabled=False)))
    assert agent.cap_usd(c) == 1.5 and manager_enabled(c.project) is False
    assert load_manager(c.project).max_auto_per_cause == 1
    assert auto.load_manager is load_manager  # the automatic limit reads the same resolver


def test_an_explicit_off_is_kept_in_the_config_and_an_empty_override_is_not(client):
    c = ctx_of(client)
    save_repo_settings(c.project, RepoSettings(manager=ManagerSettings(enabled=False)))
    assert load_repo_settings(c.project).manager.enabled is False
    save_repo_settings(c.project, RepoSettings())
    assert "manager" not in c.project.config_path.read_text(encoding="utf-8")
    assert load_repo_settings(c.project).manager.enabled is None


@pytest.mark.parametrize("bad", [
    {"levels": {"resume": "always"}}, {"levels": {"drop_database": "auto"}}, {"daily_cap_usd": -1},
    {"model": "bad model!"}, {"effort": "extreme"}, {"escalation_effort": "max"}, {"review_effort": "max"}, {"review_model": "bad model!"}, {"stuck_factor": 0}, {"sweep_interval_s": 1}, {"max_auto_per_cause": -1},
])
def test_the_models_reject_bad_values(bad):
    with pytest.raises(ValidationError):
        ManagerSettings(**bad)
    with pytest.raises(ValidationError):
        ManagerDefaults(**bad)


@pytest.mark.parametrize("bad", [
    {"levels": {"resume": "always"}}, {"levels": {"not_in_catalog": "auto"}}, {"daily_cap_usd": -0.5},
    {"effort": "extreme"}, {"escalation_effort": "xhigh"}, {"review_effort": "xhigh"}, {"review_model": "bad model!"}, {"report_misses": "maybe"},
])
def test_the_api_answers_422_for_bad_values(client, bad):
    got = client.get("/api/settings").json()
    assert client.put("/api/settings", json={**got, "manager": {**got["manager"], **bad}}).status_code == 422
    repo = client.get(f"{R}/settings").json()["overrides"]
    assert client.put(f"{R}/settings", json={**repo, "manager": bad}).status_code == 422


def test_the_api_saves_global_defaults_and_repo_overrides_and_shows_the_effective_value(client):
    got = client.get("/api/settings").json()
    assert got["manager"]["enabled"] is False and got["manager"]["daily_cap_usd"] == 5.0
    manager = {**got["manager"], "enabled": True, "daily_cap_usd": 8, "levels": {"park": "off"}}
    assert client.put("/api/settings", json={**got, "manager": manager}).status_code == 200
    assert load_global_settings(ctx_of(client).project.home).manager.daily_cap_usd == 8
    view = client.get(f"{R}/settings").json()
    assert view["manager"]["enabled"] is True and view["manager"]["daily_cap_usd"] == 8
    assert view["overrides"]["manager"]["enabled"] is None  # inherited
    repo = {**view["overrides"], "manager": {"daily_cap_usd": 2, "levels": {"close_issue": "auto"}}}
    view = client.put(f"{R}/settings", json=repo).json()
    assert view["manager"]["daily_cap_usd"] == 2 and view["manager"]["enabled"] is True
    assert view["manager"]["levels"] == {"park": "off", "close_issue": "auto"}


def test_the_catalog_lists_every_action_with_a_group_a_description_and_an_undo_note(client):
    items = client.get("/api/manager/catalog").json()
    assert [i["name"] for i in items] == list(ACTION_NAMES)
    assert {i["group"] for i in items} == {"Run", "CI & merge", "Board", "Follow-up", "Questions"}
    assert all(i["description"] and i["undo_note"] for i in items)
    assert {i["name"] for i in items if i["risky"]} == {"close_issue", "cancel_run", "change_setting"}
    assert {i["name"]: i["default_level"] for i in items}["resume"] == "auto"
    assert {i["name"]: i["default_level"] for i in items}["close_issue"] == "suggest"


def test_the_status_counts_the_problems_that_wait_for_the_owner(client):
    from test_manager_agent import waiting

    c = ctx_of(client)
    assert client.get(f"{R}/manager/status").json()["waiting"] == 0
    waiting(c, key="k1", ticket=3)
    assert client.get(f"{R}/manager/status").json()["waiting"] == 1


def test_the_migration_turns_the_manager_on_for_mifal_only_and_only_once(client):
    c = ctx_of(client)
    save_repo_settings(c.project, RepoSettings(repo="acme/widgets"))
    assert migrate_manager(c.project) == [] and manager_enabled(c.project) is False
    assert (c.project.mifal_dir / ".migrations" / MANAGER_MARKER).exists()

    # a second repo: the one this project is
    other = c.project.mifal_dir / ".migrations" / MANAGER_MARKER
    other.unlink()
    save_repo_settings(c.project, RepoSettings(repo="barakbl/mifal"))
    assert migrate_manager(c.project) != [] and manager_enabled(c.project) is True
    assert load_repo_settings(c.project).manager.enabled is True

    # run once: a later hand edit to off survives another start
    save_repo_settings(c.project, RepoSettings(repo="barakbl/mifal", manager=ManagerSettings(enabled=False)))
    assert migrate_manager(c.project) == [] and manager_enabled(c.project) is False


def test_the_migration_keeps_an_explicit_choice(client):
    c = ctx_of(client)
    save_repo_settings(c.project, RepoSettings(repo="barakbl/mifal", manager=ManagerSettings(enabled=False)))
    assert migrate_manager(c.project) == [] and manager_enabled(c.project) is False
