# Autonomy dial (issue #622)

Every ticket has an **autonomy level** that sets how readily the Planner stops to ask the owner. It is about
*decisions* only (the decision list of the plan, see #621). The Prod verify autonomy (`docs/prod.md`) is a separate
setting.

| Level | Name | The Planner… |
|---|---|---|
| **3** (default) | Decide for me | never stops to ask. It decides everything, records it in the decision list, and the run goes on. |
| **2** | Ask when it matters | asks only about `product` decisions the ticket leaves open and decisions that are `high` risk or not reversible; it decides the rest. |
| **1** | Ask me everything | puts **every** decision on the list to the owner before the Coder starts. |

## Where the level lives

- **Board default:** per board in the repo DB (setting `autonomy_default:<workflow>`), default 3.
  `GET/PUT /api/repos/{repo}/workflows/{workflow}/autonomy` with `{"level": 1|2|3}`.
- **Per ticket:** `IssueRow.autonomy` (nullable, added with `ensure_columns`); null = the board default.
  `GET/PUT /api/repos/{repo}/issues/{n}/autonomy` (`{"level": 2}`; `null` clears it). The `autonomy` field of
  `POST /issues` and `POST /issues/batch` (a task may override the batch's) sets it at creation, and so does
  `POST /triage/{n}` (`autonomy`).
- A change affects the **next** Planner step; a running one is not touched. The level is read per Planner step
  (`autonomy.effective`: the ticket's, else the board's, else 3).
- Machine-made tickets (flaky test, main is red, environment, board manager, smoke) use the board default. Tickets
  created by Design Studio's Finish get **3**: the design already made the product decisions.
- The triage suggestion (`triage.suggest`, Haiku) also returns a suggested level with a one-line reason (a vague or
  product-heavy ticket → 2). It is stored only when Haiku is sure, and applied only when the owner accepts the
  suggestion (the bulk "apply" of `docs/triage.md`).

## What the Planner is told, and what the runtime enforces

The Planner's brief carries the level and its rule (`autonomy_plan.RULES`). `normalize_planner` enforces it, so a
Planner that ignores the rule is corrected:

- **Level 3:** `next=ask` becomes `code` with a note. Each question becomes a recorded decision with the Planner's
  recommended option as the choice (the other options are the alternatives).
- **Level 2:** a plan whose decisions include a `product` one, a `high` risk one or an irreversible one, and that has
  no questions, is turned into questions for exactly those decisions.
- **Level 1:** the same for every decision.
- Decisions the owner already answered in this run (the question ids of earlier `questions` reviews) are not asked
  again on the re-plan.

## The merge hold at level 3

Planning and coding never stop at level 3. When the plan has a `high` risk decision, the **merge** waits: the merge
manager does not merge (and the merge stage does not start) until the owner approves the run's decisions. The card's
merge outcome says *"Waiting for your approval of 2 high-risk decisions"*, and the PR lists them under `## Decisions`
as *needs your approval before merge*. CI and the rest of the merge stage behave as today (`docs/merge-stage.md`).

- `GET /runs/{ticket}/{seq}/decisions-hold` → `{pending, approved, ids}`.
- `POST /runs/{ticket}/{seq}/approve-decisions` approves all at once (setting `decisions_approved:<issue>:<run>`) and
  wakes the merge manager.
- `POST /runs/{ticket}/{seq}/decisions/{id}/change` with `{"choice": "..."}` changes one decision instead: it sends
  the task back as a `feedback` run whose note carries the new choice. That run has a new sequence number, so its
  decisions need their own approval.

At levels 2 and 1 there is no hold: the owner has already been asked.

## A ticket's open questions (issue #1128)

A `## Open questions` section in a ticket (the Design Studio and, later, an idea's Move to Triage write it) lists points
the writer has not decided. They are the owner's at every level, including 3: a question without an answer goes to a
questions review before the Coder starts. Under `## Answers`, `- <question> → <answer>` is fixed,
`→ Coder decides` (or `→ Coder decides: <constraint>`) hands the point to the Planner, who decides it within the
constraint and records it.

- The Planner's brief lists them in a section of their own. A question the Planner leaves out is added by the runtime
  with the ticket's text and no options; a free-text answer is always allowed, and an empty answer skips the question.
- Only the Planner's own questions become decisions at level 3. The ticket's are never trimmed by the question cap.
- A question answered once in a run is not asked again on the re-plan.
- If the workflow has no ask step, the run goes on: the question is recorded as decided by the Planner with the note
  "this workflow cannot ask", and the run's events say so.
- The manager never answers one of these questions (it answers `409` while automatic).

### How each decision was made

Every decision of the plan records it (`Decision` in `schemas/decisions.py`; all fields optional, so an old run file loads
and shows no label):

| `settled_by` | Meaning | Label on the run page |
|---|---|---|
| `owner` | you answered it; your answer is the choice for a ticket question | "You answered" + "in the ticket", "in mifal" or "on GitHub as @login" (`settled_where`, `settled_by_login`) |
| `coder_decides` | you handed it over; the Planner's choice and reason stay, plus your `constraint` | "The Coder decided (you handed it over)" + the constraint |
| `skipped` | you were asked and left it empty; the Planner's choice stays | "Skipped: the Planner chose" |
| `planner` | decided without asking you (level 3, below the bar at level 2, or a workflow that cannot ask) | "The Planner decided" |

`source` is `ticket` (an open question of the ticket, with its text in `question`; the label adds "from the ticket") or
`plan` (the Planner found it). `settled_at` is the time. The record is written on every plan (`ticket_questions.settle`),
so it is in `decisions.json`, `planner.json` and the run API. The Coder's brief and the retro use the same words.

## Questions with options

The Planner's `questions` are structured: `{id, question, options: [{id, label, description}], recommended}`, 2 to 4
options, and free text is always allowed too. Old plain-string questions still load (they become a question with no
options and render as free text). The answer goes back as before (the `questions` review kind and
`mifal:needs-input`): `answers` is one string per question, an option label, an option id or free text.
`StepReview.questions` keeps the question text; `StepReview.question_items` has the structured form.

### The shape of a question (issue #1474)

Every question has the same parts in the same order, in simple words (file names, field names and ids only when the
question is about them, never in the context):

| Part (field) | Says | Limit |
|---|---|---|
| Where we are (`where_we_are`) | what the ticket is about, for somebody who forgot it | 120 characters |
| What (`what`) | what happens today and what has to be decided | 200 |
| Why it matters (`why_matters`) | what changes for the owner, or what goes wrong with a bad choice | 120 |
| The question (`question`) | ends with a question mark | 120 |
| Each answer (2 to 4) | `label`, then `you_get` and `catch` | 60, 90, 90 |
| Can it be changed later? (`reversible`, `change_note`) | "Easy to change later" or "Hard to change later, because ..." | 100 |
| The pick (`recommended`, `recommended_why`) | last and apart: "mifal would pick: ..., because ..." | 140 |

`you_get` and `catch` are neutral: they never say which answer is best. Every answer has a catch, also the recommended
one. The parts are optional fields, so a question written before has them empty and is shown as it was (a label with its
one-line `description`). Where it comes from:

- **The Planner's `questions`** carry the parts. **A decision that becomes a question** (levels 1 and 2) is written by the
  Planner in the decision's `ask`, with the same shape; `ask` is read from the Planner's answer and is never stored in
  `planner.json` or `decisions.json`. The question's `reversible` is the decision's. The title of a decision is never shown
  as a question: a decision without a usable `ask` is asked as `Which choice should the plan make for "TITLE"?`, with the
  choice and the alternatives as answers (shown like an old question).
- **A ticket's open question** (`## Open questions`) uses the Planner's wording when it ends with a question mark, else
  the ticket's text. The ticket's own words stay in `about`, which is only used to match the owner's reply.
- When a question cannot say why it matters to the owner, the Planner decides it alone and lists it in the plan.
- **The check** (`server/src/mifal/question_shape.py`, in code, not in the JSON schema) runs on the questions left after
  `normalize_planner`: a missing part, an answer without `you_get` or `catch`, a label or a part over its limit, fewer than
  2 answers, no recommendation, a question without a question mark. The Planner gets **one** repair: its own session is
  resumed once with the questions only (`prompt-questions.md` in the step folder, no tools, 5 minutes), so it cannot change
  the plan, the decisions or the contracts. After a bad second answer, an agent error or an answer that is not
  usable, the first questions are shown as they are: a waiting ticket is better than a failed one. No second model rewrites
  the questions.
- **Where it is shown, always in this order:** the run page (the answer form and the step view), the Inbox (read-only: the
  first question in full, the others behind "Show N more questions"; answering stays on the run page), `mifal issue status` and
  `mifal issue watch` (text; `--json` has every field in `question_items`), Telegram, and the comment on GitHub.
  Telegram keeps the message at 3,000 characters: over that it drops, in this order, Where we are, Why it matters, the
  change line and What, never an answer; then whole questions ("N more questions: open the run in mifal") and "Accept all
  recommended" is left out, because nobody should accept what was not shown. A shaped question has no star on its
  answers: the pick is the last line.

## Answer first (issue #1473)

With the repo setting `answer_first` on (Repo settings, **Answer first**; off by default, off = recommended first and marked),
a question has no trace of mifal's pick until the owner has made a first pick. The options come in one random order, stored
in the round and the same on every device. A small mark above the questions says so in words: "Your pick first. mifal's
pick comes after." Where it is stored: `StepReview.picks` (`run.json` and `review.json`), per question the order shown,
mifal's pick, the assistant's pick, the owner's first and final pick, "not sure" and why, what the owner had seen before each
pick (`nothing`, `mifal_pick`, or `not_known`), and the times. Code: `blind_pick.py` (one pure module; every surface asks it).

- **"I'm not sure, show me"** shows the recommendation before the answer. It is stored as "not sure", never as agreed or
  different. One optional tap says what made it hard: I don't understand the question / I understand it, but can't choose /
  It doesn't matter to me. It can be skipped and never holds up the answer.
- **After the last first pick, before anything is sent:** all voices the same = the answers go at once and "mifal picked the
  same" is a note. Somebody differs = one screen: the owner's pick (with "You get"), mifal's pick with its **one** try to
  convince, the assistant's, and equal buttons (Keep mine / Switch; three when the picks are three). No warning colour, no
  "are you sure?". The run gets the final picks. A question without a recommendation has no second screen; own words count
  as their own group and are always "different".
- **mifal's try** is the Planner's `recommended_why` plus the stored catch of the owner's answer, word for word, written with
  the question. No model is started. The Planner marks each fact of the reason in `recommended_facts` `{claim, part, quote}`;
  a fact that is not in the part it names is a problem of the question's shape: one repair, then `recommended_why` is
  left out (the pick stays).
- **The assistant** is a third voice. `mifal issue pick N -a ... --why ...` locks its pick before the owner's answer
  (`--catch OPTION=text` locks the catch of each other answer). A locked pick cannot be changed or deleted; a pick after the
  owner's first pick is stored as `late`, shown, and counted nowhere; `--no-pick` says it gives none. The command's answer is
  the only place that prints mifal's pick before the owner's. A new fact found after the owner answered goes to
  `mifal issue pick N --ask-again "<fact>"`: the question is asked again with the fact in it; the earlier round is kept,
  marked "not counted, a fact was missing". The second screen's "This wasn't in the question" takes a round out of the
  numbers too.
- **After `--ask-again`** the owner's new first pick is stored as seen `mifal_pick` when the owner had already seen mifal's pick
  (a first pick or "not sure" in the old round): it is left out of the agreement numbers. The assistant may lock once more
  for that question only (its other locks stay); `seen_assistant` says `mifal_pick` when it locks after mifal's pick was shown
  (after `--not-sure`): such a pick is shown, but left out of "who differed".
- **What the page and the run files show while the pick is hidden.** The Planner step's own text (`output.md`, its prompt, logs,
  blobs and trace) is served as "[hidden until you have made your pick]", its options come in the round's order, and the
  manager's card on the waiting question has no recommended option, no answer text and no reason (the stored decision is not
  touched). A question of the ticket (#1128) can be left empty: it is stored as skipped and counted nowhere.
- **Honest-client rule.** The API has no login. A read that does not send `X-Mifal-Client: page` (only the web page does) does
  not get the owner's first picks, or mifal's pick, while the assistant has neither locked nor said `--no-pick`. Any local
  process can send the header or read `run.json`, so a lock stops a pick from being bent by *this* answer; it does not make it
  independent: the Planner reads the owner's earlier decisions in the brain and an assistant may know the owner. When mifal and
  the assistant agree, both may be the same kind of model, so it is not proof.
- **Everywhere:** run page, Inbox ("Look at mifal's picks" while the first picks wait), CLI, Telegram (a second message with
  Keep mine / Switch) and the GitHub comment (no pick in it; a reply is final and stored as `not_known`, left out of the numbers).
  `POST .../review/answer` and `mifal issue answer ... --final` in a script stay one step and are stored as "not measured".
  A round that is `sent` while the run still waits (the answer never reached the run) can be sent again: `final` (or the same `first`) posts it once more, a new final pick replaces the stored one, and a first pick never changes. A second send after the run took the answer finds the run no longer waiting (409), so the run starts exactly once (#1570).
- Closing the page between the screens keeps the first picks as a draft; the run waits. Nothing is sent by a timer.
- The Dashboard counts all of this: docs/dashboard.md, "Questions".

## UI (issue #623)

All of it works at 360 px: the controls are 44 px tall and stack, nothing scrolls sideways. Code: `web/src/features/autonomy/`.

- **Triage and New ticket:** a 3-way control ("Decide for me (3)", "Ask when it matters (2)", "Ask me everything (1)"),
  preselected with Haiku's level and its reason, else the board's default (then nothing is sent, the ticket stays on
  the default). The bulk bar of the Triage list has "Autonomy for all" (Suggested, 3, 2, 1): it goes to
  `POST /triage/apply` as `autonomy` and, for "Triage selected", into the wizard as the draft level.
- **Board:** "Default autonomy" next to the Prod verify setting (`PUT /workflows/{id}/autonomy`).
- **Ticket and run page:** the level as a chip (`PUT /issues/{n}/autonomy`, "Use the board default" clears it). A change
  applies from the next planning step.
- **Questions view:** each option is a full-width button with its description (a question with the new shape shows the
  label, then "You get:" and "The catch:" on their own lines and has no "Recommended" badge: its change line and its pick come
  after the answers and "Other", and the manager's card, "Accept all recommended" and the skip hint come after the questions;
  on a phone the "Back to Triage" hint and the GitHub link move to the end of the scroll area), the recommended one marked, "Other"
  opens a text field. "Accept all recommended" answers every question at once (when one has no recommendation it fills
  the others and waits). Telegram: one button per option for a single question, plus "Accept all recommended" when
  every question has a recommendation.
- **Decisions hold (run page):** while the merge is held, a "Waiting for your approval" card lists the high-risk
  decisions with **Approve** and **Change** (the alternatives or "Other", then a feedback run). The board card shows
  "Waiting for your approval" (`merge_state` `needs_review` with the `autonomy.hold_detail` text).

See also `docs/triage.md`, `docs/merge-stage.md`, `docs/workflows.md`.
