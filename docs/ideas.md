# Ideas

An idea is a one-line note that grows into a brief and then a ticket (design: `docs/design/976-*`). Ideas belong to one repo
and live in its database (`<repo>/.mifal/mifal.db`) and under `<repo>/.mifal/runtime/ideas/<id>/`; nothing goes to GitHub.

## The Ideas page (`/r/:repo/ideas`, design #976 option E "Maturity board")

Five columns, always: Spark, Shaping, Ready, In work, Closed (each with dot, count and hint). Every idea is a sticky note
in the color of its first tag (feature yellow, ui pink, architecture blue, research green, bug orange, infra violet, app
teal, else yellow; `noteColor` in `features/ideas/lib.ts`). Click or Enter opens the idea; the only button is the paper shredder, beside the note.

- **Moving.** Grouped by maturity a note drags to another column (mouse, touch or keyboard) or moves with Alt + ← / →; a
  toast names the move with *Undo*; a failed save puts the note back with a message. Moving to **In work** (drag, keys or
  the stepper on the page) opens Move to Triage and changes nothing until tickets exist. Other groupings (status, tag) are
  read-only.
- **Paper shredder.** A note without a ticket has a shredder button (`Shred “<title>”`): always visible on a phone (44 px), on
  hover or focus with a mouse. On a desktop grouped by maturity a note can also be dragged onto the *Paper shredder* zone that
  shows while dragging. A shred plays a ~1 s animation of the note falling in strips (none with reduced motion), shows one
  random line of a fixed list (`SHRED_LINES` in `features/ideas/shred/lib.ts`) in a toast with *Undo*, and plays a short
  shredder sound made with WebAudio. The sound is on by default; the speaker button by *Surprise me* turns it off (kept per
  browser in `localStorage`, `mifal.ideas.shredSound`). The note leaves the board at once and the idea is **deleted for good**
  after 6 s (`UNDO_MS`, the same permanent `DELETE` as the detail page), or when the page is left; closing the tab inside the
  window keeps the note. A note that is In work, or has any ticket number, cannot be shredded (the GitHub ticket stays).
  Only the web changed: there is no server or API part.
- The web asks `GET /ideas?include_closed=true`; the CLI and API keep `include_closed=false` as the default.
- `GET /ideas` carries what a note needs in a constant number of queries: `file_count`, `image_count`, `has_sketch`,
  `total_cost_usd`, `ticket_numbers`, `ticket_state`, `ticket_column`, `ticket_board`.
- Desktop shows colored tag chips with counts and Group by; on a phone they sit behind Filters and the columns are tabs.

## The detail page (`/r/:repo/ideas/:id`)

A full-window page: head (color swatch, title, a stepper of the five maturities that changes it, status, colored tags to add
and remove, total cost with the cost per tool, and at the right Move to Triage, Close or Reopen, Delete), then two panes
on desktop: left Notes, The brief, Files and sketch, Links; right one sticky card with the tabs Grill me, Review and Chat
(see *AI tools* below; no window or drawer, and a running grill, review or chat goes on while another tab is open). On a
phone it is one column and the card comes last; a bar under the actions scrolls to it. Buttons are 44 px high at 360 px.

- **Ready** is only suggested (`ready_suggested`); the owner confirms with the stepper (`PATCH maturity=ready`).
- **In work** shows the board, column, PR and the steps Ticket, Queued, Running, PR, Merged with *Open on Board*; a split idea
  gets one line per ticket (`tickets[]` of the detail: number, title, column, board, step, PR). A ticket closed without a
  merge does not reopen the idea: the page offers *Reopen idea*. **Closed** shows its date and reason with *Reopen*.
- **Close** keeps the idea (searchable, listed with `include_closed`); **Reopen** goes back to Ready when there is a brief,
  else Shaping. **Delete** is permanent and also removes the files; the page waits 6 s (`UNDO_MS`) so *Undo* can
  cancel it, and sends it when the wait ends or the page is left.

## The brief

