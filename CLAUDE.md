# Notes for agents working on mifal

## New tests must not be flaky (docs/flaky-tests.md)

- No `time.sleep` to wait for something: wait for the event, or poll with a deadline.
- No assertion on elapsed seconds outside a `perf` / `timing` test.
- Don't check that a short number or word is missing from a whole dump, page or environment (`"83" not in json.dumps(x)`): random IDs and
  times in it can contain it. Check the field or text that matters. `test_test_infra.py` rejects it, and new sleeps (`# flaky-ok: <reason>` for one that must stay).
- No hand-written run under a live runtime: use the harness's `run_to_idle` (`server/tests/engine_stubs.py`).
- The engine stands still in tests: name the loops a test needs (`@pytest.mark.engine("scheduler")`, `Harness.loops`), and
  ask for the rest (`sync_now()`, `tick(live)`). Never start all of them.
- `timing.StillClock` for anything timed; never a real clock times a factor (`monotonic() * 1000`).
- Fixing a flaky test: look for the same failure text in other tests first. On 18-21 Dec 2026, 26 of 37
  flakes came from two habits of the shared fixtures (docs/flaky-tests.md, "What made the tests flaky"), not from the tests
  that failed. Never settle for "passes on a rerun".
- Leave no `asyncio` task or `mifal-*` / `run-*` thread running: the suite fails the test that does, with the name
  (`server/tests/flakeguard.py`; `@pytest.mark.leaks_ok` opts a test out).
- A test that hangs fails after 120 s with its stack (`pytest-timeout`); `@pytest.mark.timeout(N)` for the rare longer one.
- Never start CPU-burning loops (`while :; do :; done`) to create load: `-p chaos --chaos-delay` and `scripts/stability.py`
  are for that. Mifal stops what a step leaves running when the step ends (#487), but the machine burns meanwhile.
- Never wait with `pgrep -f <pattern>` loops: the pattern matches the waiting shell itself and never ends. Run the
  command in the foreground, or in the background and wait for the tool's completion notice.
- Never stop a program by searching for a name (`pkill -f`, `killall node`, `kill $(pgrep ...)`, `kill $(lsof -ti :PORT)`): the
  search reaches every agent and the owner's programs, and one `pkill -f "playwright test"` stopped four other agents (#1490).
  The Bash guard refuses these. Stop your own programs with `mifal agent stop [NAME]` (no name: it lists them), or `kill %1` /
  `kill $!` for a job of your own shell. In a test, never run a real `pkill` or `killall`.

To hunt a race: `cd server && PYTHONPATH="tests${PYTHONPATH:+:$PYTHONPATH}" uv run pytest -p chaos --chaos-delay 0.3 tests/test_x.py`
(random delays before threads, event-loop turns, pool work and database statements; `--chaos-seed N` replays). Add `tests` to `PYTHONPATH`,
never replace it: a mifal agent's shell keeps its test plugin there, and without it pytest stops with "Error importing
plugin mifal_agent_tests". The same file ten times without the retry: `scripts/stability.py`. Random order: `-p randomly`.

## Agent-friendly CLI (docs/cli.md, "Adding a command")

A ticket that adds or changes a command, a concept, a doctor check or an error updates the agent side with it:

- the command declares `@doc(changes, needs, output, example)` and `exit`, has `--json` with `schema`, uses the shared exit codes, and has `--dry-run` if it writes;
- errors use the one-line `error: ... next: ...` form;
- regenerate `public/agents/cli.md` (`scripts/agent-docs.sh`);
- a new concept goes into `public/agents/concepts.md`, a new doctor check into `troubleshooting.md` (anchor = its `id`), a new command Claude would use into `plugins/mifal/skills/run/SKILL.md`.

`test_cli_agent_help.py`, `test_cli_json.py` and `test_site_agents.py` fail on a miss.
