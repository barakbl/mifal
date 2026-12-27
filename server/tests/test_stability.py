"""The stability job of a PR: `scripts/stability.py` runs the changed tests repeatedly, `mifal.stability` words the warning."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import wait_for_sync
from test_runner_checks import assert_gone

from mifal import stability

SCRIPT = Path(__file__).parents[2] / "scripts" / "stability.py"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@x", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(cwd)})


# a stand-in for server/tests/chaos.py: the plugin only marks the process, so a test can fail in the chaos round alone
CHAOS_STUB = '''
import os

def pytest_addoption(parser):
    parser.addoption("--chaos-delay", type=float, default=0.0)
    parser.addoption("--chaos-seed", type=int, default=None)

def pytest_configure(config):
    os.environ["STUB_CHAOS"] = "1"
    os.environ["STUB_SEED"] = str(config.getoption("chaos_seed"))
'''


def pr_repo(tmp_path: Path, test_source: str, **more: str) -> Path:
    """A repo whose `main` has one stable test and whose branch adds `tests/test_new.py` and the `more` files (name: source)."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "chaos.py").write_text(CHAOS_STUB)
    (repo / "tests" / "test_old.py").write_text("def test_old():\n    pass\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-q", "-b", "pr")
    (repo / "tests" / "test_new.py").write_text(test_source)
    for name, source in more.items():
        (repo / "tests" / name).write_text(source)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "add a test")
    return repo


def run_script(repo: Path, *extra: str) -> tuple[subprocess.CompletedProcess, dict]:
    out = repo / "stability.json"
    proc = subprocess.run([sys.executable, str(SCRIPT), "--base", "main", "--runs", "4", "--chaos-delay", "0", "--out", str(out), *extra],
                          cwd=repo, capture_output=True, text=True)
    return proc, json.loads(out.read_text())


# a test that fails on one attempt in four, by a counter outside the repo: the same result a race gives, without the luck
RACY = '''
import pathlib

def test_racy():
    counter = pathlib.Path(__file__).parents[2] / "counter"
    n = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(n + 1))
    assert n % 4 != 2, "lost the race"
'''


def test_a_racy_test_added_in_a_pr_is_reported_and_the_job_still_exits_zero(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, RACY)
    proc, report = run_script(repo)
    assert proc.returncode == 0
    assert report["files"] == ["tests/test_new.py"] or report["files"][0].endswith("tests/test_new.py")
    assert [(f["nodeid"], f["run"], f["mode"]) for f in report["failures"]] == [("tests/test_new.py::test_racy", 3, "plain")]
    assert "lost the race" in report["failures"][0]["text"]


def test_a_stable_test_and_an_unchanged_test_report_nothing(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, "def test_new():\n    pass\n")
    proc, report = run_script(repo)
    assert proc.returncode == 0 and report["failures"] == []
    assert len(report["files"]) == 1  # test_old.py is not changed by the PR


def test_a_pr_without_a_changed_test_runs_nothing(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, "def test_new():\n    pass\n")
    git(repo, "rm", "-q", "tests/test_new.py")
    git(repo, "commit", "-qm", "drop")
    _, report = run_script(repo)
    assert report["files"] == [] and report["failures"] == []


PERF_FAILS = '''
import pytest

@pytest.mark.perf
def test_slow():
    assert False, "too slow"
'''

PERF_FAILS_AND_NORMAL_PASSES = PERF_FAILS + "\ndef test_fine():\n    pass\n"

FAILS_IN_CHAOS_ONLY = '''
import os

def test_breaks_under_chaos():
    assert "STUB_CHAOS" not in os.environ, "broke under chaos"
'''


def test_a_perf_test_that_fails_is_left_out_in_every_round_chaos_included(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, PERF_FAILS_AND_NORMAL_PASSES)
    proc, report = run_script(repo, "--chaos-delay", "0.01")
    assert proc.returncode == 0 and report["failures"] == []
    assert report["runs"] == 4 and report["chaos_delay"] == 0.01  # the rounds did run


def test_a_quarantine_test_that_fails_is_left_out_too(tmp_path: Path) -> None:
    source = "import pytest\n\n@pytest.mark.quarantine\ndef test_q():\n    assert False\n\ndef test_ok():\n    pass\n"
    _, report = run_script(pr_repo(tmp_path, source), "--chaos-delay", "0.01")
    assert report["failures"] == []


