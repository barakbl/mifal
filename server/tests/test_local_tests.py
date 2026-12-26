"""#302: the Run tests step runs the tests near the change when the repo says so; CI runs the full suite."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness, sh
from test_phase6_runtime import Checks, StubBaseline, make_result, set_profile, steps

from mifal import merge_manager
from mifal.runtime import local_tests, targeted_tests
from mifal.schemas import VerifiedCommand

PYTEST = "uv run pytest -q"
BOTH = f"(cd server && {PYTEST}) && (cd web && npm test)"


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


REPO = {
    "server/src/app/mod.py": "X = 1\n",
    "server/src/app/other.py": "Y = 1\n",
    "server/tests/test_mod.py": "from app import mod\n",
    "server/tests/test_uses_other.py": "from app import other\n",
    "server/tests/test_x.py": "def test_t(): pass\n",
    "web/src/a.ts": "export const a = 1\n",
    "web/src/a.test.ts": "import { a } from './a'\n",
    "docs/guide.md": "# g\n",
}


# ---- the planner ----------------------------------------------------------------------------------------------


def plan(tmp_path: Path, changed: list[str] | None, command: str | None = BOTH, failed: list[str] | None = None,
         ci_ok: bool = True, quarantined: list[str] | None = None, ci_reason: str = "") -> local_tests.LocalPlan:
    write(tmp_path, REPO)
    return local_tests.plan_local_tests(tmp_path, changed, failed or [], command, quarantined or [], ci_ok, ci_reason)


def test_one_server_file_selects_its_tests_and_no_web_command(tmp_path):
    p = plan(tmp_path, ["server/src/app/mod.py"])
    assert p.mode == "narrowed" and p.tests == ["server/tests/test_mod.py"]
    assert p.env_cmd == f"(cd server && {PYTEST} tests/test_mod.py -m \"not perf\")"
    assert "npm" not in p.env_cmd
    assert p.note == "Ran 1 test file near the change; CI runs the full suite"


def test_a_web_only_change_runs_no_pytest(tmp_path):
    p = plan(tmp_path, ["web/src/a.ts"])
    assert p.mode == "narrowed" and p.env_cmd == "(cd web && npm test -- src/a.test.ts)"
    assert "pytest" not in p.env_cmd


def test_a_changed_test_file_runs_even_without_a_source_change(tmp_path):
    p = plan(tmp_path, ["server/tests/test_x.py"])
    assert p.tests == ["server/tests/test_x.py"]


def test_the_tests_that_failed_last_time_are_selected_again(tmp_path):
    p = plan(tmp_path, ["server/src/app/mod.py"], failed=["tests/test_x.py", "src/a.test.ts"])
    assert p.tests == ["server/tests/test_mod.py", "server/tests/test_x.py", "web/src/a.test.ts"]


def test_the_selection_is_capped_at_20_and_keeps_own_and_failed_tests(tmp_path):
    files = {"server/src/app/big.py": "Z = 1\n", "server/tests/test_own.py": "def test_o(): pass\n",
             "server/tests/test_failed.py": "def test_f(): pass\n"}
    for i in range(60):
        files[f"server/tests/test_imp{i:02d}.py"] = "from app import big\n"
    write(tmp_path, files)
    sel = targeted_tests.select_near_change(
        tmp_path, ["server/src/app/big.py", "server/tests/test_own.py"], ["tests/test_failed.py"])
    assert len(sel.tests) == 20 and sel.limited
    assert "server/tests/test_own.py" in sel.tests and "server/tests/test_failed.py" in sel.tests
    p = local_tests.plan_local_tests(tmp_path, ["server/src/app/big.py"], [], PYTEST, [], True)
    assert len(p.tests) == 20 and "(20 of 60 mapped)" in p.note


SHARED_CONFIG = ["server/tests/conftest.py", "web/package-lock.json", "server/uv.lock", "server/pyproject.toml",
                 "web/package.json", "web/vite.config.ts", ".github/workflows/ci.yml"]


@pytest.mark.parametrize("path", SHARED_CONFIG)
def test_with_full_ci_a_shared_config_file_never_runs_everything_here(tmp_path, path):
    """#386: CI runs the full suite, so a config, lockfile or CI change is left to it; the rest of the change still
    runs its own tests."""
    p = plan(tmp_path, ["server/src/app/mod.py", path])
    assert p.mode == "narrowed" and p.tests == ["server/tests/test_mod.py"]
    alone = plan(tmp_path, [path])
    assert alone.mode == "none" and alone.env_cmd is None
    assert alone.note == f"`{path}` changed: not run here; CI runs the full suite"


@pytest.mark.parametrize("path", SHARED_CONFIG + ["server/tests/api_helpers.py"])
def test_without_full_ci_a_shared_file_still_runs_everything(tmp_path, path):
    p = plan(tmp_path, ["server/src/app/mod.py", path], ci_ok=False, ci_reason="no CI")
    assert p.mode == "everything" and p.note == f"Ran everything: `{path}` changed"


def test_with_full_ci_a_changed_test_helper_runs_the_tests_that_import_it(tmp_path):
    write(tmp_path, {"server/tests/api_helpers.py": "def client(): pass\n",
                     "server/tests/test_api.py": "from api_helpers import client\n"})
    p = plan(tmp_path, ["server/tests/api_helpers.py"])
    assert p.mode == "narrowed" and p.tests == ["server/tests/test_api.py"]


def test_many_shared_files_are_named_briefly(tmp_path):
    p = plan(tmp_path, SHARED_CONFIG[:5])
    assert p.mode == "none" and p.note.endswith("and 2 more changed: not run here; CI runs the full suite")


def test_no_pull_request_ci_runs_everything(tmp_path):
    p = plan(tmp_path, ["server/src/app/mod.py"], ci_ok=False, ci_reason="the repo has no CI check on pull requests")
    assert p.mode == "everything" and p.note == "Ran everything: the repo has no CI check on pull requests"


def test_an_unknown_change_list_runs_everything(tmp_path):
    p = plan(tmp_path, None)
    assert p.mode == "everything" and "unknown" in p.note


@pytest.mark.parametrize("command", [None, "", "make test", f"{PYTEST} && make e2e"])
def test_a_command_that_cannot_be_narrowed_runs_everything(tmp_path, command):
    p = plan(tmp_path, ["server/src/app/mod.py"], command=command)
    assert p.mode == "everything" and p.env_cmd is None
    assert p.reason in ("this repo has no test command", "the test command cannot be narrowed")


def test_with_full_ci_an_empty_selection_runs_nothing_here(tmp_path):
    write(tmp_path, {"server/src/app/lonely.py": "L = 1\n"})
    p = plan(tmp_path, ["server/src/app/lonely.py"])
    assert p.mode == "none"
    assert p.note == "No tests were found for the changed files: none run here; CI runs the full suite"


def test_a_docs_only_change_runs_no_tests(tmp_path):
    p = plan(tmp_path, ["docs/guide.md", "README.md"])
    assert p.mode == "none" and p.note == "Only docs changed: no tests run; CI runs the full suite"


def test_two_repos_with_different_commands(tmp_path):
    only_py = plan(tmp_path, ["server/src/app/mod.py"], command="python3 -m pytest -q")
    assert only_py.env_cmd == "python3 -m pytest -q server/tests/test_mod.py -m \"not perf\""
    only_js = plan(tmp_path, ["web/src/a.ts"], command="npm test")
    assert only_js.env_cmd == "(cd web && npm test -- src/a.test.ts)" or only_js.env_cmd == "npm test -- web/src/a.test.ts"
    assert plan(tmp_path, ["web/src/a.ts"], command="make test").mode == "everything"


def test_a_quarantined_test_is_deselected(tmp_path):
    p = plan(tmp_path, ["server/src/app/mod.py"], quarantined=["tests/test_mod.py::test_flaky"])
    assert "--deselect tests/test_mod.py::test_flaky" in p.env_cmd


# ---- the executor ---------------------------------------------------------------------------------------------


MERGE = {"on": True}


@pytest.fixture(autouse=True)
def merge_switch(monkeypatch):
    """The harness has no mifal home, so the global merge manager switch is stubbed."""
    MERGE["on"] = True
    monkeypatch.setattr(merge_manager, "enabled", lambda project: MERGE["on"])


class CapturingBaseline(StubBaseline):
    def __init__(self, result=None) -> None:
        super().__init__(result)
        self.envs: list[dict[str, str]] = []

    async def get(self, base_sha, check_path, script_hash, *, env, timeout_s, use_slot=True):
        self.envs.append(dict(env))
        return await super().get(base_sha, check_path, script_hash, env=env, timeout_s=timeout_s, use_slot=use_slot)


def coder(*edits: tuple[str, str], attempt: int | None = None) -> dict[str, Any]:
    match: dict[str, Any] = {"role": "coder"}
    if attempt is not None:
        match["attempt"] = attempt
    return {"match": match, "edits": [{"path": p, "content": c} for p, c in edits]}


def make(tmp_path: Path, responses: list[dict[str, Any]], *, setting: str = "near_change", command: str = BOTH,
         ci: bool = True, merge: bool = True, plan_checks: dict[str, list[str]] | None = None,
         baseline: Any = None, base_files: dict[str, str] | None = None) -> Harness:
    h = Harness(tmp_path, checks=Checks(plan_checks), responses=responses,  # type: ignore[arg-type]
                runtime_settings={"local_tests": setting} if setting else {})
    h.ports.checks = h.checks  # type: ignore[assignment]
    h.rt._baseline = baseline or StubBaseline()
    files = {**REPO, **(base_files or {})}
    if ci:
        files[".github/workflows/ci.yml"] = "on:\n  pull_request:\njobs:\n  test:\n    runs-on: x\n"
    write(h.root, files)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", "files", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)
    set_profile(h, commands={"test": VerifiedCommand(kind="test", command=command, status="pass")})
    MERGE["on"] = merge
    return h


async def run(h: Harness):
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    rec = h.record(n)
    await h.rt.stop()
    return rec


def check_calls(h: Harness):
    return [c for c in h.checks.calls if c.script.name == "run-tests.sh"]


def test_a_server_change_runs_its_tests_and_no_web_tests(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))])
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py -m \"not perf\")"
        step = steps(rec, "Run tests")[0]
        assert step.summary.endswith("Ran 1 test file near the change; CI runs the full suite"), step.summary

    asyncio.run(main())


def test_a_web_only_change_runs_no_pytest(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("web/src/a.ts", "export const a = 2\n"))])
        await run(h)
        cmd = check_calls(h)[0].env["MIFAL_TEST_CMD"]
        assert "pytest" not in cmd and "npm test" in cmd

    asyncio.run(main())


@pytest.mark.parametrize("path,kw,reason", [
    ("server/tests/conftest.py", {"ci": False}, "`server/tests/conftest.py` changed"),
    ("server/src/app/mod.py", {"ci": False}, "the repo has no CI check on pull requests"),
    ("server/src/app/mod.py", {"merge": False}, "the merge manager is off, so nothing waits for CI before a merge"),
    ("server/src/app/mod.py", {"command": "make test"}, "the test command cannot be narrowed"),
])
def test_each_run_everything_case_names_its_reason(tmp_path, path, kw, reason):
    async def main() -> None:
        h = make(tmp_path, [coder((path, "Q = 2\n"))], **kw)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert "MIFAL_TEST_CMD" not in call.env
        assert steps(rec, "Run tests")[0].summary.endswith(f"Ran everything: {reason}")

    asyncio.run(main())


@pytest.mark.parametrize("path,summary", [
    ("server/tests/conftest.py", "`server/tests/conftest.py` changed: not run here; CI runs the full suite"),
    ("server/pyproject.toml", "`server/pyproject.toml` changed: not run here; CI runs the full suite"),
    ("server/src/app/lonely.py", "No tests were found for the changed files: none run here; CI runs the full suite"),
])
def test_with_full_ci_a_shared_file_or_an_untested_source_skips_the_check(tmp_path, path, summary):
    async def main() -> None:
        h = make(tmp_path, [coder((path, "Q = 2\n"))])
        rec = await run(h)
        assert check_calls(h) == []
        step = steps(rec, "Run tests")[0]
        assert step.status == "skipped" and step.summary == summary

    asyncio.run(main())


def test_a_docs_only_change_skips_the_test_check(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("docs/guide.md", "# changed\n"))])
        rec = await run(h)
        assert check_calls(h) == []
        step = steps(rec, "Run tests")[0]
        assert step.status == "skipped" and step.outcome == "pass"
        assert step.summary == "Only docs changed: no tests run; CI runs the full suite"

    asyncio.run(main())


def test_the_setting_on_everything_changes_nothing(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything")
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert "MIFAL_TEST_CMD" not in call.env
        assert steps(rec, "Run tests")[0].summary == "ok"

    asyncio.run(main())


def test_an_explicit_test_command_in_the_repo_env_wins(tmp_path, monkeypatch):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))])
        h.rt._baseline = StubBaseline()
        monkeypatch.setattr("mifal.runtime.executor.load_allowed_env", lambda project: {"MIFAL_TEST_CMD": "make mine"})
        h.rt = h.make_runtime()
        h.rt._baseline = StubBaseline()
        await run(h)
        assert check_calls(h)[0].env["MIFAL_TEST_CMD"] == "make mine"

    asyncio.run(main())


def test_the_tests_that_failed_last_time_run_again_and_the_baseline_gets_only_them(tmp_path):
    async def main() -> None:
        base = CapturingBaseline()
        out = "FAILED tests/test_x.py::test_t - assert 0\n1 failed"

        class FailOnce(Checks):
            async def run(self, req):
                self.calls.append(req)
                if req.script.name == "run-tests.sh" and len(check_calls_of(self)) == 1:
                    res = make_result("fail")
                    res.details["output_tail"] = out
                    return res
                return make_result("pass")

        def check_calls_of(c):
            return [x for x in c.calls if x.script.name == "run-tests.sh"]

        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), attempt=1),
                            coder(("server/src/app/mod.py", "X = 3\n"), attempt=2)], baseline=base)
        h.checks = FailOnce()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await run(h)
        first, second = check_calls(h)[:2]
        assert "test_x.py" not in first.env["MIFAL_TEST_CMD"]
        assert "tests/test_mod.py" in second.env["MIFAL_TEST_CMD"] and "tests/test_x.py" in second.env["MIFAL_TEST_CMD"]
        # #472: the baseline runs only the tests that failed, not the whole selection
        assert base.envs and "tests/test_x.py::test_t" in base.envs[0]["MIFAL_TEST_CMD"]
        assert "test_mod.py" not in base.envs[0]["MIFAL_TEST_CMD"]
        assert ":" in base.calls[0][2]  # the cache key carries the command

    asyncio.run(main())


class AlwaysFail(Checks):
    async def run(self, req):
        self.calls.append(req)
        return make_result("fail") if req.script.name == "run-tests.sh" else make_result("pass")


def test_the_baseline_leaves_out_tests_that_do_not_exist_on_the_base_commit(tmp_path):
    async def main() -> None:
        base = CapturingBaseline()
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), ("server/tests/test_new.py", "from app import mod\n"))],
                 baseline=base)
        h.checks = AlwaysFail()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await run(h)
        cmd = check_calls(h)[0].env["MIFAL_TEST_CMD"]
        assert "test_new.py" in cmd and "test_mod.py" in cmd
        assert base.envs[0]["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py -m \"not perf\")"

    asyncio.run(main())


def test_the_baseline_command_keeps_the_marker_filter_of_the_repo_like_the_head_run(tmp_path):  # #1498
    async def main() -> None:
        base = CapturingBaseline()
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), ("server/tests/test_new.py", "from app import mod\n"))],
                 baseline=base, base_files={"server/pytest.ini": '[pytest]\naddopts = -m "not e2e"\n'})
        h.checks = AlwaysFail()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await run(h)
        head = check_calls(h)[0].env["MIFAL_TEST_CMD"]
        assert "'(not e2e) and not perf'" in head and "test_new.py" in head
        assert base.envs[0]["MIFAL_TEST_CMD"] == (
            f"(cd server && {PYTEST} tests/test_mod.py -m '(not e2e) and not perf')")

    asyncio.run(main())


def test_no_baseline_when_every_selected_test_is_new(tmp_path):
    async def main() -> None:
        base = CapturingBaseline()
        h = make(tmp_path, [coder(("server/tests/test_new.py", "def test_n(): assert 0\n"))], baseline=base)
        h.checks = AlwaysFail()
        h.ports.checks = h.checks  # type: ignore[assignment]
        rec = await run(h)
        assert base.envs == []
        step = steps(rec, "Run tests")[0]
        assert step.baseline is not None and step.baseline.status == "unavailable"
        assert step.failure_category != "preexisting"

    asyncio.run(main())


# ---- the test map (#255) --------------------------------------------------------------------------------


MAP_TOGGLE = "mifal-255-test-map-selection"


EXTRA = {f"server/tests/test_extra{i}.py": "def test_e(): pass\n" for i in range(3)}  # 6 test files in all


def seed_map(h: Harness, *, on: bool = True, commit: str | None = None) -> str:
    """A map of the REPO files at the base commit; the toggle on."""
    from mifal import features
    from mifal.runtime import testmap

    sha = commit or sh("git", "rev-parse", "HEAD", cwd=h.root)
    tests = {"server/tests/test_mod.py": ["server/src/app/mod.py"],
             "server/tests/test_uses_other.py": ["server/src/app/other.py"], "server/tests/test_x.py": []}
    testmap.store(h.project.mifal_dir / "context", json.dumps({"version": 1, "commit": sha, "tests": tests}), sha)
    features.set_feature(h.project.home, MAP_TOGGLE, "on" if on else "off", by="test")
    return sha


def selected(call) -> list[str]:
    return Path(call.env["MIFAL_SELECTED_TESTS"]).read_text().splitlines()


def test_a_change_runs_the_test_files_the_map_lists_and_the_step_says_so(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), ("server/tests/test_x.py", "def test_t(): assert 1\n"))], base_files=EXTRA)
        sha = seed_map(h)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert selected(call) == ["server/tests/test_mod.py", "server/tests/test_x.py"]
        # the narrowed command too: a check script that only reads MIFAL_TEST_CMD (the explorer's) must not run everything
        cmd = call.env["MIFAL_TEST_CMD"]
        assert "tests/test_mod.py" in cmd and "tests/test_x.py" in cmd and "test_extra" not in cmd
        step = steps(rec, "Run tests")[0]
        assert step.summary.endswith(f"Ran 2 of 6 test files, selected by the map of {sha[:7]}; CI runs the full suite")

    asyncio.run(main())


@pytest.mark.parametrize("path,summary", [
    ("server/tests/conftest.py", "`server/tests/conftest.py` changed: not run here; CI runs the full suite"),
    ("server/uv.lock", "`server/uv.lock` changed: not run here; CI runs the full suite"),
    ("server/pyproject.toml", "`server/pyproject.toml` changed: not run here; CI runs the full suite"),
    ("server/src/app/seeds/s.sh", "`server/src/app/seeds/s.sh` changed: not run here; CI runs the full suite"),
    (".github/workflows/other.yml", "`.github/workflows/other.yml` changed: not run here; CI runs the full suite"),
    ("server/tests/api_helpers.py", "`server/tests/api_helpers.py` changed: not run here; CI runs the full suite"),
    ("server/src/app/lonely.py", "No tests were found for the changed files: none run here; CI runs the full suite"),
])
def test_with_the_map_a_shared_or_unlisted_file_never_runs_everything(tmp_path, path, summary):
    """#386: with full CI the map never escalates to the whole suite; what nothing maps is left to CI."""
    async def main() -> None:
        h = make(tmp_path, [coder((path, "Q = 2\n"))])
        seed_map(h)
        rec = await run(h)
        assert check_calls(h) == []
        step = steps(rec, "Run tests")[0]
        assert step.status == "skipped" and step.summary == summary

    asyncio.run(main())



