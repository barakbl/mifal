# CI and branch protection

`.github/workflows/ci.yml` runs on every pull request into `main`, on every push to `main`, and manually.

A run on `main` is never cancelled by a newer push (each push has its own concurrency group); runs for a pull request
are cancelled when a newer commit arrives. **Cost: every merge now costs one more CI run**, the one on the merge
commit. mifal reads that result to pause merging while `main` is red (`docs/merge-stage.md`, "Red main").

| Job | Runs | Locally |
|---|---|---|
| `lint` | web lint and typecheck | `cd web && npm run lint && npm run typecheck` |
| `changes` | which of `server/` and `web/` a pull request touches (`git diff` against the base). A change to `ci.yml` or `scripts/` counts as both; anything but a pull request runs everything | |
| `server (1)`..`server (4)` | one fourth of the server test files each (`pytest --shard I/N`, `-n auto`, one in-job retry, `-m "not quarantine"`); artifact `server-junit-shard-I`. Shard 1 also checks that every test is in exactly one shard (`scripts/check_shards.py`) and runs the quarantined tests as a non-blocking step (artifact `quarantine-junit`). Skipped when no `server/**` file changed; then the quarantine step is skipped too and no `quarantine-junit` is uploaded | `cd server && env -u MIFAL_BIND_HOST uv run pytest -q -n auto --shard 2/4` (omit `--shard` for everything) |
| `web (1)`, `web (2)` | vitest, half of the test files each (`--shard=I/2`). Skipped when no `web/**` file changed | `cd web && npm test` |
| `test` | the aggregate, always runs: merges the shard reports into the one artifact `server-junit` (`scripts/merge_junit.py`; retried cases are kept) and fails when any job it needs failed or was cancelled. A job skipped by a path filter passes | |

Shards split the test **files** by a stable hash of the file name (`server/tests/shard.py`), so no durations file has
to be kept up to date. If shards get unbalanced, switch to recorded durations (pytest-split). `test` is the one
required check for the tests; `server (N)`, `web (N)` and `changes` are not required. "Re-run failed jobs" reruns
only the failed shards and `test`; the other shards' reports stay from the earlier attempt, so the merged report stays
complete.

Server tests retry once inside CI (`--reruns 1`); local runs and mifal's Tests step do not. mifal reads the JUnit
report and records every retried test as a flake (`docs/flaky-tests.md`). Web tests have no retries.

Python has no linter configured, and e2e (Playwright) is not part of CI.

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
- **Skipping the test jobs.** The repo variable `CI_SKIP_TESTS=1` skips `server (N)` and `web (N)`; `changes`, `lint`
  and `test` still run, and `test` passes as for a path filter, so mifal's merge gates and branch protection keep
  working. It is set while the full suite runs in mifal instead: the repo setting `local_tests` is `everything`, so every
  run's Tests step runs the whole suite before review, and the merge stage runs the tests near the change after a rebase.
  What is not covered meanwhile: a full run on the exact rebased commit, and a red `main` from CI. Turn it off with
  `gh variable delete CI_SKIP_TESTS -R barakbl/mifal` (and `local_tests` back to `near_change`); local CI (#333) replaces both.

## Local CI: mifal is the CI (#333)

Running the workflow on two runners on the owner's Mac overloaded it (18 test workers on 10 cores, and mifal's own
checks failed on timeouts). With the repo setting **`local_ci`** ("Local CI" on the repo settings page, default off)
mifal runs the full suite itself, **one run at a time**, and posts the result to GitHub as the commit status `test`. No
Actions minutes and no runners are needed. Repos with real CI keep it: the setting is per repo.