def test_a_file_with_only_perf_tests_is_no_failure_and_the_other_files_still_run(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, PERF_FAILS, **{"test_other.py": RACY})
    proc, report = run_script(repo)
    assert proc.returncode == 0
    assert [(f["nodeid"], f["mode"]) for f in report["failures"]] == [("tests/test_other.py::test_racy", "plain")]


def test_a_file_with_only_perf_tests_alone_gives_no_failure(tmp_path: Path) -> None:
    proc, report = run_script(pr_repo(tmp_path, PERF_FAILS), "--chaos-delay", "0.01")
    assert proc.returncode == 0 and report["failures"] == [] and report["runs"] == 4


def test_a_normal_test_that_fails_in_the_chaos_round_is_still_reported(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, FAILS_IN_CHAOS_ONLY, **{"test_perf.py": PERF_FAILS})
    _, report = run_script(repo, "--chaos-delay", "0.01")
    assert [(f["nodeid"], f["mode"]) for f in report["failures"]] == [("tests/test_new.py::test_breaks_under_chaos", "chaos")]
    assert "broke under chaos" in report["failures"][0]["text"]


# fails in the chaos round the first time only (a counter outside the repo): a seed that does not bring the failure back
FAILS_IN_CHAOS_ONCE = '''
import os
import pathlib

def test_breaks_once_under_chaos():
    counter = pathlib.Path(__file__).parents[2] / "chaos-counter"
    seen = int(counter.read_text()) if counter.exists() else 0
    if "STUB_CHAOS" in os.environ:
        counter.write_text(str(seen + 1))
    assert not ("STUB_CHAOS" in os.environ and seen == 0), "once"
'''

SEED_IS_KNOWN = '''
import os

def test_seed(tmp_path_factory):
    import pathlib
    with open(pathlib.Path(__file__).parents[2] / "seeds", "a") as f:
        f.write(os.environ.get("STUB_SEED", "") + "\\n")
    assert "STUB_CHAOS" not in os.environ, "broke under chaos"
'''


def test_a_failure_with_the_delays_only_counts_when_it_fails_again_with_the_same_seed(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, SEED_IS_KNOWN)
    _, report = run_script(repo, "--chaos-delay", "0.01", "--seed", "4242")
    assert [(f["nodeid"], f["mode"]) for f in report["failures"]] == [("tests/test_new.py::test_seed", "chaos")]
    assert report["seed"] == 4242 and report["complete"] is True and report["unconfirmed"] == []
    chaos_seeds = [ln for ln in (tmp_path / "seeds").read_text().split() if ln != "None"]
    assert chaos_seeds == ["4242", "4242"]  # the round and the confirming round: the same seed


def test_a_failure_that_does_not_come_back_with_the_seed_is_not_counted(tmp_path: Path) -> None:
    _, report = run_script(pr_repo(tmp_path, FAILS_IN_CHAOS_ONCE), "--chaos-delay", "0.01")
    assert report["failures"] == [] and report["unconfirmed"] == ["tests/test_new.py::test_breaks_once_under_chaos"]
    assert isinstance(report["seed"], int) and report["complete"] is True


def test_a_failure_in_a_plain_round_is_not_run_again_and_a_clean_run_has_no_unconfirmed(tmp_path: Path) -> None:
    _, report = run_script(pr_repo(tmp_path, RACY), "--chaos-delay", "0.01")
    assert [f["mode"] for f in report["failures"]] == ["plain"] and report["unconfirmed"] == []


def test_a_report_without_the_chaos_round_has_no_seed(tmp_path: Path) -> None:
    _, report = run_script(pr_repo(tmp_path, "def test_new():\n    pass\n"))
    assert "seed" not in report and report["complete"] is True


