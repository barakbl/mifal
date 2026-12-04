#!/usr/bin/env python3
"""Measure the server test suite: wall time, `git` processes started, files created, the 20 slowest tests.

    python3 scripts/test_speed.py [--json out.json] [-- extra pytest args]

Runs `uv run pytest -n auto -q --durations=20` in `server/`. Every `git` call goes through a shim first on PATH that
appends one line to a log (the count is exact; other processes are not counted). The base temp dir is kept
(`tmp_path_retention_policy=all`) and walked afterwards for the file count and the `hooks/*.sample` count.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s+(call|setup|teardown)\s+(\S+)", re.M)


def parse_durations(output: str) -> list[dict]:
    """The `--durations` lines of a pytest report: [{seconds, phase, test}], slowest first."""
    return [{"seconds": float(s), "phase": ph, "test": t} for s, ph, t in _DURATION.findall(output)]


def count_files(base: Path) -> tuple[int, int]:
    """(files under base, of them git `hooks/*.sample`)."""
    files = samples = 0
    for _dir, _dirs, names in os.walk(base):
        files += len(names)
        if _dir.endswith(os.sep + "hooks"):
            samples += sum(1 for n in names if n.endswith(".sample"))
    return files, samples


def _shim(dir_: Path, log: Path) -> None:
    real = shutil.which("git")
    shim = dir_ / "git"
    shim.write_text(f'#!/bin/sh\necho 1 >> "{log}"\nexec "{real}" "$@"\n')
    shim.chmod(0o755)


def measure(extra: list[str]) -> dict:
    work = Path(tempfile.mkdtemp(prefix="mifal-speed-"))
    try:
        bin_dir, base, log = work / "bin", work / "base", work / "git.log"
        bin_dir.mkdir()
        _shim(bin_dir, log)
        env = {k: v for k, v in os.environ.items() if k != "MIFAL_BIND_HOST"}
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
        cmd = ["uv", "run", "pytest", "-n", "auto", "-q", "--durations=20", f"--basetemp={base}",
               "-o", "tmp_path_retention_policy=all", "-p", "no:cacheprovider", *extra]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, cwd=ROOT / "server", env=env, capture_output=True, text=True)
        wall = time.monotonic() - t0
        out = proc.stdout + proc.stderr
        summary = next((ln for ln in reversed(out.splitlines()) if re.search(r"\d+ (passed|failed)", ln)), "")
        files, samples = count_files(base) if base.exists() else (0, 0)
        tests = sum(int(n) for n in re.findall(r"(\d+) passed", summary))
        git_calls = len(log.read_text().splitlines()) if log.exists() else 0
        return {"exit": proc.returncode, "summary": summary.strip(" ="), "wall_s": round(wall, 1), "tests": tests,
                "git_processes": git_calls, "git_per_test": round(git_calls / tests, 1) if tests else None,
                "failed": re.findall(r"^FAILED (\S+)", out, re.M), "files_created": files, "hook_samples": samples, "slowest": parse_durations(out)[:20]}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def render(r: dict) -> str:
    lines = [f"wall time      {r['wall_s']} s  (exit {r['exit']}: {r['summary']})",
             f"git processes  {r['git_processes']}  ({r['git_per_test']} per test)",
             f"files created  {r['files_created']}  (git hooks/*.sample: {r['hook_samples']})", "", "20 slowest:"]
    lines[1:1] = [f"failed         {t}" for t in r["failed"]]
    lines += [f"  {d['seconds']:7.2f}s {d['phase']:<8} {d['test']}" for d in r["slowest"]]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", metavar="FILE", help="also write the result as JSON")
    args, extra = ap.parse_known_args(argv)
    extra = [a for a in extra if a != "--"]
    result = measure(extra)
    print(render(result))
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2))
    return 0 if result["exit"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
