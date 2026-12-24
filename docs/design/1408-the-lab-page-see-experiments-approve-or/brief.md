# The Lab page: see experiments, approve or stop one with its cost, and read the verdict

<!-- has-ui: true -->

## Goals
- Let the owner see all Lab experiments in the web app, on phone and desktop
- Let the owner approve or stop an experiment, with the cost shown and confirmed
- Let the owner read the verdict and the result of an ended experiment
- Let the owner create a draft of a new experiment that spends nothing
- Show an experiment that waits for approval, or has ended, on the Attention page

## Users
- The owner of mifal, on a phone or a desktop

## Screens
- **Experiment list**: All experiments with question, state, verdict, cost against budget and date. One waiting for the owner comes first. One plain line above: how many Trials were counted and how many false results to expect by chance.
  - loading
  - empty
  - error
  - many items
  - toggle off (address explains how to turn the Lab on)
- **Experiment before approval**: Everything needed to say yes or no: question, what is known, both hypotheses, the one change as A against B, number of tickets, when it looks at the result, smallest difference worth having, estimate in dollars and hours with its source, the most it may spend. Approve (confirmed with the amount) and Not now.
  - draft
  - waiting for approval
  - loading
  - error
  - confirm approval
- **Experiment running**: Progress only: tickets done, left out and still to come, money spent, and the reason it waits in plain words. Stop asks for a reason. No result in between and the plans stay closed.
  - running
  - waiting (usage limit, ticket, hours, another experiment, budget)
  - paused
  - stop confirmation with reason
  - error
- **Experiment result**: Verdict and reason in one sentence, counts, mean difference with its range, cost and time per side, tickets left out, the sentence about the limit of the measure. One row per ticket opens both plans side by side (stacked on a phone). Owner's decision and Repeat on other tickets.
  - counted
  - decided
  - stopped
  - verdict: clear
  - verdict: leaning
  - verdict: no difference
  - verdict: worse
  - verdict: not proven
  - self-check
  - error
- **New experiment form**: Short form for the self-check (two equal sides) and the Planner with two settings. Makes a draft and spends nothing.
  - empty
  - validation error
  - saving
  - error
- **Attention page entry**: Shows an experiment that waits for approval or has ended, and opens the right Lab page.
  - waiting for approval
  - ended

## Data shown
- Question, what is known already, both hypotheses, the change A against B
- Number of tickets, when the result is looked at, smallest difference worth having
- Estimate in dollars and hours, where it comes from, maximum spend
- State, verdict, cost against budget, date
- Progress: tickets done, left out, still to come, money spent, reason for waiting
- Counts (better, worse, equal), mean difference with range, cost and time per side, tickets left out, limit-of-measure sentence
- Per-ticket plans of both sides (only after the experiment ends)
- Number of Trials counted and false results expected by chance

## Constraints
- Use the API of docs/lab.md and docs/api/1385-lab-experiments/openapi.yaml (plus 1386 and 1388)
- Verdicts, estimates and counts come from the server, never computed by the page
- With the toggle mifal-1384-lab off: no menu entry, no Lab request, and the address says how to turn the Lab on
- While an experiment runs, no result and no plan on the page or in its requests
- Plain words first; glossary terms explained where they appear
- Every state has its own view: loading, empty, error, draft, waiting, running, paused, counted, decided, stopped
- Each gate reason (usage limit, ticket, hours, another experiment, budget) has its own plain sentence, with a test
- Each verdict and the self-check have their own view, with a test
- Phone and desktop, light and dark; page is in web/e2e/phone-routes.json and passes the phone audit
- Approving locks the plan and spends money, so it is confirmed with the amount
- Stop asks for a reason
- The owner picks a design option in the Design Studio before the page is built
- docs/lab.md describes the page
- Production-polished UI, not a POC

## Out of scope
- Explore, its box and its reports
- A Trial of the Coder, or more than two sides in one experiment
- Starting or approving an experiment without the owner

