# Run chat

A chat on the run page (web only) to manage one run: ask what failed and what needs fixing, retry the run, or open a
research ticket. It is powered by the `orchestrator` agent role.

## How it works

`POST /api/repos/{repo}/runs/{ticket}/{seq}/chat` takes `{messages}` (the whole conversation; the server stores
nothing but a trace in `.mifal/runtime/run-chat/`, the last 20 are kept) and returns `{reply, actions}`. Explore runs
return 422.

The server builds a brief from the run on disk (status, error, every step with outcome, failure category and
summary, and the output tail of up to three failed steps), runs the orchestrator read-only, and returns its answer.

## Approval

The orchestrator never changes anything. It proposes actions and the UI shows them as cards:

| Action | On confirm |
|---|---|
| `retry` (`resume` or `scratch`) | `POST /issues/{n}/retry`. Only proposed when the run is the latest of its issue and failed or cancelled; other proposals are dropped. |
| `open_ticket` (`title`, `body`) | `POST /issues` with `start: false`, so it lands in the Backlog. Titles are prefixed `Research:`. |

| `manager_action` (`action`, `params`, `label`) | Only in the Discuss chat of a board manager item (`docs/manager.md`): `POST /manager/problems/{key}/act`. The action must be in the manager's catalog and not `off`, with valid parameters; the others are dropped. It is logged as an owner choice like a click on one of the item's options. |

Explaining and calling other agents need no approval.

## Calling other agents

The orchestrator can return `calls: [{agent, question}]` with `agent` one of `researcher` or `explainer`. The server runs
each as a read-only sub-agent (no write tools, no web, cannot call agents), appends the answers to the prompt and
runs the orchestrator again. Limits: 2 rounds of calls, 3 calls per round, then it must answer. A failed sub-agent is
reported to the orchestrator as its answer.
