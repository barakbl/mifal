# Smoke runner

`mifal smoke` checks a deployed service from this machine: the main API responses, headless happy flows and the extra tests a ticket brings. It is runtime code (`server/src/mifal/smoke/`, `run_smoke()`), not an agent tool. Agents get no browser. Prod verify (docs/prod.md) calls `run_smoke()` after every deploy and sets `files.smoke = "smoke.json"` on the step.

```
mifal smoke --repo <id> [--ticket <n>] [--toggle <name>] [--out <dir>] [--json]
```

Exit code 0 means every check passed, 1 means a failure or an error. Without `--out` the result goes to `<repo>/.mifal/runtime/smoke/<time>/`. The runtime passes the step folder instead.

## Repo format

| File | What it is |
|---|---|
| `.mifal/prod.yaml` (or `prod.yaml` at the repo root) | Where the service lives. |
| `smoke/api.yaml` | API checks. |
| `smoke/flows/*.spec.ts` | Playwright flows, run in every pass. |
| `smoke/tickets/<n>.spec.ts` | Tests the Coder writes for ticket `n`, run in the feature pass only. |

### prod.yaml

```yaml
url: https://app.example.com         # the only origin the runner talks to
smoke_token_env: MIFAL_SMOKE_TOKEN   # env var holding the smoke token (or smoke_token: ...)
session_path: /__mifal/session       # POST with the token, answers with a session cookie
toggle_path: /__mifal/toggles/{name} # GET -> {"state": "off"}, PUT {"state": "testers"}
timeout_s: 15                        # per API request
test_timeout_s: 30                   # per flow test
flow_timeout_s: 300                  # whole flow run of one pass, then the process is killed
```

The session and toggle endpoints follow the contract of #115. If it changes, only `smoke/config.py` and `smoke/toggle.py` change.

### api.yaml

A list of checks (or `checks: [...]`):

```yaml
- name: health               # optional, default "GET /path"
  method: GET                # default GET
  path: /api/health
  status: 200                # default 200
  json_keys: [status]        # JSON keys that must exist
  json_paths: {"$.version.n": 1, "items[0].id": 7}   # values that must match
  max_latency_ms: 500
  auth: none                 # none | api_token (Bearer token) | session (cookie)
```

Paths support `a.b`, `$.a.b[0]` and `["key"]`.

### Flows and ticket tests

Specs are TypeScript files that import from `@mifal/smoke` (`@playwright/test` resolves to the same module):

```ts
import { test, expect } from "@mifal/smoke";

test("checkout", async ({ page, baseURL, toggle }) => {
  await page.goto("/shop");
  await expect(page.locator("#cart")).toBeVisible();
});
```

Fixtures: `page` (already signed in), `context`, `request`, `baseURL` (from prod.yaml) and `toggle` (`{name, state}` for this pass, or `null`). Use only these. `expect` supports `toBe`, `toEqual`, `toContain`, `toMatch`, `toBeTruthy`, `toBeFalsy` and, for locators and pages, `toBeVisible`, `toBeHidden`, `toHaveText`, `toContainText`, `toHaveURL`, `toHaveTitle`, `toHaveCount`, all with `.not`. Also `test.describe` and `test.skip`.

TypeScript runs by type stripping (Node's native support): use erasable syntax only (no `enum` or parameter properties).

## Getting a suite

Verify only runs what the repo has. Without `smoke/` it falls back to `GET /` and "coverage is minimal". The **Smoke tests**
card in Settings → Production (feature toggle `mifal-181-smoke-card`, the global setting `smoke_card`, Off by default) shows
the state and gets you a suite. It reads `smoke/` from the repo's **default branch** every time:

| State | Meaning |
|---|---|
| None | no `smoke/`: verify only checks `GET /`. Shows **Create smoke tests**. |
| Suite | N API checks (`api.yaml`), N flows (`flows/*.spec.ts`), N ticket specs, and the last run (the newest verify or manual run: when, pass and fail counts, a link to its Smoke tab). **Add more** opens another ticket. |
| Invalid | `api.yaml` does not parse, or a spec uses a fixture outside `page`, `context`, `request`, `baseURL`, `toggle`. Shows the loader's error. |

The card also warns when `prod.yaml` has no URL, since smoke needs it.

**Create smoke tests** opens one ticket on the default workflow, in Ready, with the marker `<!-- mifal:smoke-setup -->` and
the label `mifal:toggle:no`. It asks the agents to read the repo's routes and main pages and write `smoke/api.yaml` (a
health check, the 3-8 most important read endpoints, `session` checks when the repo has the smoke session) and 2-4
`smoke/flows/*.spec.ts` (the main happy paths). Clicking again while that ticket is open does not open a second one.

