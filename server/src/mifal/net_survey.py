"""The survey of a repo: what a net would cover (R4 to R7, R35)."""

from __future__ import annotations

from pathlib import Path

from .net_harness import has_fake_mode, outside_services, plan_harness
from .net_surface import counts_by_kind, gauges_of, languages_of, scan_surfaces, source_files
from .schemas import NetConfig, Survey

MIN_BUDGET, MAX_BUDGET = 10.0, 200.0


def propose_budget(n_surfaces: int, default: float) -> float:
    """A figure from the surface size: half a dollar a surface, within $10 to $200; the configured default when
    the survey found nothing."""
    if n_surfaces <= 0:
        return default
    return float(max(MIN_BUDGET, min(MAX_BUDGET, round(0.5 * n_surfaces))))


def run_survey(root: Path, cfg: NetConfig, paths: list[str] | None = None) -> Survey:
    """A `ready` survey, or a `failed` one (`reason` set) when the repo has no source to survey."""
    files = source_files(root)
    if not files:
        return Survey(reason="No source files found: there is nothing to survey.", targets=cfg.targets)
    surfaces = scan_surfaces(root, files, cfg.folder, paths or None)
    if not surfaces:
        return Survey(reason="No surfaces found in the scanned paths.", targets=cfg.targets)
    langs = languages_of(files)
    fake = has_fake_mode(root, files)
    return Survey(
        summary=f"{len(files)} source files in {', '.join(langs[:3])}; {len(surfaces)} surfaces.",
        languages=[gauges_of(lang) for lang in langs],
        surfaces=surfaces, counts=counts_by_kind(surfaces),
        outside_services=outside_services(surfaces, fake),
        harness=plan_harness(root, cfg),
        targets=cfg.targets, plateau_rounds=cfg.plateau_rounds,
        budget_usd=propose_budget(len(surfaces), cfg.budget_usd),
        allowed_differences=list(cfg.allowed_differences),
    )
