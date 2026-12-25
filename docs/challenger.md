# The Challenger

The contract of the Challenger (#1204; design #1197). The other sub-tickets of #1204 build storage, rules, the agent and the screens on it. Toggle: `mifal-1204-challenger` (Off by default). Closest relatives: the board manager (`docs/manager.md`) and the brain (`docs/brain.md`).

## What it is

The Challenger is an agent that judges finished work and raises *challenges*: questions with evidence and a proposal.

- It judges only after a run ends, never a run in flight (that stays with the manager and the umbrella inspector).
- It never writes brain notes.
- It never files tickets by itself: it drafts them, and the owner creates them with one click.
- It never changes its own budget or limits.
- It never edits another agent's prompt.
- It never answers a product question.

## The challenge record

| Field | Meaning |
|---|---|
| id | the challenge's id |
| repo | the repo it is about |
| target | `brain`, `run`, `setup` or `owner` |
| kind | an id from the catalogue below |
| title | always a question |
| claim | what the Challenger says is wrong or unproven |
| evidence | a list of references (a run `ticket/seq`, a step id, a finding id, a note id), each with the counted fact |
| evidence level | `1` seen in the data, `2` shown by a fact check, `3` proven by replay (reserved for later) |
| proposal | `ticket_draft`, `setting_change`, `own_action` or none, with its text |
| trade | for a setting change: what gets cheaper and what may get worse |
| ugly | one or two lines on how the challenge itself may be wrong |
| cost today | an amount and its unit, e.g. "$31 a week", "1 extra round in 4 runs" |
| state | see States |
| outcome | set when the state is `closed` |
| linked ticket | the ticket the owner created from a draft |
| linked fact checks | the fact checks written for it |
| requests | what a look asked the owner for (#1264): see below |
| created, updated | times |

**Requests** (table `challenge_requests`, #1264). A look may end with up to 3 requests: `web_page` (one full `https` URL and why) or `budget` (an amount in dollars, at most $5, and why; at most one). Each is stored with its challenge: `kind`, `url` or `amount_usd`, `why`, `state` (`open`, `allowed`, `denied`, `failed`), `reason` (why a download failed), `answered_by` and `answered_at`. Every change is a challenge event (`request_open`, `request_allowed`, `request_denied`, `request_failed`). A request is answered once: the second answer is 409.

## States

`new`, `testing`, `your_call`, `applied`, `closed`. The outcome of `closed` is `worked`, `did_not_work`, `dismissed` or `not_proven`.

Allowed transitions (all others are refused; nothing leaves `closed`, a pattern that comes back is a new challenge):

| from | to |
|---|---|
| `new` | `testing`, `your_call`, `closed` |
| `testing` | `your_call`, `closed` |
| `your_call` | `applied`, `closed`, and `new` for a rule card only (#1279, see below) |
| `applied` | `closed` |

One move is for the rules only: `your_call` -> `new`, when a waiting card proposes `queue_rewrite` for a note that has been queued for a re-check since (no owner, API or CLI call can make it). One more move exists, for the follow-through only: `applied` -> `your_call` when the fix did not change the fact (see Follow-through).

`applied` closes as `worked` or `did_not_work`. `dismissed` needs a reason (see Owner cards). `not_proven` is for a challenge whose test did not prove it, and for an unanswered card of a rule whose claim no longer holds when its cases are computed again (#1447, see "Checked again"): it closes by itself with one plain sentence that says why (event `state`, who `rule`) and sends no message.

**A card with a proposal waits (#1276).** A card made with a `proposal_kind` other than `none` goes to `your_call` at once, with a `state` event (`new` -> `your_call`, who = the maker). This holds for cards of rules, of looks and of the owner patterns that carry a proposal. A card without a proposal stays `new`, except an owner card: it waits in `your_call` for the owner's Agree or Dismiss (see Owner cards). "Look closer" on a card without a proposal: when the look proposes something, the card takes it (`proposal_kind`, text, trade, ugly) and goes to `your_call`; a proposal that is already there is never replaced. A fact check that waits for approval or is running does not hold a card back: the card lists it in `linked_fact_checks`.

**At most 3 cards of rules wait per target.** `challenges.RULE_WAIT_MAX = 3` cards with `source = rule` in `your_call` per target (`brain`, `run`, `setup`). The others stay `new` and move up when one leaves `your_call` (answered, dismissed), the ones with the most cases first, then the oldest. Owner cards keep their own limit (`owner_cards_open_max`); cards of paid looks (`source = look`) and over-limit own-action cards are not counted and never wait. `source` (`rule | look | owner`) is stored on the card; a look that gives a proposal to a rule card makes it a `look` card.

**A card gives up its place when its note is already in line (#1279).** A rule card that proposes `queue_rewrite` for a note that already waits for a re-check (`brain_recheck.open_note_ids`) has nothing left to propose: it stays `new` and takes no place, and the next card moves up. A card already waiting in `your_call` whose note gets queued by someone else steps back to `new` (event `state`, "its note already waits for a re-check") in the next pass, and the next card moves up. When the re-check is done and a later pass still sees the finding, it moves up as usual. Cards of looks and of the owner never step back. "Do it" keeps its refusal (409, the note already waits).

A rule's `setting_change` card always has a proposal text and a trade. S1 names the reviewer and its runs in 30 days and says: run it only for the files it is about (the node's `paths`), or take it out of the workflow; the trade is its cost in 30 days and what may be missed.

## The card rule

A card needs 3 cases in 30 days, or one case that cost $10 or more. One bad run alone gets a note on its scorecard, not a card.

**The rule is the same when a card is checked again (#1447).** A card holds while 3 distinct runs of its true cases lie inside any 30 days, or one true case cost $10 or more (`challenges.meets_card_rule`); B5, B7 and B10 need one true case. Age alone never closes a card: an old card that nobody answered stays while its cases are true.

**A case is something that happened, not a day that passed (#1276).** The same kind, subject and run is never counted twice (`challenges.open_once`, also used by the run rules): B1 (restated and environment), B3, B4 and B8 make one case per run that shows the finding. Four daily passes on unchanged data give the cases of one pass; a new run that shows the finding adds exactly one. Cases of a card the owner dismissed stay with it, so a dismissed card comes back only with 3 new runs after the dismissal.

**Measured rules (B5, B7, B10)** measure many steps or two texts, so one measurement is enough for a card (`challenges.open_measured`; its run_ref is `measure:<kind>:<subject>`). While that card is open a later pass updates its claim, title, evidence and `measure_json` and adds no case. After a dismissal a new card comes back only when a note's text changed (a hash of the text), or its share (B5) or size in bytes (B7, B10) is at least 1.5 times what it was when the card was last updated. B11 stays a note: one case of B1 per note (`run_ref` = `note:<id>`), never a card on its own.

**One note, at most one waiting card from the rules.** When several rules match one note, the first in the order B4, B3, B8, B1, B7, B5 makes the card and the others are added to it as evidence (an `evidence_added` event, no case). B10 names no note and is not merged. A card that is already open for the note keeps the card: a later rule only adds evidence to it.

## Owner cards

- Only patterns, never one case.
- At most 3 open at once (`owner_cards_open_max`); the rest wait in line.
- The owner must answer.
- **An owner card is answered, not only dismissed (#1281).** An owner card has no proposal, so it goes to `your_call` the moment it opens (and a card still in `new` from before moves there in the next sweep), inside its own limit of `owner_cards_open_max`: a fourth pattern waits in line as before. The buttons are **Agree** (`POST /challenges/{id}/accept`: records the answer, moves the card to `applied` and changes nothing else; it has no expected effect and no Undo) and **Dismiss…** (a reason is required and becomes a ruling).
- Dismiss needs a reason, which is kept as a *ruling*.
- The Challenger reads the rulings before it raises anything, and does not raise the same pattern again unless its cases doubled.

## Its own actions

It may: retire a note, turn a note's filler off or on, queue a note for a rewrite, and write and run fact checks. Each has Undo and is reported. At most 5 a week (`own_actions_per_week`), and only with evidence level 2 or more (for the filler: the #1192 rule, `docs/brain.md`).

**Built (#1217, `challenger_actions.py`).** Four actions: `retire_note`, `filler_off`, `filler_on`, `queue_rewrite`.

- **Evidence.** Level 2 is a fact check that really flipped: of its runs that said `holds` or `flipped`, the newest is `flipped` and an earlier one was `holds` (a script that was wrong from its first run raises no flip). The check is one of the note, or one of a card that names the note (its subject or an evidence ref), its own or linked to it (`challenge_id`). A card's own `evidence_level` is not used: a paid look gives every card level 2 without a fact check, and a card about another note is no door. Below level 2: 422 `error: ... next: ...`, nothing written. No action is taken on level 1. A finished experiment also counts: a card that names the note whose applied change was measured (#1219) and settled as `worked` or `did_not_work`.
- **Retire** goes through the vault's own path: the move waits in the pending worktree (`retired_by: challenger`, reason `Challenger: <why>`), then `approve(keep_rest=True)` merges only that note. It is refused (409) while a librarian run holds the vault. **Filler off/on** uses the #1192 rule: *off* is refused (409, not counted) for a note that is already off, *on* for one that is not off. An explicit off is the table `brain_filler_off`; it holds until a later "on". **Queue a rewrite** adds a re-check row with the reason `challenger` (409 when the note already waits).
- **Reported.** Each action is one `own_action` challenge event (`who: challenger`, `data`: `action`, `note`, `title`, `why`, `undo`), an Inbox notice (kind `challenger_action`, "The Challenger retired a note: <title>", for 7 days or until undone) and a count for the daily line (`data.action`).
- **Undo** writes an `own_action_undone` event (the action's event is never edited) and moves the retired note back, restores the filler rows, or drops the queued row. 409 with the reason when the note changed since: a retired note edited or moved, its old path taken, a filler row changed, the note edited, or the librarian already took the rewrite. An undo does not give the week's count back.
- **Limit.** `own_actions_per_week` (5) per ISO week (Monday 00:00 UTC). Past it nothing changes: the action becomes a card in `your_call` (`proposal_kind: own_action`, an `own_action_over_limit` event); accepting it runs the action (see "Do it"). A card that already carries a ticket draft or a setting change, or is closed, is never overwritten: a separate `own_action` card is opened, and the result's `moved` says whether it reached `your_call`. One action runs at a time (a lock around the count, the change and the event), so two requests cannot both take the 5th slot.
- **"Do it" (#1276).** A card stores its action and note as fields (`action`, `action_note`), not only as text; a look whose `own_action` names no known action or no existing note is stored as a `ticket_draft`. For an `own_action` card in `your_call` the button is "Do it", with the action in words ("Queue the note for a rewrite"). `POST /challenges/{id}/accept` runs the action first, under one lock (so a double click runs it once: the second click finds the card `applied`, 409), then moves the card to `applied` with its Undo. The owner's yes replaces evidence level 2, and the event carries `by_owner: true`: it does not count against `own_actions_per_week`. When the action is refused (409, the note already waits, the librarian runs), nothing is written, the card stays in `your_call` and the page shows the reason. Nothing is written to the brain before the click. A `setting_change` card has the button "I changed it" and a link to Settings: mifal does not change a setting for the owner; accepting only moves the card.
- **Undo for #1219.** `challenger_actions.undo` is the reversal behind #1219's Undo. It uses the action's own `own_action` event (its `data.undo` record: blob sha and filler/re-check rows) as the effect record; no separate #1219 effect record exists on this branch.
- API: `POST /challenges/actions`, `GET /challenges/actions`, `POST /challenges/actions/{event}/undo`. The Undo buttons on screens are #1202 and #1203.
- **Two Undo routes.** `POST /challenges/actions/{event}/undo` reverses one own action (the low-level route). `POST /challenges/{id}/undo` (#1219) is the card's Undo, the one screens call: it first reverses every not-yet-undone own action taken for that card through `challenger_actions.undo`, refusing with the same 409 (and recording nothing) when the note changed since, then records the Undo, the event and the score. A card whose change was not an own action only records, as before.

## In the daily (#1220)

Behind the toggle `mifal-1204-challenger`: off, nothing runs and nothing is shown.

- **The recap line** (`recap.challenger`, `runtime/daily_facts.challenger_line`): "Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used". *New* = challenges created in the window; *proven* = challenges in `your_call` now; *retired* = `own_action` events with `data.action == "retire_note"` in the window (the writer of own actions records them so); the spend is the week's, against `challenger.weekly_cap_usd`. No line when new, proven and retired are all 0 (spend alone is not news). The manager's Telegram digest gets the same line.
- **The seat:** a participant (`challenger`) that speaks last. It answers from the scorecards of the runs finished since the last daily and at most 3 open challenges (`your_call` first, then `new` and `testing`, by id), and names at most 3 in `challenges`; an id that is not a challenge is dropped. Its agent file is `agent-challenger.md`; without it a built-in prompt is used.
- **Answers:** the scrum master puts a person's "accept #N" or "dismiss #N: reason" into `answers`; code applies it with `challenges.accept` / `challenges.dismiss`, only to a challenge the seat named in this daily. A refusal (no reason, wrong state, not named, or a claim that no longer holds) is a `system` line of the transcript and the daily goes on. An accept first computes the cases of a card of a rule again (see "Checked again"); a card that closed by itself is not counted in the recap line.

## Budget

One weekly cap in dollars (`weekly_cap_usd`, 25). A look costs at most $1 (`look_max_usd`). At the cap, paid work stops until the next week and free work goes on.

- **The week** is the ISO week in UTC: Monday 00:00 to the next Monday 00:00, keyed like `2026-W52`. At the turn the spent amount starts again from 0.
- **The ledger** is the table `challenge_spend`: time, amount, status, kind (`look`, `fact_check`, `guess`, `other`), the challenge, the job and the billing (`api`, or `subscription`, where the amount is the measured cost, not a bill; it counts against the cap too).
- **Spending** (`server/src/mifal/challenge_budget.py`): a paid job `reserve`s its maximum before it starts (status `reserved`) and `book`s its real cost when it ends (`booked`, never above the maximum); a failed or cancelled job `release`s the hold. A reservation is one conditional insert, so two jobs cannot pass the cap together. A row stays in the week it was reserved in. Free work reserves 0 and always passes.
- **At the cap** a paid job is refused: `error: the Challenger's weekly cap is used up ($25.00 of $25.00). next: it starts again on Monday 00:00 UTC, or raise weekly_cap_usd in Settings`. The page reads the same text from `blocked.message` (`blocked.reason` is `budget_cap`).
- **The API** `GET /api/repos/{repo}/challenges/budget`: `week`, `week_starts_at`, `resets_at`, `cap_usd`, `spent_usd` (booked + held), `reserved_usd`, `remaining_usd`, `by_kind`, `by_challenge` (`challenge_id`, `title`, `spent_usd`), `by_billing`, `blocked` (or null) and `weeks` (8, oldest first, zero weeks included).
- With the toggle `mifal-1204-challenger` off, nothing is reserved and the route answers 404 `feature_off`.
- **Cost estimates (#1289).** Once at least 5 cards have both an estimate and a real cost (see "Cost estimate"), the budget carries `cost_estimates` = `{cards, inside_range, median_ratio, text}`, and the Budget page shows `text` on one line: "Cost estimates: 6 of 8 were inside the range. Real costs were 1.2 times the estimate." With fewer cards it is `null` and nothing is shown.

## Code checks the evidence

A challenge whose references do not exist is dropped and counted. (Built, #1208: `challenges.open_challenge` checks every `run`, `step`, `finding` and `note` reference before a card opens.)

## Looks

A look is a paid, read-only call of the `challenger` role (`runtime/challenger_look.py`, seed `agents/agent-challenger.md`, tools Read, Grep and Glob, the model and effort from the settings). Behind the toggle `mifal-1204-challenger`: off, nothing runs and the route answers 404 `feature_off`.

- **Input:** for a run, its scorecard and the paths of its files; for notes (`look_notes`, code only for now), the notes and their brain impact numbers. The brief is saved in `.mifal/runtime/challenger/briefs/`.
- **What the model can read:** the folder of the one run it judges (`.mifal/runtime/<ticket>/runs/<seq>/`, through `AgentRequest.open_dirs`) and the repo's files, with `Read`, `Glob` and `Grep`. Never another run, the database, the brain, the settings, `.mifal/prod` or `.mifal/sandbox`; a `..` or a symlink out of the folder is refused. Never a secret file, anywhere: `.env` and `.env.*` (`.env.example`, `.env.sample` and `.env.template` are open), `*.pem`, `*.key`, `id_rsa`, `id_ed25519`. A `Grep` or `Glob` over a folder that holds one is refused whole (a hook can deny, not filter); the model names a narrower folder. Other agents are unchanged. A run whose folder or `run.json` cannot be read gives `failed` with the reason before any agent call: nothing is reserved.
- **Output:** `what_happened`, a `title` that is a question, the `claim`, the `kind` (a catalogue id), `evidence` (`type`, `ref`, `fact`), the proposal, the `trade` and the `ugly` line.
- **The check:** the evidence goes through `open_challenge` before a card opens. A look with a reference that does not exist is dropped and counted (`GET /challenges/dropped`); its cost is still booked, the model was paid. An invalid answer opens nothing and is not retried, to stay inside the cap. A usage limit gives the hold back.
- **A look makes a card at once** (`force_card`): the card rule (3 cases or $10) is for free rules; a look is paid, deliberate evidence. It joins the open card of the same kind and subject.
- **The cap:** each look reserves `look_max_usd` from the weekly budget and books its real cost, never above it. At the cap the look is refused (429 `budget_cap`), the agent is not called, and a card the look was asked on gets a `look_refused` event with the `error: ... next: ...` line.
- **Challenge this** (#1202): the request may carry `question` (the owner's doubt, in their words) and `subject` (what it is about: a note, a reviewer, a model). Both go into the brief as untrusted text under "The owner's doubt". The look still needs a `run` or a `challenge_id`; the web button on a note, a reviewer row or the model setting uses the newest finished run.
- **Never on a run in flight:** a run that is not `succeeded`, `failed` or `cancelled` is refused (409 `error: run T/S has not finished. next: ask again when it ends`); an unknown run is 404. Nothing is reserved.
- **The weekly pass** (`weekly_pass`, the engine loop `mifal-challenger`, checked hourly) looks at the costliest flagged runs of the last 30 days, once per ISO week, until the remaining budget is below `look_max_usd`. Flagged: the run did work again (rework cost above 0) and it failed or the rework share is 0.25 or more. A run that already has a card, a join or a drop is skipped.
- **The API of requests:** `GET /challenges/{id}` carries `requests`. `POST /api/repos/{repo}/challenges/{id}/requests/{request_id}/answer` with `{"answer": "allow"|"deny"}` answers `request`, `open_requests` and `second_look` (the look result, when this answer was the last one and something was allowed). 404 unknown card or request; 409 answered already; 429 the second look hit the weekly cap. Off: 404 `feature_off`, nothing runs.
- **The API:** `POST /api/repos/{repo}/challenges/look` with `{"run": "12/1"}` or `{"challenge_id": 4}` ("Look closer": the first `run` evidence of the card; 422 if it has none). It answers `outcome` (`card`, `joined`, `note`, `dropped`, `failed`), `challenge_id`, `reason`, `cost_usd` and `what_happened`. These two stay on the response (#1202 keeps them, as server tests and callers use them); the contract in `docs/api/1202-challenger-look-question/` lists them and supersedes #1213's.
- **Ask the owner** (#1264). When the files of the run are not enough, the look may end with `requests` (see "The challenge record"). A look never waits for an answer (it has a 10 minute limit and the weekly pass can run at night): it finishes, makes its card and stores the requests as `open`. A bad request (not `https`, a private address, a login in the URL, an amount above $5 or not above $0, a second budget, a fourth request, no reason) is dropped with a line in the log; the card is never dropped for it. Requests of a look at notes are dropped too. The card's page shows each open request with Allow and Deny: the **whole URL** as plain text (never shortened, never a link that opens by itself) or the amount, and the reason. The Inbox has one item per card with open requests (`challenger.look` = `requests`), which opens `/r/<repo>/challenger/<id>`. Only a person answers: `mifal challenger allow|deny ID REQUEST` is refused inside a mifal agent, like accept and dismiss. The CLI marks its calls with the header `X-Mifal-Agent: 1` when `MIFAL_AGENT=1`, and the answer and second-look routes refuse a call that carries it (403 `agent_refused`). The server cannot tell an agent that leaves the header out from a person, so that guard is best effort, as for accept and dismiss.
- **The second look.** After the last open request of a card is answered, and at least one was allowed, **one** second look runs on the same run (`challenger_requests.answer`, run as a task of the runtime that a dropped HTTP connection does not cancel; a marker `challenger_second:<id>` keeps a retry from running two), with the same evidence check, and updates the **same card** (event `look`, `second: true`; the card's question, claim and proposal are replaced; a closed card only gets the event). If all were denied nothing runs. The second look's own `requests` are ignored, so it cannot go on asking.
  - **Web page.** mifal's code downloads the page (`runtime/challenger_fetch.py`), not the model, which gets no web tool. The model gets the text in the brief inside `<untrusted>`, cut at 60,000 characters with a note when it was cut. `GET` of exactly the allowed URL, `https` only, no cookies, no login, no proxy from the environment, at most 5 MB and 60 seconds, text types only (HTML, plain text, JSON, Markdown, XML). A redirect is followed only within the same host, at most 5 times. Private, loopback, link-local and reserved addresses are refused, checked on the **resolved** address (every address of the name) and again on every redirect; the connection goes to the address that was checked. Every refusal is an `error: ... next: ...` line the owner reads on the request. A download that fails makes the request `failed` with the reason; the second look runs without that page only when another request was allowed.
  - **Budget.** The second look's maximum is the allowed amount (at most $5) instead of `look_max_usd`, reserved from the weekly budget as usual: at the cap the second look is refused (429 `budget_cap`), the card gets a `look_refused` event and the requests stay `allowed`. A second look that is refused or fails gives its marker back: the card's detail carries `second_look_pending`, and `POST /challenges/{id}/second-look` (the page's "Run the second look" button) runs it again (409 while a request is open, when nothing was allowed, or when it ran already). Without an allowed budget request `look_max_usd` holds.
- **Two reads that need no question.** A look may read the folders of the **earlier finished runs of the same ticket** (a lower `seq`) as well as its own run; the brief lists them. Runs of other tickets, later runs, the rest of `.mifal/` and secret files stay closed. It may also search and read the **brain**, read-only, as the other chats do (`run_chat._brain_for_chat`): the search command `mifal brain search` is the only shell command (`AgentRequest.bash_only`: the command must start with it and hold no `;`, `&`, `|`, redirect, `$(...)` or backtick); `WebFetch` and `WebSearch` are refused. No brain, no shell at all.
- **Stored:** the look of a run is the setting `challenger_look:<ticket>/<seq>` (`at`, `outcome`, `challenge_id`, `cost_usd`); the pass week is `challenger_pass_week`. A look also adds a `look` event to its card.
- **Fake agent:** the `challenger` role answers a valid look (`scripts/dev.sh --fake` costs nothing). `[fake:look-missing-step]` in the prompt cites a step that does not exist; `[fake:look-bad-title]` answers an invalid title.

## The catalogue

| id | The question | Seen in (free) |
|---|---|---|
| B1 | Can the cause be fixed so the note is not needed? | note kind environment or test-howto; the same environment problem logged again; restated 3 times in 30 days |
| B2 | Is this note still true? | the code it cites changed; its fact check flipped |
| B3 | Does this note have any effect? | brain impact: the failure is as common with the note as without |
| B4 | Does this note mislead? | brain impact: the failure happens while the note is in the prompt |
| B5 | Should this note be an instruction instead? | delivered in most prompts |
| B6 | Should this note be a lint rule, a test or a doctor check? | the note forbids something and the mistake still happens |
| B7 | Do these two notes say the same thing? | text match |
| B8 | Why does this note not reach the prompt? | brain impact: missed delivery |
| B9 | Why is there no fix for this repeated failure? | the same failure text in 3 runs, no note, no fix |
| B10 | How much of each prompt is brain, and how much had a reason to be there? | brain bytes per prompt, filler share |
| B11 | Was this note merged without approval checked? | environment, test-howto and flaky-test notes merge without approval |
| R1 | Did these runs really pass? (green but wasteful) | scorecard: rework share, rounds, cost |
| R2 | Was the plan fixed downstream? | Coder departures from the plan, a second Planner step |
| R3 | Was this review round a false alarm? | every serious finding of the round ended not confirmed |
| R4 | Why was this finding raised again? | finding outcome raised_again |
| R5 | Why was this PR delivered with serious findings open? | finding outcome open_at_delivery |
| R6 | Why did this run fail, and has it failed this way before? | error reason, failed step, the same failure text earlier |
| R7 | Is this limit too low, or the tickets too big? | limit.hit events |
| R8 | Did this run pass only because someone stepped in? | manager events, inspector notes, owner reruns |
| R9 | Was this umbrella split into the wrong tickets? | inspector journal and notes |
| R10 | Why did this ticket need three runs or more? | run seq, the reason for each rerun |
| R11 | Does this check ever fail, and when it does, is it noise? | check results per target |
| R12 | Why was this run cancelled? | run status, who cancelled |
| S1 | Why is this reviewer in every run? | findings by severity per reviewer |
| S2 | What does this reviewer catch that no other does, and how often is it wrong? | finding outcomes, cost per kept finding |
| S3 | Is this agent on the right model? | cost and rounds by model |
| S4 | How does the new model do on old tickets? | a new model id in the settings |
| S5 | Is this effort level right for this role? | cost by effort |
| S6 | Does any agent use this part of its prompt? | brief section sizes per step |
| S7 | Does this workflow step ever change the result? | step results over time |
| S8 | Is this limit or cap hit often? | limit events |
| S9 | Do the manager's actions help? | the manager's ledger, outcome by kind |
| O1 | Do skipped Planner questions come back as serious findings? | answers left empty; what happened later |
| O2 | Do tickets without acceptance criteria cost a review round? | the ticket text; the scorecard |
| O3 | Why are approved notes retired soon after? | brain history |
| O4 | Do manual retries fail the same way again? | who started each rerun |
| O5 | Do agreed manager suggestions fail, or dismissed ones turn out right? | the manager's ledger |
| O6 | Was the autonomy level or priority right for this ticket? | triage data; the scorecard |
| O7 | Does this setting ever matter? | limit events |

### The brain rules (code only)

`runtime/challenger_brain.py` runs once a day (the marker `challenger-brain:daily`), only with the toggle on, and calls no
model. B1: a note of kind environment or test-howto whose problem was logged 2 or more times in 14 days after the note was
written, or any note restated 3 times in 30 days; a note that already has an "Agents keep re-learning" item gets no
challenge. B11: a note of kind environment, test-howto or flaky-test written in the last day adds one case of B1 for that note (once per note; it never makes a card alone). B3 (10 or more fix rounds that had the note (`B3_MIN`; 2 is chance, #1447; the card says how many tries its numbers rest on), fixed no more often than the fix rounds of failures no note warns about), B4
(2 failures with the note in the prompt in 30 days), B8 (2 missed deliveries in 30 days). B5: delivered
in 40% or more of at least 5 steps in 7 days. B7: two notes with 80% or more of their words in common. B10: more than 6000
bytes of brain per prompt and under half the notes in it with a reason (`failure` or `paths`).

**Proposals that can be done (#1276).** The rules write them in code (`runtime/challenger_proposals.py`), not a model:

| Rule | Proposal |
|---|---|
| B1 | `ticket_draft`: fix the cause, with the note, the runs and the failure text. When an open "Fix the cause" ticket exists already (`env_problems.ticket_number`): no second draft, `proposal_kind none`, the card's `linked_ticket` is that ticket |
| B3, B4, B8, B5 | `own_action` `queue_rewrite` of the note, with the reason (B8: the paths or failure text it lacks; B5: narrow it) |
| B7 | `own_action` `queue_rewrite` of the shorter note, naming the other one |
| B10 | `ticket_draft`: lower the filler, with the measured bytes and reason share |
| R3 | `ticket_draft`: tune the reviewer's agent file in `.mifal/agents/` |
| R4 | `ticket_draft`: find out why the fix was partial. It names each finding with the round it was raised in and the round it was raised again in |
| R5 | `ticket_draft`: close the findings that are still open. The claim counts blocking and should-fix, and the ticket says that mifal delivers with should-fix findings when the review rounds are used up |
| R6 | `ticket_draft` when a first-cause step exists, else `none` |
| R1, R7, R10, R11, R12 | `none`: the claim names nothing in the repo that can be changed |
| S1, S2, S8, S9 | `setting_change` |

A ticket draft has a title line (one sentence, at most 90 characters, so the form's `draftOf` takes it as the title), `Problem:` with its numbers, `Runs:` and `Done when:`, and one line that says a rule of the Challenger found this by counting and that no model and no person has checked it (#1447). `Runs:` is a bullet list of all the runs of the card, at most 10, then "and N more"; for R3, R4 and R5 each run lists its findings (blocking first, at most 10, then "and N more", with severity, file and line and the summary cut to one line; an `@name` in a summary is neutralised so a ticket pings nobody). `challenger_tickets.refresh` writes the text again from all the cases when a case joins, when cases are dropped, and in the clean-up; it writes only when the text differs.

The measured librarian triggers ("failure with the note", "missed delivery") have their own daily slot (`measured:daily`) in
`maybe_brain`, so a repo whose re-check queue is empty still queues the first note. Like the rules, it runs only with the toggle on.

## Settings and toggle

Global settings, key `challenger` (`GET` and `PUT /api/settings`, like the board manager's `manager`). Amounts are not negative, and `look_max_usd` is not above `weekly_cap_usd`; a bad value is refused with `error: ... next: ...`.

| Setting | Default |
|---|---|
| `weekly_cap_usd` | 25 |
| `look_max_usd` | 1 |
| `model` | `claude-opus-5-5` |
| `effort` | `high` |
| `own_actions_per_week` | 5 |
| `owner_cards_open_max` | 3 |

The toggle `mifal-1204-challenger` is in `FEATURES` (`server/src/mifal/features.py`), Off by default (`docs/toggles.md`).

## Fact checks

A claim that can be run again. A fact check is a short script with an expected result that shows a claim is true. The brain re-check (`docs/brain.md`) ignores commands and run ids because it cannot run them; a fact check can.

**The record** (`fact_checks`, one row per check; `fact_check_runs`, one per run): the subject (a note id or a challenge id), the script (at most 8,000 characters), the expected result (an exit code, 0 by default, and optionally a text the output must contain), a timeout of 1 to 60 seconds, who wrote it (`challenger` or `owner`), one sentence on what it proves, its approval (below), the last result, its time, the tail of the output (4,000 characters) and the files it names. A script can write at most 1 MB of output (more ends it with `error`; only the output is capped, not the files it writes); `expect_contains` is matched against the last 64 KB of the output.

**Results.** `holds`: the exit code and the text match. `flipped`: they do not. `error`: the copy could not be made, the script could not start, a command was not found (127, 126), a signal killed it, or the exit code is above 128 and is not the expected one (a command inside the script killed by a signal makes bash exit with 128+N: that is not a changed claim). `timeout`: it ran past its limit. A **flip** is a move from `holds` to `flipped`, compared with the last run that was `holds` or `flipped` (a `timeout` or `error` in between hides nothing): it writes a `fact_check_flipped` event on the challenge (when the subject is one), and calls the hooks in `fact_checks.on_flip`, which the brain rules and the own actions subscribe to. A check that was never `holds` raises no flip.

**The runner** (`server/src/mifal/fact_checks.py`):
- a throwaway copy of `origin/<base>` (`git clone --shared --no-checkout`, a detached checkout of the commit, `origin` removed), never the owner's checkout and not a worktree: a worktree shares refs, config and the remote with the owner's repo, the copy has its own, so `git branch`, `git config` or `git push` in a script reach nothing. It is removed every time. The fetch and the copy run under the runtime's git lock;
- an environment built from scratch: `PATH`, `LANG`, `HOME` and `TMPDIR` (the copy), `CI=1`. No token, no secret, nothing from `env_allow`;
- its own process group: killed at the timeout, and once more after every run; a child that started its own session (`setsid`) is found by the `MIFAL_RUN=fact-check/<id>` marker in the environment and reaped (`runtime/leftovers.py`);
- the output is read through a pipe by mifal, which kills the group past the cap;
- isolation (#1265, `fact_check_sandbox.py`): see "The risk";
- one check at a time in the process, and at most 3 per upkeep pass (the ones a merge queued first, then the oldest; the rest wait for the next pass); a request while one runs is refused with 409.

**Written by the Challenger, approved by the owner (#1265).** A look (`ChallengerLook`) may carry one `fact_check`: the script, the expected exit code, the expected text, the timeout, the files it names and one sentence on what it proves. It is stored for the look's challenge with `author=challenger` and the approval **waiting**; a check `fact_checks.create` refuses is dropped with a line in the log, never the card. A waiting check never runs: not right away, not in the upkeep pass, not after a merge and not through `POST /{id}/run` (409). The card's detail page shows it (the sentence, the whole script as plain text, the expected result) with **Allow and run** and **Deny**, and the Inbox has an item (`look: fact_check_approval`) that opens that page. Allow runs it at once and later on the usual schedule; Deny keeps it as denied and it never runs. An answer is for exactly this script (a SHA-256 of it is stored): a check whose script changes waits again. Only a person answers: the routes refuse a request that carries `X-Mifal-Agent: 1` (403 `agent_refused`; the CLI sends it inside a mifal agent), a second answer is 409, who and when are stored and each answer is a challenge event (`fact_check_allowed`, `fact_check_denied`). A check an agent creates through the API also waits, whatever `author` it sends; one stored before #1265 with `author=challenger` waits too, the owner's go on as before.

**When.** Right after it is written (when it is approved); every 7 days; and after a PR merges that changes a file the check names (a file or a folder of it): the merge only marks the check due and the next upkeep pass (`Runtime.maybe_brain`) runs it, so a merge never waits for a script.

**API.** `/api/repos/{repo}/fact-checks`: `GET` (list, `?subject=`), `POST` (store and run), `GET /{id}` (the check with its last 20 runs), `POST /{id}/run` (run again), `POST /{id}/approve` and `POST /{id}/deny` (the owner's answer). No CLI command. With the toggle off the routes answer 404 `feature_off`, nothing runs and nothing is queued.

**The risk.** The scripts are written by an agent. Every script, whoever wrote it, runs with no secrets, in a copy, with a timeout, one at a time, and **isolated** (#1265): no network at all (`127.0.0.1`, mifal's own API, too); it cannot read the user's home folder, mifal's data (`~/.mifal`, `.mifal/`) or the owner's checkout, except its own throwaway copy, the git objects the copy shares (`.git/objects`, not `.git/config`) and the tools on `PATH` it needs to start; it can write only inside its copy. macOS: `sandbox-exec` with a profile built from real paths (`/private/tmp`, not `/tmp`); Apple's `git` and `python3` may print a harmless `couldn't create cache file` line, which never changes a result (the exit code decides). Linux: `bwrap` (bubblewrap) when it is installed. When the machine has no isolation, or it does not start, the script does **not** run: the result is `error` with a text that says what to install, and there is no switch to run without it. `mifal doctor` says whether fact checks can run isolated (`fact_check_isolation`). What it does not stop: a script can still use CPU and time (the timeout and the output cap bound that), and it can run any program the system folders hold. The owner also reads and allows every script the Challenger wrote before its first run.

## Follow-through (#1218)

A brain note that is a workaround becomes a ticket that fixes the cause; when the fix lands the note goes away, for a reason anyone can run again.

- **Links** (table `challenge_followups`, one row per ticket: note, card, fact check, source `card | env | relearn`, `merged_at`, `settled_at`, `result`). `POST /api/repos/{repo}/challenges/{id}/ticket` `{ticket}` links the card the owner made a ticket from (the note is the card's subject, or the first note in its evidence; a card without a note, such as one about a run or the setup, is linked with an empty note; a card in `your_call` moves to `applied`). A link without a note retires nothing and fails nothing when the ticket's PR merges: it settles with `result = no_note` and the card stays `applied` and fills `linked_ticket` and `linked_fact_checks`. The open "Fix the cause:" environment tickets are linked by the daily brain pass to the `environment` / `test-howto` note whose text holds the line of their occurrences (no matching note, no link). An "Agents keep re-learning" ticket is linked to its note when "Open a ticket" creates it. The card view shows `linked_note` and `followup {ticket, merged_at, result}`.
- **The check.** The explicit fact check of the link, else the newest check of the note, else the card's own. A link with no check stays open: nothing is retired without evidence of level 2.
- **The merge.** The merge of the ticket's PR records `merged_at` and queues the check, so the next upkeep pass runs it (the merge path never runs a check). The pass then settles every link whose check ran after the merge:
  - the check flipped: the note is retired by the own action of #1217 (counted against `own_actions_per_week`, undoable) and the card closes as `worked`; the `followthrough_fixed` event carries the check's output. Past the weekly limit the card waits in `your_call` and the next pass tries again once the count allows it;
  - the check still holds: the card goes back to `your_call` with the `followthrough_not_fixed` event "the fix did not change the fact", and the note stays;
  - the check errors or times out: it is tried again on the next pass, three times, then the link is settled as `error` and the card stays as it is.
- **Never twice.** `settled_at` is written once the outcome is applied and a settled link is skipped; a note that is already retired settles the link as `already_retired` with no second action.
- With the toggle `mifal-1204-challenger` off nothing is linked, queued or settled and the route answers 404.

## Did it help? (#1219)

A change is not done when it is applied. On accept (`your_call` -> `applied`) code stores the **expected effect** in `challenge_effects`: the number, the direction, the size and the window in days, with the baseline (the number over the window before). Code picks it per kind, not the agent (`EXPECTED` in `server/src/mifal/challenge_effects.py`):

| Kind | Number | Direction, size, window |
|---|---|---|
| R1 | the rework share of merged tickets (#1214) | down 15%, 14 days |
| S1 | the cost per merged ticket (#1214; the scorecards keep no review cost, so v1 uses this one) | down 15%, 14 days |
| any other | the cases of that kind (`challenge_cases`) | down 50%, 14 days |

The number is repo-wide in v1 (no filter by kind of ticket). The card shows the sentence (`effect.text`, e.g. "the rework share down 15% within 14 days").

A daily sweep (the brain upkeep of the runtime, behind the toggle) settles every effect whose window has ended: the number over `[applied, applied + window)` against the baseline. It closes the challenge `worked` (reached the direction and size) or `did_not_work`. Under 10 merged tickets in a period (#1214) there is no data: the effect stays `pending` and the next sweep looks again; nothing is guessed. A change that did not work is offered for **Undo**: an Inbox item "Did not work: ... Undo?" until `POST /challenges/{id}/undo`, which records the Undo, an event and the score. Reversing an own action is done by the same route (#1217, see "Two Undo routes").

- **Markers:** `GET /api/repos/{repo}/challenges/markers?days=90` lists applied challenges (`challenge_id`, `kind`, `title`, `applied_at`, `status`, `outcome`, `metric`, `direction`, `undone`), oldest first, for the lines on the dashboard graphs.
- **Its own score:** `GET /challenges/score?days=30` (also `GET /manager/scoreboard?role=challenger`): `opened`, `proven` (reached the owner's call), `not_proven`, `accepted`, `dismissed`, `own_actions`, `undone`, and `hit_rate` (applied changes that worked, of those settled; `few: true` under 5). Every challenge has one row in the `suggestions` ledger with role `challenger` (`problem_key` `challenge:<id>`, `expect_within_min`, `expect_sign`, outcome `worked` / `failed` / `undone` / `dismissed` / `expired`); the manager's own scoreboard and the owner pattern O5 read role `manager` only, so the Challenger's misses never count against the manager. A change that worked and was undone later keeps `worked`.

With the toggle off nothing is stored, nothing runs and the routes answer 404 `feature_off`.

## Where it is stored

The repo database (`<repo>/.mifal/mifal.db`) holds `challenges` (the record above), `challenge_cases` (every case the rules saw; a case with no card is a note on the run's scorecard, and the card rule counts these), `challenge_events` (every change: state, who, why), `rulings` (pattern key, reason, date, cases at the time, revoked or not), `challenge_counters` (`dropped_missing_evidence`), `challenge_requests` (what a look asked the owner for) and `challenge_spend` (the budget ledger), `regressions` and `caused_by_events` (the guessed cause of a bug, `docs/triage.md` "Bugs found after merge", routes `/challenges/regressions/{number}`), `fact_checks` and `fact_check_runs` (see Fact checks), `challenge_followups` (see Follow-through). The logic is `server/src/mifal/challenges.py`: `open_challenge` checks every evidence reference by code (a run folder, a step folder, a finding id, a note id), keeps one open card per (kind, subject) and applies the card rule; `transition` is the only writer of the state. Routes: `/api/repos/{repo}/challenges` (list, one, accept, dismiss, `rulings`, `dropped`); CLI: `mifal challenger list | show | accept | dismiss | allow | deny`. An `error: ... next: ...` line is every refusal. Cards in `your_call` and open owner cards are Inbox items of kind `challenge` (`docs/attention.md`). With the toggle off the routes answer 404 `feature_off`, `open_challenge` writes nothing and the Inbox shows nothing.

## Scorecard rules

The scorecard `VERSION` is 2 (#1445: `withdrawn`, new outcome rules); the findings backfill recounts the stored cards once, without opening cards.

A **scorecard** is a small JSON record of one finished run, built by code with no model (`server/src/mifal/runtime/scorecard.py`) from the run's files and the repo DB. It says how much of the run was doing work again and where that started. It is the base of every run challenge. It is never built for a run in flight: a run that parks at a review is not finished.

**Fields.** `result` (status, error reason); `plan` (Planner steps, questions asked and who settled each: `owner`, `coder_decides`, `skipped`, `manager`; Coder departures from the plan); `code` (Coder steps, turns, limits hit, failed checks by target, repairs, flake reruns); `review` (rounds, serious findings, which are blocking and should-fix, by reviewer, each ending `fixed`, `not_confirmed`, `raised_again`, `withdrawn` (the reviewer dropped it and nothing changed), `open_at_delivery` (raised in the reviewer's last round) or `not_reached`); `merge` (CI reruns, conflict rounds); `help` (manager actions in the run's time window, inspector notes, owner reruns and send-backs from `started_by`); `money` (cost by role, the brain's bytes per prompt).

**Rework.** Every step beyond the first attempt of its node: a second Planner step, each Coder step after the first, each review round after the first, each check run after the first, and every repair. `rework.share` is the rework cost divided by the run cost (0 when the run cost nothing). For a ticket, every run after its first (`seq` above 1) counts fully as rework (`rework.ticket_prior_runs` says how many came before).

**Clean pass.** The run merged, is the ticket's first run, and has one Planner step, one Coder step, one review round, no failed check and no help (a count of `unknown` counts as none).

**Where the rework started** (`rework_origin`). The first rule that matches, in this order:

1. `ticket`: the run is not the ticket's first, or a step was re-run because the ticket changed or overlapped another.
2. `limit`: the run or a step ended on a limit (an error reason starting `limit:`).
3. `environment`: a step failed for an environment cause, or a repair ran.
4. `review_false_alarm`: a review round whose serious findings all ended `not_confirmed`.
5. `plan`: the Planner ran again, a step carries a re-run reason, or the Coder departed from a decision.
6. `code`: anything else that was done again.

A run with no rework gets `null`, unless it ended on a limit or an environment cause (those two name where a failure started).

**Unknown.** A source that is missing gives `"unknown"` for the fields it feeds and never an error. A run from before #1206 has no `started_by` (owner reruns are `unknown`) and no step `rerun` (the reason of a repeated Planner step is `unknown`).

**Storage.** The `scorecards` table of the repo DB holds `ticket`, `seq`, `version`, the JSON and the built time. A card is rebuilt when its row is missing or `version` differs from the builder's `VERSION` (bump it when a rule changes). Building twice gives the same JSON; the run files stay the truth.

**When.** A runtime side job builds it when a run finishes (once: a row at the current version is not built again), and a one-time backfill at start builds the finished runs of the last 30 days (at most 500). `GET /api/repos/{repo}/scorecards/{ticket}/{seq}` returns one card; `GET /api/repos/{repo}/scorecards?since=&until=&limit=` lists the cards of runs that finished in a time range (default 30 days).

**Toggle.** All of it is behind `mifal-1204-challenger`: Off, no job runs, the list is empty and a single card is 404.

## The Challenger on other screens (#1203)

Dashboard section and `GET /api/dashboard/challenger/own` (docs/dashboard.md), the daily recap line and seat (docs/daily.md), Inbox items (docs/attention.md) and Knowledge: a badge per note ("Fact check · holds / flipped / running / error", "No fact check"; none at all while the toggle is off) and the section "Retired by the Challenger" (`GET /challenges/actions?days=30`, retire actions not undone, each with its reason, Undo and the date its Inbox notice ends; not drawn when empty).

## The Challenger page

`/r/<repo>/challenger` (`web/src/features/challenger/`; #1312 builds design #1197, option A, "Kanban board with drawer"; where the old text of #1200 to #1202 differs, this section wins). **One sign:** a diamond with "?" (`ChallengerMark`), on a tinted tile next to titles, in the menu and on buttons; it replaces the scales. **One header** for the three tabs Board, Rulings and Budget (`ChallengerHeader`): the sign, "Challenger", the sentence with the repo's name (a phone hides it), the budget meter at the right (this week's spend against the cap, three states: under, near from 80%, at the cap with a red border; it has no line about the cap) and underlined tabs. **Board:** a numbers line (open, waiting for you, proven this month, the numbers bold); one row with the filter chips (icon and count: All, Brain, Runs, Setup, You), at its end "By cost" (one toggle: a list ranked by cost today) and "Challenge this…"; then five boxed columns New, Testing, Your call, Applied, Closed, each at least 248 px wide with title, count and caption on one line (New "Not tested yet", Testing "Check running", Your call "Needs you", Applied "Following through", Closed "Last 30 days"). A narrow window scrolls the board sideways; the page scrolls, not a column. Cards run by highest cost first, then newest; Closed shows 6, then "Show N more". A **phone** opens the board too: tabs of the five columns with counts, "Your call" first, one column at a time. Without cards the five columns stay with "Nothing to doubt yet" under the notice "The Challenger is on. …"; a filter without cards says "Nothing here".

**The card:** target icon and name, the id at the right; the question (4 lines at most); the summary; two chips; a thin line; the state. An owner card says "You · about you", has a thick left edge, its case numbers and "4 cases in 30 days". **The evidence chip** (card, drawer, Inbox, daily) is "Data · n=87", or, for a card with a linked fact check, "Fact check · holds / flipped / error / running" in Knowledge's colors; the list API sends `fact_check` = `{id, result, at}` for it (one query for all cards, no N+1; a card without one sends `null`). **The cost chip** is "$38.40/wk" filled when measured, "≈$46.20/wk est." dashed when estimated, "cost not known yet" in italics when there is no number (every real card today); another unit follows the number. **The state line:** "Opened 20 Dec"; "Fact check ran 20 Dec, 09:14"; "Waiting 3 days for you" (since the card came to Your call, `waiting_since`); "Applied by you · #1194 · judged 3 Jan"; "Done by Challenger · Undo until 27 Dec" with Undo; a closed card shows a colored pill (Worked, Did not work, Dismissed, Not proven, Undone) and the date. An undone card stands in Closed. A look at a card that failed shows "Retry" on the card and "Try the look again" in its drawer. "3 challenges dropped this week" (`GET /challenges/dropped`: `dropped` is this week's count, which resets on Monday, and `items` = `{at, title, reason}`) has "Show the 3".

**A card on the board is short** (#1281): target, id (`ch-0145`), the question, the plain summary (at most 3 lines), the evidence level, the cost today and one line for the state. The facts, the fact check script and "the ugly part" are only in the drawer. An applied own action shows Undo on its card (`POST /challenges/{id}/undo`, which reverses the action first; a refusal such as "the note changed since" shows on the card).

**A card opens in a drawer** (#1281, the owner's pick of design #1197, option A; it replaces "Surface: full-window page" of #1202). A click on a card opens `/r/<repo>/challenger/<id>`: the board stays under a sheet on the right (about 520 px; a full-screen sheet on a phone) over a dark layer without blur (the open card is outlined on the board, the drawer's edge shows no focus line), with a header and an action footer that stay in place while the middle scrolls. The head has the target icon, the id, the state, the question, the two chips once and "Opened 17 Dec" as text. The address is the same one route (`challenger/:id?`), so a direct address, a reload and a link from the Inbox, the daily or a run page open the board with that card's drawer; `?open=<id>` is still understood and redirects to it. The close button, Esc and Back lead to the board with the same filter, view and scroll position, and the focus returns to the card; an id that is not a challenge says so in the drawer. There is no separate detail page.

The drawer starts with the notices (an undone card: "Undone 20 Dec, 14:02. …"; a failed look), then the three plain texts (see "Plain texts"), the requests, **Evidence** (5 facts and 3 link chips with icon and name, "Run #1171", "Note · title", then "N more"), **Fact check** (the box has the color of its result; "Flipped: the claim is no longer true"; the script on one scrolling line; Last result is the real output with its exit code; Ran has the time and the duration), **Proposal** (it ends with **What it costs**; a ticket draft has a title bar and faded text with "Read the whole draft before you create it." and **Read in full**, and Create ticket waits for that unless the draft fits; then its steps "Draft saved", "Creating the issue on GitHub", "#… created and linked"; when GitHub fails: **Try again** and **Copy draft**), **The ugly line** (a tinted box with a thick left edge) and **Follow-through** (Expected, Deadline, Standing with the number now, from how many runs and a bar, End result; `standing` = `{value, n, since}` is measured by `GET /challenges/{id}` for the open drawer only, never by the list). Each title has an icon. The footer holds the buttons and a **"?"** (named "What do these buttons do?"): a click or the keyboard opens a small popover above the row, Esc and a click outside close it. It lists only the buttons this card shows, one line each: what happens, what it costs, whether it can be undone. The texts are `BUTTON_HELP` in `web/src/features/challenger/lib.ts`, next to the button names (`BUTTONS`): a button without a text fails the type check and a test. "Look closer" is offered only on a card with a run in its evidence (the API answers 422 without one).

The meter opens `/r/<repo>/challenger/budget`, the third tab: two columns, no "This week" card (the meter in the header is it). Left: **By kind** (Kind, Count, Share, Spent; free work such as fact check runs and scorecards, too: `kinds` in `/challenges/budget`) and **Ledger** (time, what, card id, model, cost: `ledger`; `model` is the model paid work runs on, the setting, because the spend rows keep none). Right: **By challenge** (the id links to the card, the question, spent; the rest is "other (N)") and **Past weeks** as standing bars with a dashed cap line, red at the cap. Rulings (the second tab) is one column of at most 880 px as wide as its header: "3 cases then · 7 now" (`cases_now`, the newest count), and a pattern raised again is outlined with the notice "Raised again: the cases more than doubled, from 3 to 7 in 30 days. …" and **Keep the ruling**, **Look at the 7 cases**, **Revoke**. Banners: the cap is reached (`budget.blocked`), challenges were dropped for missing evidence (`/challenges/dropped`), and a failed look (shown when the newest saved look, `GET /challenges/last-look`, has the outcome `failed`; a later good look removes it). The page reads `GET /challenges`, `/challenges/budget`, `/challenges/dropped` and `/challenges/last-look`; while the toggle is off the API answers `404 feature_off` and the page offers to turn it on. The Challenger section of Global settings has the toggle (saved at once) and the cap, look maximum, model, effort and limits (saved with the form).

### Plain texts

Every card has three short texts (a fourth line, the Cost estimate, is separate: see "Cost estimate (#1289)") (#1281), in plain words for a reader who does not know mifal's code: **In short** (what was found and what is proposed), **What you get** (what is better after the change) and **The risk** (what can go wrong, and how sure this is). At most 2 short sentences each, about 200 characters; no paths, ids, step names or words such as "prompt", "fix round", "heads" or "baseline"; a note is named by its title, never its file name; the title of a brain card (B3, B4, B5, B8) is built from the note's title when it is shown, and the stored title stays (#1288). A card with few cases (under 5) says so: "This is based on only 2 cases, so it may be chance."

- **Rules** (cards of the brain, run, setup and owner rules, every built kind: B1, B3, B4, B5, B7, B8, B10, R1, R3 to R7, R10 to R12, S1, S2, S8, S9, O1 to O7): code writes the texts per kind from the measured numbers (`server/src/mifal/challenger_texts.py`, no model call). They are made when the card is read from the kind, `measure_json`, the evidence and the numbers in the stored claim, so a card made earlier has them too and a refreshed claim refreshes them. The title of a note comes from the brain index; without one the id is made readable.
- **Looks:** the look answers three fields, `summary`, `gain` and `risk` (`agent-challenger.md` says how to write them), stored in `challenges.plain_json`. A missing or too long (over 240 characters) field never drops the card: the card shows the look's `claim` (In short) or `ugly` line (The risk) in its place, cut to the first sentence, and the second if both fit in about 220 characters (a single longer sentence is cut at a word with "…"; `shorten` in `challenger_texts.py`). **What you get** is only ever the look's own text: without one the line is not shown, because `trade` is a cost. `trade` is shown in the drawer as **What it costs** (#1288). A card of an older look (no fields) is the same.
- **API:** `Challenge.plain` = `{summary, gain, risk}`; `gain` is empty for a look card without its own text, the others are always filled, on the list and on `GET /challenges/{id}` (the contract is `docs/api/1281-challenge-plain-texts/`). `mifal challenger show` prints them (`in short`, `what you get` when there is one, `the risk`, and `what it costs` from `trade`) and `--json` carries `plain`. The precise `claim` and the facts stay below, under "Evidence".

### Cost estimate (#1289)

A fourth short text under **The risk** in the drawer of every open card (`new`, `testing`, `your_call`) with a proposal: **Cost estimate**. It says what the main button costs for a **typical** piece of work, not for this one (the "?" says so). It is not the cost chip (what the problem costs today) and not **What it costs** (the downside in words); the labels keep them apart and the three are never added. Code computes it, with no model call (`server/src/mifal/challenger_cost.py`).

| Proposal | The line |
|---|---|
| Ticket | "About $3, usually $2 to $5. Based on 569 finished tickets in this repo." |
| Own action that uses a model later (`queue_rewrite`) | "About $0.20, when the librarian rewrites it." |
| Own action without a model (`retire_note`, `filler_on`, `filler_off`) | "Free." |
| Setting change | "Free to change. It may change what later runs cost." |
| A card about you (`target` owner), or no proposal | no line |

- **A ticket:** for each ticket of this repo with a succeeded run in the last 30 days, the sum of the cost of **all** its runs (counted once); the median and the middle half (25% to 75%). Under 10 such tickets: "Not enough finished tickets here to estimate." Rounded: whole dollars from $2, else to 10 cents.
- **A rewrite:** the librarian books its cost under `brain-<repo>` as a whole and nothing records one rewrite, so there is no median to take: the line is "Not enough finished tickets here to estimate." until that is recorded (a declared stub of #1289). A number is never invented.
- **Computed once per request:** the board with 40 cards reads the run index once (`Estimates`).
- **Kept for later:** the click on the main button (`accept` or `ticket`) stores the estimate (median, low, high, number of tickets, date) in `challenges.estimate_json`, in the same transaction as the move to `applied`. It is never changed afterwards. A card that was not estimated (free, a card about you, not enough tickets) stores nothing. When the linked ticket is closed (a run's PR merged or was closed, and no run of it is still going; `challenger_followthrough.store_real_costs`, checked in every follow-through pass), the cost of all its runs is stored in `challenges.real_cost_usd`; the first value stays. A ticket closed with no PR is not seen as closed and records no real cost; its card keeps showing only the estimate. The "?" of the main button says the estimate is for a typical ticket, not this one. An applied or closed card shows "Estimated about $3 ($2 to $5), it cost $4.10." (only the estimate while the ticket is open, and no line for a card without an estimate).
- **API:** `Challenge.cost_estimate` = `{text, stored{median, low, high, n, at}, real_usd, summary}` on the list, `GET /challenges/{id}`, accept and ticket; `mifal challenger show` prints `cost estimate:` and `--json` carries the object. The Budget page line is described under "Budget". The contract is `docs/api/1289-challenge-cost-estimate/`.

## Run page and Triage (#1200)

Both are web only and read what the server already stores; neither calls a model. Behind `mifal-1204-challenger`: off, nothing renders and no request is sent.

**Challenger's view** (run page, a card at the right of the run's head, 420 px; full width under the steps on a phone; finished runs only). The head says "Scorecard · no model · $0.00". Then the verdict pill (Clean pass, Passed with rework with its rework share, Failed with its class); a box with **Class**, **First cause** and **Seen before** for a failed run, or **Rework started** for a pass with rework; eight tiles in two columns (plan rounds, questions and who settled them, code rounds, failed checks, review rounds, serious findings by outcome, who helped, rework share); the cost by role as one colored bar with a legend and the total. "Seen before" counts **other failed runs of the last 30 days with the same reason** and links the newest 6 (`seen_before` = `{count, days, runs[{ticket, seq, finished_at}]}` on `GET /scorecards/{ticket}/{seq}`; any ticket, this run itself excluded, not only the earlier runs of its ticket; a run that did not fail or has no `error_reason` has none). A run with no scorecard (404) reads "Not scored: this run has no scorecard." with **Make scorecard · free** (`POST /scorecards/{ticket}/{seq}`, no model). A field the scorecard marks `unknown` reads "unknown". After a look at this run the panel adds "The Challenger looked · 19 Dec · $0.62" with the card itself. The links (Open the board, Recap, the cap) and the weekly meter are not in the panel, on Triage neither. On Triage, a bug's guess reads "Agent's guess: #1176 · title" with its PR and merge date (`candidates[].merged_at`), **Confirm #1176** and **Change…**; Knowledge shows "See ch-0146" at a flipped note; the Daily seat's picture is the sign.

**Bugs found after merge** (Triage). Tickets labelled `bug` are listed above the normal list, each with the guess of `GET /challenges/regressions/{n}` and three answers: **Confirm** (`/confirm`), **Change** (an inline picker of the candidates, or another ticket number, `/change`) and **Not a regression** (`/not-regression`). The answer shows as "Confirmed #N", "Changed to #N" or "Not a regression" with who and when. When the weekly cap refused the guess the `error: ... next: ...` line shows and there is no Confirm.

## Run and setup rules

Code only, no model (`server/src/mifal/runtime/challenger_runs.py`). A rule that hits opens a case through `open_challenge` (a note, a joined card, or a new card by the card rule). Each card gets its cost today, a title that is a question, and an "ugly" line written by the rule (S2: "Not confirmed may also mean the Coder argued its way out."). Everything is behind `mifal-1204-challenger`: Off, nothing runs.

**When.** After each scorecard is built, for that run's ticket (R1, R3, R4, R5, R6, R10, R12). A weekly pass over the last 30 days, at most once per ISO week (setting key `challenger_runs_last_week`, such as `2026-W52`), also runs once at start after the scorecard backfill (R7, R11, S1, S2, S8, S9). One case per (kind, subject, run): a rebuilt scorecard or a repeated pass adds no second case. Weekly cases use the run ref `week:<ISO week>`.

| Rule | Case when | Subject |
|---|---|---|
| R1 | the run passed and `rework.share` is at least `R1_REWORK_SHARE`, or its cost is at least `R1_COST_MULT` times the median cost of passed runs in the window (needs `R1_MIN_PASSED` of them) | the rework origin, or `none` |
| R3 | a review round whose serious findings all ended `not_confirmed` | the reviewer |
| R4 | a serious finding ended `raised_again` | the reviewer |
| R5 | the run passed with a serious finding `open_at_delivery` | the reviewer |
| R6 | the run failed: the case names the error reason, the first failed step, and whether an earlier run failed with the same text (numbers and ids ignored) | the error reason |
| R7 | the same `limit:*` reason ended `LIMIT_MIN_HITS` runs or more in the window | the limit |
| R10 | the run is the ticket's `R10_MIN_RUNS`th or later (not for `explore` runs: their ticket id is not a ticket number) | `multi_run` |
| R11 | a check ran `R11_MIN_RUNS` times and never failed, or failed `R11_MIN_NOISE_FAILS` times for a flake or the environment; the card's cost today is the number of runs in 30 days (the case costs $0) | the check |
| R12 | the run was cancelled; the case says who (`kind:actor` from `cancelled_by`, else `unknown`) | who cancelled |
| S1 | a reviewer was in `S1_MIN_RUNS` runs and never blocked (no blocking finding, no request-changes verdict) | the reviewer |
| S2 | a reviewer raised `S2_MIN_SERIOUS` serious findings and `S2_NOT_CONFIRMED_SHARE` of them or more ended not confirmed; the case says how many only it raised (no other reviewer named the same file in that run), the not-confirmed share and the cost per kept finding (fixed or ticketed) | the reviewer |
| S8 | the same data as R7, about the setting | the limit |
| S9 | a manager suggestion kind (rows with role `manager` only, not the Challenger's) with `S9_MIN_ACTIONS` scored actions and `S9_FAILED_SHARE` of them or more failed; the card's cost today is the number of scored actions in 30 days (the case costs $0) | the kind |

R rules target `run`; S rules target `setup`. R3, R4 and R5 propose different things (see the table above): R4 reads the finding rows and names both rounds; R5 reads them to count blocking and should-fix (`runtime/challenger_tickets.py`).

**Thresholds** (constants at the top of `challenger_runs.py`, all of them):

| Constant | Value |
|---|---|
| `WINDOW_DAYS` | 30 |
| `R1_REWORK_SHARE` | 0.40 |
| `R1_COST_MULT` | 2.0 |
| `R1_MIN_PASSED` | 5 |
| `R10_MIN_RUNS` | 3 |
| `LIMIT_MIN_HITS` (R7, S8) | 3 |
| `R11_MIN_RUNS` | 20 |
| `R11_MIN_NOISE_FAILS` | 3 |
| `S1_MIN_RUNS` | 20 |
| `S2_MIN_SERIOUS` | 10 |
| `S2_NOT_CONFIRMED_SHARE` | 0.25 |
| `S9_MIN_ACTIONS` | 10 |
| `S9_FAILED_SHARE` | 0.5 |

The five numbers of the dashboard (clean pass rate, rework share, cost per merged ticket, brain weight, runs that needed help) are described in [dashboard.md](dashboard.md) "Challenger numbers".

## Checked again (#1447)

A card made by a rule stays open only while its cases are true. Code only: no model call and no cost (`runtime/challenger_recheck.py`, behind the toggle). The **same rule functions** that opened the cases are run again, and each case gets a verdict: *true*, *gone* (with a reason) or *unknown*. Missing data is always unknown, and unknown counts as true, so missing data never closes a card.

| Kinds | How a case is checked |
|---|---|
| R1, R3, R4, R5, R6, R10, R12 | the scorecard of the run is built fresh from its files (not stored, so a check never starts another check), then the per-run rules run as of the case's time; the same kind and subject must come out (R1: the kind) |
| R7, R11, S1, S2, S8, S9 | the window rules run as of the case's time; the kind and subject must come out |
| B3, B4, B8 | the brain impact is read again over the last 30 days and the age of the oldest case; the run must come out. A B3 note with fewer than `B3_MIN` fix rounds is *gone* ("the note was there for only N tries, too few to say") |
| B1 | the restated and environment rules run as of the case's time |
| B5, B7, B10 | measured now |

*Unknown*: no readable `run.json`; for R4 and R5 a reviewer step that succeeded has no readable verdict file; for R3 no finding rows of the run; no scorecard in the window; no brain index or repo name; fewer than 5 steps for B5 and B10; a case that names no run (B3, B4, B8, B1). *Gone* and not unknown: a readable brain index that no longer has the note.

**What a verdict does** (`challenges.settle_cases`, under the store's lock). A gone case leaves `challenge_cases`; a `case_dropped` event keeps it whole (run, cost, time, evidence) with the reason. A case that a look added does not hold up the rule's claim. When the cases that are left still meet the card rule, the card stays: its evidence loses what only the dropped cases carried, and the ticket text is written again. When they do not, the card closes as `not_proven` with one plain sentence ("9 of its 11 cases are no longer true: no serious finding was open when the work was delivered. The 2 that are left are too few for a card."); its true cases are loose again and may count for a new card. A card that still holds is not written at all.

**Which cards.** Cards in `new`, `testing` or `your_call` made by a rule. Never a card the owner accepted or dismissed, a card sent back after an accept, a card of a look, a card about the owner, or a card a second look rewrote.

**What starts a check.**

- A stored scorecard is replaced by a *different* one (the findings changed): the per-run cases of that run, on cards and loose, are checked. A loose case that is gone is deleted, so a wrong old note cannot help make a card.
- **Accept** (page, CLI, daily) checks the card first. When the claim no longer holds nothing is created (no ticket, no action, no effect), the card closes itself and the answer is 409 with the reason `claim_gone` and `error: challenge N no longer holds: <why>. next: nothing was created; see mifal challenger show N`; the daily says it as a "Could not apply" line. When only some cases were dropped, accept goes on with the corrected claim and ticket text. A technical failure of the check is logged and does not stop the owner.
- `POST /api/repos/{repo}/challenges/{id}/check` does the same check and returns the fresh card; a card that is not checked comes back unchanged. The page calls it before it creates the GitHub issue of "Create ticket" and files the fresh text.
- **The clean-up** runs once at the start, after the findings recount (#1445), and once more after any later recount (setting `challenger_recheck`: `{done, findings_version}`; a card that could not be checked leaves it open, the next start tries again). It checks every open card of a rule, `new` first, then `testing`, then `your_call` (so a stale card never moves up into the Inbox on its way out), and the loose cases of the last 30 days. It never opens a card. A second run changes nothing.

A card that closes itself sends no message.

## Owner patterns (O1 to O7)

Built by `runtime/challenger_owner.py` (rules, code only) and `runtime/challenger_cards.py` (rulings, cap, queue). The side job that builds scorecards also runs `challenger_cards.sweep`; with the toggle `mifal-1204-challenger` off, `sweep` returns at once and writes nothing.

A rule raises a pattern only with at least 3 cases in the last 30 days. One card lists the cases with links, the text is counts and averages, and the title is a question. A pattern's key is stable (`O6:autonomy=1`), so rulings are per key.

| Rule | A case is |
|---|---|
| O1 | a run with a Planner question the owner skipped, that then had a second plan or a serious finding that was not a false alarm |
| O2 | a ticket with no acceptance criteria (a heading `Acceptance criteria` / `Done when`, or 2 checkboxes) that took more than one review round; the text compares with the average of tickets that had criteria |
| O3 | a note retired within 30 days of its approval (its first commit on the vault's main branch) |
| O4 | an owner retry, resume or send-back that failed the same way (reason and step) as the run before; a run with no `started_by` is skipped |
| O5 | a suggestion the owner agreed to that failed, or a dismissed one whose problem came back later |
| O6 | per autonomy level and per triage priority: a ticket given that value that had rework or no clean pass |
| O7 | per limit: a run that hit it. "A setting that never mattered" is not built: there is no case to count for something that did not happen |

**Rulings** (the `rulings` table, written when an owner card is dismissed): a pattern with a ruling is not raised again unless its cases are at least double those at the ruling. The Rulings page (not the drawer) shows "raised again" when the card's evidence count is at least twice the ruling's `case_count` (the list API carries no case count of its own, so the web infers it); next to the badge, **Keep the ruling** dismisses the new card with the reason of the ruling (the dismiss route). The newest ruling of a key wins; a revoked ruling (`revoked_at` set) stops counting.

**No flood.** An owner card is a row of `challenges` with `target = owner`, so the Inbox, accept and dismiss (which writes the ruling) work on it. At most `challenger.owner_cards_open_max` owner cards are unanswered (`new`, `testing`, `your_call`); `applied` and `closed` are answered and free a slot. A new pattern waits in line, as a case with no card (`run_ref = queued`), and the oldest one becomes a card when a slot frees. A pattern with an open card refreshes it (its cases are replaced). A pattern whose last card was answered without a dismissal (accepted or applied) within 30 days is not raised again unless its cases grew. A queued pattern that stops being a pattern leaves the line.
