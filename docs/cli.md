# The mifal command line

`mifal --help` lists every command, one line each, with the shared exit codes. Every `--help` is written for coding agents (see below); `--help-human` prints the boxed help for people.

## Help for agents

`mifal <command> --help` prints compact plain text in a terminal too: no boxes, no colour, no wrapping. The fields come in a fixed order and a field is left out when it is empty:

```
mifal issue watch N [--trace] [-r REPO] [--url URL] [--home PATH]
Print one line per change of the issue's run until it ends (exit 0 succeeded, 1 failed/cancelled).
args:
  N  int, required  Issue number.
options:
  --trace           Also print tool-call summaries (at most one line every 2 s).
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
output: text lines, one per change of the run
exit: 0 run succeeded, 1 run failed or was cancelled or the server refused the request, 4 no such repo or issue, 130 interrupted (a server that is down is retried, never an exit)
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal issue watch 42 --trace
```

- usage, then a one-sentence summary, then `args:` and `options:` (type, `required`, `default: ...` when the help does not say it).
- `output`: what the command prints; `--json` is named here where a command has it.
- `exit`: the exit codes this command uses (the table below).
- `changes`: what the command writes. `nothing (read-only)`, `local files: ...`, `GitHub: ...` or `the running server: ...`. An agent asks the person first when it is not read-only.
- `needs`: what must be true first, such as `mifal serve running`, `a registered repo` or `gh logged in`.
- `example`: one command to copy.

`mifal issue --help` (a group) lists its commands with one line each. `mifal help issue watch` prints the same as `mifal issue watch --help`. `mifal help --all` prints every command's help, and `mifal help --all --markdown` the same as Markdown (one `##` section per command; the agents' `cli.md` page is generated from it). `mifal <command> --help-human` prints the boxed Rich help.

A command declares `changes`, `needs`, `output`, `example` (and `exit`) with the `@doc(...)` decorator of `mifal/cli_help.py`, right under its `@app.command(...)` line in `cli.py`. `server/tests/test_cli_agent_help.py` walks every command and fails when one lacks a field, or when the text has an ANSI code or a box character.

## Exit codes

Shared by every command and shown in `mifal --help`:

