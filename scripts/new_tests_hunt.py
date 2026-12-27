#!/usr/bin/env python3
"""Run the server tests that were added in the last days many times, each time with another seed: `new_tests_hunt.py`.

The nightly flake hunt (docs/flaky-tests.md, "Nightly flake hunt") finds what the plain suite run misses for tests that are
too new for the registry: a test that fails 1 time in 100 has not shown it yet. The base is the last first-parent commit
older than `--days`; a new test is a test function or method in `tests/test_*.py` that the base version of the file does
not have. All new tests run together, in batches of seeds (`--mifal-seeds A-B` of the plugin `mifal_seed`, so one pytest
process makes many runs), without the retry: every new test gets the same number of runs. A batch that does not finish in
time does not count, so the report says how many runs each test really got. Up to `--runs` (300), in at most
`--budget-minutes`. The result is written to `--out` as

    {"base": "<sha>", "tests": ["tests/test_x.py::test_y", ...], "runs": 300, "planned": 300, "complete": true,
     "failures": [{"nodeid", "seed", "failed_runs", "text"}], "not_run": [ids that never ran], "errors": [collection errors]}

with one entry per failing test: its first failing seed (replay it with `MIFAL_TEST_SEED=<seed> pytest <nodeid>`). The exit
code is always 0: mifal reads the report (`flake_hunt.py`). Standard library only; run it from `server/`."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stability  # noqa: E402

MAX_BATCH = 50  # seeds in one pytest process
MARK = re.compile(r"-?mifalseed(\d+)\]$")
TEXT_CAP = 2000


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def base_commit(days: int) -> str:
    """The last first-parent commit of HEAD older than `days` days; "" when the history is younger."""
    return git("rev-list", "--first-parent", "-1", f"--before={days} days ago", "HEAD").strip()


def test_names(source: str) -> set[str]:
    """`test_x` and `TestK::test_m` of a module. Empty when the source does not parse."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    out = {n.name for n in tree.body if isinstance(n, funcs) and n.name.startswith("test")}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            out |= {f"{node.name}::{n.name}" for n in node.body if isinstance(n, funcs) and n.name.startswith("test")}
    return out


def new_tests(base: str) -> list[str]:
    """The ids (relative to the current folder) of the tests that the base version of their file does not have."""
    files = git("ls-files", "--", "tests/test_*.py").split()
    out: list[str] = []
    for path in files:
        try:
            now = test_names(Path(path).read_text(encoding="utf-8"))
        except OSError:
            continue
        old: set[str] = set()
        if base:
            try:
                old = test_names(git("show", f"{base}:./{path}"))
            except subprocess.CalledProcessError:
                old = set()
        out += [f"{path}::{name}" for name in sorted(now - old)]
    return out


