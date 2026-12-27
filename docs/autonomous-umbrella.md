# Autonomous umbrella

"Run as one" with a flag. The owner starts it with a goal and a limit, and is needed again only at the end.

1. **The contract ticket** runs first. It writes what must be true at the end, and which tickets are needed.
2. **The work tickets** go into the shared branch. Each runs only the tests its change needs.
3. **The gate** is the last stage of "Run as one". It runs all tests and the contract. What fails becomes new tickets, and then it checks again.
4. **The owner** gets one page: approve, or choose what to fix.

## Never ask

No run in it waits for a person, whatever the board's settings say. mifal takes the safe default, writes it to the log and goes on. A run that can't finish gets one more try with a stronger model. Then its ticket is **set aside**: it is out of the way, and the gate tries it once more.

What stays closed: nothing goes to the base branch or production without the owner's approval, no new websites or keys, no change of the shell rules, no higher limit.

## The contract

`docs/contract/<umbrella>/contract.yaml` in the shared branch, and the tests it points to:

```yaml
promises:
  - id: C1
    text: A note can be moved to another folder
    kind: new            # new: red at the start. stays: works today, green at the start
    check: server/tests/test_move_note.py     # or "person: open a note, press Move, ..."
    tickets: [72]
tests:                   # which tests a change needs, for the work tickets
  - {paths: ["server/**"], run: "cd server && uv run pytest"}
```

- mifal runs the checks, never an agent. A check that can't run is "not checked", never "met".
- Work tickets can't change it: mifal puts the files back. A Coder can ask for a change, and the flight inspector decides.
- A promise with `person` is for the owner to look at. It never counts as met by itself.

## The gate

It ends when everything is green, after 2 rounds without progress, after 6 rounds, or when the limit is reached. It always ends with a page for the owner, never with a question in the middle.

## Money

Each ticket has an estimate. When it changes, the change and its reason are added to the log. Only the owner can raise the limit. At 85% no new work ticket starts, so that there is money left for the gate. Details: "The missing tickets, estimates and the limit (#1529)" below.

## What exists today (#1523, #1526)

The rest of this page is built by the later tickets of #1522. What is there now:

- **The flag.** `autonomous`, `limit_usd` and `contract_ticket` sit in the stored state of the umbrella (`umbrella_mode:<n>`, see "Run as one" in [workflows.md](workflows.md)). The mode stays `integrated`, so everything that knows "Run as one" keeps working. `integration.is_autonomous(engine, number)` is true for the umbrella and for its tickets.
- **The start.** `POST /api/repos/{repo}/umbrella/autonomous` (owner only; a mifal agent gets 403) takes a goal, tickets (maybe none), a limit (default $150) and optionally `ok_texts`. It creates the umbrella and its first ticket, "Contract: <goal>", makes the given tickets wait for it (GitHub "blocked by"), switches the umbrella to one shared branch, and moves it to Ready. The same goal and tickets again create nothing twice: they go on where a crash stopped, or answer with `created: false`. Another limit for the same start is refused (`start_differs`).
- **Three checks before the start,** each with a reason and what to do (`409 checks_failed`, all three always shown): the repo has a verified test command, the base branch is green (no CI checks counts as green, and says so), and the text of other people's tickets has the owner's OK (`ok_texts`, as in a move to Ready). A ticket that is closed, an umbrella, a child of another umbrella, on another board, running or done can't join (`409 tickets_cannot_join`).
- **Stop and continue** need nothing new: moving the umbrella to Backlog holds its tickets, and Ready goes on.
- **The final PR** of an autonomous umbrella always waits for the owner's "reviewed" mark, whatever the risk rule says.
- **The log.** Automatic decisions are `umbrella.log` events of the umbrella's own run, with a kind (`start`, `decided`, `set_aside`, `contract`, `estimate`, `gate`), the ticket and an amount in dollars when there is one. `autonomous.log_event` is the one writer; `GET /api/repos/{repo}/umbrella/{n}/log` reads them.
- **The toggle** `mifal-1522-autonomous-umbrella` (off by default) stops new starts only. An umbrella that started goes on with it off.