| code | meaning |
|---|---|
| 0 | ok |
| 1 | the command ran and the result is a failure (a check failed, the run failed) |
| 2 | bad usage (Click's default) |
| 3 | mifal serve is not reachable |
| 4 | not found (repo, issue, workflow) |
| 5 | refused in this state (the server answered 409) |
| 130 | interrupted |

Changed from the earlier exits:

| situation | was | now |
|---|---|---|
| `issue`, `board`, `triage`, `merged`, `tui`: `mifal serve` not reachable | 1 | 3 |
| server answered 404 (no such issue, workflow or repo) | 1 | 4 |
| server answered 409 (`issue answer/close/extend/...` when the run is not waiting) | 2 or 1 | 5 |
| a write refused inside a mifal agent (`MIFAL_AGENT=1`) | 3 | 5 |
| `issue status`: the issue has no run yet | 1 | 4 |
| no registered repo contains the current folder | 1 | 4 |
| several registered repos contain the current folder | 1 | 2 |
| `repo remove`, `repo rename`, `smoke`: unknown repo | 1 | 4 |
| `doctor --repo`, `report time --repo`: unknown repo | 2 | 4 |
| `mifal serve` interrupted | 1 | 130 |

`mifal ui` is a hidden, deprecated alias of `mifal serve` (it prints `mifal ui is now mifal serve` to stderr and behaves the same). Plists written before the rename still run it, and self-update re-execs the same argv, so it stays; `mifal service install` rewrites a plist with `serve`.

A command's runtime imports must be listed in `[project]` dependencies in `server/pyproject.toml`; `server/tests/test_runtime_dependencies.py` checks the install.

## JSON output

`mifal deploy list` and `mifal deploy merged [--confirm yes] [--yes] [--dry-run] [--json]` (docs/prod.md, "Deploy all merged"): the first reads what the one deploy button would ship; the second deploys the newest merged commit once for every waiting ticket. It is a person's call (refused inside a mifal agent, exit 5), asks for the list it just read (a list that changed is refused), needs `--confirm yes` when mifal cannot tell what is live, and `--dry-run` only reads. `--json` ends with `{schema, ok, id, sha, tickets[]}`.

`mifal lab approve ID --no-wait` and `mifal lab no-wait ID [--off]` (a person only, each with `--dry-run` and `--json`) let one Lab experiment run without waiting for tickets; both print the warning that it now shares the usage limit with running tickets, and `lab show` / `lab list` say "does not wait for tickets" (docs/lab.md, "The gate"). Both end with `{schema, ok, id, state, version, no_wait, warnings[]}`.

`mifal lab show ID` of an Explore (#1464) prints how it ended, its report (first line: "This is exploration. Nothing here is proven."; a number no cited file holds is marked "not found in the files"), its drafts (the draft Trial's number, or the reason it is only text), what it asked for (never granted) and the path of its patch; `--patch` prints the patch, which mifal only shows and never applies; `--json` has `result{report,end_reason,drafts[],needs[],patch,refused_calls,left_out[]}` and `patch_text`.

Every command except `completion`, `serve` (and its alias `ui`), `tui` and `phone-audit` takes `--json`. `phone-audit` audits six sizes in two engines (Chromium: 360, 390, 768; WebKit: `iphone-closed`, `iphone-open`, `iphone-open-portrait`); an iPhone size asked for in `--sizes` without WebKit installed is `error: ... next: cd web && npx playwright install webkit`, exit 2 (docs/phone-audit.md). Their agent help says `json: not available: <reason>` (a shell script, a server log, a full-screen app, screenshots).

- stdout holds one JSON document, or, for a stream (`issue watch`, `service logs -f`), JSON Lines: one object per line. Nothing else is printed on stdout. Progress and warnings (for example the `mifal run` log) go to stderr.
- Every object has `"schema": 1`. A breaking change of a shape bumps it. Field names are snake_case, dates ISO 8601 UTC.
- Where `--json` already printed the server's own answer, the shape is kept and `schema` added. A server answer that is a list (`board list`, `merged`) is wrapped: `{"schema": 1, "workflows": [...]}`, `{"schema": 1, "tickets": [...]}`.
- A command with no shape of its own answers `{"schema": 1, "ok": true, "lines": [...]}`: the text it prints, one entry per line.
- An error is an object on stdout, with the exit code of the table above:

```json
{"schema": 1, "error": {"code": "server_unreachable", "message": "Cannot reach the mifal server (...)", "next": "mifal serve"}}
```

| `error.code` | exit | `next` |
|---|---|---|
| `failed` | 1 | `mifal doctor` |
| `usage` | 2 | `mifal <command> --help` (an unknown command: `mifal --help`) |
| `server_unreachable` | 3 | `mifal serve` |
| `not_found` | 4 | `mifal repo list` |
| `refused` | 5 | `mifal issue status N` (`mifal triage list` for triage) |
| `not_waiting` | 5 | `mifal issue status N` |
| `agent_refused` | 5 | `ask the person to run it` |
| `interrupted` | 130 | empty |
| `internal` | 1 | `mifal doctor` (a bug: the message is the exception) |

A command whose result is a failure keeps its document and its exit code instead (`doctor`, `smoke`, `triage apply` with skipped tickets, `issue watch` of a failed run).

| command | document |
|---|---|
| `version` | `{schema, version}` |
| `report time` | the time report: `{schema, last, repos[], phases[], tickets[], total_ms, throughput, summary}` |
| `service install/uninstall/start/stop/restart/status/logs` | `{schema, ok, lines[]}`; `logs -f`: JSON Lines `{schema, line}` |
| `run` | `{schema, ok, once}` when it ends |
| `repo add` | `{schema, ok, repo{id,name,github,path}, notes[], explore_run{ticket,seq}\|null}`; with `--create`/`--clone`: `{schema, ok, kind, folder, github, repo, steps[{id,status,error}], status}` |
| `repo list` | `{schema, repos[{id,name,state,github,path}]}` |
| `repo remove` / `repo rename` | `{schema, ok, removed}` / `{schema, ok, renamed{from,to}}` |
| `doctor` | `{schema, ok, checks[{id,ok,detail,fix,fix_needs_person,docs}]}` (see "mifal doctor --json") |
| `brain search` | `{schema, results[{path,title,snippet}]}` |
| `brain scope-notes` / `brain rebuild-usage` / `brain path` | `{schema, ok, changed[]}` / `{schema, ok, steps}` / `{schema, path}` |
| `smoke` | the smoke report plus `schema` |
| `issue status` | the server's run detail, `{schema, record{...}}`; with `--step`: the step detail |
| `issue watch` | JSON Lines: `{schema, event: "update", ticket, seq, status, at, message}` per change, then `{schema, event: "end", ticket, seq, status, at}`; exit 0 succeeded, 1 failed or cancelled, 4 not found |
| `issue answer/close/cancel/retry/extend` | `{schema, ok, ticket, seq, status}` |
| `issue accept-design` | `{schema, ok, ticket}` |
| `issue check-design` | `{schema, ok, ticket}` |
| `board list` | `{schema, workflows[...]}` |
| `board show` | the board as the server answers it, plus `schema` |
| `triage list` | the triage listing as the server answers it, plus `schema` |
| `triage set` | `{schema, ok, ticket, board, priority, labels[]}` |
| `triage apply` | `{schema, ok, applied[], skipped[{number,reason}]}` |
| `triage undo` | `{schema, ok, ticket}` |
| `lab ask` | `{schema, ok, id, state, question, cost_usd, max_usd, result{answer, plan, sides, why{}, before, warnings[], missing, ticket, reason, explore_note}, saved{id,state}\|null}`; `--dry-run`: what would be sent (docs/lab.md, "Ask in plain words") |
| `publish push` (also `publish FOLDER`) | `{schema, ok, id, issue, target, dir, url, files, bytes}`; with `--zip`: `{schema, ok, zip, files, bytes}` |
| `publish rm` | `{schema, ok, id, issue, target}` |
| `publish list` | `{schema, publishes[{id, target, issue, state, url, remove, created_at}]}` |
| `merged` | `{schema, tickets[...]}` |
| `help` | `{schema, path, help}`; `--all`: `{schema, commands[{path, help}]}` |
| `tailscale status/off/allow/disallow` | `{schema, ok, lines[]}` |

`server/src/mifal/cli_json.py` does the envelope and the errors; `cli_help.AgentCommand` adds `--json` to every command that does not declare it. `server/tests/test_cli_json.py` runs every command with `--json` and fails for a command it does not cover.

## Boards, triage and merged tickets

These talk to a running `mifal serve` (`--url` to reach another server). `--repo` defaults to the registered repo that
contains the current directory.

| Command | What it does |
|---|---|
| `mifal board list` | The workflows of the repo with their active version and card counts |
| `mifal board show [WORKFLOW] [--column ready] [--json]` | The columns of a board with their cards (no id: the only active workflow) |
| `mifal triage list [--recent] [--all-repos] [--json]` | Untriaged tickets with the stored board suggestion, or the recently triaged ones |
| `mifal triage set N --board B [--priority high] [--label L]` | Triage a ticket |
| `mifal triage apply N...` | Apply the stored suggestions |
| `mifal triage undo N` | Undo a triage while the undo window is open |
| `mifal merged [--last 10] [--repo ID] [--json]` | The latest merged tickets, newest first: PR, merge time, total time |

The write commands (`triage set/apply/undo`) are refused inside a mifal agent (`MIFAL_AGENT=1`), like `mifal issue`.

## Non-interactive use (agents and scripts)

- **No prompt without a terminal.** These commands ask before they change something that is hard to undo: `repo remove`, `service uninstall`, `issue cancel`, `issue close`, `issue accept-design` and `triage undo`. When stdin is not a terminal they fail at once, before anything is touched, with exit 2 and `error: this needs confirmation. next: add --yes`. `--yes` (`-y`) answers yes. On a terminal they ask. Nothing else prompts.
- **`--dry-run`** is on every command that changes something (`changes:` is not `nothing` in its help), except the long-lived `serve`, `ui`, `run`, `tui` and `phone-audit`. It prints what it would do, changes nothing and exits 0: text lines `dry run: would <thing>`, or with `--json` `{"schema":1,"dry_run":true,"would":[...]}`. The commands that talk to the server (`issue answer/close/cancel/retry/accept-design/check-design`, `triage set/apply/undo`) run the same argument checks, then say which request they would send and do not call the server (it may be down). The one exception is `issue answer --dry-run`: which request it sends (`reveal`, `first`, `final` or the one-step answer) depends on the answer round, so it reads the round (GET only) and prints the request it would really send; with the server down it still exits 0, prints the one-step request and a warning that the round could not be read. `brain scope-notes --dry-run` lists the notes it would change without making the pending branch.
- **Idempotent re-runs.** `repo add` on a registered path says `Repo ID is already registered at PATH; nothing to do` and exits 0 (`--json`: `{"ok":true,"already":true,"repo":{...}}`), with no explorer run. `service install` on an installed, running service says `already installed and running; nothing to change` and exits 0.
- **Errors say what next.** Every error is one line on stderr: `error: <what happened>. next: <the command or action to try>`, with the exit code of the table above. With `--json` the same text is in the error object's `message` and `next`. Examples: `error: mifal serve is not reachable at http://127.0.0.1:4995. next: mifal serve`, `error: no registered repo contains /path. next: mifal repo add /path`, `error: gh is not logged in. next: gh auth login`.
- **No traceback.** An unexpected exception prints `error: <Type>: <message>. next: mifal doctor ...` and exits 1. `MIFAL_DEBUG=1` lets the traceback through.

`server/src/mifal/cli_safe.py` holds these rules; `server/tests/test_cli_noninteractive.py` tests them.

## The owner key (#1471)

`mifal open` connects your browser as the owner: it prints a link that works once, for 5 minutes (`--print` only prints,
`--url` makes it for another address, `--dry-run` shows what it would do). It is refused inside a mifal agent (exit 5). The CLI
signs its own writing calls with `<home>/owner.key`, so run it with the same `--home` as `mifal serve`; a refused call prints
`error: the server did not accept the owner key of this home. next: ...` (exit 5). See `docs/security.md`.

## Colour

Output is coloured only on a terminal. It is plain when stdout is a pipe or a file, when `NO_COLOR` is set
(<https://no-color.org>) or when `TERM=dumb`. `FORCE_COLOR=1` turns colour on for a pipe (`NO_COLOR` still wins).
`--json` output is never coloured. There are no spinners; progress is plain lines.

## Shell completion

Completion covers commands, options and, for `--repo`, the ids of your registered repos.

### zsh

```sh
mkdir -p ~/.zfunc
mifal completion zsh > ~/.zfunc/_mifal
# in ~/.zshrc, before compinit:
fpath+=(~/.zfunc)
autoload -U compinit && compinit
```

Open a new shell. `mifal --install-completion zsh` does the same by editing `~/.zshrc` for you.

### fish

```sh
mifal completion fish > ~/.config/fish/completions/mifal.fish
```

Open a new shell; fish loads it on its own. `mifal --install-completion fish` does the same.

Regenerate the file after upgrading mifal if the commands changed.

## The full-screen app

`mifal tui` opens a terminal app (needs a real terminal and a running `mifal serve`) with three tabs:

- **Board**: the cards of one workflow, by column. `w` next board.
- **Triage**: untriaged tickets. `a` apply the suggestion, `b` pick a board, `p` cycle the priority used by `b`,
  `t` switch to recently triaged, `u` undo (on the recent list).
- **Merged**: the latest merged tickets.

`r` refreshes, `q` quits. It respects `NO_COLOR`.

## Why Python and Textual

The CLI is Python (typer) and is installed as a uv tool. The new commands reuse its server client
(`issue_client.Client`), its repo detection and the API schemas, and ship in the same install, with no second
toolchain or binary to build and update. Textual (a Python TUI framework) is imported only by `mifal tui`, so no
other command starts slower. A Rust CLI would need its own HTTP client and models kept in step with the API, and its
own install path; its faster startup does not matter for a long-lived full-screen app, and the other commands are
already quick. Textual is a normal dependency: after upgrading, reinstall the tool (`uv tool install --reinstall`).

## `mifal doctor --json`

`mifal doctor --json` prints every check and the command that fixes a failure, so an agent can loop: run doctor, apply
the fixes, run it again. It exits 0 when no check failed and 1 otherwise (a warning counts as passing).

```json
{"schema": 1, "ok": false, "checks": [
  {"id": "gh_auth", "ok": false, "detail": "gh is installed but not logged in",
   "fix": "gh auth login", "fix_needs_person": true,
   "docs": "https://mifal.app/agents/troubleshooting.md#gh_auth"}]}
```

- `fix` is a command, or `null`. `fix_needs_person: true` means a person must do it (a browser login, a password,
  a choice): hand it over, do not run it.
- Order: `git`, `gh`, `gh_auth`, `uv`, `node` (20 or newer), `npm`, `claude`, `path` (`~/.local/bin`), `mifal_home`,
  `server` (its URL is in `detail`), `port`, then `github_transport`, `sdk`, `claude_auth`, `agent_shell`, `tailscale`
  (only when on), `docker` (information only: the Lab's box needs it, nothing else does). With `--repo` the repo checks follow: `repo`, `workflow`, `disk`, `merge_tests`, `tests_in`.
- Fixes follow the OS: `brew install X` where brew exists, else `sudo apt-get install -y X` (needs a person: sudo).
- A failing check has no `fix` when the machine has neither brew nor apt-get, and for checks whose remedy is a choice in the UI (`workflow`, `disk`, `tests_in`, `merge_tests`): `detail` then holds the advice. `fix` is always a command or null, never prose.
- `server` fails when `mifal serve` is down (fix: `nohup mifal serve >/dev/null 2>&1 &`, which starts it in the background and returns). `port` fails only when another program holds the
  configured port.
- An unknown `--repo` still exits 4, with the message on stderr.

## Adding a command

Checklist for a new or changed command (the Coder and reviewer briefs carry the same list for tickets that touch the CLI):

- [ ] `@doc(changes, needs, output, example)` and `exit` in `cli.py` (`test_cli_agent_help.py` names the missing field).
- [ ] `--json` with `schema`, and the `output:` field names its shape (`test_cli_json.py`).
- [ ] The shared exit codes; `--dry-run` if the command writes.
- [ ] Errors in the one-line `error: ... next: ...` form.
- [ ] Regenerate `public/agents/cli.md` with `scripts/agent-docs.sh` (`test_site_agents.py` fails on drift).
- [ ] New concept: `public/agents/concepts.md`. New doctor check: `public/agents/troubleshooting.md` with an anchor equal to its `id`. New command Claude would use: `plugins/mifal/skills/run/SKILL.md`.

## `mifal agent stop [NAME]` (issue #1490)

Run inside a mifal agent's shell (the step's mark `MIFAL_RUN`, `MIFAL_STEP`, `MIFAL_ROOT` is in its environment). It stops programs
of the agent's own step and nothing else: found by the mark and the process tree, SIGTERM first, SIGKILL after 3 seconds. It is the
safe replacement for `pkill -f`, `killall` and `kill $(pgrep ...)`, which the Bash guard refuses because they reach other agents.
Without NAME it lists the step's programs (pid, running time, command); NAME is a pid or a word of the command. `--dry-run` stops
nothing; `--json` prints `{schema, ok, step{run, id}, dry_run, programs[{pid, command, running_s}], stopped[{pid, command, signal}]}`.
Exit 2 outside an agent step, 4 no program of the step matches, 5 (`not_yours`) NAME matches a program of another step, an agent, or
one this step did not start. It never signals the command's own parents or the agents.

## `mifal issue extend` (issue #1405)

`mifal issue extend N --minutes 60` gives the long agent step of ticket N more time; `mifal issue extend N --stop` ends it ("Stop here": the run fails as a
time limit does, the work stays in the worktree). It works while the run waits at a "More time" question and while a step
that is near its limit still runs and asks. `--minutes` is 1 to 240; the screens offer 60 and 120. `--dry-run` shows the
request and sends nothing; `--json` prints `{schema, ok, ticket, seq, status}`. Exit 5 when no step asks (the server answered
409), or the run's cost limit is reached. Only a person gives time: the command is refused inside a mifal agent
(`MIFAL_AGENT=1`, exit 5, code `agent_refused`), and so is `POST /api/repos/{repo}/issues/{number}/step-time` with the
`X-Mifal-Agent` header. The manager and a reply on GitHub cannot give time either (`docs/api/1405-step-time/openapi.yaml`).

## `mifal issue rebase` (issue #1489)

`mifal issue rebase N [--dry-run] [--json]` repairs a stacked ticket's PR whose blocker merged as a squash: it drops the commits the PR still carries from that blocker, rebases the PR's own commits onto the base branch, runs the tests of the changed files when they run here, pushes with a lease and retargets the PR. It names the case (`carried_from_merged`, `blocker_not_merged`, `nothing_carried`) and the dropped commits. `--dry-run` asks the server (read only) and prints the same without pushing. Exit 5 (nothing pushed) while the run is active, with no open PR, on a conflict (the files are named) or when the tests fail. A failed or cancelled latest run is resumed. Refused inside a mifal agent. The board card shows the same action ("Rebase onto main") for a PR in this state.


## Answer first (issue #1473)

`mifal issue pick N -a ID --why TEXT [--catch OPTION=TEXT] | --no-pick | --ask-again FACT` locks the assistant's own pick before
the owner answers; `mifal issue answer N -a ...` then stores the owner's first picks and prints every voice's pick; `mifal issue
answer N --final [-a ...]` sends the final ones. `--not-sure Q [--reason unclear|cant_choose|dont_care]` shows mifal's pick
before an answer. `answer --final` with no round, or before the picks were shown, is the old one-step answer, stored as not
measured. All are refused inside a mifal agent. See docs/autonomy.md, "Answer first".
