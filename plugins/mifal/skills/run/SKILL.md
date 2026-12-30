---
name: run
description: Watch and drive a mifal run from Claude Code. Use when the user wants to follow the run behind a mifal board card or issue, answer the questions its User review step asks, approve or close it, cancel it or retry it.
---

# Watch and drive a mifal run

This skill drives the run behind a mifal board card through the `mifal issue` CLI. The CLI talks to a running `mifal serve` server and never starts one. If a command says the server is unreachable, tell the user to run `mifal serve` and stop.

Run the commands from inside the repo (it is detected from the current directory), or pass `--repo ID` (see `mifal repo list`).

## Learn more

Before you drive mifal beyond one run, read what mifal is and what each command does:

- Concepts (repos, boards, tickets and runs, triage, User reviews, the merge line): https://mifal.app/agents/concepts.md
- Every command, option, output and exit code: https://mifal.app/agents/cli.md
- When something fails: https://mifal.app/agents/troubleshooting.md

To add a repo from GitHub, run `mifal repo add FOLDER --clone owner/name` (FOLDER empty or new), or turn a local folder into a new GitHub repo with `mifal repo add FOLDER --create --owner OWNER [--public] [--seed-design]`. Both need `gh auth login`. Run it with `--dry-run` first. If a step fails it prints `error: ... next: ...`: fix that and run the same command again, it resumes. Before the first push of `--create`, check the folder for private files (the dialog's file review does this; the CLI does not ask).

`mifal merge defaults` shows who and what may auto-merge on a new board (no server needed; `mifal repo add` prints it too). Change it only when the person asks: `mifal merge defaults --on --auto low,medium --author LOGIN` (`--dry-run` first). A board's own merge rules win over it.

The usual flow: read the board (`mifal board show`), triage waiting tickets (`mifal triage list`, `mifal triage set`), watch a run (`mifal issue watch`), answer its review (`mifal issue answer`) and retry a failed one (`mifal issue retry`). To run the design check of a design umbrella again (open or closed), run `mifal issue check-design <n> --dry-run`, then without `--dry-run`; the result is a comment on the umbrella. To publish a folder of static files, run `mifal publish FOLDER --to demos/my-page --dry-run`, then without `--dry-run`; it prints the issue and the URL. `mifal publish list` shows the state, `mifal publish rm demos/my-page` unpublishes, and `mifal publish FOLDER --zip out.zip` writes a ZIP (the only option when the repo is download-only). To keep an idea for later without opening a ticket, run `mifal idea add "the idea" --dry-run`, then without `--dry-run` (from a Claude Code session add `--source claude --detail "topic"`); `mifal idea list --q words` searches the saved ideas and `mifal idea note <id> "more"` adds to one (nothing goes to GitHub). `mifal idea show <id>` prints one with its brief, `mifal idea brief <id> --set brief.md` saves a new brief version, `mifal idea link <id> --ticket N` links it, and `mifal idea close <id>` / `mifal idea reopen <id>` keep or bring it back. To turn a Ready or Shaping idea into a ticket, run `mifal idea triage <id> --dry-run` to see the issue, then without `--dry-run` (add `--several` for an AI split into linked tickets); its open questions stay open for the run to ask. To get three grounded feature ideas, run `mifal idea suggest --dry-run` (it shows the cost, about $0.50, and calls nothing), then `mifal idea suggest --json` only when asked to (it costs money); keep one with `mifal idea take <card>` (a Spark idea), keep it and start the run with `mifal idea take <card> --run` (it skips Triage), or turn it down with `mifal idea reject <card> --reason "..."`. To see what the Challenger doubts, run `mifal challenger list` (`--state your_call`, `--target owner`) and `mifal challenger show <id>`; accepting or dismissing is a person's call (`mifal challenger accept <id>` (a card that proposes an own action runs it first), `mifal challenger dismiss <id> --reason "..."`, `mifal challenger undo <id>` to record that an applied change that did not work was taken back, `mifal challenger allow <id> <request>` or `mifal challenger deny <id> <request>` to answer a request of a look for a web page or more budget (allowing the last one starts a paid second look), each with `--dry-run`), and the commands say so when the toggle `mifal-1204-challenger` is off. To see the Lab's experiments, run `mifal lab list` and `mifal lab show <id>` (it says why an experiment waits, e.g. `paused: ticket #12 is running`, and shows the money used and left and the jobs done and open); to see which old tickets a Planner Trial can replay and why others cannot, run `mifal lab bench`; to see which changes and measures a plan may name (their ids, values, units and whether lower is better), run `mifal lab blocks` (the Planner's brain notes, instructions and turn limit are changes; cost, minutes, turns and `cost_usd/hits` are measures; for the instructions a side may be `{file: path}`, and `mifal lab show <id> --instructions` prints both texts); to read a Trial of the Planner that has ended, run `mifal lab show <id>` (the verdict, the counts and the limit of the measure) and `mifal lab show <id> --ticket <n>` (both plans of one ticket); to keep or send one experiment as a file, run `mifal lab pdf <id> --dry-run`, then `mifal lab pdf <id> [--output FILE]` (the page as an A4 PDF, always light, all five stages open; it only reads, needs Chromium, and does not replace a file without `--force`); to see what a plain question would become, run `mifal lab ask "<question>" --dry-run` (it calls no model and costs nothing); asking for real (`mifal lab ask "<question>"`, at most $0.50, in no experiment's budget) is a person's call, refused inside a mifal agent, and saves nothing without `--save`; to test a question no block fits with your own two commands and a score script, run `mifal lab new --template own > test.yaml`, fill it in, `mifal lab new --file test.yaml --dry-run` and without `--dry-run`, then `mifal lab check <id> --dry-run` and without `--dry-run` (a person's call, refused inside a mifal agent: it runs one case of the draft on both sides in the Docker box, calls no model, costs nothing and gives no verdict; both commands and the score script must be read in full before a person approves); to check the Lab itself, `mifal lab new --template same-against-same` makes a Trial with two equal sides that should end with no difference seen; to draft one, run `mifal lab new --template > experiment.yaml`, fill it in, then `mifal lab new --file experiment.yaml --dry-run` and without `--dry-run`, and send it with `mifal lab edit <id> --submit`; approving, stopping and deciding are a person's call (`mifal lab approve|stop|decide`, refused inside a mifal agent), and so is `mifal lab no-wait <id>` (`--off` to undo; `mifal lab approve <id> --no-wait`), which lets one experiment run without waiting for tickets and shares the usage limit with them, and the commands say so when the toggle `mifal-1384-lab` is off. To check that the Lab's Docker box is locked, run `mifal lab try-box --check-only --dry-run`, then without `--dry-run` (it needs Docker, costs nothing and removes its box); `mifal lab try-box` without `--check-only` runs one paid agent (at most $1) and is a person's call, refused inside a mifal agent. If `mifal doctor` fails `brain_vault` (a second brain vault, or a stale `MIFAL_BRAIN_DIR`), run `mifal brain import-vault <old vault> --dry-run`, then without `--dry-run`; the notes wait for approval on the Knowledge page, and a second run after the approval marks the old vault `MOVED.md`. To save a decision the person made about the repo for other agents, run `mifal brain remember "<decision>" --why "..." --path <dir> --dry-run`, then without `--dry-run` once the person says yes; the librarian writes the note and it waits for approval on the Knowledge page (it works while mifal is stopped; a mifal agent is refused). To see what the one deploy button would ship (merged tickets that wait, the live version, the risk), run `mifal deploy list --json`; deploying is a person's call (`mifal deploy merged`, `--dry-run` only reads; refused inside a mifal agent), and a ticket whose commit is live is finished by itself. The sections below cover the run commands.

