"""Run the repo's harness under the language's coverage tool (the `reach` key of `<folder>/harness/harness.json`).

    {"reach": {"python": {"command": "coverage run -m pytest e2e/net && coverage json -o {report}", "report": "reach.json"}}}

`command` runs in the repo root; `{report}` is replaced by the report path (relative to the root, inside it). The
report is the coverage tool's JSON (coverage.py or istanbul), which `net_gauges.reach_pct` reads.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import time
from pathlib import Path

from .config import Project
from .net_harness import MANIFEST, harness_dir
from .net_proc import Canceller, run_command, tail
from .schemas import NetConfig

REACH_TIMEOUT = 900
PER_SCENARIO_BUDGET = 1800.0  # all the per-scenario runs of one round: the rest are left out and run in full by the check


def load_recipe(project: Project, cfg: NetConfig, language: str, root: Path | None = None) -> tuple[dict | None, str]:
    top = root or project.root
    path = harness_dir(top, cfg) / MANIFEST
    if not path.is_file():
        return None, f"the repo has no harness manifest ({path.relative_to(top)})"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"the harness manifest is unreadable: {exc}"
    entry = (manifest.get("reach") or {}).get(language) if isinstance(manifest, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("command"), str) or not isinstance(entry.get("report"), str):
        return None, f"the harness manifest has no reach recipe for {language} (needs reach.{language}.command and .report)"
    return entry, ""


def _inside(root: Path, name: str) -> str | None:
    """`name` as a path relative to `root`, or None when it points outside the tree (a report written with absolute paths)."""
    path = Path(name)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(root.resolve())
        except (ValueError, OSError):
            return None
    parts = path.as_posix().split("/")
    return None if ".." in parts else path.as_posix()


def relative_report(report: dict, root: Path) -> dict:
    """The report with every file path relative to the measured tree; a path outside it is dropped, so nothing later
    reads or writes the owner's real file (`copy / m.file` of an absolute path IS the real file)."""
    files = report.get("files")
    if isinstance(files, dict):  # coverage.py
        kept = {rel: v for k, v in files.items() if (rel := _inside(root, k)) is not None}
        return {**report, "files": kept}
    return {rel: v for k, v in report.items() if (rel := _inside(root, k)) is not None}  # istanbul


def run_reach(project: Project, cfg: NetConfig, language: str, timeout: float = REACH_TIMEOUT, *, root: Path | None = None,
              canceller: Canceller | None = None, scenarios: list[str] | None = None, env: dict[str, str] | None = None) -> tuple[dict | None, str]:
    """(report, "") on success, else (None, the reason). Runs in `root` (the measured tree; the repo's root by default).
    With `scenarios`, `{scenarios}` of the command is those files, else the net folder."""
    entry, reason = load_recipe(project, cfg, language, root)
    if entry is None:
        return None, reason
    root = (root or project.root).resolve()
    report_path = (root / entry["report"]).resolve()
    if not report_path.is_relative_to(root):
        return None, "the reach report path leaves the repo"
    report_path.unlink(missing_ok=True)  # never read a stale report
    which = " ".join(shlex.quote(f) for f in scenarios) if scenarios else shlex.quote(cfg.folder)
    command = entry["command"].replace("{report}", entry["report"]).replace("{scenarios}", which)
    try:
        code, out = run_command(["/bin/sh", "-c", command], root, timeout, canceller, env=env)
    except OSError as exc:
        return None, f"the reach command could not start: {exc}"
    except subprocess.TimeoutExpired:
        return None, f"the reach command timed out after {timeout:g}s"
    if code != 0:
        return None, f"the reach command failed (exit {code}): {tail(out)}"
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except OSError:
        return None, f"the reach command wrote no report at {entry['report']}"
    except ValueError as exc:
        return None, f"the reach report is not valid JSON: {exc}"
    if not isinstance(report, dict):
        return None, "the reach report is not a JSON object"
    return relative_report(report, root), ""


def per_scenario(project: Project, cfg: NetConfig, language: str, root: Path, scenarios: dict[str, set[str]],
                 canceller: Canceller | None = None, *, env: dict[str, str] | None = None, budget_s: float = PER_SCENARIO_BUDGET) -> dict[str, dict[str, list[str]]] | None:
    """`{scenario: {files, surfaces}}`: the files each scenario reaches (a run of its own) and the surfaces it tags. None
    when the recipe has no `{scenarios}` (one run for all cannot tell them apart). A scenario that fails or runs out of
    time is left out of the record: the Safety net check always runs a scenario that has no entry."""
    from .net_gauges import reached_lines

    entry, _reason = load_recipe(project, cfg, language, root)
    if entry is None or "{scenarios}" not in entry["command"]:
        return None
    deadline = time.monotonic() + budget_s
    out: dict[str, dict[str, list[str]]] = {}
    for name, tags in sorted(scenarios.items()):
        if time.monotonic() >= deadline or (canceller is not None and canceller.cancelled):
            break
        report, _why = run_reach(project, cfg, language, root=root, canceller=canceller,
                                 scenarios=[f"{cfg.folder.rstrip('/')}/{name}"], env=env)
        if report is None:
            continue
        files = sorted(f for f, lines in reached_lines(language, report).items() if lines and not f.startswith(cfg.folder.rstrip("/") + "/"))
        out[name] = {"files": files, "surfaces": sorted(tags)}
    return out
