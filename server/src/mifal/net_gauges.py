"""The gauges of the safety net (R29, R39): surface %, and reach % read from the coverage tools' JSON reports."""

from __future__ import annotations

from .schemas import Gauges, SurfaceItem

KEYS = ("surface", "reach", "mutation")


def surface_pct(items: list[SurfaceItem]) -> float | None:
    """Covered surfaces over all; a weak one (its scenario lets a mutant live) does not count. None = nothing to cover."""
    if not items:
        return None
    return round(100 * sum(1 for i in items if i.status == "covered") / len(items), 1)


def _excluded(file: str, line: int, excluded: dict[str, set[int]]) -> bool:
    return line in excluded.get(file, ())


def _pct(reached: dict[str, set[int]], total: dict[str, set[int]], excluded: dict[str, set[int]]) -> float | None:
    all_lines = sum(len({n for n in lines if not _excluded(f, n, excluded)}) for f, lines in total.items())
    if all_lines == 0:
        return None
    hit = sum(len({n for n in lines if not _excluded(f, n, excluded)} & reached.get(f, set())) for f, lines in total.items())
    return round(100 * hit / all_lines, 1)


def coverage_py_lines(report: dict) -> tuple[dict[str, set[int]], dict[str, set[int]]]:
    """(reached, all executable lines) per file from `coverage json`."""
    reached: dict[str, set[int]] = {}
    total: dict[str, set[int]] = {}
    for f, data in (report.get("files") or {}).items():
        ex = {int(n) for n in data.get("executed_lines", [])}
        miss = {int(n) for n in data.get("missing_lines", [])}
        reached[f], total[f] = ex, ex | miss
    return reached, total


def istanbul_lines(report: dict) -> tuple[dict[str, set[int]], dict[str, set[int]]]:
    """(reached, all statement lines) per file from istanbul's `coverage-final.json`."""
    reached: dict[str, set[int]] = {}
    total: dict[str, set[int]] = {}
    for f, data in report.items():
        if not isinstance(data, dict) or "statementMap" not in data:
            continue
        counts = data.get("s", {})
        reached[f], total[f] = set(), set()
        for sid, loc in data["statementMap"].items():
            line = int(loc["start"]["line"])
            total[f].add(line)
            if counts.get(sid, 0) > 0:
                reached[f].add(line)
    return reached, total


def reach_from_coverage_py(report: dict, excluded: dict[str, set[int]] | None = None) -> float | None:
    reached, total = coverage_py_lines(report)
    return _pct(reached, total, excluded or {})


def reach_from_istanbul(report: dict, excluded: dict[str, set[int]] | None = None) -> float | None:
    reached, total = istanbul_lines(report)
    return _pct(reached, total, excluded or {})


def reached_lines(language: str, report: dict) -> dict[str, set[int]]:
    """Lines the scenarios reach, per file (for the mutation sampler)."""
    if language == "python":
        return coverage_py_lines(report)[0]
    if language in ("typescript", "javascript"):
        return istanbul_lines(report)[0]
    return {}


def reach_pct(language: str, report: dict, excluded: dict[str, set[int]] | None = None) -> float | None:
    """The reach adapter of a language; None where there is none."""
    if language == "python":
        return reach_from_coverage_py(report, excluded)
    if language in ("typescript", "javascript"):
        return reach_from_istanbul(report, excluded)
    return None


def delta(prev: Gauges | None, cur: Gauges) -> Gauges:
    """Per-gauge change since the last round (None when either side is not available)."""
    out: dict[str, float | None] = {}
    for k in KEYS:
        a, b = getattr(prev, k, None) if prev else None, getattr(cur, k)
        out[k] = round(b - a, 1) if a is not None and b is not None else (b if prev is None and b is not None else None)
    return Gauges(**out)
