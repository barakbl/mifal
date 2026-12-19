# mifal — Phase 1: Factory Graph Editor

> **History.** This is the phase-1 spec as it was built. The `/api/factories` routes, `factories/<name>/factory.yaml`
> and the factories pages below no longer exist: factories became workflows (docs/workflows.md, docs/history.md).

> mifal is a factory that builds and manages AI factories. Phase 1 delivers a **polished, production-quality**
> graph editor (not a POC) for creating, editing and saving factories, plus the minimal FastAPI + SQLite
> backend behind it. Desktop **and** mobile are first-class.

## 1. Scope

**In:** factory list + graph editor UI, FastAPI save/load, SQLite (checks registry + `check_runs` table
created but unused), seeded built-in agents/checks/template, `mifal` CLI (`init`, `ui`), local install script,
unit + API + Playwright E2E tests (desktop + mobile viewports).

**Out (later phases):** explorer agent, executing agents/checks, writing run results, GitHub issue ingestion,
kanban board, `curl | sh` installer, active-version tracking.

## 2. Domain model

A **factory** is a directed graph (cycles allowed) that an issue flows through.

| Node type | Purpose | Fields | Emits outcomes |
|---|---|---|---|
| `start` | Entry. Exactly one. | `trigger_label` (GitHub label, default `mifal:ready`) | `done` |
| `agent` | Runs an AI agent | `agent` (file in `.mifal/agents/`), `model` (optional override) | `done` |
| `check` | Deterministic script, validates results | `check_id` (SQLite id of a script in `.mifal/checks/`) | `pass`, `fail` |
| `join` | Waits for **every** incoming branch to finish | — | `pass` (all approved), `fail` (any requested changes) |
| `end` | Terminal. ≥1 recommended. | `final_label` (optional, default `mifal:done`) | — |

All nodes: `id` (stable, e.g. `n_ab12cd`), `name` (unique within factory), `position {x,y}`.

**Edges:** `id`, `source`, `target`, `outcome` (must be one the source emits), `label` (optional GitHub
label applied on traversal), `max_retries` (optional; meaningful on loops such as `fail → coder`).
**Parallel fan-out:** several edges may share one source outcome; their targets run at the same time. A `join`
node brings the branches back together and waits for all of them. The same (source, outcome, target) twice is an error.

**Check result contract** (runtime phase; defined now) — script prints JSON on stdout:
```json
{ "status": "pass" | "fail", "summary": "3 tests failed", "details": { "...": "free-form" } }
```

### Validation (client-side, inline; drafts may be saved while invalid, Save warns but allows)
1. Exactly one `start` node.
2. Every node reachable from `start`.
3. Node names unique, non-empty.
4. Required fields: agent nodes have `agent`; check nodes have `check_id` that exists and is not `missing`.
5. Every `check` and `join` has both a `pass` and a `fail` edge; every `agent`/`start` has a `done` edge.
6. Edge outcome valid for its source type; no duplicate (source, outcome, target) edge.
7. `end` nodes have no outgoing edges.
A `join` with fewer than two incoming branches is a warning.
Issues carry `{severity: 'error'|'warning', nodeId?, edgeId?, message}`; reachability and missing `end` are warnings.

## 3. On-disk layout (target project)

```
<project>/.mifal/
  config.yaml                 # db_path: .mifal/mifal.db ; server: {host, port}
  mifal.db                    # SQLite
  agents/agent-<name>.md      # markdown + YAML frontmatter (name, description, model)
  checks/<name>.sh|.py        # deterministic scripts; id = SQLite checks.id
  factories/<name>/factory.yaml
  factories/<name>/.draft.yaml  # autosave; promoted on Save
  .core/web/                  # built UI (install output)
  .core/server/               # server source (install output)
```

