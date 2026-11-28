"""Picking the tests a PR can affect from the files it changed (path and import graph, no dependencies)."""

from __future__ import annotations

from pathlib import Path

from mifal.runtime.targeted_tests import ShellCommand, build_commands, is_test_file, select_tests


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def test_is_test_file():
    assert is_test_file("server/tests/test_a.py") and is_test_file("x/a_test.py")
    assert is_test_file("web/src/a.test.tsx") and is_test_file("web/src/b.spec.ts")
    assert not is_test_file("server/src/mifal/a.py") and not is_test_file("web/e2e/a.spec.ts")
    assert not is_test_file("README.md")


def python_repo(tmp_path: Path) -> Path:
    write(tmp_path, {
        "server/src/pkg/__init__.py": "",
        "server/src/pkg/core.py": "X = 1\n",
        "server/src/pkg/mid.py": "from pkg import core\n",
        "server/src/pkg/top.py": "from .mid import X\n",
        "server/src/pkg/lonely.py": "Y = 2\n",
        "server/tests/test_core.py": "import pkg.core\n",
        "server/tests/test_top.py": "from pkg.top import X\n",
        "server/tests/test_lonely_thing.py": "def test_x(): pass\n",
        "server/tests/test_lonely.py": "def test_y(): pass\n",
        "server/tests/test_other.py": "import json\n",
    })
    return tmp_path


def test_a_changed_module_selects_the_tests_that_import_it_directly_or_not(tmp_path):
    root = python_repo(tmp_path)
    assert select_tests(root, ["server/src/pkg/core.py"]) == ["server/tests/test_core.py", "server/tests/test_top.py"]
    assert select_tests(root, ["server/src/pkg/mid.py"]) == ["server/tests/test_top.py"]


def test_a_changed_test_is_selected_as_it_is_and_a_name_match_is_the_fallback(tmp_path):
    root = python_repo(tmp_path)
    assert select_tests(root, ["server/tests/test_other.py"]) == ["server/tests/test_other.py"]
    assert select_tests(root, ["server/src/pkg/lonely.py"]) == ["server/tests/test_lonely.py"]


def test_files_nothing_imports_select_nothing(tmp_path):
    root = python_repo(tmp_path)
    write(root, {"docs/readme.md": "x", "server/src/pkg/orphan.py": "Z = 3\n"})
    assert select_tests(root, ["docs/readme.md", "server/src/pkg/orphan.py", "gone.py"]) == []


def test_typescript_imports_relative_and_alias(tmp_path):
    write(tmp_path, {
        "web/src/lib/util.ts": "export const u = 1\n",
        "web/src/features/a/index.ts": "export { u } from '@/lib/util'\n",
        "web/src/features/a/a.test.ts": "import { u } from './index'\nimport { vi } from 'vitest'\n",
        "web/src/features/b/b.test.tsx": "import x from '../../lib/util'\n",
        "web/src/features/c/c.test.ts": "import y from '../c/missing'\n",
        "web/e2e/flow.spec.ts": "import { u } from '../src/lib/util'\n",
    })
    assert select_tests(tmp_path, ["web/src/lib/util.ts"]) == [
        "web/src/features/a/a.test.ts", "web/src/features/b/b.test.tsx"]  # not the e2e spec, not c


def test_build_commands_narrows_each_part_of_the_command(tmp_path):
    tests = ["server/tests/test_a.py", "web/src/a.test.ts"]
    both = "(cd server && env -u X uv run pytest -q) && (cd web && npm test)"
    assert build_commands(both, tests) == [
        ShellCommand("server", "env -u X uv run pytest -q tests/test_a.py"),
        ShellCommand("web", "npm test -- src/a.test.ts"),
    ]
    assert build_commands("cd server && pytest -q", tests) == [ShellCommand("server", "pytest -q tests/test_a.py")]
    assert build_commands("pytest", ["tests/test_a.py", "my tests/test b.py"]) == [
        ShellCommand("", "pytest tests/test_a.py 'my tests/test b.py'")]
    assert build_commands("npx vitest run", ["src/a.test.ts"]) == [ShellCommand("", "npx vitest run src/a.test.ts")]


def test_build_commands_skips_what_it_cannot_narrow():
    assert build_commands("make test", ["tests/test_a.py"]) == []  # unknown runner
    assert build_commands("(cd server && pytest -q)", ["web/src/a.test.ts"]) == []  # no test under that directory
    assert build_commands("pytest -q", []) == []


def test_quarantined_tests_are_deselected_and_listed():
    cmds = build_commands("cd server && uv run pytest -q", ["server/tests/test_a.py", "server/tests/test_b.py"],
                          ["tests/test_a.py::test_racy", "tests/test_zzz.py::test_other", "src/a.test.ts > web"])
    assert [c.command for c in cmds] == ["uv run pytest -q tests/test_a.py tests/test_b.py --deselect tests/test_a.py::test_racy"]
    from mifal.runtime.targeted_tests import quarantined_in

    assert quarantined_in(["tests/test_a.py::test_racy", "tests/test_zzz.py::t"], ["server/tests/test_a.py"]) == [
        "tests/test_a.py::test_racy"]
