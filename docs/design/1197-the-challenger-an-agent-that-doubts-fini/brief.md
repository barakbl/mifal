# The Challenger: an agent that doubts finished work and shows what should change

<!-- has-ui: true -->

## Goals
- Doubt work after a run ends: was it really good, or did it only end green
- Turn each doubt into a challenge: one question, evidence, a way to test it, a proposed change
- Make real system quality visible on the Challenger page, run page, dashboard, daily and Inbox
- Challenge four targets: brain notes, runs, agent setup, the owner's decisions
- Build a no-model scorecard for every finished run, with clean pass and rework share
- Build demos with realistic fake data from the real numbers, then split into build tickets at Finish

## Users
- The owner of the mifal repo, who accepts or dismisses challenges
- Anyone reading the dashboard or daily to judge system quality

## Screens
- **Challenger page (/r/<repo>/challenger)**: Board or ranked list of challenges per repo, with header budget meter and one line of numbers (open, waiting for you, proven this month), filters Brain/Runs/Setup/You
  - just turned on, nothing to doubt
  - a few challenges
  - 40 challenges
  - filtered by target
  - budget under cap / near cap / at cap with paid work stopped
  - phone
- **Challenge card**: Question title, target, evidence level, cost today, one-line proposal
  - New
  - Testing
  - Your call
  - Applied by owner
  - Done by Challenger with Undo
  - Closed: worked / did not work / dismissed / not proven
  - About the owner
- **Challenge detail**: Evidence with links, fact check, proposal as ticket draft or setting change with trade, the ugly line, Accept, Dismiss with required reason, Look closer, Undo, follow-through after apply
  - fact check holds / flipped / error / running
  - ticket draft read in full / created with progress
  - empty dismiss reason refused
  - undone
  - applied: expected effect, deadline, standing, end result
  - phone
- **Rulings**: List of dismissal reasons kept as rulings, with revoke
  - none yet
  - list
  - pattern raised again because cases doubled
- **Budget**: Weekly spend by kind and by challenge, ledger, past weeks
  - under cap
  - at cap
- **Run page: Challenger's view panel**: Scorecard summary for a finished run
  - clean pass
  - passed with rework
  - failed with class and first cause, seen N times before
  - after a look
  - run from before the feature
  - phone
- **Dashboard Challenger section**: Clean pass rate lead number as line over time with applied markers, plus rework share, cost per merged ticket, brain weight, runs needing help, Challenger's own numbers
  - not enough data
  - one repo
  - all repos
  - phone
- **Daily recap and stand-up seat**: One recap line first; later a last-speaking seat naming at most 3 answerable challenges
  - recap line
  - no line when nothing to say
  - stand-up seat
- **Inbox**: Your call item, owner card, notice of a retired note with Undo
  - your call
  - owner card
  - retired-note notice
- **Challenge this**: Button on run page, Knowledge note, Reviewers table row, model setting; small dialog creating a new card
  - button
  - dialog
  - new card made
- **Knowledge page additions**: Show fact check state on a note and notes retired by the Challenger with reason and Undo
  - holds
  - flipped
  - none
  - retired with Undo
- **Triage: bugs found after merge**: Agent's guess at the causing ticket; owner confirms, changes or marks not a regression
  - guess shown
  - confirmed
  - changed
  - not a regression
- **Settings: Challenger section**: On/off, weekly cap, model and effort, limits
  - on
  - off
- **Errors and edges**: Failure cases of the Challenger's work
  - look failed
  - cap reached during a look
  - fact check error or timeout
  - GitHub failed on ticket create
  - Undo no longer possible because note changed
  - challenges dropped for missing evidence

## Data shown
- Scorecard: plan rounds, questions and who settled them, code rounds, failed checks, review rounds and serious finding outcomes, who helped, cost by role, rework share, clean pass, where rework started
- Evidence level and fact check script, expected and last result
- Cost today per challenge, expected effect and deadline after apply
- Weekly budget spent against cap, ledger, past weeks
- Clean pass rate, rework share, cost per merged ticket, brain weight, runs needing help
- Challenger's own numbers: opened, proven, not proven, accepted, dismissed, done by itself, undone, hit rate, measured vs estimated gains, oldest waiting
- Real numbers from 22 Nov to 20 Dec 2026 (919 runs) for demo data

## Constraints
- Only acts after a run ends; never touches a run in flight
- May alone: retire a note whose claim is untrue, turn a note's filler on/off, queue a note rewrite, write and run fact checks; each reported with Undo
- Owner decides: code, .env, setup scripts, docs, tests, model changes, adding/removing a reviewer, limits, anything about the owner's decisions
- Never: change own budget or limits, write a brain note, edit another agent's prompt, answer a product question
- Never files a ticket; owner reads the draft in full and creates it with one click
- One weekly cap, $25 to start, a setting; at the cap paid work stops until next week, free work goes on; a look costs at most $1
- Setup changes show the trade; owner decides each time
- Owner patterns: at least 3 cases in 30 days, one card listing cases, accept or dismiss with a reason, reason kept as ruling, not raised again unless facts change a lot, at most 3 owner cards open
- Card titles are the doubt as a question, facts underneath, no verdict before the test
- Code checks evidence; challenges pointing at missing runs steps or notes are dropped and counted
- Every challenge carries its own 'ugly' line
- Page at /r/<repo>/challenger next to Manager and Ideas; dashboard covers all repos
- Current mifal look, production polish, light and dark, phone and desktop
- Evidence levels: data, fact check, with room left for replay
- Board not tied to GitHub issues; reuse Ideas board, Manager cards, Knowledge Impact, Follow-ups create ticket, dashboard shell, daily recap, attention list, triage
- New CLI/docs work follows CLAUDE.md agent-friendly CLI rules (doc decorators, --json, error form, regenerated agent docs)

## Out of scope
- Replays and experiments (rerun in throwaway copy, bench set, side-by-side view)
- Model and reviewer trade reports that need replays
- A chat with the Challenger
- Acting on a run in flight
- Filing tickets by itself
- Writing brain notes

## Open questions
- Board or ranked list by cost today as the main view, above all on a phone? Show both
- How does a card show its evidence level at a glance?
- How are measured and estimated gains kept apart so nobody adds them up?
- How does 'must answer' feel firm without nagging?
- What marks the Challenger across pages (icon, colour, name)?
- Should the Challenger's page also list the one-bad-run notes shown on run pages?

## Answers
- Board or ranked list by cost today as the main view, above all on a phone? Show both → Coder decides
- How does a card show its evidence level at a glance? → Coder decides
- How are measured and estimated gains kept apart so nobody adds them up? → Coder decides
- How does 'must answer' feel firm without nagging? → Coder decides
- What marks the Challenger across pages (icon, colour, name)? → Coder decides
- Should the Challenger's page also list the one-bad-run notes shown on run pages? → Coder decides
