"""Board merge manager: rules by risk level, conflicts, checks, review marks, API and chat (fake GitHub)."""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session
from timing import StillClock, limit
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import merge_manager, merge_stage
from mifal.chat.base import IncomingMessage
from mifal.db import IssueRow, RunRow
from mifal.runtime.ports import GhCheck, GitHubError
from mifal.schemas import MergeRules

ALLOWED = "111"
#: how often the merge stage looks again in production, before `merge_on` makes it fast
PROD_WAIT_INTERVAL_S = merge_manager._WAIT_INTERVAL_S
ME = "mifal-bot"  # the fake GitHub's viewer: the account mifal runs as


def fake(live):
    return ctx_of(live).runtime.ports.github


def write_run_json(live, number: int, seq: int, status: str = "succeeded", replaced=None, steps=None) -> None:
    """The run's record on disk: the merge gate reads it (a record it cannot read holds the PR for review)."""
    from mifal.runtime.paths import RuntimePaths
    from mifal.schemas import RunRecord

    path = RuntimePaths(ctx_of(live).project).run_json(str(number), seq)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = RunRecord(ticket=str(number), seq=seq, kind="issue", status=status, created_at="t", replaced=replaced,
                    steps=steps or [])
    path.write_text(rec.model_dump_json(), encoding="utf-8")


def seed(live, number: int, risk: str | None, *, status: str = "succeeded", author: str | None = ME,
         workflow: str = "default") -> int:
    """A task on the default board (opened by `author`) with a finished run and an open PR; returns the PR number."""
    ctx = ctx_of(live)
    fake(live).add_issue(f"Task {number}", number=number, author=author or "ghost")
    pr = fake(live).create_pr(f"mifal/issue-{number}", "main", f"T{number}", "")
    # the PR's branch exists on origin at the tip of main (the merge stage checks its ancestry with local git)
    subprocess.run(["git", "push", "-q", "origin", f"main:refs/heads/mifal/issue-{number}"], cwd=ctx.project.root,
                   check=True, capture_output=True)
    risk_json = f'{{"level": "{risk}", "note": ""}}' if risk else None
    with Session(ctx.engine) as s:
        s.merge(IssueRow(number=number, title=f"Task {number}", labels_json="[]", workflow_id=workflow, author=author))
        s.add(RunRow(ticket=str(number), seq=1, kind="issue", status=status, issue_number=number,
                     pr_number=pr.number, pr_url=pr.url, risk_json=risk_json, workflow_id=workflow))
        s.commit()
    write_run_json(live, number, 1, status)
    return pr.number


def merge(live, number: int | None = None) -> dict[int, str]:
    """Press Merge. The merge itself is a stage that runs on the runtime, so a `merging` outcome is waited out and
    replaced by the stage's final state (`merged`, `merge_failed`)."""
    out = merge_started(live, number)
    if "merging" not in out.values():
        return out
    wait_for_stages(live)
    states = merge_manager.merge_states(ctx_of(live).engine)
    return {n: (states.get(n, o) if o == "merging" else o) for n, o in out.items()}


def merge_all(live, rounds: int = 12) -> dict[int, str]:
    """Press Merge until the whole line has had its turn (one PR per press: the others wait in line, outcome `train`).
    Answers each card's final state."""
    final: dict[int, str] = {}
    for _ in range(rounds):
        out = merge_started(live)
        wait_for_stages(live)
        states = merge_manager.merge_states(ctx_of(live).engine)
        final.update({n: (states.get(n, o) if o == "merging" else o) for n, o in out.items()})
        if "train" not in out.values():
            break
    return final


def merge_started(live, number: int | None = None) -> dict[int, str]:
    """Press Merge and answer with what the route said right away."""
    r = live.post(f"{R}/workflows/default/merge", json={"number": number})
    assert r.status_code == 200, r.text
    return {o["number"]: o["outcome"] for o in r.json()["outcomes"]}


def wait_for_stages(live, timeout: float = 30.0) -> None:
    """Wait until no merge stage is running (a state, not a fixed time); a failure names the stages still running."""
    rt = ctx_of(live).runtime
    deadline = time.monotonic() + limit(timeout)
    while rt._stages:
        if time.monotonic() >= deadline:
            records = merge_manager.stage_records(ctx_of(live).engine)
            seen = {n: {k: records.get(n, {}).get(k) for k in ("status", "detail")} for n in list(rt._stages)}
            raise AssertionError(f"the merge stages did not finish in {timeout}s; still running: {seen}")
        time.sleep(0.01)


def state_of(live, pr: int) -> str:
    return fake(live).get_pr(pr).state


def set_merge(live, on: bool) -> None:
    """The global switch, through the settings API like the Settings page."""
    settings = live.get("/api/settings").json()
    r = live.put("/api/settings", json={**settings, "merge_manager": on})
    assert r.status_code == 200 and r.json()["merge_manager"] is on, r.text


@pytest.fixture(autouse=True)
def merge_on(live, monkeypatch):
    """The manager is off by default; these tests are about it running. The off tests turn it off again.

    Also makes the stage's waits fast for every merge test (also those that import this fixture): the poll interval
    between checks and GitHub's "mergeable: null" retry delay are real seconds in production, never in a test."""
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", 0.02)
    monkeypatch.setattr(merge_manager, "_RETRY_DELAY_S", 0.0)
    set_merge(live, True)


def board_card(live, number: int) -> dict:
    return next(c for c in live.get(f"{R}/workflows/default/board").json()["cards"] if c["number"] == number)


def test_off_by_default_and_everything_refuses(live, chat):
    set_merge(live, False)
    pr = seed(live, 50, "low")
    assert live.get(f"{R}/workflows/default/board").json()["merge_enabled"] is False
    r = live.post(f"{R}/workflows/default/merge", json={})
    assert r.status_code == 409 and "off" in r.text
    assert live.post(f"{R}/issues/50/reviewed", json={"reviewed": True}).status_code == 409
    assert chat("/merge") == merge_manager.OFF_MESSAGE
    assert chat("/reviewed 50") == merge_manager.OFF_MESSAGE
    assert state_of(live, pr) == "open"


def test_a_fresh_home_has_it_off(tmp_path):
    from mifal.home import load_global_settings

    assert load_global_settings(tmp_path / "nowhere").merge_manager is False
    assert load_global_settings(None).merge_manager is False


def test_turning_it_off_hides_marks_and_badges_and_on_brings_them_back(live):
    seed(live, 51, "medium")
    live.post(f"{R}/issues/51/reviewed", json={"reviewed": True})
    assert merge(live) == {51: "merged"}
    seed(live, 52, "high")
    live.post(f"{R}/issues/52/reviewed", json={"reviewed": True})
    set_merge(live, False)
    assert board_card(live, 51)["merge_state"] is None
    assert board_card(live, 52)["merge_reviewed"] is False
    set_merge(live, True)
    assert live.get(f"{R}/workflows/default/board").json()["merge_enabled"] is True
    assert board_card(live, 51)["merge_state"] == "merged"
    assert board_card(live, 52)["merge_reviewed"] is True  # the mark was kept, only hidden


def test_default_rules_and_validation(live):
    assert live.get(f"{R}/workflows/default/merge-rules").json() == {
        "method": "squash", "levels": {"low": "auto", "medium": "review", "high": "review"}, "auto_authors": [ME],
        "wait_for_checks": False, "auto_ci_recovery": True, "require_up_to_date": True,
        "checks_max_wait_min": 60, "ci_no_checks_min": 10, "required_checks": ["test"], "test_time_budget_s": 20,
        "base_rerun_limit": 2}
    r = live.put(f"{R}/workflows/default/merge-rules", json={"method": "rebase", "levels": {"medium": "auto"}})
    assert r.status_code == 200
    assert r.json()["levels"] == {"low": "auto", "medium": "auto", "high": "review"}
    assert live.get(f"{R}/workflows/default/merge-rules").json()["method"] == "rebase"
    assert live.put(f"{R}/workflows/default/merge-rules", json={"method": "fast-forward"}).status_code == 422
    assert live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"low": "maybe"}}).status_code == 422
    assert live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"critical": "auto"}}).status_code == 422
    assert live.get(f"{R}/workflows/nope/merge-rules").status_code == 404


