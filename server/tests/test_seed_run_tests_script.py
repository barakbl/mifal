"""#255: the seeded run-tests.sh runs only the files in MIFAL_SELECTED_TESTS, and everything without it."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import mifal

SCRIPT = Path(mifal.__file__).parent / "seeds" / "checks" / "run-tests.sh"


def run_script(tmp_path: Path, selected: str | None) -> dict:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n")
    (repo / "uv.lock").write_text("")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    uv = bin_dir / "uv"
    uv.write_text("#!/bin/sh\necho \"uv $@\"\n")
    uv.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    for k in ("MIFAL_TEST_CMD", "MIFAL_SELECTED_TESTS", "MIFAL_JUNIT_FILE"):
        env.pop(k, None)
    if selected is not None:
        listing = tmp_path / "selected.txt"
        listing.write_text(selected)
        env["MIFAL_SELECTED_TESTS"] = str(listing)
    out = subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_the_selected_files_are_the_only_ones_pytest_gets(tmp_path):
    res = run_script(tmp_path, "tests/test_a.py\ntests/test b.py\n")
    assert res["status"] == "pass"
    assert res["details"]["command"] == "uv run pytest -q tests/test_a.py tests/test\\ b.py"


def test_without_the_variable_or_with_an_empty_file_everything_runs(tmp_path):
    assert run_script(tmp_path, None)["details"]["command"] == "uv run pytest -q"
    assert run_script(tmp_path / "x", "")["details"]["command"] == "uv run pytest -q"


def test_reporter_args_follow_the_auto_detected_npm_test(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "package.json").write_text('{"scripts": {"test": "vitest run"}}')
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text("#!/bin/sh\necho \"npm $@\"\n")
    npm.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "MIFAL_REPORTER_ARGS": "--reporter=default --reporter=/x.mjs"}
    env.pop("MIFAL_TEST_CMD", None)
    out = subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)["details"]["command"] == "npm test --silent -- --reporter=default --reporter=/x.mjs"
    env["MIFAL_TEST_CMD"] = "npm test -- a.ts"  # an own command is never changed
    out = subprocess.run(["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)["details"]["command"] == "npm test -- a.ts"