def test_a_mapped_selection_keeps_the_js_tests_near_a_web_change_in_the_narrowed_command(tmp_path):
    """The map lists Python tests only: a web file changed next to a mapped source keeps its vitest file, and the
    whole suite never runs (neither `npm test` with no file nor pytest with no file)."""
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), ("web/src/a.ts", "export const a = 2\n"))],
                 base_files=EXTRA)
        seed_map(h)
        await run(h)
        (call, *_) = check_calls(h)
        assert selected(call) == ["server/tests/test_mod.py"]
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py -m \"not perf\") && (cd web && npm test -- src/a.test.ts)"

    asyncio.run(main())

def test_with_the_map_a_changed_helper_adds_the_tests_that_import_it(tmp_path):
    async def main() -> None:
        files = {"server/tests/api_helpers.py": "def client(): pass\n",
                 "server/tests/test_api.py": "from api_helpers import client\n"}
        h = make(tmp_path, [coder(("server/tests/api_helpers.py", "def client(): return 1\n"),
                                  ("server/src/app/mod.py", "X = 2\n"))], base_files={**EXTRA, **files})
        seed_map(h)
        await run(h)
        (call, *_) = check_calls(h)
        assert selected(call) == ["server/tests/test_api.py", "server/tests/test_mod.py"]

    asyncio.run(main())


