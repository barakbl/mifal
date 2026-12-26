# Production verify: the local `.mifal/prod/` setup

A repo describes its production in a local folder, `.mifal/prod/`. mifal runs the script in it to deploy, roll back and
look at the live release. The folder stays on your machine: it is git-excluded and agents cannot read or write it.

## Layout

```
.mifal/prod/
  deploy.sh    # three subcommands (plus one optional), see below
  prod.yaml    # url, toggles_base, token env names, timeout, optional logs command
```

Templates: `server/src/mifal/seeds/prod/deploy.sh.example` (Docker Compose over SSH) and `prod.yaml.example`. Both are
commented. To set up:

```
mkdir -p .mifal/prod
cp <mifal>/server/src/mifal/seeds/prod/deploy.sh.example .mifal/prod/deploy.sh
cp <mifal>/server/src/mifal/seeds/prod/prod.yaml.example .mifal/prod/prod.yaml
```

Edit both, then list the env names they use in the repo's `env_allow` (repo settings, Environment).

## `deploy.sh` contract

mifal runs `bash .mifal/prod/deploy.sh <subcommand> …` from the repo root. Each subcommand prints **one JSON object** on
stdout (anything else goes to stderr):

```json
{"status": "ok", "release": "3f2a9c1d4e5b", "url": "https://app.example.com", "db_revision": "a1b2c3", "summary": "deployed", "logs_hint": "optional"}
```

`status` is `ok` or `failed`. Output that is not one valid object, or a non-zero exit with no object, counts as a failed
result and its (redacted) tail is shown.

| Subcommand | What it must do |
|---|---|
| `deploy <sha> [--dry-run]` | Build and ship that commit, tag the release, keep the last 5 releases, back up the DB for that release and record its DB revision. `--dry-run` changes nothing and reports what it would do; mifal only passes the flag, so your script must honour it (a script that ignores it would really deploy). |
| `rollback <release>` | Run the migration downgrade to that release's recorded DB revision **first**, then switch the code. |
| `current` | Report the live release. |
| `restore-backup <release>` | Optional. Restore the DB backup taken for that release. Used by the Restore DB backup action. |

The script gets only a small base environment (`PATH`, `HOME`, `USER`, `LANG`, `LC_ALL`, `TERM`, `TMPDIR`, `SHELL`, `SSH_AUTH_SOCK`) plus the `env_allow` variables (values from the repo's `.env`, else mifal's environment), plus
`MIFAL_PROD_DIR`, `MIFAL_PROD_CONFIG` (path of `prod.yaml`) and `MIFAL_PROD_URL`. It is killed (whole process group)
after `deploy_timeout_s`, and the action is recorded as failed. `current` has a fixed 30 s limit.

## `prod.yaml`

| Field | Meaning |
|---|---|
| `url` | The production URL. |
| `toggles_base` | Base URL of the feature-toggle API (used by later verify steps). |
| `admin_token_env`, `smoke_token_env` | The **names** of the env vars holding the admin and smoke tokens. |
| `deploy_timeout_s` | Seconds before a deploy/rollback is killed (default 600). |
| `logs` | Optional command that prints recent production logs. |

Tokens and hosts never go in this file or in git: put them in `.env` and list the names in `env_allow`. The redactor
hides the values of every `env_allow` variable in everything mifal stores or returns (results, the release log, API
responses, run files).

## Agent isolation

`.mifal/prod/` is unreachable for agents: the tool guard denies Read, Write, Edit, Glob and Grep on any path under it
(even through a read-only directory), the Bash guard denies any command that names `.mifal/prod` or whose paths resolve into it (see "Agent isolation is best-effort for Bash"), and the folder is
added to the repo's `.git/info/exclude` (`/.mifal/prod/`) when mifal sets up the repo's worktrees and when the
Production section loads.

## Release log

mifal keeps `.mifal/runtime/prod/releases.json` (git-ignored, the last 200 entries): action (`deploy`, `rollback`,
`restore`, `dry_run`, `toggle`), release, sha, `db_revision`, time, result and the ticket and run that caused it.

## Production section (repo settings)

