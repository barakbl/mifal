# The Challenger: an agent that doubts finished work and shows what should change

Design of #1197.

- Demo: option `a`, version `v1` (`demo/index.html`; open it in a browser).
- UI review: Every screen in this demo is on the approved, frozen list, so I reviewed none and raise no findings. The attached shots were only used to confirm that.
- UX review: Every screen in this demo is on the approved, frozen list, so I reviewed and raised nothing. I looked at the attached shots only (the first 24, mostly the Challenger page, Rulings, Budget, Run page, Dashboard, Daily, Inbox, Knowledge, Triage and Settings). I did not open the remaining shots.
- Screenshots: `screenshots/` (WebP; `index.json` lists them).
- Flow map: `flows.json` (4 transitions between the screens, each wired by one ticket).
- Spec: `spec.json` (86 requirements `R1`…, each owned by one ticket, except those about the split itself: Finish checks them).
- Brief: `brief.md`.

Tickets made from this design start with `<!-- mifal:design 1197-the-challenger-an-agent-that-doubts-fini -->`: the dev reviewers check the result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.
