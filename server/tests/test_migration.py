from __future__ import annotations

import yaml

from mifal.config import load_project
from mifal.home import (
    dispose_home_engines,
    global_settings_saved,
    load_global_settings,
    open_home,
    save_global_settings,
)
from mifal.initialize import GITIGNORE, migrate_legacy, seed_repo
from mifal.schemas import GlobalSettings


def _legacy(root):
    m = root / ".mifal"
    (m / ".core" / "web").mkdir(parents=True)
    (m / ".core" / "web" / "index.html").write_text("x")
    (m / "mifal").write_text("#!/bin/sh\n")
    (m / "config.yaml").write_text(yaml.safe_dump({
        "db_path": ".mifal/mifal.db", "server": {"host": "0.0.0.0", "port": 9000},
        "runtime": {"max_concurrent": 3, "poll_interval_s": 10, "limits": {"agent_max_turns": 100}, "repo": "o/r"},
    }))
    (m / ".gitignore").write_text("runtime/\n# Installed copy of mifal itself (web build + server source).\n.core/\nmifal.db\n")


def test_migrate_legacy(tmp_path):
    try:
        home = open_home(tmp_path / "home")
        root = tmp_path / "r"
        _legacy(root)
        p = load_project(root, home=home.root)
        notes = migrate_legacy(p, home)
        assert len(notes) >= 5
        m = root / ".mifal"
        assert not (m / ".core").exists() and not (m / "mifal").exists()
        data = yaml.safe_load((m / "config.yaml").read_text())
        assert "db_path" not in data and "server" not in data
        assert data["runtime"]["poll_interval_s"] == 10 and "max_concurrent" not in data["runtime"]
        assert data["runtime"]["repo"] == "o/r"
        assert ".core" not in (m / ".gitignore").read_text()
        g = load_global_settings(home)
        assert (g.host, g.port) == ("0.0.0.0", 9000)
        assert migrate_legacy(p, home) == []  # idempotent
    finally:
        dispose_home_engines()


def test_migrate_keeps_saved_global_host(tmp_path):
    try:
        home = open_home(tmp_path / "home")
        save_global_settings(home, GlobalSettings(port=1234))
        root = tmp_path / "r"
        _legacy(root)
        migrate_legacy(load_project(root, home=home.root), home)
        assert load_global_settings(home).port == 1234
    finally:
        dispose_home_engines()


def test_clean_repo_has_no_notes(tmp_path):
    try:
        home = open_home(tmp_path / "home")
        p = load_project(tmp_path / "r", home=home.root)
        seed_repo(p)
        assert migrate_legacy(p, home) == []
    finally:
        dispose_home_engines()


def test_seed_repo_layout(tmp_path):
    p = load_project(tmp_path / "r")
    notes = seed_repo(p)
    assert notes
    m = tmp_path / "r" / ".mifal"
    assert (m / "workflows" / "default" / "workflow.yaml").is_file()
    assert any(p.agents_dir.iterdir()) and any(p.checks_dir.iterdir())
    gi = (m / ".gitignore").read_text()
    assert gi == GITIGNORE and ".core" not in gi and "runtime/" in gi
    assert yaml.safe_load(p.config_path.read_text()) in (None, {})
    assert "db_path" not in p.config_path.read_text()
    assert seed_repo(load_project(tmp_path / "r")) == []


def test_migrate_full_phase2_runtime_dump(tmp_path):
    """Phase 2's settings page saved the whole RuntimeSettings (nulls and defaults included): all of it inherits."""
    try:
        home = open_home(tmp_path / "home")
        root = tmp_path / "r"
        (root / ".mifal").mkdir(parents=True)
        (root / ".mifal" / "config.yaml").write_text(yaml.safe_dump({
            "db_path": ".mifal/mifal.db", "server": {"host": "127.0.0.1", "port": 8765},
            "runtime": {
                "repo": None, "base_branch": None, "poll_interval_s": 30, "max_concurrent": 3,
                "default_model": "claude-sonnet-5-5",
                "limits": {"agent_timeout_s": 1200, "agent_max_turns": 60, "check_timeout_s": 600,
                           "run_max_cost_usd": 5.0, "run_max_duration_s": 7200},
            },
        }))
        notes = migrate_legacy(load_project(root, home=home.root), home)
        assert notes and not any("poll_interval_s (" in n for n in notes)
        data = yaml.safe_load((root / ".mifal" / "config.yaml").read_text())
        assert not data or "runtime" not in data and "server" not in data and "db_path" not in data
        assert not global_settings_saved(home)
        # a non-default poll interval is kept in the file but called out: it is global now
        (root / ".mifal" / "config.yaml").write_text(yaml.safe_dump({"runtime": {"poll_interval_s": 10, "repo": None}}))
        notes = migrate_legacy(load_project(root, home=home.root), home)
        assert any("poll_interval_s (10) is a global setting" in n for n in notes)
    finally:
        dispose_home_engines()
