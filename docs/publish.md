# Publish

A general **publish** workflow puts a set of static files into the repo's publish folder (default `public/`, served by
GitHub Pages) and merges them by itself. There are no AI reviews. It is safe because a deterministic check, the **path
guard**, proves that the PR touches nothing outside its target folder.

Callers (the design studio's demo publish, `mifal publish`, built-shot pages, chat reports) use the API below; they are
other tickets of the same umbrella. The design studio's callers (`design_published.py`) use `merge` records for the index pages of
`demos/<issue>-<slug>/`: a `merge` publish adds its files into the target folder and does not empty it first.

## Settings

Repo settings (`runtime.publish` in `.mifal/config.yaml`, the Publish section of the Repo settings page):

| Setting | Default | Meaning |
|---|---|---|
| `publish.mode` | `site` | `site` publishes to the folder; `download` offers only a ZIP. |
| `publish.dir` | `public` | The served folder, relative to the repo root (no `..`, no leading `/`, no backslash). |
| `publish.base_url` | none | Where the folder is served. When empty it is read from GitHub Pages (`GET /repos/{o}/{r}/pages` → `html_url`) if the repo has Pages. |

The **effective mode** is `site` only when the mode is `site` **and** the folder exists on the base branch. Otherwise it
is `download`, and callers offer only a download. `GET /api/repos/{repo}/publish/settings` returns
`{settings, effective_mode, reason}`; `reason` says why it is `download` (setting off, or the folder missing on the base
branch). While the effective mode is `download`, `POST /publish` answers `409`.

## The workflow

Built-in type `publish`, template `seeds/templates/publish/publish.yaml`:

1. **Start**.
2. **Stage files** (check `publish-stage.sh`): copies the staged files into the worktree under `<dir>/<target>/`
   (replacing the folder), or removes that folder for an unpublish, and commits. A change that changes nothing fails.
3. **Path guard** (check `publish-guard.sh`).
4. **Done**.

A `fail` of either check loops back to itself with `max_retries: 0`, so the run stops there: there is no Coder to fix it.
Both checks print the usual check JSON and set `category: code`, so a refused change is never taken for an
environment problem. The repo's `publish` board is created from the template the first time a publish needs it, and
activated. Its merge rules are `auto` at every risk level. A PR made by mifal's own account merges with no review mark.

The checks run `python -m mifal.publish` and `python -m mifal.publish_guard` with the interpreter mifal runs on
(`MIFAL_PYTHON`), and read the publish record by the ticket number.

## The path guard

`server/src/mifal/publish_guard.py`. It has no model. It reads the diff of the branch against the base
(`git diff origin/<base>...<head>`) and fails when:

- a changed path is outside `<dir>/<target>/`;
- a file is a symlink or a submodule, or its extension is not one of `html css js mjs json svg png jpg jpeg webp gif
  woff2 md txt` (matched in any case; no extension is refused);
- a file is over 5 MB, or the whole change is over 50 MB;
- a secret is found in a text file: the redactor's token patterns (`runtime/redact.py`: private keys, GitHub, Anthropic,
  AWS, Slack, Google, npm and GitLab tokens, bearer tokens) or a `NAME_TOKEN=value` line.

A removal inside the target is allowed (it is the unpublish). The guard runs three times: in the workflow, and again in
the merge stage.

## Merging

The PR goes through the normal merge line and stage:

- CI, if the repo has any, must pass;
- the stage runs the guard again on the rebased head (the PR's branch as the stage last fetched or pushed it), right
  before the merge decision, so a PR edited by hand cannot slip through;
- a rebase conflict fails the stage (category `conflict`), since there is no Coder to resolve it: publish again.

The merge line runs when the merge manager is on (Settings → Merge) and about once a minute; with the manager off the PR
waits for the Merge button.

## CLI

`mifal publish FOLDER --to PATH [--title T] [--zip FILE] [--dry-run] [--json]` uploads the folder through
`POST /publish/upload` (symlinks, `.git` and `.DS_Store` are skipped with a warning) and prints the issue, the target
and the URL. `--zip FILE` writes a ZIP of the folder locally instead: no issue, no PR, no server. In a download-only repo
the publish fails with `error: <reason> next: mifal publish FOLDER --zip out.zip`. `mifal publish rm PATH` unpublishes;
`mifal publish list` lists the publishes. `mifal publish FOLDER` is `mifal publish push FOLDER`.

## Chat reports

Every assistant message in mifal's chats (the run chat, the ticket chat with its Ground it and Premortem replies, the
inbox manager chat, the follow-ups chat and the design studio chat) has a menu with **Publish as page**. It opens a
dialog with a title (the message's first heading or first line), the first lines of what will be public, **Publish to the
site** (disabled with the reason when the effective mode is `download`) and **Download HTML**.

The page is built by code, with no agent (`server/src/mifal/report_html.py`): one `index.html` with a small embedded
stylesheet (light and dark by `prefers-color-scheme`), the title, the date and a footer "Made with mifal". The Markdown is
rendered to safe HTML: raw HTML is escaped, a link is kept only when it is `http(s)`, an image becomes its alt text (no
remote images), there is no script, and a `Content-Security-Policy` meta forbids any network. Code blocks and tables are
styled.

It is published to `<publish.dir>/reports/<yyyy-mm-dd>-<slug of the title>/`. A second report with the same slug on the
same day (one that is publishing or live, or whose folder is on the base branch) gets `-2`, then `-3`. It goes through
the same path as every publish, so the guard (and its secret scan) runs on it.

## API

All under `/api/repos/{repo}`.

- `POST /publish` `{target, files_from, title?, remove?}`
  - `target` is a relative path such as `demos/1014-add-repo/a/3`: plain segments of letters, digits, `.`, `_`, `-`,
    with no `..`, no leading `/` and no backslash (`422` otherwise).
  - `files_from` is a server-side absolute folder inside the repo's runtime folder (`.mifal/runtime/`, where worktrees
    live). Anything else is `422`: the API never takes paths from outside the repo's runtime or worktrees.
  - The server copies the files to `.mifal/runtime/publish/<id>/files/` with a `publish.json`, creates an issue on the
    publish board (title `Publish <target>`, `Unpublish <target>` with `remove`, body marker
    `<!-- mifal:publish <id> -->`) and starts it.
  - **The request is the approval.** The issue is created claimed for the publish board and goes straight to Ready and
    runs, like `POST /issues` with `start: true`. It never lands in Triage or the Backlog. Its autonomy is 3, so no
    question parks it.
  - Returns `201 {id, issue, target, url}`; `url` is `base_url + target + "/"` when known. A second request for a target
    with a publish still active is `409`. With `remove: true` no files are copied and the folder is removed.
