# A simpler Design Studio: step bar, always-visible checklist, non-blocking Finish, optional grill and review, always-on chat

<!-- has-ui: true -->

## Goals
- Make designing a feature easy and quick, with little going back and forth
- Always show where you are and the one next action
- Always show what is still missing before Finish
- Never leave the person wondering whether another review round is needed
- Make the chat easy to find and use on every step

## Users
- A person designing a feature in the Design Studio (desktop first)
- The same person on a phone: follows progress, answers questions, uses the chat, approves screens and finishes

## Screens
- **Studio shell with stepper**: Step bar (Brief, Options, Build, Refine, Approve, Finish) with the one next action and free jumps back to done steps; hosts the Finish checklist and the chat dock.
  - step not started
  - step current
  - step done
  - step has something missing (with count)
  - jump back to a done step
  - phone layout
- **Start**: Describe the idea, choose full grill or skip questions, choose how many options (1 to 3).
  - empty
  - filled
- **Brief**: Edit and approve the brief; answer open questions inline or leave them to the designer.
  - draft
  - approved
  - edited after approval
  - question answered
  - question designer decides
  - question skipped
- **Options**: Propose, edit, build and pick design directions.
  - proposing directions
  - directions to edit
  - building with progress and cost
  - built (side by side on desktop, tabs on phone)
  - picked
  - build failed
- **Refine**: Demo with the inspector, the changes list and jobs; keep working while a job runs.
  - demo with inspector
  - changes list empty
  - changes list with items
  - applying
  - applied
  - applied but unverified
  - job running while you keep working
  - demo did not load
- **Chat dock**: One chat on every step, on the studio page and in the focus view. It knows the current step, screen, state and inspected element, and can turn an answer into a change.
  - empty with example prompts
  - answering
  - answer with suggested change
  - collapsed to a tab (desktop)
  - bottom sheet (phone)
- **Review**: Optional automatic review after each Apply, with a plain statement on whether another round is worth it.
  - auto review running
  - findings in the changes list
  - per-screen badge: reviewed, changed since last review, clean
  - another round not needed
  - review turned off
- **Approve screens**: Grid of all screenshots with Approve all (minus unticked ones).
  - grid with Approve all
  - screen reopened by a later version
  - state not reached
  - not needed
- **Finish checklist**: Always visible list of what is missing, each item linking to where it is fixed.
  - all done
  - some missing
- **Finish popup**: Opens on Finish when items are missing; each item is fixed inline; then split into tickets.
  - missing items with inline fixes
  - use the recommended choices
  - splitting into tickets (tickets, requirements with owners, docs PR)
  - done (links to PR, umbrella and tickets)
- **Budget**: Show cost against the run budget and allow raising it.
  - near the cap
  - paused at the cap with Raise budget
- **First-run tour**: Short skippable tour of the studio.
  - each tour step
  - skipped
- **Errors**: Plain error states with what to do next.
  - job failed
  - budget ran out
  - demo did not load

## Data shown
- Current step and the one next action
- Finish checklist: brief approved, questions, screens approved x/y, states with no screenshot, open changes
- Per-screen status and review badge
- Job phase, live steps, elapsed time and cost against the run budget
- Option directions (name and one sentence), build cost and progress
- Changes list items with source, status and self-check result
- Versions with compare and restore
- Requirements (R1 to R70) with owners, proposed tickets, docs PR and umbrella links

## Constraints
- Use the current mifal look (shell, components, colours, type: the design profile); only layout, flow and guidance change
- Desktop first; on a phone you can follow progress, answer questions, use the chat, approve screens and finish
- Stepper is not a strict wizard: free jumps back to done steps
- Finish is never greyed out; with missing items it opens a popup that fixes each item inline
- "Use the recommended choices and finish" approves all unapproved screens, as recommended
- Chat dock is a right-side panel on desktop, open by default and collapsible to a tab, the same on the studio page and the focus view; bottom sheet on a phone
- Finish never requires a review; review runs automatically after each Apply by default and can be switched off
- "Skip questions (designer decides)" turns every open question into "Designer decides"; they can be answered later inline up to Finish
- Every disabled control says why and what unlocks it; tooltips only for icon-only buttons, jargon and costs/status badges
- Empty-state guidance on every step
- Keep today's API where possible; a new endpoint is named in the ticket that adds it
- Demos use realistic fake data
- At Finish, split into build tickets under an umbrella, each shipping something usable in an order that works alone

## Out of scope
- How the designer agent builds demos, and the vendored demo kit
- The review agents' prompts and how findings are scored (only how review shows and when it runs is in scope)
- The dev workflow after Finish (Spec review, design acceptance)

## Open questions
- Does "recommended choices" also cover states with no screenshot (override with a reason) and approved changes still waiting to apply? Only screens are decided.
- What does Finish do if a job is running: wait, or cancel it?
- What are the steps of the first-run tour and how many?
- Is "Designer decides" a rename of today's "Coder decides", and does it keep the optional constraint?

## Answers
- What does Finish do if a job is running: wait, or cancel it? → only when finished job and approved by user we can finish. finish is not gray if we just have missing approval -> in that case it show what missing in the overlay and user can answer
- Does "recommended choices" also cover states with no screenshot (override with a reason) and approved changes still waiting to apply? Only screens are decided. → Coder decides
- What are the steps of the first-run tour and how many? → a button for demo tour. first run system higeliight it
- Is "Designer decides" a rename of today's "Coder decides", and does it keep the optional constraint? → Coder decides