def test_a_map_that_is_not_an_ancestor_of_the_base_falls_back_to_the_import_rule(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))])
        seed_map(h, commit="c" * 40)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert "MIFAL_SELECTED_TESTS" not in call.env and "tests/test_mod.py" in call.env["MIFAL_TEST_CMD"]
        assert steps(rec, "Run tests")[0].summary.endswith("Ran 1 test file near the change; CI runs the full suite")

    asyncio.run(main())


def test_no_map_the_toggle_off_and_a_board_that_does_not_wait_change_nothing(tmp_path):
    async def main() -> None:
        for kw, seed in (({}, "none"), ({}, "off"), ({"ci": False}, "on"), ({"merge": False}, "on")):
            h = make(tmp_path / f"{len(kw)}{seed}{kw}".replace(" ", "").replace("'", "")[:20],
                     [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything", **kw)
            if seed != "none":
                seed_map(h, on=seed == "on")
            rec = await run(h)
            (call, *_) = check_calls(h)
            assert "MIFAL_SELECTED_TESTS" not in call.env and "MIFAL_TEST_CMD" not in call.env
            assert steps(rec, "Run tests")[0].summary == "ok", (kw, seed)

    asyncio.run(main())


def test_the_map_selection_keeps_the_near_change_text_for_a_repo_without_a_map(tmp_path):
    async def main() -> None:
        from mifal import features

        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))])
        features.set_feature(h.project.home, MAP_TOGGLE, "on", by="test")  # on, but no map was ever fetched
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py -m \"not perf\")"
        assert "MIFAL_SELECTED_TESTS" not in call.env
        assert steps(rec, "Run tests")[0].summary.endswith("Ran 1 test file near the change; CI runs the full suite")

    asyncio.run(main())


