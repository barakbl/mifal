"""#472: Run tests shows what it waits for while the baseline runs, asks main's CI first, runs only the failed tests
on the base, and stops a slow baseline."""

from __future__ import annotations

import asyncio
import itertools

import pytest
from engine_stubs import wait_for
from test_phase6_runtime import StubBaseline, failing, harness, run, set_profile, steps

from mifal.runtime import executor, progress
from mifal.runtime.baseline import BASELINE_TICKET
from mifal.runtime.main_ci import MainCi
from mifal.runtime.ports import GhCheck
from mifal.schemas import VerifiedCommand

RUN_ID = 77


def report(*cases: tuple[str, bool]) -> str:
    """A JUnit report: (`file::name`, failed)."""
    rows = []
    for tid, bad in cases:
        path, name = tid.split("::")
        rows.append(f'<testcase classname="x" name="{name}" file="{path}">' + ("<failure>boom</failure>" if bad else "") + "</testcase>")
    return f'<testsuites><testsuite name="s">{"".join(rows)}</testsuite></testsuites>'


def seed_ci(h, *cases: tuple[str, bool], state: str = "success", with_report: bool = True) -> str:
    sha = h.git.rev_parse("origin/main")
    h.gh.set_checks(sha, [GhCheck(name="server", state=state, url=f"https://x/actions/runs/{RUN_ID}/job/1", completed_at="t")])
    if with_report:
        h.gh.set_run_report(RUN_ID, "server-junit", report(*cases))
    return sha


def narrow(h) -> None:
    set_profile(h, commands={"test": VerifiedCommand(kind="test", command="pytest -q")})


class Local(StubBaseline):
    """The local baseline: records the env of every run."""

    def __init__(self, result=None) -> None:
        super().__init__(result)
        self.envs: list[dict[str, str]] = []

    async def get(self, base_sha, check_path, script_hash, *, env, timeout_s, use_slot=True):
        self.envs.append(env)
        return await super().get(base_sha, check_path, script_hash, env=env, timeout_s=timeout_s, use_slot=use_slot)


def with_ci(local: StubBaseline) -> StubBaseline:
    local.main_ci = MainCi()  # type: ignore[attr-defined]
    return local


def _setup(tmp_path, base, *, ids=("README.md::a", "README.md::b")):
    h = harness(tmp_path, {"run-tests.sh": [failing(*ids), "pass"]}, baseline=base)
    narrow(h)
    return h


# --- main's CI -------------------------------------------------------------------------------------------------------


def test_a_green_main_ci_skips_the_local_baseline(tmp_path):
    async def main():
        local = with_ci(Local())
        h = _setup(tmp_path, local)
        seed_ci(h, ("README.md::a", False), ("README.md::b", False), ("README.md::c", False))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = steps(h.record(n), "Run tests")[0]
        assert local.calls == []  # the CI answered: nothing ran on the base
        assert first.baseline is not None and first.baseline.source == "ci" and first.baseline.status == "pass"
        assert first.failure_category == "code" and first.new_failed_tests == []
        assert steps(h.record(n), "Coder")  # the failures are the branch's: the Coder gets them
        await h.rt.stop()

    run(main())


def test_a_red_main_ci_gives_its_failed_ids(tmp_path):
    async def main():
        local = with_ci(Local())
        h = _setup(tmp_path, local)
        seed_ci(h, ("README.md::a", True), ("README.md::b", False))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = steps(h.record(n), "Run tests")[0]
        assert local.calls == []
        assert first.base_failed_tests == ["README.md::a"] and first.new_failed_tests == ["README.md::b"]
        assert first.baseline.status == "fail" and first.baseline.failed_tests == ["README.md::a"]
        await h.rt.stop()

    run(main())


def test_ids_the_ci_does_not_list_run_locally_and_only_those(tmp_path):
    async def main():
        local = with_ci(Local(failing("README.md::b")))
        h = _setup(tmp_path, local)
        seed_ci(h, ("README.md::a", False))  # b is not in main's suite
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert len(local.envs) == 1
        cmd = local.envs[0]["MIFAL_TEST_CMD"]
        assert "README.md::b" in cmd and "README.md::a" not in cmd
        first = steps(h.record(n), "Run tests")[0]
        assert first.base_failed_tests == ["README.md::b"] and first.new_failed_tests == ["README.md::a"]
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("kind", ["pending", "no_report"])
def test_a_ci_without_an_answer_falls_back_to_the_local_baseline(tmp_path, kind):
    async def main():
        local = with_ci(Local(failing("README.md::a")))
        h = _setup(tmp_path, local)
        seed_ci(h, ("README.md::a", False), state="pending" if kind == "pending" else "success", with_report=kind == "pending")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert len(local.envs) == 1
        assert steps(h.record(n), "Run tests")[0].baseline.source == "local"
        await h.rt.stop()

    run(main())


