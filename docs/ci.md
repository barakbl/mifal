# CI and branch protection

`.github/workflows/ci.yml` runs on every pull request into `main`, on every push to `main`, nightly (02:17 UTC) and manually.

A run on `main` is never cancelled by a newer push (each push has its own concurrency group); runs for a pull request
are cancelled when a newer commit arrives. **Cost: every merge now costs one more CI run**, the one on the merge
commit. mifal reads that result to pause merging while `main` is red (`docs/merge-stage.md`, "Red main").

| Job | Runs | Locally |
|---|---|---|
| `lint` | web lint and typecheck, Python lint | `cd web && npm run lint && npm run typecheck`; `cd server && uv run ruff check src tests ../scripts` |
| `changes` | which of `server/` and `web/` a pull request touches (`git diff` against the base). A change to `ci.yml` or `scripts/` counts as both; anything but a pull request runs everything | |
| `server (1)`..`server (6)` | a sixth of the server test time each, whole files ("Balanced shards" below; `pytest --shard I/N`, `-n auto`, one in-job retry, `-m "not quarantine and not perf"`); artifact `server-junit-shard-I-a<attempt>` (the attempt is in the name so a rerun of the failed jobs keeps the failing report) Shard 1 also checks that every test is in exactly one shard (`scripts/check_shards.py`) and runs the quarantined tests as a non-blocking step (artifact `quarantine-junit`) and the `perf` tests as another (artifact `perf-junit`). Skipped when no `server/**` file changed; then the quarantine step is skipped too and no `quarantine-junit` is uploaded | `cd server && env -u MIFAL_BIND_HOST uv run pytest -q -n auto --shard 2/6` (omit `--shard` for everything) |
| `web (1)`, `web (2)` | vitest, half of the test files each (`--shard=I/2`). Skipped when no `web/**` file changed | `cd web && npm test` |
| `stability` | pull requests only: each added or changed `server/tests/test_*.py` runs 5 times with `--reruns 0` and once with `-p chaos --chaos-delay 0.3`, in parallel (`-n auto`, `scripts/stability.py`), leaving out `perf` and `quarantine` tests in every round; artifact `stability-report`. `continue-on-error`, not in `test`'s `needs`, and mifal's merge does not wait for it (`merge_manager.OPTIONAL_CHECKS`), so it never blocks. The chaos round runs with a seed, and a failure only there runs again with the same seed before it counts; the report holds the seed. mifal comments once per head when a test fails; the run's GitHub CI step waits for it up to 5 minutes once the required checks are green, and sends a failing test the PR added or changed back to the Coder (at most twice per run; `docs/flaky-tests.md`, "Stability of changed tests on a PR") | `cd server && python3 ../scripts/stability.py --runner "uv run pytest -n auto" --base origin/main --runs 5` |
| `phone-audit-run (chromium)`, `phone-audit-run (webkit 1)`, `(webkit 2)`, `(webkit 3)`, `phone-audit` | web pull requests only (`web/**` changed), **for the pages the change touches** (#1508: `changes` runs `phone_audit_choice.py`; all pages for a shared file or a change to the audit itself, none for tests, API types and fixtures, then the parts are skipped and `phone-audit` and `test` are green; the job summary says which pages and why; a push to main has no audit; the nightly run checks all pages): the Playwright projects `phone-audit` (Chromium: 360, 390, 768 px) and `phone-audit-webkit` (WebKit: the iPhone Duo sizes 466, 951, 669 px) run as four parallel jobs (WebKit in three parts, one iPhone size each (`PHONE_AUDIT_SIZES`), each within 15 minutes, limit 20; #1481) and visit every router page in light and dark; `phone-audit` gathers all the reports and fails with `page size theme rule` for a new violation, and also when a part failed, left no report, was cancelled or timed out. Artifacts `phone-audit-chromium` and `phone-audit-webkit-1`..`-3` (screenshots, `report.json`, `contact-sheet.html`) and the merged `phone-audit-report`; one PR comment links them. **Required since #1376:** `phone-audit` is in `test`'s `needs`, so a failed audit fails `test`; a PR without web changes skips it and `test` accepts a skipped job. It is no longer in `merge_manager.OPTIONAL_CHECKS`: mifal's merge waits for it. Each part has its own port and folder (`PHONE_AUDIT_PORT`, `PHONE_AUDIT_ROOT`), so a self-hosted runner never collides with a local e2e run on 8790 | `cd web && npx playwright test --project=phone-audit --project=phone-audit-webkit` |
| `test` | the aggregate, always runs: merges the shard reports into the one artifact `server-junit` (`scripts/merge_junit.py`; retried cases are kept, and of an older attempt of a shard only its failed cases) and fails when any job it needs failed or was cancelled. A job skipped by a path filter passes | |

**Balanced shards.** A pull request waits for the slowest shard, so the test **files** are dealt out by the time they take
in CI (`server/tests/shard.py`): the longest first, each to the shard with the least so far. The times are in
`server/tests/shard_times.json`, the mean of a few green runs on `main`; a file that is not in it yet counts as an average
one. Old numbers only make the shards uneven, they never drop a test (shard 1 checks that every test is in exactly one).
When the slowest shard takes 1.5 times as long as the fastest, write them again with `scripts/shard_times.py` (its
docstring has the commands). Splitting by a hash of the name, as before 22 Dec 2026, gave shards of 250 to 409 s.
Six shards and not eight: a pull request that also changes `web/` then runs at most 10 long jobs at once, so two of them
fit under the 20 jobs that GitHub's free plan runs at a time.

`test` is the one
required check for the tests; `server (N)`, `web (N)` and `changes` are not required. "Re-run failed jobs" reruns
only the failed shards and `test`; the other shards' reports stay from the earlier attempt, so the merged report stays
complete.

Server tests retry once inside CI (`--reruns 1`); the repo's `mifal-test.sh` runs `pytest -n auto --reruns 1 --reruns-delay 1 --rerun-except Timeout`, so mifal's Tests step retries once too. mifal reads the JUnit
report and records every retried test as a flake (`docs/flaky-tests.md`). Web tests have no retries.

Python is linted with ruff (pyflakes rules `F` only, config in `server/pyproject.toml`; test files ignore F401/F811 because pytest fixtures are imported and used as parameters). Python has no type checker. e2e (Playwright) is not part of the required checks; the one exception is the `phone-audit` job, which `test` needs (`docs/phone-audit.md`). The rest of the browser suite runs at night (next section).

## Browser tests at night

The browser suite (`web/e2e`, about 640 tests, 22 minutes with 3 workers) runs **only here**, never on a pull request:
nobody ran it for weeks and 12 desktop tests broke unseen (#1391).

| What | Where | When |
|---|---|---|
| Server and web unit tests, lint | `ci.yml`: `server (N)`, `web (N)`, `lint`; `test` is the required one | every pull request |
| The phone audit (`phone-audit` project) | `ci.yml`: `phone-audit-run`, `phone-audit` | pull requests that change `web/`, only the pages touched (#1508); all pages at night, where a red audit opens the issue "Phone audit failed last night" (`phone-audit-night-issue`, never pauses merging); **required**: `test` needs `phone-audit` |
| The rest of the browser suite: projects `desktop-chromium` and `mobile` | `e2e-night.yml` | every night at 04:17 UTC, and by hand |
| The browser tests **near the change** | the ticket's own run (Coder, reviewers): single files such as `npx playwright test --project=desktop-chromium e2e/overview.spec.ts` | while a ticket is built |

**A ticket never runs the whole browser suite.** It runs the specs near its change, one file at a time; the night job runs
the rest. A ticket that breaks a distant spec shows up the next morning in the night issue, not in the pull request.

`e2e-night.yml` has a `schedule` and a `workflow_dispatch` trigger and **no `pull_request`**; none of its jobs is a
required check (`server/tests/test_e2e_night_workflow.py` reads the file for this). Start it by hand with
`gh workflow run e2e-night.yml -R barakbl/mifal` (it can only be started once the file is on `main`).

- **The parts.** Six jobs `e2e (<project> N/M)`: `desktop-chromium` in four, `mobile` in two (`--shard`), two workers each,
  one retry, and a Playwright limit of 14 minutes inside the job's 20, so a part that hangs still writes its report.
  Every part has its own ports and temp folder (`MIFAL_PORT_BASE`, `MIFAL_TEST_TMP`), so a run on the Mac never meets a
  mifal run on 8790/8791. With `CI_RUNS_ON` set the parts run one after another on the one runner, about an hour; a
  pull request's CI waits behind them. Change the matrix when a part takes more than 15 minutes.
- **The artifacts.** Per part, always: `e2e-night-json-<project>-<N>` (the JSON report) and `e2e-night-report-<project>-<N>`
  (the HTML report, and `test-results/` with the screenshots, traces and videos of the failures).
- **The issue.** The job `e2e-night-issue` runs `scripts/e2e_night.py` after the parts. There is **one** issue, found by
  the marker `<!-- e2e-night -->` among the open issues of `github-actions[bot]`. A red night opens it with the failing tests
  (at most 50) and the link to the run; the next red night replaces its body and comments only when the list changed
  (new, fixed); a green night comments and closes it. A test that passed on its retry is listed apart and is not red.
  A night that **broke** (a part wrote no report, ran no test, or reported an error such as the global timeout) is never
  green: it opens or updates the issue, names the broken parts, keeps the earlier list as "last known" and never closes it.
  Only a run on `main` writes the issue; a manual run on a branch prints what it would do (`--dry-run`).
- **Without the marker `mifal:`.** mifal keeps issues with a `<!-- mifal:… -->` marker out of Triage; this one has to be seen.

## CI is part of the run

A run waits for its CI before it is Done (issue #393). The workflow's **GitHub CI** node pushes the branch, opens the PR
as a draft, and waits for the required checks on that commit; a red run goes back to the Coder with the failing tests,
and counts as a fix round (see `workflows.md`, "The GitHub CI node"). Done then marks the draft ready without a second push. A GitHub error on that call (a GraphQL `errors` answer or a 5xx)
is tried again, three tries over about 20 s, and the PR is read back to confirm it is no longer a draft. If every try fails
the run still succeeds with a warning; the merge manager then marks the draft of a succeeded run ready itself, and the card's
`Draft` gate has a **Mark ready** button (`docs/merge-stage.md`).
Only repos with CI on pull requests get the node; the merge stage still has its own CI recovery for a red CI after its
rebase (`merge-stage.md`).


## Where the jobs run

The repo is private, so GitHub-hosted minutes are metered: 2,000 Linux minutes a month on the free plan, then
$0.006/min. Each run of this sharded workflow bills about 25 minutes (every job rounds up to a whole minute and repeats
its install), and 1 December 2026 alone used 2,148. So the jobs run on **self-hosted runners on the owner's Mac**,
which cost nothing.

- **Choosing.** Every job has `runs-on: ${{ fromJSON(vars.CI_RUNS_ON || '"ubuntu-latest"') }}`. The repo variable
  `CI_RUNS_ON` is `["self-hosted","mifal-mac"]`. To go back to GitHub's machines, delete it:
  `gh variable delete CI_RUNS_ON -R barakbl/mifal`. To come back: `gh variable set CI_RUNS_ON -R barakbl/mifal --body '["self-hosted","mifal-mac"]'`.
- **The runner.** One runner, `mac-mifal-1` (label `mifal-mac`), in `~/actions-runner/mifal-1`, a launchd agent
  (`actions.runner.barakbl-mifal.mac-mifal-1`) that starts at login, at normal priority (`ProcessType` `Standard`).
  Logs are in `~/Library/Logs/actions.runner.barakbl-mifal.mac-mifal-1/`; manage it with `./svc.sh status|stop|start`
  in its folder. A second runner (`mac-mifal-2`) is registered but stopped: two runners at interactive priority next to
  mifal's own runs saturated the 10-core Mac on 3 December 2026 (up to 18 test workers, checks 10-52 minutes instead of
  about 3, and the install pushed the disk under macOS's low-disk line, which pinned `fseventsd`).
- **Isolation.** The runner's `.env` sets `HOME=~/actions-runner/home` (so the uv and npm caches stay out of the
  owner's home), a fixed `PATH`, and `PYTEST_XDIST_AUTO_NUM_WORKERS=4` / `VITEST_MAX_WORKERS=4`, so a job never reads
  or writes the owner's real home (`~/.mifal`, `~/.claude`, `~/.gitconfig`). The server job writes its git identity to
  `$RUNNER_TEMP/gitconfig` (`GIT_CONFIG_GLOBAL`), never to a global config.
- **When the Mac is off,** jobs wait in the queue (up to 24 hours) and start when a runner comes back. For a long
  absence, delete `CI_RUNS_ON` first.
- **Adding a runner:** extract the runner release into `~/actions-runner/mifal-3`, run `config.sh --unattended --url
  https://github.com/barakbl/mifal --token <registration token> --name mac-mifal-3 --labels mifal-mac`, copy `.env`
  from `mifal-1`, then `./svc.sh install && ./svc.sh start`.

The required `test` check never passes without the tests having run: there is no switch that skips the test jobs (the
repo variable that did this was removed in #383). A path filter is different: when nothing in `server/` or `web/`
changed, there is nothing to test.

## The Lab's box tests (#1390)

The tests of the Lab's Docker box (`server/tests/test_lab_box_docker.py`) need a real container, so they have a job of
their own, `lab-box`:

- **Where.** Fixed to GitHub's `ubuntu-latest`, never `CI_RUNS_ON`: Docker runs there, and the self-hosted runner on the
  owner's Mac may have none (the tests would only be skipped).
- **When.** For a pull request that touches `server/src/mifal/lab_*`, `runtime/agent_*`, `runtime/ports.py`, the box tests or
  `ci.yml`, and in the nightly and manual runs. Not on a push (it pulls an image of about 400 MB). The `changes` job gives it
  the output `box`.
- **What.** It pulls the image pinned by digest (`lab_box.IMAGE`), then runs the file with `MIFAL_REQUIRE_DOCKER=1`: a missing
  Docker or a missing image **fails** the job instead of skipping it. Last, it checks that no container with the label
  `mifal.lab` is left. Its report is the artifact `server-junit-shard-box`, which `test` merges with the shards'.
- **The required check.** `test` needs `lab-box`; a skipped job (the path filter said no) passes the gate, a failed one does not.
- **Elsewhere.** In the six shards the same file is collected too, and its tests are skipped with the reason (no Docker, or the
  image is not pulled, with the `docker pull` command) where Docker is missing.

## Protecting main

Branch protection is GitHub repo state, so it is applied by a script:

```
scripts/protect-main.sh --dry-run   # print the rule
scripts/protect-main.sh             # apply it (needs repo admin)
```

The rule blocks direct pushes and force pushes, forbids deleting `main`, and
requires the `lint` and `test` checks to pass before merge.

Assumptions: no approving review is required (single maintainer), and admins
may bypass (`enforce_admins: false`). Edit the JSON in the script to change that.

Required check names must match the job names. GitHub only offers a check for
selection after it has run once, so run the script after the first CI run.
Branch protection may be unavailable on private repos on a free plan.

## Test time (server)

mifal watches how long the server tests take, because nothing else does: the suite got 3.3 times slower in a week
without anyone deciding it. The source is the JUnit file CI already uploads (`server-junit`, the same artifact the
merge stage reads for flakes); it has the time of every test, so the numbers do not depend on how CI splits the tests
into shards.

- **Recording** (`test_time.py`, `base_health.py`). The merge manager already reads the checks of the base branch's head
  on every tick. Once that run has finished (green or red), mifal downloads `server-junit` and stores the time of each
  test file (the sum of its tests; a retried test counts its last attempt) in the repo database, per commit, **once per
  commit**. Rows are kept for 90 days. The time of each single test is kept for the newest commit only. A repo with no
  `server-junit` artifact, or an unreadable one, stores nothing and nothing fails.
- **The Test time panel** on the repo's Logs page (see `flaky-tests.md`): the suite's total over time, the ten slowest
  test files, the ten that grew most against the commit a week earlier, and the **Run tests** check's last real duration
  next to its timeout (amber when the timeout is 10 times the duration or more, so a timeout that is far too large is
  visible). With no CI data the panel shows an empty state. `GET /api/repos/<repo>/test-time` serves it.
- **A warning on a PR** (merge stage). When the stage reads the PR's `server-junit` it compares it with the newest
  recorded base commit. The PR is flagged when it **adds more than the budget** to the suite's total, or when **one new
  test takes more than 5 s**. The budget is the board merge rule `test_time_budget_s` (default 20 s, 1 to 3600; the
  merge rules form: Test time a PR may add). Added time is the sum, over the files in the PR's report, of the PR's time
  minus the base's (a new file adds all of its time); a file missing from the PR's report, such as a skipped shard, never
  subtracts. A new test is one the base's per-test times do not list. A PR that touches only `web/` has no server report
  and gets no warning.
- **What the warning does.** One comment on the PR per head, starting with `<!-- mifal:test-time:<head7> -->`, naming
  the slow tests, the added seconds and the budget; and the line "Adds 34 s of tests" in the Merge section of the run
  page and on the board card. **The merge is never blocked**, and a failed comment or an unreadable report changes
  nothing. A PR under both limits gets neither.

## Check time (#1486)

The merge pass that reads the checks of the base branch's head also stores how long each finished job took (`started_at` to
`completed_at` of the check run), once per commit, under the settings key `check_times`: the newest 400 commits of the last 30
days, with the commit time and the seconds of every job. Jobs that took under 10 seconds did not run and are not stored. No
extra GitHub call, and a failure to store never pauses or fails the merge pass. The board manager compares the median of the
newest 3 commits with the median of the commits 10 to 18 days old (at least 3) and raises `slow_check` when a job takes at
least 50 % and 5 minutes longer (docs/manager.md, "Causes, tickets and the watch"). There is no backfill: the comparison starts
about 10 days after the first record.

## Test speed (server)

The server suite is slow because of process creation and per-test set-up, not a few slow tests. These switches cut it
without changing what a test checks:

- **C YAML loader.** Product code reads and writes YAML through `mifal/yamlio.py` (`load`, `dump`), which uses
  libyaml's `CSafeLoader` / `CSafeDumper` when PyYAML has them and the Python ones otherwise. Same types, same key
  order and style on dump. A parse error is a `yaml.YAMLError` either way; only the mark lines in its text differ.
- **No disk syncs in tests** (`server/tests/conftest.py`): `os.fsync` is a no-op and SQLite connections run
  `PRAGMA synchronous=OFF`. Product code is unchanged.
- **A template git repo per worker** (`server/tests/repo_template.py`). `engine_stubs.make_repo` and
  `cli_helpers.make_git_repo` build the repo and its bare origin once per xdist worker, then copy the directories and
  rewrite the two remote URLs, instead of running 7-10 `git` commands for every test. If the target already exists they
  take the old path. Every test still gets its own copy under its own `tmp_path`, next to its own home, Claude dir and
  vault. Nothing hands the template to a test, and `pytest_sessionfinish` fails the session if its hash changed.
- **No git sample hooks** (`server/tests/conftest.py`). `GIT_TEMPLATE_DIR` points at an empty folder for the whole
  session, so every `git init` / `git clone` (in a test, a helper or the product code under test; children inherit it)
  writes no `hooks/*.sample`. The repo templates also pass `--template=`. A test that runs `git` with a hand-built
  environment (`env={...}`) drops the variable, so it passes `GIT_TEMPLATE_DIR` itself (`test_risk_diff`,
  `test_followup_triage`). `scripts/test_speed.py` reports any sample hooks left; `find <basetemp> -name '*.sample'`
  names the culprit.
- **Temp folders don't pile up.** `tmp_path_retention_policy = "failed"` with a count of 1: a green run leaves no pytest
  base temp folder, a failure keeps its files. The per-worker `mifal-test-template-*`, `-home-`, `-claude-`, `-brain-`
  and `-gittpl-` folders are removed when the session ends (and by an `atexit` hook when a worker dies). A template
  whose hash changed is kept for debugging.
- **RAM disk, opt-in (macOS).** `scripts/ramdisk.sh create [size_mb]` mounts `/Volumes/mifal-ram` (default 4 GB; `destroy`
  ejects it). `export MIFAL_TEST_TMP=/Volumes/mifal-ram` makes `TMPDIR` (and so every `tmp_path` and scratch folder) land
  there. Unset, nothing changes (CI, Linux); a path that is not a folder stops the run.
- **Waiting by event, not by sleeping.** `Runtime.run_until_idle` wakes when a run finishes (`_run_finished`) and polls
  every 50 ms only for the conditions that have no signal; the `wait_for` test helpers poll every 5 to 20 ms. CI retries
  use `--reruns-delay 0`. `test_shards_are_disjoint...` runs its four collections side by side, and
  `test_followers_start_at_the_timeout` uses a 1.5 s leader delay instead of 6 s.
- **Not done yet:** fake clocks for the remaining real waits (`time.sleep` in `test_prod_verify_run`,
  `test_phase5_runtime`), a prepared repo per module for `test_stacked_runs` / `test_env_problem_ticket` (13 `git`
  processes per test come from product code).
- **Measured (ticket 385).** `scripts/test_speed.py -- --reruns 0` on a busy Mac (other mifal runs active, load 8 to 10, so
  not the idle figure): 1,505 s wall, 46,862 `git` processes (13.5 per test), 3,464 passed. The baseline of the issue
  (idle Mac, 4 Dec) was 581 s wall, so the two are not comparable and the cut itself is not shown; an idle re-run is
  still needed. The 5-minute target is not shown to be met. Gap by file (slowest calls in that run): `test_stacked_runs`
  (12 to 27 s per test, 31 tests, 300 s alone), `test_env_problem_ticket` (14 to 18 s), `test_umbrellas`,
  `test_local_tests`, `test_brain_acceptance`, `test_phase6_acceptance`, `test_engine_slots`. Most of it is `git` started
  by product code.
- **Speed is measured, not asserted (#382).** The required run has no assertion on elapsed seconds, apart from tests of
  child-process timeouts (`test_runner_checks`, `@pytest.mark.timing`). A test that says "this is fast" is one of two
  things: an order of events (a slow sync pass is held on a `threading.Event` and the mutation must answer before the
  test releases it) or a bound on SQL statements (`before_cursor_execute`), or, when only seconds will do, a
  `@pytest.mark.perf` test. The required commands run `-m "not quarantine and not perf"`; shard 1 runs `-m perf` in a
  step that never fails the job and uploads `perf-junit`. Lower bounds are never scaled.
- **Scaled waits.** `MIFAL_TEST_TIME_FACTOR` (default 1) multiplies the deadline of `engine_stubs.wait_for`,
  `wait_for_sync`, `Harness.run_to_idle` and `wait_for_stages` (`server/tests/timing.py`, `limit(seconds)`; `capped` for a
  limit that must stay under a child's lifetime). A timeout names the runs still active. mifal's check scripts (the
  Tests step, merge-stage tests, base baselines) get the factor from the load average per CPU (1 when idle, at most 6;
  `check_slots.time_factor_env`), unless the repo's env or mifal's environment sets it.
- **Workers per check.** `check_slots.worker_env` caps `PYTEST_XDIST_AUTO_NUM_WORKERS` (and `VITEST_MAX_WORKERS`, `PLAYWRIGHT_WORKERS`, docs/port-blocks.md) at `performance cores //
  max_concurrent_checks` (at least 2; performance cores from `sysctl hw.perflevel0.physicalcpu` on a Mac, else the CPU
  count), so every check running at once together use about the performance cores. The Tests step, the baseline and the
  merge stage take the same cap, and `result.json` records it as `workers`.
- **Measuring.** `python3 scripts/test_speed.py [--json out.json]` runs the whole suite with `-n auto` and prints wall
  time, `git` processes started (a counting shim first on `PATH`; other processes are not counted), files created,
  `hooks/*.sample` files and the 20 slowest tests.

- **Brain tests** seed their notes with one commit and rebuild the index once (`_merge` in `test_brain_agents.py`),
  instead of going through `approve`, which spends two `git` processes per note.

## Test map

mifal picks the tests a change needs by following imports (`runtime/targeted_tests.py`), and nearly every test imports
the whole app, so it selects about 96% of the server tests. The test map follows what each test **runs** instead. It is
built on `main`. The "Run tests" step and the merge stage's Tests step select with it (#255, below).

**Format.** `test-map.json`:

```json
{"version": 1, "commit": "<sha>", "generated_at": "2026-12-01T03:00:00Z",
 "tests": {"server/tests/test_x.py": ["server/src/mifal/a.py", "server/src/mifal/b.py"]}}
```

Every `server/tests/test_*.py` is a key (an empty list when no mapped line ran). A list holds the `server/src/mifal`
files in which at least one line ran during a test of that file: setup, call or teardown. Lines that run at import do
not count, so a file that tests only import is in no list. Fixtures run inside each test's setup, so `app.py` and
`hub.py` are in most lists; the replay shows what that costs. Paths are repo-relative, as `git diff --name-only` prints
them, and the lists are sorted.

**How CI builds it.** The nightly run (`TEST_MAP_EVENT: schedule`; a run on `main` is plain, so it has the timing of the PR run that gated it: coverage made the same test 1.5x slower) runs the six server shards with
`--cov --cov-context=test` (`COVERAGE_CORE=ctrace`, `core = "ctrace"` in `server/pyproject.toml`: the default `sysmon`
core of Python 3.14 records a line for too few of the tests that run it). This is the same run, not a second one. Each
shard uploads `coverage-shard-N`; the `test` job merges them, runs `scripts/test_map.py` and uploads the artifact
`test-map`. Those steps are `continue-on-error`, so they cannot fail the required check. Pull request and push runs are plain.
`tests/conftest.py` imports every `mifal` module before the first test when coverage is on, so a module that a fixture
imports lazily is not counted for whichever test happens to come first in a process.

**Selecting with it (#255).** Behind the toggle `mifal-255-test-map-selection` (off: today's behaviour, nothing is
fetched). mifal downloads the newest `test-map` artifact of the base branch (the newest successful run of the branch that has
one) into `.mifal/context/testmap/<commit>.json`, keeps the last five files, and asks GitHub at most once every five
minutes per repo. A failed download keeps the stored maps. A repo with no `test-map` artifact behaves exactly as
before.

For the changed files the selection is: the test files whose list holds a changed source file, the changed and new test
files, and the test files that failed in the previous attempt of the same run. A changed source file that no list holds
falls back to the import rule (`targeted_tests`); files outside `server/` (web, docs, scripts) select no Python test. The
data is per file, so the step says test files: "Ran 212 of 2,005 test files, selected by the map of abc1234; CI runs the
full suite".

**The map never runs everything locally** (#386): it is only used when CI runs the full suite before a merge, so what it
cannot place is left to CI.

- A changed file that affects every test is not a reason to run everything here. A helper module under `tests/` that is
  not a test adds the test files that import it. A config, lockfile, seed or CI file (`conftest.py`, `pyproject.toml`,
  lockfiles, `package.json` and the web configuration, `**/seeds/**`, `.github/`; the map's part of the list is the repo
  setting `test_map_global_files` in `config.yaml` under `runtime:`, globs, a name without `/` matching at any depth,
  empty = the defaults `conftest.py`, `pyproject.toml`, `uv.lock`, `*.lock`, `package-lock.json`, `**/seeds/**`,
  `.github/**`) runs nothing extra; when nothing else changed the step is skipped with "`<file>` changed: not run here;
  CI runs the full suite".
- A map that is not an ancestor of the run's base, more than 50 commits behind it or more than 3 days older than it, and
  a changed source file in no test's list, hand over to the import rule (`local_tests`, below); when it finds no test,
  nothing runs here.
- A selection of more than 60% of the test files (a change to core code that nearly every test runs through) hands over to
  the import rule as well, capped like any selection; CI runs the full suite.

With no map at all the step behaves as it did before (the repo setting `local_tests` decides). The map is never used
when the board's merge rules neither require checks nor wait for them: nothing would run the rest. The check script gets
the selection through `MIFAL_SELECTED_TESTS` and, as the narrowed command, `MIFAL_TEST_CMD` (docs/phase2.md §7), so a
script that reads only `MIFAL_TEST_CMD` (the explorer's `mifal-test.sh`) runs the selection too. The full suite stays in the PR's CI run, which the merge
stage waits for.

**Build it locally** (a few test files, not the suite):

```sh
cd server
COVERAGE_CORE=ctrace COVERAGE_FILE=.coverage.local env -u MIFAL_BIND_HOST \
  uv run pytest -q --cov --cov-context=test --cov-report= tests/test_billing.py tests/test_junit.py
.venv/bin/python ../scripts/test_map.py --data .coverage.local --tests-dir tests --out /tmp/test-map.json
.venv/bin/python ../scripts/test_map.py --compare /tmp/test-map.json other-map.json   # exit 1 when they differ
```

`.coverage*` and `.cov-*` are git-ignored. Several data files (one per shard) go after one `--data`.

**Measure it after the merge.** Download the map and the JUnit report of the same run, list the last 40 merged PRs and
print the table (share of test files and of test time, map next to import selection, with medians):

```sh
RUN=$(gh run list --branch main --workflow ci.yml --event schedule --status success --limit 1 --json databaseId -q '.[0].databaseId')
gh run download "$RUN" -n test-map -D /tmp/tm && gh run download "$RUN" -n server-junit -D /tmp/tm
gh pr list --state merged --limit 40 --json number,title,files > /tmp/tm/prs.json
python3 scripts/test_map_replay.py --map /tmp/tm/test-map.json --junit /tmp/tm/junit.xml --prs /tmp/tm/prs.json
```

Without `--junit` every test file weighs the same, and the output says so. **A median above 40% of test time calls for a
finer map** (source lines per test instead of files). Building it is not part of #254.

**Cost of the coverage run.** Coverage with the C tracer slows the server shards; the amount is not measured yet. After
the first pushes to `main`, compare the duration of the `server (1..4)` jobs of the push runs before and after the
merge of this change (Actions → CI → a push run). The map is built on the nightly schedule (#379), so the push run stays plain.
- **Status of the 5-minute target and of fewer processes.** Not reached and not measured on a quiet machine yet. One
  full run on a loaded Mac took about 17 minutes (about 44k `git` processes, 13.4 per test). The per-test `git` calls
  come mostly from product code the tests exercise, not from the helpers (which already copy the template); cutting
  them (plumbing instead of porcelain, fewer calls in `test_stacked_runs`, `test_env_problem_ticket`) is deferred. Run
  `scripts/test_speed.py` on `main` and on a branch on an idle machine, with and without `MIFAL_TEST_TMP`, to compare.

## Tests after a rebase (`merge_tests`)

The merge stage runs up to 40 targeted test files on the Mac after each rebase (`merge_tests: local`, the default for a
repo without CI; a repo with CI that the merge waits for defaults to `ci`, see docs/merge-stage.md step 2). With
`merge_tests: ci` the repo setting (Repo settings → Merge, "Tests after a rebase") makes GitHub CI the full gate: the
stage skips the local Tests and Fix after rebase steps, pushes the rebased head and waits for the required checks on it.
Red CI after such a rebase is rerun once (flakes) and then goes back to the Coder with the failing tests and the base
commits that came in (docs/merge-stage.md, "Red CI"). Use it when CI runs the whole suite on every push.

## Tests only in CI: `tests_in` (#838)

With `tests_in: ci` (the default for a repo with a `pull_request` workflow) the run skips the local Tests node (guard tests only) but
waits for CI (#854): the GitHub CI node pushes, opens the draft PR and waits, in parallel with the reviewers; a red CI goes to
the Coder inside the run. Only a green, approved PR joins the merge line. The merge turn merges at once when the PR is up to
date (CI is green on this head) and otherwise rebases, pushes and waits for the CI on the new head. `tests_in: local` keeps the old flow. Details: docs/workflows.md, docs/merge-stage.md.

**Design tickets (#1059).** A design ticket's Run tests still takes the planned screenshot specs with `tests_in: ci`: they
run against the e2e harness's fake data and need Node, Playwright and Chromium, not the repo's test suite. A failing spec
does not fail Run tests. A screenshot requirement that ends without a shot blocks the merge; see docs/workflows.md,
"A screenshot requirement without a shot".

### Guard tests before the PR (#849)

With `tests_in: ci` the Run tests step is not empty (it is the only local test gate; CI follows in the same run): it runs the repo-wide guard tests, the test files that walk a source
tree for a rule (`runtime/targeted_tests.is_scan_test`: `rglob`, `os.walk`, `readdirSync`, `import.meta.glob`) or are marked
`mifal: guard`, python and web,
after lint and typecheck and before the reviewers. They read files and start no server (a file that uses `TestClient`,
`subprocess` and the like is left out; at most 40 files), so a clean run takes seconds. The list is cached per base commit; the
scan tests the branch adds or changes join it. A failure is a normal check failure and goes to the Coder, like lint, with no
base comparison or flake rerun. The step summary says which files ran and how long it took. With no guard test the step still
reads "Tests run in CI". The merge turn collects every failing job of CI in one Coder round: docs/merge-stage.md.

**Mark a file as a guard (#1330).** The text search misses tests that read their files another way (`pkgutil`, a helper
that lists the seed files). Such a test says it is a guard with a comment line near its top (the first 30 lines):
`# mifal: guard` in Python, `// mifal: guard` in TypeScript. A marked test file is always in the set, whatever the text
search says (a `subprocess` word or a missing `__file__` do not leave it out), in every repo. When the set is cut at 40
files the marked ones are kept first. A file that gets the comment on the branch joins the set, and one that loses it
leaves unless the text search still finds it. Mark a test only when it checks a rule over the source, starts no server
and takes a few seconds at most: the mark is your promise, and the Tests step waits for it.

## Same head, nothing changed (#520)

The GitHub CI step remembers the heads it judged red in this run (`ci_red_heads`). When the Coder changes nothing and
the step starts again on the same head, it re-runs the failed jobs (`ci_reruns[head]`, limit `merge_ci.RERUN_LIMIT`)
instead of re-reading the old failure. A test that fails and then passes on that re-run goes to the flaky store like any
other flake. If the head is still red once the re-runs are used, the run stops with "CI failed on <sha> and the Coder
found nothing to change twice: re-run CI or look at it", without running lint, tests or reviews on the unchanged tree.
A new commit is a new head and gets a new CI run as before.

## Skills on skills-hub.ai

`.github/workflows/hub-skills.yml` checks and publishes the built-in skills that are also on skills-hub.ai; see
docs/skills.md, "Built-ins on skills-hub.ai".

## Nightly flake hunt and making the stability job required

`.github/workflows/flake-hunt.yml` (schedule and `workflow_dispatch` only) runs the suite without retries, plain and in random order (by hand also with the chaos delay);
see `docs/flaky-tests.md`. Server tests also upload `server-rerun-text-shard-N` (merged by `test` into `server-rerun-text`): the failure
text of the retried attempts.

The job `new-tests` of the same workflow runs the server tests added in the last 7 days up to 300 times each, with another
`MIFAL_TEST_SEED` each time, in at most 30 minutes (`scripts/new_tests_hunt.py`; the report is `flake-hunt-new`). Every
server test draws the same random numbers in every run: `MIFAL_TEST_SEED=N uv run pytest <test>` replays a failure (a failed
test prints its seed). A pull request that fixes a flaky test (`mifal:flaky-fix`) must prove the fix after Run tests, or the
pull request, the run page and the registry say **"Fix not proven"**: the test is then `unproven` for 14 quiet days instead
of `fixed`. See `docs/flaky-tests.md`, "Seeds" and "A fix of a flaky test is proven".

**Making `stability` required.** It starts non-required. After a week in which it reported nothing for a test that was
actually stable (read the PR comments `mifal:stability`), add it to the `needs` of the `test` job in `ci.yml` and remove
its `continue-on-error`; nothing else changes, because `test` is the required check (mifal still ignores the
`stability` check itself, `merge_manager.OPTIONAL_CHECKS`, and waits for `test`). Keep its `if`: a skipped job passes
the gate.

## When GitHub does not answer

One timeout, dropped connection or 5xx while the `ci` step waits is not a failure. The poll counts as "no answer", logs an
`info` event ("GitHub did not answer: retrying"), shows "GitHub did not answer (n of 5): retrying" in the step summary and
tries again with a backoff. The step fails after 5 such errors in a row, or when the wait deadline passes. A rate limit
waits for its reset. 401/403, 404 and 422 fail at once with GitHub's text. Opening the PR is tried up to 3 times; after a
timeout the PR is looked up by branch first, so a PR that GitHub did create is never opened twice. The branch upload is
tried up to 3 times when it fails on the network (timeout, "Could not resolve host", connection reset, 5xx); a rejected
upload (non-fast-forward, stale lease, denied) fails at once.

A run that still fails with `github_error` keeps its PR and branch: a resume continues at the CI step on the same PR
and head (`tests/test_ci_node.py`).

## Conflicts, no checks, carried commits (#471)

GitHub starts no `pull_request` workflow for a PR it cannot merge, so a conflicting PR never gets a check.

- **Conflicts.** On every poll the CI step reads the PR's `mergeable` / `mergeStateStatus`. `CONFLICTING` / `DIRTY` with no
  check on the head stops the wait: the step fails back to the Coder with the files from `git merge-tree` ("PR #N conflicts
  with main in: ..."). With no Coder after the step the run fails with `git_error`, never `github_error`. `mergeable: null`
  (GitHub is still computing) is waited out like any other poll.
- **No checks.** When the head still has no checks `ci_no_checks_min` minutes after the push (board merge rules, default
  10), the step summary and a `warning` event say "No CI started on <sha> after N min" with the usual reasons (conflicts, a
  draft, workflows that filter the paths). The wait goes on to its limit.
- **Carried commits.** A run that was stacked and continues on the base branch (the stack was dropped, see #466) can still
  carry its blocker's commits. Before the PR opens, when the blocker has merged (its branch is gone or its PR merged),
  the CI step drops them wherever they sit in the branch (#929): a commit named for another ticket, or one whose change
  is already on the base (same patch-id, or it reverses cleanly on the base). When they are the leading commits and the
  branch has no merge commit, it runs `git rebase --onto origin/<base> <last carried commit>`, as the Stacker's bottom-up
  move does. Otherwise the branch is rebuilt as the merge stage does (docs/merge-stage.md): `origin/<base>` is merged in
  (skipped when it is already an ancestor) and the tree becomes one commit on the base. The carried commits are never
  left in the history. The old head is kept at `refs/mifal/replaced/<ticket>-<sha>`. A conflict, in the rebase or in the
  merge, goes to the Coder, who may resolve it by merging `origin/<base>`; the next CI step then squashes the branch.
- **Stray backup files (#681).** Before the PR opens, a changed file ending `-e` (macOS `sed -i -e`), `.orig` or `.rej`
  with its real file beside it goes back to the Coder (no CI retry used) with a hint to use `sed -i ''`. The same files
  twice in a row fail the run.

### Stacked runs and conflicts (#579)

- **No wait while stacked (#922).** A run still stacked on an open blocker pushes and opens its PR against the blocker's
  branch, then passes the CI step at once ("Stacked on #N: CI is not run while stacked; it runs after the PR moves onto the base branch"). The repo's
  workflows run for PRs to the base branch, so no check would ever start. CI runs in the merge turn: when the Stacker retargets the PR onto the base branch (after the rebase push, which ran while the PR still targeted the blocker's branch), the GitHub adapter closes and reopens the PR. A base change alone fires only `edited`, which starts no `pull_request` workflow; `reopened` does. Merging still waits for green checks.
- **Restack before CI.** A run stacked on a ticket whose PR was squash-merged is moved onto the base branch before its next
  CI step pushes: `git rebase --onto origin/<base> <parent head>`. Only its own commits remain, the stack is dropped, and
  the PR opens on (or is retargeted to) the base branch. No conflict is needed to trigger it.
- **A conflict is not a CI failure.** A conflict found by the CI step goes to the Coder on the `fail` edge but does not
  count toward that edge's retry limit (`max_retries`), so conflicts cannot use up the CI retries.
- **No loop.** When the same set of files conflicts a second time on the same branch head (the Coder's round committed
  nothing), the run stops with `git_error` ("... again after the Coder's round in <files>: resolve it by hand, then
  resume") instead of going round again. A round that commits changes the head and starts that count again, but the run
  stops at the third conflict of any kind, since conflicts use no retry. The count is `conflict_rounds` on the run record,
  keyed by `<head sha>:<sorted file list>`. A run resumed after the stop keeps the count.

## The run's CI step: browser failures, early start (#1481)

- **Browser failures are failed tests.** A failed phone audit or Playwright test is read from the job log (`junit.parse_browser`): the phone audit's
  `route | size | theme | rule: message` lines, `STALE` and `RULES TEST FAILED` lines, and Playwright's `[project] › file:line › title` failures
  (a test that passed on its retry is not one). They go through the same path as a pytest failure: no re-run for "no test failed", the step's summary
  names them, and the Coder's brief has a `## CI failures` section with the test, the message, the head it failed on and the command that runs just that test on this machine.
  The ids of a log are untrusted: a command is built only when the route, size, file and project match a strict set of characters.
- **Nothing readable.** A failed job whose log names no test is still re-run once per head (it may be a runner problem). The summary and the event say "No failing test could be read
  from the log of <jobs>" with the last lines of the log. The same failure on a **second version** of the PR (same failing tests; with none, the same failed jobs and `##[error]` lines with the
  digits masked) is never called flaky or a runner problem: no re-run, the Coder gets it with "The same failure as on <head>".
- **The wait runs out.** The summary says which checks failed before (now or before a re-run), which are still running, and that the failed jobs were re-run once and why. The failures are kept on the run.
- **Start fixing early.** When every reviewer of the round has finished and one finding blocks (and was not accepted), the CI step ends as `skipped` with outcome `pass` and `ci_early`
  ("Not waited for: the reviews already ask for changes"), so the join fires and the Coder starts at once, with the failures CI already has (`ci_open` on the run). Nothing is cancelled and nothing re-run;
  the old CI run is cancelled when the new version is pushed, as before. A failure that appears later is read once before the next push. Open failures stay on the run until CI passes on a newer version, or a newer red verdict replaces them.
  Only should-fix and nice-to-have findings: the step waits for CI as before. If the join then passes anyway (the findings check did not confirm the blocking ones), CI is queued again
  and waited for before the PR is marked done; `merge_manager.ci_passed_on` never counts an early step as a passed CI.

## A failure main has too (#1507)

A failure of a PR that main has too is not the ticket's, so it does not send the ticket back to the Coder. On 26 Dec 2026 two bars of the dashboard overlapped on main, and #1497 went to the Coder twice for it.

- **What is kept.** For each base branch mifal keeps the failures of the last 5 commits whose CI finished (`main_failures`), in the form `ci_failures.signature()` gives, with the ones a re-run erased (`had`). A failure can show only sometimes, so the newest commit alone is not enough. A push to main runs no phone audit, so the browser findings of the nightly and manual runs count too (nothing else of them: the Flake hunt is red on purpose), and the newest commit with such a run is kept even when it is older than 5 commits. A browser finding is judged by the newest commit that ran the audit, so a newer push-only commit does not clear it: the wait ends at a newer audit that is green, or after 2 hours. A stored commit is read again on each look (a nightly audit can finish after main moved on).
- **Same failure.** The same test id, one by one (the same page and rule at another size is another failure). With no test named, the whole signature; if the PR fails with more than main's part (a second failed job), that part is the ticket's own and the Coder gets it.
- **Main is red with it:** the step says "main has the same failure at 7aec988: /dashboard, overlap. Waiting for main" and starts no Coder round. When main moves it is merged into the branch once its CI is done and it does not still show all of the failure (at most 3 times per run, never while a reviewer works; the third merge is kept for the end of the wait, so a fix that lands after many pushes of main is still brought in before the failure goes to the Coder) and the checks run again; a conflict goes to the Coder. The wait ends after **2 hours per run**, then the step goes on as before.
- **Main is green now but had it** in those 5 commits: the failed jobs run once (the `rerun_flaky` setting). Red again goes to the Coder with one line: "Main had it too at 7aec988".
- **Mixed:** the Coder gets only the failures main did not have; the others are listed as "Main has these too, not from this ticket".
- **A ticket that repairs main** is not stuck: a failure whose test (id, file or name) or page (as a whole path) is named in the ticket's title or body works as before. An unexplained failed job counts as the ticket's own.
- A blocking review ends the wait like it ends the wait for CI. How main itself is watched and re-run is in `merge-stage.md`.
