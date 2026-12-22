"""Test time in the merge stage and the base-branch recorder (docs/ci.md): a PR that adds too much gets one comment per
head and a line on the stage record, the merge is never blocked, and the base head's durations are stored once per
commit. Fake GitHub; nothing touches the real ~/.mifal."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    eventually, fake, merge_manager, merge_on, merge_started, outcome_of, seed, set_state, sha_of, stage_of,
    wait_for_stages, waits,
)

from mifal import base_health, merge_ci, merge_stage, test_time
from mifal.runtime import junit
from mifal.runtime.ports import GhCheck
from mifal.schemas import MergeRules


def report(cases: list[tuple[str, str, float]]) -> str:
    body = "".join(f'<testcase classname="{c}" name="{n}" time="{t}"/>' for c, n, t in cases)
    return f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{body}</testsuite></testsuites>'


BASE = [("tests.test_a", "t1", 10.0), ("tests.test_b", "t2", 5.0)]


def url(run: int) -> str:
    return f"https://github.com/acme/widgets/actions/runs/{run}/job/1"


def engine(live):
    return ctx_of(live).engine


def store_base(live) -> None:
    test_time.record(engine(live), "basesha", junit.parse_times(report(BASE)))


def running(live, number: int, run: int, cases) -> int:
    pr = seed(live, number, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending", url=url(run))])
    set_state(live, pr, "unstable")
    if cases is not None:
        fake(live).set_run_report(run, merge_ci.TEST_REPORT, report(cases))
    return pr


def green(live, pr: int) -> None:
    fake(live).set_check_state(sha_of(live, pr), "test", "success")
    set_state(live, pr, "clean")


def warnings(live, pr: int) -> list[str]:
    state = fake(live)._state
    bodies = [c.body for c in state.pr_comments.get(str(pr), [])]
    bodies += [c.body for i in state.issues if i.number == pr for c in i.comments]
    return [b for b in bodies if b.startswith("<!-- mifal:test-time:")]


@pytest.fixture(autouse=True)
def no_grace(monkeypatch):
    monkeypatch.setattr(merge_stage, "RERUN_GRACE_S", 0.0)


def run_to_merge(live, number: int, run: int, cases) -> int:
    pr = running(live, number, run, cases)
    assert outcome_of(live, number)["outcome"] == "merging"
    green(live, pr)
    wait_for_stages(live)
    return pr


def test_a_pr_over_the_budget_gets_one_comment_and_still_merges(live, waits):
    store_base(live)
    pr = run_to_merge(live, 301, 3001, [("tests.test_a", "t1", 44.0), ("tests.test_b", "t2", 5.0)])
    assert fake(live).get_pr(pr).state == "merged"  # the warning never blocks
    found = warnings(live, pr)
    assert len(found) == 1 and "Adds 34 s of tests" in found[0] and "not blocked" in found[0]
    assert found[0].startswith(f"<!-- mifal:test-time:{sha_of(live, pr)[:7]} -->")
    record = stage_of(live, 301)
    assert record["test_time"] == {"added_s": 34.0, "budget_s": 20, "slow": []}


def test_a_new_test_over_five_seconds_is_named(live, waits):
    store_base(live)
    pr = run_to_merge(live, 302, 3002, [*BASE, ("tests.test_a", "test_heavy", 6.0)])
    found = warnings(live, pr)
    assert len(found) == 1 and "tests/test_a.py::test_heavy" in found[0]
    assert stage_of(live, 302)["test_time"]["slow"] == ["tests/test_a.py::test_heavy"]


def test_a_pr_under_both_limits_gets_no_comment(live, waits):
    store_base(live)
    pr = run_to_merge(live, 303, 3003, [("tests.test_a", "t1", 20.0), ("tests.test_b", "t2", 5.0)])
    assert fake(live).get_pr(pr).state == "merged"
    assert warnings(live, pr) == [] and "test_time" not in stage_of(live, 303)


def test_the_budget_is_a_repo_setting(live, waits):
    store_base(live)
    merge_manager.set_rules(engine(live), "default", MergeRules(test_time_budget_s=5))
    pr = run_to_merge(live, 304, 3004, [("tests.test_a", "t1", 20.0), ("tests.test_b", "t2", 5.0)])
    assert len(warnings(live, pr)) == 1
    assert stage_of(live, 304)["test_time"]["budget_s"] == 5


def test_a_repo_without_a_junit_artifact_changes_nothing(live, waits):
    store_base(live)
    pr = run_to_merge(live, 305, 3005, None)
    assert fake(live).get_pr(pr).state == "merged" and warnings(live, pr) == []


def test_without_a_stored_base_there_is_no_warning(live, waits):
    pr = run_to_merge(live, 306, 3006, [("tests.test_a", "t1", 400.0)])
    assert fake(live).get_pr(pr).state == "merged" and warnings(live, pr) == []


def test_the_comment_is_once_per_head(live, waits):
    store_base(live)
    pr = running(live, 307, 3007, [("tests.test_a", "t1", 44.0)])
    head = sha_of(live, pr)
    stage = None

    class S:  # the parts of the stage that `_test_time` uses
        test_time = None
        req = type("R", (), {"pr": pr, "number": 307})()
        engine = engine(live)
        hub = fake(live)
        rt = None

        async def _rules(self):
            return MergeRules()

    stage = S()
    import asyncio

    recovery = merge_ci.CiRecovery(stage)  # type: ignore[arg-type]
    text = report([("tests.test_a", "t1", 44.0)])
    asyncio.run(recovery._test_time(head, text))
    first = stage.test_time
    stage.test_time = None
    asyncio.run(recovery._test_time(head, text))  # a retry of the same head: the line stays, no second comment
    assert first is not None and stage.test_time == first
    assert len(warnings(live, pr)) == 1
    asyncio.run(recovery._test_time("f" * 40, text))  # a new head: one more
    assert len(warnings(live, pr)) == 2


# ---- recording from the base branch -------------------------------------------------------------------------


def base_run(live, state: str = "success", run: int = 9001) -> str:
    sha = fake(live).get_ref_sha("main")
    fake(live).set_checks(sha, [GhCheck(name="test", state=state, url=url(run))])
    return sha


def test_the_base_head_durations_are_stored_once(live):
    sha = base_run(live)
    fake(live).set_run_report(9001, merge_ci.TEST_REPORT, report(BASE))
    rules = MergeRules()
    base_health.evaluate(fake(live), engine(live), rules)
    assert test_time.base(engine(live)).files == {"tests/test_a.py": 10.0, "tests/test_b.py": 5.0}
    fake(live).set_run_report(9001, merge_ci.TEST_REPORT, report([("tests.test_a", "t1", 99.0)]))
    base_health.evaluate(fake(live), engine(live), rules)  # the same commit again: not stored twice
    assert test_time.base(engine(live)).sha == sha
    assert test_time.base(engine(live)).files["tests/test_a.py"] == 10.0


def test_a_running_base_run_is_not_recorded(live):
    base_run(live, "pending")
    fake(live).set_run_report(9001, merge_ci.TEST_REPORT, report(BASE))
    base_health.evaluate(fake(live), engine(live), MergeRules())
    assert test_time.base(engine(live)) is None


def test_a_missing_or_unreadable_report_stores_nothing_and_raises_nothing(live):
    base_run(live)
    assert base_health.evaluate(fake(live), engine(live), MergeRules()).state == "green"
    fake(live).set_run_report(9001, merge_ci.TEST_REPORT, "not xml")
    assert base_health.evaluate(fake(live), engine(live), MergeRules()).state == "green"
    assert test_time.base(engine(live)) is None


def test_record_test_times_stores_a_commit_once_and_does_not_read_its_report_again(live):
    sha = fake(live).get_ref_sha("main")
    fake(live).set_run_report(9001, merge_ci.TEST_REPORT, report(BASE))
    reads: list[int] = []
    real = fake(live).run_report
    fake(live).run_report = lambda run_id, artifact: (reads.append(run_id), real(run_id, artifact))[1]
    base_health.record_test_times(fake(live), engine(live), sha, 9001)
    base_health.record_test_times(fake(live), engine(live), sha, 9001)
    assert reads == [9001]
    assert test_time.recorded(engine(live), sha)
    assert test_time.base(engine(live)).files == {"tests/test_a.py": 10.0, "tests/test_b.py": 5.0}