def test_a_test_file_that_failed_last_time_runs_again_and_the_baseline_has_no_selection(tmp_path):
    async def main() -> None:
        base = CapturingBaseline()
        out = "FAILED tests/test_x.py::test_t - assert 0\n1 failed"

        class FailOnce(Checks):
            async def run(self, req):
                self.calls.append(req)
                if req.script.name == "run-tests.sh" and len([c for c in self.calls if c.script.name == "run-tests.sh"]) == 1:
                    res = make_result("fail")
                    res.details["output_tail"] = out
                    return res
                return make_result("pass")

        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"), attempt=1),
                            coder(("server/src/app/mod.py", "X = 3\n"), attempt=2)], baseline=base, base_files=EXTRA)
        seed_map(h)
        h.checks = FailOnce()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await run(h)
        first, second = check_calls(h)[:2]
        assert selected(first) == ["server/tests/test_mod.py"]
        assert selected(second) == ["server/tests/test_mod.py", "server/tests/test_x.py"]
        assert base.envs and all("MIFAL_SELECTED_TESTS" not in e for e in base.envs)

    asyncio.run(main())


def test_a_docs_only_change_with_a_map_skips_the_test_check(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("docs/guide.md", "# changed\n"))])
        seed_map(h)
        rec = await run(h)
        assert check_calls(h) == []
        assert steps(rec, "Run tests")[0].summary == "Only docs changed: no tests run; CI runs the full suite"

    asyncio.run(main())


