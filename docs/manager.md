# Board manager (5/7: visibility)

The board manager watches a repo's board for problems. It **detects, records and logs** them (1/7), and for every open
problem an **agent** writes an analysis and options that the owner applies with one click (2/7). The manager never acts
on its own unless the owner lets it (levels, below).

## Setting

Global defaults and per-repo overrides, like the other settings. Global: `manager` in the Settings page (Board manager
section), `{enabled, levels, model, escalation_model, review_model, review_effort, daily_cap_usd, sweep_interval_s, stuck_factor, max_auto_per_cause,
paused}`. Repo: the same fields under `runtime.manager` in the repo's config.yaml; a field that is missing (or null)
inherits the global value, and `levels` lists only the actions the repo changes. The effective value is
`settings.effective_manager(global, repo)` (`load_manager(project)` reads both fresh); every reader of the manager uses it.

| Field | Default |
|---|---|
| `enabled` | off |
| `model` / `escalation_model` | `claude-sonnet-5-5` / `claude-opus-5-5` |
| `effort` / `escalation_effort` | `medium` / `medium` (`low`, `medium` or `high`: how hard each model thinks; at `low` it rarely opens files) |
| `review_model` / `review_effort` | `claude-opus-5-5` / `high` (decides a problem whose run waits at a User review, see "The agent") |
| `daily_cap_usd` | 5 (the agent's budget per UTC day and repo; 0 = no agent calls) |
| `sweep_interval_s` | 300 |
| `stuck_factor` | 3 (a step is stuck at that many times its usual duration, and at least 20 minutes) |
| `max_auto_per_cause` | 2 |
| `paused` | off |
| `report_misses` | on (the harness review may offer "Report to mifal", see "Learning"; a value that is not a boolean is a 422) |

It is off for every repo except mifal's own (`barakbl/mifal`): `profile.migrate_manager` writes `runtime.manager.enabled:
true` there once at the runtime's start (a marker in the repo's `.migrations` folder, written either way, so a person who
turns it off keeps it off). While it is off the loop reads and writes nothing. It is re-read on every sweep, so turning
it on takes effect within one sweep interval (or at the next attention event). An unknown level, an action that is not in
the catalog, a negative cap or a bad model name or effort is a 422 on `PUT /api/settings` and `PUT /api/repos/<repo>/settings`.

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
| `runaway_process` | a process an agent step started (#487), re-parented to pid 1 (it runs on its own, outside the agent's tool call), using at least 50% CPU for 3 minutes while the step still runs. One problem per pid, with the ticket, step, pid, shortened command, CPU and run time. No model call: the decision is canned, `stop_processes` recommended. `stop_processes` is `auto` by default. |
| `stuck_step` | a step running longer than 3x its usual duration (median of the last 5 finished runs of the step, the one number the summary and the brief both show) and at least 20 minutes. A step that waits for the **baseline** of the base branch (its own tests finished) or for a **check slot**, and whose wait is progressing, is not stuck. It is raised when the wait stopped moving (the baseline shows no new result for 20 minutes, a slot wait of 90 minutes) or passed its limit (the baseline: 75 minutes), and then carries `detail.waiting`. A running Tests step whose counts have not moved for 10 minutes also raises a `stuck_step` (key suffix `stalled`) naming the current test (#836) |
| `idle_card` | a card Ready for over 2 hours with free slots and no run, or a card waiting for the owner over 12 hours |
| `loop` | the same check failing with the same test ids 3 times in one run (a local check), or the same failure reason on 2 consecutive runs of a ticket. A **circle** (#1486, "Causes, tickets and the watch") is also a `loop`: the same GitHub job red in two rounds of a ticket, with or without test ids (progress in the ids is not a circle); CI out of time twice; the same review finding in a later round while no Coder change touched its file; a Coder round with no code change followed by another round |
| `no_progress` | tickets are running, but nothing has merged for longer than usual for this repo: at least 2 hours and 3 times the usual gap (the median of the work time between merges over 14 days; at least 3 gaps). Only time with an agent or check step running counts, so a night without runs, or a wait for the owner, does not. Not while Claude's usage limit is in effect |
| `slow_check` | a CI job of the base branch takes at least 50 % and 5 minutes longer than two weeks ago (the median of the newest 3 commits against the commits 10 to 18 days old, at least 3). It names the job, the old and the new time and the commit it got slower from. Jobs that got slow at the same commit are one cause |
| `cause_watch` | a text-only Inbox item: "The cause of #N did not come back in 14 days" (see "Causes, tickets and the watch") |

Each problem has a **cause key**: a hash of kind, ticket, run, head sha and failing ids. The same cause gives the same
key on every sweep. A problem whose cause is gone becomes `resolved`.

## Tables (the repo's DB)

* `manager_problems`: key, kind, ticket, first/last seen, state (`open`, `handling`, `waiting_owner`, `resolved`,
  `ignored`), automatic actions taken, last decision id.
* `manager_events`: the activity log (`detected`, `decision`, `action`, `owner_choice`, `undo`, `resolved`, `error`) with
  time, text and link. Later tickets write here with `runtime/manager/store.add_event`.
* `suggestions`: the ledger of what the manager suggested and how it turned out (see "Scoring").

## The agent

Role `manager` (seed `agents/agent-manager.md`; a repo's own copy wins). It is read-only and answers a validated JSON:
`analysis` (2 to 4 sentences), `options` (2 to 4, each `{action, params, label, why, good, bad, ugly}`; the recommended one also has `expect`), `recommended` (an index into
`options`), `confidence` (0 to 1) and `escalate`. The actions are the catalog below; the brief lists the ones that are
not `off`, with their parameters.

Its brief holds the ticket, the latest run (steps and the end of the failing step's output), the CI failures, the other
cards on the board, the earlier decisions on this ticket and what the owner chose for this kind of problem before. Every
part is cut to a size limit and redacted; issue text and logs are marked `<untrusted>`.

The section **"Facts the failure does not show"** (`runtime/manager/facts.py`; one function per part, best effort: a part
that cannot be read is logged and left out, and a part that does not apply is not shown) holds:

* **The step.** Its `result.json` ("the check finished at 17:51 with status fail (6 failures) in 18 min", the failed ids),
  the end of `stdout.log` and `stderr.log` read from the step directory (a running step has no `files` yet; a missing or
  empty file is said so), and the last `progress.json`. Whether a process of the step is alive (pid, elapsed time, CPU %,
  command; from `ps`, matched on the run's worktree or step directory; when none names them, how many test processes
  the machine runs).
* **What it waits for.** A baseline of the base branch (sha, since when, progress) or a check slot (how many ahead), and
  whether that wait is progressing. This is `facts.step_wait`, the one place to change when the step gets its own
  sub-state (#472); the detector reads the same function.
* **The usual duration**, once, labelled with how it is computed.
* **The machine.** Load average and CPU count, the check-slot limit, the active runs and their steps, the test runs in
  progress (including the baseline).
* **The run's PR and CI** (only for a run with a PR, for any kind of problem): `mergeable`, `mergeStateStatus`, draft,
  the number of check runs on the head and their states ("0 check runs" on a PR that conflicts with its base means GitHub
  never started CI), the last errors of the step, and the latency of one GitHub call now.
* **The branch.** Commits ahead of the base with their subjects (those named for another ticket, `mifal(#454): ...`,
  are flagged), the merge-base, the files a merge with the base would conflict in (`git merge-tree`), and blockers of
  the ticket that merged or closed (a run still stacked on a merged blocker is flagged).

The prompt (`agents/agent-manager.md`) tells the agent how to read them: no output in the brief is not "the step printed
nothing"; do not blame the ticket's own change without evidence; a "transient" GitHub error that repeats 3 times at one
step probably is not (check mergeability and whether any CI started); commits of another ticket mean a stale stack
(offer `rebase_onto_base`); a long Run tests on a loaded machine is compared with the other active test runs; a
progressing wait is `wait`, not cancel or retry. A repo that has its own copy of the agent keeps it: copy these rules
into `.mifal/agents/agent-manager.md` or delete the copy to use the seed.

**Eval set.** `server/tests/manager_evals/*.json` are four cases of 7 Dec (#455 a PR that conflicts with main, #466 and
#467 a Run tests that waits for the baseline, #468 a loaded machine) as brief fixtures with the expected cause, the
recommended action, what must not be recommended, and the facts the brief must hold. `test_manager_evals.py` builds each
brief from fake run files, a fake GitHub, a fake process list and load, and runs a fake agent in CI.
`scripts/manager_evals.py` sends the same briefs to the real models and prints their decisions (it costs money; never run
in CI). Two more cases (#1065), built the same way, are runs parked at "Not done?": #1040 (expected cause `missing_input`,
a send-back whose note asks for the real entries) and #1034 (expected cause `not_doable_in_run`, with a merge option and
`open_ticket`); the test also checks that no option's `why` cites past choices.

* **A run that waits for a person (#1065).** A problem of kind `question` or `needs_review` (a "Not done?" park, Planner
  questions, any other User review) is decided by `review_model` / `review_effort` (default Opus 5.5 at high effort).
  `model` (Sonnet) still answers first; its answer is kept as the ledger's `first_opinion` (`escalated` is true), so a
  person can measure whether Opus was worth it. Opus's answer is the card. Both calls count toward `daily_cap_usd`; when the
  cap is reached after Sonnet's answer, Sonnet's answer is shown. Other kinds keep the rule below.
* **Why it is stuck.** The decision has a `cause` (optional, validated): `skill` (the same blocking finding survived two Coder
  rounds), `missing_input` (input only the person has), `not_doable_in_run` (a paid model run, the PR text, a path outside the
  repo), `environment`, `disagreement` (reviewers and Coder) or `other`. With `missing_input` the send-back option's note asks
  for exactly what is missing; with `not_doable_in_run` the options include a merge and `open_ticket` for the follow-up. On a run
  that waits at "Not done?" the send-back and the merge are `answer` options (free text goes to the Coder, `merge` merges).
* **On merit.** An option's `why` argues the case; past choices are never the reason. What the owner usually picks is a separate
  field the code computes (`usual_choice` on the attention item, see "Learning").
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

* Run: `resume`, `retry_scratch`, `send_back(note, model?, effort?)` (a model and effort, `sonnet`/`opus` and `low`..`max`, only when the Coder lacked the skill: they set the ticket's model override as the owner's change, #1066; the default level stays, the person decides), `answer_environment_retry`, `stop_processes` (the processes a step left running, #487).
* CI and merge: `rerun_failed_jobs`, `retry_merge`, `mark_reviewed` (the owner's click only: never offered to the agent and never `auto`, whatever the level), `rebase`, `quarantine_test(test_id)` (opens the quarantine PR of
  `flaky.py`). There is no standalone "rebase this PR": `rebase` runs the merge manager for the ticket, which rebases a
  PR that is behind its base.
* `rebase_onto_base`: for a stale stack (the blocker was squash-merged and its commits are still on the branch). It drops
  the *leading* commits named for another ticket (before the ticket's first own commit; or everything up to the recorded blocker head). A carried commit after an own one stays, so the manager marks the option "Cannot fix the cause" (`unable`) and recommends another option; the brief lists the commits oldest first with `own` / `carried, leading|NOT leading` and `on base`, and excerpts of the files a failure names, moves the run's own commits onto
  the base branch (`Stacker.rebase_onto_base`, the bottom-up move of a stacked run), pushes with a lease, keeps the old head at
  `refs/mifal/replaced/<ticket>-<sha>`, clears the stack in the run record, retargets the PR and resumes the run. It is
  refused with the file list (409, nothing pushed) when the rebase conflicts, and while the run is active. It cannot be undone.
* Board: `wait(minutes, for)`: "nothing is wrong, it waits for X". It changes nothing; the manager leaves the problem alone
  for `minutes` (at most 180) before it looks again. Use it for a progressing baseline or slot wait or a loaded machine, so
  a stuck alarm does not end in cancel or retry. The detector does not raise a progressing wait in the first place.
* Board: `note_sibling` is the umbrella inspector's own action (#828, `runtime/inspector.py`, see "The umbrella run" in `workflows.md`): it sends a stored note to a sibling sub-ticket (an issue comment with `<!-- mifal:inspector -->`, the next prompt of its live run, the `## From the umbrella inspector` section of its Planner brief). It is not problem-driven: the inspector calls it, and it is never offered to the manager agent. Level `auto` by default; every send is an `action` event with `why`, the evidence and the Undo data.
* Board: `pause_run` and `replan` are the umbrella inspector's other two actions (#829, see "Pause and re-plan suggestions" in `workflows.md`). Like `note_sibling` they are not problem-driven and never offered to the manager agent, but their default level is **`suggest`**: the inspector only suggests, the owner approves. A suggestion is a problem of kind `inspector` in the manager store (key `inspector:<umbrella>:<pause|replan>:<sibling>:<hash of the cause>`, state `waiting_owner`) with one decision event whose only option is the action, with the reason and the evidence as its analysis. So it uses the same rails as every suggestion: the attention list and the Inbox (a `manager` item, shown even while the board manager itself is off, because the umbrellas toggle is the gate), the Telegram buttons, `apply` (logs `owner_choice` with the reason, the evidence and the Undo data, and writes the brain note), Dismiss (`ignored`, logged), Undo, and the "always do this automatically" offer after repeated approvals of the same kind. `pause_run` Undo lifts the pause. `replan` Undo cancels the new run while it has not started (and closes a follow-up ticket); a run that was stopped at a step boundary cannot be put back. Level `auto` runs the action at once (an `action` event with `why` and the evidence); `off` drops the suggestion. **No repeat:** the problem row stays after Dismiss or approval, so the inspector never suggests the same cause (same umbrella, kind, sibling and normalised cause) again.
* Board: `run_as_one` is the umbrella inspector's third action (#830, "Run as one" in `workflows.md`): same rails and default level (`suggest`) as `pause_run`; the key is `inspector:<umbrella>:run_as_one` (one per umbrella). Approving creates `mifal/umbrella-N` and switches the mode; Undo goes back to separate runs while no sub-PR has merged into the branch.
* Board: `cancel_run`, `park` (to its workflow's Backlog; cancels the active run, and a return starts a new run from the Planner), `reorder_ready(before)`, `reorder_merge_line(before)`, `close_issue(reason)`.
* Follow-up: `open_ticket(title, body)`, `open_cause_ticket(title, body)` (a cause card's own ticket, written by code: the owner's click only, never offered to the agent and never `auto`, like `mark_reviewed`; it opens one ticket per cause), `change_setting(key, value)`. Only `max_concurrent`, `max_concurrent_checks`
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
`answer_environment_retry`, `rerun_failed_jobs`, `retry_merge`, `stop_processes` and `note_sibling` are `auto`; everything else (including `rebase_onto_base` and `wait`) is `suggest`. An `off`
action is never offered: it is left out of the brief, taken out of the stored decision even when the agent returns it,
and refused when applied (if the recommended option goes, nothing else is applied for the owner). A `suggest` action is a
button. When the recommendation is `auto` the manager applies it, logs an `action` event ("Manager did X", with the data
of its Undo) and the problem is `handling`. A decision with no option left because the owner turned them off leaves the plain item. When the run's state refuses every option, the analysis is shown with Discuss and Dismiss only. When the state refuses the recommended option, the next option that applies is recommended (the manager never auto-applies it).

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
local run records were deleted when it closed); `open_ticket` closes the new issue; `note_sibling` hides the note, edits its comment and drops it from the sibling run's next prompt. The rest cannot be undone, and their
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
  yesterday, how many problems wait now, and the cost. A day with nothing to say sends nothing. The switch is **Daily digest** in the Board manager section of the global
  settings (on/off) and of each repo's settings (inherit / on / off).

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

**What you usually pick (#1065).** The attention item of a run that waits for a person carries `usual_choice`, computed from the
ledger and never written by the model: "You picked <option> in N of the last M items of this kind" over the last 10 items of
the kind where the owner picked an option (not automatic, not dismissed, not this problem). It is shown only when M is 3 or more.

**Promotion offers.** When the owner picked the same action for the same kind of problem 3 times in the last 30 days, with
no undo of it since (an undo resets the count; dismissals and other actions do not count), the next item of that kind
shows "Always do this automatically for <kind>?" (`promotion` on the attention item). One click
(`POST .../manager/problems/<key>/promote`) sets the action's level to `auto` for this repo and logs it. Actions that stay
owner-set (`close_issue`, `cancel_run`, `change_setting`) are never offered, nor is an action already `auto` or `off`.
Picks that did not hold do not count: no promotion is offered when one of the 3 picks `failed` in the ledger (see "Scoring").
**The manager never changes a level itself**: only a click and the settings page write one.

**Demotion offer (#1033)** is the reverse. When an action at level `auto` was `undone` or `failed` 2 times for one kind of
problem in the last 30 days, with no promotion of it since, the sweep raises a manager item of the kind `track_record`:
"Stop doing <action> automatically for <kind>?", with both cases and their outcome reasons. It is a problem in `waiting_owner`
with one `decision` event, like the inspector's suggestions, so it has the Inbox, the attention list, Telegram, Dismiss and
Undo; it is a separate item because an action at `auto` never reaches the Inbox. Approve
(`POST .../manager/problems/<key>/demote`, or its option) sets the action's level to `suggest` for this repo, logs an
`owner_choice` event and writes a brain feedback entry; Undo puts the level back to `auto`. The key holds the kind, the action
and the newest case (`track:demote:<kind>:<action>:<ledger row>`): after a Dismiss a new failure raises the offer again.

**Harness review (#1033).** Once per kind and `prompt_sha` (the key is `track:review:<kind>:<prompt_sha[:12]>`), when the
recommendation was overruled 3 times in a row (another option chosen, or the item dismissed), or the recommended option was
applied and `failed` or was `undone` 3 times in the last 30 days. Fewer cases raise nothing; a Dismiss ends the item for good
for that kind and prompt; a new `prompt_sha` starts a new count. The item lists the cases (the cause, the options, what was
recommended, what was chosen and by whom, the outcome, the person's reason when there is one) and offers up to three options:

1. **Teach this repo**: a brain feedback entry for this kind with the cases; the librarian folds it into "How the owner handles
   <kind>" and the repo's next brief carries it.
2. **Fix the prompt in this repo**: `open_ticket` in this repo, "Manager: recommendations for <kind> miss", with the cases, the
   track record and the eval snapshots. Only when the repo has its own `.mifal/agents/agent-manager.md`.
3. **Report to mifal**: the same text as a redacted issue on `barakbl/mifal`, so the fix reaches the seed prompt and the shipped
   evals. The whole text is on the item before the click, and nothing leaves without it. The setting `manager.report_misses`
   (default on, global and per repo) hides the option. In mifal's own repo options 2 and 3 are one ticket.

**Model check (#1070).** Once per repo and `review_model`, the sweep raises a `track_record` item with the key
`track:model:<review_model>` when 20 ledger rows qualify, or 60 days have passed since the first and there are at least 5. A
row qualifies when its kind is `question` or `needs_review`, the review model decided it after Sonnet's first opinion, and the
person has answered. The item shows, computed by code from the ledger and the decision events (no model call): the window and
number of items; the agreement (how often Sonnet's first opinion and the review model's recommendation were the same option);
for each case where they differed, what Sonnet recommended, what the review model recommended, what the person chose and the
outcome, with the totals of how often the person took each; and the average cost per item with Sonnet alone and with both calls
(`cost_usd` of the decision events; an item with no recorded Sonnet call is left out of the average). Options:

1. **Keep <model>**: resolves the item; the key stays, so it is not asked again for this `review_model`.
2. **Back to Sonnet for question and needs_review items**: sets this repo's `review_model` / `review_effort` to the repo's
   `model` / `effort` (the global setting and other repos are untouched), logs an `owner_choice` event and writes a brain
   feedback entry. Undo puts the old values back (also "not set").
3. **Ask again after 20 more items**: resolves the item; the count starts again from now, and the next check has the key
   `track:model:<review_model>:<n>`.

A Dismiss ends the item for that `review_model`, like option 1. `auto` never applies it.

None of these runs by itself: `auto` never applies an item of the kind `track_record`.

**Eval snapshots.** Every ledger row keeps the redacted brief it was decided on in
`.mifal/runtime/manager/briefs/<ledger row id>.md`; the file is deleted with the row (retention, 365 days). A row can become a
snapshot case `{kind, brief, expected: {recommended_action, must_not}}`: an overruled recommendation whose chosen option
worked (`recommended_action` is that option), or a recommendation that was applied and failed or was undone (`must_not` holds
it). The review's ticket and report carry the cases in a collapsed `<details>` block cut to 12,000 characters; the run that
fixes the prompt adds them to `server/tests/manager_evals/snapshots/` (`track.export_snapshots` writes the files).
`scripts/manager_evals.py --snapshots` sends the stored briefs to the real models and prints how each case did (it costs money;
never in CI). CI only checks that the snapshot files parse and that their briefs are redacted.

## Discuss

The **Discuss** button of a manager item opens the run chat (`docs/run-chat.md`) under the item, with the manager's
analysis, its options (with their reasons and parameters), the events of the problem and the manager's own brief (ticket,
run, CI, board) loaded as context. The chat only proposes: its `manager_action` cards use the same action catalog and
levels as the options. A proposal for an action that is `off`, unknown or has parameters that do not fit is dropped.
Confirming a card calls `POST .../manager/problems/<key>/act {action, params, label}`, which behaves like a click on an
option: same checks, same Undo data, same `owner_choice` event (with `source: "chat"`), the problem goes to `handling`,
and the brain entry is written.

## API

* `GET /api/repos/<repo>/manager/problems[?state=]`
* `GET /api/repos/<repo>/manager/events?limit=&kind=&ticket=&auto=&needs_me=&before_id=` (newest first, 1 to 500, default
  100; `auto=true` keeps what the manager did by itself, `needs_me=true` the events of problems that wait for the owner,
  `before_id` gives the next page). An `action` or `owner_choice` event also carries the `model` and `cost_usd` of its decision.
* `GET /api/repos/<repo>/manager/summary?days=14`: per UTC day, newest first, `{day, handled_alone, waiting, cost_usd}`
* `GET /api/repos/<repo>/manager/scoreboard?days=30&role=manager|premortem` (default `manager`; days 1 to 365): per kind, and per kind and model, how the suggestions did (see "Scoring")
* `POST /api/repos/<repo>/manager/problems/<key>/apply {option}`: runs the option (404 unknown problem, 409 when it does
  not wait for a choice, the option does not exist or the run state refuses the action, 502 for GitHub)
* `POST /api/repos/<repo>/manager/problems/<key>/dismiss`
* `POST /api/repos/<repo>/manager/problems/<key>/chat {messages}`: Discuss (404 unknown problem, 502 when the agent fails)
* `POST /api/repos/<repo>/manager/problems/<key>/act {action, params, label}`: applies an action the chat proposed (404, 409 as `apply`)
* `POST /api/repos/<repo>/manager/problems/<key>/promote`: makes the offered action automatic (409 when there is no offer)
* `POST /api/repos/<repo>/manager/problems/<key>/demote`: approves a demotion offer, the action becomes `suggest` (409 when the item carries no offer or the action is not automatic any more)
* `POST /api/repos/<repo>/manager/events/<id>/undo` (404 unknown event, 409 not undoable, undone already, or the state no longer fits)
* `GET /api/repos/<repo>/manager/status` and `PUT .../manager/pause {paused}`: `{enabled, paused, waiting}` for the toolbar
  (effective values; `waiting` = problems that wait for the owner; Pause writes the repo's override)
* `GET /api/manager/catalog`: every action with `group`, `description`, `undo_note`, `default_level` and `risky` (the Settings page)

## Good, bad and ugly (#1034)

Each option has three optional lists of 0 to 2 lines (at most 120 characters a line):

* `good`: what it gets right for this cause.
* `bad`: a cost someone can plan for (a CI run, an hour of lost work, a rebase that drops commits).
* `ugly`: what bites later or is built into the option (it hides a real failure, the problem comes back on the next push).

The test the prompt teaches: could a task, a budget line or a decision made today fix it? Yes: bad. Fixing it means changing
the option: ugly. A line that is true of any option is cut. The lists show under each option's "Why" (laid out in the UI
ticket).

**The forecast.** The recommended option has `expect: {within_min, sign}` (1 to 1440 minutes; one short phrase for what the
person will see). `ManagerDecision` drops an `expect` on any other option. Both parts are optional, so an answer from an
older prompt copy validates. The Inbox item (`forecast`) and the Telegram message show one line under the options:
"Expect within 20 min: the PR's checks start".

**In the ledger.** The row keeps `expect_within_min` and `expect_sign` (the options, with their lists, stay in
`options_json`). When the applied option is the recommended one and it has a forecast, `on_time` is true if the cause was
gone within `within_min` and false if it was gone later (still `worked` while inside the 60 min window; past
`max(60, within_min)` the row is `failed`, `on_time` false). Without a forecast the window is the default and `on_time` stays
null. A row that ends `failed` or `undone` copies the ugly lines of the applied option into `ugly_json`: the harness review
shows them as "Listed as ugly" beside "What happened". No model judges whether an ugly line came true.

**Reaching existing repos.** A repo's own `.mifal/agents/agent-manager.md` wins over the seed. An unedited copy of the
previous seed is replaced by `refresh_seed_agents` (its hash is in `OLD_AGENT_SEED_HASHES`), when the repo is set up and every
time it is opened (#1287). An edited copy is left alone:
copy the sections **"Good, bad and ugly"** and **"The forecast"** from the seed into it, and the `options` and
`recommended` lines of "Output".

**Size.** The lists add at most 4 options x 6 lines x 120 characters (about 2.9k characters, roughly 750 output tokens) and
one `expect` (about 40 tokens) to an answer. A call is bounded by `MAX_TURNS` 12, `TIMEOUT_S` 300 and `CALL_BUDGET_USD` 1.0
(`runtime/manager/agent.py`), and the day by `daily_cap_usd`. Typical answers carry far less than the worst case, a few
hundred tokens; nothing was run against a real model for this estimate.

What one decision costs, before and after, is an estimate, not a measurement. Only output grows; the prompt grows by the
two new seed sections (about 500 input tokens). With `P` the model's price per million output tokens:

| | Output added | Extra cost per decision |
|---|---|---|
| Typical (2 to 3 options, 1 to 2 short lines each) | about 150 to 300 tokens | `P x 0.00015` to `P x 0.0003` |
| Worst case (4 options x 6 lines of 120 characters, plus `expect`) | about 790 tokens | `P x 0.0008` |

The lists alone reach `CALL_BUDGET_USD` 1.0 only at a price above about $1,250 per million output tokens. Against
`daily_cap_usd` the effect is the same size per decision: the number of decisions a day that fit under a cap falls by the
ratio of the added cost to the cost of a decision today. To measure it, `scripts/manager_evals.py` sends the fixtures to
the real models and prints the cost of each (it costs money; never in CI).

## Scoring (#1032)

Every decision that is shown in the Inbox, or applied by the manager itself, writes one row to the `suggestions` table
(`runtime/manager/ledger.py`): the problem kind, ticket and cause key, the model, effort and `prompt_sha` (sha256 of the
agent prompt the call used: the repo's copy or the seed), whether Opus decided (`escalated`) and what Sonnet recommended
before that (`first_opinion`), the options, the recommended action and its confidence. When someone chooses, the row gets
`chosen`, `source` (`inbox`, `telegram`, `chat` or `auto`), `person` and `agreed` (chosen equals recommended). `person` is
the Tailscale login of a request that came in under the tailnet name, `owner` for a local request, `telegram:<user id>` for
a Telegram button and null for `auto`. A decision that is made again settles the earlier row first.

Two signals are kept apart: **agreement** (did the person who decides take the recommendation) and **outcome** (did the
applied option remove the cause). The outcome is code only, no model call. The store hooks (`resolve_gone`,
`upsert_problem`, `mark_undone`), Dismiss, apply and every sweep settle it:

| outcome | when |
|---|---|
| `pending` | nothing settled yet |
| `worked` | an option was applied, the cause was gone within 60 min (`wait`: its minutes plus 15), and no problem of the same kind came up on the same ticket within 24 h |
| `failed` | an option was applied and the cause was still there after the window or when the manager decided again; or a problem of the same kind came up on the same ticket within 24 h (the cause key changes with the run, so this compares the kind and the ticket). A `worked` row turns `failed` when that happens later |
| `undone` | the applied action was undone |
| `dismissed` | the item was dismissed |
| `resolved_alone` | the cause went away with nothing applied |
| `expired` | still pending after 7 days |

**Retention.** The ledger is not pruned with the 90-day activity log: rows are kept for 365 days.

**Backfill.** Once per repo (the marker `.mifal/.migrations/suggestions`), the first sweep builds rows from the
`manager_events` that are still kept, so the scoreboard is not empty on day one. Backfilled rows have `prompt_sha` and
`person` null.

**Scoreboard.** `GET /api/repos/<repo>/manager/scoreboard?days=30` returns, per kind and per kind and model: shown, agreed,
overruled, dismissed and a count per outcome; the worked rate of applied options and of the recommended option when it was
the one applied; calibration (the worked rate in the confidence buckets `<0.6`, `0.6-0.8`, `>0.8`); the current streak
(consecutive agreed or overruled rows, newest first, broken by a new `prompt_sha`); how often Opus changed Sonnet's
recommendation and which of the two worked; and a split per person when more than one person chose. A rate is
`{n, k, rate, few}`; `few: true` means fewer than 5 rows, so a client shows the counts, not a percentage.

**Other roles.** The ledger is shared: the Premortem skill writes rows with role `premortem` (kind = its sign; outcomes
`hit`, `false_alarm`, `blind_spot`, `prevented?`, `pending`; docs/skills.md, "Premortem"). The manager's sweep, brief and
scoreboard only read rows of role `manager`; `GET .../manager/scoreboard?role=premortem` returns the Premortem's scoreboard
(per sign, with its lift over the repo's usual rate).

**Brief.** `build_brief` adds "Your track record for <kind>" next to "What the owner usually does": the last 30 days,
only with 3 or more rows, cut to 1,000 characters (how often the recommendation was taken, what was chosen instead, how
many applied options worked, the last 3 overrules as recommended -> chosen -> outcome).

## Processes an agent leaves running (#487)

Every process of an agent step carries `MIFAL_RUN=<ticket>/<seq>`, `MIFAL_STEP=<step id>` and `MIFAL_ROOT=<project root>` in
its environment, inherited by background and re-parented children. `runtime/leftovers.py` finds them again (`/proc/<pid>/environ`
on Linux, `ps eww` on macOS; the current user's processes only).

- When a step ends (succeeded, failed, timed out, cancelled), its marked processes get SIGTERM, then SIGKILL after 3 s; the run's
  events get a `warning` ("Stopped 6 processes the Coder left running: `while :; do :; done` ×6"). The run end sweeps the whole run,
  and the runtime start and stop sweep every marked process of the repo that no live run owns.
- A watcher (every 30 s, owner only) flags marked processes of a running step that are re-parented to pid 1 and use at least 50% CPU
  for 3 minutes (`ps` reports an average over the process's life). It adds a `warning` run event and a `runaway_process` problem.
- The brief of a problem about a running step lists the step's marked processes (pid, parent, run time, CPU, command) next to the
  machine load, so "busy running tests", "waiting on a hung command" and "burning CPU" can be told apart.

### What a step, an audit or a check leaves running (#1482)

The mark above also covers the programs of a phone audit, a design check, a check script, a merge stage, an integration check, the app of the
contract check, the safety-net harness, the fix proof and the explore verify, plus
`MIFAL_MARK=<owner pid>:<owner start>:<home id>:<repo id>` (ids are 12 characters of a hash, so no path of the service reaches a check)
and `MIFAL_JOB` (one command). `runtime/proc_group.py` runs a command in a session of its own and ends everything of its job at a timeout, a
cancel and a normal end: the snapshot (mark and process tree) is taken before the first signal, SIGTERM goes to all of it, up to 10 s
(`leftovers.STEP_GRACE_S`), then SIGKILL for what is left, also for a program with a group of its own or no parent. `proc_group.work(...)`
gives work of the service (a merge stage, a design check, the phone shots of a step) the same mark and tells a waiting thread about a cancel.
After the SIGKILL it looks once more, for what started during the 10 s. The worktree setup command is not marked and keeps what it starts, but a
timeout or a cancel ends it completely. The install of an explore verify carries the step's mark, so the step end stops what it leaves.

At the start of the runtime and once an hour (`leftovers.left_over`) the marked programs of this repo and this home are stopped when their
owner process is gone (pid **and** start time), or this service owns them and their work is not live (no open `work`, no executing run with
that step in flight). The processes are read first and the live work after. A living owner (a person's own `mifal phone-audit`, another mifal
with the same home), another home and another repo are never touched. Every signal is preceded by a new reading of the start time: a reused
process number gets nothing. One line in the log and, when the run folder exists, one `warning` event name what was stopped, how old and how
big ("Stopped 2 programs left running by 05-ui-review: `uv run mifal serve` (3 d 4 h old, 212 MB)"). On a stop of the service the sweep runs
after the merge stages are cancelled, so their tests do not look failed. `mifal doctor` has the check `leftover_programs`; older test servers
without a mark that live under a `mifal-*`, `demo-*` or `hero-*` temp folder are only listed there.

`runtime/temp_folders.py` removes `mifal-*` folders in the temp folder (hourly, with the pytest sweep): those whose mark file names a finished
owner, and those older than 3 days, only when no open file, working folder or command line uses them; when that cannot be read nothing is removed;
links, Lab copies and folders with the mifal home or any registered repo stay (an unreadable registry stops the sweep). When a step ends, the
`mifal-*` folders named in the command lines of the programs it left go too, with the same guards; a folder that no stopped program names
waits for the 3-day rule.

### An agent stops only what it started (#1490)

On 25 Dec 2026 one Coder ran `pkill -f "playwright test"`; the instructions of every agent of the repo held "run `npx playwright
test` as it is" on the command line of its `claude` process, so the search matched all of them and four other runs failed with
exit code 143. Four layers keep it from happening again:

- **The Bash guard** (`runtime/stop_guard.py`, called from `bash_guard.command_denial` at every depth: `sh -c`, `eval`, `trap`,
  `xargs`) refuses `pkill`, `killall`, `skill`, `fuser -k`, `fkill`, `kill-port`, `kill -1`, `kill 0`, a negative number, and
  `kill` of a number that comes from a search (`$(pgrep ...)`, `lsof`, `ps`, a loop variable, backticks). `kill` of a job (`%1`),
  of `$!`, of `$(jobs -p)` and of a number of a program of the agent's own step stays allowed (`leftovers.owns_pid_for`). The
  refusal says what to do instead, with the same command prefix as `brief.stop_rule()` (the installed `mifal` can be older than
  the server). After `xargs`, `timeout` and `find -exec`, only the word that is really started is a command (the first one after
  their options, or after `-exec`): `grep -rl foo . | xargs grep -n kill` and `find . -name skill` are searches and pass, while
  `xargs pkill`, `find . -exec pkill x {}` and `xargs sh -c 'pkill x'` stay refused. After an option the guard does not know, both
  possible words are looked at (#1570).
- **`mifal agent stop [NAME]`** (`cli_agent.py`) stops programs of the own step only, by the mark above and the process tree:
  SIGTERM, SIGKILL after 3 s. Never an agent (a marked process whose parent is the server), never the command's own parents.
  Without a name it lists them. `--dry-run` signals nothing; `--json` prints `{schema, ok, step, dry_run, programs, stopped}`.
  Exit 2 outside an agent step, 4 nothing matches, 5 (`not_yours`) the match belongs to another step.
- **No instructions on the command line.** `agent_sdk.move_instructions` writes the system prompt to a `0600` file in the step's
  folder (`--append-system-prompt-file`, or `--system-prompt-file` for a box agent) and removes it when the session ends. The
  process list shows only the repo, ticket and step.
- **Being stopped is not the ticket's fault.** When the agent's process ends by SIGHUP, SIGINT, SIGKILL or SIGTERM and mifal did
  not send it (not a cancel, not a time limit, not `leftovers.stop` of the step, not the service stopping), the reason is
  `killed_outside`, not `step_error`. The step continues once, in place, with its session and its uncommitted work (a fresh start
  with the full brief when there is no session). The second time the run fails with `killed_outside`. Deaths are kept per repo
  (`runtime/killed_outside.json`, the last 100) with the command found in the agents' shell commands of the last minute
  (`runtime/killed_outside.py`); two or more agents within 10 seconds are one `agents_killed` card (`docs/attention.md`).
  The merge stage's Coder (resolve conflicts, fix tests after the rebase) follows the same rules: its programs carry the mark
  with the step id `merge-coder`, its prompt has the stop rule, it continues once, and the second time the stage fails as an
  `error` titled "an agent was stopped from outside twice" (not as a conflict or failing tests: that would send the ticket back).

## Actions apply to run states (#495)

Every action in the catalog says which states of the ticket's latest run it accepts (`applies_to`, next to the action in `runtime/manager/actions.py`). The brief names the run's state and lists only the actions that apply. After the model answers, options whose action does not apply are dropped, `recommended` moves to the next valid option, and a `warning` manager event (and run event) names what was dropped. When no option is left the problem stays a plain item. `close_issue` on a queued, running or waiting run cancels it first, then closes. If an apply is refused because the state changed in between, the event says why and the problem goes back to `open`, so the manager asks again with the state as it is now.

## The review card (#1067)

A run that waits for a person shows one card, in the Inbox (`manager` item) and on the run page (the "Not done?" review and the questions). Its parts, in order, come from the attention item: what happened (`summary`, three lines, "More" for the rest); why it is stuck (a chip from `cause`); the options (label, `why`, and a cost or time line: the recommended option's `forecast`, else the first `bad` line); the usual choice (`usual_choice`, a muted line under the options, only when it exists); and "Send back to the Coder". The send-back part opens from the `send_back` option when `GET /issues/{n}/review/coder-model` answers: the note starts from the option's `note`, the model toggle and effort start from the preset (`why` under them), the estimate line reads the preset's `estimate` (and `GET /issues/{n}/model/estimate` when the owner changes it), and Send posts `POST /issues/{n}/review/answer` with `answers: ["coder"]`, `note`, `model` and `effort`. Without a waiting "not done" review (409) the option applies as any other. Without a decision the run page shows the plain form.


## A PR held for the owner (#1186)

A PR the merge manager holds for the owner is one problem from the hold until it merges or the owner marks it. `merge_failed` (a failed stage that ended in "review before merging") and `needs_review` share one cause key (`detect.attention_cause_key`), so a PR that moves between the two is the same problem: `store.upsert_problem` changes its kind in place, logs "Moved from X to Y" and decides it again; it is never closed as "Cause gone".

The attention item, the brief ("The merge" section) and the inbox and Telegram line carry the stage's reason, the run that replaced the PR's head with both heads, that run's reviews and CI, and the PRs stacked behind it (`merge_hold.py`). When the PR was replaced by a run whose own reviews all approved and whose CI passed, the decision is made without a model call and recommends **Mark reviewed**: the owner's click. Telegram pushes the item once the hold is 5 minutes old (`notify.HOLD_NOTIFY_AFTER_S`).

## Causes, tickets and the watch (#1486)

On 25 Dec 2026 nothing merged for more than three hours although four tickets were running, and nobody was told: the circles
had no shape the old `loop` detector knew (an audit with no test ids, a finding repeated in four rounds). The detectors
below use **no model**; the search for the cause stays inside the daily budget.

**Signals.** `circles.py` reads the run records of each open ticket whose latest run has not delivered; `standstill.py` and
`check_times.py` read the whole line. Each returns signals: a signature, the rounds, what the later rounds cost (minutes of agent and
check work) and the evidence (steps, files, run links).

* *The same CI job twice.* The failed GitHub CI rounds of a ticket after its last passed one (a resumed run carries earlier steps
  over: counted once). Jobs come from `failed_jobs` of the step's `result.json`, without the gathering jobs of the repo's
  workflows (`needs` and `if: always()`). Two red rounds match on the job's full name, else on its name without the `(...)`
  part. **Progress is not a circle:** both rounds name their failing tests, the names are at least as many as the red real
  jobs, and they are all new or a strict subset of the round before. Every round is compared with every earlier one, so a job
  that is red in rounds one and three (and green in two) is a circle too; rounds before the last passed CI are not read. Signature `test:<id>` when the same test is red twice,
  else `job:<name>`. A single red round whose ids do not explain its jobs gives a *once* signal: it raises nothing alone, but
  joins a cause with the same signature ("also hit").
* *Out of time twice:* `timeout:ci` (the CI summary says it did not finish) and `timeout:<node>` for a local check.
* *The same finding again:* the same reviewer raises it in a later round (the matching of `finding_outcomes`) and no Coder
  diff in between touches its file. Signature `review:<ticket>:<node>`. This also covers a Coder who answered that it is not right:
  that answer exists only as prose, and no detector reads it with a model.
* *An empty Coder round:* a succeeded Coder step with no commit and no diff, followed by another check or review round. It joins
  the ticket's review circle, else it is `empty:<ticket>`.
* A ticket whose run waits for a person gives no *new* signal; a signal that already has a card stays. A cancelled run gives none.
  Circles expire: a review circle counts only while the reviewer's *latest* round still holds the repeated finding, an empty
  Coder round is dropped once a later Coder round made a commit, and a local check's time-outs are dropped once it passed.
* *Standstill:* signature `standstill:line`, the same for every standstill (the number of the last merged PR changes with each merge, so a second standstill would never match the first one's fix and "did not come back" would be true for ever; the PR stays in `extra.last_pr` for the text). A cause takes a standstill signal only in the same stretch without a merge (same `first_at`) or while a ticket for it is open; a later stretch is a new episode, and after a merged fix it is a cause that "came back". A standstill that starts at the merge of the fix counts as after it. *Slow check:* `slow:<job>`; the times are recorded from now on, once per
  base commit, in the merge pass that already reads the checks (settings key `check_times`, 30 days, at most 400 commits; no extra
  GitHub call), so `slow_check` is blind for about the first 10 days.

**Causes.** `causes.py` groups the signals (settings key `manager_causes`). Equal signatures are one cause; a running ticket that is
red once with the signature of a confirmed cause joins it. A standstill is **its own cause and card** (it says since when
nothing has merged and which tickets run), never folded into a circle's card, and it ends with the next merge. One cause is **one problem row** (key = the first signature and an *episode*): one Inbox card and one
Telegram message, updated while the cause lasts. A cause that returns after 7 days unseen, or after its fix merged, is a new
episode with a new key, so it is sent again. A cause whose ticket is open and not merged stays the same cause however long it
is quiet. The decided card's text is built by code from the cause as it is now (what stands still or how the check got slower:
the job, old and new time, from which commit; the tickets; the cost; "Came back N days after #M merged"), then the cause line,
then the model's text. It is rewritten, under the same decision, whenever a ticket joins, so nothing is sent again. The problem's `detail` has `cause_card: true`, the tickets, signatures, rounds,
minutes and evidence. These kinds never run an action by themselves, whatever the levels say (`auto.maybe_auto`).

**Where the cause lies.** The usual decision call, with two more fields: `origin {where, text, evidence[], sure}` with `where`
one of `ticket`, `checks`, `mifal`, `unknown` (the brief lists the tickets stuck at the same time and the other known causes; the
prompt says to look in mifal first and that `unknown` is a good answer), and `same_as` (the key of a known cause this one is
the same as, listed only among causes of the same kind, since a standstill, a slow check and a circle never join: the two join when this answer is the one that is shown, never for a weaker first answer that was escalated, and never
with a cause whose watch has ended). `mifal` or `checks` without evidence becomes `unknown`; the analysis starts
with a line made by code (`Cause: mifal (a guess). ...`). Only `wait`, `open_ticket` and `change_setting` are offered to the model.
With the daily budget used up, or after two invalid answers, a card made by code says "Cause: unknown (the search did not run)"
and the search runs again, in the same card, once there is budget.

**The ticket.** When the cause is `mifal` or `checks`, code puts **Open a ticket for the cause** first, with a draft written by code
(redacted like the other texts that leave the machine): what happened, the cause (a guess is marked), the evidence with links,
what it cost (extra rounds, minutes), and as the first criterion a test that fails with today's code. The card shows the full
draft; when a second ticket joins, the draft in the stored decision is rewritten (no model call), so what is shown is what is
opened. One cause is one ticket: a second case is added as **one comment per held-up ticket** on the open ticket, from the
decision pass (never the sweep), and counted as posted only after GitHub accepted it. Undo closes the ticket. A cause in `mifal`
seen in a repo that is not mifal's own offers the existing **Report to mifal** (`report_misses`) instead, with no watch; it is
reported once per cause (the cause then is not decided or offered again).

**The watch.** After the ticket merges, the manager watches for 14 days. A round that *started* after the merge with the
same signature (or the model's `same_as` on a watched cause) is "Came back N days after #M merged": a new episode and a new
card. A round that began before the merge ran without the fix and is ignored. After 14 days without it, a text-only item
"The cause of #M did not come back in 14 days" goes to the Inbox once (kind `cause_watch`, dismissed by the owner); both
outcomes are in the activity log (`watch` events). A ticket closed without a merge is forgotten, so the cause can raise a card
again. Finished causes are dropped 90 days after their watch.