def plan_batch(done: int, runs: int, last_seconds_per_seed: float | None, left_s: float) -> int:
    """How many seeds the next batch gets: 1 at first (it measures), then at most half the time left and 50."""
    if done >= runs or left_s <= 0:
        return 0
    if last_seconds_per_seed is None:
        return 1
    fit = int((left_s / 2) // max(last_seconds_per_seed, 0.001))
    return max(min(MAX_BATCH, runs - done, fit), 0)


def failures_in(report: Path) -> dict[str, dict]:
    """`{test id: {"seed", "failed_runs", "text"}}` of one batch: the first failing seed of each test."""
    found: dict[str, dict] = {}
    for f in stability.failures_of(report, 0, "new"):
        m = MARK.search(f["nodeid"])
        if not m:
            continue
        tid = MARK.sub("]", f["nodeid"]).replace("[]", "")
        seed = int(m.group(1))
        mine = found.setdefault(tid, {"nodeid": tid, "seed": seed, "failed_runs": 0, "text": f["text"]})
        mine["failed_runs"] += 1
        if seed < mine["seed"]:
            mine.update(seed=seed, text=f["text"])
    return found


def cases_in(report: Path) -> tuple[set[str], list[str]]:
    """`(ids that ran, errors that name no seed)` of one batch: a case with a seed mark ran (pass, fail or skip); an
    error without one is a collection error (or a file that does not import), and it ran nothing."""
    try:
        root = ET.parse(report).getroot()
    except (ET.ParseError, OSError):
        return set(), []
    ran: set[str] = set()
    errors: list[str] = []
    for case in root.iter("testcase"):
        parts = [p for p in (case.get("classname") or "").split(".") if p]
        idx = next((i for i, p in enumerate(parts) if p[:1].isupper()), len(parts))
        nodeid = "::".join([p for p in ["/".join(parts[:idx]) + ".py" if idx else "", *parts[idx:], case.get("name") or ""] if p])
        if MARK.search(nodeid):
            ran.add(MARK.sub("]", nodeid).replace("[]", "").split("[", 1)[0])
        elif case.find("error") is not None or case.find("failure") is not None:
            errors.append(nodeid)
    return ran, errors


def hunt(ids: list[str], runner: list[str], runs: int, budget_s: float | None, clock=time.monotonic) -> dict:
    """All `ids` together in batches of seeds. Returns the report without `base`."""
    result: dict = {"tests": ids, "runs": 0, "planned": runs, "complete": True, "failures": [], "not_run": [], "errors": []}
    if not ids:
        return result
    end = None if budget_s is None else clock() + budget_s
    failures: dict[str, dict] = {}
    ran: set[str] = set()
    per_seed: float | None = None
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, ["tests", os.environ.get("PYTHONPATH", "")]))}
    with tempfile.TemporaryDirectory() as tmp:
        batch = 0
        while result["runs"] < runs:
            left = float("inf") if end is None else end - clock()
            size = plan_batch(result["runs"], runs, per_seed, left)
            if size == 0:
                break
            lo = result["runs"] + 1  # seed 0 is what a plain run draws
            report = Path(tmp) / f"batch-{batch}.xml"
            batch += 1
            started = clock()
            ok = stability.run_pytest(runner, ids, ["--mifal-seeds", f"{lo}-{lo + size - 1}", "--continue-on-collection-errors"], report, env,
                                      None if end is None else max(end - started, 0.0))
            if not ok:  # the budget stopped it: this batch does not count
                break
            ran_now, errors = cases_in(report)
            result["errors"] = sorted({*result["errors"], *errors})
            if not ran_now:  # a collection error stopped everything, or the ids are not there: nothing ran
                break
            ran |= ran_now
            per_seed = (clock() - started) / size
            result["runs"] += size
            for tid, entry in failures_in(report).items():
                mine = failures.setdefault(tid, entry)
                if mine is not entry:
                    mine["failed_runs"] += entry["failed_runs"]
    result["not_run"] = sorted(set(ids) - ran)
    result["complete"] = result["runs"] >= runs and not result["not_run"]
    result["failures"] = sorted(failures.values(), key=lambda f: f["nodeid"])
    for f in result["failures"]:
        f["text"] = f["text"][-TEXT_CAP:]
    return result


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--runs", type=int, default=300)
    ap.add_argument("--budget-minutes", type=float, default=25.0)
    ap.add_argument("--runner", default=f"{shlex.quote(sys.executable)} -m pytest", help="the pytest command")
    ap.add_argument("--out", default="new-tests.json")
    ap.add_argument("--summary", default=None, help="a file (GITHUB_STEP_SUMMARY) that gets a line with the number of runs")
    args = ap.parse_args(argv)
    base = base_commit(args.days)
    ids = new_tests(base)
    result = {"base": base, **hunt(ids, shlex.split(args.runner), args.runs, args.budget_minutes * 60)}
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    line = (f"new tests hunt: {len(ids)} new test(s) since {base[:8] or 'the start'}, {result['runs']} of {args.runs} runs each"
            f"{'' if result['complete'] else ' (the time was not enough)'}, {len(result['failures'])} failing")
    if result["not_run"]:
        line += f"; {len(result['not_run'])} did not run at all (collection errors: {len(result['errors'])})"
    print(line)
    for f in result["failures"]:
        print(f"  {f['nodeid']} failed in {f['failed_runs']} run(s), first with MIFAL_TEST_SEED={f['seed']}")
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
