"""#383: a failing base result is retried on its failing ids only; ids that pass are flakes, ids that fail twice are
base failures (and stored as a really red base)."""

from __future__ import annotations

import asyncio

from test_phase6_profile import brepo, ports  # noqa: F401  (fixture and helper)

from mifal import profile
from mifal.runtime.baseline import BaselineService
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import CheckRequest
from mifal.schemas import CheckRunResult, RepoProfile, VerifiedCommand


def failed(*ids: str) -> CheckRunResult:
    return CheckRunResult(status="fail", summary="Tests failed (exit code 1)", exit_code=1, failed_tests=list(ids))


def passed() -> CheckRunResult:
    return CheckRunResult(status="pass", summary="ok", exit_code=0, failed_tests=[])


class Scripted:
    """The check runner: one scripted result per call."""

    def __init__(self, *results: CheckRunResult) -> None:
        self.results, self.calls = list(results), []

    async def run(self, req: CheckRequest) -> CheckRunResult:
        self.calls.append(req)
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def service(project, git, checks, test_command="pytest -q"):
    if test_command:
        profile.save_profile(project, RepoProfile(
            status="unverified", commands={"test": VerifiedCommand(kind="test", command=test_command)}))
    flakes, reds = [], []
    svc = BaselineService(project, ports(git, checks), RuntimePaths(project),
                          on_flakes=lambda sha, ids: flakes.append((sha, ids)), on_red=lambda sha, ids: reds.append((sha, ids)))
    return svc, flakes, reds


def get(svc, project, sha):
    h = profile.script_hash(project.checks_dir / "bad.sh")
    return asyncio.run(svc.get(sha, "bad.sh", h, env={}, timeout_s=30)), h


def test_an_id_that_passes_on_the_second_try_is_cached_as_a_pass_and_a_flake(brepo):
    project, git, bad, good = brepo
    checks = Scripted(failed("tests/t.py::a", "tests/t.py::b"), failed("tests/t.py::b"))
    svc, flakes, reds = service(project, git, checks)
    result, h = get(svc, project, good)
    assert result.status == "fail" and result.failed_tests == ["tests/t.py::b"]  # b failed twice
    assert flakes == [(good, ["tests/t.py::a"])] and reds == [(good, ["tests/t.py::b"])]
    assert len(checks.calls) == 2
    assert checks.calls[1].env["MIFAL_TEST_CMD"].endswith("tests/t.py::b")  # only the failing ids run again
    assert svc.red_ids(good) == ["tests/t.py::b"]


def test_all_ids_passing_on_the_retry_cache_a_pass(brepo):
    project, git, bad, good = brepo
    checks = Scripted(failed("tests/t.py::a"), passed())
    svc, flakes, reds = service(project, git, checks)
    result, h = get(svc, project, good)
    assert result.status == "pass" and result.failed_tests == [] and result.error is None
    assert flakes == [(good, ["tests/t.py::a"])] and reds == [(good, [])]  # the empty call clears the commit
    assert svc.cached(good, "bad.sh", h).status == "pass" and svc.red_ids(good) == []


def test_ids_that_fail_twice_are_cached_as_base_failures(brepo):
    project, git, bad, good = brepo
    checks = Scripted(failed("tests/t.py::a"), failed("tests/t.py::a"))
    svc, flakes, reds = service(project, git, checks)
    result, h = get(svc, project, good)
    assert result.status == "fail" and result.failed_tests == ["tests/t.py::a"]
    assert flakes == [] and reds == [(good, ["tests/t.py::a"])]


def test_no_command_that_can_be_narrowed_keeps_the_first_result(brepo):
    project, git, bad, good = brepo
    checks = Scripted(failed("tests/t.py::a"))
    svc, flakes, reds = service(project, git, checks, test_command="npm test")
    result, h = get(svc, project, good)
    assert result.status == "fail" and len(checks.calls) == 1 and flakes == []
    assert all(not ids for _, ids in reds) and svc.red_ids(good) == []  # never retried: one failure is not "failed twice"


def test_a_retry_that_errors_does_not_make_the_base_red(brepo):
    project, git, bad, good = brepo
    checks = Scripted(failed("tests/t.py::a"), CheckRunResult(status="fail", summary="x", error="boom"))
    svc, flakes, reds = service(project, git, checks)
    result, h = get(svc, project, good)
    assert result.status == "fail" and flakes == [] and all(not ids for _, ids in reds) and svc.red_ids(good) == []


def test_a_lint_baseline_does_not_wait_behind_a_locked_test_baseline(brepo):
    project, git, bad, good = brepo
    checks = Scripted(passed())
    svc, _, _ = service(project, git, checks)
    h = profile.script_hash(project.checks_dir / "bad.sh")

    async def go():
        assert await svc.get(good, "bad.sh", h, env={}, timeout_s=30)  # sets the worktree up at `good`
        svc.cached = lambda *a: None  # force a compute below
        async with svc._lock:  # a test baseline holds the lock while it waits for a slot
            return await asyncio.wait_for(svc.get(good, "bad.sh", h, env={}, timeout_s=30, use_slot=False), 30)

    assert asyncio.run(go()).status == "pass" and len(checks.calls) == 2 and checks.calls[1].use_slot is False


def test_a_setup_at_another_sha_waits_for_a_running_lint_baseline(brepo):
    project, git, bad, good = brepo
    svc, _, _ = service(project, git, Scripted(passed()))
    h = profile.script_hash(project.checks_dir / "bad.sh")

    async def go():
        assert await svc.get(good, "bad.sh", h, env={}, timeout_s=30)
        svc._unlocked += 1  # a lint run is in the worktree without the lock
        svc._unlocked_done.clear()
        setup = asyncio.create_task(svc.get(bad, "bad.sh", h, env={}, timeout_s=30))
        for _ in range(20):
            await asyncio.sleep(0)
        assert svc._ready_sha is None and not setup.done()  # the switch to `bad` has not happened yet
        svc._unlocked -= 1
        svc._unlocked_done.set()
        await setup
        return svc._ready_sha

    assert asyncio.run(go()) == bad


def test_a_base_run_that_ran_no_test_is_unavailable_and_not_cached(brepo):
    """#1498: pytest's exit code 5 on the base commit says nothing about the base: not "fail", not "pass", not kept."""
    project, git, bad, good = brepo
    nothing = CheckRunResult(status="fail", summary="Tests failed (exit code 5)", exit_code=5,
                             details={"command": "pytest -q", "output_tail": "1 skipped in 0.01s"})
    svc, flakes, reds = service(project, git, Scripted(nothing))
    result, h = get(svc, project, good)
    assert result is None and svc.cached(good, "bad.sh", h) is None
    assert flakes == [] and reds == []
