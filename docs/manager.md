# Board manager (2/7: the agent, suggest-only)

The board manager watches a repo's board for problems. It **detects, records and logs** them (1/7), and for every open
problem an **agent** writes an analysis and options that the owner applies with one click (2/7). The manager never acts
on its own yet.

## Setting

`runtime.manager.enabled` in `<repo>/.mifal/config.yaml` (default off). `runtime.manager.daily_cap_usd` (default 5) is the agent's budget per UTC day and
repo. While it is off the loop reads and writes
nothing. It is re-read on every sweep, so turning it on takes effect within five minutes (or at the next attention
event).

## The loop

`Runtime._manager_loop` (owner only) sweeps every 5 minutes and whenever the hub publishes an `attention` event. A sweep
runs in a thread, so it never blocks the other loops. A broken detector is logged (and written to the activity log as
an `error` event); the others still run and the problems of the broken one are left as they were. An exception in a
sweep is logged and the loop goes on. After a sweep the loop asks the agent about what is open (below).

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

## The agent

Role `manager` (seed `agents/agent-manager.md`; a repo's own copy wins). It is read-only and answers a validated JSON:
`analysis` (2 to 4 sentences), `options` (2 to 4, each `{action, params, label, why}`), `recommended` (an index into
`options`), `confidence` (0 to 1) and `escalate`. The actions are `resume`, `send_back` (`params.note`), `retry_env`,
`rerun_ci` and `retry_merge`; the action catalog (#412) adds the rest.

Its brief holds the ticket, the latest run (steps and the end of the failing step's output), the CI failures, the other
cards on the board, the earlier decisions on this ticket and what the owner chose for this kind of problem before. Every
part is cut to a size limit and redacted; issue text and logs are marked `<untrusted>`.

* **Sonnet** decides first. **Opus** gets the same brief when `confidence < 0.6`, when `escalate` is true, or when the
  owner already applied a choice for this cause and it is still there 10 minutes later (then Opus decides alone). Opus's
  answer is the one shown. Both calls are `decision` events with model, tokens and cost.
* An invalid or failed answer is asked for once more. After a second failure an `error` event says why, the plain item
  stays, and the problem is left alone for an hour.
* **Budget:** the cost of today's `decision` events (UTC day) is compared with `daily_cap_usd` before each call. Above
  it there is no agent call, a "Manager budget reached today" event is written once a day per problem, and the plain
  item stays (the problem stays `open`).

## States

`open` (needs a decision) -> `waiting_owner` (a decision is shown) -> `handling` (the owner applied an option; an
`owner_choice` event) -> `resolved` (the cause is gone) or, if it is still there after 10 minutes, `waiting_owner`
again with Opus's new decision. **Dismiss** makes it `ignored`: the same cause is never asked again, a new cause has a
new key.

## The inbox and Telegram

A `waiting_owner` problem is an attention item of kind `manager`: its summary is the analysis, its `options` are the
buttons (the recommended one stands out), and Dismiss ends it. While it exists, the plain item of the same cause is not
listed (the manager's own detectors still read the raw list, so the problem is not resolved by that). After Dismiss the
plain item shows again. Telegram pushes the item with one button per option (the recommended one starred) and
`Dismiss`; the switch is `notify_run_failed`.

## API

* `GET /api/repos/<repo>/manager/problems[?state=]`
* `GET /api/repos/<repo>/manager/events?limit=` (newest first, 1 to 500, default 100)
* `POST /api/repos/<repo>/manager/problems/<key>/apply {option}`: runs the option (404 unknown problem, 409 when it does
  not wait for a choice, the option does not exist or the run state refuses the action, 502 for GitHub)
* `POST /api/repos/<repo>/manager/problems/<key>/dismiss`
