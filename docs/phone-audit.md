# Phone audit

An automatic check of every page of the app on a phone (issue #735). Phone quality used to be checked by hand, after the
fact; now every web PR visits every route and shows what it looks like.

## What it does

`web/e2e/phone-audit.spec.ts` (the Playwright project `phone-audit`) visits each route of `web/e2e/phone-routes.json` at
**360 x 780, 390 x 844 and 768 x 1024**, in **light and dark**, against the throwaway e2e server (fake GitHub and agents) with
seeded data (`web/e2e/phone-seed.ts`: cards in several columns, finished runs, a long Daily transcript, long titles; issues 70-89 of
`alpha` belong to the audit). Per page, size and theme it checks (`web/e2e/phone-audit-rules.ts`):

| rule | meaning |
|---|---|
| `sideways-scroll` | `scrollWidth > clientWidth`, or content cut off by an `overflow: hidden` ancestor; names the widest elements |
| `touch-target` | a visible control under 44 x 44 px (touch sizes: all three, 768 px too, set up with `hasTouch` so a touch tablet gets the rule; `TARGET_ALLOW` is the short allowlist, each with a reason; at 768 px some controls are still under 44 px and are listed in `phone-audit-known.json` with ticket 807: settings switch rows, canvas edge labels that scale with the editor zoom, and a few links) |
| `clipped-text` | text cut by `overflow: hidden` without an ellipsis, a `title`/`data-hint`, or an expand control |
| `tab-bar` | the bottom tab bar is visible where the route has one (below 768 px) and absent where it should not be |
| `console-error` | a console error or uncaught exception (`CONSOLE_IGNORE` lists the few ignored, with reasons) |
| `load` | the page answered 5xx |

It writes, to `web/e2e/__phone__/` (git-ignored): one screenshot per page, size and theme (`<area>/<route>-<w>-<theme>.png`),
`report.json`, `areas.md` (violations per area) and `contact-sheet.html` (every screenshot on one page, grouped by area and route).
Paths are relative, so the folder opens from a downloaded artifact.

## Known failures (the ratchet)

Today's main has many violations, so `web/e2e/phone-audit-known.json` lists them (`route`, `size`/`theme` or `*`, `rule`, reason, ticket).
A violation **not** in the list fails the test and names `page | size | theme | rule`. A listed entry that no longer happens fails the
run ("remove it"), so a fix ticket (#729 sideways scroll, #732 touch targets, the area design tickets) must delete its entries. The audit
is the proof that the fix works.

## Adding a route

Add it to `web/e2e/phone-routes.json` (`pattern` as in `App.tsx`, a concrete `url`, `area`, `tabBar`, `featureDirs`). The vitest guard
`web/src/phone-routes.test.ts` reads the router and fails naming a route that is missing (or one that is gone).
`featureDirs` map a changed file to the pages it touches (see "Reviewers").

## Run it

- `cd web && npx playwright test --project=phone-audit` (builds the app, boots the e2e server on `PHONE_AUDIT_PORT`, else the step's `MIFAL_PORT_BASE`, else 8790, docs/port-blocks.md; `E2E_REUSE=1` reuses one).
- `mifal phone-audit [--route PATTERN ...] [--url URL] [--no-open] [--json] [--web-dir DIR] [--out DIR] [--sizes 360,390] [--themes light,dark]`: runs the same, prints the failures and opens the
  contact sheet. With `--url` it audits a running app (for example `http://127.0.0.1:4995`): no seed, no known list, it only reports.
- Exit code 1 when there are new failures.

## CI

The `phone-audit` job (`.github/workflows/ci.yml`) runs on pull requests that change `web/`, in under 15 minutes. It uploads the folder as
the artifact `phone-audit` and comments on the PR with the new failures and the artifact link (one comment marked `<!-- mifal:phone-audit -->`, edited on each push). It is `continue-on-error` and in
`merge_manager.OPTIONAL_CHECKS`: it does not block a merge at first. To make it required once the known list is short, add it to the `needs`
of the `test` job (like `stability`, `docs/ci.md`) and remove it from `OPTIONAL_CHECKS`.

## Reviewers

The UI and UX reviewers' brief (`agent-ui.md`, `agent-ux.md` and the combined `agent-ui-ux.md`; the list is `phone_audit.UI_REVIEWERS`) has a `## Phone audit` section when the diff touches a feature folder of a route (`featureDirs` in
`web/e2e/phone-routes.json`): the images of those pages at 360 and 390 px, light and dark, `before` and `after`
(`<run>/phone-audit/before|after/<area>/<route>-<w>-<theme>.png`), then the audit's violations on those pages (the first 10) and a line
`Not shot: <route> (<reason>)` for each route that has no shots. A reviewer opens the images with the Read tool. When no shots exist the
section says so in one line and names `mifal phone-audit --route <pattern>`; the reviewer then says that the layout was not checked in a
browser.

**Reading the images (#1284).** The step of a UI or UX reviewer may read `<run>/phone-audit/before` and `<run>/phone-audit/after` of its own
run, the same way the Spec review reads `spec-shots` (#1255): only these two folders, not `phone-audit/` itself, the rest of the run
folder or another run. The Code review gets neither. The section tells the reviewer to open the "after" images of the pages the diff
changes before it judges the layout, to name in its summary which ones it opened, and to say so when one cannot be opened. mifal counts
the Read calls on the two folders in the step's trace and writes `phone-opened.json` in the step folder (`listed`, `opened`, `refused`,
`refused_paths`), with an info event; a refused image also logs a warning and adds a warning event. A review is never failed for it.

**Who makes the shots (#750).** The engine does, right before it builds the brief of a UI or UX reviewer (`runtime/phone_shots.py`,
`ensure_shots`; one run at a time per run, so the two reviewers share one pass):

- **before**: the run's base (`base_sha`, the merge base with `origin/<base>`), once per run and route, kept across rounds. The base is a
  detached `git worktree` under `<run>/phone-audit/base-wt` (removed afterwards) with this checkout's `web/e2e/`, `playwright.config.ts`
  and `node_modules` (a symlink), because the base may predate the audit. When `web/package-lock.json` differs between the base and HEAD the
  before side is skipped (`before: dependencies changed`).
- **after**: HEAD, before each round of UI/UX review, only when files under `web/` changed since the last after-shots or a new route is
  touched. The `after/` folder is replaced.
- Nothing runs for a diff that touches no mapped folder (no shots, no time) nor when `phone_audit_max_routes` is 0, nor in fake mode (a
  fake factory starts no browser). A second round without a web change reuses the shots.
- It runs `mifal phone-audit`'s audit (the e2e server with fake GitHub and agents, the seed) once per side, with all the routes in one
  Playwright run, so the web app is built once per side: `--route <pattern>` per touched route, `--sizes 360,390`, `--themes light,dark`,
  `--out <folder>`. With `--out` the audit uses its own free port and a scratch e2e home (so runs and the e2e suite do not collide), skips
  the toggles server, and runs `uv` in the python environment that runs mifal (`UV_NO_SYNC`). Env of the audit: `PHONE_AUDIT_OUT`,
  `PHONE_AUDIT_SIZES`, `PHONE_AUDIT_THEMES`, `PHONE_AUDIT_PORT`, `PHONE_AUDIT_ROOT`.
- **Limits** (repo settings `runtime.phone_audit_max_routes`, default 6, 0 = off; `runtime.phone_audit_timeout_s`, default 240; both in
  the repo's Settings page, "Engine"): at most that many routes per run, the rest named as `over the route limit`; the time limit is
  **per side** (the before and the after audit each get their own), and the process group is killed at it. A route that misses any of its
  four shots is named with `before: time limit` (or `after: ...`) and is not tried again until the web files change.
- It never fails a step: an error becomes a skipped route with its reason (`audit error: ...`, `web dependencies are not installed`) and a
  `warn` event; the run's event `Phone shots: before N route(s), after N, skipped N` records each pass.
- `<run>/phone-audit/state.json` (`PhoneState`) records the shas, the routes shot per side, the routes tried before, the skipped routes
  with reasons and the after violations. The brief and the run page read it.

**Image size.** `web/e2e/phone-shot.ts` writes a PNG when it is at most `PHONE_AUDIT_MAX_KB` (600); otherwise a JPEG (quality 60,
`<stem>.jpg`); otherwise, for a page longer than 4000 px, a JPEG of its top 4000 px (quality 40). Readers (`phone_audit.shot_file`, the
brief, the API) look for `.png` and then `.jpg`.

**The run page** shows the pairs in the step detail of the UI and UX review steps (`PhoneShots.tsx`): per route the before and the after
at the chosen width and theme, the violations and the skipped routes. API: `GET /api/runs/{ticket}/{seq}/phone-audit` (the pairs, as
paths under `phone-audit/`) and `GET /api/runs/{ticket}/{seq}/phone-audit/{side}/{path}` (one image; 404 outside the folder).

The seed reproduces the Daily "Since last daily" line with its `·` separators (`mockContent`, route `/r/:repo/daily`) and the Follow-ups page with its floating Ask button next to long items (route `/r/:repo/follow-ups`). Board and Knowledge overflow widths differ from the ticket's 674 and 600 px because the data differs; the audit still fails the same way on the same content. Run chips are covered by the run-page route.

The phone rules the audit enforces are in `docs/navigation.md` ("Phone rules").
