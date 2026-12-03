"""#255: the test map in use: parse, store, refresh, usable, select. No test touches `~/.mifal`."""

from __future__ import annotations

import json
import os

import pytest

from mifal.github.fake import FakeGitHub
from mifal.runtime import local_tests, testmap
from mifal.runtime.ports import GitError
from mifal.schemas.settings import DEFAULT_TEST_MAP_GLOBAL_FILES

SHA = "a" * 40
SHA2 = "b" * 40

TESTS = {f"server/tests/test_t{i}.py": [] for i in range(10)}
TESTS["server/tests/test_mod.py"] = ["server/src/mifal/mod.py", "server/src/mifal/shared.py"]
TESTS["server/tests/test_other.py"] = ["server/src/mifal/other.py", "server/src/mifal/shared.py"]


def text(commit: str = SHA, tests: dict | None = None, version: int = 1) -> str:
    return json.dumps({"version": version, "commit": commit, "generated_at": "2026-12-01T03:00:00Z",
                       "tests": TESTS if tests is None else tests})


def tmap() -> testmap.CoverageMap:
    tm = testmap.parse(text())
    assert tm is not None
    return tm


def is_global(path: str) -> bool:
    return local_tests.affects_every_test(path) or testmap.matches_any(path, DEFAULT_TEST_MAP_GLOBAL_FILES)


def pick(changed: list[str], failed: list[str] | None = None, tests: dict | None = None, fallback=lambda p: ()):
    tm = testmap.parse(text(tests=tests)) if tests is not None else tmap()
    assert tm is not None
    return testmap.select(tm, changed, failed or [], set(tm.tests) | {"server/tests/test_new.py"}, is_global, fallback)


# ---- parse ----------------------------------------------------------------------------------------------


def test_parse_reads_a_version_1_map():
    tm = tmap()
    assert tm.commit == SHA and tm.short == "aaaaaaa" and len(tm.tests) == 12
    assert tm.test_prefix == "server/tests/" and tm.source_prefix == "server/src/mifal/" and tm.root_dir == "server/"


@pytest.mark.parametrize("raw", [
    "not json", "[]", text(version=2), text(commit="../etc"), text(commit="XYZ"), text(tests={}),
    json.dumps({"version": 1, "commit": SHA, "tests": {"a": "b"}}),
    json.dumps({"version": 1, "commit": SHA, "tests": {"a": [1]}}),
])
def test_anything_but_a_version_1_map_is_none(raw):
    assert testmap.parse(raw) is None


# ---- selection ------------------------------------------------------------------------------------------


def test_one_source_file_selects_the_tests_that_list_it_and_no_others():
    sel = pick(["server/src/mifal/mod.py"])
    assert sel.everything is None and sel.tests == ["server/tests/test_mod.py"]


def test_changed_and_new_test_files_run_too_and_web_and_docs_select_nothing():
    sel = pick(["server/src/mifal/mod.py", "server/tests/test_t3.py", "server/tests/test_new.py", "web/src/a.ts",
                "docs/x.md", "scripts/y.sh"])
    assert sel.tests == ["server/tests/test_mod.py", "server/tests/test_new.py", "server/tests/test_t3.py"]


def test_a_web_only_change_selects_no_python_test():
    sel = pick(["web/src/a.ts"])
    assert sel.everything is None and sel.tests == []


def test_a_test_that_failed_last_time_runs_again_although_the_map_does_not_select_it():
    sel = pick(["server/src/mifal/mod.py"], failed=["tests/test_t5.py"])
    assert sel.tests == ["server/tests/test_mod.py", "server/tests/test_t5.py"]


@pytest.mark.parametrize("path", [
    "server/tests/conftest.py", "server/tests/api_helpers.py", "server/uv.lock", "server/pyproject.toml",
    "pyproject.toml", "web/package-lock.json", "server/src/mifal/seeds/checks/run-tests.sh",
    ".github/workflows/ci.yml", "conftest.py",
])
def test_a_global_file_runs_everything_and_names_it(path):
    sel = pick(["server/src/mifal/mod.py", path])
    assert sel.tests == [] and sel.everything == f"`{path}` changed"


def test_a_source_in_no_list_runs_everything_unless_the_import_rule_finds_a_test():
    sel = pick(["server/src/mifal/lonely.py"])
    assert sel.everything == "`server/src/mifal/lonely.py` is in no test's list"
    sel = pick(["server/src/mifal/lonely.py"], fallback=lambda p: {"server/tests/test_t2.py"})
    assert sel.everything is None and sel.tests == ["server/tests/test_t2.py"]


def test_more_than_60_percent_of_the_test_files_runs_everything():
    many = {f"server/tests/test_t{i}.py": ["server/src/mifal/a.py"] for i in range(10)}
    sel = pick(["server/src/mifal/a.py"], tests=many)
    assert sel.tests == [] and sel.everything == "the selection is 91% of the test files"  # 10 of 11: test_new.py exists too
    few = {**many, **{f"server/tests/test_t{i}.py": [] for i in range(4)}}
    sel = pick(["server/src/mifal/a.py"], tests=few)
    assert sel.everything is None and len(sel.tests) == 6 and round(sel.share, 2) == 0.55


