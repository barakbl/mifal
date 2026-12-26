"""What state is this ticket (or run) in: the one module that answers it (docs/states.md).

Two layers, both pure (no I/O, no imports from the rest of mifal):

* named questions about a run status string (`is_active`, `is_live`, ...). Every literal set of run statuses in
  mifal lives here and nowhere else (`tests/test_states_guard.py` fails otherwise). The sets are different on
  purpose: they are what the call sites used when they were collected here, so no behaviour changed. Where two
  sites answer one question with two sets, docs/states.md lists the pair.
* `ticket_state()`: the coarse state of a ticket from its issue state, its latest run and its merge state.

The same helpers answer for step statuses where a site tests a step with the same set (`is_in_flight`,
`is_succeeded_or_failed`, `is_resumable_step`): a step status is a run status plus `pending` and `skipped`.
"""

from __future__ import annotations

from typing import Literal

# ---- run statuses --------------------------------------------------------------------------------

#: queued: waiting for the scheduler. running: an executor owns it. waiting: parked on a question for the owner.
#: interrupted: the engine stopped (restart, crash) and has not resumed it yet. The other three are final.
RUN_STATUSES = ("queued", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted")

ACTIVE = ("queued", "running", "waiting", "interrupted")
LIVE = ("queued", "running", "interrupted")
EXECUTING = ("running", "interrupted")
QUEUED_OR_RUNNING = ("queued", "running")
IN_FLIGHT = ("running", "waiting")
LABEL_REQUEST_HOLDERS = ("running", "waiting", "interrupted")
LISTED_ACTIVE = ("queued", "running", "waiting")
FINISHED = ("succeeded", "failed", "cancelled")
STOPPED = ("succeeded", "failed", "cancelled", "interrupted")
FAILED_OR_CANCELLED = ("failed", "cancelled")
SUCCEEDED_OR_FAILED = ("succeeded", "failed")
CANCELLED_OR_INTERRUPTED = ("cancelled", "interrupted")
FAILED_OR_INTERRUPTED = ("failed", "interrupted")
SUCCEEDED_OR_WAITING = ("succeeded", "waiting")
SETTLED = ("succeeded", "failed", "waiting", "interrupted")
NEEDS_RECORD = ("queued", "running", "interrupted", "waiting", "failed", "cancelled")
RESUMABLE_STEP = ("failed", "cancelled", "interrupted", "waiting")


def is_active(status: str | None) -> bool:
    """Not finished: queued, running, waiting for the owner or interrupted. The ticket still has work in progress."""
    return status in ACTIVE


def is_live(status: str | None) -> bool:
    """The engine owns the card: queued, running or interrupted. A run waiting for the owner is not live."""
    return status in LIVE


def is_executing(status: str | None) -> bool:
    """Running, or was running when the engine stopped: counts as work in progress on the home page."""
    return status in EXECUTING


def is_queued_or_running(status: str | None) -> bool:
    """Queued or running: the runs the home page lists as live."""
    return status in QUEUED_OR_RUNNING


def is_in_flight(status: str | None) -> bool:
    """Running or waiting (a run or a step): has started and has not ended."""
    return status in IN_FLIGHT


def can_hold_label_request(status: str | None) -> bool:
    """A run that can be mid-flight when a label change arrives: running, waiting or interrupted."""
    return status in LABEL_REQUEST_HOLDERS


def is_listed_active(status: str | None) -> bool:
    """Queued, running or waiting: what the dashboard and the chat list as active (an interrupted run is left out)."""
    return status in LISTED_ACTIVE


def is_finished(status: str | None) -> bool:
    """Succeeded, failed or cancelled: the run has ended."""
    return status in FINISHED


def is_stopped(status: str | None) -> bool:
    """Finished, or interrupted: the run is not moving, which is when a watcher reports it."""
    return status in STOPPED


def is_failed_or_cancelled(status: str | None) -> bool:
    """Ended without success: the run may be retried."""
    return status in FAILED_OR_CANCELLED


def is_succeeded_or_failed(status: str | None) -> bool:
    """Ended with a verdict (not cancelled): a run or a step that has a result to report."""
    return status in SUCCEEDED_OR_FAILED


def is_cancelled_or_interrupted(status: str | None) -> bool:
    """Stopped from outside: cancelled by the owner or interrupted by a restart."""
    return status in CANCELLED_OR_INTERRUPTED


def is_failed_or_interrupted(status: str | None) -> bool:
    """A run the owner has to look at: failed, or interrupted and not resumed."""
    return status in FAILED_OR_INTERRUPTED


def is_succeeded_or_waiting(status: str | None) -> bool:
    """Succeeded, or parked on a review question: a run the reviews can be asked again on."""
    return status in SUCCEEDED_OR_WAITING


def is_settled(status: str | None) -> bool:
    """Not queued, running or cancelled: a label request may change the run's workflow."""
    return status in SETTLED


def needs_run_record(status: str | None) -> bool:
    """The board needs run.json for the card (current nodes, branches, error): all but a succeeded run."""
    return status in NEEDS_RECORD


def is_resumable_step(status: str | None) -> bool:
    """A step that a recovery run picks up again: failed, cancelled, interrupted or waiting."""
    return status in RESUMABLE_STEP


# ---- the ticket ----------------------------------------------------------------------------------

TicketState = Literal[
    "backlog", "ready", "waiting_blocker", "waiting_slot", "running", "waiting_owner", "failed", "cancelled",
    "needs_review", "merging", "merge_failed", "merged", "closed",
]
TICKET_STATES: tuple[str, ...] = (
    "backlog", "ready", "waiting_blocker", "waiting_slot", "running", "waiting_owner", "failed", "cancelled",
    "needs_review", "merging", "merge_failed", "merged", "closed",
)
MergeState = Literal["needs_review", "merging", "merge_failed"]


def is_failed_ticket(state: str) -> bool:
    """A ticket state that ended without success: `failed` or `cancelled`."""
    return state in ("failed", "cancelled")


def ticket_state(
    *,
    issue_state: str,
    run_status: str | None = None,
    started: bool = False,
    kind: str = "issue",
    pr_number: int | None = None,
    pr_state: str | None = None,
    merge: MergeState | None = None,
    trigger: bool = False,
    open_blocked: bool = False,
    closed_is_final: bool = True,
    wait_reason: str | None = None,
) -> TicketState:
    """The coarse state of a ticket from its issue state, latest run and merge state (docs/states.md).

    `run_status` is the latest run's status (None: no run yet), `started` whether it has a `started_at`, `kind` its
    kind, `pr_number`/`pr_state` its PR, `merge` the bucket of a succeeded run with an open PR (None: not looked
    at, so `needs_review`), `trigger` whether the issue carries the workflow's trigger label and `open_blocked`
    whether an open blocker holds it back.

    A closed issue ends the ticket (`closed`, or `merged` when its PR merged) unless `closed_is_final` is False:
    the home page counts a closed issue by its run like an open one and skips one that never ran.
    A run paused by the Claude usage limit (`wait_reason == "usage_limit"`) waits for the engine, not for the owner: `waiting_slot`.
    A waiting run, or a queued continuation (`started`), is `waiting_owner`. A queued run that never started is
    `waiting_blocker` or `waiting_slot` when it is an issue run, `waiting_slot` when it is a feedback run (the scheduler holds back only issue runs for a blocker), and `running` for any other kind. A succeeded run
    with an open PR is in the merge state; with no PR (or a closed issue) it is `merged`, meaning done."""
    closed = issue_state == "closed"
    if run_status is None:
        if closed:
            return "closed"
        if open_blocked:
            return "waiting_blocker"
        return "ready" if trigger else "backlog"
    if closed and closed_is_final:
        merged = pr_state == "merged" or (pr_state in (None, "", "open") and run_status == "succeeded" and pr_number is not None)
        return "merged" if merged else "closed"
    if run_status == "waiting" and wait_reason == "usage_limit":
        return "waiting_slot"
    if run_status == "waiting" or (run_status == "queued" and started):
        return "waiting_owner"
    if run_status == "queued":
        if kind == "feedback":
            return "waiting_slot"
        if kind != "issue":
            return "running"
        return "waiting_blocker" if open_blocked else "waiting_slot"
    if run_status in EXECUTING:
        return "running"
    if trigger:
        return "ready"
    if run_status == "succeeded":
        if pr_number is not None and not closed:
            return merge or "needs_review"
        return "merged"
    return "cancelled" if run_status == "cancelled" else "failed"
