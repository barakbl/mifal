"""Picking the tests a PR can affect from the files it changed (path and import graph, no dependencies)."""

from __future__ import annotations

from pathlib import Path

from mifal.runtime.targeted_tests import (
    ShellCommand, build_commands, is_test_file, select_after_rebase, select_near_change, select_tests,
)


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
        ShellCommand("server", 'env -u X uv run pytest -q tests/test_a.py -m "not perf"'),
        ShellCommand("web", "npm test -- src/a.test.ts"),
    ]
    assert build_commands("cd server && pytest -q", tests) == [ShellCommand("server", 'pytest -q tests/test_a.py -m "not perf"')]
    assert build_commands("pytest", ["tests/test_a.py", "my tests/test b.py"]) == [
        ShellCommand("", "pytest tests/test_a.py 'my tests/test b.py' -m \"not perf\"")]
    assert build_commands("npx vitest run", ["src/a.test.ts"]) == [ShellCommand("", "npx vitest run src/a.test.ts")]


def test_perf_tests_are_deselected_and_merged_into_the_commands_own_marker_filter():
    assert build_commands("pytest -q", ["tests/a.py"])[0].command.endswith(' -m "not perf"')
    assert build_commands("pytest -q -m 'not slow'", ["tests/a.py"])[0].command == (
        "pytest -q -m '(not slow) and not perf' tests/a.py")
    assert build_commands('pytest -q -m "not quarantine" -n auto', ["tests/a.py"])[0].command == (
        "pytest -q -m '(not quarantine) and not perf' -n auto tests/a.py")
    assert build_commands("pytest -q -m slow", ["tests/a.py"])[0].command == "pytest -q -m '(slow) and not perf' tests/a.py"
    # python's own `-m pytest` is not a marker expression
    assert build_commands("python -m pytest -q", ["tests/a.py"])[0].command == 'python -m pytest -q tests/a.py -m "not perf"'
    assert build_commands("uv run python -m pytest -m slow", ["tests/a.py"])[0].command == (
        "uv run python -m pytest -m '(slow) and not perf' tests/a.py")
    assert build_commands('pytest -q -m "not quarantine and not perf"', ["tests/a.py"])[0].command == (
        'pytest -q -m "not quarantine and not perf" tests/a.py')


def test_build_commands_skips_what_it_cannot_narrow():
    assert build_commands("make test", ["tests/test_a.py"]) == []  # unknown runner
    assert build_commands("(cd server && pytest -q)", ["web/src/a.test.ts"]) == []  # no test under that directory
    assert build_commands("pytest -q", []) == []


def test_quarantined_tests_are_deselected_and_listed():
    cmds = build_commands("cd server && uv run pytest -q", ["server/tests/test_a.py", "server/tests/test_b.py"],
                          ["tests/test_a.py::test_racy", "tests/test_zzz.py::test_other", "src/a.test.ts > web"])
    assert [c.command for c in cmds] == ["uv run pytest -q tests/test_a.py tests/test_b.py --deselect tests/test_a.py::test_racy -m \"not perf\""]
    from mifal.runtime.targeted_tests import quarantined_in

    assert quarantined_in(["tests/test_a.py::test_racy", "tests/test_zzz.py::t"], ["server/tests/test_a.py"]) == [
        "tests/test_a.py::test_racy"]


def hub_repo(tmp_path: Path) -> Path:
    files = {"src/hub.py": "H = 1\n"}
    for n in "abcde":
        files[f"src/{n}.py"] = "import hub\n"
        files[f"tests/test_{n}.py"] = f"import {n}\nimport hub\n"
    write(tmp_path, files)
    return tmp_path


def test_after_a_rebase_a_conflicted_leaf_selects_only_its_tests_not_the_suite(tmp_path):
    root = hub_repo(tmp_path)
    sel = select_after_rebase(root, ["src/a.py"], [], ["src/a.py"])
    assert sel.tests == ["tests/test_a.py"] and sel.mapped == ["tests/test_a.py"] and not sel.limited
    assert len(select_tests(root, ["src/hub.py"])) == 5  # the transitive selection is unchanged


def test_after_a_rebase_tests_from_the_pr_and_the_base_are_selected(tmp_path):
    root = hub_repo(tmp_path)
    sel = select_after_rebase(root, ["tests/test_a.py", "src/b.py", "README.md"], ["tests/test_c.py", "tests/gone.py"], [])
    assert sel.own == ["tests/test_a.py"] and sel.base == ["tests/test_c.py"] and sel.mapped == []
    assert sel.tests == ["tests/test_a.py", "tests/test_c.py"]


def test_after_a_rebase_a_file_both_sides_changed_maps_like_a_conflicted_one(tmp_path):
    root = hub_repo(tmp_path)
    sel = select_after_rebase(root, ["src/d.py"], ["src/d.py"], [])
    assert sel.tests == ["tests/test_d.py"]


def test_a_conflicted_file_maps_one_level_only(tmp_path):
    write(tmp_path, {
        "src/x.py": "X = 1\n", "src/y.py": "import x\n",
        "tests/test_x.py": "def test_a(): pass\n", "tests/test_uses_x.py": "import x\n",
        "tests/test_via_y.py": "import y\n",
    })
    sel = select_after_rebase(tmp_path, [], [], ["src/x.py"])
    assert sel.tests == ["tests/test_uses_x.py", "tests/test_x.py"]


