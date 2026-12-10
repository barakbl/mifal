# Watching and driving a run from the CLI and Claude Code

`mifal issue …` talks to a running `mifal serve` server (it never starts one) and works on the run behind a board
card. The `mifal` Claude Code plugin wraps it in a skill, so a Claude Code session can follow a run live and
answer its User reviews. The server needs nothing new: the commands use the existing `/api/repos/{repo}` API and
the global `/api/events` stream.

## Finding the repo and the server

- `--repo ID` picks the repo. Without it, the one registered repo (`mifal repo list`) whose path contains the
  current directory is used; no match, or several, is an error.
- The server is `http://127.0.0.1:<port>`, with the port from the global settings (default 8765). `--url`
  overrides it. When it cannot be reached the command says so and suggests `mifal serve`.
- `--home` selects another mifal home, as for `mifal repo`.

## Commands

| Command | What it does |
|---|---|
| `mifal issue status N [--json] [--step ID]` | Latest run: status, steps with their status, and the waiting step with its review kind, instructions and numbered questions. `--json` prints the raw run detail; `--step ID` prints that step's output (the step a review reads). |
| `mifal issue watch N [--trace]` | One line per meaningful change, until the run ends (see below). |
| `mifal issue answer N --answer TEXT … [--note TEXT]` | Answers the waiting review. `--answer` is repeatable, in question order; `""` skips a question. An environment review needs no answer (empty = "Retry"). |
| `mifal issue close N [--note TEXT]` | Closes the review ("nothing to do") and the issue. |
| `mifal issue cancel N` | Cancels the active run. |
| `mifal issue retry N [--mode resume\|scratch]` | Retries the last run (default `resume`). |

Exit codes: `0` ok, `1` error (also a failed or cancelled run for `watch`), `2` the run is not waiting
(`answer`/`close`), or a bad `--mode`, `3` refused inside a mifal agent.

### Safety

When `MIFAL_AGENT=1` is set (mifal's own agents set it) `answer`, `close`, `cancel` and `retry` refuse with exit
code 3 without calling the server; `status` and `watch` still work. The plugin is never loaded into mifal's
agents (`agent_sdk._brain_plugins` loads only `mifal-brain`), so an agent cannot answer its own review.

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
It confirms with the user before `cancel` or `close`, and before answering on their behalf unless they asked
Claude to answer.

Not covered: messaging a running agent outside review gates.
