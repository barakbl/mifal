# Sandboxes

A **sandbox** is a staging place on the way to production, and nothing else. It is used by the **Deploy screen**'s Verify (a commit
is smoke-tested in a sandbox before a manual deploy) and, in a later ticket, by the verify stage after a merge. Runs (Coder,
reviewers, spec-reviewer, contract tests) never use sandboxes. See also [prod.md](prod.md), "Deploy manager".

## The files

Each sandbox is a folder `.mifal/sandbox/<name>/` (name `[a-z0-9][a-z0-9-]*`, at most 40 characters, unique per repo):

| File | What |
|---|---|
| `sandbox.yaml` | `kind: local \| ssh`, `url` (may contain `{port}`; default `http://127.0.0.1:{port}`), `ready_timeout_s` (1..900, default 60), `idle` (not used yet), `env` (variable **names** only), plus kind-specific keys (kept as they are; the ssh kind adds its own) |
| `sandbox.sh` | `up <sha> <worktree>`, `down`, `status`, `logs` |
| `data/` | the sandbox's own data (database, volumes). Created by `up`, removed by `down` |

The folder is **private like `.mifal/prod/`**: it is git-excluded (`/.mifal/sandbox/` in `.git/info/exclude`) and the agent isolation
that protects `.mifal/prod/` (file tools and the Bash guard, `runtime/agent_sdk.py`) covers it too. Secret values stay in `.env`;
only names go in `env` (and in the repo's `env_allow`). The redactor hides their values in everything mifal stores.

Templates: `server/src/mifal/seeds/sandbox/local-process.sh.example` (the app runs as a process on this machine) and
`local-compose.sh.example` (Docker Compose, `down -v`). Copy one to `.mifal/sandbox/<name>/sandbox.sh` and edit its CONFIG block.

## The script contract

mifal runs `bash sandbox.sh <subcommand> [args]`. Each subcommand prints **one JSON object** on stdout (like `deploy.sh`):

```json
{"status": "ok", "url": "http://127.0.0.1:8123", "summary": "started", "logs_hint": null}
```

- `status` is `ok` or `failed`; `url` (optional) replaces the url of `sandbox.yaml` for this job; `summary` is shown to the person;
  `logs_hint` is a pointer to more output. For `logs`, the log text goes in `summary`.
- Everything else goes to stderr or a file. The last JSON object on stdout wins.
- **Failed** means: the script printed `status: failed`, printed no valid JSON object, exited non-zero (also with an `ok` object), or
  ran past its timeout (`up` 600 s, `down` 120 s, `status` and `logs` 30 s). On a timeout the whole process group is killed.
  Output goes to files, not pipes, so an app the script left running does not keep mifal waiting.
- `up <sha> <worktree>`: mifal made a detached worktree of the commit; `up` runs in it. It seeds a **fresh** database (the repo's
  seed / migrate command, inside the script) and starts the app in the background (the templates keep a pid file in `data/`). mifal
  then waits until the url answers HTTP (any status) for up to `ready_timeout_s`.
- `down`: stop everything and **remove `data/`**.
- `status`: `ok` when the app runs. `logs`: the recent output in `summary`.

Environment: the same small base as `deploy.sh` (`PATH HOME USER LANG LC_ALL TERM TMPDIR SHELL SSH_AUTH_SOCK`), the `env_allow` values
plus the names in `sandbox.yaml` `env`, and `MIFAL_SANDBOX_DIR` (the folder), `MIFAL_SANDBOX_NAME`, `MIFAL_SANDBOX_PORT` (a free port
mifal picked) and `MIFAL_SANDBOX_URL`. Every string that leaves the service is redacted.

## One job at a time, fresh data

A sandbox serves **one job at a time** (a verify from the Deploy screen, a test run, later the verify stage). A second job waits, and
its step says which job holds it ("waiting for sandbox local, held by verify job 20261211T100000Z"; the Deploy job has phase
`waiting`). A job brings the sandbox up, uses it, and always runs `down` afterwards (also after a failed `up` or failed smoke tests),
which removes the data. **Data starts fresh**: `up` runs the seed / migrate command and starts from an empty `data/`. Never production data.

## The default

One sandbox is the default. mifal looks at, in this order: `sandbox_default:<workflow>` in the repo DB (a board names its own, like
the Prod verify mode), `sandbox_default` (set by `PUT /sandboxes/default`), a sandbox called `local`, the first one by name.

## Migration

When mifal opens a repo whose `.mifal/prod/prod.yaml` has `sandbox_start` and that has no `.mifal/sandbox/` folder, it creates a local
sandbox `local` (and makes it the default):

- `sandbox.yaml` from `sandbox_url` (default `http://127.0.0.1:{port}`) and `sandbox_ready_timeout_s`;
- `start.cmd`, the `sandbox_start` command, read by the script (never pasted into it);
- `sandbox.sh`, generated: `up` runs the command with `bash -c` in the worktree, in its own process group, with `PORT` set, output in
  `data/sandbox.log`; `down` stops the group and removes `data/`; `status`; `logs`.

It runs once: the existence of `.mifal/sandbox/` is the guard, so deleting a sandbox later never brings it back. `prod.yaml` keeps its
keys but they are no longer read. A failure of the migration is logged and never stops the repo from opening.

## The Deploy screen

Verify uses the default sandbox; with two or more sandboxes a picker lists them. A commit verified in **any** sandbox counts as
verified (`verified.json` records which one). With no sandbox, `POST /deploy/verify` answers 409 `no_sandbox` ("no sandbox is
configured") and the page links to the repo settings. A failed `up` shows the summary, `logs_hint` and the `logs` output.

## API

Under `/api/repos/{repo}/sandboxes` (contract: `docs/api/636-sandboxes-api/openapi.yaml`):

- `GET ""`: every sandbox with `kind`, `url`, `default`, `status` (`idle` | `busy` | `broken`), `problems` and `last_job`.
- `GET /{name}`: one (404 `not_found`).
- `PUT /default {name}`: set the default; answers the list (404 for an unknown name).
- `DELETE /{name}`: removes the folder after a best-effort `down`; 409 `busy` while a job uses it or waits for it.
- `POST /{name}/test`: `up` on the head of the default branch, wait for ready, `down`; answers `{ok, status, summary, logs_hint, log_tail}`.
  409 `busy` while another job holds the sandbox (a test does not wait).

## Code

`server/src/mifal/sandbox.py` (service: config, default, lock, script runner, migration), `schemas/sandbox.py`,
`api/sandbox_routes.py`, `deploy_manager._verify_job`. Tests: `tests/test_sandbox.py`, `tests/test_sandbox_routes.py`,
`tests/test_deploy_manager.py`.
