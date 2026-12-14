"""Red main (docs/merge-stage.md): the checks on the base branch's head pause merging, one rerun per base commit, resume
and "Merge anyway" (fake GitHub; nothing touches the real ~/.mifal)."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlmodel import Session
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    eventually, fake, merge, merge_manager, merge_on, merge_started, outcome_of, seed, set_state, sha_of, stage_of,
    state_of, wait_for_stages,
)

from mifal import base_health, flaky
from mifal.db import IssueRow
from mifal.runtime.ports import GhCheck, GitHubError
from mifal.schemas import MergeRules

URL = "https://github.com/acme/widgets/actions/runs/77/job/1"


def base_sha(live) -> str:
    return fake(live).get_ref_sha("main")


def set_base(live, state: str, name: str = "test", sha: str | None = None) -> str:
    sha = sha or base_sha(live)
    fake(live).set_checks(sha, [GhCheck(name=name, state=state, url=URL)] if state != "none" else [])
    return sha


def move_base(live, new: str) -> None:
    """Another commit becomes the head of main."""
    with fake(live)._mutate() as s:
        s.trees[new] = dict(next(iter(s.trees.values())))
        s.refs["main"] = new


def health(live):
    return live.get(f"{R}/workflows/default/board").json()["base_health"]


@pytest.fixture(autouse=True)
def _no_stale_guard(monkeypatch):
    """Most tests read twice in a row with no clock in between; the guard has its own test."""
    monkeypatch.setattr(base_health, "STALE_S", 0)


@pytest.fixture(autouse=True)
def _seed_base(live):
    """`_trees` falls back to a demo commit until a ref is set: pin main so the tests can move it."""
    with fake(live)._mutate() as s:
        if not s.trees:
            s.trees[fake(live).DEMO_SHA] = dict(fake(live).DEMO_TREE)
            s.refs["main"] = fake(live).DEMO_SHA


@pytest.mark.parametrize("state,expected", [("failure", "red"), ("pending", "running"), ("success", "green"), ("none", "none")])
def test_read_states(live, state, expected):
    set_base(live, state)
    h = base_health.read(fake(live))
    assert h.state == expected
    assert h.sha == base_sha(live) and h.short_sha == h.sha[:7]
    if expected == "red":
        assert h.checks_failed == ["test"] and h.run_id == 77
        assert h.run_url == "https://github.com/acme/widgets/actions/runs/77"


def test_the_snapshot_says_when_main_was_read(live):
    set_base(live, "failure")
    engine = ctx_of(live).engine
    assert base_health.evaluate(fake(live), engine, MergeRules()).checked_at
    snap = base_health.snapshot(engine)
    assert snap is not None and datetime.fromisoformat(snap.checked_at).tzinfo is not None


def test_read_ignores_the_quarantine_check(live):
    set_base(live, "failure", name="quarantine")
    assert base_health.read(fake(live)).state == "none"


def test_red_base_merges_nothing_on_every_path(live):
    pr = seed(live, 601, "low")
    set_base(live, "failure")
    for number in (None, 601):
        assert merge_started(live, number) == {601: "base_red"}
    assert state_of(live, pr) == "open"
    assert ctx_of(live).runtime._stages == {}  # no stage queued, so none can fail
    assert merge_manager.stage_records(ctx_of(live).engine).get(601) is None
    h = health(live)
    assert h["paused"] is True and h["state"] == "red" and h["checks_failed"] == ["test"]
    assert h["run_url"] == "https://github.com/acme/widgets/actions/runs/77"


@pytest.mark.parametrize("state", ["pending", "success", "none"])
def test_running_green_and_none_do_not_pause(live, state):
    pr = seed(live, 602, "low")
    set_base(live, state)
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="success", url=URL)])  # the PR's own CI is done
    assert merge(live, 602) == {602: "merged"}
    assert state_of(live, pr) == "merged"


def test_a_waiting_stage_waits_with_the_reason_and_merges_when_main_is_green(live):
    pr = seed(live, 603, "low")
    pr_sha = sha_of(live, pr)
    fake(live).set_checks(pr_sha, [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    assert outcome_of(live, 603)["outcome"] == "merging"
    set_base(live, "failure")
    fake(live).set_check_state(pr_sha, "test", "success")  # the PR is ready; only main stops it
    set_state(live, pr, "clean")
    assert eventually(lambda: "Paused: main is red" in stage_of(live, 603).get("detail", ""),
                      seen=lambda: stage_of(live, 603))
    assert stage_of(live, 603)["status"] == "running" and state_of(live, pr) == "open"
    set_base(live, "success")
    wait_for_stages(live)
    assert state_of(live, pr) == "merged"


def test_the_rerun_limit_and_it_is_logged(live, caplog):
    set_base(live, "failure")
    rules = MergeRules(auto_ci_recovery=True, base_rerun_limit=1)
    with caplog.at_level("INFO", logger="mifal.merge"):
        for _ in range(3):
            assert base_health.evaluate(fake(live), ctx_of(live).engine, rules).paused is True
    assert fake(live)._state.reruns == [77]
    assert "reran the failed jobs (1)" in caplog.text


def test_no_rerun_when_auto_ci_recovery_is_off(live):
    set_base(live, "failure")
    h = base_health.evaluate(fake(live), ctx_of(live).engine, MergeRules(auto_ci_recovery=False))
    assert h.paused is True and fake(live)._state.reruns == []


def test_stays_paused_while_our_rerun_runs_then_resumes_on_green(live):
    engine, hub = ctx_of(live).engine, fake(live)
    rules = MergeRules()
    set_base(live, "failure")
    assert base_health.evaluate(hub, engine, rules).paused
    set_base(live, "pending")  # the rerun is running
    assert base_health.evaluate(hub, engine, rules).paused
    set_base(live, "success")  # the rerun passed
    assert not base_health.evaluate(hub, engine, rules).paused
    assert hub._state.reruns == [77]


def test_running_without_our_rerun_does_not_pause(live):
    set_base(live, "pending")
    assert base_health.evaluate(fake(live), ctx_of(live).engine, MergeRules()).paused is False


def test_a_newer_green_commit_resumes_and_a_newer_red_one_pauses_again(live):
    engine, hub = ctx_of(live).engine, fake(live)
    rules = MergeRules(auto_ci_recovery=False)
    set_base(live, "failure")
    assert base_health.evaluate(hub, engine, rules).paused
    new = "b" * 40
    move_base(live, new)
    set_base(live, "success", sha=new)
    assert not base_health.evaluate(hub, engine, rules).paused
    newer = "c" * 40
    move_base(live, newer)
    set_base(live, "failure", sha=newer)
    assert base_health.evaluate(hub, engine, rules).paused


def test_merge_anyway_lifts_the_pause_for_that_commit_only(live):
    pr = seed(live, 605, "low")
    sha = set_base(live, "failure")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="success", url=URL)])
    assert merge_started(live, 605) == {605: "base_red"}
    r = live.post(f"{R}/workflows/default/base-health/override", json={"sha": "0" * 40})
    assert r.status_code == 409 and "base_not_red" in r.text
    r = live.post(f"{R}/workflows/default/base-health/override", json={"sha": sha})
    assert r.status_code == 200, r.text
    assert r.json()["base_health"]["overridden"] is True and r.json()["base_health"]["paused"] is False
    assert merge(live, 605) == {605: "merged"}
    assert state_of(live, pr) == "merged"
    # a newer red commit pauses again, and the old override does not cover it
    newer = "c" * 40
    move_base(live, newer)
    set_base(live, "failure", sha=newer)
    seed(live, 606, "low")
    assert merge_started(live, 606) == {606: "base_red"}
    assert live.post(f"{R}/workflows/default/base-health/override", json={"sha": sha}).status_code == 409


def test_github_errors_never_pause(live, monkeypatch):
    def boom(*a, **k):
        raise GitHubError("down")

    monkeypatch.setattr(fake(live), "get_ref_sha", boom)
    assert base_health.paused(fake(live), ctx_of(live).engine, MergeRules()) is None


def test_board_has_no_base_health_before_it_was_read(live):
    assert health(live) is None


# ---- reruns of a completed run only, flakes on main, red main that stays red (#379) --------------------

TEST_ID = "tests/test_x.py::test_race"
REPORT = ('<testsuites><testsuite><testcase classname="tests.test_x" name="test_race"><failure message="assert 6 == 4"/>'
          '</testcase><testcase classname="tests.test_x" name="test_ok"/></testsuite></testsuites>')


def set_checks(live, *states: tuple[str, str], sha: str | None = None) -> str:
    sha = sha or base_sha(live)
    fake(live).set_checks(sha, [GhCheck(name=n, state=st, url=URL) for n, st in states])
    return sha


def with_report(live, text: str = REPORT) -> None:
    fake(live)._state.run_reports["77/server-junit"] = text


def stored(live, sha: str) -> dict:
    return base_health._load(ctx_of(live).engine)["commits"].get(sha, {})


def base_red_items(live) -> list[dict]:
    return [i for i in live.get("/api/attention").json()["items"] if i["kind"] == "base_red"]


def test_replay_of_4_dec_a_pending_run_is_not_rerun_then_green_is_a_recorded_flake(live):
    engine, hub = ctx_of(live).engine, fake(live)
    rules = MergeRules()
    with_report(live)
    sha = set_checks(live, ("server (4)", "failure"), ("server (2)", "pending"), ("test", "pending"))
    h = base_health.evaluate(hub, engine, rules)
    assert h.paused and hub._state.reruns == [] and not stored(live, sha).get("reruns")  # the run is still going
    set_checks(live, ("server (4)", "failure"), ("server (2)", "success"), ("test", "failure"))
    assert base_health.evaluate(hub, engine, rules).paused
    assert hub._state.reruns == [77] and stored(live, sha)["reruns"] == 1  # exactly one accepted rerun
    assert stored(live, sha)["failed"] == [TEST_ID]
    set_checks(live, ("server (4)", "pending"), ("server (2)", "success"), ("test", "pending"))
    assert base_health.evaluate(hub, engine, rules).paused  # our rerun runs: still red until it ends
    set_checks(live, ("server (4)", "success"), ("server (2)", "success"), ("test", "success"))
    assert not base_health.evaluate(hub, engine, rules).paused
    assert hub._state.reruns == [77]
    row = flaky.get(engine, TEST_ID)
    assert row is not None and flaky.occurrences(row)[0]["source"] == "main" and flaky.occurrences(row)[0]["how"] == "rerun"
    base_health.evaluate(hub, engine, rules)  # a second green tick records nothing more
    assert flaky.get(engine, TEST_ID).count == 1


def test_a_403_already_running_is_not_counted_and_tried_again(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    sha = set_base(live, "failure")
    hub._state.rerun_error = "HTTP 403 for POST .../rerun-failed-jobs: This workflow is already running"
    assert base_health.evaluate(hub, engine, MergeRules()).paused
    assert hub._state.reruns == [] and not stored(live, sha).get("reruns") and not stored(live, sha).get("errors")
    assert base_health.evaluate(hub, engine, MergeRules()).paused
    assert hub._state.reruns == [77] and stored(live, sha)["reruns"] == 1


def test_another_error_is_tried_at_most_three_times_then_reported(live):
    engine, hub = ctx_of(live).engine, fake(live)
    sha = set_base(live, "failure")
    calls = []

    def boom(run_id):
        calls.append(run_id)
        raise GitHubError("HTTP 500 boom")

    hub.rerun_failed_jobs = boom
    for _ in range(5):
        h = base_health.evaluate(hub, engine, MergeRules())
    assert len(calls) == 3 and stored(live, sha)["errors"] == 3
    assert h.paused and h.settled  # given up: a person is told
    assert len(base_red_items(live)) == 1


def test_red_after_the_limit_with_an_unknown_test_stays_paused_and_tells_the_owner_once(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    sha = set_base(live, "failure")
    rules = MergeRules(base_rerun_limit=2)
    base_health.evaluate(hub, engine, rules)  # rerun 1: the read is stale, nobody is told yet
    assert base_red_items(live) == []
    base_health.evaluate(hub, engine, rules)  # rerun 2
    assert hub._state.reruns == [77, 77] and base_red_items(live) == []
    h = base_health.evaluate(hub, engine, rules)  # red and complete after both: a person acts
    assert h.paused and h.settled and h.failed_tests == [TEST_ID]
    items = base_red_items(live)
    assert len(items) == 1 and items[0]["action"] == "rerun_base" and items[0]["issue_number"] is None
    assert items[0]["summary"] == f"main is red at {sha[:7]}: {TEST_ID}; merging is paused"
    assert hub._state.reruns == [77, 77]
    assert [i["id"] for i in base_red_items(live)] == [items[0]["id"]]  # the same id: Telegram sends it once


def test_red_after_the_reruns_with_only_known_flaky_tests_lifts_the_pause_and_says_why(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    flaky.record_flake(engine, TEST_ID, pr=3, head="old", run_url="u", source="retry")
    with Session(engine) as s:
        s.add(IssueRow(number=900, title="Fix flaky race", state="open", queue_pos=5.0, low_priority=True))
        s.commit()
    flaky.set_fix_ticket(engine, TEST_ID, 900)
    sha = set_base(live, "failure")
    rules = MergeRules(base_rerun_limit=0)
    h = base_health.evaluate(hub, engine, rules)
    assert not h.paused and h.overridden and "known flaky" in h.note and TEST_ID in h.note
    assert hub._state.reruns == []
    assert health(live)["note"] == h.note and health(live)["paused"] is False
    with Session(engine) as s:
        ticket = s.get(IssueRow, 900)
        assert ticket.queue_pos < 5.0 and ticket.low_priority is False  # top of Ready
    assert base_red_items(live) == []
    assert stored(live, sha)["lifted"] is True


def test_the_lift_note_is_gone_once_the_same_commit_is_green(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    flaky.record_flake(engine, TEST_ID, pr=3, head="old", run_url="u", source="retry")
    sha = set_base(live, "failure")
    rules = MergeRules(base_rerun_limit=0)
    assert "known flaky" in base_health.evaluate(hub, engine, rules).note
    set_base(live, "success", sha=sha)  # a person re-ran it: the same commit is green
    h = base_health.evaluate(hub, engine, rules)
    assert h.state == "green" and h.note == ""


def test_auto_ci_recovery_off_never_reruns_but_the_owner_is_told(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    set_base(live, "failure")
    h = base_health.evaluate(hub, engine, MergeRules(auto_ci_recovery=False))
    assert h.paused and h.settled and hub._state.reruns == []
    assert len(base_red_items(live)) == 1


def test_the_failing_tests_come_from_the_log_when_there_is_no_report(live):
    engine, hub = ctx_of(live).engine, fake(live)
    hub._state.run_logs["77"] = "FAILED tests/test_b.py::test_bad - assert 1 == 2\n"
    sha = set_base(live, "failure")
    base_health.evaluate(hub, engine, MergeRules())
    assert stored(live, sha)["failed"] == ["tests/test_b.py::test_bad"]


def test_a_pr_into_another_base_is_not_paused_by_a_red_default_branch(live):
    pr = seed(live, 650, "low")
    fake(live).update_pr_base(pr, "release")
    set_base(live, "failure")
    assert merge_started(live, 650) != {650: "base_red"}
    other = seed(live, 651, "low")  # into main: paused
    assert merge_started(live, 651) == {651: "base_red"}
    assert state_of(live, other) == "open"


def test_rerun_now_goes_past_the_limit_and_refuses_when_main_is_not_red(live):
    engine, hub = ctx_of(live).engine, fake(live)
    set_base(live, "success")
    with pytest.raises(base_health.NotRed):
        base_health.rerun_now(hub, engine)
    set_base(live, "failure")
    base_health.rerun_now(hub, engine)
    assert hub._state.reruns == [77]
    r = live.post(f"{R}/workflows/default/base-health/rerun")
    assert r.status_code == 200, r.text
    assert hub._state.reruns == [77, 77]


def test_a_stale_read_right_after_an_accepted_rerun_is_not_rerun_again_nor_told(live, monkeypatch):
    engine, hub = ctx_of(live).engine, fake(live)
    monkeypatch.setattr(base_health, "STALE_S", 180)
    clock = [1000.0]
    monkeypatch.setattr(base_health, "_now", lambda: clock[0])
    with_report(live)
    set_base(live, "failure")
    rules = MergeRules(base_rerun_limit=2)
    base_health.evaluate(hub, engine, rules)
    assert hub._state.reruns == [77]
    h = base_health.evaluate(hub, engine, rules)  # the same red read: GitHub has not caught up
    assert hub._state.reruns == [77] and h.paused and not h.settled and base_red_items(live) == []
    set_base(live, "pending")  # the rerun is seen running
    base_health.evaluate(hub, engine, rules)
    set_base(live, "failure")  # it failed again: a genuine second result
    base_health.evaluate(hub, engine, rules)
    assert hub._state.reruns == [77, 77]
    clock[0] += 200  # a rerun that never shows as pending is believed after the guard time
    h = base_health.evaluate(hub, engine, rules)
    assert h.settled and len(base_red_items(live)) == 1


def test_a_known_flaky_test_does_not_lift_the_pause_while_another_check_is_red(live):
    engine, hub = ctx_of(live).engine, fake(live)
    with_report(live)
    flaky.record_flake(engine, TEST_ID, pr=3, head="old", run_url="u", source="retry")
    set_checks(live, ("server (4)", "failure"), ("lint", "failure"))
    h = base_health.evaluate(hub, engine, MergeRules(base_rerun_limit=0))
    assert h.paused and not h.overridden and len(base_red_items(live)) == 1


def test_rerun_now_while_the_run_is_going_is_a_409_not_a_502(live):
    fake(live)._state.rerun_error = "HTTP 403 for POST .../rerun-failed-jobs: This workflow is already running"
    set_base(live, "failure")
    with pytest.raises(base_health.NotRed):
        base_health.rerun_now(fake(live), ctx_of(live).engine)


HUNT = "https://github.com/acme/widgets/actions/runs/88/job/2"


def set_with_hunt(live, hunt_state: str, ci_state: str | None = "success", event: str = "schedule") -> None:
    checks = [GhCheck(name="hunt (chaos)", state=hunt_state, url=HUNT)]
    if ci_state:
        checks.append(GhCheck(name="test", state=ci_state, url=URL))
    fake(live).set_checks(base_sha(live), checks)
    fake(live).set_run_event(88, event)


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_a_failing_flake_hunt_does_not_make_main_red(live, event):
    set_with_hunt(live, "failure", event=event)
    h = base_health.evaluate(fake(live), ctx_of(live).engine, MergeRules())
    assert h.state == "green" and not h.paused and h.checks_failed == []


def test_a_failing_ci_job_is_red_next_to_a_passing_hunt(live):
    set_with_hunt(live, "success", ci_state="failure")
    h = base_health.read(fake(live))
    assert h.state == "red" and h.checks_failed == ["test"]


def test_a_runs_event_is_asked_of_github_once(live, monkeypatch):
    set_with_hunt(live, "failure")
    hub = fake(live)
    asked = []
    real = hub.run_event
    monkeypatch.setattr(hub, "run_event", lambda run_id: asked.append(run_id) or real(run_id))
    for _ in range(3):
        base_health.read(hub)
    assert asked.count(88) == 1


def test_a_running_flake_hunt_does_not_make_main_running(live):
    set_with_hunt(live, "pending")
    assert base_health.read(fake(live)).state == "green"


def test_a_hunt_only_base_is_none(live):
    set_with_hunt(live, "failure", ci_state=None)
    assert base_health.read(fake(live)).state == "none"


def test_a_failing_hunt_pauses_nothing_on_the_board(live):
    set_with_hunt(live, "failure")
    pr = seed(live, 650, "low")
    merge_started(live, 650)
    assert health(live)["state"] == "green" and health(live)["paused"] is False
    assert state_of(live, pr) != "base_red"
