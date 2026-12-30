# mifal: phase 2, the runtime

Phase 1 delivered the factory graph editor. Phase 2 makes factories **do the work**: the runtime watches GitHub
issues, runs the active factory on each Ready issue in its own git worktree with real Claude agents and check
scripts, opens a PR, and records everything (timings, cost, traces) under `.mifal/runtime/`. A kanban board
shows every issue's progress live; clicking a card opens a detailed, easy-to-follow run view.

Decisions were settled in a grilling session (2026-11-18); this document is the contract for the build.
**Shared contract code** (do not change without updating both sides and this doc):

| Side | File | What |
|---|---|---|
| server | `server/src/mifal/schemas/` (package) | API + file models (pydantic) |
| server | `server/src/mifal/db/` (package, one module per feature) | SQLite tables: an index of files, or the owner of the data (see below) |
| server | `server/src/mifal/runtime/ports.py` | Adapter protocols + data classes (GitHub, Git, AgentRunner, CheckRunner) |
| server | `server/src/mifal/runtime/paths.py` | Every runtime file path |
| server | `server/src/mifal/runtime/bus.py` | In-process event bus feeding SSE |
| web | `web/src/lib/api/types.ts` (section "phase 2") | Mirrors the `schemas/` package |

**Which tables own their data.** The repo database (`mifal.db` in the repo's mifal folder) is not only a cache. The
tables of the runs and their steps (`runs` and the like) are an **index of files** (`run.json` and the step folders):
`reindex` rebuilds them. These tables are the **owner** of their data, and deleting `mifal.db` loses it: `settings` (the
merge and risk rules, and the other keys), the local-only columns of `issues` (queue order, `ready_since`, ...), and the
merge state, which is keyed by ticket, run and commit: `merge_marks` (review marks), `merge_stages` (one row per merge
stage; the stage files are a copy), `merge_outcomes` (the latest decision per PR head), `merge_ci_recovery` and
`merge_notices`. Before #247 the merge state lived in five JSON values of `settings`; start-up moves them (see
`docs/merge-stage.md`, "Where the merge state lives").
| web | `web/src/lib/api/client/` (one module per feature) | Typed fetch functions + query keys |

---

## 1. Scope

**In:** GitHub sync (poll), board, label lifecycle, run engine (graph walker with fan-out/join/retries), Claude
Agent SDK agent runner with role-based tools and limits, check runner, git worktrees, commits per step, PR creation,
live status comment, run files + JSONL traces with redaction, run view, crash recovery, pause/cancel/retry/resume,
active factory, runtime settings page + health check ("doctor"), PR-review feedback re-runs, explorer agent
(first-run + on demand), `mifal run` headless CLI, fakes for tests, live smoke script + private playground repo.

**Out (later):** webhooks, multiple repos per project, cost dashboards across runs, auto-merge, `curl | sh` installer.

## 2. Concepts

- **Ticket**: what a run belongs to. For issues it is the issue number as a string (`"42"`); explorer runs use
  the ticket `"explore"`. Runs are numbered per ticket: `seq` 1, 2, …. A run is addressed as `<ticket>/<seq>`.
