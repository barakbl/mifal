"""Planner comparison (issue #1382, docs/dashboard.md "Planner comparison"): tickets whose Planner the "Stronger Planner"
setting ran on Opus at high effort, against those whose Planner stayed. Counted by code from the `planner_boost` record
of the `run.json` files, the Planner's `planner.json` and the first Coder step's `diff.patch`; no model runs.

A run with no record (the setting was off, or a send-back run that has no Planner step) is not counted; a run whose
Planner already ran on Opus or at high effort (`own_setting`) is left out and counted in `own_excluded`.

Drift is the share of the first Coder step's code files that the plan's `files` do not name. Tests, docs, lock files and
generated files are not code files. Only the first round counts, so files that fix rounds add do not make a plan look
bad. A renamed file is planned when the plan names its old or its new path. Without a diff, a readable plan with
`files`, or any code file, the drift is unknown: the run still counts in every other number."""

from __future__ import annotations

import json
import re
import statistics
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .dashboard_effort import more_than_chance
from .risk_diff import GENERATED_GLOBS, glob_match
from .runtime.brief import _LOCKFILES
from .runtime.local_tests import is_doc
from .runtime.paths import DIFF_PATCH, PLANNER_JSON, RuntimePaths
from .runtime.states import is_finished, is_succeeded_or_failed, is_failed_or_cancelled
from .runtime.where_to_look import covers, is_test_file
from .schemas.dashboard_tips import DashPlannerComparison, DashPlannerGroup, DashPlannerSize

MIN_RUNS = 20  # fewer runs in a group: "not enough runs yet"
DRIFT_OVER = 0.25  # a run drifts when more than this share of its code files is outside the plan
GROUPS = (("boosted", "Stronger Planner"), ("stays", "Stays"))
SIZES = (("1-3", 1, 3), ("4-8", 4, 8), ("9+", 9, 10**9))

_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")


@dataclass(frozen=True)
class _Run:
    group: str  # boosted | stays | own_setting
    coder_rounds: int
    planner_cost: float
    rework_cost: float
    run_cost: float
    run_ms: int
    failed: bool
    drift: float | None  # None: unknown
    code_files: int | None  # None: no readable first diff


_MAX = 4096
_cache: dict[tuple[str, int, int], _Run | None] = {}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _is_code(path: str) -> bool:
    name = PurePosixPath(path).name
    return not (
        is_test_file(path) or is_doc(path) or name in _LOCKFILES or any(glob_match(g, path) for g in GENERATED_GLOBS)
    )


def diff_files(patch: str) -> list[tuple[str, str]]:
    """[(old path, new path)] of every file a unified diff touches; a rename says both."""
    out: list[list[str]] = []
    for line in patch.splitlines():
        m = _HEADER_RE.match(line)
        if m:
            out.append([m.group(1), m.group(2)])
        elif out and line.startswith("rename from "):
            out[-1][0] = line.removeprefix("rename from ")
        elif out and line.startswith("rename to "):
            out[-1][1] = line.removeprefix("rename to ")
    return [(a, b) for a, b in out]


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def _plan_files(paths: RuntimePaths, ticket: str, seq: int, steps: list[dict], before: int) -> list[str] | None:
    """The `files` of the latest successful Planner step before index `before`; None: none, or it named no files."""
    planners = [
        s for s in steps
        if s.get("role") == "planner" and s.get("node_type") == "agent" and s.get("status") == "succeeded"
        and isinstance(s.get("index"), int) and s["index"] < before
    ]
    if not planners:
        return None
    step = max(planners, key=lambda s: s["index"])
    files = step.get("files")
    name = (files.get("planner") if isinstance(files, dict) else None) or PLANNER_JSON
    text = _read_text(paths.step_dir(ticket, seq, str(step.get("id"))) / name)
    try:
        listed = json.loads(text).get("files") if text else None
    except (ValueError, AttributeError):
        return None
    if not isinstance(listed, list) or not listed:
        return None
    return [f for f in listed if isinstance(f, str)]


def _coder_rounds(steps: list[dict]) -> list[dict]:
    """The Coder agent steps that gave a verdict, in order: an interrupted or cancelled step is not a round."""
    return sorted(
        (
            s for s in steps
            if s.get("role") == "coder" and s.get("node_type") == "agent" and isinstance(s.get("index"), int)
            and is_succeeded_or_failed(s.get("status"))
        ),
        key=lambda s: (s["index"], s.get("attempt") or 1),
    )


def _first_diff(
    paths: RuntimePaths, ticket: str, seq: int, coder: list[dict],
) -> tuple[int, list[tuple[str, str]] | None]:
    """(the first Coder round's index, its code files as (old, new) paths); None: no readable diff."""
    if not coder:
        return -1, None
    first = coder[0]
    files = first.get("files")
    name = (files.get("diff") if isinstance(files, dict) else None) or DIFF_PATCH
    text = _read_text(paths.step_dir(ticket, seq, str(first.get("id"))) / name) if first.get("id") else None
    if text is None:
        return first["index"], None
    return first["index"], [(a, b) for a, b in diff_files(text) if _is_code(b)]


