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
