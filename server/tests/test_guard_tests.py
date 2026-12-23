"""#849: the repo-wide guard tests found for the Tests step of a `tests_in: ci` repo."""

from __future__ import annotations

from pathlib import Path

from mifal.runtime import guard_tests

PY_GUARD = "from pathlib import Path\n\ndef test_r():\n    list(Path(__file__).parent.rglob('*.py'))\n"
TS_GUARD = "import { readdirSync } from 'node:fs'\nreaddirSync('.')\n"


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_python_and_web_scan_tests_are_found_and_plain_tests_are_not(tmp_path):
    write(tmp_path, {"server/tests/test_states_guard.py": PY_GUARD, "server/tests/test_plain.py": "def test_p(): pass\n",
                     "web/src/lib/x.test.ts": TS_GUARD, "web/src/lib/y.ts": TS_GUARD,
                     "server/tests/test_heavy.py": PY_GUARD + "from fastapi.testclient import TestClient\n"})
    assert guard_tests.find(tmp_path) == ["server/tests/test_states_guard.py", "web/src/lib/x.test.ts"]


def test_the_list_is_cached_per_base_commit_and_the_changed_scan_tests_join_it(tmp_path):
    write(tmp_path, {"server/tests/test_a_guard.py": PY_GUARD})
    assert guard_tests.find(tmp_path, key="sha-849-a") == ["server/tests/test_a_guard.py"]
    write(tmp_path, {"server/tests/test_b_guard.py": PY_GUARD})  # a new guard test on the branch
    assert guard_tests.find(tmp_path, key="sha-849-a") == ["server/tests/test_a_guard.py"]  # the base list is cached
    assert guard_tests.find(tmp_path, ["server/tests/test_b_guard.py"], key="sha-849-a") == [
        "server/tests/test_a_guard.py", "server/tests/test_b_guard.py"]
    (tmp_path / "server/tests/test_a_guard.py").write_text("def test_a(): pass\n")  # the branch made it a plain test
    assert guard_tests.find(tmp_path, ["server/tests/test_a_guard.py"], key="sha-849-a") == []


def test_the_list_is_capped(tmp_path):
    write(tmp_path, {f"server/tests/test_g{i:03d}.py": PY_GUARD for i in range(guard_tests.MAX_FILES + 10)})
    assert len(guard_tests.find(tmp_path)) == guard_tests.MAX_FILES


def test_a_marked_test_file_is_a_guard_whatever_the_text_search_says(tmp_path):
    write(tmp_path, {"server/tests/test_m.py": "# mifal: guard\nimport subprocess\n\ndef test_m(): pass\n",
                     "server/tests/test_u.py": "import subprocess\n\ndef test_u(): pass\n",
                     "web/src/m.test.ts": "// mifal: guard\nit('x', () => {})\n",
                     "web/src/u.test.ts": "it('x', () => {})\n",
                     "server/src/helper.py": "# mifal: guard\n"})
    assert guard_tests.find(tmp_path) == ["server/tests/test_m.py", "web/src/m.test.ts"]


def test_a_file_that_gains_the_mark_joins_and_one_that_loses_it_leaves(tmp_path):
    marked = "# mifal: guard\ndef test_x(): pass\n"
    write(tmp_path, {"server/tests/test_a.py": "def test_a(): pass\n", "server/tests/test_b.py": marked,
                     "server/tests/test_c.py": "# mifal: guard\n" + PY_GUARD})
    assert guard_tests.find(tmp_path, key="sha-1330-a") == ["server/tests/test_b.py", "server/tests/test_c.py"]
    write(tmp_path, {"server/tests/test_a.py": marked, "server/tests/test_b.py": "def test_b(): pass\n",
                     "server/tests/test_c.py": PY_GUARD})  # c loses the mark but the text search still finds it
    changed = ["server/tests/test_a.py", "server/tests/test_b.py", "server/tests/test_c.py"]
    assert guard_tests.find(tmp_path, changed, key="sha-1330-a") == ["server/tests/test_a.py", "server/tests/test_c.py"]


def test_the_marked_files_are_kept_when_the_list_is_cut(tmp_path):
    write(tmp_path, {f"server/tests/test_g{i:03d}.py": PY_GUARD for i in range(guard_tests.MAX_FILES + 5)})
    write(tmp_path, {"server/tests/test_zz1.py": "# mifal: guard\n", "server/tests/test_zz2.py": "# mifal: guard\n"})
    found = guard_tests.find(tmp_path)
    assert len(found) == guard_tests.MAX_FILES
    assert "server/tests/test_zz1.py" in found and "server/tests/test_zz2.py" in found
    assert found == sorted(found)


def test_the_three_known_quick_rule_tests_of_this_repo_are_guards():
    root = Path(__file__).resolve().parents[2]
    found = guard_tests.find(root)
    for f in ("server/tests/test_seed_prompt_hashes.py", "server/tests/test_schemas_package.py",
              "web/src/phone-routes.test.ts"):
        assert f in found


def test_the_summary_names_the_files_and_the_time():
    text = guard_tests.summary(["server/tests/test_a.py", "web/src/b.test.ts"], 1.234)
    assert text == "Ran 2 repo-wide guard test files in 1.2 s: test_a.py, b.test.ts. CI runs the rest"


def test_the_static_check_for_flaky_habits_is_a_guard_test_of_this_repo():
    """#1373: the check on sleeps and short numbers runs in the Tests step before the PR, not only in CI."""
    root = Path(__file__).resolve().parents[2]
    assert "server/tests/test_test_infra.py" in guard_tests.find(root)
