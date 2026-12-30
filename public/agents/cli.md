# mifal commands

## mifal

```text
mifal [--help-human] COMMAND [ARGS]...
mifal: a factory that builds and manages AI workflows.
commands:
  version              Print the version.
  serve                Serve the API and the built UI for every registered repo.
  run                  Run the workflow engine headless (no UI) for all repos, or --repo ID: sync GitHub, run Ready issues, open PRs.
  phone-audit          Audit every page at 360, 390, 768 px and the iPhone Duo sizes (closed 466, open 951, turned 669), light and dark (docs/phone-audit.md); open the contact sheet.
  doctor               Check that this machine (and with --repo, that repo) is ready to run workflows.
  smoke                Smoke-check the deployed service of a repo: API checks and headless flows against its prod URL.
  merged               List the latest merged tickets, newest first: PR, when it merged and how long it took.
  completion           Print the tab-completion script for a shell (zsh or fish); docs/cli.md has the install steps.
  tui                  Open the full-screen app: board, triage and merged tickets (needs `mifal serve` running).
  help                 Print the agent help of a command, or of every command with --all.
  open                 Connect your browser to mifal as the owner.
  repo add             Register a repo (seeds <repo>/.mifal/ and starts exploring it unless --no-explore).
  repo list            List registered repos.
  repo remove          Unregister a repo (its files, including .mifal/, are left untouched).
  repo rename          Change a repo's id.
  brain search         Full-text search of the merged notes; with --repo only its folder, topics/ and index.md are searched.
  brain scope-notes    Give `paths` to the notes that cite code, on the pending branch (approve them like any librarian change).
  brain rebuild-usage  Recompute the note usage counters (shown, opened, cited) from the step folders' brain.json and traces.
  brain path           Print the brain folder: the running service's vault, else $MIFAL_BRAIN_DIR, else the brain_dir setting, else <mifal home>/brain.
  brain remember       Save an owner's decision to the brain in one line.
  brain import-vault   Copy the merged notes the live vault lacks (by path, then by title) to its pending branch, to approve like any librarian change; copy the session notes to raw/sessions/.
  issue status         Print the latest run of an issue: status, steps and, when waiting, the review's questions.
  issue watch          Print one line per change of the issue's run until it ends (exit 0 succeeded, 1 failed/cancelled).
  issue answer         Answer the User review a run waits at.
  issue pick           Lock your own pick before the owner answers (the third voice of a question).
  issue extend         Give the step a run waits at more time, or stop it.
  issue close          Close the review a run waits at ("nothing to do") and the issue.
  issue cancel         Cancel the issue's active run.
  issue retry          Retry the issue's last run.
  issue send-back      Send the issue back to the Coder for one more round: a new run on the same branch and PR, with a full retry budget.
  issue rebase         Move the issue's PR onto the base branch and drop the commits it carries from a merged blocker.
  issue accept-design  Accept a design umbrella as it is, without its design acceptance passing: it is closed with the reason.
  issue check-design   Run the design acceptance of a design umbrella again: the repo's own screenshot tests, compared with the design.
  idea add             Capture an idea.
  idea list            List the ideas of the repo, newest first (closed ones only with --closed).
  idea note            Add a note to an idea.
  idea show            Show one idea: its state, links, cost and brief.
  idea brief           Read an idea's brief or save a new version of it.
  idea close           Close an idea.
  idea reopen          Reopen a closed idea.
  idea link            Link an idea to a URL, a ticket or another idea.
  idea triage          Move an idea to Triage: GitHub issue(s) from the brief, images attached, a link back, open questions kept open.
  idea suggest         Surprise me: three grounded feature ideas (small, medium, bold), each checked by a separate critic.
  idea take            Keep a Surprise me card as an idea (Idea), or keep it and start its run (Idea + run).
  idea reject          Not this: turn a Surprise me card down (a Closed idea, never proposed again).
  report time          Where the time goes: per merged ticket, the time in each phase, with totals, medians and throughput.
  board list           List the workflows of the repo, each with its active version and card counts.
  board show           Show a workflow's board: its columns with the cards in each.
  triage list          List the tickets waiting for triage, with the stored board suggestion.
  triage set           Triage a ticket: send it to a board with a priority and labels.
  triage apply         Apply the stored suggestion (board, normal priority, no labels) of one or more tickets.
  triage undo          Undo the triage of a ticket (while the undo window is open).
  challenger list      List the Challenger's challenges, newest first.
  challenger show      Show one challenge with its evidence and everything that happened to it.
  challenger accept    Accept the proposal of a challenge that waits for your call.
  challenger undo      Mark an applied change as undone (the offer after "did not work").
  challenger dismiss   Dismiss a challenge with a reason.
  challenger allow     Allow one thing a look asked for (one web page, or more budget for the second look).
  challenger deny      Deny one thing a look asked for.
  agent stop           Stop a program you started, or list them.
  lab list             List the Lab's experiments, newest first, with how many Trials (confirmatory research) were counted and how many false results to expect.
  lab bench            Show which old tickets a Planner Trial can replay (the pool), how often they were used, and why other runs cannot be used.
  lab blocks           List the blocks a Lab experiment is made of: what can be replayed, what can be changed and what can be counted.
  lab show             Show one experiment: its plan, what is known before it, its state and what happened to it.
  lab new              Start a draft from a YAML file or a replication of a counted Trial.
  lab check            Try one case of a draft bring-your-own test on both sides in the box, before anything is approved.
  lab ask              Ask in plain words: an agent drafts the test, or says which block is missing, or why it cannot be tested.
  lab edit             Change a draft, submit it, or make a new version.
  lab pdf              Write one experiment as a PDF: the page of the Lab as it is now, light, with every stage open.
  lab approve          Approve a waiting experiment: it starts and its plan is locked (pre-registration).
  lab no-wait          Let a running or paused experiment go on without waiting for tickets, or (--off) wait for them again.
  lab stop             Stop an experiment with a reason.
  lab decide           Decide what to do with a counted experiment.
  lab try-box          Try the Lab's box: start one locked Docker container, prove it is locked, let one agent do a small task whose tools work only inside it, and remove it.
  service install      Write the launchd agent and load it (safe to run again).
  service uninstall    Stop the agent and remove its plist.
  service start        Load the agent (says who owns the home when another server runs).
  service stop         Unload the agent.
  service restart      Restart the server.
  service status       Running or not, pid, uptime, URL, version and whether self-update is available.
  service logs         Show the tail of <home>/logs/service.log.
  publish push         Publish a folder of static files to <publish dir>/<path>/ through the publish workflow, or write a ZIP of it.
  publish rm           Unpublish <publish dir>/<path>/ through the publish workflow.
  publish list         The publishes of the repo: target, state, URL and issue.
  tailscale status     The tailnet URL, mifal's serve entry and who is allowed in.
  tailscale off        Remove mifal's serve entry and turn the setting off (other serve entries stay).
  tailscale allow      Let another Tailscale login in (besides the node owner).
  tailscale disallow   Remove a login added with `mifal tailscale allow`.
  merge defaults       Show or set who and what may auto-merge on every new board (a board's own rules win).
  deploy list          Show the merged tickets that wait for a deploy, what is live and what the next deploy would put live.
  deploy merged        Deploy all merged tickets once: the newest commit goes live and every waiting ticket with it.
exit codes (every command):
  0    ok
  1    the command ran and the result is a failure (a check failed, the run failed)
  2    bad usage
  3    mifal serve is not reachable
  4    not found (repo, issue, workflow)
  5    refused in this state (the server answered 409)
  130  interrupted
--json (every command but completion, serve, tui, phone-audit): one JSON document on stdout, "schema": 1 in it;
  an error is {"schema": 1, "error": {"code", "message", "next"}} with the exit code above (docs/cli.md)
more: mifal help --all prints every command's help; mifal COMMAND --help-human prints the boxed help for people
tab completion: mifal completion zsh|fish
```

## mifal version

```text
mifal version [--json]
Print the version.
options:
  --json    Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: the version number, one line; --json: {schema, version}
exit: 0 ok
changes: nothing (read-only)
example: mifal version
```

## mifal serve

```text
mifal serve [--host HOST] [--port INT] [--open/--no-open] [--reload] [--tailscale] [--home PATH]
Serve the API and the built UI for every registered repo.
options:
  --host            str   Bind host (default: global settings, 127.0.0.1).
  --port            int   Bind port (default: global settings, 4995).
  --open/--no-open        Open the browser.
  --reload                Auto-reload on code changes (dev).
  --tailscale             Also reach mifal over your tailnet (tailscale serve, port 8443; saved as a setting).
  --home            path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
json: not available: it runs the server and logs until interrupted
output: text: the URL, then the server log until interrupted
exit: 0 stopped, 1 another server owns this home or tailscale failed, 2 bad usage, 130 interrupted
changes: local files: <home>/server.json and logs; starts the server and may save the tailscale setting
example: mifal serve --open
```

## mifal run

```text
mifal run [-r REPO] [--once] [--timeout TIMEOUT] [--home PATH] [--json]
Run the workflow engine headless (no UI) for all repos, or --repo ID: sync GitHub, run Ready issues, open PRs.
options:
  -r, --repo  str, repeatable  Repo id (repeatable; default: all).
  --once                       Process the queue until empty, then exit.
  --timeout   float            With --once: give up waiting after this many seconds.; default: 7200.0
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                       Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: one log line per event; --json: {schema, ok, once} when it ends (the log lines go to stderr)
exit: 0 ok, 1 nothing to run or timed out, 130 interrupted
changes: local files and GitHub: runs the workflow engine (worktrees, branches, PRs, run state)
needs: a registered repo, gh logged in, Claude credentials
example: mifal run --once --repo owner-name
```

## mifal phone-audit

