"""The engine's minute loop merges ready PRs on its own (fake GitHub); the rules and the global switch still apply."""

from __future__ import annotations

import asyncio
import subprocess

from api_helpers import R, ctx_of, write_run
from test_api_integration import live  # noqa: F401  (fixture)
from mifal import merge_manager
from mifal.runtime.engine import Runtime
from mifal.runtime.runindex import save_record
from mifal.runtime.ports import GhCheck
from mifal.schemas import FeedbackRef, PrRef, Risk, RunRecord
from test_merge_manager import (  # noqa: F401  (fixtures)
    board_card, merge, fake, merge_on, seed, set_merge, set_state, sha_of, state_of, wait_for_stages, waits,
)


def tick(live) -> None:
    """One pass of the engine's minute loop (the 60 s sleep is not waited for)."""
    asyncio.run(ctx_of(live).runtime._merge_tick())
    wait_for_stages(live)  # the merges themselves are stages on the runtime


def start_conflict(live, number: int, pr: int) -> bool:
    """The legacy conflict run (nothing starts it on its own any more)."""
    return asyncio.run(ctx_of(live).runtime.start_conflict_run(number, pr, "default"))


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
    asyncio.run(ctx_of(live).runtime._merge_tick())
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


def test_the_owner_runs_the_merge_loop(live):
    names = {t.get_coro().__name__ for t in ctx_of(live).runtime._loops}
    assert "_merge_loop" in names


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


def finish(live, number: int, seq: int, status: str) -> None:
    rt = ctx_of(live).runtime
    record = rt.index.load(str(number), seq)
    record.status = status  # type: ignore[assignment]
    save_record(rt.paths, record)
    rt.index.upsert(record)


def test_a_tick_starts_a_merge_stage_not_a_conflict_run_for_a_conflicting_pr(live):
    pr = conflicted(live, 95, branch=False)
    tick(live)
    assert [r.kind for r in runs_of(live, 95)] == ["issue"]  # no feedback run
    assert merge_manager.conflict_holds(ctx_of(live).engine) == {}
    # this fake PR has no branch, so the stage's rebase cannot even start: it fails and the PR stays open
    assert board_card(live, 95)["merge_state"] == "merge_failed"
    assert state_of(live, pr) == "open"
    tick(live)  # the same PR head: the tick does not start the stage again
    assert merge_manager.stage_records(ctx_of(live).engine)[95]["status"] == "failed"


def test_the_manual_merge_route_starts_the_stage_too(live):
    conflicted(live, 101, branch=False)
    assert merge(live) == {101: "merge_failed"}
    assert len(runs_of(live, 101)) == 1


def test_a_conflict_run_is_tried_once_per_pr_head(live):
    pr = conflicted(live, 96)
    assert start_conflict(live, 96, pr) is True
    engine, rt = ctx_of(live).engine, ctx_of(live).runtime
    finish(live, 96, runs_of(live, 96)[-1].seq, "failed")  # it could not resolve the conflict
    assert merge_manager.active_conflict_holds(engine, rt.index) == []  # a failed run releases the hold
    finish(live, 96, 1, "succeeded")
    assert asyncio.run(rt.start_conflict_run(96, pr)) is False  # same PR head: not tried again


def test_merging_the_pr_clears_the_hold(live):
    pr = conflicted(live, 97)
    assert start_conflict(live, 97, pr) is True
    engine, rt = ctx_of(live).engine, ctx_of(live).runtime
    seq = runs_of(live, 97)[-1].seq
    with fake(live)._mutate() as s:  # the conflict run resolved it
        s.conflicts.remove(pr)
    record = rt.index.load("97", seq)
    record.status, record.pr, record.risk = "succeeded", PrRef(number=pr, url=""), Risk(level="low", note="")
    save_record(rt.paths, record)
    rt.index.upsert(record)
    assert merge_manager.active_conflict_holds(engine, rt.index) == [97]  # still blocks until it merged
    tick(live)
    assert state_of(live, pr) == "merged"
    assert merge_manager.conflict_holds(engine) == {}


def test_only_one_conflict_is_resolved_at_a_time(live):
    first, second = conflicted(live, 98), conflicted(live, 99)
    assert start_conflict(live, 98, first) is True
    assert start_conflict(live, 99, second) is False
    assert sorted(len(runs_of(live, n)) for n in (98, 99)) == [1, 2]


def test_a_hold_keeps_back_fresh_issue_runs_only(live):
    fresh = RunRecord(ticket="7", seq=1, kind="issue", status="queued", created_at="2026-01-01T00:00:00+00:00")
    assert Runtime._fresh_issue_run(fresh)
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"kind": "feedback"}))
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"started_at": "2026-01-01T00:00:00+00:00"}))
    assert not Runtime._fresh_issue_run(fresh.model_copy(update={"status": "running"}))


def test_a_queued_issue_run_waits_for_the_held_pr_and_goes_on_after(live):
    pr = conflicted(live, 102)
    assert start_conflict(live, 102, pr) is True
    rt = ctx_of(live).runtime
    queued = RunRecord(ticket="7", seq=1, kind="issue", status="queued", created_at="2026-01-01T00:00:00+00:00")
    save_record(rt.paths, queued)
    rt.index.upsert(queued)
    launched: list[str] = []
    rt._launch = lambda r: launched.append(f"{r.ticket}/{r.kind}") or True  # type: ignore[method-assign]
    rt._schedule()
    assert launched == ["102/feedback"]  # the conflict run goes, the fresh task waits
    finish(live, 102, runs_of(live, 102)[-1].seq, "failed")  # the hold is released
    rt._schedule()
    assert "7/issue" in launched


def test_the_hold_is_dropped_while_the_manager_is_off(live):
    pr = conflicted(live, 100)
    assert start_conflict(live, 100, pr) is True
    engine = ctx_of(live).engine
    assert merge_manager.conflict_holds(engine)
    set_merge(live, False)
    tick(live)
    assert merge_manager.conflict_holds(engine) == {}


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
    asyncio.run(ctx_of(live).runtime._merge_tick())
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
