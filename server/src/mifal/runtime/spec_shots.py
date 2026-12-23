"""#953: Run tests of a design ticket also runs the Playwright specs the plan lists for `verify: screenshot` requirements
(only those, not the e2e suite), with `MIFAL_SPEC_SHOTS_DIR` set, so `<run>/spec-shots/` exists for the Spec review.

Pure helpers plus the shell script the step runs; the executor does the wiring. `status.json` in the shots folder says
whether the specs ran: the Spec review treats a requirement without a shot as `missing` only when they did."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .design_state import DESIGN_MARKER_RE

SCRIPT_NAME = "spec-shots.sh"
STATUS_FILE = "status.json"
SPECS_ENV = "MIFAL_SPEC_SHOTS_SPECS"
#: a spec file named in the plan
_SPEC_IN_PLAN = re.compile(r"[\w./@-]*e2e/[\w./-]+\.spec\.[mc]?[jt]sx?")
_SPEC_FILE = re.compile(r"(?:^|/)e2e/.+\.spec\.[mc]?[jt]sx?$")
_MAX_SPECS = 30
_MAX_READ = 400_000
MAX_OUTPUT = 2000
#: reasons the person can fix by installing something: the run waits and asks (#1059)
ENVIRONMENT_REASONS = ("no_runner", "no_chromium")

REASONS = {
    "no_runner": "Node or Playwright is not installed (run: cd web && npm ci)",
    "no_chromium": "Chromium is missing (run: npx playwright install chromium)",
    "no_specs": "the plan lists no Playwright spec for a screenshot requirement",
    "skipped": "Run tests did not run",
    "failed": "Run tests failed",
    "error": "the screenshot step could not start",
}

SCRIPT = r"""#!/usr/bin/env bash
# mifal #953: the planned Playwright screenshot specs of a design ticket (MIFAL_SPEC_SHOTS_DIR is set by the runtime).
set -u
emit() { printf '{"status":"%s","summary":"%s","category":%s,"details":{"reason":"%s"}}\n' "$1" "$2" "$3" "$4"; }
if ! command -v npx >/dev/null 2>&1; then
  emit fail "no Node runner for the screenshot specs" '"environment"' no_runner; exit 0
fi
out=$(mktemp)
# shellcheck disable=SC2086
npx --no-install playwright test ${MIFAL_SPEC_SHOTS_SPECS:-} --reporter=line >"$out" 2>&1
code=$?
cat "$out"
if grep -Eq "Executable doesn't exist|npx playwright install|Looks like Playwright" "$out"; then
  emit fail "Chromium is missing" '"environment"' no_chromium; rm -f "$out"; exit 0
fi
if [ "$code" -ne 0 ] && grep -Eq "could not determine executable|playwright: (command )?not found|Cannot find module '@playwright" "$out"; then
  emit fail "Playwright is not installed" '"environment"' no_runner; rm -f "$out"; exit 0
fi
rm -f "$out"
if [ "$code" -eq 0 ]; then emit pass "screenshot specs passed" null ""; else emit fail "screenshot specs failed" null ""; fi
exit 0
"""


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
#: the header of a failure in Playwright's reporters: `  1) [desktop-chromium] › e2e/foo.spec.ts:12:5 › title` (the
#: numbered header only: a passed test is listed without a number)
_FAILED_SPEC = re.compile(r"^\s*\d+\) \[[^\]\n]+\] › ([^\s:›]+\.spec\.[mc]?[jt]sx?):\d+", re.MULTILINE)
MAX_NAMED = 3


def failed_specs(output: str) -> list[str]:
    """The spec files with a failed test in the output of a Playwright run, in the order they appear, each once."""
    out: list[str] = []
    for m in _FAILED_SPEC.finditer(_ANSI.sub("", output or "")):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def summarize_failed(names: list[str]) -> str:
    """`failed: a.spec.ts, b.spec.ts, c.spec.ts and 2 more` (at most three names); `a spec failed` when none is known."""
    if not names:
        return "a spec failed"
    shown = ", ".join(names[:MAX_NAMED])
    more = len(names) - MAX_NAMED
    return f"failed: {shown} and {more} more" if more > 0 else f"failed: {shown}"


SCREENSHOT_CHOICES = ("accept", "retry")


def screenshots_choice(answer: str) -> str:
    """Map a reply to the "Screenshots?" review to `accept` or `retry`. Only an exact token accepts; anything else retries."""
    token = re.sub(r"[^a-z]", "", answer.strip().lower())
    return token if token in SCREENSHOT_CHOICES else "retry"


def is_design_ticket(body: str | None) -> bool:
    return DESIGN_MARKER_RE.search(body or "") is not None


def screenshot_specs(worktree: Path, plan_md: str, changed_files: list[str]) -> list[str]:
    """Repo-relative Playwright spec files to run: the existing ones the plan names, plus changed e2e specs that write
    the shots (they mention `MIFAL_SPEC_SHOTS_DIR`; the Coder may name files differently than the plan)."""
    found: list[str] = []

    def add(rel: str) -> None:
        rel = rel.removeprefix("./")
        if rel and not rel.startswith("-") and rel not in found and (worktree / rel).is_file():
            found.append(rel)

    for m in _SPEC_IN_PLAN.finditer(plan_md or ""):
        add(m.group(0))
    for rel in changed_files:
        if _SPEC_FILE.search(rel) and not rel.startswith("-") and (worktree / rel).is_file():
            try:
                text = (worktree / rel).read_text(encoding="utf-8", errors="replace")[:_MAX_READ]
            except OSError:
                continue
            if "MIFAL_SPEC_SHOTS_DIR" in text:
                add(rel)
    return found[:_MAX_SPECS]


def plan(worktree: Path, specs: list[str]) -> tuple[Path, list[str]]:
    """(the directory with the nearest `playwright.config.*` above the specs, the specs relative to it). Without a
    config the worktree itself."""
    root = worktree.resolve()
    first = (root / specs[0]).resolve().parent if specs else root
    cwd = root
    d = first
    while True:
        if any(d.glob("playwright.config.*")):
            cwd = d
            break
        if d == root or root not in d.parents:
            break
        d = d.parent
    out = []
    for s in specs:
        p = (root / s).resolve()
        try:
            out.append(p.relative_to(cwd).as_posix())
        except ValueError:
            out.append(p.as_posix())
    return cwd, out


def write_status(
    run_dir: Path, shots_dir_name: str, state: str, reason: str = "", specs: list[str] | None = None, output: str = "",
) -> None:
    """`<run>/spec-shots/status.json`: `ran` (Playwright started, even when a spec failed) or `not_run`. `output` is the
    tail of what the spec run printed (#1059), so a finding can quote it."""
    root = run_dir / shots_dir_name
    root.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {"state": state, "reason": reason, "specs": specs or []}
    if output:
        data["output"] = output[-MAX_OUTPUT:]
    (root / STATUS_FILE).write_text(json.dumps(data, indent=1), encoding="utf-8")


def read_status(run_dir: Path, shots_dir_name: str) -> dict[str, Any] | None:
    """The status, or None when no step recorded one (the tests did not run)."""
    try:
        data = json.loads((run_dir / shots_dir_name / STATUS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("state") in ("ran", "not_run") else None


def reason_text(reason: str) -> str:
    return REASONS.get(reason, reason or "the tests did not run")
