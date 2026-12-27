"""scripts/new_tests_hunt.py: the nightly run of the tests added in the last 7 days, many seeds each. Small fake test
files in tmp_path; the real suite is never run here."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "new_tests_hunt.py"
PLUGIN_DIR = Path(__file__).parents[1] / "src" / "mifal" / "runtime" / "seed_plugin"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


@pytest.fixture(scope="module")
def hunt():
    spec = importlib.util.spec_from_file_location("new_tests_hunt", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd: Path, *args: str, date: str | None = None) -> str:
    env = {**os.environ, **GIT_ENV}
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


OLD = "def test_old():\n    assert True\n\n\nclass TestK:\n    def test_a(self):\n        assert True\n"
NEW = OLD + "\n    def test_b(self):\n        assert True\n\n\ndef test_fresh():\n    assert True\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    (root / "tests" / "test_a.py").write_text(OLD)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "old", date="2026-01-01T12:00:00+00:00")
    (root / "tests" / "test_a.py").write_text(NEW)
    (root / "tests" / "test_b.py").write_text("def test_whole_file():\n    assert True\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "new")
    monkeypatch.chdir(root)
    return root


def test_the_new_tests_are_the_ones_the_base_version_of_the_file_lacks(hunt, repo):
    base = hunt.base_commit(7)
    assert base == git(repo, "rev-parse", "HEAD~1").strip()
    assert hunt.new_tests(base) == ["tests/test_a.py::TestK::test_b", "tests/test_a.py::test_fresh",
                                    "tests/test_b.py::test_whole_file"]


def test_without_an_old_enough_base_every_test_is_new(hunt, repo):
    assert len(hunt.new_tests("")) == 5


def test_a_batch_is_one_seed_first_then_at_most_half_the_time_left(hunt):
    assert hunt.plan_batch(0, 300, None, 1500.0) == 1
    assert hunt.plan_batch(1, 300, 0.5, 1500.0) == 50  # capped at 50
    assert hunt.plan_batch(1, 300, 10.0, 100.0) == 5  # half of the time: 50 s of 10 s a seed
    assert hunt.plan_batch(290, 300, 0.1, 1500.0) == 10  # only what is left of the runs
    assert hunt.plan_batch(5, 300, 10.0, 10.0) == 0  # not even one fits in half
    assert hunt.plan_batch(300, 300, 0.1, 1500.0) == 0 and hunt.plan_batch(0, 300, None, 0.0) == 0


class FakeRun:
    """Stands in for stability.run_pytest: each batch takes `cost` seconds of a fake clock and reports the seeds it ran."""

    def __init__(self, clock, cost: float, fails: dict[str, set[int]] | None = None) -> None:
        self.clock, self.cost, self.fails, self.batches = clock, cost, fails or {}, []
        self.param = ""  # e.g. "p1-": the case names carry a parameter id before the seed mark

    def __call__(self, runner, files, extra, report, env, timeout_s=None):
        lo, hi = (int(x) for x in extra[1].split("-"))
        if timeout_s is not None and self.cost * (hi - lo + 1) > timeout_s:
            self.clock.now += timeout_s
            return False
        self.clock.now += self.cost * (hi - lo + 1)
        self.batches.append((lo, hi))
        cases = ""
        for tid in files:
            path, name = tid.split("::", 1)
            for seed in range(lo, hi + 1):
                bad = '<failure message="assert False">E assert False</failure>' if seed in self.fails.get(tid, set()) else ""
                cases += (f'<testcase classname="{path[:-3].replace("/", ".")}" name="{name.split("::")[-1]}[{self.param}mifalseed{seed}]">'
                          f"{bad}</testcase>")
        report.write_text(f"<testsuite>{cases}</testsuite>")
        return True


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def test_every_new_test_gets_the_same_number_of_runs_and_a_failure_keeps_its_first_seed(hunt, monkeypatch):
    clock = Clock()
    fake = FakeRun(clock, 0.1, {"tests/test_a.py::test_x": {7, 12, 90}})
    monkeypatch.setattr(hunt.stability, "run_pytest", fake)
    out = hunt.hunt(["tests/test_a.py::test_x", "tests/test_a.py::test_y"], ["pytest"], 300, 1500.0, clock)
    assert out["runs"] == 300 and out["complete"] is True
    assert sum(hi - lo + 1 for lo, hi in fake.batches) == 300 and fake.batches[0] == (1, 1)
    [f] = out["failures"]
    assert f["nodeid"] == "tests/test_a.py::test_x" and f["seed"] == 7 and f["failed_runs"] == 3


def test_when_the_time_does_not_suffice_only_finished_batches_count_and_the_report_says_how_many(hunt, monkeypatch):
    clock = Clock()
    fake = FakeRun(clock, 10.0)  # 10 s a seed on a 100 s budget
    monkeypatch.setattr(hunt.stability, "run_pytest", fake)
    out = hunt.hunt(["tests/test_a.py::test_x"], ["pytest"], 300, 100.0, clock)
    assert out["complete"] is False and 0 < out["runs"] < 300 and out["planned"] == 300
    assert out["runs"] == sum(hi - lo + 1 for lo, hi in fake.batches)


def test_a_parametrized_new_test_counts_as_run(hunt, monkeypatch):
    clock = Clock()
    fake = FakeRun(clock, 0.1)
    fake.param = "p1-"
    monkeypatch.setattr(hunt.stability, "run_pytest", fake)
    out = hunt.hunt(["tests/test_a.py::test_x"], ["pytest"], 5, 1500.0, clock)
    assert out["not_run"] == [] and out["complete"] is True and out["runs"] == 5


def test_no_new_test_is_an_empty_complete_report(hunt):
    assert hunt.hunt([], ["pytest"], 300, 60.0) == {"tests": [], "runs": 0, "planned": 300, "complete": True, "failures": [],
                                                    "not_run": [], "errors": []}


def test_the_script_runs_real_pytest_with_seeds_and_writes_the_report(hunt, repo, monkeypatch, tmp_path):
    (repo / "conftest.py").write_text('pytest_plugins = ["mifal_seed"]\n')
    (repo / "tests" / "test_b.py").write_text(
        "import random\n\n\ndef test_whole_file():\n    assert random.randrange(10) != 3\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "draws")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(PLUGIN_DIR), os.environ.get("PYTHONPATH", "")])))
    monkeypatch.delenv("MIFAL_TEST_SEED", raising=False)
    summary = tmp_path / "summary.md"
    assert hunt.main(["--runs", "40", "--budget-minutes", "5", "--out", "r.json", "--summary", str(summary)]) == 0
    data = json.loads((repo / "r.json").read_text())
    assert data["runs"] == 40 and data["complete"] is True and data["base"]
    [f] = [f for f in data["failures"] if f["nodeid"] == "tests/test_b.py::test_whole_file"]
    assert f["seed"] >= 1 and f["failed_runs"] >= 1
    assert "40 of 40 runs each" in summary.read_text()
    # the seed replays the failure with the plain pytest
    replay = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f["nodeid"]], cwd=repo,
                            env={**os.environ, "MIFAL_TEST_SEED": str(f["seed"])}, capture_output=True, text=True)
    assert replay.returncode == 1, replay.stdout



def test_a_batch_that_ran_nothing_is_not_a_success(hunt, monkeypatch):
    """A collection error leaves no case with a seed: the report says so instead of '300 of 300, 0 failing'."""
    def broken(runner, files, extra, report, env, timeout_s=None):
        report.write_text('<testsuite><testcase classname="tests.test_a" name=""><error message="collection failure">'
                          "E SyntaxError</error></testcase></testsuite>")
        return True

    monkeypatch.setattr(hunt.stability, "run_pytest", broken)
    out = hunt.hunt(["tests/test_a.py::test_x"], ["pytest"], 300, 60.0)
    assert out["runs"] == 0 and out["complete"] is False
    assert out["not_run"] == ["tests/test_a.py::test_x"] and out["errors"]


def test_a_new_test_that_does_not_run_is_named_while_the_others_get_their_runs(hunt, monkeypatch):
    clock = Clock()
    fake = FakeRun(clock, 0.1)
    monkeypatch.setattr(hunt.stability, "run_pytest",
                        lambda runner, files, *rest, **kw: fake(runner, [f for f in files if "gone" not in f], *rest, **kw))
    out = hunt.hunt(["tests/test_a.py::test_x", "tests/test_gone.py::test_y"], ["pytest"], 5, 60.0, clock)
    assert out["runs"] == 5 and out["not_run"] == ["tests/test_gone.py::test_y"] and out["complete"] is False
