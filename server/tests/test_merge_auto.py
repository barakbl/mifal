"""The engine's minute loop merges ready PRs on its own (fake GitHub); the rules and the global switch still apply."""

from __future__ import annotations

import asyncio
import subprocess

import pytest
from api_helpers import R, ctx_of, write_run
from test_api_integration import live  # noqa: F401  (fixture)
from mifal import merge_manager
from mifal.runtime.engine import Runtime
from mifal.runtime.runindex import save_record
from mifal.runtime.ports import GhCheck
from mifal.schemas import FeedbackRef, PrRef, Risk, RunRecord
from test_merge_manager import (  # noqa: F401  (fixtures)
    board_card, eventually, merge, fake, merge_on, seed, set_merge, set_state, sha_of, state_of, wait_for_stages, waits,
)


def run_tick(live) -> None:
    """Run `_merge_tick` on the runtime's own loop: its locks belong to that loop, a private loop can hang on them."""
    loop = ctx_of(live).runtime._loop
    assert loop is not None
    asyncio.run_coroutine_threadsafe(ctx_of(live).runtime._merge_tick(), loop).result(timeout=30)


def tick(live) -> None:
    """One pass of the engine's minute loop (the 60 s sleep is not waited for)."""
    run_tick(live)
    wait_for_stages(live)  # the merges themselves are stages on the runtime


def merge_calls(live) -> list[str]:
    return [c for c in fake(live).state.calls if c.startswith("merge_pr")]


def test_a_tick_merges_a_green_auto_pr_without_the_route(live):
    pr = seed(live, 90, "low")
    tick(live)
    assert state_of(live, pr) == "merged"
    assert board_card(live, 90)["merge_state"] == "merged"


def test_a_tick_leaves_failing_checks_alone_and_waits_for_pending_ones(live, waits):
    failing, pending = seed(live, 91, "low"), seed(live, 92, "low")
    set_state(live, failing, "blocked")
    fake(live).set_checks(sha_of(live, pending), [GhCheck(name="test", state="pending")])
    set_state(live, pending, "unstable")
    run_tick(live)
    assert state_of(live, failing) == "open" and state_of(live, pending) == "open"
    assert board_card(live, 91)["merge_state"] == "blocked"  # the skip is visible on the board
    assert board_card(live, 92)["merge_state"] == "merging"  # a stage waits for its checks
    assert merge_calls(live) == []
    fake(live).set_check_state(sha_of(live, pending), "test", "success")
    set_state(live, pending, "clean")
    wait_for_stages(live)
    assert state_of(live, pending) == "merged" and state_of(live, failing) == "open"


def test_a_tick_follows_the_review_rule(live):
    pr = seed(live, 93, "medium")
    tick(live)
    assert state_of(live, pr) == "open" and board_card(live, 93)["merge_state"] == "needs_review"
    assert live.post(f"{R}/issues/93/reviewed", json={"reviewed": True}).status_code == 200
    tick(live)
    assert state_of(live, pr) == "merged"


def test_a_tick_does_nothing_while_the_manager_is_off(live):
    pr = seed(live, 94, "low")
    set_merge(live, False)
    tick(live)
    assert state_of(live, pr) == "open"
    assert merge_calls(live) == []


@pytest.mark.engine("merge")
def test_the_merge_loop_merges_with_nobody_pressing_merge(live):
    pr = seed(live, 95, "low")
    rt = ctx_of(live).runtime
    rt.merge_tick_s = 0.05
    rt.note_activity("the test seeded a PR")  # the loop's first pass ran before the seed: end its nap of a minute
    eventually(lambda: state_of(live, pr) == "merged", seen=lambda: board_card(live, 95))
    wait_for_stages(live)


# ---- conflicts are resolved by a conflict run ---------------------------------------------------


def conflicted(live, number: int, risk: str = "low", *, branch: bool = True) -> int:
    """`seed`, but the finished run also has its files (the engine reads the run back from them)."""
    pr = seed(live, number, risk)
    with fake(live)._mutate() as s:
        s.conflicts.append(pr)
    if not branch:  # nothing to rebase: the stage fails before it starts
        subprocess.run(["git", "push", "-q", "origin", "--delete", f"mifal/issue-{number}"],
                       cwd=ctx_of(live).project.root, check=True, capture_output=True)
    rt = ctx_of(live).runtime
    record = write_run(rt.project, rt.engine, str(number), 1, status="succeeded", workflow_id="default",
                       workflow_version=1, pr=PrRef(number=pr, url=""))
    record.risk = Risk(level=risk, note="")  # type: ignore[arg-type]
    save_record(rt.paths, record)
    rt.index.upsert(record)
    return pr


def runs_of(live, number: int):
    index = ctx_of(live).runtime.index
    return sorted((index.load(str(number), r.seq) for r in index.list(str(number))), key=lambda r: r.seq)


