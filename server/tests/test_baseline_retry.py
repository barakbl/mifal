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