`factory.yaml` example:
```yaml
schema_version: 1
name: default
description: Plan → code → test → review
nodes:
  - {id: n_start, type: start, name: Start, position: {x: 0, y: 0}, trigger_label: "mifal:ready"}
  - {id: n_plan, type: agent, name: Planner, position: {x: 260, y: 0}, agent: agent-planner.md, model: null}
  - {id: n_tests, type: check, name: Run tests, position: {x: 780, y: 0}, check_id: 1}
  - {id: n_end, type: end, name: Done, position: {x: 1300, y: 0}, final_label: "mifal:done"}
edges:
  - {id: e_1, source: n_start, target: n_plan, outcome: done, label: null, max_retries: null}
  - {id: e_2, source: n_tests, target: n_code, outcome: fail, label: "mifal:fixing", max_retries: 3}
```

### SQLite (SQLModel)
- `checks(id INTEGER PK, path TEXT UNIQUE, created_at, missing BOOL)` — upserted on every `GET /api/checks`
  scan of `.mifal/checks/` (new files get ids; vanished files flagged `missing`, never deleted).
- `check_runs(id INTEGER PK, check_id FK, status TEXT, result_json TEXT, started_at, finished_at)` — created, unused in phase 1.

### Seeds (`mifal init`, only when absent)
Agents: `agent-planner.md`, `agent-coder.md`, and six reviewers: `agent-reviewer.md` (Code), `agent-ui.md` (UI),
`agent-ux.md` (UX), `agent-security.md` (Security), `agent-docs.md` (Docs), `agent-migration.md` (Migration, runs only when migration folders change); reviewers never edit files and answer `APPROVE` / `REQUEST CHANGES` (the Docs reviewer only comments: it always approves).
Checks: `run-tests.sh`, `lint.sh` (print a valid result JSON). Template factory `default`: Start → Planner → Coder →
Run tests (fail → Coder, max_retries 3) → pass → Lint (fail → Coder) → pass fans out to **Code / UI / UX / Security / Docs / Migration
review in parallel** → Join "All reviews" (pass → Done, fail → Coder `mifal:changes-requested`, max_retries 3).
The template is also served for `source: template` creations.

## 4. HTTP API (prefix `/api`, JSON, errors `{detail}`)

Factory names match `^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$` (422 otherwise). TS types: `web/src/lib/api/types.ts`;
Python: `server/src/mifal/schemas/` — **must match**.

| Method & path | Body | Returns |
|---|---|---|
| `GET /api/health` | | `{ok: true, version}` |
| `GET /api/factories` | | `FactorySummary[]` sorted by `updated_at` desc |
| `POST /api/factories` | `CreateFactoryRequest` (`source`: empty \| template \| copy \| content) | `201 FactoryDetail`; `409` if exists; `404` copy_from missing |
| `GET /api/factories/{name}` | | `FactoryDetail` (incl. `draft` if present) |
| `PUT /api/factories/{name}` | `Factory` | `FactoryDetail`; writes factory.yaml, deletes draft. `factory.name` is forced to `{name}` |
| `DELETE /api/factories/{name}` | | `204` |
| `PUT /api/factories/{name}/draft` | `Factory` | `{draft_updated_at}` |
| `DELETE /api/factories/{name}/draft` | | `204` |
| `GET /api/agents` | | `AgentSummary[]` |
| `GET /api/agents/{file}` | | `AgentDetail` (path traversal rejected) |
| `GET /api/checks` | | `CheckSummary[]` (triggers scan/upsert) |
| `GET /api/checks/{id}` | | `CheckDetail` |

Server validates **schema** (pydantic) only; graph rules are the client's job. YAML writes are atomic
(tmp + rename). Non-`/api` routes serve the SPA (`index.html` fallback).

## 5. Repo layout & ownership

```
docs/phase1.md
server/            Python package `mifal` (uv, FastAPI, SQLModel, typer CLI, pytest)
web/               React 19 + Vite + TS + Tailwind v4 + shadcn/ui (base-nova) + React Flow + zustand + TanStack Query
  src/lib/api/     SHARED CONTRACT (types.ts, client.ts)
  src/app/         shell: providers, router, layout, theme, command palette (commands.ts = SHARED CONTRACT)
  src/features/factories/   factories list page
  src/features/editor/      graph editor (EditorPage at /f/:name)
  e2e/             Playwright
scripts/           dev.sh, build.sh, install-local.sh
```