- **What runs.** The exact commit, in a clean worktree made with `git worktree add --detach <sha>` under
  `.mifal/runtime/ci/<sha>/` (never the Coder's worktree, so untracked files and stale installs cannot hide a failure).
  First the repo profile's `install` command, then its `test` command, inside a check slot (`max_concurrent_checks`)
  with the same worker caps as any check. The timeout is the larger of `check_timeout_s` and 30 minutes.
- **The retry rule is CI's.** mifal sets `PYTEST_ADDOPTS="--reruns 1 --reruns-delay 1 -m 'not quarantine' --junitxml=…"`,
  so any profile command that runs pytest gets it. The quarantined tests then run once apart, non-blocking
  (`docs/flaky-tests.md`).
- **The status.** `POST /repos/{o}/{r}/statuses/{sha}`, context `test`: `pending` when the run starts (or is queued),
  then `success` or `failure` with a line like "1,834 passed, 2 flaky, 6m12s". A run that cannot start, or that a newer
  head replaced, ends `error`. `target_url` is not set. The merge stage's check wait, `required_checks` (default `test`),
  red `main` and branch protection read it like any other check.
- **Where it runs.**
  - *The merge stage's Tests step* runs the full suite on the commit it is about to push (after its rebase), replacing
    the targeted tests. Once the commit is on GitHub the result is posted. When no rebase was needed it runs on the PR
    head and posts `pending` first; a finished `test` status already on the head is reused.
  - *`main` after a merge:* the merge commit is queued the same way, so red `main` has a status to read.
  - *Commits mifal did not make:* a sync pass finds a head on an open PR (not a `mifal/*` branch) or on `main` with no
    `test` status and queues a run. The queue is one at a time; a newer head of the same PR cancels the older run and
    posts `error` ("Superseded by a newer commit") on the old commit.
- **A crash leaves no `pending` forever.** Each `pending` commit is remembered; on startup mifal runs it again when it
  is still a PR head or the head of `main`, and closes it with `error` otherwise.
- **Flaky tests and test times.** The JUnit report of the run is kept at `.mifal/runtime/ci/<sha>/junit.xml`. Its
  flakes go to the flaky-test registry (source `ci-local`) and quarantine streaks to the quarantine counter, as the CI's
  `server-junit` artifact does. A run on `main` also records the test durations (#256). The test map (#254) needs
  per-test coverage (`--cov`), which a local run does not collect, so it is not fed from local runs.
- **Turning the workflow off** (needed while `local_ci` is on, or both run): remove its `on:` triggers, or unset the
  `CI_RUNS_ON` variable (`gh variable delete CI_RUNS_ON`) and run `gh workflow disable CI`. Then remove the runners in
  `~/actions-runner/mifal-N` (`./svc.sh uninstall`, `config.sh remove`).
- **Switching back to GitHub Actions.** Turn `local_ci` off, then `gh workflow enable CI` (and set `CI_RUNS_ON` again for
  self-hosted runners). Nothing else changes: with the setting off mifal posts no status and queues no run.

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

**How CI builds it.** The run that starts on a push to `main` runs the four server shards with
`--cov --cov-context=test` (`COVERAGE_CORE=ctrace`, `core = "ctrace"` in `server/pyproject.toml`: the default `sysmon`
core of Python 3.14 records a line for too few of the tests that run it). This is the same run, not a second one. Each
shard uploads `coverage-shard-N`; the `test` job merges them, runs `scripts/test_map.py` and uploads the artifact
`test-map`. Those steps are `continue-on-error`, so they cannot fail the required check. Pull request runs are plain.
`tests/conftest.py` imports every `mifal` module before the first test when coverage is on, so a module that a fixture
imports lazily is not counted for whichever test happens to come first in a process.

**Selecting with it (#255).** Behind the toggle `mifal-255-test-map-selection` (off: today's behaviour, nothing is
fetched). mifal downloads the newest `test-map` artifact of the base branch (the newest successful `push` run that has
one) into `.mifal/context/testmap/<commit>.json`, keeps the last five files, and asks GitHub at most once every five
minutes per repo. A failed download keeps the stored maps. A repo with no `test-map` artifact behaves exactly as
before.

For the changed files the selection is: the test files whose list holds a changed source file, the changed and new test
files, and the test files that failed in the previous attempt of the same run. A changed source file that no list holds
falls back to the import rule (`targeted_tests`); files outside `server/` (web, docs, scripts) select no Python test. The
data is per file, so the step says test files: "Ran 212 of 2,005 test files, selected by the map of abc1234; CI runs the
full suite".

**Everything runs instead**, and the step says why ("Ran everything: `conftest.py` changed"), when:

- the map's commit is not an ancestor of the run's base (the newest stored map that is one is used), is more than 50
  commits behind it, or is more than 3 days older than it;
- a changed file affects every test: `conftest.py`, a helper under `tests/` that is not a test, a lockfile,
  `pyproject.toml`, `package.json` and the web configuration, a seed file (`**/seeds/**`), CI configuration (`.github/`).
  The map's part of the list is the repo setting `test_map_global_files` in `config.yaml` under `runtime:` (globs; a
  name without `/` matches at any depth; empty = the defaults `conftest.py`, `pyproject.toml`, `uv.lock`, `*.lock`,
  `package-lock.json`, `**/seeds/**`, `.github/**`);
- a changed source file is in no test's list and the import rule finds no test for it;
- the selection is more than 60% of the test files.

With no map at all the step behaves as it did before (the repo setting `local_tests` decides). The map is never used
when the board's merge rules neither require checks nor wait for them: nothing would run the rest. The check script gets
the selection through `MIFAL_SELECTED_TESTS` (docs/phase2.md §7). The full suite stays in the PR's CI run, which the merge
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
RUN=$(gh run list --branch main --workflow ci.yml --event push --status success --limit 1 --json databaseId -q '.[0].databaseId')
gh run download "$RUN" -n test-map -D /tmp/tm && gh run download "$RUN" -n server-junit -D /tmp/tm
gh pr list --state merged --limit 40 --json number,title,files > /tmp/tm/prs.json
python3 scripts/test_map_replay.py --map /tmp/tm/test-map.json --junit /tmp/tm/junit.xml --prs /tmp/tm/prs.json
```

Without `--junit` every test file weighs the same, and the output says so. **A median above 40% of test time calls for a
finer map** (source lines per test instead of files). Building it is not part of #254.

**Cost of the coverage run.** Coverage with the C tracer slows the server shards; the amount is not measured yet. After
the first pushes to `main`, compare the duration of the `server (1..4)` jobs of the push runs before and after the
merge of this change (Actions → CI → a push run). **When the run is more than 30% slower, build the map on a schedule
and keep the `push` run plain:** set `TEST_MAP_EVENT: schedule` in `.github/workflows/ci.yml` and add
`schedule: [{cron: "0 2 * * *"}]` under `on:` (once a night, on the default branch).