```text
mifal phone-audit [--url URL] [--route ROUTE] [--web-dir PATH] [--no-open] [--json] [--out PATH] [--sizes SIZES] [--themes THEMES]
Audit every page at 360, 390, 768 px and the iPhone Duo sizes (closed 466, open 951, turned 669), light and dark (docs/phone-audit.md); open the contact sheet.
options:
  --url      str              Audit a running app (no seed, report only) instead of the fake server.
  --route    str, repeatable  Only this route pattern, e.g. '/r/:repo' (repeatable).
  --web-dir  path             The web/ folder of a mifal checkout.
  --no-open                   Do not open the contact sheet.
  --json                      Print the failures as JSON.
  --out      path             Write the screenshots and report to this folder (own port and home).
  --sizes    str              Only these sizes, by width or name: 360, 390, 768 (Chromium) and iphone-closed, iphone-open, iphone-open-portrait (WebKit; 466, 951, 669), e.g. 360,iphone-open.
  --themes   str              Only these themes, e.g. light,dark.
json: not available: it writes screenshots; its own --json is not part of this contract
output: text lines; --json: one JSON object
exit: 0 ok, 1 the audit broke, 2 bad usage or an iPhone size asked for without WebKit installed
changes: local files: screenshots and a report under --out or a temp folder; opens the contact sheet unless --no-open
needs: mifal's web/ folder and Playwright
example: mifal phone-audit --no-open --json
```

## mifal doctor

```text
mifal doctor [-r REPO] [--home PATH] [--json]
Check that this machine (and with --repo, that repo) is ready to run workflows.
options:
  -r, --repo  str   Also check this repo.
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: one line per check, with a fix line for each failing one; --json: {schema, ok, checks: [{id, ok, detail, fix, fix_needs_person, docs}]}
exit: 0 all checks pass, 1 a check failed, 4 no such repo
changes: nothing (read-only)
example: mifal doctor --json
```

## mifal smoke

```text
mifal smoke -r REPO [--ticket TICKET] [--toggle TOGGLE] [--out PATH] [--json] [--dry-run] [--home PATH]
Smoke-check the deployed service of a repo: API checks and headless flows against its prod URL.
options:
  -r, --repo  str, required  Registered repo id (its prod.yaml and smoke/ folder are used).
  --ticket    str            Ticket number: adds smoke/tickets/<n>.spec.ts.
  --toggle    str            Toggle under test: base pass Off, feature pass Testers.
  --out       path           Output folder (default: <repo>/.mifal/runtime/smoke/<time>).
  --json                     Print the report as JSON.
  --dry-run                  Print what it would do and change nothing.
  --home      path           mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text; --json: the smoke report plus schema
exit: 0 ok, 1 a check failed, 4 no such repo
changes: local files: a report folder under <repo>/.mifal/runtime/smoke; calls the repo's deployed service
needs: a registered repo with prod.yaml
example: mifal smoke --repo owner-name --json
```

## mifal merged

```text
mifal merged [-n INT] [-r REPO] [--json] [--url URL] [--home PATH]
List the latest merged tickets, newest first: PR, when it merged and how long it took.
options:
  -n, --last  int              How many tickets.; default: 10
  -r, --repo  str, repeatable  Repo id (repeatable; default: all repos).
  --json                       Print the raw JSON instead of formatted text.
  --url       str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: {schema, tickets[{ticket,title,url,merged_at,...}]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing (read-only)
needs: mifal serve running
example: mifal merged --last 5 --repo owner-name
```

## mifal completion

```text
mifal completion SHELL
Print the tab-completion script for a shell (zsh or fish); docs/cli.md has the install steps.
args:
  SHELL  str, required  zsh or fish.
json: not available: it prints a shell script, not data
output: the shell script on stdout
exit: 0 ok, 2 bad usage
changes: nothing (read-only)
example: mifal completion fish > ~/.config/fish/completions/mifal.fish
```

## mifal tui

```text
mifal tui [-r REPO] [--url URL] [--home PATH]
Open the full-screen app: board, triage and merged tickets (needs `mifal serve` running).
options:
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
json: not available: it is a full-screen terminal app
output: a full-screen app
exit: 0 ok, 1 no terminal, 3 mifal serve not reachable, 4 no such repo
changes: the running server, as the person drives it in the app
needs: mifal serve running, a terminal (TTY)
example: mifal tui
```

## mifal help

```text
mifal help [COMMAND......] [--all] [--markdown] [--json]
Print the agent help of a command, or of every command with --all.
args:
  COMMAND......  str, repeatable  The command path, e.g. `issue watch` (default: the command list).
options:
  --all         Print the agent help of every command.
  --markdown    With --all: Markdown, one section per command.
  --json        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text; --markdown: Markdown; --json: {schema, path, help} or, with --all, {schema, commands[{path, help}]}
exit: 0 ok, 2 bad usage, 4 no such command
changes: nothing (read-only)
example: mifal help --all --markdown
```

## mifal open

```text
mifal open [--print] [--dry-run] [--url URL] [--home PATH] [--json]
Connect your browser to mifal as the owner.
options:
  --print          Only print the link; do not open the browser.
  --dry-run        Print what it would do and change nothing.
  --url      str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: the link; --json: {schema, url, expires_at}
exit: 0 ok, 3 mifal serve not reachable, 5 refused (inside a mifal agent, or the owner key is not accepted)
changes: the server: makes a one-time code (5 minutes, one use); opens your browser at the link
needs: mifal serve running; not inside a mifal agent
example: mifal open --print
```

## mifal repo add

```text
mifal repo add PATH [--id ID] [--name NAME] [--explore/--no-explore] [--create] [--clone CLONE] [--owner OWNER] [--public/--private] [--description DESCRIPTION] [--seed-design] [--dry-run] [--home PATH] [--json]
Register a repo (seeds <repo>/.mifal/ and starts exploring it unless --no-explore).
args:
  PATH  path, required  Path of the git repo (its top level); with --create the folder to publish, with --clone the target folder.
options:
  --id                    str   Repo id (default: slug of the folder name).
  --name                  str   Display name; with --create the GitHub repo name (default: the folder name).
  --explore/--no-explore        Queue the explorer agent run (a real agent run).
  --create                      Turn the folder into a new GitHub repo (needs --owner).
  --clone                 str   Clone this GitHub repo (owner/name or URL) into PATH (empty or new).
  --owner                 str   With --create: the GitHub user or org that owns the repo.
  --public/--private            With --create: the repo visibility (default private).
  --description           str   With --create: the GitHub repo description.
  --seed-design                 With --create: seed the design workflow.
  --dry-run                     Print what it would do and change nothing.
  --home                  path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines, the last says what auto-merge applies to the new repo's boards (it does not ask; change it with `mifal merge defaults`); --json: {schema, ok, repo{id,name,github,path}, notes[], explore_run{ticket,seq}|null, merge_defaults}; with --create/--clone: {schema, ok, kind, folder, github, repo{id,name,github,path}, steps[{id,status,error}], status}
exit: 0 ok (also when already added), 1 cannot add or a step failed (run it again to resume), 2 bad usage, 4 not found, 5 refused (already added, inside another repo, folder not empty)
changes: local files: seeds <repo>/.mifal/ and the registry; queues an explorer agent run unless --no-explore. --create makes a GitHub repo from the folder (git init, gh repo create, first push); --clone clones one into it
needs: a git repo, or for --create/--clone an authenticated gh (gh auth login) and network
example: mifal repo add . --no-explore  |  mifal repo add ~/dev/idea --create --owner me --dry-run  |  mifal repo add ~/dev/x --clone me/x
```

## mifal repo list

```text
mifal repo list [--home PATH] [--json]
List registered repos.
options:
  --home  path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text table: ID NAME STATE GITHUB PATH; --json: {schema, repos[{id,name,state,github,path}]}
exit: 0 ok
changes: nothing (read-only)
example: mifal repo list
```

## mifal repo remove

```text
mifal repo remove ID [-y] [--dry-run] [--home PATH] [--json]
Unregister a repo (its files, including .mifal/, are left untouched).
args:
  ID  str, required
options:
  -y, --yes        Answer yes to the confirmation (needed without a terminal).
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, removed}
exit: 0 ok, 1 cannot remove, 2 needs --yes (no terminal), 4 no such repo
changes: local files: removes the repo from the registry (its files stay)
example: mifal repo remove owner-name --yes
```

## mifal repo rename

```text
mifal repo rename ID NEW [--dry-run] [--home PATH] [--json]
Change a repo's id.
args:
  ID   str, required
  NEW  str, required
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, renamed{from,to}}
exit: 0 ok, 1 cannot rename, 2 bad usage, 4 no such repo
changes: local files: changes the repo id in the registry
example: mifal repo rename old-id new-id
```

## mifal brain search

```text
mifal brain search QUERY [--repo REPO] [--limit INT] [--vault VAULT_DIR] [--home PATH] [--json]
Full-text search of the merged notes; with --repo only its folder, topics/ and index.md are searched.
args:
  QUERY  str, required  Words to search for.
options:
  --repo   str   owner/name: only that repo's notes and topics/.
  --limit  int   Maximum hits.; default: 8
  --vault  str   The brain folder (default: the configured one).
  --home   path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json         Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: path: title, then a snippet; --json: {schema, results[{path,title,snippet}]}
exit: 0 ok, 1 no brain yet
changes: nothing (read-only)
needs: a brain folder
example: mifal brain search "worktree" --repo owner/name
```

## mifal brain scope-notes

