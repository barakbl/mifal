"""Red main (docs/merge-stage.md): the checks on the base branch's head pause merging, one rerun per base commit, resume
and "Merge anyway" (fake GitHub; nothing touches the real ~/.mifal)."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    eventually, fake, merge, merge_manager, merge_on, merge_started, outcome_of, seed, set_state, sha_of, stage_of,
    state_of, wait_for_stages,
)

from mifal import base_health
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


def test_one_rerun_per_base_commit_and_it_is_logged(live, caplog):
    set_base(live, "failure")
    rules = MergeRules(auto_ci_recovery=True)
    with caplog.at_level("INFO", logger="mifal.merge"):
        for _ in range(3):
            assert base_health.evaluate(fake(live), ctx_of(live).engine, rules).paused is True
    assert fake(live)._state.reruns == [77]
    assert "reran the failed jobs once" in caplog.text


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
