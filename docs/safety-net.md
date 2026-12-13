# Safety net

A safety net is a suite of black-box end-to-end tests (Playwright Test, TypeScript) that lives in the repo under
`e2e/net/` and pins what the repo does today. This page covers the core of #689: config, survey, harness and surface
model. The gauge rounds, mutation, dead-code and suspected-bug lists and the dev-workflow check come with the later tickets of the design umbrella #684 (the gauges page, the gauge loop, and the dev-workflow check); the exact ticket numbers are not fixed here.

## Start

A net starts from the **Build safety net** dialog (`/r/<repo>/net`, also in the command palette), with scope `repo`,
`paths` or `area`. The label `safety-net` and a move to the Safety net board column reach the same entry point
(`NetService.start`, see "Intake"). One net runs per repo: a second start answers `409 net_running` with the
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

## Endpoints, screens and what is not built yet

- `POST /net`, `GET /net`, `GET /net/{issue}`, `POST /net/{issue}/survey/retry` (from `failed`, else 409 `not_failed`), `POST /net/{issue}/approve`, `POST /net/{issue}/close`.
- Screens: `/r/<repo>/net` (list and the Build dialog), `/r/<repo>/net/<issue>` (the survey, and once the net runs its program page), `/r/<repo>/net/<issue>/surface` (the surface map), `/r/<repo>/net/<issue>/findings` (findings), `/r/<repo>/net/gauges` (a landmark page only: it says the gauges appear after the first round; the gauges themselves are on the program page and the board card).
- A net runs until it is **closed**: only a `failed` or `closed` net lets a new one start. A `surveying` record with no live survey in this server (it stopped) is read as `failed` and can be retried.
- The survey is a heuristic scan of the sources (no agent yet); surface counts are approximate.

## Following a net (#691)

Where a person follows a running net (`web/src/features/net/`):

- **The program page**, `/r/<repo>/net/<issue>` once the net runs (`NetProgram.tsx`, `NetRounds.tsx`): the stop state, the
  three gauges (surface, reach, mutation) against their targets, the rounds with the change since the last one, the
  child tickets, and the final report (`FinalReport.tsx`) when the net is done.
- **The surface map**, `/r/<repo>/net/<issue>/surface` (`SurfaceMapPage.tsx`), fed by `GET /net/{issue}/surface`
  (`net_surface_map.py`): every surface with its kind and status. Opening one shows its detail in a sheet
  (`SurfaceDetailSheet.tsx`).
- **The gauges** (`Gauge.tsx`): a full gauge on the program page and a mini gauge on the board card, each with its
  target and the change since the last round. A gauge that cannot be measured is shown as unavailable.
- **The board card** (`NetCardBody.tsx`): on the net's umbrella card on the board: the state, the three mini gauges, the
  round and the tickets, and a link to the program page.

## Gauge loop (#690)

After approval, `NetLoop.tick(issue)` (`net_loop.py`) drives the net. It has no timer: the route
`POST /net/{issue}/loop/tick` (and, later, the engine wiring) calls it, and a tick is idempotent.

- **State** is `<repo>/.mifal/net/<issue>.loop.json` (`NetLoopState`): rounds with the three gauges and their change
  since the last round, child tickets (kind `harness`/`scenario`/`gap`, status, PR, cost), spent USD, suspected bugs, dead
  code, surviving mutants and the stop status. `NetView` is unchanged.
- **Round**: when no scenario/gap child is in flight, the loop measures *surface* (covered / all, a weak item does not
  count), *reach* (the language adapter reads `coverage json` or istanbul `coverage-final.json`; lines of dead code are
  left out) and *mutation* (a seeded sample of 50 small mutations on reached lines: flip a condition, drop a call, change
  a constant; the score is killed / judged; survivors mark the surfaces of the scenarios that reach them `weak`). A
  language without an adapter shows the gauge as `null` (not available) and the stop rule skips it.
