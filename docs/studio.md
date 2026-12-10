# One studio with views (design proposal)

**Status: proposal, nothing built.** This document is for the owner to review before any build ticket is filed. It
changes no code.

Today mifal has one studio, the Design Studio (`docs/design-studio.md`), built around screens. Features also carry
decisions that no screen shows: the shape of an endpoint or a stream, the services and stores behind it. The proposal:
**keep one studio and let it grow views, chosen per feature by its context.** The views are UI (today's studio), API and
Architecture.

Decisions asked of the owner:

1. Is "one studio, several views" the direction (see *Options considered*)?
2. Is the pass-on rule in *Passing constraints between views* (reopen direct dependents only) simple enough?
3. Is the staged build in *When to build each view* the right order, and who checks the evidence?
4. The defaults in *Open questions*.

What exists today, and what this doc only proposes:

| Piece | State |
|---|---|
| Design Studio, screens, options, versions, focus view (#611) | built |
| One changes list per option, `design/changes.json` (#610) | built |
| Approve each screen, reopen by screenshot diff (#612) | built |
| Spec-reviewer, open questions in the finish gate (#605) | built |
| Planner decision list (#621), autonomy dial (#622), API contract per ticket (#624) | in flight; named here "as proposed", this doc does not depend on their final shape |
| Views, API view, Architecture view | **proposed here** |

Relation to #621–624: they are neighbours, not overlaps. None of them edits `docs/studio.md`.

## Routing: which views a feature gets

At brief time a step proposes the views the feature needs, **with a reason each**. The owner switches them on or off.

| Signal in the brief | View proposed |
|---|---|
| New screens or changed screens | UI |
| New or changed endpoints, streams, events | API |
| A new service, data store, queue, or work in another repo | Architecture |

- The proposal is stored in the brief (a `## Views` section: view, on/off, reason), so the owner's choice is visible
  and survives restarts. No new store.
- **Most tickets get none.** A ticket with no view runs the plain workflow with the Planner decision list (#621) and
  the autonomy dial (#622). No studio run, no extra spend.
- A view left out can be added later (a change in the chat, or the owner switches it on). Adding a view late means its
  units start unapproved and the dependency field (below) is filled when the unit is created.
- A feature may have one view, two or three. A UI-only feature is exactly today's Design Studio.

## The views

### UI view

Today's Design Studio, unchanged: screens, options, versions, the focus view, per-screen approval, reopen by
screenshot diff.

### API view

- **Decision cards on a checklist filtered by context.** The cards: transport; consistency and ordering; idempotency
  and retries; pagination; the error model; authentication; versioning; limits; reconnect and replay. **CAP and
  availability** only when another service is involved. A card the feature does not touch is not shown (a read-only
  endpoint gets no idempotency card).
- **Artefacts** in `docs/api/<slug>/`: an OpenAPI contract (request/response), an AsyncAPI contract (streams,
  events) and `decisions.md` (the approved cards with their reasons).
- **Mock, playground, sequence diagram.** mifal serves a mock generated from the contract, a playground to call it, and
  a sequence diagram per flow. This is the expensive part and is staged (see *When to build*).
- **Reviewers:** an `agent-api` reviewer (contract against the cards, additive changes, error model) plus
  `agent-security` (authentication, limits, data exposure).
- **Approval** per resource or channel group, and per decision card.
- **Additive changes by default.** A change that removes or retypes a field is flagged and needs an explicit decision.

### Architecture view

For repos with more than one service. Services, data stores, queues and boundaries as a **C4 container-level
diagram**, plus decision cards and ADRs. It is **upstream of the API view**: what a service owns decides which
contracts exist. A single-service repo never sees this view.

### Per view at a glance

| | UI | API | Architecture |
|---|---|---|---|
| Artefacts | screens, options, versions | OpenAPI + AsyncAPI, `decisions.md`, mock | C4 container diagram, ADRs |
| Unit of approval | a screen | a resource or channel group; a decision card | a service boundary; a decision card |
| Reviewers | existing design reviewers | `agent-api`, `agent-security` | `agent-architecture` (new, small) |
| Reopen detected by | screenshot diff (#612) | contract diff | diagram/ADR diff |

## The shared spine

Most of the studio is already generic in spirit; the work is to stop naming `screen` in it.

| Becomes generic | Stays per view |
|---|---|
| The brief and the `## Views` section | Artefact format and renderer |
| Chat with the changes list (#610). An item gets `view` and `target` instead of only `screen` | The builder agent |
| Approve / reject / carry decisions; `## Decided` and `## Carry into implementation` in the brief | The reviewers and their checklists |
| Approval and reopening (#612) as a mechanism: a unit is `approved`, frozen, `reopened` | The unit of approval |
| The converging reviewer loop with its merge step | How a reopen is detected |
| Studio jobs and the run budget cap | Per-view job prompts and caps |
| The finish gate: unapproved units, open questions (#605), running jobs (`gate_blocked`) | View-specific gate rules (for example, a card with no decision) |
| Finish → tickets | The ticket shape each view produces |

Implementation note: `Pin` (`schemas/studio.py`) is the item in `design/changes.json`. The smallest change is two
fields, `view` (default `ui`, so existing files stay valid) and `target` (a screen id, a resource, a service). The
finish gate then asks each registered view "is everything approved?". A view is a small interface: render, build,
review, detect-reopen, finish-tickets.

## Passing constraints between views

This is the hardest and most expensive part. The proposed rule is the simplest one that works.

**Order.** Architecture → API → UI. Any entry point is allowed: a feature may start in the UI view and only later
turn on the API view. Upstream is where a constraint comes from, downstream is what is constrained.

**Dependency is a field, not a graph engine.** Each approved unit records the upstream units it depends on: a UI
screen lists the endpoints it calls; an endpoint lists the services and stores it touches. One list of ids on the
item (`depends_on`).

**Rule: a change to an upstream unit after approval reopens its direct dependents only, and shows the diff.**

- The dependents are *not* edited automatically. The owner, or the dependent view's agent on request, answers
  "still fine" (re-approve in one click, no new build) or "change".
- Reopen goes **one hop**. If the dependent changes, *its* dependents reopen in turn, because that is again a change to
  an approved unit. If it is "still fine", nothing further moves.
- A reopened unit blocks the finish gate like any unapproved one.
- A UI-only change never reopens an upstream unit. Constraints flow downstream; a UI need that the API cannot meet
  is raised as a change item on the API view, which the owner approves.

**Why not a full cascade (rebuild everything downstream)?** It would spend the most (every dependent re-run per upstream
edit, against the shared 5-hour limit), it would re-open work that is still fine, and it needs a real dependency graph
and an ordering engine. The one-hop rule costs one id list and one diff, and a person decides at each step. If
experience shows one hop misses real breakage, the next step is "reopen transitively, flagged, not rebuilt"; it is
cheap to add later and expensive to remove.

## Finish

Finish → tickets, as today, but ordered by what depends on what:

1. A **contract-first ticket**: commits `docs/api/<slug>/` (and the ADRs), with contract tests (#624).
2. **One ticket per resource or channel group**, each blocked by the contract ticket.
3. **UI tickets**, each blocked by the API tickets whose endpoints the screen lists in `depends_on`.
4. **One umbrella**, one repo. Work in other services is listed on the umbrella as *external dependencies* (a
   checklist, with the contract each side must meet), not as tickets in another repo.

Example:

```
Umbrella: Share a board
├─ #A contract: docs/api/share-board/ (OpenAPI + AsyncAPI, decisions.md)
├─ #B resource: /boards/{id}/shares        blocked by #A
├─ #C channel group: board.share.events    blocked by #A
├─ #D UI: Share dialog, Shared list        blocked by #B, #C
└─ External: notifications service must accept board.share.events (contract in #A)
```

A feature with only the UI view finishes exactly as today.

## Cost and ceremony

Anchors are the existing studio job caps (a chat turn about $0.30, an Apply about $2). **Every studio job holds its cap
against the run budget** and all of it draws on the shared 5-hour usage limit (mifal runs and subagents share it).
The API and Architecture figures are **estimates to measure**, not measurements.

| View | Per round (estimate) | Typical rounds | Notes |
|---|---|---|---|
| UI | as today (chat ≈ $0.30, Apply ≈ $2) | 2–4 | measured |
| API, cards + contract | ≈ $0.30 per chat, ≈ $1–2 per contract build, plus `agent-api` and `agent-security` ≈ $0.5–1 | 2–3 | text only, no screenshots, so cheaper than UI |
| API, mock + playground | extra ≈ $1–2 per build | per contract change | staged; see below |
| Architecture | ≈ $0.30 per chat, ≈ $1 per diagram build | 1–2 | rare |
| Reopen "still fine" | no build, one reviewer pass at most | | the point of the one-hop rule |

Guards: the per-view job cap and the run budget stay; a view is off unless proposed; the "still fine" answer costs
nothing to approve; reviewers run only on what changed (#612).

**A small feature skips the studio entirely.** If the routing step proposes no view, there is no studio run. The
decision list (#621) holds the few choices and the autonomy dial (#622) says how far the factory goes without
asking. The studio is for features where the owner wants to compare and approve, not for every ticket.

## When to build each view, on evidence

Build in stages and stop where the evidence stops.

- **Stage 0, no build.** Ship and watch #605 (spec-reviewer) and #610–612. Measure over a few weeks: dev tickets
  reopened or followed up for a missing spec, review findings carried to implementation, `gate_blocked` counts. If
  features no longer ship incomplete, the API and Architecture views are not needed yet. A "no" here ends the proposal
  until the numbers change.
- **Stage 1, generic spine plus API decision cards and contract files.** No mock. Value: the cards and the contract
  are text, cheap to review, and feed #624.
- **Stage 2, mock and playground.** Only if contract problems keep getting through the contract tests (#624), measured as
  mismatches found after merge between a contract and its implementation or its client. If the tests catch them, do
  not build the mock.
- **Stage 3, Architecture view.** Only for a repo with more than one service. For single-service repos, never.

The owner checks the evidence at the end of each stage (the numbers come from the tickets and the finish gate
history) and decides whether to file the next stage's tickets. This document files none.

## Options considered and rejected

- **Three separate studios (UI, API, Architecture).** Three spines (brief, chat, changes list, approvals, reviewer
  loop, finish) to keep alike. No way to reopen across views, which is the hard part. Three tabs and three
  ceremonies for one feature.
- **One more tab inside Design Studio.** The studio is built around screens and screenshots: the changes list, the
  finish gate and `Pin` assume a screen, and reopen assumes a screenshot diff. An API tab would add special cases to
  each of them instead of generalising them. This is the "views" idea done halfway.
- **A pure workflow stage (an API-design step in the dev workflow, no studio).** There is no place for the owner to
  compare options, approve per unit, reopen, or chat. The decisions would be made by an agent and hidden in a step
  output. Fine for small tickets, which already have the decision list; wrong for the ones that need the owner.

## Open questions

Each with a proposed default.

1. Is `docs/api/<slug>/` committed in the feature PR or the docs PR? **Default:** the contract ticket's PR, so the
   contract merges before its implementations.
2. Who owns `depends_on` when a view is added late? **Default:** the view's builder agent fills it on creating a
   unit; the owner can edit it in the changes list.
3. Does the one-hop rule apply across repos? **Default:** no. Another service's contract is an external dependency
   on the umbrella, checked by a person.
4. Where does the `## Views` proposal run? **Default:** in the Planner/brief step, so it is one more section of the
   brief, not a new step.
5. Should `agent-architecture` exist at stage 3, or reuse the design reviewers? **Default:** decide at stage 3, with
   real ADRs in hand.
