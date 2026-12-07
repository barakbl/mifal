# Design studio (feature design, part 1)

The foundation for the Feature design workflow: a built-in `design` type, a run parked at a studio stage, one-shot
studio jobs under a run budget, and demos served in a sandbox. The studio's actions come in later tickets.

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
an option in the sandboxed frame. "Close design" ends the run.

## Studio jobs and the run budget

A job is one short agent call for a parked design run (`mifal/studio.py`, `POST /issues/{n}/design/jobs`). It starts at
once, outside the run queue and the slots, and is recorded in `run.json` as a `studio_jobs` entry (id, kind, status,
model, cost, turns, prompt and output files under `design/jobs/<id>/`). Per-job caps are the request's `max_turns`,
`timeout_s` and `max_budget_usd`, as for the other chats.

The run budget is `studio_budget_usd` (default $10). It counts studio jobs only. When a job starts its cap is held back
(at most what is left), so parallel jobs cannot pass the budget together; the real cost replaces the hold when the job
ends. At the cap the next job gets `402 budget_exhausted` and the studio shows "paused"; `POST /issues/{n}/design/budget`
raises it (only up).

## State on disk (in the run folder)

```
design/brief.md
design/options/<k>/v<n>/…     the files of one demo version
design/pins.json
design/reviews/
design/profile.json           a reference to the repo profile
design/jobs/<id>/             prompt.md, output.md, trace.jsonl of a studio job
```

The files are the truth; `runtime/design_state.py` builds every path. A demo file resolves only as a plain file strictly
inside its version folder: `..`, absolute paths, backslashes and symlinks are refused.

## Serving a demo

`GET /api/repos/<repo>/issues/<n>/design/demo/<option>/<version>/<path>`. Only html, css, js, svg, png, json and woff2
are served. Demos are written by agents, so they are untrusted:

- The web app renders them only in `<iframe sandbox="allow-scripts">`, never with the same-origin token: the demo is an
  opaque origin and cannot reach mifal's API, cookies or storage, or the parent page.
- Every served file carries `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; font-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; sandbox allow-scripts`.
  There is no `connect-src`, so `fetch`, XHR and WebSocket are blocked, and no form can go anywhere. The `sandbox`
  directive keeps a demo opened in its own tab an opaque origin too.
- Also `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.

Checked in Chromium: `script-src 'self'` works from the sandboxed frame, while `parent.document`, cookies, storage and
`fetch('/…')` are blocked.

## The vendored demo kit

`seeds/design-kit/` ships with mifal and is served from `/api/design-kit/<file>`: `kit.js` (`window.kit`: `state`,
`effect`, `html`, `esc`) and `icons.js` (`window.icons`). Plain classic scripts, no CDN, no per-demo npm. `pin.js` is
the third file; demos do not load it (see Pins).

## The Design brief

The first stage is a **feature grill** (`kind: "feature"`, quick / normal / deep, with per-question research). Its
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

The agent never writes into a version. It works in `options/a/.build-<job>/` (not a version, so never listed or served).
When the job succeeds the folder is checked and renamed to `v1`; otherwise it is deleted, the job is marked `failed`
with the reason, and its cost still counts (a retry is allowed). The check (`design_state.validate_demo`): an
`index.html`; only the served types; no symlinks; at most 200 files and 5 MB; **no inline `<script>`** (the demo CSP is
`script-src 'self'`, so it would silently not run). Reachability is a soft check: the Designer marks screens and states
with `data-screen="<name>"` / `data-state="<name>"`; names from the brief that are not found become `warnings` of the
version (shown, not a failure).

A job whose process died (a restart) stays `running` on disk; the next read of the option marks it `failed`
("interrupted") and frees its budget hold.

## Pins

The demo is an opaque-origin sandbox, so the studio page cannot read its DOM or clicks. mifal adds
`<script src="/api/design-kit/pin.js">` to every served `.html` **at serve time** (so restored and older versions have
it too; the CSP is unchanged). With **Add pins** on, a click in the demo posts `{source: "mifal-pin", type: "pin",
selector, rx, ry, label}` to the page. The page accepts messages only from its own frame's window, checks the shape and
the selector strictly (`pins.ts`), and shows a draft to comment on. The page sends the open pins back so the script draws
numbered markers at `rect(selector) + rx/ry` (hidden when the target no longer resolves).

Selectors are a tiny subset, so a version can be checked on the server: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined
by ` > ` (`design_selector.py`; the server rejects anything else with 422). Positions are best effort: elements a demo adds
at run time cannot be found in the static HTML.

Pins live in `design/pins.json` as `{option: {version: [pin]}}` with `id`, `selector`, `rx`, `ry`, `text` (redacted),
`status` (`open`, `resolved`, `applied`, `lost`), `reason`, `carried_from`. Only the latest version takes new pins;
`open` and `resolved` can be toggled.

## Chat and change requests

The side chat (`design/chat/<option>-<version>.json`) is about one version. A message is stored, then a short read-only
Sonnet job (kind `chat`, $0.30 cap) answers. At the budget cap the message is kept and the answer skipped
(`paused: true`).

**Apply changes** (`POST .../options/a/apply {version}`, 202) turns everything open into one change request: the
open pins (selector, position, comment), the user chat messages no version has applied yet, an optional note, and the
**brief diff** when the approved brief changed since the version was made (the version's brief is kept in
`design/briefs/<option>-<version>.md`). This is how a brief edit reaches the demos: after re-approving the brief the page
offers "Apply changes (brief edit)". It must be for the latest version (409 `not_latest`), and refuses with nothing to
apply (409 `nothing_to_apply`).

A Sonnet job (`claude-sonnet-5-5`, kind `apply`, 30 turns, 15 min, $2) edits a **copy** of the version in the staging
folder, told to keep what was not asked, and answers `{summary, pins: [{id, outcome: applied|skipped, reason}]}`. The
result is checked like a build and renamed to `v<n+1>`. Then, for each pin that was sent: `applied` by the agent → the old
pin is `applied`; skipped and its selector still matches the new HTML → a copy (`carried_from: "v1/p2"`) is open on the
new version; skipped and gone → `lost` ("the target no longer exists in v2"). Applied messages get `applied_in`.

## Versions

All versions are kept. `GET .../options/a` lists them with how they were made (`build`, `apply`, `restore`), the cost of
the job, its summary and warnings. **Restore** (`POST .../restore {version}`) copies a version as the newest one: no agent,
no cost, no pins. **Compare** puts two versions side by side (two sandboxed frames); it is desktop only (`hidden md:block`).

## Costs

Every build, apply and chat is a studio job: it shows with its cost per job and per version, holds its cap against the
run budget while it runs, and a failed one still counts what it spent. At the cap the studio is paused until the budget is
raised.

