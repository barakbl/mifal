"""Board merge manager: rules by risk level, conflicts, checks, review marks, API and chat (fake GitHub)."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import merge_manager
from mifal.chat.base import IncomingMessage
from mifal.db import IssueRow, RunRow
from mifal.runtime.ports import GitHubError
from mifal.schemas import MergeRules

ALLOWED = "111"


def fake(live):
    return ctx_of(live).runtime.ports.github


def seed(live, number: int, risk: str | None, *, status: str = "succeeded") -> int:
    """A task on the default board with a finished run and an open PR; returns the PR number."""
    ctx = ctx_of(live)
    fake(live).add_issue(f"Task {number}", number=number)
    pr = fake(live).create_pr(f"mifal/issue-{number}", "main", f"T{number}", "")
    risk_json = f'{{"level": "{risk}", "note": ""}}' if risk else None
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=number, title=f"Task {number}", labels_json="[]", workflow_id="default"))
        s.add(RunRow(ticket=str(number), seq=1, kind="issue", status=status, issue_number=number,
                     pr_number=pr.number, pr_url=pr.url, risk_json=risk_json, workflow_id="default"))
        s.commit()
    return pr.number


def merge(live, number: int | None = None) -> dict[int, str]:
    r = live.post(f"{R}/workflows/default/merge", json={"number": number})
    assert r.status_code == 200, r.text
    return {o["number"]: o["outcome"] for o in r.json()["outcomes"]}


def state_of(live, pr: int) -> str:
    return fake(live).get_pr(pr).state


def test_default_rules_and_validation(live):
    assert live.get(f"{R}/workflows/default/merge-rules").json() == {
        "method": "squash", "levels": {"low": "auto", "medium": "review", "high": "review"}}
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


def test_conflict_is_never_merged_even_when_reviewed(live):
    pr = seed(live, 15, "low")
    gh = fake(live)
    with gh._mutate() as s:
        s.conflicts.append(pr)
    live.post(f"{R}/issues/15/reviewed", json={"reviewed": True})
    assert merge(live) == {15: "conflict"}
    assert state_of(live, pr) == "open"
    assert not any(c.startswith("merge_pr") for c in gh.state.calls)


def test_failing_checks_are_skipped(live):
    pr = seed(live, 16, "low")
    gh = fake(live)
    with gh._mutate() as s:
        s.pr_checks[str(pr)] = "blocked"
    assert merge(live) == {16: "checks"}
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
    assert merge(live) == {19: "merged"} and len(calls) == 3
    pr2 = seed(live, 20, "low")
    monkeypatch.setattr(type(gh), "get_pr",
                        lambda self, n: real(self, n).model_copy(update={"mergeable": None}))
    assert merge(live, 20) == {20: "unknown"}
    assert real(gh, pr2).state == "open"


def test_github_refusal_is_reported_not_raised(live, monkeypatch):
    seed(live, 21, "low")

    def refuse(self, number, method="squash"):
        raise GitHubError("GitHub returned HTTP 405: not mergeable")

    monkeypatch.setattr(type(fake(live)), "merge_pr", refuse)
    r = live.post(f"{R}/workflows/default/merge", json={}).json()
    assert [(o["outcome"], "405" in o["detail"]) for o in r["outcomes"]] == [("error", True)]


def test_busy_run_is_rejected(live):
    assert merge_manager._lock.acquire(blocking=False)
    try:
        assert live.post(f"{R}/workflows/default/merge", json={}).status_code == 409
    finally:
        merge_manager._lock.release()


def test_reviewed_needs_a_task_on_a_board(live):
    assert live.post(f"{R}/issues/999/reviewed", json={"reviewed": True}).status_code == 404


def test_rules_round_trip_in_manager(live):
    engine = ctx_of(live).engine
    saved = merge_manager.set_rules(engine, "default", MergeRules(method="merge", levels={"high": "auto"}))
    assert merge_manager.get_rules(engine, "default") == saved
    assert saved.levels == {"low": "auto", "medium": "review", "high": "auto"}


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
    assert f"#30 PR #{low}: merged" in reply and f"#31 PR #{medium}: needs_review" in reply
    assert "marked as reviewed" in chat("/reviewed 31")
    assert "merged" in chat("/merge 31") and state_of(live, medium) == "merged"
    assert "not a known task" in chat("/reviewed 4040")
    assert chat("/reviewed").startswith("Usage")


def test_chat_merge_rejects_unlisted_users(live, chat):
    pr = seed(live, 32, "low")
    assert chat("/merge", user="999").startswith("Not authorized")
    assert chat("/reviewed 32", user="999").startswith("Not authorized")
    assert state_of(live, pr) == "open"
