# Troubleshooting mifal (for an agent)

One section per `mifal doctor` check (the heading is the check `id`, so the anchor is `#<id>`), then the common errors. Each gives the symptom, the cause and the fix. Back to [install](install.md), [concepts](concepts.md), [CLI reference](cli.md).

## How doctor reports

Run `mifal doctor --json`. Each check is `{id, ok, detail, fix, fix_needs_person, docs}`:

- `ok` is false only for an `error`; a warning counts as passing.
- `fix` is a command to try, or `null`. When `fix_needs_person` is true (a login, `sudo`), hand the command to the person and do not run it.
- `docs` is the link to the section below for that `id`.
- The command exits 1 when a check failed, and 0 otherwise. `mifal doctor --repo <id>` adds the checks of one registered repo.
- The machine checks (`uv`, `node`, `npm`, `claude`, `path`, `mifal_home`, `server`, `port`) exist in the CLI `mifal doctor` only. `GET /api/doctor` does not run them, because the server must not probe itself.
- `server` and `port` probe the host and port saved in the global settings (default `127.0.0.1:4995`), not a fixed port.
- Fixes that name a folder (`mifal_home`) quote it for the shell, so you can run them as printed.

## git

Symptom: `git` is `error`: "git is not installed or not on PATH", or "is not a git repository".
Cause: git is missing, or the path given to mifal is not a git repo.
Fix: install it (`brew install git` on macOS, `sudo apt install git` on Debian or Ubuntu; `sudo` needs a person). For a folder that is not a repo, run `git init` or pass the top level of the repo.

## gh

Symptom: `gh` is `error`: "The GitHub CLI (gh) is not installed."
Cause: `gh` is not on PATH.
Fix: `brew install gh` on macOS, `sudo apt install gh` on Debian or Ubuntu, or https://cli.github.com. Then run `mifal doctor --json` again.

## gh_auth

Symptom: `gh_auth` is `error`: not logged in to GitHub.
Cause: `gh` has no login.
Fix: hand `gh auth login` to the person; it is interactive. Check with `gh auth status`.

## uv

Symptom: `uv` is `error`: "uv is not installed or not on PATH."
Cause: `uv` (the Python tool installer) is missing, or its folder is not on PATH.
Fix: the `fix` field: `brew install uv` where brew exists, otherwise the vendor's installer (https://docs.astral.sh/uv/). Open a new shell if it was just installed.

## node

Symptom: `node` is `error`: node is missing, or "is too old (20 or newer is needed)".
Cause: Node.js is not installed, or older than 20. The web UI is built with it.
Fix: `brew install node@20` on macOS. On Debian or Ubuntu the fix is `sudo apt-get install -y nodejs`, which needs a person; if apt gives a version older than 20, use https://nodejs.org. Without brew or apt-get there is no `fix`: install node by hand.

## npm