def test_only_the_failed_ids_that_exist_on_the_base_run_there(tmp_path):
    async def main():
        local = Local(failing("README.md::a"))
        h = _setup(tmp_path, local, ids=("README.md::a", "tests/test_new.py::z"))  # the second file is new on the branch
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        cmd = local.envs[0]["MIFAL_TEST_CMD"]
        assert cmd.startswith("pytest -q ") and "README.md::a" in cmd and "test_new" not in cmd
        assert steps(h.record(n), "Run tests")[0].new_failed_tests == ["tests/test_new.py::z"]
        await h.rt.stop()

    run(main())


def test_ids_that_are_all_new_on_the_branch_run_nothing_on_the_base(tmp_path):
    async def main():
        local = Local(failing("README.md::a"))
        h = _setup(tmp_path, local, ids=("tests/test_new.py::z",))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert local.calls == []
        assert steps(h.record(n), "Coder")
        await h.rt.stop()

    run(main())


def test_main_ci_answer_matches_ids_with_a_path_prefix(tmp_path):
    async def main():
        h = harness(tmp_path)
        sha = seed_ci(h, ("tests/t.py::a", True), ("tests/t.py::b", False))
        got = await MainCi().answer(h.gh, sha, ["server/tests/t.py::a", "tests/t.py::b", "tests/t.py::missing"])
        assert got is not None
        assert got.failed == ["server/tests/t.py::a"] and got.passed == ["tests/t.py::b"] and got.unknown == ["tests/t.py::missing"]
        assert await MainCi().answer(h.gh, "0" * 40, ["tests/t.py::a"]) is None  # no CI on that commit

    run(main())


# --- the wait --------------------------------------------------------------------------------------------------------


class Watched(StubBaseline):
    """A baseline that waits for a slot, runs, and reports counts; the test reads the step meanwhile."""

    def __init__(self, h, result) -> None:
        super().__init__(result)
        self.h, self.n, self.seen = h, 0, []

    def _step(self):
        return next((s for s in self.h.record(self.n).steps if s.node_name == "Run tests"), None)

    async def _until(self, text: str):
        await wait_for(lambda: (s := self._step()) is not None and text in s.summary and s.waiting_on is not None)
        s = self._step()
        self.seen.append((s.summary, s.waiting_on.model_copy()))

    async def get(self, base_sha, check_path, script_hash, *, env, timeout_s, use_slot=True):
        t = progress.begin(self.h.project.root, BASELINE_TICKET, 0, base_sha[:12], None)
        try:
            t.on_queue(2)
            await self._until("waiting for a test slot (2 ahead)")
            t.on_queue(None)
            t.on_progress({"done": 412, "total": 1180, "failed": 3})
            await self._until("412 of 1,180 tests")
        finally:
            progress.finish(self.h.project.root, BASELINE_TICKET, 0, base_sha[:12])
        return self.result


def test_the_step_shows_the_baseline_wait_with_counts_and_clears_it(tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "_poll_s", 0.01)

    async def main():
        base = Watched(None, failing("README.md::a"))
        h = _setup(tmp_path, base)
        base.h = h
        await h.rt.start()
        base.n = h.issue()
        await h.run_to_idle()
        (slot_summary, slot), (run_summary, running) = base.seen
        assert slot_summary.startswith("Tests done: 2 failed. Checking them on main (")
        assert slot.kind == "baseline" and slot.ahead == 2 and slot.sha and slot.since
        assert "412 of 1,180 tests" in run_summary and (running.done, running.total, running.failed) == (412, 1180, 3)
        assert running.ahead is None
        first = steps(h.record(base.n), "Run tests")[0]
        assert first.waiting_on is None and "Checking them on main" not in first.summary  # cleared when it ends
        await h.rt.stop()

    run(main())


class Hangs(StubBaseline):
    def __init__(self) -> None:
        super().__init__(None)
        self.cancelled = False

    async def get(self, *a, **kw):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def test_the_limit_stops_a_slow_baseline_and_the_run_goes_back_to_the_coder(tmp_path, monkeypatch):
    ticks = itertools.count(0, 700)  # a fake clock: every look at it is 700 s later; the limit is 20 min
    monkeypatch.setattr(executor, "_clock", lambda: float(next(ticks)))
    monkeypatch.setattr(executor, "_poll_s", 0.01)

    async def main():
        base = Hangs()
        h = _setup(tmp_path, base)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        first = steps(rec, "Run tests")[0]
        assert base.cancelled
        assert first.baseline.timed_out and first.baseline.status == "unavailable"
        assert first.failure_category == "code" and first.waiting_on is None
        assert "no baseline: it took over 20 min" in first.summary
        assert first.outcome == "fail" and steps(rec, "Coder")  # the failures are the branch's: back to the Coder
        assert rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_the_baseline_limit_is_a_global_setting_of_20_minutes():
    from pydantic import ValidationError

    from mifal.schemas.settings import GlobalSettings, RepoSettings
    from mifal.settings import effective_settings

    assert GlobalSettings().baseline_timeout_min == 20
    assert effective_settings(GlobalSettings(baseline_timeout_min=5), RepoSettings()).baseline_timeout_min == 5
    with pytest.raises(ValidationError):
        GlobalSettings(baseline_timeout_min=0)