```text
mifal brain scope-notes --repo REPO [--repo-dir PATH] [--vault VAULT_DIR] [--dry-run] [--home PATH] [--json]
Give `paths` to the notes that cite code, on the pending branch (approve them like any librarian change).
options:
  --repo      str, required  owner/name of the repo whose notes get `paths`.
  --repo-dir  path           The repo checkout (default: the current folder).
  --vault     str            The brain folder (default: the configured one).
  --dry-run                  Print what it would do and change nothing.
  --home      path           mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                     Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: one path per changed note; --json: {schema, ok, changed[paths]}
exit: 0 ok, 1 no brain yet
changes: local files: edits notes on the brain's pending branch
needs: a brain folder
example: mifal brain scope-notes --repo owner/name
```

## mifal brain rebuild-usage

```text
mifal brain rebuild-usage [--repo-dir PATH] [--dry-run] [--home PATH] [--json]
Recompute the note usage counters (shown, opened, cited) from the step folders' brain.json and traces.
options:
  --repo-dir  path  The repo checkout (default: the current folder).
  --dry-run         Print what it would do and change nothing.
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, steps}
exit: 0 ok, 1 failed
changes: local files: the repo's mifal.db usage counters
needs: a repo checkout (current folder or --repo-dir)
example: mifal brain rebuild-usage
```

## mifal brain path

```text
mifal brain path [--home PATH] [--json]
Print the brain folder: the running service's vault, else $MIFAL_BRAIN_DIR, else the brain_dir setting, else <mifal home>/brain.
options:
  --home  path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: the brain folder path, one line (a stale MIFAL_BRAIN_DIR is noted on stderr); --json: {schema, path, source, stale_env}
exit: 0 ok
changes: nothing (read-only)
example: mifal brain path
```

## mifal brain remember

```text
mifal brain remember TEXT [--why WHY] [--path PATH] [--kind KIND] [--source SOURCE] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Save an owner's decision to the brain in one line.
args:
  TEXT  str, required  The decision, in one or two sentences.
options:
  --why       str              Why (the librarian keeps it in the note).
  --path      str, repeatable  A code path the note is about (repeatable).
  --kind      str              decision, convention or gotcha.; default: decision
  --source    str              Where it was said.; default: owner, command line
  --dry-run                    Print what it would do and change nothing.
  -r, --repo  str              Repo id (default: the registered repo containing the current directory).
  --url       str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                       Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines (saved or already there, whether the librarian was woken, where to approve); --json: {schema, ok, status: written|duplicate|dry_run, raw_id, title, woke, mifal_running, repo}
exit: 0 ok (also when the same text is already there), 1 failed, 2 bad usage, 4 no such repo, 5 refused inside a mifal agent
changes: the running server (or, when mifal is stopped, the brain folder): one raw entry in raw/feedback/ that wakes the librarian; the note it writes waits for approval on the Knowledge page; a person (refused inside a mifal agent)
needs: a registered repo with a GitHub name (current folder or --repo); mifal serve running to wake the librarian at once
example: mifal brain remember "The Ideas page looks different on purpose" --why "owner's choice" --path web/src/features/ideas/
```

## mifal brain import-vault

```text
mifal brain import-vault PATH [--vault VAULT_DIR] [--dry-run] [--home PATH] [--json]
Copy the merged notes the live vault lacks (by path, then by title) to its pending branch, to approve like any librarian change; copy the session notes to raw/sessions/.
args:
  PATH  path, required  The older brain folder (its merged notes are imported).
options:
  --vault    str   The live brain folder (default: the service's).
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: one path per imported note and a summary; --json: {schema, ok, imported[paths], skipped{path: reason}, sessions[paths], moved}
exit: 0 ok, 1 failed
changes: local files: notes of an older vault go to the live vault's pending branch (nothing is deleted; MOVED.md is added to the old vault once all is merged)
needs: an older brain folder
example: mifal brain import-vault ~/dev/mifal/.mifal/brain
```

## mifal issue status

```text
mifal issue status N [--json] [--step STEP] [-r REPO] [--url URL] [--home PATH]
Print the latest run of an issue: status, steps and, when waiting, the review's questions.
args:
  N  int, required  Issue number.
options:
  --json            Print the raw run detail.
  --step      str   Print this step's output instead (e.g. the step a review reads).
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; a waiting question is printed in one order: Where we are, What, Why it matters, the question, each answer with You get and The catch, Easy or Hard to change later, and last "mifal would pick: ..., because ..." (an older question is one line); --json: the server's run detail ({schema, record{ticket,seq,status,steps[],...}}); with --step: the step detail, whose review.question_items[] carry where_we_are, what, why_matters, options[{id,label,you_get,catch}], recommended, recommended_why, reversible, change_note, about
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, issue or run
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal issue status 42
```

## mifal issue watch

```text
mifal issue watch N [--trace] [-r REPO] [--url URL] [--home PATH] [--json]
Print one line per change of the issue's run until it ends (exit 0 succeeded, 1 failed/cancelled).
args:
  N  int, required  Issue number.
options:
  --trace           Also print tool-call summaries (at most one line every 2 s).
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines, one per change of the run; a waiting question is printed in the same order as `issue status`; --json: JSON Lines {schema, event: update, ticket, seq, status, at, message}, then {schema, event: end, ticket, seq, status, at}
exit: 0 run succeeded, 1 run failed or was cancelled or the server refused the request, 4 no such repo or issue, 130 interrupted (a server that is down is retried, never an exit)
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal issue watch 42 --trace
```

## mifal issue answer

```text
mifal issue answer N [-a ANSWER] [--note NOTE] [--final] [--not-sure QUESTION] [--reason REASON] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Answer the User review a run waits at.
args:
  N  int, required  Issue number.
options:
  -a, --answer  str, repeatable  One per question, in order (repeatable; "" skips one). A "screenshots" review takes retry or accept (accept needs --note). A "no_change" review takes accept (needs --note), again, ticket_changed or stop. A "text_changed" review takes new, old or stop. With answer first on, the first answer stores the owner's first picks and shows the picks; send the final ones with --final.
  --note        str              A note for the run.
  --final                        Send the answers now. After the picks were shown: the final picks (no -a = keep the first ones). When the answers were saved but the run did not get them: sends them again. In a script: one step, stored as not measured. Not with --not-sure.
  --not-sure    str              The owner is not sure about this question (q1, q2, ...): show mifal's pick before the answer. Stored as not sure. Needs an answer round, and goes with no -a, --final or --note (exit 2).
  --reason      str              With --not-sure, what made it hard: unclear (I don't understand the question), cant_choose (I understand it, but can't choose), dont_care (it doesn't matter to me).
  --dry-run                      Print what it would do and change nothing.
  -r, --repo    str              Repo id (default: the registered repo containing the current directory).
  --url         str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home        path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                         Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}; with an answer round (--not-sure, or first picks): the picks of mifal and the assistant as text, --json {schema, ok, round{round, state, questions[]}}
exit: 0 ok, 2 bad usage (also --not-sure with -a, --final or --note, or --not-sure on a question without an answer round), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server: answers the User review the run waits at; with answer first on, stores your first picks, then the final ones. A round that was sent but never reached the run is sent again by running it again (no -a: the stored answers; -a: a new final pick). --dry-run reads the round (GET only) and prints the request that would really be sent
needs: mifal serve running, a run waiting at a User review; a person (refused inside a mifal agent)
example: mifal issue answer 42 -a "yes" --note "ok"
```

## mifal issue pick

```text
mifal issue pick N [-a ANSWER] [--why WHY] [--catch OPTION=TEXT] [--no-pick] [--ask-again FACT] [--question QUESTION] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Lock your own pick before the owner answers (the third voice of a question).
args:
  N  int, required  Issue number.
options:
  -a, --answer  str, repeatable  Your pick, one per question in order: an answer's id or label.
  --why         str, repeatable  Why, one per question in order (one --why serves all).
  --catch       str, repeatable  The catch of an answer if the owner picks it instead of yours (repeatable; locked with your pick).
  --no-pick                      You give no pick. Needed before you may read the owner's first picks.
  --ask-again   str              A fact the question did not hold, found after the owner answered: asks the question again with the fact in it. Never use it to convince.
  --question    str              The question (q1, q2, ...): with --ask-again the one to ask again (default the only one); with -a, lock a pick for only this one (a re-asked question).
  --dry-run                      Print what it would do and change nothing.
  -r, --repo    str              Repo id (default: the registered repo containing the current directory).
  --url         str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home        path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                         Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: when it was locked, then mifal's pick per question (the only place that says it before the owner's first pick); --json: {schema, ok, round{...}}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (not waiting, no round, already locked)
changes: the running server: locks the assistant's own pick for each question of the waiting round (once), or says it gives none, or asks one question again with a new fact
needs: mifal serve running, a run waiting at questions with answer first on; a person's assistant (refused inside a mifal agent)
example: mifal issue pick 42 -a b --why "It can be undone." --catch a="Needs a migration."
```

## mifal issue extend

```text
mifal issue extend N [--minutes INT] [--stop] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Give the step a run waits at more time, or stop it.
args:
  N  int, required  Issue number.
options:
  --minutes   int   How many minutes to add (1 to 240; the screen offers 60 and 120).
  --stop            Stop here: end the run as a time limit does, the work stays in the worktree.
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (no step asks for time, the run's cost limit is reached, or inside a mifal agent)
changes: the running server: gives the long agent step the run waits at (or asks about) more time, or stops it
needs: mifal serve running, a step that asks for more time (the run waits at "More time", or the Attention page shows the question); a person (refused inside a mifal agent)
example: mifal issue extend 42 --minutes 60
```

## mifal issue close

```text
mifal issue close N [--note NOTE] [-y] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Close the review a run waits at ("nothing to do") and the issue.
args:
  N  int, required  Issue number.
options:
  --note      str   Why nothing is left to do.
  -y, --yes         Answer yes to the confirmation (needed without a terminal).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}
exit: 0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server: closes the review and the GitHub issue
needs: mifal serve running, a run waiting at a User review; a person (refused inside a mifal agent)
example: mifal issue close 42 --note "already done" --yes
```

