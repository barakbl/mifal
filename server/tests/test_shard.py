"""CI sharding: `pytest --shard I/N` splits the test files, the shards never overlap and together are the whole suite,
and the shard reports merge into one JUnit file that mifal still reads (docs/ci.md)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from shard import parse_shard, shard_of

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
