# Phase 6: repo knowledge, verified checks, environment repair

Status: contract. Builds on docs/phase2.md (runtime), docs/workflows.md and docs/research-review.md (phase 5).

> **Phase 7 (docs/brain.md) replaced the Knowledge inbox**: the retro, the repair agent and the explorer write raw
> entries into the brain, the librarian compiles notes, and the Knowledge page reviews the pending diff. The inbox
> store (`KnowledgeStore`) is gone; the migration that moved its items was removed (docs/history.md). With the `mifal-153-brain-evidence` toggle on, the digest also lists dropped learnings,
> waiting candidates and expired candidates (docs/brain.md §3).

**Motivating case: eifo#174, run 1, which failed with `retries_exhausted`.**

- The research, plan and code were fine.
- The "dev new" workflow comes from `dev/standard.yaml`. That template pins the generic `run-tests.sh`, which runs
  bare `python3 -m pytest` outside uv and fails with `No module named 'eifo_core'`. The explorer had already written
  a correct `eifo-test.sh`, but nothing used it.
- The coder said three times that the test step was broken and changed nothing. The loop kept going anyway.
- The coder's 6-minute test run went to the background after Claude Code's 2-minute Bash default. mifal's path
  guard then blocked reading the task output and the Claude Code memory files. The `.mifal` guard also blocked
  `cd` into the agent's own worktree.

**Decisions (grilling, 2026-11-22):**

- Knowledge is layered:
  - a committed CLAUDE.md for public-safe facts, updated only through PRs the user merges;
  - the repo's Claude Code memory folder for private facts.
- Agents propose learnings; they became raw brain entries (docs/brain.md) and the user approves the notes the librarian
  compiles. Team notes (`team: true`) that CLAUDE.md lacks are batched into one PR.
- mifal writes only approved notes into `~/.claude/projects/<key>/memory/`.
  - Each note is tagged `source: mifal`, and the index gets one line per note.
  - mifal never edits or deletes the user's notes.
  - Agents may read the folder but never write to it.
- The explorer runs and verifies install, test, lint, typecheck and build in a throwaway worktree on the base
  branch. It re-verifies automatically when setup files change on the base branch, and there is a manual
  Re-verify button.
- Check nodes choose their check by role (test, lint, typecheck, build), not by file name. Existing workflows are
  rebound as a new version.
- An environment-type check failure, or a coder retry that changes nothing, goes to one auto-repair. The repair
  may rewrite the check script (versioned, diff shown) but never repo code. If it still fails, the run asks the
  user through a User review.
- Secrets come from a per-repo allow-list of names from the main checkout's `.env`. The default is none, and
  values are redacted everywhere.
- Baseline checks run on the base commit and are cached per commit. The coder is told which failures were already
  there.
- When the agent commits its own work in a step, mifal records that commit (the diff is from the agent's own commit, and
  the event says "(the agent's own commit)") instead of making a commit for the step.

Owners: **S1** = runtime core, **S2** = profile, checks, explorer and baseline, **S3** = knowledge, API, settings
and hub, **W1** = Knowledge page and settings UI, **W2** = editor, runs and review UI.

## 1. Repo profile (S2)

`.mifal/context/profile.json` holds a `RepoProfile` (`schemas/repos.py`), which says how this repo runs.

- **Read and write:** `profile.load_profile(project) -> RepoProfile | None` and `profile.save_profile(project, p)`.
  Writes are atomic and redact values of allowed env vars.
- **`status`:**
  - `verified`: install, if any, passed and every detected command passed on the base commit.
  - `partial`: something failed.
  - `failed`: install failed or nothing passed.
  - `unverified`: bootstrapped from existing scripts (§3) and never run.
- **`commands[kind]`** is a `VerifiedCommand`:
  - `command`
  - `status` (`pass` | `fail` | `error` | `skipped` | `unverified`)
  - `exit_code`
  - `duration_ms`
  - `output_tail` (≤ 4 KB)
  - `check_path`: the generated script in `.mifal/checks/`
  - `confidence`
  - `note`
- **`install`** is a `VerifiedCommand` with `kind="install"` and no `check_path`.
- **`env`** is a list of `EnvVarNote`: name, purpose, `required_for`, and `secret`. Agents report names only, never
  values.
- **`setup_files`** lists repo-relative paths and globs that affect setup. It is the union of
  `profile.DEFAULT_SETUP_GLOBS` and the explorer's `setup_files`.
- **`setup_fingerprint`** is sha256 over the sorted `(path, blob sha)` pairs from
  `git ls-tree -r origin/<base> -- <setup_files>` (`Git.ls_tree`). It never needs a checkout.
  - The pure helper is `profile.fingerprint(entries: list[tuple[str, str]]) -> str`.
  - The S1/S3 helper is `profile.setup_fingerprint(git, ref, setup_files) -> str`.
- **`DEFAULT_SETUP_GLOBS`:**
  - lockfiles: `uv.lock`, `poetry.lock`, `requirements*.txt`, `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`,
    `bun.lockb`, `Cargo.lock`, `go.sum`, `Gemfile.lock`;
  - manifests: `pyproject.toml`, `**/pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`;
  - other: `Makefile`, `Dockerfile`, `.github/workflows/*`, `.tool-versions`, `.python-version`, `.nvmrc`.
- **`profile.bash_timeouts(profile, limits) -> tuple[int, int]`** returns `(default_ms, max_ms)`. Agents get them
  as `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS`.
  - `default_ms = clamp(1.5 × the longest command duration + 60 s, 120 s, 1200 s)`, or 300 s without a profile.
  - `max_ms = clamp(agent_timeout_s × 1000, 600 s, 3600 s)`.
- **API (S3):** `GET /api/repos/{repo}/profile` returns a `RepoProfileView`:
  - `profile`
  - `stale`: whether the last computed fingerprint at origin/base differs
  - `checked_at`
  - `verifying`: whether an explore run is active
  - `explore_run`: its `RunRef`

## 2. Explorer: run and verify (S2 + S1)

**Explore modes.** `POST /api/repos/{repo}/explore` takes an optional body `ExploreRequest{mode: "full" | "verify"}`,
defaulting to `full`.

- `full` is today's behaviour plus verification. It writes repo.md, check scripts, tailored agents and a new
  inactive workflow.
- `verify` updates only the profile, the check scripts in place and knowledge items. It creates no workflow and no
  agents.
- `RunRecord.explore_mode` records the mode.

The explore run has three steps, all in `executor._run_explore_step` (S1):

