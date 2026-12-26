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

## The verify stage

After a merge, when the repo has a sandbox, the verify run (`docs/prod.md`, "After merge: the verify run") first smoke-tests
the merged commit in the board's sandbox (the board's choice, else the default), then deploys prod:

1. `sandbox`: `up <merged sha>` on a checkout of the commit, wait until the app answers.
2. `sandbox_smoke`: `run_smoke` against the sandbox URL with the node's suites (both toggle passes with a feature toggle).
   `toggles_base` is dropped. `sandbox_down` follows in every outcome and the sandbox is released.
3. Passed: deploy prod (with **Ask before deploy**, the run parks now and shows the result; it goes live with the next **Deploy all merged**, see docs/prod.md; the leader of that deploy is the run of the newest commit, so it is the sandbox of that commit that counts), smoke prod, outcome.
   The release log entry records the sandbox and `sandbox_result` (`passed`, `deployed_anyway` or `without_sandbox`).

A resumed run does not repeat a sandbox smoke that passed for the same commit (`verify.sandbox.passed_sha`).

**Holds.** Prod is never deployed silently after a sandbox problem: the run is `waiting` (needs input), you are notified once,
and the card sits in the Sandbox column with the reason, the failed checks and the log tail.

| Hold | Meaning | Actions |
|---|---|---|
| `smoke_failed` | The app runs, a check failed | **Deploy anyway** (type "yes"), **Fix run**, **Stop** |
| `cannot_start` | SSH down, Docker missing, a broken `sandbox.sh`, the URL never answers | **Repair with the wizard** then **Retry**, **Deploy without the sandbox** (type "yes"), **Stop** |
| `crash` | `up` failed and the logs hold a traceback: a code error | the `cannot_start` actions and **Fix run** |

**Deploy anyway** and **Deploy without the sandbox** are refused (409 `not_applicable`, with the blocker named) when the commit contains a rolled-back
change: its revert PR is still open, or its revert is not in the commit. Rolled-back code is never deployed again by a
sandbox decision either.

**Fix run** is the existing single automatic fix run with the sandbox report as feedback; **Stop** ends the run `failed` with
`sandbox_failed` (the task goes to Failed). Neither touches prod. Answer with
`POST /api/repos/{repo}/runs/{ticket}/{seq}/sandbox-decision` (`docs/api/639-sandbox-decision/openapi.yaml`).

## Settings section

Repo settings have a **Sandboxes** section, placed before Production. Each sandbox shows its name, Local or SSH, URL,
a Default chip and a status: the last Test (or setup proof) as "Passed: ..." or "Failed: <reason>", "Never run",
or the problem of a broken sandbox. Actions: **Test**, **Edit**, **Make default** (not on the default), **Remove**
(after a confirm) and **Repair**; on a phone (below 768 px) they sit in an overflow menu. With no sandbox the section
says "No sandbox yet", with **Add a sandbox** and a note that the Deploy screen's Verify and the verify stage need one.
The last test of a sandbox is kept in `.mifal/runtime/sandbox-last/<name>.json` (`SandboxView.last_test`).

## Setup wizard

**Add a sandbox** (or Edit / Repair of an existing one) opens a wizard:

1. **Local or SSH?** and the name. For SSH the wizard asks for the host details (host, user, ports, key path, remote
   folder, remote app port) and offers **Check access** and **Check the host** (the #638 endpoints below, including the
   confirm-gated `~/.ssh/config` block). The details are the person's: the agent's reply never changes `kind` or `ssh`.
   The proof checks the access first, then runs over ssh like any other; Apply writes them into `sandbox.yaml`.
2. **Explore.** A read-only agent (like the production wizard: at most 12 turns, 5 minutes, $0.50; run files under
   `.mifal/runtime/sandbox-setup`, the last 20) reads the Dockerfile, compose files, Makefile, package scripts, the
   how-to-run notes, `.env.example`, health routes and seed / migration commands, and drafts the whole sandbox: the
   template (`process` or `compose`), `sandbox.sh` (a `process` draft may give only `start.cmd` and mifal's process
   script is used), `url`, `ready_timeout_s`, the variable **names** (`env`), the seed command and extra files, each
   choice with a one-line reason. The agent never reads the sandbox or production folders; Repair and Edit put the
   existing files (read by the server) and the last failure in its brief.