`web/src/lib/api/types.ts` is only an entry point: it holds `export * from './types/<feature>'` lines, so `import … from '@/lib/api/types'` keeps working. A new API type goes into the file of its feature under `web/src/lib/api/types/` (for example `runs.ts`, `workflow.ts`, `merge.ts`, `settings.ts`), never into `types.ts`. Keep each file at about 400 lines or fewer. A guard test (`types/entry.test.ts`) checks this.

Dev: `scripts/dev.sh` runs FastAPI on `127.0.0.1:8765` against a sandbox project (`.sandbox/`) and Vite on
`5173` with `/api` proxied. Prod: `mifal serve [--project DIR] [--port 4995] [--open]` serves API + built UI
(looks for `<project>/.mifal/.core/web`, then `$MIFAL_WEB_DIST`, then repo `web/dist`).

## 6. UX specification (polish bar)

**Look:** calm dev-tool aesthetic (Linear/Vercel-like). Neutral palette, one accent, Geist sans + JetBrains
Mono for ids/labels/code. Light + dark following system, with toggle (persisted). Node-type color tokens
`--node-start|agent|check|end` (Tailwind `bg-node-agent` etc.) and lucide icons: start `Play`, agent `Bot`,
check `ShieldCheck`, end `Flag`. Subtle borders, 8–12px radii, restrained motion (150–200ms), honours
`prefers-reduced-motion`.

**Pages**
- `/` **Factories:** header (logo wordmark, theme toggle, ⌘K hint). Responsive grid of cards: name,
  description, node count, relative updated time, "Draft" badge. Actions: Open, Duplicate, Delete (confirm),
  via card menu. "New factory" dialog: name (validated live) + start from Empty / Template. Polished empty
  state (illustration-ish icon, "Start from template" primary CTA). Skeletons while loading. Error state with retry.
- `/f/:name` **Editor:**
  - Top bar: back, breadcrumb/factory name, save state indicator (Saved · Draft saved 3s ago · Unsaved),
    validation summary pill (errors/warnings → opens panel), Undo/Redo, Auto-layout, Save (⌘S), Save as…,
    overflow menu (duplicate, delete, discard draft, shortcuts).
  - Left **palette** (desktop): draggable Start/Agent/Check/End items; click also adds at viewport center.
  - **Canvas:** React Flow, dotted background, minimap (desktop, toggleable), zoom controls, snap-to-grid (16px),
    alignment guides while dragging, box select (shift-drag), multi-select, smooth edges with outcome-coloured
    strokes (pass green, fail red, done neutral), edge label chip showing outcome + GitHub label + retries.
    Fail loops render clearly (curved back-edge).
  - **Node card (rich compact):** type colour stripe + icon, name, one-line subtitle (agent file + model /
    check script name / trigger or final label), validation badge, labelled source handles per outcome
    (`done` / `pass` / `fail`). At zoom < 0.5 collapses to icon + name.
  - Right **inspector** (desktop side panel; mobile bottom sheet): edit selected node/edge fields. Agent:
    combobox of agents (+ read-only markdown preview of the prompt). Check: combobox of checks
    (+ read-only script preview with mono font, "missing" warning). Edge: outcome, label, max_retries.
    Nothing selected → factory name/description + stats.
  - **Validation panel:** list of issues; click focuses + selects the offending node/edge.
  - **Undo/redo** (history of graph mutations, coalescing drags), **copy/paste** (⌘C/⌘V, works across
    factories via clipboard JSON, ids regenerated, offset), **duplicate** (⌘D), **delete** (Del/Backspace),
    **select all** (⌘A), **auto-layout** (elkjs layered, left→right, animates), **fit view** (⇧1).
  - **Command palette** ⌘K (global): add node types, jump to node, auto-layout, save, save as, switch factory,
    toggle theme, toggle minimap, show shortcuts. **`?`** opens shortcut sheet.
  - **Autosave draft:** 800ms debounce after change → `PUT …/draft`. On open, if draft newer than saved:
    banner "Unsaved draft from 5m ago — Restore · Discard". Save promotes. Leaving with unsaved changes
    → confirm (in-app dialog for router navigation; `beforeunload` for tab close).
  - Toasts (sonner) for save/errors; destructive actions confirmed via AlertDialog.
