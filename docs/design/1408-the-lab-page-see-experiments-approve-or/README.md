# The Lab page: see experiments, approve or stop one with its cost, and read the verdict

Design of #1408.

Picked option: Option C: Lab notebook. Direction: A master list beside a single reading document (list then page on phone) that tells each experiment as a timeline of Question, Plan, Approval, Run and Verdict, with the current step open, earlier steps folded, approval as an inline review-and-sign step restating the maximum spend, and new drafts written through a short step-by-step wizard.

- Demo: option `c`, version `v3` (`demo/index.html`; open it in a browser).
- UI review: The changed running and new-experiment screens are visually consistent with the rest of the demo, and I saw no layout or theming problems in the shots I opened. The one issue is in the code for the new 'Start over' Undo, which can silently discard newly typed text. The budget-paused state, the 'Form cleared' notice and the toast have no screenshot, so I judged them from the code only.
- UX review: The changed running and form screens are clear and consistent: the pause box says why the experiment waits, stopping is confirmed with a reason, and form errors and failed saves keep the input. One problem remains in the new budget pause, which tells the owner to make a new version but gives no way to do it. It was found in the code, because the screenshots show only the other paused state.
- Screenshots: `screenshots/` (WebP; `index.json` lists them).
- Flow map: `flows.json` (10 transitions between the screens, each wired by one ticket).
- Spec: `spec.json` (117 requirements `R1`…, each owned by one ticket, except those about the split itself: Finish checks them).
- Brief: `brief.md`.

Tickets made from this design start with `<!-- mifal:design 1408-the-lab-page-see-experiments-approve-or -->`: the dev reviewers check the result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.
