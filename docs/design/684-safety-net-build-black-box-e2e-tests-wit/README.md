# Safety net: build black-box e2e tests with coverage gauges

Design of #684.

- Demo: option `a`, version `v5` (`demo/index.html`; open it in a browser).
- Screenshots: `screenshots/` (`index.json` lists them).
- Flow map: `flows.json` (1 transitions between the screens, each wired by one ticket).
- Spec: `spec.json` (53 requirements `R1`…, each owned by one ticket).
- Brief: `brief.md`.

Tickets made from this design start with `<!-- mifal:design 684-safety-net-build-black-box-e2e-tests-wit -->`: the dev reviewers check the result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.
