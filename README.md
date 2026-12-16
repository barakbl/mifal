# mifal

**mifal** (מפעל, "factory") is a factory that builds and runs AI *workflows*. A workflow is a directed graph
(cycles allowed) that a GitHub issue flows through: agents do the work, deterministic checks validate it, and
outcomes (`done`, `pass`, `fail`) route the issue to the next step. A repo can have many workflows; each has
immutable published versions, at most one active version, and its own board.

It ships a workflow graph editor (desktop and mobile) with version history, an engine that runs the active
workflows on your GitHub issues with real Claude agents and check scripts, a kanban board per workflow, and one
UI and engine for every local repo you register. Specs: [`docs/phase1.md`](docs/phase1.md) (editor),
[`docs/phase2.md`](docs/phase2.md) (runtime), [`docs/multirepo.md`](docs/multirepo.md) (multi-repo),
[`docs/workflows.md`](docs/workflows.md) (workflows, versions, claims), [`docs/smoke.md`](docs/smoke.md) (smoke runner against prod),
[`docs/self-update.md`](docs/self-update.md) (self-update: pull merged `main`, rebuild, restart when idle),
[`docs/service.md`](docs/service.md) (run mifal in the background as a macOS launchd service, without --reload),
[`docs/dashboard.md`](docs/dashboard.md) (the cross-repo dashboard: API and page),
[`docs/attention.md`](docs/attention.md) (the attention list: everything that waits for the owner, one API),
[`docs/states.md`](docs/states.md) (what state a run and a ticket are in: the named questions, `ticket_state()` and its truth table),
[`docs/navigation.md`](docs/navigation.md) (the header, the More menu, the phone tab bar and the palette: one nav definition),
[`docs/chat.md`](docs/chat.md) (drive mifal from a Telegram chat; add other chat services),
[`docs/research-workflow.md`](docs/research-workflow.md) (deep research: a planner, Einstein or Opus agents, a research document, no PR),
[`docs/workflows.md`](docs/workflows.md#release-workflow) (the `release` workflow: a CHANGELOG entry for a tag, then the GitHub release).
[`docs/prod.md`](docs/prod.md) (production verify: the local `.mifal/prod/` deploy script, the Production settings section, agent isolation),
[`docs/skills.md`](docs/skills.md) (the skills library: import from GitHub or this machine, pinned snapshots, agent summary, where each skill is active, and manual updates with a diff, versions and rollback, usage and cost),
[`docs/ci.md`](docs/ci.md) and [`docs/flaky-tests.md`](docs/flaky-tests.md) (CI jobs, the in-job retry, the flaky-test registry, quarantine and fix tickets),
[`docs/cli.md`](docs/cli.md) (shell completion for zsh and fish, `board`, `triage` and `merged` commands, the full-screen `mifal tui`),
[`docs/daily.md`](docs/daily.md) (the per-repo daily stand-up: a scrum-master agent, reports, summary and action items),
[`docs/site.md`](docs/site.md) (the static homepage in `public/` and how to refresh its screenshots).

## Install

Ask Claude Code to do it:

```text
Install mifal for me: follow https://barakbl.github.io/mifal/agents/install.md
```

Or by hand. Requires [uv](https://docs.astral.sh/uv/), Node 20+ and npm.

```sh
git clone https://github.com/barakbl/mifal.git && cd mifal
scripts/install.sh            # builds the web UI, syncs the server, writes ~/.local/bin/mifal
```

The `mifal` command is a thin wrapper that runs the code in this clone (`MIFAL_BIN_DIR` changes the target
folder; make sure it is on your `PATH`). One install manages many repos: the registry and global settings live in
`~/.mifal/` (`$MIFAL_HOME` or `--home` override), and each repo keeps its own `<repo>/.mifal/`. The installer never
touches `~/.mifal`. Old layouts (a phase-2 install, `factories/`) are no longer migrated; see [docs/history.md](docs/history.md).

## Usage

```sh
mifal repo add ~/dev/my-project      # register a repo; seeds .mifal/ and queues the explorer (real agent run,
                                     # it starts with the next `mifal serve` / `mifal run`; a running UI picks the
                                     # new repo up within 30 s)
mifal repo add ~/dev/other --no-explore --id other --name "Other"
mifal repo list                      # id, name, state, github, path
mifal repo rename other other-app
mifal repo remove other-app          # unregisters only; files stay
mifal serve --open                   # every repo in one UI (host/port from global settings, default 127.0.0.1:8765)
mifal service install                # keep it running in the background (macOS launchd); see docs/service.md
mifal service status | logs | restart | stop | uninstall
mifal run                            # headless engine for all repos; --repo ID (repeatable) selects some
mifal run --repo my-project --once   # process the queue, then exit (progress lines are prefixed with the repo id;
                                     # paused repos are skipped)
mifal doctor [--repo ID]             # machine checks (git, gh, Claude), plus the repo's checks with --repo
mifal board show                     # the cards of a board; `mifal triage list`, `mifal merged`, `mifal tui`: docs/cli.md
mifal issue watch 12                 # follow the run behind card #12 (needs `mifal serve`); see docs/cli-runs.md
mifal version
```

To watch and drive a card's run from Claude Code (answer its review questions, approve, cancel, retry), install the
plugin: `/plugin install mifal@mifal`. See [docs/cli-runs.md](docs/cli-runs.md).

Run actions (run header and the board card's ⋯ menu): answer a User review, cancel, retry from scratch, resume from
the failed step, and **Rerun reviews**. The last redoes only the reviewers of a run with an open PR, on the PR
branch as it is now (hand-pushed commits included), without re-planning or re-coding; it posts a "Reviews (rerun)"
comment and changes no labels. See [docs/phase2.md](docs/phase2.md).

Needs `git`, an authenticated `gh` (`gh auth login`) and Claude credentials for the Agent SDK. A repo must be a
git top level; GitHub is detected from `origin` (connect it later in the repo's settings when missing).

## Develop

```sh
scripts/dev.sh
```

Runs the API on `127.0.0.1:8765` (auto-reload) and the Vite dev server on <http://localhost:5173> (with `/api`
proxied) against a throwaway home, `.sandbox-home/`, with the repo `.sandbox/` registered (`MIFAL_PROJECT=<dir>`
registers another folder instead). Ctrl+C stops both. Dev never touches `~/.mifal`: `dev.sh` refuses it
(use `mifal service`, see [docs/service.md](docs/service.md)) unless you pass `--allow-real-home`.

- **Fake mode.** `scripts/dev.sh --fake` uses `.sandbox-fake-home/` with two sample git repos (`.sandbox-fake/`
  and `.sandbox-fake-2/`), each with its own bare origin and fake GitHub (ten issues, different slugs) and
  scripted fake agents. No network, no cost; it is the same setup the Playwright e2e uses.
- **Runtime.** The engine watches the GitHub issues of each repo, runs each Ready issue on the **active version of
  the workflow that claims it**, in its own git worktree with real Claude agents and check scripts, and opens a PR.
  All workflows of a repo share its concurrency cap, and all repos share a global one. Design: `docs/phase2.md`,
  `docs/multirepo.md`, `docs/workflows.md`.
- **Get issues onto a board.** Adding a repo activates its seeded `default` workflow (plan, code, checks,
  reviews), so its board works right away. Drag an issue from Backlog to Ready on a workflow's board (or add the
  `mifal:ready` label on GitHub). The issue is then *claimed* by that workflow (GitHub label `mifal:wf:<id>`) until
  it closes or you return it to the backlog or move it to another workflow. Click a card for the timeline, traces,
  diffs and verdicts.
- **Versions.** The editor autosaves a draft; *Publish* writes the next immutable version (optionally activating
  it). Runs keep the version they were queued on. Deactivating a workflow drains it: running runs finish, queued
  ones are cancelled and their issues go back to the backlog.
- **Explore.** A read-only explorer agent inspects the repo and writes `.mifal/context/repo.md`, check scripts,
  tailored agents and a new, inactive workflow. It is never activated for you: review it, then activate.
- **What gets written.** `<repo>/.mifal/runtime/` (runs, worktrees, traces; git-ignored), `context/`, `checks/`,
  `agents/`, `workflows/`, `config.yaml`. Commit the rest to share workflows with your team. `.mifal/prod/` is the operator's local production setup (git-excluded, not accessible to agents); see docs/prod.md.
- **Live smoke test.** `scripts/make-playground.sh [owner]` creates the private repo `<owner>/mifal-playground`
  with a small Node app, registers `~/dev/mifal-playground` in your real mifal home and files three issues.
  `scripts/smoke-live.sh [clone] [issue]` labels one issue ready, runs `mifal run --repo <id> --once` and prints
  the run folder and PR URL. It uses real Claude calls and costs money.

## Layout

```
docs/              specifications (phase1.md editor, phase2.md runtime, multirepo.md, workflows.md)
server/            Python package `mifal` (uv, FastAPI, SQLModel, typer CLI, pytest)
web/               React + Vite + TypeScript + Tailwind + shadcn/ui + React Flow
web/e2e/           Playwright end-to-end tests
scripts/           dev.sh, build.sh, install.sh
```

Per repo, mifal keeps its state under `<repo>/.mifal/` (`config.yaml`, `mifal.db`, `agents/`, `checks/`,
`workflows/<id>/` with `workflow.yaml`, `versions/v<N>.yaml` and the editor's `.draft.yaml`); the repo registry,
global settings, workflow types and the skills library live in `~/.mifal/mifal.db` (skill snapshots in
`~/.mifal/skills/`, see [docs/skills.md](docs/skills.md)).

The server's pydantic models live in the package `server/src/mifal/schemas/`, one module per feature (`workflow`, `runs`,
`board`, `repos`, `settings`, `chat`, `skills`, ...; `common` holds the shared base types). A new model goes into the
module of its feature and is added to `schemas/__init__.py` and its `__all__`, which only re-export. Import from
`mifal.schemas`, not from a submodule.

### Old layouts

The migrations from phase-2 installs and phase-3 factories were removed. A repo that still has the old layout is
refused with one sentence that names the last version that can migrate it. See [docs/history.md](docs/history.md).

## Testing

```sh
cd server && uv run pytest                 # API + unit tests
cd web && npm test                         # vitest
cd web && npx playwright install chromium # once
cd web && npx playwright test              # e2e (desktop-chromium + mobile)
```

The e2e run builds the UI and boots an isolated backend on port 8790 against a throwaway home with two
repos in the system temp dir. The HTML report lands in `web/playwright-report/`.

## Roadmap

1. **Phase 1** - factory graph editor, FastAPI + SQLite, `mifal serve`, tests.
2. **Phase 2** - runtime: GitHub issue ingestion, explorer agent, executing agents and checks, kanban board, PRs.
3. **Phase 3** - multi-repo: one install and UI for every local repo, global settings and run cap, factory import.
4. **Phase 4** - workflows: many per repo, immutable versions + draft, one board per active workflow, issue
   claims, global workflow types.
