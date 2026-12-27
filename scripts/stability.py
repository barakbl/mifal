#!/usr/bin/env python3
"""Run the server test files a pull request adds or changes several times without the retry: `stability.py --base REF`.

A new flaky test is found before it merges: each changed `tests/test_*.py` runs `--runs` times with `--reruns 0`, and once
more with the chaos delay (`-p chaos --chaos-delay S --chaos-seed N`, server/tests/chaos.py). A test that failed in the
chaos round and in no plain round runs once more with the same seed: it counts only when it fails again, and the one that
does not is listed as `unconfirmed`. `perf` and `quarantine` tests are left out of every round. The result is written to
`--out` as

    {"files": [...], "runs": 10, "chaos_delay": 0.3, "seed": 1234, "complete": true,
     "failures": [{"nodeid", "run", "mode", "text"}], "unconfirmed": ["nodeid", ...]}

`seed` is there when the chaos round ran (replay it with `-p chaos --chaos-delay S --chaos-seed N`); `complete` is false when
the budget stopped a planned round, the confirming one included.

Plain run N sets `MIFAL_TEST_SEED=N` (docs/flaky-tests.md, "Seeds"): a test that draws random numbers draws other ones in each
run, and a failed run replays with `MIFAL_TEST_SEED=N pytest <test>`.

and the exit code is 0 whatever the tests do: the job is not required, mifal reads the report and comments on the PR
(docs/flaky-tests.md). `--budget-minutes M` ends it in time on a PR that changes many files: a round starts only when it
should fit, and `runs` and `chaos_delay` in the report say what really ran. Standard library only. Run it from the folder
that holds `pyproject.toml` (`server/`)."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

TEST_FILE = re.compile(r"(^|/)tests/test_[^/]*\.py$")
TEXT_CAP = 2000


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def changed_tests(base: str) -> list[str]:
    """The added or modified `tests/test_*.py` files of `base...HEAD`, as absolute paths that still exist."""
    root = Path(git("rev-parse", "--show-toplevel").strip())
    names = git("diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD").splitlines()
    return [str(root / n) for n in names if TEST_FILE.search(n) and (root / n).is_file()]


def failures_of(report: Path, run: int, mode: str) -> list[dict]:
    """The failed or errored tests of one JUnit report."""
    try:
        root = ET.parse(report).getroot()
    except (ET.ParseError, OSError):
        return []
    out = []
    for case in root.iter("testcase"):
        bad = case.find("failure") if case.find("failure") is not None else case.find("error")
        if bad is None:
            continue
        classname = case.get("classname") or ""
        parts = [p for p in classname.split(".") if p]
        idx = next((i for i, p in enumerate(parts) if p[:1].isupper()), len(parts))
        nodeid = "::".join(["/".join(parts[:idx]) + ".py", *parts[idx:], case.get("name") or ""])
        text = (bad.text or bad.get("message") or "").strip()
        out.append({"nodeid": nodeid, "run": run, "mode": mode, "text": text[-TEXT_CAP:]})
    return out


def run_pytest(runner: list[str], files: list[str], extra: list[str], report: Path, env: dict[str, str],
               timeout_s: float | None = None) -> bool:
    """One round over the files; False when it was stopped after `timeout_s` (it then leaves no report).

    `perf` and `quarantine` tests are left out, as in the required CI job. Exit code 5 (nothing left to run) is not a
    failure: only the report is read."""
    cmd = [*runner, *files, "-q", "--reruns", "0", "-p", "no:randomly", "-p", "no:cacheprovider",
           "-m", "not perf and not quarantine", f"--junitxml={report}", *extra]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        proc.wait(timeout_s)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)  # the runner's pytest and its workers too, not only the runner
        proc.wait()
        return False
    return True


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="the ref the pull request is compared with, e.g. origin/main")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--chaos-delay", type=float, default=0.3, help="0 skips the chaos run")
    ap.add_argument("--runner", default=f"{shlex.quote(sys.executable)} -m pytest", help="the pytest command")
    ap.add_argument("--out", default="stability.json")
    ap.add_argument("--budget-minutes", type=float, default=None, help="stop in time and report the rounds that ran (default: no limit)")
    ap.add_argument("--seed", type=int, default=None, help="the chaos seed (default: random; the report holds it)")
    args = ap.parse_args(argv)
    runner = shlex.split(args.runner)
    files = changed_tests(args.base)
    result: dict = {"files": [os.path.relpath(f) for f in files], "runs": args.runs, "chaos_delay": args.chaos_delay,
                    "complete": True, "failures": [], "unconfirmed": []}
    if files:
        seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1, 2**31)
        chaos = ["-p", "chaos", "--chaos-delay", str(args.chaos_delay), "--chaos-seed", str(seed)]
        rounds = [("plain", run, []) for run in range(1, args.runs + 1)]
        if args.chaos_delay > 0:
            rounds.append(("chaos", 1, chaos))
        end = None if args.budget_minutes is None else time.monotonic() + args.budget_minutes * 60
        done: list[str] = []
        longest = 0.0
        stopped = False
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, ["tests", os.environ.get("PYTHONPATH", "")]))}
        with tempfile.TemporaryDirectory() as tmp:

            def play(mode: str, run: int, extra: list[str], name: str) -> list[dict] | None:
                """One round; None when the budget stopped it."""
                nonlocal longest
                started = time.monotonic()
                if end is not None and end - started < longest:
                    return None
                report = Path(tmp) / f"{name}.xml"
                # plain run N draws with MIFAL_TEST_SEED=N (tests/seed plugin): five runs with one seed would be one run
                round_env = {**env, "MIFAL_TEST_SEED": str(run)} if mode == "plain" else env
                if not run_pytest(runner, files, extra, report, round_env, None if end is None else max(end - started, 0.0)):
                    return None
                longest = max(longest, time.monotonic() - started)
                return failures_of(report, run, mode)

            for mode, run, extra in rounds:
                found = play(mode, run, extra, f"{mode}-{run}")
                if found is None:
                    stopped = True
                    break
                done.append(mode)
                result["failures"] += found
            plain = {f["nodeid"] for f in result["failures"] if f["mode"] == "plain"}
            chaos_only = {f["nodeid"] for f in result["failures"] if f["mode"] == "chaos"} - plain
            if chaos_only and "chaos" in done:
                again = play("chaos", 1, chaos, "chaos-confirm")  # the same seed: only a failure that comes back counts
                if again is None:
                    stopped = True
                    result["unconfirmed"] = sorted(chaos_only)
                    result["failures"] = [f for f in result["failures"] if f["nodeid"] not in chaos_only]
                else:
                    back = {f["nodeid"] for f in again}
                    result["unconfirmed"] = sorted(chaos_only - back)
                    result["failures"] = [f for f in result["failures"] if f["nodeid"] not in chaos_only - back]
        result["runs"] = done.count("plain")
        result["chaos_delay"] = args.chaos_delay if "chaos" in done else 0.0
        if "chaos" in done:
            result["seed"] = seed
        result["complete"] = not stopped and len(done) == len(rounds)
        if not result["complete"]:
            print(f"{'::notice::' if os.environ.get('GITHUB_ACTIONS') else ''}stability: {len(done)} of {len(rounds)} rounds over "
                  f"{len(files)} file(s) fit in {args.budget_minutes:g} minutes")
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"stability: {len(files)} file(s), {len(result['failures'])} failure(s)")
    for f in result["failures"]:
        print(f"  {f['nodeid']} (run {f['run']}, {f['mode']})")
    for nodeid in result["unconfirmed"]:
        print(f"  {nodeid} (failed once with the delays, not again with seed {result.get('seed')}: not counted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
