# Triage screen for incoming tickets with Haiku board suggestion

Design of #499.

- Demo: option `b`, version `v4` (`demo/index.html`; open it in a browser).
- UI review: Visual language is consistent (tokens, chips, alerts, skeletons, dark theme works, mobile list/detail split with sticky action bar). But several required states are not reachable from the demo link, and the 360 ticket detail has layout defects: the app top bar renders mid-page in the error shot, the States switcher overlaps header controls, and the runner-ups are covered by the fixed action bar.
- UX review: The wizard flow is well thought out: it has a clear Haiku pick with reason, confidence and runner-ups, plus safe undo, keyboard shortcuts and good error and saving copy. But five states (list empty, many items, no suggestion; detail no-suggestion; recent empty) were not reached from their links, so they could not be verified. The 360 px chrome also has overlap and fold issues. I reviewed only the 
- Screenshots: `screenshots/` (`index.json` lists them).
- Brief: `brief.md`.

Tickets made from this design start with `<!-- mifal:design 499-triage-screen-for-incoming-tickets-with -->`: the dev reviewers check the result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.