1. **`explore`** (agent, role `explorer`).
   - `cwd` is a throwaway worktree, `.mifal/runtime/explore/worktree`. It is recreated detached at `origin/<base>`
     (`Git.ensure_detached_worktree`) after a fetch.
   - Tools are `Read`, `Grep`, `Glob`, `Bash`, `Monitor`, `ToolSearch`, `TaskOutput` and `TaskStop`, plus the
     usual denials (push, gh, curl, wget, web).
   - It gets the allow-listed env and the §5 Bash timeouts.
   - The brief (`explorer.explorer_brief(project, mode, previous: RepoProfile | None)`, S2) tells it to:
     - actually run install and each command;
     - iterate until each works or is proven broken;
     - keep commands non-interactive from the repo root;
     - never run anything that talks to live services (heed README and CLAUDE.md gotchas);
     - prefer CI's exact commands;
     - report needed env var **names**.
   - `ExplorerOutput` gains:
     - `install: DetectedCommand | None`
     - `env: list[EnvVarNote]`
     - `setup_files: list[str]`
     - `claude_md: str`: a public-safe CLAUDE.md draft; empty when the repo already has a CLAUDE.md
     - `learnings: list[LearningDraft]`: private or extra facts, such as deploy notes and local gotchas
   - `DetectedCommand` gains `note`.
   - The seed `agent-explorer.md` drops "Do not run installs…" and gains the run-and-verify process.
2. **`verify`** (runtime, `node_type: check`, name "Verify").
   - S1 calls `explorer.verify(project, out, worktree, ports, env, step_dir, timeout_s) -> list[VerifiedCommand]`
     (S2).
   - It runs install, then each command through the *exact* check script that materialize will write. The script
     is rendered with `explorer.check_script(kind, command, repo)` into `step_dir/scripts/`.
   - Each command gets `check_timeout_s`. Results go to `step_dir/verify.json`.
   - The results also seed the baseline cache (§7) for `(base_sha, check_path, script_hash)`.
3. **`materialize`.**
   - It calls `explorer.materialize(project, out, engine, step_dir, *, mode, verified, base_branch, base_sha)
     -> ExploreResult`.
   - It writes:
     - profile.json, with the fingerprint;
     - check scripts. In verify mode these overwrite the profile's existing paths, saving the old file as
       `.mifal/checks/.history/<path>.<n>`.
     - repo.md (full mode only);
     - knowledge items (§9): the CLAUDE.md draft as one `claude_md_draft` item, and every learning;
     - in full mode only, tailored agents and the inactive workflow, whose check nodes use `check_kind`.
   - `ExploreResult.workflow_id` becomes optional (None in verify mode). It gains `profile_status` and
     `knowledge_items: list[str]`.
   - The explore worktree is removed at the end, best effort.

**Automatic re-verify (S3 + S1):** `Runtime.maybe_reverify(git_fetched: bool)`.

- If a profile exists and its fingerprint differs from the fingerprint at `origin/<base>`, and no explore run is
  active, it starts `start_explore(mode="verify")`.
- It runs:
  - from S1, at every issue run start, after the base fetch;
  - from S3, in the sync loop at most every 15 minutes, which also fetches.
- With no profile, or a bootstrapped one that was never verified (empty fingerprint), it never auto-runs; only a
  manual Re-verify does. The board and Knowledge page show a "Verify how this repo runs" banner.

**Re-verify with full CI (#404):** when the repo has CI on pull requests and the board's merge waits for it (the
same rule as the Run tests step), a re-verify shows that each command still starts and works. It does not run the
suite.

- The explorer's prompt asks for `test` on a sample (the same command with 2 or 3 test files per part), and for the full
  command in the profile with "verified on a sample; CI runs the full suite" in its `note`. Lint, typecheck and build run
  in full.
- The Verify step narrows `MIFAL_TEST_CMD` to the same kind of sample (`explorer.sample_tests`, the smallest test files per
  part, through `targeted_tests.build_commands`). Its summary says "verified on N test files; CI runs the full suite".
  The profile keeps the full command.
- Every Verify command except lint and typecheck takes a machine-wide check slot, like the Run tests step.
- A restart resumes the run at its interrupted step. The Verify step saves `verify-progress.json` and does not run the
  commands that had finished. The explorer agent is one call and starts again, unless its output was already saved.
- An automatic re-verify is skipped when the only setup files that changed are `.github/workflows/*` or lockfiles. The
  profile takes the new fingerprint and `setup_note` ("Setup changed (CI flags only): no re-verify needed"), which the
  repo page shows until the next verify. A manual Re-verify always runs.

## 3. Checks by role (S2, S1, W2)

- **`CheckNode` gains `check_kind: CheckKind | None`.**
  - When it is set, it wins over `check_id`.
  - Graph validation accepts a check node with either one. A node with neither is the existing "check has no script"
    issue.
- **Resolution:** `profile.resolve_check(project, session, kind) -> ResolvedCheck(check | None, source)`, called
  at step time.
  - `source` is `profile` when it uses `profile.commands[kind].check_path`.
  - It is `generic` when it falls back to the seeded `run-tests.sh` (test) or `lint.sh` (lint).
  - Otherwise it is None.
  - A `check_id` node has source `pinned`.
  - The step records `check_kind`, `check_source` and `check_path`.
- **No script for the kind** (for example no typecheck command): the step ends with status `skipped`, outcome
  `pass` and summary "No typecheck command for this repo", and the run traverses `pass`.
- **Templates:** `check: <path>` still works, and `check_kind: <kind>` is new. `dev/standard.yaml` uses `test` and
  `lint` and gains a `typecheck` node (Tests → Lint → Typecheck → reviews, each failing back to the Coder with 3
  retries). The explorer's tailored graph uses kinds.
- **Generic seeds** (`run-tests.sh`, `lint.sh`) detect the runner:
  - `uv run …` when `uv.lock` exists;
  - `poetry run …` with `poetry.lock`;
  - `pnpm`, `yarn` or `npm` by lockfile;
  - otherwise today's commands.
- **Migration** (`profile.migrate_phase6(project, store, engine) -> list[str]`, S2; the hub calls it at repo start,
  S3). It is idempotent, with the marker `.mifal/.migrations/phase6`.
  1. If `.mifal/checks/run-tests.sh` or `lint.sh` exactly matches a previously shipped seed (by hash, in
     `profile.OLD_SEED_HASHES`), replace it with the new seed.
  2. If there is no profile.json but explorer scripts `<slug>-<kind>.sh` exist, bootstrap an `unverified` profile.
     Each command is parsed from the script's `default_cmd=` line, its `check_path` is set, and the fingerprint is
     empty. It is never stale and never auto-verified (user decision, 2026-11-22); a manual Re-verify fills it in.
  3. For every workflow whose **active** version (or, when inactive, its latest version) has a check node pinned
     to a path whose kind can be inferred:
     - `run-tests.sh` → test, `lint.sh` → lint;
     - `*-test.sh`, `*-lint.sh`, `*-typecheck.sh` and `*-build.sh` → that kind.

     It publishes a new version with `check_kind` set and `check_id` None, with the note "Checks follow the repo
     profile". It activates that version when the old one was active. Running issues finish on their snapshot, and
     drafts are untouched.
  - It returns a human list of what changed, which is logged as an event.

### Every part of the repo (#797)

