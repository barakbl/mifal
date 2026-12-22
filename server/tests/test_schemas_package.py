"""Guard for the `mifal.schemas` package: one module per feature, `__init__` only re-exports."""
# mifal: guard

import ast
import importlib
import pkgutil
import subprocess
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


def test_init_holds_one_whole_import_per_name() -> None:
    """A list that every ticket extends on the same lines was in 22 of the 59 tickets that hit a merge conflict in December
    2026. `merge=union` (.gitattributes) keeps both sides' lines, which is only right when each line stands on its own."""
    _one_import_per_line((PKG_DIR / "__init__.py").read_text())


def _one_import_per_line(text: str) -> None:
    for i, node in enumerate(ast.parse(text).body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # module docstring
        assert isinstance(node, ast.ImportFrom), f"__init__.py may only hold imports, found {type(node).__name__} at line {node.lineno}"
        assert node.level == 1 and node.module, "use `from .module import X as X`"
        assert len(node.names) == 1 and node.names[0].asname == node.names[0].name and node.lineno == node.end_lineno, (
            f"line {node.lineno}: one line per name, `from .{node.module} import X as X`")


def _exported() -> list[str]:
    tree = ast.parse((PKG_DIR / "__init__.py").read_text())
    return [node.names[0].name for node in tree.body if isinstance(node, ast.ImportFrom)]


def test_two_tickets_that_add_names_at_the_same_place_merge_by_themselves(tmp_path: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", *args], cwd=tmp_path, check=True,
                              capture_output=True, text=True).stdout

    target = tmp_path / "server/src/mifal/schemas/__init__.py"
    target.parent.mkdir(parents=True)
    base = (PKG_DIR / "__init__.py").read_text()
    target.write_text(base)
    (tmp_path / ".gitattributes").write_text((PKG_DIR.parents[3] / ".gitattributes").read_text())
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-qm", "base")
    added = {"one": ["from .one import One as One", "from .one import OneList as OneList"], "two": ["from .two import Two as Two"]}
    for branch, lines in added.items():
        git("checkout", "-q", "-b", branch, "main")
        target.write_text(base + "\n".join(lines) + "\n")
        git("commit", "-qam", branch)
    assert git("merge-tree", "--write-tree", "--name-only", "one", "two").strip().count("\n") == 0  # what mifal asks first
    git("rebase", "-q", "one")
    assert target.read_text() == base + "\n".join(added["one"] + added["two"]) + "\n"


def test_every_public_name_of_every_module_is_exported() -> None:
    names = _exported()
    exported = set(names)
    assert len(names) == len(exported), "a name is exported twice"
    missing: list[str] = []
    for mod in _submodules():
        tree = ast.parse((PKG_DIR / f"{mod}.py").read_text())
        for name in sorted(_public_defs(tree)):
            if name not in exported:
                missing.append(f"{mod}.{name}")
            else:
                assert getattr(schemas, name) is getattr(importlib.import_module(f"mifal.schemas.{mod}"), name)
    assert not missing, f"not exported from mifal.schemas: {missing}"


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
