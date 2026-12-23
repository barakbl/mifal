"""Model comparison (issue #1350, docs/dashboard.md "Model tips"): tickets whose Planner tip says Opus, those the
"Use the Planner's model tip" setting ran on Opus against those that stayed on Sonnet (Compare). Counted by code from
the `tip_model` record of the `run.json` files; no model runs. A run with no record (the setting was off) and a run
where the ticket's own model or effort was in force are left out: only the tip's choice is compared."""

from __future__ import annotations

import json
import statistics
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .runtime.paths import RuntimePaths
from .runtime.states import is_failed_or_cancelled, is_succeeded_or_failed
from .schemas.dashboard_tips import DashModelComparison, DashModelGroup

MIN_RUNS = 10  # fewer runs in a group: "too few runs to tell"
GROUPS = (("opus", "Opus by the tip"), ("sonnet", "Stays on Sonnet"))


@dataclass(frozen=True)
class _Run:
    group: str | None  # None: left out (own choice on the ticket)
    coder_rounds: int
    coder_cost: float
    run_cost: float
    run_ms: int


_MAX = 4096
_cache: dict[tuple[str, int, int], _Run | None] = {}
_lock = threading.Lock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def parse_run(data: dict) -> _Run | None:
    """The numbers of one finished run that has a `tip_model` record of a ticket the tip called hard; None otherwise."""
    record = data.get("tip_model")
    status = data.get("status")
    if not isinstance(record, dict) or not (is_succeeded_or_failed(status) or is_failed_or_cancelled(status)):
        return None
    if not record.get("hard") or record.get("group") not in ("opus", "sonnet"):
        return None
    group = record["group"]
    if record.get("own_setting") or data.get("model_changes"):
        group = None
    coder = [s for s in data.get("steps") or [] if isinstance(s, dict) and s.get("role") == "coder"]
    num = lambda v: float(v) if isinstance(v, (int, float)) else 0.0  # noqa: E731
    return _Run(
        group=group, coder_rounds=sum(is_succeeded_or_failed(s.get("status")) for s in coder),
        coder_cost=sum(num(s.get("cost_usd")) for s in coder), run_cost=num(data.get("cost_usd")),
        run_ms=int(num(data.get("duration_ms"))),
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
        run = parse_run(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    with _lock:
        if len(_cache) >= _MAX:
            _cache.clear()
        _cache[key] = run
    return run


def _group(key: str, label: str, runs: list[_Run]) -> DashModelGroup:
    g = DashModelGroup(key=key, label=label, runs=len(runs), enough=len(runs) >= MIN_RUNS)
    if not runs:
        return g
    n = len(runs)
    g.one_round_share = round(sum(r.coder_rounds == 1 for r in runs) / n, 4)
    g.avg_coder_rounds = round(sum(r.coder_rounds for r in runs) / n, 2)
    g.median_coder_cost_usd = round(statistics.median(r.coder_cost for r in runs), 4)
    g.median_run_cost_usd = round(statistics.median(r.run_cost for r in runs), 4)
    g.median_run_ms = int(statistics.median(r.run_ms for r in runs))
    return g


def compare(runs: Sequence[_Run]) -> DashModelComparison:
    out = DashModelComparison(owner_excluded=sum(r.group is None for r in runs))
    kept = [r for r in runs if r.group is not None]
    if not kept:
        return out
    out.groups = [_group(k, label, [r for r in kept if r.group == k]) for k, label in GROUPS]
    out.enough = all(g.enough for g in out.groups)
    return out


def model_comparison(items: Sequence[tuple[RuntimePaths, str, int]]) -> DashModelComparison:
    """`items`: (paths, ticket, seq) per run."""
    if not items:
        return DashModelComparison()
    with ThreadPoolExecutor(max_workers=8) as pool:
        read = [r for r in pool.map(lambda i: _read(*i), items) if r is not None]
    return compare(read)
