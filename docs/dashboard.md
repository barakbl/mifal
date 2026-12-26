# Dashboard

`GET /api/dashboard` returns every registered repo's runs in one payload, computed on the server. The dashboard page and
its panels read only this endpoint. It queries each repo's SQLite run index (`runs` table). It opens `run.json` only for
the runs of the lanes it returns, to read their step segments.

## Query parameters

| Parameter | Meaning |
|---|---|
| `from`, `to` | ISO times. Default: the last 7 days up to now. `from` must be before `to`; the window is at most 400 days. |
| `repo` | Repo id; repeat it for several. Default: every repo. Unknown ids match nothing. |
| `workflow` | Workflow id; repeat for several. Explore runs have no workflow, so they drop out when it is set. |
| `status`, `kind` | One run status (`running`, `failed`, ...) or run kind (`issue`, `feedback`, `explore`, `review`, `verify`). |
| `q` | A ticket number (`12` or `#12`) or part of the ticket title (case-insensitive). |
| `reason` | A failure reason (`step_error`, `limit:run_cost`, ...). Keeps only failed runs with that `error_reason`; `unknown` matches failed runs without one. |
| `tz` | IANA zone for the daily `series` (default `UTC`). The client sends its own. |
| `limit` | Most lanes to return (default 200, at most 1000). |

A bad time, an unknown `tz` or an empty window gives `422`.

## Response

- **lanes**: one per ticket, or one "Repo exploration" lane per repo for its explore runs. A lane has the repo, the
  workflow (`id`, `name`, `color`), the issue number, title and URL, and its runs that overlap the window. A run that
  started before `from` and is still running is included. Each run has `seq`, `kind`, `feedback_kind` (`review`, `conflict` or
  `verify`), `status`, timestamps, `duration_ms`, `waited_ms`, `cost_usd`, `tokens`, `billing`, `error_reason`, `pr`
  (`number`, `url`, `state`, `merged_at`) and `steps` (segments: `id`, `role`, `node_type`, `status`, `started_at`,
  `finished_at`; `finished_at` is null while a step runs). A lane also has `stages`: the task's merge stages that overlap
  the window, oldest first (`docs/merge-stage.md`: `n`, `status`, `pr`, `head`, `category`, `detail`, `cost_usd`, `tokens`,
  `started_at`, `finished_at`, `run_seq`, `steps` with their own times, `resolve_dirs`). A lane with a running stage is
  running. Running lanes come first, then the rest by latest activity.
  `truncated` is true and `total_lanes` says how many matched when `limit` cut the list.
- **kpis**: `current` (the window) and `previous` (the window of the same length right before it), plus `live`.
- **series**: one row per local day (in `tz`) from `from` to `to`, zeros filled: runs by outcome and cost.
- **breakdowns**: `by_role`, `by_repo`, `by_board`, `failure_reasons`, `attention` and `reviewers` (the Reviewers table below).

## Definitions

- **Which runs count in a window.** A run counts by its finish time, or by its start while it is unfinished. Lanes are
  wider: they show every run alive at some point in the window.
- **Finished** = succeeded + failed + cancelled runs. **Success %** = succeeded ÷ (succeeded + failed). Cancelled runs
  are left out of the ratio. It is null when there is neither.
- **Cost** is `cost_usd`, the API-equivalent price of Claude usage (including the retro pass). A `subscription` run was
  not charged per token; `billing_api` and `billing_subscription` count the runs of each kind so the page can say so.
  **Tokens** are the sum of the four token fields (input, output, cache read, cache write) of the same runs. See `docs/context.md` for tokens versus context sizes.
