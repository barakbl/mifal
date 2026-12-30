# Phase 3 — Multi-repo

One mifal install manages many local repos. Each repo keeps its own `.mifal/` (factories, agents, checks,
context, runtime traces, worktrees, SQLite index); mifal's own global data lives in `~/.mifal/`.

Decisions (grilled 2026-11-19) are binding; this file is the contract every builder works against.

## 1. Layout

```
~/dev/mifal/                  # the install (git clone). Code only, never user data.
  scripts/install.sh          # builds web/dist, symlinks `mifal` onto PATH (~/.local/bin/mifal)
~/.mifal/                     # $MIFAL_HOME overrides (dev: <clone>/.sandbox-home, tests: tmp)
  mifal.db                    # global SQLite: `repos` table + `settings` key/value (+ workflow types, skills)
  skills/<id>/<version>/      # skill snapshots (docs/skills.md)
~/dev/bblog/.mifal/           # one per registered repo (unchanged phase-1/2 layout minus .core/ + launcher)
  config.yaml                 # `runtime:` = per-repo overrides (RepoSettings), committable
  agents/ checks/ factories/ context/
  runtime/                    # gitignored: runs, traces, worktrees, .lock, requests
  mifal.db                    # gitignored per-repo index (issues, runs, settings, pr_reviews, checks)
```

- The per-repo install mode is **removed**: `scripts/install-local.sh`, `.mifal/.core/`, the `.mifal/mifal`
  launcher, `mifal init`, `Project.core_web_dir`, `Project.host/port`. The SPA is served from `<clone>/web/dist`
  (or `$MIFAL_WEB_DIST`).
- `Project` stays the per-repo handle (root = repo path) and gains `home: Path | None` (the `~/.mifal` dir, used
  to read global settings; `None` in unit tests → `GlobalSettings()` defaults).

## 2. Global data (`~/.mifal/mifal.db`)

Tables (separate metadata set from the per-repo DB — `db.HOME_TABLES` / `db.REPO_TABLES`):

- `repos` (`db.RepoRow`): `id` (slug PK, `REPO_ID_PATTERN`), `name`, `path` (absolute, resolved, unique),
  `github` (`owner/repo` or null; unique case-insensitively, enforced in code), `position` (int, list order),
  `added_at`.
- `settings` (`db.SettingRow`, same model as the per-repo key/value table): keys `global_settings`
  (`GlobalSettings` JSON), `last_repo` (repo id).
- `workflow_types` (`db.WorkflowTypeRow`): the global workflow types.
- `skills` (`db.SkillRow`) and `skill_versions` (`db.SkillVersionRow`): the skills library, see `docs/skills.md`.

`mifal.home`: `home_dir()` (`$MIFAL_HOME` or `~/.mifal`), `Home(root)`, `home_engine(home)` (cached per path),
`load_global_settings(home|None)`, `save_global_settings(home, s)`, `get_last_repo/set_last_repo`.

## 3. Settings: global defaults + per-repo overrides

- `GlobalSettings` (global): `poll_interval_s` (30), `max_concurrent_total` (5, 1–50), `default_model`,
  `limits: RuntimeLimits`, `host` (127.0.0.1), `port` (4995). Host/port are read by `mifal serve` (restart needed).
- `RepoSettings` (`runtime:` in `<repo>/.mifal/config.yaml`; every field `None` = inherit): `repo` (GitHub
  override), `base_branch`, `max_concurrent` (None → 3), `idle_poll_interval_s` (None → 180, 5–3600: how often an
  idle repo syncs; equal to `poll_interval_s` = off; on an idle repo a `mifal:ready` label added on GitHub is seen up
  to 3 minutes later), `default_model`, `limits: RuntimeLimitsOverride`
  (each field optional), `paused` is NOT here (engine pause stays in the per-repo DB, as today).
- `RuntimeSettings` keeps its exact phase-2 shape and becomes the **effective** merge:
  `settings.load_settings(project)` = global ⊕ repo overrides (+ `MIFAL_POLL_INTERVAL_S`). Engine code that calls
  `load_settings` is unchanged.