def test_a_deleted_test_in_the_map_is_not_selected():
    tm = tmap()
    sel = testmap.select(tm, ["server/src/mifal/mod.py"], [], {"server/tests/test_other.py"}, is_global,
                         lambda p: ())
    assert sel.everything == "`server/src/mifal/mod.py` is in no test's list"


# ---- globs ----------------------------------------------------------------------------------------------


def test_globs():
    assert testmap.matches_any("a/b/conftest.py", ["conftest.py"])
    assert testmap.matches_any("a/uv.lock", ["*.lock"])
    assert testmap.matches_any("server/src/mifal/seeds/x/y.sh", ["**/seeds/**"])
    assert testmap.matches_any(".github/workflows/ci.yml", [".github/**"])
    assert not testmap.matches_any("server/src/mifal/seedsy/x.py", ["**/seeds/**"])
    assert not testmap.matches_any("server/src/mifal/mod.py", DEFAULT_TEST_MAP_GLOBAL_FILES)


# ---- freshness ------------------------------------------------------------------------------------------


class FakeGit:
    def __init__(self, ancestor=True, behind=0, base_time=1_000_000, map_time=1_000_000, error=False):
        self.ancestor, self.behind, self.times, self.error = ancestor, behind, (base_time, map_time), error

    def is_ancestor(self, a, b, cwd=None):
        if self.error:
            raise GitError("unknown commit")
        return self.ancestor

    def behind_commits(self, base, head, cwd=None):
        return [("x", "y")] * self.behind

    def commit_time(self, ref, cwd=None):
        return self.times[0] if ref == SHA2 else self.times[1]


def test_a_fresh_map_is_usable(tmp_path):
    assert testmap.usable(tmap(), SHA2, FakeGit(behind=50), tmp_path) is None


@pytest.mark.parametrize("git,why", [
    (FakeGit(ancestor=False), "is not an ancestor of the base"),
    (FakeGit(behind=51), "is 51 commits behind the base"),
    (FakeGit(base_time=1_000_000 + 3 * 86400 + 1), "is 3 days behind the base"),
    (FakeGit(error=True), "cannot be compared with the base"),
])
def test_an_old_or_foreign_map_is_not_usable(tmp_path, git, why):
    assert why in (testmap.usable(tmap(), SHA2, git, tmp_path) or "")


# ---- storage and refresh --------------------------------------------------------------------------------


def test_store_keeps_the_five_newest(tmp_path):
    for i in range(7):
        commit = f"{i:x}" * 40
        path = testmap.store(tmp_path, text(commit=commit), commit)
        os.utime(path, (1000 + i, 1000 + i))
    files = sorted(p.name for p in (tmp_path / "testmap").iterdir())
    assert files == sorted(f"{i:x}" * 40 + ".json" for i in range(2, 7))
    assert [m.commit[0] for m in testmap.stored(tmp_path)] == ["6", "5", "4", "3", "2"]


def test_store_refuses_a_commit_that_is_not_a_sha(tmp_path):
    with pytest.raises(ValueError):
        testmap.store(tmp_path, text(), "../x")


def test_refresh_downloads_the_map_and_is_throttled(tmp_path):
    hub = FakeGitHub()
    hub.set_branch_report("main", "test-map", SHA, text())
    testmap.refresh(hub, tmp_path, "main", now=100.0)
    assert [m.commit for m in testmap.stored(tmp_path)] == [SHA]
    hub.set_branch_report("main", "test-map", SHA2, text(commit=SHA2))
    testmap.refresh(hub, tmp_path, "main", now=200.0)  # within 5 minutes: no call
    assert [m.commit for m in testmap.stored(tmp_path)] == [SHA]
    testmap.refresh(hub, tmp_path, "main", now=500.0)
    assert {m.commit for m in testmap.stored(tmp_path)} == {SHA, SHA2}


def test_refresh_never_raises_and_keeps_the_stored_map(tmp_path):
    testmap.store(tmp_path, text(), SHA)

    class Broken:
        def latest_run_report(self, *a, **k):
            raise RuntimeError("rate limited")

    testmap.refresh(Broken(), tmp_path, "main", now=1.0)
    testmap.refresh(None, tmp_path, "main", now=1.0)
    assert [m.commit for m in testmap.stored(tmp_path)] == [SHA]


def test_refresh_ignores_an_artifact_that_is_not_a_map(tmp_path):
    hub = FakeGitHub()
    hub.set_branch_report("main", "test-map", SHA, "garbage")
    testmap.refresh(hub, tmp_path, "main", now=1.0)
    assert testmap.stored(tmp_path) == []


def test_choose_prefers_the_newest_usable_map_and_reports_why_none_is(tmp_path):
    assert testmap.choose(tmp_path, SHA2, FakeGit(), tmp_path) == (None, "")
    p = testmap.store(tmp_path, text(), SHA)
    os.utime(p, (1, 1))
    tm, why = testmap.choose(tmp_path, SHA2, FakeGit(), tmp_path)
    assert tm is not None and tm.commit == SHA and why == ""
    tm, why = testmap.choose(tmp_path, SHA2, FakeGit(ancestor=False), tmp_path)
    assert tm is None and "not an ancestor" in why
