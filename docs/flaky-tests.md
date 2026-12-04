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
| E2E | `cd web && npx playwright test` | 3 |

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
| Sync tests | Exact call counts differ | The background sync loop races `sync_now()` | Convention, no open case: start the runtime, call `run_to_idle()`, assert loosely |
| Playwright specs | Load-dependent failures | Specs share one backend and run in parallel | Not changed (could not be run here); rerun the single spec first |
| `RunExecutor._finish` losing `error.step` | Suspected by an older note | Not reproduced; `test_cancel_mid_step` asserts `error.step` and passed every run | No product change |

No test is skipped by the local suite. CI retries server tests once and mifal records every retry: see "Flaky tests in CI" below.

## Flaky tests in CI

A red GitHub check on a task's PR used to need a person. Five layers now deal with a flaky test, in this order. A flaky
test is one that **failed and then passed on the same commit**. A test that fails on two different commits is not a
flake: it may be a real breakage.

1. **Retry once inside the CI job.** Each `server (N)` shard runs `pytest -n auto --reruns 1 --reruns-delay 0 -m "not quarantine"
   --junitxml=junit.xml` and uploads `junit.xml` as `server-junit-shard-N-a<attempt>`; the `test` job merges the shard reports into the artifact `server-junit` (`.github/workflows/ci.yml`). Server tests
   only: web tests (vitest) do not retry. Local runs and mifal's Tests step do not retry either, so flakes still show up
   there. A retry is never hidden: pytest-rerunfailures writes one `<testcase>` per attempt, so a test that appears twice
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

### The base comparison in a run's Tests step

This is separate from the layers above. When a run's Tests step fails, mifal runs the same check on the base commit.
With the toggle `mifal-242-base-compare-tests` on and failing test ids on both sides (a JUnit file, else the log), the
step compares test by test: it fails only for tests that pass on the base, and passes (`preexisting`) when all of its
failures also fail there (`docs/repo-knowledge.md` §6). A base run that was cut short (timeout, crash) gives no base ids.
A test that already fails on the base can hide a new failure in the same test: that is accepted. A flaky test is not
recognised by this comparison; it counts as a base failure only if it happened to fail on the base run.

### The registry

The `flaky_tests` table of the repo DB (`flaky.py`): test id, first and last seen, count, state, the quarantine time, the
fix ticket, and the last 10 occurrences (PR, head, CI run URL, date, how it was seen: `retry`, `rerun` or
`quarantine-job` in CI; `check` or `repair` on the laptop, with the run `<ticket>/<seq>` and the step). States: `active`, `quarantined`, `fixed`. `GET /api/repos/<repo>/flaky-tests` serves it, and the
**Flaky tests** panel on the repo's Logs page lists it: test, state, count, last seen, days in quarantine, fix ticket.
The panel also shows **Seen in** for each test: CI, Local check or Repair. The panel is hidden while the registry is empty.

The **Test time** panel sits right below it on the Logs page (`ci.md`, "Test time (server)"): how long the server tests
take in CI on the base branch (the total over time, the slowest files, the files that grew most in 7 days, and the Run
tests check's duration next to its timeout). Unlike the flaky panel it is always shown, with an empty state until CI has
reported test times.

- A new flaky test gets a raw brain note for the librarian, so agents learn that a red run of that test may not be the
  PR's fault.
- A test that flakes again after its fix merged starts over (state `active`, count 0).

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

Local occurrences count towards the fix ticket (2 within 7 days), which opens at the next CI flake of that test. They
never count towards the quarantine, which keeps needing two CI runs that failed both attempts.

### Fix tickets

When a test flakes **2 or more times within 7 days** and has no open fix ticket, mifal opens "Fix flaky test `<id>`": the
occurrences, a log excerpt when there is one, the CI links and this document. It goes to **Ready with low priority**: it
runs only when no other Ready task waits and never ahead of a person's tickets (`IssueRow.low_priority`; the scheduler
and the board sort low-priority tasks last). Later flakes add a comment to the open ticket instead of opening another.
When the ticket's PR merges the test's state becomes `fixed`.

### Quarantine

A test that **failed both of its in-job attempts 2 or more times within 7 days, while passing on a rerun of the same
commit** (a race that fails often) is quarantined: the registry state becomes `quarantined`, and mifal opens a small PR
(`mifal/quarantine-<test>`) that adds `@pytest.mark.quarantine` to the test. That PR is separate from the fix ticket's
branch, because the fix ticket may be running and its worktree is not touched; the PR waits for a person to merge it.

- The required `test` check (it aggregates the `server (N)` shards) runs `-m "not quarantine"`. Shard 1 also runs
  `-m quarantine` as a step with `continue-on-error: true`; it never blocks, and its report (`quarantine-junit`) feeds
  the registry.
- The merge stage's targeted tests deselect quarantined tests and report them as "quarantined, not blocking".
- **Deadline.** Every quarantined test has an open fix ticket. After **7 days** the board shows a warning banner ("N tests
  quarantined for over 7 days") and the fix ticket moves to the top of Ready (a tick of the merge loop).
- **Release.** The fix ticket's PR removes the marker. A quarantined test that passes **20 quarantine runs in a row** (one
  per PR head) is reported as "ready to leave quarantine" in a comment on its fix ticket.

### Limits and the off switch

Per PR head: one whole-job rerun and one automatic feedback run to the Coder. The board's merge rules have a switch,
**Fix red CI automatically** (`auto_ci_recovery`, on by default), that turns both off; recording flakes stays on.
