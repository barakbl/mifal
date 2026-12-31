# The homepage (`public/`)

A static product page for mifal: what it is, how it works, the features, screenshots and how to install it. Plain
HTML and CSS, a few lines of JS, no build step and no external fonts or stylesheets, so it works offline, from
`file://`, and from any static host at a sub-path (every asset path is relative). Its one outside script is
GoatCounter, loaded only on the published site and without cookies (see Analytics). Published on GitHub Pages at
https://mifal.app/ (see Hosting).

## What is in `public/`

| File | What |
|---|---|
| `index.html` | the page: hero with a carousel of videos (each caption shows the title; the longer text sits behind a native `<details>` "More" control; the idea-to-page film, then the CLI + UI film) and numbers from mifal's own runs, how it works (inline SVG), triage, Design Studio, how mifal redesigned its own studio, board manager and daily, autonomous umbrellas (with an example contract), the brain, the Challenger and the Lab, safety net and feature toggles, features, under the hood with terminal examples, a screenshot carousel, install, footer. The numbers are counted by hand from `.mifal/runtime/*/runs/*/run.json` and dated on the page: recount them when you refresh it |
| `style.css` | tokens copied from `web/src/index.css` (oklch palette, the indigo accent, radius), light and dark through `prefers-color-scheme`, logical properties so it is RTL-safe |
| `site.js` | the copy buttons, the two carousels (previous and next, an "n / N" counter, the arrow keys, named chips for the screenshots), the video (plays muted once in view, a pause button) and the lightbox (a native `<dialog>`); without JS the code is selectable, each carousel is a row that scrolls and snaps, each screenshot links to its image and the play button opens the film |
| `video/<film>-<theme>-poster.jpg` | the posters of the two films (`idea-to-page`, `cli-ui`), light and dark: each video's first paint, and the first film's is part of the page's. The films themselves are not here: they stream from a second Pages repo, and the page keeps the poster when it cannot reach them (see The CLI + UI video) |
| `analytics.js` | visit counts: GoatCounter, cookieless, on the published hosts only (see Analytics) |
| `favicon.svg` | the icon |
| `llms.txt` | the index for agents (llmstxt.org): two lines on what mifal is and absolute links to the four pages below |
| `agents/install.md` | what a coding agent follows to install mifal (the homepage's one-line prompt points here): checks, install, `mifal doctor --json`, register the repo after asking, start the server, offer the service and the plugins |
| `agents/concepts.md` | the model (repos, boards, workflows, tickets and runs, triage, User reviews, merge line, umbrellas, brain, toggles) with the CLI command for each |
| `agents/troubleshooting.md` | one section per `doctor` check id (`#<id>`) and per common error: symptom, cause, fix |
| `agents/cli.md` | **generated** by `mifal help --all --markdown`; never edit by hand (see below) |
| `img/*.png` | the screenshots: `<name>-light.png` and `<name>-dark.png` for `board`, `run`, `editor`, `merge`, `dashboard`, `brainmap` (the Knowledge map, grouped by note type), `studio` (the design studio's Build step), `manager` (a board manager proposal in the Inbox), `daily` (a finished daily), `toggles` (the Toggles page), `triage` (one ticket's triage screen with Haiku's suggestion), `net` (a safety net mid-run), `autonomous` (an autonomous umbrella on its owner's turn), `challenger` (the Challenger's board), `lab` (a finished experiment with its verdict) and `board-phone` (390 px), plus `og.png` (the Open Graph image). Generated, do not edit by hand |

The page shows the light or dark image that matches the visitor's theme (`<picture>` with a `prefers-color-scheme`
source). The install commands are the ones in the README's Install and Use it blocks;
`server/tests/test_site.py` fails when they drift apart.

The install card "Ask Claude to install it" comes first in `#install` (the one-line prompt, copied by its button), then "Or install by hand"; the hero has an "Install with Claude" button and the footer links `agents/install.md` and `llms.txt`.

## Regenerate `agents/cli.md`

```sh
scripts/agent-docs.sh                 # rewrites public/agents/cli.md from the CLI's own help
```

Run it after any change to a command, an option or its help text. `server/tests/test_site_agents.py` fails when the
committed file differs from the generated one, and its message names this script. The same file checks that the
pages' relative links and anchors resolve, that `llms.txt` links are absolute and point at real files, that no page
names a private path or address, and that every `doctor` check id has a section in `troubleshooting.md`.

## Preview

```sh
python3 -m http.server -d public      # http://localhost:8000
```

Opening `public/index.html` directly works too.

## Refresh the screenshots

```sh
scripts/site-screenshots.sh           # rewrites public/img/*, about five minutes
```

The script builds the web UI, starts mifal in **fake mode** (fake GitHub and fake agents, no network, no cost) on a
throwaway home with a demo repo (`acme/orbit`, invented tickets and authors), brings the tickets into a few states
(five running in the Planner and Coder steps, one queued, the rest waiting in Backlog), and saves 1440 px desktop and 390 px phone shots, light and dark,
with Playwright (`web/e2e/site-shots.ts`). It never touches `~/.mifal` or `.sandbox*`, and it refuses to save a shot
whose page text contains the home folder, the user name or `/Users/`. The merge-line shot draws a rewritten board response over the real board, since fake mode runs no real merge
stage. The second set (`site-extras.ts`) is set up after the first is saved: a brain vault with invented notes and
usage records, the Ideas board (eight invented ideas from every capture channel, some grown into briefs, one In work), a design ticket with two options built, a ticket whose Coder fails so the board manager proposes what
to do (scripted in the fake agent), and a daily. Drawn over mocked answers in the browser: the two studio demos (the
fake designer writes a bare page), the daily's texts (the fake agents say one fixed sentence), the inbox (the failed run's proposal first, and one of the three identical "PR waits for review" ones), the Triage page (fake mode stores no board suggestions), the
Toggles page (its API proxies to a live service) and the safety net (a real net needs real coverage tools). The
studio, toggles and net shots are as tall as their page (up to 1400 px). The third set (`site-proof.ts`, the umbrella's texts in
`site-proof-umbrella.ts`) is the autonomous umbrella, the Challenger and the Lab: each needs weeks of real runs to have something
to show, so the browser answers their APIs with invented records, and the page says that the Lab's numbers are invented. The demo
server runs with `MIFAL_OWNER_KEY=off` (a throwaway home), and its banner about that is left out of the shots. Everything on screen
comes from the seed in `site-shots.ts`, `site-extras.ts` and `site-proof.ts`; change the seed there, not the images. Rerunning refreshes every image, so it can run from the
`release` workflow later.

