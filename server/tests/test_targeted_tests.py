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


# ---- opt-in tests (#1498) ------------------------------------------------------------------------------------------

from mifal.runtime.targeted_tests import (  # noqa: E402
    addopts_marker, fallback_commands, is_opt_in, split_opt_in,
)

E2E_CONFIG = '[pytest]\nmarkers =\n    e2e: opt in\naddopts = -m "not e2e"\n'


def test_a_test_in_an_e2e_folder_is_opt_in(tmp_path):
    write(tmp_path, {"tests/e2e/test_ui.py": "def test_x(): pass\n", "tests/test_a.py": "def test_x(): pass\n"})
    assert is_opt_in(tmp_path, "tests/e2e/test_ui.py")
    assert not is_opt_in(tmp_path, "tests/test_a.py")


def test_a_file_whose_every_test_has_a_left_out_marker_is_opt_in(tmp_path):
    write(tmp_path, {
        "pytest.ini": E2E_CONFIG,
        "tests/test_module_mark.py": "import pytest\npytestmark = pytest.mark.e2e\n\n\ndef test_x(): pass\n",
        "tests/test_list_mark.py": "import pytest\npytestmark = [pytest.mark.slow, pytest.mark.e2e]\n\n\ndef test_x(): pass\n",
        "tests/test_decorated.py": "import pytest\n\n\n@pytest.mark.e2e\ndef test_x(): pass\n\n\n@pytest.mark.e2e()\ndef test_y(): pass\n",
        "tests/test_class.py": "import pytest\n\n\n@pytest.mark.e2e\nclass TestA:\n    def test_x(self): pass\n",
        "tests/test_alias.py": "import pytest\nbrowser = pytest.mark.e2e\n\n\n@browser\ndef test_x(): pass\n",
        "tests/test_mixed.py": "import pytest\n\n\n@pytest.mark.e2e\ndef test_x(): pass\n\n\ndef test_y(): pass\n",
        "tests/test_plain.py": "def test_x(): pass\n",
        "tests/test_none.py": "x = 1\n",
        "tests/test_broken.py": "def test_x(:\n",
    })
    got = {n: is_opt_in(tmp_path, f"tests/{n}.py") for n in (
        "test_module_mark", "test_list_mark", "test_decorated", "test_class", "test_alias", "test_mixed", "test_plain",
        "test_none", "test_broken")}
    assert got == {"test_module_mark": True, "test_list_mark": True, "test_decorated": True, "test_class": True,
                   "test_alias": True, "test_mixed": False, "test_plain": False, "test_none": False,
                   "test_broken": False}


def test_each_config_file_can_hold_the_marker_filter(tmp_path):
    test = "import pytest\npytestmark = pytest.mark.e2e\n\n\ndef test_x(): pass\n"
    configs = {
        "a": ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "-m \\"not e2e\\""\n'),
        "b": ("pyproject.toml", '[tool.pytest.ini_options]\naddopts = ["-m", "not e2e", "-q"]\n'),
        "c": ("tox.ini", '[pytest]\naddopts = -m "not e2e"\n'),
        "d": ("setup.cfg", '[tool:pytest]\naddopts = -m "not e2e"\n'),
    }
    for name, (cfg, text) in configs.items():
        write(tmp_path / name, {cfg: text, "tests/test_ui.py": test})
        assert addopts_marker(tmp_path / name, "tests") == "not e2e", name
        assert is_opt_in(tmp_path / name, "tests/test_ui.py"), name


def test_the_nearest_config_decides_and_a_part_folder_is_read(tmp_path):
    write(tmp_path, {
        "pytest.ini": E2E_CONFIG,
        "server/pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q"\n',
        "server/tests/test_ui.py": "import pytest\npytestmark = pytest.mark.e2e\n\n\ndef test_x(): pass\n",
    })
    assert addopts_marker(tmp_path, "server/tests") is None  # the server's own config has no `-m`
    assert not is_opt_in(tmp_path, "server/tests/test_ui.py")


def test_an_unreadable_filter_means_not_opt_in(tmp_path):
    write(tmp_path, {
        "pytest.ini": '[pytest]\naddopts = -m "e2e and (not"\n',
        "tests/test_ui.py": "import pytest\npytestmark = pytest.mark.e2e\n\n\ndef test_x(): pass\n",
    })
    assert not is_opt_in(tmp_path, "tests/test_ui.py")
    write(tmp_path, {"pytest.ini": '[pytest]\naddopts = -m "__import__(1)"\n'})
    assert not is_opt_in(tmp_path, "tests/test_ui.py")


def test_split_opt_in_keeps_the_order(tmp_path):
    write(tmp_path, {"tests/e2e/test_a.py": "def test_x(): pass\n", "tests/test_b.py": "def test_x(): pass\n"})
    assert split_opt_in(tmp_path, ["tests/test_b.py", "tests/e2e/test_a.py"]) == (["tests/test_b.py"], ["tests/e2e/test_a.py"])