**Read-only against prod.** No flow or check may create, change or delete real data. Anything that has to write uses the
smoke user's own data and says so. The ticket also asks for a **dry run before merge**: `mifal smoke --repo <id>` against
prod, with the result in the PR body; a failing check is fixed or explained before review passes.

**Run smoke now** runs the suite once against prod in the background (no toggle, one `single` pass, the default branch's
files). The report (`smoke.json` and the artifacts) is kept under `runtime/smoke/<id>/` in the repo's mifal state folder.
One run at a time per repo, and never while a deploy or a verify run is in progress (409).

API (`/api/repos/{repo}/prod`): `GET /smoke`, `POST /smoke/setup`, `POST /smoke/run`, `GET /smoke/runs/{id}` and
`GET /smoke/runs/{id}/files/{path}` (`smoke.json` and artifacts). All answer 404 while the toggle is Off.

## How it runs

- API checks run in Python (httpx).
- Flows run with the **Node and `playwright-core` bundled in the Python `playwright` package**, through a small harness (`smoke/node/harness.mjs`). The service needs no Node. The wheel does not bundle `@playwright/test`, so the harness has its own `test` and `expect`. Chromium comes from `python -m playwright install chromium` (once per machine).
- Authenticated context: `POST /__mifal/session` with the smoke token. The cookie is used for `session` checks and as the browser's storage state.
- Toggle: with `--toggle` the runner reads the previous state, sets the target and, in a `finally`, restores the previous state, also after a crash or Ctrl-C. A failed restore is reported as an error in the report and logged loudly.

### Passes

| Case | Passes |
|---|---|
| `--toggle` | **base**: all API checks and flows with the toggle Off. **feature**: the same plus `smoke/tickets/<n>.spec.ts` (when `--ticket`) with the toggle on Testers. |
| no toggle | one pass, `single`, with everything (and the ticket spec if `--ticket`). |

### Safety

- Every request, in Python and in the browser, goes only to the origin of `url`. A redirect to another origin is refused. The browser aborts foreign requests and fails the test.
- Specs run in Node with the permission model (`--permission`): they can read only the spec tree, the harness, `playwright-core` and the Playwright browsers folder, write only the temp and artifact folders, and Node itself has no network access. `HOME` is replaced by a temp dir. Child processes are allowed because Playwright must start Chromium, so a spec can still spawn a process: treat specs as trusted code. If the Chromium launch is denied on your Node version, flows report an error.
- The `--toggle` name may only use letters, digits, `.`, `_` and `-`.
- `none` and `api_token` API checks never send the session cookie; only `session` checks do.
- Secrets (the smoke token, session cookie values, env secrets, token-shaped strings) are redacted in the report, the HARs and the trace archives. Response bodies stored under `resources/` in a trace are not rewritten, so a page that echoes a secret keeps it there.

### Missing `smoke/`

Only the default check runs (`GET /` returns 2xx or 3xx) and the report warns that coverage is minimal.

## Result model

`smoke.json` in the output (step) folder:

- `passes[]`: `name` (`base`, `feature`, `single`), `toggle`, `toggle_state`, `summary`, `results[]`.
- `results[]`: `kind` (`api`, `flow`, `ticket`), `name`, `status` (`pass`, `fail`, `error`, `timeout`, `skipped`), `duration_ms`, `error`, `artifacts` (`screenshot`, `trace`, `har`; only for failed flows).
- `summary`, `warnings`, `errors` for the whole run.

Artifacts are `artifacts/<pass>/<check>/{screenshot.png,trace.zip,har.json}`. The run page shows them in the **Smoke** tab of the step (the step record lists `files.smoke`). The API serves `smoke.json` and these artifact paths only. Open a trace with `npx playwright show-trace trace.zip` or at <https://trace.playwright.dev>.

## Tests

`server/tests/test_smoke.py` runs everything against a fake service on a random local port (`smoke_fake_service.py`). The browser tests are skipped when the driver or Chromium is missing.
