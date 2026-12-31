# Own ports and temp folder for every step (#1348)

Browser tests start an app on a port and write to a temp folder. When two runs do that at once (three web tickets on one
night, all on 8790), one test meets the other's server, or wipes the other's folder. So every step that can start an
app gets its own block of ports and its own temp folder, in two environment variables:

| Variable | What |
|---|---|
| `MIFAL_PORT_BASE` | the first port of a block of 10 free ports (`BASE` .. `BASE + 9`), on `127.0.0.1` |
| `MIFAL_TEST_TMP` | an empty folder only this step uses |

They are set for **agent steps** (the Coder, the reviewers, ...), **check scripts**, the **design screenshots** of Run
tests, and the **tests of the merge stage** (also after a restack or retarget, the baseline of the base commit and the
integration checks). They are for every repo, not only mifal: any repo with a dev server has the same problem. The
Coder's brief says so in one line, so it has nothing to set by hand.

## How a block is chosen

- Block `i` is the ports `21000 + 10 i` .. `21009 + 10 i` (1000 blocks). Each has a lock file
  `<mifal home>/locks/port-blocks/<i>.lock`, taken with `flock`; holding it is holding the block. Two steps that run at
  the same time never get the same block, also in different repos (they share the home).
- A block is skipped when a port of it is in use on this machine, or when it holds mifal's own port (8765, `MIFAL_PORT`).
- The folder is `<mifal home>/tmp/port-block-<i>/`, empty when the step starts.
- Parallel steps of one run (two reviewers) each get their own block.

## When it is given back

When the step ends, fails or is cancelled, the lock is released and the folder removed. The lock belongs to the process
(`flock`), so when mifal stops, restarts or dies the blocks are free at once; the engine's temp sweep removes the folders
a stopped mifal left behind (a folder whose block a live step holds stays).

## No block is free

The step starts **without** the two variables and an event says so (`No free port block: <step> starts without
MIFAL_PORT_BASE and MIFAL_TEST_TMP`). It does not fail; a repo's config falls back to its own default port.

## In your repo

Read them with a fallback, so the same config works on a laptop and under mifal:

```ts
// playwright.config.ts
import { defineConfig } from '@playwright/test'
import path from 'node:path'

const port = Number(process.env.MIFAL_PORT_BASE ?? 3000) // the app; MIFAL_PORT_BASE + 1 .. + 9 are yours too
const tmp = process.env.MIFAL_TEST_TMP ?? path.join(process.cwd(), '.tmp') // databases, uploads, screenshots

export default defineConfig({
  // mifal sets PLAYWRIGHT_WORKERS to this step's share of the machine; a worker count of your own wins
  workers: Number(process.env.PLAYWRIGHT_WORKERS) || undefined,
  use: { baseURL: `http://127.0.0.1:${port}` },
  webServer: {
    command: `npm run dev -- --port ${port}`,
    url: `http://127.0.0.1:${port}`,
    env: { DATABASE_URL: `sqlite:///${tmp}/test.db` },
    reuseExistingServer: false, // the port is this step's own: whatever listens there is not yours
  },
})
```

Then `npx playwright test` works as it is under mifal, and the same command still works without the variables.
Never set a fixed port (3000, 8790, ...) by hand in a step: that is the collision this removes.

## Playwright workers

With free ports, seven runs could each start three browsers. A step also gets `PLAYWRIGHT_WORKERS`, the same share
as `PYTEST_XDIST_AUTO_NUM_WORKERS` and `VITEST_MAX_WORKERS` (`check_slots.worker_env`, docs/ci.md): a value in the repo's
env or in mifal's own environment wins. Playwright reads workers only from its config or the command line, so the
config reads the variable (the example above). The design screenshots still wait for a check slot.

## mifal's own browser tests

`web/e2e/e2e-config.ts` (used by `web/e2e/global-setup.ts`): the app port is `PHONE_AUDIT_PORT`, then
`MIFAL_PORT_BASE`, then 8790; the fake toggle service takes `E2E_TOGGLES_PORT` or the next port (8791 by default).
The root folder is `PHONE_AUDIT_ROOT`, or `mifal-e2e-multi` in `MIFAL_TEST_TMP`, or in the OS temp dir; the toggle
database is always inside it (`toggles/toggles.db`). `web/src/test/e2e-config.test.ts` runs it with two environments.

## The design screenshots

A failed design spec does not fail Run tests (the screenshots only prove the requirement). The step summary names the
failed spec files, at most 3, then "and N more": `Design screenshots: 2 shots from 4 specs; failed: e2e/a.spec.ts, e2e/b.spec.ts`
(`failed: a, b, c and 2 more` from five). CI may not run that spec (in this repo it runs only the `phone-audit`
project), so the summary does not say it does.

## The wall closes mifal's own ports

The wall around agents' programs (`docs/security.md`) closes mifal's own ports (8765, 8443, `MIFAL_PORT`, the saved port and the
port in `server.json`) on every address, by number. A port block never hands out one of them, and a test server that picked one
for itself could not be reached from inside the wall. The step's block folder (`<home>/tmp/port-block-N`, `MIFAL_TEST_TMP`) is
opened again inside the closed mifal home.
