"""The engine's minute loop merges ready PRs on its own (fake GitHub); the rules and the global switch still apply."""

from __future__ import annotations

import asyncio

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from mifal.runtime.ports import GhCheck
from test_merge_manager import board_card, fake, merge_on, seed, set_merge, set_state, sha_of, state_of  # noqa: F401  (fixtures)


def tick(live) -> None:
    """One pass of the engine's minute loop (the 60 s sleep is not waited for)."""
    asyncio.run(ctx_of(live).runtime._merge_tick())


def merge_calls(live) -> list[str]:
    return [c for c in fake(live).state.calls if c.startswith("merge_pr")]


def test_a_tick_merges_a_green_auto_pr_without_the_route(live):
    pr = seed(live, 90, "low")
    tick(live)
    assert state_of(live, pr) == "merged"
    assert board_card(live, 90)["merge_state"] == "merged"


def test_a_tick_leaves_failing_and_pending_checks_alone(live):
    failing, pending = seed(live, 91, "low"), seed(live, 92, "low")
    set_state(live, failing, "blocked")
    fake(live).set_checks(sha_of(live, pending), [GhCheck(name="test", state="pending")])
    set_state(live, pending, "unstable")
    tick(live)
    assert state_of(live, failing) == "open" and state_of(live, pending) == "open"
    assert board_card(live, 91)["merge_state"] == "blocked"  # the skip is visible on the board
    assert board_card(live, 92)["merge_state"] == "pending"
    assert merge_calls(live) == []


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