- **Run kinds**: `issue` (normal), `feedback` (re-run triggered by a PR "changes requested" review), `explore`, `review` (rerun of the reviews only) and
  `verify` (Prod verify after a merge, see `docs/prod.md`: no workflow snapshot, steps `deploy`, `smoke`, `outcome`; it is not
  the task's own state, so `latest_for_issue` skips it like a `review` run).
- **Step**: one execution of one node inside a run. Steps are numbered in start order (`01`, `02`, …); a node that
  runs again (retry loop) gets a new step with `attempt` + 1. Start, Join and End are steps too (Start/Join are
  instant; End is the "deliver" step: commit, push, PR).
- **Active factory**: exactly one factory runs issues. Stored in SQLite `settings.active_factory`. Activation
  requires the saved `factory.yaml` (not the draft) to pass server-side validation (same rules as the editor).
  Each run snapshots the factory YAML into its run folder at creation; later edits never affect it.

## 3. Files

```
<project>/.mifal/
  .gitignore                 # written by init: runtime/  .core/  mifal.db*  factories/*/.draft.yaml  (old; see docs/history.md)
  context/repo.md            # explorer output; included in every agent brief when present
  runtime/
    .lock                    # {"pid", "host", "mode": "ui"|"headless", "started_at"} while an engine owns the project
    requests/<uuid>.json     # control requests from a non-owning process (cancel/retry/explore/answer/answer_picks), consumed by the owner
    <ticket>/
      issue.json             # last GitHub snapshot (GhIssueDetail) for issue tickets
      worktree/              # git worktree on branch mifal/issue-<n> (issue tickets only)
      runs/<seq>/
        run.json             # RunRecord: rewritten atomically on every state change
        factory.yaml         # snapshot
        events.jsonl         # RunEvent per line, append-only
        cancel               # presence = cancel requested (written by any process)
        steps/<NN>-<slug>/   # slug = node name slugified, e.g. 04-coder, 07-security-review
          step.json          # StepRecord (also embedded in run.json)
          prompt.md          # agents: the exact system + user prompt sent
          trace.jsonl        # agents: TraceEntry per line, appended live
          blobs/<n>.txt      # tool outputs > 32 KB referenced from trace entries
          output.md          # agents: final text (reviewers: rendered verdict + findings)
          verdict.json       # reviewers: VerdictOutput
          diff.patch         # write-capable agents: the commit this step produced (git show)
          result.json        # checks: CheckRunResult
          stdout.log / stderr.log   # checks
```

All JSON is written with `util.atomic_write`. `run.json` embeds the full `StepRecord` list so the board and the
run view need one read. `paths.py` is the only place these paths are built.

**How a run came to be (#1206).** Four optional fields say it without guessing from prompt text; a `run.json` written
before them still loads (every field is `None`/absent):

- `started_by` and `cancelled_by` on the run: `{kind, actor, action}`. `kind` is `owner`, `manager`, `inspector`,
  `sync`, `stack` or `schedule`; `actor` is a GitHub login (the Tailscale login of a web click, else `owner`) or the
  agent's name; `action` is `ready`, `retry`, `resume`, `send_back`, `cancel` or `replan`. The entry point says who is
  acting (`runtime/origin.py`: the web routes, a control request, the manager, the umbrella inspector, the sync pass, the
  stacker); the engine stamps the record. Nothing set means the field stays empty. A run ended by the inspector's
  re-plan, or cancelled by a person, carries `cancelled_by`.
- `replan_of` on the run the umbrella inspector starts after a re-plan: `{ticket, seq, umbrella}`, the run it cancelled
  and the umbrella. The cancelled run ends `cancelled` with error reason `replan`.
- `max_turns` on an agent step: the turn limit it really got, after the agent file's frontmatter override and any cap
  (the run-level `limits` only holds the default).
- `rerun` on a Planner step that ran again inside the run: `{reason, via_edge, note}`. `reason` is `ticket_changed`,
  `overlap_drop`, `sent_back`, `inspector`, `review_findings` or `other`; `via_edge` the edge it came by (empty when a
  person's answer started it); `note` the first 300 characters of the text it carried to the Planner.

**Redaction** (applied to everything written under `runtime/`: prompts, traces, outputs, logs, and also `run.json`,
`step.json`, `events.jsonl` and the `issue.json` snapshot, because summaries and error messages come from agents,
checks and GitHub): regexes for GitHub tokens (`gh[pousr]_…`, `github_pat_…`), Anthropic keys (`sk-ant-…`), generic
`sk-…`, AWS `AKIA…`, Slack `xox?-…`, Google `AIza…`, npm `npm_…`, GitLab `glpat-…`, `Bearer <token>`, PEM private-key
blocks, plus the literal values of environment variables whose name matches
`TOKEN|SECRET|KEY|PASSWORD|PASSWD|CREDENTIAL|AUTH` (value length ≥ 8). Replacement: `«redacted»`.

**Trace entries** (`trace.jsonl`, `TraceEntry`): kinds `prompt` (data `{system_prompt, model, tools}`), `text`,
`thinking`, `tool_use`, `tool_result`, `system`, `result`, `error`, `limit` (data `{limit}`). The `result` entry's
`data` is exactly `TraceResultData`: `subtype, is_error, cost_usd, usage{input,output,cache_read,cache_write},
num_turns, duration_ms, stop_reason, terminal_reason, session_id` (the SDK and fake runners both write it).
An agent step lists `files.prompt` and `files.trace` in `run.json` as soon as the agent starts, so the run view can
follow the trace live. Reviewer steps also carry `findings` (`FindingCounts`: blocking / should_fix / nice_to_have).
`nice_to_have` findings are also saved as follow-ups (see Follow-ups below).

**Findings and their outcomes.** Every finding of a reviewer step also gets a row in the repo database's `findings`
table (`FindingRow`: run, review round, step, reviewer node name, `ordinal` in the verdict, severity, summary, file,
line, `outcome`, `outcome_at`, `follow_up_id`). `runtime/finding_outcomes.py` rebuilds a run's rows from its folder
(`run.json`, each reviewer's `verdict.json`, each Coder step's `diff.patch`); the engine calls it when a reviewer
step succeeds and again when the run finishes, so repeating it is safe. A round is a succeeded step of a reviewer node;
the next round is that node's next one. Outcomes are set by code:
- `raised_again`: the next round of the same reviewer repeats it. A finding repeats an earlier one when it names it in
  the optional `repeats` field (the number in the re-review brief's "Your previous review" list; an out-of-range value
  is ignored), or has the same file and normalised summary (lowercase, punctuation dropped, whitespace collapsed, first
  120 characters), or (runs without `repeats`) is about the same file and its text, without an opening such as "Still
  not fixed:" or "Not fixed:", is close to the earlier one. A finding with such an opening that matches nothing counts
  as repeating every serious finding of its file: when unsure, `raised_again`, not `fixed`.
- `fixed`: not repeated, and a Coder step between the two rounds changed any file.
- `withdrawn`: not repeated and nothing was changed in between: the reviewer dropped it. It counts as raised, but
  neither as fixed nor as open.
- `open_at_delivery`: raised in the reviewer's last round and the run succeeded (the should-fix items listed on the PR).
- `not_reached`: raised in the reviewer's last round and the run failed, was cancelled or interrupted before a fix round.
- `duplicate_of`: a failed join merged it into another reviewer's finding (the `duplicate_of` column holds
  `step_id:ordinal` of the one kept); `not_confirmed`: the "Check findings" step did not confirm it (issue #252). Both
  only apply to blocking and should-fix findings and override the outcomes above.
- no outcome (empty) while the run is still active.
- `nice_to_have`: the state of its follow-up: `follow_up` (pending), `ticket` or `closed`. Closing a follow-up, linking
  it to a ticket, or a linked ticket closing on GitHub updates the finding. A suggestion a review loop repeats is
  one row, from the round it first appeared in.
**Every Coder round gets every open finding (issue #521).** Whatever edge starts a Coder round (a failed join, a failed
CI or check step), its brief lists the cause *and* the latest finished verdict of each reviewer node: its open
`blocking` and `should_fix` findings, minus the ones the checker did not confirm, minus an approving verdict. The
verdict is read when the brief is built, so a review that finished after the round was queued is in it. A review that
finishes while a Coder round runs is not in that round (no channel into a running agent): the engine logs an `info`
event and the finding goes to the next round (a reviewer that requested changes is never kept as approved, so it
reviews again). A finding the same reviewer raised in earlier rounds (same file, lines within 3, similar text) carries
`raised: N`; the brief marks it "raised N times, not addressed" and puts it first. `raised` is computed by the brief and
the step detail API; a value stored in `verdict.json` (always the default 1) is ignored. The run page shows it as a
`raised N×` badge on each round's review; a single cross-round list of open findings is deferred. A Coder round skips
a reviewer verdict that an earlier Coder round already started after (it had it; the re-review has not answered yet).
A late verdict alone does not start a round: the next round happens when the reviewer's re-run raises the finding again.

The run page shows the outcome next to each finding of a review step (`GET .../steps/{id}` adds `outcome` and
`outcome_at` to the verdict's findings; `verdict.json` itself is not changed). A one-time background job
(`runtime/findings_backfill.py`, setting `findings_backfill`, no agent calls) fills the table from the run folders that
exist when the runtime starts; runs with no `run.json` or no verdict files are skipped. The dashboard's Reviewers table
reads these rows (docs/dashboard.md). The job is versioned (`version` in the setting; 2 since #1445): when the rules
change it runs once more, recomputes the rows and rebuilds the stored scorecards that exist, and opens no Challenger
card and sends no message.

**Truncation**: a tool result over 32 KB is written to `blobs/<n>.txt` (redacted) and the trace entry keeps the
first 2 KB with `truncated: true, blob: "blobs/<n>.txt", bytes: <full size>`.

## 4. GitHub

- All access goes through the adapter `GhCliGitHub` (`github/gh.py`) and one of two transports (see
  **Transport** below); the repo is `settings.repo` or derived from `git remote get-url origin`. `viewer_login` from
  `GET user`.
- **Sync loop** (every `poll_interval_s`, default 30; and `POST /api/sync`): list open issues (PRs excluded, newest
  200) → upsert `issues` table (+ `issue.json` for tickets that have runs) → enqueue issues carrying the active
  factory's trigger label that have no queued/running run → list open PRs with head `mifal/issue-*` and their
  reviews → enqueue `feedback` runs for new `CHANGES_REQUESTED` reviews (dedupe in `pr_reviews`) → detect merged
  or closed mifal PRs → remove their worktrees → remove idle worktrees → prune stale tracking refs
  (see "Worktree cleanup" below; this runs every 10 minutes and after an issue closes). Sync errors are kept in `RuntimeStatus.sync_error` (shown in UI).
- **Closed-issue handling** (issue #338, `Syncer._confirm_closed`): an issue missing from the open list is only a
  hint, never proof (a partial, stale or empty answer looks the same). It counts as closed once `get_issue` says
  `closed`; only then does sync remove its claim label, close its row, cancel its queued run or cancel its waiting
  run. A read that fails, or says `open`, keeps everything as it is and the next pass retries. A pass in which more
  than 3 cached open rows, or more than 20% of them, are missing at once (one missing issue is always read) logs a
  warning with the list size and the numbers, and closes none; the following passes confirm one issue each (the one
  read longest ago) until the number is back within the limit. Rows already closed locally need no new read. Each
  claim removal and run cancellation by sync is logged in `mifal.log` with its evidence (`list=<size>`, the
  `get_issue` state, confirmed).
- **Labels** (ensured to exist with colours on first sync):

  | Label | Meaning | Colour |
  |---|---|---|
  | `mifal:ready` (Start `trigger_label`) | queued for the factory | `0e8a16` |
  | `mifal:in-progress` | a run is active | `1d76db` |
  | edge labels (`mifal:coding`, `mifal:fixing`, `mifal:reviewing`, `mifal:changes-requested`, …) | progress, set when the edge is traversed; replaces the previous edge label | `c5def5` |
  | `mifal:done` (End `final_label`) | PR opened | `5319e7` |
  | `mifal:failed` | run failed or was cancelled | `d93f0b` |

  Run start: remove trigger label, `mifal:failed` and the final label (a feedback run re-opens done work), add
  `mifal:in-progress`. Removal events are only logged for labels the issue actually had. End: remove in-progress + edge labels, add final label.
  Failure/cancel: remove in-progress + edge labels, add `mifal:failed`. Retry: remove `mifal:failed`.
- **Which labels are requests, which are output** (docs/workflows.md §4, issue #175): the local run state is the
  truth. `mifal:ready` (trigger), `mifal:wf:<id>` (claim) and `mifal:node:<name>` are *requests or ownership*: sync
  applies a claim change like the UI when no run has started, cancels a queued unstarted run when the trigger is
  removed, and otherwise reverts. All other labels in the table above, `mifal:risk:*` and `mifal:needs-input` are
  *output*: each sync puts them back to what the latest run says (one add + one remove call at most; closed issues are
  left alone). A reverted claim edit gets one comment starting `<!-- mifal:label-reverted -->`; status-label corrections are
  commented only when `labels_locked` is on, and are applied when the same difference shows on two syncs in a row.
  A trigger added while a run is active is removed again (event `label.reverted`). Which moves are allowed, the 409
  codes and `expect`: docs/workflows.md "Moving cards". Every revert gets a `label.request` event on the run. `runtime.labels_locked` ("Only mifal changes labels") makes the revert strict. A reset never discards an
  open PR's work (issue #198): sync resets only after a `failed` or `cancelled` run (`RESET_STATUSES`; `succeeded` is
  not one), and the run start (`Executor._decide_reset`) refuses to reset a branch that has an open PR unless a person
  started the run with the confirm (`run.created` carries `reset` and `replace_ok`). Sync and every other automatic path
  continue on the branch and log "PR #N is open on <branch>: continuing on the branch instead of resetting it". A hand
  start (a Ready move, Retry from scratch) after a confirm may reset: the old head is fetched and kept as the ref
  `refs/mifal/replaced/<n>-<seq>` (local and pushed to origin), the PR gets a comment naming it, and only then is the
  branch recreated. A failure to keep the ref fails the run (`git_error`); a failed PR lookup does not reset. The run
  record gets `discarded` (the branch was reset) and `replaced` (`pr`, `old_head`, `ref`, and `new_head` once the
  delivery pushed).
- **Brief matches the worktree** (issue #198): the Planner and Coder briefs have a "The worktree" section: check
  `git status`, `git log` and `git diff <base> --stat` before claiming earlier work is present, and the branch's real
  diff against the base (`(empty: the branch is at <base>)` at the start). When the run reset the branch (`discarded`)
  the section says "The earlier work on this issue was discarded: the branch starts from <base> again", the status
  comments of earlier runs (`<!-- mifal:run …`) are left out of the issue comments, and a resumed-and-reset run carries
  no "Progress so far". Uncommitted and new files are listed too, and after a stopped step the section says so (issue
  #1392, see [workflows.md](workflows.md)).
- **Status comment**: one comment per run, created at run start and edited (debounced to ≥ 5 s) as steps finish.
  First line is the marker `<!-- mifal:run <ticket>/<seq> -->`. Content: title "🏭 mifal run <seq> · <status>",
  a step checklist (every step except Start) (`- [x] Planner · 1m04s`, running step bold with "running…", failed step ✕ with reason),
  total time and cost, PR link when done, error reason + last error line when failed.
- **PR**: at End, the runtime pushes `mifal/issue-<n>` (`--force-with-lease`) and opens a PR (base = base branch)
  titled `<issue title> (#<n>)` with body: `Closes #<n>`, the "Where to look" block (`docs/workflows.md`, issue #249),
  the plan (Planner output, truncated, its headings nested
  under "## Plan"), check results,
  a review summary table (reviewer → verdict → blocking count), the step timeline, and a footer link-less note
  "Generated by mifal". Feedback runs push to the same branch and reply on the PR (a PR conversation comment) with a summary of what changed.

### Transport

`github/transport.py` gives the adapter two transports with one interface; callers see the same data and the same
error texts on both.

- **http** (default): one persistent `httpx` client calls the REST API directly. The host follows `gh`'s configuration
  (`GH_HOST`, else `github.com`; a GitHub Enterprise host uses `https://<host>/api/v3`). The token comes from
  `gh auth token`, read at start and again after a 401. It lives in memory only, is never written to a file, and is
  registered with the redactor (`register_secret`), so it is hidden in every run file and log line. Headers are never
  logged.
- **ETag**: for every GET the transport keeps the ETag and the parsed body of the last answer per URL (in memory, at
  most 512 entries and 16 MB, least recently used out first), sends `If-None-Match`, and on `304 Not Modified` returns
  the stored body. GitHub does not count a 304 against the primary rate limit, so an unchanged answer costs nothing.
  Each page of a paginated list is conditional on its own.
- **Limits and failures**: a 403/429 with the quota used up raises `GitHubRateLimited` with `reset_at` from
  `X-RateLimit-Reset`. A secondary limit with a short `Retry-After` (≤ 10 s) is waited out once; a longer one raises
  `GitHubRateLimited` with `reset_at` = now + `Retry-After`. A dropped connection is retried once; a timeout raises
  "GitHub request timed out after Ns (METHOD path)".
- **gh** (fallback): the previous behaviour, one `gh api` process per call. It is used when
  `MIFAL_GITHUB_TRANSPORT=gh` is set, or when `gh auth token` gives no token. The log says once per process which
  transport is in use (logger `mifal.github`).
- **Numbers**: `GET /api/runtime` (`RuntimeStatus`) carries `github_calls_1h` (API calls in the last hour),
  `github_not_modified_pct` (the share of them answered 304) and `github_remaining` (the budget left, from the last
  `X-RateLimit-Remaining`); they are null on the gh transport and the fake GitHub. The runtime panel shows them, and
  the doctor and machine health list the transport as the "GitHub transport" row.

## 5. Engine

One engine (`mifal.runtime.engine.Runtime`) is hosted either by `mifal serve` (FastAPI lifespan) or by
`mifal run` (headless, `--once` processes the queue until empty then exits). It acquires `runtime/.lock`; if a
live process holds it, the server runs in **observer** mode (`RuntimeStatus.state = "external"`): read APIs work,
label moves go straight to GitHub, and cancel/retry/explore (and `answer_picks`, an answer round write, #1570: the other process checks it on a copy, writes the request and waits up to 5 s for the owner to apply it) are written as `runtime/requests/*.json` (cancel also
writes the run's `cancel` file) which the owning engine consumes within a poll tick. Stale locks (dead pid on the
same host) are taken over.

**Scheduler**: at most `max_concurrent` (default 3) runs in flight; queued runs start in Ready-column order
(`issues.queue_pos` ascending, then `ready_since`). Feedback and explore runs queue ahead of new issues. Pause stops
new runs from starting; running steps finish (and their runs keep going until the next step boundary, where they
wait). Pause state persists in `settings.runtime_paused`.

**Graph walk** (`executor.py`), per run, asyncio:
1. Activation = `(node_id, via_edge, parents, group)`. The run starts with the Start node (issue runs) or the Start
   node's `feedback_target` (feedback runs; default: the second agent node in flow order, or the only one).
   Feedback runs therefore have **no Start step**: step 01 is the feedback target.
2. Executing a node yields a step with `outcome`. For every outgoing edge whose `outcome` matches: if
   `max_retries` is set, increment `retries[edge.id]`; if it exceeds `max_retries` the run fails with
   `retries_exhausted` ("Run tests failed 4 times; limit is 3 retries"). Otherwise apply the edge's label and
   activate the target. Several matching edges = **parallel**: all targets start concurrently and share a `group`.
3. **Join** collects arriving branches in `joins[join_id]`; it fires when one branch per incoming *source node* has
   arrived (a check wired to the join on both `pass` and `fail` is one branch), then resets (so retry loops work). Outcome `pass` iff every arrived step has `verdict == "approve"` (agents
   without a verdict count as approve; a failed step counts as reject). On `fail`, the merged findings (blocking
   first, each tagged with its reviewer) go into the next agent's brief.

   **Lean review loop (issue #213).** A join has a setting `lean_review_rounds` (default on, also for workflow files
   saved before it existed; the join's panel in the editor has the switch). On: (1) in a fix round only the reviewers
   whose last verdict asked for changes run again. A reviewer that approved ends `skipped` with the summary "Approved
   in round N" (`approved_round` on the step; the run page and the status comment show "Approved in round N (not
   re-run)") and the join counts it as approved, unless the fix's diff since that review (`reviewed_sha`) touches a
   file under the reviewer's own `paths`. A reviewer without `paths` that approved is re-run only after a big fix (more
   than 150 added and removed lines since `reviewed_sha`, without tests, docs and what a merge of the base branch
   brought in) or when the acceptance criteria changed since its approval (#1580; its step says "Runs again: …"). "Rerun reviews"
   (a `review` run) always runs every reviewer. (2) A failed join whose findings are should-fix only takes exactly one
   fix round (`soft_fix[join]` in `run.json`): the Coder, the checks and the re-review; then the run delivers and the
   PR lists the remaining should-fix items under "Open review findings" (the End step's summary ends with
   "· N should-fix items open"). Any blocking finding, in the first review or in the re-review, keeps the retry loop
   (`max_retries`). Off: every reviewer runs every round and should-fix items loop until the retries run out.
   **Duplicates and the check step (issue #252).** When a join fails, findings of *different* reviewers that name the
   same file (lines within 3 of each other, or both without a line) and have a similar summary (the better of a
   character ratio and a word overlap, at least 0.6; 0.8 when neither names a file) become one finding in code
   (`runtime/finding_merge.py`, no agent). It lists every reviewer and keeps the highest severity and that finding's text;
   one reviewer's own findings never merge. The merged list is stored as the join step's `findings.json`. If the join
   has `check_blocking_findings` on (default) and a blocking finding is left, one synthetic step, "Check findings"
   (role `checker`, node type `findings_check`, read-only tools, caps of 20 turns, 3 minutes and $0.50), checks each
   blocking finding against the code and answers `confirmed`, `not_confirmed` or `unclear` (a missing answer counts as
   `unclear`). `confirmed` and `unclear` stay blocking. `not_confirmed` findings leave the fix brief and the blocking
   count; their reasons are in the step's `findings_check.json`, shown on the run page. When no blocking finding is left
   the rule above applies to the should-fix findings; when nothing blocking or should-fix is left the join passes
   ("N blocking findings not confirmed"). If the check step fails or times out, every finding stays as the reviewers
   gave it. The fix brief lists each finding with its reviewers and the checker's note. The step's cost counts in the run
   and shows in the dashboard under the role `checker`. "Rerun reviews" is unchanged: no merge, no check.
   The fix brief says "Fix every blocking and should-fix finding. Do not act on nice-to-have items: they are saved as
   follow-ups." and lists no nice-to-have findings.
4. **Agent** outcome is always `done`. An agent error or limit fails the run (`step_error` / `limit:<name>`). An agent whose process
   was ended by a signal that mifal did not send (#1490) continues once by itself with its session; the second time the run
   fails with `killed_outside` (`docs/manager.md`, "An agent stops only what it started").
   **Check** outcome is the script's `status`; a crash, invalid JSON or timeout → outcome `fail` with the reason
   in `summary` (so the fail edge handles it).
5. **End** = deliver: commit leftovers, require a diff vs `base_sha` (else fail `no_changes`), push, PR (or reply
   for feedback runs), labels, final status comment. Run → `succeeded`.
6. After every transition the run's `frontier`, `joins`, `retries` and steps are persisted in `run.json`, so a
   crashed run resumes exactly: on engine start, runs with status `running` (a crash) or `interrupted` (a graceful
   stop) get their running steps marked `interrupted` (with their duration so far), those activations are re-queued,
   and the run continues (status `running`, event `run.resumed`). A **graceful** engine stop (`mifal serve` / `mifal
   run` exiting) marks its in-flight runs `interrupted` right away, so the files never claim a run is running while
   no engine owns it; the board keeps such cards in their flow column and the run view explains that the run
   continues when the runtime starts again. `interrupted` runs count as active (nothing new is queued for the issue).
7. Cancel (API or `cancel` file): interrupt agents (SDK `interrupt()`), kill check process groups, mark running
   steps `cancelled`, run `cancelled` with error reason `cancelled`, labels → failed.

**Idle polling** (issue #259, `Runtime.is_idle`): a repo is idle when no run is queued, running or waiting, no merge
stage runs, no run has an open PR (mifal may still merge it) and nothing changed for 10 minutes. An idle repo syncs and
runs its merge tick every `idle_poll_interval_s` (repo setting `runtime.idle_poll_interval_s`, default 180, 5 to 3600,
Settings row "Idle poll interval"; the same value as `poll_interval_s` turns the feature off). It goes back to the normal
pace at once when a run is created or starts, a pass sees a change, someone opens the board or presses "Sync now", or
the API writes anything in the repo. `RuntimeStatus.idle` and `poll_every_s` say it, and the runtime pill shows "Idle:
syncing every 3 min". The cost: on an idle repo, a `mifal:ready` label added on GitHub is seen up to 3 minutes later.

**Phone shots** (issue #750, `runtime/phone_shots.py`, `docs/phone-audit.md` "Reviewers"): before a UI or UX reviewer's brief is built, a
run whose diff touches a mapped feature folder gets before/after phone shots of those routes. Repo settings
`runtime.phone_audit_max_routes` (default 6, 0 to 50, 0 = off; Settings row "Phone shots: routes per run") and
`runtime.phone_audit_timeout_s` (default 240, 30 to 3600, per side; "Phone shots: time limit").

**Worktree cleanup** (issue #226, `runtime/housekeeping.py`): besides the worktrees of merged or closed PRs, the cleanup
pass removes a ticket's worktree when all of these hold: its latest run ended (succeeded, failed or cancelled) more than
`worktree_keep_days` ago (repo setting `runtime.worktree_keep_days`, default 3, 0 to 365, Settings row "Keep idle
worktrees"); no run of the ticket is queued, running, waiting or interrupted; no open PR uses the branch; no merge stage
is running for it; and the worktree has no uncommitted changes (untracked files count; ignored ones such as `.venv` and
`node_modules` do not; a merge or rebase in progress counts). The **local branch is kept**, so a retry or resume makes
the worktree again from it (`ensure_worktree`). A worktree with uncommitted changes is left alone and logged once per
process. The same pass deletes `origin/mifal/issue-*` tracking refs whose branch is gone on the remote (it lists the
remote with `git ls-remote`; if that fails nothing is pruned), and `ensure_worktree` never starts a new branch from a
tracking ref whose branch is gone on the remote (it falls back to the base). The health check's **Disk** row shows the
size of `.mifal/runtime` and how many worktrees the cleanup would remove now (from the stored PR state, no network).

**Worktree + commits**: issue runs use `.mifal/runtime/<n>/worktree` on branch `mifal/issue-<n>` created from
`origin/<base>` after `git fetch`. After every write-capable agent step the runtime commits all changes
(`mifal(#<n>): <node name> (step NN)`); `diff.patch` = `git show --format= <commit>`; no changes → no commit and
no diff file. Coder agents may commit themselves; push is always the runtime's job. Retry **from scratch**
recreates the branch from base (force-push at End; with an open PR only after the confirm, see Run start); **resume** reuses the worktree and copies the finished steps
of the failed run that started before the failed step. Its frontier is every activation those copied steps produced
that no copied step consumed: the failed step, its parallel siblings and any other branch that was in flight or not
yet started (join arrivals are re-queued the same way). Retry counters are replayed from the copied traversals.

**Limits** (config, per agent overridable in its frontmatter): agent step 20 min / 60 turns; check 10 min; run
$5 cost and 2 h wall clock. The per-step SDK `max_budget_usd` = remaining run budget. Limit hits produce
`error.reason = "killed_outside" (an agent stopped from outside twice, #1490) | "limit:agent_timeout" | "limit:agent_turns" | "limit:check_timeout" | "limit:run_cost" | "limit:run_duration"`.

**`git` processes** (#257): `GitCli.count` / `GitCli.counts` count the processes it starts (the brain's `Vault.git_calls`
does the same). A step records the number it saw in `git_calls`, the run record keeps the total, and the server log has
one line per run. The origin repo and the git identity are cached per `.git/config` stamp, and a step's diff is read once
per HEAD (`_DiffSnap`); `tests/test_git_ceiling.py` fails when a simple fake run starts more than a fixed number. The commit
HEAD is at is read from git's own files (`vcs.git.head_sha`; git is asked when they do not say), and a comparison of two
commits is kept by their full ids (`GitCli._compare`). Nothing that depends on the working files or on a name that can
move, like `origin/main`, is kept.

### Issue changes during a run

The brief's issue section comes from the snapshot (`issue.json`) taken when the run starts. A person can edit the
issue or comment while the run goes, so the executor checks before it starts an agent step (planner, Coder, reviewers):

- **Cadence.** It reads the issue from GitHub (`get_issue`) at most once a minute per run (`ExecEnv.issue_check_s`,
  60 s; the run's start counts as a read). Tests set `Runtime.issue_check_s = 0` and a fake `issue_clock`.
  A failed read is logged and skipped; it never fails the run.
- **What counts.** A different issue **body**, or a **comment** that is new or was edited and does not contain a
  `<!-- mifal:` marker. mifal's own comments, label changes, the title and `updated_at` never count.
- **What happens.** The in-memory snapshot and `issue.json` are refreshed, so the brief's issue section shows the new
  text. The steps admitted in that pass also get a section **"The issue changed during this run"** with the body diff
  and the new comments, and a line saying the new text replaces the earlier version. Later steps see only the
  refreshed issue section.
- **Acceptance criteria.** If the `## Acceptance criteria` section changes after the Coder started (ticking a box is
  no change), the run does not start the reviewers. It parks in a User review **"Ticket changed"** (`kind:
  ticket_changed`; the held reviewer activations are stored in `review.json`). The answer is one of:
  **re-plan** (the planner runs again with the change section, then the Coder and the checks), **continue with the new
  text** (the reviewers run and get the change section), or **ignore** (the reviewers run without it). Either way the
  reviewers judge against the current text, and the same change does not ask twice. A reply on GitHub is mapped to a
  choice by its first choice word (`re-plan`, `ignore`, `continue`); other text means continue.
- **Resume.** A resumed run reloads `issue.json` as its baseline; changes made while it was down are not reported.

### Tickets in flight and overlaps

Two tickets that change the same code collide at the merge stage, after both are reviewed and green. (The merge stage runs one PR at a time per repo and base branch, in the order of the merge line: docs/merge-stage.md.) So the planner
sees the other tickets that are open (issue #206; code: `runtime/in_flight.py`):

- **In flight section.** The planner brief gets `## In flight`: the repo's open mifal PRs (`list_prs`, files from
  `list_pr_files`, i.e. `pulls/{n}/files`) and its active or parked runs (files from the run's `diff_stat` so far). At
  most 10, newest (highest ticket number) first; this ticket and its own PR are left out. Each has `#N title`, its
  files and two lines of its plan (the PR body's `## Plan`, or the run's latest `output.md`). A failed GitHub or git call
  gives a shorter list and a log line; it never fails the run.
- **`PlannerOutput.overlaps`.** `[{ticket, files, kind: "same_change" | "touches_same_code", note}]`. Tickets that were
  not in the brief are dropped. The runtime appends an `## Overlaps` section to the plan, one line per overlap the plan
  does not already name, and stores the list on `run.json` (`overlaps`, used by the board badge).
- **`touches_same_code`** only adds the note: it is in the plan, and the PR body gets `## Overlaps` with "May conflict
  with #199 in `engine.py`".
- **`same_change`** (the other ticket does what this one would) parks the run before the Coder in a User review
  **"Overlap"** (`kind: overlap`; `review.overlaps` and the held activations are stored in `review.json`). The answer
  is one of: **drop** (the planner runs again with a note to leave that part to the other ticket and narrow the
  plan), **wait** (`Blocked by #199` is added on GitHub and the run ends as cancelled "Waiting for #199"; the ticket
  keeps its trigger label, so it returns to Ready and the scheduler holds it while #199 is open), or **go** (the Coder
  runs). Each ticket is asked once: after an answer, the same overlap does not pause the run again. A GitHub reply is
  mapped to a choice by its first choice word; other text means go.

### Decisions (issue #621)

`PlannerOutput.decisions` (`schemas/decisions.py`: `Decision`, `DecisionChange`) is the plan's structured decision
list; see the "Decisions" item in [workflows.md](workflows.md). Step files: `decisions.json` in the planner's step
folder (the normalised list; `planner.json` carries it too). The Coder's `Handoff.decision_changes` (in `run.json`)
records departures. Issue #1128 adds to each `Decision` how it was made: `source` (`ticket` | `plan`), `question`,
`settled_by` (`owner` | `coder_decides` | `skipped` | `planner`), `settled_where`, `settled_by_login`, `settled_at`,
`constraint` and `note`, all optional; see "A ticket's open questions" in [autonomy.md](autonomy.md).

### API contracts (issue #624)

`PlannerOutput.contracts` (`schemas/contract.py`: `ContractFragment`) holds the plan's OpenAPI 3.1 / AsyncAPI 3 fragments. Step
files: `contract/openapi.yaml` and `contract/asyncapi.yaml` in the planner's step folder. The repo's current API
(`api_inventory.py`) is cached in `runtime/api-inventory/<base sha>.json` under the repo's `.mifal` folder. The Contract tests
step (`runtime/contract_node.py`, `runtime/contract_check.py`) writes `result.json`; see "The Contract tests node" in
[workflows.md](workflows.md).

## 6. Agents

`SdkAgentRunner` (`runtime/agent_sdk.py`) uses `claude_agent_sdk.ClaudeSDKClient` with `ClaudeAgentOptions`:
`cwd` = worktree (explorer: project root), `system_prompt` = `{"type": "preset", "preset": "claude_code", "append":
<agent markdown body + runtime rules>}` (Claude Code's own tool and git guidance stays in place; CLI
`--append-system-prompt`),
`model` = node model → agent frontmatter `model` → `settings.default_model`, `allowed_tools` by role,
`permission_mode="dontAsk"` (anything not allowed is denied, never prompts), `disallowed_tools` =
`Bash(git push:*)`, `Bash(gh:*)`, `Bash(curl:*)`… for every role, a `PreToolUse` hook that denies file tools whose
path resolves outside the worktree or into `.mifal/`, `max_turns`, `max_budget_usd`, `setting_sources=["project"]`
(the repo's CLAUDE.md applies), `output_format={"type": "json_schema", "schema": VERDICT_SCHEMA}` for reviewer
steps. Messages are mapped to `TraceEntry` lines as they stream (text, thinking, tool_use, tool_result, result).
`ResultMessage` gives `total_cost_usd`, `usage`, `num_turns`, `session_id`, `structured_output`.
The SDK reads each CLI message into a buffer (`max_buffer_size`, default 1 MB); a `Read` of a screenshot is one such
message (base64), and a bigger one kills the step. Every session sets `max_buffer_size` to 16 MB
(`MAX_BUFFER_BYTES`), and the `PreToolUse` hook refuses a `Read` of a `.png/.jpg/.jpeg/.gif/.webp` over 700 KB
(`IMAGE_READ_LIMIT_BYTES`) with "make a smaller copy first: `sips -Z 1200 <file> --out <step folder>/scratch/x.png`,
then Read that" (the step's `scratch/` folder is readable and outside the worktree). If a message still exceeds the
limit, the run fails with "The agent read a message larger than the SDK's limit (N MB) at <tool and file>", a runtime
error (`step_error`) that offers a retry and does not count against the Coder.
Verified offline against `claude_agent_sdk` 0.2.183 (bundled CLI 2.1.326): the options build to `--append-system-prompt`,
`--allowedTools`, `--disallowedTools`, `--permission-mode dontAsk`, `--max-turns`, `--max-budget-usd`,
`--setting-sources=project`, `--json-schema`; `Bash(git log:*)` is the CLI's trailing-`:*` prefix rule syntax; the
hook returns `hookSpecificOutput.permissionDecision = "deny"` with a reason.

**A shell that only reads.** Claude Code refuses many joined commands in `dontAsk` mode although each part may run
(`cd server && git diff`). For the roles with the read-only tool list the hook answers `allow` when
`runtime/read_only_shell.py` can read the whole command and prove it harmless: known programs (`git` log/diff/show/status/
blame/grep and a few more, `ls`, `grep`, `rg`, `find`, `cat`, `head`, `tail`, `wc`, `sed -n '<lines>p'`, `sort`, `uniq`,
`cut`, `diff` ...) with known options, joined with `cd`, `&&`, `||`, `;` and `|`, and every path inside the worktree.
Anything it does not know (variables, substitutions, redirects to a file, `xargs`, `awk`, `find -exec`) is left to Claude
Code, as before. The guard's own refusals come first. Tests and scripts stay refused, and the brief says so.

Reviewer web access (`allow_curl` on an agent node, reviewers only): the denied list drops `Bash(curl:*)` and
`WebFetch` (not `WebSearch`). The hook also refuses any `curl` that is not a GET or HEAD (no `-X` other than those, no
`-d`/`--data*`/`--json`/`-F`/`--form*`/`-T`/`--upload-file`/`-K`, no `-o`/`--output`/`-O`/`>` outside the step folder; an
unparseable command is refused), and the reviewer's rules say page content is data, not instructions.

**Roles** (agent frontmatter `role:`; default: `reviewer` when the node's done edge leads to a join, else `coder`):

| Role | Tools | Output |
|---|---|---|
| `planner` | Read, Grep, Glob, read-only Bash (see "A shell that only reads"), Write/Edit on its `plan.md` only | `plan.md` in its step folder (the only file it may write or edit, inside the worktree or out; it may also Read it, so a retry can overwrite it) + small structured fields |
| `coder` | Read, Edit, Write, Glob, Grep, Bash | summary markdown; runtime commits changes |
| `reviewer` | same as planner; with the node's `allow_curl` also `Bash(curl:*)` and `WebFetch` (GET only, see below) | `VerdictOutput` via structured output (one repair retry if missing) |
| `explorer` | same as planner | `ExplorerOutput` via structured output |

**Stub rule (issue #21).** A stub never counts as output. `roles.is_stub(text, min_len)` is true for text shorter
than `min_len` after trimming (plan 300, repair diagnosis 80; a reviewer summary only needs to be non-empty, since a
real verdict can be terse, e.g. "No UI changes.") or a whole text that is
`placeholder`, `todo`, `tbd`, `n/a`, `...`, `…`, `see above` or `same as before` (case-insensitive). The step is
retried once (the planner's retry note names its `plan.md`); if the output is still a stub the step fails with reason
`invalid_output`. When the planner's structured fields fail twice but `plan.md` holds a real plan, that plan is used
(risk medium, next code), not the agent's final message. A PR that still gets no plan says "No plan: the planner's output was invalid (step NN)." Every
structured role's system prompt tells it to resend the same complete content when its output is rejected, never a
placeholder.

Frontmatter may also set `tools: [...]` (replaces the role default), `max_turns`, `timeout_s`.

**Brief** (`runtime/brief.py`, the user prompt): issue title/body/latest 20 comments; `.mifal/context/repo.md` if
present; "Progress so far": the latest finished output of each earlier node (a check that *failed* counts, so the
fixing coder sees its details) (plan in full up to 12 KB, check results as
status + summary + details tail, a review as its summary and only the findings that "Requested changes" does not already
list; the Coder gets no nice-to-haves), each with the path of its full file;
feedback runs add the PR review body and review comments (`path:line — body`); reviewers get "The change": the
`git diff <base>..HEAD` of the worktree, code first, then tests, then docs, capped at 56 KB, with lockfiles, binaries and
whatever does not fit listed by path to read with `git diff <base> -- <path>`; a reviewer whose own files did not fit
gets them after its role as "Your part of the change" (up to 28 KB: the node's `paths`, else UI files for UI and UX, docs
for docs); finally "Your step": node name,
attempt `n of max`, why it runs ("Run tests failed: 3 tests failing"), and the role's output instructions.

**Reviewers share one prompt cache (issue #214).** Reviewers pay mostly for writing their prompt to the cache, so a
round is laid out to let the later ones read what the first wrote. (1) *Layout.* The reviewer system prompt is the
same for every reviewer (workdir rule, no-push rule, the reviewer rules, the structured-output rule, the memory
rules): the agent file's body is not in it. The brief is ordered: issue, repo context, brain section, "Progress so
far", "The change" (the diff), and only then what depends on the role: `## Your role` (the agent file's body), the
`allow_curl` rule, the node's `paths` note ("You review the files under: ..."), "Your previous review", feedback,
toggle, migration and "Your step". The part up to and including the diff is byte-identical for reviewers of one round
with the same tool set (a reviewer with `allow_curl` has other tools and its own group). Other roles keep their
layout. (2) *Staggered start.* When a batch starts two or more reviewer steps, `runtime/stagger.py` (`StaggerGate`)
lets the first one (graph order) start alone. The others start when its first model response arrives (its first
`text`, `thinking` or `tool_use` trace entry), after `stagger_timeout_s` (20 s), or at once when it ends or fails. The
added wait is never longer than the timeout. A reviewer skipped by `paths` or by a kept approval (the review loop,
above) leaves the gate before it starts anything, so a round with one reviewer that runs starts at once. (3) *Numbers.*
Each step's cache-read and cache-write tokens (`tokens.cache_read`, `tokens.cache_write`) show in the run page's step
detail and in the cost tooltip of the timeline, and the join's summary ends with the reviewers' total, for example
"Reviewers: 212k tokens read from cache, 61k written".

*Two blocks (#739).* In #734 each follower still wrote 54–56k tokens of cache against the leader's 58k, because the
brief went to Claude Code as one text block: the cache entry covered the whole block, whose end is the role part, so
a follower could only read the system prompt and the tools. Now `build_brief` records `Brief.shared_len` (where
`## Your role` begins) and `AgentRequest.prompt_shared` carries it; `agent_sdk._prompt_input` sends a streaming user
message with two text blocks, the shared part with `cache_control` and the role part after it (images, if any,
follow). `scripts/probe_cache_blocks.py` checked on a real call (Claude Code, `claude-sonnet-5-5`) that Claude
Code keeps a caller's marker on an input block, with one catch: **the marker must be `{"type": "ephemeral", "ttl":
"1h"}`**. Claude Code puts its own 1-hour breakpoints on the system prompt and tools, and the API answers 400
("a ttl='1h' cache_control block must not come after a ttl='5m' cache_control block") to the default 5-minute one.
Two sessions that share a 20k-token first block and differ in the role part (13 Dec 2026):

| | cache written | cache read |
|---|---|---|
| one block (before), 2nd session | 19,573 | 10,984 (system prompt and tools only) |
| two blocks (after), 2nd session | 8,378 | 22,550 (system prompt, tools and the shared block) |

What the follower still writes is the role part and what Claude Code appends after the user message (reminders, the
skill and tool lists; about 8k tokens on the machine of the probe). A retry note is appended at the end, so the first
block stays the same. A resumed session (`resume_session`) and the other roles send one block. The fake runner records
`(node name, prompt, prompt_shared)` in `prompts_seen`; `tests/test_review_stagger.py` checks that the reviewers of a
round send the same first block and different second ones.

*Smaller briefs (#739).* A reviewer's "Progress so far" gives each earlier step its summary and a link to its full
output (`Full output: <path>`), not the output itself. The plan is not repeated there: its entry is the planner's
`Risk: <level> — <note>` and the overlap lines (`May conflict with #n in <file>`); decisions, contracts and "Where to
look" carry the rest. The planner's "In flight" lists one line per ticket (`- #n title (PR|run): files`), only for
tickets whose files (a folder or file name) are named in the issue or whose title shares a long word with it
(`in_flight.overlapping`); "Current API and conventions" is left out unless the issue names a `server/` or `web/src/`
path (`brief.wants_api_inventory`). `tests/test_runner_brief.py` holds a budget for a #734-like reviewer brief
(under 40,000 characters and at least 25% under the same brief with full outputs) and the planner's shrink.

**Run page: "Where to look" (issue #249).** Between the stack strip and the timeline the run page shows the
`where_to_look` block of the run record (`web/src/features/runs/WhereToLook.tsx`): changed files the plan did not
name, shared files, deleted or renamed tests, then the Coder's deviations and open points (with a "Round N" chip once
there is more than one round). Each file is a button: it opens the Diff tab of the Coder step that touched the file,
with the file expanded and in view. On a phone the lists wrap (`break-all` paths, no sideways scroll) and the buttons
are tall enough to tap. It uses the semantic colour tokens, so both themes work. A run record without the field shows
no block; a run with nothing to say shows the one line "The change stays inside the plan.". The reviewers' brief carries the
same block as Markdown after the shared part (`BriefContext.where_to_look`).

The reviewer's runtime rules also say how to review: read the change and the code it plugs into (callers, and
what happens on an error or a partial result); treat the coder's summary and open questions as claims to check,
never as findings; for each `fix`, check what else it changes; and approve with no findings when the change
touches nothing in the reviewer's area. Run 183 in eifo is why: four reviewers each read only `git diff --stat`
and one file, and three of them proposed a fix that would have let a flaky page retire a section's offers.

**Reviews show their work (issue #25).** `VerdictOutput` has two more fields, required in `roles.VERDICT_SCHEMA`
(what the agent must return) but defaulted to `[]` when a stored `verdict.json` is parsed, so older runs still load:
`files_read` (repo paths opened beyond the diff) and `claims_checked` (one line per claim from the coder's summary
or plan that the reviewer verified, with how; empty when the coder made none). The run view lists both under the
verdict. mifal does not trust them: it measures **depth** from the step's `trace.jsonl` (`runtime/depth.py`). It
counts `Read`, `Grep` and `Glob` calls and `git show` / `git diff -- <path>` calls in `Bash`, and collects the paths
they touch. A path counts as *outside* when it is not one of the diff's files (`git diff --numstat`) and not a test
(under `tests/`, `test/`, `__tests__`, or named `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`). A review is
**shallow** when the diff has more than 50 changed lines (added + deleted) and nothing outside was opened. A shallow
review is retried once, in the same step and trace (the cost adds up), with this added to the brief: "Your review read
only <files>. Read the code the change plugs into (its callers and what consumes its output) and review again."
The docs reviewer (`agent-docs*`) is not asked again and never flagged: it only comments, and 85 second asks in a week
brought no finding that had to be fixed.
The retry is judged on its own trace lines. If it is still shallow its verdict is kept and the step gets
`shallow: true` (with `depth: {tool_calls, files_outside, files_in_diff, changed_lines, shallow}`); the run view shows
a "shallow review" badge and the PR's Reviews table says `approve · shallow review`. A retry that returns no valid
verdict keeps the first one. The retro digest has a "Review depth" section: per reviewer, tool calls, files read
outside the diff, shallow yes/no (or skipped).

**Skipping by path.** An agent node may set `paths` (git pathspec globs, see `docs/workflows.md`). Before any brief or
agent call, if the diff of the run (`git diff --numstat <base>..HEAD`) has no file matching one of them, the step ends
`skipped` with the summary "No changes under <paths>", costs nothing, takes the `done` edge, and the join counts it as
approved. The PR's Reviews table lists it as `skipped · No changes under web/**`.

`FakeAgentRunner` (`runtime/agent_fake.py`), enabled by env `MIFAL_FAKE_AGENT=<yaml path>` (or `MIFAL_FAKE=1` for the
built-in default script): scripted responses matched by `issue`, `node` (name or agent file), `role`, `attempt`, `prompt` (a regular
expression searched in the prompt, `^` at a line start: for jobs that differ only by their prompt);
each response: `text`, `structured`, `edits` (`[{path, content}|{path, append}]` applied in cwd), `delay_s`,
`cost_usd`, `turns`, `error`, `tool_calls` (fake trace entries). A planner response with `text` and no `structured` writes
that text as the step's `plan.md`, so a script can give the plan its own sections and `Stub:` lines. Default: planner → a short plan, coder → appends
a line to `MIFAL_FAKE.md`, reviewer → approve (`[fake:shallow]` in the issue: it only looks at the diff stat;
`[fake:shallow-once]`: until the retry note; `[fake:deep]`: it reads files outside the diff), explorer → a plausible ExplorerOutput.

## 7. Checks

`CheckRunner` executes `.mifal/checks/<path>` (absolute path of the main project) with `cwd` = worktree, in its own
process group, env `MIFAL_PROJECT`, `MIFAL_TICKET`, `MIFAL_RUN_DIR`, `MIFAL_STEP_DIR`, `MIFAL_WORKTREE`. stdout and
stderr go to the step's log files (redacted copies); the **last** JSON object on stdout must match `CheckResult`.
The result (+ `exit_code`, `duration_ms`) is written to `result.json` and the `check_runs` table.

**Baselines.** A failed check is compared with the same check on the base commit (see `repo-knowledge.md` §7).
The cheap kinds (`lint`, `typecheck`) are prefetched in the background when a run starts. The `test` and `build`
baselines are lazy: they run the first time such a check fails on that base, once per base commit, and runs that
fail on the same base share it. When the workflow has a `test` check after the Coder, the Coder's runtime rules say:
run only the tests for the code you changed, in the foreground, and wait for them; the Run tests step runs the full
suite after the Coder.

Check slots: at most `max_concurrent_checks` heavy test runs go at once on the machine, across repos and mifal processes.
They cover `test` and `build` checks (and pinned scripts without a kind), baseline runs of those, the merge stage's
Tests step and the tests after a restack or retarget. `lint` and `typecheck` checks (and their baselines) skip the slots,
so they never wait behind a test suite. A step that waits says "waiting for another check to finish"; its timeout starts
once it holds the slot, and a cancelled or stopped step frees the slot.

Every step that can start an app (agents, checks, merge stage tests) has its own block of 10 free ports and a temp folder, `MIFAL_PORT_BASE` and `MIFAL_TEST_TMP` (docs/port-blocks.md).

Every check, merge stage test and restack test also gets `PYTEST_XDIST_AUTO_NUM_WORKERS`, `VITEST_MAX_WORKERS` and `PLAYWRIGHT_WORKERS`, all
`max(2, performance cores // max_concurrent_checks)` (performance cores: `hw.perflevel0.physicalcpu` on Apple silicon, else the CPU count; `result.json` records `workers`) (agents keep `cpus // 3`; a value in the repo's env or mifal's own environment
wins, per variable), and the two variables below:

- `MIFAL_BASE_SHA`: the run's base commit (for a stacked run, the commit it is stacked on).
- `MIFAL_CHANGED_FILES`: path of a file (`<step dir>/changed-files.txt`) listing the files that differ between that base
  and the worktree, committed or not, new files included, one per line.

- `MIFAL_TEST_CMD`: for a `test` check under the repo setting "Local tests: near the change" the executor sets it to the
  repo's test command narrowed to the tests near the change (docs/repo-knowledge.md §3, "Local tests"). An explicit
  `MIFAL_TEST_CMD` in the repo's env wins. The shipped `run-tests.sh` honours it and otherwise runs everything.

- `MIFAL_SELECTED_TESTS`: for a `test` check, when the toggle `mifal-255-test-map-selection` is on and the test map picks
  the tests (docs/ci.md, "Test map"), the path of a file (`<step dir>/selected-tests.txt`) with one repo-relative test
  file per line. It is not set when everything should run. The Python tests only: web tests are not part of the
  selection. mifal also sets `MIFAL_TEST_CMD` to the repo's test command narrowed to these files (plus the JS tests
  near a web change), so a script that only honours `MIFAL_TEST_CMD` runs the selection too (before, the explorer's
  `mifal-test.sh` ignored the file and ran everything); the shipped `run-tests.sh` passes the files to the `pytest`
  command it detects itself. An explicit `MIFAL_TEST_CMD` or `MIFAL_SELECTED_TESTS` in the repo's env wins.

- `MIFAL_PROGRESS_FILE` (issue #303): for a `test` check, the path of `<step dir>/progress.json`, where a test runner can
  report live progress. mifal reads it every 2 seconds while the script runs (and once more when it ends). One JSON
  object, replaced atomically (write a temp file, then rename):
  `{"phase": "server tests", "total": 2314, "done": 812, "failed": 1, "current": "tests/test_x.py::test_y", "failures": ["tests/test_x.py::test_y"], "updated_at": "..."}`.
  `total` may be null (then the page shows "812 done"). mifal caps what it reads (`current` 200 characters, 20
  failures of 200 characters), redacts it like check output, and ignores a missing or broken file: progress never
  changes the check's result. `MIFAL_PROGRESS_ROOT` is the worktree root (the phase is the runner directory below it).
  - **pytest** reports by itself: mifal puts a small plugin (`runtime/progress_plugin/mifal_progress.py`, standard library
    only) on `PYTHONPATH` and appends `-p mifal_progress` to the repo's own `PYTEST_ADDOPTS` (kept). No check script and
    no repo file changes. The controller writes (with `-n auto` the workers do nothing), a test is counted once (a
    `--reruns` retry is not counted again; a test that fails and then passes is not "failed"), and every error in
    the plugin is swallowed.
  - **vitest and jest**: a command built by `targeted_tests.build_commands` (`MIFAL_TEST_CMD`, the merge stage's Tests
    step) that names `vitest` or `jest` gets mifal's reporter next to the default one
    (`--reporter=default --reporter=<mifal-vitest-reporter.mjs>`, jest: `--reporters`); not when the command already
    picks a reporter. #801: `npm test` / `npm run test` (also pnpm, yarn, bun) in a folder looks through that
    folder's `package.json` `scripts.test`: when its last command is vitest or jest (also behind `cross-env X=1`,
    `npx`, a `tsc && ` before it) the flags go after the `--` that carries the test files. Left alone: a script that
    already has `--reporter(s)`, a shell script, `turbo`, `nx`, a missing or broken `package.json`. The full-suite
    path of the seed `run-tests.sh` gets the same flags through `MIFAL_REPORTER_ARGS`. A Tests step with no counts
    shows "Tests · 3m 12s" on the board card (elapsed since the step got a check slot, updated with the card's
    clock). The board data carries no usual time, so the card shows elapsed time only; the "of ~5m" variant is
    what `StepProgress` renders when a usual time is passed (the run page does). A step waiting for a slot keeps
    its waiting line.
  - **Any other command**: no counts; the page keeps the time bar.
  The state is kept in memory (`runtime/progress.py`), never written to `run.json` or `events.jsonl`. It goes out as
  `progress` events on `GET /api/events` (at most one per step every 2 seconds, only when something changed and
  only while an event stream is open; the web keeps it in a store and refetches nothing). `GET /api/runs/{ticket}/{seq}`
  (`step_progress`, also `merge-tests` for the merge stage's Tests step) and the board card (`CardRun.progress`) carry
  the current value for a page that loads while the step runs. A step waiting for a check slot reports
  `state: "waiting"` with the number of checks of this mifal ahead of it; its time bar starts when the slot is taken.
  The page shows "812 / 2,314 · 1 failed", the phase, "4m of about 9m" (the usual time from `step_estimates`), the first
  three failed tests, and an amber "Stalled: no test finished for N min" (with the current test) when no test finished for 10 minutes, and a `stuck_step` problem for the board manager (a hint; nothing is
  killed). Baseline runs report as `ticket: "baseline"`, step = the first 12 characters of the commit.

A baseline run (the check on the base commit itself) sets neither changed-files variable nor `MIFAL_SELECTED_TESTS`, so a script that reads them runs everything there.
A test script can skip the web suite when no `web/` file changed:

```bash
run_web=1
if [ -n "${MIFAL_CHANGED_FILES:-}" ] && ! grep -q '^web/' "$MIFAL_CHANGED_FILES"; then run_web=0; fi
[ "$run_web" = 1 ] && (cd web && npm test)
```

## 8. PR feedback runs

A new `CHANGES_REQUESTED` review on an open mifal PR (author ≠ `viewer_login`) queues a `feedback` run for its
issue (respects Pause and concurrency). It reuses the worktree (recreated from the remote branch if missing),
starts at `feedback_target`, follows the normal graph, and at End pushes to the same branch and replies on the PR.
The board shows a "PR feedback" badge on the card while queued/running.

### Stacked runs

A sub-ticket of an umbrella can start on its blocker's branch once the blocker passed review (docs/workflows.md, "Stacked umbrellas"). The run record has `stack_on`, `stack_base_sha`, `stack_pr` and `stack_hold`; run events `stack.restacked`, `stack.retargeted`, `stack.paused` and `stack.resumed`; the API `POST /issues/{n}/stack/retry-blocker | unstack | cancel-stack`; and `RuntimeStatus.waiting_for_slot` (umbrella number to the count of runs waiting only for a slot). A paused run has status `waiting` with no `waiting_step`.

### Rerun reviews

A `review` run redoes only a run's reviews, without re-planning or re-coding. Use it when the review prompts or
reviewer agents got better, or when someone pushed fixes to the PR branch by hand.

- **Start:** `POST /api/issues/{n}/rerun-reviews` (UI: **Rerun reviews** in the run header and the board card's
  ⋯ menu, with a confirm showing the estimated cost: the previous reviewers' costs, summed). It returns the new
  `RunSummary` (kind `review`, its own `seq`), or `409` with a reason: no PR (or the PR is not open), a run is queued,
  running or interrupted (or a rerun is already going), the latest run is failed or cancelled, or the workflow has no
  reviewer nodes (role `reviewer`). A run `waiting` at a User review is allowed. The run uses the issue's
  workflow at its **current** active version, so new reviewers and prompts apply; the agent files are read live.
- **Worktree:** the issue's existing worktree and branch. The run fetches the base and the branch, then
  fast-forwards the local branch to `origin/<branch>` (`git merge --ff-only`), so commits pushed by hand are in.
  It never resets, and a diverged branch or a dirty worktree fails the run (`git_error`). It never pushes, and
  skips the setup phase.
- **Steps:** only the workflow's reviewer nodes (in parallel, as in a normal run) and their join, each against
  `git diff <base>..HEAD` where `<base>` is the merge base with `origin/<base_branch>`. Steps are recorded like any
  run's. The join's verdict ends the run: a blocking verdict does not start a coder, the user decides.
- **Result:** one new PR comment, "Reviews (rerun)": a table (reviewer, verdict, blocking) and the findings,
  blocking first. The PR body is not rewritten and **labels do not change**. A failed comment is a run failure
  (`github_error`) with the steps kept.
- **State:** a `review` run never counts as the issue's latest run. The board card, the issue's status and retry
  eligibility stay those of the run it reran (`RunIndex.latest_for_issue` skips `review` runs; the board ignores
  them). A running rerun can be cancelled, which also leaves labels alone.

## 9. Explorer

Explore runs (ticket `explore`) are a fixed two-step pipeline, not a factory: **01 Explore** (agent
`agent-explorer.md`, role `explorer`, cwd = project root, read-only) → **02 Materialize** (deterministic,
`explorer.materialize`). Output (`ExplorerOutput`): repo summary markdown, stack, detected commands (test, lint,
typecheck, build: command + confidence), conventions, per-role notes, suggested reviewers. Materialize writes
`.mifal/context/repo.md`, check scripts `checks/<slug>-test.sh` etc. (JSON-emitting wrappers around the detected
commands, only for commands found), tailored agent copies `agents/agent-<role>-<slug>.md` (base agent + "##
Repository notes"), and a new factory `<slug>` (copy of the default template wired to the new checks and agents,
reviewers limited to the suggested ones) saved **as a draft only** (`factory.yaml` = template, `.draft.yaml` =
tailored) — never activated. `<slug>` = repo name slug (suffix `-2`, `-3` if taken). The run's `explore` field
lists the factory name and every file written. UI: first open with no active factory shows a setup screen
("Explore this repo" recommended / "Use the default template"); also "New factory → Explore repo".

## 10. HTTP API (additions)

| Method & path | Body | Returns |
|---|---|---|
| `GET /api/board` | | `Board` |
| `POST /api/sync` | | `RuntimeStatus` (after the sync finishes) |
| `GET /api/issues/{n}` | | `IssueDetail` (live from GitHub, cached fallback) |
| `POST /api/issues/{n}/move` | `MoveIssueRequest` | `Board` — `to: "ready"` adds the trigger label (and orders before `before`), `"backlog"` removes it and cancels any active run; `409` with a how-to-fix message when no GitHub repository is configured; `expect {column, run_seq}` refuses a stale board; 409 codes `run_active`, `not_in_ready`, `not_failed`, `stale` (docs/workflows.md "Moving cards") |
| `POST /api/issues/{n}/cancel` | | `RunSummary` |
| `POST /api/issues/{n}/retry` | `RetryRequest` | `RunSummary` of the new queued run |
| `POST /api/issues/{n}/rerun-reviews` | | `RunSummary` of the new `review` run; `409` with the reason (see "Rerun reviews") |
| `GET /api/runs?ticket=` | | `RunSummary[]` newest first |
| `POST /api/runs/{ticket}/{seq}/approve-deploy` | | always 410 `replaced`: use `POST /api/repos/{repo}/deploy/merged`; see [prod.md](prod.md) |
| `POST /api/runs/{ticket}/{seq}/cancel` | | `RunSummary` (cancels a verify run); see [prod.md](prod.md) |
| `GET /api/runs/{ticket}/{seq}` | | `RunDetail` (while a test check runs, `step_estimates` maps its node id to the median duration of earlier passes; the run view draws a progress bar from it) |
| `GET /api/runs/{ticket}/{seq}/events` | | `RunEvent[]` |
| `GET /api/runs/{ticket}/{seq}/steps/{step_id}` | | `StepDetail` |
| `GET /api/runs/{ticket}/{seq}/steps/{step_id}/trace?offset=&limit=` | | `TracePage` (limit ≤ 1000) |
| `GET /api/runs/{ticket}/{seq}/steps/{step_id}/files/{name}` | | `text/plain` (diff.patch, stdout.log, stderr.log, prompt.md, blobs/<n>.txt), ≤ 2 MB |
| `GET /api/runtime` | | `RuntimeStatus` |
| `POST /api/runtime/pause` · `/resume` | | `RuntimeStatus` |
| `PUT /api/runtime/active-factory` | `ActiveFactoryRequest` | `RuntimeStatus`; `422` with `ActivationError` if invalid |
| `GET /api/settings` · `PUT /api/settings` | `RuntimeSettings` | `RuntimeSettings` (persisted in `config.yaml` under `runtime:`; GET returns the saved values, never the `MIFAL_POLL_INTERVAL_S` override, which `RuntimeStatus.poll_interval_override_s` reports instead). `base_branch` and `default_model` are validated (no leading `-`) |
| `GET /api/doctor` | | `DoctorReport` (git, repo/remote, gh installed, gh auth, Claude Agent SDK importable, Claude auth, active factory valid, disk: size of `.mifal/runtime` and idle worktrees) |
| `POST /api/explore` | | `RunSummary` |
| `GET /api/events` | | `text/event-stream` of `ServerEvent` (`event: message`, `data: <json>`); heartbeat comment every 15 s |

**Local-only guard** (`app.py` middleware): when `mifal serve` binds a specific host, requests whose `Host` is not
localhost / that host / `MIFAL_ALLOWED_HOSTS` get `400` (DNS rebinding); state-changing requests carrying a foreign
`Origin` (not the server itself and not the Vite dev origins) get `403` (cross-site POSTs need no CORS preflight).
Binding `0.0.0.0` (LAN / phone use) keeps only the Origin check.

`ticket` path params match `^(explore|[0-9]{1,9})$`; `step_id` matches `^[0-9]{2,3}-[a-z0-9-]{1,48}$`. File
names are whitelisted. Errors keep the phase-1 shape `{"detail": "…"}`.

**ServerEvent** types: `board` (anything on the board changed), `run` (`ticket`, `seq`), `step` (`ticket`, `seq`,
`step`), `trace` (`ticket`, `seq`, `step`, `offset` = new line count), `runtime` (status changed). The web client
invalidates the matching TanStack queries; trace views fetch new lines from their current offset.

A sync pass publishes `board` and `runtime` only when it changed something: it hashes what it wrote (issue rows, PR
states, the queue counts, the sync and workflow errors, paused-until; not the timestamps) and compares with the last
pass. An unchanged pass publishes nothing, except a light `runtime` event (`light: true`) when a minute has passed
since the last `runtime` event, so "last synced" stays fresh. The web handles a light `runtime` by refetching the
runtime status only, never the repos, boards or workflows. The first pass after a start always counts as a change.

## 11. Board

Computed on the server (`mifal/board.py`) from the active factory:

- Columns: `backlog`, `ready`, then one column per agent/check node in **flow order** (longest path from Start,
  ignoring back edges), with **parallel groups** (nodes started by the same fan-out that all lead to the same join)
  merged into one `group` column titled `<join name> · <n>` (e.g. "All reviews · 6"); then `done`, `failed`.
  The board's live updates are coalesced client-side (~120 ms) and scoped: a `run` event refetches the run record and
  its activity, a `step` event that step and its files; the command palette loads the board only while it is open.
  Start, Join and End are not columns. With no active factory only backlog/ready/done/failed exist.
- Card placement: queued run or trigger label → `ready`; running → the column of its active node(s) (first in flow
  order); succeeded latest run → `done`; failed/cancelled latest run → `failed`; otherwise open issue → `backlog`.
  Closed issues appear only if they have runs (done/failed).
- Card `run` summary: status, current node names, elapsed, cost, `attempt_label` ("try 2/3" when on a retry
  edge), `branches` (for group columns: every node with ✓/●/✕/pending + verdict), error reason, PR link.

**UI** (`/`): horizontal columns (desktop) with sticky headers and counts; Backlog has search + label/assignee
filters; drag & drop (`@dnd-kit`): Backlog → Ready, reorder within Ready, Failed → Ready (= retry from scratch). Ready →
Backlog keeps the board (cancels a queued run); Back to Triage (no board) is a separate card-menu action, see docs/workflows.md
"Moving cards". Every other drag action also exists in the card's menu (and keyboard). Mobile: a scrollable row of column chips with counts + one column at a time (swipe). Live via SSE.
Header: Board · Dashboard · Knowledge · Follow-ups and a More menu (mobile: bottom tab bar with a More sheet; see docs/navigation.md) and a runtime pill (● Running · 2 active /
❚❚ Paused / ◐ External / ⚠ Setup needed) whose popover shows the active factory, repo, last sync, Sync now,
Pause/Resume.

## 12. Run view

Card labels hide the status labels the column already shows (`mifal:ready`, `mifal:in-progress`, `mifal:done`,
`mifal:failed`); the issue preview shows all labels.

Card click opens a right-side sheet (`?run=<ticket>/<seq>` in the board URL; full-screen on mobile) with an
"Open full page" link to `/runs/<ticket>/<seq>`. Same component in both:

- **Header**: `#42 Title`, status badge (with the merge state once the board merges: "Succeeded · merging",
  "Succeeded · needs your review", "Succeeded · merge failed", "Merged"; see `docs/merge-stage.md`), current step, the
  **run story** (below; resumed/feedback/review-rerun runs keep a lead-in line), live elapsed, cost, tokens, PR/issue links (a succeeded run's
  PR is the primary "Open PR" button), run picker (run 1 ▾), actions (Cancel / Retry from scratch / Resume from
  failed step, Retry merge on a failed merge).
- **Run story**: three or four sentences built by code from the run record (`runtime/run_story.py`, served as
  `RunDetail.story`, no agent): what was planned (risk, the toggle), what changed (files, lines, commit), the review
  (rounds, which reviewers asked for changes and for how many findings, what stayed open) and how it ended (PR and merge
  state, or the failing or waiting step and the reason). Each sentence links to its step, the merge sentence to the Merge
  section. An old record with no risk, diff or merge data gives fewer sentences. The first paragraph of the status
  comment on the issue is the same story (without the diff line count and the merge state, which the comment's
  record does not carry).
- **Flow strip**: the factory's columns as chips (Start → … → Done, then Merge and Prod verify) coloured by state (done ✓,
  running ●, failed ✕, pending). A parallel group is one node ("5 reviewers · 2 asked for changes", the worst state of
  its steps) that opens to the list of its steps, so the strip stays about one row high. Click → scrolls to that node's
  latest step. **Merge** appears after Done when the board merges (states: waiting, running, done, failed, needs your
  review, not needed for a run with no PR) and **Prod verify** when the workflow has one; a click on Merge scrolls to
  the Merge section, on Prod verify opens the verify run. Boards with merging off, and old records, show neither.
- **Timeline**: one row per step: status icon, `NN Name`, attempt badge, duration, a bar positioned on the run's
  time axis (parallel steps overlap visibly), cost, one-line summary (e.g. "fail → Coder (1/3)", "approve · 2 should-fix").
  A running test check also shows a progress bar (elapsed time vs the median of earlier passes, capped at 95%,
  "longer than usual" past the estimate; "Progress unknown" when there is no history).
  Expanding a row shows tabs: **Output** (markdown), **Trace** (live timeline: text, thinking, tool calls with
  per-tool icons, collapsible inputs/outputs, errors highlighted, filters All/Tools/Messages/Errors, "load full
  output" for truncated blobs), **Diff** (file list + unified diff), **Verdict** (findings grouped by severity),
  **Result** / **Log** (checks: status, summary, details tree, stdout/stderr), **Prompt** (the brief).
- **Activity** tab at run level: `events.jsonl` as a feed, newest first. "Highlights" (default) hides step start/finish
  and status-comment edits (the timeline already shows them); "All" shows every event.

## 13. Settings (`/settings`)

Sections: Repository (detected repo, base branch override), Runtime (poll interval, with a note when
`MIFAL_POLL_INTERVAL_S` overrides it; max concurrent, default model),
Limits (the five limits), Health (DoctorReport rows: ✓/⚠/✕, detail, copyable fix command, Re-check). Save button
with dirty state; validation inline.

## 14. Tests

- **pytest**: FakeGitHub + FakeAgentRunner + a real temporary git repo with a bare `origin` remote drive full runs:
  happy path to PR, test-fail retry loop, retries exhausted, join fail → coder → pass, cancel, crash recovery
  (kill mid-step, restart engine, resume), limits, feedback run, explorer materialize, redaction, board columns.
- **Playwright**: the e2e server runs with `MIFAL_FAKE=1`, `MIFAL_FAKE_GITHUB=<state.json>` seeded with issues and a
  git repo + bare origin created in global setup. Specs: board (columns, drag to Ready → run progresses to Done,
  mobile tabs), run view (timeline, trace, diff, verdict), settings/doctor, onboarding (explore → draft factory).
  States the shared server cannot safely reach (no active factory, paused, sync error, a 409 move) are arranged with
  `page.route` mocks in `e2e/onboarding.spec.ts`; step rows are matched by `data-step`, not by text.
- **Live smoke**: `scripts/smoke-live.sh` runs one real issue end-to-end against the private repo
  `barakbl/mifal-playground` (created by `scripts/make-playground.sh`). Manual only.

## 15. Fakes (env)

| Env | Effect |
|---|---|
| `MIFAL_FAKE=1` | fake GitHub (state in `.mifal/runtime/fake-github.json` unless `MIFAL_FAKE_GITHUB` set) + default fake agent script |
| `MIFAL_FAKE_GITHUB=<path>` | FakeGitHub persisted at that JSON file (`FakeGitHubState`; PR conversation comments, e.g. feedback replies, are in `pr_comments`) |
| `MIFAL_FAKE_AGENT=<path>` | FakeAgentRunner with that YAML script |
| `MIFAL_POLL_INTERVAL_S` | overrides `poll_interval_s` and `idle_poll_interval_s` for the engine only (tests use 1); reported as `RuntimeStatus.poll_interval_override_s` |
| `MIFAL_STACK_WAIT_S` | overrides the 15 minutes a blocker must have waited before a sub-ticket stacks on it (`stack.STACK_WAIT_S`); the e2e server sets 0 |

## 16. Build ownership (swarm)

| Agent | Owns |
|---|---|
| S1 adapters | `mifal/github/` (gh CLI client, FakeGitHub), `mifal/vcs/` (git CLI) |
| S2 engine | `mifal/runtime/{engine,executor,scheduler,runindex,labels,status_comment,deliver,recovery,requests,build}.py` |
| S3 agents/checks | `mifal/runtime/{agent_sdk,agent_fake,checks_runner,trace,redact,brief,roles}.py`, `mifal/agents.py` frontmatter |
| S4 API | `mifal/app.py`, `mifal/api/`, `mifal/board.py`, `mifal/graph.py`, `mifal/settings.py`, `mifal/doctor.py`, `mifal/cli.py` |
| S5 explorer/seeds | `mifal/explorer.py`, `seeds/`, `initialize.py`, `scripts/` |
| W1 shell/board | `web/src/App.tsx`, header/nav, `features/board/`, `lib/api/events.ts`, e2e infra + board specs |
| W2 run view | `web/src/features/runs/` + runs specs |
| W3 settings/factories | `features/settings/`, factories active state, explore entry, editor `feedback_target` + settings specs |

## Billing: credits vs subscription

The SDK's `init` message carries `apiKeySource`. `"none"` (no API key, i.e. a claude.ai login) is recorded as `billing: "subscription"` on the run; any other value (`ANTHROPIC_API_KEY`, `apiKeyHelper`, ...) is `"api"`. Bedrock/Vertex also report `"none"` and are shown as a subscription. A run that mixes both counts as a subscription. In subscription mode `cost_usd` stays the SDK's API-equivalent estimate; the run header shows a "Subscription" badge and the token usage, plus an info icon whose tooltip gives that price. On credits the header is unchanged. Fake mode: set `billing: subscription` in a response rule of the fake script.

## Follow-ups (reviewer "nice to fix" items)

Every `nice_to_have` finding a reviewer step emits is saved by the executor, right after the verdict is parsed, as a row of the repo's `follow_ups` table (`db.FollowUp`): `summary`, `detail` (the suggested fix as text; rows saved before the rank fields also hold `Where: file:line` in it), `reviewer`, `run_ticket` + `run_seq` (the link to the run, shown as `/r/<repo>/runs/<ticket>/<seq>`), `created_at`, and `status` = `pending` (default) | `closed` | `ticket`. A run saves each (reviewer, summary) pair once, so review-loop passes and retried steps do not duplicate it. Saved text goes through the run redactor and is capped at 2000 characters; `<!--` is escaped in the ticket body so reviewer text cannot pose as a `<!-- mifal:` marker. A DB error is logged, never failing the review.

### Rank fields

A `nice_to_have` `Finding` also carries `impact` (`high` | `medium` | `low`: what goes wrong or gets better for users or maintainers), `effort` (`S` | `M` | `L`: the rough size of the change) and `category` (one short lowercase word such as tests, performance, naming, a11y; capped at 24 characters). All three are optional, so old verdicts still load. The reviewer contract (`runtime/brief.py` `RANK_RULE`) and the reviewer seed prompts say how to judge each one, with examples. Seed prompts are write-if-absent, so a repo that already has its agent files gets the rule from the contract only.

`_save_follow_ups` copies them into the columns `impact`, `effort`, `category`, and also stores `file` and `line` (their own columns now; `detail` keeps only the fix), `pr_number`, `workflow_id` (the source run's workflow), `ranked_by` (`reviewer` when the finding had an `impact`) and `group_ticket` (the issue number rows linked to one ticket share; see below). The columns are nullable and are added to an existing DB by `ensure_columns`.

### Backfill

`runtime/follow_up_backfill.py` ranks the pending rows that have no `impact`, once per repo, in the background. The runtime owner starts it with the loops. It sends one-shot agent calls with no tools (role `orchestrator`, ticket `follow-up-backfill`) in batches of 20; the prompt holds each row's id, summary, detail and reviewer. Valid answers are written with `ranked_by = backfill`; unknown ids and invalid values are skipped. A batch is written before the next one starts, so a stopped job resumes with the rows still unranked. When none are left the repo `settings` row `follow_up_backfill` gets `done: true` and the job never runs again. A failed batch is logged and stops the job without the flag; the next start retries. Every batch appends `{at, cost_usd, batch, tokens}` to the same setting, logs its cost, and the dashboard adds it to the spend (`cost_usd` and tokens; a workflow filter drops it, as for skill turns). The fake agent ranks by id.

### API

`GET /api/repos/{repo}/follow-ups` lists the pending items. Optional filters: `impact`, `reviewer`, `category`. `sort` is `newest` (default) or `rank`: impact high to low, then effort S to L, then newest; unranked rows last. `POST .../follow-ups/{id}/close` sets `closed`.

`POST .../follow-ups/{id}/ticket` takes an optional body `{workflow, start}` (`start` defaults to false). The workflow is the request's, else the row's `workflow_id` while that workflow is active, else the repo's default workflow, else none. The issue is created through `create_ticket` with that workflow: it gets the board's `filter_labels` and shows in that board's **Backlog**, or in **Ready** (with the claim label) when `start` is true. The answer is the created issue; its `workflow` is the board. The body has the description, `Where:` (the file and line), creation time, reviewer, a link to the source run (`/r/<repo>/runs/<ticket>/<seq>` and the `.mifal/runtime/<ticket>/runs/<seq>` path) and the PR (a link when the repo's URL is known, else `PR #n`). It sets `ticket` (+ `ticket_number`, `ticket_url`, `group_ticket`); if the issue cannot be created (404 unknown workflow, 409 no GitHub, 502 GitHub refused, 503 runtime off), the item stays pending. When the issue was created but could not be started (`start=true`), the item stays at `ticket` with its `ticket_number` and the error says `Created issue #N, but ...`, so a retry cannot open a duplicate. Any other failure after the issue was created leaves the item at `ticket` without `ticket_number`, for the same reason. A non-pending item, or a second concurrent ticket request, answers 409.

`POST .../follow-ups/link` takes `{ids, issue_number, issue_url}` and links all the items to one existing issue (`ticket`, `ticket_number`, `ticket_url`, `group_ticket`). It is all or nothing: 404 for an unknown id, 409 when any item is not pending. The answer is the linked items (`FollowUpView[]`) in the order of `ids`; duplicate ids are ignored. `issue_url` is optional, at most 500 characters and must start with `http://` or `https://`.

A row with status `ticket` closes by itself: each sync pass reads the issues of such rows that are not in the open list and sets `closed` when GitHub says the issue is closed.

Each item in the list also carries `ticket_title` (the title of the source issue `run_ticket`, from the issue cache), `pr_url` (the PR page, when the repo's URL is known from that issue) and `file_url` (`file:line` on GitHub at the PR's head commit). `file_url` is only filled when the list is asked with `links=1` (the grouped page does; the flat list does not, so it makes no host calls). The head sha is read from the host once per distinct PR per list call (at most 30 PRs, in parallel) and cached for five minutes; when the host cannot answer, `file_url` is `null` and the page links the PR instead. All three are `null` when unknown; none is stored.

Bulk endpoints (all declared before the `{id}` routes):

- `POST .../follow-ups/close` takes `{ids}` (1 to 200) and closes them all or none: 404 for an unknown id, 409 when any is not pending.
- `POST .../follow-ups/ticket` takes `{ids, title, body, workflow?}` and opens **one** issue on the workflow's Backlog (same rules for the workflow as the single route, using the first item's own workflow while it is active). All items are claimed first with one conditional update, so a double click opens one issue; they all become `ticket` with the same `ticket_number`, `ticket_url` and `group_ticket`. A failure before the issue exists puts every item back to pending, as in the single route. `<!--` in the body is escaped.
- `POST .../follow-ups/check-fixed` takes `{ids}` and answers `[{id, reason}]` for the pending items that look fixed on the default branch. The check is mechanical and reads git only (no fetch): it uses the repo's base branch (else `origin/<base>`), runs `git show <ref>:<file>` and flags an item when the cited file no longer exists there, or the cited `line` is past the file's last line. An item whose source ticket is not closed in the issue cache (its PR may not be merged yet, so main lacks its files), an item without a `file`, a path that tries to leave the repo, or a branch that cannot be read is never flagged. It changes nothing; the page asks for confirmation and then calls bulk close.

### The page

The web page is "Follow-ups" (`/r/:repo/follow-ups`). The redesign is behind the feature toggle `mifal-156-followups-grouped` (one of mifal's own toggles, on the Toggles page under "mifal (this server)", default Off; see `docs/toggles.md`). Off, or when the toggles cannot be read, the page is the flat list of one card per item with Create ticket and Close.

With the toggle on:

- **By ticket (default).** One collapsible group per source ticket: `#number title`, the PR link, the item count and the highest impact inside. Inside, items are grouped by run (`run N`, newest run first) and sorted by rank. Groups are ordered by their best item. A group with more than 3 items shows the first 3 and a "Show N more" button; groups are drawn 15 at a time.
- **Ranked.** One flat list sorted by rank across tickets; each card names its ticket. Cards are drawn 50 at a time. The choice of view is saved in the browser (`localStorage`) and also written to the URL (`view`).
- **Card.** Summary, impact badge (colour by level and the text), effort, category, reviewer, `file:line` (opens the file at the PR's head on GitHub), the suggested fix clamped to 3 lines with Show more, the run link and a "ranked later" hint for items ranked by the backfill. **Create ticket** opens a dialog with the board picker (default: the item's own workflow while it is active, else the first active workflow) and creates in that board's Backlog. **Close** closes it without a ticket.
- **Filters.** Impact (high, medium, low, unranked), reviewer and category are multi-select, each option with a count among the items that pass the other filters. They sit in a bar above the list, and in a sheet on mobile. They are in the URL: `?impact=high&impact=low&reviewer=Code%20review&category=tests&view=ranked`.
- **Bulk actions.** A checkbox per item and per group (select all of a group). A sticky bar shows the selected count and **One ticket** (a dialog drafts the title from the top-ranked summary and the body from the selected items; both editable, with the board picker; creates one Backlog issue and links every item), **Close selected** and **Close already-fixed**. "Find already-fixed" in the toolbar runs the same check on the selected items, or on the visible ones when none is selected, and lists what it found for confirmation.
- **Locking.** An action locks only the items it touches (their buttons and checkboxes are disabled) until it finishes and the list is refreshed; everything else stays usable, and a second action can run meanwhile.
- **Performance.** Collapsed groups draw no cards, the lists are drawn in chunks, and cards use `content-visibility: auto` with a reserved size, so 300 or more items stay smooth with no layout shift.

### Triage (no duplicates, closed by the code, one cleanup ticket a week)

The list is kept short by `server/src/mifal/followup_triage.py`. Its state (last pass, last base head, the last cleanup ticket, and a 7-day event list) is the repo `settings` row `follow_up_triage`. It is not behind a toggle.

- **No duplicates.** A new finding with the same `file` (both without a file counts as the same) and the same normalised summary (lowercase, punctuation dropped, whitespace collapsed) as a *pending* row is not stored. The existing row gets `seen` + 1 and the run in `seen_runs` (JSON list of `ticket/seq`). Different findings in one file stay apart. A one-time background job at start (`Runtime._follow_up_duplicates`, flagged `duplicates_done` in the state row) merges the duplicates that already exist: the oldest row stays and carries the summed `seen` and the runs; the others are deleted. Running it again finds nothing.
- **Closed by the code.** About once a minute the merge loop checks whether the base branch head moved since the last pass, or the last pass is a day old; if so it runs the close pass (read-only git, no fetch, on the base branch or `origin/<base>`). Only pending rows with a `file` whose source ticket is closed are judged. The file no longer on the base branch: closed, reason `file removed`. A row with a `line` and a `pr_number`: the PR's merge commit is the earliest commit on the base whose message names `#<pr>`; `git blame` of the 5 lines each way around `line`; when one of those lines was last written by a commit that descends from the merge commit (not the merge commit itself), the row is closed with the reason `code changed since`. A change elsewhere in the file leaves the row; so does any case git cannot answer (no PR, no merge commit, a line past the end). A closed row has `closed_by="triage"`, `closed_reason` and `closed_at`. After a start the pass waits until the first syncs are done (`FirstSyncGate`; a failed sync also ends the wait), and it stops with the runtime: the stop signal is checked between rows and before each git call, and a stopped pass writes nothing (no closed rows, no `last_head`, no `last_pass_at`, no weekly ticket), so the next start does the whole pass again (#1365).
- **Reopen.** `POST .../follow-ups/{id}/reopen` (only for rows triage closed) puts the row back to pending and remembers the base head in `triage_sha`. The pass skips the row at that head and afterwards only closes it for a change newer than that head. `GET .../follow-ups?status=triaged` lists the closed rows; the page's **Closed by triage** filter shows them with the reason and a Reopen button (`?triaged=1`).
- **One cleanup ticket a week.** On the configured weekday (Repo Settings, "Follow-ups": a switch, on by default, and the weekday, Monday by default) one issue is opened from pending rows of effort S that are not in a ticket: the file with 3 or more of them (most rows, then most impact), else the category with the most rows; highest impact first, at most 12. The issue goes to the default workflow's Backlog and is not started; its body is a checklist of `file:line — summary (suggested fix: …)`. The rows become `ticket` and share `group_ticket`, as "Create ticket" does (they are claimed first and go back to pending when GitHub refuses). Nothing is opened twice in one ISO week, while the last cleanup issue is still open, or when GitHub cannot say whether it is open. The switch off opens none.
- **The page.** A strip above the list: `GET .../follow-ups/triage-summary` gives the last 7 days (`duplicates_merged`, `closed_removed`, `closed_changed`, `cleanup_tickets`) and `high_pending`. It reads "12 duplicates merged · 31 closed: code changed · 1 cleanup ticket" (hidden when triage did nothing), plus a red "N high-impact pending" badge. A card shows `seen ×N` when the same finding was reported by several runs. The strip wraps on a phone and the filter button is 44 px high there.

New `follow_ups` columns (added with `ensure_columns`, nothing dropped): `seen`, `seen_runs`, `closed_reason`, `closed_by`, `closed_at`, `triage_sha`.

### The chat and "Top 5 worth doing"

Behind the feature toggle `mifal-157-followups-chat` (one of mifal's own toggles, on the Toggles page, default Off; the pages above are unchanged either way). On, the page has a chat: a docked panel on the right at `md` and up, and below that an **Ask** button that opens a bottom sheet. It has the skill bar and banner like the other chats (skills need the `mifal-139-skill-buttons` toggle; see `docs/skills.md`), and free questions work too ("what are the security ones about?"). The conversation lives in the browser only.

`POST .../follow-ups/chat` takes `{messages, skill?}` (the same shape as the workflow chat) and answers `{reply, picks, already_fixed, questions}`. It is stateless: each turn the brief holds the repo's open follow-ups (`pending` only), highest rank first (the order of `sort=rank`), at most 60, with id, summary, impact/effort/category, `file:line`, reviewer, source ticket and run, and a note when the list was capped. One agent call, read-only repo tools plus the brain search, no write tools. 404 while the toggle is off; 409 `skill_refused` when the skill is not active for the `followups` chat or not approved; 502 when the agent fails. The run is recorded in `skill_usage` with chat type `followups`; a turn that hits the skill's per-turn budget is a normal reply.

The built-in skill **Top 5 worth doing** is on for the `followups` chat type only. It returns up to five `picks` (title, why, impact, effort, files, `source_ids`, and a drafted ticket) and `already_fixed` (`id`, reason). The server drops source ids that were not in the brief and picks left with none, uses each follow-up in at most one pick, and writes each pick's `draft` (`title`, `body`: summary, why, acceptance criteria, files and links to the source follow-ups and runs; `<!--` is escaped).

Each pick is a card with **Create ticket in Ready** and **Preview**. Create runs on the board chosen in the panel's board picker (default: the workflow most of the picks' source follow-ups came from, else the first active board): `POST /issues` with the drafted text, `workflow` and `start=true`, then `POST .../follow-ups/link` with every source id. The card keeps the new issue number, so when the link fails it offers **Retry linking** and cannot open a second issue. A pick whose sources were closed or ticketed meanwhile is disabled. The "looks already fixed" list has **Close these N** (the bulk close).

## Low disk (#359)

A full disk used to show up as unrelated errors (worktree creation, `run.json`, a sync that could not open its database). `mifal/disk.py` now owns it.

- **Guard.** Setting `min_free_disk_gb` (global settings, default 10). Below it nothing starts on the repo's volume: the scheduler starts no run, `queue_merge_stage` returns false, a check waits (polling every 30 s) and the merge stage waits before its tests, each with the reason "Waiting for disk space: X GB free, needs 10 GB". The board carries `disk` (`free_gb`, `need_gb`, `reason`) only while space is low and shows a warning banner. Below 3 GB a sync that writes does not run either (`sync_error` says so).
- **Free space** is in `RuntimeStatus` (`disk_free_gb`, `disk_min_gb`) and in `GET /api/health` (`disk_free_gb`, the mifal home volume). One warning is logged when it drops below twice the limit, and again only after it was back above.
- **Bounded pytest temp.** Every test start of mifal (checks, baselines, merge stage tests, restack tests) gets `--basetemp` and `TMPDIR` inside its own run folder (`pytest-tmp/`), removed when the step ends, pass or fail. `tmp_path_retention_policy = "failed"` and `tmp_path_retention_count = 1` in `server/pyproject.toml` cover runs by hand. At start and once an hour the engine deletes `pytest-of-$USER/pytest-*` and `garbage-*` folders older than 2 hours (never `pytest-current`).
- **ENOSPC.** A run that fails with `Errno 28` / "No space left on device" gets error reason `disk_full` and its failed step the category `environment`. A minute tick resumes it (or restarts it when it never started) once free space is back above the limit. When the run before it also failed with `disk_full`, it is not retried again.
- Local CI (#333) is not part of this change; wrap its pytest start in `disk.bounded_pytest_temp` when it lands.
