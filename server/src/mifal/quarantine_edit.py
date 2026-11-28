"""Add `@pytest.mark.quarantine` to one test in a Python source file (docs/flaky-tests.md). Pure text work."""

from __future__ import annotations

import ast
import re

MARKER = "@pytest.mark.quarantine"


def split_id(test_id: str) -> tuple[str, list[str], str]:
    """`tests/test_a.py::TestK::test_m[p-1]` -> (`tests/test_a.py`, [`TestK`], `test_m`)."""
    parts = test_id.split("::")
    if len(parts) < 2:
        raise ValueError(f"not a pytest node id: {test_id!r}")
    name = re.sub(r"\[.*\]$", "", parts[-1])
    return parts[0], parts[1:-1], name


def _find(tree: ast.Module, classes: list[str], name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    body: list[ast.stmt] = tree.body
    for cls in classes:
        node = next((n for n in body if isinstance(n, ast.ClassDef) and n.name == cls), None)
        if node is None:
            return None
        body = node.body
    return next((n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)


def _has_marker(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any("pytest.mark.quarantine" in ast.unparse(d) for d in fn.decorator_list)


def add_marker(source: str, test_id: str) -> str | None:
    """The source with the marker on the test, `import pytest` added when the module lacks it. None when the test is not
    in the source or already carries the marker. The marker goes on the line right above the `def`, so the decorators
    that were already there stay as they are."""
    _, classes, name = split_id(test_id)
    tree = ast.parse(source)
    fn = _find(tree, classes, name)
    if fn is None or _has_marker(fn):
        return None
    lines = source.splitlines(keepends=True)
    at = fn.lineno - 1  # a `def` line (decorators are lines above it)
    indent = re.match(r"\s*", lines[at]).group(0)  # type: ignore[union-attr]
    lines.insert(at, f"{indent}{MARKER}\n")
    out = "".join(lines)
    if not _imports_pytest(tree):
        out = _add_import(out)
    return out


def _imports_pytest(tree: ast.Module) -> bool:
    for n in tree.body:
        if isinstance(n, ast.Import) and any(a.name == "pytest" and a.asname is None for a in n.names):
            return True
    return False


def _add_import(source: str) -> str:
    """`import pytest` after the module docstring and the `from __future__` lines."""
    tree = ast.parse(source)
    last = 0
    for i, n in enumerate(tree.body):
        is_doc = i == 0 and isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant)
        is_future = isinstance(n, ast.ImportFrom) and n.module == "__future__"
        if is_doc or is_future:
            last = n.end_lineno or last
        else:
            break
    lines = source.splitlines(keepends=True)
    insert = [] if last == 0 else ["\n"]
    lines[last:last] = [*insert, "import pytest\n", *([] if last else ["\n"])]
    return "".join(lines)