A repo with several parts or languages gets Lint and Typecheck for **every** part, not only the one the explorer's agent
found a command for. `server/src/mifal/parts.py` finds the parts deterministically (it reads files, never runs a command):
a folder with its own manifest (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`, up to two folders deep) and the
loose `scripts/*.py` / `scripts/*.sh`. For each part and kind (`lint`, `typecheck`, `test`) it picks one command:

| Source | Meaning |
|---|---|
| `repo` | the repo's own: the agent's command for that folder (`cd web && npm run lint`), or a script in the part's manifest |
| `baseline` | a zero-config command inside the generated check script, no change to the repo |
| `none` | not checked (the profile says so) |

Baselines (lint, typecheck): Python `uvx ruff check --select F <part>` (pyflakes rules: undefined names, unused imports,
redefinitions), or `uv run ruff check` when the part configures ruff; JavaScript/TypeScript `npx oxlint` and, for
TypeScript with no typecheck script, `npx tsc --noEmit -p tsconfig.json`; Go `go vet ./...`; Rust `cargo clippy`; Shell
`shellcheck` when it is installed. Python gets a type check only when the part configures mypy or pyright; otherwise the
table says "Python: no type checker". Tests have no baseline: a part with no test command is `none`.

The generated `lint` and `typecheck` scripts (the per-part template, `check_parts.py`) run each part's command in its folder
and report per part (`details.parts`):

- **Changed files decide what runs.** With `MIFAL_CHANGED_FILES`, a part whose files the diff does not touch is skipped;
  without it everything runs. When nothing runs the result is `status: pass` with `details.skipped: true` and the summary
  `skipped: no code changed (docs only)`: a skip is never worded as "clean". Otherwise the summary says what was covered:
  `web: clean · Python (server, scripts): 3 files clean · skipped: ...`.
- **A baseline linter fails only on the diff.** Its findings (`path:line`) in files the diff changed fail the step, naming the
  file and line; findings in other files are counted ("12 findings in files the diff did not change, not counted"). A repo
  command (`source: repo`) and a baseline typecheck are decided by their exit code, as before. Exit code 127 stays an
  `environment` failure; `MIFAL_LINT_CMD` / `MIFAL_TYPECHECK_CMD` still replace everything with one command.
- **Probe mode.** The explorer's verify sets `MIFAL_COVERAGE_PROBE=1`: every part runs, a baseline never fails, and the findings
  already on main are counted into `VerifiedCommand.parts_result`.

A repo with one part that has a command of its own keeps the plain single-command script. The test script is always the
plain one: its JUnit report and test selection depend on it.

The profile keeps the table (`profile.parts`, shown on the Knowledge page and in `repo.md` under "Check coverage") and one
**coverage notice** after exploring ("server/ (Python) has no linter configured: the Lint step uses ruff's pyflakes rules";
parts with no tests): one Inbox item (setup), not one per run. It returns only when its notes change.

**Existing repos, no manual step.** Once per repo (`check-parts` migration at runtime start) and on every re-explore, the
lint and typecheck scripts are regenerated with the per-part coverage. A script's own checksum line tells one the explorer
wrote (replaced; the old copy goes to `.mifal/checks/.history/`) from one a person edited (its text no longer matches). An
edited script is **kept**: the new text is parked in `.mifal/context/check-updates/` and `profile.pending_check_updates`
holds it with its diff: one Inbox item, with "Use the new version" and "Keep mine" on the profile card
(`POST /api/repos/{repo}/checks/updates/{accept,dismiss}?id=<script>`). Once a repo configures ruff (or mypy/pyright) the next
re-explore switches the step to `uv run ruff check`.

**A part that appears later (#1488).** The parts are looked for when the repo is explored, but a repo grows: a Go program in
its own `go/` folder with a `go.mod`, a new `web2/`. mifal compares the parts it finds in a tree with `profile.parts` (files
only: no command, no model) in three places, all through `part_checks.py`:

- **In the ticket that brings the part.** The check steps use the parts of the ticket's own tree (`runtime/part_step.py`):
  mifal's per-part Lint and Typecheck script is written again for those parts into the step's folder, so the first ticket
  with `go/` is checked as Go; a plain script, one a person edited, or none, runs as it did and the parts it does not reach
  get a generated script next to it (a tool that is not installed there is "not checked", never a failed ticket). Go and
  Rust now have a typecheck baseline decided by the exit code: Go `go test -vet=off -run '^$' ./...` (compiles every
  package and its tests, writes no binary), Rust `cargo check --all-targets`.
- **After a delivery and when the base moves** (`runtime/parts_sync.py`, one background task per repo, never while an explore
  run is active). A delivery only adds rows and marks them `pending_branch`; the base branch is the authority for removal and
  keeps a pending row while its branch exists, so a part does not flap. A new or removed part updates the `lint` and
  `typecheck` scripts as the `check-parts` migration does: a generated script is replaced, an edited one is **kept** and the
  new text is offered (the same Inbox item as above); a script with no part left is removed (the old text stays in
  `.history/`) and so do the removed folders in the command string. `profile.parts_sha` is the base commit last compared.
- **In the merge stage.** After a rebase onto a moved base (a clean one too, not only after a conflict fix) the stage runs the
  generated Lint and Typecheck script for the parts of the merged tree that the profile's **commands** do not reach
  (`merge_parts.py`; a part only listed in `profile.parts` is not covered by that). Two branches that are fine alone and declare
  the same name fail the checks after the merge instead of getting in. A part that is red on the base too does not block.
- **A command that names no tool.** `make lint` or `./scripts/check.sh` may or may not reach a part, so mifal cannot tell which
  parts it reaches. A part that is **new in the ticket** (the profile did not know it, or knows it only as brought by this
  ticket's branch; never the root part) is named in the step as `not checked: go/ (Go), 2 files` unless a generated script or a
  passed trial covers it. A part the profile already knew is treated as before. The part is named, not run.
- **Exploring again** keeps a test row mifal proved (`extra`) when the only new row for the part is the part's own manifest
  script (`npm test`) with the same command and no repo-wide command names the part.
- **An edited script.** What a hand-edited per-part script covers is what the table inside it lists, not what the profile
  lists: a part the profile learned later gets its generated script next to the edited one.

**Tests of a new part.** A part with a usual test command (Go `go test ./...`, Rust `cargo test`, a `test` script in
`package.json`) gets it tried once in a throwaway detached worktree (`runtime/part_trial.py`; for JavaScript with a lockfile
and an ignored `node_modules`, a frozen-lockfile install first). Exit 0 with tests run (not only `[no test files]`) marks the
row `extra`: **Run tests** then runs it when files of that part change, next to the repo's own test command, and a passing
step names what it tested: `Tests passed (server/, go/)` (a narrowed run names only the parts of the command it ran). With
`tests_in: ci` the summary keeps `Tests run in CI` and adds the `not checked: ...` text. A trial that fails keeps the row at `none` with a note that starts
with `tried` and the reason (`tried `go test ./...`: exits with 1: ...`), and the coverage notice names the part and the
reason; it is not tried again until the next explore. In the ticket that brings the part, a command that runs tests that
**fail** (`--- FAIL:`, `test result: FAILED`) fails Run tests; any other failure is a note, not a failed ticket.

**Never "docs only" for code.** A check summary says `skipped: no code changed (docs only)` only when every changed file is a
document (`.md .mdx .markdown .rst .adoc .txt` and LICENSE-like names; images and config are not documents). Changed code that
no check of that step looked at is named: `not checked: go/ (Go), 38 files` (with the reason when a trial failed, `: reason`).
It shows on the step, in the PR's `## Checks` table and in the reviewers' brief, which all take the step summary. The one
Inbox item is the coverage notice: when a part has code but no tests or no check at all it has a **Verify repo** button that
starts the exploring in `verify` mode (the action `verify_repo`).

### Local tests: near the change or everything (#302)

The repo setting `local_tests` ("Local tests" on the repo settings page) is `everything` (the default: a test check runs
the whole suite, as before) or `near_change`. GitHub CI runs the full suite before a merge, so with `near_change` the
**Run tests** step runs only what the change can affect, and says so in its summary (also on the run page and in the PR's
`## Checks` table): "Ran 23 test files near the change; CI runs the full suite".

- **Selection** (`targeted_tests.select_near_change`), from `MIFAL_CHANGED_FILES` (committed or not), at most 20 files:
  the test files the change adds or edits, and the test files that failed in the previous attempt of this check in the run
  (always kept), then for each changed source file the tests that import it directly (one level) and the tests with the
  matching name (fills the rest, in name order).
- **The command, not the script:** the executor sets `MIFAL_TEST_CMD` from `targeted_tests.build_commands(<profile test
  command>, tests, quarantined)`. A part of the command with no selected tests does not run (no `web/` change: no `npm
  test`; a `web/`-only change: no pytest). An explicit `MIFAL_TEST_CMD` in the repo env wins. Nothing in `.mifal/checks/`
  changes.
- **Big output:** the seed and generated scripts keep only the last 20,000 bytes of the output and hand it to python3 in a
  file, not as an argument (a few MB made python3 fail with "Argument list too long"). For an old script that still does,
  the runner's message names that cause and the result is `code`, never `environment`.
- **Work tickets of an autonomous umbrella** (#1526, docs/autonomous-umbrella.md) always run the near-change tests, also with
  `local_tests: everything`, without `.github` workflows, with the merge manager off and with `tests_in: ci`: the umbrella's
  gate runs all tests later, so for the planning "CI runs the full suite" is true there. The summary says "all tests run at
  the gate". The order is: the umbrella's `tests` list (`[{paths, run}]` in the locked contract of `umbrella_contract:<n>`; empty
  until then): each entry whose `paths` match a changed file runs its `run` once, in list order, each in its own subshell,
  before the picked tests of the files no entry matched (the test map does not take part then); with the list and nothing
  else left, only the list runs. Then today's picking; then, when the command cannot be narrowed or the changed files are
  unknown, the repo's whole test command. That command follows the list as it is when it is a plain `&&` chain; any other
  command (`pytest; npm test`) gets its own subshell, so a failing listed test fails the step whatever the rest returns. With no
  test command the note says "no other test ran". A file with no test near it runs none. An explicit `MIFAL_TEST_CMD` in the repo env
  still wins, and the baseline keeps the listed commands in front.
- **Shared files with full CI** (#386): when CI runs the full suite before a merge, nothing runs everything locally. A
  changed file that affects every test (`conftest.py`, a non-test file under `tests/`, `test/` or `__tests__/`, a
  lockfile, `pyproject.toml`, `package.json`, `setup.cfg`, `pytest.ini`, `tox.ini`, vite/vitest/jest/tsconfig config,
  anything under `.github/`) is handled like this: a helper module (a non-test `.py` other than `conftest.py`) selects the
  tests that import it, like any source; any other such file runs nothing extra. A change of only such files skips the
  step with "`<file>` changed: not run here; CI runs the full suite", and a selection that is empty although source
  files changed skips it with "No tests were found for the changed files: none run here; CI runs the full suite".
- **Everything runs instead** (the step says "Ran everything: <reason>") when: the repo has no workflow that runs on
  `pull_request`, the merge manager is off, or the board's merge rules neither require checks nor wait for them (then a
  shared file also runs everything: "Ran everything: `conftest.py` changed"); the test command cannot be narrowed
  (unknown runner in any part, no profile command); or the changed files are unknown.
- **Docs only:** a change that only touches docs (`*.md`, `*.mdx`, `*.rst`, `*.txt`, `docs/`) or `web/e2e` runs no
  tests; the step is skipped with "Only docs changed: no tests run; CI runs the full suite".
- **Opt-in tests and exit code 5** (#1498): a Python test file in an `e2e` folder, or whose tests all carry a marker that the
  repo's `addopts` (`-m "not e2e"`) leaves out, is not selected (`targeted_tests.is_opt_in`). A change with only such files
  is skipped with "No test ran: `<file>` is an opt-in test that a normal run leaves out; CI runs the full suite". When the
  narrowed command ends with pytest's exit code 5 (no test ran), the same script runs once more with the profile's whole test
  command as `MIFAL_TEST_CMD` (quarantined and `perf` tests left out; a repo whose script finds no command on its own still
  gets it); the summary starts "No test ran near the change: …". A joined command (`a && b`) stops at the first part that ends
  with 5, so it runs with each pytest part's exit code 5 tolerated (`targeted_tests.tolerate_no_tests`; any other code
  still fails); the summary then also names the part that ran no test, and the step is `skipped` only when every part ran
  none. A custom `MIFAL_TEST_CMD` of the allowed env is wrapped the same way, never replaced. When extra parts ran their tests,
  "No test ran: …" stays and "also ran the tests of …" follows. If that runs no test either, the step
  is `skipped` with "No test ran: …", never "Tests passed". The guard tests of `tests_in: ci` end the same way. The baseline
  of a run that ran no test on the base commit is "unavailable" and not kept; the explorer's sample leaves opt-in files out
  and, when the sample runs no test, runs the full command once.
- **Baseline:** when a narrowed check fails, the comparison with the base commit runs the same narrowed command (its cache
  entry is keyed by the command, so it is never mixed with a full-suite entry). Tests that are new in the change do not
  exist on the base commit, so they are left out of the baseline command; when none of the selected tests exists there,
  the baseline is "unavailable" and the failure keeps the `code` category.
- **The test map goes first** (#255, toggle `mifal-255-test-map-selection`, docs/ci.md "Test map"): when CI covers the
  suite and a usable map exists, the executor selects the Python test files from the map, writes them to
  `MIFAL_SELECTED_TESTS`, sets `MIFAL_TEST_CMD` to the repo's test command narrowed to them (plus the JS tests near
  a web change), and the summary says "selected by the map of abc1234". Docs-only
  changes still skip the step. Without a map, with the toggle off, or when the map selects no Python test (a web-only
  change), the rules above apply unchanged. A map that is too old or cannot be used hands over to these rules.
- **A failure only CI finds** (a test outside the selection depends on the change) goes back to the Coder through CI
  recovery (docs/merge-stage.md), as before.

### Reusing the Coder's tests (#395)

With `local_tests: near_change` and CI running the full suite, the Run tests check does not repeat what the Coder
already ran on the same code. In the Coder's and Repair's sessions mifal adds a small pytest plugin
(`runtime/agent_tests_plugin/mifal_agent_tests.py`, loaded with `-p` through `PYTEST_ADDOPTS`; the repo needs no change).
For every pytest session the agent starts in the worktree it writes `<run dir>/agent-tests/<n>.json`: the **tree hash**
of the worktree at the start and at the end (`git add -A` into a temporary index, then `git write-tree`, so uncommitted
changes count and the real index is untouched), the command, and per test file the passed, failed, skipped, errored and
deselected counts. A session whose tree changed while it ran is `unstable`. The plugin writes nothing outside that folder
and fails open: if it errors, pytest runs as usual and nothing is recorded.

When the check plans its tests it computes the worktree's tree hash now, keeps the sessions whose start and end tree equal
it, and drops from the selection (near the change, capped at 20, or the test map's) every file that passed fully in such
a session: no failure, no error, nothing deselected, not a `-k` / node-id / `-x` run. The rest runs. With nothing left the
step passes without starting a test: `Ran 0 of 12 selected: 12 already passed in the Coder's run on this code (`abc1234`);
CI runs the full suite`. The files and the session numbers are in `step.json` (`reused_tests`) and on the run page. A
failure in an agent session is never reused (and does not fail the check): the check runs that file itself. Not reused:
the baseline, the merge stage's Tests, a repo without full CI, a session on a different tree, a file with a quarantined
test, a rerun after a flake. Turn it off with `reuse_agent_tests: false` in the repo settings (default on; the repo settings page has it as **Reuse the Coder's tests**, inherit / on / off, under Tests). Vitest runs are
not recorded yet (pytest only).

## 4. Worktree setup (S1)

- After `ensure_worktree` at run start and at continue, the executor calls `_ensure_setup()`.
- It runs only when `profile.install` exists and the worktree's marker `.mifal/runtime/<ticket>/setup.json`
  (`{fingerprint, command}`) differs from the current setup fingerprint and command.
- It runs `bash -c <install>` in the worktree with the allow-listed env and `check_timeout_s`.
- Output goes to `runs/<seq>/setup.log` (redacted, capped at 1 MB). S3 serves it raw at
  `GET /api/repos/{repo}/runs/{ticket}/{seq}/setup.log` (`api.getSetupLog`).
- `RunRecord.setup = SetupRecord{status pass|fail, command, exit_code, duration_ms, started_at, log}`, plus a
  `setup.finished` event.
- A failure is an environment problem with target `__setup__` (§6).

## 5. Agent environment matching Claude Code (S1)

- **`AgentRequest.env`** carries:
  - the allow-listed env (§8);
  - `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS` (§1);
  - `CLAUDE_CODE_DISABLE_AUTO_MEMORY` is **not** set.
- **`AgentRequest.read_dirs: list[Path]`** holds read-only roots for `Read`, `Grep` and `Glob`:
  - the repo's Claude Code memory dir (`claude_memory.memory_dir(project.root)`);
  - Claude Code's temp dirs, from `agent_sdk.claude_temp_dirs()`: `tempfile.gettempdir()/claude-<uid>`,
    `/tmp/claude-<uid>`, `/private/tmp/claude-<uid>` and `$CLAUDE_CODE_TMPDIR`, each resolved.
  - Write tools stay confined to `cwd`.
- **`path_denial(tool, input, cwd, read_dirs=())`** allows read-only tools under `read_dirs`.
- **`bash_denial(command, cwd=None, ..., shell_cwd=None)`** (a wrapper over `bash_check`, #717: `..` paths are resolved against the tracked shell directory in `runtime/bash_guard.py`, and `gh` / `git push` count only as commands) replaces occurrences of `cwd` (both the raw and the resolved path) with `.`
  before the `.mifal` check, so `cd <own worktree>` is fine.
- **Tools:** `WRITE_TOOLS` and the explorer's and repairer's tools add `Monitor`, `ToolSearch`, `TaskOutput` and
  `TaskStop`.
- **Runtime rules in every brief:** the memory dir path, readable only, and "If you learned something reusable
  about working in this repo, add a `## Learnings` section (bullets) to your final summary", ending every bullet
  with `— evidence: <source>` in the format of the evidence rule (`path:line`, `` `command` → result ``, `tr:<id>`,
  `ev:<id>`). A bullet without evidence is dropped by the retro. The retro (§9) reads it.

## 6. Environment problems: classify → repair once → ask (S1)

**Classification** (`runtime/envcheck.py`, S1, pure):

- `classify_failure(result: CheckRunResult) -> FailureCategory | None` returns `"environment"`, `"code"` or None
  (unknown).
- It returns `result.category` when the script set it. Generated scripts set `"environment"` on exit code 127.
- Otherwise it returns `environment` when any of these hold:
  - exit code 127;
  - `command not found`;
  - `No such file or directory` naming the command's first word;
  - `ModuleNotFoundError` / `No module named` together with `ImportError while loading conftest` or
    `ERROR collecting`;
  - `pytest` usage or internal error (exit 2, 3 or 4) without any test result line;
  - `error: Failed to spawn`;
  - node's `Cannot find module`;
  - `ENOENT`;
  - `is not installed`;
  - `No virtual environment found`.
- Otherwise it returns None.

**On a failed check step** (`_run_check`):

1. `category = classify_failure(result)`.
2. Get the baseline: `baseline.get(base_sha, check_path, script_hash)` (§7). It is awaited, bounded by
   `check_timeout_s`. None means unavailable. Only `lint` and `typecheck` baselines are prefetched, so for a `test`
   or `build` check this call computes the baseline: the first failure on a base runs it, and a second run that
   fails on the same base waits on the per-repo lock and then hits the cache (issue #218).
3. If `category == "environment"`, the step gets `failure_category = "environment"` and an environment problem
   follows.
4. Else, if the baseline failed: when `classify_failure(baseline)` is environment, handle it as in 3. Otherwise set
   `failure_category = "preexisting"` and traverse `fail`. The coder brief then says "This check also fails on
   `<base>` (`<sha7>`) before your change: …tail…".
5. Else set `failure_category = "code"` (or keep None when there is no baseline) and traverse `fail`.

**Live progress for script authors (issue #303).** A test check gets `MIFAL_PROGRESS_FILE`, a path in the step folder.
pytest needs nothing from you: mifal loads its own progress plugin through `PYTHONPATH` and `PYTEST_ADDOPTS` (your own
`PYTEST_ADDOPTS` stays; a script that sets it should append to the old value, as `run-tests.sh` does). Any other runner
can join by writing one JSON object to that file, atomically (temp file, then `mv`/rename):
`{"phase": "web tests", "total": 359, "done": 120, "failed": 0, "current": "name", "failures": [], "updated_at": "..."}`
(`total` may be null). It is optional and only a display: a missing or broken file changes nothing about the result.
A repo script that runs vitest or jest through `npm test` (or pnpm, yarn, bun) is covered too: mifal reads
`package.json` `scripts.test` and adds its reporter (the seed `run-tests.sh` honours `MIFAL_REPORTER_ARGS` for this).
See docs/phase2.md §7 for the caps, the vitest/jest reporters and the events.

**Test by test (issue #242, always on since #383).** For a check of kind `test`, the
step records the ids of the failing tests (`CheckRunResult.failed_tests`): from a JUnit file the check wrote to
`$MIFAL_JUNIT_FILE` (in the step folder; `run-tests.sh` and the generated test scripts ask pytest for one through
`PYTEST_ADDOPTS`), else from the failing tests named in the output (`runtime/junit.py`). The baseline result stores its
ids the same way. Then, in step 4, with the toggle on and ids on both sides:

- `new = failed in the run − failed on the base`. When `new` is empty the step **passes**: `failure_category =
  "preexisting"`, the summary is "N tests fail; all of them also fail on `main` (`abc1234`)", and the run goes on along
  `pass`. There is no Coder round, Repair step or question.
- Otherwise the step fails as before. `StepRecord.new_failed_tests` and `base_failed_tests` hold the split, and the
  Coder's brief lists "New failures (yours to fix)" and "Already failing on `main` (`abc1234`), not yours".
- The tests that fail on the base are listed on the run page, in the status comment and in the PR text ("Already
  failing on the base").

The ids are used only when they are certain. Ids are missing, or the toggle is off: the behaviour above applies
unchanged. The output tail of `run-tests.sh` keeps only the last 4000 characters, so a full tail gives no ids (a JUnit
file is always complete). A base run that timed out is not stored, and one that crashed, or failed for an
environment reason, gives no base ids, so a test is never counted as a base failure because the base run was cut short.
Lint, typecheck and build checks are not compared.

**Accepted hole:** a test that already fails on the base can hide a new failure in the same test, because the
comparison is by test id.

**No progress:** a coder step whose upstream reason is a failed check, and which finishes with no new commit
(`step.commit is None`), is an environment problem for that check. The reason is "The Coder changed nothing after
<check> failed".

**Handling** (`_environment_problem(target, failed_step, reason)`). `target` is a check node id or `__setup__`.

- **First time per target per run** (`RunRecord.repairs[target] == 0`): run a **Repair** step.
  - It is synthetic: `node_type: "repair"`, `node_id = target`, name `Repair <check name>` or `Repair setup`, role
    `repairer`, cwd = worktree.
  - Tools are `Read`, `Grep`, `Glob`, `Bash`, `Monitor`, `ToolSearch` and `TaskOutput`. Its structured output is
    `RepairOutput`.
  - The brief (`brief.build_repair_brief(RepairBriefContext)`) contains:
    - the failing script and command, and its output tail;
    - the baseline result;
    - the profile;
    - the allow-listed env names and the names in `.env` that are not allowed;
    - the coder's last summary.
  - The rules: "Never edit repository files; you may run commands. Find the command that works."
  - Afterwards, if the worktree is dirty, the runtime runs `Git.discard_changes(worktree)`, because coder work is
    already committed.
  - **Fixes applied:**
    - `fix="check_command"` with a `command`: S2's `profile.apply_check_fix(project, session, kind, check_path,
      command, source) -> tuple[str, str]` returns `(new check_path, unified diff)`.
      - A `profile` or `pinned` script is overwritten in place, with a history copy.
      - A `generic` one gets a new `<slug>-<kind>.sh`, and `profile.commands[kind]` is updated with status
        `unverified`.
      - The diff goes to the repair step's `diff.patch`.
      - The check node is activated again (`Activation(node_id=target)`, no edge, retries untouched).
    - `fix="install_command"`: set `profile.install`, re-run setup (forced), then activate the check node again
      (for `__setup__`, continue the frontier).
  - **Flake verdict:** `RepairOutput.verdict` is `flake`, `fault` or `unknown` (the default). When a repair for a
    check changes nothing (`fix` is `none`, no fix applied) and returns `verdict: "flake"`, the executor reruns that
    check **once** instead of opening a review. No free text is parsed.
    - The rerun is an activation with `rerun="flake"`. Its step is named "<check> (rerun after flake)", for example
      "Run tests (rerun after flake)", and the event log records "Rerunning <check> once: the repair classed the
      failure as a flake".
    - `RunRecord.flake_reruns[target]` holds the failed step that was rerun. It is set at most once per check per
      run; a later flake of the same check goes straight to a review. `__setup__` is never rerun this way.
    - If the rerun passes, the run goes on. If it fails again, the Environment review opens as below and its
      `diagnosis_md` has both failures ("First failure" and "Failure of the rerun").
  - Anything else (`env_vars`, `code`, `none` without a flake verdict) goes to a review.
  - `RepairOutput.learnings` become raw brain entries (§9, docs/brain.md §3). `repairs[target]` becomes 1.
- **Otherwise**, including a re-run check that again fails as an environment problem: an **Environment review**.
  - It is a synthetic step with `node_type: "review"`, `node_id = target` and name "Environment problem".
  - Its `StepReview` has `kind="environment"`, `target`, `diagnosis_md` (the repair diagnosis, or the reason plus
    the output tail) and `env_needed`.
  - It waits like every User review: it posts the GitHub comment, applies `mifal:needs-input`, sends the card to
    the Review column and parks.
  - `engine.answer_review` accepts an empty answer for `environment`, meaning "Retry".
  - On continue, `_finish_answered` re-activates `target` instead of traversing edges. Setup re-runs, forced, when
    the target is `__setup__`.
  - "Close: nothing to do" and Return to backlog work as before.
  - An answer with a note goes to the Coder (a fix round carrying the note); its edges run the check again. An
    answer without a note only reruns the check (#370).

### Stale branch (#370)

Before the baseline, a failing test check asks whether the branch is behind `origin/<base>` and whether every
failing test passes on current main (the same check on main's sha, cached per commit). If so the failure is a stale
branch, not the ticket or the environment: mifal merges main into the branch (the run's `base_sha` moves to main)
and reruns the check, with no Repair step and no question. A conflicting merge becomes a "merge main and resolve the
conflicts" task for the Coder on the check's fail edge, naming the conflicted files, the main commits and the failing
tests. Once per main sha per run (`RunRecord.main_merges`). Failures that also fail on main keep the baseline and
environment path.

### Repeated environment problems (#244)

The same environment problem three times in 14 days opens one ticket for the cause (`server/src/mifal/env_problems.py`).

- **Signature:** the target (the failed check's kind, or `setup`), the Repair step's `cause`, and the first error
  line with paths, temp folders, hashes and numbers removed. Two failures that differ only in those get the same
  signature.
- **Occurrences** go to the repo DB table `env_occurrences` (signature, a sample of the text, the issue, run and
  step, the time, what the repair did, the diagnosis), after every Repair step except one with `verdict: flake`.
  Flaky tests are not counted here: the flaky registry has its own fix ticket (docs/flaky-tests.md).
- **Third occurrence within 14 days** (older ones do not count): one GitHub issue "Fix the cause: <problem>" through
  the GitHub adapter. It has the label `bug`, no workflow label (it stays in Backlog and no run starts), and a
  `<!-- mifal:env-problem:<signature> -->` marker. The body lists the occurrences (run, date, cause, what the repair
  did) and the diagnoses. For `setup` it says that a person decides on a profile fix. The ticket number is kept in
  `env_problem_tickets`; the open issues are also searched for the marker, so a lost row does not give a second ticket.
- **Later occurrences** add one comment a day at most, never a second ticket.
- **A closed ticket** starts a new count: occurrences up to then stop counting, and three new ones open a new ticket.
- **The question and the Repair brief** say "Seen N times in 14 days · ticket #M" once a ticket exists. The brief
  count is by target and first line, because the cause is only known after the repair.
- A failure to count or to open the ticket is logged and never fails the run. A repair that is applied automatically
  from an earlier one is not part of this.

## 7. Baseline, cached per base commit (S2; S1 calls it)

`runtime/baseline.py`: `BaselineService(project, ports, paths, redactor)`, one per Runtime (`Runtime.baseline`).

- **Lookup:** `async get(base_sha, check_path, script_hash, *, env, timeout_s) -> CheckRunResult | None`.
  - It returns the cached result from `.mifal/context/baseline/<base_sha>.json` (`BaselineFile`) when the
    `script_hash` and the install fingerprint match.
  - Otherwise it computes the result, one at a time per repo with an asyncio.Lock:
    1. Recreate `.mifal/runtime/baseline/worktree` detached at `base_sha`.
    2. Run `profile.install`, once per sha.
    3. Run the check script there, then cache the result.
  - It returns None on error.
- **Prefetch:** `prefetch(base_sha, check_paths, *, env, timeout_s)` is a background version, called by S1 at run
  start for the resolved `lint` and `typecheck` checks the graph uses. `test` and `build` are lazy: they are
  computed by `get` the first time such a check fails on that base, because the full suite is slow and is needed
  only to classify a failure. It never blocks the run, and the baseline uses no run slot.
- **Seeding:** `seed(base_sha, check_path, script_hash, result)` is used by explorer verify.
- **Retention:** the last 20 base files are kept.
- `profile.script_hash(path) -> str` is sha256 of the script.
- The baseline is "unavailable" when there is no base sha, the worktree fails, or it times out. Classification then
  uses the heuristics alone.

### Baseline of a failed Run tests step (#472)

When a test check fails, `_baseline` answers "were these failures already on the base?" in this order:

1. **Main's CI.** If the base sha has finished GitHub checks and a `server-junit` report (`runtime/main_ci.py`, the same
   report `merge_ci.read_report` reads), the report answers each failed id: red there, green there, or not listed
   (unknown). Pending checks, no report or an unreadable one answer nothing. With every id answered nothing runs locally
   (`BaselineRef.source = "ci"`).
2. **Only the failed ids, locally.** The ids still unknown run on the base worktree as `MIFAL_TEST_CMD` narrowed to those
   node ids (ids whose file is not on the base are new on the branch and are skipped); the service then reruns the
   ids that fail. A command that cannot be narrowed (not pytest, no profile) runs the selection as before.
3. **A time limit.** While it waits, the step shows `Tests done: 6 failed. Checking them on main (48263c5): 412 of 1,180
   tests, 38 min` (or `waiting for a test slot (2 ahead)`) in its summary and in `StepRecord.waiting_on`; the run page,
   the attention list and the board manager read that. After `baseline_timeout_min` (global setting, default 20) the
   baseline is stopped: `BaselineRef.timed_out`, `failure_category = code`, the failures count as the branch's and the run
   goes back to the Coder.

## 8. Env allow-list (S3; S1 and S2 consume it)

- **`RepoSettings.env_allow: list[str]`** holds names matching `^[A-Za-z_][A-Za-z0-9_]{0,127}$`, at most 50.
  - It is repo-only, with no global counterpart.
  - It is stored in config.yaml as names only.
- **`envvars.py`:**
  - `parse_dotenv(text) -> dict[str, str]` handles `KEY=VALUE`, `export`, single and double quotes, `#` comments
    and blank lines.
  - `allowed_env(project) -> dict[str, str]` reads the main checkout's `.env`, then falls back to the mifal process
    environment, for allowed names only. Missing names are skipped.
  - `env_candidates(project) -> list[EnvCandidate]` returns names only:
    - names from `.env`;
    - `profile.env` names;
    - names already allowed.

    Each candidate has `in_dotenv`, `in_environ`, `allowed`, `suggested` (from the profile), `purpose` and
    `secret`.
- **Where the env goes:** agents, checks, setup, baseline and explorer verify. Every `Redactor` the executor
  builds includes these values.
- **API:** `GET /api/repos/{repo}/env` returns `EnvCandidate[]`. Values never leave the server. Saving uses
  `PUT /settings` (`env_allow`).

## 9. Knowledge: brain, memory pointer, CLAUDE.md PRs

**The inbox was replaced by the brain** (docs/brain.md). Learnings of the retro, the repair agent and the explorer are
raw entries in the vault, the librarian compiles them into notes, and the user approves the notes on the Knowledge
page. The old store (`.mifal/knowledge/items/<id>.json`, `KnowledgeStore`) and its routes (`GET /knowledge`,
`PATCH /knowledge/{id}`, `approve`, `reject`) were removed. Items it still held (pending or approved) were copied to
`raw/inbox/<id>.md` once, the folder was backed up under `.mifal/backups/` and deleted (docs/brain.md §10).

**Memory writer** (`claude_memory.py`):

- `claude_dir()` is `$MIFAL_CLAUDE_DIR`, else `$CLAUDE_CONFIG_DIR`, else `~/.claude`. **Tests and e2e always set
  `MIFAL_CLAUDE_DIR` to a tmp dir.** A root `conftest.py` autouse fixture enforces this.
- `project_key(root)` is `re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))`; for example `/Users/x/dev/tvil`
  becomes `-Users-x-dev-tvil`.
- `memory_dir(root)` is `claude_dir()/projects/<key>/memory`.
- mifal writes nothing to this folder (the brain pointer line was written by a migration that was removed in #265, see
  docs/history.md).
- `index_titles(root) -> list[str]` lists the index titles.

**CLAUDE.md PR:** `POST /knowledge/claude-md/pr` (the "Open CLAUDE.md PR" button).

- It is built straight from the repo's merged brain notes marked `team: true` whose title (normalized: lowercase
  alphanumerics) is not a CLAUDE.md heading or bullet title yet (`claude_md.team_entries`). The note's own `# Title`
  line is dropped and the body is capped at 8000 characters.
- It returns 409 `nothing_approved` when there is no such note, 409 `github_not_configured` without a remote, and 502 on
  GitHub or git errors.
- Steps (`claude_md.open_claude_md_pr`):
  1. Fetch.
  2. Create `.mifal/runtime/knowledge/worktree` on a new branch `mifal/knowledge-<YYYYMMDD-HHMMSS>` from
     `origin/<base>`.
  3. Rewrite CLAUDE.md with the pure `claude_md.apply_claude_md(current: str | None, entries) -> str`: each entry
     becomes `- **<title>**: <body>`, with continuation lines indented 2, under `## Notes` (created at the end when
     missing; a new file starts with `# CLAUDE.md`).
  4. Commit as `docs: update CLAUDE.md (mifal knowledge)`, push and create the PR. The body lists the notes.
  5. Remove the worktree.
- The result is `KnowledgePrResult{pr, items}` (`items` = the note titles).
- `base_branch_of` and `refresh_staleness` live in `repo_base.py`.

**Retro** (`runtime/retro.py`, S3; S1 calls `retro.schedule(executor)` after `_finish` for issue and feedback runs
that are succeeded or failed, never cancelled or explore):

- It is skipped when the effective `learn_from_runs` is False. `GlobalSettings.learn_from_runs` defaults to True,
  and `RepoSettings.learn_from_runs: bool | None` inherits.
- It is one agent call (role `retro`) in a background task:
  - no tools;
  - `effort="low"` and the default model;
  - structured `RetroOutput{learnings: list[RetroLearning] (max 5)}`: a `LearningDraft` plus a required `trigger`
    (`failure`, `repair`, `answer` or `observation`), 1-3 required `evidence` items and an optional `same_as`
    (an open candidate id) and a required `kind` (decision, convention, architecture, environment, flaky-test or test-howto). At least one evidence item must be a `path:line` or a command with its result. The runtime checks the evidence, and an observation waits for a second run before it
    reaches the librarian (docs/brain.md §3, toggle `mifal-153-brain-evidence`).
- The brief (`retro.build_retro_brief(record, run_dir, existing_titles)`) contains:
  - the issue title;
  - every step's name, status and summary;
  - failed check tails with `failure_category`;
  - repair outputs;
  - every `## Learnings` section from agent outputs;
  - the review and question answers, and each step's id (to cite as evidence);
  - the open candidates (id and title);
  - the existing titles.

  It asks for reusable, repo-level facts only (how to run, test, set up and avoid traps), not task details, and
  for a suggested destination: `memory` for anything private (hosts, deploy, personal config, secrets' existence),
  `claude_md` otherwise.
- Files go to `runs/<seq>/retro/` (prompt.md, trace.jsonl, output.md).
- `RunRecord.retro = RetroRecord{status running|succeeded|failed|skipped, cost_usd, items, error}`. The cost is
  added to the run.
- It emits `bus.knowledge()`. `existing_titles` for the brief are the titles of the repo's brain notes plus the
  CLAUDE.md headings (`retro.existing_titles`).

**API** (S3, repo-scoped, new `api/knowledge_routes.py`):

- The old item routes (`GET /knowledge`, `PATCH /knowledge/{id}`, `approve`, `reject`) were removed with the inbox.
- `POST /knowledge/claude-md/pr` is described above.
- `RepoSummary.knowledge_pending: int` feeds the nav badge: the brain's pending notes plus the raw entries waiting for
  the librarian (docs/brain.md §3). `Vault.counts(repo)` caches both numbers per vault and repo. The key is the
  commit of `main` and of `pending` (read from `.git/refs`, no subprocess), the mtimes of the `raw/<kind>/` folders
  and the mtime and size of `.ingested.json`, so an ingest, approve, reject or new raw entry shows at once and nothing
  expires on a timer.
- The bus gains `knowledge()` and `profile()` (SSE types `knowledge` and `profile`, repo-scoped).

## 10. UI

**W1: Knowledge page** at `/r/:repo/knowledge`, with "Knowledge" in the repo nav plus a pending-count badge
(a primary link in the desktop header and a tab on the phone, plus the command palette; the badge shows on it, or as a dot on More when the link has moved into More).

- **"How this repo runs"** card (profile):
  - a status badge (Verified, Partial, Failed, Not verified, or Checking… while an explore run is active, linking to
    it);
  - the base sha and a relative time;
  - an install row and test/lint/typecheck/build rows, each with a status icon, the command in mono (copyable),
    the duration and the check script;
  - env names needed, marked allowed or not, linking to settings;
  - actions: **Re-verify** (mode verify) and **Explore again** (full);
  - "Stale: setup files changed on main" when `stale`.
- **Brain review** (docs/brain.md §9): the pending notes, the approve bar, the note list and **Open CLAUDE.md PR**
  for the `team: true` notes CLAUDE.md lacks.
- **States:** empty, loading and error, all polished on mobile and desktop.
- **Board banner** (Banners.tsx) when there is no profile: "mifal hasn't verified how to run this repo yet" with a
  Verify button.
- **Repo Settings:**
  - an "Environment for agents and checks" section: candidate names as toggle rows, with In .env / In environment
    / Suggested badges and a warning that values are passed to agents and redacted from logs;
  - a "Learn from runs" toggle.
- **Global Settings:** a "Learn from runs" toggle.

**W2:**

- **Editor, check node inspector:** a "Check" select with the group "Repo's check (follows the profile)" (Test,
  Lint, Typecheck, Build) above "Specific script". The node shows the kind ("Test · profile"). Thumbnails support
  kinds.
- **Run view:**
  - a setup row at the top of the timeline (status, command, duration, log viewer);
  - check steps:
    - a `failure_category` badge: Environment or "Already failing on main";
    - the `check_source`: profile, generic or pinned;
    - a skipped style for steps with no command;
    - a baseline line;
  - a repair step view: diagnosis, the fix applied, the script diff (`diff.patch`) and learnings;
  - an environment review in the ReviewPanel: diagnosis, env names needed (link to settings) and a **Retry check**
    primary button that answers with an optional note, alongside Close and Return to backlog;
  - in the run header, "N learnings proposed", linking to Knowledge, and the retro status.
- **Board card:** an environment review shows "Environment problem" in the review chip.

## 11. Tests and safety

- **Server:**
  - `tests/test_phase6_profile.py` (S2): fingerprint, resolve, migration, seeds, explorer verify, baseline.
  - `tests/test_phase6_runtime.py` (S1): classify, repair, no-progress, environment review and retry, setup,
    guard, timeouts.
  - `tests/test_phase6_knowledge.py` (S3): apply_claude_md, team notes → CLAUDE.md PR via fake GitHub, retro, env, API.
- **Web:** vitest for each new component, plus `e2e/phase6.spec.ts` (QA).
- **Fake runner** defaults (S1):
  - `repairer`: `cause=unknown`, `fix=none`, unless the prompt contains `[fake:repair:<command>]`, which gives
    `fix=check_command` with that command.
  - `retro`: one learning titled after the issue when the issue text has `[fake:learn]`, otherwise none.
  - `explorer`: also returns `install`, `env` and `setup_files`.
- **Safety:**
  - Never call real GitHub or Claude in tests.
  - Tests use a tmp `MIFAL_HOME` and a tmp `MIFAL_CLAUDE_DIR`.
  - Never read or write `~/.mifal`, `~/.claude`, `~/dev/tvil`, `~/dev/mifal-playground` or `.sandbox*`.
  - Never use ports 4995, 5173 or 8765.
  - Do not commit.
