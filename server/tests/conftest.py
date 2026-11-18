from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mifal.app import create_app
from mifal.config import Project, load_project
from mifal.initialize import init_project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    init_project(tmp_path / "proj")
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
    with TestClient(create_app(project.root, web_dist=web_dist)) as c:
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