- **Judging mutants** (`net_mutant_run.py`, #702): `HubLoopEnv.run_mutants` runs `net.harness_command` once on a throwaway
  copy of the repo (the baseline; if it fails no mutant is judged), then on one copy per mutant. A non-zero exit or a timeout
  means *killed*, exit 0 means *survived*, a launch error leaves it unjudged. The working tree is never written. `reached_by`
  is not filled yet, so survivors do not mark surfaces `weak`; the score and the survivor list do work.
- **Stop rule**: targets met (every available gauge) > budget spent > plateau (the last `plateau_rounds` rounds each gained
  under `plateau_gain` points; the first round is the baseline and does not count) > running. A round that files nothing with
  nothing in flight also ends as `plateau`. `stop.state` is one of `building_harness`, `running`, `paused`, `targets_met`,
  `plateau`, `budget`. A blank gauge carries its reason in `unavailable` (e.g. reach: "the reach tool could not run"). The loop then files nothing more and keeps a final list of what is uncovered.
- **Children**: missing surfaces are grouped by area into scenario tickets (label `safety-net-scenario`); weak surfaces
  and rejected dead code become gap tickets (`safety-net-gap`). At most `net.cap` are in flight: the net has its own cap.
- **Pausing**: while this repo waits for a run slot (queued tickets) or the Claude usage limit is active, a tick files
  nothing and closes no round (`stop.state` is `paused`, `paused_reason` says why); the next free tick resumes.
- **Merge guard (R43)**: a PR of a scenario/gap ticket is auto-merge-eligible only when every changed file is under the net
  folder, the scenario passed 3 times against the base, the black-box lint is clean (no import of app code) and exactly one
  reviewer approved. The gate reads the PR live at merge time: approvals count only on the PR's current head, the passes
  file `<n>.passes` (`{"passes": n, "sha": "<head>"}`) counts only for that head, the lint reads the files as they are at the
  head (`git show`), and any read failure refuses. A child is recognised by the loop record, not by its labels. Otherwise it never auto-merges and the board's review rule applies. Other PRs are untouched
  (`net_gate.merge_gate`, called from `merge_manager._decide`).
- **Findings (R46, R47)**: agents write `<folder>/findings.json`:
  `{"suspected_bugs": [{"id", "scenario", "observed", "why"}], "dead_code": [{"id", "file", "lines": [n], "reason"}]}`.
  Dead code is out of the reach denominator at once (`waiting`); `confirm` keeps it out, `reject` counts it again and files
  a gap ticket. `POST .../loop/bugs/{id}/ticket` opens a ticket for a suspected bug (once).
- Endpoints: `GET /net/{issue}/loop`, `POST /net/{issue}/loop/tick`, `POST /net/{issue}/loop/dead-code/{id}/{confirm|reject}`,
  `POST /net/{issue}/loop/bugs/{id}/ticket`.
- Reach (#701): `HubLoopEnv.run_reach` runs the `reach.<language>` recipe of `<folder>/harness/harness.json`:
  `{"reach": {"python": {"command": "coverage run -m pytest e2e/net && coverage json -o {report}", "report": "reach.json"}}}`.
  The command runs in the repo root (`{report}` is the report path, which must stay inside the repo); the JSON report is
  read by the reach adapter. No recipe, a failing or timed-out command or a bad report leaves the gauge blank with the reason in `unavailable`.
- Not yet: running the mutation tool in a real repo (`HubLoopEnv.run_mutants` reports "not
  available" until wired), writing `<n>.passes` (the 3-pass count, bound to the PR head), and calling `tick` from the
  engine/board.

## Intake, the stage and the harness child (#697)

- **Label.** Each sync pass starts a whole-repo net on every open issue labelled `safety-net` that has no record in
  `.mifal/net/<n>.json`. The issue becomes the umbrella (`StartNetRequest.issue`): no second umbrella is opened. The same
  call twice returns the existing net, and while a net runs another label waits (`409 net_running` is logged, not an error).
- **Board.** The built-in workflow type `net` ("Safety net", template `net/stage`) has one node of type `net`: Start, Safety
  net, Done (`deliver: false`, no PR). Moving a card to Ready on that board starts the net first; a refused start
  (`net_running`) refuses the move. A net started any other way (the dialog, the label) is queued on the board by the next
  sync, if a workflow of this type is active. The umbrella run parks at the Safety net node (a User review of kind `net`, in the
  Review column); its card links to `/r/<repo>/net/<issue>`. Closing the net ends the parked run on the next sync and
  closes the umbrella issue, so the card leaves the Review column.
- **Harness child.** The child ticket gets the label `safety-net-harness` and the claim of the workflow with id `lean`
  (template `dev/lean`: Coder, Lint, Typecheck, Run tests, one Code review; no Planner, no specialist reviews), so it
  skips planning. If `lean` is not installed and active, the label alone is set and the repo's default workflow runs it.
- **Findings screen**: `/r/:repo/net/:issue/findings` (linked from the net nav on the survey page) lists the suspected bugs
  with a File ticket button and the dead code with Confirm / Reject; a rejection reopens the item as a gap. It shows
  "Nothing to review" when there are no findings.

## Check step and net first (#693)

Two steps of the dev workflow (`standard.yaml`) use the net. Both skip themselves (the step is marked skipped, with the
reason) in a repo that has no approved net, so adding them changes nothing there. A one-time migration
(`profile.migrate_net_nodes`, marker `.mifal/.migrations/net-nodes`) adds them to existing dev workflows as a new version;
drafts and old versions stay, and hand-made graphs are left alone. The final report's "Add the Safety net check to the dev
workflow" action does the same for a workflow that lacks them (`profile.add_net_nodes_to_workflows`, no marker, no ticket);
a second click changes nothing.

- **Safety net check** (`check_kind: net`, `runtime/net_node.py`, pure logic in `net_check.py`) sits after Contract tests and
  before the reviewers. It runs the scenarios the change can reach through the net's `harness_command`: the recorded reach of
  each scenario (`<folder>/reach.json`, `{scenario: {"files": [...], "surfaces": [...]}}`), else the scenarios that tag a
  surface found in the changed files, else the whole suite (it never silently runs nothing). It goes back to the Coder (`fail`,
  label `mifal:fixing`, 3 retries) when
  - an affected scenario broke ("A scenario broke: ..."),
  - the change adds a surface that no scenario tags ("A new surface has no scenario: ..."; the surface is in the changed files
    now and was not at the base), or
  - a scenario was changed or deleted without a note ("A scenario changed without a behavior-change note: ...").
- **Behavior change note.** The Coder may change a scenario only with `<folder>/behavior-changes/<issue>.md`, one bullet per
  scenario: `- <scenario file>: <why>`. The step passes ("behavior change noted"), the PR gets a **Net changes** section (scenarios
  run, each changed scenario with its reason), and the reviewers' briefs list the notes; the Spec review marks one whose reason
  does not follow from the ticket as blocking. The Coder's brief carries these rules when the repo has scenarios.
- **Net first** (`check_kind: net_first`, `runtime/net_first_node.py`) sits between the Planner and the Coder. A refactor ticket
  (label `refactor`, or a title or risk note that starts with "refactor") needs an approved net that covers the plan's files and
  has `targets_met` before the Coder starts; the step then records `net_frozen` on the run (a "Net frozen" chip on the run page)
  and the Safety net check fails any change under the net folder, notes or not. When no such net is ready the step starts an area
  net (`scope: area`, or `paths` when the files share no folder) if none runs, and goes to the person (`fail` leads to Planner
  questions) with "Building the area net (#n)". They answer when the net is ready and the Planner plans again. A refactor plan that
  names no files stops the same way. Other tickets pass with a note.
- Not yet: recording `reach.json` (the reach gauge does not write it, so the check falls back to the surface tags), approving
  the area net automatically (a person approves its survey), and fake-mode agent rules for each state.

The two steps show on the run page: Net first as "Building the area net" or "Net ready · Coder started · net frozen", the check
as Passed (with the scenarios it ran), "A scenario broke · back to the Coder", "A new surface has no scenario · back to the
Coder" and a "Behavior change noted · for the reviewers" callout.
