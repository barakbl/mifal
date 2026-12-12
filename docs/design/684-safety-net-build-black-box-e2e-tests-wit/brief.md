# Safety net: build black-box e2e tests with coverage gauges

<!-- has-ui: true -->

## Goals
- One click builds a black-box e2e suite (a "safety net") for a whole repo, some paths or an area, and says how complete it is
- Completeness is measured by three gauges: surface coverage (every route, command, page, key has a scenario), code reach (which code no scenario reaches) and mutation score (do the scenarios notice when code is broken on purpose)
- Every gap becomes the next ticket automatically; the loop stops on an objective rule (targets met, a plateau, or the budget)
- Behavior that looks wrong is collected as suspected bugs, one click each to a ticket
- The finished net stays in use: a check in the dev workflow, and "net first" on refactor tickets
- Works on any repo; mifal itself is the pilot

## Users
- The repo owner: starts a net, approves the survey once, follows progress, confirms dead code, files suspected bugs
- Developers whose tickets run the net's check (dev workflow) or a "net first" refactor
- Mifal's agents that write the harness and the scenarios (child tickets)

## Screens
- **Build safety net dialog**: started from the repo or the dashboard (or by labeling an issue / moving it to the safety-net board): scope = whole repo, some paths, or an area; shows that the first net also builds the repo's harness
  - default (whole repo)
  - paths or area chosen
  - a net already running (link to it)
- **Survey approval**: the one approval: what the project is, the surfaces found by kind with counts, the outside services and how each will be faked or recorded, the harness plan (reuse or build), the proposed targets and budget, which differences are allowed; Approve or edit
  - surveying (in progress)
  - ready to approve
  - language without a coverage adapter (reach and mutation shown as not available)
  - survey failed
- **Safety net page**: the program view: the three gauges against their targets, the round number and what the last round added, budget used, the child tickets in flight, the stop-rule status, and at the end the report (what is not covered and why) with "Add the Safety net check to the dev workflow"
  - building the harness
  - round running (tickets in flight)
  - paused (normal tickets queued or the Claude usage limit)
  - targets met
  - stopped on a plateau
  - stopped on the budget
- **Surface map**: a heatmap of every surface item by area (covered / weak / missing); an item opens its scenarios, the code it reaches and the mutants that survived
  - many items
  - item detail
  - weak item (mutants survived)
- **Suspected bugs and dead code**: suspected bugs with their evidence (the scenario, what it saw) and "File ticket"; code the agent marked dead or internal-only, already excluded from reach, with its reason and Confirm / Reject (a rejection reopens it as a gap)
  - nothing to review
  - suspected bugs listed
  - dead code waiting for confirmation
- **Safety net card on the board**: the umbrella card of a net with its gauges in small and its child tickets
  - running
  - paused
  - done
- **Net first on a refactor ticket**: the ticket's card and run page while the area net is built before the Coder starts
  - building the area net
  - net ready (Coder started, net frozen)
- **Safety net check step in a dev run**: the step's result on the run page and the PR's "Net changes" section
  - passed (affected scenarios listed)
  - a scenario broke (back to the Coder)
  - a new surface without a scenario (back to the Coder)
  - behavior change noted (scenario updated, for the reviewers)

## Data shown
- Gauges: surface coverage %, code reach %, mutation score %, each against its target (defaults 100 / 90 / 80), and the change in the last round
- Surface items by kind (HTTP route, CLI command, web page and action, TUI key, file or DB table written, outside call) with covered / weak / missing
- Rounds: number, scenarios added, gauge gain, cost; the stop rule (targets, plateau = two rounds under 1% gain, budget, default $50)
- Child tickets: harness, scenario and gap tickets with status, PR and cost
- Suspected bugs: scenario, observed behavior, why it looks wrong, ticket if filed
- Dead code: file and lines, reason, confirmed / waiting / rejected
- Survey: project summary, surfaces, outside services with their fake strategy, harness plan, targets, budget, allowed differences
- Check step: affected scenarios run, broken scenarios, new surfaces without scenarios, behavior-change notes

## Constraints
- Shape: the safety-net run parks at a "Safety net" stage (like design studio) and owns an umbrella; harness, scenario and gap work are normal child issues on a lean workflow (PRs, reviews, parallelism, merge); the gauge step re-runs as children merge
- Runner: Playwright Test (TS) for every surface (UI, HTTP via its request context, CLI and TUI via a child process or pty); scenarios tag the surface ids they cover
- General: surface coverage for any repo; code reach and mutation through per-language adapters, Python (coverage.py) and TS/JS (istanbul) first; other languages show those gauges as not available
- The suite lives in the repo, merged by PRs, under e2e/net/ (changeable); settings in a net: block of .mifal/config.yaml (targets, budget, cap, harness command), like contract:
- One harness per repo, stored with the suite, built by the first net that needs it, reused by every net
- Outside services: the repo's own fake mode if it has one (mifal: --fake), else a mifal record/replay proxy at the HTTP boundary, a hand-written fake only where an SDK cannot be proxied
- Scenario and gap PRs merge without a person only when they touch only the net folder (anything else refused), pass 3 times on base, pass the black-box lint (no app imports) and one reviewer
- Mutation: mifal's own sampled mutator (flip a condition, drop a call, change a constant) in reached code, app restarted, only the scenarios that reach the line; about 50 mutants per round
- Defaults editable at the survey approval: surface 100%, reach 90%, mutation 80%, plateau after two rounds under 1% gain, $50 budget (the survey proposes a figure from the surface size)
- Suspected bugs: the scenario records current behavior (the net stays green); the bug goes to the list, one click files a ticket
- Dead code: excluded from reach at once with the agent's reason, listed for the person to confirm; the loop never waits; a rejection reopens it as a gap
- Slots: its own cap (default 3) on top of the repo's slots, pausing while normal tickets are queued or the shared Claude usage limit is tight
- Safety net check in the dev workflow: runs the scenarios whose recorded reach touches the changed files plus new surfaces; the full suite runs in GitHub CI; a broken scenario goes back to the Coder, who may update it only with a "behavior change" note shown to the reviewers and the Spec review; a new surface without a scenario goes back to the Coder
- Net first: a reduced net for the touched area (its surface 100%, reach on its files 90%, a small mutation sample) must reach its targets before the Coder starts; such a ticket can never edit the net
- New tests must not be flaky (docs/flaky-tests.md)
- Production-polished on mobile and desktop

## Out of scope
- The port flow itself (porting a project to another language or framework, a frozen oracle with hidden scenarios)
- Shadow traffic
- Code reach and mutation adapters beyond Python and TS/JS
- Unit and white-box test coverage

## Open questions
- (none)

## Answers
- (none)
