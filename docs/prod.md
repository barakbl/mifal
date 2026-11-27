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
(even through a read-only directory), the Bash guard denies any command that names `.mifal/prod`, and the folder is
added to the repo's `.git/info/exclude` (`/.mifal/prod/`) when mifal sets up the repo's worktrees and when the
Production section loads.

## Release log

mifal keeps `.mifal/runtime/prod/releases.json` (git-ignored, the last 200 entries): action (`deploy`, `rollback`,
`restore`, `dry_run`), release, sha, `db_revision`, time, result and the ticket and run that caused it.

## Production section (repo settings)

- Setup missing: the problems found and the setup steps. A repo without `.mifal/prod/` reports `prod: none`.
- Configured: the prod URL, the live release from `current`, and the release log.
- **Dry run**: runs `deploy.sh deploy <sha> --dry-run` and shows the output.
- **Restore DB backup**: runs `deploy.sh restore-backup <release>`. It overwrites the production database, so the dialog
  asks you to type the release name, and the server refuses the request unless `confirm` equals the release.

Deploy and rollback are not started from the UI; `ProdService` (`server/src/mifal/prod.py`) exposes them for the workflow
stages that follow.

## API

Under `/api/repos/{repo}/prod`:

| Route | Meaning |
|---|---|
| `GET /prod` | `{prod: "none"\|"configured", problems, setup_steps, url, current, history}` |
| `GET /prod/history` | The release log, newest first |
| `POST /prod/dry-run` `{sha}` | Dry run; `{result, entry}` |
| `POST /prod/restore` `{release, confirm}` | Restore the DB backup; 422 unless `confirm == release` |

`sha` must match `^[0-9a-f]{7,40}$` and `release` `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`. Only one production action runs per
repo at a time (409 otherwise).

## Agent isolation is best-effort for Bash

File tools (Read, Write, Edit, Glob, Grep) resolve the path and deny anything under `.mifal/prod/`. The Bash guard is a text check on the command: it denies `.mifal/prod`, climbing out of the worktree (`../..`, `cd ..`, `$PWD/..`) and globs under `.mifal/`. A determined shell command could still find another way, so for hard isolation keep secrets in `.mifal/.env` (not in `deploy.sh`) and run agents in a sandbox.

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
