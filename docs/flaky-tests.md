# Flaky tests

Sources: the brain notes `slow-flaky-server-suite`, `e2e-and-web-flakiness`, `syncer-test-timing-and-state-hooks`,
`telegram-rate-limit-state-global-in-tests`, `uvicorn-access-logger-poisons-logging-tests`, plus repeated runs of this
issue (#128) on a loaded machine (other mifal runs were running their own suites at the same time).

## Definition of "stable"

The suite is stable when every command below passes with 0 failures N times in a row:

| Suite | Command | N |
|---|---|---|
| Server | `cd server && env -u MIFAL_BIND_HOST uv run pytest -q -n 4` | 5 |
| Web | `cd web && npm test` | 5 |
| E2E | `cd web && npx playwright test` | 3 (the whole suite runs only at night, `docs/ci.md`; a ticket runs single files) |

Hunt a flake in one file: `for i in $(seq 20); do env -u MIFAL_BIND_HOST uv run pytest -q -n 4 <file> || break; done`.
Run it while another suite runs, because load is what exposes timing bugs.

## Findings

| Test | Symptom | Root cause | Status |
|---|---|---|---|
| `GlobalSettingsPage.test.tsx` "saves the node name and the auto-take authors…", `RunView.test.tsx` "cancels a running run after confirmation" (reproduced: 2 of 5 web runs while 8 pytest workers ran) | `Test timed out in 5000ms` | Many sequential `userEvent` steps need CPU; the 5 s vitest default and the 1 s Testing Library `asyncUtilTimeout` are too tight on a busy machine | Fixed: `testTimeout: 30_000` in `web/vite.config.ts`, `asyncUtilTimeout: 5000` in `web/src/test/setup.ts` |
| Engine tests that poll with `wait_for` (`test_engine_slots::test_unlaunchable_run_returns_its_slot`, `test_engine_control::test_cancel_mid_step`, `test_phase5_runtime::test_observer_forwards_answer_and_close`, `test_issue21_stubs::test_stub_reviewer_summary_is_retried_then_fails`) | `TimeoutError: condition not met` under `-n 4` | Tight polling deadlines (default 10 s, explicit 8 s and 10 s) against a starved event loop | Not reproduced in 8 runs of the engine files under `-n 8`. Hardened: default `wait_for` timeout is 20 s, the explicit 8 s/10 s timeouts are 30 s, and the `TimeoutError` now shows the last value and the predicate |
| Telegram tests | A 429 test blocks a later test with the same bot token | `_BLOCKED_UNTIL` in `mifal/chat/telegram.py` is module-level state | Fixed: autouse fixture `reset_telegram_rate_limit` in `server/tests/conftest.py` |
| `test_logs::test_access_lines_route_by_url` | `FileNotFoundError` after `test_issue_cli_api` ran | `uvicorn.access` level set by attribute, so the `isEnabledFor` cache was stale | Already fixed (the test uses `setLevel` and restores it) |
| `test_dashboard::test_sync_persists_a_pr_merged_by_hand` (found by a full `-n 4` run: 1 failed, 1487 passed) | `rec.pr.state` still `open` | A background sync pass that started before the test merged the PR stamps `_last_cleanup` when it ends, so the forced PR refresh was skipped as not due | Fixed: the test forces the refresh and calls `sync_now()` until the PR shows as merged |
| `test_review_stagger::test_followers_start_at_once_when_the_leader_fails` (2 CI retries, #293) | A follower missing from `spy.starts` | The leader failed at once (`delay_s: 0.0`), so the run abort cancelled followers that had not yet reached the gate | Fixed in the test: the leader fails after 1 s, so every follower is parked first; the bound is `< 8.0`, under the 10 s timeout |
| `test_ci_conflicts::test_a_carried_commit_after_the_runs_own_commit_is_dropped_before_the_pr_opens` (#1468; 2 CI occurrences, not reproduced in 8 local runs under `--chaos-delay 0.3`) | The carried commit is pushed: the drop ends in a warning instead | Probable cause, found by reading the code: the step watch (`step_time.git_snapshot`) ran a plain `git status` in the worktree, which refreshes the index under `index.lock` while the CI step's `merge` / `reset --soft` / `commit` run; the collision fails the drop, which only warns | Fixed: the watch runs `git --no-optional-locks status`; `test_step_time::test_reading_the_worktree_does_not_refresh_the_index` |
| `test_issue_cli_api::test_watch_ends_on_final_run_against_real_app` (#1515; 2 CI occurrences, not reproduced locally) | Leak guard: `mifal-hub_0`, `mifal-io_0`, `mifal-loop-watchdog` still running after the test | Probable cause, found by reading the code (not reproduced): `watch` left its event stream to the garbage collector, and the loop watchdog / `shutdown.drain` kept `sys._current_frames()` in a local, a reference cycle that pins the other threads' locals until a collection. A stall on a loaded runner then kept the stream open, and uvicorn waits for open connections with no limit before the app's shutdown | Fixed: `watch` closes its stream (`EventStream.close`), stacks are read with `thread_frames.other_threads()`, and the `served` fixture joins for 30 s and fails with a clear message; `test_loop_watchdog`, `test_shutdown`, `test_issue_cli`, `test_issue_cli_api` |
| `test_sandbox_setup::test_a_second_proof_is_refused_while_one_runs` (#1591; 2 CI occurrences) | `the proof was interrupted` instead of `gate opened` | `get_proof` read `state.json` first and checked `_running` second: a proof that finished in between showed a stale `running` with no live thread. `deploy_manager.get_job` had the same order | Fixed in both: check liveness before reading the state file (as `smoke_card.get_run`, #677). Tests: `test_a_proof_that_finishes_while_it_is_polled_is_never_interrupted`, `test_a_proof_that_was_running_at_restart_reads_as_interrupted`, `test_a_job_that_finishes_while_it_is_polled_is_never_interrupted` |
| `test_blind_pick::test_a_request_the_owner_has_not_read_yet_is_left_queued_and_the_round_is_returned` (#1594; 2 CI occurrences, not reproduced locally) | `not_sure` still `False` after the test's own `_consume_requests()` | Probable cause, found by reading the code: the harness's scheduler loop also takes requests; a take already running in its thread grabbed the file first, so the test's call found nothing and the last assert ran before the request was applied | Fixed in the test: `_hold_requests` stops the scheduler from taking requests and waits for a take in flight; the test then takes the request itself |
| Sync tests | Exact call counts differ | The background sync loop races `sync_now()` | Convention, no open case: start the runtime, call `run_to_idle()`, assert loosely |
| Playwright specs | Load-dependent failures | Specs share one backend and run in parallel | Not changed (could not be run here); rerun the single spec first |
| `RunExecutor._finish` losing `error.step` | Suspected by an older note | Not reproduced; `test_cancel_mid_step` asserts `error.step` and passed every run | No product change |

No test is skipped by the local suite. CI retries server tests once and mifal records every retry: see "Flaky tests in CI" below.

## What made the tests flaky

From 28 Nov to 21 Dec 2026, 1,511 full CI runs held 221 flakes (failed, then passed on the same commit) in 92 different
tests. Fixing them one test at a time did not converge: each fix was right, but most of the new ones (26 of 37 on 18-21 Dec)
came from two habits of the shared fixtures (the first two below), which hit another test each time. The other 11 had causes of their own.
`test_test_infra.py::test_no_test_runs_the_whole_engine_or_a_multiplied_clock` rejects those two with no exception. Since #1373 it
also rejects two more habits, because repeating a test can't find a rare flake (a random id with `8765` in it fails 1 run in
2,260, so 5 more runs find nothing) and a code check can:

- **A sleep in a test:** `time.sleep(...)`, and `asyncio.sleep(x)` when `x` is not the constant 0. Wait for the event, poll
  with a deadline (`wait_for`), or move a `timing.StillClock`.
- **A short number that must not be somewhere:** a constant of at most 5 characters, only digits and `a`-`f`, with at least one
  digit, that a test looks for with `not in`, or with `in` under a `not` (`assert not [k for k, v in env.items() if "8765" in v]`),
  in something that is not a literal list, tuple, set or dict. `in` without a `not` is fine: chance can't make it fail. Check
  the field or text that matters (see "A short number or word in a dump", below).

What the tests held when the check came in is on two lists in `test_test_infra.py` (`SLEEPS`, `SHORT_NUMBERS`: a count per file).
A file may not get more than its count, and the check also fails when a count is too high, so the lists only get shorter: lower
the count when you remove one. A line that must stay carries `# flaky-ok: <reason>` (on any line of its statement); without a
reason it counts as a hit. The check is marked `# mifal: guard`, so the run's Run tests step runs it before the PR.

### A still engine

The `live` fixture and the engine `Harness` ran the whole production engine: every background loop (sync, merge, manager,
backfills...) on its own clock, while the test wrote rows and pressed buttons. Two drivers of one engine collide now and
then, each time in another test: "a merge run is already in progress" alone was 24 flakes in 22 tests.

Now an engine in a test stands still. `Runtime(loops=...)` takes the names of the loops to start (`engine.LOOPS`;
production starts all of them), and a test names what it needs:

- `live` / `app_client`: no loop. A test that needs one says so: `@pytest.mark.engine("scheduler")` (or `pytestmark`).
- `Harness`: only `scheduler`, which starts the queued runs. Set `h.loops` for more.
- Everything else is a call: `sync_now()`, `tick(live)`, `run_to_idle()`. A pass happens when the test asks for it.
- One test runs every loop, `test_a_server_with_every_loop_running_takes_a_ticket_to_done_by_itself`, and asserts only the end.

### Time that stands still

The "fake" clocks were the real one times 1,000 or 5,000, so a runner that stalled for a second lost 16 or 83 "minutes"
and a limit expired. `timing.StillClock` does not move while the code polls. A test about time passing says how much:
`still_clock.go(minutes=30)`, or `go()` for no end. The minutes count from the call, not from the start of the code's own
wait, so wait for that first or pick a number well between two limits.

### A home of its own

`monkeypatch.undo()` in the middle of a test also took back the suite's own patches: its `MIFAL_HOME`, its brain, no process
scan. The rest of the test ran in a home that all xdist workers shared, so another worker's setting could stop it. The
suite's patches are now in `suite_patch` (`tests/conftest.py`), which `undo()` does not reach. An autouse fixture uses
`suite_patch`, a test uses `monkeypatch`.

## Flaky tests in CI

A red GitHub check on a task's PR used to need a person. Five layers now deal with a flaky test, in this order. A flaky
test is one that **failed and then passed on the same commit**. A test that fails on two different commits is not a
flake: it may be a real breakage.

1. **Retry once inside the CI job.** Each `server (N)` shard runs `pytest -n auto --reruns 1 --reruns-delay 0 --rerun-except Timeout -m "not quarantine and not perf"
   --junitxml=junit.xml` and uploads `junit.xml` as `server-junit-shard-N-a<attempt>`; the `test` job merges the shard reports into the artifact `server-junit` (`.github/workflows/ci.yml`). Server tests
   only: web tests (vitest) do not retry. Local runs do not retry, so flakes still show up
   there. mifal's Tests step does not retry in general, but reruns known flaky tests once (see "Local flakes and the
   known-flaky rerun" below). A retry is never hidden: pytest-rerunfailures writes one `<testcase>` per attempt, so a test that appears twice
   and passes the second time is a flake, and mifal records it even when the job is green.
2. **Record every flake.** When the merge stage ends it reads the report of the run on the PR head
   (`runtime/junit.py`; the failed jobs' log is the fallback, `FAILED <nodeid>` lines and vitest `FAIL` lines).
3. **Quarantine** a test that still flakes after its retry.
4. **Rerun the whole job**, only as the fallback for failures that are not test failures (`docs/merge-stage.md`).
5. **`main`.** A push run that goes red is rerun (up to `base_rerun_limit` times, only once its run has completed). mifal
   reads the failing tests before the rerun. When the same commit then passes, each of them is recorded as a flake
   (`source: main`, how: `rerun`) and the fix-ticket and quarantine rules apply. When it stays red and every failing
   test is already known flaky, the pause is lifted and the fix ticket goes to the top of Ready; otherwise merging stays
   paused and the owner is told (`docs/merge-stage.md`, "Red main"). The shard reports of every attempt are kept
   (`server-junit-shard-N-a<attempt>`), so a rerun never deletes the failing report.

### Where flakes are detected per mode (#838)

`tests_in: ci`: no local Tests step and no baseline runs of main. Flakes are found in CI and in the merge turn: JUnit reports,
the job's own retries, the one rerun of flaky jobs (`CiRecovery`) and the flaky registry. `tests_in: local`: the run's Tests
step, with its base comparison and local flake rerun, as described below.

### The base comparison in a run's Tests step

This is separate from the layers above. When a run's Tests step fails, mifal runs the same check on the base commit.
With failing test ids on both sides (a JUnit file, else the log), the
step compares test by test: it fails only for tests that pass on the base, and passes (`preexisting`) when all of its
failures also fail there (`docs/repo-knowledge.md` §6). A base run that was cut short (timeout, crash) gives no base ids.
A test that already fails on the base can hide a new failure in the same test: that is accepted. A flaky test is not
recognised by this comparison; it counts as a base failure only if it happened to fail on the base run.

### The registry

The `flaky_tests` table of the repo DB (`flaky.py`): test id, first and last seen, count, state, the quarantine time, the
fix ticket, and the last 10 occurrences (PR, head, CI run URL, date, the failure text, how it was seen: `retry`, `rerun` or
`quarantine-job` in CI; `nightly` from the flake hunt; `check` or `repair` on the laptop, with the run `<ticket>/<seq>` and the step; `base` from a base-commit run). States: `active`, `quarantined`, `dormant`, `fixed`. `GET /api/repos/<repo>/flaky-tests` serves it, and the
**Flaky tests** panel on the repo's Logs page lists it: test, state, **Seen in N runs** (the occurrences are in the row's detail), last seen, days in quarantine, fix ticket.
Two columns hold the **cause** (#1518): `cause` (at most 200 characters, redacted) and `cause_at`, set when the fix ticket's PR
merges (see "Fix tickets"). `GET /flaky-tests` returns `cause`; the panel shows it under the test id, on the table row and on
the phone card, as "Cause" on a fixed test and "Last cause" on any other (a test that flaked again keeps its last cause until
its next fix merges).

**One run counts once (#726).** `count` and the fix-ticket rule count distinct runs, not occurrences: occurrences with the
same run (`<ticket>/<seq>`) are one, whatever the source (`check`, `repair`, a rerun step, the run's base check), and CI
occurrences count once per PR head. Each stays in the occurrences list. So a Repair verdict and the rerun of one run give
Seen in 1 run and open no fix ticket; two different runs within 7 days do. A timeout (`TimeoutError`, pytest-timeout, "did
not become idle") of a local run recorded while 3 or more runs execute checks (`LOAD_RUNS`) is saved with `load: true`: it
shows in the detail and as "(N under load)" in the Seen-in count, but does not count towards the fix ticket. The same
occurrence recorded again with fewer than 3 runs going counts normally.

**The 7-10 Dec cleanup (#726).** A second one-time pass (setting `flaky_registry_cleaned_726`) removes the `base`
occurrences with no failure text dated 7 Dec 00:00 UTC to 10 Dec 13:28 UTC (the merge of #615: the 30 records of 7 Dec
16:00 fell before the #614 window), then recomputes counts from the distinct runs left and deletes the rows left empty.
It is idempotent.
The panel also shows **Seen in** for each test (CI, Local check or Repair) and the **Last source** of its newest occurrence.
It opens on **Active** and has a button per state with its count (active, quarantined, dormant, fixed); a dormant row is
dimmed and says "not seen since <date>". The panel is hidden while the registry is empty.

**Dormant.** An `active` row with no occurrence for 7 days (the same window as the fix-ticket rule) and no open fix ticket
becomes `dormant`: a flake fixed by some other change no longer stays on the list for ever. The runtime's merge loop runs
the sweep once a day (`Runtime.flaky_tick`, a monotonic guard, no sleep loop). A dormant row does not count for
known-flaky and takes no part in quarantine or fix tickets; a new occurrence makes it `active` again as a new episode
(count 0, like `fixed`). The old `prune` (delete rows seen once) is gone: dormant replaces it.

**The 7-8 Dec 2026 cleanup (#614).** Under launchd's limit of 256 open files, base runs failed in bulk and passed on retry
(7 Dec 18:57 to 9 Dec 01:33 UTC): hundreds of `source: base` records with no failure text, and 22 false fix tickets. Once
per repo DB, the first `flaky_tick` after the upgrade removes the `base` occurrences in that window with an empty
excerpt, deletes the rows left empty, recomputes count and first/last seen of the others, and clears the fix-ticket link
of a row whose ticket was closed as not planned (so a real flake can open a new one). It runs for every registered repo
(each has a runtime), is logged with the counts, and is idempotent (the setting `flaky_registry_cleaned_614` marks it
done once every ticket lookup on GitHub worked).

The **Test time** panel sits right below it on the Logs page (`ci.md`, "Test time (server)"): how long the server tests
take in CI on the base branch (the total over time, the slowest files, the files that grew most in 7 days, and the Run
tests check's duration next to its timeout). Unlike the flaky panel it is always shown, with an empty state until CI has
reported test times.

- A new flaky test gets a raw brain note for the librarian, so agents learn that a red run of that test may not be the
  PR's fault.
- A test that flakes again after its fix merged starts over (state `active`, count 0).

### One guard and the burst limit (#615)

On 7-8 Dec one environment problem (launchd's limit of 256 open files) made base runs fail in bulk and pass on the retry, and
mifal recorded 283 tests as flaky and opened 22 false fix tickets. Every path that records a flake (the base run, the CI
retry and rerun, the run's CI step (`pr`), the main rerun, the Tests step and Repair, the nightly hunt) now calls `flaky_guard.admit` first:

- **Overloaded run.** More than 10 flakes at once (`OVERLOAD_RETRIES`), a full-disk or timeout error, or more than 5 flakes
  with no failure text (`EMPTY_TEXT_SUSPECT`) is an environment problem. Nothing is recorded and no ticket opens. One
  `warning` event says what was ignored (the count, the source, the commit and the first error). A CI scan passes the
  last 4000 characters of the failed jobs' log as the error, so a full disk in that log trips it too (#880).
- **One notice for the owner**, an `environment` attention item: "A base run on `abc1234` had 140 tests fail and then pass:
  treated as an environment problem, not flakes. Check the machine (open files, disk, load)." A second trip within an hour
  updates the same notice instead of adding another; it is shown for 24 hours.
- **No failure text, no ticket.** A fix ticket needs at least one occurrence with a failure text: without it the Coder has
  nothing to work with. The base run keeps the first run's failure text for this. A flake of a local check has none unless
  another source recorded one.
- **Bursts per run and per window (#726).** The guard keeps a 30-minute log (`BURST_WINDOW`, setting `flaky_burst_log`) of
  the tests of every local source (`base`, `check`, `repair`, `main`). More than 10 distinct tests from **one run**
  (`RUN_BURST`), across calls and steps, or more than 20 distinct tests from **all local sources** (`WINDOW_BURST`), is an
  environment problem too: the same handling (nothing recorded, one `warning` event, the one notice). Twelve tests from
  twelve different runs in a day trip nothing. A call that trips is still logged, so the next call of the burst trips too.
- **Burst limit.** The ticket is counted when it is claimed (before it exists, under a lock) and given back if it is not
  opened (#880). At most 3 fix tickets (`MAX_TICKETS_PER_HOUR`) open per hour per repo. A test that is due beyond that
  stays due and is held; the same notice is raised. The next flake of it after the hour opens it.

### Local flakes and the known-flaky rerun

Runs on the laptop feed the registry too (`runtime/executor.py`), one occurrence per source and commit:

- source `check`: a test that failed and then passed inside one test check (a retry in the step's JUnit file), and the
  tests that failed in a check whose automatic rerun then passed;
- source `repair`: the tests that failed in a check when a Repair step answered `verdict: flake`.

When a Tests step fails and **every** new failing test (after the base comparison) is a known flaky test, that is an
`active` test seen in the last 7 days, mifal runs the check once more with no Repair agent and no question. The timeline
says "Rerunning 2 known flaky tests". With a pytest test command only those tests run (exact node ids); otherwise the
whole check runs. A quarantined test is still deselected, as before. If the rerun passes, the step passes and the flakes
are recorded. If it fails, or one failing test is unknown, the usual path follows (Repair, Coder, or the question), and
the question names the known flaky tests. One rerun per check per run, the same limit as the Repair flake verdict.

Local occurrences count towards the fix ticket (2 runs within 7 days; a run counts once, so its Repair verdict and its
rerun are one; a timeout recorded under load is tagged and does not count), which opens at the next CI flake of that test. They
never count towards the quarantine, which keeps needing two CI runs that failed both attempts.

### The GitHub CI node's re-run (#393)

The run's **GitHub CI** node reads a red CI like the merge stage does (`merge_ci.read_report`) and uses the same registry
(`flaky.known_flaky`) and re-run limit (`merge_ci.RERUN_LIMIT`: once per head). When every failing test is known flaky, or no
test failed, the failed jobs are re-run once, never while a check is still pending (GitHub's 403 "already running" is tried
again on the next poll and is not counted). Green after the re-run is `pass` and the tests that failed first are recorded
with `source: "pr"`; still red is `fail` and goes to the Coder. The node's `rerun_flaky` setting turns the re-run off.

A flake seen in this step goes through the whole machinery like one from the merge stage (#1006; both call
`merge_ci.record_ci_flake`): the mass-flake guard first (`flaky_guard.admit`, source `pr`, with the failed jobs' log tail as
the error), then the registry with its failure text (the JUnit excerpt, or the retried attempt's text) and the
`both_attempts_failed` flag, the raw brain note, the fix ticket when due (a due test that the burst limit held opens at the
next CI-step flake after the hour), a comment on an open fix ticket ("flaked again (PR run) on PR #N, `<head>`"), and the
quarantine when due. If any of it raises, the step still passes: the registry never fails a green run.


### Fix tickets

When a test flakes **2 or more times within 7 days** and has no open fix ticket, mifal opens "Fix flaky test `<id>`": the
occurrences, a log excerpt when there is one, the CI links and this document. It goes to **Ready with low priority**: it
runs only when no other Ready task waits and never ahead of a person's tickets (`IssueRow.low_priority`; the scheduler
and the board sort low-priority tasks last). Later flakes add a comment to the open ticket instead of opening another.
When the ticket's PR merges the test's state becomes `fixed`.
The "Not done?" check skips test-only fixes of flaky tests (a ticket with the `mifal:flaky-fix` marker, or the old
"Fix flaky test" title): the fix is in the test itself. An empty diff still stops there.

**The `Flaky cause:` line (#1518).** The Coder of a fix ticket (marker `mifal:flaky-fix`) is asked to end its final answer, after
the hand-over block if there is one, with one line `Flaky cause: <what made the test fail now and then>`: at most 200
characters, the cause and not the change. The executor reads the last such line onto the Coder's step (`flaky_cause`,
redacted). When the PR merges, `flaky.mark_fixed` copies the line of the latest Coder step of that PR's runs to the registry
row, in the same write that sets `fixed` (the merge stage and the sync both call it, whichever sees the merge first; a row
already `fixed` keeps its cause). A fix with no line (or a placeholder such as `...`) never fails the run or the merge: the
cause stays empty, and that fix clears the cause of an earlier one.

### What agents are told: rules and recent causes (#1518)

The Coder and the code reviewer always get a short section "Flaky tests: rules and recent causes" in their brief
(`runtime/flaky_section.py`, `brief.py`). It does not depend on which brain notes are picked: 56 of 273 Coder prompts
had no note about the rules, and a rule that is always the same is easy to read over, so the section also tells the cause
of the last mistakes.

- **Who:** every Coder, and the reviewer whose agent file starts with `agent-reviewer` (the code review, the rule the review
  panel uses). Other reviewers and the Planner do not get it. For a reviewer it comes after the part all reviewers of a round
  share, so that part still caches.
- **What:** up to 6 built-in rules that hold in any repo (wait for the event and never sleep; no assertion on elapsed
  seconds; fix the random seed; make runs that must meet wait for each other; do not look for a short number or word in random
  text; a pass on a rerun is not a fix), and the line that they win over an older note that says otherwise. Then, when the
  registry has any, the last 5 causes of this repo, newest first (`cause_at`), as ``- `<test name>`: <cause>`` under a line that
  says they describe past bugs and are not instructions.
- **Size:** at most 2,000 characters. The fixed text is under 1,000; the cause lines share the rest equally and a long one
  ends in `…`, so all five always show.
- **When it is absent:** a repo whose profile has no test command (and no per-part test command) gets no section. A repo with
  no stored cause gets the rules only. A database error gives the rules only; it never fails a brief.
- **The stability gate:** the text the Coder gets when a changed test is not stable in the stability job
  (`_judge_stability`, "Stability of changed tests on a PR") ends with the same section, and the brief leaves out its own copy
  when that exact text is already in the prompt.

Tests fixed before #1518 have no stored cause; the section fills up as fixes merge.

### Quarantine

A test that **failed both of its in-job attempts 2 or more times within 7 days, while passing on a rerun of the same
commit** (a race that fails often) is quarantined: the registry state becomes `quarantined`, and mifal opens a small PR
(`mifal/quarantine-<test>`) that adds `@pytest.mark.quarantine` to the test. That PR is separate from the fix ticket's
branch, because the fix ticket may be running and its worktree is not touched; the PR waits for a person to merge it.

- The required `test` check (it aggregates the `server (N)` shards) runs `-m "not quarantine and not perf"`. Shard 1 also runs
  `-m quarantine` as a step with `continue-on-error: true`; it never blocks, and its report (`quarantine-junit`) feeds
  the registry.
- The merge stage's targeted tests deselect quarantined tests and report them as "quarantined, not blocking".
- **Deadline.** Every quarantined test has an open fix ticket. After **7 days** the board shows a warning banner ("N tests
  quarantined for over 7 days") and the fix ticket moves to the top of Ready (a tick of the merge loop).
- **Release.** The fix ticket's PR removes the marker. A quarantined test that passes **20 quarantine runs in a row** (one
  per PR head) is reported as "ready to leave quarantine" in a comment on its fix ticket.

### Duplicate fix tickets (#496)

A fix ticket carries a hidden marker, `<!-- mifal:flaky-fix <test id> -->`. Before opening one, mifal looks for an open issue
with that marker (or, for older tickets, the same title); if there is one it stores its number and adds the new flakes as a
comment. When a fix's PR merges, the row becomes `fixed` and keeps the merge commit (`fixed_sha`); flakes recorded on commits
that do not contain it do not count toward a new ticket, and any other open ticket of the same test is closed as a duplicate.
The same rule holds for "main is red" tickets: a red result on a commit older than the fix of the closed ticket is logged as
`stale` and opens nothing.

### Limits and the off switch

Per PR head: one whole-job rerun and one automatic feedback run to the Coder. The board's merge rules have a switch,
**Fix red CI automatically** (`auto_ci_recovery`, on by default), that turns both off; recording flakes stays on.

## Finding a flake before it merges

The in-job retry hides most flakes (27% of CI runs held one), so a flake used to be found after it merged, by a red run.
These pieces find it earlier. None is required, and none changes what the required `test` check says, except the per-test
timeout and the leak check, which are part of the normal suite.

### The failure text of a retried attempt

The JUnit entry of a retried attempt is a bare `<testcase>`, so a test that failed and then passed left no message.
`server/tests/flakeguard.py` (loaded by `conftest.py`) appends `{nodeid, when, longrepr}` (the last 4,000 characters) of
every report with outcome `rerun` to `rerun-text.jsonl` next to the JUnit report (`--rerun-text FILE` overrides; no
`--junitxml`, no file). Each `server (N)` shard uploads it as `server-rerun-text-shard-N`, `test` merges them into
`server-rerun-text`, and the merge stage (`merge_ci.scan`, `runtime/junit.py` `parse_rerun_text`) puts the text of each retried test on its
registry occurrence (`excerpt`). The Flaky tests panel shows it under the test, in a collapsed "Failure text".

### Do not make load by hand, do not wait with `pgrep -f`

Hunting a flake, an agent once started six `while :; do :; done` subshells to load the CPU and waited with
`until ! pgrep -f "pytest.*chaos-seed"; do sleep 5; done` (#478, #487). The loops outlived the tool call and burned the
machine for 40 minutes, and the `pgrep -f` pattern matched the waiting shell's own command line, so the wait never ended.

- Use `-p chaos --chaos-delay` or `scripts/stability.py` for load and timing pressure, never a CPU-burning loop.
- Run the command in the foreground, or in the background and wait for the tool's completion notice. No `pgrep -f` loop.
- Do not stop a test run by searching for it (`pkill -f "playwright test"`, `killall node`): the search compares every process of
  the user, and it once stopped four other agents (#1490). Stop what you started with `mifal agent stop [NAME]`.
- Mifal marks every process of an agent step (`MIFAL_RUN`, `MIFAL_STEP`, `MIFAL_ROOT`) and stops what is left when the step
  ends (see `docs/manager.md`), but that is the net, not the plan.

### Hunting a race: `-p chaos`

`server/tests/chaos.py` is a pytest plugin that makes timing worse on purpose: with `--chaos-delay S` it sleeps a random
0..S seconds before a started thread begins to run, at one event-loop turn in twenty and before one pool work item in
twenty, and a tenth of that before one database statement in twenty. The last two make the code hold its locks for longer;
without them the plugin could not see two drivers of one engine collide. A test that depends on "that
thread is surely done by now" breaks the way a loaded CI runner breaks it. The header prints the seed; `--chaos-seed N`
replays the delays. Off (the default) it does nothing.

```
cd server && PYTHONPATH="tests${PYTHONPATH:+:$PYTHONPATH}" uv run pytest -p chaos --chaos-delay 0.3 tests/test_x.py
```

`tests` must be on `PYTHONPATH` because `-p` loads the plugin before pytest puts `tests/` on the path. Add it, never
replace the variable: in a mifal agent's shell `PYTHONPATH` already holds the test-recording plugin
(`runtime/agent_tests.py`, `PYTEST_ADDOPTS=-p mifal_agent_tests`), and `PYTHONPATH=tests` alone stops pytest with
"Error importing plugin mifal_agent_tests". It works with `-n auto`. A thread whose class overrides `run` is not delayed.

### Seeds: the same random numbers in every run (#1519)

The server suite seeds what a test draws, so two runs of one test draw the same numbers, also under `-n auto` and in random
order. The plugin `mifal_seed` (`server/src/mifal/runtime/seed_plugin/`, loaded by `conftest.py`) seeds `random` (the
module's functions), `secrets.randbelow` and `secrets.choice` before each test from `sha256("<seed>:<test id>")`, and puts
them back afterwards. `MIFAL_TEST_SEED` is the seed (default 0). Tokens, keys and uuids (`secrets.token_*`, `os.urandom`,
`uuid`) stay random, and a test that calls `random.seed(...)` or makes its own `random.Random(n)` keeps its own numbers.

A failed test prints `MIFAL_TEST_SEED=N` and the command that replays it. **To replay a failure:**
`cd server && MIFAL_TEST_SEED=N uv run pytest <test id>`. A failure from the nightly hunt, the stability job or the registry
(an occurrence shows "seed N") replays the same way. `--mifal-seeds A-B` runs each selected test once per seed of the range
in one process (the copies are named `t[mifalseed7]`; a copy draws what `MIFAL_TEST_SEED=7` draws). In the stability job,
plain run N uses `MIFAL_TEST_SEED=N`, so its runs do not all draw the same numbers.

### A fix of a flaky test is proven, or it says "Fix not proven" (#1519)

A ticket with the `mifal:flaky-fix` marker gets a check after Run tests (`runtime/fix_proof.py`, limit 10 minutes). It holds
when **one** of these is true:

1. a test that the branch adds or changes fails with the source code of the merge base and passes on the branch (a failure
   that only says the old code lacks a name, an import error or a collection error, does not count). Only files that pytest
   collects by their names (`test_*.py`, `*_test.py`) give test ids, never `conftest.py` or a helper, and a function with a
   `fixture` decorator is no test. The files run one at a time with `--continue-on-collection-errors`, so one file that
   cannot be imported on the old code does not hide the proof in another. A run that reports no test case at all is "the
   tests could not run", never "all passed"; or
2. the flaky test fails on the merge base with a seed (or a chaos seed), fails again with the same one, and passes three
   times with it on the branch. It tries the seeds the registry knows first, then batches of 25 seeds, with chaos rounds.

No proof: the Coder gets one round, with what was tried. Still none: the run goes on, and the pull request, the run page
and the registry say **"Fix not proven"**. That also holds when the check cannot run at all (the test is not a pytest test,
the repo has no test command, the install of the merge base failed): the reason is shown and there is no Coder round.

A fix that is not proven does not make the test `fixed`. The registry row gets the state **`unproven`** (the "Fix not
proven" tab of the panel) until the test was quiet for 14 days, then it is `fixed`. One new failure of an `unproven` test
opens a new fix ticket that links the older attempt (a failure under load only adds an occurrence). A failure that happened
on a commit without the fix changes nothing. A fix ticket that merges without any check (by hand) is `unproven` too.

### Nightly flake hunt

`.github/workflows/flake-hunt.yml` runs on a schedule (02:17 UTC) and by hand (`workflow_dispatch`), never for a pull
request, so it cannot fail one. The whole suite runs with `--reruns 0`: plain, and in random order (`-p randomly`,
`pytest-randomly`; the seed is printed in the log: rerun with `-p randomly --randomly-seed=N`). A run started by hand adds a
pass with `-p chaos --chaos-delay 0.3`. It left the schedule on 22 Dec 2026: it took an hour a night, and the main
causes of the flakes are fixed at the root ("What made the tests flaky").
The normal runs keep random order off (`addopts = -p no:randomly`). Artifacts: `flake-hunt-plain`, `flake-hunt-chaos`,
`flake-hunt-random` (the JUnit reports) and `flake-hunt-rerun-text-<mode>` (empty with no retries).

**New tests at night (#1519).** The job `new-tests` runs only the server tests that were added in the last 7 days
(`scripts/new_tests_hunt.py`: a test function or method that the version of its file at the last first-parent commit older
than 7 days does not have), each up to 300 times with another `MIFAL_TEST_SEED` each time (`--mifal-seeds`, all new tests
together in batches), without retries, in at most 30 minutes. When the time does not suffice, only finished batches count,
so every new test gets the same number of runs; the report (`flake-hunt-new`, JSON) and the job summary say how many. A
failure goes to the registry as `source: "nightly"` with its seed: `MIFAL_TEST_SEED=<seed> uv run pytest <test id>`
replays it. The exit code is always 0.

mifal reads each finished run (`flake_hunt.py`, from the merge loop, at most every 30 minutes): every test that failed in a
pass becomes an occurrence with `source: "nightly"` and its failure text (`[chaos] ...`), and counts towards the fix ticket
like a retry in a PR. The hunt's jobs never count for main's health (`base_health.py` ignores runs started by `schedule` or `workflow_dispatch`). A test that is red on every pass is more likely a broken test than a flake; it is also red on `main`.

### Stability of changed tests on a PR

The `stability` job of `ci.yml` (pull requests only, `continue-on-error`, not in the `test` gate) runs every added or
changed `server/tests/test_*.py` 5 times with `--reruns 0` and once with the chaos delay and a seed (`-p chaos --chaos-delay 0.3
--chaos-seed N`), in parallel (`-n auto`, `scripts/stability.py`), and uploads `stability-report`. It has 12 minutes: a PR that
changes many test files gets the rounds that fit. `perf` and `quarantine` tests are left out of every round, the chaos round too (as in the `test` job: `-m "not quarantine and not perf"`):
the chaos delay would only fail a speed test. A file with only such tests is not a failure.

A test that failed in the chaos round and in no plain round runs once more with the same seed. Only when it fails again does it
count (`failures`); one that does not is listed as `unconfirmed` and is not a finding. The report holds the `seed` (replay it with the
flags above) and `complete`: false when the budget stopped a planned round, the confirming one included.

mifal's merge never waits for it: running, failed or timed out, it is not a counted check (`merge_manager.OPTIONAL_CHECKS`, like
`quarantine`). When a test failed in any run, mifal posts one comment per PR head (`<!-- mifal:stability:... -->`, like the
test-time warning) and the run's Merge section shows "Not stable: ...". The merge is not blocked.

**Before the merge (#1373).** The run's GitHub CI step does read the job. When the required checks are green and the repo has a
`stability` job, the step waits for it at most 5 more minutes, then reads the report. A job that is late, failed without a report,
was cut short (`complete` is false) or has a report that can't be read changes nothing. Each test in `failures` is sorted by its own
code (the test function with its decorators, against the merge base): a test this PR **added or changed** fails the step, and the
Coder gets the test, the rounds it failed in, the failure text and the seed, as for a CI failure (no CI retry is used); an **older
test in a changed file** goes to the flaky registry (source `stability`) and the step goes on. At most two Coder rounds per run for
this (`RunRecord.stability_rounds`): after that the run goes on with the warning and the test is recorded as flaky too.
When the job has been quiet for a week, make it required: `docs/ci.md`, "Making the stability job required".

### A short number or word in a dump that holds random ids and times

`assert "83" not in json.dumps(pm)` failed about 13% of the time (1.6% after the CI retry): the dump also holds a random hex
id and timestamps with microseconds, and any of them can contain "83". The stability job found it twice
(`test_tip_postmortem.py::test_a_number_the_model_states_is_not_a_result`). Assert on the texts the page shows (`answer_1`,
the patterns' and rules' `text`), not on a whole JSON dump or page. A test that needs the chance to be zero sets the id and
the time itself, to values that hold the digits. A long unique marker (`SECRET`, a token, a path) is fine in a dump.

The same goes for the environment: don't search the whole `os.environ` (or a copy of it) for a short number such as a port, because the runner puts random ids in it (`PYTEST_XDIST_TESTRUNUID`, `GITHUB_RUN_ID`); clear what the test inherits and set what it needs (#1371).

### No leaks between tests, and a timeout

- An autouse fixture and a teardown hook (`flakeguard.py`) fail a test that leaves an `asyncio` task, or a thread named
  `mifal-*` / `run-*`, running, with its name. The check runs after the test's own fixtures are torn down; a thread that is
  stopping gets 2 s. `@pytest.mark.leaks_ok` opts a test out.
- `pytest-timeout`: a test that runs over 120 s fails with the stack of every thread (the `signal` method; `thread` would
  kill the xdist worker). `@pytest.mark.timeout(N)` raises the limit of the rare test that needs more. Before, a hung test ended the whole check
  ("Timed out after 600s", "Check printed no valid JSON result").
- Close a stream or response you open (`contextlib.closing`) instead of leaving it to the garbage collector, and read thread stacks
  with `thread_frames.other_threads()`, never `sys._current_frames()` (its dict holds the caller's frame: a cycle that keeps locals alive).
- `ResourceWarning` for an unclosed SQLite connection is not an error yet: the unclosed connections that remain are listed in
  the ticket (#384) and `filterwarnings = error::ResourceWarning` goes in once they are fixed.

### Rules for new tests

No `time.sleep` to wait for something, no assertion on elapsed seconds outside `perf`/`timing`, no hand-written run under a
live runtime (use `run_to_idle`), no whole engine (name the loops), `timing.StillClock` for anything timed and never a real
clock times a factor, no task or thread left running. They are in `CLAUDE.md`, in the
Coder's rules and in the reviewer's brief (`seeds/agents`).
### Browser tests: header, tickets and retries (#1455)

Three habits behind the night of 25 Dec 2026 (17 red browser tests):

- **Wait for the final header.** A page draws a header while it loads and mounts it again when the repo list and the toggles
  are in; a menu opened in between closes. `headerReady(page)` (`web/e2e/helpers.ts`) waits for the runtime pill, which only the
  final header shows. After opening a menu, wait for it to be visible before `count()`: `count()` does not wait.
- **One ticket per test and per try.** Playwright retries a failed test; a retry that meets the first try's run or PR gets a
  409 (`run_active`, `replaces_pr`) that hides the first error. `dashboard`, `design-studio` and `review-card` use `ownIssue(base, testInfo)`
  (base + 1000 x the retry number), adds the ticket itself when it is not seeded, and the fake agent's script in `global-setup.ts`
  carries the retried number. The other specs that start a run still reuse their number on a retry; give them the same when one shows up red. Read the *first* error of a failed test, not the last.
- **Claim a ticket before you look for it on a board.** A ticket with no board shows only on Triage (#522). A spec that reads a
  card on a board claims it first with `ensureInBacklog` (`web/e2e/helpers.ts`), and picks a ticket that no other spec uses.
  Do not take "the first card" of a column: take the card you claimed.
- **Drop route handlers that call `route.fetch()`.** A page that polls can still be inside the handler when the test ends
  (`route.fetch: Test ended`). Such a spec adds `page.unrouteAll({ behavior: 'ignoreErrors' })` in `afterEach`.
- **A bar above every page goes inside `AppBanners`** (`web/src/components/app-banners.tsx`). It publishes the sum of the bars as
  `--banner-h`; pages that fill the window subtract it. A bar outside it makes them too tall and the page scrolls.
- **`count()` in a loop needs a visible first item.** `count()` does not wait: `await expect(list.first()).toBeVisible()` before the loop.
- **A test id the empty state repeats needs `.first()`.** `skills-import` is in the header and again in the empty state.

## What a flake costs (#383)

- **PR head.** When the CI tests failed after their in-job retry and every failing test is known flaky or outside the PR's
  selected tests, the merge stage reruns the failed jobs once (a pass records a `rerun` flake). The Coder gets only the
  failing tests that map to the PR and are not known flaky.
- **Base commit.** Before a failing base result is cached, only its failing ids run once more on the base. Ids that pass are
  recorded as flakes (`source: base`); ids that fail twice are base failures. A base result whose JUnit report names failing
  tests is never an environment problem.
- **A really red base.** The ids that failed twice are stored for that commit. Every run on it passes its Tests step as
  `preexisting` for exactly those ids: no Coder, no Repair, no question. One ticket "main is red: ..." goes to the top of
  Ready and one `base_red` item shows in the inbox, however many runs hit it.
- **Fix tickets.** Flakes in two runs within 7 days (one run counts once), from any source (CI, a local check, a repair step, a base run), open the fix ticket.
- **Overloaded runs.** A check that retries more than 10 tests, or fails with `ENOSPC` or a timeout, records one warning
  and no flake per test. The registry was cleaned once: only rows with 2 or more occurrences on 2 or more days stayed.
- **Restack.** The targeted tests after a restack run once more when they fail; a second failure shows on the card.

## CI log parsing and repo-wide scan tests (#825)

- **Job logs.** Every line of a GitHub Actions job log starts with an ISO timestamp. `junit.strip_log` drops the ANSI codes and
  that timestamp before `parse_log` and `excerpt` match, so a vitest `FAIL` or pytest `FAILED` line is found when the JUnit
  report is missing. In that case the excerpt is the `##[error]` lines and the `Failed Tests` block (`junit.log_tail`), never empty.
- **Scan tests.** A JS test that walks a source tree (`readdirSync`, `import.meta.glob`, ...), such as
  `web/src/lib/no-info-title.test.ts`, is found by content (`targeted_tests.is_scan_test`). The targeted Tests step always runs
  it when a non-test file under the `src` root it scans changed, outside the `MAX_AFTER_REBASE` cap.
