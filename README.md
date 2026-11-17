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