# ---- the planner with a map -----------------------------------------------------------------------------


def mapped_plan(tmp_path: Path, changed, *, tm="map", unusable="", ci_ok=True, failed=None):
    from mifal.runtime import testmap
    from mifal.schemas.settings import DEFAULT_TEST_MAP_GLOBAL_FILES

    write(tmp_path, REPO)
    cov = testmap.parse(json.dumps({"version": 1, "commit": "d" * 40, "tests": {
        "server/tests/test_mod.py": ["server/src/app/mod.py"], "server/tests/test_uses_other.py": ["server/src/app/other.py"],
        "server/tests/test_x.py": []}})) if tm == "map" else None
    return local_tests.plan_mapped_tests(tmp_path, changed, failed or [], cov, unusable, ci_ok,
                                         list(DEFAULT_TEST_MAP_GLOBAL_FILES))


def test_no_selection_when_ci_does_not_cover_the_suite_or_there_is_no_map(tmp_path):
    assert mapped_plan(tmp_path, ["server/src/app/mod.py"], ci_ok=False) is None
    assert mapped_plan(tmp_path, ["server/src/app/mod.py"], tm="none") is None
    # an unusable map has no say either (#386): the import rule of `plan_local_tests` decides, never everything
    assert mapped_plan(tmp_path, ["server/src/app/mod.py"], tm="none",
                       unusable="the test map (ddddddd) is 51 commits behind the base") is None