def test_auto_rule_merges_without_a_mark_and_review_rule_waits(live):
    low, medium = seed(live, 10, "low"), seed(live, 11, "medium")
    assert merge(live) == {10: "merged", 11: "needs_review"}
    assert state_of(live, low) == "merged" and state_of(live, medium) == "open"
    gh = fake(live)
    assert f"merge_pr {low} squash" in gh.state.calls
    assert any("merged PR" in b for b in gh.comment_bodies(10))
    cards = {c["number"]: c for c in live.get(f"{R}/workflows/default/board").json()["cards"]}
    assert cards[10]["merge_state"] == "merged" and cards[11]["merge_state"] == "needs_review"
    assert cards[11]["merge_reviewed"] is False
    board = live.post(f"{R}/issues/11/reviewed", json={"reviewed": True}).json()
    assert {c["number"]: c["merge_reviewed"] for c in board["cards"]}[11] is True
    assert merge(live) == {10: "merged", 11: "merged"}  # 10 is reported again as already merged
    assert state_of(live, medium) == "merged"


def test_a_card_in_needs_review_shows_the_stored_reason(live):
    seed(live, 15, "medium")
    assert merge(live) == {15: "needs_review"}
    stored = merge_manager.outcome_details(ctx_of(live).engine)[15]
    assert stored["detail"] and stored["run_seq"] == 1
    assert board_card(live, 15)["merge_detail"] == stored["detail"]


def test_a_reason_of_another_run_or_pr_is_not_shown(live):
    from mifal.board import _review_reason
    run = SimpleNamespace(seq=2)
    d = {"outcome": "needs_review", "detail": "review before merging", "pr": 7, "run_seq": 2}
    assert _review_reason(d, run, 7) == "review before merging"
    assert _review_reason({**d, "run_seq": 1}, run, 7) is None  # an older run
    assert _review_reason({**d, "pr": 6}, run, 7) is None  # another PR
    assert _review_reason({**d, "outcome": "merged"}, run, 7) is None
    assert _review_reason(None, run, 7) is None and _review_reason(d, None, 7) is None


def test_unmarking_blocks_again(live):
    pr = seed(live, 12, "high")
    live.post(f"{R}/issues/12/reviewed", json={"reviewed": True})
    live.post(f"{R}/issues/12/reviewed", json={"reviewed": False})
    assert merge(live, 12) == {12: "needs_review"}
    assert state_of(live, pr) == "open"


def test_missing_risk_counts_as_high(live):
    pr = seed(live, 13, None)
    assert merge(live) == {13: "needs_review"}
    assert state_of(live, pr) == "open"


def test_rules_can_make_every_level_auto_or_review(live):
    pr = seed(live, 14, "low")
    live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"low": "review"}})
    assert merge(live) == {14: "needs_review"}
    live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"low": "auto"}, "method": "merge"})
    assert merge(live) == {14: "merged"}
    assert f"merge_pr {pr} merge" in fake(live).state.calls
    assert fake(live).merge_titles[pr] == f"T14 (#{pr})"


def test_a_squash_merge_sends_the_pr_title_with_its_number(live):
    pr = seed(live, 16, "low")
    assert merge(live) == {16: "merged"}
    assert fake(live).merge_titles[pr] == f"T16 (#{pr})"


def test_a_rebase_merge_sends_no_title(live):
    pr = seed(live, 17, "low")
    live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"low": "auto"}, "method": "rebase"})
    assert merge(live) == {17: "merged"}
    assert fake(live).merge_titles[pr] is None


def coder_step(index: int, summary: str, commit: str | None = "abc"):
    from mifal.schemas import StepRecord

    return StepRecord(id=f"{index:02d}-coder", index=index, node_id="coder", node_type="agent", node_name="Coder",
                      role="coder", status="succeeded", summary=summary, commit=commit)


def seed_with_steps(live, number: int, steps) -> int:
    pr = seed(live, number, "low")
    write_run_json(live, number, 1, steps=steps)
    return pr


def test_the_squash_message_is_the_coder_summaries_and_closes(live):
    pr = seed_with_steps(live, 30, [coder_step(4, "Adds the squash message."), coder_step(9, "Fixes the review notes."),
                                    coder_step(12, "Nothing changed.", commit=None)])
    assert merge(live) == {30: "merged"}
    msg = fake(live).merge_messages[pr]
    assert msg == "Adds the squash message.\nRound 2: Fixes the review notes.\n\nCloses #30"
    assert "step" not in msg.lower() and "carried" not in msg.lower()


def test_a_run_without_a_coder_summary_sends_closes_alone(live):
    pr = seed_with_steps(live, 31, [coder_step(4, "")])
    assert merge(live) == {31: "merged"}
    assert fake(live).merge_messages[pr] == "Closes #31"


def test_a_rebase_merge_sends_no_message(live):
    pr = seed_with_steps(live, 32, [coder_step(4, "Adds it.")])
    live.put(f"{R}/workflows/default/merge-rules", json={"levels": {"low": "auto"}, "method": "rebase"})
    assert merge(live) == {32: "merged"}
    assert fake(live).merge_messages[pr] is None


def test_the_squash_message_has_at_most_15_lines_cut_at_a_word():
    from mifal import merge_manager

    steps = [coder_step(1, "w " * 300)] + [coder_step(i + 2, f"fix {i}") for i in range(20)]

    class Idx:
        def __init__(self, *a): ...
        def load(self, *a):
            from types import SimpleNamespace
            return SimpleNamespace(steps=steps)

    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(merge_manager, "RunIndex", Idx)
    try:
        msg = merge_manager.squash_message(object(), None, 33, 1)  # type: ignore[arg-type]
    finally:
        mp.undo()
    body, closes = msg.rsplit("\n\n", 1)
    lines = body.split("\n")
    assert closes == "Closes #33" and len(lines) == 15
    assert len(lines[0]) <= 200 and lines[0].endswith("w") and lines[1] == "Round 2: fix 0"


def test_an_empty_pr_title_sends_no_title(live):
    pr = seed(live, 18, "low")
    with fake(live)._mutate() as s:
        next(p for p in s.prs if p.number == pr).title = ""
    assert merge(live) == {18: "merged"}
    assert fake(live).merge_titles[pr] is None


def test_conflict_is_never_merged_even_when_reviewed(live):
    pr = seed(live, 15, "low")
    gh = fake(live)
    with gh._mutate() as s:
        s.conflicts.append(pr)
    live.post(f"{R}/issues/15/reviewed", json={"reviewed": True})
    # the stage tries to rebase it; this PR's branch is gone from origin, so the stage fails and nothing merges
    subprocess.run(["git", "push", "-q", "origin", "--delete", "mifal/issue-15"], cwd=ctx_of(live).project.root,
                   check=True, capture_output=True)
    assert merge(live) == {15: "merge_failed"}
    assert state_of(live, pr) == "open"
    assert not any(c.startswith("merge_pr") for c in gh.state.calls)
    assert board_card(live, 15)["merge_state"] == "merge_failed"


def test_failing_checks_are_skipped(live):
    pr = seed(live, 16, "low")
    gh = fake(live)
    with gh._mutate() as s:
        s.pr_checks[str(pr)] = "blocked"
    assert merge(live) == {16: "blocked"}
    assert state_of(live, pr) == "open"
    with gh._mutate() as s:
        s.pr_checks[str(pr)] = "clean"
    assert merge(live) == {16: "merged"}


def test_unfinished_runs_and_other_tasks_are_left_alone(live):
    running = seed(live, 17, "low", status="running")
    done = seed(live, 18, "low")
    assert merge(live, 18) == {18: "merged"}
    assert state_of(live, running) == "open" and state_of(live, done) == "merged"
    assert merge(live) == {18: "merged"}  # 17 is still running: not a candidate


def test_mergeable_unknown_is_retried_then_reported(live, monkeypatch):
    seed(live, 19, "low")
    gh = fake(live)
    monkeypatch.setattr(merge_manager, "_RETRY_DELAY_S", 0)
    real = type(gh).get_pr
    calls: list[int] = []

    def flaky(self, number):
        out = real(self, number)
        calls.append(number)
        if len(calls) < 3:
            out.mergeable = None
        return out

    monkeypatch.setattr(type(gh), "get_pr", flaky)
    assert merge(live) == {19: "merged"} and len(calls) >= 3
    pr2 = seed(live, 20, "low")
    monkeypatch.setattr(type(gh), "get_pr",
                        lambda self, n: real(self, n).model_copy(update={"mergeable": None}))
    assert merge(live, 20) == {20: "unknown"}
    assert real(gh, pr2).state == "open"


def test_github_refusal_is_reported_not_raised(live, monkeypatch):
    seed(live, 21, "low")

    def refuse(self, number, method="squash", sha=None, title=None, message=None):
        raise GitHubError("GitHub returned HTTP 405: not mergeable")

    monkeypatch.setattr(type(fake(live)), "merge_pr", refuse)
    assert merge(live) == {21: "merge_failed"}
    assert "405" in board_card(live, 21)["merge_detail"]


