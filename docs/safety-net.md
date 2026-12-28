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

## Endpoints and screens

- `POST /net`, `GET /net`, `GET /net/{issue}`, `POST /net/{issue}/survey/retry` (from `failed`, else 409 `not_failed`), `POST /net/{issue}/approve`, `POST /net/{issue}/close`, `PUT /net/{issue}/settings` (the "Check new routes in" folders).
- Screens: `/r/<repo>/net` (list and the Build dialog), `/r/<repo>/net/<issue>` (the survey, and once the net runs its program page), `/r/<repo>/net/<issue>/surface` (the surface map), `/r/<repo>/net/<issue>/findings` (findings), `/r/<repo>/net/gauges` (the gauges page, see "The rounds run by themselves (#1480)"; the program page and the board card show the same gauges).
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

After approval, `NetLoop.tick(issue)` (`net_loop.py`) drives the net. The engine's `net` loop calls it (see "The rounds run
by themselves (#1480)"); `POST /net/{issue}/loop/tick` only asks the loop for a step now. A tick is idempotent.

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
- Endpoints: `GET /net/{issue}/loop`, `POST /net/{issue}/loop/tick`, `POST /net/{issue}/loop/pause`, `POST /net/{issue}/loop/resume`, `POST /net/{issue}/loop/dead-code/{id}/{confirm|reject}`,
  `POST /net/{issue}/loop/bugs/{id}/ticket`.
- Reach (#701): `HubLoopEnv.run_reach` runs the `reach.<language>` recipe of `<folder>/harness/harness.json`:
  `{"reach": {"python": {"command": "coverage run -m pytest e2e/net && coverage json -o {report}", "report": "reach.json"}}}`.
  The command runs in the repo root (`{report}` is the report path, which must stay inside the repo); the JSON report is
  read by the reach adapter. No recipe, a failing or timed-out command or a bad report leaves the gauge blank with the reason in `unavailable`.



## The rounds run by themselves (#1480)

**The loop.** The engine loop `mifal-net` (`net_driver.NetDriver`, name `net` in `engine.LOOPS`) moves the repo's one approved
net forward. It wakes when mifal starts, when a ticket is closed or merged (the sync pass), when the Claude limit lifts, when a
person presses Go on or approves the net, and every 5 minutes. A step is `NetLoop.tick` on a thread of its own (`mifal-net`), never
on the event loop and never on the API's pool. Only one step of a repo runs at a time (`net_loop.step_lock`, not waiting: a second
caller reads the state); two repos measure at once. The record is locked only for the short load, change and save, never while a
command runs, so the pages and the API answer as always, and a pause, a dead-code decision or a bug ticket made during a round
survives it. Stopping mifal kills the running command's process group (`net_proc.Canceller`) and joins the thread. After a step
the loop queues each net ticket that has no run yet (on `lean`, else the default workflow); a ticket that cannot be queued is a
reason on the page.

**Measuring.** A round measures a detached checkout of `origin/<base>` (`net_tree.measure_tree`, under
`.mifal/runtime/net/<issue>/tree`, removed after the step, every `node_modules` linked in), never the owner's checkout, which can lack
the merged tickets. Coverage paths are made relative to that tree and a path outside it is dropped, so a mutant never writes outside
its copy. Commands run with the scrubbed child environment. When the checkout cannot be made the net stops as `cannot_measure`.

**Waiting.** `stop.state` `paused` with `paused_reason` `queued` (the repo's tickets wait for a slot), `usage_limit` or `user`
(**Pause**: `POST /net/{issue}/loop/pause`, then `.../loop/resume`, "Go on"). Pause stops measuring and filing, running tickets finish,
and a round being measured is thrown away. The loop state carries `next_step`, what comes next in plain words.

**Stopping.** Targets met, budget used, no more progress, or the net is closed: the loop does nothing more and sends the result
once, as a comment on the umbrella (marker `<!-- mifal:net-result -->`; the flag `result_sent` and the marker both guard a restart) and an
Inbox item (kind `net_result`, which opens the gauges page and clears when the net is closed). A person's close also leaves a
`<issue>.close-notice` file so a restart before the comment still sends it. `cannot_measure` is a hold, not a result: every
gauge says why and what to do, the Inbox item asks for a look, and Go on tries again.

**A blank gauge always says why.** `unavailable[gauge]` is `"<reason>. Next: <what to do>"`, for example "the test command failed on
the untouched code (exit 1). Next: make `npx playwright test` pass on the base branch; it is tried again in the next round". Surface
too: "no route, command or page was found. Next: check the folders under Check new routes in".

**Reach per scenario and the three passes.** When the reach recipe's command holds `{scenarios}`, it runs once for all of them and
once per scenario, and `.mifal/net/reach.json` records `{scenario: {files, surfaces}}` (it is written only by the rounds; the
Coder's worktree cannot narrow the check). The Safety net check reads it first, else the committed `<folder>/reach.json` at the
base; a scenario with no entry always runs. For every open net ticket whose PR changes only the net folder and has a new head, the
step runs its changed scenarios three times at that head and writes `<n>.passes` (`{"passes", "sha"}`). The merge guard counts mifal's
own Code review on the current head (the ticket's latest run succeeded, delivered that head, last reviewer verdict `approve`) as
the one approval, since mifal posts no GitHub review. A head that has a result (also a failed one, `passes` 0) is not run again: a
push is a new head. The page names a PR whose scenarios fail, and a ticket of the net whose run failed or asks a question
("Needs you: ..."). The step also wakes when a run ends and when the merge stage pushes a rebased head, and the passes run while
other tickets wait for a slot (they use none).

**When a round cannot be measured.** A bad `net:` setting or any error while measuring ends in the state `cannot_measure`: every
gauge says what went wrong and "Next: ...", and Go on tries again. A closed net is shown as closed on the gauges page, never as
running.

**Check new routes in.** `NetView.check_folders` (set on approval and by `PUT /net/{issue}/settings`, empty = the whole repo): the
Safety net check judges new routes only in those folders, and the surface gauge, reach and mutation tickets use the same folders. A second
program in its own folder (a rewrite in another language) can stay out until it is ready.

**The same tests against another program.** `harness.json` may hold `"targets": {"python": {"command": "..."}, "go": {"command": "..."}}`
(a value may also be the command itself). Each round runs `harness_command` once per program with `MIFAL_NET_TARGET` (its name) and
`MIFAL_NET_SERVER` (the command that starts it). `programs` in the loop state holds `{name, passed, failed, reason}` per program; reach
and mutation belong to the first program (`measured_on`); a failing second program is shown and blocks nothing.

**The gauges page** (`/r/<repo>/net/gauges`): the three gauges in plain words with target and change since the last round, a small
line per gauge over all rounds (each with a text alternative), what is still missing, the latest findings, the result per program,
Pause / Go on, and the "Check new routes in" field. States: no net (what a net is and the Build button), getting ready, building the
harness, first round, running, waiting (why and next), done (a calm summary, no controls and no internal words) and cannot measure.
It shows the running net, else the newest closed one. API: `docs/api/1480-net-run/openapi.yaml`.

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
- The round records the reach of each scenario (`.mifal/net/reach.json`, see below), so the check runs only the scenarios a
  change can reach. Not yet: approving the area net automatically (a person approves its survey), and fake-mode agent rules for
  each state.

The two steps show on the run page: Net first as "Building the area net" or "Net ready · Coder started · net frozen", the check
as Passed (with the scenarios it ran), "A scenario broke · back to the Coder", "A new surface has no scenario · back to the
Coder" and a "Behavior change noted · for the reviewers" callout.