3. **Proof.** mifal (the server, not the agent) writes the draft to a temporary folder, runs `up` on the head of the
   default branch, waits for the URL, runs the repo's `smoke/` checks if it has any, and always runs `down`. It runs on
   a background thread (one proof at a time per repo) and the result, with the log tail, is polled. `.mifal/sandbox/` is
   not touched.
4. **Apply.** The draft and the proof result are shown side by side (stacked at 360 px). Apply is offered after a passed
   proof, or after "Apply without a passing proof". The chat is only for corrections ("the app listens on 8080");
   each reply redrafts and clears the proof. Apply is done by the server: it writes `sandbox.sh` (executable),
   `sandbox.yaml`, `seed.cmd` and the extra files, adds the names to `env_allow` (at most 50), git-excludes the folder
   and makes the sandbox the default if it is the first. An existing sandbox needs `overwrite` (the UI asks first); its
   `data/` and any `sandbox.yaml` keys the draft does not know (an SSH host) are kept. 409 `busy` while a job holds it.

Secret values are never collected: a draft that contains an allowed value is refused (422), the reply and draft are
redacted, and the wizard tells you which names to put in `.env`.

## API

Under `/api/repos/{repo}/sandboxes` (contract: `docs/api/636-sandboxes-api/openapi.yaml`):

- `GET ""`: every sandbox with `kind`, `url`, `default`, `status` (`idle` | `busy` | `broken`), `problems` and `last_job`.
- `GET /{name}`: one (404 `not_found`).
- `PUT /default {name}`: set the default; answers the list (404 for an unknown name).
- `DELETE /{name}`: removes the folder after a best-effort `down`; 409 `busy` while a job uses it or waits for it.
- `POST /{name}/test`: `up` on the head of the default branch, wait for ready, `down`; answers `{ok, status, summary, logs_hint, log_tail}`.
  409 `busy` while another job holds the sandbox (a test does not wait).

Wizard (contract: `docs/api/637-637-sandbox-setup-api/openapi.yaml`):

- `POST /setup/chat {messages, draft, repair?}` -> `{reply, draft, ready}`; 502 when the agent fails.
- `POST /setup/proof {draft}` -> the job (`{id, state: running|passed|failed, phase, summary, log_tail, smoke}`);
  409 `busy` while another proof runs, 422 for a draft that cannot be written. `GET /setup/proof/{job_id}` -> the job.
- `POST /setup/apply {draft, overwrite}` -> `{written, env_allow, default}`; 409 `exists` without `overwrite`.

## Remote sandboxes (ssh)

A sandbox with `kind: ssh` runs on another machine, through the same `sandbox.sh` contract. The script still runs **on this
machine** and drives the host with `ssh`.

### Access: no keys stored