def test_busy_run_is_rejected(live, monkeypatch, caplog):
    monkeypatch.setattr(merge_manager, "LOCK_WAIT_S", 0)
    lock = merge_manager.run_lock(ctx_of(live).project)
    assert lock.acquire(blocking=False)
    try:
        with caplog.at_level("WARNING", logger="mifal.api"):
            r = live.post(f"{R}/workflows/default/merge", json={})
    finally:
        lock.release()
    assert r.status_code == 409, r.text
    assert merge_manager.BUSY_MESSAGE == "mifal is still checking the merge line. Try again in a minute."
    assert merge_manager.BUSY_MESSAGE in r.text and "merge_busy" in r.text
    assert any("merge_busy" in rec.getMessage() and "still held after" in rec.getMessage() for rec in caplog.records)


def _post_in_thread(live, body: dict) -> tuple[threading.Thread, dict]:
    out: dict = {}

    def go() -> None:
        out["r"] = live.post(f"{R}/workflows/default/merge", json=body)

    t = threading.Thread(target=go, name="run-merge-post")
    t.start()
    return t, out


def test_a_merge_waits_for_the_lock_and_the_loop_stays_free(live):
    pr = seed(live, 23, "low")
    project = ctx_of(live).project
    lock = merge_manager.run_lock(project)
    assert lock.acquire(blocking=False)
    t = None
    try:
        t, out = _post_in_thread(live, {"number": 23})
        assert eventually(lambda: merge_manager.waiting(project) == 1, seen=lambda: merge_manager.waiting(project))
        assert live.get("/api/health").status_code == 200  # another request is answered meanwhile
        assert "r" not in out
    finally:
        lock.release()
        if t is not None:
            t.join(timeout=limit(30))
    assert out["r"].status_code == 200, out["r"].text
    wait_for_stages(live)
    assert state_of(live, pr) == "merged"
    assert merge_manager.waiting(project) == 0


def test_two_merges_at_once_both_answer_and_one_holds_the_turn(live):
    seed(live, 24, "low")
    seed(live, 25, "low")
    threads = [_post_in_thread(live, {"number": n}) for n in (24, 25)]
    for t, _ in threads:
        t.join(timeout=limit(30))
    assert [o["r"].status_code for _, o in threads] == [200, 200]
    holders = {n for _, o in threads for oc in o["r"].json()["outcomes"] for n in [oc["number"]] if oc["outcome"] == "merging"}
    assert len(holders) <= 1
    wait_for_stages(live)


def test_the_tick_skips_a_held_lock_without_waiting(live):
    from test_merge_auto import run_tick

    seed(live, 26, "low")
    lock = merge_manager.run_lock(ctx_of(live).project)
    assert lock.acquire(blocking=False)
    try:
        run_tick(live)  # a wait would hang here until the pytest timeout
    finally:
        lock.release()
    assert merge_manager.waiting(ctx_of(live).project) == 0


def test_a_run_in_another_repo_does_not_block(live, tmp_path):
    from types import SimpleNamespace

    other = merge_manager.run_lock(SimpleNamespace(root=tmp_path / "elsewhere"))  # type: ignore[arg-type]
    assert other is not merge_manager.run_lock(ctx_of(live).project)
    seed(live, 22, "low")
    assert other.acquire(blocking=False)
    try:
        assert merge(live) == {22: "merged"}
    finally:
        other.release()


def push(live, pr: int) -> None:
    """A new commit lands on the PR's branch."""
    with fake(live)._mutate() as s:
        p = next(p for p in s.prs if p.number == pr)
        p.head_sha = p.head_sha + "b"


def reviewed_flag(live, number: int) -> bool:
    cards = live.get(f"{R}/workflows/default/board").json()["cards"]
    return next(c for c in cards if c["number"] == number)["merge_reviewed"]


def test_new_commits_after_the_mark_need_a_new_review(live):
    pr = seed(live, 40, "medium")
    live.post(f"{R}/issues/40/reviewed", json={"reviewed": True})
    push(live, pr)
    r = live.post(f"{R}/workflows/default/merge", json={"number": 40}).json()["outcomes"]
    assert [o["outcome"] for o in r] == ["needs_review"] and "changed" in r[0]["detail"]
    assert state_of(live, pr) == "open"
    assert reviewed_flag(live, 40) is False  # the stale mark is dropped
    live.post(f"{R}/issues/40/reviewed", json={"reviewed": True})
    assert merge(live, 40) == {40: "merged"}


def test_a_new_run_makes_the_mark_stale(live):
    pr = seed(live, 41, "high")
    live.post(f"{R}/issues/41/reviewed", json={"reviewed": True})
    assert reviewed_flag(live, 41) is True
    with Session(ctx_of(live).engine) as s:  # a retry: same PR, new run
        s.add(RunRow(ticket="41", seq=2, kind="issue", status="succeeded", issue_number=41, pr_number=pr,
                     pr_url="", risk_json='{"level": "high", "note": ""}', workflow_id="default"))
        s.commit()
    assert reviewed_flag(live, 41) is False
    assert merge(live, 41) == {41: "needs_review"} and state_of(live, pr) == "open"


def test_a_merge_drops_the_mark(live):
    seed(live, 42, "medium")
    live.post(f"{R}/issues/42/reviewed", json={"reviewed": True})
    assert merge(live, 42) == {42: "merged"}
    assert 42 not in merge_manager.review_marks(ctx_of(live).engine)


def test_a_task_without_a_pr_cannot_be_marked(live):
    fake(live).add_issue("No PR", number=43)
    with Session(ctx_of(live).engine) as s:
        s.add(IssueRow(number=43, title="No PR", labels_json="[]", workflow_id="default"))
        s.commit()
    r = live.post(f"{R}/issues/43/reviewed", json={"reviewed": True})
    assert r.status_code == 409 and r.json()["reason"] == "no_pr"
    assert 43 not in merge_manager.review_marks(ctx_of(live).engine)


def test_old_list_marks_count_as_unreviewed(live):
    pr = seed(live, 44, "medium")
    from mifal import merge_store
    from mifal.settings import set_setting
    set_setting(ctx_of(live).engine, "merge_reviewed", [44])  # the shape of the oldest releases
    merge_store.migrate_blobs(ctx_of(live).engine, ctx_of(live).project.mifal_dir)  # the next start moves it
    assert reviewed_flag(live, 44) is False
    assert merge(live, 44) == {44: "needs_review"} and state_of(live, pr) == "open"


def test_concurrent_marks_are_not_lost(live):
    from concurrent.futures import ThreadPoolExecutor

    numbers = list(range(50, 58))
    for n in numbers:
        seed(live, n, "high")
    ctx = ctx_of(live)
    gh = ctx.runtime.ports.github
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: merge_manager.mark_reviewed(ctx.engine, gh, n, "default"), numbers))
    assert set(merge_manager.review_marks(ctx.engine)) >= set(numbers)


def test_a_mark_withdrawn_during_the_run_blocks_the_merge(live, monkeypatch):
    pr = seed(live, 45, "medium")
    live.post(f"{R}/issues/45/reviewed", json={"reviewed": True})
    engine = ctx_of(live).engine
    real = merge_manager.review_marks
    reads: list[int] = []
    withdrawn: list[bool] = []

    def withdrawn_after_first_read(e):
        # Count only the reads `_decide` makes (the route's, then the merge stage's); other readers (the board,
        # attention, poll threads) must not move the count.
        if sys._getframe(1).f_code.co_name == "_decide":
            reads.append(1)
            if len(reads) == 2:
                merge_manager._write_mark(engine, 45, None)
                withdrawn.append(True)
        return real(e)

    monkeypatch.setattr(merge_manager, "review_marks", withdrawn_after_first_read)
    # the route's read holds, so the stage starts; its own read finds the mark gone and the merge does not happen
    assert merge(live, 45) == {45: "merge_failed"} and state_of(live, pr) == "open"
    assert withdrawn, "the stage never read the mark a second time"


def test_reviewed_needs_a_task_on_a_board(live):
    assert live.post(f"{R}/issues/999/reviewed", json={"reviewed": True}).status_code == 404


def test_rules_round_trip_in_manager(live):
    engine = ctx_of(live).engine
    saved = merge_manager.set_rules(engine, "default", MergeRules(method="merge", levels={"high": "auto"}))
    assert merge_manager.get_rules(engine, "default") == saved
    assert saved.levels == {"low": "auto", "medium": "review", "high": "auto"}


# ---- auto-merge authors ------------------------------------------------------------------------


def rules(live) -> dict:
    return live.get(f"{R}/workflows/default/merge-rules").json()


