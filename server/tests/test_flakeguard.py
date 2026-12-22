"""The retried-attempt text, the leak check and the chaos plugin (tests/flakeguard.py, tests/chaos.py), each run in a
pytest of its own so the suite's own conftest does not get in the way."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]
TESTS_DIR = str(Path(__file__).parent)


@pytest.fixture
def sub(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch):
    """A scratch project with the guards loaded, and a `run(*args)` that runs pytest in a subprocess."""
    monkeypatch.setenv("PYTHONPATH", TESTS_DIR)
    pytester.makeconftest('pytest_plugins = ["flakeguard"]\n')
    pytester.makeini("[pytest]\naddopts = -p no:randomly -p no:cacheprovider\n")

    def run(*args: str) -> pytest.RunResult:
        return pytester.runpytest_subprocess(*args)

    return pytester, run


FLAKY_ONCE = '''
import pathlib

def test_flaky():
    marker = pathlib.Path("seen")
    if not marker.exists():
        marker.write_text("1")
        assert 1 == 2, "the first attempt fails: " + "x" * 6000
'''


def test_a_retried_attempt_keeps_its_failure_text(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_flaky_once=FLAKY_ONCE)
    result = run("--reruns", "1", "--junitxml=out/junit.xml")
    result.stdout.fnmatch_lines(["*1 passed, 1 rerun*"])
    lines = [json.loads(x) for x in (pytester.path / "out" / "rerun-text.jsonl").read_text().splitlines()]
    assert [(x["nodeid"], x["when"]) for x in lines] == [("test_flaky_once.py::test_flaky", "call")]
    assert "the first attempt fails" in lines[0]["longrepr"] or "AssertionError" in lines[0]["longrepr"]
    assert len(lines[0]["longrepr"]) <= 4000


def test_no_file_without_a_junit_report_and_none_for_a_green_run(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_flaky_once=FLAKY_ONCE)
    run("--reruns", "1").stdout.fnmatch_lines(["*1 passed, 1 rerun*"])
    assert not list(pytester.path.rglob("rerun-text.jsonl"))
    pytester.makepyfile(test_green="def test_ok():\n    pass\n")
    run("test_green.py", "--junitxml=out/junit.xml").assert_outcomes(passed=1)
    assert not (pytester.path / "out" / "rerun-text.jsonl").exists()


def test_a_stale_file_is_removed_and_the_option_names_the_file(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_green="def test_ok():\n    pass\n")
    stale = pytester.path / "t.jsonl"
    stale.write_text('{"nodeid": "old"}\n')
    run("--rerun-text", str(stale)).assert_outcomes(passed=1)
    assert not stale.exists()


def test_the_text_survives_xdist(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_flaky_once=FLAKY_ONCE)
    run("-n", "2", "--reruns", "1", "--junitxml=junit.xml").stdout.fnmatch_lines(["*1 passed, 1 rerun*"])
    assert len((pytester.path / "rerun-text.jsonl").read_text().splitlines()) == 1


LEAKS = '''
import asyncio, threading, pytest

def test_leaves_a_task():
    loop = asyncio.new_event_loop()
    loop.create_task(asyncio.sleep(60), name="mifal-leaked-task")
    loop.run_until_complete(asyncio.sleep(0))
    test_leaves_a_task.loop = loop

def test_leaves_a_thread():
    stop = threading.Event()
    threading.Thread(target=stop.wait, name="mifal-leaked-thread", daemon=True).start()

def test_task_that_finishes_is_fine():
    async def main():
        t = asyncio.create_task(asyncio.sleep(0), name="mifal-done")
        await t
    asyncio.run(main())

def test_thread_that_is_joined_is_fine():
    t = threading.Thread(target=lambda: None, name="mifal-joined")
    t.start(); t.join()

def test_an_unrelated_thread_is_fine():
    stop = threading.Event()
    threading.Thread(target=stop.wait, name="other", daemon=True).start()
    stop.set()

@pytest.mark.leaks_ok
def test_marked_test_may_leak():
    threading.Thread(target=threading.Event().wait, name="mifal-allowed", daemon=True).start()
'''


def test_a_test_that_leaves_a_task_or_thread_fails_with_its_name(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_leaks=LEAKS)
    result = run("-p", "no:cacheprovider", "-W", "ignore")
    result.assert_outcomes(passed=6, errors=2)  # the failure is reported at teardown
    out = result.stdout.str()
    assert "task mifal-leaked-task" in out
    assert "thread mifal-leaked-thread" in out
    assert "mifal-done" not in out and "mifal-joined" not in out and "mifal-allowed" not in out


def test_chaos_is_off_by_default_and_prints_its_seed_when_on(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_t='import threading\n\ndef test_t():\n    t = threading.Thread(target=lambda: None)\n    t.start(); t.join()\n')
    off = run("-p", "chaos")
    off.assert_outcomes(passed=1)
    assert "chaos:" not in off.stdout.str()
    on = run("-p", "chaos", "--chaos-delay", "0.05", "--chaos-seed", "7")
    on.assert_outcomes(passed=1)
    on.stdout.fnmatch_lines(["chaos: delays of 0..0.05s, seed 7"])


def test_chaos_makes_a_started_thread_late(sub) -> None:
    pytester, run = sub
    pytester.makepyfile(test_t='''
import threading, time

def test_thread_is_not_done_yet():
    done = []
    t = threading.Thread(target=lambda: done.append(1))
    t.start()
    time.sleep(0.01)  # the sort of wait a flaky test makes
    assert done, "the thread had not run yet"
''')
    run().assert_outcomes(passed=1)
    failed = [run("-p", "chaos", "--chaos-delay", "1", "--chaos-seed", str(s)).ret for s in range(3)]
    assert any(failed), "a 0..1 s delay before the thread starts must make a 10 ms wait fail on some seed"


def test_chaos_makes_pool_work_and_database_statements_late(sub) -> None:
    """The two delays that hold a lock for longer: a pool thread starts once, so without them its later work was never late."""
    pytester, run = sub
    pytester.makepyfile(test_t='''
import asyncio, time
import chaos
from sqlalchemy import create_engine, text

slept = []

def test_late(monkeypatch):
    monkeypatch.setattr(chaos.time, "sleep", slept.append)  # count the delays, do not wait for them
    monkeypatch.setattr(chaos, "LOOP_ODDS", 10**9)
    async def work():
        await asyncio.to_thread(int)
        slept.clear()  # the thread is up: from here only the work items count
        for _ in range(200):
            await asyncio.to_thread(int)
    asyncio.run(work())
    print("work", len(slept))
    slept.clear()
    with create_engine("sqlite://").connect() as c:
        for _ in range(200):
            c.execute(text("select 1"))
    print("sql", len(slept), max(slept, default=0) <= 0.1)
''')
    result = run("-p", "chaos", "--chaos-delay", "1", "--chaos-seed", "3", "-s")
    result.assert_outcomes(passed=1)
    out = result.stdout.str()
    work, sql = re.search(r"work (\d+)", out), re.search(r"sql (\d+) (\w+)", out)
    assert work and int(work.group(1)) > 0 and sql and int(sql.group(1)) > 0 and sql.group(2) == "True", out


def test_a_negative_delay_is_refused(sub) -> None:
    _, run = sub
    result = run("-p", "chaos", "--chaos-delay", "-1")
    assert result.ret != 0 and "must not be negative" in result.stderr.str() + result.stdout.str()
