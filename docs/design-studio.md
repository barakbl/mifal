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
`effect`, `html`, `esc`) and `icons.js` (`window.icons`). Plain classic scripts, no CDN, no per-demo npm.

## The Design brief

The grill runs first in the studio, with the `feature` kind (`GrillContext.kind = "feature"`, carrying the design issue's
title and body). Questions cover users and goals, the main flows, screens, their states (empty, loading, error, many
items), the data shown, permissions, mobile and what is out of scope; quick / normal / deep and per-question research
work as in the other kinds. `finish` returns a `brief` (and `brief_markdown`, the same with the fixed `## ` sections:
Summary, Goals, Users, Screens, Data shown, Constraints, Out of scope, Open questions, UI) instead of a ticket draft. The
planner sets `has_ui`; the person can override it.

The brief is edited as Markdown. **Approve brief** (`PUT /issues/{n}/design/brief`) needs every fixed heading (422
`brief_invalid` otherwise) and a parked run (409 `studio_closed` otherwise), then:

- writes `design/brief.md` (secrets redacted) and `design/brief.meta.json` (`has_ui`, `updated_at`; the machine-readable
  copy, which wins over the `## UI` text);
- posts one comment on the design issue, marked `<!-- mifal:design-brief <ticket>/<seq> -->` (so it is never read as an
  answer). Its id is `RunRecord.brief_comment_id`; later edits update the same comment in place, and a deleted comment is
  posted again;
- after demos exist, an edit is also appended to `design/brief.changes.json` (`[{at, markdown}]`) and logged as
  `studio.brief.changed`: the change request for the editing stage (not consumed yet).
