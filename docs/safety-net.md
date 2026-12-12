# Safety net

A safety net is a suite of black-box end-to-end tests (Playwright Test, TypeScript) that lives in the repo under
`e2e/net/` and pins what the repo does today. This page covers the core of #689: config, survey, harness and surface
model. The gauge rounds, mutation, dead-code and suspected-bug lists and the dev-workflow check come with #690 to #693.

## Start

A net starts from the **Build safety net** dialog (`/r/<repo>/net`, also in the command palette), with scope `repo`,
`paths` or `area`. The label `safety-net` and a move to a safety-net board column are meant to reach the same entry point
(`NetService.start`); they are not wired yet. One net runs per repo: a second start answers `409 net_running` with the
running issue.

Starting opens an umbrella issue (label `safety-net`) and runs the survey. The record of a net is
`.mifal/net/<issue>.json` (`surveying`, `ready`, `failed`, `approved`).

## Survey

`net_survey.run_survey` reads the sources and returns: the project summary, languages with their coverage adapters,
the surface inventory by kind (HTTP route, CLI command, web page and action, TUI key, file or DB table written, outside
call), the outside services with a fake strategy, the harness plan, targets and a budget proposed from the surface size
(`0.5 USD` a surface, within 10 to 200).

- **Adapters:** Python (coverage.py) and TS/JS (istanbul) give code reach and mutation score. Other languages show both
  as not available; surface coverage works for any repo.
- **Surface ids** are `kind:normalised-name`. A scenario tags the surfaces it covers with `@surface:<id>`.
- **Outside services** use the repo's own fake mode (`--fake`) if it has one, else a record/replay proxy at the HTTP
  boundary, a hand-written fake only where an SDK cannot be proxied.
- **Harness:** one per repo, in `<folder>/harness/` with a `harness.json` manifest. The first net builds it (a child
  ticket labelled `safety-net-harness`), every later net reuses it.

## Approve

The survey screen has editable defaults (surface 100 %, reach 90 %, mutation 80 %, plateau after 2 rounds under 1 %
gain, budget). Approving writes them to the `net:` block of `.mifal/config.yaml` (other keys are kept) and opens the
harness ticket when the repo has none. A second approval answers `409 already_approved`.

## Config

```yaml
net:
  folder: e2e/net          # where the suite lives
  targets: {surface: 100, reach: 90, mutation: 80}
  plateau_rounds: 2
  plateau_gain: 1          # percent
  budget_usd: 50
  cap: 3                   # slots of its own, on top of the repo's
  harness_command: npx playwright test
  allowed_differences: []
```

Unknown keys are ignored; a bad value is an error naming the key.
