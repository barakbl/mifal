# The attention list

One list, on the server, of everything that waits for the owner, across all repos. The inbox page, the nav count, the tab
title, browser notifications and Telegram read it; the dashboard's "Needs you" is built from it. Code:
`server/src/mifal/attention.py`.

## API

`GET /api/attention[?repo=<id>]` returns `{items, counts}`. `counts` has `total`, `by_kind` and `by_repo`. An unknown
`repo` is a 404. It makes no GitHub call: it reads the run index, the merge manager's settings, the release log, the
profile, the runtime status and the brain counts. `run.json` is read only for the runs it lists as a question.

Items are ordered by `since`, oldest first (no `since` last), then by `id`.

An item has: `id`, `kind`, `repo`, `repo_name`, `workflow`, `issue_number`, `title`, `run_seq`, `since` (when it started to
need the owner), `summary` (one line), `action` and `link` (the route in the app).

The `id` is a hash of the cause, so it is the same on every call while the cause lasts and changes with a new cause (a new
question, a new run, a new head). A ticket appears at most once per kind.

## Kinds

| kind | where it comes from | `since` | `action` | `link` |
|---|---|---|---|---|
| `question` | the ticket's latest run is `waiting` in a User review step (questions, verify, approval, ticket changed) | `waiting_since` of `run.json` | `answer` | the run |
| `environment` | same, and the step is "Environment problem" | same | `fix_environment` | the run |
| `merge_failed` | the PR's merge state is `merge_failed` or `sha_mismatch` (a state of an earlier run is ignored); the summary is the stage's one-line summary | the stage's `finished_at` | `retry_merge` | the board |
| `run_failed` | the ticket's latest run `failed`, or was `interrupted` and not resumed; nothing when a newer run exists (queued or running) | the run's `finished_at` | `retry_run` | the run |
| `needs_review` | a finished run with an open PR that will not merge without the owner (below) | the run's `finished_at` | `mark_reviewed` | the board |
| `brain` | the repo has brain changes or raw entries waiting for approval (one item per repo; the count is in the summary) | none | `approve_brain` | Knowledge |
| `prod` | the last release in the release log (`runtime/prod/releases.json`) failed, or the latest verify run failed. The deploy script is never run | the release time | `fix_deploy` | Settings, or the verify run |
| `setup` | the folder is missing, the runtime needs setup, the sync stopped on an error, or the profile was never verified | none | `fix_setup` | Settings |

Only open issues have ticket items. Only the latest run of a ticket counts (a verify run and a withdrawn feedback run are
not a ticket's latest run).

## In review, split

`RepoCounts` (and each workflow's counts) split `in_review` ("a finished run with an open PR") into `needs_review`,
`merging` and `merge_failed`; `in_review` is their sum. One function (`MergeView.classify`) decides, for the hub's counts
and for this list:

1. merging is off for the machine: `needs_review`;
2. the merge state is `merge_failed` / `sha_mismatch`: `merge_failed`;
3. the merge state is `merging`, `pending` or `resolving`, or the stage is running: `merging`;
4. a review mark matches the run's PR and run: `merging` (the merge manager takes it);
5. the board's rule for the run's risk is `auto` and the author may auto-merge: `merging`;
6. otherwise `needs_review`.

Only `needs_review` and `merge_failed` make items. An unknown risk is read as high. When the board never saved
`auto_authors`, the default is the GitHub account mifal runs as, which needs a GitHub call: the list then reads an `auto`
rule as trusted.

`RepoSummary.attention` is the number of items of that repo.

## Event

The hub sends `{"type": "attention"}` (no `repo`) when the list changed: an item appeared, went away or got a new summary.
It rebuilds shortly after a `board`, `run`, `runtime`, `repos`, `workflows`, `knowledge`, `brain` or `profile` event, and
once a minute, and compares with the last list it announced: a sync pass that changed nothing sends nothing. Clients
refetch `GET /api/attention` on it.