- **Mobile (<768px):** full editing adapted to touch — pan/pinch, tap select, long-press node → context
  sheet (edit, connect to…, duplicate, delete). Floating **+** button → bottom sheet to add a node.
  **Connect** via "Connect to…" sheet: pick outcome then target node (no handle dragging required; dragging
  still works). Inspector = bottom drawer (vaul). Top bar condenses into overflow menu; palette hidden.
  Hit targets ≥ 44px. No horizontal page scroll.

**Accessibility:** WCAG AA contrast both themes, visible focus rings, all actions keyboard reachable,
aria-labels on icon buttons, dialogs trap focus, live region for save status.

### Test ids (E2E contract)
`factory-card` (with `data-name`), `new-factory-button`, `new-factory-name`, `new-factory-source-empty`,
`new-factory-source-template`, `new-factory-submit`, `editor-canvas`, `palette-item-{type}`,
`add-node-fab` (mobile), `add-node-option-{type}`, `node-{nodeId}` (on node root, also `data-node-type`),
`inspector`, `inspector-name`, `inspector-agent-select`, `inspector-check-select`, `save-button`,
`save-status`, `validation-pill`, `validation-panel`, `undo-button`, `redo-button`, `autolayout-button`,
`draft-banner`, `draft-restore`, `draft-discard`, `connect-to-button`, `connect-target-{nodeId}`,
`connect-outcome-{outcome}`, `theme-toggle`.

## 7. Testing
- **server:** pytest + httpx TestClient on a tmp project: CRUD, drafts, name validation, traversal, checks
  scan/upsert/missing, seeds, YAML round-trip, SPA fallback.
- **web:** vitest — validation rules, store mutations + undo/redo, clipboard, factory ⇄ React Flow mapping,
  auto-layout output shape; RTL smoke for key components.
- **e2e:** Playwright, projects `desktop-chromium` (1440×900) and `mobile` (Pixel 7). Flow: create from
  template → open → add agent node → connect → set fields → save → reload → persisted; draft restore;
  undo/redo; validation pill reflects errors.

## Editor chat

The editor's top bar has a chat toggle (side panel on desktop, bottom sheet on mobile; hidden when viewing an old
version). `POST /api/repos/{repo}/workflows/{id}/chat` is stateless like the board's draft chat: the client sends the
graph it is editing plus the conversation, one tool-less planner call answers with `{reply, proposal}`. `proposal` is
an optional complete edited graph; the server drops it (keeping the reply) when it does not parse or has editor
validation errors. Nothing is applied automatically: "Apply to workflow" is one undoable edit. History lives in the
editor session only (not saved).

### Create task with tabs

The Triage page's "New ticket" (Create task) dialog (the board toolbar has no such button, #519) has a tab strip: one tab by default, **+** adds a task (up to 8); the close
button next to it closes the active task (never the last) and asks "Close this task?" when the tab has content or
blockers. Editing an existing ticket stays single. With more than one tab each task has a
**Blocked by** list of the other tabs (options that would make two tasks wait for each other are disabled); it is stored
as GitHub's native "blocked by" link, which the scheduler already honours.

The planner chat fills `split` in its answer only for a big task made of clearly differently scoped features, never by
default. The chat then shows a "Split into N tasks" card; **Create N tabs** turns the active tab into task 1 and adds a
tab for each other task, keeping their blocked-by links.

Saving two or more tasks calls `POST /issues/batch`: it opens every issue, adds the blocked-by links, starts them
(Save & start), then opens an **umbrella** issue (`- [ ] #N title` per task, in the Backlog, never started). Saving one
task is the plain `POST /issues` and makes no umbrella. If some tasks fail, the others stay created, the failed tabs stay
open with the error, and the umbrella is made when at least two were created.

### Grill me

