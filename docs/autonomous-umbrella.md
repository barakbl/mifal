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

## Go and Playwright checks, and a run that keeps its mark (#1563)

How one promise is run (the base command is a matching `tests:` row, else the repo's test command):

| Check | Command |
|---|---|
| `go/store/note_test.go::TestMove` | `go test -v -count=1 -run '^TestMove$' ./store`, in the folder of the nearest `go.mod` |
| `go/store/note_test.go` | the same, with the names of the `func Test…` in that file |
| `web/e2e/note.spec.ts::moves a note` | `playwright test e2e/note.spec.ts -g '(^| )moves a note( @\S+)*$'` (the whole title, escaped; `-g` is a regex on the project, file, `describe` titles, title and tags joined by spaces, so `moves a note back` does not match, and a longer title of the file that ends the same, `really moves a note`, is left out with a look-behind) |
| a vitest or jest file `::name` | the file command with `-t '<title>'` |

- Kept flags of the base command (`-race`, `-tags x`) stay; `-run`, `-v`, `-count`, the old packages and a pipe (`| tee`) go.
- A build before the test command in a `tests:` row (`cd web && npm run build && npx playwright test`) runs too, once per commit and not once per promise. A failed build makes the promise `not_checked`.
- `go test` is `met` only when a test passed. `[no tests to run]`, `[no test files]` and only skipped tests are `not_checked`; a build error or a failed test is `not_met`; a setup error, no `go.mod`, a network error or a timeout is `not_checked`. A Playwright run that fails for a missing browser or a web server that did not start is `not_checked`.
- **Other tickets' Go tests are left out** with `GOFLAGS=-skip=^(TestA|TestB)$`, the twin of `PYTEST_ADDOPTS`, in the tests step and the merge stage. Flags `GOFLAGS` already has stay; a test command that sets `GOFLAGS=` itself gets the skip in its text: a plain value is rewritten, a value with `$(...)`, `${...}` or backticks (`GOFLAGS=$(cat f) go test`) is kept as it is and `' -skip=...'` is glued to it, and a value that cannot be read as one shell word (a `$(` that never closes) leaves the command unchanged. Go's `-skip` has no package filter, so it goes by name: a test name must be unique in the repo, and a Go test must compile today (a package that does not build can't be helped by `-skip`). Not left out here: Playwright tests of other tickets.
- **Two errors in the contract ticket** (they go back to its Coder, with the line and what to write): *no command can run a promise's `check:`* (add a row to `tests:`; mifal runs pytest, vitest, jest, `go test` and Playwright, anything else needs a test in one of these or `person:`), *two promises have the same `check:`* (write `file::test name`), and *a `go test` command that can't be taken apart*: a bracket opens before `go test` and closes after it (`(cd go; go test ./...)`); write `cd go && go test ./...`. They are not in `check_rules`: that also runs on a locked contract, where a new error would block an umbrella nobody can mend.
- **The umbrella is never lost.** The ticket numbers of an autonomous umbrella are saved in its stored state (`tickets` in `umbrella_mode:<n>`, add-only, kept until the umbrella is closed) at the start and when mifal opens more tickets. `integration.parent_of` uses them when a ticket's row has no parent (a sync that got an old list of sub-issues), so the run still answers its waits itself and `target_base` still gives the shared branch. `RunExecutor._autonomous` keeps only a yes. `umbrella._detect` keeps a ticket's parent when the umbrella's sub-issues could not be read in that pass.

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
- **Lanes and `built` (#1581).** Two more optional lists. A **lane** is a group of tickets that change the same files: one ticket, one run, one review and one merge. They are only read and checked here; no ticket is opened for a lane and no lane runs yet.

  ```yaml
  lanes:
    - {key: L1, title: Post page, owns: ["web/src/post/**"], steps: [T1, 72], blocked_by: [L2]}
  built: ["web/dist/**"]
  ```

  `steps` are keys of `new_tickets` rows or numbers of tickets the umbrella has, in the order to build them. `owns` are the files the lane may change (the contract ticket lists them; nothing is guessed from the code). `blocked_by` are other lanes, or tickets that are in no lane. `built` are files a build makes; it is only read and checked. A contract without the two lists is read and checked as before. Each error names its line: an unknown step (a key not in `new_tickets`, or a number that is not a ticket of the umbrella), a step in two lanes, a lane without `owns` or without steps, an unknown blocker (or a blocker that is a step of a lane), a cycle between lanes (waiting is transitive), and two lanes that own the same file while neither waits for the other, directly or through other lanes. Two lanes own the same file when the fixed start of one pattern contains the other's: the fixed start is the text before the first `*` or `?`; a plain path counts as itself or a folder; a glob without a slash (`*.ts`) has an empty start, so it meets everything. So `web/**` and `web/src/post/**` clash, `web/post` and `web/poster/**` do not. This is on the safe side: `web/src/*.ts` and `web/src/post/**` clash too.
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
- **Raising the limit** is `POST /api/repos/{repo}/umbrella/{n}/limit` with `{limit_usd}` (owner only: a mifal agent gets 403; 409 `not_autonomous`, 409 `limit_not_higher`, 409 `not_started` when the umbrella has no run to log to yet; 503 `runtime_off`). It works with the toggle off. The raised value is kept apart (`umbrella_money:<n>`); the log gets a `limit` row. There is a button for it on the page (#1535).
- **One message at the start,** once the tickets are open: `9 tickets, about $62, limit $150, 43 promises` (the work tickets, what was spent plus their estimates, the limit, the promises). The 80% message and this one go to the chat when it is set up (`chat/notify.py`, `on_umbrella_notes`, with the switch of a stuck umbrella).
- **The log** (`GET .../umbrella/{n}/log`) also answers `spent_usd` and `estimates` (`ticket`, `usd`, `spent_usd`).

## The gate and the result (#1532)

Code: `runtime/umbrella_gate.py` (the loop), `runtime/umbrella_result.py` (the result and the owner's three routes). Glue only: the phases `checks` and `fixing` of `integration.py` call the gate in an autonomous umbrella, and there is one new phase, `your_turn`. No new engine, table or kind of run. Umbrellas without the flag run as before.

- **One round** (phase `checks`). Merge the base branch in (a conflict is fixed by one `conflict` run of the umbrella's own Coder, and nothing else runs that round). Then, on the head of the shared branch in a detached worktree: the repo's test command, `integration_checks`, the steps the workflow kept for the gate (lint, types, build, tests with the repo's command; a kept `contract` step runs the app against the API fragments of all the tickets; a kept custom check script (`check_id`) is run in the gate worktree and a red one is a problem a ticket can fix; a kept `net` or `net_first` step cannot run there and is "not checked", and so is every kept step when the workflow cannot be read), every promise of the contract, one `review` run of the umbrella ticket (its blocking findings become problems; the should-fix ones are shown as open remarks (below) and the nice-to-have ones only counted, both stay in the run), and the CI of the final PR (pending: it waits, up to 60 minutes, then "not checked"; no checks at all is fine). A red command is run once more, and only ids red twice count. A red test counts unless it is the promise's own check (the same function, or the same file when the promise names no function; ids are compared by whole path segments, so another red function in that file still counts). A chained command (`a && b`) whose red ids were all red at the start did not run its later parts: that is "not checked". The state of a round is kept (`current` in `umbrella_gate:<n>`), so a restart goes on where it was and reuses the review run it made.
- **Red on the base.** The start commit is stored (`start_sha`). A command that is red is also run there; ids red there too go to `base_red` (listed, never counted). A command with no readable ids that is red at the start too is "not checked". A `stays` promise that was red at the start is also in `base_red`. An umbrella without `start_sha` has no such comparison.
- **A check that can't run** (no test command, a kept step mifal cannot run, a missing test file, a timeout, an install that fails, no reviewer, a review run that failed, a limit that stopped the reviewers) is a problem with state `not_checked`: it opens no ticket, and it keeps the result from being `green`.
- **Deciding.** In this order: no problem = `green`; the limit (100%) = `limit`; only `not_checked` and nothing to try again = `no_progress`; the 6th round = `rounds`; 2 rounds in a row that did not beat the fewest problems = `no_progress` (so it ends in round 3); else fix. A round of a conflict checked nothing: it neither sets nor beats the fewest problems, and 2 conflict rounds in a row end the gate as `no_progress`. The reason is stored with the commit, the problems and `base_red` (`end` in the row), a `gate` row goes to the log, and the phase is `your_turn`.
- **Fixing.** At most 5 fix tickets, grouped by likely cause (the first ticket of the promise, else the sub-ticket whose files the text names, else the kind of problem; the smallest groups are joined). In the first round the set-aside tickets are tried once more (`retry_issue`, only while the ticket's latest run is still the one that was set aside); a promise only those tickets cover opens no ticket then. **The plan is saved first**, then the phase is `fixing`, then each ticket is opened (hidden marker `<!-- mifal:autonomous fix <n> r<batch> g<i> -->`, number saved at once, `umbrella_money.mark_fix_ticket` so it still starts at 85%, the promises it covers added to the promise's tickets), so a restart opens nothing twice. When every ticket is merged into the shared branch, set aside or closed and nothing runs, the gate checks again. What waits only for the money does not hold the gate: at 85% unstarted work tickets, at 100% everything unstarted (`umbrella_money.left`).
- **The result** (`GET /api/repos/{repo}/umbrella/{n}/result`, also with the toggle off): the one-line summary, the promises not met with what was tried, the promises for a person, the other problems, the changes of the contract, what was decided without the owner ("yours to decide" first), what was set aside, the tickets with estimate and real cost, `base_red`, and whether Approve is possible (`can_approve`, `approve_blocked`). A promise counts as met only with a stored result of exactly the commit the gate ended on; one without (a conflict round, a limit before the first check) is "not checked" in the summary and blocks Approve, and one that was red at the start is "red at the start". The page for it is #1535.
- **Three owner routes** (owner only: a mifal agent gets 403; they work with the toggle off; each takes the same key as an `advance` pass, so a pass in flight gives 409 `busy`):
  - `POST .../fix` `{rows, words}`: rows (`promise:C3`, a problem id, `change:<id>`, `decision:<id>`) and the words become fix tickets, the words as their own ticket. A `change:` row first puts the old text and the old tests of the promise back (one commit, new lock). The round counters start again. Both empty: check again (with no final PR yet, the work goes on in front of it). A limit that ends the gate during a Fix keeps the rows that were sent back. 409 `unknown_row`, `limit_reached`.
  - `POST .../drop` `{promise}`: an open promise gets `dropped: true` in the contract file, and its test is deleted (when another live promise uses the same file, only its function is cut out of a Python file; a shared whole file or another language is 409 `test_shared`). One commit, a new lock, a `contract` row in the log. Nothing checks a dropped promise any more, so its red test no longer blocks the final PR.
  - `POST .../approve`: 409 `open_promises` while a promise is open (those for a person don't count), `branch_moved` (the shared branch changed after the result: the gate looks again), `no_pr`, `merge_off`, `limit_reached` (the limit is reached and no review run of the final PR finished). It stores the approval and sets the phase `merging`; once a finished review run holds the approved head, mifal sets today's merge mark on the final PR (`merge_manager.mark_reviewed`), and the normal merge line does the rest. Until then `merge_manager.latest_run` answers nothing for the final PR, so the card's "reviewed" button cannot mark it before Approve. While the merge stage runs the approval is left alone, and a head the merge line itself rebased (its mark was moved) keeps it. If the review run ended badly, the reviewers start once more; a second failure gives the umbrella back to the owner (`your_turn`) with the row `approve:review`.
- **The Inbox** has one item of kind `umbrella_turn` ("Umbrella #N is ready for you: ..."), made from the end of the gate; the chat gets it with the switch of a failed run.
- **A ticket that can't merge (#1571).** When the merge line gave up on a sub-PR (`merge_failed`, no automatic retry still to come), the PR was closed without merging, or the merge line's own fix run failed, the ticket gets the same one second try as a failed run (`never_ask.sweep`, one stored try): a fresh run with a stronger Coder, told why the PR could not be merged. If that cannot merge either, the ticket is set aside with the reason ("its PR could not be merged: ...") and the umbrella goes on to the gate, which tries it once more in its first round. No Inbox item for the ticket meanwhile. A second try that the limit holds counts as `held`, not `busy`. Known limit: a PR that GitHub itself blocks (state `blocked`) is not treated as unable to merge, because the block can pass by itself; its ticket still holds the gate.
- **A git problem in Fix or Drop (#1571)** is a 409 `git_failed` (`error: git could not update the shared branch (...). next: check the connection to GitHub and press it again; nothing was changed`). A refused push resets the worktree (also when the fetch fails), so nothing is stored and the same click works later. Fix puts all chosen `change:` rows back in one commit.
- **A check that runs out of time (#1571)** is `not_checked` with the time in the text (`CheckRunResult.timed_out`), never a fix ticket. A repo command that is red and then runs out of time in its second run is `not_checked` too.
- **On hold (#1571).** An open umbrella in Backlog says "On hold: move it to Ready to go on" (`now`, `on_hold` in the result, an "On hold" chip on the card). Approved and merged umbrellas never say it.
- **Your turn on the card and in the Inbox come from one function** (`umbrella_progress.waits_for_owner`): stuck, your turn, the limit, a blocked contract, and in `merging` a final PR the merge line gave up on or whose fix run failed. An autonomous umbrella's own review and gate runs make no other item.
- The result page is below (#1535).

## The page (#1535)

Glue only: no new engine, table or kind of run. Web code: `web/src/features/umbrella/` and `web/src/features/board/AutonomousStart.tsx`.

- **Start.** With the toggle on, "Create task" has a choice "Tasks | Autonomous". Autonomous has a goal, optional tickets (today's tabs, closed until "Add a ticket"), a limit ($150) and the three checks, read by `GET /api/repos/{repo}/umbrella/autonomous/checks` (it creates nothing). A red check says what to do and blocks Start with the reason. The tabs go to the start as `new_tickets` (at most 8): they are made after the checks pass, wait for the contract ticket and keep their links. A repeated start with the same texts makes nothing twice (the client's own keys are not part of the start key). The answer has `run_seq`, the umbrella's own run: that run is its page.
- **The run page.** `RunDetail.autonomous_seq` is that run's seq when the ticket is an autonomous umbrella. The page sits above the run header: one line (`now`), promises (`promises`: met, built, person, unchecked), money (`expected_usd`, "Raise the limit"), the tickets (`doing`, estimate, real cost; "Set aside" is a state of its own) and the log, newest first. Nothing on it asks for an answer while it runs; the flight inspector is a closed read-only note, and it suggests no pause or re-plan (they show under "Chose not to act on").
- **Your turn.** The result is on top in this order: summary, not met (with Fix and Drop), other problems, open remarks, only you can check, changes of the contract, decided without you (the `yours` rows with a box on top; the rest in a closed list "What mifal did on its own (N)" with no box), set aside. An empty part is not shown. The first, bold line is the verdict: "Ready to merge. 1 check could not run." when Approve is possible, every promise a check covers is met and the only problems are checks that could not run; "Everything the gate checked is green."; or the stop text (`It stopped: ...`). The numbers (promises, tests, money, time) are under it, small. The confirm window of Approve says how many remarks stay open ("8 remarks stay open."). The bar at the bottom has one button: **Approve and merge** with nothing chosen, **Fix N chosen** (with a field for own words) otherwise. When Approve is not possible the bar says why (`approve_blocked`, also at the limit) and offers "Check again".

- **Open remarks (#1567).** The should-fix findings of the newest finished `review` run of the final PR (read from its `verdict.json` files when the result is asked for, only in phase `your_turn`; `umbrella_remarks.py`) are `result.remarks`, each `{id: remark:<8 hex>, text, places, reviewers, detail, fix}`. Findings on the same file and line, with the same text, or near lines with similar words are one row; different words of merged findings stay in `detail`. A finding that any reviewer called blocking is only under "Other problems". The nice-to-have ones are only a count (`remarks_nice`) with `review_seq` for a link to the run. `POST .../fix` takes `remark:<id>` rows: all chosen remarks become **one** fix ticket (problem, file, reviewers, suggested fix; under 9000 characters, each remark an equal share) that counts toward the limit of 5 tickets; the gate runs after it as for any fix. Remarks never block Approve. `last_check` (`{usd, minutes}`: the last round's review run and the round's whole time, stored by the gate as `last_check` in `umbrella_gate:<n>`) gives the cost hint "Fix runs the final check again (last time: $3, 6 minutes)".
- **Decisions.** Only a decision that is `yours` can be chosen. `POST .../fix` refuses any other `decision:` row with 409 `nothing_to_decide`, before anything changes.
- **More rows in `fix`.** `person:<promise id>` (the owner looked and it is not right) and `aside:<ticket>` (try a set-aside ticket again). An unknown one is 409 `unknown_row`.
- **The board.** `BoardCard.autonomous` (`promises_met`, `promises_total`, `your_turn`, `on_hold`, `run_seq`): the card says "31 of 43 promises" and "Your turn", and opens the umbrella's own run. The Inbox item of an autonomous umbrella links there too.
