# The homepage (`public/`)

A static product page for mifal: what it is, how it works, the features, screenshots and how to install it. Plain
HTML and CSS, a few lines of JS, no build step and no external fonts or scripts, so it works offline, from
`file://`, and from any static host at a sub-path (every asset path is relative). Published on GitHub Pages at
https://barakbl.github.io/mifal/ (see Hosting).

## What is in `public/`

| File | What |
|---|---|
| `index.html` | the page: hero, how it works (inline SVG), features, screenshot gallery, install, footer |
| `style.css` | tokens copied from `web/src/index.css` (oklch palette, the indigo accent, radius), light and dark through `prefers-color-scheme`, logical properties so it is RTL-safe |
| `site.js` | the copy buttons and the lightbox (a native `<dialog>`); without JS the code is selectable and each screenshot links to its image |
| `favicon.svg` | the icon |
| `img/*.png` | the screenshots: `<name>-light.png` and `<name>-dark.png` for `board`, `run`, `editor`, `merge`, `dashboard` and `board-phone` (390 px), plus `og.png` (the Open Graph image). Generated, do not edit by hand |

The page shows the light or dark image that matches the visitor's theme (`<picture>` with a `prefers-color-scheme`
source). The install commands are the ones in the README's Install and Usage blocks;
`server/tests/test_site.py` fails when they drift apart.

## Preview

```sh
python3 -m http.server -d public      # http://localhost:8000
```

Opening `public/index.html` directly works too.

## Refresh the screenshots

```sh
scripts/site-screenshots.sh           # rewrites public/img/*, about a minute
```

The script builds the web UI, starts mifal in **fake mode** (fake GitHub and fake agents, no network, no cost) on a
throwaway home with a demo repo (`acme/orbit`, invented tickets and authors), brings the tickets into a few states
(five running in the Planner and Coder steps, one queued, the rest waiting in Backlog), and saves 1440 px desktop and 390 px phone shots, light and dark,
with Playwright (`web/e2e/site-shots.ts`). It never touches `~/.mifal` or `.sandbox*`, and it refuses to save a shot
whose page text contains the home folder, the user name or `/Users/`. The merge-line shot draws a rewritten board response over the real board, since fake mode runs no real merge
stage. Everything on screen comes from the seed in
`site-shots.ts`; change the seed there, not the images. Rerunning refreshes every image, so it can run from the
`release` workflow later.

## Quality bar

The target is 95 or more in Lighthouse (desktop and mobile) for performance, accessibility, best practices and SEO.
Lighthouse does not open `file://` pages, so serve the folder first (the page is the same). Measure after a change
to the page and report the scores in the PR:

```sh
python3 -m http.server 8931 -d public &
npx lighthouse http://127.0.0.1:8931/index.html --preset=desktop --view
npx lighthouse http://127.0.0.1:8931/index.html --view
```

Last measured (Lighthouse, headless Chrome, after the phone nav and lightbox controls): 100 / 100 / 100 / 100 for
performance, accessibility, best practices and SEO, on both desktop and mobile. A cold first desktop run once gave a
performance score of 69; three reruns gave 100 each, so report the median of three.

## Phones

- Below 52rem the header nav is a second, horizontally scrollable row of the sticky header, with all five links and no
  JS, so Screenshots and Install are one tap away.
- Header links, the copy buttons and the lightbox buttons are at least 44 x 44 px.
- The lightbox has previous and next buttons (wrapping, with an "n / N" counter), ArrowLeft / ArrowRight and a swipe
  on touch.
- The phone screenshot spans the gallery row at its own aspect ratio (up to 22rem wide), not a 16:10 crop.
- `web/e2e/site.spec.ts` checks these in the `mobile` Playwright project (`cd web && npx playwright test site.spec.ts
  --project=mobile`). The PR shows the page at 1440 px and 390 px, light and dark.

## Hosting

GitHub Pages, source **GitHub Actions** (Settings, Pages). `.github/workflows/pages.yml` uploads `public/` as it is (no
build) and deploys it on every push to `main` that changes `public/` or the workflow, and by hand (Run workflow).
The site is https://barakbl.github.io/mifal/. `og:image` and `og:url` are absolute URLs on that host, because
crawlers ignore a relative `og:image`; change them with the host.

The page has no version number: nothing fills it in at build time. If the `release` workflow should show one, it
has to rewrite a static value in `index.html`.
