"""Every third-party import under src/mifal must be a declared runtime dependency.

The `mifal` CLI is installed without the dev group (`uv tool install --editable ./server`),
so a runtime import of a dev-only package breaks every command (#599). Manual check:
`uv run --no-dev --isolated mifal version`.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
SRC = SERVER / "src" / "mifal"

# A pytest plugin: it runs inside the target repos' own pytest, not in the mifal install.
EXCLUDED = {
    Path("runtime/progress_plugin/mifal_progress.py"),
    Path("runtime/seed_plugin/mifal_seed.py"),
}


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def declared_dependencies(pyproject: Path) -> set[str]:
    data = tomllib.loads(pyproject.read_text())
    out = set()
    for spec in data["project"]["dependencies"]:
        m = re.match(r"\s*([A-Za-z0-9._-]+)", spec)
        assert m, spec
        out.add(_norm(m.group(1)))
    return out


def third_party_imports(src_root: Path, excluded: set[Path] = frozenset()) -> dict[str, Path]:
    """Top-level third-party module name -> first file importing it."""
    found: dict[str, Path] = {}
    for path in sorted(src_root.rglob("*.py")):
        if path.relative_to(src_root) in excluded:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top in sys.stdlib_module_names or top in ("mifal", "__future__"):
                    continue
                found.setdefault(top, path)
    return found


def undeclared_imports(
    src_root: Path, declared: set[str], excluded: set[Path] = frozenset()
) -> list[str]:
    dists = packages_distributions()
    problems = []
    for module, path in third_party_imports(src_root, excluded).items():
        owners = {_norm(d) for d in dists.get(module, [])}
        if not owners:
            problems.append(f"{module} (in {path}): no installed distribution; add it to [project] dependencies")
        elif not owners & declared:
            problems.append(
                f"{module} (in {path}): distribution {sorted(owners)} is not in [project] dependencies"
            )
    return problems


def test_runtime_imports_are_declared_dependencies():
    problems = undeclared_imports(SRC, declared_dependencies(SERVER / "pyproject.toml"), EXCLUDED)
    assert not problems, "runtime imports missing from [project] dependencies:\n" + "\n".join(problems)


def test_guard_catches_a_dev_only_import(tmp_path):
    (tmp_path / "mod.py").write_text("def f():\n    import pytest\n    return pytest\n")
    (tmp_path / "ok.py").write_text("import os\nfrom . import mod\nimport mifal\n")
    problems = undeclared_imports(tmp_path, {"fastapi"})
    assert len(problems) == 1 and problems[0].startswith("pytest ")
    assert undeclared_imports(tmp_path, {"pytest"}) == []
    assert undeclared_imports(tmp_path, set(), {Path("mod.py")}) == []
