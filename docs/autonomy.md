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

## UI (issue #623)

All of it works at 360 px: the controls are 44 px tall and stack, nothing scrolls sideways. Code: `web/src/features/autonomy/`.

- **Triage and New ticket:** a 3-way control ("Decide for me (3)", "Ask when it matters (2)", "Ask me everything (1)"),
  preselected with Haiku's level and its reason, else the board's default (then nothing is sent, the ticket stays on
  the default). The bulk bar of the Triage list has "Autonomy for all" (Suggested, 3, 2, 1): it goes to
  `POST /triage/apply` as `autonomy` and, for "Triage selected", into the wizard as the draft level.
- **Board:** "Default autonomy" next to the Prod verify setting (`PUT /workflows/{id}/autonomy`).
- **Ticket and run page:** the level as a chip (`PUT /issues/{n}/autonomy`, "Use the board default" clears it). A change
  applies from the next planning step.
- **Questions view:** each option is a full-width button with its description, the recommended one marked, "Other"
  opens a text field. "Accept all recommended" answers every question at once (when one has no recommendation it fills
  the others and waits). Telegram: one button per option for a single question, plus "Accept all recommended" when
  every question has a recommendation.
- **Decisions hold (run page):** while the merge is held, a "Waiting for your approval" card lists the high-risk
  decisions with **Approve** and **Change** (the alternatives or "Other", then a feedback run). The board card shows
  "Waiting for your approval" (`merge_state` `needs_review` with the `autonomy.hold_detail` text).

See also `docs/triage.md`, `docs/merge-stage.md`, `docs/workflows.md`.
