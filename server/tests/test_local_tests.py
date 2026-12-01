"""#302: the Run tests step runs the tests near the change when the repo says so; CI runs the full suite."""

from __future__ import annotations

import asyncio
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
    assert p.env_cmd == f"(cd server && {PYTEST} tests/test_mod.py)"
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


def test_the_selection_is_capped_at_40_and_keeps_own_and_failed_tests(tmp_path):
    files = {"server/src/app/big.py": "Z = 1\n", "server/tests/test_own.py": "def test_o(): pass\n",
             "server/tests/test_failed.py": "def test_f(): pass\n"}
    for i in range(60):
        files[f"server/tests/test_imp{i:02d}.py"] = "from app import big\n"
    write(tmp_path, files)
    sel = targeted_tests.select_near_change(
        tmp_path, ["server/src/app/big.py", "server/tests/test_own.py"], ["tests/test_failed.py"])
    assert len(sel.tests) == 40 and sel.limited
    assert "server/tests/test_own.py" in sel.tests and "server/tests/test_failed.py" in sel.tests
    p = local_tests.plan_local_tests(tmp_path, ["server/src/app/big.py"], [], PYTEST, [], True)
    assert len(p.tests) == 40 and "(40 of 60 mapped)" in p.note


@pytest.mark.parametrize("path,why", [
    ("server/tests/conftest.py", "`server/tests/conftest.py` changed"),
    ("server/tests/api_helpers.py", "`server/tests/api_helpers.py` changed"),
    ("web/package-lock.json", "`web/package-lock.json` changed"),
    ("server/uv.lock", "`server/uv.lock` changed"),
    ("server/pyproject.toml", "`server/pyproject.toml` changed"),
    ("web/package.json", "`web/package.json` changed"),
    ("web/vite.config.ts", "`web/vite.config.ts` changed"),
    (".github/workflows/ci.yml", "`.github/workflows/ci.yml` changed"),
])
def test_a_file_that_affects_every_test_runs_everything(tmp_path, path, why):
    p = plan(tmp_path, ["server/src/app/mod.py", path])
    assert p.mode == "everything" and p.env_cmd is None
    assert p.note == f"Ran everything: {why}"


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


def test_an_empty_selection_with_a_source_change_runs_everything(tmp_path):
    write(tmp_path, {"server/src/app/lonely.py": "L = 1\n"})
    p = plan(tmp_path, ["server/src/app/lonely.py"])
    assert p.mode == "everything" and p.note == "Ran everything: no tests were found for the changed files"


def test_a_docs_only_change_runs_no_tests(tmp_path):
    p = plan(tmp_path, ["docs/guide.md", "README.md"])
    assert p.mode == "none" and p.note == "Only docs changed: no tests run; CI runs the full suite"


def test_two_repos_with_different_commands(tmp_path):
    only_py = plan(tmp_path, ["server/src/app/mod.py"], command="python3 -m pytest -q")
    assert only_py.env_cmd == "python3 -m pytest -q server/tests/test_mod.py"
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
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py)"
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
    ("server/tests/conftest.py", {}, "`server/tests/conftest.py` changed"),
    ("server/tests/api_helpers.py", {}, "`server/tests/api_helpers.py` changed"),
    ("web/package-lock.json", {}, "`web/package-lock.json` changed"),
    ("server/pyproject.toml", {}, "`server/pyproject.toml` changed"),
    ("server/src/app/mod.py", {"ci": False}, "the repo has no CI check on pull requests"),
    ("server/src/app/mod.py", {"merge": False}, "the merge manager is off, so nothing waits for CI before a merge"),
    ("server/src/app/mod.py", {"command": "make test"}, "the test command cannot be narrowed"),
    ("server/src/app/lonely.py", {}, "no tests were found for the changed files"),
])
def test_each_run_everything_case_names_its_reason(tmp_path, path, kw, reason):
    async def main() -> None:
        h = make(tmp_path, [coder((path, "Q = 2\n"))], **kw)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert "MIFAL_TEST_CMD" not in call.env
        assert steps(rec, "Run tests")[0].summary.endswith(f"Ran everything: {reason}")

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


def test_the_tests_that_failed_last_time_run_again_and_the_baseline_gets_the_same_command(tmp_path):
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
        assert base.envs and base.envs[0]["MIFAL_TEST_CMD"] == first.env["MIFAL_TEST_CMD"]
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
        assert base.envs[0]["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_mod.py)"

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
