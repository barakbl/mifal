# mifal

**mifal** (מפעל, "factory") is a factory that builds and manages AI factories. A *factory* is a directed
graph (cycles allowed) that a GitHub issue flows through: agents do the work, deterministic checks validate
it, and outcomes (`done`, `pass`, `fail`) route the issue to the next step.

Phase 1 delivers the **factory graph editor** (desktop and mobile) and the minimal FastAPI + SQLite backend
behind it. Executing agents and checks comes in later phases. Full spec: [`docs/phase1.md`](docs/phase1.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/), Node 20+ and npm.

```sh
scripts/dev.sh
```

This seeds a sandbox project in `.sandbox/`, then runs the API on `127.0.0.1:8765` (auto-reload) and the Vite
dev server on <http://localhost:5173> (with `/api` proxied). Ctrl+C stops both.

## Install into a project

```sh
scripts/install-local.sh /path/to/project
uv run --project /path/to/project/.mifal/.core/server mifal ui --project /path/to/project
```

The script builds the UI, copies it and the server source into `<project>/.mifal/.core/`, and runs
`mifal init` (seeds agents, checks and a `default` template factory). It is idempotent.

## Runtime

The runtime watches the GitHub issues of the project's repo, runs the **active factory** on each Ready issue in
its own git worktree with real Claude agents and check scripts, and opens a PR. Design: `docs/phase2.md`.

```bash
scripts/install-local.sh ~/dev/my-project     # copies mifal into <project>/.mifal and writes the launcher
cd ~/dev/my-project
.mifal/mifal ui                                # board, factories, settings at http://127.0.0.1:8765
.mifal/mifal run --once                        # headless: process the queue, then exit
```

Needs `git`, an authenticated `gh` (`gh auth login`) and Claude credentials for the Agent SDK.

- **Get issues onto the board.** Open the UI; the first time, choose **Explore this repo** (recommended) or
  **Use the default template**. Then drag an issue from Backlog to Ready (or add the `mifal:ready` label on
  GitHub). The board follows the run live; click a card for the timeline, traces, diffs and verdicts.
- **Explore.** A read-only explorer agent inspects the repo and writes `.mifal/context/repo.md`, check scripts
  `checks/<repo>-test.sh` (and lint/typecheck), tailored agents `agents/agent-<role>-<repo>.md`, and a new factory
  `<repo>` saved as a draft. It is never activated for you: review it in the editor, save, then activate.
- **What gets written.** `.mifal/runtime/` (runs, worktrees, traces; git-ignored), `.mifal/context/`,
  `.mifal/checks/`, `.mifal/agents/`, `.mifal/factories/`. `mifal init` also writes `.mifal/.gitignore`
  (`runtime/`, `.core/`, `mifal.db*`, factory drafts). Commit the rest to share factories with your team.
- **Dev fake mode.** `scripts/dev.sh --fake` boots the API + web against `.sandbox-fake/`: a sample git repo with
  a bare origin, a fake GitHub with ten issues and scripted fake agents. No network, no cost; it is the same
  setup the Playwright e2e uses. `MIFAL_PROJECT=<dir> scripts/dev.sh` points the normal dev server at another
  project (default `.sandbox/`).
- **Live smoke test.** `scripts/make-playground.sh [owner]` creates the private repo `<owner>/mifal-playground`
  (default owner `barakbl`) with a small Node app, installs mifal into `~/dev/mifal-playground` and files three
  issues. `scripts/smoke-live.sh [clone] [issue]` labels one issue ready, runs `mifal run --once` and prints the
  run folder and PR URL (exit code is non-zero on failure). It uses real Claude calls and costs money.

## Layout

```
docs/phase1.md     specification
server/            Python package `mifal` (uv, FastAPI, SQLModel, typer CLI, pytest)
web/               React + Vite + TypeScript + Tailwind + shadcn/ui + React Flow
web/e2e/           Playwright end-to-end tests
scripts/           dev.sh, build.sh, install-local.sh
```

Per project, mifal keeps its state under `<project>/.mifal/` (`config.yaml`, `mifal.db`, `agents/`,
`checks/`, `factories/<name>/factory.yaml`).

## Testing

```sh
cd server && uv run pytest                 # API + unit tests
cd web && npm test                         # vitest
cd web && npx playwright install chromium # once
cd web && npx playwright test              # e2e (desktop-chromium + mobile)
```

The e2e run builds the UI and boots an isolated backend on port 8790 against a throwaway project in the
system temp dir. The HTML report lands in `web/playwright-report/`.

## Roadmap

1. **Phase 1** - factory graph editor, FastAPI + SQLite, `mifal init|ui`, local install, tests.
2. **Phase 2** - explorer agent, executing agents and checks, recording `check_runs`.
3. **Phase 3** - GitHub issue ingestion and label-driven transitions.
4. **Phase 4** - kanban board, `curl | sh` installer, active-version tracking.
