# Self-update

When a PR is merged into mifal's own `main`, the local mifal server picks it up by itself: it pulls `main` into the
checkout it runs from, rebuilds what changed and restarts. A plain update never interrupts a run and never touches local changes; **Update & restart now** stops runs gracefully and they resume.

## How it works

- **Detection.** There is no GitHub webhook (GitHub can't reach `127.0.0.1`). Every `self_update_interval_s` (default
  120 s) the server runs `git fetch origin <base>` in its own checkout. A sync pass that sees an issue close (usually a
  merged PR) triggers a check right away.
- **Which checkout.** Only the git top-level of the running `mifal` package. Other registered repos are never pulled.
  If mifal is not running from a git checkout (a normal install), self-update is unavailable and the banner says why.
- **Modes** (Settings → Self-update, `self_update` in the global settings):
  - `off`: nothing happens.
  - `notify` (default): a banner "mifal update available: N commits" with the commit subjects and an
    **Update & restart** button.
  - `auto`: does the same steps on its own as soon as it is safe.
  - It is always off with `mifal serve --reload` (as `scripts/dev.sh` runs it), because uvicorn reloads the code already.
  - **Under `mifal service`** ([service.md](service.md)) the server runs without `--reload`, so self-update works.
    The restart re-execs the same interpreter and arguments in the same process, so launchd keeps tracking it and
    `boot_id` changes; interrupted runs resume as after any restart. `mifal service stop` is a normal stop and
    does not re-exec.
- **Preconditions.** Otherwise it does nothing and the banner shows the reason:
  the checkout is on the base branch (`main`); tracked files have no uncommitted changes; local `main` has no commits
  that `origin/main` lacks; the change is a fast-forward. Only `git merge --ff-only` is used: never a reset, stash or
  checkout. Untracked files are ignored.
- **A plain update does not interrupt runs.** Applying pauses every repo's runtime (queued runs do not start; runs park at their next step boundary),
  then waits until no step is in flight and no merge stage is running (a stage rebases, waits for CI and merges; a restart would drop it)
  ("update waits for 2 running steps and 1 PR merge"). Runs parked between steps and runs waiting at a User review step are persisted and
  don't count. So: steps finish, runs park, the server restarts, the runs continue (a repo the user had paused stays paused).
  **Update now** restarts anyway (interrupted runs are recovered on start, as after Ctrl+C; a stacker restack or retarget, and a merge stage's rebase, cut off between the rebase and the push recover by themselves: the next tick or stage drops the unpushed local rebase and redoes the step). If any step fails, the
  runtimes are resumed and the error is shown.
- **Rebuild only what changed** between the old and new commit:
  - `web/package-lock.json` → `npm ci` in `web/`.
  - anything in `web/` → `npm run build` into a temporary folder, swapped into `web/dist` only on success (a failed
    build never breaks the served UI). A web-only change needs no restart; the banner asks to reload the page.
  - `server/pyproject.toml` or `server/uv.lock` → reinstall the way this install was made: `uv sync` for a project
    `.venv`, `uv tool install --editable ./server --force` for a uv tool install. If the install method can't be
    detected the update is not applied automatically and the banner gives the command.
  - anything in `server/` → restart.
- **Restart** is a re-exec. First the new code is smoke-checked in a subprocess (`python -c "import mifal.app"` with
  the same interpreter); if that fails there is no restart, the code stays pulled, the old process keeps running and
  the banner shows the error and the commit. Otherwise the server shuts down gracefully (like Ctrl+C) and `os.execv`s
  the same interpreter with the same arguments, so it works for `mifal serve` started in a terminal without a supervisor.
  Before restarting, the repos this update paused are recorded in `<MIFAL_HOME>/self-update.json`; the new process
  resumes them on start (a crash in between can't leave repos paused forever) and logs `self-update: <old> -> <new>`.
  Repos you had paused yourself stay paused.
  **What the shutdown waits for (#1365).** After the repos have stopped, the server waits for worker threads, at
  most 10 s, then goes on with the re-exec (the same limit applies to Ctrl+C: the process then ends without joining
  them). The follow-up pass (`followup_triage`) checks the runtime's stop signal between two rows and before each git
  call, and a stopped pass writes nothing, so the next start does it again. Stopping Telegram does not wait for the
  open long poll (it runs on its own daemon thread; an update it fetched comes again, because its offset was never
  confirmed). If threads are still busy after 2 s, one WARNING in `server.log` names them and the function each is
  in; one INFO line (`shutdown waited …s for worker threads since the stop request`) gives the seconds from the stop
  request to the end of the wait. Both come before the log closes. Threads left at the limit are abandoned: the
  re-exec ends them. `mifal service restart` is not affected: launchd kills the process after 5 s.
- **Update & restart now** (`restart: true`; the button in Settings → Self-update, which acts on the saved setting).
  It fetches the latest `main` first, pulls and rebuilds when there is something new (a web-only change included),
  and always restarts. It does not wait for runs: the restart is graceful (like Ctrl+C), so running runs are marked
  `interrupted` and resumed by the new process. The button asks for confirmation naming how many runs will be stopped.
  It is enabled when self-update is available (not off, not `--reload`, running under `mifal serve` from a checkout), the
  checkout is not `blocked` (on the base branch, clean, no local commits) and no update is already being applied.
  Running runs do not disable it. It is refused (409) otherwise, and when the fetch fails (never restarts onto old code
  silently).
- **Progress and reload.** While applying, `step` goes through `pausing runs`, `pulling main`,
  `installing dependencies` / `installing web packages`, `building UI`, `checking new code`,
  `restarting` (the running runs are stopped by the graceful shutdown that follows). `boot_id` is a per-process id: the page polls `GET /api/update` while restarting and reloads itself
  when `boot_id` changes (a manual Reload button appears if the server is not back after about a minute).

## API

- `GET /api/update`: `{status, mode, reason, blocker, command, behind, commits, current, target, needs_restart,
  needs_reload, running (steps in flight), merging, step, error, boot_id}`; `status` is one of `unavailable | up_to_date | available | blocked | waiting |
  applying | failed | done`.
- `POST /api/update/apply` with `{force: bool, restart: bool}`; `force` is **Update now**, `restart` is **Update & restart now**. 409 when there is nothing to apply.
- Live event `{"type": "update"}` on `GET /api/events`.

## Turning it off

Set Self-update to **Off** in Settings, or `"self_update": "off"` in the global settings. Update by hand as before:
`git pull`, `cd web && npm run build`, and restart `mifal serve` when `server/` changed.