- Repo Settings → Merge (risk from the diff; the `risk_rules` setting, one per repo): `mode` (`off`, `observe` by default,
  `enforce`), an ordered `paths` list of `{glob, level}`, `medium_lines` (800) and `high_lines` (2000). `GET/PUT
  /api/repos/{repo}/risk-rules`, `POST /api/repos/{repo}/risk-rules/preview`. See docs/merge-stage.md. Merging is one PR at a time per repo and base branch (the merge line, shared by every board of the repo); repos do not share a line.
- `settings.load_repo_settings(project) -> RepoSettings`, `save_repo_settings(project, RepoSettings)`.
- API: `GET/PUT /api/settings` → `GlobalSettings` (a top-level field missing in a `PUT` body keeps its stored value; a sent one is saved, also at its default; on a repo `null` means inherit; a nested block that is sent replaces the stored one); `GET /api/repos/{repo}/settings` → `RepoSettingsView`
  `{overrides, effective}`; `PUT` takes `RepoSettings`, returns `RepoSettingsView`.
- A phase-2 `runtime:` section is read as overrides (the old migration of it was removed, see docs/history.md).

## 4. The hub (`mifal.hub`)

`Hub` owns every repo in one process (server or `mifal run`):

- `RepoContext`: `id`, `name`, `project`, `engine` (per-repo SQLite), `store` (`FactoryStore`), `bus`
  (`ScopedBus`), `runtime` (`RuntimeLike | None`).
- Lifecycle: `await hub.start()` opens every registered repo whose path is OK and starts its runtime (all repos run
  at once). `await hub.stop()` stops them all. A health loop (every 30 s, and on demand) marks repos whose path
  vanished or stopped being a git work tree as `missing` (runtime stopped, context dropped) and revives them
  when the path is back. The same check reconciles the registry with changes made by another process (`mifal repo
  remove/rename` while a server runs: stale contexts are closed, renamed ones reopened under the new id). A repo
  whose folder is fine but cannot be opened (e.g. invalid `.mifal/config.yaml`) is reported as `missing` with the
  reason in `state_detail` and retried by the health loop; it never blocks the other repos. A request that finds a
  repo's folder back before the next tick triggers the check right away.
- `hub.get(repo_id)` → `RepoContext`; raises `RepoNotFound` (HTTP 404) or `RepoUnavailable` (HTTP 409,
  `{"detail", "reason": "repo_missing"}`) for a missing repo.
- Registry ops: `inspect_path`, `add`, `update` (rename id / display name / relocate path / position), `remove`.
  Each publishes `{"type": "repos"}`.
- `hub.summaries()` → `RepoList`; `hub.summary(id)` → `RepoSummary` (counts from the per-repo DB index).
  `RepoSummary.github` is the settings override, else the stored remote, else the repo the engine resolved (so the
  fake GitHub of `dev.sh --fake`, whose origins are local paths, still shows its slug).
- `Hub(home, *, mode="ui"|"headless", runtime_factory=None, start_runtime=True, only=None)`; `only` limits a
  headless run to some repo ids (conflicts, taken ids and positions are always checked against every registered
  repo). A repo whose lock is held by another process runs in observer mode (phase 2).

### Global run cap (`mifal.runtime.slots.RunSlots`)

