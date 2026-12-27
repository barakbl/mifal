"""#1373: the run's GitHub CI step reads the `stability` job's report once the required checks are green: a changed test that is
not stable goes back to the Coder, an older one goes to the flaky registry, anything unreadable changes nothing."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness
from timing import StillClock

from mifal import flaky, merge_ci
from mifal.runtime import ci_node
from mifal.runtime.ports import GhCheck
from mifal.schemas import StepRecord

HEAD = "a1" * 20
BASE = "b2" * 20
URL = "https://github.com/acme/widgets/actions/runs/77/job/1"
CHANGED = "tests/test_new.py::test_racy"
OLDER = "tests/test_old.py::test_old"
NEW_SRC = "def test_racy():\n    assert 1\n"
OLD_SRC = "def helper():\n    return 1\n\n\ndef test_old():\n    assert helper()\n"


@pytest.fixture(autouse=True)
def still_clock(monkeypatch) -> StillClock:
    clock = StillClock()
    monkeypatch.setattr(ci_node, "_clock", clock.monotonic)
    monkeypatch.setattr(ci_node, "_sleep", clock.sleep)
    return clock


def report(*failures: str, complete: bool = True, seed: int | None = 4242) -> str:
    rows = [{"nodeid": t, "run": 3, "mode": "plain", "text": f"E   lost the race in {t}"} for t in failures]
    return json.dumps({"files": ["tests/test_new.py"], "runs": 5, "chaos_delay": 0.3, "complete": complete, "seed": seed,
                       "failures": rows})


class Gh:
    """The fake GitHub with a scripted `list_checks` and the stability artifact."""

    def __init__(self, real, states: list[str], artifact: str | None) -> None:
        self.real, self.states, self.artifact = real, list(states), artifact
        self.listed = 0
        self.reports: list[tuple[int, str]] = []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def list_checks(self, head):
        state = self.states[min(self.listed, len(self.states) - 1)]
        self.listed += 1
        return [GhCheck(name="test", state="success", url=URL), GhCheck(name="stability", state=state, url=URL)]  # type: ignore[arg-type]

    def run_report(self, run_id, artifact):
        self.reports.append((run_id, artifact))
        return self.artifact


class Git:
    """`show_file` from a table of (ref, path) -> text."""

    def __init__(self, real, files: dict[tuple[str, str], str]) -> None:
        self.real, self.files = real, files

    def __getattr__(self, name):
        return getattr(self.real, name)

    def fetch(self, *a, **k):
        return None

    def merge_base(self, *a, **k):
        return BASE

    def show_file(self, ref, path, cwd=None):
        return self.files.get((ref, path))


async def gate(h: Harness, monkeypatch, tmp_path: Path, *, states=("success",), artifact: str | None = None, files=None,
               rounds: int = 0, coder: bool = True, with_job: bool = True):
    files = files if files is not None else {(HEAD, "server/tests/test_new.py"): NEW_SRC, (HEAD, "server/tests/test_old.py"): OLD_SRC,
                                             (BASE, "server/tests/test_old.py"): OLD_SRC.replace("assert helper()", "assert helper()")}
    gh = Gh(h.gh, list(states), artifact)
    env = dataclasses.replace(h.rt._exec_env(), ports=SimpleNamespace(github=gh, git=Git(h.ports.git, files)))
    written: list = []
    monkeypatch.setattr(ci_node, "_write", lambda ex, step, result: written.append(result))
    events: list[tuple[str, str]] = []
    record = SimpleNamespace(ticket="5", seq=1, ci_reruns={}, ci_open=[], ci_signatures={}, worktree="wt", base_branch="main", base_sha=BASE, stability_rounds=rounds)
    ex = SimpleNamespace(record=record, env=env, _event=lambda kind, msg, **k: events.append((kind, msg)), _save=lambda *a, **k: None,
                         _fail_coder=lambda node_id: (SimpleNamespace(id="coder"), None) if coder else None,
                         _node_change={}, _uncounted_fail=None)
    step = StepRecord(id="08-github-ci", node_id="ci", index=8, node_type="check", node_name="GitHub CI")
    checks = [GhCheck(name="test", state="success", url=URL)] + ([GhCheck(name="stability", state=states[0], url=URL)] if with_job else [])  # type: ignore[arg-type]

    async def read(ex_, head, prior):
        return merge_ci.ReportRead(merge_ci.CiScan())

    monkeypatch.setattr(ci_node, "_read", read)
    outcome = await ci_node._green(ex, step, 12, HEAD, HEAD, {}, checks)
    return SimpleNamespace(outcome=outcome, ex=ex, step=step, gh=gh, events=events, written=written, record=record)


def run(coro):
    return asyncio.run(coro)


def test_a_changed_test_that_is_not_stable_goes_to_the_coder_with_its_text_and_seed(tmp_path, monkeypatch):
    async def main():
        out = await gate(Harness(tmp_path), monkeypatch, tmp_path, artifact=report(CHANGED))
        assert out.outcome == "fail" and out.record.stability_rounds == 1 and out.ex._uncounted_fail == "08-github-ci"
        change = out.ex._node_change["coder"]
        assert CHANGED in change and "lost the race in" in change and "run 3" in change and "--chaos-seed 4242" in change
        result = out.written[0]
        assert result.status == "fail" and result.failed_tests == [CHANGED] and result.details["seed"] == 4242
        assert "lost the race" in result.details["failing"][0]["message"]
        assert out.gh.reports == [(77, merge_ci.STABILITY_REPORT)]

    run(main())


def test_the_coders_text_has_the_flaky_section_when_the_repo_has_a_test_command(tmp_path, monkeypatch):
    from mifal import flaky
    from mifal.profile import save_profile
    from mifal.runtime import flaky_section
    from mifal.schemas import RepoProfile, VerifiedCommand

    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED))  # no profile: no test command, no section
        assert flaky_section.TITLE not in out.ex._node_change["coder"]
        save_profile(h.project, RepoProfile(status="verified", commands={"test": VerifiedCommand(kind="test", command="pytest -q")}))
        flaky.record_flake(h.engine, "tests/a.py::test_old", pr=1, head="a", run_url="", source="retry")
        flaky.set_fix_ticket(h.engine, "tests/a.py::test_old", 9)
        flaky.mark_fixed(h.engine, 9, cause=lambda: "A random pick was unlucky.")
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED))
        change = out.ex._node_change["coder"]
        assert change.endswith(flaky_section.for_repo(h.project, h.engine))
        assert flaky_section.TITLE in change and "A random pick was unlucky." in change and "Do not skip, retry or loosen" in change

    run(main())


def test_an_older_test_in_a_changed_file_goes_to_the_registry_and_the_step_goes_on(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(OLDER))
        assert out.outcome == "pass" and out.ex._node_change == {} and out.record.stability_rounds == 0
        occ = flaky.occurrences(flaky.get(h.engine, OLDER))
        assert [o["source"] for o in occ] == ["stability"]
        assert out.step.ci_flaky == [OLDER] and "1 flaky test recorded" in out.step.summary

    run(main())


def test_a_test_whose_own_code_is_unchanged_is_older_even_when_a_helper_changed(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        files = {(HEAD, "server/tests/test_old.py"): OLD_SRC, (BASE, "server/tests/test_old.py"): OLD_SRC.replace("return 1", "return 2")}
        out = await gate(h, monkeypatch, tmp_path, artifact=report(OLDER), files=files)
        assert out.outcome == "pass" and flaky.get(h.engine, OLDER) is not None

    run(main())


def test_a_changed_test_and_an_older_one_together_go_to_the_coder_and_the_older_to_the_registry(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED, OLDER))
        assert out.outcome == "fail" and out.written[0].failed_tests == [CHANGED]
        assert flaky.get(h.engine, OLDER) is not None and flaky.get(h.engine, CHANGED) is None

    run(main())


def test_many_older_failures_look_like_an_environment_problem_and_none_is_recorded(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        ids = [f"tests/test_many.py::test_n{i}" for i in range(flaky.OVERLOAD_RETRIES + 1)]
        src = "".join(f"def test_n{i}():\n    assert 1\n\n\n" for i in range(len(ids)))
        files = {(HEAD, "server/tests/test_many.py"): src, (BASE, "server/tests/test_many.py"): src}
        out = await gate(h, monkeypatch, tmp_path, artifact=report(*ids), files=files)
        assert out.outcome == "pass" and out.step.ci_flaky == []
        assert all(flaky.get(h.engine, t) is None for t in ids)
        assert any(kind == "warning" and "environment problem" in msg for kind, msg in out.events)

    run(main())


@pytest.mark.parametrize("artifact", [None, "not json", "[]", report(CHANGED, complete=False), report(complete=True)])
def test_a_missing_unreadable_incomplete_or_clean_report_changes_nothing(tmp_path, monkeypatch, artifact):
    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=artifact)
        assert out.outcome == "pass" and out.ex._node_change == {} and out.record.stability_rounds == 0
        assert flaky.get(h.engine, CHANGED) is None and "stability" not in out.step.summary

    run(main())


def test_a_job_that_fails_without_a_report_changes_nothing(tmp_path, monkeypatch):
    async def main():
        out = await gate(Harness(tmp_path), monkeypatch, tmp_path, states=("failure",), artifact=None)
        assert out.outcome == "pass"

    run(main())


def test_a_late_job_is_waited_for_five_minutes_and_then_left_alone(tmp_path, monkeypatch, still_clock):
    async def main():
        still_clock.go()  # the waits pass
        out = await gate(Harness(tmp_path), monkeypatch, tmp_path, states=("pending",), artifact=report(CHANGED))
        assert out.outcome == "pass" and out.gh.reports == [] and out.gh.listed >= 1
        assert any("still running" in msg for _kind, msg in out.events)

    run(main())


def test_a_job_that_ends_while_the_step_waits_is_read(tmp_path, monkeypatch):
    async def main():
        out = await gate(Harness(tmp_path), monkeypatch, tmp_path, states=("pending", "pending", "success"), artifact=report(CHANGED))
        assert out.outcome == "fail" and out.gh.listed == 3

    run(main())


def test_a_repo_without_the_job_does_not_wait_or_ask(tmp_path, monkeypatch):
    async def main():
        out = await gate(Harness(tmp_path), monkeypatch, tmp_path, artifact=report(CHANGED), with_job=False)
        assert out.outcome == "pass" and out.gh.listed == 0 and out.gh.reports == []

    run(main())


def test_after_two_coder_rounds_the_run_goes_on_with_a_warning_and_the_test_is_recorded(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED), rounds=2)
        assert out.outcome == "pass" and out.ex._node_change == {} and out.record.stability_rounds == 2
        assert [o["source"] for o in flaky.occurrences(flaky.get(h.engine, CHANGED))] == ["stability"]
        assert any(kind == "warning" and "still not stable" in msg for kind, msg in out.events)
        assert "1 changed test still not stable" in out.step.summary

    run(main())


def test_the_third_round_is_never_sent(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        first = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED), rounds=0)
        second = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED), rounds=1)
        third = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED), rounds=2)
        assert [first.outcome, second.outcome, third.outcome] == ["fail", "fail", "pass"]

    run(main())


def test_without_a_coder_after_the_step_the_changed_test_is_recorded_and_the_step_goes_on(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED), coder=False)
        assert out.outcome == "pass" and flaky.get(h.engine, CHANGED) is not None

    run(main())


def test_an_error_while_judging_changes_nothing(tmp_path, monkeypatch):
    async def main():
        def broken(*a, **k):
            raise RuntimeError("boom")

        h = Harness(tmp_path)
        monkeypatch.setattr(ci_node.stability, "parse", broken)
        out = await gate(h, monkeypatch, tmp_path, artifact=report(CHANGED))
        assert out.outcome == "pass"

    run(main())
