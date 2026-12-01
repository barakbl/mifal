"""Guard for the `mifal.schemas` package: one module per feature, `__init__` only re-exports."""

import ast
import importlib
import pkgutil
from pathlib import Path

import mifal.schemas as schemas

PKG_DIR = Path(schemas.__file__).parent
MAX_LINES = 650


def _submodules() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules([str(PKG_DIR)]))


def _public_defs(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return {n for n in names if not n.startswith("_")}


def test_init_holds_only_imports_and_all() -> None:
    tree = ast.parse((PKG_DIR / "__init__.py").read_text())
    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # module docstring
        if isinstance(node, ast.ImportFrom):
            assert node.level == 1 and node.module, "use `from .module import ...`"
            continue
        is_all = (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "__all__"
        )
        assert is_all, f"__init__.py may only hold imports and __all__, found {type(node).__name__} at line {node.lineno}"


def test_every_public_name_of_every_module_is_exported() -> None:
    exported = set(schemas.__all__)
    assert len(schemas.__all__) == len(exported), "duplicate entries in __all__"
    missing: list[str] = []
    for mod in _submodules():
        tree = ast.parse((PKG_DIR / f"{mod}.py").read_text())
        for name in sorted(_public_defs(tree)):
            if name not in exported:
                missing.append(f"{mod}.{name}")
            else:
                assert getattr(schemas, name) is getattr(importlib.import_module(f"mifal.schemas.{mod}"), name)
    assert not missing, f"not exported from mifal.schemas: {missing}"
    for name in schemas.__all__:
        assert hasattr(schemas, name), name


def test_names_are_defined_once() -> None:
    seen: dict[str, str] = {}
    for mod in _submodules():
        for name in _public_defs(ast.parse((PKG_DIR / f"{mod}.py").read_text())):
            assert name not in seen, f"{name} defined in both {seen[name]} and {mod}"
            seen[name] = mod


def test_modules_are_small_and_do_not_import_the_package_root() -> None:
    for mod in _submodules():
        path = PKG_DIR / f"{mod}.py"
        assert len(path.read_text().splitlines()) <= MAX_LINES, f"{mod}.py is over {MAX_LINES} lines"
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                assert all(a.name != "mifal.schemas" for a in node.names), f"{mod} imports mifal.schemas"
            elif isinstance(node, ast.ImportFrom):
                absolute_root = node.level == 0 and node.module == "mifal.schemas"
                relative_root = node.level == 2 and node.module is None  # `from .. import x` (mifal)
                package_root = node.level == 1 and node.module is None  # `from . import x`
                assert not (absolute_root or package_root), f"{mod} imports the package root"
                assert not (relative_root and any(a.name == "schemas" for a in node.names)), mod