All runtimes share one `RunSlots(total=lambda: global.max_concurrent_total)`. A runtime's scheduler asks
`slots.acquire(repo_id, wanted)` for up to `min(wanted, repo max_concurrent − running)` and calls
`slots.release(repo_id)` when a run task ends. Fairness: a repo that asked and got less than it wanted is
*waiting* (since its first unmet ask); a grant to repo R never takes slots that are needed by repos waiting
longer than R — so freed slots go round-robin by waiting age, oldest Ready first within each repo (the
runtime's own priority order). `slots.subscribe(fn)` wakes waiting runtimes on release. Explore runs count too.

## 5. Adding a repo

1. The user types a path; `GET /api/fs/complete?prefix=~/dev/bb` lists matching **directories** (max 50; `~`
   expanded; dot-dirs only when the typed segment starts with `.`; `is_git` flag per entry).
2. `GET /api/fs/inspect?path=…` → `PathInspection`: resolved path, `exists`, `is_dir`, `is_git`, `git_root`,
   `github` (from `git remote get-url origin`, parsed by `vcs.git.parse_github_remote`), `suggested_id`
   (slug of the folder name, deduped with `-2`, `-3`…), `suggested_name`, `has_mifal`,
   `conflict` (`{kind: "path"|"github", repo_id}`), `error`
   (human sentence when it can't be added).
3. `POST /api/repos` `AddRepoRequest{path, id?, name?, explore=true}` → 201 `AddRepoResult{repo, explore_run,
   notes}`. Rules: the path must be a git work tree **top level** (else 422 naming `git_root`); duplicate path or
   GitHub remote → 409 naming the existing repo. No GitHub remote is allowed (the repo shows "Connect GitHub":
   set `repo` in its settings). Adding seeds `.mifal/` (`initialize.seed_repo`, idempotent), refuses an old layout (§8), activates the seeded `default` factory when the repo has no active factory and `default`
   validates (so the board works right away; an existing choice is never replaced), starts the runtime, and — when
   `explore` — starts the explorer run (a real agent run; its tailored factory is saved as a draft, never
   activated for you).
4. `DELETE /api/repos/{id}` unregisters only (files untouched). 409 `{"reason": "runs_active"}` while the repo
   has queued/running runs (a hub that has not opened the repo, e.g. the CLI, counts them only when a live engine
   holds the repo's lock). The UI offers "Pause and cancel runs": pause, cancel every live issue run and the
   explore run (`POST /api/repos/{repo}/explore/cancel`), then retry. Positions are renumbered to stay contiguous.
5. `PATCH /api/repos/{id}` `UpdateRepoRequest{id?, name?, path?, position?}`: rename (new slug, 409 if taken),
   display name, relocate (new path must be a git top level whose GitHub remote equals the stored one, or
   anything when none was stored), reorder (`position` is the target index in the list; the others shift).

**The agents' files at open (#1287).** Every time a repo is opened, before its runtime starts, mifal writes a built-in agent
the repo lacks (`write_missing_seed_agents`) and replaces a file that still equals an earlier shipped version
(`refresh_seed_agents`; the hash is in `OLD_AGENT_SEED_HASHES`). Any other file is the owner's and is never touched. Each
replaced file is logged, and the Inbox shows one item per repo and start ("Updated 4 built-in agents: Challenger, Planner, ...";
it stays until the next start; nothing when nothing changed). A failure is logged and never keeps the runtime from starting.
An edited built-in file has `newer_builtin` in `GET .../agents/{file}`, and the editor's inspector says "You edited this file.
A newer built-in version exists." There is no automatic merge.

## 6. HTTP API

Global:

| Method | Path | Body → Response |
|---|---|---|
| GET | `/api/health` | `Health` |
| GET | `/api/repos` | `RepoList{repos: RepoSummary[], last_repo}` |
| POST | `/api/repos` | `AddRepoRequest` → `AddRepoResult` (201) |
| GET | `/api/repos/{repo}` | `RepoSummary` |
| PATCH | `/api/repos/{repo}` | `UpdateRepoRequest` → `RepoSummary` |
| DELETE | `/api/repos/{repo}` | 204 |
| PUT | `/api/last-repo` | `{id}` → 204 |
| GET | `/api/fs/complete?prefix=` | `PathCompletion` |
| GET | `/api/fs/inspect?path=` | `PathInspection` |
| GET | `/api/fs/browse?path=&show_hidden=` | `FolderListing` (folders under `~` only: entries, breadcrumbs, parent, shortcuts; 403 outside `~` after symlinks are resolved, 403 `unreadable`, 404) |
| POST | `/api/fs/mkdir` | `{parent, name}` → `MkdirResult` (201; 409 `exists` never overwrites, 422 `bad_name`, 403 outside `~`) |
| GET | `/api/fs/verdict?path=` | `FolderVerdict` (`ready`, `empty`, `files_no_git`, `git_no_remote`, `inside_repo` + `top`, `added` + repo) |
| GET | `/api/add/options` | `AddOptions` (`design_available`, last owner/visibility/parent) |
| GET | `/api/github/owners` | `GitHubOwners` (the user first, then orgs; 502 `github_error` with `error: ... next: ...`) |
| GET | `/api/github/name-free?owner=&name=` | `NameFree` (404 on GitHub = free) |
| GET | `/api/github/repos?q=` | `GitHubRepoList` (newest push first, `pushed_at`, `already_added` + `repo_id`) |
| POST | `/api/github/parse` | `{text}` → `ParsedRef` (a URL, ssh URL or `owner/name`; 422 `bad_source`) |
| POST | `/api/add/review` | `{folder, visibility}` → `ReviewResult` (files to commit, `secret` / `big` (>100 MB) flags, `warning` none/normal/strong; never a secret's value) |
| POST | `/api/add/review/ignore` | `{folder, paths}` → `IgnoreResult` (appends `/path` to `.gitignore`; idempotent; files stay) |
| POST | `/api/add/jobs` | `AddJobRequest` → `AddJob` (the commit step fails before the first commit when a file over 100 MB would be in it (GitHub refuses the push): it names up to five files, and Retry works once they are in `.gitignore`; Git LFS files are allowed; 202; create or clone; 409 `already_added` + `repo_id`, `job_running`, `has_remote`, `not_empty`, `inside_repo`) |
| GET | `/api/add/jobs?folder=` | `AddJobList` (the job of a folder, so a reopened dialog finds it) |
| GET | `/api/add/jobs/{id}` | `AddJob` |
| POST | `/api/add/jobs/{id}/retry` | `AddJob` (202; resumes at the first step that is not done) |
| GET/PUT | `/api/settings` | `GlobalSettings` |
| GET | `/api/doctor` | `DoctorReport` (machine checks only: git, gh, gh auth, sdk, claude auth) |
| GET | `/api/events` | SSE for every repo (§7) |

Per repo — every phase-1/2 endpoint moves under `/api/repos/{repo}` with unchanged bodies:
`factories…`, `agents…`, `checks…`, `board`, `sync`, `issues/{n}[/move|/cancel|/retry]`, `runs…`,
`runtime[/pause|/resume|/active-factory]`, `settings` (now `RepoSettingsView`), `doctor` (machine + repo
checks), `explore`. New: `POST /api/repos/{repo}/explore/cancel` cancels the queued/running explore run
(`RunSummary`; 404 when there is none), since an explore run has no issue to cancel through. New: `POST /api/repos/{repo}/factories` accepts `CreateImport{source: "import", name,
from_repo, from_factory}`: copies the factory, plus every agent/check file it references that the target lacks
(an existing file with different content is kept, not overwritten), remapping `check_id`s by check path.
Response: `FactoryDetail` (201); kept-not-overwritten files are listed in `FactoryDetail.import_skipped`
(always `[]` for other modes). 409 when `name` exists in the target.

Errors: unknown repo 404; missing repo 409 `reason=repo_missing` (registry/summary endpoints still work).

## 7. Live updates

One SSE stream. Every event a runtime emits carries `repo` (the `ScopedBus` adds it). New global event
`{"type": "repos"}` when the registry or a repo's state changes, or when a repo's attention counts changed. The web client
invalidates `['repo', id, …]` keys for repo events (coalesced, ~120 ms). `board`, `runtime` and `run` events no longer
refetch the `repos` list; the server's `repos` event does.

**One stream per browser (#1118).** Chrome allows 6 HTTP/1.1 connections to a host, and a stream per tab left every
other request waiting once 5 or 6 tabs were open. Tabs of one origin share one `/api/events` connection
(`web/src/lib/api/sharedStream.ts`): a leader tab, elected with the Web Locks API (`navigator.locks`, lock
`mifal-events-leader`), holds the stream and relays each event over a `BroadcastChannel` (`mifal-events`). Every tab
applies each event to its own query client. When the leader's tab closes, the browser grants the lock to another tab,
which opens the stream and invalidates its queries (it may have missed events, as after a reconnect). Without
`navigator.locks` or `BroadcastChannel`, each tab keeps its own stream. The Daily stream stays per page.

**The repo list's counts (#1118).** `GET /api/repos` never builds the attention list on the request: it serves the counts
of the last pass, and builds them once only when none exist yet (the first request after start). The hub's background
attention loop rebuilds after the events that can change them, at most once per `ATTENTION_MIN_S` (2 s; a burst inside
the window is rebuilt when it ends), and publishes `repos` only when the counts changed.

## 8. Old layouts

The migrations of phase-2 installs and of factories were removed in #265 (docs/history.md). `hub.add` refuses a repo whose
`.mifal/` still has a `factories/` folder or old Knowledge inbox items (422 with one sentence naming the last version
that can migrate it), and the hub shows an already registered repo like that as `missing` with the same sentence.
Nothing is changed in the repo. The phase-2 `.core/` and launcher are left alone.

## 9. CLI

`mifal serve [--host --port --open]` (all repos), `mifal run [--repo ID]… [--once --timeout]` (headless; all repos
by default; `--once` skips paused repos instead of waiting for them), `mifal repo add PATH [--id --name --no-explore]` (`--create --owner O` or `--clone owner/name` make or clone a GitHub repo first, #1020), `mifal repo list`, `mifal repo remove ID`,
`mifal repo rename ID NEW`, `mifal doctor [--repo ID]`, `mifal version`. `mifal init` is removed.
`--home` / `$MIFAL_HOME` everywhere.

## 10. Web

Routes:

| Path | Page |
|---|---|
| `/` | Overview: one card per repo (name, owner/repo, path, engine state, counts ready/running/failed/in-review, live runs), "Add repo" card; empty state "Add your first repo" |
| `/r/:repo` | Board |
| `/r/:repo/factories` | Factories (+ "Import from another repo…") |
| `/r/:repo/f/:name` | Editor |
| `/r/:repo/runs/:ticket/:seq` | Run page |
| `/r/:repo/settings` | Repo settings (overrides with "inherit" UI, active factory, GitHub connect, doctor, relocate/remove) |
| `/settings` | Global settings: repos list (add / rename / reorder / remove), global defaults, machine health |
| legacy `/factories`, `/f/:name`, `/runs/:t/:s` | redirect to the same page in `last_repo`, else `/` |

- `useRepoId()` (throws outside `/r/:repo`), `repoPath(repo, sub?)`, `useCurrentRepo()` (summary from the
  `repos` query). Visiting `/r/:repo` calls `PUT /api/last-repo`.
- Every repo-scoped `api.*` function takes `repo` as its first argument; every repo-scoped query key starts with
  `['repo', repo]` (`qk.board(repo)` …). Global keys: `qk.repos`, `qk.globalSettings`, `qk.machineDoctor`,
  `qk.fsComplete(prefix)`, `qk.fsInspect(path)`.
- Repo switcher: combobox at the top-left of the nav (name + owner/repo, filter by name/owner/path, ↑↓ Enter,
  status dot, "Add repo…" footer). Opens on click and ⌘⇧K; full-screen sheet on mobile. Switching keeps the page
  kind (board→board, factories→factories, settings→settings; run/editor → board).
- ⌘K palette gains a "Repos" group (switch to each repo, "Add repo…"); existing commands act on the current repo
  and are hidden outside a repo.
- Add repo dialog: path input with live autocomplete (debounced `fs/complete`, ↑↓/Tab), inspection card
  (git ✓, GitHub owner/repo or "no GitHub remote — connect later", conflicts), editable id +
  name, "Explore now (~$0.30, real agent run)" checkbox **checked by default**, Add.
- Missing repos: greyed in overview and switcher, "Missing" badge, actions Relocate… / Remove.

## 11. Dev & tests

- `scripts/dev.sh`: `MIFAL_HOME=<clone>/.sandbox-home`; registers `.sandbox` (or `$MIFAL_PROJECT`).
  `--fake`: `MIFAL_HOME=<clone>/.sandbox-fake-home`, registers two fake repos (`.sandbox-fake` and
  `.sandbox-fake-2`, different fake GitHub slugs) so multi-repo is exercised. Dev never touches `~/.mifal`.
- Tests: fakes only, `MIFAL_HOME` always a tmp dir. Server `client` fixture registers the tmp project as repo
  id `test`; repo endpoints are reached at `/api/repos/test/…` (`api_helpers.R`).
- Playwright `prepare.ts` builds a fake home with two repos.

## Add repo: the create/clone job (#1019)

A job runs the steps `folder, git_init, starter_files, gh_repo_create, commit, push, add` (create) or `folder, clone, add`
(clone) on a `mifal-add-job` thread. Its state is one file per folder in `~/.mifal/add-jobs/`, so the user's folder stays
clean and a reopened dialog or a restarted server finds it (`running` becomes `interrupted` at start; retry resumes).
Every step looks at what exists first, so a retry continues at the failed step. Nothing is deleted on failure: not files,
not the folder, not the GitHub repo. Progress is the bus event `{"type": "add_job", "job": AddJob}`. A created repo is
added without an explorer run; the marker `.mifal/runtime/explore-after-merge` starts it after the first merged PR.
`seed_design` writes the `design` workflow (not activated) into the new repo when the packaged template exists
(`design_available`).