def test_auto_merge_authors_default_to_the_account_mifal_runs_as(live):
    assert rules(live)["auto_authors"] == [ME]
    assert merge_manager.get_rules(ctx_of(live).engine, "default").auto_authors == []  # no account known: nobody


def test_auto_rule_covers_only_listed_authors(live):
    mine, theirs = seed(live, 60, "low"), seed(live, 61, "low", author="stranger")
    r = live.post(f"{R}/workflows/default/merge", json={}).json()["outcomes"]
    by = {o["number"]: o for o in r}
    assert by[60]["outcome"] == "merging"
    wait_for_stages(live)
    assert state_of(live, mine) == "merged"
    assert by[61]["outcome"] == "needs_review" and "@stranger" in by[61]["detail"]
    assert state_of(live, theirs) == "open"
    live.post(f"{R}/issues/61/reviewed", json={"reviewed": True})  # a person reviewed it: it merges like any other
    assert merge(live, 61) == {61: "merged"}


def test_an_unknown_author_needs_review(live):
    seed(live, 62, "low", author=None)
    r = live.post(f"{R}/workflows/default/merge", json={"number": 62}).json()["outcomes"]
    assert r[0]["outcome"] == "needs_review" and "unknown author" in r[0]["detail"]


def test_the_list_can_be_edited_and_matches_any_case(live):
    r = live.put(f"{R}/workflows/default/merge-rules", json={**rules(live), "auto_authors": ["Stranger", "stranger", "bot[bot]"]})
    assert r.status_code == 200 and r.json()["auto_authors"] == ["Stranger", "bot[bot]"]
    seed(live, 63, "low", author="stranger")
    seed(live, 64, "low")  # mine: no longer on the list
    assert merge(live) == {63: "merged", 64: "needs_review"}


def test_an_empty_list_means_nothing_auto_merges(live):
    live.put(f"{R}/workflows/default/merge-rules", json={**rules(live), "auto_authors": []})
    assert rules(live)["auto_authors"] == []  # saved empty, not back to the default
    seed(live, 65, "low")
    assert merge(live) == {65: "needs_review"}


def test_a_save_without_the_list_keeps_it(live):
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_authors": ["someone"]})
    assert live.put(f"{R}/workflows/default/merge-rules", json={"method": "merge"}).json()["auto_authors"] == ["someone"]
    assert rules(live)["auto_authors"] == ["someone"]


def test_author_logins_are_validated(live):
    for bad in ["-dash", "has space", "a" * 40, "x@example.com"]:
        r = live.put(f"{R}/workflows/default/merge-rules", json={"auto_authors": [bad]})
        assert r.status_code == 422, bad


