"""Effort comparison (issue #1308, docs/dashboard.md "Model tips"): hard tickets on high against hard tickets on medium
against easy ones. Counted by code from the `run.json` files; no model runs.

A run is put in its group by the effort that ran (issue #1326); a hard run at low effort, and every run where the
ticket's own model or effort was in force, are left out (older records: `model_changes` and the reason decide).

Older runs have no `tip_effort`: the Planner's tip and the effort the Coder ran at give the group, and a Coder with no
recorded effort counts as medium ("default effort")."""

from __future__ import annotations

import json
import math
import statistics
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .runtime.paths import RuntimePaths
from .runtime.states import is_failed_or_cancelled, is_succeeded_or_failed
from .schemas.dashboard_tips import DashEffortComparison, DashEffortGroup

MIN_RUNS = 20  # fewer runs in a group: "not enough runs yet"
HIGH = ("high", "xhigh", "max")
GROUPS = (("hard_high", "Hard, on high"), ("hard_medium", "Hard, on medium"), ("easy", "Easy"))


@dataclass(frozen=True)
class _Run:
    group: str | None  # None: left out (owner change)
    default_effort: bool
    coder_rounds: int
    coder_cost: float
    run_cost: float
    coder_ms: int
    run_ms: int
    failed: bool
    model: str | None = None  # the Coder's model id (#1349): 5.5 and 5.6 runs are compared apart
    at: str = ""


_MAX = 4096
_cache: dict[tuple[str, int, int], _Run | None] = {}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _is_hard_tip(tip: dict) -> bool:
    return tip.get("model") == "opus" or tip.get("effort") in HIGH


def parse_run(data: dict) -> _Run | None:
    """The numbers of one run.json; None for a run without a Coder tip or one that has not finished."""
    tip = data.get("coder_tip")
    if not isinstance(tip, dict) or not tip.get("model") or not (is_succeeded_or_failed(data.get("status")) or is_failed_or_cancelled(data.get("status"))):
        return None
    steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
    coder = [s for s in steps if s.get("role") == "coder"]
    record = data.get("tip_effort")
    default_effort = False
    group: str | None
    if isinstance(record, dict) and record.get("group") in ("high", "medium", "easy", "low"):
        group = {"high": "hard_high", "medium": "hard_medium", "easy": "easy", "low": None}[record["group"]]
        own = record.get("own_setting")
        if own is None:  # stored before #1326
            own = bool(data.get("model_changes")) or record.get("reason") == "the ticket's own setting wins"
        if own:
            group = None
    elif not _is_hard_tip(tip):
        group = "easy"
    else:
        ran = next(
            (s.get("effort") for s in sorted(coder, key=lambda s: (s.get("index") or 0, s.get("attempt") or 1), reverse=True)
             if s.get("effort")), None,
        )
        default_effort = ran is None
        group = "hard_high" if ran in HIGH else "hard_medium"
    if data.get("model_changes"):
        group = None
    num = lambda v: float(v) if isinstance(v, (int, float)) else 0.0  # noqa: E731
    return _Run(
        group=group, default_effort=default_effort,
        coder_rounds=sum(is_succeeded_or_failed(s.get("status")) for s in coder),
        coder_cost=sum(num(s.get("cost_usd")) for s in coder), run_cost=num(data.get("cost_usd")),
        coder_ms=int(sum(num(s.get("duration_ms")) for s in coder)), run_ms=int(num(data.get("duration_ms"))),
        failed=is_failed_or_cancelled(data.get("status")), model=_coder_model(coder), at=str(data.get("created_at") or ""),
    )


def _coder_model(coder: list[dict]) -> str | None:
    """The model of the run's last Coder step that recorded a real one (`<synthetic>` is not one)."""
    ordered = sorted(coder, key=lambda s: (s.get("index") or 0, s.get("attempt") or 1), reverse=True)
    return next((m for s in ordered if isinstance(m := s.get("model"), str) and m and not m.startswith("<")), None)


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
        run = parse_run(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    with _lock:
        if len(_cache) >= _MAX:
            _cache.clear()
        _cache[key] = run
    return run


def more_than_chance(p1: float, n1: int, p2: float, n2: int) -> bool:
    """The one-round shares differ by more than 2 x sqrt(p1(1-p1)/n1 + p2(1-p2)/n2)."""
    return abs(p1 - p2) > 2 * math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)


def _group(key: str, label: str, runs: list[_Run]) -> DashEffortGroup:
    g = DashEffortGroup(key=key, label=label, runs=len(runs), enough=len(runs) >= MIN_RUNS)
    if not runs:
        return g
    n = len(runs)
    g.default_effort_runs = sum(r.default_effort for r in runs)
    g.one_round_share = round(sum(r.coder_rounds == 1 for r in runs) / n, 4)
    g.avg_coder_rounds = round(sum(r.coder_rounds for r in runs) / n, 2)
    g.median_coder_cost_usd = round(statistics.median(r.coder_cost for r in runs), 4)
    g.median_run_cost_usd = round(statistics.median(r.run_cost for r in runs), 4)
    g.median_coder_ms = int(statistics.median(r.coder_ms for r in runs))
    g.median_run_ms = int(statistics.median(r.run_ms for r in runs))
    g.failed_share = round(sum(r.failed for r in runs) / n, 4)
    return g


def compare(runs: Sequence[_Run]) -> DashEffortComparison:
    """The comparison of parsed runs, one per Coder model id (#1349): the numbers are the latest run's model, and every
    other model has its own comparison in `other_models`. No groups at all when no run has a tip."""
    models = {r.model for r in runs}
    if len(models) <= 1:
        out = _compare_one(runs)
        out.model = next(iter(models), None)
        return out
    latest = max(runs, key=lambda r: r.at).model
    out = _compare_one([r for r in runs if r.model == latest])
    out.model = latest
    for m in sorted((m for m in models if m != latest), key=lambda m: m or ""):
        other = _compare_one([r for r in runs if r.model == m])
        other.model = m
        out.other_models.append(other)
    return out


def _compare_one(runs: Sequence[_Run]) -> DashEffortComparison:
    out = DashEffortComparison(owner_excluded=sum(r.group is None for r in runs))
    kept = [r for r in runs if r.group is not None]
    if not kept:
        return out
    by = {k: [r for r in kept if r.group == k] for k, _ in GROUPS}
    out.groups = [_group(k, label, by[k]) for k, label in GROUPS]
    hi, med = out.groups[0], out.groups[1]
    if hi.enough and med.enough:
        p1, p2 = hi.one_round_share or 0.0, med.one_round_share or 0.0
        out.difference_points = round((p1 - p2) * 100, 1)
        out.difference = "more_than_chance" if more_than_chance(p1, hi.runs, p2, med.runs) else "could_be_chance"
    return out


def effort_comparison(items: Sequence[tuple[RuntimePaths, str, int]]) -> DashEffortComparison:
    """`items`: (paths, ticket, seq) per run."""
    if not items:
        return DashEffortComparison()
    with ThreadPoolExecutor(max_workers=8) as pool:
        read = [r for r in pool.map(lambda i: _read(*i), items) if r is not None]
    return compare(read)
