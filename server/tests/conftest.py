from __future__ import annotations

from pathlib import Path

import pytest

from mifal import home as home_mod
from mifal.config import Project, load_project
from mifal.initialize import seed_repo

from api_helpers import app_client


@pytest.fixture(autouse=True)
def mifal_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every test gets its own MIFAL_HOME; the real ~/.mifal is never touched."""
    home = tmp_path / "mifal-home"
    monkeypatch.setenv("MIFAL_HOME", str(home))
    yield home
    home_mod.dispose_home_engines()


@pytest.fixture
def project(tmp_path: Path) -> Project:
    project = load_project(tmp_path / "proj")
    seed_repo(project)
    return load_project(tmp_path / "proj")


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>SPA</html>")
    (d / "assets" / "app.js").write_text("console.log(1)")
    return d


@pytest.fixture
def client(project: Project, web_dist: Path):
    """The API with the tmp project registered as repo `test` (`api_helpers.R`)."""
    with app_client(project, web_dist) as c:
        yield c


def minimal_factory(name: str = "x", description: str = "d") -> dict:
    return {
        "schema_version": 1,
        "name": name,
        "description": description,
        "nodes": [
            {"id": "n1", "type": "start", "name": "Start", "position": {"x": 0, "y": 0},
             "trigger_label": "mifal:ready", "feedback_target": None},
            {"id": "n2", "type": "agent", "name": "A", "position": {"x": 260, "y": 0},
             "agent": None, "model": None},
            {"id": "n3", "type": "check", "name": "C", "position": {"x": 520, "y": 0},
             "check_id": None},
            {"id": "n4", "type": "end", "name": "End", "position": {"x": 780, "y": 0},
             "final_label": None},
        ],
        "edges": [
            {"id": "e1", "source": "n1", "target": "n2", "outcome": "done",
             "label": None, "max_retries": None},
            {"id": "e2", "source": "n3", "target": "n2", "outcome": "fail",
             "label": "mifal:fixing", "max_retries": 3},
        ],
    }
