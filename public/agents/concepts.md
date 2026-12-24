# mifal concepts (for an agent)

The model you need to drive mifal. Each section says which CLI command reads or drives it; the options are in the [CLI reference](cli.md). When something fails, see [troubleshooting](troubleshooting.md). To install, see [install](install.md).

Most commands run from inside a repo (it is detected from the current directory) or take `--repo ID`. Every command takes `--json` except `completion`, `serve`, `ui`, `tui` and `phone-audit`. Exit codes are in each command's `exit:` line in the reference; the shapes are in [Output and errors](#output-and-errors).

## Repos

A repo is a local git repo registered with mifal. One server and one UI serve every registered repo. A repo keeps its state in `<repo>/.mifal/` (config, agents, checks, workflows). The registry and global settings live in `~/.mifal/`.

- `mifal repo list` lists them. `mifal repo add <path>` registers one, and queues the explorer, a real agent run that costs money (`--no-explore` skips it). `mifal repo remove` unregisters and leaves files alone.
- `mifal repo add <folder> --create --owner <owner>` turns a folder into a new GitHub repo (git init, a README, `gh repo create`, the first push) and registers it. `mifal repo add <folder> --clone <owner/name>` clones one into an empty folder and registers it. Both run the same job as the web dialog. They need `gh auth login` and the network, and the folder must be inside your home folder. Check the folder for private files and `.gitignore` before `--create`, because the first push publishes it. The job is resumable: if a step fails, fix the cause and run the same command again. Use `--dry-run` first.

## Boards and workflows

A workflow is a directed graph (cycles allowed) that a GitHub issue flows through. Agents do the work, deterministic checks validate it, and each step's outcome (done, pass, fail) routes the issue to the next step. A repo can have many workflows. Each has its own kanban board and its own versions. A version is immutable: editing publishes a new version, and one version is active.

- `mifal board list` shows each workflow with its active version and card counts.
- `mifal board show [WORKFLOW]` shows the columns and the cards in each.

## Tickets and runs

A ticket is a GitHub issue. A run is one pass of a ticket through the active workflow version; a ticket can have many runs (a retry starts a new one). A run has steps, and a step is an agent or a check.

- `mifal issue status <n>` prints the latest run: status, steps and, when it waits, the review.
- `mifal issue watch <n>` prints one line per change until the run ends (exit 0 succeeded, 1 failed or cancelled).
- `mifal issue retry <n> --mode resume|scratch` retries (resume is refused after `retries_exhausted`: use `mifal issue send-back <n> --note TEXT` for one more round on the open PR). `mifal issue cancel <n>` cancels.

## Ideas