## Open questions
- Which design option does the owner pick in the Design Studio?
- Where does the Lab sit in the menu, and what is its address?
- How does the owner record the decision on a result, and which choices exist?
- What does Repeat on other tickets do exactly: open the form prefilled, or create a draft?
- What do the Attention page entries look like for waiting and ended experiments?

## Answers
- Which design option does the owner pick in the Design Studio? → Coder decides
- Where does the Lab sit in the menu, and what is its address? → Coder decides
- How does the owner record the decision on a result, and which choices exist? → Coder decides
- What does Repeat on other tickets do exactly: open the form prefilled, or create a draft? → Coder decides
- What do the Attention page entries look like for waiting and ended experiments? → Coder decides

## Decided
- Decided: left as is (screen approved): In the empty state on wide screens, the whole empty message and its primary button are squeezed into the narrow list column. The large pane beside it shows the verdict guide, which says to choose an experiment in a list that has none. The page's focal point is in the wrong place.
- Decided: left as is (screen approved): At 360 px the two A/B cards inside the approval sheet are so narrow that labels and values break mid-phrase ('As it is / now', 'The / change', 'Medium / effort'). This is the key comparison on the screen where money is approved.
- Decided: left as is (screen approved): On a phone, the paired actions in the confirm and stop sheets wrap into two stacked buttons of different widths, which looks ragged on the two most consequential steps.
- Decided: left as is (screen approved): The verdict range chart is too faint. The range bar is primary mixed at 45% with the background, about 2:1 or less in both themes, and is darkest on dark. The 'too small to matter' band uses --muted, about 1.1:1, so it almost disappears. Both are needed to read the chart.
- Decided: left as is (screen approved): The range chart has a fixed ±18 point scale and clamps values silently. A wider range would look as if it ended at the edge.
- Decided: left as is (screen approved): While the draft is saving, the number and money inputs are disabled but look exactly like editable fields. Only the buttons are dimmed. The CSS has no disabled style for input, textarea or select.
- Decided: left as is (screen approved): In the form on a phone, the 'Change' button takes its own grid column beside each finished step, so the answer summary wraps into a narrow strip.
- Decided: left as is (screen approved): After a draft is saved, browser or swipe Back returns to the wizard's history entries. The kept text was dropped, so each entry (steps 4, 3, 2, 1) shows the same blank 'New experiment' step 1. The owner has to press Back about four times with nothing visibly changing, and may think the draft was lost and write it again. For an edited draft, each entry shows the prefilled step 1 instead. Found in the code (save() and openForm()), not run.

## Carry into implementation
- After 'Start over', the 'Form cleared. Undo' notice stays while the owner types new answers on step 1, because typing does not reset `cleared`. Tapping Undo then replaces the new text with the old form, with no way to get the new text back. Found in the code (the input handler and "undo-clear" in app.js), not run. — fix: In the #wizard input handler, set `cleared = null` and remove #form-cleared on the first edit of the fresh form. Do it without a full re-render, so focus stays in the field. — note: Build it right in the app: no new demo version needed.
- The new 'Paused, the budget is not enough' box (reason=budget) says 'Stop it, or make a new version with a larger budget', but the page has no 'new version' action; the only button is 'Stop experiment'. The owner has to guess that stopping first leads to 'Repeat on other tickets', which has a different name and picks other tickets, or else retype the whole plan in 'New experiment'. Found in the code (data.js PAUSES.budget, app.js runningDoc), not visible in a shot. — fix: Add a button in the pause box, 'New version with a larger budget', that opens the form prefilled from this experiment at 'Size and limit'. It saves a draft, spends nothing and leaves this experiment paused. If that is not wanted, rewrite the text to name the real path, for example 'Stop it, then use Repeat on other tickets on its result page and set a larger budget.' — note: Build it right in the app: no new demo version needed.