- **PR merge rate** = merged PRs ÷ (merged + closed-unmerged PRs) whose end (`merged_at`, or the run's finish for a close)
  falls in the window. Open PRs are not counted. A PR on several runs of one ticket counts once.
- **Median lead time** = the median, over PRs merged in the window, of `merged_at` minus the start of the ticket's first
  run.
- **PR state** is saved in `run.json` (`pr.state`, `pr.merged_at`) and the index whenever mifal learns it: the merge
  manager (a merge it does, or sees was done or closed by hand) and sync (its PR listing, about every 10 minutes and when an
  issue closes). It is saved on every run of that issue with that PR number.
- **live** counts (`running`, `queued`, `waiting`) are right now, not windowed. They follow the `repo` and `workflow`
  filters only. `waiting` is the Review column: a run waiting at a User review, or a continuation queued after an answer.
- **Merge stages** are not runs. They are read for the tickets that have a run in the window (a stage of a ticket with no
  run in the window or the window before it is not shown or counted). A stage counts by its finish, or by its start
  while it runs. Its cost and tokens (the Coder's conflict rounds) are added to `cost_usd` and `tokens` of the window, to
  the series' daily cost, to `by_repo` and `by_board` (cost and time only, not the run count) and to `by_role` under the
  key `merge` (one count per stage, its cost and its duration, so `coder` stays the pure run spend). They never count in
  `finished`, `succeeded`, `failed` or `success_pct`.
- **Skill turns** (docs/skills.md, behind the `mifal-141-skill-updates` toggle; none while it is Off) are spend, not runs. Each turn in
  a chat that ran a skill is a `skill_usage` row. In the window it adds its cost and tokens to `cost_usd` and `tokens`, its
  cost to the series' daily cost (by its time in `tz`) and to `by_repo` (cost only, not the run count), and one count and its
  cost to a `skills` entry in `by_role` and in `by_board` (label "Skills"; clicking it in the page does not filter). The `repo`
  filter applies to them; a `workflow` filter drops them, since a skill turn belongs to no workflow. They never count in
  `finished`, `succeeded`, `failed` or `success_pct`, and they are not lanes.
- **by_role** sums the steps of the runs in the returned lanes (so it follows `limit`); **by_repo** and **by_board** sum the
  runs counted in the window. **failure_reasons** ranks `error_reason` of failed runs by count. **attention** is the task items
  of the attention list ([attention.md](attention.md)) for the selected repos, newest first (at most 20): questions,
  environment problems, the latest failed or interrupted run of a ticket, failed merges and PRs that wait for a review
  mark. A failure that a later run replaced is not listed. The time window does not filter it: it is what waits now.

## Live updates

No new event type is needed. A change to any run publishes the existing `run` SSE event (`{type: "run", ticket, seq}`);
the page invalidates its `dashboard` query when it sees one (`qk.dashboard` in `web/src/lib/api/client/dashboard.ts`).

## Index columns

`RunRow` holds the token fields, `billing`, `workflow_version`, `pr_state`, `pr_merged_at`, `feedback_kind` and `waited_ms`.
An older DB gets the columns added on start, and `RunIndex.reindex` fills them from `run.json`. Run files written before
this change have no PR state until sync or the merge manager next sees the PR, and their token totals are not rewritten.

## Dashboard page (`/dashboard`)

The page reads only `GET /api/dashboard` (`web/src/features/dashboard/`). Its whole view state lives in the URL, so reload,
back and shared links restore it. A "Dashboard" item is a primary link in the header and a tab in the mobile tab bar (see [navigation.md](navigation.md)); inside a repo it links to
`/dashboard?repo=<id>`, which shows as a removable chip.

| URL param | Meaning |
|---|---|
| `win` | `6h`, `24h`, `7d` (default, not written), `30d` or `custom` (with `from` and `to`, ISO times). |
| `repo`, `board` | Repeat for several. `board` is sent as the API's `workflow`; choosing repos drops boards outside them. |
| `status`, `kind`, `q` | One status, one run kind, and the ticket number or title search. |
| `reason` | One failure reason (sent as the API's `reason`); shows as a removable chip. |
| `run` | The open bar: `<repo>:<ticket>:<seq>`. Esc clears it. |

Times use the browser's time zone, which is also sent as `tz`. The window's end is rounded up to the minute so a run
created a second ago is inside it. Below `md` the timeline becomes a list grouped by day and the filters open in a sheet.

The timeline pans by drag or scroll and zooms from an hour to a week (buttons, ctrl+wheel, pinch); "Jump to now" returns
to the right edge. Each merge stage is drawn after the runs of its lane as a group of step segments (Rebase,
Resolve conflict (Coder), Tests, Fix after rebase (Coder), Push, Checks, Merge) in the merge colour (the `--stage-merge` token, red for a failed
step); a running stage pulses. On a touch screen every bar is at least 44 px wide and the bars of a lane are moved apart (and back inside the right edge), so a bar can sit a little beside its exact time; zoom in for exact positions. Hovering or focusing a segment shows the step, its duration and its detail (the reason
for a failure). Clicking one opens the Merge section of the run page (`#merge`). Below `md` the stages are a "Merges"
list after the days.
Clicking a bar opens the run drawer (a bottom sheet below `md`) with an Open run button to
`/r/:repo/runs/:ticket/:seq`. Outside a repo the Dashboard item opens the unfiltered view.
On `/dashboard` with exactly one `repo` param, the header shows that repo's nav items. In the mobile tab bar, outside a repo, the Dashboard tab always opens the unfiltered view.

## Panels below the timeline

The panels appear only when the timeline has runs; an empty window shows the page's empty-window state instead. On touch screens a tap on a day bar shows its numbers under the chart, with a "Zoom to this day" button.

Three panels follow the filters and window, and use `series` and `breakdowns` from the same response. They stack on
mobile, and each has a loading skeleton and an empty state.

- **Activity by day:** stacked bars per local day (succeeded, failed, cancelled, still running), with a Runs / Cost
  toggle. Hover or focus a bar for the exact numbers; clicking a day zooms the timeline to it (`win=custom` with that
  day's `from` and `to`).
- **Failures:** failure reasons ranked by count with a share bar (click one to filter by `reason`), under one line with
  the number of things that need you and a link to the Inbox.
- **Where time & money go:** cost or duration by step role and by repo / board, as bars with the value and the share.
  Clicking a repo or board adds it as a filter.

## Reviewers

A fourth panel, **Reviewers**, follows the same repo, workflow and time filters. It reads `breakdowns.reviewers`: one row
per reviewer (its node name) over the runs in the window, not only the returned lanes (explore runs are left out).
Sessions, cost and review rounds come from the reviewer steps in `run.json`; findings and their outcomes from the
repo's `findings` table (docs/phase2.md "Findings and their outcomes").

- **Sessions**: succeeded review steps. **Cost**: all the reviewer's steps, failed ones included.
- **Findings**: raised by severity (blocking / should fix / nice to have). A nice-to-have a review loop repeats is one finding.
- **Accepted**: `fixed` findings plus follow-ups that became a ticket (`ticket`). **Resolution**: accepted / raised. `withdrawn` counts in raised, not in accepted.
- **Cost / accepted**: the reviewer's cost divided by its accepted findings. With none accepted the API sends `null` and
  the page shows "none accepted". Resolution and "asks for changes" are `null` (shown as "–") with nothing raised, or no rounds.
- **Asks for changes**: the share of its review rounds (sessions with a verdict) whose verdict was `request_changes`.

On a phone the table scrolls sideways and the reviewer name column stays fixed. Rows are ordered by cost.

## Model comparison (issue #1350)

`breakdowns.model_comparison`, next to the effort comparison: for tickets whose tip says Opus, **Opus by the tip** against **Stays on Sonnet** (the setting "Use the Planner's model tip" on Compare; `run.json` `tip_model.group` says what ran). For each group: runs, the share finished in one Coder round, Coder rounds (mean), Coder cost and run cost (medians) and run time (median). Only finished runs with a `tip_model` record count; runs where the ticket's own model or effort was in force (`tip_model.own_setting`, or `model_changes`) are left out and counted in one line. A group under 10 runs says "too few runs to tell". All counted by code; no model runs.

## Effort comparison (issue #1308)

`breakdowns.effort_comparison`, above the Model tips: **Hard, on high**, **Hard, on medium** and **Easy** (the Planner's tip says whether a ticket is hard; `run.json` `tip_effort.group` says what ran). For each group: runs, the share finished in one Coder round, Coder rounds (mean), Coder cost and run cost (medians), Coder time and run time (medians) and the share that failed or was cancelled. Only finished runs with a tip count. A run from before the setting has no recorded effort: it counts as medium and is marked "default effort", so the date filter can read the time before the setting. A run is put in the group of the effort the Coder ran at (`tip_effort.group`: high, xhigh and max are "on high", medium is "on medium"). Runs where the ticket's own model or effort was in force (`tip_effort.own_setting`, in the first run and in every retry; older runs: `model_changes` or the reason "the ticket's own setting wins") and hard runs at low effort are left out and counted in one line. A group under 20 runs says "not enough runs yet". Between the two hard groups it says whether the difference in the one-round share is **more than chance** (larger than 2 × √(p₁(1−p₁)/n₁ + p₂(1−p₂)/n₂)) or **could be chance**. All counted by code; no model runs. A step recorded with the model `<synthetic>` (Claude Code's own message) is ignored: the model the step was started with stands in, or none.

## Planner comparison (issue #1382)

`breakdowns.planner_comparison`, next to the effort and model comparisons: **Stronger Planner** against **Stays** (the setting "Stronger Planner" on Compare, or On for the Stronger Planner alone; `run.json` `planner_boost.group` says what ran). Counted by code from `run.json`, the Planner's `planner.json` and the first Coder step's `diff.patch`; no model runs. Only finished runs with a record count. Runs where the Planner already ran on Opus or at `high` or more (`own_setting`) are left out and counted in one line; a run with no record (the setting was off, or a send-back run that has no Planner step) is not counted. The Coder's own model or effort changes do not exclude a run, and the comparison is not split by Coder model.

For each group: runs, the share finished in one Coder round, Coder rounds (mean), the share that failed or was cancelled; the cost of the Planner (all its steps), the cost of the rework (every step from the 2nd Coder step on, 0 for a run with one Coder step) and the cost of the run (mean and median); the time of the run (median).

**Drift** is the share of code files in the first Coder step's `diff.patch` that the plan's `files` do not name (median), and the share of runs with more than 25%. A file counts as planned when `files` covers its new or its old path (a renamed file). Tests, docs, lock files and generated files are not code files. Only the first round counts, so files that fix rounds add do not make a plan look bad. A run without a diff, a plan without `files` (none or an empty list) or a diff with no code file has no drift: it counts in every other number. The same rows are split by the size of the first diff: 1-3, 4-8 and 9 or more code files (a run without a diff or without code files is in none). The split is not by the hard or easy tip: the Planner writes that tip, so a stronger Planner may move tickets between the groups.

The line under it answers whether the lower rework pays for the more expensive plan: "The stronger Planner costs $X more per ticket and saves $Y of rework" (means per run: the Planner's mean cost, stronger minus stays, and the rework's mean cost, stays minus stronger; a negative saving reads "adds $Y of rework"). A group under 20 runs says "not enough runs yet" and gives no verdict. With 20 runs in each group it says whether the difference in the one-round share is **more than chance** (larger than 2 × √(p₁(1−p₁)/n₁ + p₂(1−p₂)/n₂)) or **could be chance**, as in the effort comparison.

## Tip post-mortem (issue #1309)

In the Model tips section, for one repo (the repo filter, or the only repo there is), for the dates of the page. Code: `tip_verdict.py`, `tip_postmortem.py`, `tip_rules.py`, `tip_compare.py`; routes in `api/tip_routes.py`; web `TipPostmortem.tsx`. The reminder below links to the section (`/dashboard?repo=<id>#model-tips`).

**A verdict per run with a tip**, by rule and with no model (`GET /api/repos/{repo}/tip-report?from=&to=&tz=`):

| Verdict | When |
|---|---|
| **Too low** | the tip was easy, and the Coder needed 3 or more rounds, or the run failed because of its code |
| **Too high** | the tip was hard, the Coder ran on medium, and one round was enough (and the run did not stop for a reason other than its code) |
| **Right** | the tip was easy and the Coder needed 1 or 2 rounds; or the tip was hard, the Coder ran on medium and needed 2 or more |
| **Can't tell** | the tip was hard and the Coder ran on high (nobody knows how medium would have done), the owner changed the model or effort, the run was cancelled, or it failed for a reason other than its code (a time or usage limit, the environment, a conflict, a flaky test) and its rounds had not proved the tip: an easy tip with 3 counted rounds stays **Too low**, a hard tip on medium with 2 or more stays **Right**. The reason is in words, such as "The run stopped at its time limit, so it says nothing about the tip". A hard tip on medium that failed because of its code stays **Right** |

A round is a finished Coder step. Only rounds caused by the code count: a failed check, or a review that asked for changes. A round for a known flaky test, an environment problem, a usage or turn limit, a merge conflict or the owner's own new wish (a send-back) does not count; the first round of a run that is itself a merge-conflict or send-back run does not count either. A round with no recorded cause counts. A failure is "because of its code" unless it is a limit, the environment, a flaky test, a pre-existing failure or a conflict. Each row shows the tip and its `why`, what ran, the rounds with their causes (a failed check with the first line of its summary, such as the test's name; a review round with the reviewer, its most severe finding cut to one line of plain text and "(+N more)" from the step's `verdict.json`, or the review's one-line summary when that file can't be read), and the verdict with its reason in words.

**The owner can correct a verdict** and add one line ("the ticket was unclear, not hard"): `PUT/DELETE /api/repos/{repo}/tip-verdicts/{ticket}/{seq}`. The correction is kept in the repo's `settings` row `tip_verdict_corrections`, wins over the rule, goes into the post-mortem's input and can be taken back.

**Write post-mortem** is a button; nothing runs by itself. One Sonnet call (`POST /api/repos/{repo}/tip-postmortems`), with its estimated cost on the button and its real cost after. A second press while one is writing is a 409; a failure stores nothing and the button becomes "Try again". The model gets the comparison above, the verdicts, the tips' reasons, the causes of the extra rounds and the owner's corrections, and answers four questions: (1) did high effort help, (2) where were the tips wrong (patterns), (3) what should the Planner learn (at most 5 proposed rules), (4) what next (keep, turn off, or compare for longer). **Code checks it:** question 1 is written by code from the numbers of the effort comparison (the model's numbers are never shown); with fewer than 20 runs in one of the hard groups it says "not enough runs yet", and "what next" is "compare for longer". A pattern must name at least 3 runs that are in the data and whose verdict fits it, else it is dropped and the page says how many were. Each rule is tried on the stored runs: the page shows how many of the wrong tips it covers and how many **right** tips have the same trait and would now be called wrong; the model names both lists, the code checks that they exist and have those verdicts (a rule with no covered wrong tip is dropped). Post-mortems are kept (the last 30, in the `tip_postmortems` row) with their dates and cost and can be opened again.

**Rules.** The owner accepts, edits or rejects each proposed rule (`POST .../tip-postmortems/{id}/rules/{index}`); nothing changes before that. A rule is decided once: a second accept or reject is a 409 and changes nothing (removing an accepted rule is the way to undo it). Accepted rules are kept per repo (at most 10, each can be removed with `DELETE .../tip-rules/{id}`) and are added to the Planner's instructions for the tip in that repo only (docs/workflows.md, "The Coder tip"). Each run records the rules its Planner had (`tip_rule_ids` in `run.json`); the post-mortem page lists each rule with the share of right tips before it (runs started before it was accepted, without it) and after it (runs whose Planner had it), and says "it did not help" when the share did not rise (5 runs on each side are needed first).

**Reminder.** When the effort comparison, over all finished runs of the repo, has 40 runs in each hard group, the Inbox shows one item (docs/attention.md, `tip_compare`). Dismissing it (`POST .../tip-compare/dismiss`) keeps it away for good.

## Model tips (issue #827)

`breakdowns.model_tips`: one block per group over the runs of the filters (not only the returned lanes) that have a Planner Coder tip. The page hides the section when there is none. Built from the step records of `run.json` (the run index has no model column). Each group has `count`, the averages of Coder rounds, CI failures, review rounds and cost (null for none), and a row per run: the tip (`opus · high`), what ran (the last Coder step's model family and effort, null before the Coder ran), Coder rounds (finished Coder steps), CI failures (failed `ci` check steps), review rounds (reviewer steps with a verdict, per node and attempt), cost and outcome (the run status, `merged` once its PR is).

Groups are exclusive, in this order: `tip_opus_ran_sonnet` ("tip opus, ran sonnet"), `tip_sonnet_ran_sonnet` ("tip sonnet, ran sonnet"), `matched` ("tip matched": the same model family in any other pair, such as opus and opus) and `other` (the rest: tip sonnet but ran opus, or no Coder step with a model yet). The report shows whether the tip was right (the tip changes only the effort, when "Use the Planner's effort tip" is on).

A run where the owner changed the Coder's model or effort (issue #832, `model_changes` in `run.json`) is listed even without a tip and goes to a first group, `owner_chose` ("owner chose"); its row shows the owner's setting and whether it followed the tip.

## Challenger numbers (`GET /api/dashboard/challenger`, issue #1214)

Five numbers that say how good the system really is, for the Challenger section ([challenger.md](challenger.md)). Its own
endpoint, like the Context panel. Query: `from`, `to`, `tz` (as the dashboard), `repo` (repeatable; none = all repos) and
`bucket=week|day` (a week starts on Monday, in `tz`). The answer has a scope `all` and one per selected repo; each has
`current` (the window), `previous` (the window of equal length before it) and a `series` with one point per bucket.
Built from the stored scorecards (#1207), the run rows and each step's `brain.json`; no model runs. While the toggle
`mifal-1204-challenger` is off the route answers 404 `feature_off` and computes nothing.

A merged ticket counts in the period its PR merged (once per ticket).

### The Challenger section and its own numbers (#1203)

The dashboard shows the numbers in a section "Challenger" after the other panels (nothing while the toggle is off): the
lead clean pass rate with its change against the previous period, a chart (a point per day up to a month, else per week;
a bucket under ten merged tickets has no point) with a dashed line and a diamond where a change from a challenge was
applied (`GET /challenges/markers`), tiles for rework share, cost per merged ticket, brain weight (bytes / 4 = tokens a
run) and runs needing help, and for all repos a table per repo. Under ten merged tickets one message "N of 10 merged
tickets so far" replaces chart and tiles. `GET /api/dashboard/challenger/own?repo=&days=30` (same toggle gate, 404
`feature_off`) gives the Challenger's own record summed over the repos: opened, proven, not proven, accepted, dismissed,
done by itself, undone, hit rate, `oldest_waiting_days` (the oldest card in `your_call`) and `gains`. The two gains are
dollars a week and never one total: **measured** = cards closed `worked` with a settled effect, **estimated** = cards
applied and not yet settled; only cards with a dollar unit count. They are drawn apart (solid and dashed).

- `clean_pass_rate` (the lead number): merged tickets whose merging run was a clean pass / merged tickets.
- `rework_share`: rework cost / total cost over every run of the merged tickets (a rerun counts as full rework). 0 when
  nothing was spent.
- `cost_per_ticket_usd`: the cost of every run of a merged ticket (also the runs outside the period, explore excluded)
  / merged tickets.
- `brain`: `notes` (notes in the vault; for all repos each distinct vault once), `mean_bytes_per_prompt` (mean brain
  bytes of the step prompts of the finished runs in the period) and `reasoned_share` (injected notes with the reason
  `failure` or `paths` / injected notes). None when there is no data.
- `needed_help_share`: finished runs in the period with a manager action, an inspector note or an owner rerun / finished
  runs. An unknown count is no help.

`state` is `not_enough_data` when a period has fewer than 10 merged tickets (`min_tickets`): the five values are then
None and `merged_tickets` still says how many there are. It holds per period, per scope and per bucket.

## Brain (`GET /api/dashboard/brain`, issue #1357)

The section "Brain" sits above the Challenger section. It answers in one place what goes into the brain and what comes
out. Its own endpoint, so `/api/dashboard` does not get slower (the git history is read once and cached by the tip of
`main`). Query: `from`, `to`, `tz` (as the dashboard), `repo` (repeatable; none = all repos) and `list=<key>`. Only the repo
and time range filters apply; workflow, status and the other filters do not. No model runs.

**Every number is a list.** The count is `len` of the list behind it, so nothing is counted twice and a number equals the
list it opens. `list=<key>` returns the rows of one number in `items` (`repo`, `id`, `title`, `at`, `reason`, `exists`);
every number on the dashboard links to it on the Knowledge page (`?view=history&list=<key>&from=&to=&tz=&repos=`), with the
window the dashboard resolved. A number links to the Knowledge page of the single filtered repo, else of the first repo.

**Where notes come from.** Notes in and out are read from the vault's git history on `main` (permanent and dated;
`raw/.auto-merged.json` is pruned after 30 days). A note is a `.md` under `repos/<owner>/<name>/{gotchas,conventions,decisions}/`
or `topics/` (topics count only when no repo filter is set). Hubs, logs, `index.md` and `BRAIN.md` are not notes. A rename
keeps a note's identity; a move into `retired/` is a leave, a move out of it an enter. A note that was let in, removed and
let in again is one note with its last state.

**The window rule.** `start` is the notes present at `from`, `end` the notes present at `to`. A note absent then present
entered; present then absent left; absent at both ends but with events inside entered and left; present at both ends is
neither. Each note is attributed by its last enter or leave event, so `start + entered - left = end`, for the window and
for each week. Weeks start on Monday in `tz` and are clipped to the window; `notes` is the number at the end of the week.

| Row | Key | What it counts | Source |
|---|---|---|---|
| Got in | `entered.owner` | notes you approved | the `Mifal-By: owner` trailer of the approval merge commit, a `Restore ` or `Let in ` commit |
| | `entered.judge` | notes the judge let in | `Mifal-By: judge`, else a `let_in` verdict (`raw/.verdicts.json`) just before the merge |
| | `entered.evidence` | notes the evidence check let in | `Mifal-By: evidence`, else a record in `raw/.auto-merged.json` with no verdict |
| | `entered.not_recorded` | notes whose source cannot be proved | merges before the trailer existed |
| | `entered.total` | all notes that got in | git history |
| Left | `left.recheck`, `left.use`, `left.challenger` | notes retired by the re-check, by no use, by the Challenger | `retired_by` in the retired note's front matter |
| | `left.owner` | notes you removed | a `Remove ` commit, or a delete in a `Mifal-By: owner` merge (a delete the librarian proposed and you approved counts as removed by you) |
| | `left.not_recorded`, `left.total` | other leaves, all leaves | git history |
| Not let in | `not_let_in.owner` | notes you refused | `raw/feedback/` entries with `refused: true` and no `author` |
| | `not_let_in.judge` | notes the judge dropped | the same, `author: judge`; refusals you overruled ("Let it in anyway") are skipped |
| | `not_let_in.evidence` | notes dropped for missing evidence | `dropped` events of `raw/.learning-events.jsonl`, once per title |
| | `not_let_in.expired` | candidates that expired | `expired` events of the same log, once per title |
| Waiting now | `waiting.owner` | notes waiting for you | the pending branch (not limited to the window) |
| | `waiting.second_run` | candidates waiting for a second run | `learning_gate.open_candidates` (not limited to the window) |

A refused note counts once (the newest refusal of that path) and not at all when the note is in the vault at `to`, or was let in and then removed in the window (its last state is "left"; only the judge's refusals are not filtered this way).
`reasons` holds the top three reason codes of a "Not let in" row. The numbers are `notes.start`, `notes.end` (the lists of
the notes present then).

**"not recorded", never 0.** A source that did not exist yet shows as `count: null` with `recorded_since`: the trailer
(`era`: the first commit with `Mifal-By`) for who let a note in or retired it, the first line of the event log for the
evidence check and expiry, the first refusal or verdict for the judge. A count is null when it has no rows and `recorded_since` is missing
or is not before `to`; a source inferred from verdicts or auto-merge records keeps its rows, and `recorded_since` is never later than the earliest row. When `recorded_since` is after `from` the section adds "recorded since <date>".

**Do the notes help?** Taken from the Impact measure ([brain.md](brain.md) §11 to §12), not computed again:

- `help.reached`: notes that went into an agent prompt for a reason (`failure` or `paths`, not filler) in the window
  (`brain_impact.window_reached`, from each step's `brain.json`).
- `help.unused`: notes in the vault at `to` that are at least 30 days old and were not used in the 30 days before `to`
  (`last_used` of the usage counters).
- `help.failures`, `help.with_note`, `help.missed`: failed checks in the window that a note warns about (`brain_impact.scan`),
  those with the note in the Coder's prompt and those where it was missed. With fewer than 20 failures
  (`too_few_failures`) the page says "too few to tell".

**Is the judge right?** Hidden (`judge_shown` false) while Auto was never on: no repo has `brain_approval: auto`, and no
verdict, judge refusal or judge trailer exists. Both numbers show as "3 of 41", not only as a percentage:

- `judge.let_in_wrong` of `judge.let_in`: notes the judge let in during the window that you removed, or the re-check or
  the Challenger retired, within 60 days (retired for no use is not wrong).
- `judge.dropped_overruled` of `judge.dropped`: distinct notes the judge dropped in the window (overruled drops
  included) that you let in anyway, with "Let it in anyway" or later by approving them.

An empty brain (no notes, nothing refused, nothing waiting) shows one sentence and no chart. A source that fails to read
logs and shows "not recorded" for its numbers; the route does not answer 500. The chart has a text alternative: its label
and a table for screen readers.

## Questions (`GET /api/dashboard/questions`, issue #1473)

Two blocks, counted by code from the stored answer rounds; no model runs. Only questions answered through the first-pick flow
count (a script's one-step answer is "not measured"; a GitHub reply is `not_known`), and a round marked "not counted" (a fact was missing, or
"This wasn't in the question") is left out of both; late assistant picks count nowhere. Every number opens its list: the
question as it was shown, its answers, the reason, what the owner picked first and in the end. Under 20 questions a block says
"too early to say".

- **Are the recommendations good?** How often the owner's first pick was mifal's, next to what picking at random would give and
  next to the old answers given with mifal's pick shown first (marked; 41 of 46 on 25 Dec 2026; the manager's answers are not in it). How often mifal and the assistant changed
  the owner's mind, how often the owner kept a different pick, and who differed (only the owner, only mifal, only the
  assistant, all). "Not sure" is never agreed or different.
- **Are the questions clear?** How many got "not sure" (number, share, per week, each week opens its list) and the reasons ("Not given" is its own number),
  how many were answered in own words, one sentence by code about the most common reason (don't understand: clearer words;
  can't choose: the answers do not show the difference; doesn't matter: the Planner should decide alone), and the old and the new
  question format (#1474) apart (questions, not sure, own words, each with its list). A round that is still open counts nowhere
  and is not served: its first picks are not for an assistant that has not locked its own.

## Needs you

The dashboard has no "Needs you" list any more. The Failures panel starts with one line: the count of the attention list
and a link to the Inbox (see [attention.md](attention.md)).

## Where the time goes (`/time`, `GET /api/time-report`, `mifal report time`)

Where the hours of the last finished tickets went (#351). A ticket is "finished" when its PR merged. The report lists the
last N (default 20, at most 200) by merge time, for one repo (`?repo=`, repeatable) or all of them. Nothing is stored
for it: it is computed from the `runs` index, each run's `run.json` and the merge stages (`merge/stages/<n>.json`).

**Phases.** A phase is the union of the time intervals of the steps that map to it, so parallel reviewers are not counted
twice. A ticket's total is the sum of its phases; time between steps that no phase covers is not counted.

| Phase | Where it comes from |
|---|---|
| Waiting for a run slot | `created_at` → `started_at` of every run of the ticket (also feedback and fix runs) |
| Planning, Coding | Planner steps; Coder, Repair steps (first run only) |
| Lint, Typecheck | check steps of that kind (they take no slot) |
| Waiting for a check slot | `slot_wait_ms` of a test (or other heavy) check step, and of the merge stage's Tests step |
| Tests | a heavy check step minus its slot wait and its baseline time |
| Baseline runs | `baseline.duration_ms` of a check step (the same check on the base commit); steps from before #351 have none and show 0 |
| Review | reviewer steps (and the merge stage's Review step) |
| Waiting for an answer | `waited_ms` of every run (finished User-review waits) |
| Feedback and fix rounds | the whole working time (`started_at` → `finished_at`) of every run after the first delivery (`kind` is not `issue`, or `feedback` is set) |
| Waiting in the merge line | from the delivering run's `finished_at` (or the previous merge stage's `finished_at`, whichever is later) to the stage's `started_at` |
| Rebase, Conflict fix, Merge tests, CI, Merge | merge stage steps by name: `Rebase*`; `Resolve conflict*` and `Fix after rebase*`; `Tests*` and `Fix tests*` (minus the slot wait); `Checks*`; `Push*`, `Merge`, `Verify` |

The merge-line wait is an approximation: the board has no timestamp for joining the line, so the wait also includes the
time the PR stood waiting for a person's review or mark. A ticket with several merge turns (a re-rebase, a fix round)
sums them; each later turn's wait starts when the previous one ended.

**Totals and medians.** Per phase: the total over the listed tickets, its share of all the time, and the median per
ticket. Tickets without the phase count as 0 in the median. The top three phases by total go in one sentence
("Tests took 46% of the time; waiting for a check slot 18%; …").

**Throughput.** PRs merged in the last 7 days (counted once per issue and PR): the number, per hour (÷ 168), per day
(÷ 7) and the merges of each UTC day.

**Load.** Every check step records `slot_wait_ms`, `load_start` (the machine's 1-minute load average when the slot was
held), `load_end` (when the check ended) and `cpus`; the merge stage's Tests step records the same. A phase is flagged
(a warning mark, a hatched bar segment, a `*` in the CLI) when either reading is above `cpus`, because it may have run
slower than usual. Steps from before these fields have no reading and are never flagged.

**Page.** `/time` (a button on the dashboard, `?repo=` and `?last=` in the URL): the sentence, throughput tiles, a
stacked bar per ticket (bar length compares tickets; hover a segment for the phase and its time), and a table of the
phases with total, share and median. It has loading, empty and error states and works on a phone.

**CLI.** `mifal report time [--repo X] [--last 20] [--home DIR]` prints the same table: one row per ticket, one column
per phase, then Total, Median and Share rows, the throughput and the sentence. An unknown `--repo` exits with 2.
