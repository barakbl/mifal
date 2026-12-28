# Phone audit

An automatic check of every page of the app on a phone (issue #735). Phone quality used to be checked by hand, after the
fact; now every web PR visits every route and shows what it looks like. Since #1376 the check is **required**: a failed audit fails `test`, and mifal's merge waits for it (see "CI").

## What it does

`web/e2e/phone-audit.spec.ts` visits each route of `web/e2e/phone-routes.json` at six sizes, in **light and dark**.
Each size runs in its own engine:

| size | width x height | engine (Playwright project) |
|---|---|---|
| `360` | 360 x 780 | Chromium (`phone-audit`) |
| `390` | 390 x 844 (iPhone 13) | Chromium |
| `768` | 768 x 1024 (a touch tablet) | Chromium |
| `iphone-closed` | 466 x 678 (iPhone Duo folded) | **WebKit**, Safari's engine (`phone-audit-webkit`) |
| `iphone-open` | 951 x 669 (unfolded: wider than `md`, so the desktop header comes with touch sizes) | WebKit |
| `iphone-open-portrait` | 669 x 951 (unfolded and turned) | WebKit |

All six have touch (`hasTouch`). The iPhone sizes were measured on real screenshots (3x). The spec skips a size in the other engine
(`test.skip` on `browserName`), so a run of both projects visits each size once. WebKit needs `cd web && npx playwright install webkit`.
It runs against the throwaway e2e server (fake GitHub and agents) with
seeded data (`web/e2e/phone-seed.ts`: cards in several columns, finished runs, a long Daily transcript, long titles; issues 70-89 of
`alpha` belong to the audit). Per page, size and theme it checks (`web/e2e/phone-audit-rules.ts`; the in-page layout rules `off-center`, `overlap`, `popup-outside` and `safe-area` live in `server/src/mifal/layout_rules/rules.mjs` and are imported from there, because Design Studio runs the same rules on its demos and on the built app, #1377; the iPhone sizes are in `layout_rules/sizes.json`, and a test fails when the audit's `SIZES`, `mifal.phone_audit` or the studio's shot sizes differ):

| rule | meaning |
|---|---|
| `sideways-scroll` | `scrollWidth > clientWidth`, or content cut off by an `overflow: hidden` ancestor; names the widest elements |
| `touch-target` | a visible control under 44 x 44 px (touch sizes: all six, 768 px too, set up with `hasTouch` so a touch tablet gets the rule; `TARGET_ALLOW` is the short allowlist, each with a reason). WebKit ignores `min-height` on a native `<select>`, so `index.css` sets the select's `height` on a coarse pointer. Edge chips of the editor canvas keep their size on screen on a touch screen (they do not shrink with the zoom) |
| `clipped-text` | text cut by `overflow: hidden` without an ellipsis, a `title`/`data-hint`, or an expand control |
| `tab-bar` | the bottom tab bar is visible where the route has one (below 768 px) and absent where it should not be |
| `console-error` | a console error or uncaught exception (`CONSOLE_IGNORE` lists the few ignored, with reasons) |
| `load` | the page answered 5xx |
| `off-center` | **iPhone sizes only.** The visible text or icon of a tab, button, pill or column title is 4 px or more off the middle of its box, or (a label beside an icon) off the middle of its row. Text only for screen readers (`sr-only`), hidden, `inert` and transparent elements do not count. Multi-line boxes (cards) have no single middle and are skipped. `data-center` marks a box no selector finds; a control marked `data-multi-row` (a text row above a bar) is skipped |
| `overlap` | **iPhone sizes only.** Two controls, neither inside the other and in the same layer (both in flow, or both fixed or sticky), overlap by more than 3 px in both directions; a control marked `data-overlay-control` (the card menu button, laid over its card on purpose) is skipped |
| `popup-outside` | **iPhone sizes only.** On every page the audit opens each menu, select and popover of the header, the board toolbar (and its "..." row) and the first card, waits until it has settled, and checks that it lies fully inside `visualViewport` (1 px slack), then presses Escape and waits for it to go |
| `popup-off-center` | **Open things** (below). A dialog (`dialog-content`, `alert-dialog-content`) is not in the middle: its middle must be the middle of the screen, or of the screen without the safe-area strips, with 4 px of slack. Sheets, drawers, menus and popovers hang on an edge or on their button and are not asked to be centred |
| `open-failed` | **Open things.** A button of an `opens` entry did not show, the click failed, or the popup it should open did not appear. Never a silent skip |
| `safe-area` | **iPhone sizes only.** The audit sets `--safe-top: 20px; --safe-right: 75px; --safe-bottom: 34px; --safe-left: 0` on `<html>` (Playwright's WebKit reports 0; the real phone has a status pill about 75 px from the right edge). No control of a fixed or sticky part, and none in the first screen, may lie in a reserved strip (the bottom strip is checked for fixed parts only) |

`popup-outside` also covers dialogs, sheets and drawers (they must lie inside `visualViewport`). `sideways-scroll` does not count what lies outside the screen inside the editor's pannable canvas (`.react-flow__viewport`). A sticky element with only a `top` offset (a side nav) is in the flow for `safe-area`: only fixed parts and sticky parts with a `bottom` offset (a save bar) are held to the bottom strip.

The layout rules use the **visible rectangle** of an element (clipped by every ancestor that is not `overflow: visible`). `touch-target`
counts an invisible 44 px hit area (an absolute `::after`, as `touch-target-inline` and a `Hint` on plain text make) as part of the target.
`web/e2e/phone-audit-selftest.spec.ts` (project `phone-audit-webkit-rules`, which the WebKit CI job runs with the audit; its failures go into `report.json` and turn `phone-audit` red; `mifal phone-audit` leaves it out) has one small page that breaks each new rule and one that does not (an icon button with an
`sr-only` label included).

**The fold test** (`web/e2e/phone-fold.spec.ts`, WebKit): for the header "More", the repo switcher and the tab bar's "More", open and
closed, at the top and scrolled down, the window goes closed, open, turned, closed. After each step no popup is left without its
visible trigger, and the menu opens inside the screen. It also checks that the five tabs of the bottom bar are straight (icons on one
line, labels on one line, none higher than the bar) and that the board toolbar does not overlap at 768, 951 and 1100 px.

**The Deploying column (#1497).** The board's `also` visits of "Deploy all merged" have `column: "deploying"` in `phone-routes.json`: the audit
brings that column into view first (its chip below 768 px, else the board's own scroll) and scrolls the block into view, so every shot
shows the block. The audit has no desktop size, so one more Chromium test, `desktop deploy block` (1280 x 800, light and dark, skipped when
sizes are filtered), saves the picture as `board/desktop-deploy-block-desktop-<theme>.png`; it makes no result file.

It writes, to `web/e2e/__phone__/` (git-ignored): one screenshot per page, size and theme (`<area>/<route>-<w>-<theme>.png`),
`report.json`, `areas.md` (violations per area) and `contact-sheet.html` (every screenshot on one page, grouped by area and route).
Paths are relative, so the folder opens from a downloaded artifact.

## Open things too (#1376)

A page is more than its first screen: the dialogs, sheets, drawers and menus that its main buttons open are audited like the page. Each
non-redirect route in `phone-routes.json` has either `opens` (a list) or `noOpens` (a reason: "the seed has no design project", "a native select");
`web/src/phone-routes.test.ts` fails on a route with neither. An entry:

```json
{ "label": "New ticket", "click": ["[data-testid=\"triage-new-ticket\"]"], "expect": "[role=\"dialog\"]", "below": 768 }
```

`click` is a list of Playwright locators clicked in order; `expect` is the popup's root (default: any dialog, sheet, drawer, menu or list);
`below` / `from` limit the entry to the widths where the button exists. For each entry and at **all six sizes** the spec loads the page again, sets the
safe area, clicks, waits for `expect` and for the popup to settle (no running animation, the same boxes for 3 frames), then checks inside the popup:
inside the screen, centred (dialogs), 44 px targets, no overlap, safe area on the iPhone sizes, no cut text. It saves a shot
`<route>-<size>-<theme>-<label>` (the contact sheet shows them under the page), presses Escape and waits for it to close. It only opens:
never submit or change anything. Every size runs with `prefers-reduced-motion`, so nothing moves while it is measured. The reviewers' shot pass
(`PHONE_AUDIT_OUT`) skips this pass to stay inside its time limit.

## Known failures (the ratchet)

`web/e2e/phone-audit-known.json` lists failures that are accepted for now (`route`, `size`/`theme` or `*`, `rule`, reason, ticket). **It is empty
since #1376** and the audit passes on every page at every size, in both themes and both engines. A violation not in the list fails the test and names
`page | size | theme | rule`; fix it in the component (a shared cause once, in `components/ui`), do not list it. A listed entry that no longer
happens fails the run ("remove it"). `TARGET_ALLOW` and `CONSOLE_IGNORE` are not a way to make a page pass: a new entry needs a reason about the
design (a canvas handle, a deliberate 404), not about the page. Counts can differ a little between WebKit on macOS and on Ubuntu; compare the first CI run.

## Adding a route

Add it to `web/e2e/phone-routes.json` (`pattern` as in `App.tsx`, a concrete `url`, `area`, `tabBar`, `featureDirs`). The vitest guard
`web/src/phone-routes.test.ts` reads the router and fails naming a route that is missing (or one that is gone).
`featureDirs` map a changed file to the pages it touches (see "Reviewers").

## Run it

- `cd web && npx playwright test --project=phone-audit --project=phone-audit-webkit` (Chromium and WebKit; `--reporter=line,./e2e/phone-audit-reporter.ts` also writes `report.json` and the contact sheet; builds the app, boots the e2e server on `PHONE_AUDIT_PORT`, else the step's `MIFAL_PORT_BASE`, else 8790, docs/port-blocks.md; `E2E_REUSE=1` reuses one).
- `mifal phone-audit [--route PATTERN ...] [--url URL] [--no-open] [--json] [--web-dir DIR] [--out DIR] [--sizes 360,iphone-open] [--themes light,dark]`: runs the same, prints the failures and opens the
  contact sheet. `--sizes` takes a width or a name (`iphone-closed` = 466, `iphone-open` = 951, `iphone-open-portrait` = 669). A size runs in its engine: Chromium sizes only start `phone-audit`, iPhone sizes `phone-audit-webkit`.
  When WebKit is not installed, asking for an iPhone size fails at once with `error: WebKit is not installed ... next: cd web && npx playwright install webkit` (exit 2); a plain run audits the Chromium sizes and prints one `warning:` line with the same command. With `--url` it audits a running app (for example `http://127.0.0.1:4995`): no seed, no known list, it only reports.
- Exit code 1 when there are new failures.

## CI

**Which pages (#1508).** The `changes` job of `ci.yml` chooses with `server/src/mifal/phone_audit_choice.py`, from the files of the pull request (`git diff --no-renames`), and writes the job outputs `audit` (`all`, `pages` or `none`), `audit_routes` and `audit_summary`. The parts get `audit_routes` as `PHONE_AUDIT_ROUTES`, which the spec already read. The pages are decided by `phone_audit.touched_routes()` with the `featureDirs` of `phone-routes.json`, the same rule as the review screenshots, not a second copy. First match wins, per file:

| A changed file | The audit |
|---|---|
| `web/e2e/phone*`, `server/src/mifal/layout_rules/`, `server/src/mifal/phone_audit*`, `scripts/phone_audit*`, `ci.yml` (the audit itself) | all pages |
| tests (`*.test.ts(x)`, `web/src/test/`, other `web/e2e/*.spec.ts`), `web/src/lib/api/types`, fixtures (`*fixtures*`, `testUtils`) the seed does not import, docs, files outside `web/` | ignored |
| a fixture that `web/e2e/phone-seed.ts` imports (read from the file) | its pages, like any source file |
| any other file under `web/` that a `featureDirs` entry claims | those pages, with all their views, sizes and themes |
| any other file under `web/` (menu, header, `components/ui`, `index.css`, `App.tsx`, `package.json`, an unclaimed feature folder) | all pages: when in doubt, all pages |

The pages win over the ignored: a PR with one page and its tests checks that page. Only ignored files: no audit; the parts are skipped, `phone-audit` still runs and is green (so is `test`), and its summary says why. A push to main has no audit (the pull request already had one). The nightly run and a manual run check all pages. Every run writes one line into the job summary of `phone-audit` and, for a PR, into the comment ("Checked: ..."): `4 of 68 views: /r/:repo/deploy`, `all pages: web/src/index.css changed`, `no audit: only tests, types or fixtures changed`. A feature folder that another page imports checks only the pages that claim it; the nightly run catches the rest.

**The night.** A red nightly audit opens ONE issue "Phone audit failed last night" (marker `<!-- phone-audit-night -->`, `scripts/phone_audit_night.py`, job `phone-audit-night-issue`) with the failing pages, updated on the next red night (a comment only when the list of pages changes) and closed on the next green one. It is not in `test`'s `needs`, and mifal ignores the checks of a `schedule` run for red main, so it does not pause merging.

The audit runs in four parallel jobs (a matrix, `fail-fast: false`): `phone-audit-run (chromium)` and WebKit in three parts, `phone-audit-run (webkit 1)`,
`(webkit 2)` and `(webkit 3)` (#1481). WebKit is the slowest check (25 to 35 minutes as one job), so it is split by size, one iPhone size per part (`PHONE_AUDIT_SIZES`: `iphone-closed`, `iphone-open`, `iphone-open-portrait`; the rules' self-test and the fold test run with part 1). Playwright's `--shard` is not used: it cuts the spec into chunks of its listed tests and would leave a part with no audit test, so no report. `web/src/phone-audit-shards.test.ts` lists the tests of an unsplit WebKit run and of each part in `ci.yml` and fails when the parts together are not exactly that list, or a part holds no audit test. Each part should end within 15 minutes and has a limit of 20 (Chromium keeps 40; it takes about 13). Each part uploads its folder as the artifact
`phone-audit-<chromium|webkit-1|webkit-2|webkit-3>`. The job **`phone-audit`** (the name the Spec review reads, one required check as before) downloads them all,
merges the reports into one (`phone-audit-report`, `phone_audit_comment.py --merge`), comments on the PR with the new failures of every part and the artifact link
(one comment marked `<!-- mifal:phone-audit -->`, edited on each push; a missing report is said in it, by name: "webkit part 2") and fails when a run failed or
**a part left no report** (`scripts/phone_audit_comment.py`), or when a part job failed, was cancelled or timed out. **The check is required (#1376):** none of the jobs is
`continue-on-error`, `phone-audit` is in the `needs` of the `test` job, and none of them is in `merge_manager.OPTIONAL_CHECKS`, so mifal's
merge waits for it on a web PR. A PR without web changes skips the audit (`needs.changes.outputs.web`) and `test` accepts a skipped job, so it
still merges. Each part has its own port (8892; 8894, 8896, 8898; the toggles server takes the next one) and folder (`PHONE_AUDIT_PORT`, `PHONE_AUDIT_ROOT`), so parts on one self-hosted
runner never collide with each other or with a local e2e run on 8790. If `CI_RUNS_ON` points to a single runner, the parts run one after another and the split does not shorten the wait.
`phone-audit` and its jobs are in `NON_TEST_CHECKS` (the old name `phone-audit-run (webkit)` stays for the PR heads that ran before the split): a pending audit does not hold the Coder back, but the merge waits for it.

**A failure reaches the Coder (#1481).** The run's GitHub CI step reads the audit's failed lines from the job log (`route | size | theme | rule: message`, also `STALE` and
`RULES TEST FAILED` lines and Playwright failures). They are failed tests: no "no test failed" re-run. The Coder's brief has a `## CI failures` section with the page, size, theme,
message and the command that runs just that page and engine here, for example
`cd web && PHONE_AUDIT_ROUTES='/r/:repo/w/:workflow' PHONE_AUDIT_SIZES=iphone-open PHONE_AUDIT_THEMES=dark npx playwright test --project=phone-audit-webkit` (the iPhone sizes run in WebKit).
`server/tests/test_merge_ci.py` covers the workflow file and `test_phone_audit_comment.py` the merge manager.

## Reviewers

The UI and UX reviewers' brief (`agent-ui.md`, `agent-ux.md` and the combined `agent-ui-ux.md`; the list is `phone_audit.UI_REVIEWERS`) has a `## Phone audit` section when the diff touches a feature folder of a route (`featureDirs` in
`web/e2e/phone-routes.json`): the images of those pages at 360 px, 390 px and the open iPhone Duo (`iphone-open`, 951 px), light and dark, `before` and `after`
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
  Playwright run, so the web app is built once per side: `--route <pattern>` per touched route, `--sizes 360,390,iphone-open`, `--themes light,dark`,
  `--out <folder>`. With `--out` the audit uses its own free port and a scratch e2e home (so runs and the e2e suite do not collide), skips
  the toggles server. Env of the audit: `PHONE_AUDIT_OUT`,
  `PHONE_AUDIT_SIZES`, `PHONE_AUDIT_THEMES`, `PHONE_AUDIT_PORT`, `PHONE_AUDIT_ROOT`, `PHONE_AUDIT_EXPECT_CODE` / `_COMMIT`.
- **Which code is shown (#1485).** The pictures show the pages **and the server code** of one tree: **after** is the ticket's worktree, **before**
  is the base commit. `uv run mifal serve` therefore never uses the environment of the running service (where `mifal` is an editable install of
  the main checkout). `tree_env.py` makes a throwaway environment in the scratch folder: the tree's `server/src` first, then the packages. The
  packages are the service's own when the tree's `server/uv.lock` has the same bytes as the running one; otherwise `uv sync --frozen
  --no-install-project` makes them in the scratch folder (time limit 180 s). The environment of the service is never changed: no sync into it, ever.
  **It is checked, not assumed:** a probe asks the environment where `import mifal` comes from, and the started app answers on `/api/health`
  with `code_dir` and `code_commit`; the spec compares them with the tree before the first picture. A wrong path, a failed or too slow sync (no
  network) gives **no pictures**, and the reason is in the warn event, in the skipped routes and in the reviewer's brief. The brief says which
  commit the pages and the server of each side come from. A change under `server/src/` or to `server/uv.lock` makes the after pictures stale, like `web/`.
  The base side keeps its own seed and config: only the ticket's `e2e/phone-*` files (without `phone-seed.ts`) are laid over it.
- **The Coder's answer.** When the Coder answers a finding with "the picture is wrong, the code is right" and commits nothing, the next review
  gets the answer in `## The Coder's answer`, with fresh after pictures (once per such round), and has to check it. The same finding on an
  unchanged commit is not raised a third time: it goes to the owner as "Nothing changed?" (docs/workflows.md).
- **Limits** (repo settings `runtime.phone_audit_max_routes`, default 6, 0 = off; `runtime.phone_audit_timeout_s`, default 240; both in
  the repo's Settings page, "Engine"): at most that many routes per run, the rest named as `over the route limit`; the time limit is
  **per side** (the before and the after audit each get their own). At the limit, or when the step is cancelled, everything the audit started
  ends (#1482): SIGTERM for the whole tree (Playwright 1.65 handles only SIGINT, so mifal signals its `webServer` itself, also one in its own
  process group), up to 10 seconds, then SIGKILL for what is left; the same after a normal end. The programs carry mifal's mark
  (`MIFAL_MARK`, `MIFAL_JOB`), so a crash of mifal leaves nothing for long: the next start of `mifal serve`, and once an hour, stops them, and `mifal doctor`
  (`leftover_programs`) lists what is left. A cancel does not start the second side. The scratch folder (`mifal-phone-*`) is removed with it. A route that misses any of its
  shots (three sizes, light and dark) is named with `before: time limit` (or `after: ...`) and is not tried again until the web files change.
- It never fails a step: an error becomes a skipped route with its reason (`audit error: ...`, `web dependencies are not installed`, or `WebKit is not installed ... next: cd web && npx playwright install webkit` when the open-Duo shots cannot be made) and a
  `warn` event; the run's event `Phone shots: before N route(s), after N, skipped N` records each pass.
- `<run>/phone-audit/state.json` (`PhoneState`) records the shas, the routes shot per side, the routes tried before, the skipped routes
  with reasons and the after violations. The brief and the run page read it.

**Image size.** `web/e2e/phone-shot.ts` writes a PNG when it is at most `PHONE_AUDIT_MAX_KB` (600); otherwise a JPEG (quality 60,
`<stem>.jpg`); otherwise, for a page longer than 4000 px, a JPEG of its top 4000 px (quality 40). Readers (`phone_audit.shot_file`, the
brief, the API) look for `.png` and then `.jpg`. A page taller than 32,767 px at the device scale (about 10,900 CSS px at 3x) is shot at
`scale: 'css'`, decided by page height and scale, not by platform: WebKit on Linux refuses larger images, macOS does not.

**The run page** shows the pairs in the step detail of the UI and UX review steps (`PhoneShots.tsx`): per route the before and the after
at the chosen width and theme, the violations and the skipped routes. API: `GET /api/runs/{ticket}/{seq}/phone-audit` (the pairs, as
paths under `phone-audit/`) and `GET /api/runs/{ticket}/{seq}/phone-audit/{side}/{path}` (one image; 404 outside the folder).

The seed reproduces the Daily "Since last daily" line with its `·` separators (`mockContent`, route `/r/:repo/daily`) and the Follow-ups page with its floating Ask button next to long items (route `/r/:repo/follow-ups`). Board and Knowledge overflow widths differ from the ticket's 674 and 600 px because the data differs; the audit still fails the same way on the same content. Run chips are covered by the run-page route.

The phone rules the audit enforces are in `docs/navigation.md` ("Phone rules").

`/dashboard` always gets two lanes with a run shorter than 44 px and a merge right after it (`mockContent`, added to the real `/api/dashboard` answer from `makeShortRunLanes`), so a merge bar on a run bar on a touch screen is found every time, not only when real runs happen to be timed that way (#1502).