- `POST /publish/upload` `{target, title?, files: [{path, data_b64}]}` is the same publish with the files in the body, for
  a client with no folder on the server's disk (`mifal publish`). Paths follow the `target` rules, with no duplicates;
  a file over 5 MB or 50 MB in all is `422` (the guard's caps). The files are saved under
  `.mifal/runtime/publish-upload/<random>/` for the request only. `files_from` of `POST /publish` may be left out with
  `remove: true`; it is required otherwise.
- `GET /publish` lists the publishes, newest first: `{publishes: [{id, target, issue, state, url, remove, created_at}]}`
  with `state` one of `publishing`, `live`, `failed`, `removed`. `live` / `removed` once the PR merged; `failed` when the
  run or the merge stage failed or the issue was closed without a merge.
- `GET /publish/settings`: see Settings.
- `POST /publish/zip` `{files_from, name}` returns the same files as a ZIP (relative paths, symlinks left out), with no
  issue and no PR. It works in either mode.
- `POST /publish/report` `{title, markdown, publish?}`: a chat message as one page (see Chat reports). `publish: false`
  (the default) returns the HTML as an attachment (`<slug>.html`), in either mode. `publish: true` stages it and starts
  the publish workflow like `POST /publish` does (`201 {id, issue, target, url}`); `409` when the effective mode is
  `download`.

Files: `server/src/mifal/publish.py` (records, state, board, stage), `publish_guard.py`, `shots_page.py`, `report_html.py`,
`api/publish_routes.py`, `schemas/publish.py`, tests `tests/test_publish.py`, `tests/test_publish_guard.py`,
`tests/test_report_html.py` and `tests/test_shots_page.py`.

## Built-shot pages

A ticket's built screenshots become a static page that anyone can open, so a reviewer or a tester sees what was built
without running anything. Built by code (`shots_page.py`), no agent and no network.

- **Source.** The ticket's committed `docs/design/<n>-<slug>/built/<viewport>-<theme>/<screen>--<state>.png` (viewport
  `360` or `desktop`, theme `light` or `dark`) and `built/compare.md`, as the design tickets produce them. Other folders
  of `built/` (such as `demo/`), symlinks, non-PNG files and odd names are left out. The design's own shots of the same
  name in `screenshots/<viewport>-<theme>/` are shown beside them; a missing side reads "No design shot".
- **The package.** `index.html`, `shots.css`, `shots.js` (the filter only) and the copied images under
  `img/built/` and `img/design/`. The page has a header (ticket title, number, a link to the issue when it is `https://`),
  a filter by viewport and theme, one row per screen and state with Design and Built (each opens full size on click) and
  `compare.md` rendered as safe HTML: Markdown only, raw HTML escaped, no images, only `http(s)` links, no scripts. A
  Content-Security-Policy meta allows nothing but the page's own files. A file over 5 MB or a package over 50 MB is `422`
  before the guard would refuse it.
- **Where.** The package is staged in `.mifal/runtime/publish/shots-<n>/` (rebuilt each time) and published to
  `<publish.dir>/tickets/<n>/shots/`; a new publish replaces the folder.
- **API**, under `/api/repos/{repo}`:
  - `GET /issues/{n}/shots` returns `{available, count, folder, target}`; `available` is true when a design folder of the
    ticket has a `built/` folder with at least one shot.
  - `POST /issues/{n}/shots/publish` builds the package and starts a publish with target `tickets/<n>/shots` (`201`, like
    `POST /publish`). `409` when the effective mode is `download` or a publish of that target is active; `404` when
    there are no built shots.
  - `POST /issues/{n}/shots/zip` returns the same files as a ZIP named `shots-<n>.zip`, in either mode.
- **The button.** **Publish shots** on the run page of a ticket whose `GET .../shots` says `available` opens a dialog with
  the two choices, "Publish to the site" and "Download ZIP", and the public warning (anything published is public and
  stays in git history). When the effective mode is `download` the site choice is disabled and shows the reason.
