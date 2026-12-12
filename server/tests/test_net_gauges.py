"""Gauges: surface %, reach adapters for coverage.py and istanbul, dead-code exclusion, delta (R29, R39)."""

from __future__ import annotations

from mifal import net_gauges
from mifal.schemas import Gauges, SurfaceItem

COVERAGE_PY = {"files": {"app/a.py": {"executed_lines": [1, 2, 3], "missing_lines": [4, 5]},
                         "app/b.py": {"executed_lines": [1], "missing_lines": [2, 3, 4, 5, 6]}}}
ISTANBUL = {"src/x.ts": {"statementMap": {"0": {"start": {"line": 1}}, "1": {"start": {"line": 2}}, "2": {"start": {"line": 3}}, "3": {"start": {"line": 4}}},
                         "s": {"0": 1, "1": 3, "2": 0, "3": 0}}}


def _item(i: int, status: str) -> SurfaceItem:
    return SurfaceItem(id=f"http_route:/{i}", kind="http_route", name=f"/{i}", status=status)  # type: ignore[arg-type]


def test_surface_counts_covered_only() -> None:
    assert net_gauges.surface_pct([_item(1, "covered"), _item(2, "weak"), _item(3, "missing"), _item(4, "covered")]) == 50.0
    assert net_gauges.surface_pct([]) is None


def test_reach_from_coverage_py_and_dead_code_exclusion() -> None:
    assert net_gauges.reach_from_coverage_py(COVERAGE_PY) == round(100 * 4 / 11, 1)
    # lines 4 and 5 of a.py and 2..6 of b.py are dead: 4 of 4 left are reached
    excluded = {"app/a.py": {4, 5}, "app/b.py": {2, 3, 4, 5, 6}}
    assert net_gauges.reach_from_coverage_py(COVERAGE_PY, excluded) == 100.0


def test_reach_from_istanbul() -> None:
    assert net_gauges.reach_from_istanbul(ISTANBUL) == 50.0
    assert net_gauges.reach_from_istanbul(ISTANBUL, {"src/x.ts": {3, 4}}) == 100.0
    assert net_gauges.reached_lines("typescript", ISTANBUL) == {"src/x.ts": {1, 2}}


def test_a_language_without_an_adapter_has_no_reach() -> None:
    assert net_gauges.reach_pct("go", COVERAGE_PY) is None
    assert net_gauges.reach_pct("python", COVERAGE_PY) is not None
    assert net_gauges.reach_from_coverage_py({"files": {}}) is None


def test_delta_is_the_change_per_gauge() -> None:
    prev = Gauges(surface=40, reach=None, mutation=10)
    cur = Gauges(surface=55.5, reach=30, mutation=None)
    d = net_gauges.delta(prev, cur)
    assert (d.surface, d.reach, d.mutation) == (15.5, None, None)
    assert net_gauges.delta(None, cur).surface == 55.5
