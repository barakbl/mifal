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
- A batch uses one board for all tasks and their umbrella (none: all untriaged). The umbrella goes to the batch's board,
  else to the board its tasks all share (Design Finish sets none per batch), and to Triage only when they differ; it is
  put in the issues cache at once so Haiku's suggestion runs for it. `suggest` waits a few seconds for a card that is
  not cached yet, and logs every case where it stores nothing.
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
- **Save & Ready** (#581): `ready: true` on `POST .../triage/{number}` (and on `apply`) triages as above and then moves the
  ticket to Ready on the chosen board, which queues a run at once. It **cannot be undone**: `undo_available=false`,
  `undo_blocked="Saved to Ready: it can't be undone"`, `undo_one` answers 409 `moved_on`, and Recently triaged says so
  (`ready: true`). If only the move fails, the ticket stays triaged in Backlog (undo works as for a plain save) and the
  result carries `ready_error`; the web shows a warning.
- *Recent* lists every ticket triaged in the last 24 hours, and at least the last 20 however old they are
  (`triage.keep_recent`; with all repos, the last 20 of them together), with `undo_available`, `seconds_left` and
  `undo_blocked`. A closed ticket that never had a run is listed as "Closed ticket": its title is no longer cached.

## What leaves the list (#522)

Triage is the only home of undecided tickets: a ticket with no board is never in a board's Backlog. Any decision
settles the ticket, so it leaves the untriaged list:

- triage on the Triage page (the New ticket form's board step too);
- a board claim or move to Ready (`claim_issue`, `/issues/{n}/move`; Backlog keeps the board and Triage is an explicit action (`{to: "triage"}`));
- a run that decides (`create_run`, and the sync pass for one a hook missed): one that is active, or was created after
  the row's `arrived_at` (#1311). A run from before the ticket came back to Triage is history: it never settles the
  ticket, never blocks assigning, closing or undoing it, and stays in the ticket's run history. `triage.run_decides` is
  the one rule;
- a `mifal:wf:*` claim label added on GitHub (seen by the sync pass);
- the issue closing.

`triage.decided_elsewhere(engine, number, board, source)` (`source`: `board | run | github`) sets `state=triaged`,
`board`, `triaged_at` and `via` (column added by `ensure_columns`). These rows show in *Recently triaged* as "via board /
run / GitHub" with **no undo** (`undo_available=false`, `undo_one` answers 409 `moved_on`); undo stays for Triage-page
decisions (`via` empty).

The list also checks itself on read: `list_tickets` (and so the count, the board chip and the toasts) skips an untriaged
row whose issue has a claim, a deciding run (see above) or is closed, so a missed hook cannot show a stale ticket. The next sync pass
(`triage.reconcile`) fixes the row.

One time on update (`triage.backfill`, guarded by the setting `triage_backfill_done`): every open issue with no claim
label, no run and no row gets an untriaged row and a suggestion job; every untriaged row whose issue is already claimed
or has a run is marked `triaged via board`.

One time on update (`triage.restore_hidden`, guarded by the setting `triage_restore_hidden_done`, #1311): an open
ticket with no board and no active run, whose row was settled "via run" with no board by a run created before its
`arrived_at`, is untriaged again. It keeps its `arrived_at` and its suggestion (without one, Haiku is asked as usual);
the log lists the tickets that came back.

## Close (#587)

A ticket that should not be done (a duplicate, a stale sample, something no longer wanted) can be closed from Triage
instead of skipped: **Close** in the wizard (next to Skip, key `X`; on a phone in the `⋯` menu of the action bar) and a
row action on the list, which also works on a selection (**Close selected**, one reason and comment for all).

The dialog asks for a reason (**Not planned** by default, **Completed**, **Duplicate**), an optional comment ("why we
close it") and, for Duplicate, an optional "Duplicate of #N" (single ticket only). `Enter` confirms (`Ctrl/Cmd+Enter` in
the comment); `Cancel` closes it. A refusal stays in the dialog. In the wizard the next ticket opens afterwards, as with
Skip. In a bulk close a ticket that fails keeps its row and shows the error; the others still close.

`triage.close_one(rt, number, reason, comment, duplicate_of)` posts the comment (if any) and closes the issue on GitHub
with `state_reason` `not_planned | completed | duplicate` (`ports.github.close_issue(number, comment, reason)`). GitHub's
API has no link field, so "Duplicate of #N" is added to the comment. The row becomes `state=triaged`, `via="closed"`,
so the ticket leaves Triage at once and shows in *Recently triaged* as "closed from Triage". Refused with 409 when the
ticket was triaged (`already_triaged`) or has a claim, a run or is closed (`moved_on`), and 502 with GitHub's message
when GitHub refuses (nothing changes locally, the ticket stays untriaged).

`via="closed"` is the one `via` that is undoable: for 10 minutes `undo_one` reopens the issue on GitHub and puts the
ticket back as untriaged with its suggestion. The comment stays on GitHub. It is refused (409) after the window or once a
run or a board claim exists.

## API

| Method and path | Purpose |
|---|---|
| `GET /api/triage?repo=&min_age_days=&max_age_days=` | all repos (or one): `untriaged_count` (all open untriaged tickets, ignoring the age filters), `items`, `recent` |
| `GET /api/repos/{repo}/triage` | the same for one repo, same filters |
| `POST /api/repos/{repo}/issues/suggest-board` | `{title, body}`: Haiku's suggestion for a ticket not created yet -> `{suggestion}` (null when unsure) |
| `GET /api/repos/{repo}/triage/labels` | the repo's existing GitHub labels `{labels: [{name, color}]}`, without `mifal:` ones (502 when GitHub fails) |
| `POST /api/repos/{repo}/triage/{number}` | `{board, priority, labels, ready?}` -> triaged (404, 409 already triaged, 422 bad board/label) |
| `POST /api/repos/{repo}/triage/apply` | `{numbers, autonomy?, ready?}`: apply each stored suggestion as one batch (with `autonomy` 1, 2 or 3 every ticket gets that level, else its suggestion's) -> `{batch, applied, skipped}` |
| `POST /api/repos/{repo}/triage/{number}/close` | `{reason, comment, duplicate_of}`: close on GitHub -> triaged `via: "closed"` (404, 409 triaged / moved on, 422, 502 GitHub refused) |
| `POST /api/repos/{repo}/triage/{number}/undo` | undo one (409 expired / moved on); reopens a closed ticket |
| `POST /api/repos/{repo}/triage/undo-batch` | `{batch}`: undo every ticket of the batch that still can be -> `{undone, skipped}` |

## Tickets of other authors (#1471)

A ticket that somebody else wrote shows **Written by @name, not you** in the list and on the detail screen. **Save & Ready** and
**Apply to selected, then Ready** ask once, with the text of each such ticket, before anything changes (`409 author_confirm`;
the client repeats the call with `ok_texts`). See `docs/security.md`.

## Detail screen (web)

Route `/r/:repo/triage/:number` (`web/src/features/triage/`, `triageTicketPath` in `web/src/lib/repo.ts`). It shows the ticket
(title, repo, GitHub link, age, labels), Haiku's board with reason and confidence, up to two runner-ups above 10% and an
"Or another board" select. A ticket without a suggestion gets a manual board pick; Save stays off until a board is chosen.
Three steps (Board, Priority, Labels); "Accept & save" on the board step posts the suggestion with normal priority and no
labels, "Customise" goes through priority and labels, "Save & next" saves and opens the next ticket of the queue (the list's
order, or `location.state.queue`). The action bar is `sticky` as the last element of the page, so nothing is hidden under it,
and the "Will save" line is part of it. Saving disables the controls; a failure shows one alert with the server's detail and
a Retry, and keeps the draft. Shortcuts: `1`-`9` pick, `Enter` saves to Backlog or continues, `Shift+Enter` saves and moves to Ready
(same as the **Save & Ready** button, beside the primary button on the board and labels steps), `S` skips, `Esc` goes back to
the triage list; a phone shows the equivalent hint. "Triage selected" opens this wizard, so it has both buttons; the bulk bar
also has **Apply & Ready** next to "Apply suggestions" (no undo bar: those tickets are in Ready).

**Labels step.** *Add a label* is a combobox over the repo's existing GitHub labels (name and colour; `mifal:` ones are never
offered). The list is fetched once per session (`GET .../triage/labels`, react-query `staleTime: Infinity`) and filtered
in the browser, so a keystroke makes no GitHub call. Arrow keys and `Enter` pick; a name no label has is offered first as
`Add "<text>"` with a **new label** badge. `1`-`9` still toggle the ticket's own label chips. The page hotkeys ignore inputs, so the
box handles its own keys: `Esc` leaves the box (the next `Esc`, outside it, goes back to the list), and `Enter` (`Shift+Enter`)
on an empty box saves (and moves to Ready), like outside the box. If the labels cannot be fetched, the box is plain free text. The list and Recently triaged screens are separate.

## Bugs found after merge

Behind the toggle `mifal-1204-challenger` (the Challenger, [challenger.md](challenger.md)): off, nothing runs and nothing is
shown. When a ticket is triaged with the label `bug` (one it already had or one added in the triage), mifal guesses which
merged ticket caused it. An outside measure of quality: the clean pass rate can rise because reviewers go soft, a bug found
after merge cannot. Code: `server/src/mifal/regression.py`.

- **Candidates (free).** The files and lines named in the bug's title and body (`path:12`, `path:12-14`, a stack frame
  `File "x.py", line 12` or `at x.ts:12:3`; only paths that exist at HEAD) -> the commits that last changed those lines
  (`git blame`), or that touched a file named with no line -> only those of the last 30 days -> their PR (`(#N)` in the
  subject) -> the ticket (the PR's branch `mifal/issue-T`, else its `Closes #T`). Each candidate has the ticket, PR, commit,
  files and the reason. Newest first, at most 8, one per ticket, never the bug itself.
- **The guess.** One Haiku call (role `regression_guess`, at most $0.05) picks the likeliest candidate and says why in one
  line. It is paid from the Challenger budget (kind `guess`, `docs/challenger.md` "Budget"): at the weekly cap no agent is
  called and only the candidates are stored, with the cap message in `blocked`. A failed call releases its hold. An answer
  that is not one of the candidates is dropped.
- **The owner** confirms the guess, changes it to another (closed) ticket, or says "not a regression". The answer is
  `caused_by` on the issue (`0` = not a regression) with `caused_by_source` `owner`, and an event.
- **Automatic, no person** (`caused_by_source` `auto`): a revert commit on the base that names a PR (`Revert "... (#N)"`,
  made by a mifal PR of ticket B) stores N's ticket as the cause of B; a red main (`base_red`) stores the ticket of the PR
  whose merge commit is the red one as the cause of the "main is red" ticket. An `auto` value never replaces an `owner`
  one; the owner replaces an `auto` one.

| Route (under `/api/repos/{repo}/challenges/regressions/{number}`) | |
|---|---|
| `GET` | `number`, `caused_by`, `source`, `candidates`, `guess`, `blocked`, `computed_at`, `events`. Candidates are computed (free) when none are stored. |
| `POST /confirm` | Take the guess. 409 when there is none. |
| `POST /change` | `{ticket}`: another ticket. 422 unless it is a candidate or a closed ticket of the repo. |
| `POST /not-regression` | `caused_by` 0. |

Storage: nullable columns `caused_by` and `caused_by_source` on `issues` (`ensure_columns`), tables `regressions`
(candidates, guess, `blocked`) and `caused_by_events` (`guessed`, `confirmed`, `changed`, `not_regression`, `auto`).
Refusals are `error: ... next: ...` lines; with the toggle off the routes answer 404 `feature_off`.

## Events

`triage_new` (`number`, `title`, tagged with `repo`) for each ticket that arrives: the in-app notification. `triage`
whenever the list changed (arrival, suggestion stored, triage, undo).

## Storage

Table `triage` (`TriageRow`), created by `create_tables` (additive; a missing table is created on start-up). The `via`
column (#522) is a nullable column added by `ensure_columns`; an older release ignores it.
To roll back, deploy the previous release: it ignores the table. The rows (untriaged state, stored suggestions and the
undo data of the last triages) are lost only if the table is dropped by hand.

## Autonomy

The triage suggestion also carries a suggested autonomy level (`autonomy`, `autonomy_reason`), and `POST /triage/{n}` takes
an `autonomy` field. See [autonomy.md](autonomy.md).