def test_the_selection_leaves_opt_in_files_out_before_the_cap(tmp_path):
    files = {f"tests/test_{i:02d}.py": "def test_x(): pass\n" for i in range(25)}
    files["tests/e2e/test_ui.py"] = "def test_x(): pass\n"
    write(tmp_path, files)
    sel = select_after_rebase(tmp_path, ["tests/e2e/test_ui.py", "tests/test_00.py"], [], [])
    assert sel.tests == ["tests/test_00.py"] and sel.own == ["tests/test_00.py"] and sel.opt_in == ["tests/e2e/test_ui.py"]
    near = select_near_change(tmp_path, ["tests/e2e/test_ui.py"], [])
    assert near.tests == [] and near.opt_in == ["tests/e2e/test_ui.py"]


def test_select_tests_still_returns_an_e2e_file_it_decides_which_failing_ci_test_belongs_to_a_pr(tmp_path):
    write(tmp_path, {"tests/e2e/test_ui.py": "def test_x(): pass\n"})
    assert select_tests(tmp_path, ["tests/e2e/test_ui.py"]) == ["tests/e2e/test_ui.py"]


def test_the_repos_marker_filter_is_joined_with_not_perf(tmp_path):
    write(tmp_path, {"pytest.ini": E2E_CONFIG})
    [cmd] = build_commands("pytest -q", ["tests/test_a.py"], root=tmp_path)
    assert cmd.command == "pytest -q tests/test_a.py -m '(not e2e) and not perf'"
    [plain] = build_commands("pytest -q", ["tests/test_a.py"], root=tmp_path / "other")
    assert plain.command == 'pytest -q tests/test_a.py -m "not perf"'
    [no_root] = build_commands("pytest -q", ["tests/test_a.py"])
    assert no_root.command == 'pytest -q tests/test_a.py -m "not perf"'
    assert cmd == ShellCommand(cwd="", command=cmd.command)  # `base` and `tests` never take part in a comparison
    assert cmd.base == "pytest -q" and cmd.tests == ("tests/test_a.py",)


def test_the_fallback_is_the_test_command_for_the_parts_that_hold_a_changed_file(tmp_path):
    base = "(cd server && uv run pytest -q) && (cd web && npm test) && make check"
    got = fallback_commands(base, ["server/tests/e2e/test_ui.py"], [], ["tests/test_a.py::test_x"], root=tmp_path)
    assert [(c.cwd, c.command) for c in got] == [
        ("server", 'uv run pytest -q -m "not perf" --deselect tests/test_a.py::test_x'),
        ("", "make check"),  # a segment at the root always counts; an unknown runner is included
    ]


def test_the_fallback_leaves_out_the_parts_whose_narrowed_command_ran_tests(tmp_path):
    base = "(cd server && uv run pytest -q) && (cd web && npm test)"
    ran = build_commands(base, ["web/src/a.test.ts"])
    got = fallback_commands(base, ["web/src/a.test.ts", "server/tests/e2e/test_ui.py"], ran, [], root=tmp_path)
    assert [c.cwd for c in got] == ["server"]
    assert fallback_commands("pytest -q", ["x.py"], build_commands("pytest -q", ["tests/test_a.py"]), [], root=tmp_path) == []


# ---- the whole command for the Run tests step, and pytest's exit code 5 in a joined command (#1498) -------------------


def sh_run(command: str, cwd: Path, marks: Path) -> int:
    import os
    import subprocess

    return subprocess.run(["bash", "-c", command], cwd=cwd, env={**os.environ, "MIFAL_NO_TEST_FILE": str(marks)},
                          capture_output=True).returncode


def test_the_whole_command_has_every_part_and_leaves_perf_and_quarantined_tests_out():
    from mifal.runtime.targeted_tests import whole_command

    got = whole_command("(cd server && uv run pytest -q) && (cd web && npm test)", ["server/tests/test_a.py::test_x"])
    assert got == ('(cd server && uv run pytest -q -m "not perf" --deselect server/tests/test_a.py::test_x) '
                   "&& (cd web && npm test)")
    assert whole_command("make check") == "make check"


def test_a_joined_command_goes_on_after_a_pytest_part_that_ran_no_test(tmp_path):
    from mifal.runtime.targeted_tests import tolerate_no_tests

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    marks = tmp_path / "marks.txt"
    empty = "(cd a && python3 -c 'import sys; sys.exit(5)' pytest) && (cd b && echo ran > ../b.txt)"
    assert sh_run(empty, tmp_path, marks) == 5 and not (tmp_path / "b.txt").exists()  # as it is: the second part never runs
    assert sh_run(tolerate_no_tests(empty), tmp_path, marks) == 0
    assert (tmp_path / "b.txt").exists() and marks.read_text().split() == ["a"]
    # exit codes 1 and 2 are still failures, and the parts after them do not run
    (tmp_path / "b.txt").unlink()
    for code in (1, 2):
        bad = f"(cd a && python3 -c 'import sys; sys.exit({code})' pytest) && (cd b && echo ran > ../b.txt)"
        assert sh_run(tolerate_no_tests(bad), tmp_path, marks) == code and not (tmp_path / "b.txt").exists()
    # a command with one part comes back as it is
    assert tolerate_no_tests("uv run pytest -q") == "uv run pytest -q"
