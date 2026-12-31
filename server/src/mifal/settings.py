"""Runtime settings and the SQLite key/value store.

Phase 3 (docs/multirepo.md §3): effective `RuntimeSettings` = `GlobalSettings` (~/.mifal) ⊕ `RepoSettings`
(`runtime:` in <repo>/.mifal/config.yaml, None = inherit)."""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from mifal import yamlio
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session

from . import features, merge_tests_default
from .config import Project, load_project
from .db import SettingRow, make_engine
from .home import load_global_settings
from .schemas import (
    DEFAULT_REPO_MAX_CONCURRENT,
    EffectiveManager,
    PHASE2_DEFAULTS,
    PublishSettings,
    GlobalSettings,
    RepoSettings,
    RepoSettingsView,
    WebAccessSettings,
    RuntimeSettings,
)
from .schemas.settings import DEFAULT_TEST_MAP_GLOBAL_FILES
from .util import atomic_write

# keys of the `settings` table
RUNTIME_PAUSED = "runtime_paused"
LAST_SYNC_AT = "last_sync_at"

POLL_ENV = "MIFAL_POLL_INTERVAL_S"


def poll_interval_override() -> int | None:
    """`MIFAL_POLL_INTERVAL_S` (tests and e2e use 1), or None when unset."""
    env = os.environ.get(POLL_ENV)
    return max(1, int(env)) if env and env.isdigit() else None


def load_repo_settings(project: Project) -> RepoSettings:
    """Per-repo overrides: `runtime:` of <repo>/.mifal/config.yaml, fresh from disk (invalid → no overrides)."""
    config = load_project(project.root, project.home).config
    raw = config.get("runtime") or {}
    try:
        settings = RepoSettings.model_validate(raw if isinstance(raw, dict) else {})
    except Exception:  # invalid config: inherit everything rather than crash the runtime
        settings = RepoSettings()
    try:  # #709: `web_access:` is a top-level key
        return settings.model_copy(update={"web_access": WebAccessSettings.model_validate(config.get("web_access") or {})})
    except Exception:
        return settings


def effective_manager(global_: GlobalSettings, repo: RepoSettings) -> EffectiveManager:
    """global ⊕ repo for the board manager: a repo field that is None inherits, `levels` is the global levels updated
    by the repo's (an action the repo does not list inherits)."""
    base = global_.manager
    over = {k: v for k, v in repo.manager.model_dump().items() if v is not None and k != "levels"}
    return EffectiveManager.model_validate({**base.model_dump(), **over, "levels": {**base.levels, **repo.manager.levels}})


def load_manager(project: Project) -> EffectiveManager:
    """The effective manager settings (global ⊕ repo), fresh from disk on every call."""
    return effective_manager(load_global_settings(project.home), load_repo_settings(project))


def manager_enabled(project: Project) -> bool:
    """The board manager's switch (the repo's `runtime.manager.enabled`, else the global one), re-read on every call."""
    return load_manager(project).enabled


