"""The action catalog as the settings page shows it (docs/manager.md): group, one line, the undo note, the default."""

from __future__ import annotations

from ...schemas import ACTION_NAMES, ManagerCatalogEntry
from . import levels
from .actions import ACTIONS

GROUPS = ("Run", "CI & merge", "Board", "Follow-up", "Questions")

#: name -> (group, one-line description, undo note)
_META: dict[str, tuple[str, str, str]] = {
    "resume": ("Run", "Continue a failed or interrupted run from where it stopped.", "Undo cancels the new run if it has not started."),
    "retry_scratch": ("Run", "Start the ticket again from scratch.", "Undo cancels the new run if it has not started."),
    "send_back": ("Run", "Send the finished run back to the Coder with a note.", "Undo cancels the new run if it has not started."),
    "answer_environment_retry": ("Run", "Answer an environment problem with Retry once the cause is gone.", "Cannot be undone: the run it continued stays."),
    "rerun_failed_jobs": ("CI & merge", "Run the failed CI jobs again.", "Cannot be undone: a CI run that started cannot be stopped from here."),
    "retry_merge": ("CI & merge", "Run the merge again after a cause that has passed.", "Cannot be undone: a merge cannot be taken back."),
    "mark_reviewed": (
        "CI & merge", "Mark a PR held for you as reviewed, so the merge manager merges it. Only your click: the manager never does it.",
        "Undo takes the review mark off again."),
    "rebase": ("CI & merge", "Rebase the PR on its base branch.", "Cannot be undone: the rebase has been pushed."),
    "rebase_onto_base": (
        "CI & merge", "Drop the leading commits named for another ticket (a merged blocker; carried commits after an own commit stay) and move the run's own commits onto the base, then resume.",
        "Cannot be undone: the rebase has been pushed (the old head is kept at refs/mifal/replaced/)."),
    "quarantine_test": ("CI & merge", "Open the PR that quarantines a flaky test.", "Cannot be undone: close the PR by hand."),
    "cancel_run": ("Board", "Cancel the ticket's active or queued run.", "Cannot be undone: retry the ticket instead."),
    "wait": (
        "Board", "Nothing is wrong: the step waits for a baseline or a slot. Check again later.",
        "Nothing to undo: it changes nothing."),
    "stop_processes": (
        "Run", "Stop the processes a step left running on its own (a runaway loop, a forgotten server).",
        "Cannot be undone: a stopped process cannot be started again."),
    "park": ("Board", "Move the ticket to its workflow's Backlog and cancel its active run.", "Undo moves the card back to Ready and queues a new run from the start (the cancelled run is not revived)."),
    "reorder_ready": ("Board", "Move the ticket in the Ready column.", "Undo puts the card back."),
    "reorder_merge_line": ("Board", "Move the PR in the merge line.", "Undo puts the PR back before the one that followed it."),
    "close_issue": ("Follow-up", "Close the GitHub issue and delete its local run records.", "Undo reopens the issue; the run records are gone."),
    "open_ticket": ("Follow-up", "Open a follow-up GitHub issue.", "Undo closes the new issue."),
    "change_setting": ("Follow-up", "Change one of a few settings (concurrency, test modes).", "Undo restores the old value."),
    "draft_answer": ("Questions", "Save a draft answer for you to read.", "Nothing to undo: it only saves a draft."),
    "answer": ("Questions", "Answer the ticket's question.", "Cannot be undone: the run it continued stays."),
    "note_sibling": (
        "Board", "The umbrella inspector tells a sibling ticket that another sub-ticket's change affects it.",
        "Undo hides the note and drops it from the sibling run's next prompt."),
    "pause_run": (
        "Board", "The umbrella inspector pauses a sibling's run because it would build on something that is no longer true.",
        "Undo lifts the pause and the run goes on."),
    "replan": (
        "Board", "The umbrella inspector sends a sibling back to its Planner with a note (mid-run: at the next step; open PR: "
        "a feedback run; merged: a follow-up ticket).",
        "Undo cancels the new run if it has not started; a stopped run cannot be put back."),
    "run_as_one": (
        "Board", "The umbrella inspector runs a tightly coupled umbrella as one: the sub-tickets merge into mifal/umbrella-N and "
        "one PR goes to main.", "Undo goes back to separate runs while no sub-PR has merged into the branch."),
    "demote": (
        "Board", "The track record's offer: stop doing an automatic action by itself for one kind of problem (the level becomes suggest).",
        "Undo puts the level back to auto."),
    "keep_review_model": (
        "Board", "The model check's offer: keep the review model for questions and reviews.", "Nothing changed, so nothing to undo."),
    "review_back_to_sonnet": (
        "Board", "The model check's offer: decide questions and reviews with this repo's normal model and effort again.",
        "Undo puts the old review model and effort back."),
    "ask_again_later": (
        "Board", "The model check's offer: ask again after 20 more items.", "Nothing changed, so nothing to undo."),
    "teach_repo": (
        "Board", "The harness review's offer: write the cases where the recommendations missed to the brain for this repo.",
        "Cannot be undone: the librarian folds the entry into its note."),
    "report_mifal": (
        "Follow-up", "The harness review's offer: open a redacted issue about the misses on mifal's own public repo. Sent only on your click.",
        "Cannot be undone: close the issue on GitHub."),
    "open_cause_ticket": (
        "Follow-up", "The cause card's offer: open a ticket for the cause (what happened, the cause, the evidence, what it cost, "
        "and a first criterion that fails today). Only your click: the manager never does it.",
        "Undo closes the new issue."),
}
if tuple(_META) != tuple(ACTION_NAMES) or any(g not in GROUPS for g, _, _ in _META.values()):
    raise RuntimeError("the action UI catalog and the ManagerAction schema differ")


def catalog() -> list[ManagerCatalogEntry]:
    """Every action in the order of `ACTION_NAMES`."""
    out: list[ManagerCatalogEntry] = []
    for name in ACTIONS:
        group, summary, undo_note = _META[name]
        out.append(ManagerCatalogEntry(
            name=name, group=group, description=summary, undo_note=undo_note,
            default_level=levels.default_level(name),
            risky=name in levels.NEVER_AUTO_UNLESS_EXPLICIT,
        ))
    return out
