"""#303: the pytest progress plugin and the runner that reads its file while a check script runs."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from mifal.runtime import checks_runner, progress
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.runtime.ports import CheckRequest
from mifal.runtime.redact import Redactor

#: the env of a child pytest must not look like a worker of the pytest running these tests
_CLEAN = {"PYTEST_XDIST_WORKER": "", "PYTEST_XDIST_WORKER_COUNT": "", "PYTEST_CURRENT_TEST": "", "PYTEST_ADDOPTS": ""}


def make_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    for name, body in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(body))
    return repo


def pytest_env(repo: Path, tmp_path: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    base = base or {}
    return {**os.environ, **_CLEAN, **base, **progress.plugin_env({**_CLEAN, **base}, tmp_path / "progress.json", repo)}


def run_pytest(repo: Path, cwd: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120)


SUITE = {
    "server/tests/test_a.py": """
        import time

        def test_pass(): pass

        def test_fail(): assert False, "boom"

        def test_slow():
            time.sleep(6)
    """,
}


def test_pytest_xdist_run_through_the_runner_reports_while_a_buffering_script_runs(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(checks_runner, "PROGRESS_POLL_S", 0.2)
    repo = make_repo(tmp_path, SUITE)
    cwd = repo / "server"
    script = tmp_path / "check.sh"
    # like a generated check script: all output is collected in a variable and one JSON object is printed at the end
    script.write_text(textwrap.dedent(f"""\
        #!/bin/bash
        cmd="{sys.executable} -m pytest -n 2 -q -p no:cacheprovider"
        output="$(bash -c "$cmd" 2>&1)"
        echo '{{"status": "fail", "summary": "tests", "details": {{}}}}'
    """))
    script.chmod(0o755)
    seen: list[tuple[bool, dict | None]] = []
    finished = False

    def on_progress(data: dict | None) -> None:
        seen.append((finished, data))

    env = pytest_env(repo, tmp_path)
    req = CheckRequest(script=script, cwd=cwd, step_dir=tmp_path / "step", timeout_s=120, env=env,
                       progress_file=tmp_path / "progress.json", on_progress=on_progress)
    result = asyncio.run(ScriptCheckRunner(Redactor(env={})).run(req))
    finished = True
    assert result.status == "fail" and result.summary == "tests"
    while_running = [d for fin, d in seen if not fin and d is not None]
    assert any(d["total"] == 3 and d["done"] >= 1 for d in while_running), seen
    assert any(d["failed"] == 1 and "test_fail" in d["failures"][0] for d in while_running), seen
    assert while_running[0]["phase"] == "server tests"
    last = progress.read_file(tmp_path / "progress.json")
    assert last is not None and (last["total"], last["done"], last["failed"]) == (3, 3, 1)


def test_a_rerun_is_not_counted_twice(tmp_path) -> None:
    repo = make_repo(tmp_path, {"t/test_r.py": """
        def test_always_fails(): assert False

        def test_ok(): pass
    """})
    res = run_pytest(repo, repo, pytest_env(repo, tmp_path), "--reruns", "2", "t")
    assert res.returncode == 1
    data = progress.read_file(tmp_path / "progress.json")
    assert data is not None and (data["total"], data["done"], data["failed"]) == (2, 2, 1)
    assert data["phase"] == "tests"


def test_a_flaky_test_that_passes_on_the_rerun_is_not_failed(tmp_path) -> None:
    repo = make_repo(tmp_path, {"t/test_r.py": f"""
        import pathlib

        def test_flaky():
            marker = pathlib.Path({str(tmp_path / 'marker')!r})
            if not marker.exists():
                marker.write_text("x")
                assert False
    """})
    res = run_pytest(repo, repo, pytest_env(repo, tmp_path), "--reruns", "2", "t")
    assert res.returncode == 0, res.stdout
    data = progress.read_file(tmp_path / "progress.json")
    assert data is not None and (data["total"], data["done"], data["failed"]) == (1, 1, 0)


def test_the_repos_own_pytest_addopts_still_apply(tmp_path) -> None:
    repo = make_repo(tmp_path, {"t/test_k.py": """
        def test_wanted(): pass

        def test_other(): assert False
    """})
    env = pytest_env(repo, tmp_path, {"PYTEST_ADDOPTS": "-k wanted"})
    assert env["PYTEST_ADDOPTS"] == "-k wanted -p mifal_progress"
    res = run_pytest(repo, repo, env, "t")
    assert res.returncode == 0, res.stdout
    data = progress.read_file(tmp_path / "progress.json")
    assert data is not None and (data["total"], data["done"], data["failed"]) == (1, 1, 0)


def test_plugin_env_keeps_pythonpath_and_does_not_add_the_plugin_twice(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PYTHONPATH", "/ambient")
    env = progress.plugin_env({"PYTEST_ADDOPTS": "-x -p mifal_progress"}, tmp_path / "p.json", tmp_path)
    assert "PYTEST_ADDOPTS" not in env  # already there: the repo's value stands
    assert env["PYTHONPATH"].endswith(os.pathsep + "/ambient")
    assert env["MIFAL_PROGRESS_FILE"] == str(tmp_path / "p.json")


def test_a_progress_file_that_cannot_be_written_does_not_change_the_test_run(tmp_path) -> None:
    repo = make_repo(tmp_path, {"t/test_k.py": "def test_ok(): pass\n"})
    env = pytest_env(repo, tmp_path)
    env["MIFAL_PROGRESS_FILE"] = str(tmp_path / "no" / "such" / "dir" / "p.json")
    res = run_pytest(repo, repo, env, "t")
    assert res.returncode == 0 and "1 passed" in res.stdout


def test_broken_missing_file_and_a_raising_callback_leave_the_result_alone(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(checks_runner, "PROGRESS_POLL_S", 0.05)
    script = tmp_path / "check.sh"
    script.write_text('#!/bin/bash\necho "{not json" > "$MIFAL_PROGRESS_FILE"\nsleep 0.4\n'
                      'echo \'{"status": "pass", "summary": "fine", "details": {}}\'\n')
    script.chmod(0o755)
    calls: list[object] = []

    def raising(data: dict | None) -> None:
        calls.append(data)
        raise RuntimeError("callback bug")

    req = CheckRequest(script=script, cwd=tmp_path, step_dir=tmp_path / "step", timeout_s=20,
                       env={"MIFAL_PROGRESS_FILE": str(tmp_path / "p.json")}, progress_file=tmp_path / "p.json",
                       on_progress=raising)
    result = asyncio.run(ScriptCheckRunner(Redactor(env={})).run(req))
    assert (result.status, result.summary, result.exit_code) == ("pass", "fine", 0)
    assert calls and all(c is None for c in calls)  # the broken file reads as nothing
    # a file that does not exist at all
    req.progress_file = tmp_path / "missing.json"
    req.env = {}
    result = asyncio.run(ScriptCheckRunner(Redactor(env={})).run(req))
    assert result.status == "pass"


def test_sanitize_caps_and_ignores_garbage() -> None:
    assert progress.sanitize("x") is None and progress.sanitize({"foo": 1}) is None
    raw = {"phase": "p" * 500, "total": None, "done": -3, "failed": "2", "current": "t" * 900,
           "failures": [f"f{i}" for i in range(50)] + [3, None]}
    data = progress.sanitize(raw)
    assert data is not None
    assert len(data["current"]) == progress.CURRENT_CAP and len(data["phase"]) == progress.PHASE_CAP
    assert len(data["failures"]) == progress.FAILURES_CAP
    assert (data["total"], data["done"], data["failed"]) == (None, 0, 0)
    assert json.loads(json.dumps(data)) == data