## mifal issue cancel

```text
mifal issue cancel N [-y] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Cancel the issue's active run.
args:
  N  int, required  Issue number.
options:
  -y, --yes         Answer yes to the confirmation (needed without a terminal).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}
exit: 0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server: cancels the active run
needs: mifal serve running, an active run; a person (refused inside a mifal agent)
example: mifal issue cancel 42 --yes
```

## mifal issue retry

```text
mifal issue retry N [--mode MODE] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Retry the issue's last run.
args:
  N  int, required  Issue number.
options:
  --mode      str   resume (from the failed step) or scratch (a fresh run).; default: resume
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server: starts a new run of the issue
needs: mifal serve running; a person (refused inside a mifal agent)
example: mifal issue retry 42 --mode scratch
```

## mifal issue send-back

```text
mifal issue send-back N --note NOTE [--model MODEL] [--effort EFFORT] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Send the issue back to the Coder for one more round: a new run on the same branch and PR, with a full retry budget.
args:
  N  int, required  Issue number.
options:
  --note      str, required  What the Coder should change (required). After a run that used up its review rounds the findings left come first.
  --model     str            The Coder's model for this round: sonnet or opus.
  --effort    str            The Coder's effort for this round: low, medium, high, xhigh or max.
  --dry-run                  Print what it would do and change nothing.
  -r, --repo  str            Repo id (default: the registered repo containing the current directory).
  --url       str            Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path           mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                     Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, seq, status}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409: a run is in progress, the PR is merged or closed, or no run has a PR)
changes: the running server and GitHub: starts a feedback run on the same branch and PR, and comments the note on the PR
needs: mifal serve running; the latest run succeeded, failed or was cancelled, and the issue has an open PR; a person (refused inside a mifal agent)
example: mifal issue send-back 42 --note "fix the join: it drops the last verdict"
```

## mifal issue rebase

```text
mifal issue rebase N [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Move the issue's PR onto the base branch and drop the commits it carries from a merged blocker.
args:
  N  int, required  Issue number.
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: the case (carried_from_merged, blocker_not_merged or nothing_carried), the dropped commits and the new head; --json: {schema, ok, case, blocker, base, branch, dropped, kept, warnings, changed, head, kept_ref, resumed_seq}; --dry-run --json: the same without changed, head, kept_ref, resumed_seq
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (the server answered 409: the run is active, no open PR, the branch differs from GitHub, a conflict (the files are named) or failed tests; nothing was pushed)
changes: the running server, git and GitHub: rebases the issue's PR onto the base branch, drops the commits it carries from a merged blocker (a squash merge leaves them behind), runs the tests of the changed files when they run here, pushes with a lease and retargets the PR; resumes the run when its latest run failed or was cancelled
needs: mifal serve running; the issue has an open PR and its run is not active; a person (refused inside a mifal agent)
example: mifal issue rebase 25 --dry-run
```

## mifal issue accept-design

```text
mifal issue accept-design N --reason REASON [-y] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Accept a design umbrella as it is, without its design acceptance passing: it is closed with the reason.
args:
  N  int, required  Issue number.
options:
  --reason    str, required  Why the design is accepted as it is (required).
  -y, --yes                  Answer yes to the confirmation (needed without a terminal).
  --dry-run                  Print what it would do and change nothing.
  -r, --repo  str            Repo id (default: the registered repo containing the current directory).
  --url       str            Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path           mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                     Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket}
exit: 0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server and GitHub: closes the design umbrella with the reason
needs: mifal serve running, a design umbrella; a person (refused inside a mifal agent)
example: mifal issue accept-design 42 --reason "fine as it is" --yes
```

## mifal issue check-design

```text
mifal issue check-design N [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Run the design acceptance of a design umbrella again: the repo's own screenshot tests, compared with the design.
args:
  N  int, required  Issue number.
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket}
exit: 0 started, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409: not a design umbrella, the check is off or running)
changes: the running server and GitHub: runs the design acceptance of a design umbrella again (open or closed; a closed one stays closed); a failed check makes one fix ticket
needs: mifal serve running, a design umbrella with its design on the base branch
example: mifal issue check-design 42 --json
```

## mifal idea add

```text
mifal idea add TEXT [-t TAG] [--source SOURCE] [--detail DETAIL] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Capture an idea.
args:
  TEXT  str, required  The idea, as you would write it in a note. The first line becomes the title.
options:
  -t, --tag   str, repeatable  A tag (free text, repeat for more). Without any, tags are suggested.
  --source    str              Where it came from: cli (default) or claude (a Claude Code session).
  --detail    str              A few words on the origin, shown on the idea (e.g. the session topic).
  --dry-run                    Print what it would do and change nothing.
  --json                       Print the raw JSON instead of formatted text.
  -r, --repo  str              Repo id (default: the registered repo containing the current directory).
  --url       str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,title,maturity,status,tags[],notes[]}, suggested_tags[]}
exit: 0 ok, 2 bad usage (empty text, unknown --source), 3 mifal serve not reachable, 4 no such repo
changes: the running server: stores a new idea in the repo's database (never on GitHub)
needs: mifal serve running, a registered repo
example: mifal idea add "let the board show a dark mode" --tag ui
```

## mifal idea list

```text
mifal idea list [--q Q] [--maturity MATURITY] [-t TAG] [--closed] [--json] [-r REPO] [--url URL] [--home PATH]
List the ideas of the repo, newest first (closed ones only with --closed).
options:
  --q         str              Free-text search over titles, notes, briefs and tags (every word must match).
  --maturity  str              spark, shaping, ready, in_work or closed.
  -t, --tag   str, repeatable  Only ideas with this tag (repeat for more).
  --closed                     Include closed ideas.
  --json                       Print the raw JSON instead of formatted text.
  -r, --repo  str              Repo id (default: the registered repo containing the current directory).
  --url       str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: {schema, ideas[{id,title,maturity,status,tags[],source_kind,notes[],...}], starter_tags[]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal idea list --q dark --tag ui
```

## mifal idea note

```text
mifal idea note ID TEXT [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Add a note to an idea.
args:
  ID    int, required  Idea number (see `mifal idea list`).
  TEXT  str, required  The note.
options:
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,title,notes[]}}
exit: 0 ok, 2 bad usage (empty text), 3 mifal serve not reachable, 4 no such repo or idea
changes: the running server: adds a note to an idea (notes are kept as written, never edited)
needs: mifal serve running, an existing idea
example: mifal idea note 7 "also works on the phone"
```

## mifal idea show

```text
mifal idea show ID [--json] [-r REPO] [--url URL] [--home PATH]
Show one idea: its state, links, cost and brief.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text: title, maturity, status, ticket, cost, links and the brief; --json: {schema, idea{id,title,maturity,status,brief,brief_versions,notes[],links[],files[],ticket_number,ticket_state,ticket_column,ticket_board,tickets[],file_count,total_cost_usd,...}}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or idea
changes: nothing (read-only)
needs: mifal serve running, an existing idea
example: mifal idea show 7
```

## mifal idea brief

```text
mifal idea brief ID [--set PATH] [--versions] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Read an idea's brief or save a new version of it.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --set       path  Save this markdown file as the next brief version. Sections are `## Problem`, `## Who it is for`, `## Shape of a solution`, `## Scope`, `## Open questions`, `## Risks`.
  --versions        List the versions instead of the brief.
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: the brief text; --versions: one line per version; --json: {schema, brief, versions[{version,by,created_at}]} or {schema, ok, idea}
exit: 0 ok, 2 bad usage (unreadable or empty file), 3 mifal serve not reachable, 4 no such repo or idea
changes: with --set: the running server saves the file's text as a new brief version by you (the same text makes no version)
needs: mifal serve running, an existing idea
example: mifal idea brief 7 --set brief.md --dry-run
```

## mifal idea close

```text
mifal idea close ID [--reason REASON] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Close an idea.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --reason    str   Why it is closed.
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,maturity,closed_reason}}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or idea
changes: the running server: closes the idea (kept, searchable, can be reopened)
needs: mifal serve running, an existing idea
example: mifal idea close 7 --reason "not now"
```

## mifal idea reopen

```text
mifal idea reopen ID [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Reopen a closed idea.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,maturity}}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or idea
changes: the running server: reopens a closed idea (Ready when it has a brief, else Shaping)
needs: mifal serve running, an existing idea
example: mifal idea reopen 7
```

## mifal idea link

```text
mifal idea link ID [--link LINK_URL] [--ticket INT] [--idea INT] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Link an idea to a URL, a ticket or another idea.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --link      str   An http(s) address.
  --ticket    int   A ticket number of this repo.
  --idea      int   Another idea's number.
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,links[{kind,target}]}}
exit: 0 ok, 2 bad usage (not exactly one of --link, --ticket, --idea; or a bad target), 3 mifal serve not reachable, 4 no such repo or idea
changes: the running server: links the idea to a URL, a ticket or another idea
needs: mifal serve running, an existing idea
example: mifal idea link 7 --ticket 123
```

## mifal idea triage

```text
mifal idea triage ID [--several] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Move an idea to Triage: GitHub issue(s) from the brief, images attached, a link back, open questions kept open.
args:
  ID  int, required  Idea number (see `mifal idea list`).
