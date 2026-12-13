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
| `touch-target` | a visible control under 44 x 44 px (touch sizes: all three; `TARGET_ALLOW` is the short allowlist, each with a reason) |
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

- `cd web && npx playwright test --project=phone-audit` (builds the app, boots the e2e server on port 8790; `E2E_REUSE=1` reuses one).
- `mifal phone-audit [--route PATTERN ...] [--url URL] [--no-open] [--json] [--web-dir DIR]`: runs the same, prints the failures and opens the
  contact sheet. With `--url` it audits a running app (for example `http://127.0.0.1:8765`): no seed, no known list, it only reports.
- Exit code 1 when there are new failures.

## CI

The `phone-audit` job (`.github/workflows/ci.yml`) runs on pull requests that change `web/`, in under 15 minutes. It uploads the folder as
the artifact `phone-audit` and comments on the PR with the new failures and the artifact link (one comment marked `<!-- mifal:phone-audit -->`, edited on each push). It is `continue-on-error` and in
`merge_manager.OPTIONAL_CHECKS`: it does not block a merge at first. To make it required once the known list is short, add it to the `needs`
of the `test` job (like `stability`, `docs/ci.md`) and remove it from `OPTIONAL_CHECKS`.

## Reviewers

The UI and UX reviewers' brief has a `## Phone audit` section when the diff touches a feature folder of a route: the contact-sheet images of those
pages at 360 and 390 px, light and dark, `before` and `after` (`<run>/phone-audit/before|after/<area>/<route>-<w>-<theme>.png`). When the folders
are not there, the section says so in one line and names `mifal phone-audit --route <pattern>`; the reviewer then says that the layout was not
checked in a browser. Generating the before/after shots automatically in a run is not done yet (deferred to ticket #750; `mifal phone-audit --route <pattern>` makes them by hand).

Not reproduced yet by the seed: the Daily day separator and the Follow-ups Ask button of the sideways-scroll ticket (#729). The board (622 px) and Knowledge (625 px) overflow, with widths that differ from the ticket's 674 and 600 px. Run chips are covered by the run-page route. Add them to `phone-seed.ts` (`mockContent`) when #729 lands, so the audit shows them fixed.

The phone rules the audit enforces are in `docs/navigation.md` ("Phone rules").
