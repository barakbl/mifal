# Board manager (1/7: detect and record)

The board manager watches a repo's board for problems. This first step only **detects, records and logs**: there is no
agent and no action yet.

## Setting

`runtime.manager.enabled` in `<repo>/.mifal/config.yaml` (default off). While it is off the loop reads and writes
nothing. It is re-read on every sweep, so turning it on takes effect within five minutes (or at the next attention
event).

## The loop

`Runtime._manager_loop` (owner only) sweeps every 5 minutes and whenever the hub publishes an `attention` event. A sweep
runs in a thread, so it never blocks the other loops. A broken detector is logged (and written to the activity log as
an `error` event); the others still run and the problems of the broken one are left as they were. An exception in a
sweep is logged and the loop goes on.

## What is detected

| kind | cause |
|---|---|
| `question`, `environment`, `run_failed`, `merge_failed`, `needs_review` | the repo's attention list |
| `red_ci` | a mifal PR whose required checks failed, with no active run or merge stage ("Checks not passing") |
| `stuck_step` | a step running longer than 3x its usual duration (median of earlier runs) and at least 20 minutes |
| `idle_card` | a card Ready for over 2 hours with free slots and no run, or a card waiting for the owner over 12 hours |
| `loop` | the same check failing with the same test ids 3 times in one run, or the same failure reason on 2 consecutive runs of a ticket |

Each problem has a **cause key**: a hash of kind, ticket, run, head sha and failing ids. The same cause gives the same
key on every sweep. A problem whose cause is gone becomes `resolved`.

## Tables (the repo's DB)

* `manager_problems`: key, kind, ticket, first/last seen, state (`open`, `handling`, `waiting_owner`, `resolved`,
  `ignored`), automatic actions taken, last decision id.
* `manager_events`: the activity log (`detected`, `decision`, `action`, `owner_choice`, `undo`, `resolved`, `error`) with
  time, text and link. Later tickets write here with `runtime/manager/store.add_event`.

## API (read-only)

* `GET /api/repos/<repo>/manager/problems[?state=]`
* `GET /api/repos/<repo>/manager/events?limit=` (newest first, 1 to 500, default 100)