options:
  --several         Split the brief into several linked tickets with an AI call (costs a few cents).
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line per issue; --json: {schema, ok, tickets[{number,title,url}], umbrella, warnings[]}; --dry-run: the issues it would open
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or idea, 5 refused (the idea is In work or Closed, or GitHub failed: nothing was created, try again)
changes: GitHub and the running server: opens the idea's brief as a GitHub issue (with --several: an AI split into linked issues and an umbrella), then marks the idea In work. Open questions stay open for the run to ask; all of them go on the first ticket. --dry-run never runs the AI split
needs: mifal serve running, an existing Spark, Shaping or Ready idea, GitHub configured for the repo
example: mifal idea triage 7 --dry-run
```

## mifal idea suggest

```text
mifal idea suggest [--focus FOCUS] [--more] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Surprise me: three grounded feature ideas (small, medium, bold), each checked by a separate critic.
options:
  --focus     str   An optional hint, like "something for onboarding".
  --more            Three more: never a card of the last round.
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text: each card with its id, size, risk, board and evidence; --json: {schema, round, cost_usd, empty, note, cards[{id,title,size,problem,shape,risk,risk_reason,good[],bad[],ugly[],board,board_cost_usd,evidence[{kind,ref,label}]}]}; --dry-run: the expected cost
exit: 0 ok (also when there is nothing new: empty is true), 3 mifal serve not reachable, 4 no such repo, 5 refused (the runtime is off, a round is already running, or the model failed: nothing was saved)
changes: the running server and your Claude budget: one proposing call and one critic call (about $0.50 a round), and the round's three cards are kept for `mifal idea take`. Nothing is saved as an idea and nothing goes to GitHub. --dry-run calls nothing
needs: mifal serve running with the runtime on, a registered repo with an active board
example: mifal idea suggest --focus "something for onboarding" --json
```

## mifal idea take

```text
mifal idea take CARD [--run] [--idea INT] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Keep a Surprise me card as an idea (Idea), or keep it and start its run (Idea + run).
args:
  CARD  str, required  A card id from `mifal idea suggest` (like r1-2).
options:
  --run             Also make the GitHub issue on the card's board and start the run (Idea + run).
  --idea      int   A retry after GitHub failed: the Spark idea the first try saved (named in the error).
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,maturity,ticket_number,...}, ticket{number,url,board}|null, state: saved|running|queued|held, warning}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or card, 5 refused (the card was already used, or GitHub failed: the idea stays a Spark: take again with `--run --idea ID`, the id is in the error)
changes: the running server: saves the card as a Spark idea (source Surprise me, the card is its first brief). With --run it also opens the GitHub issue on the card's board, starts the run at once (it skips Triage) and marks the idea In work; the merge follows the board's autonomy and the idea's open questions stay open for the run to ask. --dry-run changes nothing
needs: mifal serve running, a card from `mifal idea suggest`, and with --run GitHub configured for the repo
example: mifal idea take r1-2 --run
```

## mifal idea reject

```text
mifal idea reject CARD [--reason REASON] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Not this: turn a Surprise me card down (a Closed idea, never proposed again).
args:
  CARD  str, required  A card id from `mifal idea suggest` (like r1-2).
options:
  --reason    str   Why not (optional).
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, idea{id,maturity,closed_reason}}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or card, 5 refused (the card was already used)
changes: the running server: saves the card as a Closed idea with your reason, so it stays searchable and is not proposed again. --dry-run changes nothing
needs: mifal serve running, a card from `mifal idea suggest`
example: mifal idea reject r1-3 --reason "we already tried this"
```

## mifal report time

```text
mifal report time [-r REPO] [--last INT] [--home PATH] [--json]
Where the time goes: per merged ticket, the time in each phase, with totals, medians and throughput.
options:
  -r, --repo  str, repeatable  Repo id (repeatable; default: all).
  --last      int              How many of the last merged tickets.; default: 20
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                       Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text table; --json: {schema, last, repos[], phases[], tickets[], total_ms, throughput, summary} (the time report)
exit: 0 ok, 2 bad usage, 4 unknown repo
changes: nothing (read-only)
needs: a registered repo
example: mifal report time --last 10
```

## mifal board list

```text
mifal board list [--json] [-r REPO] [--url URL] [--home PATH]
List the workflows of the repo, each with its active version and card counts.
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: {schema, workflows[{meta{id,...},active_version,counts...}]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal board list --repo owner-name
```

## mifal board show

```text
mifal board show [WORKFLOW] [-c COLUMN] [--json] [-r REPO] [--url URL] [--home PATH]
Show a workflow's board: its columns with the cards in each.
args:
  WORKFLOW  str  Workflow id (default: the only workflow with an active version).
options:
  -c, --column  str   Show only this column (id or title, e.g. ready).
  --json              Print the raw JSON instead of formatted text.
  -r, --repo    str   Repo id (default: the registered repo containing the current directory).
  --url         str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home        path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text: the columns with their cards; --json: the board ({schema, columns[{id,title,cards[]}], ...})
exit: 0 ok, 2 pass a workflow id, 3 mifal serve not reachable, 4 no such repo or workflow
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal board show default --column ready
```

## mifal triage list

```text
mifal triage list [--recent] [--all-repos] [--json] [-r REPO] [--url URL] [--home PATH]
List the tickets waiting for triage, with the stored board suggestion.
options:
  --recent           List the recently triaged tickets (with undo) instead of the untriaged ones.
  --all-repos        Every open repo, not just one.
  --json             Print the raw JSON instead of formatted text.
  -r, --repo   str   Repo id (default: the registered repo containing the current directory).
  --url        str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home       path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: the triage listing ({schema, ...} as the server answers; --all-repos: every repo)
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal triage list --all-repos
```

## mifal triage set

```text
mifal triage set N -b BOARD [-p PRIORITY] [-l LABEL] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Triage a ticket: send it to a board with a priority and labels.
args:
  N  int, required  Issue number.
options:
  -b, --board     str, required    Workflow (board) id the ticket goes to.
  -p, --priority  str              low, normal or high.; default: normal
  -l, --label     str, repeatable  A label to add (repeatable).
  --dry-run                        Print what it would do and change nothing.
  -r, --repo      str              Repo id (default: the registered repo containing the current directory).
  --url           str              Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home          path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket, board, priority, labels[]}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server and GitHub: moves the ticket to a board with a priority and labels
needs: mifal serve running; a person (refused inside a mifal agent)
example: mifal triage set 12 --board default --priority high --label bug
```

## mifal triage apply

```text
mifal triage apply N...... [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Apply the stored suggestion (board, normal priority, no labels) of one or more tickets.
args:
  N......  int, repeatable, required  Issue numbers whose stored suggestion to apply.
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines: applied, then the skipped; --json: {schema, ok, applied[numbers], skipped[{number,reason}]} (exit 1 when some are skipped)
exit: 0 all applied, 1 some skipped, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server and GitHub: triages the tickets with their stored suggestion
needs: mifal serve running; a person (refused inside a mifal agent)
example: mifal triage apply 12 13 14
```

## mifal triage undo

```text
mifal triage undo N [-y] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Undo the triage of a ticket (while the undo window is open).
args:
  N  int, required  Issue number.
options:
  -y, --yes         Answer yes to the confirmation (needed without a terminal).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, ticket}
exit: 0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)
changes: the running server and GitHub: undoes a triage
needs: mifal serve running, the undo window open; a person (refused inside a mifal agent)
example: mifal triage undo 12 --yes
```

## mifal challenger list

```text
mifal challenger list [--target TARGET] [--state STATE] [--json] [-r REPO] [--url URL] [--home PATH]
List the Challenger's challenges, newest first.
options:
  --target    str   brain, run, setup or owner.
  --state     str   new, testing, your_call, applied or closed.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines, newest first; --json: {schema, items[{id,target,kind,title,state,outcome,evidence[],cost_amount,cost_unit,fact_check{id,result,at},waiting_since,...}]}
exit: 0 ok, 2 bad usage (unknown target or state), 3 mifal serve not reachable, 4 no such repo, 5 the Challenger is off
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1204-challenger On
example: mifal challenger list --state your_call
```

## mifal challenger show

```text
mifal challenger show ID [--json] [-r REPO] [--url URL] [--home PATH]
Show one challenge with its evidence and everything that happened to it.
args:
  ID  int, required  Challenge id (see `mifal challenger list`).
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines: the challenge, its plain texts (in short, what you get when the look wrote one, the risk, the cost estimate), what it costs, its evidence and its events; --json: {schema, id, state, plain{summary,gain,risk}, cost_estimate{text,stored{median,low,high,n,at},real_usd,summary}, evidence[], events[], cases[], standing{value,n,since} (where a pending effect stands now), fact_check{id,result,at}, waiting_since, ...}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or challenge, 5 the Challenger is off
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1204-challenger On
example: mifal challenger show 7
```

## mifal challenger accept

```text
mifal challenger accept ID [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Accept the proposal of a challenge that waits for your call.
args:
  ID  int, required  Challenge id (see `mifal challenger list`).
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, state}; a claim that no longer holds: error: challenge N no longer holds: <why>. next: nothing was created; see mifal challenger show N
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (not in your_call, the claim no longer holds, the action was refused and the card stays in your_call, or the Challenger is off)
changes: the running server: the cases of a card made by a rule are computed again first, and when its claim no longer holds nothing is created and the card closes itself as not_proven; otherwise a challenge in your_call becomes applied, and a card that proposes an own action runs it first (queues the note for a rewrite, retires it, or switches its filler), as your yes
needs: mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)
example: mifal challenger accept 7
```

## mifal challenger undo

```text
mifal challenger undo ID [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Mark an applied change as undone (the offer after "did not work").
args:
  ID  int, required  Challenge id (see `mifal challenger list`).
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (already undone, or the Challenger is off)
changes: the running server: records that an applied change was taken back (an event and the score); it does not reverse the change itself (#1217)
needs: mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)
example: mifal challenger undo 7
```

## mifal challenger dismiss

```text
mifal challenger dismiss ID [--reason REASON] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Dismiss a challenge with a reason.
args:
  ID  int, required  Challenge id (see `mifal challenger list`).
options:
  --reason    str   Why it is dismissed (required; an owner card keeps it as a ruling).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, state, outcome}
