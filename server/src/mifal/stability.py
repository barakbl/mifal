"""The stability job of a pull request (docs/flaky-tests.md, "Stability of changed tests"): CI runs each added or changed
server test file several times without the retry, and once with the chaos delay (`scripts/stability.py`). A failure in any run
is a test that is not stable; mifal comments once per PR head and shows a line in the Merge section. A warning only.
No I/O."""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import flaky

MARKER = "<!-- mifal:stability:"
TOP = 10
TEXT_CAP = 2000  # kept per failure; the PR comment shows less


@dataclass
class Report:
    runs: int = 0
    chaos_delay: float = 0.0
    seed: int | None = None  # the chaos seed of the round with delays: `--chaos-seed N` replays it
    complete: bool = False  # every planned round ran (a report cut short by the budget, or an old script, says false)
    files: list[str] = field(default_factory=list)
    failures: dict[str, list[str]] = field(default_factory=dict)  # test id -> the modes that failed ("plain 3", "chaos")
    text: dict[str, str] = field(default_factory=dict)  # test id -> the first failure text

    @property
    def unstable(self) -> bool:
        return bool(self.failures)


def parse(raw: str | bytes | None) -> Report | None:
    """The `stability-report` artifact; None when it is missing or unreadable (the warning is a bonus)."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    report = Report(runs=int(data.get("runs") or 0), chaos_delay=float(data.get("chaos_delay") or 0),
                    files=[str(f) for f in data.get("files") or []][:50],
                    seed=data["seed"] if isinstance(data.get("seed"), int) and not isinstance(data.get("seed"), bool) else None,
                    complete=data.get("complete") is True)
    for f in data.get("failures") or []:
        if not isinstance(f, dict) or not f.get("nodeid"):
            continue
        tid = flaky.clean_id(str(f["nodeid"]))
        label = "chaos" if f.get("mode") == "chaos" else f"run {f.get('run')}"
        report.failures.setdefault(tid, []).append(label)
        report.text.setdefault(tid, str(f.get("text") or "")[-TEXT_CAP:])
    return report


def summary(report: Report) -> dict[str, Any]:
    """What `MergeStage` keeps for the run page: the unstable tests and how many runs found them."""
    return {"tests": list(report.failures)[:TOP], "runs": report.runs}


def comment_body(report: Report, head: str) -> str:
    n = len(report.failures)
    lines = [f"{MARKER}{head[:7]} -->",
             f"**{n} test{'s' if n != 1 else ''} in this PR {'are' if n != 1 else 'is'} not stable.** "
             f"Each changed test file ran {report.runs} time{'s' if report.runs != 1 else ''} without a retry"
             + (f", and once with a random delay of up to {report.chaos_delay:g} s (`-p chaos`)." if report.chaos_delay else "."), ""]
    for tid, where in list(report.failures.items())[:TOP]:
        lines.append(f"- `{tid}`: failed in {len(where)} run{'s' if len(where) != 1 else ''} ({', '.join(where[:4])})")
        text = report.text.get(tid, "")[-600:].replace("`", "'").strip()
        if text:
            lines += ["  <details><summary>first failure</summary>", "", "  ```", *("  " + ln for ln in text.splitlines()[-12:]),
                      "  ```", "  </details>"]
    lines += ["", "Plain run N draws its random numbers with `MIFAL_TEST_SEED=N`: replay a failed run with that variable "
                  "set to its number."]
    if report.seed is not None and report.chaos_delay:
        lines += ["", f"Replay the round with delays: `-p chaos --chaos-delay {report.chaos_delay:g} --chaos-seed {report.seed}`."]
    lines += ["", "A race, a wait on the clock or a leak between tests usually causes this; docs/flaky-tests.md lists the "
                  "usual causes and how to reproduce one (`-p chaos --chaos-delay 0.3`). This is a warning only: the merge is "
                  "not blocked."]
    return "\n".join(lines)


def test_code(source: str, nodeid: str) -> str | None:
    """The code of the test a node id names (`dir/test_x.py::Class::test_y[param]`), as `ast.dump` with its decorators: two
    versions of a file are the same test when this is equal. None when the source does not parse or the test is not in it."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    parts = nodeid.split("::")[1:]
    if not parts:
        return None
    parts[-1] = re.sub(r"\[.*\]$", "", parts[-1])
    scope: ast.AST = tree
    found: ast.AST | None = None
    for part in parts:
        found = next((n for n in getattr(scope, "body", []) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and n.name == part), None)
        if found is None:
            return None
        scope = found
    return ast.dump(found) if isinstance(found, (ast.FunctionDef, ast.AsyncFunctionDef)) else None


def main(argv: list[str]) -> int:
    """`python -m mifal.stability REPORT.json HEAD_SHA`: print the PR comment for the report (nothing when every changed
    test was stable or the report is missing). The `stability` job posts it itself, so the warning does not depend on
    mifal reading the artifact before the required checks conclude."""
    if len(argv) != 2:
        print("usage: python -m mifal.stability REPORT.json HEAD_SHA", file=sys.stderr)
        return 2
    try:
        raw = Path(argv[0]).read_text(encoding="utf-8")
    except OSError:
        return 0
    report = parse(raw)
    if report is not None and report.unstable:
        print(comment_body(report, argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