def test_the_confirming_round_stays_in_the_budget(tmp_path, monkeypatch) -> None:
    script = load_script()
    now = [0.0]
    modes: list[str] = []

    def one_round(runner, files, extra, report, env, timeout_s=None):
        if timeout_s is not None and 60 > timeout_s:
            now[0] += timeout_s
            return False
        now[0] += 60
        modes.append(report.stem)
        if "chaos" in extra:
            report.write_text('<testsuite><testcase classname="tests.test_new" name="test_x"><failure>boom</failure></testcase></testsuite>')
        return True

    monkeypatch.setattr(script, "run_pytest", one_round)
    monkeypatch.setattr(script, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(script, "changed_tests", lambda base: ["tests/test_new.py"])
    out = tmp_path / "s.json"
    argv = ["--base", "main", "--runs", "2", "--chaos-delay", "0.3", "--out", str(out), "--seed", "7"]
    assert script.main([*argv, "--budget-minutes", "3"]) == 0  # the confirming round does not fit
    report = json.loads(out.read_text())
    assert modes == ["plain-1", "plain-2", "chaos-1"] and report["complete"] is False
    assert report["failures"] == [] and report["unconfirmed"] == ["tests/test_new.py::test_x"]
    assert script.main([*argv, "--budget-minutes", "10"]) == 0
    report = json.loads(out.read_text())
    assert modes[3:] == ["plain-1", "plain-2", "chaos-1", "chaos-confirm"] and report["complete"] is True
    assert [f["nodeid"] for f in report["failures"]] == ["tests/test_new.py::test_x"] and report["seed"] == 7


def load_script():
    spec = importlib.util.spec_from_file_location("stability_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("round_minutes, budget, ran", [
    (1, 12, ["plain"] * 5 + ["chaos"]),  # an ordinary PR: everything fits
    (5, 12, ["plain", "plain"]),  # the third round would not end in time, so it does not start
    (20, 12, []),  # not even one round: it is stopped, and the report says that nothing ran
    (20, None, ["plain"] * 5 + ["chaos"]),
])
def test_the_budget_ends_the_job_in_time_and_the_report_says_what_ran(tmp_path, monkeypatch, capsys, round_minutes, budget, ran):
    script = load_script()
    now = [1000.0]
    seen: list[str] = []

    def one_round(runner, files, extra, report, env, timeout_s=None):
        if timeout_s is not None and round_minutes * 60 > timeout_s:
            now[0] += timeout_s
            return False
        now[0] += round_minutes * 60
        seen.append("chaos" if "chaos" in extra else "plain")
        return True

    monkeypatch.setattr(script, "run_pytest", one_round)
    monkeypatch.setattr(script, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(script, "changed_tests", lambda base: ["tests/test_new.py"])
    out = tmp_path / "s.json"
    argv = ["--base", "main", "--runs", "5", "--chaos-delay", "0.3", "--out", str(out)]
    assert script.main(argv if budget is None else [*argv, "--budget-minutes", str(budget)]) == 0
    report = json.loads(out.read_text())
    assert seen == ran and report["runs"] == ran.count("plain") and report["chaos_delay"] == (0.3 if "chaos" in ran else 0.0)
    assert budget is None or now[0] - 1000.0 <= budget * 60
    assert ("rounds over 1 file(s) fit in" in capsys.readouterr().out) == (len(ran) < 6)


def test_a_round_that_hangs_is_stopped_with_its_children(tmp_path: Path, monkeypatch) -> None:
    pid = tmp_path / "pid"

    class TimesOutOnceTheChildRuns(subprocess.Popen):
        def wait(self, timeout=None):
            if timeout is None:
                return super().wait()
            wait_for_sync(pid.exists)
            raise subprocess.TimeoutExpired(self.args, timeout)

    script = load_script()
    monkeypatch.setattr(script.subprocess, "Popen", TimesOutOnceTheChildRuns)
    runner = ["/bin/sh", "-c", f"sleep 600 & echo $! > {pid}.tmp && mv {pid}.tmp {pid}; wait"]
    assert script.run_pytest(runner, [], [], tmp_path / "r.xml", {"PATH": "/usr/bin:/bin"}, timeout_s=60.0) is False
    assert_gone(int(pid.read_text()))


def test_the_report_becomes_a_comment_and_a_stage_line() -> None:
    raw = json.dumps({"files": ["tests/test_new.py"], "runs": 10, "chaos_delay": 0.3, "failures": [
        {"nodeid": "tests/test_new.py::test_racy", "run": 3, "mode": "plain", "text": "Boom"},
        {"nodeid": "tests/test_new.py::test_racy", "run": 1, "mode": "chaos", "text": "Boom"}]})
    report = stability.parse(raw)
    assert report is not None and report.unstable
    body = stability.comment_body(report, "abcdef0123")
    assert body.startswith("<!-- mifal:stability:abcdef0 -->") and "test_racy" in body and "2 runs" in body
    assert "run 3, chaos" in body and "not blocked" in body
    assert stability.summary(report) == {"tests": ["tests/test_new.py::test_racy"], "runs": 10}


def test_a_missing_or_clean_report_is_nothing() -> None:
    assert stability.parse(None) is None and stability.parse("nope") is None and stability.parse("[]") is None
    clean = stability.parse(json.dumps({"files": ["a"], "runs": 10, "failures": []}))
    assert clean is not None and not clean.unstable


def test_main_prints_the_comment_only_for_an_unstable_report(tmp_path, capsys):
    import json

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"runs": 10, "failures": [{"nodeid": "tests/t.py::test_x", "run": 2, "mode": "plain", "text": "a ``` b"}]}))
    assert stability.main([str(bad), "abcdef1234"]) == 0
    out = capsys.readouterr().out
    assert "mifal:stability:abcdef1" in out and "tests/t.py::test_x" in out and "```\n" in out and "a ``` b" not in out

    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"runs": 10, "failures": []}))
    assert stability.main([str(ok), "abcdef1234"]) == 0
    assert stability.main([str(tmp_path / "missing.json"), "abcdef1234"]) == 0
    assert capsys.readouterr().out == ""


