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
| Sync tests | Exact call counts differ | The background sync loop races `sync_now()` | Convention, no open case: start the runtime, call `run_to_idle()`, assert loosely |
| Playwright specs | Load-dependent failures | Specs share one backend and run in parallel | Not changed (could not be run here); rerun the single spec first |
| `RunExecutor._finish` losing `error.step` | Suspected by an older note | Not reproduced; `test_cancel_mid_step` asserts `error.step` and passed every run | No product change |

No test is skipped or retried automatically.
