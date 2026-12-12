"""Run the repo's harness under the language's coverage tool (the `reach` key of `<folder>/harness/harness.json`).

    {"reach": {"python": {"command": "coverage run -m pytest e2e/net && coverage json -o {report}", "report": "reach.json"}}}

`command` runs in the repo root; `{report}` is replaced by the report path (relative to the root, inside it). The
report is the coverage tool's JSON (coverage.py or istanbul), which `net_gauges.reach_pct` reads.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path

from .config import Project
from .net_harness import MANIFEST, harness_dir
from .schemas import NetConfig

REACH_TIMEOUT = 900


def _tail(text: str, n: int = 5) -> str:
    return " | ".join(line.strip() for line in text.strip().splitlines()[-n:] if line.strip())


def load_recipe(project: Project, cfg: NetConfig, language: str) -> tuple[dict | None, str]:
    path = harness_dir(project.root, cfg) / MANIFEST
    if not path.is_file():
        return None, f"the repo has no harness manifest ({path.relative_to(project.root)})"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"the harness manifest is unreadable: {exc}"
    entry = (manifest.get("reach") or {}).get(language) if isinstance(manifest, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("command"), str) or not isinstance(entry.get("report"), str):
        return None, f"the harness manifest has no reach recipe for {language} (needs reach.{language}.command and .report)"
    return entry, ""


def run_reach(project: Project, cfg: NetConfig, language: str, timeout: float = REACH_TIMEOUT) -> tuple[dict | None, str]:
    """(report, "") on success, else (None, the reason)."""
    entry, reason = load_recipe(project, cfg, language)
    if entry is None:
        return None, reason
    root = project.root.resolve()
    report_path = (root / entry["report"]).resolve()
    if not report_path.is_relative_to(root):
        return None, "the reach report path leaves the repo"
    report_path.unlink(missing_ok=True)  # never read a stale report
    command = entry["command"].replace("{report}", entry["report"])
    try:
        proc = subprocess.Popen(command, shell=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
    except OSError as exc:
        return None, f"the reach command could not start: {exc}"
    try:
        _, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        return None, f"the reach command timed out after {timeout:g}s"
    if proc.returncode != 0:
        return None, f"the reach command failed (exit {proc.returncode}): {_tail(err or '')}"
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except OSError:
        return None, f"the reach command wrote no report at {entry['report']}"
    except ValueError as exc:
        return None, f"the reach report is not valid JSON: {exc}"
    if not isinstance(report, dict):
        return None, "the reach report is not a JSON object"
    return report, ""
