"""The stability job of a pull request (docs/flaky-tests.md, "Stability of changed tests"): CI runs each added or changed
server test file 10 times without the retry, and once with the chaos delay (`scripts/stability.py`). A failure in any run
is a test that is not stable; mifal comments once per PR head and shows a line in the Merge section. A warning only.
No I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import flaky

MARKER = "<!-- mifal:stability:"
TOP = 10


@dataclass
class Report:
    runs: int = 0
    chaos_delay: float = 0.0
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
                    files=[str(f) for f in data.get("files") or []][:50])
    for f in data.get("failures") or []:
        if not isinstance(f, dict) or not f.get("nodeid"):
            continue
        tid = flaky.clean_id(str(f["nodeid"]))
        label = "chaos" if f.get("mode") == "chaos" else f"run {f.get('run')}"
        report.failures.setdefault(tid, []).append(label)
        report.text.setdefault(tid, str(f.get("text") or "")[-600:])
    return report


def summary(report: Report) -> dict[str, Any]:
    """What `MergeStage` keeps for the run page: the unstable tests and how many runs found them."""
    return {"tests": list(report.failures)[:TOP], "runs": report.runs}


def comment_body(report: Report, head: str) -> str:
    n = len(report.failures)
    lines = [f"{MARKER}{head[:7]} -->",
             f"**{n} test{'s' if n != 1 else ''} in this PR {'are' if n != 1 else 'is'} not stable.** "
             f"Each changed test file ran {report.runs} times without a retry"
             + (f", and once with a random delay of up to {report.chaos_delay:g} s (`-p chaos`)." if report.chaos_delay else "."), ""]
    for tid, where in list(report.failures.items())[:TOP]:
        lines.append(f"- `{tid}`: failed in {len(where)} run{'s' if len(where) != 1 else ''} ({', '.join(where[:4])})")
        text = report.text.get(tid, "").strip()
        if text:
            lines += ["  <details><summary>first failure</summary>", "", "  ```", *("  " + ln for ln in text.splitlines()[-12:]),
                      "  ```", "  </details>"]
    lines += ["", "A race, a wait on the clock or a leak between tests usually causes this; docs/flaky-tests.md lists the "
                  "usual causes and how to reproduce one (`-p chaos --chaos-delay 0.3`). This is a warning only: the merge is "
                  "not blocked."]
    return "\n".join(lines)
