# Board manager (5/7: visibility)

The board manager watches a repo's board for problems. It **detects, records and logs** them (1/7), and for every open
problem an **agent** writes an analysis and options that the owner applies with one click (2/7). The manager never acts
on its own unless the owner lets it (levels, below).

## Setting

Global defaults and per-repo overrides, like the other settings. Global: `manager` in the Settings page (Board manager
section), `{enabled, levels, model, escalation_model, daily_cap_usd, sweep_interval_s, stuck_factor, max_auto_per_cause,
paused}`. Repo: the same fields under `runtime.manager` in the repo's config.yaml; a field that is missing (or null)
inherits the global value, and `levels` lists only the actions the repo changes. The effective value is
`settings.effective_manager(global, repo)` (`load_manager(project)` reads both fresh); every reader of the manager uses it.

| Field | Default |
|---|---|
| `enabled` | off |
| `model` / `escalation_model` | `claude-sonnet-5-5` / `claude-opus-5-5` |
| `daily_cap_usd` | 5 (the agent's budget per UTC day and repo; 0 = no agent calls) |
| `sweep_interval_s` | 300 |
| `stuck_factor` | 3 (a step is stuck at that many times its usual duration, and at least 20 minutes) |
| `max_auto_per_cause` | 2 |
| `paused` | off |

It is off for every repo except mifal's own (`barakbl/mifal`): `profile.migrate_manager` writes `runtime.manager.enabled:
true` there once at the runtime's start (a marker in the repo's `.migrations` folder, written either way, so a person who
turns it off keeps it off). While it is off the loop reads and writes nothing. It is re-read on every sweep, so turning
it on takes effect within one sweep interval (or at the next attention event). An unknown level, an action that is not in
the catalog, a negative cap or a bad model name is a 422 on `PUT /api/settings` and `PUT /api/repos/<repo>/settings`.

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
`options`), `confidence` (0 to 1) and `escalate`. The actions are the catalog below; the brief lists the ones that are
not `off`, with their parameters.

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

## Actions, levels and safety

`runtime/manager/actions.py` is the catalog. Each action has a name, a parameter schema (validated before it runs), a
description for the prompt, an `undo` when one is possible, and a call to code that already exists. None has logic of its own.

* Run: `resume`, `retry_scratch`, `send_back(note)`, `answer_environment_retry`.
* CI and merge: `rerun_failed_jobs`, `retry_merge`, `rebase`, `quarantine_test(test_id)` (opens the quarantine PR of
  `flaky.py`). There is no standalone "rebase this PR": `rebase` runs the merge manager for the ticket, which rebases a
  PR that is behind its base.
* Board: `cancel_run`, `park` (to the Backlog), `reorder_ready(before)`, `reorder_merge_line(before)`, `close_issue(reason)`.
* Follow-up: `open_ticket(title, body)`, `change_setting(key, value)`. Only `max_concurrent`, `max_concurrent_checks`
  (a machine-wide setting), `local_tests` and `merge_tests` may be changed; any other key is refused (409).
* Questions: `draft_answer(text)` (logs a `draft` event) and `answer(text)`. For a **product or design question**
  (`question`: planner questions, ticket changed, overlap) the manager drafts the answer: the inbox item shows
  "Answer: <draft>" (recommended), the alternatives, and "Write my own" (opens the review form with the draft). The
  manager never answers one by itself, whatever the level (`auto.PRODUCT_NEVER_AUTO`, and a second check in the
  action). For an **environment problem** `answer_environment_retry` (Retry, when the cause is gone) and `answer` (the
  text is a note: the run goes back to the Coder) apply by themselves when their level is `auto`. Such an answer goes
  through `Runtime.answer_review` and is recorded with `answer_source: manager` ("Answered by the manager"); the
  `action` event has the option's reason (`why`).

**Levels:** `runtime.manager.levels.<action>` is `off`, `suggest` or `auto`. Defaults: `resume`, `send_back`,
`answer_environment_retry`, `rerun_failed_jobs` and `retry_merge` are `auto`; everything else is `suggest`. An `off`
action is never offered: it is left out of the brief, taken out of the stored decision even when the agent returns it,
and refused when applied (if the recommended option goes, nothing else is applied for the owner). A `suggest` action is a
button. When the recommendation is `auto` the manager applies it, logs an `action` event ("Manager did X", with the data
of its Undo) and the problem is `handling`. A decision with no option left leaves the plain item.

**Safety:** at most 2 automatic actions per problem cause (`auto_actions`; the third decision is a suggestion); **Pause**
(`runtime.manager.paused`, a toggle in the board toolbar) makes the manager suggest-only; an automatic action never runs
while the ticket has an active run (or review rerun) or merge stage, or while Claude's usage limit is in effect;
`close_issue`, `cancel_run` and `change_setting` are `auto` only when the owner sets them in `levels`, and the settings
page warns when one is. A failed automatic action writes an `error` event and leaves the suggestion.

## Undo

`POST /manager/events/<id>/undo` takes back an `action` (or the owner's `owner_choice`) event and writes an `undo` event;
the original gets `data.undone`. `resume`, `retry_scratch` and `send_back` cancel the new run if it has not started
(409 once it has); `park` and `reorder_ready` move the card back to its workflow and place; `reorder_merge_line` puts it
back before the card that followed it; `change_setting` restores the old value; `close_issue` reopens the issue (its
local run records were deleted when it closed); `open_ticket` closes the new issue. The rest cannot be undone, and their
event says so ("It cannot be undone: ..."). An Undo is the owner saying no: the problem goes back to `open` and from then
on the manager only suggests for that cause, so Undo never buys more automatic tries. The board toolbar shows **Undo**
for the newest automatic action of the last 24 hours.

## Visibility

The owner always sees what the manager saw, decided and did (5/7).

* **Board card.** A card with a manager problem carries one line, a link to that problem in the log: "Manager suggests:
  <recommended option> (<why>)" while a problem waits for the owner; "Manager: <what it did> (2m ago)" with **Undo** for an
  automatic action of the last hour (gone once undone or older); "Manager: looking into it" for an open problem. Nothing
  shows while the manager is off.
* **Log page** `/r/<repo>/manager` (More menu, "Manager"). The timeline newest first, grouped by UTC day: detected, decided
  (analysis and options), acted (auto), owner chose, undone, resolved. Each entry shows the ticket, the cause, the model
  and cost, and **Undo** where it is available. Filters: kind, "Needs me", "Acted automatically". Each day has a line:
  handled alone (automatic actions not undone), waiting for the owner (problems whose decision fell that day and still
  wait), and the agent's cost. `?problem=<key>` highlights one problem's entries.
* **Telegram.** Every automatic action sends one message with an **Undo** button (`mu:<repo>:<event id>`). The same
  event is never sent twice (the newest event seen per repo is kept in the home setting `chat_manager_actions`, so a
  restart repeats nothing, and what exists when a repo is first seen is not news), and a second automatic action of the
  same kind on the same cause is not told again. It follows the "run failed" switch. A suggestion goes out as buttons
  like any attention item.
* **Daily digest.** `runtime.manager.digest` (default off): at the first sweep after 08:00 UTC, one inbox item (a
  `manager` item without options; **Dismiss** removes it) and its Telegram message say what the manager handled alone
  yesterday, how many problems wait now, and the cost. A day with nothing to say sends nothing.

<<<<<<< HEAD
## Learning

Every choice the owner makes on a manager item is written to the brain as a raw `feedback` entry (redacted):

* an option picked, the item dismissed, an action undone, an answer edited before it was sent (`apply {option, params}`
  with `params` the owner's rewrite), an action applied from the chat, a level made automatic;
* each entry holds the kind of problem, a summary of the cause, the options offered, the choice and the owner's reason when
  there is one, and asks the librarian to fold it into `repos/<owner>/<name>/conventions/how-the-owner-handles-<kind>.md`,
  "How the owner handles <kind>".

Writing the entry never fails the click: no vault or no repo name means no entry. Once the librarian's note is merged
(`docs/brain.md`), the manager's brief for the next problem of that kind carries it (cut to 1,500 characters, marked
untrusted) under "What the owner usually does".

**Promotion offers.** When the owner picked the same action for the same kind of problem 3 times in the last 30 days, with
no undo of it since (an undo resets the count; dismissals and other actions do not count), the next item of that kind
shows "Always do this automatically for <kind>?" (`promotion` on the attention item). One click
(`POST .../manager/problems/<key>/promote`) sets the action's level to `auto` for this repo and logs it. Actions that stay
owner-set (`close_issue`, `cancel_run`, `change_setting`) are never offered, nor is an action already `auto` or `off`.
**The manager never changes a level itself**: only this click and the settings page write one.

## Discuss

The **Discuss** button of a manager item opens the run chat (`docs/run-chat.md`) under the item, with the manager's
analysis, its options (with their reasons and parameters), the events of the problem and the manager's own brief (ticket,
run, CI, board) loaded as context. The chat only proposes: its `manager_action` cards use the same action catalog and
levels as the options. A proposal for an action that is `off`, unknown or has parameters that do not fit is dropped.
Confirming a card calls `POST .../manager/problems/<key>/act {action, params, label}`, which behaves like a click on an
option: same checks, same Undo data, same `owner_choice` event (with `source: "chat"`), the problem goes to `handling`,
and the brain entry is written.

=======
>>>>>>> origin/main
## API

* `GET /api/repos/<repo>/manager/problems[?state=]`
* `GET /api/repos/<repo>/manager/events?limit=&kind=&ticket=&auto=&needs_me=&before_id=` (newest first, 1 to 500, default
  100; `auto=true` keeps what the manager did by itself, `needs_me=true` the events of problems that wait for the owner,
  `before_id` gives the next page). An `action` or `owner_choice` event also carries the `model` and `cost_usd` of its decision.
* `GET /api/repos/<repo>/manager/summary?days=14`: per UTC day, newest first, `{day, handled_alone, waiting, cost_usd}`
* `POST /api/repos/<repo>/manager/problems/<key>/apply {option}`: runs the option (404 unknown problem, 409 when it does
  not wait for a choice, the option does not exist or the run state refuses the action, 502 for GitHub)
* `POST /api/repos/<repo>/manager/problems/<key>/dismiss`
* `POST /api/repos/<repo>/manager/problems/<key>/chat {messages}`: Discuss (404 unknown problem, 502 when the agent fails)
* `POST /api/repos/<repo>/manager/problems/<key>/act {action, params, label}`: applies an action the chat proposed (404, 409 as `apply`)
* `POST /api/repos/<repo>/manager/problems/<key>/promote`: makes the offered action automatic (409 when there is no offer)
* `POST /api/repos/<repo>/manager/events/<id>/undo` (404 unknown event, 409 not undoable, undone already, or the state no longer fits)
* `GET /api/repos/<repo>/manager/status` and `PUT .../manager/pause {paused}`: `{enabled, paused, waiting}` for the toolbar
  (effective values; `waiting` = problems that wait for the owner; Pause writes the repo's override)
* `GET /api/manager/catalog`: every action with `group`, `description`, `undo_note`, `default_level` and `risky` (the Settings page)
