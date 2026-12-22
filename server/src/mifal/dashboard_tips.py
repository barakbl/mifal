"""Model tips report (issue #827, docs/dashboard.md): one row per run with a Coder tip, grouped by tip against what ran.

Built from the step records of `run.json` (the run index has no model column)."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .runtime.coder_tip import family, real_model
from .runtime.paths import RuntimePaths
from .runtime.states import is_succeeded_or_failed
from .schemas.dashboard_tips import DashTipGroup, DashTipRun

log = logging.getLogger(__name__)

GROUPS = (
    ("owner_chose", "owner chose"),
    ("tip_opus_ran_sonnet", "tip opus, ran sonnet"),
    ("tip_sonnet_ran_sonnet", "tip sonnet, ran sonnet"),
    ("matched", "tip matched"),
    ("other", "other"),
)


def _fmt(model: str | None, effort: str | None) -> str | None:
    parts = [p for p in (family(model), effort) if p]
    return " · ".join(parts) or None


def _step_model(step: dict) -> str | None:
    """The model a stored step ran: `<synthetic>` is Claude Code's own message, so the started model stands in (else none)."""
    return real_model(step.get("model")) or real_model(step.get("model_started"))


_TIP_CACHE_MAX = 4096
_tip_cache: dict[tuple[str, int, int], tuple[DashTipRun, str | None] | None] = {}
_tip_cache_lock = threading.Lock()


def clear_tip_cache() -> None:
    with _tip_cache_lock:
        _tip_cache.clear()


def read_tip_run(paths: RuntimePaths, repo: str, repo_name: str, ticket: str, seq: int, pr_merged: bool) -> tuple[DashTipRun, str | None] | None:
    """(row, ran model family) of a run with a tip or an owner change; None without either or with an unreadable run.json.

    Parsed rows are cached by (path, mtime_ns, size): an unchanged run.json is not opened again (issue #894)."""
    path = paths.run_json(ticket, seq)
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _tip_cache_lock:
        hit = key in _tip_cache
        cached = _tip_cache.get(key)
    if not hit:
        cached = _parse_tip_run(path)
        with _tip_cache_lock:
            if len(_tip_cache) >= _TIP_CACHE_MAX:
                _tip_cache.clear()
            _tip_cache[key] = cached
    if cached is None:
        return None
    row, ran = cached
    update: dict = {"repo": repo, "repo_name": repo_name, "ticket": ticket, "seq": seq}
    if pr_merged:
        update["outcome"] = "merged"
    return row.model_copy(update=update), ran


def _parse_tip_run(path: Path) -> tuple[DashTipRun, str | None] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tip = data.get("coder_tip")
    tip = tip if isinstance(tip, dict) and tip.get("model") else {}
    changes = [c for c in data.get("model_changes") or [] if isinstance(c, dict)]  # issue #832: the owner's changes
    if not tip and not changes:
        return None
    steps = [s for s in data.get("steps") or [] if isinstance(s, dict)]
    coder = [s for s in steps if s.get("role") == "coder"]
    ran_step = next(
        (s for s in sorted(coder, key=lambda s: (s.get("index") or 0, s.get("attempt") or 1), reverse=True)
         if _step_model(s) or s.get("effort")), None,
    )
    rounds = {(s.get("node_id"), s.get("attempt")) for s in steps if s.get("role") == "reviewer" and s.get("verdict")}
    pr = data.get("pr") or {}
    status = str(data.get("status") or "")
    title = (data.get("ticket_title") or data.get("title") or None)
    row = DashTipRun(
        repo="", repo_name="", ticket="", seq=0, title=title if isinstance(title, str) else None,
        tip=_fmt(tip.get("model"), tip.get("effort")) or "", why=str(tip.get("why") or ""),
        ran=_fmt(_step_model(ran_step), ran_step.get("effort")) if ran_step else None,
        coder_rounds=sum(is_succeeded_or_failed(s.get("status")) for s in coder),
        ci_failures=sum(s.get("check_kind") == "ci" and s.get("status") == "failed" for s in steps),
        review_rounds=len(rounds), cost_usd=round(float(data.get("cost_usd") or 0.0), 6),
        outcome="merged" if pr.get("state") == "merged" else status,
    )
    if changes:
        last = changes[-1]
        to = last.get("to") if isinstance(last.get("to"), dict) else {}
        row.owner_change = _fmt(to.get("model"), to.get("effort")) or "Default"
        row.followed_tip = last.get("followed_tip") if isinstance(last.get("followed_tip"), bool) else None
    return row, family(_step_model(ran_step)) if ran_step else None


def _group_key(tip: str, ran: str | None, owner_change: str | None = None) -> str:
    if owner_change is not None:  # the owner picked the model: the Planner's tip does not explain what ran
        return "owner_chose"
    t = tip.split(" · ")[0]
    if ran is None:
        return "other"
    if t == "opus" and ran == "sonnet":
        return "tip_opus_ran_sonnet"
    if t == "sonnet" and ran == "sonnet":
        return "tip_sonnet_ran_sonnet"
    return "matched" if t == ran else "other"


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def model_tip_groups(items: Sequence[tuple[RuntimePaths, str, str, str, int, bool]]) -> list[DashTipGroup]:
    """`items`: (paths, repo id, repo name, ticket, seq, pr merged) per run. Empty when no run has a tip."""
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        read = [r for r in pool.map(lambda i: read_tip_run(*i), items) if r]
    groups = {k: DashTipGroup(key=k, label=label) for k, label in GROUPS}
    for row, ran in read:
        groups[_group_key(row.tip, ran, row.owner_change)].runs.append(row)
    out: list[DashTipGroup] = []
    for g in groups.values():
        if not g.runs:
            continue
        g.count = len(g.runs)
        g.avg_coder_rounds = _avg([r.coder_rounds for r in g.runs])
        g.avg_ci_failures = _avg([r.ci_failures for r in g.runs])
        g.avg_review_rounds = _avg([r.review_rounds for r in g.runs])
        g.avg_cost_usd = _avg([r.cost_usd for r in g.runs])
        out.append(g)
    return out