- **What a work ticket runs (#1526).** Every reviewer and check step has `in_autonomous: ticket | gate` (empty = the default; no saved workflow changes). `gate` steps are skipped in the work tickets (the umbrella's children, the contract ticket included) with "At the gate". Defaults: lint, types, build, tests, the Code, Security and Migration review and any reviewer mifal does not know run in the ticket; the UI, UX, Docs and Spec review, `ci` and `contract` wait for the gate. The editor shows the field "In autonomous umbrellas" next to "Run on" and a small "At the gate" label on the step, both only while the toggle is on. The umbrella's own review and fix runs skip nothing. `runtime/autonomous_steps.kept_for_gate(project, graph)` returns the steps a workflow keeps for the gate.
- **Picked tests, always.** A work ticket runs only the tests near its change, also in a repo where GitHub does not run all tests later. First by the umbrella's `tests` list (`[{paths, run}]` in the locked contract, the `umbrella_contract:<n>` row; `integration.test_list` reads it, empty until the contract is locked), else with today's picking, else the repo's test command (docs/repo-knowledge.md, "Local tests").
- **No wait for GitHub's checks** when a work ticket merges into the shared branch (docs/merge-stage.md, "Integration branches"). The final PR still waits for them.

- **Never ask (#1524).** `runtime/never_ask.py` holds one table with an answer for each kind of stop (`ReviewKind`). `RunExecutor._wait_for_answer` asks it in an autonomous umbrella: the answer is stored like a person's, with `answer_source: "autonomous"`, one `decided` row goes to the log with the answer and the reason, and the run goes on in the same slot (it never becomes `waiting`, nothing is posted on GitHub). The board's autonomy level makes no difference. A guard test fails, with the name, for a kind that has no answer.

  | It stops for | The answer |
  |---|---|
  | `questions` | the Planner's recommended answer (no recommendation: "yours to decide"). A question from the ticket's own text becomes "yours to decide", with the pick as its limit |
  | `verify` | the Coder found nothing to change: the run ends as succeeded with no PR and the ticket is closed with a note (as "Close: nothing to do"; the log tells the gate). Going on would send it round the Planner and the Coder with no end |
  | `approval`, `screenshots`, `environment` | go on; the gate checks it (an environment problem counts as passed) |
  | `not_done`, `no_change` | deliver what is there; what is missing goes to the log for the gate |
  | `overlap`, `ticket_changed`, `text_changed` | go on with the text from the start (the run no longer reads a changed ticket) |
  | `web_access` | the host stays blocked, the agent goes on without it (a new host is denied at once, also on the plan) |
  | `more_time` | yes, once for each step, as long as the step's own limit (the automatic extensions for progress do not count as the one yes). No comment asks for it on GitHub |
  | `studio`, `net` | such a ticket is set aside |

- **A run that failed** (a ticket of the umbrella, not the umbrella's own runs) gets one new run from scratch with a stronger Coder (Opus; one effort level up when it was on Opus), and its brief says why the first one failed. When that fails too, the ticket is **set aside**: the run ends `cancelled` with reason `set_aside`, the log gets a `set_aside` row, there is no `failed` label and no Inbox item, and the board shows it in Backlog. Tickets that wait for it go on as if it were done, and their Planner and Coder are told what is missing. A ticket that a person retries and that runs or merges again is not set aside any more. The final PR lists the set-aside tickets and does not close them. When no ticket merged at all, the umbrella is `stuck` with that reason. The tries and the set-aside tickets are one settings row (`autonomous_runs:<n>`); a restart between the two tries gives no extra try. The usage limit and a full disk stay as they were.
- **Into the shared branch** a ticket's PR needs no review mark (also when its head was replaced by the second try) and no wait for a high-risk decision; each such decision is a log row.

## The contract file, its checks and the lock (#1527)

Code: `server/src/mifal/runtime/umbrella_contract.py`. Not the API contract of a ticket (`contract_check.py`).

- **Reading.** `docs/contract/<umbrella>/contract.yaml`. A mistake is named with its line and what to write (`contract.yaml line 7: C2 kind is "old". Write kind: new or kind: stays`); all mistakes come at once.
- **Results.** mifal runs each check on a commit of the shared branch and stores one result per promise, for that commit only:

  | Result | When |
  |---|---|
  | `met` | the check passed and at least one test ran |
  | `not_met` | the test failed, or the code it imports is not there yet |
  | `not_checked` (with the reason) | the file is missing, no command fits, no test ran or all were skipped, a timeout, exit code 5, the install failed |
  | `person` | the check is `person: ...`; nothing runs and it never counts as met |

- **The comparison, once at the start** (when the lock is taken): each `new` promise that is already green and each `stays` promise that is red go to the log (kind `contract`), with what could not be checked.
- **Two rules by code**, in the tests step of the contract ticket: every promise has a ticket, and every ticket it names is a ticket of this umbrella. A missing or unreadable file fails that step, and its Coder gets the errors.
- **The lock.** When the contract ticket is in the shared branch, mifal keeps the text and hash of the contract file and of every test it names. Before each commit of a work ticket (the step commit, a leftover commit at the end of a run, a CI fix) it writes changed or deleted ones back, and the step says "Contract files put back: ...". A renamed test: the original comes back, the renamed copy stays as the Coder's own file. Helpers and fixtures a contract test uses are **not** locked.
- **Asking for a change.** A Coder puts `contract_changes: [{promise, new_text, why}]` in its handover and goes on. The flight inspector answers in `contract_decisions` (a request with no answer is refused). When accepted, mifal changes only the `text` value, copies the Coder's version of the test, commits, pushes, and takes a new lock; the log gets the old text, the new text and the reason. A push that fails is finished at the next pass. A change is refused when the test changed in the contract since the request.
- **In a work ticket,** the tests step also runs the checks of the ticket's own promises (`not_met` fails the step; `not_checked` and `person` are only named). The contract tests of other tickets are left out of the tests step and of the CI step, because they are red until those tickets are done.
- **Where it is left out.** pytest gets `--ignore` for a file only other tickets' promises name (so it is never imported: a test of code that is not written yet would stop the whole run at collection) and `--deselect` for a test in a file that the ticket's own or a green promise also uses. The contract ticket has no lock yet: its tests step leaves out every `new` promise, read from its own worktree, and the two rules run also when its tests are red. A chained command (`a && b`) is run one `&&` segment at a time, with a leading `cd`/`export` carried onto the later segments; the failure is turned into a pass only when every red segment names only left-out tests. A timeout, an interruption or a red segment that names no test stays the ticket's failure.
- **The merge line.** A sub-PR into the umbrella branch (never the final PR) whose CI is red only on other tickets' contract tests, read from the JUnit report of one run with every failing check a test job of it, may merge (`CiRecovery.on_failed` answers `excused`; `mm.CONTRACT_EXCUSED`). Otherwise two tickets with `new` promises would hold each other. A red shard is not judged while other jobs still run: the JUnit report comes from the last job, so the stage waits for it. **A collection error is never excused**: pytest then runs no test at all, so the CI step stops without a Coder round (`step_error`) and the merge line fails with `checks_unmapped` until that ticket is in the branch. So a contract test imports the code under test inside the test function, not at module level; this is a rule for whoever writes the contract (not yet checked by code). This works only when the umbrella branch does not require the check on GitHub.
- **Commits.** The put-back also runs before the CI step's leftover commit and the merge stage's Coder commits (conflict fix, local-check fix, test fix). A link (a symlink) in place of a locked file, or above it, is removed and never written through.
- **The brief.** A Coder of a work ticket gets a section with the ticket's promises, the locked files and the `contract_changes` shape. The inspector sees the diff of each proposed test against the locked one; a diff over 6000 characters is not sent (the ask is the text only).
- **Known gaps:** a locked file that the base branch changed legitimately is put back to the lock's text; the Planner's brief has no contract section.

## The missing tickets, estimates and the limit (#1529)

Code: `runtime/umbrella_tickets.py` (opening), `runtime/umbrella_money.py` (estimates and the limit). No new engine, table or kind of run.

- **The contract ticket** is a normal ticket of the board, with a fixed text (`autonomous._contract_body`): read the goal, the tickets and a linked design; write the contract file and its tests; list the tickets that are missing; give the typical cost where it differs. Its reviewers get three more questions: what is missing, what can't really be checked, what could be met without doing the work.
- **Two new lists in `contract.yaml`:**

  ```yaml
  new_tickets:           # at most 20
    - {key: T1, title: ..., text: ..., blocked_by: [T2, 72], promises: [C3], estimate_usd: 8, why: ...}
  estimates:             # optional: the contract's number for a given ticket
    - {ticket: 72, usd: 9, why: ...}
  ```

  A promise is covered by `tickets:` **or** by the `promises:` of a row of `new_tickets:`. `blocked_by` takes keys of other rows or numbers of tickets of the umbrella. More than 20 rows, a repeated key, a self block or a cycle, an unknown blocker or promise, and an `estimate_usd` without `why` are errors with a line.
- **Before the contract ticket is done,** its tests step runs the two rules and the comparison at the start. A `new` promise that is already green, a `stays` promise that is red and a test file that is not in the branch go back to the Coder like a failed check. A check that can't run and a `person` promise are only named.
- **When the contract is in the shared branch** (and locked), mifal opens the rows of `new_tickets:` by code, in the order of their blockers: each issue holds the hidden marker `<!-- mifal:autonomous ticket <umbrella> <key> -->`, is linked as a sub-issue of the umbrella and as blocked by what the row says, and goes to Ready of the umbrella's board (to Backlog when the umbrella is held). The number is saved the moment the issue exists (`opened` in `umbrella_contract:<n>`), so after a crash only the rest is opened. The file is not rewritten: the numbers are added to the `tickets` of the promises when the contract is read (`contract_of`). Given tickets are never changed. Until every row is open (`opened_done`) the umbrella does not go to the final PR. A contract that breaks a rule opens nothing; the log says why once and the umbrella is an Inbox item.
- **Estimates.** A ticket's first estimate is the contract's number with its reason, else the typical cost of a finished ticket in this repo (`challenger_cost.ticket_estimate`, the median), else $5. A new ticket, or a ticket that cost more than its estimate by over $0.50 once its runs are over, adds a row to the log (kind `estimate`): `+$5, cost more than expected: $12 spent against $5`. Rows are only added; the estimate is their sum.
- **The limit** is the real cost of every run of the umbrella and of its tickets against `limit_usd`:

  | Spent | What happens |
  |---|---|
  | 80% | one message (chat and log), once per limit value |
  | 85% | no new work ticket starts. The contract ticket, the gate and its fix tickets (`umbrella_money.mark_fix_ticket`) go on |
  | 100% | nothing new starts, and the umbrella is an Inbox item for the owner ("reached its limit") |

  Only runs that have not started are held. A run in flight and a merge finish, so the spend can pass the limit a little. Each held ticket gets one `limit` row in the log per limit value.
- **Raising the limit** is `POST /api/repos/{repo}/umbrella/{n}/limit` with `{limit_usd}` (owner only: a mifal agent gets 403; 409 `not_autonomous`, 409 `limit_not_higher`, 409 `not_started` when the umbrella has no run to log to yet; 503 `runtime_off`). It works with the toggle off. The raised value is kept apart (`umbrella_money:<n>`); the log gets a `limit` row. There is no page for it before #1535.
- **One message at the start,** once the tickets are open: `9 tickets, about $62, limit $150, 43 promises` (the work tickets, what was spent plus their estimates, the limit, the promises). The 80% message and this one go to the chat when it is set up (`chat/notify.py`, `on_umbrella_notes`, with the switch of a stuck umbrella).
- **The log** (`GET .../umbrella/{n}/log`) also answers `spent_usd` and `estimates` (`ticket`, `usd`, `spent_usd`).

Not built yet: the gate (which runs the kept steps and all tests) and the owner's page. Until the gate is built, nothing runs the steps that wait for it.