def effective_settings(
    global_: GlobalSettings, repo: RepoSettings, *, umbrellas: bool = False, merge_tests_default: Literal["local", "ci"] = "local",
    tests_in_default: Literal["local", "ci"] = "local",
) -> RuntimeSettings:
    """global ⊕ repo overrides, in the phase-2 `RuntimeSettings` shape the engine uses. `merge_tests_default` is what a
    repo without a `merge_tests` value gets (computed per repo, `merge_tests_default.py`)."""
    limits = global_.limits.model_copy(
        update={k: v for k, v in repo.limits.model_dump().items() if v is not None}
    )
    tests_in = repo.tests_in or tests_in_default  # "ci": the tests run only in GitHub CI (docs/workflows.md)
    return RuntimeSettings(
        repo=repo.repo,
        base_branch=repo.base_branch,
        poll_interval_s=global_.poll_interval_s,
        idle_poll_interval_s=repo.idle_poll_interval_s if repo.idle_poll_interval_s is not None else 180,
        max_concurrent_checks=global_.max_concurrent_checks,
        min_free_disk_gb=global_.min_free_disk_gb,
        baseline_timeout_min=global_.baseline_timeout_min,
        max_concurrent=repo.max_concurrent if repo.max_concurrent is not None else DEFAULT_REPO_MAX_CONCURRENT,
        default_model=repo.default_model or global_.default_model,
        default_effort=repo.default_effort or global_.default_effort,
        tip_effort=repo.tip_effort or global_.tip_effort,
        tip_model=repo.tip_model or global_.tip_model,
        planner_boost=repo.planner_boost or global_.planner_boost,
        limits=limits,
        env_allow=list(dict.fromkeys(repo.env_allow)),
        learn_from_runs=repo.learn_from_runs if repo.learn_from_runs is not None else global_.learn_from_runs,
        brain_dir=global_.brain_dir,
        node_name=global_.node_name,
        auto_take_authors=list(global_.auto_take_authors),
        umbrellas=umbrellas,
        stack_umbrellas=repo.stack_umbrellas if repo.stack_umbrellas is not None else True,
        labels_locked=bool(repo.labels_locked),
        local_tests=repo.local_tests or "everything",
        tests_in=tests_in,
        merge_tests=repo.merge_tests or ("ci" if tests_in == "ci" else merge_tests_default),
        reuse_agent_tests=repo.reuse_agent_tests if repo.reuse_agent_tests is not None else True,
        brain_approval=repo.brain_approval or "everything",
        worktree_keep_days=repo.worktree_keep_days if repo.worktree_keep_days is not None else 3,
        answer_first=bool(repo.answer_first),
        agent_wall=repo.agent_wall or "report",
        phone_audit_max_routes=repo.phone_audit_max_routes if repo.phone_audit_max_routes is not None else 6,
        phone_audit_timeout_s=repo.phone_audit_timeout_s if repo.phone_audit_timeout_s is not None else 240,
        integration_checks=list(repo.integration_checks),
        shared_files=list(dict.fromkeys(repo.shared_files)),
        test_map_global_files=list(dict.fromkeys(repo.test_map_global_files or DEFAULT_TEST_MAP_GLOBAL_FILES)),
        follow_up_cleanup=repo.follow_up_cleanup if repo.follow_up_cleanup is not None else True,
        follow_up_cleanup_day=repo.follow_up_cleanup_day or "mon",
        design_acceptance=repo.design_acceptance if repo.design_acceptance is not None else True,
        acceptance_command=repo.acceptance_command or "",
        acceptance_url=repo.acceptance_url or "",
        acceptance_timeout_s=repo.acceptance_timeout_s or 600,
        acceptance_max_cost_usd=repo.acceptance_max_cost_usd or 2.0,
        acceptance_max_rounds=repo.acceptance_max_rounds or 3,
    )


def tip_conflict(effort: str | None, model: str | None) -> str | None:
    """Issue #1350: one comparison at a time. The sentence when the effort tip and the model tip are both on Compare
    (the page and the API 409 say it the same way), else None."""
    if effort == "compare" and model == "compare":
        return (
            "Only one comparison at a time: the effort tip and the model tip can't both be on Compare, "
            "or nobody can tell which one helped. Set one of them to Off or On."
        )
    return None


def load_settings(project: Project, *, apply_env: bool = True) -> RuntimeSettings:
    """Effective settings (global ⊕ repo), fresh from disk/DB. The engine applies env overrides; the settings API
    does not (`apply_env=False`)."""
    repo = load_repo_settings(project)
    s = effective_settings(
        load_global_settings(project.home), repo,
        umbrellas=features.is_on("mifal-167-umbrellas", project.home),  # the toggle, not a setting
        # the cached default, only read when the repo sets no value (never a GitHub call or a rescan per merge)
        merge_tests_default=merge_tests_default.cached(project).value if repo.merge_tests is None else "local",
        tests_in_default=merge_tests_default.cached(project).tests_in if repo.tests_in is None else "local",
    )
    override = poll_interval_override() if apply_env else None
    if override is not None:
        s = s.model_copy(update={"poll_interval_s": override, "idle_poll_interval_s": override})
    return s


def keep_unsent[M: BaseModel](stored: M, body: M) -> M:
    """The stored settings with only the top-level fields the client sent laid over them (a sent null or default counts as sent)."""
    return stored.model_copy(update={name: getattr(body, name) for name in body.model_fields_set})


