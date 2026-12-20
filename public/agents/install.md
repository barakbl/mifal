# Install mifal (instructions for an agent)

You are installing mifal for a person. Work through the steps in order. Run each check yourself. Hand anything that needs a person (a login, `sudo`) to them and wait. Other pages: [concepts](concepts.md), [CLI reference](cli.md), [troubleshooting](troubleshooting.md).

## 1. Check the prerequisites

Run each command. If it fails, apply the fix for the person's OS, then run the check again.

| Check | Fix on macOS | Fix on Debian or Ubuntu | Otherwise |
|---|---|---|---|
| `git --version` | `brew install git` | `sudo apt install git` | https://git-scm.com/downloads |
| `gh --version` | `brew install gh` | `sudo apt install gh` (or the vendor's apt repo) | https://cli.github.com |
| `gh auth status` | hand to the person: `gh auth login` | same | same |
| `uv --version` | `brew install uv` | the vendor's installer | https://docs.astral.sh/uv/ |
| `node --version` (20 or newer) | `brew install node` | `sudo apt install nodejs npm`, then check the version again (use the vendor's page if it is older than 20) | https://nodejs.org |
| `npm --version` | comes with node | `sudo apt install npm` | https://nodejs.org |
| `claude --version` | `brew install --cask claude-code` | the vendor's page | https://code.claude.com/docs |

Rules:

- `gh auth login` and any command with `sudo` need a person. Give them the exact command, ask them to run it, and wait. Do not run them yourself.
- Claude needs a login too. If `claude` is installed but not logged in, hand `claude auth login` to the person.
- Do not go on while a check fails.

## 2. Install

1. If `~/dev/mifal` exists, ask the person whether to use it (and `git pull` it) or to pick another folder. Do not overwrite it.
2. Otherwise run `git clone https://github.com/barakbl/mifal ~/dev/mifal`.
3. Run `cd ~/dev/mifal && scripts/install.sh`. It builds the web UI, syncs the server and writes a `mifal` command to `~/.local/bin`. It asks nothing here when you run it without a terminal, and it writes to `~/.mifal` only for the auto-merge defaults of step 4.
4. Make sure `~/.local/bin` is on PATH: run `command -v mifal`. If nothing prints, run `export PATH="$HOME/.local/bin:$PATH"` for this session, and tell the person to add that line to their shell profile.

## 3. Verify

Run `mifal doctor --json`. The output is `{schema, ok, checks[{id, ok, detail, fix, fix_needs_person, docs}]}`. It exits 1 when a check failed.

- For each check that is not ok, read `fix`. If `fix_needs_person` is false, run it. If it is true (a login, `sudo`), hand it over. `fix` is `null` when there is no command: read `detail`.
- The `server` check fails until step 6 has run, and `path` until `~/.local/bin` is on PATH: expect both here.
- Run `mifal doctor --json` again. Repeat until `ok` is true, or until the only failures need a person.
- The `repo` and `workflow` checks are about a registered repo. They can fail before step 5; run `mifal doctor --repo <id> --json` after it.
- `docs` links to the check's section in [troubleshooting](troubleshooting.md), for example [gh_auth](troubleshooting.md#gh_auth).

## 4. Ask who and what may auto-merge

mifal's merge manager is off until someone turns it on. Ask the person once, here in chat. Explain it in two lines:

- Their own tickets (their GitHub login, read with `gh api user -q .login`: tell them which) merge by themselves once the checks and reviews pass.
- PRs of other authors, and tickets of higher risk, wait for a Mark reviewed click.

Then ask: "Turn on auto-merge? Up to which level: low, low and medium (recommended), or all?" Run what they answer:

- `scripts/install.sh --auto-merge low|low,medium|all|off` in the clone (it builds again, which is fast, and saves the answer), or
- `mifal merge defaults --on --auto low,medium --author <login>` (`--off` for no; add `--dry-run` to preview).

It is saved as the default for every new board; a board's own Merge settings still win. `mifal merge defaults` prints what applies. If the person does not answer, change nothing.

## 5. Register the repo you are working in

Ask the person first: "Register `<path>` with mifal? This queues the explorer, a real agent run that costs money. I can skip it with `--no-explore`."

Only after they agree, run `mifal repo add <path>` (the top level of the git repo). Add `--no-explore` if they want to skip the explorer. Run it with `--dry-run` first if the person wants to see what it does.

## 6. Start the server

1. Start `mifal serve` in the background, with its output in a log file. For example `nohup mifal serve > ~/mifal-serve.log 2>&1 &`.
2. Poll `http://127.0.0.1:4995/api/health` with a plain GET until it answers (give it about a minute). If it never does, read the log and see [troubleshooting](troubleshooting.md#server-unreachable).
3. Give the person the URL: http://127.0.0.1:4995 (or the one `mifal serve` printed, if the port is different).

## 7. Offer, do not do

Tell the person these exist, say what each gives, and run one only if they say yes:

- `mifal service install` (macOS): a launchd agent that keeps mifal running and restarts it after a login or a crash.
- The Claude Code plugins, which they run in Claude Code:
  - `/plugin marketplace add barakbl/mifal` adds the marketplace.
  - `/plugin install mifal@mifal` lets Claude read a board, watch a run, answer its User review questions, approve, cancel or retry.
  - `/plugin install mifal-brain@mifal` gives Claude a briefing from mifal's brain (a local knowledge vault) at session start.

## 8. Report

Tell the person:

- what you installed and where (`~/dev/mifal`, the `mifal` command, the repo you registered or not),
- the URL,
- what auto-merge was set to (who, and up to which level), or that it was left off,
- anything left for them (a login, a PATH line),
- what they may want next: open the UI and triage a first issue (see [concepts](concepts.md#triage)), or run `mifal triage list`.
