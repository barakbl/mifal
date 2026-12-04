#!/usr/bin/env python3
"""Run the server test files a pull request adds or changes several times without the retry: `stability.py --base REF`.

A new flaky test is found before it merges: each changed `tests/test_*.py` runs `--runs` times with `--reruns 0`, and once
more with the chaos delay (`-p chaos --chaos-delay S`, server/tests/chaos.py). The result is written to `--out` as

    {"files": [...], "runs": 10, "chaos_delay": 0.3, "failures": [{"nodeid", "run", "mode", "text"}]}

and the exit code is 0 whatever the tests do: the job is not required, mifal reads the report and comments on the PR
(docs/flaky-tests.md). Standard library only. Run it from the folder that holds `pyproject.toml` (`server/`)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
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


def run_pytest(runner: list[str], files: list[str], extra: list[str], report: Path, env: dict[str, str]) -> None:
    cmd = [*runner, *files, "-q", "--reruns", "0", "-p", "no:randomly", "-p", "no:cacheprovider", f"--junitxml={report}", *extra]
    subprocess.run(cmd, env=env, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="the ref the pull request is compared with, e.g. origin/main")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--chaos-delay", type=float, default=0.3, help="0 skips the chaos run")
    ap.add_argument("--runner", default=f"{shlex.quote(sys.executable)} -m pytest", help="the pytest command")
    ap.add_argument("--out", default="stability.json")
    args = ap.parse_args(argv)
    runner = shlex.split(args.runner)
    files = changed_tests(args.base)
    result: dict = {"files": [os.path.relpath(f) for f in files], "runs": args.runs, "chaos_delay": args.chaos_delay, "failures": []}
    if files:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, ["tests", os.environ.get("PYTHONPATH", "")]))}
        with tempfile.TemporaryDirectory() as tmp:
            for run in range(1, args.runs + 1):
                report = Path(tmp) / f"plain-{run}.xml"
                run_pytest(runner, files, [], report, env)
                result["failures"] += failures_of(report, run, "plain")
            if args.chaos_delay > 0:
                report = Path(tmp) / "chaos.xml"
                run_pytest(runner, files, ["-p", "chaos", "--chaos-delay", str(args.chaos_delay)], report, env)
                result["failures"] += failures_of(report, 1, "chaos")
    Path(args.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"stability: {len(files)} file(s), {len(result['failures'])} failure(s)")
    for f in result["failures"]:
        print(f"  {f['nodeid']} (run {f['run']}, {f['mode']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
