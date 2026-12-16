# Troubleshooting mifal (for an agent)

One section per `mifal doctor` check (the heading is the check `id`, so the anchor is `#<id>`), then the common errors. Each gives the symptom, the cause and the fix. Run `mifal doctor --json` first: its `fix` field is the command to try. Back to [install](install.md), [concepts](concepts.md), [CLI reference](cli.md).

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

## server-unreachable

Symptom: a command such as `mifal issue status` says the server is unreachable.
Cause: `mifal serve` is not running, or it listens on another port.
Fix: start `mifal serve` in the background with a log file, then poll `http://127.0.0.1:8765/api/health` with a plain GET. Pass `--url` to the command if the port is different. Read the log if it does not start.

## port-in-use

Symptom: `mifal serve` exits with an error about the port, or about another server owning this home.
Cause: another `mifal serve` (or another program) uses port 8765, or the same home.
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