@pytest.fixture
def chat(live, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", ALLOWED)
    hub = live.app.state.hub

    def say(text: str, user: str = ALLOWED) -> str | None:
        return live.portal.call(hub.chat.controller.handle, IncomingMessage("telegram", "c1", user, text))

    return say


def test_chat_merge_and_reviewed(live, chat):
    low, medium = seed(live, 30, "low"), seed(live, 31, "medium")
    chat("/repo test")
    reply = chat("/merge")
    assert f"#30 PR #{low}: merging" in reply and f"#31 PR #{medium}: needs_review" in reply
    wait_for_stages(live)
    assert state_of(live, low) == "merged"
    assert "marked as reviewed" in chat("/reviewed 31")
    assert "merging" in chat("/merge 31")
    wait_for_stages(live)
    assert state_of(live, medium) == "merged"
    assert "not a known task" in chat("/reviewed 4040")
    assert chat("/reviewed").startswith("Usage")


def test_chat_merge_reports_a_busy_run(live, chat, monkeypatch):
    monkeypatch.setattr(merge_manager, "LOCK_WAIT_S", 0)
    seed(live, 33, "low")
    chat("/repo test")
    lock = merge_manager.run_lock(ctx_of(live).project)
    assert lock.acquire(blocking=False)
    try:
        assert "still checking the merge line" in chat("/merge")
    finally:
        lock.release()


def test_chat_merge_of_an_unknown_task(live, chat):
    chat("/repo test")
    assert "has no finished PR" in chat("/merge 4040")


def test_chat_reviewed_needs_a_pr(live, chat):
    fake(live).add_issue("No PR", number=34)
    with Session(ctx_of(live).engine) as s:
        s.add(IssueRow(number=34, title="No PR", labels_json="[]", workflow_id="default"))
        s.commit()
    chat("/repo test")
    assert "no PR yet" in chat("/reviewed 34")


def test_chat_merge_rejects_unlisted_users(live, chat):
    pr = seed(live, 32, "low")
    assert chat("/merge", user="999").startswith("Not authorized")
    assert chat("/reviewed 32", user="999").startswith("Not authorized")
    assert state_of(live, pr) == "open"


# ---- which checks block a PR, and waiting for them ---------------------------------------------


def outcome_of(live, number: int) -> dict:
    r = live.post(f"{R}/workflows/default/merge", json={"number": number})
    assert r.status_code == 200, r.text
    return r.json()["outcomes"][0]


def sha_of(live, pr: int) -> str:
    return fake(live).get_pr(pr).head_sha


def set_state(live, pr: int, state: str) -> None:
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = state


def list_check_calls(gh):
    """Count `list_checks` calls on the fake."""
    calls: list[str] = []
    original = gh.list_checks

    def counted(sha):
        calls.append(sha)
        return original(sha)

    gh.list_checks = counted
    return calls


@pytest.fixture
def waits(live, monkeypatch):
    """Fast polls for the merge stage's wait (the app's shutdown cancels a stage that is still waiting)."""
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", 0.02)


def eventually(cond, timeout: float = 30.0, seen=None) -> bool:
    """Wait for a state, not for a fixed time: returns as soon as `cond()` holds, so the generous bound costs a passing
    test nothing. On timeout it raises, naming the state last seen (`seen()` when given)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    if cond():
        return True
    last = seen() if seen is not None else "(no `seen` given)"
    raise AssertionError(f"the state did not arrive within {timeout}s; last seen: {last!r}")


def stage_of(live, number: int) -> dict:
    return merge_manager.stage_records(ctx_of(live).engine).get(number, {})


def seed_running(live, number: int, checks=None) -> int:
    pr = seed(live, number, "low")
    fake(live).set_checks(sha_of(live, pr), checks or [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    return pr


def test_a_running_check_starts_a_stage_that_names_it(live, waits):
    pr = seed_running(live, 70, [GhCheck(name="test", state="pending"), GhCheck(name="lint", state="success")])
    o = outcome_of(live, 70)
    assert o["outcome"] == "merging"
    assert eventually(lambda: stage_of(live, 70).get("detail", "").startswith("Checks: Waiting for `test` (running"),
                      seen=lambda: stage_of(live, 70))
    assert board_card(live, 70)["merge_state"] == "merging"
    assert board_card(live, 70)["merge_detail"] == "Waiting for CI: test · 0m"
    assert state_of(live, pr) == "open"


def test_several_running_checks_are_all_named(live, waits):
    pr = seed_running(live, 71, [GhCheck(name="a", state="pending"), GhCheck(name="b", state="pending")])
    assert outcome_of(live, 71)["outcome"] == "merging"
    assert eventually(lambda: stage_of(live, 71).get("detail", "").startswith("Checks: Waiting for `a`, `b` (running"),
                      seen=lambda: stage_of(live, 71))
    assert state_of(live, pr) == "open"


def test_a_failed_check_is_named_and_wins_over_a_running_one(live):
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_ci_recovery": False})  # with recovery on, Retry merge reruns
    pr = seed(live, 72, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="failure"), GhCheck(name="e2e", state="pending")])
    set_state(live, pr, "unstable")
    o = outcome_of(live, 72)
    assert o["outcome"] == "checks" and o["detail"] == "CI failed: test."


def test_a_red_quarantine_job_never_blocks_the_merge(live, waits):
    """The quarantine step of `server (1)` may fail (it is not required): `unstable` with only it red still merges."""
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_ci_recovery": False})  # with recovery on, Retry merge reruns
    pr = seed(live, 77, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="success"), GhCheck(name="quarantine", state="failure")])
    set_state(live, pr, "unstable")
    assert outcome_of(live, 77)["outcome"] == "merging"
    assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: (state_of(live, pr), stage_of(live, 77)))
    other = seed(live, 78, "low")
    fake(live).set_checks(sha_of(live, other), [GhCheck(name="test", state="failure"), GhCheck(name="quarantine", state="failure")])
    set_state(live, other, "unstable")
    o = outcome_of(live, 78)
    assert o["outcome"] == "checks" and o["detail"] == "CI failed: test."



def test_the_stability_job_is_never_waited_for_and_never_blocks_the_merge(live, waits):
    """`stability` only warns (ci.yml, docs/flaky-tests.md): running, timed out (cancelled) or red, a PR whose other checks
    passed merges; a real failure next to it is still named."""
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_ci_recovery": False})  # with recovery on, Retry merge reruns
    for number, state in ((74, "pending"), (75, "failure")):
        pr = seed(live, number, "low")
        fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="success"), GhCheck(name="stability", state=state)])
        set_state(live, pr, "unstable")
        assert outcome_of(live, number)["outcome"] == "merging"
        assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: (state_of(live, pr), stage_of(live, number)))
        # the stage keeps the line's turn a moment after the PR merges: the next card would read "In line" (train)
        assert eventually(lambda: ctx_of(live).runtime.line_holder("main") is None, seen=lambda: ctx_of(live).runtime.line_holder("main"))
    other = seed(live, 76, "low")
    fake(live).set_checks(sha_of(live, other), [GhCheck(name="test", state="failure"), GhCheck(name="stability", state="pending")])
    set_state(live, other, "unstable")
    o = outcome_of(live, 76)
    assert o["outcome"] == "checks" and o["detail"] == "CI failed: test."

def test_blocked_and_draft_have_their_own_messages(live):
    pr = seed(live, 73, "low")
    set_state(live, pr, "blocked")
    o = outcome_of(live, 73)
    assert o["outcome"] == "blocked" and "required reviews or branch rules" in o["detail"]
    set_state(live, pr, "draft")
    o = outcome_of(live, 73)
    assert o["outcome"] == "draft" and "draft" in o["detail"]


def test_unstable_with_every_check_green_waits_instead_of_failing(live, waits):
    """GitHub recomputes `mergeable_state` a moment after the checks finish; in between a green PR still reads
    `unstable`. The stage waits through it and merges instead of failing as blocked."""
    pr = seed_running(live, 79)
    assert outcome_of(live, 79)["outcome"] == "merging"
    fake(live).set_check_state(sha_of(live, pr), "test", "success")  # green, but the state still says unstable
    assert eventually(lambda: "update the PR" in stage_of(live, 79).get("detail", ""), seen=lambda: stage_of(live, 79))
    assert stage_of(live, 79)["status"] == "running"
    set_state(live, pr, "clean")
    assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: (state_of(live, pr), stage_of(live, 79)))


def test_one_check_read_per_skipped_pr_and_none_for_clean_ones(live):
    clean, stuck = seed(live, 74, "low"), seed(live, 75, "low")
    calls = list_check_calls(fake(live))
    set_state(live, stuck, "unstable")
    assert merge(live) == {74: "merged", 75: "blocked"}
    # the gate reads the checks of the skipped PR once and none for the clean one before the merge; the merge stage of the clean PR reads
    # them once after the merge, for the CI report (flakes are recorded from green runs too, docs/flaky-tests.md)
    # (the base branch's own checks are read for the red-main pause, docs/merge-stage.md, and are not a PR's)
    base = fake(live).get_ref_sha("main")
    # (and the CI gate reads the head of the PR it is about to merge, once)
    assert sorted(c for c in calls if c != base) == sorted([sha_of(live, stuck), sha_of(live, clean), sha_of(live, clean)])
    assert state_of(live, clean) == "merged"


def test_chat_merge_starts_a_stage_for_running_checks(live, chat, waits):
    pr = seed(live, 76, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    chat("/repo test")
    assert f"#76 PR #{pr}: merging" in chat("/merge 76")


def test_the_stage_waits_for_the_checks_and_merges(live, waits):
    pr = seed_running(live, 81)
    assert outcome_of(live, 81)["outcome"] == "merging"
    assert eventually(lambda: stage_of(live, 81).get("steps") and stage_of(live, 81)["steps"][-1]["name"] == "Checks",
                      seen=lambda: stage_of(live, 81))
    assert state_of(live, pr) == "open" and ctx_of(live).runtime.merge_stage_active(81)
    fake(live).set_check_state(sha_of(live, pr), "test", "success")
    set_state(live, pr, "clean")
    assert eventually(lambda: state_of(live, pr) == "merged",
                      seen=lambda: (state_of(live, pr), stage_of(live, 81)))
    wait_for_stages(live)
    assert merge_manager.merge_states(ctx_of(live).engine)[81] == "merged"
    assert stage_of(live, 81)["status"] == "succeeded"
    assert [s["name"] for s in stage_of(live, 81)["steps"]] == ["Rebase", "Checks", "Merge"]
    assert any("merged PR" in b for b in fake(live).comment_bodies(81))


def test_the_stage_fails_when_the_checks_fail(live, waits):
    pr = seed_running(live, 82)
    outcome_of(live, 82)
    fake(live).set_check_state(sha_of(live, pr), "test", "failure")
    assert eventually(lambda: merge_manager.merge_states(ctx_of(live).engine).get(82) == "merge_failed",
                      seen=lambda: (merge_manager.merge_states(ctx_of(live).engine).get(82), stage_of(live, 82)))
    wait_for_stages(live)
    assert state_of(live, pr) == "open"
    assert stage_of(live, 82)["category"] == "checks" and "CI failed: test" in stage_of(live, 82)["detail"]
    assert any("could not merge" in b for b in fake(live).comment_bodies(82))


def test_the_stage_publishes_a_board_event_at_the_end(live, waits):
    pr = seed_running(live, 83)
    events: list = []
    bus = ctx_of(live).bus
    original = bus.board
    bus.board = lambda workflow=None: (events.append(workflow), original(workflow))[1]
    try:
        outcome_of(live, 83)
        events.clear()  # the route's own event
        fake(live).set_check_state(sha_of(live, pr), "test", "success")
        set_state(live, pr, "clean")
        assert eventually(lambda: "default" in events, seen=lambda: events)
    finally:
        del bus.board


def test_a_new_commit_while_waiting_fails_the_stage(live, waits):
    pr = seed_running(live, 84)
    outcome_of(live, 84)
    assert eventually(lambda: stage_of(live, 84).get("steps"), seen=lambda: stage_of(live, 84))
    fake(live).set_head_sha(pr, "newsha")
    fake(live).set_checks("newsha", [])
    set_state(live, pr, "clean")
    wait_for_stages(live)
    assert state_of(live, pr) == "open"
    # whichever read sees the new head first (the stage's own look, or the gate's), the stage ends the same way
    assert merge_manager.merge_states(ctx_of(live).engine)[84] == "merge_failed"
    assert stage_of(live, 84)["status"] == "failed"
    assert "new commit" in stage_of(live, 84)["detail"]


def test_the_gate_waits_when_the_head_moved_after_the_stage_looked(live, waits):
    """The race behind the old flake, made certain: the stage saw the old head, the gate's own read sees a new commit
    that has no checks yet (`unstable`). The gate must not judge that commit; the stage ends with "new commit"."""
    pr = seed_running(live, 93)
    old = sha_of(live, pr)
    fake(live).set_head_sha(pr, "newsha")
    fake(live).set_checks("newsha", [])
    rules = merge_manager.get_rules(ctx_of(live).engine, "default", None)
    outcome, merged = merge_manager._decide(fake(live), ctx_of(live).engine, rules, 93, pr, 1, "low",
                                            expected_head=old)
    assert not merged and outcome is not None and outcome.outcome == "pending"
    assert state_of(live, pr) == "open"


def test_a_closed_pr_ends_the_stage(live, waits):
    pr = seed_running(live, 85)
    outcome_of(live, 85)
    fake(live).close_pr(pr)
    wait_for_stages(live)
    assert state_of(live, pr) == "closed"
    assert 85 not in merge_manager.merge_states(ctx_of(live).engine)
    assert merge_manager.stage_records(ctx_of(live).engine).get(85) is None  # the board has no stale badge
    from mifal.runtime.paths import RuntimePaths
    [rec] = merge_manager.list_stages(RuntimePaths(ctx_of(live).project), "85")  # the file keeps the history, closed
    assert rec.status == "failed" and rec.finished_at and all(s.status != "running" for s in rec.steps)


def test_turning_the_manager_off_stops_the_stage(live, waits):
    pr = seed_running(live, 86)
    outcome_of(live, 86)
    assert eventually(lambda: stage_of(live, 86).get("steps"), seen=lambda: stage_of(live, 86))
    # Turn it off while the PR is still pending and let the stage end first. Making the PR mergeable at the same
    # time races a stage that is past its last "turned off" check, and it could merge the now-clean PR.
    set_merge(live, False)
    wait_for_stages(live)
    stage = stage_of(live, 86)
    assert stage.get("status") == "failed" and "turned off" in str(stage), stage
    fake(live).set_check_state(sha_of(live, pr), "test", "success")
    set_state(live, pr, "clean")
    assert state_of(live, pr) == "open"


def test_a_second_press_does_not_start_a_second_stage(live, waits, monkeypatch):
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", 30.0)
    seed_running(live, 87)
    outcome_of(live, 87)
    rt = ctx_of(live).runtime
    first = dict(rt._stages)
    o = outcome_of(live, 87)
    assert o["outcome"] == "merging" and o["detail"] == "A merge is in progress."
    assert rt._stages == first


@pytest.fixture
def still_clock(waits, monkeypatch) -> StillClock:
    """The merge stage on a clock that stands still: it polls without a real wait, and its limits (the ceiling, the idle
    limit) expire only after `still_clock.go()`. Every poll and back-off takes its production time on that clock."""
    clock = StillClock()
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", PROD_WAIT_INTERVAL_S)
    monkeypatch.setattr(merge_stage, "time", SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(merge_stage, "asyncio", clock.asyncio())
    return clock


def set_max_wait(live, minutes: int) -> None:
    assert live.put(f"{R}/workflows/default/merge-rules", json={"checks_max_wait_min": minutes}).status_code == 200


def comments_of(live) -> int:
    return sum(1 for c in fake(live)._state.calls if c.startswith("create_comment"))


def tick(live):
    ctx = ctx_of(live)
    return merge_manager.run(ctx.project, ctx.engine, ctx.runtime, "default")


def test_no_check_ever_starts_the_stage_steps_aside_then_fails_on_its_retry(live, still_clock, monkeypatch):
    monkeypatch.setattr(merge_manager, "_CHECKS_IDLE_S", 100.0)
    pr = seed_running(live, 88)
    outcome_of(live, 88)
    assert eventually(lambda: stage_of(live, 88).get("steps"), seen=lambda: stage_of(live, 88))
    gh, real = fake(live), fake(live).get_pr
    # GitHub does not say mergeable yet: patch this first, or the stage can read the empty checks with a computed state
    monkeypatch.setattr(gh, "get_pr", lambda n: real(n).model_copy(update={"mergeable": None}))
    gh.set_checks(sha_of(live, pr), [])  # nothing is running any more
    still_clock.go()
    wait_for_stages(live)
    # the idle limit gives up the turn but keeps the place: "Stepped aside", the head is marked as retried
    rec = stage_of(live, 88)
    assert merge_manager.merge_states(ctx_of(live).engine)[88] == "pending"
    assert rec["category"] == "timeout" and rec["waiting"] is True and rec["stepped_aside"] is True
    assert rec["detail"].startswith("Stepped aside: ") and rec["auto_retried_head"] == sha_of(live, pr)
    assert ctx_of(live).runtime.line_holder("main") is None
    assert [r.number for r in merge_manager.line_rows(ctx_of(live).engine, "main")] == [88]
    # its next turn is the one retry; stuck again on the same head it goes to Failed with the reason
    monkeypatch.setattr(gh, "get_pr", real)  # GitHub has worked out the PR's state now: a check runs, and runs on
    gh.set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    tick(live)
    wait_for_stages(live)
    assert merge_manager.merge_states(ctx_of(live).engine)[88] == "merge_failed"
    rec = stage_of(live, 88)
    assert rec["category"] == "timeout" and not rec["waiting"] and rec["detail"].startswith("Merge failed")
    assert [r.number for r in merge_manager.line_rows(ctx_of(live).engine, "main")] == []


def test_checks_running_longer_than_the_old_limit_do_not_time_out(live, still_clock):
    pr = seed_running(live, 93)
    outcome_of(live, 93)

    def minutes() -> int:  # the detail is written on the poll after the clock moved
        rec = stage_of(live, 93)
        assert rec["status"] == "running", rec  # fail early and clearly if the stage stepped aside
        m = re.search(r"running (\d+)m", rec["detail"] or "")
        return int(m.group(1)) if m else 0

    still_clock.go(minutes=40)  # well past the old limit of 15, well before the ceiling of 60
    assert eventually(lambda: minutes() >= 16, seen=lambda: stage_of(live, 93))
    assert stage_of(live, 93)["status"] == "running"
    go_green(live, pr)
    wait_for_stages(live)
    assert state_of(live, pr) == "merged" and stage_of(live, 93)["status"] == "succeeded"


def test_checks_still_running_at_the_ceiling_wait_for_ci_and_the_tick_merges(live, still_clock):
    set_max_wait(live, 5)
    pr = seed_running(live, 94)
    outcome_of(live, 94)
    still_clock.go()
    wait_for_stages(live)
    stage = stage_of(live, 94)
    assert stage["waiting"] is True and stage["category"] == "timeout" and stage["detail"].startswith(
        "Stepped aside: Waiting for `test`")
    assert merge_manager.merge_states(ctx_of(live).engine)[94] == "pending"
    assert re.fullmatch(r"Stepped aside: Waiting for CI: test · \d+m\. Retries at its next turn\.",
                          board_card(live, 94)["merge_detail"])
    assert board_card(live, 94)["merge_step"] == "stepped_aside" and board_card(live, 94)["merge_line_pos"] == 1
    assert comments_of(live) == 0
    go_green(live, pr)
    tick(live)
    wait_for_stages(live)
    assert state_of(live, pr) == "merged"
    assert stage_of(live, 94)["steps"][0]["name"] == "Retry after stepping aside"


def test_one_github_timeout_in_the_wait_is_retried(live, still_clock, monkeypatch):
    pr = seed_running(live, 95)
    outcome_of(live, 95)
    assert eventually(lambda: stage_of(live, 95).get("steps"), seen=lambda: stage_of(live, 95))
    gh, real, left = fake(live), fake(live).get_pr, {"n": 1}

    def flaky_get_pr(number):
        if left["n"] > 0:
            left["n"] -= 1
            raise GitHubError("GitHub request timed out after 60s (GET repos/o/r/pulls/1)")
        return real(number)

    sha = sha_of(live, pr)
    monkeypatch.setattr(gh, "get_pr", flaky_get_pr)
    gh.set_check_state(sha, "test", "success")
    set_state(live, pr, "clean")
    wait_for_stages(live)
    assert left["n"] == 0 and state_of(live, pr) == "merged"


def test_three_github_timeouts_fail_the_stage_and_the_tick_retries_it_once(live, still_clock, monkeypatch):
    pr = seed_running(live, 96)
    outcome_of(live, 96)
    assert eventually(lambda: stage_of(live, 96).get("steps"), seen=lambda: stage_of(live, 96))
    gh, real, left = fake(live), fake(live).get_pr, {"n": 3}

    def flaky_get_pr(number):
        if left["n"] > 0:
            left["n"] -= 1
            raise GitHubError("GitHub request timed out after 60s (GET repos/o/r/pulls/1)")
        return real(number)

    monkeypatch.setattr(gh, "get_pr", flaky_get_pr)
    wait_for_stages(live)
    stage = stage_of(live, 96)
    assert stage["category"] == "error" and stage["cause"] == "github"
    assert "GitHub did not answer: GitHub request timed out after 60s" in stage["detail"] and "(3 attempts)" in stage["detail"]
    go_green(live, pr)
    tick(live)
    wait_for_stages(live)
    assert state_of(live, pr) == "merged" and stage_of(live, 96)["steps"][0]["name"] == "Retry after GitHub error"


def test_a_failed_github_retry_is_not_retried_by_the_tick_again(live, waits):
    pr = seed(live, 97, "low")
    head = sha_of(live, pr)
    merge_manager.write_stage(ctx_of(live).engine, 97, {
        "status": "failed", "pr": pr, "head": head, "detail": "Merge failed: x.", "category": "error",
        "cause": "github", "auto_retried_head": head, "steps": [], "finished_at": "2026-01-01T00:00:00+00:00"})
    assert tick(live).outcomes[0].outcome == "merge_failed"


def running_record(live, number: int) -> tuple[int, str]:
    pr = seed(live, number, "low")
    head = sha_of(live, pr)
    fake(live).set_checks(head, [GhCheck(name="test", state="success")])
    set_state(live, pr, "clean")
    merge_manager.write_stage(ctx_of(live).engine, number, {
        "status": "running", "pr": pr, "head": head, "detail": "", "category": None,
        "started_at": "2026-01-01T00:00:00+00:00",
        "steps": [{"name": "Checks", "status": "running", "detail": "", "started_at": "2026-01-01T00:00:00+00:00",
                   "finished_at": None}]})
    return pr, head


def test_a_stage_interrupted_by_a_restart_is_retried_once_by_the_tick(live, waits):
    pr, head = running_record(live, 190)
    assert merge_manager.interrupt_stages(ctx_of(live).engine) == [190]
    record = stage_of(live, 190)
    assert record["status"] == "failed" and record["category"] == "error" and record["cause"] == "restart"
    tick(live)
    wait_for_stages(live)
    assert state_of(live, pr) == "merged"
    record = stage_of(live, 190)
    assert record["steps"][0]["name"] == "Retry after restart" and record["auto_retried_head"] == head


def test_a_hidden_stage_row_stays_hidden_after_a_restart(live, waits):
    running_record(live, 192)
    engine = ctx_of(live).engine
    merge_manager.write_stage(engine, 192, None)  # the card's latest-stage view was cleared; the rows stay as history
    merge_manager.write_stage(engine, 192, {**stage_of(live, 192), "status": "running", "n": 3}, shown=False)
    assert 192 not in merge_manager.stage_records(engine)
    assert merge_manager.interrupt_stages(engine) == [192]
    assert 192 not in merge_manager.stage_records(engine)  # failed, and still not on the card


def test_a_second_interruption_on_the_same_head_waits_for_a_person(live, waits):
    pr, head = running_record(live, 191)
    engine = ctx_of(live).engine
    merge_manager.write_stage(engine, 191, {**merge_manager.stage_records(engine)[191], "auto_retried_head": head})
    assert merge_manager.interrupt_stages(engine) == [191]
    outcome = tick(live).outcomes[0]
    assert outcome.outcome == "merge_failed" and "interrupted by a restart" in outcome.detail
    assert state_of(live, pr) != "merged"


def test_a_permanent_github_error_fails_at_once(live, still_clock, monkeypatch):
    seed_running(live, 98)
    outcome_of(live, 98)
    assert eventually(lambda: stage_of(live, 98).get("steps"), seen=lambda: stage_of(live, 98))
    monkeypatch.setattr(fake(live), "get_pr", lambda n: (_ for _ in ()).throw(GitHubError("GitHub returned HTTP 404 for x")))
    wait_for_stages(live)
    stage = stage_of(live, 98)
    assert stage["category"] == "error" and stage["detail"].count("HTTP 404") == 1 and not stage.get("cause")


def test_the_real_adapter_messages_are_classified_as_the_stage_expects():
    from mifal.github.gh import GhCliGitHub

    for status in (403, 404, 422):
        err = GhCliGitHub._error("GET", "repos/o/r/pulls/1", "", f"gh: Not Found (HTTP {status})")
        assert merge_stage._GH_PERMANENT.search(str(err)), status
    transient = GhCliGitHub._error("GET", "repos/o/r/pulls/1", "", "gh: Bad Gateway (HTTP 502)")
    assert not merge_stage._GH_PERMANENT.search(str(transient))


def test_a_rate_limit_in_the_wait_loop_waits_and_goes_on(live, still_clock, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from mifal.runtime.ports import GitHubRateLimited

    pr = seed_running(live, 99)
    outcome_of(live, 99)
    assert eventually(lambda: stage_of(live, 99).get("steps"), seen=lambda: stage_of(live, 99))
    gh, real, left = fake(live), fake(live).get_pr, {"n": 1}

    def limited_get_pr(number):
        if left["n"] > 0:
            left["n"] -= 1
            err = GitHubRateLimited("GitHub rate limit exceeded")
            err.reset_at = datetime.now(timezone.utc) + timedelta(seconds=1)
            raise err
        return real(number)

    go_green(live, pr)  # before the patch: the helpers read the PR too
    monkeypatch.setattr(gh, "get_pr", limited_get_pr)
    wait_for_stages(live)
    assert left["n"] == 0 and state_of(live, pr) == "merged"


def test_waiting_for_ci_then_red_checks_take_the_checks_path(live, still_clock):
    set_max_wait(live, 5)
    pr = seed_running(live, 100)
    outcome_of(live, 100)
    still_clock.go()
    wait_for_stages(live)
    assert stage_of(live, 100)["waiting"] is True and comments_of(live) == 0
    fake(live).set_check_state(sha_of(live, pr), "test", "failure")
    tick(live)
    wait_for_stages(live)
    stage = stage_of(live, 100)
    assert stage["category"] == "checks" and not stage.get("waiting")
    assert merge_manager.merge_states(ctx_of(live).engine)[100] == "merge_failed"
    assert comments_of(live) == 1


def fail_on_red_checks(live, number: int) -> int:
    """A stage that waits for its check, then fails because the check went red; returns the PR number."""
    pr = seed_running(live, number)
    outcome_of(live, number)
    assert eventually(lambda: stage_of(live, number).get("steps"), seen=lambda: stage_of(live, number))
    fake(live).set_check_state(sha_of(live, pr), "test", "failure")
    wait_for_stages(live)
    assert stage_of(live, number)["status"] == "failed" and stage_of(live, number)["category"] == "checks"
    return pr


def go_green(live, pr: int) -> None:
    fake(live).set_check_state(sha_of(live, pr), "test", "success")
    set_state(live, pr, "clean")


def test_the_dialog_skips_a_failed_task_while_the_checks_are_still_red_and_says_why(live, waits):
    pr = fail_on_red_checks(live, 89)
    started = stage_of(live, 89)["started_at"]
    r = live.post(f"{R}/workflows/default/merge", json={"number": None}).json()["outcomes"]
    assert [(o["number"], o["outcome"]) for o in r] == [(89, "checks")] and r[0]["detail"] == "CI failed: test."
    assert stage_of(live, 89)["started_at"] == started and state_of(live, pr) == "open"  # no new stage


def test_the_dialog_retries_a_failed_task_after_a_green_rerun(live, waits):
    pr = fail_on_red_checks(live, 90)
    go_green(live, pr)
    assert merge(live) == {90: "merged"}
    assert [s["name"] for s in stage_of(live, 90)["steps"]][0] == "Retry after checks passed"
    assert state_of(live, pr) == "merged"


def failed_record(live, number: int, pr: int, category: str, finished_at: str) -> None:
    merge_manager.write_stage(ctx_of(live).engine, number, {
        "status": "failed", "pr": pr, "head": sha_of(live, pr), "detail": "Merge failed: x.", "category": category,
        "steps": [], "started_at": "2026-01-01T00:00:00+00:00", "finished_at": finished_at})


def test_the_dialog_retries_when_a_check_ran_after_the_failure(live, waits):
    pr = seed(live, 91, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending")])
    fake(live).set_check_state(sha_of(live, pr), "test", "success")  # CI ran after the failure below
    failed_record(live, 91, pr, "conflict", "2026-01-01T00:00:01+00:00")
    assert merge(live) == {91: "merged"}
    assert stage_of(live, 91)["steps"][0]["name"] == "Retry after new checks"


def test_a_failure_that_is_not_about_checks_is_skipped_unless_asked_per_task(live, waits):
    pr = seed(live, 92, "low")
    set_state(live, pr, "blocked")
    fake(live).set_checks(sha_of(live, pr), [])
    assert merge_started(live) == {92: "blocked"}  # the gate refuses it: no stage at all
    failed_record(live, 92, pr, "conflict", "2999-01-01T00:00:00+00:00")
    set_state(live, pr, "clean")
    o = live.post(f"{R}/workflows/default/merge", json={"number": None}).json()["outcomes"][0]
    assert o["outcome"] == "merge_failed" and "nothing changed since" in o["detail"]
    assert merge(live, 92) == {92: "merged"}  # a per-task retry always runs


def wait_rules(live, on: bool = True) -> None:
    assert live.put(f"{R}/workflows/default/merge-rules", json={"wait_for_checks": on}).json()["wait_for_checks"] is on


def test_max_wait_rule_round_trips_and_is_validated(live):
    assert rules(live)["checks_max_wait_min"] == 60
    for bad in (4, 241):
        assert live.put(f"{R}/workflows/default/merge-rules", json={"checks_max_wait_min": bad}).status_code == 422
    set_max_wait(live, 90)
    assert rules(live)["checks_max_wait_min"] == 90


def test_wait_for_checks_round_trips(live):
    wait_rules(live)
    assert rules(live)["wait_for_checks"] is True
    wait_rules(live, False)
    assert rules(live)["wait_for_checks"] is False


# ---- a run that replaced the PR's head is never merged on risk alone (issue 198) -----------------------


def write_replaced(live, number: int, pr: int, seq: int = 1) -> None:
    from mifal.schemas import ReplacedPr

    write_run_json(live, number, seq, replaced=ReplacedPr(pr=pr, old_head="a" * 40, new_head="b" * 40))


def test_a_replaced_pr_head_is_not_auto_merged_at_low_risk(live):
    pr = seed(live, 70, "low")
    write_replaced(live, 70, pr)
    out = outcome_of(live, 70)
    assert out["outcome"] == "needs_review"
    assert out["detail"] == f"PR #{pr} was replaced by run 1: review before merging"
    assert state_of(live, pr) == "open"


def test_a_replaced_pr_head_merges_once_a_person_reviewed_it(live):
    pr = seed(live, 71, "low")
    write_replaced(live, 71, pr)
    assert merge(live, 71) == {71: "needs_review"}
    live.post(f"{R}/issues/71/reviewed", json={"reviewed": True})
    assert merge(live, 71) == {71: "merged"} and state_of(live, pr) == "merged"


def test_a_run_that_did_not_replace_its_pr_still_auto_merges_at_low_risk(live):
    pr = seed(live, 72, "low")
    assert merge(live, 72) == {72: "merged"} and state_of(live, pr) == "merged"


def test_a_run_record_that_cannot_be_read_holds_the_pr_for_review(live):
    pr = seed(live, 73, "low")
    ctx_of(live).project.root.joinpath(".mifal/runtime/73/runs/1/run.json").write_text("{not json", encoding="utf-8")
    out = outcome_of(live, 73)
    assert out["outcome"] == "needs_review" and "could not read run 1 of #73" in out["detail"]
    assert state_of(live, pr) == "open"


def add_run(live, number: int, seq: int, pr: int) -> None:
    with Session(ctx_of(live).engine) as s:
        s.add(RunRow(ticket=str(number), seq=seq, kind="issue", status="succeeded", issue_number=number, pr_number=pr,
                     risk_json='{"level": "low", "note": ""}', workflow_id="default"))
        s.commit()
    write_run_json(live, number, seq)


def test_a_later_run_on_a_replaced_pr_still_waits_for_review(live):
    pr = seed(live, 74, "low")
    write_replaced(live, 74, pr)  # run 1 replaced the head
    add_run(live, 74, 2, pr)  # run 2 continued on the branch: its record has no note
    out = outcome_of(live, 74)
    assert out["outcome"] == "needs_review"
    assert out["detail"] == f"PR #{pr} was replaced by run 1: review before merging"
    live.post(f"{R}/issues/74/reviewed", json={"reviewed": True})
    assert merge(live, 74) == {74: "merged"}


# ---- a draft PR of a succeeded run is undrafted by the merge manager (#634) ----------------------


def make_draft(live, pr: int) -> None:
    with fake(live)._mutate() as s:
        for p in s.prs:
            if p.number == pr:
                p.draft = True


def is_draft(live, pr: int) -> bool:
    return fake(live).get_pr(pr).draft


def run_events(live, number: int) -> list[str]:
    import json

    from mifal.runtime.paths import RuntimePaths

    path = RuntimePaths(ctx_of(live).project).events(str(number), 1)
    return [json.loads(line)["message"] for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def no_undraft_waits(monkeypatch):
    from mifal.github import undraft as undraft_mod

    monkeypatch.setattr(undraft_mod, "_sleep", lambda s: None)


def test_a_draft_pr_of_a_succeeded_run_is_undrafted_and_joins_the_line(live, no_undraft_waits):
    pr = seed(live, 80, "low")
    make_draft(live, pr)
    assert merge(live, 80) == {80: "merged"}
    assert not is_draft(live, pr)
    assert "Marked PR #%d ready (the Done step could not)" % pr in run_events(live, 80)


def test_a_graphql_error_on_the_undraft_is_tried_again_on_the_next_pass_without_sleeping(live, monkeypatch):
    from mifal.github import undraft as undraft_mod
    from mifal.runtime.ports import GitHubGraphQLError

    pr = seed(live, 81, "low")
    make_draft(live, pr)
    slept = []
    monkeypatch.setattr(undraft_mod, "_sleep", slept.append)
    fake(live).fail_next("mark_pr_ready", GitHubGraphQLError("GitHub refused to mark pull request ready: [{'message': 'x'}]"))
    assert outcome_of(live, 81)["outcome"] == "draft" and is_draft(live, pr)
    assert merge(live, 81) == {81: "merged"}
    assert slept == []  # the merge line never sleeps for a retry


def test_when_the_undraft_always_fails_the_gate_is_draft_with_the_reason(live, no_undraft_waits):
    from mifal.runtime.ports import GitHubGraphQLError

    pr = seed(live, 82, "low")
    make_draft(live, pr)
    fake(live).fail_next("mark_pr_ready", GitHubGraphQLError("GitHub refused to mark pull request ready: [{'message': 'x'}]"), times=50)
    o = outcome_of(live, 82)
    assert o["outcome"] == "draft"
    assert "mark it ready for review" in o["detail"] and "Marking it ready failed" in o["detail"]
    assert is_draft(live, pr)


@pytest.mark.parametrize("status", ["cancelled", "failed", "running"])
def test_a_draft_of_a_run_that_did_not_succeed_is_not_touched(live, status):
    pr = seed(live, 83, "low", status=status)
    make_draft(live, pr)
    merge_started(live, 83)
    assert is_draft(live, pr)
    assert not any("Marked PR" in m for m in run_events(live, 83))


def test_a_draft_that_is_not_on_a_mifal_branch_is_not_touched(live):
    pr = seed(live, 84, "low")
    with fake(live)._mutate() as s:
        for p in s.prs:
            if p.number == pr:
                p.draft, p.head = True, "someone/their-branch"
    outcome_of(live, 84)
    assert is_draft(live, pr)


def test_mark_ready_route_undrafts_and_answers_the_board(live, no_undraft_waits):
    pr = seed(live, 85, "low")
    make_draft(live, pr)
    r = live.post(f"{R}/issues/85/mark-ready")
    assert r.status_code == 200, r.text
    assert not is_draft(live, pr)


def test_mark_ready_route_without_a_pr_is_409(live):
    ctx = ctx_of(live)
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=86, title="T", labels_json="[]", workflow_id="default"))
        s.commit()
    r = live.post(f"{R}/issues/86/mark-ready")
    assert r.status_code == 409 and "has no PR yet" in r.text


def test_mark_ready_route_answers_502_when_github_keeps_refusing(live, no_undraft_waits):
    from mifal.runtime.ports import GitHubGraphQLError

    pr = seed(live, 87, "low")
    make_draft(live, pr)
    fake(live).fail_next("mark_pr_ready", GitHubGraphQLError("GitHub refused to mark pull request ready: [{'message': 'x'}]"), times=50)
    r = live.post(f"{R}/issues/87/mark-ready")
    assert r.status_code == 502 and "could not mark the PR ready" in r.json()["detail"]
    assert is_draft(live, pr)


def test_check_names_of_the_base_head_are_suggested(live):
    port = fake(live)
    sha = port.get_ref_sha(port.default_branch())
    port.set_checks(sha, [GhCheck(name="test", state="success"), GhCheck(name="lint", state="success"),
                          GhCheck(name="test", state="failure"), GhCheck(name="quarantine", state="failure")])
    r = live.get(f"{R}/workflows/default/merge-rules/check-names")
    assert r.status_code == 200
    assert r.json() == {"names": ["lint", "test"]}  # sorted, unique, the optional quarantine job left out
    assert live.get(f"{R}/workflows/nope/merge-rules/check-names").status_code == 404


def test_check_names_are_empty_when_github_fails(live, monkeypatch):
    port = fake(live)

    def boom(sha):
        raise GitHubError("down")

    monkeypatch.setattr(port, "list_checks", boom)
    r = live.get(f"{R}/workflows/default/merge-rules/check-names")
    assert r.status_code == 200
    assert r.json() == {"names": []}


def test_a_safety_net_pr_never_auto_merges_when_the_net_gate_refuses(live):
    """R43: an `auto` risk level does not merge a net scenario PR that fails the gate (here: 2 passes on the base)."""
    from mifal.schemas import ChildTicket, NetLoopState

    net, ordinary = seed(live, 20, "low"), seed(live, 21, "low")
    fake(live).add_labels(20, ["safety-net-scenario"])
    d = ctx_of(live).project.mifal_dir / "net"
    d.mkdir(parents=True, exist_ok=True)
    state = NetLoopState(issue=1, children=[ChildTicket(issue=20, kind="scenario", passes_on_base=2, approvals=1)])
    (d / "1.loop.json").write_text(state.model_dump_json(), encoding="utf-8")
    assert merge(live) == {20: "needs_review", 21: "merged"}
    assert state_of(live, net) == "open" and state_of(live, ordinary) == "merged"