def save_repo_settings(project: Project, settings: RepoSettings) -> RepoSettingsView:
    """Write `runtime:` (overrides only, None fields omitted) into config.yaml, preserving every other key."""
    path = project.config_path
    data: dict[str, Any] = {}
    if path.is_file():
        loaded = yamlio.load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    overrides = settings.model_dump(mode="json", exclude_none=True)
    web = overrides.pop("web_access", {})  # #709: a top-level key; config.yaml is the one place it is read from
    if "web_access" in settings.model_fields_set:  # a client that does not send it leaves the key alone
        block = _web_block(web, data.get("web_access"))
        if block:
            data["web_access"] = block
        else:
            data.pop("web_access", None)
    if not overrides.get("limits"):
        overrides.pop("limits", None)
    if not overrides.get("env_allow"):  # phase 6: [] is the default, not an override
        overrides.pop("env_allow", None)
    if not overrides.get("shared_files"):
        overrides.pop("shared_files", None)
    if settings.publish == PublishSettings():  # the defaults are not an override
        overrides.pop("publish", None)
    if not overrides.get("integration_checks"):
        overrides.pop("integration_checks", None)
    if not overrides.get("test_map_global_files"):
        overrides.pop("test_map_global_files", None)
    manager = overrides.get("manager", {})
    if not manager.get("levels"):
        manager.pop("levels", None)
    if not manager:  # every field inherits: not an override
        overrides.pop("manager", None)
    if overrides:
        data["runtime"] = overrides
    else:
        data.pop("runtime", None)
    atomic_write(path, yamlio.dump(data, sort_keys=False, allow_unicode=True))
    return repo_settings_view(project)


def _web_block(web: dict[str, Any], current: Any) -> dict[str, Any]:
    """The `web_access:` block to write (#713): only what differs from the defaults, so a repo that keeps them has no
    block. `added` (who allowed which host) is kept for the hosts still listed."""
    domains = list(web.get("domains") or [])
    block: dict[str, Any] = {}
    if domains:
        block["domains"] = domains
    if web.get("roles", ["planner", "coder"]) != ["planner", "coder"]:
        block["roles"] = web["roles"]
    for key, default in (("ask", True), ("hold_minutes", 10), ("builtin", True)):
        if web.get(key, default) != default:
            block[key] = web[key]
    added = web.get("added") or (current.get("added") if isinstance(current, dict) else None) or []
    added = [a for a in added if isinstance(a, dict) and a.get("host") in domains]
    if added:
        block["added"] = added
    return block


def repo_settings_view(project: Project) -> RepoSettingsView:
    repo = load_repo_settings(project)
    engine = make_engine(project.db_path)
    try:
        default = merge_tests_default.refresh(project, engine)  # the settings load recomputes the default
    finally:
        engine.dispose()
    return RepoSettingsView(
        overrides=repo, effective=load_settings(project, apply_env=False),
        manager=effective_manager(load_global_settings(project.home), repo),
        merge_tests_default=default.value, merge_tests_reason=default.reason,
        tests_in_default=default.tests_in, tests_in_reason=default.tests_in_reason,
    )


def strip_phase2_defaults(runtime: dict[str, Any]) -> dict[str, Any]:
    """Migration (docs/multirepo.md §8): drop phase-2 `runtime:` keys equal to the old defaults so they inherit."""
    out = {
        k: v for k, v in runtime.items()
        if v is not None and (k not in PHASE2_DEFAULTS or k == "limits" or v != PHASE2_DEFAULTS[k])
    }  # None already meant "inherit" (phase 2 wrote `repo: null`, `base_branch: null`)
    if isinstance(out.get("limits"), dict):
        defaults = PHASE2_DEFAULTS["limits"]
        assert isinstance(defaults, dict)
        limits = {k: v for k, v in out["limits"].items() if defaults.get(k) != v}
        if limits:
            out["limits"] = limits
        else:
            out.pop("limits")
    return out


def get_setting(engine: Engine, key: str, default: Any = None) -> Any:
    with Session(engine) as s:
        row = s.get(SettingRow, key)
        if row is None:
            return default
        try:
            return json.loads(row.value_json)
        except ValueError:
            return default


def set_setting(engine: Engine, key: str, value: Any) -> None:
    """Upsert (concurrent first writes of the same key must not collide on the primary key)."""
    stmt = sqlite_insert(SettingRow).values(key=key, value_json=json.dumps(value))
    stmt = stmt.on_conflict_do_update(index_elements=["key"], set_={"value_json": stmt.excluded.value_json})
    with Session(engine) as s:
        s.exec(stmt)  # type: ignore[call-overload]
        s.commit()