def parse_run(data: dict, paths: RuntimePaths, ticket: str, seq: int) -> _Run | None:
    """The numbers of one finished run that has a `planner_boost` record; None otherwise."""
    record = data.get("planner_boost")
    status = data.get("status")
    if not isinstance(record, dict) or not is_finished(status) or record.get("group") not in ("boosted", "stays", "own_setting"):
        return None
    steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
    coder = _coder_rounds(steps)
    num = lambda v: float(v) if isinstance(v, (int, float)) else 0.0  # noqa: E731
    rework_from = coder[1].get("index") if len(coder) > 1 else None
    rework = sum(
        num(s.get("cost_usd")) for s in steps if isinstance(rework_from, int) and isinstance(s.get("index"), int) and s["index"] >= rework_from
    )
    first_index, code = _first_diff(paths, ticket, seq, coder)
    planned = _plan_files(paths, ticket, seq, steps, first_index) if code is not None else None
    drift = None
    if code and planned is not None:
        drift = sum(not (covers(planned, new) or covers(planned, old)) for old, new in code) / len(code)
    return _Run(
        group=record["group"], coder_rounds=len(coder),
        planner_cost=sum(num(s.get("cost_usd")) for s in steps if s.get("role") == "planner"), rework_cost=rework,
        run_cost=num(data.get("cost_usd")), run_ms=int(num(data.get("duration_ms"))),
        failed=is_failed_or_cancelled(status), drift=drift, code_files=None if code is None else len(code),
    )


def _read(paths: RuntimePaths, ticket: str, seq: int) -> _Run | None:
    path: Path = paths.run_json(ticket, seq)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _lock:
        hit = key in _cache
        cached = _cache.get(key)
    if hit:
        return cached
    try:
        run = parse_run(json.loads(path.read_text(encoding="utf-8")), paths, ticket, seq)
    except (OSError, ValueError):
        return None
    with _lock:
        if len(_cache) >= _MAX:
            _cache.clear()
        _cache[key] = run
    return run


def _group(key: str, label: str, runs: list[_Run]) -> DashPlannerGroup:
    g = DashPlannerGroup(key=key, label=label, runs=len(runs), enough=len(runs) >= MIN_RUNS)
    if not runs:
        return g
    n = len(runs)
    g.one_round_share = round(sum(r.coder_rounds == 1 for r in runs) / n, 4)
    g.avg_coder_rounds = round(sum(r.coder_rounds for r in runs) / n, 2)
    g.failed_share = round(sum(r.failed for r in runs) / n, 4)
    for name, values in (("planner", [r.planner_cost for r in runs]), ("rework", [r.rework_cost for r in runs]), ("run", [r.run_cost for r in runs])):
        setattr(g, f"avg_{name}_cost_usd", round(sum(values) / n, 4))
        setattr(g, f"median_{name}_cost_usd", round(statistics.median(values), 4))
    g.median_run_ms = int(statistics.median(r.run_ms for r in runs))
    drifts = [r.drift for r in runs if r.drift is not None]
    g.drift_runs = len(drifts)
    if drifts:
        g.median_drift = round(statistics.median(drifts), 4)
        g.drift_over_share = round(sum(d > DRIFT_OVER for d in drifts) / len(drifts), 4)
    return g


def _groups(runs: Sequence[_Run]) -> list[DashPlannerGroup]:
    return [_group(k, label, [r for r in runs if r.group == k]) for k, label in GROUPS]


def compare(runs: Sequence[_Run]) -> DashPlannerComparison:
    out = DashPlannerComparison(own_excluded=sum(r.group == "own_setting" for r in runs))
    kept = [r for r in runs if r.group in ("boosted", "stays")]
    if not kept:
        return out
    out.groups = _groups(kept)
    for key, low, high in SIZES:
        part = [r for r in kept if r.code_files is not None and low <= r.code_files <= high]
        if part:
            out.sizes.append(DashPlannerSize(key=key, groups=_groups(part)))
    boosted, stays = out.groups
    if boosted.enough and stays.enough:
        p1, p2 = boosted.one_round_share or 0.0, stays.one_round_share or 0.0
        out.difference_points = round((p1 - p2) * 100, 1)
        out.difference = "more_than_chance" if more_than_chance(p1, boosted.runs, p2, stays.runs) else "could_be_chance"
        out.extra_plan_cost_usd = round((boosted.avg_planner_cost_usd or 0.0) - (stays.avg_planner_cost_usd or 0.0), 4)
        out.rework_saved_usd = round((stays.avg_rework_cost_usd or 0.0) - (boosted.avg_rework_cost_usd or 0.0), 4)
    return out


def planner_comparison(items: Sequence[tuple[RuntimePaths, str, int]]) -> DashPlannerComparison:
    """`items`: (paths, ticket, seq) per run."""
    if not items:
        return DashPlannerComparison()
    with ThreadPoolExecutor(max_workers=8) as pool:
        read = [r for r in pool.map(lambda i: _read(*i), items) if r is not None]
    return compare(read)