Markdown with `## ` sections: Problem, Who it is for, Shape of a solution, Scope, Open questions, Risks. Every save is a
row in `idea_brief_versions` (`PUT /ideas/:id/brief`; the same text makes no version; the owner's edits are by `you`).
*Restore vN* saves the old text as a new version. The page compares two versions as a line diff.

## Files, sketch, links

- Files: `POST /ideas/:id/files?name=` with the raw bytes as the body, at most 10 MB (`ideas.MAX_FILE_BYTES`; over it is
  `413` with an `error … next:` message). They are stored under a generated name, never the client's path, and are served
  with `nosniff`; only images show inline.
- Sketch: the Excalidraw scene is saved as JSON on the idea (`PUT /ideas/:id/sketch`, with a PNG thumbnail). The AI draws
  by queuing shapes with `POST /ideas/:id/sketch/ops`; the open whiteboard polls `GET /ideas/:id/sketch` while `drawing`.
- Links: a URL (http or https), a ticket of the repo, a brain note id or another idea.
- `cost_usd` on the idea is the total cost shown on the page (later tickets add to it).

## Move to Triage (`POST /ideas/:id/triage`)

The one step that sends an idea to GitHub. The dialog (`web/src/features/ideas/triage/`) shows the issue first
(`POST /ideas/:id/triage/preview`: no GitHub call, nothing stored; `?split=true` runs the AI split and adds its cost to
the idea). Create makes one issue, or several linked ones with an umbrella (`workflow_routes.create_batch`); they land
untriaged on the Triage page. The idea becomes In work only after GitHub accepted them; a failure changes nothing, the
dialog stays and Create becomes Try again. A second call for an In work idea is a 409.

- Open questions: **Answer** goes under `## Answers`; **Ask me when it runs** (default) stays under `## Open questions`;
  **Coder decides** writes `Coder decides[: constraint]` under `## Answers`; **Drop** leaves it out of the issue only.
  The issue text never settles a question; the run asks the open ones (#1128).
- Images: GitHub has no upload API for issue images, so they are committed to the branch `mifal-idea-assets`
  (`ideas/<id>/<file>`) and linked from the body. An upload failure creates no issue.
- The body ends with `Idea #<id> in mifal: <link>`.
- Tags are shown in the dialog but are not sent as GitHub labels.

CLI: `mifal idea show|brief|close|reopen|link|triage` (see `public/agents/cli.md`).

## AI tools: Grill me, Review, Chat, Ask (`server/src/mifal/idea_ai.py`)

Every one starts with a click and shows its cost before (`GET /ideas/ai/estimates`, constants in `idea_ai.ESTIMATES`) and
after (`cost_usd` of the answer). There is no spending cap beyond each agent call's own `max_budget_usd`. Every call is
stored in `idea_ai_runs` (also a failed one: the money was spent), added to the idea's `cost_usd` and listed per tool as
`cost_by_kind` on the idea. A failure is a `502` with `error: … next: …`; the page keeps its input and offers Retry.

- **Grill me** (`POST /ideas/:id/grill/questions`, `/grill/finish`): the feature grill (`grill.run_questions`) over the title,
  notes, brief and file names. Depth: *quick* = one round of at most 5 questions, *normal* = at most 2 rounds, *deep* = up
  to `GRILL_ROUNDS_MAX`. The client holds the rounds. Finish writes the whole brief as a new version by `grill`; a brief
  that changed since the questions began is a `409` (`base_version`).
- **Review** (`POST /ideas/:id/review`, `GET` for the last one, `POST …/review/apply`): one read-only run (Read, Grep,
  Glob, brain search) over the brief, open tickets and other ideas. Value, effort and risk, and findings (overlap, in the
  code, missing). An overlap target that is not a real ticket, idea or brain note is dropped. Apply adds only the ticked
  findings (Risks, Open questions) as a new version by `review`. *Link them* is a separate click that uses the link route.
- **Chat** (`GET|POST /ideas/:id/chat`): one persistent chat per idea. The model can only *propose* the new text of one
  section; the proposal stays pending on its message. `POST …/chat/proposals/:message/accept` is the only way it reaches
  the brief (a new version by `chat`; `409` when that section changed since), `…/reject` leaves the brief as it is.
- **Ask** (`POST /ideas/ask`): one question over all ideas of the repo (newest first, within a size budget); the answer
  links only to ideas that exist.
## Capture channels

Every channel ends in the same `POST /ideas` (`ideas.capture`); the idea keeps where it came from (`source_kind`, `source_detail`)
and the detail page shows it in a banner ("Captured from Telegram · voice note", then one line on what that means).

- The Ideas page box (`page`) and the header Quick add (`header`).
- CLI: `mifal idea add "text"` (`cli`); `--source claude --detail "topic"` marks a Claude Code session (`claude`).
- Claude skill: the `idea` skill of the `mifal-brain` plugin runs `mifal idea add --source claude`, or posts to the API.
- Telegram (`telegram`): `/idea <text>`, or `/idea` / the 💡 Idea button and then the next message. A voice message or a photo
  sent while a repo is chosen is always saved as an idea (no skill session needed): the voice note is kept as an audio file
  (no transcription; the idea text is the caption or "Voice note (12 s)"), a photo as an image (text: its caption or "Photo").
  Files are limited to 10 MB; a file that is too large or fails to download leaves the idea saved and says the file is missing.
  Only users on the Telegram allow-list can capture. Plain text without `/idea` still shows the menu.
- Save as idea (`run`): a button on a follow-up, a reviewer finding and a chat answer (run chat, follow-ups chat). One click
  saves it, with detail `run #N · follow-up` / `reviewer finding` / `chat`; text over 2000 characters is cut.

## Surprise me (`/surprise/*`, `mifal idea suggest`, `mifal idea take`)

A button on the Ideas page. It runs only when clicked: one **proposing** call writes three cards (small, medium, bold), and a
separate **critic** call writes each card's risk (low, medium, high, the Planner's scale) with a reason, and its good, bad and
ugly, so no card grades its own idea. The proposer starts from a digest (open tickets, every idea, failed runs, merges,
follow-ups, brain notes) and may read the repo (Read, Grep, Glob). Its evidence is checked afterwards: a ticket in the cache, a
run in the index, a file under the repo, an idea, a brain note; invented evidence is dropped, and a card left with none is
dropped. A card whose title is the same feature (token overlap of 0.6) as an open ticket, any idea (a Closed idea is a card
turned down) or, for **3 more**, a card of the last round, is dropped. A round that leaves nothing is `empty`; a failed call is 502
and stores nothing. The expected cost before the click is the median of past rounds (else $0.50); the real cost comes with the round.

Rounds (the last 10) are kept in `.mifal/runtime/surprise/rounds.json`; cards are `r<round>-<n>`.

- **Idea** (`take`): a Spark idea, source `surprise`, the card as its first note and brief, its share of the round cost on it.
- **Idea + run** (`take` with `run`): the idea, then the ticket (title, the brief, **Acceptance criteria** from the card's shape, the idea's
  open questions as in Move to Triage) on the card's board, started at once: it skips Triage. The idea is In work. The response's
  `state` is `running`, `queued` (the board is at its run limit) or `held`. The merge follows the board's autonomy. The button shows
  the board and its median run cost ("Idea + run · Development · ~$4"). A GitHub failure keeps the Spark idea (502 with `idea_id`);
  take again with that `idea_id`.
- **Not this** (`reject`): a Closed idea with the optional reason.

A card can be used once (409 after).
