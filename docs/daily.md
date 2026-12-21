# The daily

A per-repo stand-up (#658, backend #666). The owner starts it with one call. The `agent-scrum-master` role (Sonnet)
asks every agent that has an active ticket or run in the repo for a report, answers the people who join, then writes a
summary and action items. Nothing is created without a person's action. The UI is #667 (start, live) and #668 (result,
history).

## Flow

1. `POST /dailies` stores the daily and starts **one** task (`mifal-daily-<id>`). It is refused with 409 when no agent
   has an active ticket **and** nothing happened since the last daily (`no_participants`: "No agent has an active
   ticket or run in this repo, and nothing happened since the last daily"), when a daily already runs in the repo (`daily_running`, with its `id`) or
   while Claude's usage limit is in effect (`usage_limit`).
2. **Participants** (`runtime/daily_facts.py`): one per agent step of every active (queued, running, interrupted) or
   waiting run: the agent steps running now, else the run's last agent step. At most 20. Each carries its ticket (or the
   run) and `in_progress` (the run is queued or running). After the active ones come the agents of runs that **failed
   or were cancelled** in the window and have no newer run (the run's last agent step, `in_progress=false`); they count
   toward the 20.
3. The scrum master opens, then asks each participant in turn. The participant's own agent file answers with read-only
   tools from its **facts packet** only (ticket, run status, steps so far, cost, last error; wrapped as `<untrusted>`
   and redacted). A run that goes on is **never interrupted**: its report is stored with `in_progress=true`.
4. A failed, timed-out or invalid call is stored as an `agent_failed` entry and the daily goes on.
5. Conversation: the scrum master replies to what people wrote (`POST /messages`), may ask up to three participants a
   follow-up per turn, and sets `end` when nothing is left. Several users may join and post.
6. It ends when the scrum master ends it (`scrum_master`), a user ends it (`user`), nobody is present for `GRACE_S`
   (60 s, `no_users`), `MAX_TURNS` (12 scrum-master turns, `max_turns`) or `MAX_DURATION_S` (45 min, `max_duration`)
   is reached, or the usage limit hits (`usage_limit`).
7. Summary: status `summarizing`, then `done` with `summary` and `items` (all `proposed`), or `summary_failed` with
   `error` (the transcript is kept; `POST /summary` retries).

A user is **present** from Start or Join until Leave, or until their event stream (`?user_id=`) has closed and nobody
else is present for the grace period. A client that never opens a stream stays present until it leaves.

## Since last daily (#685)

The daily covers what happened since the last one, not only what is on the board. `runtime/daily_facts.recap` builds it
from what the runtime records (no agent call) and `start` stores it on the daily (`since`, `until`, `window_capped`,
`recap_json`).

- **Window:** from the start of the last daily that reached `done` (an `interrupted` or `summary_failed` daily does not
  close it), to this daily's start, **never more than 7 days back**. With no done daily in the last week the window is
  exactly the last 7 days and `capped` is true ("Last 7 days" in the UI).
- **Merged:** tickets whose PR merged in the window, with total time and the longest phase (reusing
  `time_report.merged_between`) and the cost of their runs.
- **Failed or cancelled:** runs of kind issue or feedback that ended `failed` or `cancelled` in the window with no newer
  run of the ticket, with the failed step and reason. A run that was retried appears only as active.
- **Closed without merge:** closed tickets (their `updated_at` stands in for the close time) in the window that never
  merged.
- **New and triaged:** tickets created or triaged in the window, with where they came from when known (the triage `via`,
  or a daily action item).
- **Last daily's items:** each action item with its status (`proposed`, `ticket`, `watch`, `dropped`) and, for a
  ticket, its state now (`open`, `closed`, `merged`).
- Titles are redacted and cut; in prompts they are wrapped as `<untrusted>`.

The scrum master opens with a "Since last daily" recap from these facts (its own turn, no extra call) and the summary
covers it; action items may follow ("retry #N", "#M was closed without merging: drop it or reopen it?"). Start is allowed
when anything happened in the window (a **recap-only** daily: the recap and the conversation); the last daily's open
items alone do not count.

## Statuses

`starting` → `running` → `summarizing` → `done` | `summary_failed`; `interrupted` when the server stopped while the
daily was open (never resumed). `starting`, `running` and `summarizing` mean the daily is still going on.

## Usage limit

Every call is an agent call on the account. A `usage_limited` result calls `usage_limit.hit(...)` (the same limit the
runs share: no run starts either), ends the daily with `ended_by=usage_limit` and the summary fails with that reason
(no call is spent while the limit lasts). A good call resets the limit's back-off.

## API (`/api/repos/{repo}`)

| Call | |
|---|---|
| `GET /dailies/preview` | participants, the running daily, `blocked` (`no_participants`, `daily_running`, `usage_limit`) and `recap` (window `since`/`until`/`capped`, the lists and `counts` of merged, failed, closed, new, open_items) |
| `POST /dailies` `{user_id, name}` | start; 201 `DailyView` |
| `GET /dailies?limit&offset` | history, newest first: `{items: [{id, started_at, ended_at, duration_s, status, ended_by, ...}], total}` |
| `GET /dailies/{id}` | `DailyView`: participants, entries, summary, items, state |
| `GET /dailies/{id}/events?after=<entry id>&user_id=` | SSE (below); `Last-Event-ID` works too |
| `POST /dailies/{id}/join` · `/leave` · `/end` `{user_id, name}` | 409 `not_running` when it is over |
| `POST /dailies/{id}/messages` `{user_id, name, text}` | adds the user's message to the transcript; 201 |
| `POST /dailies/{id}/summary` | retry a failed summary; 202 |
| `POST /dailies/{id}/items/{item_id}` `{action: ticket \| watch \| drop, board?, title?, body?}` | one tap per item |

Users have no accounts: `user_id` is chosen by the client, `name` is shown.

### Action items

`ticket` creates one GitHub issue on `board` (default: the first active board), not started, and stores its number on
the item. The same action again returns the item without a second ticket; another action on a decided item is 409
`already_decided`. `watch` keeps the item on the daily; `drop` closes it. Items nobody decided stay `proposed`.

### The stream

Contract: `docs/api/666-daily-stream/asyncapi.yaml`. Frames: `entry` (with `id:` = the entry id, the cursor) and `state`
(`status`, `speaking`, `waiting_for`, `present`). The stream replays the entries after the cursor, sends the current
`state`, then follows the daily live and closes after a final state (`done`, `summary_failed`, `interrupted`). A client
that left and comes back with the last id it saw gets the rest, with no duplicates; with no cursor it gets everything.
The repo's event bus also carries `{type: "daily", number, status}` when a daily starts or changes status.

## Web UI (#667)

`web/src/features/daily/`. The **Daily** item of the repo nav (`/r/:repo/daily`, also in More and the command palette)
opens the start panel: who would take part (`GET /dailies/preview`), **Start**, or **Join** while one runs. Start is
disabled with the reason for `no_participants` and `usage_limit`; a failed start shows the error with Retry.
`/r/:repo/daily/:id` is the live screen: the agent strip, the chat stream, the composer (`@` suggests participants) and
Leave / End daily. The screen loads `GET /dailies/{id}`, then follows the event stream from the last entry id.
`stream.ts` merges entries by id (no loss, no duplicates); a broken stream shows "Disconnected. Reconnecting…" and is
reopened with the cursor after 1 s, doubling to 10 s. Nothing is reopened after a final state. The last 150 entries are
in the DOM; "Show earlier messages" adds 150 and keeps the reading position, and new entries only pull the view down
when it is within ~80 px of the bottom (otherwise a "New messages" pill). The person's name is a local label in
`localStorage` (`mifal:daily-user`) with a generated `user_id`. The result screen and history are #668 (below).

## Web UI: result and history (#668)

`/r/:repo/dailies` is the history (20 per page, "Load more"); `/r/:repo/dailies/:id` is one daily with the transcript,
summary and action items. A daily that is still running shows an "in progress" stub (the live screen is #667). While the
summary is written the page re-reads the daily every 2 s, up to a cap. A failed summary shows Try again
(`POST /summary`). Create ticket opens a board picker; Keep as watch and Drop apply on one tap.

## Tests

`server/tests/test_daily.py` drives the real app with scripted agents (`daily_helpers.DailyAgents`) and a manual clock
for the grace period and the length cap: no sleep. `--fake` mode answers the daily from `runtime/agent_fake.py`;
`[fake:fail]` in a ticket's title makes that agent's call fail.

## Brain line of the recap (#1192)

`recap.brain` (`warned`, `missed`, `flagged`; `runtime/brain_impact.daily_numbers`) counts, in the window, the failed
checks a brain note warns about, how many of them without the note in the Coder's prompt, and the notes flagged (queued
for the librarian for a measured reason, or no longer used as filler). The start panel and the result screen show one
line, "Brain: 3 failures a note warns about, 2 with the note missing; 1 note flagged." and nothing when `warned` and
`flagged` are 0 (docs/brain.md §12).

## The Challenger's seat (#1220)

With the toggle `mifal-1204-challenger` On, one more participant (`challenger`, not an agent step of a run) is appended after the others, so it speaks last; the recap carries a `challenger` line. See `docs/challenger.md`, "In the daily". The page (#1203): the recap line is the first line of "Since last daily" and is not drawn when new, proven and retired are all 0; the seat's entry says "speaks last" and lists at most three of the named challenges (`data.challenges`) as links to the board with an evidence chip and a cost chip (solid = a dollar amount, dashed "est." = any other unit), then "Nothing else from me today."

## UI of the recap

The start panel shows "Since Tue 09:12: 4 merged · 1 failed · …" under the participants; each count opens its tickets.
Start is enabled on a recap-only day. The result screen has a "Since last daily" section above the summary with the
window and the lists (tickets link to their run, else to GitHub); the history rows show the window.