CODE = '''
import pytest

def helper():
    return 1

@pytest.mark.parametrize("x", [1, 2])
def test_p(x):
    assert helper()

class TestGroup:
    def test_m(self):
        assert helper()

def test_plain():
    assert helper()
'''


def test_the_code_of_a_test_changes_only_when_the_test_itself_does() -> None:
    plain = "tests/test_a.py::test_plain"
    before = stability.test_code(CODE, plain)
    assert before is not None
    assert stability.test_code(CODE.replace("return 1", "return 2"), plain) == before  # only a helper was edited
    assert stability.test_code(CODE.replace("def test_plain():\n    assert helper()", "def test_plain():\n    assert not helper()"), plain) != before
    assert stability.test_code(CODE.replace('[1, 2]', '[1, 2, 3]'), "tests/test_a.py::test_p[1]") != \
        stability.test_code(CODE, "tests/test_a.py::test_p[1]")  # a decorator is part of the test
    assert stability.test_code(CODE, "tests/test_a.py::test_p[2]") == stability.test_code(CODE, "tests/test_a.py::test_p[1]")
    assert stability.test_code(CODE, "tests/test_a.py::TestGroup::test_m") is not None


def test_a_test_that_is_not_there_or_a_file_that_does_not_parse_has_no_code() -> None:
    assert stability.test_code(CODE, "tests/test_a.py::test_gone") is None
    assert stability.test_code(CODE, "tests/test_a.py::TestGroup") is None
    assert stability.test_code(CODE, "tests/test_a.py") is None
    assert stability.test_code("def broken(:\n", "tests/test_a.py::test_x") is None


def test_the_report_holds_the_seed_and_whether_every_round_ran_and_the_comment_says_how_to_replay() -> None:
    raw = json.dumps({"runs": 5, "chaos_delay": 0.3, "seed": 99, "complete": True, "failures": [
        {"nodeid": "tests/t.py::test_x", "run": 1, "mode": "chaos", "text": "x" * 3000}]})
    report = stability.parse(raw)
    assert report is not None and report.seed == 99 and report.complete is True
    assert len(report.text["tests/t.py::test_x"]) == stability.TEXT_CAP
    assert "-p chaos --chaos-delay 0.3 --chaos-seed 99" in stability.comment_body(report, "abcdef1234")
    old = stability.parse(json.dumps({"runs": 5, "failures": []}))  # a report of the script before seeds
    assert old is not None and old.seed is None and old.complete is False


SEED_ECHO = '''
import os

def test_seed():
    assert os.environ.get("MIFAL_TEST_SEED") != "3", "seed " + os.environ.get("MIFAL_TEST_SEED", "unset")
'''


def test_plain_run_n_gets_MIFAL_TEST_SEED_n_so_the_runs_do_not_draw_the_same_numbers(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, SEED_ECHO)
    _, report = run_script(repo)
    assert [(f["run"], f["mode"]) for f in report["failures"]] == [(3, "plain")]  # only run 3 had seed 3
    assert "seed 3" in report["failures"][0]["text"]


def test_the_comment_says_how_to_replay_a_run_by_its_seed() -> None:
    report = stability.Report(runs=5, chaos_delay=0.0, seed=None, failures={"tests/t.py::t": ["plain 3"]}, text={})
    assert "MIFAL_TEST_SEED=N" in stability.comment_body(report, "a" * 40)
