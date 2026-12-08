# Triage screen for incoming tickets with Haiku board suggestion

<!-- has-ui: true -->

## Goals
- Let users triage new GitHub issues quickly by assigning a board and setting priority and labels
- Reduce manual work with an automatic Haiku board suggestion shown with its reason, confidence and 2 runner-up boards
- Keep triage safe: manual fallback when Haiku fails, and undo for recent triage actions

## Users
- Users who manage connected repos and boards and triage incoming GitHub issues

## Screens
- **Triage list**: Show untriaged tickets with filters (repo, age) and bulk actions, and open a ticket to triage it
  - empty: all triaged message plus recently triaged tickets with undo
  - loading
  - error
  - many items: filters and bulk actions
  - ticket with no suggestion (Haiku unavailable, slow or unsure)
- **Ticket detail / triage**: Show the ticket and the Haiku suggestion (board, reason, confidence, 2 runner-up boards). Assign a board and set priority and labels.
  - suggestion present
  - no suggestion: manual board pick
  - saving
  - error
- **Recently triaged**: List recently triaged tickets with undo, shown in the empty state
  - empty (first use)
  - populated
  - undo in progress or failed

## Data shown
- Ticket: title, repo, issue link, age
- Haiku suggestion: board, reason, confidence, 2 runner-up boards
- Assigned board, priority, labels
- Recently triaged tickets and their undo availability
- Count of untriaged tickets

## Constraints
- Source of tickets is new GitHub issues on connected repos only
- Suggestion is computed automatically on arrival and stored with the ticket
- No suggestion is shown when Haiku is unavailable, slow or unsure; the user picks manually
- Reachable from both a nav entry and the board view
- Notification when new tickets arrive
- Mobile has full parity: the list and the detail are separate screens
- Production-polished on mobile and desktop

## Out of scope
- Tickets created inside mifal or imported from other sources
- Auto-assigning a board without user confirmation
- Retraining or tuning the suggestion model

## Open questions
- Exact priority scale and label source (GitHub labels or mifal's own)?
- Should triage write back to the GitHub issue (labels, comments)?
- How long does undo stay available for recently triaged tickets?
- What counts as 'unsure': a confidence threshold, and what value?
- Notification channel: in-app only, or also push or email?
- Which permissions are needed to triage tickets?

## Decided
- Decided: Many-items, empty, no-suggestion (list and detail) and Recently-triaged empty states were not reached from the demo link in any viewport or theme, so filters, bulk actions and the manual-pick fallback — dismissed: Demo scaffolding, not part of the design
- Decided: Fixed bottom action bar (.wiz-actions) covers the 2 runner-up boards: only the 'Only boards above 10% are listed' note and a sliver of a card are visible, so runner-ups cannot be seen without scrollin — dismissed: Carry into the dev tickets: fix in implementation
- Decided: In the error shot the app top bar (mifal / Boards / Triage) appears in the middle of the ticket header, overlapping the title region, and the wizard bar sits above it. Sticky topbar and the wizard hea — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The States switcher is pinned top-right over the Triage tab/count badge and the bell, covering interactive controls (text 'States' collides with the badge). (Ticket detail / triage · suggestion presen — dismissed: Demo scaffolding, not part of the design
- Decided: Floating States button sits on top of the first recently-triaged row ('26 min left') and hides content; in the loading shot it covers the list rows. (Triage list · empty: all triaged message plus rece — dismissed: Demo scaffolding, not part of the design
- Decided: Step tile for Board is truncated to 'Checkout &...' with no way to read the full board name in the step list. (Ticket detail / triage · suggestion present · 360) — dismissed: Carry into the dev tickets: fix in implementation
- Decided: Undo button spans only half the row width with 'N min left' floating far right and expired rows have no equivalent control, so the row layout jumps between rows and the time-left text is easy to miss. — dismissed: Carry into the dev tickets: fix in implementation
- Decided: Stale list shown under the error banner is greyed out, but row checkbox/status columns appear empty (blank left gutter) and the suggestion chips are missing, so it looks broken rather than deliberatel — dismissed: Carry into the dev tickets: fix in implementation
- Decided: Skeleton does not match the loaded row (loaded rows have a suggestion chip and checkbox), causing layout shift when data arrives. (Triage list · loading · 360) — dismissed: Carry into the dev tickets: fix in implementation
- Decided: Error alert has a double red outline (focus ring plus border) that looks heavy, and the text-only 'Will save' summary under the bar is partly hidden by the fixed bar. (Ticket detail / triage · error · — dismissed: Carry into the dev tickets: fix in implementation
- Decided: Five required states were not reached from their demo links (list empty, many items, no suggestion; detail no-suggestion; recent empty), so they could not be verified. The state names on the page (dat — dismissed: Demo scaffolding, not part of the design
- Decided: The demo 'States' switcher button floats over the header and covers the Triage count badge and bell area. It also sits on top of list rows in the loading shot, hiding content. (Ticket detail / triage — dismissed: Demo scaffolding, not part of the design
- Decided: On mobile the fixed action bar (Skip / Customise / Accept & save) covers the lower half of the board step, including the runner-up boards and the 'Or another board' select. The user sees only the top — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The main button on the board step says 'Accept & save', but on the labels step it says 'Save & next'. 'Customise' has the tooltip 'Set priority and labels first', which describes the wrong action. The — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The stepper pills truncate board names ('Checkout &…') and show only a short value. On narrow screens the pills have no accessible name beyond the title attribute, and the step values are clipped. (Ti — dismissed: Carry into the dev tickets: fix in implementation
- Decided: A bulk 'Apply' action moves tickets at normal priority with no labels, and the only record is a 6-second toast that says 'Undo each from Recently triaged'. There is no one-click undo for the whole bat — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The error state shows a 'last loaded' list of only 4 rows with no checkboxes, filters or links, so it looks interactive but does nothing. The retry countdown says 'retries by itself in N s' but nothin — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The 'No suggestion · Haiku unavailable' chip is long and sits in each row beside the title. On 360 px it will either truncate or wrap, and 'unsure' is not explained by a visible threshold anywhere. Th — dismissed: Carry into the dev tickets: fix in implementation
- Decided: The keyboard-shortcut hint is hidden on mobile and is a collapsed details element on desktop, so shortcuts like S (skip) and U (undo) are hard to find. Pressing 1–9 also picks the Nth radio or checkbo — dismissed: Carry into the dev tickets: fix in implementation
- Decided: After the first-use empty state on Recently triaged, the 'Recent' nav item has no count or marker. The 10-minute undo window is mentioned, but the 'N min left' label is not live. It stays stale until — dismissed: Carry into the dev tickets: fix in implementation
