"""#1511: a top-level field missing in a settings PUT body keeps its stored value; a sent one is saved, also at its default."""

from __future__ import annotations

import types
import typing
from typing import Any, get_args, get_origin

import pytest
from api_helpers import R
from pydantic import BaseModel, ValidationError

from mifal import home as home_mod
from mifal import settings as settings_mod
from mifal import yamlio
from mifal.schemas import GlobalSettings, RepoSettings

_STRINGS = ["dev", "owner/repo", "claude-opus-4-1", "x", "a-b.c", "https://example.com", "/tmp/x", "high"]
_INTS = [3, 7, 11, 45, 120]
_FLOATS = [1.5, 2.5, 7.5]


def _candidates(tp: Any, default: Any) -> list[Any]:
    """Values of a type, to try in order; the first the model accepts and that differs from the default is used."""
    origin = get_origin(tp)
    if origin is typing.Annotated:
        return _candidates(get_args(tp)[0], default)
    if origin in (typing.Union, types.UnionType):
        out: list[Any] = []
        for arg in get_args(tp):
            if arg is not type(None):
                out += _candidates(arg, default)
        return out
    if origin is typing.Literal:
        return list(get_args(tp))
    if origin is list:
        return [[c] for c in _candidates(get_args(tp)[0], None)]
    if origin is dict:
        return [{"k": c} for c in _candidates(get_args(tp)[1], None)]
    if tp is bool:
        return [not default] if isinstance(default, bool) else [True, False]
    if tp is int:
        return list(_INTS)
    if tp is float:
        return list(_FLOATS)
    if tp is str:
        return list(_STRINGS)
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        base = tp()
        out = []
        for name, info in tp.model_fields.items():
            for c in _candidates(info.annotation, getattr(base, name)):
                try:
                    built = tp(**{name: c})
                except ValidationError:
                    continue
                if built != base:
                    out.append(built.model_dump(mode="json"))
                    break
            if out:
                break
        return out
    return []


def _non_default(model: type[BaseModel], name: str) -> Any:
    info = model.model_fields[name]
    default = info.get_default(call_default_factory=True)
    for c in _candidates(info.annotation, default):
        try:
            built = model(**{name: c})
        except ValidationError:
            continue
        if getattr(built, name) != default:
            return c
    pytest.fail(f"no non-default value could be built for {model.__name__}.{name}: teach _candidates its type")


def _default_body(model: type[BaseModel], skip: str) -> dict[str, Any]:
    return {k: v for k, v in model().model_dump(mode="json").items() if k != skip}


def _quiet_chat(client) -> None:
    async def reload() -> None:
        return None

    client.app.state.hub.chat.reload = reload  # a stored telegram_enabled must not start a bot


def test_global_put_keeps_every_field_it_does_not_get(client):
    _quiet_chat(client)
    home = client.app.state.hub.home
    lost: list[str] = []
    not_reset: list[str] = []
    for name in GlobalSettings.model_fields:
        value = _non_default(GlobalSettings, name)
        stored = GlobalSettings(**{name: value})
        home_mod.save_global_settings(home, stored)
        r = client.put("/api/settings", json=_default_body(GlobalSettings, name))
        assert r.status_code == 200, (name, r.text)
        if home_mod.load_global_settings(home) != stored:
            lost.append(name)
        r = client.put("/api/settings", json={name: GlobalSettings().model_dump(mode="json")[name]})
        assert r.status_code == 200, (name, r.text)
        if getattr(home_mod.load_global_settings(home), name) != getattr(GlobalSettings(), name):
            not_reset.append(name)
    assert not lost, f"a PUT without the field reset it: {lost}"
    assert not not_reset, f"a PUT with the field at its default did not save it: {not_reset}"


def test_repo_put_keeps_every_field_it_does_not_get(client, project):
    lost: list[str] = []
    not_reset: list[str] = []
    for name in RepoSettings.model_fields:
        value = _non_default(RepoSettings, name)
        stored = RepoSettings(**{name: value})
        settings_mod.save_repo_settings(project, stored)
        before = settings_mod.load_repo_settings(project)
        assert getattr(before, name) == getattr(stored, name), f"{name} does not survive a save"
        r = client.put(f"{R}/settings", json=_default_body(RepoSettings, name))
        assert r.status_code == 200, (name, r.text)
        if getattr(settings_mod.load_repo_settings(project), name) != getattr(stored, name):
            lost.append(name)
        r = client.put(f"{R}/settings", json={name: RepoSettings().model_dump(mode="json")[name]})
        assert r.status_code == 200, (name, r.text)
        if getattr(settings_mod.load_repo_settings(project), name) != getattr(RepoSettings(), name):
            not_reset.append(name)
    assert not lost, f"a PUT without the field reset it: {lost}"
    assert not not_reset, f"a PUT with the field at its default (null = inherit) did not save it: {not_reset}"


def test_the_global_page_body_keeps_tailscale(client):
    _quiet_chat(client)
    home = client.app.state.hub.home
    home_mod.save_global_settings(home, GlobalSettings(tailscale_serve=True, tailscale_allowed_logins=["me@example.com"], brain_dir="/tmp/brain"))
    # exactly the keys `fromGlobalForm()` returns (web/src/features/settings/forms.ts); the page does not know the others
    sent = ["poll_interval_s", "max_concurrent_total", "max_concurrent_checks", "baseline_timeout_min", "default_model", "default_effort",
            "tip_effort", "tip_model", "planner_boost", "limits", "learn_from_runs", "host", "port", "self_update", "self_update_interval_s",
            "chat", "merge_manager", "tldr_style", "pause_deploys", "node_name", "auto_take_authors", "manager", "challenger", "lab"]
    defaults = GlobalSettings().model_dump(mode="json")
    page = {k: defaults[k] for k in sent} | {"max_concurrent_total": 3, "poll_interval_s": 40}
    assert not {"tailscale_serve", "tailscale_allowed_logins", "brain_dir"} & page.keys()
    r = client.put("/api/settings", json=page)
    assert r.status_code == 200
    now = home_mod.load_global_settings(home)
    assert now.tailscale_serve is True and now.tailscale_allowed_logins == ["me@example.com"] and now.brain_dir == "/tmp/brain"
    assert now.max_concurrent_total == 3 and now.poll_interval_s == 40


def test_the_tip_check_sees_stored_values(client, project):
    _quiet_chat(client)
    home = client.app.state.hub.home
    home_mod.save_global_settings(home, GlobalSettings(tip_effort="compare"))
    r = client.put("/api/settings", json={"tip_model": "compare"})
    assert r.status_code == 409
    assert home_mod.load_global_settings(home).tip_model != "compare"
    home_mod.save_global_settings(home, GlobalSettings())
    settings_mod.save_repo_settings(project, RepoSettings(tip_effort="compare"))
    r = client.put(f"{R}/settings", json={"tip_model": "compare"})
    assert r.status_code == 409
    assert settings_mod.load_repo_settings(project).tip_model != "compare"


def test_a_repo_put_without_web_access_leaves_the_block_alone(client, project):
    path = project.config_path
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(text + "\nweb_access:\n  ask: true\n", encoding="utf-8")
    before = yamlio.load(path.read_text(encoding="utf-8"))["web_access"]
    r = client.put(f"{R}/settings", json={"max_concurrent": 2})
    assert r.status_code == 200, r.text
    assert yamlio.load(path.read_text(encoding="utf-8"))["web_access"] == before