def test_a_map_selection_above_the_share_limit_hands_over_to_the_import_rule(tmp_path):
    """#386: a core change that nearly every test runs through (here 2 of 3 test files, above 60%) must not run the
    whole suite locally; `plan_local_tests` then selects near the change, capped."""
    changed = ["server/src/app/mod.py", "server/src/app/other.py"]
    assert mapped_plan(tmp_path, changed) is None
    p = local_tests.plan_local_tests(tmp_path, changed, [], BOTH, [], True)
    assert p.mode == "narrowed" and p.tests == ["server/tests/test_mod.py", "server/tests/test_uses_other.py"]


def test_the_import_rule_is_the_fallback_for_a_source_the_map_does_not_list(tmp_path):
    write(tmp_path, {"server/src/app/third.py": "T = 1\n", "server/tests/test_third.py": "from app import third\n"})
    p = mapped_plan(tmp_path, ["server/src/app/third.py"])
    assert p is not None and p.mode == "mapped" and p.tests == ["server/tests/test_third.py"]


def test_a_web_change_with_no_python_selection_keeps_todays_logic(tmp_path):
    assert mapped_plan(tmp_path, ["web/src/a.ts"]) is None


def test_a_test_check_gets_the_progress_file_the_plugin_and_the_callbacks(tmp_path):
    """#303: `MIFAL_PROGRESS_FILE` and the pytest plugin come through the env; the runner reads the file and the slot queue reports."""
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))])
        await run(h)
        (call, *_) = check_calls(h)
        assert call.progress_file is not None and call.progress_file.name == "progress.json"
        assert call.env["MIFAL_PROGRESS_FILE"] == str(call.progress_file)
        assert "-p mifal_progress" in call.env["PYTEST_ADDOPTS"]  # the bounded basetemp option may follow it
        assert call.on_progress is not None and call.on_queue is not None

    asyncio.run(main())


