"""Mutation sampler (R44): candidates only on reached lines, three kinds, seeded sample, score, source untouched."""

from __future__ import annotations

from mifal import net_mutate
from mifal.schemas import Mutant

SRC = """import os

def f(a, b):
    if a == b:
        log(a)
    x = 3
    return x
"""


def test_candidates_cover_the_three_kinds_on_reached_lines_only() -> None:
    cands = net_mutate.candidates(SRC, {4, 5, 6}, "a.py")
    assert {(m.line, m.kind) for m in cands} == {(4, "flip_condition"), (5, "drop_call"), (6, "change_constant")}
    flip = next(m for m in cands if m.kind == "flip_condition")
    assert flip.after.strip() == "if a != b:"
    assert next(m for m in cands if m.kind == "change_constant").after.strip() == "x = 4"
    assert net_mutate.candidates(SRC, set(), "a.py") == []
    assert all(m.line != 1 for m in net_mutate.candidates(SRC, {1, 3}, "a.py"))  # an import and a def are not mutated


def test_apply_returns_a_new_string_and_leaves_the_source() -> None:
    m = net_mutate.candidates(SRC, {6}, "a.py")[0]
    out = net_mutate.apply(SRC, m)
    assert "x = 4" in out and "x = 3" in SRC


def test_sample_is_seeded_and_bounded() -> None:
    cands = [Mutant(file="a.py", line=i, kind="change_constant") for i in range(1, 200)]
    a, b = net_mutate.sample(cands, 50, seed=7), net_mutate.sample(cands, 50, seed=7)
    assert len(a) == 50 and [m.line for m in a] == [m.line for m in b]
    assert [m.line for m in a] != [m.line for m in net_mutate.sample(cands, 50, seed=8)]
    assert len(net_mutate.sample(cands[:5], 50)) == 5


def test_score_is_killed_over_judged() -> None:
    ms = [Mutant(file="a", line=1, kind="drop_call", killed=True), Mutant(file="a", line=2, kind="drop_call", killed=False),
          Mutant(file="a", line=3, kind="drop_call", killed=True), Mutant(file="a", line=4, kind="drop_call")]
    assert net_mutate.score(ms) == 66.7
    assert net_mutate.score([]) is None