def test_a_tick_starts_a_merge_stage_not_a_conflict_run_for_a_conflicting_pr(live):
    pr = conflicted(live, 95, branch=False)
    tick(live)
    assert [r.kind for r in runs_of(live, 95)] == ["issue"]  # no feedback run
    # this fake PR has no branch, so the stage's rebase cannot even start: it fails and the PR stays open
    assert board_card(live, 95)["merge_state"] == "merge_failed"
    assert state_of(live, pr) == "open"
    tick(live)  # the same PR head: the tick does not start the stage again
    assert merge_manager.stage_records(ctx_of(live).engine)[95]["status"] == "failed"


def test_the_manual_merge_route_starts_the_stage_too(live):
    conflicted(live, 101, branch=False)
    assert merge(live) == {101: "merge_failed"}
    assert len(runs_of(live, 101)) == 1


def test_only_fresh_issue_runs_are_fresh(live):
    fresh = RunRecord(ticket="7", seq=1, kind="issue", status="queued", created_at="2026-01-01T00:00:00+00:00")
    assert Runtime._fresh_issue_run(fresh)
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"kind": "feedback"}))
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"started_at": "2026-01-01T00:00:00+00:00"}))
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"status": "running"}))


def test_an_old_conflict_hold_row_holds_nothing_back(live):
    from mifal.settings import set_setting
    pr = conflicted(live, 102)
    rt = ctx_of(live).runtime
    set_setting(ctx_of(live).engine, "merge_conflict", {"102": {"pr": pr, "run": 1}})  # left by an older version
    queued = RunRecord(ticket="7", seq=1, kind="issue", status="queued", created_at="2026-01-01T00:00:00+00:00")
    save_record(rt.paths, queued)
    rt.index.upsert(queued)
    launched: list[str] = []
    rt._launch = lambda r: launched.append(f"{r.ticket}/{r.kind}") or True  # type: ignore[method-assign]
    rt._schedule()
    assert "7/issue" in launched


def test_feedback_ref_defaults_to_a_review_so_old_runs_still_load():
    from mifal.schemas import FeedbackRef
    old = FeedbackRef.model_validate({"pr_number": 3, "review_id": 9, "reviewer": "a", "submitted_at": "t"})
    assert old.kind == "review"


def test_the_conflict_run_comments_that_it_resolved_the_conflict(tmp_path):
    from mifal.runtime.deliver import feedback_comment
    record = RunRecord(ticket="7", seq=2, kind="feedback", created_at="t", base_branch="main",
                       feedback=FeedbackRef(kind="conflict", pr_number=3, review_id=0, reviewer="m", submitted_at="t"))
    text = feedback_comment(None, record)  # type: ignore[arg-type]
    assert "resolved the merge conflicts with `main`" in text and "addressed the review" not in text


def fail_on_red_checks(live, number: int) -> int:
    pr = seed(live, number, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    run_tick(live)
    fake(live).set_check_state(sha_of(live, pr), "test", "failure")
    wait_for_stages(live)
    assert merge_manager.stage_records(ctx_of(live).engine)[number]["category"] == "checks"
    return pr


def test_a_tick_leaves_a_failed_stage_alone_while_the_checks_stay_red(live, waits):
    pr = fail_on_red_checks(live, 95)
    tick(live)
    assert state_of(live, pr) == "open" and board_card(live, 95)["merge_state"] == "checks"
    assert [s["name"] for s in merge_manager.stage_records(ctx_of(live).engine)[95]["steps"]] == ["Rebase", "Checks"]


def test_a_tick_retries_once_after_the_checks_turn_green_and_merges(live, waits):
    pr = fail_on_red_checks(live, 96)
    fake(live).set_check_state(sha_of(live, pr), "test", "success")  # CI was rerun on the same commit
    set_state(live, pr, "clean")
    tick(live)
    assert state_of(live, pr) == "merged" and board_card(live, 96)["merge_state"] == "merged"
    record = merge_manager.stage_records(ctx_of(live).engine)[96]
    assert record["steps"][0]["name"] == "Retry after checks passed" and record["auto_retried_head"] == sha_of(live, pr)


def test_a_tick_makes_only_one_automatic_retry_per_head(live, waits):
    pr = fail_on_red_checks(live, 97)
    head = sha_of(live, pr)
    fake(live).set_check_state(head, "test", "success")
    set_state(live, pr, "clean")
    record = merge_manager.stage_records(ctx_of(live).engine)[97]
    merge_manager.write_stage(ctx_of(live).engine, 97, {**record, "auto_retried_head": head})  # it was used
    tick(live)
    assert state_of(live, pr) == "open" and board_card(live, 97)["merge_state"] == "merge_failed"
    assert merge_manager.stage_records(ctx_of(live).engine)[97]["started_at"] == record["started_at"]
    assert merge(live, 97) == {97: "merged"}  # a person can still retry