# ---- pytest's exit code 5: no test ran (#1498) ----------------------------------------------------------------


def ran_nothing_result(command: str = f"(cd server && {PYTEST} tests/test_mod.py)") -> Any:
    from mifal.schemas import CheckRunResult

    return CheckRunResult(status="fail", summary="Tests failed (exit code 5)", exit_code=5, duration_ms=1,
                          details={"command": command, "output_tail": "1 skipped in 0.01s"})


def test_exit_code_five_runs_the_whole_test_command_once_and_the_step_says_so(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))],
                 plan_checks={"run-tests.sh": [ran_nothing_result(), "pass"]})
        envs: list[dict[str, str]] = []
        original = h.checks.run

        async def spy(req):  # the same request object is rerun: keep a copy of each env
            if req.script.name == "run-tests.sh":
                envs.append(dict(req.env))
            return await original(req)

        h.checks.run = spy  # type: ignore[method-assign]
        rec = await run(h)
        assert len(envs) == 2
        assert "near" not in envs[0]["MIFAL_TEST_CMD"] and "tests/test_mod.py" in envs[0]["MIFAL_TEST_CMD"]
        # the second run gets the profile's own command (never what the script finds), perf tests left out, each part apart
        again = envs[1]["MIFAL_TEST_CMD"]
        assert "tests/test_mod.py" not in again and 'pytest -q -m "not perf"' in again and "npm test" in again
        assert "$MIFAL_NO_TEST_FILE" in again and envs[1]["MIFAL_NO_TEST_FILE"].endswith("no-test-ran.txt")
        assert "MIFAL_SELECTED_TESTS" not in envs[1]
        step = steps(rec, "Run tests")[0]
        assert step.summary.startswith("No test ran near the change: "), step.summary
        assert "whole test command ran instead" in step.summary and "Tests passed" not in step.summary

    asyncio.run(main())


def test_exit_code_five_twice_is_a_skipped_step_not_a_pass_and_not_a_failure(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))],
                 plan_checks={"run-tests.sh": [ran_nothing_result(), ran_nothing_result("uv run pytest -q")]})
        rec = await run(h)
        assert len(check_calls(h)) == 2
        step = steps(rec, "Run tests")[0]
        assert step.summary.startswith("No test ran:") and "Tests passed" not in step.summary, step.summary
        assert step.status == "skipped" and rec.status != "failed", (step.status, rec.status)

    asyncio.run(main())


def test_a_real_failure_after_exit_code_five_still_fails_the_step(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))],
                 plan_checks={"run-tests.sh": [ran_nothing_result(), "fail"]})
        rec = await run(h)
        step = steps(rec, "Run tests")[0]
        assert step.status == "failed" or "failed" in step.summary, (step.status, step.summary)
        assert len(check_calls(h)) >= 2

    asyncio.run(main())


def test_a_change_with_only_an_opt_in_test_runs_nothing_here_and_says_why(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/tests/e2e/test_ui.py", "def test_ui(): pass\n"))])
        rec = await run(h)
        assert check_calls(h) == []
        step = steps(rec, "Run tests")[0]
        assert step.summary.startswith("No test ran: `server/tests/e2e/test_ui.py` is an opt-in test"), step.summary
        assert step.status == "skipped"

    asyncio.run(main())


def test_the_planner_leaves_an_opt_in_file_out_of_the_near_change_selection(tmp_path):
    write(tmp_path, {"server/tests/e2e/test_ui.py": "def test_ui(): pass\n"})
    p = plan(tmp_path, ["server/tests/e2e/test_ui.py", "server/tests/test_x.py"])
    assert p.mode == "narrowed" and p.tests == ["server/tests/test_x.py"]
    only = plan(tmp_path, ["server/tests/e2e/test_ui.py"])
    assert only.mode == "none" and only.note.startswith("No test ran: `server/tests/e2e/test_ui.py` is an opt-in test")


def test_a_part_of_the_whole_command_that_ran_no_test_is_named_and_the_others_still_run(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))],
                 plan_checks={"run-tests.sh": [ran_nothing_result(), "pass"]})
        original = h.checks.run

        async def spy(req):  # the tolerant command says `server` ran no test, and web passed
            if req.env.get("MIFAL_NO_TEST_FILE"):
                Path(req.env["MIFAL_NO_TEST_FILE"]).write_text("server\n")
            return await original(req)

        h.checks.run = spy  # type: ignore[method-assign]
        rec = await run(h)
        step = steps(rec, "Run tests")[0]
        assert "no test ran in `server`" in step.summary and "whole test command ran instead" in step.summary, step.summary
        assert step.status != "skipped" and step.summary.endswith(" · ok"), step.summary

    asyncio.run(main())


