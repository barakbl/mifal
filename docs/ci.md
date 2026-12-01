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
- **The runners.** Two runners, `mac-mifal-1` and `mac-mifal-2` (label `mifal-mac`), in `~/actions-runner/mifal-N`,
  each a launchd agent (`actions.runner.barakbl-mifal.mac-mifal-N`) that starts at login. Logs are in
  `~/Library/Logs/actions.runner.barakbl-mifal.mac-mifal-N/`; manage one with `./svc.sh status|stop|start` in its folder.
- **Isolation.** Each runner's `.env` sets `HOME=~/actions-runner/home` (shared by both, so the uv and npm caches are
  shared), a fixed `PATH` and `PYTEST_XDIST_AUTO_NUM_WORKERS=4`, so a job never reads or writes the owner's real home
  (`~/.mifal`, `~/.claude`, `~/.gitconfig`) and two jobs leave cores for mifal's own runs. The server job writes its
  git identity to `$RUNNER_TEMP/gitconfig` (`GIT_CONFIG_GLOBAL`), never to a global config.
- **When the Mac is off,** jobs wait in the queue (up to 24 hours) and start when a runner comes back. For a long
  absence, delete `CI_RUNS_ON` first.
- **Adding a runner:** extract the runner release into `~/actions-runner/mifal-3`, run `config.sh --unattended --url
  https://github.com/barakbl/mifal --token <registration token> --name mac-mifal-3 --labels mifal-mac`, copy `.env`
  from `mifal-1`, then `./svc.sh install && ./svc.sh start`.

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