Both chats (the editor's and the board's "New ticket" chat) have a **Grill me** button. Its method (design tree, frontier, rounds, a recommended answer) is adapted from the [`grilling` skill by Matt Pocock](https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling) (MIT; see `THIRD_PARTY_NOTICES.md`).
The button comes from the skill list (`GET /skills/active`, the built-in `grill-me` skill, see `docs/skills.md`), so it can be
turned off or limited by scope; the chats show other active skills next to it. Pressing it starts the structured flow below.
The person picks a depth: **Shallow** (one round: the decisions everything else depends on) or **In depth** (the default:
round after round until nothing is left open, reading the repo to settle facts itself). `1` / `2` pick and Enter starts. A
credit line links the method, *grilling* by Matt Pocock. The text typed in the chat input seeds it.

The planner asks in **rounds**. A round is a strip of question tabs (Q1 … Qn) plus a last **Review** tab, like Claude
Code's multi-question prompt; its header reads "Round 2 · 3 questions" (In depth adds "up to 6 rounds") and a status region
announces each new round. Each question lists its options in the server's order: the **Recommended** one first, the
**Runner-up** second (each with a badge and a one-line why), the others, then "Something else…". Every option shows its
number. Nothing is checked in advance and focus starts on option 1, so one Enter accepts the recommendation and moves on.
**Review** lists every question with its answer or "Skipped"; **Send round** (Enter) asks for the next round with the
earlier questions and answers, and **Finish now** (any round) goes to the summary with the answers so far. Shallow goes to
the summary after Send. When the server says it is done, the flow finishes by itself. Earlier rounds stay above the current
one, collapsed ("Round 1 · 4 answered"); opening one is read-only (to change an answer, finish and grill again).

Keys (they work only while focus is inside the grill card, and never while typing in a text box):

| key | does |
|---|---|
| ↑ / ↓ | move between options |
| 1–9 | pick option N; the last number is "Something else…", which opens and focuses its text box |
| Enter | pick the focused option and go to the next question; on Review, send the round |
| ← / → | previous / next question tab (Review included) |
| Esc | in the text box: leave it and keep the text; elsewhere: nothing |

Esc never closes the flow (closing is the × button), and no key starts Deep research. The key hint under the round shows on
pointer devices only. The strip is a `tablist`, each question a `radiogroup`; on a phone the strip scrolls sideways inside
itself and targets are at least 44 px.

Limits (enforced on the server): Shallow is one round of at most 5 questions with no repo access; In depth is at most 6 rounds,
8 questions a round and 30 in all, and the planner reads the repo read-only (`Read`, `Grep`, `Glob`) to settle facts. The legacy
levels `quick` / `normal` / `deep` are still accepted for one release. Each question carries a `recommended` and a `runner_up`
answer (`{option_id, why}`); the client sends the earlier rounds on each call.

Every question has a **Deep research** action, marked *Costly*: it runs the Einstein agent's model (`model` in
`.mifal/agents/agent-einstein.md`, `claude-fable-5-2` if the file is missing) with `WebSearch` and `WebFetch`,
and suggests an answer and a runner-up, each with its why, plus context notes. The suggestion is never preselected; the
person accepts it with "Use this answer". The summary shows the answers grouped by round, each tagged **Recommended**,
**Runner-up**, **Other** or **Your own**, then suggested improvements and a preview of the proposed change (a ticket
rewrite, or a graph diff). Nothing is applied until the person presses the approve button (for a workflow it is one undoable
edit).

API (stateless, nothing is stored; the client sends the context each time, `kind` is `ticket` with `draft` or
`workflow` with `graph`): `POST /api/repos/{repo}/grill/questions` (`{context, level, text, rounds: [{questions, answers}]}` gives `{questions, round, done, reason}`; `reason` is `frontier_empty` or `cap` when `done`),
`/grill/research` (`{context, question, text}` gives `{suggested_option_id, runner_up_option_id, runner_up_why, answer, context_notes, model}`) and
`/grill/finish` (`{context, level, text, answers (30 at most, each with a `pick`: recommended, runner_up, other or custom), open_questions}` gives `{summary, suggestions, proposal_draft, proposal_graph}`).
The run chat has no button: it has no ticket or workflow to apply to.