exit: 0 ok, 2 bad usage (no --reason), 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (already closed, or the Challenger is off)
changes: the running server: closes the challenge as dismissed; an owner card also makes a ruling
needs: mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)
example: mifal challenger dismiss 7 --reason "already decided"
```

## mifal challenger allow

```text
mifal challenger allow ID REQUEST [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Allow one thing a look asked for (one web page, or more budget for the second look).
args:
  ID       int, required  Challenge id (see `mifal challenger list`).
  REQUEST  int, required  Request id (see `mifal challenger show ID`).
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, request, state, open_requests, second_look}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, challenge or request, 5 refused (answered already, the weekly cap is used up, or the Challenger is off)
changes: the running server: allows one request of a look (a web page or more budget); after the last open request is answered, one second look runs on the same run and updates the card, and it costs money
needs: mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)
example: mifal challenger allow 7 2
```

## mifal challenger deny

```text
mifal challenger deny ID REQUEST [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Deny one thing a look asked for.
args:
  ID       int, required  Challenge id (see `mifal challenger list`).
  REQUEST  int, required  Request id (see `mifal challenger show ID`).
options:
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, request, state, open_requests, second_look}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, challenge or request, 5 refused (answered already, or the Challenger is off)
changes: the running server: denies one request of a look; when all requests of the card are denied nothing runs
needs: mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)
example: mifal challenger deny 7 2
```

## mifal agent stop

```text
mifal agent stop [NAME] [--dry-run] [--json]
Stop a program you started, or list them.
args:
  NAME  str  A pid, or a word of the program's command (`playwright`, `vite`). Without it the command lists your programs.
options:
  --dry-run    Print what it would do and change nothing.
  --json       Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: without NAME a list (pid, running time, command); with NAME one line per stopped program; --json: {schema, ok, step{run, id}, dry_run, programs[{pid, command, running_s}], stopped[{pid, command, signal}]}
exit: 0 ok (also a list with nothing in it), 2 not inside an agent step, 4 no program of your step matches NAME, 5 NAME matches a program of another step or one this step did not start (code not_yours)
changes: stops programs of your own step only (found by mifal's mark and the process tree): SIGTERM, then SIGKILL after 3 seconds. Never an agent, never a program of another step or of the owner. --dry-run stops nothing
needs: to run inside a mifal agent's step (MIFAL_RUN, MIFAL_STEP and MIFAL_ROOT are set in its environment)
example: mifal agent stop playwright
```

## mifal lab list

```text
mifal lab list [--state STATE] [--json] [-r REPO] [--url URL] [--home PATH]
List the Lab's experiments, newest first, with how many Trials (confirmatory research) were counted and how many false results to expect.
options:
  --state     str   draft, waiting, running, paused, counted, decided or stopped.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines, newest first (a paused experiment says why; one that does not wait for tickets says so), then the count of experiments; --json: {schema, items[{id,mode,state,pause_code,pause_reason,no_wait,question,verdict,replication,...}], count{counted,with_difference,expected_false,text}}
exit: 0 ok, 2 bad usage (unknown state), 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab list --state counted
```

## mifal lab bench

```text
mifal lab bench [--json] [-r REPO] [--url URL] [--home PATH]
Show which old tickets a Planner Trial can replay (the pool), how often they were used, and why other runs cannot be used.
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines: how many runs can be replayed, the pool by size and area, how often tickets were used, and why other runs cannot be used (one sentence per reason); --json: {schema, runs, usable, groups[{size,area,tickets,unused,explore,trial}], uses[{times,tickets}], left_out[{reason,text,runs}]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab bench --json
```

## mifal lab blocks

```text
mifal lab blocks [--json] [-r REPO] [--url URL] [--home PATH]
List the blocks a Lab experiment is made of: what can be replayed, what can be changed and what can be counted.
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines: what can be replayed (steps), what can be different between the two sides (changes, with their values) and what can be counted (measures, with unit, direction and what each does not say); --json: {schema, steps[{id,name,sentence}], changes[{id,step,name,sentence,type (choice|number|text|on_off),values[{value,label}],open,combines[]}], measures[{id,name,unit,direction (higher|lower),step,sentence,spread|null,limit_note}]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab blocks --json
```

## mifal lab show

```text
mifal lab show ID [--ticket INT] [--instructions] [--patch] [--json] [-r REPO] [--url URL] [--home PATH]
Show one experiment: its plan, what is known before it, its state and what happened to it.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  --ticket        int   Show both plans of this old ticket (a Trial of the Planner that has ended).
  --instructions        Print the text of the Planner's instructions of both sides (a plan that changes the instructions).
  --patch               Print the patch an Explore left (it is only shown; mifal never applies it).
  --json                Print the raw JSON instead of formatted text.
  -r, --repo      str   Repo id (default: the registered repo containing the current directory).
  --url           str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home          path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines (a bring-your-own test, step own, prints both commands and the score script in full with their newlines, the cases and the commit, and --ticket N shows both commands of one case: score, exit code, time, error, stdout, stderr; in --json its detail has own{commit,cases,score,unit,better,time_limit_s,checked[]} and the case has {ticket,case,first,left_out,a{exit_code,score,error,stdout,stderr,seconds,files[]},b{...}}; --instructions: the two instruction texts, each under its label; --json: {schema, id, a{label,source,text}, b{label,source,text}}): the record with the scientific word next to the plain one, the state with its reason (paused: ticket #12 is running), "does not wait for tickets" when that option is on, the money used, held and left, the jobs done and open, for a draft or a plan waiting for approval the chance that its plan finds a real difference of the smallest size (power), earlier experiments on the same step and change, replications and events. A Trial of the Planner adds: the estimate before approval (dollars and hours, and whether it comes from past steps or the price ratio), the counts while it runs (never a result before a look), and when it ended the verdict with its reason, "better on 17, worse on 8, equal on 5 of 30" (better means side B), the mean difference with its range, cost and time per side, tickets left out, one row per ticket, and always the limit of the measure; --ticket N shows both plans of one ticket once the Trial has ended; an Explore prints how it ended, its report (the first line is always "This is exploration. Nothing here is proven."; a number that no cited file holds is marked "not found in the files"), its drafts of Trials (the draft's number, or the reason it is only text), what it asked for (shown, never granted) and where its patch is; --patch prints the patch of an Explore (--json: {schema, id, patch_text}); --json: {schema, id, state, pause_code, pause_reason, no_wait, mode, question, h1, h0, change, verdict, replication, plan_hash, self_check, budget{limit_usd,spent_usd,held_usd,left_usd,by_billing{api,subscription}}, jobs{open,running,done,failed,items[{key,title,status,max_usd,cost_usd,billing,error,attempts}]}, events[], earlier[], replications[], power (0 to 1, or null when it does not apply), estimate{usd,hours,sides{a,b},text}, progress{tickets,counted,left_out,to_come}, limit_note, measure{id,name,unit,direction (higher|lower)}|null (the main measure: its unit, and which direction is better; mean_difference and the rows are in that unit), result{verdict,reason,counts{n,b_better,a_better,equal,text},mean_difference,low,high,sides{a,b} (mean_measure when the measure is not file match),left_out[],rows[],limit_note}, ticket_rows[{ticket,title,a,b,outcome,left_out}]|null (counted, decided and stopped Trials; null before the end), stopped_sides{a,b}|null (the averages of a stopped Trial), patch_text|null (an Explore), an Explore's result{report,end_reason,drafts[{ok,text,reason,id}],needs[],patch{path,lines}|null,refused_calls,left_out[{path,why}],files[],numbers_not_found,sessions,hours,commit,runs[]} (verdict is null), ...}; with --ticket: {schema, ticket, first, left_out, merged_files[], a{model,effort,plan_md,files[],hit[],file_match,recall,precision,cost_usd,minutes,turns,questions,refused_calls,error,value (only when the measure is not file match)}, b{...}}
exit: 0 ok, 2 --instructions on an experiment that does not change the instructions, or --patch on one that left no patch, 3 mifal serve not reachable, 4 no such repo, experiment or ticket, 5 the Lab is off, or the Trial has not ended (--ticket)
changes: nothing (read-only)
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab show 3
```

## mifal lab new

```text
mifal lab new [-f PATH] [--template [NAME]] [--replicates INT] [--budget BUDGET] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Start a draft from a YAML file or a replication of a counted Trial.
options:
  -f, --file    path   A YAML file with the fields (see --template).
  --template    str    Alone: print a commented example (the Planner on Sonnet against Opus, both at high effort). With `own`: print the example of a bring-your-own test. With `same-against-same`: make the self-check draft, a Trial with two equal sides that should end with "no difference seen".
  --replicates  int    Repeat a counted Trial on other tickets (a replication, same plan, own approval and budget).
  --budget      float  With --replicates: the budget in dollars (default: the original's). With --template same-against-same: default $60.
  --dry-run            Print what it would do and change nothing.
  -r, --repo    str    Repo id (default: the registered repo containing the current directory).
  --url         str    Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home        path   mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json               Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; a bare --template prints a commented YAML file; --template own prints the working example of a bring-your-own test (two commands, a score script, the cases; it needs nothing but the box); --json: {schema, ok, id, state, version}
exit: 0 ok, 2 bad usage or a value the Lab refuses (a budget over 100, two changes, two equal sides), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (the Lab is off, or the original is not a counted Trial)
changes: the running server: a new draft in the repo database (it runs nothing); with --replicates, a draft with the plan of a counted Trial; with --template same-against-same, the self-check draft (two equal sides, 20 tickets, $60); the commit of a bring-your-own test (step: own) is written as a full hash when the draft is saved
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab new --template > experiment.yaml && mifal lab new --file experiment.yaml
```

## mifal lab check

```text
mifal lab check ID [--json] [--dry-run] [-r REPO] [--url URL] [--home PATH]
Try one case of a draft bring-your-own test on both sides in the box, before anything is approved.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  --json            Print the raw JSON instead of formatted text.
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text: the case, which side ran first, then for each side the score, the exit code, the time, an error when it has no score (the command failed or ran out of time, its output was left out, the score was not one number), the end of stdout and stderr and the output files; --json: {schema, id, case, first (a|b), excluded, a{exit_code,score,error,stdout,stderr,seconds,files[]}, b{...}} (no verdict)
exit: 0 ok (also when a command failed: its error is in the answer), 2 the experiment is not a bring-your-own test, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (the Lab is off, not a draft, another check or job is running, Docker is not running, or inside a mifal agent)
changes: the running server and Docker: runs ONE case of a draft bring-your-own test on both sides in the box (no network, no login), in random order, and shows both outputs and both scores. It gives no verdict, calls no model and spends no money. Nothing is approved. A case of a list of names is then not used in the Trial (the Trial needs 10 cases without it); with "repeat N times" an extra case runs and nothing is used up. --dry-run runs nothing
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent); Docker running; the experiment is a draft with step: own
example: mifal lab check 7
```

## mifal lab ask

```text
mifal lab ask QUESTION [--save] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Ask in plain words: an agent drafts the test, or says which block is missing, or why it cannot be tested.
args:
  QUESTION  str, required  What you want to find out, in plain words, for example "do brain notes help the Planner?".
options:
  --save            Save the checked plan as a draft (a draft only: it is not sent for approval).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: the answer (a draft with a reason for each part, the nearest test and a ticket text for a missing block, or why it cannot be tested), what it costs, the chance of finding the difference, the Trials so far, an earlier experiment with the same blocks, the cost of the question; --json: {schema, ok, id, state, question, cost_usd, max_usd, result{answer (draft|missing_block|cannot_test), plan{...}|null, sides{a,b}|null, why{blocks,h1,h0,min_difference,tickets,budget}, before{estimate,budget_usd,power,power_text,count,trials_text,earlier}|null, warnings[], missing{block,why}|null, ticket{title,body}|null, reason, explore_note}, saved{id,state}|null}; --dry-run: what would be sent
exit: 0 an answer (a draft, a missing block or a question that cannot be tested), 1 the model failed, the draft was refused twice, or the cost limit was reached, 2 bad usage (empty or too long question), 3 mifal serve not reachable, 4 no such repo, 5 refused (the Lab is off, the usage limit, another question is running, or inside a mifal agent), 130 interrupted (the question is cancelled)
changes: the running server and your Claude budget: one agent without tools drafts a Trial from your question, for at most $0.50 (shown, and in no experiment's budget). Nothing is saved, submitted or approved; with --save the checked plan is saved as a draft. --dry-run calls nothing
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent)
example: mifal lab ask "do brain notes help the Planner?" --json
```

## mifal lab edit

```text
mifal lab edit ID [-f PATH] [--submit] [--new-version] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Change a draft, submit it, or make a new version.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  -f, --file     path  A YAML file with the fields to change (draft only).
  --submit             Send the complete draft to the owner for approval (the plan is locked then: pre-registration).
  --new-version        Make a new draft with the next version of a locked experiment; the old one stays as it was.
  --dry-run            Print what it would do and change nothing.
  -r, --repo     str   Repo id (default: the registered repo containing the current directory).
  --url          str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home         path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json               Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, state, version}
exit: 0 ok, 2 bad usage or a value the Lab refuses (a draft that is not complete lists every missing field), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not a draft, the Lab is off)
changes: the running server: changes a draft from a YAML file (--file), submits it for approval (--submit), or makes a new draft of a locked experiment (--new-version); a locked plan never changes
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On
example: mifal lab edit 3 --submit
```

## mifal lab pdf

```text
mifal lab pdf ID [-o PATH] [--dir PATH] [--open] [--force] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Write one experiment as a PDF: the page of the Lab as it is now, light, with every stage open.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  -o, --output  path  The file to write (wins over --dir and the setting).
  --dir         path  The folder to write experiment-<ID>.pdf into (created when missing; a relative path counts from the current folder). Default: .mifal/experiments in the repo's folder, or the setting lab.pdf_dir. Files outside .mifal can be committed.
  --open              Open the PDF in the computer's viewer after it is written.
  --force             Replace the file when it exists.
  --dry-run           Print what it would do and change nothing.
  --json              Print the raw JSON instead of formatted text.
  -r, --repo    str   Repo id (default: the registered repo containing the current directory).
  --url         str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home        path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line: the path; --json: {schema, ok, id, path, bytes, warnings[] (only when --open could not open it)}; --dry-run: what would be written, and asks no server, creates no folder
exit: 0 ok (a warning from --open does not change it), 1 failed (Chromium missing, the page could not be printed, the PDF took longer than 60 seconds, the file or folder could not be written), 2 bad usage (--output with --dir, the output is a folder, its folder is missing, or the --dir folder is a file), 3 mifal serve not reachable, 4 no such repo or experiment, or the repo's folder is not on this machine (pass --dir), 5 refused (the file exists and there is no --force, another PDF is still being made, or the Lab is off)
changes: a file on this machine (the server stores nothing and calls no model): the page of one experiment as an A4 PDF, always light, all five stages open, the same file as the button "Export to PDF" on the page; without an option it writes experiment-<N>.pdf into .mifal/experiments in the folder of the experiment's repo (mifal creates it with a .gitignore of *, so git never sees it); --dir FOLDER writes there instead (created when missing, no .gitignore), the setting lab.pdf_dir is the default folder (a relative path counts from the repo's folder), --output FILE names the file; the order is --output, --dir, the setting, the default; a file that exists is not replaced without --force; --open opens the file in the computer's viewer
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On, Chromium installed (python -m playwright install chromium) and the web UI built; without --dir or --output the repo's folder on this machine
example: mifal lab pdf 3 --dir ~/Desktop --open
```

## mifal lab approve

```text
mifal lab approve ID [--no-wait] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Approve a waiting experiment: it starts and its plan is locked (pre-registration).
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  --no-wait         Run this experiment without waiting for tickets (still waits for the usage limit, the hours, other experiments and the budget).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line, with --no-wait the warning on stderr; --json: {schema, ok, id, state, version, no_wait, warnings[]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not waiting, not complete, no runner yet, an agent, or the Lab is off)
changes: the running server: a waiting experiment starts and its plan is locked for good (plan_hash); it needs a runner for its mode and step; with --no-wait it also does not wait for tickets (not part of the plan)
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent)
example: mifal lab approve 3 --no-wait
```

## mifal lab no-wait

```text
mifal lab no-wait ID [--off] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Let a running or paused experiment go on without waiting for tickets, or (--off) wait for them again.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  --off             Go back to waiting for tickets.
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line, with the switch on the warning on stderr; --json: {schema, ok, id, state, version, no_wait, warnings[]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (a draft, waiting or ended experiment, an agent, or the Lab is off)
changes: the running server: a running or paused experiment stops waiting for tickets (or, with --off, waits again), from its next job on; a paused one goes on at the next look of the loop; the plan and plan_hash do not change
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent)
example: mifal lab no-wait 3
```

## mifal lab stop

```text
mifal lab stop ID [--reason REASON] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Stop an experiment with a reason.
args:
  ID  int, required  Experiment id (see `mifal lab list`).
