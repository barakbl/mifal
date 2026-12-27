"""`runtime/states.py`: the named questions about a run status and `ticket_state()` (docs/states.md).

`RULES` is the one source of the truth table: the 512 combinations below are checked against it, and the table in
docs/states.md is rendered from it (so the page cannot drift from the code)."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from mifal.runtime import states

ANY = "*"
#: (issue, run, started, PR, merge) -> state; the first row that matches wins. `merge` only matters for a
#: succeeded run with a PR on an open issue; a "-" there means no merge bucket was looked at.
RULES: list[tuple[str, str, str, str, str, str]] = [
    ("closed", "none", ANY, ANY, ANY, "closed"),
    ("closed", ANY, ANY, "merged", ANY, "merged"),
    ("closed", "succeeded", ANY, "open", ANY, "merged"),
    ("closed", ANY, ANY, ANY, ANY, "closed"),
    ("open", "none", ANY, ANY, ANY, "backlog"),
    ("open", "waiting", ANY, ANY, ANY, "waiting_owner"),
    ("open", "queued", "yes", ANY, ANY, "waiting_owner"),
    ("open", "queued", "no", ANY, ANY, "waiting_slot"),
    ("open", "running", ANY, ANY, ANY, "running"),
    ("open", "interrupted", ANY, ANY, ANY, "running"),
    ("open", "succeeded", ANY, "none", ANY, "merged"),
    ("open", "succeeded", ANY, ANY, "needs_review", "needs_review"),
    ("open", "succeeded", ANY, ANY, "merging", "merging"),
    ("open", "succeeded", ANY, ANY, "merge_failed", "merge_failed"),
    ("open", "succeeded", ANY, ANY, "-", "needs_review"),
    ("open", "failed", ANY, ANY, ANY, "failed"),
    ("open", "cancelled", ANY, ANY, ANY, "cancelled"),
]
ISSUES = ("open", "closed")
RUNS = ("none", "queued", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted")
STARTED = ("no", "yes")
PRS = ("none", "open", "merged", "closed")
MERGES = ("-", "needs_review", "merging", "merge_failed")


def _expected(issue: str, run: str, started: str, pr: str, merge: str) -> str:
    for r_issue, r_run, r_started, r_pr, r_merge, state in RULES:
        if all(want in (ANY, got) for want, got in zip((r_issue, r_run, r_started, r_pr, r_merge), (issue, run, started, pr, merge))):
            return state
    raise AssertionError("no rule")


def _call(issue: str, run: str, started: str, pr: str, merge: str, **extra: object) -> str:
    return states.ticket_state(
        issue_state=issue, run_status=None if run == "none" else run, started=started == "yes",
        pr_number=None if pr == "none" else 7, pr_state=None if pr == "none" else pr,
        merge=None if merge == "-" else merge, **extra,  # type: ignore[arg-type]
    )


def render_truth_table() -> str:
    lines = ["| Issue | Latest run | Started | PR | Merge | State |", "|---|---|---|---|---|---|"]
    for row in RULES:
        lines.append("| " + " | ".join("any" if c == ANY else f"`{c}`" for c in row[:5]) + f" | **{row[5]}** |")
    return "\n".join(lines)


@pytest.mark.parametrize("combo", list(itertools.product(ISSUES, RUNS, STARTED, PRS, MERGES)))
def test_truth_table(combo: tuple[str, str, str, str, str]) -> None:
    assert _call(*combo) == _expected(*combo)


def test_every_state_is_reachable_and_listed() -> None:
    seen = {_call(*c) for c in itertools.product(ISSUES, RUNS, STARTED, PRS, MERGES)}
    seen |= {
        states.ticket_state(issue_state="open", trigger=True),
        states.ticket_state(issue_state="open", open_blocked=True),
    }
    assert seen == set(states.TICKET_STATES)
    assert len(states.TICKET_STATES) == 13


def test_a_trigger_label_makes_a_card_without_an_active_run_ready() -> None:
    assert states.ticket_state(issue_state="open", trigger=True) == "ready"
    assert states.ticket_state(issue_state="open", run_status="failed", trigger=True) == "ready"
    assert states.ticket_state(issue_state="open", run_status="succeeded", pr_number=3, trigger=True) == "ready"
    assert states.ticket_state(issue_state="open", run_status="running", trigger=True) == "running"
    assert states.ticket_state(issue_state="open", run_status="waiting", trigger=True) == "waiting_owner"


def test_an_open_blocker_holds_a_ticket_back() -> None:
    assert states.ticket_state(issue_state="open", open_blocked=True) == "waiting_blocker"
    assert states.ticket_state(issue_state="open", run_status="queued", open_blocked=True) == "waiting_blocker"
    assert states.ticket_state(issue_state="open", run_status="queued", started=True, open_blocked=True) == "waiting_owner"


def test_which_queued_runs_wait_for_a_slot() -> None:
    for blocked in (False, True):
        assert states.ticket_state(issue_state="open", run_status="queued", kind="feedback", open_blocked=blocked) == "waiting_slot"
    assert states.ticket_state(issue_state="open", run_status="queued", kind="feedback", started=True) == "waiting_owner"
    assert states.ticket_state(issue_state="open", run_status="queued", kind="explore") == "running"
    assert states.ticket_state(issue_state="open", run_status="queued", kind="verify") == "running"
    assert states.ticket_state(issue_state="open", run_status="queued", kind="issue") == "waiting_slot"


def test_a_closed_issue_is_judged_by_its_run_when_it_is_not_final() -> None:
    """The home page counts a closed issue with a run like an open one (docs/states.md, "One question, two answers")."""
    assert states.ticket_state(issue_state="closed", run_status="failed", closed_is_final=False) == "failed"
    assert states.ticket_state(issue_state="closed", run_status="running", closed_is_final=False) == "running"
    assert states.ticket_state(issue_state="closed", run_status="succeeded", pr_number=2, closed_is_final=False) == "merged"
    assert states.ticket_state(issue_state="closed", closed_is_final=False) == "closed"


@pytest.mark.parametrize(
    ("question", "members"),
    [
        (states.is_active, {"queued", "running", "waiting", "interrupted"}),
        (states.is_live, {"queued", "running", "interrupted"}),
        (states.is_executing, {"running", "interrupted"}),
        (states.is_queued_or_running, {"queued", "running"}),
        (states.is_in_flight, {"running", "waiting"}),
        (states.can_hold_label_request, {"running", "waiting", "interrupted"}),
        (states.is_listed_active, {"queued", "running", "waiting"}),
        (states.is_finished, {"succeeded", "failed", "cancelled"}),
        (states.is_stopped, {"succeeded", "failed", "cancelled", "interrupted"}),
        (states.is_failed_or_cancelled, {"failed", "cancelled"}),
        (states.is_succeeded_or_failed, {"succeeded", "failed"}),
        (states.is_cancelled_or_interrupted, {"cancelled", "interrupted"}),
        (states.is_failed_or_interrupted, {"failed", "interrupted"}),
        (states.is_succeeded_or_waiting, {"succeeded", "waiting"}),
        (states.is_settled, {"succeeded", "failed", "waiting", "interrupted"}),
        (states.needs_run_record, {"queued", "running", "interrupted", "waiting", "failed", "cancelled"}),
        (states.is_resumable_step, {"failed", "cancelled", "interrupted", "waiting"}),
    ],
)
def test_named_questions(question, members: set[str]) -> None:  # type: ignore[no-untyped-def]
    for status in states.RUN_STATUSES:
        assert question(status) is (status in members), (question.__name__, status)
    assert question(None) is False
    assert question("pending") is False


def test_the_docs_table_is_the_table_in_the_code() -> None:
    page = (Path(__file__).resolve().parents[2] / "docs" / "states.md").read_text()
    assert render_truth_table() in page
    for name in states.TICKET_STATES:
        assert f"`{name}`" in page
    for fn in (n for n in dir(states) if n.startswith(("is_", "can_", "needs_")) and callable(getattr(states, n))):
        assert f"`{fn}`" in page, f"docs/states.md does not describe {fn}"