def test_after_a_rebase_the_web_side_maps_by_name_and_direct_import(tmp_path):
    write(tmp_path, {
        "web/src/lib/foo.ts": "export const f = 1\n",
        "web/src/lib/foo.test.ts": "test('a', () => {})\n",
        "web/src/ui/bar.test.tsx": "import { f } from '@/lib/foo'\n",
        "web/src/ui/baz.test.tsx": "import { f } from '../lib/foo'\n",
        "web/src/ui/other.test.tsx": "import x from './nothing'\n",
    })
    sel = select_after_rebase(tmp_path, [], [], ["web/src/lib/foo.ts"])
    assert sel.tests == ["web/src/lib/foo.test.ts", "web/src/ui/bar.test.tsx", "web/src/ui/baz.test.tsx"]


def test_the_limit_keeps_rules_one_and_two_and_fills_rule_three_in_name_order(tmp_path):
    files = {"src/s.py": "S = 1\n"}
    for i in range(33):
        files[f"tests/test_m{i:02}.py"] = "import s\n"
    for i in range(30):
        files[f"tests/test_r{i:02}.py"] = "pass\n"
    write(tmp_path, files)
    changed = [f"tests/test_r{i:02}.py" for i in range(30)]
    sel = select_after_rebase(tmp_path, changed[:5], changed[5:10], ["src/s.py"])
    assert len(sel.own) == 5 and len(sel.base) == 5 and len(sel.mapped) == 33
    assert sel.total_mapped == 43 and sel.limited and len(sel.tests) == 20
    assert "tests/test_m09.py" in sel.tests and "tests/test_m10.py" not in sel.tests


def test_the_limit_never_cuts_rules_one_and_two(tmp_path):
    names = [f"tests/test_r{i:02}.py" for i in range(45)]
    write(tmp_path, {**{n: "pass\n" for n in names}, "src/s.py": "S = 1\n", "tests/test_s.py": "pass\n"})
    sel = select_after_rebase(tmp_path, names, [], ["src/s.py"])
    assert sel.tests == names and sel.limited and sel.total_mapped == 46


def test_nothing_changed_or_mapped_selects_nothing(tmp_path):
    root = hub_repo(tmp_path)
    sel = select_after_rebase(root, ["README.md"], [], ["README.md"])
    assert sel.tests == [] and not sel.limited and sel.total_mapped == 0


def test_node_commands_rerun_exact_pytest_ids_and_fall_back_to_the_whole_check():
    from mifal.runtime.targeted_tests import build_node_commands, join_commands

    cmds = build_node_commands("uv run pytest -q", ["tests/a.py::t1", "tests/b.py::C::t2"])
    assert [c.command for c in cmds] == ["uv run pytest -q tests/a.py::t1 tests/b.py::C::t2"]
    assert join_commands(cmds) == cmds[0].command
    two = "(cd server && uv run pytest -q) && (cd web && npm test)"
    assert join_commands(build_node_commands(two, ["server/tests/a.py::t1"])) == "(cd server && uv run pytest -q tests/a.py::t1)"
    assert join_commands(build_node_commands("cd server && pytest", ["tests/a.py::t1"])) == "(cd server && pytest tests/a.py::t1)"
    assert build_node_commands("npm test", ["tests/a.py::t1"]) == []  # not a pytest command
    assert build_node_commands("uv run pytest", ["web/a.test.ts > case"]) == []  # a non-pytest id
    assert build_node_commands("uv run pytest", ["--bad::x"]) == []
    assert build_node_commands("(cd server && pytest) && (cd lib && pytest)", ["other/a.py::t"]) == []


def scan_repo(tmp_path: Path) -> Path:
    write(tmp_path, {
        "web/src/lib/scan.test.ts": "import { readdirSync } from 'fs'\nreaddirSync('src')\n",
        "web/src/lib/read.test.ts": "import { readFileSync } from 'fs'\nreadFileSync('x')\n",
        "web/src/features/x.tsx": "export const x = 1\n",
        "server/src/pkg/a.py": "A = 1\n",
        "server/tests/test_a.py": "from pkg import a\n",
    })
    return tmp_path


def test_a_repo_wide_scan_test_runs_when_a_file_it_scans_changed(tmp_path):
    root = scan_repo(tmp_path)
    sel = select_near_change(root, ["web/src/features/x.tsx"], [])
    assert sel.scan == ["web/src/lib/scan.test.ts"] and sel.tests == ["web/src/lib/scan.test.ts"]
    assert "web/src/lib/read.test.ts" not in sel.tests  # reading one file is not a scan


def test_a_scan_test_is_not_added_when_only_server_files_changed(tmp_path):
    root = scan_repo(tmp_path)
    sel = select_near_change(root, ["server/src/pkg/a.py"], [])
    assert sel.scan == [] and sel.tests == ["server/tests/test_a.py"]


def test_scan_tests_are_kept_when_the_cap_is_full(tmp_path):
    root = scan_repo(tmp_path)
    write(root, {f"web/src/features/t{i}.test.ts": "" for i in range(25)})
    sel = select_near_change(root, ["web/src/features/x.tsx", *(f"web/src/features/t{i}.test.ts" for i in range(25))], [])
    assert "web/src/lib/scan.test.ts" in sel.tests and sel.scan == ["web/src/lib/scan.test.ts"]


def test_select_after_rebase_includes_scan_tests_for_a_conflicted_source(tmp_path):
    root = scan_repo(tmp_path)
    sel = select_after_rebase(root, ["web/src/features/x.tsx"], [], ["web/src/features/x.tsx"])
    assert "web/src/lib/scan.test.ts" in sel.tests