mifal never stores or reads private keys or passwords. `sandbox.yaml` names a host: an alias of `~/.ssh/config`, or `host` plus
`user`, `ssh_port` and `identity_file` (a **path**). Authentication goes through your ssh-agent (`SSH_AUTH_SOCK` is in the
script's base environment, and so is `HOME`, so `~/.ssh/config` applies). Every ssh call runs in batch mode
(`-o BatchMode=yes -o ConnectTimeout=10`): it never prompts, so a missing key fails fast instead of hanging a run.
`host`, `user` and `identity_file` must not start with `-` or contain whitespace (nothing can become an ssh option).
There is no `StrictHostKeyChecking` override: an unknown host fails the access test with "run `ssh <host>` once and accept the key".

```yaml
kind: ssh
host: staging            # alias from ~/.ssh/config (or a host name)
user: deploy             # optional
ssh_port: 22             # optional
identity_file: ~/.ssh/id_ed25519   # optional, a path only
remote_dir: ~/mifal-sandbox/app    # ~/x or an absolute path with two or more parts, never / or ~
remote_port: 8000        # the port the app listens on, on the host
tunnel: true             # default; false: `url` is a direct URL (no {port})
min_disk_mb: 2048        # the prerequisite check wants this much free space
ready_timeout_s: 90
```

### The script

Templates: `seeds/sandbox/ssh-process.sh.example` (a plain process on the host) and `ssh-compose.sh.example` (Docker Compose
on the host). In addition to the local variables the script gets `MIFAL_SANDBOX_HOST` (`user@host` when a user is set),
`MIFAL_SANDBOX_SSH_OPTS` (space-separated ssh options), `MIFAL_SANDBOX_REMOTE_DIR`, and `MIFAL_SANDBOX_PORT` = the **remote** port
(the app listens there) and `MIFAL_SANDBOX_LOCAL_PORT` = the tunnel's local port.

- `up <sha> <worktree>`: removes `<remote_dir>/data`, ships the commit into `<remote_dir>/src`, runs `SEED_CMD` there with `DATA`
  set, starts the app in its own process group (process) or `docker compose -p mifal-sb-<name> up -d --build` and the seed command
  in the service (compose). Shipping (`SHIP`): `git` fetches the sha on the host (cloning `REPO_URL` first when `src/` has no
  checkout), `rsync` copies the worktree, `auto` uses git when `REPO_URL` is set and the fetch works, else rsync.
- `down`: stops the app (or `docker compose down -v`) and removes `data/`. `src/` stays on the host so the next fetch is fast
  (delete the folder by hand to reclaim the space). `status` and `logs` as for local sandboxes.

### Reaching the app

By default mifal opens `ssh -N -L <local port>:127.0.0.1:<remote port> -o ExitOnForwardFailure=yes <host>` after `up` succeeded and
before it waits for the app: the app is at `http://127.0.0.1:<local port>` and needs no exposure. The tunnel is its own process
group; `bring_down` closes it after `down`, also when `up` or `down` failed. With `tunnel: false` the `url` in `sandbox.yaml` (for
example a Tailscale name) is used and no tunnel is opened.

### Host prerequisites and `~/.ssh/config`

The setup wizard checks over ssh, with one read-only script, what the sandbox needs: git or rsync (by `SHIP`), Docker and Compose
(compose template only), the remote port free, the remote folder creatable and `min_disk_mb` free. It lists what is missing with the
command that fixes it. **mifal never runs that command and never installs or changes anything on the host**: the proof run shows
when it is ready. If the alias is unknown to ssh the wizard shows the `Host` block first; `~/.ssh/config` is appended only after
you confirm (`confirm: true`), never for an alias that exists, with the file created `0600`. A key path may be in the block;
no key material is ever read.

Endpoints (the host is checked before the sandbox exists, so the bodies carry the spec, not a name; contract
`docs/api/638-ssh-sandboxes-api/openapi.yaml`): `POST /sandboxes/ssh/access`, `/ssh/prerequisites`, `/ssh/config-block` (preview)
and `/ssh/config-block/write` (422 without `confirm: true`, 409 `exists`). `POST /{name}/test` checks the access first and shows its hint.

## Code

The wizard: `sandbox_setup.py` (prompt, chat, proof job, apply), `schemas/sandbox_setup.py`; web
`features/settings/SandboxesSection.tsx` and `SandboxSetupWizard.tsx`. Tests: `tests/test_sandbox_setup.py`,
`SandboxesSection.test.tsx`, `SandboxSetupWizard.test.tsx`.


`server/src/mifal/sandbox.py` (service: config, default, lock, script runner, migration), `sandbox_ssh.py` (access, prerequisites,
tunnel, ssh config), `schemas/sandbox.py`, `schemas/sandbox_ssh.py`,
`api/sandbox_routes.py`, `deploy_manager._verify_job`, `sandbox_smoke.py` (the smoke of one commit, shared), `runtime/verify.py`
(the verify stage), `schemas/verify_sandbox.py`. The fake ssh host for tests: `tests/ssh_helpers.py`, `tests/test_sandbox_ssh.py`. Tests: `tests/test_sandbox.py`, `tests/test_sandbox_routes.py`,
`tests/test_deploy_manager.py`, `tests/test_verify_sandbox.py`.
