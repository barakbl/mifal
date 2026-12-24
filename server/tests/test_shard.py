"""CI sharding: `pytest --shard I/N` splits the test files, the shards never overlap and together are the whole suite,
and the shard reports merge into one JUnit file that mifal still reads (docs/ci.md)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from shard import SHARD_1_EXTRA_S, deal, parse_shard, shard_of

from mifal.runtime import junit

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
DATA = Path(__file__).parent / "data"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def collect(*args: str) -> set[str]:
    proc = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
                           "tests/test_junit.py", "tests/test_merge_ci.py", "tests/test_shard.py", *args],
                          cwd=SERVER, capture_output=True, text=True)
    assert proc.returncode in (0, 5), proc.stdout  # 5: this shard has none of the files + proc.stderr
    return {line for line in proc.stdout.splitlines() if "::" in line}


def test_shard_of_is_stable_and_in_range():
    files = [f"tests/{p.name}" for p in (SERVER / "tests").glob("test_*.py")]
    assert files
    for f in files:
        assert 1 <= shard_of(f, 4) <= 4
        assert shard_of(f, 4) == shard_of(f, 4)
    assert {shard_of(f, 4) for f in files} == {1, 2, 3, 4}  # all four shards get files


def test_the_files_are_dealt_out_by_time_and_every_file_lands_once():
    times = {f"tests/test_{i}.py": float(i) for i in range(1, 400)}
    files = [*times, "tests/test_new.py"]  # no recorded time: it counts as an average file
    plan = deal(files, times, 6)
    assert sorted(plan) == sorted(files) and set(plan.values()) == {1, 2, 3, 4, 5, 6}
    assert plan == deal(files[::-1], times, 6)  # the order of the listing does not matter: every machine gets the same split
    load = {n: sum(times.get(f, 200.0) for f, s in plan.items() if s == n) for n in range(1, 7)}
    assert load.pop(1) + SHARD_1_EXTRA_S == pytest.approx(max(load.values()), rel=0.01)  # shard 1 also runs the checks
    assert max(load.values()) - min(load.values()) <= 0.01 * max(load.values())


def test_the_split_needs_no_times_at_all():
    files = [f"tests/test_{i}.py" for i in range(12)]
    assert sorted(deal(files, {}, 3).values()) == [1] * 4 + [2] * 4 + [3] * 4
    assert shard_of("somewhere/test_else.py", 4) in {1, 2, 3, 4}  # a file outside tests/


def test_the_times_come_from_the_ci_reports(tmp_path, monkeypatch):
    script = load_script("shard_times")
    assert script.file_of("tests.test_a.TestB") == "tests/test_a.py" and script.file_of("pytest") is None
    monkeypatch.setattr(script, "OUT", tmp_path / "tests" / "shard_times.json")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").touch()
    case = '<testsuite><testcase classname="tests.test_a" name="x" time="{}"/><testcase classname="tests.test_gone" name="y" time="9"/></testsuite>'
    for n, seconds in enumerate((1.0, 4.0)):
        (tmp_path / f"{n}.xml").write_text(case.format(seconds))
    assert script.main([str(tmp_path / "0.xml"), str(tmp_path / "1.xml")]) == 0
    assert json.loads(script.OUT.read_text()) == {"tests/test_a.py": 2.5}  # the mean; a deleted file is left out


def test_parse_shard():
    assert parse_shard("2/4") == (2, 4)
    for bad in ["", "2", "0/4", "5/4", "a/b", "1/2/3"]:
        with pytest.raises(ValueError):
            parse_shard(bad)


def test_shards_are_disjoint_and_together_the_full_collection():
    with ThreadPoolExecutor(4) as pool:  # the four collections are independent subprocesses: run them side by side
        jobs = [pool.submit(collect)] + [pool.submit(collect, "--shard", f"{i}/3") for i in (1, 2, 3)]
        full, *shards = [j.result() for j in jobs]
    assert sum(len(s) for s in shards) == len(full)  # no overlap
    assert set().union(*shards) == full


def test_an_invalid_shard_is_a_usage_error():
    proc = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "--shard", "9/4", "tests/test_junit.py"],
                          cwd=SERVER, capture_output=True, text=True)
    assert proc.returncode == 4  # usage error
    assert "--shard" in proc.stderr + proc.stdout


def test_merged_shard_reports_keep_every_case_and_the_flake(tmp_path):
    out = tmp_path / "junit.xml"
    assert load_script("merge_junit").main([str(out), str(DATA / "junit_shard_1.xml"),
                                            str(DATA / "junit_shard_2.xml")]) == 0
    results = {r.nodeid: r for r in junit.parse_junit(out.read_text())}
    assert set(results) == {"tests/test_a.py::test_race", "tests/test_a.py::test_ok", "tests/test_b.py::test_bad",
                            "tests/test_b.py::test_fine"}
    race = results["tests/test_a.py::test_race"]
    assert race.attempts == 2 and race.flaky
    assert results["tests/test_b.py::test_bad"].failed
    assert "nope" in junit.failure_text(out.read_text(), ["tests/test_b.py::test_bad"])


def test_two_attempts_of_one_run_keep_the_failed_report_and_do_not_count_passes_twice(tmp_path):
    def shard(name: str, body: str) -> str:
        d = tmp_path / "shards" / name
        d.mkdir(parents=True)
        (d / "junit.xml").write_text(f'<testsuites><testsuite name="pytest">{body}</testsuite></testsuites>')
        return str(d / "junit.xml")

    case = '<testcase classname="tests.test_a" name="{}">{}</testcase>'
    a1 = shard("server-junit-shard-4-a1", case.format("test_race", '<failure message="6 == 4"/>')
               + case.format("test_race", '<failure message="6 == 4"/>') + case.format("test_ok", ""))
    a2 = shard("server-junit-shard-4-a2", case.format("test_race", "") + case.format("test_ok", ""))
    other = shard("server-junit-shard-2-a1", '<testcase classname="tests.test_b" name="test_fine"/>')
    assert (tmp_path / "shards" / "server-junit-shard-4-a1" / "junit.xml").exists()  # a rerun deletes no report
    out = tmp_path / "junit.xml"
    assert load_script("merge_junit").main([str(out), a1, a2, other]) == 0
    results = {r.nodeid: r for r in junit.parse_junit(out.read_text())}
    race = results["tests/test_a.py::test_race"]
    assert race.attempts == 3 and race.flaky and not race.failed  # the failed attempt is listed; the rerun passed
    assert results["tests/test_a.py::test_ok"].attempts == 1  # a pass of attempt 1 is not counted again
    assert results["tests/test_b.py::test_fine"].attempts == 1


def test_a_case_skipped_in_one_report_and_run_in_another_is_not_a_retry(tmp_path):
    def report(name: str, body: str) -> str:
        d = tmp_path / name
        d.mkdir()
        (d / "junit.xml").write_text(f'<testsuites><testsuite name="pytest">{body}</testsuite></testsuites>')
        return str(d / "junit.xml")

    case = '<testcase classname="tests.test_box" name="{}">{}</testcase>'
    skip = '<skipped message="no docker"/>'
    shard = report("server-junit-shard-1", case.format("test_ran", skip) + case.format("test_never", skip)
                   + case.format("test_failed", skip))
    box = report("server-junit-shard-box", case.format("test_ran", "") + case.format("test_failed", '<failure message="x"/>'))
    out = tmp_path / "merged.xml"
    assert load_script("merge_junit").main([str(out), shard, box]) == 0
    results = {r.nodeid: r for r in junit.parse_junit(out.read_text())}
    assert results["tests/test_box.py::test_ran"].attempts == 1 and not results["tests/test_box.py::test_ran"].flaky
    assert results["tests/test_box.py::test_failed"].attempts == 1 and results["tests/test_box.py::test_failed"].failed
    assert results["tests/test_box.py::test_never"].attempts == 1  # skipped everywhere: its one skipped case stays