## The idea-to-page video

```sh
scripts/site-hero.sh                          # web/e2e/__video__/idea-to-page-dark.*, about two minutes
scripts/site-hero.sh --theme light            # the light one
scripts/site-hero.sh --no-captions            # without the captions, for editing
```

The first film of the hero's carousel: one idea from start to finish, in the UI only. The film's script is
`web/e2e/site-hero.ts`; the shared rig (stage, cursor, camera, recorder, encoder) is `web/e2e/film/kit.ts`, and what the
fake agents answer and build is `web/e2e/film/hero-content.ts`.

- **What it shows:** add a repo by its folder (the explorer verifies how it builds and tests), write a ticket for a
  sales report and sharpen it with Grill me in the planner chat, let triage suggest the Feature design board, then the
  Design Studio: the brief, three directions built as live demos, a pick, a review that pins two fixes, Apply, the
  screen approved, and Finish splitting it into three tickets. The tickets run on the board and the first one's run
  opens once its checks and reviews pass, the Knowledge page shows what the brain learned and the notes are approved,
  and the film ends on the page that was built.
- **Everything on screen is real mifal**, in fake mode on a throwaway home: fake GitHub (`acme/storefront`, a small plant
  shop with eight issues) and fake agents whose answers are scripted. The fake agent's `prompt` match (a regular
  expression) tells the three design builds apart, and the fake Planner's `text` is the plan (with `Stub:` lines for the
  screenshot requirements, which the shop has no Playwright setup for). The add runs no explore: the repo's origin is a
  made-up GitHub URL until the script points it at a local bare copy, then the explore runs off camera. The page the fake designer and Coder write is
  `web/e2e/film/storefront/` (the "Fern & Co" Sales report, with `night.css` and `ledger.css` for the other two
  directions); the film opens it at the end.
