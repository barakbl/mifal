# Ideas: a place where ideas grow from one line into ready-to-work briefs

<!-- has-ui: true -->

## Goals
- Let the user drop an idea in seconds, often one line, from anywhere
- Let ideas grow into a ready-to-work brief through grill, review and chat, which the user starts
- Move a ready idea to Triage as one or several GitHub tickets
- Let the user find ideas again with instant search and Ask
- Let mifal suggest what to build next: **Surprise me** proposes three new features grounded in the repo, each one click from an idea or from a run
- Deliver demos with realistic fake data, then split into build tickets (an umbrella) at Finish

## Users
- The mifal owner or developer, working on one repo at a time, on desktop (refining) and on a phone (capture and reading)

## Screens
- **Ideas page**: Per-repo list of ideas next to Knowledge and Follow-ups. It has a one-line capture box at the top, search, filters and an Ask box.
  - empty (first idea)
  - a few ideas
  - 200 ideas
  - filtered or grouped by maturity, status and tag
  - search results
  - no matches
  - Ask answering
  - Ask with links
  - phone
- **Quick capture**: The one-line box on the page, and a quick add in mifal's header on any page.
  - page box
  - header quick add from another page
  - saved with suggested tags
  - error
- **Idea detail**: Notes, brief, files, sketch, links, tags, maturity, status and total cost for one idea.
  - Spark (one line)
  - Shaping (notes, brief, files, sketch, links)
  - Ready suggested
  - In work → #123
  - split into several tickets
  - Closed
  - deleted with undo
  - captured elsewhere (Telegram, a run, Claude or Surprise me) showing its source
  - phone
- **The brief**: Living AI summary covering problem, who it is for, shape of a solution, scope, open questions and risks. It has version history and compare, and the user can edit it.
  - first version
  - updated after a grill
  - version history and compare
  - edited by you
- **Grill me**: Run the existing feature grill on the idea. Its answers update the brief.
  - picking depth (quick, normal, deep)
  - a question
  - done, brief updated
  - failed