def test_when_every_part_of_the_whole_command_ran_no_test_the_step_is_skipped(tmp_path):
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], command=f"(cd server && {PYTEST}) && (cd tools && {PYTEST})",
                 plan_checks={"run-tests.sh": [ran_nothing_result(), "pass"]})
        original = h.checks.run

        async def spy(req):
            if req.env.get("MIFAL_NO_TEST_FILE"):
                Path(req.env["MIFAL_NO_TEST_FILE"]).write_text("server\ntools\n")
            return await original(req)

        h.checks.run = spy  # type: ignore[method-assign]
        rec = await run(h)
        step = steps(rec, "Run tests")[0]
        assert step.summary.startswith("No test ran:") and "Tests passed" not in step.summary, step.summary
        assert step.status == "skipped"

    asyncio.run(main())


def joined_result() -> Any:
    return ran_nothing_result(BOTH)


def test_a_joined_command_mifal_did_not_narrow_runs_again_with_each_part_tolerated(tmp_path):  # #1498
    """`local_tests: everything`: no MIFAL_TEST_CMD in the env; the script's own joined command ended with 5 at its first
    part, so the web part never ran. The command of the result is wrapped and run again."""
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything",
                 plan_checks={"run-tests.sh": [joined_result(), "pass"]})
        envs: list[dict[str, str]] = []
        original = h.checks.run

        async def spy(req):
            if req.script.name == "run-tests.sh":
                envs.append(dict(req.env))
                if req.env.get("MIFAL_NO_TEST_FILE"):
                    Path(req.env["MIFAL_NO_TEST_FILE"]).write_text("server\n")
            return await original(req)

        h.checks.run = spy  # type: ignore[method-assign]
        rec = await run(h)
        assert len(envs) == 2 and "MIFAL_TEST_CMD" not in envs[0]
        assert "npm test" in envs[1]["MIFAL_TEST_CMD"] and "$MIFAL_NO_TEST_FILE" in envs[1]["MIFAL_TEST_CMD"]
        step = steps(rec, "Run tests")[0]
        assert "No test ran in `server`" in step.summary, step.summary
        assert step.status != "skipped" and "Tests passed" not in step.summary

    asyncio.run(main())


def test_a_joined_command_that_ends_with_five_again_stays_a_failure(tmp_path):  # #1498
    """The script ignored the tolerant command (no part named, exit code 5 again): the parts after the first never ran,
    so the step must not become a pass."""
    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))], setting="everything",
                 plan_checks={"run-tests.sh": [joined_result(), joined_result()]})
        rec = await run(h)
        step = steps(rec, "Run tests")[0]
        assert step.status == "failed" and "No test ran" not in step.summary, (step.status, step.summary)
        assert len(check_calls(h)) >= 2

    asyncio.run(main())


def test_a_failing_trial_of_a_new_part_after_exit_code_five_is_not_a_skipped_step(tmp_path, monkeypatch):  # #1498
    from mifal.runtime import part_step

    from mifal.schemas import RepoProfile

    async def one_part(ex, kind, step_dir, check_env, changed=None):
        return part_step.PartsCtx(kind, [], RepoProfile(status="unverified"), None, step_dir, BOTH, "widgets") if kind == "test" else None

    async def failing_extras(ex, ctx, check_env, use_slot):  # the trial of a new part's tests failed; none of them ran
        return part_step.Extra(status="fail", summary="Tests failed: go/ (Go) (`go test ./...`): exit 1")

    monkeypatch.setattr(part_step, "context", one_part)
    monkeypatch.setattr(part_step, "run_extras", failing_extras)

    async def main() -> None:
        h = make(tmp_path, [coder(("server/src/app/mod.py", "X = 2\n"))],
                 plan_checks={"run-tests.sh": [ran_nothing_result(), ran_nothing_result("uv run pytest -q")]})
        rec = await run(h)
        step = steps(rec, "Run tests")[0]
        assert step.outcome == "fail" and step.status == "failed", (step.outcome, step.status, step.summary)

    asyncio.run(main())
