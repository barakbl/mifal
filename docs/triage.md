# Triage of new tickets (backend, #503)

A new GitHub issue of a connected repo becomes an **untriaged ticket**. Haiku stores a board suggestion for it. The
owner triages it (board, priority, labels), alone or in bulk, and can undo it for 10 minutes. Nothing is ever assigned
without a call from the owner. There is no UI in this change (#504, #505 build the screens on this API).

## What becomes an untriaged ticket

Only an issue that the sync pass sees for the first time **and** that

- was created after the repo's watermark (`settings.triage_since`, set by the first pass of this feature, so the
  existing backlog is not flooded),
- carries no `mifal:` label and no `<!-- mifal:` marker in its body,
- is not in `settings.triage_mifal_created` (the last 500 issues mifal opened itself; every creator calls
  `triage.mark_mifal_created`, so this pass never adds a second row).

Issues imported from elsewhere never qualify. An untriaged ticket that closes on GitHub leaves the list.

### Tickets a person creates in mifal (#519)

**New tickets are created from the Triage page only** (its **New ticket** button; the board toolbar has none). Every
ticket a person creates gets a board decision before it lands on a board:

- `POST /issues` and `POST /issues/batch` **without a `workflow`** create the issue and an untriaged `TriageRow` (event, and
  the suggestion job, as for any new issue). The ticket is on the Triage page and on no board.
- **With a `workflow`** they triage it there at once (`triage.triage_one`: normal priority, the `mifal:wf:<id>` claim),
  so it shows in that board's Backlog **only**; `start` then moves it to Ready in the same request. A failure after the
  issue exists answers `Created issue #N, but could not assign it…` and leaves it untriaged.
- A batch uses one board for all tasks and their umbrella (none: all untriaged).
- The form ends with a **board step**: it asks Haiku through `POST /issues/suggest-board` (`triage.suggest_text`, the same
  prompt, model and rules as intake), shows the suggestion, reason and runner-ups, and has three buttons: **Save & start**
  (board, then Ready), **Save to Backlog** (board, no run) and **Save untriaged** (no board).
- Other human creators follow the rule: the Follow-ups "Create ticket" (sends a board), the run chat's and Telegram's
  "create ticket", the toggle cleanup buttons, and the design Finish (tickets go to the board picked in the split editor).

**Machine-made tickets keep skipping triage** and keep their labels: flaky-test, main is red, environment problem, board
manager, the smoke and toggle-setup cards and the follow-up cleanups made by runs (`create_ticket(..., machine=True)`
or `mark_mifal_created` alone).

## The suggestion

On arrival the runtime runs a side job (`triage.suggest`) that asks Haiku (`claude-haiku-5-5`, role `triager`, no
tools, 60 s) for `{board, reason, confidence, runner_ups}` given the ticket text and the active boards.

- Stored only when the board is active and `confidence >= 0.5`. Runner-ups: active boards other than the main one,
  above 0.10, at most 2.
- An error, a usage limit, a timeout, an unsure answer or unusable output stores **nothing**; the ticket is listed
  without a suggestion.

## Triage and undo

- Triage: the claim label and the chosen labels go to GitHub, the ticket lands in the board's Backlog (no run starts).
  Labels starting with `mifal:` are refused. Priority is `low | normal | high`, recorded in mifal; `low` also sets the
  scheduler's low-priority flag. A GitHub failure leaves the ticket untriaged (502).
- Undo window: 10 minutes (`triage.UNDO_WINDOW`, clock `Runtime.triage_clock`). Undo returns the ticket to the
  untriaged list (the suggestion is kept), removes the labels triage added and the claim, and restores the priority.
  Refused (409) when the window passed (`undo_expired`) or the ticket moved on: a run started, it is in Ready, or it is
  on another board (`moved_on`).
- Tickets triaged in the last 24 hours are listed as *recent* with `undo_available`, `seconds_left` and `undo_blocked`.

## API

| Method and path | Purpose |
|---|---|
| `GET /api/triage?repo=&min_age_days=&max_age_days=` | all repos (or one): `untriaged_count` (all open untriaged tickets, ignoring the age filters), `items`, `recent` |
| `GET /api/repos/{repo}/triage` | the same for one repo, same filters |
| `POST /api/repos/{repo}/issues/suggest-board` | `{title, body}`: Haiku's suggestion for a ticket not created yet -> `{suggestion}` (null when unsure) |
| `POST /api/repos/{repo}/triage/{number}` | `{board, priority, labels}` -> triaged (404, 409 already triaged, 422 bad board/label) |
| `POST /api/repos/{repo}/triage/apply` | `{numbers}`: apply each stored suggestion as one batch -> `{batch, applied, skipped}` |
| `POST /api/repos/{repo}/triage/{number}/undo` | undo one (409 expired / moved on) |
| `POST /api/repos/{repo}/triage/undo-batch` | `{batch}`: undo every ticket of the batch that still can be -> `{undone, skipped}` |

## Detail screen (web)

Route `/r/:repo/triage/:number` (`web/src/features/triage/`, `triageTicketPath` in `web/src/lib/repo.ts`). It shows the ticket
(title, repo, GitHub link, age, labels), Haiku's board with reason and confidence, up to two runner-ups above 10% and an
"Or another board" select. A ticket without a suggestion gets a manual board pick; Save stays off until a board is chosen.
Three steps (Board, Priority, Labels); "Accept & save" on the board step posts the suggestion with normal priority and no
labels, "Customise" goes through priority and labels, "Save & next" saves and opens the next ticket of the queue (the list's
order, or `location.state.queue`). The action bar is `sticky` as the last element of the page, so nothing is hidden under it,
and the "Will save" line is part of it. Saving disables the controls; a failure shows one alert with the server's detail and
a Retry, and keeps the draft. Shortcuts: `1`-`9` pick, `Enter` saves or continues, `S` skips, `Esc` goes back to the board (the triage list ships with #504); a
phone shows the equivalent hint. The list and Recently triaged screens are separate.

## Events

`triage_new` (`number`, `title`, tagged with `repo`) for each ticket that arrives: the in-app notification. `triage`
whenever the list changed (arrival, suggestion stored, triage, undo).

## Storage

Table `triage` (`TriageRow`), created by `create_tables` (additive; a missing table is created on start-up).
To roll back, deploy the previous release: it ignores the table. The rows (untriaged state, stored suggestions and the
undo data of the last triages) are lost only if the table is dropped by hand.