- Setup missing: the problems found and the setup steps. A repo without `.mifal/prod/` reports `prod: none`.
- Configured: the prod URL, the live release from `current`, and the release log.
- **Feature toggles**: the card that adds toggle support to the service and tracks it until mifal can connect (`docs/toggles.md`, "Adding toggle support to a service").
- **Smoke tests**: what the default branch has under `smoke/`, a button that opens the ticket that writes the suite, and **Run smoke now** (`docs/smoke.md`, "Getting a suite").
- **Dry run**: runs `deploy.sh deploy <sha> --dry-run` and shows the output.
- **Restore DB backup**: runs `deploy.sh restore-backup <release>`. It overwrites the production database, so the dialog
  asks you to type the release name, and the server refuses the request unless `confirm` equals the release.

### Setup wizard

When the section reports production as not set up (status `none`, no `prod.yaml`), it offers **Set up with the wizard** (the manual steps stay under "Set up by
hand"). The wizard is a chat:

1. A read-only agent explores the repo (Dockerfile, compose, CI, `.env.example`, health and toggle routes) and lists the
   settings production needs, with why and how to set each one up. The list shows as a checklist next to the chat.
2. You answer in chat; the answers fill the settings (`url`, `toggles_base`, the token variable NAMES, `deploy_timeout_s`,
   `logs`, other variable names). Secret values are never collected: put them in the repo's `.env`. Replies are redacted.
3. A summary shows the final settings and the files that will change. Nothing is written until you press **Apply**.

Apply is done by the server, not the agent (agents cannot touch this folder). It writes `prod.yaml` (keeping keys it does
not know), adds the variable names to the repo's `env_allow`, copies `deploy.sh.example` to `deploy.sh` only when there is
no `deploy.sh`, and git-excludes the folder. An existing `prod.yaml` is only changed after you confirm an overwrite (409
otherwise). The 409 overwrite path is only reachable through the API, because the wizard is only offered when there is no
`prod.yaml`. The chat is not stored; closing the wizard drops it. Each chat turn is one read-only agent call (max 12
turns, 5 minutes, $0.50); its run files are kept under `.mifal/runtime/prod-setup` (the last 20).

Deploy and rollback are not started from the UI; `ProdService` (`server/src/mifal/prod.py`) exposes them to the verify run
(next section).

## After merge: the verify run

Prod verify runs after every merge. It deploys the merged commit, smoke-tests prod and only then is the task Done.

**The Prod verify node.** The workflow editor has an **After merge** section below the End node. It holds one **Prod verify**
node: it has no connections and sits outside the flow. Its settings:

| Setting | Meaning |
|---|---|
| Smoke suites | Which of `api` (`smoke/api.yaml`), `flows` (`smoke/flows/*.spec.ts`) and `ticket` (`smoke/tickets/<n>.spec.ts`) run. Empty = all. |
| Extra wait | Seconds to wait after the deploy, before the smoke tests (0 to 3600). |
| On failure | Reserved for later options. The failure policy below always applies. |

Existing workflows have the section empty, so nothing changes until the node is added. The `dev` template includes it.

**Autonomy (per board).** The board toolbar has a Prod verify setting: **Off** (default), **Ask before deploy** or **Auto**.
It is kept per board in the repo's database (`prod_verify_mode:<workflow>`) and read through
`GET/PUT /api/repos/{repo}/workflows/{workflow}/prod-verify` (`{mode, available, paused}`). A merge starts a verify run only
when the workflow has the node, the mode is not Off and the repo has a valid `.mifal/prod/`.

**The run** (`kind: verify`, `server/src/mifal/runtime/verify.py`; no workflow snapshot, the settings are on the run
record as `verify`):

0. **With a sandbox** (`.mifal/sandbox/<name>/`, `docs/sandbox.md`), the commit goes through it first: `sandbox` (`up` the
   merged commit in the board's sandbox, else the default), `sandbox_smoke` (`run_smoke` against the sandbox URL with the
   node's suites, both toggle passes when the plan had a toggle; `toggles_base` is dropped, so prod's toggles are never
   touched) and `sandbox_down`. Only a passed smoke goes on to the deploy. With **Ask before deploy**, the approval is asked
   at this point (the board, the run page and Telegram show the sandbox result). A failure parks the run, see
   "The verify stage" in `docs/sandbox.md`. A repo without a sandbox starts at step 1 as before.
1. `deploy`: `ProdService.deploy <merge commit>`. The merge commit is read from the merged PR (`merge_commit_sha`), then
   from `origin/<base>`. The release and the prod URL go on the run, the release log gets the entry (ticket and run).
2. After the extra wait, `smoke`: `run_smoke` with the node's suites. When the task's plan had a feature toggle, both passes
   run (toggle Off, then On for testers). The report is `smoke.json` in the step folder. The smoke token is read from the
   repo's `env_allow` values, then mifal's environment.
3. `outcome`: the run succeeds, the task moves to **Done**. A failed deploy or a failed smoke test ends the run `failed` with
   the reason `verify_failed` and the task goes to **Failed**. A sandbox failure that you answer with **Stop** or **Fix run**
   ends it `failed` with the reason `sandbox_failed`: prod was never touched, so nothing is rolled back or reverted.

The steps are idempotent. A run that the server stopped is resumed on restart: a step that succeeded is not run again, and a
deploy that the release log already shows for this run is not repeated.

**Board.** With a sandbox, a **Sandbox** column sits between Merge and Deploying ("Starting in sandbox `local`", "Smoke tests in
the sandbox", "Waiting for you: sandbox smoke failed" or "could not start"). After Merge come the columns **Deploying** (waiting for approval, queued or deploying), **Verifying** (smoke
tests) and **Done** (verified). A failed verify lands in Failed with its reason (a first failure also starts one automatic fix run, see "When verify fails" below). The card shows the release, the prod link
and a link to the verify run. A task whose board mode is Off keeps today's behaviour: it stays in the merge column.
The `/api/dashboard` runs and the run page show verify runs with a rocket icon and the release.

## When verify fails

**A failed deploy or smoke test is decided by a person, never by mifal** (also in Auto mode). Every ticket of the deploy shows
the failure. The Deploy page (and the column) offer **Roll back**, **Toggle off** and **Keep it live**, and the person picks the
ticket the fix belongs to (highest risk first). Rolling back puts prod on the last verified release, the other tickets of the
deploy wait again ("Was live and was rolled back", never deployed by themselves), and only the picked ticket gets a revert PR
on main and the fix run. With no ticket picked nothing is reverted. Until somebody decides, an automatic deploy stops and asks
(it also asks before it ships a waiting ticket of an Ask board or a rolled-back ticket). A later deploy that worked replaces an
undecided failure. The fix run starts for the picked ticket whatever the action is (Roll back, Toggle off or Keep it live); the
other failed tickets finish with the next deploy that passes. If the newest waiting commit still contains a reverted ticket but
not its revert, the button ships the revert commit instead (the leader's own commit stays in the record as `own_sha`, so picking
that ticket later doesn't revert the revert). **While the revert PR of a rolled-back ticket is open, nothing that contains the
change ships**: not the button (also when the picked ticket is the leader or the deploy had one ticket), not an automatic deploy
(it asks), not the Deploy page (409 `revert_open`; once the revert is on main a commit that has the change but not the revert
needs the typed yes). This holds from the moment Roll back is pressed (`revert_pending` on the run), from the card, the run
page, Telegram or the Deploy page. **A restart never lifts it**: the block ends only when the revert commit is on the base
branch (a revert made by hand counts; mifal looks at every run, not only the latest ones). Every revert PR is merged with the message
"This reverts commit <sha>." and the base branch is fetched after it, so the revert is found whatever the repo's squash setting is.
**What the guard finds that the release log does not say** (a release made outside mifal, a failing `deploy.sh current`, a restart
in the middle of a deploy) is kept in `.mifal/runtime/prod/live_guard.json` until the log has a newer entry: the button, the Deploy
page and the CLI then show that live version as unknown or on another line of history, with both commits, and the typed "yes" is
for exactly it. A commit the live one contains is never deployed, also with a "yes". **A failed Toggle off, a failed rollback or one
that is still running** keeps the failed deploy and its panel visible; only a resolved outcome (rolled back, toggled off, kept) decides it.
**A leader that fails in its sandbox** (nothing was deployed) frees the members: Ask tickets wait again, Auto tickets are queued and
a new leader is chosen. **Pause all deploys**: a queued run does not hold the merge line.

The rest of this section describes the machinery behind those actions (the decision rule, the rollback, the revert PR and the
fix run). It starts by itself only for a failed **sandbox** test where the person chose "Fix run" (nothing was deployed then).
The code is `server/src/mifal/runtime/verify_recovery.py`.

**Decision rule.**

| What failed | Action |
|---|---|
| The task has a toggle, the base pass (toggle Off) passed and only the feature pass failed | Set the toggle to **Off** (`PUT` on the toggle service). Prod is safe without a redeploy. The release log gets a `toggle` entry. If the toggle cannot be set, the rule goes on to rollback. |
| The base pass failed, the task has no toggle, or the deploy failed (`deploy.sh` does not say whether it had switched the code, so every failed deploy rolls back) | **Roll back** to the last *verified* release: the newest `deploy` entry of the release log whose verify run succeeded (not the failing release). |

**Rollback.** `deploy.sh rollback <release>` (it downgrades the DB first, then switches the code), then the base smoke
again (no toggle, no ticket spec) to confirm prod is healthy, then a **revert PR** for the merge: a branch
`mifal/revert-<sha7>` from the base branch with `git revert` of the merge commit. It is merged without waiting for a review
and without the risk rules, but it still has to pass the GitHub checks, so main keeps matching prod. The steps show on the
verify run as `Rollback`, `Confirm smoke` and `Revert PR`. If there is no verified release yet, nothing is rolled back (the
card says so) and the fix run starts. If the revert PR cannot merge, a person is told and no fix run starts (main and prod
would disagree). **If the rollback itself fails** (the script fails or prod is not healthy afterwards), the repo is stopped
(the same switch as Pause) and an urgent message goes out. Nothing more happens by itself.

**One automatic fix run.** After prod is safe, a run of kind `feedback` with `feedback.kind = "verify"` starts on the task,
on a fresh branch from the base branch (a rollback's revert is already on it) and opens a new PR. Its Coder brief has the
failing checks and flows with the screenshot and trace paths, the deploy output, the service logs (the output of the `logs`
command of `prod.yaml`, redacted, when there is one) and whether the toggle was turned off or prod was rolled back. The
bundle is `verify-failure.json` in the failed verify run's folder. The fix goes through the normal review, merge and Prod
verify path.

**A second failure** of the same task makes prod safe again and then stops: the card stays Failed with the runs attached and a
"needs you" message goes out. A task never gets a second automatic fix run.

**Manual actions** on the run page, the board card and Telegram: **Roll back now** (to the last verified release, with the
smoke and the revert PR), **Toggle off** and **Retry verify** (the same merge again, only after a failed verify run). Each
asks for confirmation (a dialog; a second button in Telegram). A manual action starts no fix run.

| Route | Meaning |
|---|---|
| `POST /runs/{ticket}/{seq}/rollback` `{confirm: true}` | Roll back now. 422 without `confirm`, 409 when there is no verified release or it was rolled back already |
| `POST /runs/{ticket}/{seq}/toggle-off` `{confirm: true}` | Toggle off. 409 without a toggle or when prod was made safe already |
| `POST /runs/{ticket}/{seq}/retry-verify` `{confirm: true}` | Retry verify. 409 unless the run failed and is the task's newest |

**Messages** (Telegram, Prod verify events): toggle turned off, rollback started, rollback finished, revert PR opened, fix run
started, verify failed again (needs you), and the urgent "rollback failed". **Audit:** every toggle change, deploy and
rollback is in the release log (Production tab) and, with a `kind` in the event data, in the verify run's events.

**The merge line.** Merging is one PR at a time per repo and base branch (`docs/merge-stage.md`, "The merge line"). Only a
verify run that is **running or queued** (a deploy, a prod smoke test, a sandbox smoke test) holds the line, also when the
PR of another ticket merged last; the card of the PR in turn shows the step `deploy` or `verify` and the others show "In line,
#n, after #m". A verify run that waits for a person (the Ask approval, a sandbox question, an unknown live version) does
**not** hold the line: the next PRs merge and join the group below. A PR that merges after the button was pressed is part of
the next deploy, and the Deploy page says so ("Merged after you pressed"). Different repos have their own lines.

**Ask before deploy: one button for everything merged.** A deploy always ships everything up to a commit, so there is no
button per ticket. Every merged ticket waits in **Deploying** with "Goes live with the next deploy" (card and run page) and a
link to **Deploy all merged**, one button per repo at the top of the Deploying column and of the Deploy page. It says what it
does: "3 merged tickets go live: #14, #15, #18", the live version, the new one and the highest risk. It deploys the **newest**
merged commit once, with one smoke test; every ticket in it gets the same result and the same link, and all their cards go on
together. The group is derived: the verify runs that wait for a deploy. The run of the newest commit is the **leader** (it runs
`deploy.sh` and the smoke test); the others are members (`wait_for: group`) and take its result. `GET /deploy/merged` is the
list (it never runs `deploy.sh`) and carries `expect`, a digest of the list and the live version; `POST /deploy/merged
{expect, confirm}` starts the deploy and answers 409 `changed` when the list is not the one the person saw (two presses at the
same time: the second gets 409 `busy`). It is refused inside a mifal agent (header `X-Mifal-Agent: 1` or `MIFAL_AGENT=1` in the
CLI: `mifal deploy list`, `mifal deploy merged [--confirm yes] [--yes] [--dry-run] [--json]`). The old route
`POST …/runs/{ticket}/{seq}/approve-deploy` always answers 410 `replaced` and names the new one. **Shipping only a part** stays
on the Deploy page (pick an older commit of the waiting ones: the rest goes on waiting). `POST …/runs/{ticket}/{seq}/cancel`
still cancels a verify run, but the card has no button for it: a cancelled ticket's commit goes live with the next deploy anyway.

**Always true, whatever starts a deploy** (the button, the Deploy page, the CLI, an automatic run):

1. *Already live means done.* A waiting ticket whose commit is the live one, or is contained in it, is finished by itself
   ("Live since 20 Dec, with release abc1234"). This is checked after every deploy that worked (also a Deploy page deploy and
   "Mark as deployed"), when mifal starts, and before the list is shown.
2. *Never older over newer.* Under the repo's production lock (a thread lock plus `flock` on
   `.mifal/runtime/prod/deploy.lock`, so also another process is held back), right before `deploy.sh` runs, mifal asks
   `deploy.sh current` and compares the commit with what it names: the release is mapped to a commit through the release log
   (failed deploys too: the script may have switched the code before it failed). A deploy or rollback made outside mifal counts
   as well, because the script is asked, not only the log. A commit the live one contains is **never** deployed, also not with
   a typed "yes"; going back is only possible with **Rollback**. A commit marked as deployed on the Deploy page after the newest
   log entry counts as live.
3. *When it can't be known* (an empty release log, a failed `current`, a release the log doesn't know, or commits not on one
   line of history), nothing is deployed by itself, also not in Auto mode: the page shows both commits and what would be lost,
   and the person types "yes". The first deploy of a repo is such a case (d6): there is no record of what is live. On the
   Deploy page this is its own typed yes (`confirm_live` in `POST /deploy/deploy`); the yes for "not verified in a sandbox"
   (`confirm`) does not count for it, and the page's release view (`live_check`) carries both commits and what would be lost.
4. *Automatic mode* follows the same rules: when several commits wait for an automatic run, only the newest deploys, once, for
   all; the older runs park as members and finish with it (an older run that still starts finds its commit live and finishes
   without a second deploy).
5. *A failed deploy or smoke test* fails every ticket of the deploy with the same error and link. The person chooses on the
   Deploy page (`POST /deploy/merged/decision {deploy, action: rollback|toggle_off|keep, fix_ticket, confirm}`; the ticket with
   the highest risk is preselected).
6. *A retry never skips the smoke test of a commit mifal tried to deploy.* `deploy.sh deploy` is recorded on the verify run
   (`tried_sha`) before it starts. When a retry finds the commit already live (`deploy.sh current`), it runs only the smoke
   test, whether the earlier deploy step succeeded, failed (the script switched the code and then broke) or was interrupted,
   in the ticket's own run or in its group's leader, and also after **Keep it live**. Only a deploy that was rolled back or
   toggled off owes none. A commit that was live before mifal tried to deploy it still ends "Live since ..." without one.
7. *The picked ticket's fix run survives a restart.* **Keep it live** and **Toggle off** save the pick with the decision
   (`fix_owed`); a runtime that starts after a restart in between starts the fix run (an existing one is only linked).

**Pause all deploys.** A global switch in Settings (`pause_deploys` in the global settings). While it is on, a verify run that
has not deployed yet stays queued (a deploy that is running finishes), every board shows a banner, and clearing the switch
lets the runs go on at once.

**Telegram.** With the Telegram bot on, every allowed user gets a message for: deploy started, deploy finished, verify
passed, verify failed, and (Ask mode) the approval request with the **Open the deploy list** button (`dl:<repo>`). It shows the
list and one **Deploy all merged** button (`dm:<repo>:<digest>`); a list that changed since the message was sent is shown again and
asked again, and an unknown live version is never deployed from Telegram (type "yes" on the Deploy page). Old per-ticket
buttons (`d:`) answer that deploys are not approved per ticket any more and never deploy. The button works for allowed users
only, like every other action.

## API

Under `/api/repos/{repo}/prod`:

| Route | Meaning |
|---|---|
| `GET /prod` | `{prod: "none"\|"configured", problems, setup_steps, url, current, history}` |
| `GET /prod/history` | The release log, newest first |
| `GET /prod/smoke`, `POST /prod/smoke/setup`, `POST /prod/smoke/run`, `GET /prod/smoke/runs/{id}` | The Smoke tests card (`docs/smoke.md`, "Getting a suite") |
| `GET /deploy/merged`, `POST /deploy/merged`, `POST /deploy/merged/decision` | Deploy all merged (above); `docs/api/1479-deploy-merged/openapi.yaml` |
| `POST /prod/dry-run` `{sha}` | Dry run; `{result, entry}` |
| `POST /prod/restore` `{release, confirm}` | Restore the DB backup; 422 unless `confirm == release` |
| `POST /prod/setup/chat` `{messages, settings}` | Wizard turn: `{reply, items, settings, ready}`; nothing is saved; 502 when the agent fails |
| `POST /runs/{ticket}/{seq}/sandbox-decision` `{action, confirm}` | Answer a sandbox hold of a verify run (`docs/sandbox.md`); 409 when none waits, 422 without a typed "yes" |
| `POST /prod/setup/apply` `{settings, overwrite}` | Write the confirmed setup: `{written, env_allow}`; 422 for a bad URL, name or secret value; 409 if `prod.yaml` exists and `overwrite` is false |

`sha` must match `^[0-9a-f]{7,40}$` and `release` `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`. Only one production action runs per
repo at a time (409 otherwise).

## Agent isolation is best-effort for Bash

File tools (Read, Write, Edit, Glob, Grep) resolve the path and deny anything under `.mifal/prod/`. The Bash guard (`runtime/bash_guard.py`, #717) tokenises the command and resolves paths instead of matching text. It follows the shell's working directory across calls (`cd` sticks) and resolves every `..` path against it, symlinks included: `cd ../web` from `server/` is fine, a path that leaves the worktree or reaches `.mifal/prod` / `.mifal/sandbox` is refused, and so is a `..` path it cannot resolve (variables, globs, `$PWD/..`, or after a `cd` it cannot follow: `cd $X`, `pushd`, a `cd` in a subshell or after `||`, a `cd` out of the worktree; an absolute `cd` into the worktree restores it). Text patterns still deny a named `.mifal/prod` and globs under `.mifal/`. The body of a quoted heredoc (`<<'EOF'`, for `cat >`, `tee`, `python3 -`) is data and is not scanned (so code inside `python3 - <<'EOF'` can still name `.mifal/prod` or call `gh`: a known gap, accepted to stop refusing source edits); the destination of the write is. A heredoc fed to a shell (`bash <<'EOF'`, `... | sh`), or whose marker sits inside a quoted string or comment, is scanned. `gh` and `git push` are refused as the command of a segment, also inside `bash -c "..."`, not as a word in an argument, so `git stash push` and `pytest tests/test_adapters_gh_cli.py` run. A refusal says to use an absolute path under the worktree or the Edit/Write tool. `scripts/replay_bash_guard.py` replays recorded Bash commands through the old and the new guard. A determined shell command could still find another way, so for hard isolation keep secrets in `.mifal/.env` (not in `deploy.sh`) and run agents in a sandbox.

# Prod verify: how agents use it

Part of the prod-verify epic (#114). The contracts are in `docs/toggles.md` (feature toggles) and `docs/smoke.md` (smoke tests). This page is what the agents do with them.

## Planner

The plan's structured result has two prod-verify fields:

- `toggle: {name, reason} | null`: set for user-facing behaviour changes. The name is `<repo>-<ticket>-<slug>`. The ticket form's **Behind a toggle** control (Auto, Yes, No) overrides the planner.
- `migration: true | false` with a one-line `migration_reason`. A migration is a schema or data migration; it makes the risk high.

## Coder

The brief carries the rules only when the plan needs them.

With a toggle: the new path goes behind `is_on(request, "<name>")` with the old path as the default, the toggle is registered so it is created Off on deploy, and `smoke/tickets/<n>.spec.ts` covers the new feature.

With a migration:

- every migration has a real downgrade (for Alembic, `downgrade()`, never `pass`);
- a round-trip test (upgrade, downgrade, upgrade on a copy of the schema) runs with the repo's own tests;
- the Coder's final summary ends with a **Rollback plan** section: the steps, the data that would be lost, and what to do with it. The runtime copies it into the pull request under `## Rollback plan`. When the plan flagged a migration and the section is missing, the PR says so.

A destructive change (drop, rename, type narrowing) does not ship in the same release as the code that stops using it. It goes in a later ticket.

## Reviewers

- **Code review** checks the toggle is used where planned, the old path is still the default, and the ticket's smoke test exists.
- **Migration review** (`agent-migration.md`, in the `dev` template) runs only when files under `migrations/`, `alembic/` or `versions/` change. It blocks on a missing or empty downgrade, a missing round-trip test, a missing Rollback plan, and a destructive change in the same release as the code that stops using it.

Seed agent prompts are written only when absent, so a repo that was set up earlier keeps its old `agent-reviewer.md`; the toggle and migration briefs come from the runtime and work for every repo. Copy `agent-migration.md` and the Migration review node into an existing workflow by hand.

## Deploy manager

The **Deploy** screen (`/r/<repo>/deploy`, More menu) is where you ship a chosen commit by hand. It reads everything from git, the issue table and the prod toggle service each time; the only state it keeps is the jobs under `.mifal/runtime/deploy-manager/<id>/` (`state.json`, `log.txt`, `smoke/`) and `verified.json` (the commits whose sandbox verify passed).

- **Deployments are stored.** The `deployments` table of the repo DB (`DeploymentRow`, made empty by `create_tables`) holds every commit deployed from this screen: sha, the commits it shipped, the ones switched off, job, release, time. The first read records a *baseline* row (`source=baseline`): the commit of the newest ok prod deploy if there is one, else the head of `origin/<base>`. There is no separate migration: the table is new and nothing is dropped or changed, and downgrading leaves an unused table behind. A deploy adds a row as soon as `deploy.sh` reports ok (also when the smoke tests then fail: prod is on it).
- **Commits.** The screen shows the *last deployed* commit as history (not selectable) and lists the first-parent commits of `origin/<base>` that are newer than it (up to 60), newest first. Only these can be picked, verified or deployed (422 `unknown_commit` for any other). A squash commit maps to its ticket through the trailing `(#PR)` and the run's PR, else through a `#N` in the subject that is a known ticket.
- **Deployment page** (`/r/<repo>/deploy/<sha>`). Picking a commit ships it and every commit before it: the page lists them with a *with/without* toggle each. Assumption: the toggle is recorded (`exclude`) and given to the agent, not a cherry-pick: the deploy still ships the whole range, and the page says so. It shows the summary of new features and bug fixes (from ticket titles and subjects; the agent can rewrite it), the risky commits, the overall risk, the release panel, the deployment-agent, a chat and Verify / Deploy.
- **Risk.** Fixed rules per commit (`deploy_manager.risk_rules`): database schema / migrations and `deploy.sh` / `.mifal/prod/` are `high`; container files, configuration, lockfiles and database models are `medium`; a ticket whose run was rated `high` by the risk check is `high`. Each rule says why and how to lower the risk, shown as a red line under the commit. The overall risk is the highest level of the included commits. The agent's risk report adds its own risks.
- **Deployment-agent** (`deployment_agent.py`, `POST /deploy/agent {sha, task, exclude}`, tasks `summary`, `risk`, `diff`, `rollback`, `monitor`; `POST /deploy/chat {sha, messages, exclude}`). Read-only: the orchestrator role with the read-only tools, stateless, secrets redacted, and it never deploys. The brief holds the commits, their files, the fixed-rule risks, warnings, toggles and the production history (not `.mifal/prod/`, which is private to the operator). `diff` is built by git (the whole range, capped at 200 000 characters), not by the model. The rollback check lists gaps; the monitor task lists what to watch after the deploy. A failed agent run is a 502 `agent_failed`.
- **Typed confirmation.** A deploy of a commit that was not verified in a sandbox needs `confirm` to be "yes" (any case, trimmed): otherwise 422 `confirm`. The page shows an "Are you sure?" box and keeps the button disabled until "yes" is typed. A verified commit needs only the click.
- **Mark as deployed.** The deployment page has a *Mark as deployed* button for projects that need no real deploy, or after a deploy made by hand. It asks "Are you sure?" and records nothing until confirmed (`POST /deploy/mark {sha, exclude, confirm: "yes"}`; 422 `confirm` without it). It adds a `deployments` row with `source=manual` (shown as "Marked as deployed") and runs no `deploy.sh`, job, smoke or sandbox, so it works when deploys are not configured or paused; it is refused (409 `busy`) while a job or prod action runs. The screen's "follow prod" ignores manual rows, so a marked commit is not replaced by a "rollback" row when prod runs an older commit.
- **Release.** Everything between the last deployed commit and the chosen commit: its tickets, the live toggle states (from the prod toggle service, `toggles.service_of`; the *current* state in prod, not per commit; "unavailable" when the service is not set up or does not answer) and the warnings below.
- **Warnings.** `unverified` (no passed sandbox verify for exactly this commit), `partial_umbrella` (a ticket in the release has a parent umbrella and some sibling sub-tickets are not merged at or before the chosen commit), `toggle_on` (a toggle of a release ticket is already On), `high_risk` (a release ticket's run had risk `high`), `not_newer` (prod is on a commit that is not an ancestor), `toggles_unavailable`.
- **Verify** needs a sandbox (`.mifal/sandbox/<name>/`, see [sandbox.md](sandbox.md)); without one the button is disabled and the page links to the repo settings (409 `no_sandbox`; deploy still works). It uses the default sandbox, or the one picked in the list (`sandbox` in the request; 422 `unknown_sandbox`). A commit verified in any sandbox counts as verified (`verified.json` records `{sha: {job, sandbox}}`; the old `{sha: job}` shape is still read). mifal checks the commit out into a temporary detached worktree and waits for the sandbox when another job holds it (the job's phase is `waiting` and its log says who holds it). Then it runs `sandbox.sh up <sha> <worktree>`, waits for the URL to answer (any HTTP status) for up to `ready_timeout_s`, runs the smoke suite of that commit against it (the same suite as after a deploy; `toggles_base` is dropped so the sandbox never touches prod's toggles), then runs `sandbox.sh down` (which removes the sandbox's data) and removes the worktree. A failed `up` shows the summary, `logs_hint` and the output of `sandbox.sh logs`, as a failed deploy does. It passes when every smoke check passes.
- **Deploy** does not need a verify. It calls `deploy.sh deploy <sha>` (one prod action at a time; refused while all deploys are paused or a prod verify run is open). A failed deploy shows `summary`, `logs_hint` and the output of the `logs` command. On success the smoke suite runs against prod at once.
- **Rollback is never automatic.** When the post-deploy smoke fails, the job records `rollback_suggested` with `rollback_to` (the release live before), a chat notification goes out, and the screen offers a rollback that needs the release name typed to confirm.
- **Lock.** One verify or deploy per repo at a time; the screen is locked to the running job's commit. A job that was running when mifal restarted reads as `interrupted`.

`prod.yaml` fields about the sandbox: `sandbox_start`, `sandbox_url` and `sandbox_ready_timeout_s` are **no longer read** (#636). A repo that has `sandbox_start` and no `.mifal/sandbox/` gets a local sandbox `local` made from them once, when mifal opens the repo ([sandbox.md](sandbox.md), "Migration"); the keys stay in the file and can be deleted after that.

Routes under `/api/repos/{repo}/deploy`: `GET ""` (the view; `?refresh=1` fetches the default branch first), `GET /release/{sha}`, `POST /verify {sha, exclude, sandbox?}` and `POST /deploy {sha, exclude, confirm}` (202, 409 `busy`/`paused`/`not_configured`/`no_sandbox`, 422 `unknown_commit`/`confirm`/`unknown_sandbox`), `POST /agent`, `POST /chat`, `GET /jobs/{id}`, `POST /rollback {job, confirm}`, `POST /mark {sha, exclude, confirm}` (200 `DeployedCommit`).