Symptom: `npm` is `error`: npm is not installed or not on PATH.
Cause: npm normally comes with node. Some Linux packages ship it apart.
Fix: install node (see [node](#node)); on Debian or Ubuntu `sudo apt-get install -y npm` (needs a person).

## claude

Symptom: `claude` is `error`: "claude is not on PATH."
Cause: the Claude Code CLI is not installed, or its folder is not on PATH.
Fix: `npm install -g @anthropic-ai/claude-code`, then open a new shell. For the login, see [claude_auth](#claude_auth).

## path

Symptom: `path` is `error`: `~/.local/bin` is not on PATH, or is set up in the shell profile but this shell does not have it.
Cause: `scripts/install.sh` puts the `mifal` command in `~/.local/bin`.
Fix: run the `fix` field. It either adds an `export PATH=...` line to `~/.zshrc` or `~/.bashrc`, or (when the line is already there) runs `exec $SHELL -l` to open a fresh login shell. For this session, `export PATH="$HOME/.local/bin:$PATH"`.

## mifal_home

Symptom: `mifal_home` is `error`: the mifal home folder (`~/.mifal`, or `MIFAL_HOME`) does not exist or is not writable.
Cause: the folder was removed, or belongs to another user.
Fix: the `fix` field: `mkdir -p '<folder>'` or `chmod u+rwx '<folder>'`. The folder is shell-quoted. If it belongs to another user, hand it to the person.

## server

Symptom: `server` is `error`: "mifal serve is not reachable at <url>."
Cause: `mifal serve` is not running, or it answers on another host and port than the global settings say.
Fix: `nohup mifal serve >/dev/null 2>&1 &`, then poll `/api/health` of the URL in `detail`. Before the first start this failure is expected. See also [server-unreachable](#server-unreachable).

## port

Symptom: `port` is `error`: "Port N is used by another program."
Cause: something other than mifal listens on the configured port.
Fix: stop that program (`lsof -i :N` names it; it needs a person's decision), or start mifal on a free port: `mifal serve --port <a free port>`. If mifal itself holds the port, the check is ok.

## github_transport

Symptom: `github_transport` is `warn`: "gh CLI (fallback: no token)".
Cause: mifal could not read a GitHub login, so it calls `gh` once per request, which is slower.
Fix: log in (see [gh_auth](#gh_auth)). It is a warning, not a blocker.

## repo

Symptom: `repo` is `error`: "No GitHub remote named origin and no repository set in settings."
Cause: the repo has no `origin` remote that points at GitHub.
Fix: `git remote add origin git@github.com:OWNER/NAME.git`, with the real owner and name (ask the person).

## sdk

Symptom: `sdk` is `error`: "claude_agent_sdk is not importable", or "no Claude CLI was found".
Cause: the server's Python environment is out of date, or the Claude Code CLI is not installed.
Fix: run `scripts/install.sh` in the clone again for the first; `npm install -g @anthropic-ai/claude-code` for the second.

## claude_auth

Symptom: `claude_auth` is `error` ("Not logged in to Claude") or `warn` ("Could not determine the Claude login status").
Cause: Claude has no login, and the server's environment has no `ANTHROPIC_API_KEY`.
Fix: hand `claude auth login` to the person, or have them set `ANTHROPIC_API_KEY` for the server. Restart `mifal serve` after that.

## agent_shell

Symptom: `agent_shell` is `warn`: "unknown (the login shell is used); SHELL is not set for the server."
Cause: the server started without `SHELL` (for example from launchd).
Fix: none needed in most cases. Start `mifal serve` from a shell that sets `SHELL`.

## docker

Symptom: `docker` says "Docker is not installed" or "installed but not running". It is always `ok`: it is information only.
Cause: only the Lab's box (`mifal lab try-box`) needs Docker. The rest of mifal never does.
Fix: none needed unless the person wants to try the box. Then hand them the install or start step (install Docker, or start Docker Desktop or OrbStack), and check with `mifal lab try-box --check-only`. Do not install or start Docker yourself.

## workflow

Symptom: `workflow` is `error`: "No workflow is active", "has no active version", or a validation error.
Cause: a repo needs one active workflow version, and its agent and check files must exist.
Fix: open the repo's Workflows page in the UI, activate a workflow (or create one from the default template), fix the errors and publish a new version. Run `mifal doctor --repo <id>` to see it.

## disk

Symptom: `disk` is `warn` or `error`: little free space.
Cause: run folders, worktrees and the web build take space.
Fix: free space on the volume that holds `~/.mifal` and the repos, then run `mifal doctor --json` again.

## tailscale

Symptom: `tailscale` is `warn`: serving on the tailnet is on, but Tailscale is not usable.
Cause: the `tailscale_serve` setting is on while Tailscale is not running or not logged in.
Fix: `mifal tailscale status` says what is wrong. Start and log in to Tailscale, or turn the setting off.

## tests_in

Symptom: `tests_in` is `warn`: "tickets test locally and in CI".
Cause: the repo's "Tests run in" setting says GitHub CI, but an override makes tickets also run the tests locally.
Fix: set Repo settings, Tests run in, to "GitHub CI", or remove the override. It is a warning, not a blocker.

## merge_tests

Symptom: `merge_tests` is `warn`: "merge tests run locally and in CI".
Cause: the repo tests in CI, but the merge stage also runs the tests locally after a rebase.
Fix: set Repo settings, Merge, Tests after a rebase, to "In GitHub CI only", or remove the override. It is a warning, not a blocker.

## fact_check_isolation

Symptom: `fact_check_isolation` is `warn`: "fact checks cannot run isolated". A fact check then ends with the result `error` and its script never starts.
Cause: fact check scripts run with no network and no access to the home folder, and writes only in their own copy. That needs `sandbox-exec` (macOS, part of the system) or `bwrap` (Linux, the package `bubblewrap`), and it must be able to start (not inside another sandbox, user namespaces allowed). There is no way to run a script without it.
Fix: on Linux install it (`sudo apt-get install -y bubblewrap`, needs a person), then run `mifal doctor` again. On macOS run mifal outside another sandbox.

## wall

Symptom: `wall` is `warn`: "the wall did not start" or "sandbox-exec / bwrap is missing". A repo whose `agent_wall` is `on` then fails its steps with `error: the step did not run, because the wall around its programs cannot start`.
Cause: the wall around the programs agents start (it closes mifal's address, mifal's home and the login folders) needs `sandbox-exec` (macOS, part of the system, cannot start inside another sandbox) or `bwrap` (Linux, the package `bubblewrap`, user namespaces allowed, kernel 6.7 or newer for Landlock). `doctor` starts it for real and tries to reach a closed port.
Not a fault: `wall` stays `ok` and says "it cannot count here: <reason>" when the wall works but the counter cannot (a Linux kernel older than 5.9, or the counter did not start). Nothing is blocked less; the run page shows no number (never 0) and `report` starts no wall. Linux 5.9 or newer counts (6.7 or newer for the wall itself).
Fix: on Linux install it (`sudo apt-get install -y bubblewrap`, needs a person) and use a newer kernel; on macOS run mifal outside another sandbox. Or set the repo's `agent_wall` to `report` or `off` in the repo settings (needs a person: it decides what agents' programs may reach). Then run `mifal doctor` again.

## leftover_programs

Symptom: `leftover_programs` is `warn`: "N programs left running", with the oldest age and the memory they hold. Test servers (`mifal serve`, `vite`, a Playwright `webServer`) that nobody uses keep memory, watch files and hold the lock of the uv cache, so `uv cache clean` waits forever.
Cause: a phone audit, a design check, a check script or an agent started them, and the step ended (a timeout, a cancel, a crash of mifal) before they were stopped. Programs that mifal started carry its mark (`MIFAL_MARK`, `MIFAL_JOB`, `MIFAL_RUN`) in their environment. Older servers without the mark (a demo started by hand or by an agent in a `/tmp/demo-*` or `mifal-*` folder) are listed as "look like a mifal test server" and are never stopped by mifal.
Fix: for the marked ones nothing: `mifal serve` stops the ones whose step or owner is gone at its start and once an hour (one line in the log and in the run's events: what, how old, how much memory). Start it if it is not running. For the listed ones without the mark, a person looks at the pids in the detail and runs `kill <pid> ...` (needs a person: mifal never stops a program it did not start).

## owner_key

Symptom: `owner_key` is `warn`: the owner key is turned off, its file is missing, or other users can read it. Or a command or the web page answers "only the owner can do this" (401).
Cause: every action that decides (start a ticket, approve, answer, merge, change a rule) needs a session opened with the owner key in `<mifal home>/owner.key`. `MIFAL_OWNER_KEY=off` turns the check off for test environments. A command that runs with another `--home` than `mifal serve` signs with the wrong key. Inside a mifal agent these actions are refused on purpose.
Fix: unset `MIFAL_OWNER_KEY` and restart `mifal serve`; `chmod 600 <home>/owner.key`; run the command with the home of the running server. For a browser run `mifal open` (needs a person: they open the link). Never read, print or copy `owner.key`.

## brain_vault

Symptom: `brain_vault` ("one brain vault") is `error`: a second brain vault holds notes the live vault lacks, or `MIFAL_BRAIN_DIR` (the environment, or `env` in `~/.claude/settings.json`) names another folder than the vault of the running service. Claude Code and `mifal brain search` then read an old vault.
Cause: the service uses `brain_dir` (else `<mifal home>/brain`); an older vault, often `<repo>/.mifal/brain`, was never moved.
Fix: remove the `MIFAL_BRAIN_DIR` line it names, then run `mifal brain import-vault <old vault>`, approve the notes on the Knowledge page, and run the same command again (it writes `MOVED.md` into the old vault). Nothing is deleted. `mifal brain path` shows the vault that counts.

## server-unreachable

Symptom: a command such as `mifal issue status` says the server is unreachable.
Cause: `mifal serve` is not running, or it listens on another port.
Fix: start `mifal serve` in the background with a log file, then poll `http://127.0.0.1:4995/api/health` with a plain GET. Pass `--url` to the command if the port is different. Read the log if it does not start.

## port-in-use

Symptom: `mifal serve` exits with an error about the port, or about another server owning this home.
Cause: another `mifal serve` (or another program) uses port 4995, or the same home.
Fix: if mifal already runs, use it (`mifal service status` on macOS). Otherwise pick another port: `mifal serve --port 8766`.

## host-or-origin-rejected

Symptom: the API answers 400 for a request with another host name, or 403 for a state-changing request from a foreign origin.
Cause: the server is local-only. It rejects unknown Host headers, and foreign Origins on state-changing requests.
Fix: call it by `127.0.0.1` or `localhost`, or by the tailnet name when tailscale serve is on. Do not send a foreign `Origin` header.

## mifal-not-found

Symptom: `mifal: command not found`.
Cause: `~/.local/bin` is not on PATH.
Fix: `export PATH="$HOME/.local/bin:$PATH"`, and add that line to the shell profile. If the file is not there, run `scripts/install.sh` in the clone again.

## stale-cli

Symptom: `mifal` fails with an import error or a missing module after the clone was updated.
Cause: the environment of the clone is older than its code (a new dependency).
Fix: run `scripts/install.sh` in the clone again (it is safe to repeat).

## claude-rate-limited

Symptom: runs fail or wait with a rate-limit or usage-limit message from Claude.
Cause: the Claude account's limit (shared by every run and every Claude Code session on it) is used up.
Fix: wait for the limit to reset, then `mifal issue retry <n> --mode resume`. Do not retry in a loop.
