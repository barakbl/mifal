# States: what state is this run, and this ticket, in

One module answers it: `server/src/mifal/runtime/states.py`. Nothing else in `server/src/mifal` tests a run's status
against a literal set (`tests/test_states_guard.py` fails if one appears). Ask a named question instead.

## Run statuses

| Status | Meaning |
|---|---|
| `queued` | Waiting for the scheduler. A queued run that has `started_at` is a continuation after the owner answered a review. |
| `running` | An executor owns it. |
| `waiting` | Parked on a question for the owner. |
| `interrupted` | The engine stopped (restart, crash) and has not resumed it yet. |
| `succeeded`, `failed`, `cancelled` | Final. |

A step has the same statuses plus `pending` and `skipped`. Where a site tests a step with one of the sets below, it uses the same question.

## Named questions about a status

Each takes a status string (or `None`) and returns a bool.

| Question | Statuses | Meaning |
|---|---|---|
| `is_active` | queued, running, waiting, interrupted | Not finished: the ticket still has work in progress. |
| `is_live` | queued, running, interrupted | The engine owns the card. A run waiting for the owner is not live. |
| `is_executing` | running, interrupted | Running, or was running when the engine stopped. |
| `is_queued_or_running` | queued, running | The runs the home page lists as live. |
| `is_in_flight` | running, waiting | Has started and has not ended (a run or a step). |
| `can_hold_label_request` | running, waiting, interrupted | Can be mid-flight when a label change arrives. |
| `is_listed_active` | queued, running, waiting | What the dashboard and the chat list as active (interrupted is left out). |
| `is_finished` | succeeded, failed, cancelled | The run has ended. |
| `is_stopped` | succeeded, failed, cancelled, interrupted | Not moving: when a watcher reports it. |
| `is_failed_or_cancelled` | failed, cancelled | Ended without success: may be retried. |
| `is_succeeded_or_failed` | succeeded, failed | Ended with a verdict (a run or a step). |
| `is_cancelled_or_interrupted` | cancelled, interrupted | Stopped from outside. |
| `is_failed_or_interrupted` | failed, interrupted | A run the owner has to look at (the attention list). |
| `is_succeeded_or_waiting` | succeeded, waiting | A run the reviews can be asked again on. |
| `is_settled` | succeeded, failed, waiting, interrupted | A label request may change the run's workflow. |
| `needs_run_record` | all but succeeded | The board needs run.json for the card. |
| `is_resumable_step` | failed, cancelled, interrupted, waiting | A step a recovery run picks up again. |

## One question, two answers

The sets differ on purpose or by history. This ticket changed none of them; each is its own follow-up if it is a bug.

| Question | Site A | Site B | Intended? |
|---|---|---|---|
| Is it active? | `is_active` (queued, running, waiting, interrupted): board overlaps, prod verify, engine, sync | `is_listed_active` (no interrupted): dashboard, chat | Looks accidental: an interrupted run is on the board but not in the dashboard's or the chat's active list. |
| Is it live? | `is_live` (no waiting): the board column of a card | `is_active` (with waiting): the board's overlap check | Looks intended: an overlap matters for a parked run too. |
| Is it running? | `is_executing` (running, interrupted): the home counts, recovery | `is_queued_or_running` (queued, running): the home page's live list | Two questions (work in progress vs. what to list): looks intended, but an interrupted run is missing from the live list. |
| Can a label request touch it? | `can_hold_label_request` (running, waiting, interrupted): the label-request check on the latest run | `is_in_flight` (running, waiting): the sweep of runs a request may apply to | Unclear: the sweep leaves out an interrupted run that the check includes. |
| Is the closed issue's run a state? | Board `_stack_state`: a closed issue is `closed` or `merged` whatever its run did | Home counts: a closed issue with a run counts by the run | Looks accidental (a closed issue with a failed run is `failed` on the home page and `closed_not_planned` on the stack). |
| Does the attention list show it? | `is_failed_or_interrupted`: an interrupted run is a failure item | `ticket_state`: interrupted is `running` | Looks intended: the owner has to resume it. |

## `ticket_state()`

`ticket_state()` returns the coarse state of a ticket from its issue state, its latest run, its PR and its merge state:
`backlog`, `ready`, `waiting_blocker`, `waiting_slot`, `running`, `waiting_owner`, `failed`, `cancelled`, `needs_review`, `merging`, `merge_failed`, `merged`, `closed`.
It takes plain values, not rows. Its merge state is read from the merge tables through `merge_store.py` (`merge_outcomes` for the task's current run, `merge_stages` for the latest stage, `merge_marks` for the review mark); a new run does not see the outcome of an earlier one. Callers:

* the home page counts (`Hub._counts`), which maps each state to a counter;
* the sub-ticket chip on the board (`board._stack_state`), which maps a state to its chip;
* the chat status screen and the attention list use the named questions above (their rules, such as leaving out an interrupted run, are not a ticket state).

`is_failed_ticket` is true for `failed` and `cancelled`.

The board's placement of a card in the column of its workflow node is not a ticket state and stays in `board.py`.

Extra inputs that the table below does not vary: `trigger` (the issue carries the workflow's trigger label: `ready` for a ticket with no active run), `open_blocked` (an open blocker: `waiting_blocker` for a ticket with no run or an `issue` run that never started; a `feedback` run is not held back for a blocker), `kind` (a queued run that never started: an `issue` run is `waiting_blocker` or `waiting_slot`, a `feedback` run, such as a send-back, is `waiting_slot` also with an open blocker, any other kind is `running`) and `closed_is_final` (False: a closed issue is judged by its run, which is what the home page does).

## Truth table

Every combination of issue state, latest run status, started, PR and merge state, as rows of the first matching rule.
`tests/test_states.py` checks all 512 combinations against these rows, and that this table is the one in the test.

| Issue | Latest run | Started | PR | Merge | State |
|---|---|---|---|---|---|
| `closed` | `none` | any | any | any | **closed** |
| `closed` | any | any | `merged` | any | **merged** |
| `closed` | `succeeded` | any | `open` | any | **merged** |
| `closed` | any | any | any | any | **closed** |
| `open` | `none` | any | any | any | **backlog** |
| `open` | `waiting` | any | any | any | **waiting_owner** |
| `open` | `queued` | `yes` | any | any | **waiting_owner** |
| `open` | `queued` | `no` | any | any | **waiting_slot** |
| `open` | `running` | any | any | any | **running** |
| `open` | `interrupted` | any | any | any | **running** |
| `open` | `succeeded` | any | `none` | any | **merged** |
| `open` | `succeeded` | any | any | `needs_review` | **needs_review** |
| `open` | `succeeded` | any | any | `merging` | **merging** |
| `open` | `succeeded` | any | any | `merge_failed` | **merge_failed** |
| `open` | `succeeded` | any | any | `-` | **needs_review** |
| `open` | `failed` | any | any | any | **failed** |
| `open` | `cancelled` | any | any | any | **cancelled** |

## The `usage_limit` wait (#398)

A `waiting` run with `wait_reason == "usage_limit"` (and no `waiting_step`) was paused because the account's Claude
usage limit refused an agent call. It does not wait for the owner: no question and no attention item is made for it,
and `ticket_state()` reports `waiting_slot`. The step it stopped at is marked cancelled with the summary "Paused:
Claude usage limit, resumes at HH:MM"; no retry or fix round is counted. `wait_until` holds the resume time (reset
time + 1 minute); the engine resumes the run itself at that time (see `workflows.md`).