- **Time is cut, never faked.** Agent work and page loads are left out of the recording; a long wait is marked with a
  Time-lapse badge and a flash. Three of the shop's issues are kept busy (their agents never finish) so the board
  looks like a working day.
- **The stage is served from mifal's own origin** (a route in the browser): a design demo's CSP has `frame-ancestors
  'self'`, which the browser checks against every ancestor, and Chrome keeps a made-up page from framing another local
  port. The shop page is served the same way.
- **Output:** as the CLI + UI film below, named `idea-to-page-<theme>`. The poster is a frame from the Options step
  (the three live demos), not the first frame.

## The CLI + UI video

```sh
scripts/site-video.sh                         # web/e2e/__video__/cli-ui-dark.*, about three minutes
scripts/site-video.sh --theme light           # the light one
scripts/site-video.sh --no-captions           # without the captions, for editing
```

The first film of the hero's video carousel: an example of the CLI and the UI working together on one issue, made
like the screenshots: fake mode (fake GitHub and fake agents, no
network, no cost) on a throwaway home with the `acme/orbit` demo repo. The film's script is `web/e2e/site-video.ts`.

- **The CLI on screen is real.** The terminal window runs `mifal triage list`, `mifal triage set 13 …` and `mifal issue
  watch 13` against that server, and prints their output as it comes. The commands get `--home` and `--url` for the
  throwaway home and server, and those flags are not shown.
