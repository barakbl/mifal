from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mifal import net_mutant_run
from mifal.config import Project
from mifal.net_loop_env import HubLoopEnv
from mifal.schemas import Mutant


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "a.py").write_text("x = 1\nprint(x)\n", encoding="utf-8")
    return root


def _mutant() -> Mutant:
    return Mutant(file="src/a.py", line=1, kind="change_constant", before="x = 1", after="x = 2")


def test_failing_run_kills_passing_run_survives(tmp_path: Path) -> None:
    root, seen = _repo(tmp_path), []

    def run(argv, cwd, timeout):
        text = (cwd / "src" / "a.py").read_text(encoding="utf-8")
        seen.append((cwd, text))
        return 1 if "x = 2" in text else 0

    out = net_mutant_run.judge(root, "harness", [_mutant()], run=run)
    assert [m.killed for m in out] == [True]
    assert all(cwd != root for cwd, _ in seen)  # the mutant is applied to a copy
    assert (root / "src" / "a.py").read_text(encoding="utf-8") == "x = 1\nprint(x)\n"
    assert not any(cwd.exists() for cwd, _ in seen)  # the temp tree is gone

    assert [m.killed for m in net_mutant_run.judge(root, "harness", [_mutant()], run=lambda *a: 0)] == [False]


def test_timeout_kills_and_launch_error_is_unjudged(tmp_path: Path) -> None:
    root = _repo(tmp_path)

    def hang(argv, cwd, timeout):
        if "x = 2" in (cwd / "src" / "a.py").read_text(encoding="utf-8"):
            raise subprocess.TimeoutExpired(argv, timeout)
        return 0

    def missing(argv, cwd, timeout):
        if "x = 2" in (cwd / "src" / "a.py").read_text(encoding="utf-8"):
            raise FileNotFoundError("npx")
        return 0

    assert [m.killed for m in net_mutant_run.judge(root, "h", [_mutant()], run=hang)] == [True]
    assert [m.killed for m in net_mutant_run.judge(root, "h", [_mutant()], run=missing)] == [None]


def test_failing_baseline_judges_nothing(tmp_path: Path) -> None:
    calls = []

    def run(argv, cwd, timeout):
        calls.append(cwd)
        return 1

    assert net_mutant_run.judge(_repo(tmp_path), "h", [_mutant()], run=run) == []
    assert len(calls) == 1


def test_run_mutants_uses_the_configured_command(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    code = "import sys; sys.exit(1 if 'x = 2' in open('src/a.py').read() else 0)"
    project = Project(root=root, config={"net": {"harness_command": f'python -c "{code}"'}}, home=tmp_path / "home")
    env = HubLoopEnv(project, github=None, runtime=None, engine=None)
    assert [m.killed for m in env.run_mutants([_mutant()])] == [True]


def test_default_runner_kills_the_whole_group_on_timeout(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    script = (
        "import subprocess,sys,time;"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({str(pidfile)!r},'w').write(str(p.pid));"
        "time.sleep(60)"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        net_mutant_run.subprocess_runner([sys.executable, "-c", script], tmp_path, 3)
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    os.kill(pid, signal.SIGKILL)
    pytest.fail("the grandchild outlived the timeout")


def test_only_top_level_build_folders_are_left_out_of_the_copy(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    for rel in ("dist", ".venv", "coverage", "src/dist", "src/coverage", "node_modules/x", "src/node_modules/y"):
        (root / rel).mkdir(parents=True)
        (root / rel / "f.txt").write_text("1", encoding="utf-8")
    dest = tmp_path / "copy"
    net_mutant_run.prepare_copy(root, dest)
    assert not (dest / "dist").exists() and not (dest / ".venv").exists() and not (dest / "coverage").exists()
    assert (dest / "src" / "dist" / "f.txt").is_file() and (dest / "src" / "coverage" / "f.txt").is_file()
    assert not (dest / "src" / "node_modules").exists()


def test_one_copy_serves_every_mutant_and_each_is_put_back(tmp_path: Path) -> None:
    root, cwds, texts = _repo(tmp_path), [], []

    def run(argv, cwd, timeout):
        cwds.append(cwd)
        texts.append((cwd / "src" / "a.py").read_text(encoding="utf-8"))
        return 0

    second = Mutant(file="src/a.py", line=2, kind="change_constant", before="print(x)", after="print(y)")
    out = net_mutant_run.judge(root, "h", [_mutant(), second], run=run)
    assert [m.killed for m in out] == [False, False] and len(set(cwds)) == 1
    assert texts == ["x = 1\nprint(x)\n", "x = 2\nprint(x)\n", "x = 1\nprint(y)\n"]  # baseline, then each alone


def test_mutants_left_when_the_budget_runs_out_stay_unjudged(tmp_path: Path) -> None:
    out = net_mutant_run.judge(_repo(tmp_path), "h", [_mutant(), _mutant()], run=lambda *a: 0, budget_s=0)
    assert [m.killed for m in out] == [None, None]


def test_a_mutant_outside_the_copy_is_never_written(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    target = tmp_path / "real.py"
    target.write_text("x = 1\n", encoding="utf-8")
    ran = []
    evil = [Mutant(file=str(target), line=1, kind="change_constant", before="x = 1", after="x = 2"),
            Mutant(file="../real.py", line=1, kind="change_constant", before="x = 1", after="x = 2")]
    out = net_mutant_run.judge(root, "harness", evil, run=lambda argv, cwd, timeout: ran.append(cwd) or 0)
    assert [m.killed for m in out] == [None, None] and target.read_text(encoding="utf-8") == "x = 1\n"


def test_a_failing_baseline_says_why(tmp_path: Path) -> None:
    reasons: list[str] = []
    out = net_mutant_run.judge(_repo(tmp_path), "harness", [_mutant()], run=lambda argv, cwd, timeout: 3, reasons=reasons)
    assert out == [] and reasons == ["the test command failed on the untouched code (exit 3)"]