options:
  --reason    str   Why it stops (required).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, id, state, version}
exit: 0 ok, 2 bad usage (no --reason), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (a draft, counted, decided or stopped one, an agent, or the Lab is off)
changes: the running server: a waiting, running or paused experiment is stopped for good, with the reason kept
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent)
example: mifal lab stop 3 --reason "too costly"
```

## mifal lab decide

```text
mifal lab decide ID DECISION [--note NOTE] [--dry-run] [-r REPO] [--url URL] [--home PATH] [--json]
Decide what to do with a counted experiment.
args:
  ID        int, required  Experiment id (see `mifal lab list`).
  DECISION  str, required  adopted, rejected or new_experiment.
options:
  --note      str   Why (required).
  --dry-run         Print what it would do and change nothing.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json            Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line, the warnings on stderr; --json: {schema, ok, id, state, version, warnings[]}
exit: 0 ok, 2 bad usage (unknown decision, no --note), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not counted, an agent, or the Lab is off)
changes: the running server: a counted experiment is decided (adopted, rejected or new_experiment) with a note; adopting a clear Trial that no replication confirmed prints a warning and still works
needs: mifal serve running, a registered repo, the toggle mifal-1384-lab On; a person (refused inside a mifal agent)
example: mifal lab decide 3 adopted --note "worth the cost"
```

## mifal lab try-box

```text
mifal lab try-box [--check-only] [--dry-run] [--home PATH] [--json]
Try the Lab's box: start one locked Docker container, prove it is locked, let one agent do a small task whose tools work only inside it, and remove it.
options:
  --check-only        Only the free part: start the box and run the locked-box check; no model, no cost.
  --dry-run           Print what it would do and change nothing.
  --home        path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json              Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text: the five locked-box checks, what worked, refused tool calls, tool-call times, cost, trace path, box removed; --json: {schema, ok, check_only, locked[{check,ok,found}], worked[{check,ok,detail}], refused[], calls, median_call_s, longest_call_s, cost_usd, turns, model, status, error, trace, box_removed}
