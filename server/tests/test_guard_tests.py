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


def test_the_summary_names_the_files_and_the_time():
    text = guard_tests.summary(["server/tests/test_a.py", "web/src/b.test.ts"], 1.234)
    assert text == "Ran 2 repo-wide guard test files in 1.2 s: test_a.py, b.test.ts. CI runs the rest"