## 1. Find the issue and its state

Ask the user for the issue number if they did not give one. Then:

```
mifal issue status <n>
```

It prints the latest run: status, every step with its status, and, if the run is waiting, the review kind, the instructions and the numbered questions. `--json` prints the raw run detail. `--step <id>` prints one step's output.

## 2. Watch it

Start the watcher with the **Monitor** tool (not a Bash loop, and do not poll):

```
mifal issue watch <n>
```

Use a long timeout. When the monitor expires and the run has not ended, start it again. Every stdout line is a notification:

- `state: …` the state when the watch starts (or `reconnected: …` after the server dropped).
- `step <id> (<name>) started | passed | failed: …`
- `run #<n>/<seq> waiting at <step> (review: <kind>)`, followed by indented lines with the instructions and numbered questions.
- `PR opened: <url>`
- `run #<n>/<seq> succeeded | failed: … | cancelled`, then the watcher exits (0 for succeeded, 1 otherwise). A retry starts a new run; the watcher follows it.
- `mifal server unreachable …` it is retrying by itself; no action needed unless it lasts.

Add `--trace` only if the user wants to see what the agent is doing (one tool-call line every 2 seconds at most).

## 3. When the run waits

Read the review kind from the wait lines, then act:

- **questions**: show the numbered questions to the user and collect their answers, then answer. A question prints in one order (Where we are, What, Why it matters, the question, each answer with "You get:" and "The catch:", the change line, and last "mifal would pick: ..., because ..."): show the context and every answer with its catch, and give the pick last as the Planner's advice; answer with an answer's label or the user's own words. If the user asked you to answer yourself, answer from the code, and say what you answered. Otherwise confirm the answers with the user first.

  ```
  mifal issue answer <n> --answer "first" --answer "" --answer "third" --note "optional note"
  ```

  One `--answer` per question, in order; `""` skips a question.

  **Answer first** (when `mifal issue status <n>` says `answer first`, the repo's setting; no pick is shown). You are a third voice, and the order matters:
  1. Read the questions (`mifal issue status <n>`) and decide your own pick. Lock it **before** you show the questions to the user: `mifal issue pick <n> -a <answer id> --why "<one sentence>" [--catch <other answer id>="<its catch>"]` (one `-a` and `--why` per question, in order). Or say you give none: `mifal issue pick <n> --no-pick`. A locked pick cannot be changed. Its output prints mifal's pick: do **not** tell the user yet.
  2. Show the user the questions **without any pick** (not yours, not mifal's). If they are not sure, run `mifal issue answer <n> --not-sure q1 [--reason unclear|cant_choose|dont_care]`; that shows mifal's pick for that question and is stored as "not sure".
  3. Store their answers as their first picks: `mifal issue answer <n> -a "<their answer>" ...`. It prints mifal's pick, yours and where they differ.
  4. Show both picks, and try **once** to convince, using only what the user could already read in the question. Never a second time.
  5. Send the final answers: `mifal issue answer <n> --final [-a "<new answer>" ...]` (no `-a` keeps their first picks).
  If you find a fact the question did not hold after the user answered, do not use it to convince: say so and run `mifal issue pick <n> --ask-again "<the new fact>" [--question q1]`, then lock your pick for that question alone with `mifal issue pick <n> -a <option> --why "..." --question q1`. A script that only wants to answer in one step uses `mifal issue answer <n> -a ... --final` (stored as not measured). `--not-sure` needs an answer round and goes with no `-a`, `--final` or `--note` (exit 2, nothing sent). If an answer was saved but the run still waits, run `mifal issue answer <n>` again to send it again (`-a` gives a new final pick). `--dry-run` reads the round and shows the request it would send. These commands are refused inside a mifal agent.
- **verify** and **approval**: first summarize what is being reviewed. The wait lines give a `source step`; read its output with `mifal issue status <n> --step <source step>`. Then, after confirming with the user, either answer with a note (`mifal issue answer <n> --note "…"`, for example what to change) or close it (`mifal issue close <n> --note "…"`).
- **environment**: explain the problem (the diagnosis and the env names it needs) and what the user can do about it. An empty answer (`mifal issue answer <n>`) means "Retry".
- **screenshots**: the design screenshots could not be taken (no Node, Playwright or Chromium). Tell the user what is missing. After they install it, `mifal issue answer <n> --answer retry`. To deliver without screenshots, only the user decides: `mifal issue answer <n> --answer accept --note "why"` (the note is required and logged).
- **more_time**: a long step used its time (or went in circles) and the run waits; its work is kept. Show the user what the question says (time worked, cost, files changed, the last thing it did, its longest commands) and ask: **1 more hour** (`mifal issue extend <n> --minutes 60`), **2 more hours** (`--minutes 120`) or **Stop here** (`mifal issue extend <n> --stop`, the run ends as a time limit does). Only the user gives time; never run `extend` for them.
- **no_change**: the Coder changed nothing for blocking findings the check confirmed, so the reviews did not run again. Show the user the findings and the Coder's own reason (`mifal issue status <n>`). Answers: `again` (one more Coder round, `--note` goes to it), `ticket_changed` (the user edited the ticket), `stop` (the run fails with the findings left). Only the user may accept the findings: `mifal issue answer <n> --answer accept --note "why"` (the note is required and logged with their name). Never accept for them.

If `answer` or `close` exits with code 5 the run is not waiting (somebody answered elsewhere); run `mifal issue status <n>` and carry on from there.

## 4. When it ends

On the final line, report the result: succeeded, failed (with the error) or cancelled, and the PR URL if there is one. For a failed run offer `mifal issue retry <n> --mode resume` (continue at the failed step) or `--mode scratch` (a fresh run). When it failed with `retries_exhausted` and has an open PR, resume is refused: offer `mifal issue send-back <n> --note "..."` (`--note` is required; `--dry-run` shows it first; one more round on the same PR, with a full retry budget) or `--mode scratch`. When a stacked ticket's blocker merged as a squash and the PR still carries the blocker's commits (a merge conflict, a card line "Carries #N's commits"), run `mifal issue rebase <n> --dry-run` (it lists the commits it would drop), then without `--dry-run`: it rebases the PR onto the base branch, pushes with a lease and resumes a failed run. Refused while the run is active; a conflict is named with its files and nothing is pushed.

## Stopping a program you started

Inside a mifal agent, stop only what you started: `mifal agent stop` lists the programs of your step, `mifal agent stop NAME` stops one (SIGTERM, then SIGKILL; `--dry-run` shows what it would stop). Never `pkill`, `killall` or `kill $(pgrep ...)`: they reach other agents and the guard refuses them.

## Safety rules

- **Confirm with the user before `mifal issue cancel` or `mifal issue close`.** Always. After the user agrees, run it with `--yes`: your shell has no terminal, so without it the command exits 2.
- Confirm before answering a review on the user's behalf, unless they asked you to answer.
- Never run `answer`, `close`, `cancel`, `retry` or `send-back` unless the user asked you to drive the run. `status` and `watch` are always fine.
- Inside mifal's own agents (`MIFAL_AGENT=1`) the CLI refuses `answer`, `close`, `cancel`, `retry`, `send-back` and `accept-design` (exit code 5). Do not try to get around it: an agent must not answer its own review.
- Gates need the owner. The CLI signs its own calls with the key in the mifal home, so run it with the same `--home` as `mifal serve`. To connect the user's browser run `mifal open --print` and give them the link (it works once, for 5 minutes); `mifal open` is refused inside a mifal agent. Never read, print or copy `owner.key`.
