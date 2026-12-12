from __future__ import annotations

import subprocess
from pathlib import Path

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