exit: 0 all worked, 1 a check or the task failed, or Docker is missing or not running, 2 bad usage, 5 refused (the Lab is off, or the paid form inside a mifal agent), 130 interrupted
changes: Docker: starts one locked container with the Lab's label and removes it at the end (only containers with that label are ever touched); with the paid form it also runs one agent with a model (at most $1) whose tools work only inside the box; local files: a trace under <mifal home>/lab/try-box
needs: Docker installed and running (image about 400 MB, pulled once), the toggle mifal-1384-lab On; the paid form needs a person (refused inside a mifal agent), --check-only and --dry-run do not
example: mifal lab try-box --check-only
```

## mifal service install

```text
mifal service install [--host HOST] [--port INT] [--tailscale] [--dry-run] [--home PATH] [--json]
Write the launchd agent and load it (safe to run again).
options:
  --host       str   Bind host (default: global settings, 127.0.0.1).
  --port       int   Bind port (default: global settings, 4995).
  --tailscale        Also reach mifal over your tailnet (tailscale serve; saved as a setting).
  --dry-run          Print what it would do and change nothing.
  --home       path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json             Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]} (what the text shows)
exit: 0 ok, 1 failed, 2 bad usage
changes: local files: the launchd agent plist; starts the service; may save the tailscale setting
needs: macOS
example: mifal service install
```

## mifal service uninstall

```text
mifal service uninstall [-y] [--dry-run] [--home PATH] [--json]
Stop the agent and remove its plist.
options:
  -y, --yes        Answer yes to the confirmation (needed without a terminal).
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 failed, 2 needs --yes (no terminal)
changes: local files: removes the launchd agent plist; stops the service
needs: macOS
example: mifal service uninstall --yes
```

## mifal service start

```text
mifal service start [--dry-run] [--home PATH] [--json]
Load the agent (says who owns the home when another server runs).
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 failed
changes: the running server: loads the launchd agent
needs: macOS, the service installed
example: mifal service start
```

## mifal service stop

```text
mifal service stop [--dry-run] [--home PATH] [--json]
Unload the agent.
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 failed
changes: the running server: unloads the launchd agent (stops it)
needs: macOS, the service installed
example: mifal service stop
```

## mifal service restart

```text
mifal service restart [--dry-run] [--home PATH] [--json]
Restart the server.
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 failed
changes: the running server: restarts it
needs: macOS, the service installed
example: mifal service restart
```

## mifal service status

```text
mifal service status [--home PATH] [--json]
Running or not, pid, uptime, URL, version and whether self-update is available.
options:
  --home  path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines: running or not, pid, uptime, URL, version; --json: {schema, ok, lines[]}
exit: 0 ok, 1 not running or failed
changes: nothing (read-only)
needs: macOS
example: mifal service status
```

## mifal service logs

```text
mifal service logs [-n INT] [-f] [--home PATH] [--json]
Show the tail of <home>/logs/service.log.
options:
  -n, --lines   int   How many lines to show.; default: 50
  -f, --follow        Keep following the log.
  --home        path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json              Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: the log text; --json: {schema, ok, lines[]}; with -f it follows until interrupted (--json -f: JSON Lines {schema, line})
exit: 0 ok, 1 failed, 130 interrupted
changes: nothing (read-only)
needs: macOS, the service installed
example: mifal service logs -n 100
```

## mifal publish push

```text
mifal publish push PATH [--to TO] [--title TITLE] [--zip PATH] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Publish a folder of static files to <publish dir>/<path>/ through the publish workflow, or write a ZIP of it.
args:
  PATH  path, required  Folder of static files; its relative paths are kept.
options:
  --to        str   Where in the publish folder, a relative path such as demos/my-page (needed unless --zip).
  --title     str   Issue and PR title (default: Publish <path>).
  --zip       path  Write a ZIP of the folder to this file instead: no issue, no PR, no server.
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line with the issue, the target and the URL; --json: {schema, ok, id, issue, target, dir, url, files, bytes}; with --zip: {schema, ok, zip, files, bytes}
exit: 0 ok, 2 bad usage or a folder over the caps, 3 mifal serve not reachable, 4 no such repo, 5 refused (a download-only repo: use --zip; or a publish of the target is running)
changes: the running server: stages the files and starts a publish (an issue and a PR); with --zip only a local ZIP file
needs: mifal serve running, a registered repo (not for --zip); a folder of static files, each file up to 5 MB and 50 MB in all
example: mifal publish ./site --to demos/my-page --title "My page"
```

## mifal publish rm

```text
mifal publish rm PATH [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Unpublish <publish dir>/<path>/ through the publish workflow.
args:
  PATH  str, required  The published path, such as demos/my-page.
options:
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: one text line; --json: {schema, ok, id, issue, target}
exit: 0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, 5 refused (download-only repo, or a publish of the target is running)
changes: the running server: starts an unpublish (an issue and a PR that removes the folder)
needs: mifal serve running, a registered repo, a repo that publishes to a site
example: mifal publish rm demos/my-page
```

## mifal publish list

```text
mifal publish list [--json] [-r REPO] [--url URL] [--home PATH]
The publishes of the repo: target, state, URL and issue.
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text rows: target, state, URL, issue; --json: {schema, publishes[{id, target, issue, state, url, remove, created_at}]}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing (read-only)
needs: mifal serve running, a registered repo
example: mifal publish list --json
```

## mifal tailscale status

```text
mifal tailscale status [--home PATH] [--json]
The tailnet URL, mifal's serve entry and who is allowed in.
options:
  --home  path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json        Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 tailscale not ready
changes: nothing (read-only)
needs: tailscale logged in
example: mifal tailscale status
```

## mifal tailscale off

```text
mifal tailscale off [--dry-run] [--home PATH] [--json]
Remove mifal's serve entry and turn the setting off (other serve entries stay).
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: text lines; --json: {schema, ok, lines[]}
exit: 0 ok, 1 tailscale failed
changes: local files: the global tailscale setting; removes mifal's tailscale serve entry
needs: tailscale logged in
example: mifal tailscale off
```

## mifal tailscale allow

```text
mifal tailscale allow LOGIN [--dry-run] [--home PATH] [--json]
Let another Tailscale login in (besides the node owner).
args:
  LOGIN  str, required  Tailscale login, e.g. you@example.com.
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, lines[]}
exit: 0 ok, 1 empty login
changes: local files: the global settings (allowed logins)
example: mifal tailscale allow you@example.com
```

## mifal tailscale disallow

```text
mifal tailscale disallow LOGIN [--dry-run] [--home PATH] [--json]
Remove a login added with `mifal tailscale allow`.
args:
  LOGIN  str, required  Tailscale login to remove.
options:
  --dry-run        Print what it would do and change nothing.
  --home     path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json           Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, lines[]}
exit: 0 ok
changes: local files: the global settings (allowed logins)
example: mifal tailscale disallow you@example.com
```

## mifal merge defaults

```text
mifal merge defaults [--on/--off] [--auto AUTO] [--author AUTHOR] [--dry-run] [--home PATH] [--json]
Show or set who and what may auto-merge on every new board (a board's own rules win).
options:
  --on/--off                   Turn the merge manager on or off (off by default).
  --auto      str              Risk levels that merge by themselves on a new board: low | low,medium | all | none.
  --author    str, repeatable  GitHub login whose tickets may auto-merge (repeat it). With none saved: the account mifal runs as. Replaces the saved list.
  --dry-run                    Print what it would do and change nothing.
  --home      path             mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
  --json                       Print one JSON document (schema 1) instead of text; an error is {"error": {code, message, next}} on stdout.
output: one text line; --json: {schema, ok, merge_manager, auto[low|medium|high], authors[], configured, summary, changed, would[]}
exit: 0 ok, 2 bad usage (unknown --auto value or login)
changes: local files: the global settings (the merge switch, the default risk levels and trusted authors). A board that saved its own merge rules keeps them. Needs no running server
needs: nothing; with no flags it only prints
example: mifal merge defaults  |  mifal merge defaults --on --auto low,medium --author yoav  |  mifal merge defaults --off --dry-run
```

## mifal deploy list

```text
mifal deploy list [--json] [-r REPO] [--url URL] [--home PATH]
Show the merged tickets that wait for a deploy, what is live and what the next deploy would put live.
options:
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: {schema, ok, state[empty|waiting|running|failed], expect, live{known,sha,release}, target{sha}, relation, needs_yes, risk, tickets[{number,title,sha,risk,wait_for}], other_commits, lost[], blocked, running, next[], failed}
exit: 0 ok, 3 mifal serve not reachable, 4 no such repo
changes: nothing: it only reads what the Deploy all merged button would ship
needs: mifal serve running, the repo set up for prod (.mifal/prod/)
example: mifal deploy list --json
```

## mifal deploy merged

```text
mifal deploy merged [--confirm CONFIRM_] [-y] [--dry-run] [--json] [-r REPO] [--url URL] [--home PATH]
Deploy all merged tickets once: the newest commit goes live and every waiting ticket with it.
options:
  --confirm   str   Type "yes" when mifal cannot tell what is live (unknown, or another line of history).
  -y, --yes         Answer yes to the confirmation (needed without a terminal).
  --dry-run         Print what it would do and change nothing.
  --json            Print the raw JSON instead of formatted text.
  -r, --repo  str   Repo id (default: the registered repo containing the current directory).
  --url       str   Server URL (default: http://127.0.0.1:<port from the global settings>).
  --home      path  mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal).
output: text lines; --json: {schema, ok, id, sha, tickets[]}; --dry-run: what would go live (it only reads, and runs no script)
exit: 0 ok (the deploy started), 2 bad usage (needs --yes), 3 mifal serve not reachable, 4 no such repo, 5 refused (nothing waits, a deploy runs, deploys are paused, the list changed, the live version is unknown and --confirm yes is missing, or an agent)
changes: production: runs deploy.sh once for the newest merged commit and smoke-tests once; every waiting ticket goes live with it. It asks for the list it just read, so a list that changed in between is refused (exit 5) and shown again. A person only (refused inside a mifal agent)
needs: mifal serve running, the repo set up for prod (.mifal/prod/), at least one merged ticket waiting
example: mifal deploy merged --yes  |  mifal deploy merged --confirm yes --yes  |  mifal deploy merged --dry-run --json
```