An idea is a one-line note that can grow into a brief and then a ticket. Ideas belong to one repo, live in its mifal database and local files (never on GitHub), and show on the Ideas page next to Knowledge and Follow-ups. Each has a maturity (spark, shaping, ready, in work, closed), a status (active, needs you, parked), free-text tags (the starter set is ui, feature, architecture, app, infra, bug, research; tags are suggested on save), a source and notes. Notes are kept as written and can be added at any time. `mifal idea add "..."` captures one, `mifal idea list --q words` searches titles, notes, briefs and tags, `mifal idea note ID "..."` adds a note. Opening an idea shows its brief: markdown with the sections Problem, Who it is for, Shape of a solution, Scope, Open questions and Risks. Every save is a version (`mifal idea brief ID --versions`); a save of the same text makes none, and the owner's own edits are versions by "you". The AI only suggests Ready; the owner confirms. An idea also keeps files (up to 10 MB each, under `.mifal/runtime/ideas/ID/`), a whiteboard sketch and links to URLs, tickets, brain notes and other ideas (`mifal idea link ID --ticket N`), and shows its total cost. `mifal idea close ID --reason "..."` keeps it, searchable; `mifal idea reopen ID` brings it back. An idea keeps where it came from (page, header, cli, telegram, run, claude, surprise) and the page shows it. Capture channels: Telegram (`/idea text`, or a voice message or photo; voice is stored as audio, not transcribed), the Save as idea button on a follow-up, reviewer finding or chat answer, and `mifal idea add "..." --source claude --detail "topic"` (the `idea` skill of the mifal-brain plugin). Delete is permanent. An In work idea shows its ticket and that ticket's state; a ticket closed without a merge does not reopen the idea by itself. Move to Triage (`mifal idea triage ID`, or the button on the idea page) is the step that sends an idea to GitHub (Surprise me's Idea + run, below, is the other): it opens one issue from the brief, or with `--several` an AI split into linked issues under an umbrella. The issue carries the idea's images and a link back. Each open question is Answer (written under `## Answers`, decided), Ask me when it runs (the default, kept under `## Open questions`) or Coder decides (with an optional constraint); the issue text never settles an open question, and the run asks the open ones whatever the board's autonomy. A GitHub failure creates nothing and the idea stays as it was, so the same command can be run again. Surprise me proposes three features (small, medium, bold) when asked, never on its own: `mifal idea suggest --json` makes one round (one proposing call and a separate critic call, about $0.50; `--dry-run` calls nothing). Every card names the problem and who has it, the shape of a solution, the board, a risk written by the critic (low, medium, high) with the good, the bad and the ugly, and evidence that exists in the repo (tickets, runs, files, ideas, brain notes); open tickets, existing ideas and cards turned down are skipped. `mifal idea take CARD` keeps a card as a Spark idea (source surprise, the card is its brief); `mifal idea take CARD --run` also opens its issue on the card's board and starts the run at once, skipping Triage, and the merge still follows the board's autonomy; `mifal idea reject CARD --reason "..."` saves it as a Closed idea so it is not proposed again.

## Triage

New tickets wait for triage: a person (or you, when asked) sends each to a board with a priority and labels. A stored suggestion is kept for each ticket. Triage can be undone while the undo window is open.

- `mifal triage list` lists the waiting tickets and the stored suggestion.
- `mifal triage set <n> -b BOARD [-p PRIORITY] [-l LABEL]` triages one. `mifal triage apply <n>...` applies the stored suggestions. `mifal triage undo <n>` undoes one.

## Publish

A folder of static files (a page, a demo) can be published to the repo's publish folder (`publish.dir`, default `public/`) through the publish workflow: mifal opens an issue, stages the files in a PR that touches only `<dir>/<path>/`, and merges it with no AI review. A repo that has no such folder on its base branch, or sets `publish.mode: download`, can only download a ZIP.

- `mifal publish FOLDER --to PATH [--title T]` publishes and prints the issue and the URL. `--dry-run` first. In a download-only repo it fails with `next: mifal publish FOLDER --zip out.zip`.
- `mifal publish FOLDER --zip out.zip` writes the ZIP (relative paths) with no PR and no server.
- `mifal publish rm PATH` unpublishes. `mifal publish list` shows the target, state, URL and issue of each publish.

## User reviews

A run can stop at a User review step and wait for a person. The kinds are `questions` (numbered questions), `verify` and `approval` (look at a step's output), and `environment` (the run needs something set up). A design ticket whose screenshots cannot be taken (no Node, Playwright or Chromium) stops at `screenshots`: answer `retry` after installing them, or `accept` with `--note "why"` to deliver without screenshots (logged with who and why). When the Coder changed nothing for blocking findings that the check confirmed, the run stops at `no_change` instead of running the reviews again: answer `again`, `ticket_changed` or `stop`, or `accept` with `--note "why"` (only the user accepts; logged with the name). `mifal issue status <n>` prints the kind, the instructions and the questions.

- Answer: `mifal issue answer <n> --answer "first" --answer "" --note "optional"`. One `--answer` per question, in order; `""` skips one. For verify and approval, a note says what to change. For environment, an empty answer means "Retry".
- Close it as "nothing to do": `mifal issue close <n> --note "..."`.
- Ask the person before you answer, close, cancel or retry for them. Inside mifal's own agents (`MIFAL_AGENT=1`) these four are refused (exit 3): an agent must not answer its own review.
- Exit code 2 from `answer` or `close` means the run is not waiting any more; run `status` again.

## The merge line

After the work steps, a ticket's PR goes through the merge stages. The board draws a line before them, so you can tell work in progress from work that waits to merge. `mifal issue status <n>` shows the PR URL. `mifal merged` lists the latest merged tickets and how long each took.

### Auto-merge defaults

The merge manager is off until someone turns it on. The install asks once (`scripts/install.sh`, or the install guide in chat) who and what may auto-merge, and saves the answer as the default for every new board: the installer's own GitHub login, and low and medium risk (the recommendation). Your own tickets merge once the checks and reviews pass; PRs of other authors, and higher risk, wait for a Mark reviewed click. `mifal merge defaults` shows or changes it with no server running, and `mifal repo add` prints what applies to the new repo. A board that saved its own merge rules (its Merge settings) keeps them; the defaults only fill what a board never saved. With no author saved, the default is the GitHub account mifal runs as, known after the first sync.

## Umbrellas

An umbrella is a ticket that groups child tickets (for example a design that is split into parts). A design umbrella can be accepted as it is: `mifal issue accept-design <n>`, which needs a person. Its design check (the repo's own screenshot tests compared with the design) can be run again on an open or a closed umbrella with `mifal issue check-design <n>`; a closed umbrella stays closed, and a failed check makes one fix ticket. A check that could not run is an Inbox item (`design_check`) with the reason.

## The brain

The brain is a local, Obsidian-style vault of notes about the repos: what earlier runs learned. A librarian agent proposes changes, and a person approves them as one diff. Steps get the notes that match their files.

- The repo setting **Ask me to approve** has three values: everything (the default), decisions/conventions/architecture, and **Only when the judge is not sure** (`brain_approval: auto`). In Auto a *judge* (a small read-only agent, one call for up to 10 notes) reads each pending note against the code: good notes merge by themselves (listed under Merged without approval, 7 days, with Remove), bad ones are dropped (listed under Dropped by the judge, 7 days, with Let it in anyway), and only the notes it is unsure about wait for the person. Code decides first: failing evidence or a duplicate is dropped without a model, and a decision that is not the person's answer, a note resting on text somebody else wrote, a note that says to go around a guard or a check, and a hub always wait. A failure of the judge never lets a note in.
- `mifal brain search "<words>" --repo ID` searches the notes. `mifal brain path` prints the vault folder.
- There is one vault: the one the running service uses (`brain_dir`, else `<mifal home>/brain`). `mifal brain path`, the CLI and the `mifal-brain` hooks follow the service, and say so when a stale `MIFAL_BRAIN_DIR` points elsewhere. An older vault (for example `<repo>/.mifal/brain`) is brought back with `mifal brain import-vault <old vault>`: its notes go to the pending diff for approval, nothing is deleted, and a second run after approval adds `MOVED.md` to it. `mifal doctor` checks this (`brain_vault`). To save a person's decision for the librarian, run `mifal brain remember "<decision>" --why "..." --path <dir> --dry-run`, then without `--dry-run` (only after the person says yes; a mifal agent cannot, it uses `## Learnings`); the note waits for approval on the Knowledge page, and it works while mifal is stopped.

## The Challenger

The Challenger is an agent that judges finished work, never a run in flight. It raises *challenges*: a question, the evidence, and a proposal (a ticket draft, a setting change or one of its own small actions). It never writes brain notes and never files tickets by itself; the owner creates a drafted ticket with one click. It is behind the toggle `mifal-1204-challenger` (Off by default), and its budget is `challenger` in the global settings (`weekly_cap_usd`, `look_max_usd`, `own_actions_per_week`, `owner_cards_open_max`). The contract is `docs/challenger.md`. A challenge has a state (`new`, `testing`, `your_call`, `applied`, `closed`; only the allowed moves, and nothing leaves `closed`) and needs checked evidence: one whose references do not exist is dropped and counted. One open card per kind and subject; a card needs 3 cases in 30 days or one case of $10 or more. A case is a run that showed the finding, never a day that passed. A card with a proposal waits in `your_call` at once (at most 3 cards made by rules wait per target; the rest stay `new` and move up when one is answered). A card in `your_call` is an Inbox item (kind `challenge`). `mifal challenger accept ID` on a card that proposes one of the Challenger's own actions runs the action first (queue a note for a rewrite, retire it, or switch its filler) and counts as the owner's yes; when the action is refused the card stays in `your_call`. A setting change is never made by mifal: the person changes it in Settings, then accepts. Read them with `mifal challenger list` and `mifal challenger show ID`; a person decides with `mifal challenger accept ID` or `mifal challenger dismiss ID --reason "..."` (a dismissed owner card keeps its reason as a *ruling*, so the pattern is not raised again). When a card is accepted, code stores its expected effect (a dashboard number, the direction, the size and a window in days) and a daily sweep marks the change `worked` or `did_not_work` when the window ends; a change that did not work is offered in the Inbox for Undo, and `mifal challenger undo ID` records it (the change itself is reversed by hand). A look can also end with *requests* (up to 3: one `https` web page, or more budget up to $5): they are stored `open` on the card and shown on its page and in the Inbox; a person answers each with `mifal challenger allow ID REQUEST` or `mifal challenger deny ID REQUEST` (refused inside a mifal agent), and when the last open one is answered and at least one was allowed, one second look runs on the same run and updates the same card, with the page's text downloaded by mifal's code (never by the model) inside `<untrusted>`. A look may also write a *fact check*, a short script that shows whether its claim is true. It waits for approval: only a person allows it (Allow and run) or denies it on the card's page, never an agent, and it never runs before. Every fact check script runs isolated (no network, no home folder, writes only in its own copy); without `sandbox-exec` (macOS) or `bwrap` (Linux) it does not run and its result is `error`. `mifal doctor` checks that (`fact_check_isolation`).

## The Lab

The Lab tests changes to mifal on old tickets and keeps the result as a record. It is behind the toggle `mifal-1384-lab` (Off by default; off, every route answers 404 `feature_off`). The contract is `docs/lab.md`. A *Trial* is run by code on a locked plan and is the only proof; *Explore* is an agent working freely that hands over drafts of Trials. An experiment has a question, its background (what is already known, even "nothing known"), a research hypothesis (`h1`) and a null hypothesis (`h0`), exactly one change `{field, a, b}`, one main measure, a number of tickets and a budget of at most $100. States: `draft` → `waiting` → `running` ⇄ `paused` → `counted` → `decided`, and `stopped`; every other move is refused. Approving locks the plan (`plan_hash`): after that nothing in it changes, and a change is a new draft with the next version (`mifal lab edit ID --new-version`). Nothing runs an experiment yet: approving answers 409 until a runner exists. Read with `mifal lab list` (it also says how many Trials were counted and how many false results to expect by chance) and `mifal lab show ID` (each field with its scientific word next to the plain one). An agent may draft (`mifal lab new --file F`, `--template` prints an example) and submit (`mifal lab edit ID --submit`); only a person runs `mifal lab approve`, `mifal lab stop` and `mifal lab decide` (refused inside a mifal agent). `mifal lab new --replicates ID` repeats a counted Trial on other tickets; the original then shows `not_repeated`, `confirmed` or `not_confirmed`. "Not proven" is not "no difference": the Lab never says that the null hypothesis is true.

The *box* is the Lab's one locked Docker container (`mifal lab try-box`; it needs Docker, and `mifal doctor` shows `docker` as information only). An agent that gets a box still runs on the host, so the Claude login never enters the box; only its tools (`run`, `read`, `write`, `edit`, `search`) work inside it, and every built-in tool (shell, files, web, sub-agents) is off. The box has no network, no mounted folder, no variable of the host, runs as a non-root user with all capabilities dropped, and has limits on CPUs (4), memory (4 GB) and processes. Before an agent gets it, a script without a model tries to reach the host's home folder, the Docker socket, a Claude login, GitHub and another internet address; all five must fail, or the box is removed and no agent starts. Every container carries the label `mifal.lab`, and cleaning up touches only those. `mifal lab try-box --check-only` is free and an agent may run it; `mifal lab try-box` runs one agent with at most $1 and is for a person only (refused inside a mifal agent, exit 5). That money is outside every experiment's budget.

## Ports and temp folders of a step

Every step that can start an app (agent steps, check scripts, design screenshots, merge-stage tests) gets its own block of 10 free local ports and its own temp folder, in `MIFAL_PORT_BASE` (the first port) and `MIFAL_TEST_TMP`. A repo's browser tests read them (`port: Number(process.env.MIFAL_PORT_BASE ?? 3000)`), so `npx playwright test` of two runs never meets. The block is given back when the step ends, fails, is cancelled or mifal restarts; with no free block the step starts without the variables and an event says so. See `docs/port-blocks.md`.

## Toggles and the safety net

Feature toggles switch a new behaviour per repo, so a change can ship dark and be tried first. They are set on the UI's Toggles page, not from the CLI. The safety net checks that a change is covered by tests; it is set up per repo in the UI.

## Health

`mifal doctor --json` checks the machine (and with `--repo`, a repo) and gives a `fix` for each failing check: `{schema, ok, checks[{id, ok, detail, fix, fix_needs_person, docs}]}`. It exits 1 when a check failed. Each check id has a section in [troubleshooting](troubleshooting.md), and `docs` links to it.

## Output and errors

- **`--json`**: stdout holds one JSON document (JSON Lines for the streams `issue watch` and `service logs -f`), and every object has `"schema": 1`. Progress and warnings go to stderr.
- **Lists are wrapped**: `board list` gives `{schema, workflows}` and `merged` gives `{schema, tickets}`.
- **No shape of its own**: a command such as `service install` or `tailscale status` gives `{schema, ok, lines[]}`, the text it would print.
- **Errors**: one line on stderr, `error: <what happened>. next: <what to try>`, with a shared exit code (1 failed, 2 usage, 3 server unreachable, 4 not found, 5 refused, 130 interrupted). With `--json` stdout holds `{"schema": 1, "error": {"code", "message", "next"}}` with the same text. Run the `next` command when it is safe. A server answer of 404 (an issue or workflow that does not exist) exits 4 with `next: mifal board list`; an unknown repo exits 4 with `next: mifal repo list`.
- **`--dry-run`** is on every command that changes something. It changes nothing and exits 0. It prints `dry run: would <thing>` lines, or with `--json` `{"schema": 1, "dry_run": true, "would": [...]}`. Use it before `repo add`, `service install` and the other commands that cost money or change the machine.
- **Idempotent**: `repo add` on a registered path and `service install` on a running service say there is nothing to do and exit 0.