- **Review**: A critic judges value, risks and rough effort. It flags overlap with code, tickets, brain notes and other ideas, and says what is missing. Its findings can update the brief.
  - running
  - findings (overlap with ticket #… or idea …)
  - findings applied to the brief
  - failed
- **Chat**: One chat per idea that knows the brief, the files and the repo. It can propose brief edits.
  - empty with example prompts
  - answering
  - proposed brief edit to accept or reject
  - failed
- **Files and sketch**: Attach images and files, and draw on the Excalidraw whiteboard.
  - upload
  - image preview
  - whiteboard open
  - AI drawing on the whiteboard
  - upload too large
- **Surprise me**: A button on the Ideas page. mifal proposes three new features for the repo, one small polish, one medium feature and one bold bet, each on a card with the problem it solves, its evidence, its risk and the good, the bad and the ugly. Each card has two buttons: **Idea** and **Idea + run**.
  - the button, with an optional focus box ("something for onboarding") and the expected cost
  - thinking (proposing, then the critic)
  - three cards: small, medium, bold
  - a card's evidence opened (the notes, tickets, runs and files it rests on)
  - Idea: the card kept as a Spark idea
  - Idea + run: the idea saved, its ticket on the suggested board and the run started (In work → #123, running)
  - Idea + run queued (the board is at its run limit)
  - Not this: the card saved as a Closed idea, with an optional reason
  - 3 more
  - nothing new to suggest
  - failed
  - phone
- **Move to Triage**: Make GitHub issues from the brief, with images attached and a link back to the idea. The brief's open questions come along, each answered, left open or handed to the Coder.
  - issue preview
  - open questions: Answer, Ask me when it runs, or Coder decides
  - one ticket
  - several tickets
  - created
  - GitHub failed

## Data shown
- Idea title or first line, notes, brief and brief versions
- Maturity, status and tags
- Source of capture
- Files, images, sketch and links (URLs, tickets, brain notes, other ideas)
- Linked ticket number and state for In work ideas
- Cost per grill, review, chat answer and Ask, and a total per idea
- Review findings and overlaps
- Ask answers with links to ideas
- Surprise me cards: title, size (small, medium, bold), the problem and who has it, evidence links, the shape of a solution in 2 or 3 lines, risk (low, medium, high, the Planner's scale) with a reason, the good, the bad and the ugly (2 or 3 lines each), the board it would go to, and the cost of the round

## Constraints
- Storage is in mifal only: the per-repo database, and files in a folder on this machine. Nothing goes to GitHub until Move to Triage.
- Ideas are per repo
- Notes are kept as written and the user can add more at any time
- The AI suggests Ready and the user confirms it
- Grill, Review, Chat and Ask are always started by the user. None runs on its own.
- Delete is permanent, with a short undo. Closed ideas are kept, searchable and can be reopened.
- Chat can only propose brief edits. The user accepts or rejects them.
- The tag set is free text, with a starter set (ui, feature, architecture, app, infra, bug, research) and AI-suggested tags on save
- Search is instant free-text over notes, briefs and tags. Semantic search is not used.
- Capture channels: page box, header quick add, Telegram (text, voice, photo), Save as idea on a follow-up, reviewer finding or chat answer, and a Claude skill. The skill needs an API and the CLI `mifal idea add`.
- Every AI action shows its cost. There is no cap.
- Surprise me runs only when the user clicks it. One call proposes the three features; a separate critic call writes each card's risk and the good, the bad and the ugly, so no card grades its own idea.
- Surprise me grounds every card in the repo (code, docs, brain notes, open tickets, follow-ups, ideas, failed runs, recent merges) and shows that evidence on the card. It skips what is already open and what the user turned down before: Not this saves the card as a Closed idea with its reason, so it stays searchable and is not proposed again.
- A Surprise me card the user keeps becomes an idea: the card is its first brief, and its source is Surprise me. **Idea** keeps it as a Spark. **Idea + run** saves it, makes its GitHub ticket (drafted from the card, with acceptance criteria a run can meet), puts the ticket on the card's board and starts the run at once: it skips Triage, because the card already names the board and rates the risk. The idea shows In work → #123.
- The Idea + run button shows the board and its expected cost before the click ("Idea + run · Development · ~$4", the board's median run cost from its recent runs). The merge still follows the board's autonomy, so a PR the board holds for review still waits for the user. An idea that should become a ticket without running goes through its own Move to Triage.
- Move to Triage carries the idea's open questions into the issue. The dialog gives each one three choices: **Answer** (written under `## Answers`, and the Coder treats it as decided), **Ask me when it runs** (the default: it stays under `## Open questions`) or **Coder decides** (with an optional constraint, the Design Studio's wording). The issue's text never settles an open question: no acceptance criterion picks a side. The run asks the open ones whatever the board's autonomy, and saves how each was answered (#1128). Idea + run follows the same rule.
- Surprise me has a CLI for agents: `mifal idea suggest --json`, then `mifal idea take <card>` (Idea) or `mifal idea take <card> --run` (Idea + run).
- Current mifal look. Capture and reading must work well on a phone. Refining is desktop-first.
- Reuse the feature grill, the Excalidraw whiteboard, Triage, the Follow-ups page patterns, brain search, the Telegram bot and the mifal-brain plugin
- Build ticket order at Finish: data model, API, CLI, page, capture and search; idea detail; Grill, Review and Chat; whiteboard; Move to Triage; Surprise me; Telegram and Save as idea; Claude skill
- Nothing here is final design or final tech

## Out of scope
- Combining ideas
- Semantic (embedding) search
- Ideas shared across repos
- Editing ideas from GitHub

## Open questions
- What decides Ready, and how strong is the suggestion?
- Should Review warn when an idea duplicates an existing ticket or idea, and offer to link them?
- How does an In work idea show the ticket's progress (column, PR, merged)?
- When a ticket made from an idea is closed as wontfix, does the idea reopen?

## Answers
- What decides Ready, and how strong is the suggestion? → Coder decides
- Should Review warn when an idea duplicates an existing ticket or idea, and offer to link them? → Coder decides
- How does an In work idea show the ticket's progress (column, PR, merged)? → Coder decides
- When a ticket made from an idea is closed as wontfix, does the idea reopen? → Coder decides

## Decided
- Decided: In search results at 360 px the Spark tab is active and its column is empty ('Spark 0', 'Drop a note here'), while the 3 matches sit in Shaping and In work. The person sees an empty board and a dashed placeholder, and has to find the right tab. The active column falls back to the first group even when it has no items. — rejected: approved as is
- Decided: The Filters button uses the same magnifier icon as the search field next to it, so it looks like a second search button. Tag filters are hidden behind it, and the phone shows no hint that they are there until the person opens it. — rejected: approved as is
- Decided: When an idea is In work, Move to Triage is not rendered, so the archive and delete icon buttons are the only two items left in the action row. At 360 px they spread to opposite edges with a wide gap and no label. This looks broken, and the destructive Delete button is a lone icon at the far right. — rejected: approved as is
- Decided: The jump bar (Grill me / Review / Chat) uses btn-sm, which looks about 36 px tall in the 360 shots. That is under the 44 px touch target, while the new action row above it was raised to 44 px. The two rows look inconsistent. — rejected: approved as is
