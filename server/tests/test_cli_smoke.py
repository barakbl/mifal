from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from cli_helpers import add_repo, make_git_repo, runner
from smoke_fake_service import TOKEN, FakeService

from mifal.cli import app
from mifal.home import dispose_home_engines


@pytest.fixture(autouse=True)
def fake_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    yield
    dispose_home_engines()


def test_smoke_command_runs_default_check_and_writes_report(tmp_path):
    svc = FakeService().start()
    try:
        project = add_repo(make_git_repo(tmp_path / "r"), "r")
        (project.root / ".mifal" / "prod.yaml").write_text(yaml.safe_dump({"url": svc.url, "smoke_token": TOKEN}))
        out = tmp_path / "out"
        result = runner.invoke(app, ["smoke", "--repo", "r", "--out", str(out)])
        assert result.exit_code == 0, result.output
        assert "coverage is minimal" in result.output and "1/1 passed" in result.output
        assert json.loads((out / "smoke.json").read_text())["summary"]["passed"] == 1
    finally:
        svc.stop()


def test_smoke_unknown_repo_and_failure_exit_codes(tmp_path):
    assert runner.invoke(app, ["smoke", "--repo", "nope"]).exit_code == 1
    project = add_repo(make_git_repo(tmp_path / "r"), "r")  # no prod.yaml: reported as an error, exit 1
    result = runner.invoke(app, ["smoke", "--repo", "r", "--out", str(tmp_path / "o")])
    assert result.exit_code == 1 and "prod.yaml" in result.output
    assert project.root.exists()
