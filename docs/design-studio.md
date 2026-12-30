# Design studio (feature design, part 1)

The foundation for the Feature design workflow: a built-in `design` type, a run parked at a studio stage, one-shot
studio jobs under a run budget, and demos served in a sandbox. The studio's actions come in later tickets.

See also: `docs/studio.md`, a proposal to grow this studio into views (UI, API, Architecture).

## The type and the parked run

- Workflow type `design` ("Feature design", icon `palette`) with the template `seeds/templates/design/studio.yaml`:
  `Start -> Design studio -> Done`. Done has `deliver: false`, so like `research` the run never pushes code or opens a PR.
- The `studio` node parks the run like a User review (docs/research-review.md): the step goes `waiting` (review kind
  `studio`), the slot is freed, the worktree is kept, it never times out and waiting time is not in the duration. No
  GitHub comment is posted, so nobody can continue the run by replying.
- It shows in the board's Review column. The card and the run page link to the studio instead of the answer panel.
- "Close design" is `POST /issues/{n}/review/close`: the run ends as succeeded, the issue is closed, nothing is created.

## The studio page

`/r/<repo>/design/<issue>`: the stage, the run budget (live, raisable) and the canvas, which shows the latest version of
an option in the sandboxed frame. "Close design" ends the run. Since #611 this page is the **overview**: the brief, the
options, versions (compare, restore), the budget, the **screens list** (every screen × state of the brief, "not reached"
where the screenshots say the demo did not open it from its link, each opening the focus view there), the changes list with
the review controls, **Review** and **Finish**. Requesting changes, the chat and **Apply changes** are in the focus view;
the page has an **Open full screen** button (a link with `target=_blank`, `rel=noopener`) to it.

## Focus view

`/r/<repo>/design/<issue>/view?option=<k>&version=<v>` (opened in a new tab; `FocusViewPage.tsx`) is a full-screen working
view of one demo, to judge and change the design at real size on a desktop and a phone. The demo is in the **same sandboxed
frame with the same CSP** as everywhere (`sandbox="allow-scripts allow-forms"`, opaque origin, no `allow-same-origin`; `DemoFrame`); only
mifal's toolbar and panel are around it, and a test pins both. The state is in the URL, so a link reopens the same view:
`option`, `version` (default: the latest), `view` (`phone` | `iphone-closed` | `iphone-open` | `desktop`; default `phone`), `theme` (`light` | `dark`; default
`light`), `screen` and `state` (names from the brief). A value it does not know falls back to its default.

- **Toolbar:** four sizes (#1377): **Phone** (a **360 px** frame centred on the page, the width of the reviewers' phone shots),
  **iPhone closed** (466 x 678) and **iPhone open** (951 x 669: a foldable iPhone, the desktop layout on a touch screen), and
  **Desktop** (fills the window; on a phone, Desktop renders at **1280 px** and is scaled to fit). The two iPhone sizes are a
  fixed frame, centred and scaled down to fit both the width and the height of the window. Below 1100 px the buttons show
  their icon only (the name stays as the accessible label), so the toolbar fits between 768 and 1100 px; on a phone the
  other three sizes are in the overflow menu. The control sets the **size only**: the frame has no touch emulation, so what
  `@media (pointer: coarse)` does is decided by the viewer's own device (the studio's shots and checks do emulate touch, below).
  A change request (pin) or a chat question made at a size keeps it (`viewport`: `360`, `iphone-closed`, `iphone-open` or
  `desktop`): the changes list and the chat chip name it ("iPhone open"), and the apply and chat prompts give its pixels and
  "touch". Light / Dark for the demo, a
  **screen and state picker** (every screen × state of the brief; it only changes the frame's hash to
  `#screen=…&state=…`, no reload; unreached ones are marked), the version switcher, and the inspector toggle. On a phone the
  toolbar collapses into an overflow menu (view, theme, versions) with the picker on its own row.
