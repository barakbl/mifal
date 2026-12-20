"""The global merge defaults a board with no saved rules starts with (#1187)."""

from __future__ import annotations

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import merge_manager

RULES = f"{R}/workflows/default/merge-rules"


def set_defaults(live, **fields) -> None:
    settings = live.get("/api/settings").json()
    r = live.put("/api/settings", json={**settings, **fields})
    assert r.status_code == 200, r.text


def rules(live) -> dict:
    return live.get(RULES).json()


def test_a_board_with_no_saved_rules_uses_the_global_levels_and_authors(live):
    set_defaults(live, merge_default_auto=["low", "medium"], merge_default_authors=["yoav"])
    got = rules(live)
    assert got["levels"] == {"low": "auto", "medium": "auto", "high": "review"}
    assert got["auto_authors"] == ["yoav"]


def test_global_levels_can_be_none_or_all(live):
    set_defaults(live, merge_default_auto=[])
    assert set(rules(live)["levels"].values()) == {"review"}
    set_defaults(live, merge_default_auto=["low", "medium", "high"])
    assert set(rules(live)["levels"].values()) == {"auto"}


def test_a_board_with_saved_rules_ignores_them(live):
    r = live.put(RULES, json={"levels": {"low": "review", "medium": "review", "high": "review"}, "auto_authors": ["me"]})
    assert r.status_code == 200, r.text
    set_defaults(live, merge_default_auto=["low", "medium", "high"], merge_default_authors=["yoav"])
    got = rules(live)
    assert got["levels"] == {"low": "review", "medium": "review", "high": "review"}
    assert got["auto_authors"] == ["me"]


def test_saved_levels_without_saved_authors_still_take_the_global_authors(live):
    live.put(RULES, json={"levels": {"low": "auto", "medium": "review", "high": "review"}})
    set_defaults(live, merge_default_authors=["yoav"])
    assert rules(live)["auto_authors"] == ["yoav"]


def test_with_no_global_authors_the_cached_viewer_is_the_default(live):
    engine = ctx_of(live).engine
    assert merge_manager.get_rules(engine, "default", "viewer").auto_authors == ["viewer"]
    assert merge_manager.get_rules(engine, "default", None).auto_authors == []
    assert merge_manager.get_rules(engine, "default", "viewer").levels == {"low": "auto", "medium": "review", "high": "review"}


def test_global_authors_apply_before_the_first_sync(live):
    set_defaults(live, merge_default_authors=["yoav"])
    ctx = ctx_of(live)
    defaults = merge_manager.global_defaults(ctx.project)
    assert merge_manager.get_rules(ctx.engine, "default", None, defaults).auto_authors == ["yoav"]
    assert merge_manager.get_rules(ctx.engine, "default", "viewer", defaults).auto_authors == ["yoav"]
