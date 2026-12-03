"""No literal set of run statuses outside `runtime/states.py`: ask `states` instead (docs/states.md)."""

from __future__ import annotations

import ast
from pathlib import Path

from mifal.runtime import states

SRC = Path(__file__).resolve().parents[1] / "src" / "mifal"
STATUSES = set(states.RUN_STATUSES)


def _literal_sets(tree: ast.AST) -> list[tuple[int, list[str]]]:
    """Tuples, lists and sets with two or more string constants that are all run statuses (not a `Literal[...]`)."""
    skip = {id(n.slice) for n in ast.walk(tree) if isinstance(n, ast.Subscript)}
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Tuple, ast.List, ast.Set)) or id(node) in skip:
            continue
        names = [e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        if len(names) >= 2 and set(names) <= STATUSES:
            found.append((node.lineno, names))
    return found


def test_no_literal_set_of_run_statuses_outside_states() -> None:
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        if path == SRC / "runtime" / "states.py":
            continue
        for line, names in _literal_sets(ast.parse(path.read_text(), filename=str(path))):
            offenders.append(f"{path.relative_to(SRC)}:{line} {names}")
    assert not offenders, "use a question from mifal.runtime.states instead of a literal set:\n" + "\n".join(offenders)


def test_the_guard_sees_a_literal_set() -> None:
    assert _literal_sets(ast.parse('x = s in ("failed", "cancelled")\ny = ("failed", "ok")')) == [(1, ["failed", "cancelled"])]
    assert _literal_sets(ast.parse('from typing import Literal\nR = Literal["failed", "cancelled"]')) == []
