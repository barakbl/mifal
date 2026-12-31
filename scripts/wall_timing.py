"""How much longer does a command take inside the wall? (#1472, docs/security.md, "Time")

Starts each command bare and inside the wall, many times, and prints the median of both. On Linux it also prints the rows
behind the counter of #1578 (`report`: the counter alone; `on`: the wall with the counter). It only prints: nothing
asserts on seconds. Run it as the CI job `wall-linux` does:

    cd server && uv run python ../scripts/wall_timing.py [--runs N]
"""

from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mifal.runtime import wall

COMMANDS = {"true": ["true"], "python -c pass": [sys.executable, "-c", "pass"], "bash -c true": ["bash", "-c", "true"]}


def median_ms(argv: list[str], runs: int) -> float:
    took = []
    for _ in range(runs):
        start = time.perf_counter()
        subprocess.run(argv, check=True, capture_output=True)
        took.append((time.perf_counter() - start) * 1000)
    return statistics.median(took)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=30)
    args = parser.parse_args()
    status = wall.check()
    if not status.ok:
        print(f"error: the wall does not start here: {status.detail}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        w = wall.Wall(wall.default_policy("on", home=home), Path(tmp) / "wall")
        w.write()
        counted = None
        if sys.platform.startswith("linux") and status.counts:
            counted = wall.Wall(wall.default_policy("on", home=home), Path(tmp) / "wall-counted", linux_counter=True)
            counted.write()
            report = wall.Wall(wall.default_policy("report", home=home), Path(tmp) / "report-counted", linux_counter=True)
            report.write()
        print(f"wall: {status.kind}; median of {args.runs} runs")
        for name, argv in COMMANDS.items():
            bare, inside = median_ms(argv, args.runs), median_ms(w.argv(argv), args.runs)
            print(f"{name}: {bare:.1f} ms bare, {inside:.1f} ms in the wall, {inside - bare:+.1f} ms")
            if counted is not None:
                rep, on = median_ms(report.argv(argv), args.runs), median_ms(counted.argv(argv), args.runs)
                print(f"{name}: {rep:.1f} ms in report with the counter ({rep - bare:+.1f} ms), "
                      f"{on:.1f} ms in on with the counter ({on - bare:+.1f} ms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
