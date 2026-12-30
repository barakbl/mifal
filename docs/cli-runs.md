# Watching and driving a run from the CLI and Claude Code

`mifal issue …` talks to a running `mifal serve` server (it never starts one) and works on the run behind a board
card. The `mifal` Claude Code plugin wraps it in a skill, so a Claude Code session can follow a run live and
answer its User reviews. The server needs nothing new: the commands use the existing `/api/repos/{repo}` API and
the global `/api/events` stream.

## Finding the repo and the server

- `--repo ID` picks the repo. Without it, the one registered repo (`mifal repo list`) whose path contains the
  current directory is used; no match, or several, is an error.
- The server is `http://127.0.0.1:<port>`, with the port from the global settings (default 4995). `--url`
  overrides it. When it cannot be reached the command says so and suggests `mifal serve`.
- `--home` selects another mifal home, as for `mifal repo`.

## Commands

| Command | What it does |
|---|---|
| `mifal issue status N [--json] [--step ID]` | Latest run: status, steps with their status, and the waiting step with its review kind, instructions and numbered questions (a question with the shape of #1474 is printed in one order: Where we are, What, Why it matters, the question, each answer with You get and The catch, Easy or Hard to change later, and last "mifal would pick: ..., because ..."; an older question is one line). `--json` prints the raw run detail, whose `question_items` carry every part; `--step ID` prints that step's output (the step a review reads). |
| `mifal issue watch N [--trace]` | One line per meaningful change, until the run ends (see below). |
| `mifal issue answer N --answer TEXT … [--note TEXT] [--final] [--not-sure Q [--reason R]] [--dry-run]` | Answers the waiting review. `--answer` is repeatable, in question order; `""` skips a question. An environment review needs no answer (empty = "Retry"). With answer first on (#1473): the first `--answer` stores the owner's first picks and prints the picks; `--final` sends the final ones (no `--answer` = keep the first ones); `--final` in a script is one step, stored as not measured. `--not-sure q1` shows mifal's pick before the answer (`--reason unclear\|cant_choose\|dont_care`); it needs an answer round and goes with no `--answer`, `--final` or `--note` (exit 2, nothing is sent: the option would be dropped). A round that was saved as sent but never reached the run (the run still waits) is sent again by `mifal issue answer N` (the stored answers) or `--answer` (a new final pick; the first pick never changes). `--dry-run` reads the round and prints the request that would really be sent. |
| `mifal issue pick N (--answer ID --why TEXT [--catch OPTION=TEXT]… \| --no-pick \| --ask-again FACT) [--question Q] [--dry-run]` | The assistant's own pick, locked once before the owner answers (the answer prints mifal's pick, nowhere else before the owner's). `--no-pick` says it gives none. `--ask-again` asks one question again with a new fact, never to convince. Only a person's assistant: refused inside a mifal agent. `docs/autonomy.md`, "Answer first". |
| `mifal issue extend N (--minutes M \| --stop) [--dry-run]` | Gives the long agent step the run waits at ("More time"), or one that asks while it runs, `M` more minutes (1 to 240), or stops it ("Stop here": the run fails as a time limit does, the work stays). Only a person: refused inside a mifal agent. `docs/workflows.md`, "A long step is extended, not failed". |
| `mifal issue close N [--note TEXT] [--yes] [--dry-run]` | Closes the review ("nothing to do") and the issue. Needs `--yes` without a terminal. |
| `mifal issue cancel N [--yes] [--dry-run]` | Cancels the active run. Needs `--yes` without a terminal. |
| `mifal issue retry N [--mode resume\|scratch] [--dry-run]` | Retries the last run (default `resume`). A resume is refused (exit 5, `retries_exhausted`) when the run used up its review rounds: use `send-back` (needs an open PR) or `--mode scratch` instead. |
| `mifal issue send-back N --note TEXT [--model M] [--effort E] [--dry-run]` | Starts a feedback run on the same branch and PR, with the note as the request and a full retry budget. Needs an open PR and no run in progress. |
| `mifal issue rebase N [--dry-run]` | Moves the PR onto the base branch and drops the commits it still carries from a merged blocker (a squash merge leaves them behind and they conflict). Refused (exit 5, nothing pushed) while the run is active, with no open PR, on a conflict (the files are named) or when the tests of the changed files fail. `--dry-run` asks the server and lists the commits it would drop. A run whose latest run failed or was cancelled is resumed. |
| `mifal issue accept-design N --reason TEXT [--yes] [--dry-run]` | Closes a design umbrella with the reason. Needs `--yes` without a terminal. |
| `mifal issue check-design N [--dry-run]` | Runs the design check of a design umbrella again (open or closed); the result is a comment on the umbrella. |

Exit codes (the table is in [cli.md](cli.md#exit-codes)): `0` ok, `1` the command ran and the result is a failure
(for `watch`: a failed or cancelled run), `2` bad usage, also a missing `--yes` without a terminal, `3` `mifal serve`
is not reachable, `4` not found (repo, issue, workflow), `5` refused in this state: the run is not waiting, or the
call came from inside a mifal agent. (`watch` retries an unreachable server and never exits `3`.)

### Safety

When `MIFAL_AGENT=1` is set (mifal's own agents set it) `answer`, `close`, `cancel`, `retry`, `send-back` and
`accept-design` refuse with exit code 5 without calling the server; `status` and `watch` still work. The plugin is never loaded into mifal's
agents (`agent_sdk._brain_plugins` loads only `mifal-brain`), so an agent cannot answer its own review.

An agent's shell has no terminal, so after the user agrees to `cancel` or `close` the command runs with `--yes`;
without it the command exits 2.

## `watch` line format

`watch` is made for Claude Code's Monitor tool, which turns each stdout line into a notification. Lines are
flushed at once. On start it prints the current state, so a run that already waits shows its questions
immediately. It then prints one line per change and exits when the run reaches a final status: `0` for
`succeeded`, `1` for `failed` or `cancelled`.

```
state: run #12/1 running · at 02-planner (Planner) · 1/2 steps done
step 02-planner (Planner) passed
run #12/1 waiting at 03-ask (Ask) (review: questions)
  1. Which database?
  2. Keep the public API?
step 03-ask (Ask) passed
step 04-coder (Coder) started
step 04-coder (Coder) failed: step_error: tests fail
PR opened: https://github.com/acme/widgets/pull/7
run #12/1 succeeded
PR: https://github.com/acme/widgets/pull/7
```

- A wait prints `run #N/SEQ waiting at STEP (review: KIND)`, then indented lines: `instructions:`, `source step:`
  (verify/approval), `env needed:` / `diagnosis:` (environment) and the numbered questions.
- A final line is `run #N/SEQ succeeded`, `… failed: REASON: message` or `… cancelled`, then `PR: URL` if there is one.
  An already-final run prints just that and exits.
- `interrupted` is not final: the line says so and the watch goes on. A retry creates a new run; the watch follows
  it (`new run: run #12/2 (a retry)`).
- `trace` and `board` events are never printed. `--trace` adds `tool: Bash npm test`-style lines, at most one every
  2 seconds.
- When the stream drops or the server restarts it prints one line (`mifal server unreachable (…); retrying …`),
  backs off (1, 2, 5, then 10 seconds) and, once connected, prints `reconnected: …` with the current state.

## The plugin

```
/plugin marketplace add <path or repo of this checkout>
/plugin install mifal@mifal
```

`plugins/mifal/` has one skill, `run` ("Watch and drive a mifal run from Claude Code"). It finds the issue, runs
`mifal issue status`, starts `mifal issue watch` under the Monitor tool (re-armed when it expires, no polling),
and handles each wait: `questions` (ask the user, or answer from the code when asked to), `verify` and `approval`
(summarize the source step, then answer with a note or close), `environment` (explain; an empty answer retries).
It confirms with the user before `cancel` or `close` (and then runs it with `--yes`), and before answering on their behalf unless they asked
Claude to answer.

Not covered: messaging a running agent outside review gates.