- **The UI is real.** The cursor drags the card to Ready, and the run view fills in live. The fake agent's rules pace
  the filmed issue (#13, created after the triage watermark, so it lands in Triage) for the camera.
- **One part is drawn:** the merge line at the end is drawn over the real board, because fake mode runs no merge stage
  (the same as the merge screenshot).
- **Output:** the stage is 1440 x 810 filmed at 2x by Chrome's screencast. ffmpeg makes:
  - `-master.mov`: ProRes 422 HQ, 2880 x 1620, 60 fps, for editing;
  - `.mp4` (H.264) and `.webm` (VP9): 1920 x 1080, 30 fps, no audio;
  - `-poster.jpg`: the first frame;
  - `-chapters.json`: when each scene starts.

  `--keep-frames` keeps the raw frames. Captions, the terminal and the end card are HTML on the stage page, so change
  their wording in `site-video.ts`.

### Where the films live

The MP4 and WebM files are about 3 MB each, four per take, and git keeps every take, so they are not in this repo.
They live in **barakbl/mifal-media**, published by GitHub Pages from its `main` branch at
https://barakbl.github.io/mifal-media/: the same GitHub account, though not the homepage's origin (mifal.app). A
`<video>` needs no CORS, and Pages answers with `access-control-allow-origin: *` and byte ranges anyway. To publish a
take:

1. Copy `<film>-dark.mp4`, `<film>-dark.webm`, `<film>-light.mp4` and `<film>-light.webm` (`<film>` is `idea-to-page`
   or `cli-ui`) from `web/e2e/__video__/` to the root of mifal-media. Amend its one commit and force-push, so that repo
   stays one take of each film big.
2. Copy the two posters to `public/video/` here, as `<film>-dark-poster.jpg` and `<film>-light-poster.jpg`.

The page loads only the visitor's theme, WebM first with the MP4 for Safari, with `preload="none"`, and only after
the page has loaded and the film is in view. So the film never counts toward the first paint. Under reduced motion or
Data Saver it waits for its play button. If mifal-media is down, the poster stays and the buttons go away.
`server/tests/test_site.py` checks the URLs and that no film is committed here; `web/e2e/site.spec.ts` serves a
two-second clip (`web/e2e/fixtures/site/film.webm`) in place of the media site. Each film is a `<li class="slide film">` in
the hero carousel, with its arrows and counter; only the film on screen plays, and only the first film's poster has
`fetchpriority="high"` (the others load lazily).

## Quality bar

The target is 95 or more in Lighthouse (desktop and mobile) for performance, accessibility, best practices and SEO.
Lighthouse does not open `file://` pages, so serve the folder first (the page is the same). Measure after a change
to the page and report the scores in the PR:

```sh
python3 -m http.server 8931 -d public &
npx lighthouse http://127.0.0.1:8931/index.html --preset=desktop --view
npx lighthouse http://127.0.0.1:8931/index.html --view
```

Last measured (Lighthouse 12, headless Chrome, 19 Dec 2026, after the video and screenshot carousels, with the films
served beside the page; live they come from barakbl.github.io after the load, which the scores do not count): 100 /
100 / 100 / 100 for performance, accessibility, best practices and SEO on desktop, and 99 / 100 / 100 / 100 on mobile
(LCP 0.5 s and 2.0 s, no layout shift); the median of three each. A
cold first desktop run once gave a performance score of 69; three reruns gave 100 each, so report the median of three.

## Phones

- Below 52rem the header nav is a second, horizontally scrollable row of the sticky header, with all five links and no
  JS, so Screenshots and Install are one tap away.
- Header links, the copy buttons and the lightbox buttons are at least 44 x 44 px.
- The lightbox has previous and next buttons (wrapping, with an "n / N" counter), ArrowLeft / ArrowRight and a swipe
  on touch.
- The screenshot carousel shows one screen at a time in a 16:10 frame: tall pages show their top (a click opens all of
  it in the lightbox), the two wide board shots fit whole, and the phone shot sits at its own aspect ratio. The buttons
  wrap, the chips scroll sideways, a swipe moves the row (scroll-snap) and the counter follows; only the shown slide is
  reachable by keyboard.
- The video's play and pause buttons are at least 44 x 44 px.
- `web/e2e/site.spec.ts` checks these in the `mobile` Playwright project (`cd web && npx playwright test site.spec.ts
  --project=mobile`). The PR shows the page at 1440 px and 390 px, light and dark.

## Analytics

`analytics.js` counts visits with [GoatCounter](https://www.goatcounter.com/) (the site code `mifal`,
dashboard `https://mifal.goatcounter.com`). It adds GoatCounter's `count.js` with the site's count URL
in `data-goatcounter`. GoatCounter stores nothing on the device (no cookies, no local storage), so there is no consent
banner, and every visit is counted.

It does nothing unless the host is `mifal.app`, `www.mifal.app` or `barakbl.github.io`: a local copy, `file://`, the
preview and the Lighthouse runs load no outside script. The footer says the page counts visits. To change the site,
change the code in `analytics.js` and here; `server/tests/test_site.py` checks the host check comes first.

Until 20 Dec 2026 the page used Google Analytics 4 in Consent Mode with every kind of storage denied (#1160). Google
accepted those visits but never reported them: it only reports denied-consent events once a property also has at least
1,000 daily users who granted consent, and this page asks no one. Nothing from that period can be recovered.

## Hosting

GitHub Pages, source **GitHub Actions** (Settings, Pages). `.github/workflows/pages.yml` uploads `public/` as it is (no
build) and deploys it on every push to `main` that changes `public/` or the workflow, and by hand (Run workflow).
The site is https://mifal.app/, the custom domain set in Settings, Pages (GitHub keeps it there, so `public/` needs
no `CNAME` file), and https://barakbl.github.io/mifal/ redirects to it. `og:image` and `og:url` are absolute URLs on
that host, because crawlers ignore a relative `og:image`; so are the links in `llms.txt`, the `docs` link of each
`mifal doctor --json` check (`DOCS_URL` in `doctor.py`) and the links in the `run` skill. Change them all with the host.

The page has no version number: nothing fills it in at build time. If the `release` workflow should show one, it
has to rewrite a static value in `index.html`.