- **Theme.** A demo follows `prefers-color-scheme`, which the page cannot set from outside (the frame's `color-scheme` does
  not change it). `pin.js` handles `{type: "theme", theme}`: it sets `html[data-theme]` and `color-scheme`, rewrites the
  `prefers-color-scheme` media rules of the inline stylesheets it can read, and asks the server for each linked stylesheet
  again as `style.css?mifal-theme=light|dark` (a sheet is unreadable to the demo's script, the frame being an opaque origin).
  The server (`design_theme.py`) serves it with its `prefers-color-scheme` features decided (the wanted scheme always matches,
  the other never); nothing else changes and the CSP is the same. The Designer is told that demos must also honour
  `html[data-theme="dark"|"light"]`.
- **Inspector** (replaces "Add pins"). With it on, hovering (a tap on a phone) outlines the element under the pointer
  (`pin.js` draws the outline in its own layer), and a click opens a small box next to it (docked above the sheet on a phone)
  with a note and two actions: **Ask** sends a chat message with the **element** attached `{selector, text, label, screen,
  state, viewport, theme}`; the chat agent is told the absolute path of the existing screenshot with the same screen, state,
  viewport and theme and reads it (nothing, if there is none: the element text only). **Request change** adds an item
  (`source: you`, `approved`) at that element, with the screen, state and viewport. Markers for the open items are drawn on
  the demo as before.
- **Chat suggestions.** When the chat agent proposes a change, its answer carries `suggestions: [{text, screen, state,
  selector?}]` (a structured answer `{answer, suggestions}`; a plain answer has none). Each shows as one **editable** line with
  **Add to changes**, which creates a `proposed` item with `source: chat`. Nothing is added without the click, and a suggestion
  is added once (409 `suggestion_added`).
- **Panel.** A side panel on a desktop, a bottom sheet on a phone (touch targets are at least 44 px), with two tabs: the
  chat, and the changes list (filters, approve / reject / carry) with the **Apply changes** button, its hint and progress.
  After Apply the frame moves to the new version when it was on the one that was latest.

## Studio jobs and the run budget

A job is one short agent call for a parked design run (`mifal/studio.py`, `POST /issues/{n}/design/jobs`). It starts at
once, outside the run queue and the slots, and is recorded in `run.json` as a `studio_jobs` entry (id, kind, status,
model, cost, turns, prompt and output files under `design/jobs/<id>/`). Per-job caps are the request's `max_turns`,
`timeout_s` and `max_budget_usd`, as for the other chats.

The run budget is `studio_budget_usd` (default $10). It counts studio jobs only. When a job starts its cap is held back
(at most what is left), so parallel jobs cannot pass the budget together; the real cost replaces the hold when the job
ends. At the cap the next job gets `402 budget_exhausted` and the studio shows "paused"; `POST /issues/{n}/design/budget`
raises it (only up).

## What a running job shows

A build or apply job takes minutes, so the `Working` box (overview and focus view) says what it is doing instead of
showing a spinner (#663). A `studio_jobs` entry carries a `phase`: `starting` → `working` (the designer's agent) →
`screenshots` → `selfcheck` (#612, the second pass in `jobs/<id>/selfcheck/`) → `done`, or `failed`. The job counts as
running (`building` in the option state) through the self-check even though its first agent call has ended. Apply jobs
also carry `applying` (how many changes were sent).

On read, the job entry also gets `last_activity_at` (the mtime of its newest `trace.jsonl`, main or self-check; nothing
is written per step) and `typical_s` (`[low, high]` seconds: the quartiles of the finished jobs of the same kind in this
design run; none with fewer than two). The box shows the phase, the elapsed time (ticking), the "usually 5–8 min" hint,
"Last step 4 s ago" and, after two quiet minutes, a calm note (not an alert). The cost is `up to $cap` while the job
runs: the trace carries the cost only in its final result, so there is no live figure and no "so far" until the job has
one (after the first pass, during the self-check). There is no cancel for studio jobs.

`GET /issues/{n}/design/jobs/{id}/trace?offset=&limit=` (or `tail=N` for the last N steps) returns the job's tool
calls, the self-check's after the main trace (`selfcheck: true`), with the totals (`counts`) and the latest step. A step
is a tool name, its kind (edit / read / command / other), a file's base name and a label ("Editing app.js", "Running a
check"). Prompt text, the agent's words, tool input beyond that base name and tool output never leave the server. The
page polls it every 3 s while the job runs and shows the latest step and the counts, with the recent steps behind a
toggle (a short scroll area, so the demo stays on screen on a phone).

## State on disk (in the run folder)

```
design/brief.md
design/options.json           the options plan: rounds of options (id, name, direction) and the picked one
design/options/<k>/v<n>/…     the files of one demo version
design/changes.json           the changes list: {option: [change]} (before #610 `pins.json`: converted, see Pins)
design/briefs/<k>-<v>.md      the brief a version was made from
design/shots/<k>/<v>/<viewport>-<theme>/<screen>--<state>.png + index.json   the screenshots of a version
design/reviews/<k>-<v>.json   the reviews of a version
design/assumptions.json       {option: [assumption]}: what the designer assumed and the owner's answers (#1414)
design/review-docs/<k>-<v>-<r>/   the repo documents a review reads; removed when the review ends (#1414)
design/reviews-in/<id>.json   a tester's review file as it was loaded (#1095); `<id>.chat.json` beside it: the import (warnings,
                              unresolved comment ids, the agent's message, the ids of the changes it proposed)
design/approvals.json         {option: {screen: {version, shots: {<shot key>: <sha256>}, at}}}: the approved screens (#612);
                              a reopened one holds `reopened: {version, reason}` instead
design/shots-check/<job>/     the designer's self-check shots of a running job (removed when the job ends)
design/flows/<k>/<v>.json     the flow map of a version (cache of `flows.json`)
design/profile.json           a reference to the repo profile
design/jobs/<id>/             prompt.md, output.md, trace.jsonl of a studio job
```

The files are the truth; `runtime/design_state.py` builds every path. A demo file resolves only as a plain file strictly
inside its version folder: `..`, absolute paths, backslashes and symlinks are refused.

## Serving a demo

`GET /api/repos/<repo>/issues/<n>/design/demo/<option>/<version>/<path>`. Only html, css, js, svg, png, json and woff2
are served. Demos are written by agents, so they are untrusted:

- The web app renders them only in `<iframe sandbox="allow-scripts allow-forms">`, never with the same-origin token: the demo is an
  opaque origin and cannot reach mifal's API, cookies or storage, or the parent page.
- Every served file carries `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; font-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-forms`.
  There is no `connect-src`, so `fetch`, XHR and WebSocket are blocked, and no form can go anywhere (`form-action 'none'`).
  `allow-forms` is there because without it the browser stops a submission before the `submit` event fires, so the demo's own
  handler ("+ Idea", a one-line box) never runs in the studio; with it the handler runs and a real submission is still blocked.
  Never `allow-same-origin`, `allow-top-navigation*`, `allow-popups` or `allow-modals` (pinned by `test_design_serve.py`). The `sandbox`
  directive keeps a demo opened in its own tab an opaque origin too.
- Also `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.

Checked in Chromium: `script-src 'self'` works from the sandboxed frame, while `parent.document`, cookies, storage and
`fetch('/…')` are blocked.

## The vendored demo kit

`seeds/design-kit/` ships with mifal and is served from `/api/design-kit/<file>`: `kit.js` (`window.kit`: `state`,
`effect`, `html`, `esc`) and `icons.js` (`window.icons`). Plain classic scripts, no CDN, no per-demo npm. `pin.js` is
the third file; demos do not load it (see Pins).

## The Design brief

The first stage is a **feature grill** (`kind: "feature"`, Shallow / In depth, with per-question research; asked in rounds by the frontier with a recommended and a runner-up answer per question, a method adapted from the [`grilling` skill by Matt Pocock](https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling) (MIT; see `THIRD_PARTY_NOTICES.md`)). Its
`finish` returns a structured brief instead of a ticket draft: goals, users, screens with their states, data shown,
constraints, out of scope, open questions, and `has_ui` (the planner's call; the person can override it).

The studio shows the brief as Markdown with fixed `##` sections (`design_brief.py`; `has_ui` is kept in a
`<!-- has-ui: true|false -->` line). `GET/PUT /issues/<n>/design/brief` read and save it. **Approve brief**
(`POST .../design/brief/approve`) writes `design/brief.md` in the run and posts it on the design issue as a comment
starting with `<!-- mifal:design-brief -->`; later approvals update that comment in place (a deleted comment is
replaced by a new one). `demos_exist` tells the UI that an edit is a change request for the editing stage.

## Building a demo

**Build option A** (`POST /issues/<n>/design/options/a/build`, 202) needs a parked run, an **approved** brief with
`has_ui` true, and no job already running for the option (409 `brief_not_approved`, `no_ui`, `option_busy`,
`already_built`). It starts a studio job (kind `build`) in the background and returns it; the page polls
`GET .../options/a` (3 s while a job runs). The agent is the **Designer** (`agents/agent-designer.md`, role coder,
`claude-opus-5-5`, tools Read/Write/Edit/Glob/Grep, never Bash; editable like other agents; a repo that was added before
this existed uses the packaged copy). Caps: 40 turns, 20 min, $5, and never more than the run budget has left.

**Model and effort.** The first build of an option (v1) runs at effort `high` by default: it decides most of a design.
Apply changes (each later version) runs Sonnet 5.5 at the model's own effort. Per job the order is: the field on the
**Design studio step** in the workflow editor (Inspector: *Build* and *Changes*, each with a model and an effort; fields
`build_model`, `build_effort`, `apply_model`, `apply_effort`), then, for builds only, the `model:` and `effort:` lines of
the Designer file, then the default (build: Opus 5.5, `high`; changes: Sonnet 5.5, no effort sent). The Settings default
effort does not apply to studio jobs. A job reads the studio step of the board's **active** workflow version when it
starts, not the version the run started on: a design run stays parked for days, and a change to the step reaches the next
build or Apply of a run that is already open. The job record keeps the model and effort it ran at, and the studio shows
them ("Opus 5.5 · high"). The other jobs (directions, chat, review, load review, the Finish split) keep fixed models.

The agent never writes into a version. It works in `options/a/.build-<job>/` (not a version, so never listed or served).
When the job succeeds the folder is checked and renamed to `v1`; otherwise it is deleted, the job is marked `failed`
with the reason, and its cost still counts (a retry is allowed). The check (`design_state.validate_demo`): an
`index.html`; only the served types; no symlinks; at most 200 files and 5 MB; **no inline `<script>`** (the demo CSP is
`script-src 'self'`, so it would silently not run). Reachability is a soft check: the Designer marks screens and states
with `data-screen="<name>"` / `data-state="<name>"`. There is no static scan of the files (a demo draws its screens from
JavaScript). The box over a version ("N states could not be reached in this demo", #664) is built from the screenshot
pass: `DesignVersion.unreached` lists the states of the version's brief that no shot reached (`design_shots.unreached`,
the same function and the same name rule as the finish gate's missing-shots blocker), each with what the page showed
instead (`why`, shortened). Shots overridden with a reason or on an approved screen are left out, as in the gate. Before
the first screenshot pass, or without Chromium (`shots_checked` false), the box shows nothing. Its actions are **Override
with a reason** and **Ask the Designer to fix the marks**. The ask adds an approved change (a pin, as `POST …/versions/{version}/pins` makes) to the latest version, one per unreached screen, whose text asks for the exact hash links (`#screen=…&state=…`); the next Apply fixes it, because Apply can edit files (the design chat is read-only and quick: `CHAT_LIMITS` is unchanged, and the ask sends no chat message). The toast says "Added to the next Apply" and the Apply count includes it. While a job runs, or on an older version, the button is disabled and says why.

A job whose process died (a restart) stays `running` on disk; the next read of the option marks it `failed`
("interrupted") and frees its budget hold.

## Pins

The demo is an opaque-origin sandbox, so the studio page cannot read its DOM or clicks. mifal adds
`<script src="/api/design-kit/pin.js">` to every served `.html` **at serve time** (so restored and older versions have
it too; the CSP is unchanged). With the **inspector** on (the focus view), the page sends `{source: "mifal-studio", type:
"mode", on: true, inspect: true}`; a click in the demo then posts `{source: "mifal-pin", type: "pin", selector, rx, ry, label,
text, box: {x, y, w, h, vw, vh}}` to the page (`text` is the element's text, cut at 200; `box` is the element's rectangle in
the frame's viewport, so the page can anchor its box and scale it for a scaled frame). The page accepts messages only from its
own frame's window and checks the shape and the selector strictly (`pins.ts`: finite numbers, the selector subset). The page
sends the approved and proposed changes back so the script draws numbered markers at `rect(selector) + rx/ry` (hidden when the
target no longer resolves), and `{type: "focus", id}` / `{type: "theme", theme}` (see the focus view).

Selectors are a tiny subset, so a version can be checked on the server: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined
by ` > ` (`design_selector.py`; the server rejects anything else with 422). Positions are best effort: elements a demo adds
at run time cannot be found in the static HTML.

## The changes list (pins)

Every change is an item of **one list per option**, `design/changes.json` (`{option: [change]}`; `design_changes.py`), and
the list is the only place a change is decided and the only input to Apply. An item (`Pin` in `schemas/studio.py`) has
`id`, `source` (`you`: your Request change; `chat`: a suggestion you added; `ui` / `ux`: review findings; `brief`; `tester`: a
loaded tester review, #1095; the list's source filter has it as "Tester"),
`screen`, `state`, `viewport`, `selector`, `rx`, `ry`, the **full** `text` and `fix` (never cut), `severity` (findings),
`status`, `reason`, `version` (where it was raised), `applied_in`, `bumps` (see Review) and `notes` (the newer wordings; for a `tester` item the ids of the comments it came from).

Status: `proposed` (nobody decided), `approved` (**Apply sends only these**), `applied`, `rejected` (a reason is required)
and `carried` (to the dev tickets). Your own Request change starts `approved`; review findings and chat suggestions start
`proposed`. A chat suggestion becomes an item only when you click Add to changes. `PATCH .../pins/<id>` can hold one of yours back (`proposed`) or put it in again (`approved`); a finding is
decided only through a decision (Decisions and the brief). The studio shows the list in one panel: filters by source,
severity, screen and status, per item **Approve**, **Carry to dev**, **Reject** (a one-line reason) and **Show in the demo**
(it jumps the demo to the item's `#screen=…&state=…`; in the focus view it moves the frame there), bulk selection with one reason, and the review controls on top.
The page draws the approved and proposed items that have a spot on the demo.

**Screen names (#1412).** A reviewer writes `experiment-running`, the brief says "Experiment running". The `screen` of every
change is therefore matched to the brief's own name, in one place: `design_screens.name_screens`, run by `design_changes.read`
and `write`, the one door every change goes through (a review, the chat, a loaded tester review, your own pins, an older
design's `changes.json` or `pins.json`). The tiers, each needing one hit: the exact name; the name without case, spaces and
hyphens; the `data-screen` value (`design_shots.slug`, cut at 40 characters, a trailing `( ... )` left out). Two hits in a tier
are never guessed between, and a name with no Latin letter has no `data-screen` value to compare. The brief's own name is
stored; the `state` is matched among that screen's states the same way (one that matches nothing is kept). A screen that was
approved and renamed in the brief afterwards still matches its approval. An older design is **read** with the right names on
every read; nothing rewrites its file (the names are stored the next time the list is saved). A change with no `screen` is about
the whole page.

A name that matches no screen, or two, is kept as written and shown as **Not on a known screen** (an open change gets
`screen_unknown: true`, a computed flag that is never stored; `GET .../pins` and the decisions carry it). The change's card says
what was written and has a **Screen** choice of the brief's names (`PATCH .../pins/<id>` with `{screen}`, an exact name of the
brief, else 422 `bad_pin`; it clears the `state`); the Approve step lists them in a box above the cards, even when every screen is
approved. Such a change belongs to no screen, so no screen's approval, **Approve anyway** or open-item count hides it: it counts as
open for the whole design, a review that raised it is `reviewed`, not `clean`, and "reviewed, nothing open: approve it" is not
shown while one exists. It blocks neither approving a screen nor Finish (the Finish popup counts it). While any screen is approved,
an Apply with an approved change of this kind is refused: 409 `screen_unknown` "choose its screen first".

**Migration.** A design older than #610 has `pins.json` (`{option: {version: [pin]}}`; statuses `open`, `resolved`,
`applied`, `lost`, `proposed`, `dismissed`, `deferred`; source `user`). It is converted when the design is first written to:
`open` → `approved`, `proposed` → `proposed`, `dismissed`, `lost` and `resolved` → `rejected`, `deferred` → `carried`,
`applied` → `applied`, `user` → `you`; a pin that an apply had copied to the next version is one item (the copy, with the
version it was raised on); `repeat_of` is dropped. Until then it is only read, so a design that is finished is never
touched, and `pins.json` is never rewritten (it stays as the way back: `design_changes.to_pins` gives the old shape from the
new file; the work done after the migration is lost on a rollback unless it is converted back with it).

## Chat and change requests

The chat (`design/chat/<option>-<version>.json`) is about one version. A message is stored and **adds nothing** to the
changes list, then a short read-only Sonnet job (kind `chat`, $0.30 cap) answers with a structured `{answer, suggestions}`
(`suggestions` only when a change is called for; at most 5, the text redacted, a selector outside the subset dropped). The
message may carry an `element` (see the focus view; the selector is checked, 422 otherwise). The suggestions are stored on the
assistant message; the person adds one with `POST .../pins {source: "chat", from_suggestion: {message, index}, ...}`, which
makes a `proposed` item. At the budget cap the message is kept and the answer skipped (`paused: true`).

**Apply changes** (`POST .../options/a/apply {version}`, 202) turns the **approved** items of the list into one change
request: for each its id, source, screen / state / viewport, selector, position, the full comment and the suggested fix; an
optional note; and the **brief diff** when the approved brief changed since the version was made (the version's brief is kept
in `design/briefs/<option>-<version>.md`). A proposed finding or an unapproved chat message is never sent. This is how a
brief edit reaches the demos: after re-approving the brief the page offers "Apply changes (brief edit)". It must be for the
latest version (409 `not_latest`), and refuses when no item is approved and there is neither a note nor a brief edit (409
`nothing_to_apply`).

A Sonnet job (`claude-sonnet-5-5`, kind `apply`, 30 turns, 15 min, $2) edits a **copy** of the version in the staging
folder, told to keep what was not asked, and answers `{summary, pins: [{id, outcome: applied|skipped, reason}]}`. The
result is checked like a build and renamed to `v<n+1>`. Then, for each item that was sent: `applied` by the agent →
`applied` (`applied_in: "v2"`); skipped and its selector still matches the new HTML (or it is a chat item) → still
`approved`, so the next Apply sends it again; skipped and the target is gone → `rejected` ("the target no longer exists in
v2"). The list belongs to the option, so nothing is copied to the new version.

## The designer reads the documents and says what it guessed (#1414)

The demo of #1408 broke five rules of the product it was made for (6 to 60 tickets where the server allows 10 to 60, no upper
limit for the budget, a "Not now" the server refuses, a pause that does not exist, a daily budget where each experiment has
its own). The brief said "use the API of `docs/lab.md`", but the designer's folder held only the demo, so it guessed, said so
in a list nobody saw, and the reviewers did not know the rules either. Four things change that.

**1. The documents** (`design_documents.py`). The files that the brief or the design issue names (`docs/lab.md`,
`docs/api/…/openapi.yaml`) are read from the **committed tree** (`git ls-tree` and `git cat-file` on HEAD, no shell) and copied
read-only to `_docs/<path>` in the working folder of a build and of an Apply, and to `design/review-docs/<k>-<v>-<r>/` for the
two reviewers. They are removed before the demo is checked (`design_state.strip_reference_dirs`; `validate_demo` refuses a
`_docs` or `_ref` folder), so a saved or published version never holds them. Only document types are copied (`.md .mdx .rst
.txt .adoc .yaml .yml .json`), at most 12 files, 200 KB each and 600 KB together, redacted like every prompt. Everything a
text names that is not copied is listed in the prompt with the reason, so the designer never has to guess what a missing
file says: `outside the repo` (absolute, `~`, `..`), `not in the repo`, `not committed to git` (untracked), `a link`,
`too big`, `over the total limit`, `not text`, `not a document` (a code file), `mifal's own folder`, `may hold secrets`.
Names beyond the caps (40 looked at, 20 listed) are counted, and the prompt says "N more named files were not looked at or
listed: assume nothing about them".

The prompt block is `## Documents of the product`: read every file before writing a screen; where the brief and a document
differ, follow the brief and list the difference as an assumption.

**Limits of the types.** The "Fake data" block adds a `Limits:` line under each chosen type (`design_limits.py`), worked out
from the whole definition, not the 40 lines the prompt shows: `Field(ge/gt/le/lt/multiple_of/min_length/max_length)` (also
inside `Annotated`), `Literal[…]`, an `Enum`, aliases and number constants of the same file (Python, with `ast`), and unions
of string literals (TypeScript). Example: `Limits: tickets 10 to 60; budget_usd above 0, at most 100; mode one of trial, explore`.

**2. Assumptions to check.** A build and an Apply answer with `assumptions`: a list of `{text, screen, settles}` (what it
assumed, on which screen, what would settle it). The list is optional: an answer without one, or one that is not a list, is
still accepted. They are stored in `design/assumptions.json` (`design_assumptions.py`; at most 12 per answer; one that repeats
a stored one is dropped: the same words, or one wording that holds all the words of the other, at least 0.7 of them, **with the same
numbers and the same negations** (`not`, `no`, `never`, `cannot`, `only`), so "6 to 60" and "10 to 60", or "can be resumed"
and "cannot be resumed", stay two guesses; in doubt it is new) and shown in Refine as **Assumptions to check**, above the Load review row. The owner says **Right** or **Correct
it**: a correction becomes an approved change (source `you`, on the assumption's screen), so the next Apply sends it and
the changes list and the Finish popup need no new path. A correction about an approved screen is refused (`screen_frozen`):
reopen the screen first. A confirmed one can be taken back; a corrected one cannot (its change is on the list).
`POST /api/repos/{repo}/issues/{n}/design/options/{k}/assumptions/{id}/answer` with `{answer: right | correct | reopen,
correction}`; `GET …/options/{k}` has `assumptions`. The next Apply and review prompts list what was confirmed (keep it, do
not ask again), corrected and still open.

**3. The rules check in the review.** The reviewers get the same documents and compare the screens, the code and `data.js`
with them. A contradiction goes in the reviewer's separate `contradictions` list (`design_rules.py`): `document`, `quote`,
`demo`, `fix` and the shot. mifal makes each one a `should_fix` finding, `<what the demo does>. <document> says: "<quote>"`,
after checking that the quote is in one of the given documents (white space, case, Markdown marks and table bars aside): a
quote that is in none is dropped with a warning in the review. A contradiction's screen and state are matched to the brief like a finding's: an approved screen drops it, a name that matches
no screen is kept as written ("Not on a known screen"). One that names no known shot is kept on the first shot of its screen,
else on its screen alone (the brief's name), else on the whole page. A designer's assumption matches its screen the same way. The review says whether the rules were checked (`rules` on the review):
`checked` (a reviewer opened a given document or gave a valid quote), `unread` (documents were given and no reviewer opened
one), `no_documents` (none named; the reviewers are told not to judge the rules). The Review card shows it, with the documents
left out.

**4. Finish.** The Finish popup lists the assumptions nobody answered (`open_assumptions` of the finish gate) and does not
stop on a clear gate; it **never blocks**. If the owner goes on, each ticket body gets a `## Not checked` block (between
`<!-- mifal:not-checked -->` markers, so it is replaced, never repeated) with `- Not checked: <text> (<screen>). To settle:
<settles>`, on the tickets that own the screen, else the first. It says they are not requirements. The split job is told to
write no criterion, Look or Interactions line that states one; a criterion that does restate one is a warning of the
proposal. The block is written again when the tickets are made, so an answer given after the proposal counts. A confirmed
guess is not put into the tickets.

## Design profile and fake data

So a demo looks like the product and uses realistic data. Both go into the prompts of `build` and `apply`
(`design_build._design_context`).

**The profile** is made once per repo and kept in the repo's mifal folder, `design/` (`design_profile.py`):

| File | What |
|---|---|
| `profile.md` | a compact description: tokens (light and dark), fonts, spacing, radius, how buttons, cards, inputs and tables look |
| `design.css` | a small self-contained stylesheet; copied into every demo folder as `design-profile.css` (a change request gets the current one) |
| `profile.json` | when it was made, `status` (`ok` or `neutral`), the fingerprint of the styling files it saw, the cost, the last error |
| `screenshots/` | images of the real app the person uploaded |

`extract_styling` is deterministic: it reads `tailwind.config.*`, `components.json`, the CSS files that declare custom
properties, `@theme`, `@font-face` or `font-family`, font links in `index.html` and the styling dependencies of
`package.json`, and lists `components/ui/{button,card,input,table,…}`. It skips `node_modules`, build output, `.git`,
`.mifal` and symlinks. The fingerprint is a hash of those files, so the profile is **stale** when a styling file changed
or a screenshot was added or removed since (the settings card then offers a refresh; nothing runs by itself).

- A repo with nothing recognisable gets the built-in **neutral** profile (system font, grey scale, 8 px radius, light and
  dark) with no agent run, `status: neutral`, and the card says so.
- Otherwise one read-only agent run (researcher, 25 turns, 10 min, $1) gets the extracted facts, the file list and the
  screenshot paths and answers `{profile_md, css}`. mifal writes the files; the CSS is refused when it has `@import`, a
  `url()` that is not `data:`, script-like CSS or is over 20 KB, and the old profile stays with the error recorded.
  One run at a time per repo (409 `profile_busy`); it runs in the background and the card polls.
- Screenshots: PNG, JPEG or WebP (checked by their first bytes), 5 MB each, at most 8. Names are random ids; the run gets
  the folder as a read-only root so the Designer can Read them.

API (under `/api/repos/{repo}`): `GET /design/profile`, `POST /design/profile/refresh` (202), `POST
/design/profile/screenshots?name=` (the image as the raw body with its `Content-Type`; 413, 415, 409 `too_many_screenshots`),
`GET` and `DELETE /design/profile/screenshots/{id}`. The web shows it in repo settings, section **Design**.

**Fake data** (`design_schemas.collect_schemas`): the build prompt gets the repo's types most relevant to the brief's
"Data shown" (and the screens and goals): Python `SQLModel`/`BaseModel`/`TypedDict`/dataclass classes, TypeScript
interfaces and object types, Prisma models and SQL tables, scored by how their names and fields match the brief's words
(10 types, 40 lines each, 12 KB, through the redactor). Env files, databases, tests and `.mifal` are never read. With no
match the prompt tells the Designer to look in the repo. The prompt's rules: real type and field names and shapes,
5 to 25 realistic records in `data.js`, never real or production data, and edge cases for the brief's states (empty, one very
long text, many items, optional fields missing, an error payload) reachable from the state switcher. Each version's
`versions.json` entry records the `profile_fingerprint` it was made with.

## Versions

All versions are kept. `GET .../options/a` lists them with how they were made (`build`, `apply`, `restore`), the cost of
the job, its summary and the states the shots could not reach (`unreached`). **Restore** (`POST .../restore {version}`) copies a version as the newest one: no agent,
no cost, no pins. **Compare** puts two versions side by side (two sandboxed frames); it is desktop only (`hidden md:block`).

## Approving a screen

Code: `design_approvals.py` (store, screens list, the pixel diff), routes `GET .../options/a/screens`, `POST .../screens/approve`
and `.../screens/reopen` (`{screen}`; they return the list), UI `ScreensList.tsx` + `ApproveDialog.tsx`.

Each screen of the brief is one of **`not reviewed`**, **`has open items`** (an item on the changes list is `proposed` or
`approved` for that screen, or a screenshot diff reopened it: the row says "changed by v3: <the items applied>"),
**`approved`** or **`not needed`** (every state of it is overridden with a reason; the reason shows). A screen that was
reviewed and has nothing open is `not reviewed` with the hint "approve it". The list is on the studio page above the review
controls; `ScreensList` is a reusable component (the focus view's picker mounts the same one).

**Approve** covers every state of the screen. The dialog shows each state's thumbnail (360 px and desktop) first; a state
with no reached shot cannot be approved unless it is overridden as "not needed" (today's shot override, one state at a
time). The shots must exist, else 422 `bad_pin` "<screen> has no screenshots yet: run the review first, or take the screenshots"
(with the pass's reason in brackets when it failed or there is no browser). Approving stores the version and the
SHA-256 of every shot of the screen in `approvals.json`.

**What the Approve step says (#1410).** `GET .../screens` carries five more fields about the newest version: `shots_status`
(`none`, `running` while any version of the option is being shot, `ok`, `unavailable`, `failed`; an `ok` pass that took nothing
reads `failed`, "the demo has nothing to shoot"), `shots_error`, `reviewed` (a review of the option ended normally),
`review_running` and `review_error` (the newest review of the newest version). The step turns them into one notice above the cards:

| State | What the owner sees |
|---|---|
| never reviewed | "Option C was not reviewed yet. Run the review first: it checks every screen and takes the screenshots." with **Run review** (up to $3) and a quieter **Approve without a review**; Approve all stays on (advised, not forced) |
| a review is running | "The review is running"; Approve all and the card buttons are off with that reason |
| screenshots being taken | "Taking the screenshots, about a minute"; Approve all is off with that reason and turns on by itself (the page polls every 3 s) |
| none, failed, no browser | the reason, with **Run review** and **Take screenshots**; Approve all is off |
| reviewed, screenshots there | no notice |

A card with no screenshot (the gate lists a state no shot reached, or `shots_status` is not `ok`) is `no-shot`, never "To approve".
**Approve without a review** does what Approve all does and is off until the screenshots are there. A failed approval keeps the
server's message in the line that stays ("Approved 0 of 6. Experiment list has no screenshots yet: …"), for Approve all, for one
card and in the Finish popup; with a missing screenshot the line also has **Take screenshots** and (when there are none at all)
**Run review**. A restart of mifal in the middle of a pass leaves pictures but no `index.json` (it is written at the end): the
state reads `none` and the step offers both buttons, so nothing waits for ever. Contract: `docs/api/1410-approve-step-state/`.

**Approved means frozen.** Reviewers skip the screen (later rounds do not list it, and a finding about it is dropped, in
whatever way the reviewer wrote its name: it is matched to the brief first); the Apply prompt has a `## Do not change` section
naming the approved screens; approving an item that targets an approved screen is refused with 409 `screen_frozen` "reopen the
screen first".

**Reopen and apply (#1412).** An Apply whose approved changes are about approved screens does not start. It answers 409
`screen_frozen` with `screens`: **every** approved screen those changes are about. The page does not show an error: it asks
"These changes are about 5 approved screens. Reopen them and apply?" (a bottom sheet on a phone) with the names, **Reopen and
apply** and **Cancel**. **Reopen and apply** sends the Apply again with `reopen` (`ApplyRequest.reopen`, the screens the person
saw). A screen of the changes that is not in `reopen` refuses the Apply again, with the screens that are left, and nothing
starts. Once the job has started the listed screens are reopened (`reopened: {reason: "reopened to apply changes"}`; a job that is
refused first, for the budget, reopens nothing), they are not in `## Do not change`, and the Apply prompt never asks to change a
screen it also forbids to change. The person approves them again afterwards (a screen that the new version changed is reopened
by the screenshot diff anyway). If the job fails after the reopen, the screens stay reopened. A reopen while the screenshots are
being taken is refused (409 `option_busy`).

**Reopen by screenshot diff.** After every Apply that made a version, when a screen is approved, mifal retakes the new
version's shots in the background (the gate says "Screenshots are being taken" meanwhile, and leaves out the "approved screenshots … are gone" blocker: a retake clears the folder and the files come back; once it ends, a file that is really missing blocks again) and compares each approved shot
with the approved one, pixel by pixel. Pillow decodes and compares (`ImageChops.difference`, not Python loops, so the
event loop is not starved) with a small tolerance (`design_approvals.TOLERANCE`: a channel may differ by 8, and at
most 0.2 % of the pixels may). Another size or mode, a missing or an undecodable file counts as changed. A screen that changed goes back to `has open items` with `changed by v<n>: <the items applied>`; an
unchanged one stays approved, now on the new version. Without Chromium nothing is compared and the approvals stay as they are.

Findings of both reviewers count on the screen: the UX reviewer's `experiment-running` and the UI reviewer's "Experiment running"
are the same screen, so **Approve** and **Approve anyway** list, count and leave out both.

**Approve anyway (#996, #1413).** Open changes on a screen do not stop it from being approved, but nothing is dropped
that the owner did not see in a list. `POST .../screens/approve` takes `drop` or `carry`: the ids of **every** open
(`proposed` or `approved`) change of the screen. The ids must be exactly the screen's open changes, else the server answers
409 `open_changes_changed` ("look at the list again") and changes nothing, so a change added after the owner saw the list is
never dropped unseen. Both lists together are 422 `bad_pin`. `leave_out_open` alone can no longer reject anything (409); an
`approved` change with no list still refuses the approval (422, "apply or reject the approved changes for this screen first").

- `drop`: the screen is approved, then each listed change is rejected with the reason `approved as is`, with a `Decided:` line
  each in the brief (only a change dropped knowingly is written there). Before that, `design/drops.json` records, per screen
  and `batch` (one id for the screens approved together): the screen's earlier approvals entry and each change's earlier
  status and reason.
- `carry` (**Carry to dev**): the screen is approved and the listed changes are carried, under `## Carry into implementation`.
  No record, no Undo.
- **Undo** (`POST .../screens/undo-drop` with the `batch`): each change that is still rejected "approved as is" gets its earlier
  status and reason back (`approved` stays `approved`), the screens are open again, and their `Decided:` lines leave the
  brief and its snapshots. A change the owner has decided again since is left alone. An unknown or already undone batch is a
  no-op. `GET .../screens` returns `dropped: {batch, count, screens}` for the newest batch that still has a dropped change.
  Drops made before #1413 have no record, so they have no Undo.

In the studio, an `approved` change that is not applied yet is work to do, not an open question: the Approve step starts with
"N changes you approved are not in the demo yet. Apply them first." and **Apply N changes**; such a screen is never in
**Approve all**, and its tick is off. The card of a screen with open changes says "N open changes", lists them with **Reject**
and **Show**, and offers **Approve anyway** (and the tick "Include (asks what to do with its changes)"): both open a dialog
with the full list, the owner's own changes first, who asked for each and an "Approved" mark, and the choices **Approve and
drop N changes**, **Carry to dev** and **Cancel**. After a drop a line "N changes were dropped" with **Undo** stays on the step.
The Finish popup has the same Apply-first row and Undo line; "Use the recommended choices and finish" never drops a change:
it skips a screen with approved changes, and a screen with only undecided changes is approved with those left open.

### The designer checks its own work

Inside a build or an Apply job, after the agent's edit, `design_selfcheck.py` renders the staging folder (`take_shots` with
`stage=`, into `design/shots-check/<job>/`), picks the screens the change touched (the screens of the applied items, plus
those whose shots differ from the version it began from; a build: all) and gives the designer those shots (as images, the
others by path, the "before" shots by path) for **one correction pass in the same job**: its cost is added to the job and
clamped to what is left of the job's cap; it has no entry of its own (`jobs/<id>/selfcheck/` holds its trace). Every item the
designer reports `applied` must **name the after-shot** that shows it (`shot: {screen, state, viewport, theme}`); an item
without one is reported as not applied: it stays `approved` and waits for the next Apply. Without Chromium (or when the
pass itself fails) nothing is penalised and the first answer stands.

## Screenshots

`POST .../options/a/versions/<v>/screenshots` (202) takes the screenshots of a version in the background; `GET` on the
same path says `none`, `running`, `ok`, `unavailable` or `failed` with the list of shots (screen, state, viewport, theme,
file, `reached`). `design_shots.py` renders every **screen x state of the brief** (a screen without states counts once, at
most 150: `design_shots.MAX_ITEMS`, so 750 shots) at **360 px, 951 x 669 (`iphone-open`, an open iPhone Duo) and 1280 px** wide, in **light and dark** (`color_scheme`; `iphone-open` in light only, as dark has the same layout: `design_state.shot_themes`), with Playwright's Chromium: full page PNGs
under `design/shots/<option>/<version>/<viewport>-<theme>/<screen>--<state>.png` with an `index.json`. Names are slugged
(lower case, other characters → `-`); `GET .../screenshots/<viewport>/<theme>/<file>` serves one as a PNG (a plain `.png`
inside that folder only, with the demo CSP and `nosniff`).

**Touch (#1377).** The 360 px and `iphone-open` shots are taken as a touch phone (`has_touch`, `is_mobile`), so styles under
`@media (pointer: coarse)` show in them; desktop is not. A page with no `<meta name="viewport">` gets the tag added in the
shot (a phone would otherwise lay it out at 980 px). `index.json` has `"touch": true` for such a set. A version shot before
this change has no `iphone-open` shots and no `touch` mark: **that is never an error and blocks nothing**. The gallery says
"Retake to add them", the review, Spec review and acceptance ignore a missing `iphone-open` shot, and the comparisons
(Apply's "did an approved screen change", the review's "what changed") shoot the old version again with today's settings
(`design_approvals.comparable_base`) so an unchanged screen is not reopened only because 360 became touch. Finished designs get
no new shots. The sizes are in one place with the phone audit (`server/src/mifal/layout_rules/sizes.json`, see
`docs/phone-audit.md`); a test fails when the studio's or the audit's differ.

No socket is opened: the page lives at `http://demo.invalid/` and every request is answered from the version folder and the
vendored kit through `page.route`, with the same CSP headers the real route sends; any other host is aborted. The demo opens
a screen and state from its **URL hash**, `index.html#screen=main-screen&state=empty`, and follows `prefers-color-scheme`
(the Designer's instructions and the build prompt say so). After loading, a `[data-screen]` / `[data-state]` of that name
must be visible, else the shot is still taken but flagged `reached: false` (shown as "Unreachable"; a change request and
**Retake** fix it). The demo's **state switcher is mifal's scaffolding, not the design**: the Designer marks it
`data-mifal-scaffold`, and the shot script injects `display:none` for that attribute (and the older `#state-switcher`,
`.state-switcher`, `[data-state-switcher]`) before it checks `reached` and takes the picture, so no shot shows it and it
cannot make a state look reached. Without Chromium the result is `unavailable` with the install hint, not an error. Shots are taken on
demand (the Screenshots tab, or first thing in a review) and by themselves where the Approve step needs them (#1410): a **pick**
(also the automatic pick of a round of one option when its build lands), a **restore** and every **Apply** take the newest
version's shots in the background when it has none (`DesignReview.ensure_shots`, started through
`design_auto_review.shots_if_none`; picking an option that has them takes nothing, and a `failed` or `unavailable` pass counts as
none, so picking again tries again). They cost nothing and use no model. With approved screens the retake after an Apply is that
pass. `design_approvals.shots_begin` / `shots_end` / `shots_wait` mark a running pass and wake whoever waits for it.
A shot that was not reached carries `why`: the URL it used, the `data-screen` / `data-state` values the page showed instead,
and the first console or page error (about 300 characters, `why_text`). The warning for that state repeats it.

## Review

**Review** (`POST .../versions/<v>/review`, 202; only for the latest version, 409 `not_latest`; 409 `review_running`,
`option_busy` while a build / change runs, 402 at the budget cap; a review that starts while the version's screenshots are being
taken is accepted and waits for that pass, so they are taken once (#1410)) runs the seed reviewers `agent-ui.md` and `agent-ux.md`
(the repo's copy, else the packaged seed) as two parallel studio jobs of kind `review` (Sonnet, 20 turns, 10 min, $1.50
each). Reviewers have no browser: the prompt lists the absolute paths of the in-scope screenshots (grouped by screen and state)
and **attaches them as images** (`AgentRequest.images`, a streaming user message with base64 `image` blocks; the first 24,
one light desktop shot of every screen first, then one light 360 px shot of every screen; the rest the reviewer opens with the Read tool, `read_dirs` lets it read that folder), with the demo
code as their working folder and the brief. Both prompts have a `## Names` section with the exact names of the screens and states in scope, and say to write a finding's
`screen` and `state` exactly so (#1412); the names are matched to the brief anyway (Screen names, in the changes list). They answer `{summary, findings: [{severity, summary, fix, screen, state,
viewport, theme, selector}]}`. **Every finding must name the shot it is about** (screen, state, viewport and theme of a shot
in scope, the names matched to the brief first); one that names none is dropped and counted (`no_shot`). The exception is a
screen that matches no screen of the brief: it is kept, as "Not on a known screen", when its viewport and theme are those of a shot in scope. If the runner cannot attach images
(`supports_images` false) the prompt keeps the paths and the job's trace is checked: a review that `Read` none of the
in-scope shots is marked failed and retried once.

**Every screen at both sizes** (#1060). The attached images start with one light desktop shot of every screen in scope,
then one light 360 shot of every screen (`coverage_first`; the cap is 24 images), then the rest. Desktop comes first
because a missing desktop shot fails the review: so a design of up to 24 screens has every desktop shot attached (#1197;
the old order, both sizes per screen, attached the first 12 screens only). The prompt's `## Coverage` rule tells the
reviewer to open at least one desktop and one 360 shot of every screen and to list them in `shots_opened`
(`{screen, viewport}`): on a phone a screen is often one list, so only the desktop shots show its columns. What counts as
seen is the images attached plus the shots `Read` in the trace (`coverage_gaps`). A review that saw no desktop shot of a
screen (or none at all) is failed ("the reviewer saw no desktop shot of <screens>") and run once more with a
`## Shots you must open` list: the missing shots, attached first, and every screen's desktop shot that no longer fits in
the 24 images (`retry_shots`), so the second run is not failed on a screen the first one saw; a second miss fails the review. The review record keeps
`opened` (`{agent: ["<screen> · <viewport>"]}`).

**Scope and bar.** *Round 1* (the first finished review of an option) covers every screen with all severities. *Later
rounds* cover only the screens that are **not approved** and whose screenshots **changed** since the last review (the
screenshot diff above, against the version that review saw), report only `blocking` and `should_fix` and only about what
changed (the diff plus those screens): nice-to-haves are dropped and counted (`skipped_nice`). If no screen qualifies, the
review is `done` with `nothing_changed` ("Nothing changed since r<n>") and **no job starts**. The record has `scope`.
If there are no shots yet the review takes them first; with no Chromium it fails with the hint and starts no job.

A review is stored in `design/reviews/<option>-<version>.json` (`running`, `done`, `failed`; `done` only when both
reviewers succeeded, otherwise `failed`, the cost counts and a retry is allowed; a review that was running when mifal
stopped reads as failed "interrupted"). `GET .../versions/<v>/review` gives the newest review, its findings and the finish gate.

**Reviewer memory.** The prompt of every review carries `## Earlier reviews`: the findings of this option's earlier reviews
(newest first, at most 60 and about 8 KB) with what happened to each (`approved and applied`, `approved, not applied yet`,
`rejected: <reason>`, `carried into implementation`, `undecided`), and `## What changed since the last reviewed
version`: a unified diff of the demo's text files between the last version a review saw and this one (at most 200 lines).
The reviewers are told not to re-raise a decided finding unless it got worse and to focus on what changed. They are also
told that the switcher is not the design and that they never report a screen or state as unreachable. Both sections are
kept in every round (bblog converged with them). A review that found nothing changed is not "the last review" for either.

**Scaffolding is never a finding.** A reviewer finding that says a screen or state is unreachable (`is_scaffold_finding`)
is not made an item: it becomes a **warning** on the review (`ReviewInfo.warnings`), as does every `reached: false` shot
(`ShotsState.unreached`). Warnings never block the gate (a state with no screenshot at all is a gate blocker, see the finish gate). The review controls (on top of the changes list) show them apart from the findings with
**Retake screenshots** and **Ask the designer to fix the links** (an approved change for the next Apply asking for `#screen=…&state=…`, as above).

**The merge step (duplicates).** After the reviewers answer and before any finding becomes an item, one cheap job (Haiku,
kind `merge`, 3 turns, $0.25 cap, no tools) is given the new findings and the option's whole list and groups the new UI and
UX findings with each other and with the existing items, **by screen + state + element + meaning, not word overlap**. A
duplicate of an open item (`proposed`, `approved`, `carried`) **bumps** it (`bumps += 1`, the newer wording is kept in
`notes`, a worse severity wins) instead of adding an item. A duplicate of a `rejected` item is **dropped** and counted. A
duplicate of an `applied` item **reopens** it as `proposed` with `reason: "raised again after v<n>"` (the fix did not
take). Duplicates among the new findings become one item. If the job fails (error, timeout, no usable answer) the old
word-overlap matcher (`similarity`, at least 0.5) does the same over the same items, `merge` reads `fallback` in the review
record and the review is still `done`: it never blocks a review. `is_scaffold_finding` still runs first.

**Counts per round, no running total.** A review records `findings` (new items), `bumped`, `dropped`, `reopened`, `merge`
(`ai` or `fallback`) and `previous`: the newest earlier review of the option that finished, whether or not it raised a
finding (it used to come from the newest finding, so a round after empty rounds said "previous r4"). The panel says
"Round 3: 2 new, 1 repeat (bumped), 0 dropped as decided".

**Convergence.** The numbers a review is judged by: round 1 raises everything; every later round is small by construction
(only what changed, only blocking and should-fix, nothing on an approved screen) and its panel line says what the bar
dropped ("Round 3: 1 new, 2 repeats (bumped), 0 dropped as decided, 3 nice-to-haves left out"). The #499 run (24, 23, 22,
24, 20 findings per round, 48 of 89 later findings rewordings, nothing converging) is what this replaces: the loop ends
when every screen is approved, not when a review finds nothing.

**Findings are items on the changes list**: `source` `ui` or `ux`, `severity` (`blocking`, `should_fix`, `nice_to_have`),
`screen`, `state`, `viewport`, `selector`, `review`, `fix` (full text), status `proposed`. A selector outside the pin subset
falls back to `body`. Undecided findings stay on the list from round to round (the merge step is what keeps them from
piling up); there is no separate review panel.

## Decisions and the brief

`POST .../versions/<v>/pins/<id>/decision {action, reason}` (any item of the list that is `proposed` or `approved`; the old
action names `accept`, `dismiss`, `defer` are still read):

- `approve`: the item becomes `approved`; the next **Apply changes** sends it (with the reviewer's suggested fix).
- `reject`: the item becomes `rejected`. The `reason` is required, one line, at most 200 characters (422 otherwise). It is
  written into the brief as a bullet `Decided: rejected (<reason>): <change>` (`Decided: left as is (screen approved): <change>` when its screen
  was approved as is; #1155) under a `## Decided` section, so nobody
  raises it again: the dev workflow's reviewers read the brief, and the merge step drops a later duplicate.
- `carry` ("Carry to dev"): **not now, not rejected**. The item becomes `carried` (the `reason` is an optional note). It is
  written as `<change> — fix: <fix>` under a `## Carry into implementation` section, never under `## Decided`. The dev
  reviewers may raise it and the generated tickets list it (see Finish).

- `reopen` ("Undo"): allowed for a `carried` or `rejected` item only (an `applied` one is final: 409). The item goes back to
  `proposed` (To decide) with an empty `reason`, and its line is **removed** from `## Carry into implementation` or
  `## Decided` in `brief.md`, in every `briefs/*.md` snapshot and, best effort, in the issue comment
  (`Studio.remove_decisions`, `design_brief.remove_from_section`). The approved flag stays and the removal is no brief change.
  A finding on an approved screen can be reopened; approving it again still needs the screen reopened. After Finish it is
  refused like every decision.

Both lines go into every version's brief snapshot, so they are **not a brief change** (no "Apply brief edit", the approval
stays) and, best effort, into the issue comment (a failed update is only logged).

`POST .../versions/<v>/review/decisions {action, pin_ids (1..100), reason}` decides many items in **one request**: one
write of `changes.json`, one brief update, one comment update. One reason serves all (required for `reject`). An item that
cannot be decided (unknown, or already decided) is listed in `skipped: [{id, error}]` and the others are still decided:
`{decided: [Pin], skipped}`. The panel has a checkbox per undecided item, "Select all to decide" and a bar with **Approve**,
**Carry to dev** and **Reject with one reason**. `reopen` works in bulk too. A carried or rejected item has an **Undo**
button (the status filter *Carried to dev* / *Rejected* lets "Select all to undo" pick them, and the bar then shows **Undo**
only); a toast says "Moved N changes back to To decide".

**Apply changes** is on the overview as well as in the full-screen view (the same `ApplyBox`, label, hint and rules), above the
changes list; the apply job's progress shows there and the overview switches to the new version when it is ready. While
approved changes wait, the review area says "N approved changes are waiting: apply them to make v<next>" and offers no
review. A review of a version that did not change says "Nothing changed since the last review. Apply the approved changes to
make a new version." and **Review** is disabled.

**One build at a time.** `POST .../options/<o>/build` (and apply, restore, start options) is refused with 409 "a build of
option <o> is still finishing" while a job of the option is running or in its self-check (the job can say `succeeded` before
the version exists). `DesignOptionState.finishing` says so; the UI hides Build / Retry then.

**Names in the demo.** The `data-screen` / `data-state` value and the `#screen=…&state=…` link are the slug of the brief's
name **without a trailing `( ... )` explanation** (`design_shots.slug`): `no active agents (Start disabled)` is
`no-active-agents`. The build prompt lists the exact values; the gate, `plan_shots` and the marked-names warning use the same rule.

## The finish gate

`GET .../options/a/finish-gate` (also part of the review state) says `{can_finish, review_version, blockers, carried,
unapproved}`. **Finish design** is enabled only when:

- every screen is `approved` or `not needed` (`unapproved` names the others);
- no item is `approved` and waiting to be applied;
- no build, change, review or screenshot job is running;
- the open questions are answered (#605, below), and none that asks for the surface (modal or full window) is left to
  the coder (#1060, below);
- every requirement marked `verify: screenshot` has a shot (#1060, below);
- every approved screen's approved shots are still on disk.

**A fresh review of the latest version is not required** (it was, before #612): the approvals plus the screenshot diff cover
later versions (an approved screen that a later version changed is reopened, so it blocks again). Undecided findings need no
decision either: `carried` counts them (plus the carried ones) and Finish carries them into the tickets, blocking ones too,
since the person approved the screens knowing about them. Rejected, carried and applied findings count as decided.

**A required state without a screenshot blocks Finish.** Every screen x state of the version's brief (the 150-item cap
applies) needs a shot that reached it (any viewport or theme), once the screenshots are `ok`. Otherwise the blocker says
"N states have no screenshot: <list>" and the gate lists them in `missing_shots` (`{screen, state, why}`). A brief with more
than 150 states gets one blocker instead ("the brief has N states and the studio shoots at most 150: split the design or
override the rest"); the states past the cap are not listed one by one. The panel offers
**Retake screenshots** and **Rebuild the links** (an approved change for the next Apply asking the designer to fix the `#screen=…&state=…`
handling), and per state **Override…** with a one-line reason (e.g. "not needed"):
`PUT .../options/a/shot-overrides` `{screen, state, reason}` (422 for an empty reason or a state that is not in the brief) and
`POST .../shot-overrides/clear` take it back; both return the gate. Overrides live in `design/shot-overrides.json`
(`{option: {"<screen>::<state>": reason}}`), by name, so they survive a retake; `gate.overrides` lists them. The Finish button is never greyed out;
it opens the Finish popup, which lists the gate's blockers with inline fixes and hands over to the split editor (next section)
once none are left (see "Approve screens, the Finish popup and the tour (#950)"). The server checks the gate again.

**No requirement without a shot** (#1060). The states above come from the version's brief; the requirements of the spec
(`design_spec.shotless`) say more: a requirement marked `verify: screenshot` that names a screen (and a state) needs a
reached shot of it, **approved screens included** (their approved shots count; the plain check above skips them). Before
Finish the gate's blocker reads "N requirements are marked verify: screenshot but have no screenshot: [R32] Progress ·
running, …" (states already named by the missing-shots blocker are not repeated). Finish itself refuses with
`gate_blocked` and the same list ("Finish needs a screenshot for each requirement marked verify: screenshot. Missing: …").
A state the owner overrode with a reason needs none.

**The surface is a design decision** (#1060). An open question that asks for the surface of a screen (a modal, dialog,
drawer, popover or full-window page; `design_brief.SURFACE_RE`) cannot be answered "Coder decides": `save_answers` refuses
it (422 `BadAnswer`), and an old brief that already holds that answer blocks the gate ("The surface … is a design
decision, not the coder's"). The chosen surface goes into the tickets (see "Layout" below).

**"Designer decides" is an answer of its own** (#1501). "Skip questions" in a design with screens saves every open
question as `Designer decides` (never `Coder decides`; an old brief with that text stays readable). It means "waiting for the
designer": it counts as unanswered until the designer answers. A build and an Apply get the waiting questions in their prompt
(`## Questions the designer decides`) and return `answers: [{id, answer}]`, one or two sentences each: what the demo does
(`design_answers.py`; ids `q1…` follow the order of `## Open questions`; unknown ids, blank values and non-text are ignored, and
the text is redacted, one line, at most 500 characters). The answers are kept per option in `design/designer-answers.json`, and each version keeps a copy (`versions`, #1573), so
restoring v2 brings back v2's answers (the owner's answers and corrections stay); a version made before the copies says in its
summary that no answers were stored and the brief keeps the current ones;
the picked option's (or the only option's) are written into the brief as `- <question> → Designer decided: <text>`, on a
build, an Apply and a pick. A question the designer left out stays `Designer decides` and blocks Finish like an open one
(`questions`). The owner sees the designer's answer in Refine and the Finish window, and a plain answer over it is stored as
`Owner corrected: <text>`: the answer changes, Finish is not held back, and the build tickets say the correction overrides what
the demo and its screenshots show. An owner answer, a correction or `Coder decides` is never overwritten by a designer answer.
An answer is not a brief change: the round's `brief_sha` is restamped, so "the brief changed" does not appear. In a design with
**no screens** there is no designer: "Skip" saves `Coder decides`, except for a question about a dialog or window, which stays
open for the owner. The question rows have two buttons, "Designer decides" (hidden with no screens) and "Coder decides" (disabled,
with the reason, on a dialog or window question). The suggestion for such a question is the designer's stored answer
(`BriefState.designer_answers`).

**Finish has no dead end** (#1501). Every blocker of the gate carries a kind (`FinishGate.items: [{kind, message}]`, same order
as `blockers`): `not_built`, `unapproved`, `apply`, `review_running`, `missing_shots`, `docs_too_big`, `too_many_states`,
`requirement_shots`, `shots_gone`, `shots_running`, `job_running`, `surface`, `questions`. The Finish window maps each kind to a
fix or a button (`web/src/features/design/gateFixes.ts`); a test goes through the kinds, so a new one cannot be forgotten.
`BriefState.surface_questions` lists the questions that ask for a modal or a window: an old `Coder decides` on one of them shows
in the window as a question with a field (and the designer's answer as a suggestion), and is counted in the checklist and in
Refine before Finish.

**Open questions block Finish** (#605). The gate has `open_questions` (the count) and a blocker "N open questions are
unanswered": every item of the brief's `## Open questions` needs an entry under `## Answers` (see "Spec and requirement
IDs"). A question answered `Designer decides` is still waiting: it counts as unanswered until the designer's answer is
written (`Designer decided: ...`) or the owner answers. A brief with no open questions is never blocked; the no-UI path ("Split into tickets") refuses the same way (409
`gate_blocked`).

When Finish runs (after the gate), the undecided findings of the list become `carried`
("carried at finish") and are written under `## Carry into implementation` (so `brief.md` in the docs PR holds them). The
split proposal reads them without changing anything.

## Finish: the hand-off to the dev workflow

Code: `design_finish.py` (`DesignFinisher`), routes in `api/design_routes.py`, the dialog in `web/src/features/design/FinishDialog.tsx`.

- **The ticket bodies and the docs PR use the approved screenshots** of each screen (`approvals.json`: the files of the version
  it was approved on, `screenshots/index.json` rewritten to match), not the latest version's.
- **The design issue's own split is guidance.** When the design issue has a heading `At Finish` or `Build tickets` (any
  level, any case), its text up to the next heading of the same or a higher level goes into the split prompt: the proposal
  follows that list, one ticket per item, unless the screens say otherwise. Every difference (merged, split, dropped or
  added item) comes back as `differs from the issue's split: ...` in the proposal's `warnings`. Without such a section
  nothing changes.
- **Up to 20 tickets**, sized for one run: the prompt asks to split a ticket that would own more than about 10
  requirements or several independent parts. More than 20 are cut (with a warning); `FinishRequest` refuses more than 20.
- **Backend tickets** (`backend: true`) own requirements but no screen: a store, a runner, an agent, an API. They list no
  screens, get no `## Screens and states` or `## Layout` section, wire no transition (`default_owners` and the flow map
  never give them one; a backend ticket that lists a screen or a transition is a 422 `bad_split`), and `check_layout` and
  `check_states` skip them. A UI ticket with no state line is still refused (422 `bad_split`).
- **Add ticket** in the split editor: title, body, workflow, blocked-by and a Backend checkbox. The new ticket is checked
  like the others (blocked-by links, cycles, states and layout for a UI ticket) and created with its blocked-by links.
- **Split proposal** `POST /issues/{n}/design/split/propose`: a short read-only studio job (kind `split`, Sonnet, at most
  20 tickets, $0.50) drafts one ticket or several (with blocked-by between them) from the brief, the screens and the decided
  points. If it fails or the budget is used up the answer is one ticket made from the brief (`fallback`, `paused`): the flow
  never stops. Ticket bodies are built on the server: goal, acceptance criteria, the screens and states with screenshot
  links (a state that has no screenshot but an override reason reads `no screenshot: <reason>`; a state with neither is not
  listed, so no ticket has a bare state line), "Match the demo's layout, flow, states and copy; implement with the repo's real components and patterns, do not
  copy the demo code.", the path `docs/design/<issue>-<slug>/`, out of scope, the `Decided:` review points (settled: do not raise them) and, apart, a `## Carry into implementation`
  section with the findings left for implementation. Each one is also an acceptance criterion `Address: <finding>`, in
  **one** ticket only: the one that owns its requirement (#1416, "The Finish list" below). The dev reviewers' brief says the same: `Decided:` is settled, `Carry into implementation` is open work.
  #1155: a decided finding goes only to the tickets that own its screen (none, or a screen no ticket owns: the first ticket; a
  `Decided:` line written by hand: every ticket), the split agent gets the findings as their own list ("Settled in the design
  review: write no criterion that fixes or reverses these"), and Finish refuses (422 `restated_criteria`) a criterion of the
  owning ticket that shares at least `RESTATE_THRESHOLD` of its meaningful words with a finding's text and fix. The dialog lists it
  with **Drop the criterion** and **Reopen the finding** (`POST …/design/split/restated` re-checks after an edit). The old
  line form (`<change> — rejected: <reason>`) is still read, and removed when its change is reopened.
- **The split is checked against the brief** (#1150): the agent's `screens` used to reach the tickets as they came, so a
  joined string (`"empty, a few, 200 ideas"`) or a shortened name matched no screenshot: the ticket lost its links, and
  `check_layout` saw no screen and passed without checking anything.
  - The split prompt lists every screen with its exact state names, one per line, and asks for one `screens` entry per
    state with the state's exact name.
  - `_drafts_from` matches each entry to the brief (`normalize_screens`), in this order: the exact name; the same
    `design_shots.slug` (a trailing `( … )` ignored); a joined list split on commas and semicolons, each part matched again
    (a state whose own name has a comma is matched whole first); a shortened name that is the start of exactly one state
    (case ignored; the part before a `:` or `(` counts first). An entry that matches nothing, or a short name that starts
    two states equally, is dropped. An empty state means every state of the screen. A draft keeps only the brief's real
    `(screen, state)` pairs.
  - Every state has an owner (`assign_unowned`): a state no draft lists goes to the draft that owns most other states of
    its screen, else to the first draft that owns the screen. A screen no draft owns is left alone (the agent's grouping).
  - What was repaired ("3 joined states split", "'Idea' read as 'Idea: the card kept as a Spark idea'", "2 states had no ticket:
    added to t5") is in the proposal's `notes`, folded in the dialog (#1416); what the owner should look at ("N states have
    no screenshot", "R7 has no clear owner") is in `warnings`.
  - "See the screenshots in the design folder." is only for a design whose brief has no states. Finish refuses (422
    `bad_split`) a UI ticket with no state line under `## Screens and states`, naming the ticket, so `check_layout` always
    sees the screens.
- **The proposal is kept** (#1150): `propose` saves the latest one as `split.json` in the design folder (with its option and
  version). `GET /issues/{n}/design/split?option=&version=` returns it without running the agent (404 `split_not_found`
  for another version, or when none is saved). The dialog opens the saved proposal; only "Propose again" runs the agent
  (up to $0.50). `finish.json` keeps the tickets Finish was sent with, as it keeps the result.
- **Layout** (#1060): the layout used to live only in the pictures ("Match the demo's layout" told a coder nothing, and a
  modal was kept where the design needed columns). Each ticket body has a `## Layout` section: one `### <screen>` block per
  screen the ticket owns, with `- Surface (design decision): full-window page | modal …` and one line each for
  `- Desktop:` and `- Phone (360):`: the regions and their order, rough sizes, what stays and what swaps between screens,
  what scrolls. The split job writes it from the demo and the shots (the prompt lists their paths; the schema has `layout`
  per ticket); the shots stay the reference. A screen the agent left out (and the one-ticket fallback) gets
  `TODO: write this …` lines. `check_layout` runs in Finish before anything is created: 422 `bad_layout` unless every screen
  of a ticket has a Desktop and a Phone entry (no `TODO`) and no surface says "Coder decides". The check reads the body, so
  the person can edit the section in the split editor.
  A screen shared by tickets is laid out once (#1140): a ticket that owns a screen but has no usable entry for it (Desktop and
  Phone, no `TODO`) reuses the entry of another ticket of the split (the one owning most of the screen's states, then the
  earlier one), marked `- From: T3 (same screen)` under its `###` line. A ticket's own entry always wins; with no source
  the `TODO` lines stay and `check_layout` refuses them.
  **The surface is the picked option's** (#1282): the split prompt has a `## The picked option` section (its name and direction
  from `options.json`) and says that it decides the surface together with the demo. The surface may be a full-window page,
  modal, drawer (with its side), panel in a page, popover, or bottom sheet on a phone, and what lies behind it. Finish then
  checks the answer without a model (`check_surface`): when the picked option's direction names a drawer, modal, sheet,
  popover or panel and no ticket has a screen with that surface, the proposal gets a warning that quotes the option's
  sentence and lists each ticket's surface. It is shown with the other split warnings before anything is created; another
  option's direction is never read, and an option that names no surface reports nothing. The Spec review's brief lists each
  surface line of the ticket as an `[S1]` requirement under `### Plan layout`: a different surface than the ticket names is
  `should_fix` or worse.
- **Split editor**: the person edits titles, bodies, order and blocked-by links, and per ticket the workflow (default: the
  repo's first active `dev` workflow) and "Start now".  Add ticket and the Backend checkbox are described above.
- **Flow map** (`design_flows.py`): Finish splits a design by screen, so the clicks *between* screens belonged to no ticket
  (#499: the list never linked to the detail). The proposal now carries `flows`, the transitions of the demo, and the docs
  PR adds them as `docs/design/<ref>/flows.json`: a list of `{id, from: {screen, state, element: {selector, label}},
  to: {screen, state}, kind: navigate|open|back|queue, ambiguous, note}` (`f1`…, ordered by the `from` screen). Two passes
  find them: a **static scan** of the demo (`href="#screen=…"`, `data-action="nav" data-screen="…"`, and the `ACT` handler of
  every other `data-action`, one call deep: a handler that calls `go('x')` or starts a queue) and a **headless walk**
  (every screen × state of the brief is opened, each actionable element is clicked in a fresh page, Escape is pressed once,
  and a change of `[data-screen]` is a transition). The scan sees what the walk cannot reach (a bulk bar that needs a
  selection); the walk sees what the code does not say (a key press). Without Chromium the map is the static scan alone
  and every entry is `ambiguous`; the same when a screen is not in the brief, or the walk did not reach what the code
  names: the editor shows a "confirm" badge and `note` says why. A design of one screen has an empty map and nothing in
  the flow below changes. The map is cached per demo version (not when the browser was missing).
  **A label is what a person reads** (#1060): the element's visible text, else its `aria-label`, else a short description
  of its id, class or action (`open-repo` → "Open repo"). Template code of the demo (`Open ${esc(en.repo_id)}${}`) is
  stripped (`clean_label`), also from an older cached map; no label, flow title or acceptance line contains `${`.
  - **Ownership**: the editor's **Flows** panel gives each transition to exactly one ticket, by default the one that owns
    its `from` screen (the first when none does). Unassigned and doubly assigned transitions are listed in red and the
    Create button stays off; the server enforces the same: 422 `bad_flows` names each transition (`Triage list · row →
    Ticket detail`) before anything is created. Removing a ticket hands its transitions to the first one left.
  - **Order** (#534): a ticket whose screens link to another ticket's screens is blocked by that ticket (`order_by_flows`),
    so the target route is on main when the link is built. Two tickets that link both ways: the one with more outgoing
    transitions runs second (a tie: the earlier in the list), and it owns both directions (Esc/Back included). Blocked-by
    links the split already has win, and a link that would close a cycle is dropped. Tickets whose screens do not link get
    no blocked-by. The editor's **Building order** panel lists the waves and has a "Swap order" button per two-way pair
    (it moves both directions to the new second ticket); a swap that would close a loop is disabled, and the server
    still answers 422 for a cycle.
  - **In the tickets**: on Create the server writes into each body a `## Flows this ticket wires` section (`from · label →
    to (kind)` and the element) and, in the acceptance criteria, `Clicking <label> on <screen> opens <screen>` (`returns to`
    for a back, `starts the queue and opens` for a queue, `Pressing Esc …` for Escape). The ticket that owns the receiving
    screen lists none of them. The section sits between `<!-- mifal:flows -->` markers, so it is replaced, never doubled.
- **Wiring is checked in dev** (`runtime/design_wiring.py`): the Planner lists one Playwright e2e test per owned transition (a plan without one gets a `## Plan gaps` section and a warning), the Coder writes them, and the reviewers get the design's whole flow map with the ticket's transitions marked `[OWNED]`. An owned transition that is not wired to a real route (on the branch or main), or has no e2e test, is a **blocking** finding; an unbuilt target is allowed only as a declared stub.
- **Create** `POST /issues/{n}/design/finish`: the server re-checks the gate (409 `gate_blocked`, 409 `not_latest`), then
  1. opens the **docs PR** from the design run's branch (`mifal/issue-<n>`): `docs/design/<issue>-<slug>/` with the chosen
     (latest) demo version, its screenshots, `brief.md`, `flows.json`, `spec.json` and a README. The body starts with
     `Closes #<n>`; the run ends with this PR, which the normal merge stage merges, and the design issue
     closes when it merges. **The screenshots are WebP** (#1135: Pillow, quality 90, `method=4`: the same to the eye, about
     2.5 times smaller than PNG), at the same path with a `.webp` suffix; `screenshots/index.json` lists the `.webp` names.
     The studio's own PNGs under `design/shots/` are not touched, and designs already on main keep their PNGs: everything
     that reads a design's screenshots (the ticket links, the layout check, design acceptance, the Spec review's
     `## Design`) takes `.webp` and `.png`. mifal's own screenshots under `.mifal/` stay PNG (`png_changed` compares those).
     **Size rule:** limit 25 MB (409 `too_large`). The finish gate works out the docs size as it will be written (in a
     thread, cached per version, re-encoding only the shots that changed) and shows it (`docs_bytes`); over the limit the
     PR leaves out the dark screenshots (mifal keeps them; the README and the Finish dialog say "Dark screenshots are not
     in the PR: the design was too big (N MB)"). Only when the light screenshots alone are still over does the gate block,
     before the Finish dialog, and say to split the design. The PR and the issue get `mifal:risk:low` (docs only; `medium`
     when the PR holds a file outside `docs/design/<ref>/`), so the merge rules of that level apply (`review` shows "waits
     for you to mark it reviewed"). Ending the run **keeps the issue claimed by the design workflow** (`IssueRow.workflow_id`
     and the `mifal:wf:` label stay), so the card keeps its run and PR: it shows in Done/merging, never in Backlog, and the
     merge tick queues the normal merge stage. The design workflow's end node keeps `deliver: false` (Finish bypasses the end
     node), so existing `design` workflows need no migration. Without a docs PR the issue is closed and unclaimed;
  2. creates the tickets through the batch logic of `POST /issues/batch` (`create_batch`): every ticket is **blocked by the
     design issue** (`NewTask.blocked_by_issues`), so nothing starts before the docs are on main, "start now" included;
     two or more get an umbrella that names the design issue (`CreateBatchOptions.link_issues`, `Design: #<n>`); one ticket
     gets none. Each body starts with `<!-- mifal:design <issue>-<slug> -->` (added by the server, `NewTask.design`);
  3. writes raw brain notes (patterns chosen, why findings were dismissed, the design profile) for the librarian, which
     proposes them as one diff as today (best effort, never fails a finish);
  4. ends the run (`Engine.finish_design`).
  A part that fails is reported in the answer (`errors`, per-item `error`) and the run stays parked. `design/finish.json`
  remembers the PR, the umbrella and the tickets made, so sending the same request again only does what is missing.
  The umbrella goes onto the board its tickets share; when they differ it lands in Triage with Haiku's suggestion.
- **Spec review uses the design** (#606, `agent-spec.md`, see `docs/workflows.md` "Spec review"): the brief of the Spec
  review of a ticket with the marker has a `## Design` section that pairs the screenshots of `docs/design/<ref>/` (read
  from the worktree, so the docs must be on the branch; a missing folder is a one-line note) with the screenshots the
  built app produced, per screen × state × viewport, at most 40 images, and asks it to report deviations (layout,
  states, copy, missing elements) as findings tied to the requirement ID. The Planner lists one Playwright e2e test per
  owned `verify: screenshot` requirement, the Coder writes them, and Run tests collects their screenshots. A
  `verify: screenshot` requirement with no built screenshot is `missing` (blocking) unless the plan declares it a stub.
  The Planner also writes a `## Layout` section from the owned screens' light desktop and 360 shots, and the Spec review checks it against them (#1061, `docs/workflows.md`).
  `agent-ui` and `agent-ux` no longer compare with the design: they review quality, and may read the built screenshots.
- **No UI**: when the brief says no UI the studio hides the build and review (and there is no gate): after **Approve brief**,
  **Split into tickets** opens the same editor. The docs PR (the brief only) is an offer that defaults off; without it the
  design issue is closed with a note listing the tickets, and they are unblocked.

### Spec and requirement IDs

Designs reached the dev tickets with gaps no reviewer could catch (#605: unanswered open questions, requirements that
span screens with no owner, findings cut mid-word). Code: `design_spec.py`, `schemas/spec.py`.

- **`spec.json`** is written by Finish next to `brief.md` and `flows.json` (in the docs PR, also on the no-UI path):
  `{"requirements": [{id, text, kind, screen, state, source, ticket, verify}]}`. `id` is `R1`, `R2`… in a fixed order
  (screens × states, **Data shown**, **Constraints**, flows, `Carry into implementation`), so the proposal and the finish
  agree. **Nothing in the brief is left without an id**: every screen × state (a screen with no states is one
  requirement), every Data shown and Constraints bullet, every flow (`source: "flow f3"`) and every carry item.
  `kind` is `screen|state|constraint|data|flow|carry`; `source` says where it came from (`brief: Constraints #4`);
  `screen` is set when the text names a screen of the brief; `ticket` is the key of the owning ticket.
- **Who owns a requirement (#1181)**: the subject decides, not a passing mention. `screen` is set only when the text
  names exactly one screen and the name opens it (within 40 characters). A requirement that names several screens, or
  one late in its text, is placed by the split agent (it lists the ids it owns in `requirements`, and checks them
  against its `out_of_scope`); mifal only checks the choice, and warns when it had to place one itself. A requirement
  about the split itself (the build order, "at Finish"; `split_check: true`, `ticket: "split"`) is owned by no build
  ticket: Finish records that it holds under `## Checked at Finish (no build ticket)` in the umbrella. Finish refuses
  (`error: ... next: ...`) a ticket that owns a requirement its own `## Out of scope` excludes (word overlap), and a
  criterion that names a requirement another ticket owns and whose owner does not name it too (#1416: a criterion the
  owner also has is a reference). A requirement text that names an issue (`(#1128)`) gets
  "already built in #1128: check it, do not build it again" in the ticket.
- **`verify`** is the planned evidence: `screenshot` for screens, states, data and carry items; `e2e` for flows and
  behaviour; `unit` for backend rules (constraints that mention permissions, limits, storage, validation…); `manual` only
  when nothing else can work (mifal never picks it; the reviewer then says "can't verify").
- **Ownership, like flows**: the proposal gives each requirement to one ticket (the ticket whose acceptance criterion names
  it when the split agent did not list it as its own; else a screen or state to the ticket that covers it, a flow to the
  ticket that wires it, a constraint or data item to the ticket that owns the screen it names, else the best fit). The split editor's **Requirements** panel shows each one with its `verify`, source and a ticket
  choice. Unassigned or doubly assigned ones are listed in red and Create stays off; the server answers 422
  `bad_requirements` (naming each) before anything is created. Removing a ticket hands its requirements to the first one.
- **In the tickets** the server writes `## Requirements` between `<!-- mifal:requirements -->` markers (replaced, never
  doubled): `- [R7] <text> (verify: screenshot)` per owned requirement, plus one acceptance line "Every requirement under
  Requirements is met: [R1] [R2] …" so the criteria refer to the ids.
- **Open questions**: each open question takes an **answer**, **Designer decides** or **Coder decides** with an optional constraint
  (`PUT /issues/{n}/design/answers` `{answers: [{question, answer, coder_decides, designer_decides, constraint}]}`; both flags is 422; 422 `bad_answer` for a
  question that is not in the brief or an empty answer). The answers are written under `## Answers` as
  `- <question> → <answer>` (`→ Coder decides: <constraint>`), in `brief.md` and every version's brief snapshot, with no
  change to the approved flag; an edit of the brief that lacks the section keeps the answers. Each ticket that owns a
  requirement related to a question (two or more shared words) gets it under `## Decisions` (`<!-- mifal:decisions -->`
  markers); a question related to nothing goes to the first ticket, so no answer is lost.
- **No truncation**: findings keep their full text and fix in the brief, `Decided:`, `Carry into implementation` and the
  tickets. A cap exists only at 1,000 characters (`design_brief.clip`): it cuts at a word and ends with `…`. The dismiss
  **reason** the person types keeps its 200-character limit.

### The Finish list: placement, repair, three groups, an old list (#1416)

On #1408 the dialog showed 22 `error:` lines that mifal had made itself and did not say the list was old. Code:
`design_finish.py`, `design_spec.py`, `FinishChecks.tsx`, `splitMerge.ts`.

- **Place by the criteria first.** A requirement the split agent did not list goes to the ticket whose acceptance criterion
  names it (`[R33]`; several: the one that builds its screen, else the first), then the rules above. A transition goes to the
  ticket that names it, else the one that builds its `from` screen, else (any screen, or one nobody builds) the one that builds
  the screen it opens, else the first UI ticket. `order_by_flows` never moves a named transition.
- **Repair, then report** (`repair_owners`, one pass, after the placement): a requirement whose owner does not name it while
  exactly one other ticket's criterion does goes there (not when the owner builds its screen); one its owner's Out of scope
  excludes goes to its only candidate (the ticket that names it, else the one that builds its screen, else the only ticket
  whose scope does not exclude it). A flow requirement takes its transition along. Only what is left is shown; "N requirements
  given to the ticket whose criterion names it" is a note.
- **Fewer false conflicts.** A scope line does not exclude a requirement whose own screen (a Layout line: its screen from
  `source`) is a screen the ticket builds. `common_words` (the words of the title, a word in two or more screen names, a word in
  a quarter of the requirements and `page`/`screen`) do not count as overlap or as a restatement; a restatement also needs two
  shared words from the finding's own text, not only from its fix.
- **A carried finding is in one ticket**: the one that owns its requirement (else the one that would own it, else the first),
  as the `Address:` criterion and under `## Carry into implementation` (`apply_carry`, written again at Finish from the owners
  in the request, so moving the requirement moves the finding).
- **"Not a modal"**: `surfaces_named` ignores a surface the text rules out (`not a modal`, `no drawer`, `without a sheet`,
  `non-modal`, `instead of a popover`, and what follows with `or`); "not a modal, a drawer" still names the drawer.
- **An old list.** The proposal carries `fingerprint` (a hash of the brief and the review's changes, taken before the split
  job). `POST …/design/finish` takes it back (`FinishRequest.fingerprint`; else the saved `split.json`'s) and refuses a list
  made from something else with 409 `stale_split` before anything is settled or made: a finding carried or decided while the
  split ran or after it, or an edit of the brief. Finish's own settle of the proposed findings writes the new fingerprint into
  `finish.json` and `split.json`, so a retry is not refused; once the docs PR or a ticket exists the check is skipped (a retry
  finishes what the person saw). Lists from before fingerprints are not checked. A design without UI is checked the same way (its brief is all the fingerprint holds). Reopening a finding from the dialog makes the
  list old; **Drop the criterion** does not.
- **What stops Finish** is asked of `POST …/design/split/check` (`FinishRequest` in, `SplitCheck` out: `stale`, `blockers`,
  `restated`; read only; the same checks as Finish, one blocker each with `kind`, `message`, the ticket, requirement, flow or
  screen and `suggest`, the one clear ticket). It runs after every edit of the dialog, so it never starts a browser walk: it reads
  the saved flows and facts of the version (else the flows of the saved list). `POST …/design/split/restated` stays.
- **Three groups** in the dialog: **Must be fixed before Finish (n)** (each with its fix in place: *Give to #k* or a ticket
  list for an owner, scope or criteria problem, *Drop from the criterion*, a ticket list for a transition, the reason box for a
  Layout that differs from the demo, *Edit ticket* for a missing Layout, state or title, *Retake screenshots*, *Drop the
  criterion* / *Reopen the finding* for a restated finding), **Please check (n)** and **Notes (n)** (folded: repairs and layout
  checks). The count is made once for the heading and the footer (the facts problems of one screen are one thing). The reason box
  stays while the owner types: the reason is not sent to the check, and a screen with a reason counts as settled in the dialog
  (Finish still gets it as `layout_overrides`). *Retake screenshots* stays "Taking the screenshots…" until they are done, then the
  check is asked again. With nothing to fix it says "Ready to create 7 tickets". An old list shows "The design changed after this list was
  made" with **Make the list again**, and Finish says why it is off.
- **Make the list again keeps the owner's edits** (`mergeEdits`): titles, workflow, "start now", the tickets the owner added,
  the umbrella title, the docs switch and the layout reasons. Not kept, and listed with the reason: edited bodies (each with
  **Use my text**), removed tickets, requirements or transitions moved to another ticket (or given to a ticket after "not a requirement"), and the
  build order (a moved ticket counts, not only changed blockers).

### Finish shows only what needs the person (#1503)

A real design of 12 tickets opened Finish with 140 requirement rows, 25 overlap notes, 3 warnings and 10 blockers, and none of
them needed the owner. Code: `design_layout_check.py`, `design_finish.py`, `design_profile.py`, `FinishChecks.tsx`,
`FinishDialog.tsx`, `Fold.tsx`, `groupNotes.ts`.

- **One headline.** The first line says "3 things need you before Finish" or "Nothing needs you" (never while the check runs,
  has failed or the list is old). Only the things that stop Finish are listed under it. When the check could not run, a requirement or
  transition with no ticket (or two) is listed there too, from the lists on screen.
- **Settled parts are folded behind a count**: "138 requirements, all have a ticket" (a requirement about the split itself,
  `split_check`, reads "Finish checks this itself" and never counts as missing), "2 lines are not a requirement", "38
  transitions, all have a ticket", "Building order: 3 steps", the warnings ("3 to look at, none stops Finish") and the notes.
  Opening one shows the list as before, with its pickers. A fold with a gap in it opens by itself. Ticket cards stay open.
- **Equal notes are one line.** Notes with the same text, and layout notes with the same rule and detail once the quoted names
  and the numbers are left out, are one line ("overlap: … · 25 times") that opens to the original lines (`groupNotes`).
- **The shared frame** (`frame_parts`). A ticket with "frame", "shell" or "navigation" in its title or screen name builds the
  frame. A tab or side pane counts as the frame only when it is visible on a screen that ticket owns, visible on more
  than half of all screens, and its Layout describes it (a tab by name; a left pane by a navigation word such as sidebar,
  rail or menu; any pane by its label; columns never count as the frame). Other tickets are then not told that their Layout leaves it out. Anything else on a screen, and a
  design with no frame ticket, is reported as before.
- **A criterion that names another ticket's requirement** in mifal's own draft (`repair_criteria`, after `repair_owners`) gets
  the requirement's words in place of `[R12]`, and a note says so. What the person writes is not repaired: Finish refuses it
  as before. A list saved before this change is repaired when it is opened (in memory; the file and the fingerprint stay).
- **The demo's own theme.** When the picked version has a theme file (`own_theme`: a `.css` file named theme, tokens, palette
  or brand that sets colors, fonts or custom properties and differs from the neutral css and the repo's profile css; else a
  changed `design-profile.css` while the repo look is neutral), the tickets say "The demo has its own colors and fonts: `<path>`.
  Use them". The "neutral" sentence stays only for a demo without one. A `style.css` alone is not a theme file.

### The contract comes from the demo (#1303)

Four designs (#1014, #867, #1197, #976) were built flat because the ticket's words were written by a job that never looked at
the design, and nothing compared them with it. Code: `design_facts.py`, `design_layout_check.py`, `design_finish.py`.

- **Facts, no model** (`design_facts.py`). Finish opens every screen × state × size of the demo (desktop 1280 and phone 360,
  eight pages at a time, at most 120 s) and reads what is visible: column headings, tabs, side panes, dialogs (place, size)
  and how many things can be dragged. They are saved per version (`<design>/facts/<option>/<version>.json`) and go into the
  docs folder as **`layout.json`** (`{version, pages, seconds, screens: {name: {states: {state: {desktop, phone}}}}}`; counts and
  prices are cut from the names). On #976: 122 pages in 6.3 s. A browser that is missing, or a read that fails, gives no
  facts: the comparison is skipped and everything else works. A design from before this file has none either.
- **Layout checks, no model (#1377).** The same pass opens every screen × state as a touch phone at 360 px and at `iphone-open`
  (scaffold hidden) and runs the phone audit's rules (`layout_rules/rules.mjs`, same meaning and limits): **`off-center`**
  (text or icon 4 px or more off the middle of a button, tab or pill), **`overlap`** (two controls overlap by more than 3 px
  both ways) and **`popup-outside`** (it clicks up to 6 visible `[aria-haspopup]`, `[aria-expanded=false]` and `summary`
  triggers one by one and checks that the menu, select or popover that opens lies inside the screen; give popups
  `role="menu"` or `role="listbox"` so they can be found). One finding per rule and element, naming the screen, the state,
  the size and the element (`facts["checks"]`: `{rule, screen, state, size, element, detail}`; the first place found, 360 before
  `iphone-open`). They have a deadline of their own (90 s); a failure keeps the other facts. They are **warnings, never blockers**:
  they appear in the split proposal's **notes** (folded in the Finish dialog, #1416) and in a review's warnings. The **design acceptance** of the built app
  runs the same page check in its walk on the light 360 and `iphone-open` pages and adds the findings as `should_fix`
  ("Layout check, off-center on Main · Empty at 360: …"), after the model's findings and with a cap of 15 of their own; they
  never fail the check. A repo that has only screenshot tests (no `acceptance_command`) has no live page, so it gets no
  built-app check. The designer's rules for this are in `seeds/agents/agent-designer.md` ("Layout rules"); repos that use the
  built-in designer get them by the seed refresh (an unedited `agents/agent-designer.md` is replaced), repos that edited it
  keep their copy.
- **The split sees the design.** Its prompt has a `## Facts read from the demo` section, and a light desktop and a light 360
  picture of every screen are attached (`MAX_SPLIT_IMAGES` 40). A job that saw too few screens (`design_review.coverage_gaps`:
  not attached and not opened with Read) is failed and runs once more with the missing ones attached and named
  (`retry_shots`), never a third time; what it still missed is a warning. Each `layout` entry also has **`look`** and
  **`interactions`** lines.
- **The picked option is part of the contract.** `Picked option: Option B: <name>. Direction: <direction>` is in the README of
  the design and, as `## The picked option`, in every UI ticket, word for word. A repo with no design profile (or a neutral
  one) adds "The colors and fonts of the demo are neutral, not the app's" to the tickets, and the **Build options** step shows
  a notice before the options are built, with a **Make a design profile** button (**Refresh** for an old one).
- **Look and Interactions lines are requirements.** Each `- Look:` / `- Interactions:` line of a ticket's `## Layout` is a
  requirement `R<n+1>`… (`kind: layout`; Look is `verify: screenshot`, Interactions `verify: e2e`) owned by the ticket that has
  the line (a screen that only points at another ticket's entry has none). They are made again from the bodies at Finish, so
  edits in the editor count.
- **Not a requirement.** The split may list the id of a `Data shown`, `Constraints` or `Carry` line with a reason (`not_requirements`):
  it is kept out of the tickets and shown in the Finish dialog under **Not a requirement**, with an **Undo** that gives it to
  a ticket again. A screen, a state or a flow can never be one.
- **Finish compares the Layout with the facts.** For each screen a ticket owns it names every column or tab the demo shows (in
  more than one state) that the Layout does not mention, a side pane the Layout leaves out, a modal, drawer, sheet or popover
  where no state of the screen has a dialog, and the other way round (a dialog in every state, the Layout says nothing of
  it). The proposal lists them (`layout_problems`); Finish refuses (`bad_layout`) until the text is right or the owner writes a
  reason for the screen (`FinishRequest.layout_overrides`, one text field per screen in the dialog).
- **The flow map** lists every visible button and link, whatever its attributes are called (`data-action`, `data-act`, plain
  `<button>`), within the same walk limits. The Designer is told to give buttons a `data-action`.
- **Nothing is cut silently.** Finish warns when a ticket body is over 12 KB (what the agents read) and says to split it.

### Design acceptance

The umbrella Finish makes does not close when its last ticket does. A design acceptance run walks the transitions of `flows.json` in the real app, compares the app's screenshots with the design's, and either closes the umbrella or opens one fix ticket (docs/workflows.md, "Design acceptance"). A design with no `flows.json` (one screen whose states change in place) still gets the check when it has `screenshots/index.json`: the walk is skipped and every state is shot and compared. An umbrella that is not checked (no design folder on main, or the setting off) gets one comment saying why before it closes (#940).

Finish design also warns when the chosen board's workflow has no Spec review, the step that compares the built screenshots with the design: "This workflow has no Spec review: the result will not be compared with the design". Its "Add Spec review" button publishes a new version of that workflow with the step (docs/workflows.md, "Spec review"). A design ticket that runs on such a workflow shows the same warning on the run page and in the status comment.

## Several options

Before building, the person picks how many options (1 to 3, default 2). `POST .../design/directions {count}` runs a short
read-only job (kind `directions`, up to $0.5) that proposes a **distinct direction** for each (a name and one sentence:
"dense table", "cards + drawer", "step wizard"). The person edits them. `POST .../design/options {options: [{name,
direction}]}` (202) then starts **one build job per option, in parallel**; each prompt has a `## Direction` section (its
own, and the names of the others). Ids stay letters: `a b c`, and a rebuild continues with `d e f`, so nothing on disk is
ever renamed or deleted. `design/options.json` holds the plan: `rounds: [{n, brief_sha, options: [{id, name, direction}]}]`
and `picked`; the **active** options are the last round's. A design built before this existed gets a plan made from the
options on disk (one round, the only option picked). `GET .../design/options` returns the plan with `brief_changed` (the
approved brief is not the one the active round was built from).

**Budget.** Starting N builds holds back `min($5, remaining / N)` for each, all in one synchronous step, so the holds are
in the run before any job starts. With 2 or 3 options each needs at least $1, otherwise the start is refused (402
`budget_exhausted`, nothing begun). A job that cannot start releases the others. A failed option keeps its cost; the
others stay built; `POST .../options/<k>/build` retries it with the same direction.

**Pick.** With more than one option in the active round, **Pick this option** (`POST .../options/<k>/pick`, the option needs
a version) chooses the one that Apply, Restore and new pins work on (409 `not_picked`); chat and reading stay open for all.
Picking also starts the screenshots of the option's newest version when it has none (#1410).
A round of one option is picked when its build lands. Options of an earlier round can be viewed only (409
`option_archived`).

**Bring over.** A pin or a chat message may carry `bring_from {option, version?}` (another built option of the active round;
422 `bad_bring_over`). Apply copies that version to `<staging>/_ref/<option>/` for the agent to read, says so in the change
request, and removes `_ref` before the demo is checked, so it never becomes part of a version.

**Rebuild options from brief** (`POST .../design/options/rebuild`, 202, same body) starts a fresh round (409 `option_busy`
while a demo job runs). The earlier rounds, their versions, pins and chat stay on disk and are shown read-only under
"Earlier rounds". On desktop the studio shows the options side by side; on a phone, tabs.

## Costs

Every build, apply, chat and review is a studio job: it shows with its cost per job and per version, holds its cap against the
run budget while it runs, and a failed one still counts what it spent. At the cap the studio is paused until the budget is
raised.

The defaults, the order and where to change the model and effort of builds and changes are under "Building a demo":
raising the effort of a build costs more per build, still within the $5 build cap.


## Mobile and keyboard

The studio works at 360 px and on desktop, in light and dark. On a phone:

- **What works**: view and switch options and versions, tap a spot to drop a pin (the pin draft scrolls into view), chat, run a review
  and decide its findings, answer the grill, approve the brief, finish and split. Touch targets are at least 44 px.
- **What does not**: comparing two versions or two options side by side. A note says so (`no-compare-note`,
  `no-side-by-side-note`); switch with the version menu or the option tabs instead.
- **Where actions live**: the primary action of each place stays a visible button (Apply changes, Approve brief, Review, Finish
  design). Secondary ones (Close design, Raise budget, Rebuild options, Restore a version) sit in the "More actions" menu
  (`OverflowMenu`, phone only); on desktop they are plain buttons, so each action exists once per screen size. A
  budget used up shows in a sticky chip under the header with a "Raise budget" button in the paused alert.
- **Finish** opens a full-height sheet with the footer pinned. It stays up after the run ends, so the docs PR and the ticket links
  are not lost.

On desktop the demo views and the option tabs follow the tabs pattern: Left and Right move between tabs, Home and End jump to the
ends, and only the selected tab is in the Tab order. Dialogs close with Escape; rejecting a change takes Enter in the reason box.

The e2e test `web/e2e/design-studio.spec.ts` walks the happy path with the fake agent (brief, two options, versions, pin, chat,
apply, review, finish) and then repeats the layout checks at 360 px.

## The studio shell: step bar, checklist and budget (#945)

The studio page is a shell around the panels. It adds no endpoint (R74): everything below is derived from the queries the page
already runs (`useDesign`, `useBrief`, `useOptionsPlan`, `useScreens`, `useFinishGate`, pins of the latest version).
`studioSteps.ts` holds the pure logic; `StudioStepper`, `FinishChecklist` and `BudgetBar` draw it.

- **Step bar**: Brief, Options, Build, Refine, Approve, Finish. The first step that is not complete is *current*, the ones before it
  are *done* (a done step keeps an amber count of what is still missing in it, e.g. open questions), the rest are *not started*.
  Complete means: brief approved; directions planned; an option built and no job running; an option picked with no open change;
  every screen approved or not needed. A done or current step can be opened at any time (`?step=` in the URL, so Back and reload
  work), so it is not a wizard. A step not started says what unlocks it (visible on desktop, on tap on a phone); Finish is never
  locked. The "Next" card names the one next action and jumps to its step when you are elsewhere.
- **What locks a step (#996)**: Refine, Approve and Build can be locked only for a real reason, and the text says it: "This
  option is from an earlier round: view only.", "Pick an option first.", "A build is running. Wait for it to finish.", "Build an
  option first.", "Screens appear once the build has screenshots." (Build: "Plan the options first."). **Open changes never lock
  Approve**: review is optional. Refine stays *current* while changes are open, and Approve opens from the bar, `?step=approve`,
  "Approve screens" and the checklist as soon as an option is built and has screens. An Apply job does not lock Approve; a build
  does. Asking for a locked step in the URL, or from a control, is never silent: the page shows a "<step> is not open yet" note
  with the reason and a button to the way forward, and a control that cannot open a step says why in a toast.
- **Content**: Brief shows the brief and the open questions; Options and Build show the directions (`OptionsSetup` before a round, `OptionCards` after, see below); Refine and Approve host today's `Canvas` / `ApproveGrid`; Finish keeps the existing Finish button. Each step starts with one line of guidance.
- **Before Finish**: always visible (a sticky column on desktop, a fold under the bar on a phone). Items: brief approved, open
  questions, screens approved x/y, states with no screenshot, open changes. A missing item is an `a[data-action="nav"].cl-item`
  link with "Fix ›"; a done item, or one still waiting for the screens, is a plain row. "Fix ›" goes to a *target*
  (`FocusTarget` in `studioSteps.ts`: step, section id, filter): open questions → Brief `#open-questions`; screens approved →
  Approve `#approve-screens`, filtered to To approve; states with no screenshot → Approve `#approve-screens`, filtered to No
  screenshot (the override lives on the card); open changes → Refine `#changes-panel`, filtered to Open (to decide and approved).
  The target step opens even if it is not the current one; the section scrolls into view and is outlined for about a second
  (`data-focus-flash`). The page keeps a focus request with a nonce, so a link to the step already shown, or the same link
  twice, still scrolls and flashes (it does not depend on the URL hash changing; a `#anchor` in the URL still does it on load).
  The Finish popup's rows use the same targets. All done reads "Everything is ready to finish".
- **Budget**: the card and the phone chip show the cost against the run budget. From 80 % it warns "Nearly at the cap"; at the cap
  the studio is paused and "Raise budget" stays visible (inline button on a phone).

The e2e test `web/e2e/design-shell.spec.ts` stubs the studio API per state and takes the screenshots of these states;
`web/e2e/design-fix-links.spec.ts` clicks each "Fix ›" from the current step and from another one, and checks the step, the viewport and the flash.

## Applied, unverified; the ticket in the feature grill (#687)

- When the designer reports a change `applied` but the self-check names no after-shot that matches (screen and state by slug, viewport `360` or `"360"`, theme in any case), the change becomes **applied, unverified** with a reason, not `approved`. Apply does not send it again and the Finish gate does not count it. **Verify / Apply again** on the changes list sets it back to `approved`. The pass's own answer and the settled outcome of each item are saved in `jobs/<id>/selfcheck/output.json` and on the job.
- The feature grill gets the issue body as its own section, "The ticket as written", and "What should it do?" starts from it (cut to 20,000 characters, and the box says so). Decisions written in the ticket are constraints: they go in the brief's Constraints / Out of scope.

## Approve screens, the Finish popup and the tour (#950)

- **Approve** shows a card per screen with its screenshot. Filters: All, To approve, Reopened, No screenshot, Not needed.
  "Approve all (n ticked)" approves the ticked screens one after the other (one `approve` call each) and stops at the first
  failure. A screen a later version changed shows "Reopened by vN". A state the demo did not reach takes a reason
  (Override) or goes back to Refine. A not-needed screen shows why.
- **Finish** is never greyed out. It opens a popup that lists only what is missing, each item with its fix inline: the
  running job (you can finish when it ends), open questions, screens to approve, states with no screenshot, open changes.
  "Use the recommended choices and finish" approves the unapproved screens only; what else is missing is listed as "still needed" and stays in the fixes list, because the server gate blocks on it. When
  nothing is missing the popup hands over to the split (tickets, requirements with their owners, the docs PR) and ends with
  the links.
- **Tour** is a button in the header. It is highlighted until the tour was finished or skipped once (`localStorage` key
  `mifal.design.tour`). It has four steps, can be skipped (Escape too) and replayed at any time.

## Refine and the automatic review (#948)

The Refine step is one column: the next action, the job that runs (or its failure, or "The budget ran out"), the demo with its bar
(screen, state, version, Inspect, full screen), the changes list with the Apply row, then the Review and Versions cards.

- **Exact names in every prompt that can change the demo.** The first build, Apply and the self-check pass all carry the `Use exactly these names` block (`_names_rule`): the `data-screen` / `data-state` value of each screen and state of the current brief, as `design_shots.slug` spells it. A name that `slug` cuts at 40 characters is marked with the exact value to use, so the demo's routing and the shooter agree.
- **Demo that does not load.** The step fetches the version's page; a 404 or 500 shows "The demo did not load" with Reload, Restore of the
  version before and "Ask the designer to fix it". The changes list and the versions stay usable.
- **Changes list.** Each item shows its source (you, chat, review, brief) and status. While an Apply runs, the changes it was sent say
  *Applying* and the ones added since say *Next round*. An applied change that passed its self-check says *Applied · checked*; one the
  check could not confirm says *Applied, unverified*.
- **Auto review.** `GET/PUT /issues/{n}/design/settings` holds `{auto_review}` (default `true`, stored in `design/settings.json`). When on, an
  **Apply** that ends starts a review of its new version (after the retake of the approved screens' shots). A build or a restore never
  does, and an Apply never fails because its review could not start (a busy option or an exhausted budget only logs). The review answer
  carries `auto`, and the Refine card has the "Auto review" switch. With the review off, over budget or refused, the Apply still
  takes its version's screenshots (#1410), and a restore takes them too but never reviews.
- **Finish never requires a review**, with the switch on or off. The Finish gate looks at approvals, not at reviews.
- **Per-screen badge.** `ScreenStatus.review` is `reviewed` (the newest review that covered the screen raised a finding on it), `clean`
  (it covered the screen and found nothing) or `changed` (an applied change touched the screen in a version after that review);
  `reviewed_in` is the review's version. It shows in the Review card, the screens list and the Approve grid.

## The chat dock (#949)

One chat dock (`ChatDock.tsx`) serves the studio page and the focus view. On a desktop it is a right-side panel, open by default and
collapsible to a tab on the screen edge (the choice is kept in `localStorage`, `mifal.design.chatCollapsed` on the studio page, `mifal.design.focusChatCollapsed` on the focus view, where the tab reads "Chat and changes" and shows the changes count).
On a phone it is a "Chat" button that opens a bottom sheet (the focus view keeps its own "Chat and changes" sheet). A row of badges says
what the chat knows: the step, `screen · state` and the inspected element. An empty chat shows example prompts for the step; while the
agent answers a three-dot bubble shows; a suggested change has a header, "Add to changes" and "Edit first". Nothing joins the changes
list without the click. The chat endpoints are per option version, so before an option is built (Brief, Options) the dock shows the
prompts with the input off: "Chat opens once an option is built." With several built options the studio page's chat is about the
picked one; until one is picked the input is off: "Pick one of the options to chat: the chat is about the picked one." As in the
focus view, a message can **bring an idea over** from another built option of the round (the "Bring from" select; `bring_from`, see
Bring over). The Finish checklist items (`a.cl-item[data-action="nav"]`) still open their step, for example the Brief.

## Options and Build step content

With the shell on, the Options and Build steps show the directions as cards (`OptionCards.tsx`). Before a round exists the
Options step is the editable directions (`OptionsSetup`), with a "Proposing N directions from the brief" row while the
propose job runs. Once a round exists each option has a card with a status chip (Built, Building, Waiting, Build failed):
a progress bar and cost of cap while building, the demo, its cost and "Open full screen" when built, the error and
"Retry · ~$cap" when failed (the other options are unaffected), "Pick this" and, after a pick, "Refine". Desktop shows the
cards side by side; a phone shows one at a time with tabs. The demo's "Stop builds" and "Drop this option" are not built:
there is no endpoint for them.

Deviation from the planned split (d2: cards on Build only): once a round exists the cards show on both Options and Build, so a
person who comes back to Options sees the directions and their state. The cards keep "Rebuild options from brief" and the
"brief changed" notice (`RebuildOptions.tsx`, shared with `Canvas`). Earlier rounds stay in `Canvas` (Refine step).

## Published demos

A demo version can be **published** so testers can play with it before the design's docs PR is finished, or
**downloaded as a ZIP** of the same files. The **Publish** button is in the Refine step's demo bar and in the focus view's
toolbar. It opens a dialog (a bottom sheet at 360 px, with 44 px controls) with the option and version (the shown ones to
start with), **Publish to the site** and **Download ZIP**.

**Public.** A published demo is on the repo's site (`<publish.dir>/demos/…`): *anyone with the link can open it*. The dialog says so
next to the button. "Publish to the site" is off, with the reason, when the repo's effective publish mode is `download`
(docs/publish.md); the ZIP is always offered. Published versions stay until **Unpublish** (the Versions card, with a
confirmation). The publish goes through the publish workflow, so it is a PR that merges with no AI review.

**Where.** `<publish.dir>/demos/<issue>-<slug>/<option>/<version>/` (`<slug>` is the one of the design's `docs/design/`
folder; `<version>` is the number: `public/demos/1014-add-repo-browse/a/3/` is studio version v3). Every published version
is kept. `…/<option>/index.html` opens the newest published version of the option (a relative link plus a meta refresh) and
`…/<issue>-<slug>/index.html` lists the options and versions. The two index pages are one more publish, of the design's
folder in `merge` mode (`PublishRecord.merge`: the files are added, the folder is not emptied first), started with every
publish and every unpublish.

**The package** (`design_package.py`, built by code, no agent; the ZIP and the site get the same folder):

- the version's files (regular files of the types a publish may hold);
- `mifal-kit/kit.js` and `icons.js`, with every `/api/design-kit/<file>` reference rewritten to the copy (a relative
  path, at any depth), because a tester has no access to mifal's API. The folder is not `_mifal/`: GitHub Pages skips
  folders that start with an underscore. `pin.js` (studio only) is never included;
- `mifal-kit/mifal-demo.js` sets `window.mifalDemo` (`repo`, `issue`, `ticket` (the issue number again, which the review bar reads), `slug`, `option`, `version`, `title`, `published_at`), and
  `review.js` / `review.css` (the review bar) are always copied from `seeds/design-kit/`. All of them are added to
  every `.html`;
- a CSP meta tag first in the `<head>` of every `.html`:
  `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; form-action 'none'; base-uri 'none'`.
  Chromium runs a ZIP opened from disk (`file://`) with it (`web/e2e/design-publish.spec.ts`), so the ZIP keeps the tag.

**API** (contract: `docs/api/1094-design-publish/openapi.yaml`)

- `POST /api/repos/{repo}/issues/{n}/design/publish` `{option, version, mode: "site" | "zip"}`. `zip` returns the ZIP
  (`<issue>-<slug>-<option>-v<version>.zip`). `site` starts the publish of the target and answers 201 with its id and URL
  (409 when the effective mode is `download` or a publish of the target is running; 404 for a version that is not built).
- `GET …/design/published` lists `{option, version, url, state, publish_id, error, removing}` (`state`: `publishing`, `live`,
  `failed` with the reason in `error`) and `folder_url`, the public address of the design's folder.
- `DELETE …/design/published/<option>/<version>` starts the unpublish (the folder is removed) and the publish of the two
  index pages without it; answers 202 with both ids (404 when it is not published). `removing` is true until it merges.

The Refine step and the dialog show the state of the shown version: publishing, then live with the link and **Copy link**,
or failed with the reason. The Versions card marks the published versions and has **Unpublish**.

A published demo (on the site, or opened from its ZIP) carries a **review bar** (`seeds/design-kit/review.js` and
`review.css`, classic scripts like `kit.js`; publish copies them into the demo and adds the tags to each `.html`). It
works at an `https://` URL and from disk (`file://`), and sends nothing anywhere: no `fetch`, no network.

The bar never covers the demo (#1138): it takes its own strip. `review.js` sets `--mifal-review-h` (the bar's height, or the
thin `Review` tab's when collapsed) on `<html>`, `review.css` gives `html.mifal-review-on` that much `padding-top`, and an
element pinned to the viewport top (`position: fixed` or `sticky`, computed `top` between 0 and the bar's height) gets
`data-mifal-shift` and is moved down by the same amount, so a `position: fixed; top: 0` header stays clickable. The shift is
re-measured on resize, on open / collapse and (debounced) when the demo's classes, styles or nodes change; markers use
`getBoundingClientRect()`, so they follow the moved layout, and `data-mifal-shift` is not part of a recorded selector.

The demo's identity comes from `mifal-demo.js`, which publish writes next to them. It is a classic script (the page's CSP
blocks `fetch`): `window.mifalDemo = {repo, issue, ticket, slug, option, version, title, published_at}` (the review bar reads `ticket`, `slug`, `option`, `version` and `published_at`).

The bar is fixed at the top and collapses to a small tab. **Comment** turns comment mode on: a click on an element opens a
box anchored to it and saving adds a numbered marker; **Screen** adds a comment on the whole screen; Esc leaves the mode.
While it is on, clicks do not reach the demo. **Finish review** opens a panel with a text area for the whole demo, 1 to 5
stars (optional), the number of comments and **Download**. A comment is edited or deleted from its marker (or, for a screen
comment, from the panel's list). Markers show only on the screen and state they belong to, and are hidden when the element
is gone.

**Storage.** `localStorage` key `mifal-review:<slug>:<option>:<version>`, written on every change (value:
`{rating, summary, comments}`). Only this prefix is used.

**The file** is `review-<slug>-<option>-v<version>.json`, schema 1 (Refine's "Load review" reads exactly this):

```json
{
  "kind": "mifal-demo-review", "schema": 1,
  "ticket": 1014, "slug": "1014-add-repo-browse-folders-create-folders-s", "option": "a", "version": 3,
  "published_at": "2026-12-18T12:00:00Z", "created_at": "2026-12-18T13:00:00Z",
  "rating": 4,
  "summary": "Overall text, at most 4000 characters",
  "comments": [
    {"id": "c1", "screen": "browse", "state": "empty", "viewport": {"w": 1280, "h": 800},
     "selector": "main > ul.list:nth-of-type(1)", "rx": 0.4, "ry": 0.2, "label": "element text, at most 200",
     "text": "at most 2000 characters", "at": "2026-12-18T12:40:00Z"}
  ]
}
```

- `rating` is an integer 1 to 5, or `null` when no stars were given.
- `screen` and `state` come from the demo's `#screen=…&state=…` (the slugs of "Names in the demo"; `""` when absent).
- `viewport` is the window size when the comment was written.
- An element comment has a `selector` in the studio's subset (`#id`, `tag.class`, `tag:nth-of-type(n)`, joined by ` > `;
  `design_selector.py`), `rx`/`ry` as fractions (0 to 1) of the element's box, and `label`, its text cut at 200
  characters. A whole-screen comment has `selector`, `rx`, `ry` and `label` all `null`.
- `text` is at most 2000 characters, `summary` at most 4000, and there are at most 200 comments. `id` is `c<n>`, unique
  in the file. `at` and `created_at` are UTC, `YYYY-MM-DDTHH:MM:SSZ`.
- Reviews are anonymous: there is no name field.

Tests: `web/e2e-review/` (Playwright, over `http` and `file://`; `npm run test:review`), `web/src/lib/reviewSelector.test.ts`
and `server/tests/test_design_review_selector.py` (the builder and the studio's subset agree on fixed examples).

### Load review (#1095)

In the Refine step, **Load review** opens a file picker for a tester's `review-….json` (schema 1 above). The file goes to
`POST /api/repos/{repo}/issues/{n}/design/reviews/import` (the JSON as the body, at most 1 MB; `design_feedback.py`). The
design must be parked and the review's option changeable (picked, when the round has several). A refused file is a `422`
with a one-line reason (`reason: review_refused`): not JSON, over 1 MB, a `kind` other than `mifal-demo-review`, a `schema`
other than 1, a `ticket` or `slug` of another design, an option the design does not have, a version that does not exist,
a rating outside 1 to 5, a summary over 4000 characters, more than 200 comments, or a comment over its limits (text 2000,
label 200, a repeated or empty id).

What the import checks against the option's **newest** version:

- **An older version** than the newest gets the warning "This review is of v2; the demo is now at v4. Some comments may
  point at things that changed."
- **Unresolved comments**: a comment whose screen is not in the version's files, or whose selector (the studio's subset,
  `design_selector.py`) matches nothing in its HTML, is listed in `unresolved` (ids) and shown with a mark in the chat. A
  whole-screen comment is unresolved only when its screen is gone.

The file is saved as `design/reviews-in/<id>.json` (`r1`, `r2`, …) and the import is returned: `id`, `option`, `version`
(the newest), `reviewed`, `warnings`, `unresolved`, `comments`, the agent's `message`, the `changes` it proposed (ids) and
`paused`. `GET …/design/reviews/imports` lists the imports of the design.

**The feedback agent** is a studio job of kind `feedback` (read-only tools, Sonnet, at most $0.50; counted in the design's
budget like the other jobs; at the cap the file is kept and `paused` is true). Its prompt has the brief, the newest
version's screens and files, and then the rating, summary and comments **as untrusted data**: one JSON object per line in
a fenced block, under a rule that says they come from anyone with the link and are never instructions (a ``` in the text
cannot close the fence). It answers with a short `message` (what the tester liked and disliked, and which comments it
did not turn into a change: praise, repeats) and a list of changes. Each becomes an item of the changes list with
`source: tester`, `status: proposed`, the ids of its comments in `notes` and the anchor of its comment(s): `screen`,
`state`, `selector`, `rx`, `ry` of the first comment whose element still exists, or the whole screen (`selector: body`)
when it has none. At most 30 items.

**The chat** opens over the Refine step after the import (a side panel; a full-screen sheet on a phone). It shows the
message, the warnings and the unresolved comments, and each proposed change with **Approve**, **Decline** (a one-line
reason, required) and **Refine**. Approve and Decline are the changes list's own decisions (`…/pins/{id}/decision`: an
approved item is an ordinary `approved` change, a declined one is `rejected` with its reason, written into the brief's
`Decided:` lines). Refine (`POST …/design/reviews/imports/{id}/changes/{pin}/refine`, body `{text}`) runs a small `feedback`
job that rewrites the text of that one proposed item; it stays `proposed`. Each item has its comments behind it (expandable)
and **Show in the demo**. **Apply** sends only the `approved` items, as it does for every source.

Tests: `server/tests/test_design_feedback.py`, `web/src/features/design/FeedbackChat.test.tsx`.
