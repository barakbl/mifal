from __future__ import annotations

import yaml

from mifal.config import load_project
from mifal.home import (
    Home,
    dispose_home_engines,
    load_global_settings,
    open_home,
    save_global_settings,
)
from mifal.initialize import seed_repo
from mifal.schemas import GlobalSettings, RepoSettings, RuntimeLimitsOverride
from mifal.settings import (
    effective_settings,
    load_repo_settings,
    load_settings,
    save_repo_settings,
    strip_phase2_defaults,
)


def _project(tmp_path):
    home = open_home(tmp_path / "home")
    p = load_project(tmp_path / "r", home=home.root)
    seed_repo(p)
    return home, load_project(tmp_path / "r", home=home.root)


def test_effective_merge(tmp_path):
    try:
        home, p = _project(tmp_path)
        save_global_settings(home, GlobalSettings(poll_interval_s=60, default_model="claude-opus-4-5"))
        s = load_settings(p, apply_env=False)
        assert s.poll_interval_s == 60 and s.default_model == "claude-opus-4-5" and s.max_concurrent == 3
        save_repo_settings(p, RepoSettings(max_concurrent=2, limits=RuntimeLimitsOverride(agent_max_turns=7)))
        s = load_settings(p, apply_env=False)
        assert s.max_concurrent == 2 and s.limits.agent_max_turns == 7
        assert s.limits.agent_timeout_s == GlobalSettings().limits.agent_timeout_s
    finally:
        dispose_home_engines()


def test_save_repo_settings_writes_overrides_only(tmp_path):
    try:
        _, p = _project(tmp_path)
        save_repo_settings(p, RepoSettings(base_branch="dev"))
        data = yaml.safe_load(p.config_path.read_text())
        assert data["runtime"] == {"base_branch": "dev"}
        assert load_repo_settings(p).base_branch == "dev"
        save_repo_settings(p, RepoSettings())
        assert "runtime" not in (yaml.safe_load(p.config_path.read_text()) or {})
    finally:
        dispose_home_engines()


def test_no_home_uses_defaults(tmp_path):
    p = load_project(tmp_path)
    assert load_settings(p, apply_env=False) == effective_settings(GlobalSettings(), RepoSettings())


def test_strip_phase2_defaults():
    out = strip_phase2_defaults({"max_concurrent": 3, "poll_interval_s": 10, "repo": "o/r", "limits": {"agent_max_turns": 1}})
    assert out["poll_interval_s"] == 10 and out["repo"] == "o/r" and "max_concurrent" not in out
    assert out["limits"] == {"agent_max_turns": 1}
    assert "limits" not in strip_phase2_defaults({"limits": {}})


def test_global_settings_round_trip(tmp_path):
    try:
        home = open_home(tmp_path / "h")
        assert load_global_settings(home) == GlobalSettings()
        saved = save_global_settings(home, GlobalSettings(max_concurrent_total=9, port=9001))
        assert saved.max_concurrent_total == 9 and load_global_settings(Home(home.root)).port == 9001
    finally:
        dispose_home_engines()
