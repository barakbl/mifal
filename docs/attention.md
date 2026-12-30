# The attention list

One list, on the server, of everything that waits for the owner, across all repos. The inbox page, the nav count, the tab
title, browser notifications and Telegram read it (Telegram pushes new items: [chat.md](chat.md#notifications)); the dashboard's "Needs you" is built from it. Code:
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
| `environment` | the flaky-test guard tripped (a mass of flakes, or more than 3 fix tickets in an hour; `docs/flaky-tests.md`); one item, updated on a second trip within an hour, shown for 6 h | the notice's first trip | `check_machine` | the repo's Settings |
| `merge_failed` | the PR's merge state is `merge_failed` or `sha_mismatch` (a state of an earlier run is ignored; a failed stage with category `review`, a PR replaced by a run, is `needs_review`); the summary is the stage's one-line summary | the stage's `finished_at` | `retry_merge` | the board |
| `run_failed` | the ticket's latest run `failed`, or was `interrupted` and not resumed; nothing when a newer run exists (queued or running) | the run's `finished_at` | `retry_run` | the run |
| `needs_review` | a finished run with an open PR that will not merge without the owner (below) | the run's `finished_at` | `mark_reviewed` | the board |
| `brain` | the repo has brain changes or raw entries waiting for approval (one item per repo; the count is in the summary). Notes that merged without approval (docs/brain.md, "Ask me to approve") are not counted | none | `approve_brain` | Knowledge |
| `prod` | the last release in the release log (`runtime/prod/releases.json`) failed, or the latest verify run failed. The deploy script is never run | the release time | `fix_deploy` | Settings, or the verify run |
| `base_red` | the base branch is red, its run complete, the reruns used (or `auto_ci_recovery` off) and not every failing test is known flaky (`docs/merge-stage.md`, "Red main"). One per base commit; no issue number; "main is red at abc1234: <tests or checks>; merging is paused" | none | `rerun_base` (the inbox row links to the board, where **Re-run failed jobs** and **Merge anyway** are; the app banner and Telegram have both buttons) | the board |
| `stub` | a stub (#532) is `orphaned` (#651): the ticket it waits on does not exist, is its own ticket, or was closed without a merged PR. One per stub, listed on the owner ticket: "`file:line` waited on #N, which was closed without merging" | none | `stub_orphaned` | the owner's run |
| `umbrella_stuck` | an integrated umbrella (#867) is in phase `stuck`: its final stage ran out of fix rounds or its PR was closed. An autonomous umbrella also gets it at its limit or with a blocked contract (#1571: one function, `umbrella_progress.waits_for_owner`, for the Inbox and the card's "Your turn"); once approved, its final PR that the merge line gave up on is a `merge_failed` item and a failed fix run a `run_failed` item. One per umbrella, with the failure tail; links to the umbrella's run page | none | `open_board` | the owner |
| `umbrella_turn` | an autonomous umbrella's gate ended (#1532): green, no progress, 6 rounds or the limit. One per umbrella and end, with the one-line summary; the result is `GET .../umbrella/{n}/result` | none | `open_board` | the owner |
| `design_check` | a design umbrella closed without its design check because the check could not run (#1268): its state in `design_acceptance:<n>` is `unavailable` with the Inbox flag. One per umbrella; "Umbrella #N closed without its design check: <reason>. Next: fix it, then `mifal issue check-design N`". Gone when a check runs again. A repo with neither screenshot tests nor an `acceptance_command` gets the comment only | none | `open_board` | the board |
| `web_access` | an agent asked for a web host (#713): the run has open `web_requests`, while the call is held (running) or the run is parked at its "Web access" step (waiting). One item per run; the id carries the open hosts, so a new host is a new item. The summary lists the hosts; a parked run has no `question` item besides it | the oldest open request | `allow_host` | the run |
| `more_time` | a long agent step needs a person to give it time (#1405, `docs/workflows.md`, "A long step is extended, not failed"): the run waits at its "More time" step (waiting), or a step that is near its limit and could not be judged asks while the agent keeps working (running). The `question` item is not shown besides it. The answer is **1 more hour**, **2 more hours** or **Stop here** on the Attention page or the run page, or `mifal issue extend`; never the manager, a mifal agent or a GitHub reply. Telegram shows it without buttons | the run's `waiting_since`, or when it asked | `more_time` | the run |
| `brain_recurring` | a note or candidate was restated or confirmed 3 times in 30 days (docs/brain.md, "Fix the source", #1041): a bug in its source, not a fact to store again. One per note and text; "Agents keep re-learning <title>" with the sightings, the likely source and the ticket that would open. Options: open a ticket, report to mifal (a seed source only), dismiss | none | `manager_apply` | the item |
| `challenge` | a Challenger card (#1208, `docs/challenger.md`) waits for the owner: one in `your_call`, or an owner card that is not closed. One per card; the summary is its question and the CLI command that opens it (`mifal challenger show <id>`). Nothing while the toggle `mifal-1204-challenger` is off. Telegram: a plain message, no buttons | the card's creation | `review_challenge` | the repo's Challenger page (`/r/<repo>/challenger`, #1201) |
| `challenger_action` | the Challenger did something itself (#1217, `docs/challenger.md`, "Its own actions") in the last 7 days and nobody undid it: "The Challenger retired a note: <title>" (or turned a filler off or on, or queued a rewrite). One per action. Nothing while the toggle `mifal-1204-challenger` is off | the action's time | `undo_challenger_action` (Undo: `POST /challenges/actions/{id}/undo`; the button is #1202) | the Challenger page (`/challenger`) |
| `author_ok` | (#1471) an open ticket has its start label and is another author's, and no OK is stored (the board's `awaiting_ok`; an umbrella waits when one of its open sub-tickets does). "#N is waiting for your OK: another author wrote it". Gone once the OK exists or the label is removed | none | `open_board` | the board; the card's menu has **Read and start** |
| `tip_compare` | the repo's effort comparison (#1308) has 40 finished runs in each hard group (hard on high, hard on medium), counted over all its runs (#1309). One item per repo: "The effort comparison has enough runs: look at the result." It does not come at 39. Dismissing it (`POST /api/repos/{repo}/tip-compare/dismiss`, the Inbox's Dismiss button) stores `tip_compare_reminder` and it never comes back | none | `open_board` | the dashboard's Model tips section (`/dashboard?repo=<id>#model-tips`) |
| `lab` | a Lab experiment (#1424, `docs/lab.md`) waits for the owner: one that waits for approval ("Experiment 15 waits for your approval, up to $26.00. Nothing is spent until you sign."), or one that ended with a verdict and no decision (a counted Trial that is not a self-check). One per experiment; it leaves when the experiment is approved, stopped or decided. Nothing while the toggle `mifal-1384-lab` is off | the experiment's last move | `review_experiment` ("Review and sign") or `read_verdict` ("Read the verdict"): both are links | the experiment's Lab page (`/r/<repo>/lab/<id>`) |
| `agents_killed` | the agents of two or more steps were stopped from outside within 10 seconds of the first (#1490, `docs/manager.md`, "An agent stops only what it started"): their `claude` processes ended by a signal that mifal did not send. One card across all open repos, on the first one's repo: how many agents and when, the tickets, the command that probably did it and who ran it (or "mifal found no command that did it"), then "They continue by themselves" or which runs were stopped twice and need a retry. Shown for 6 hours; gone when a newer card holds all its agents. The `run_failed` cards of the runs that failed inside it are left out. Telegram: a plain message, no buttons (the `notify_run_failed` switch) | the first death | `open_board` | the board |
| `net_result` | an approved safety net stopped (targets met, no more progress, budget used) or cannot measure any gauge (#1480, `docs/safety-net.md` "The rounds run by themselves"): the result in one sentence with the three gauges, or why nothing can be measured. Gone when the net is closed | the last round | `open_board` | the gauges page `/r/<repo>/net/gauges` |
| `setup` | the folder is missing, the runtime needs setup, the sync stopped on an error, or the profile was never verified; the check coverage notice | none | `fix_setup`; `verify_repo` for the coverage notice when a part has no tests or no check at all (#1488) | Settings; Knowledge |
| `base_red` | tests failed twice on the base commit (#383): runs on it pass their Tests step as `preexisting`, and one top-priority ticket "main is red" is open. Gone once that ticket is closed (the fix merged) | none | `open_board` | the board |

`question` items, and the `manager` item that replaces one, carry `questions` (#1474): the review's `question_items` with the parts of a question (`where_we_are`, `what`, `why_matters`, answers with `you_get` and `catch`, `recommended_why`, `reversible`, `change_note`), so the Inbox shows the question in full, read-only, without a second request. A question written before has those parts empty and the row looks as before. Answering stays on the run page.

`lab` items carry `lab` (#1424: `experiment_id`, `question`, `budget_usd`, `spent_usd`, `verdict`, `result`, `change`, `min_difference`), so the Inbox draws the entry without a Lab request. The web writes the words (verdict name and reason come from the Lab page's own helpers). No push, no browser notification.

`challenge` and `challenger_action` items carry `challenger` (#1203): `look` is `your_call`, `owner` (with `cases`, `case_count`), `did_not_work`, `fact_check_approval` (#1265: a fact check the Challenger wrote waits for the owner; `action_id` is the check, the link is the card's page `/challenger/<id>` and the button is "Read the script") or `retired_note` (with `why`, `action_id`, `undo_until` = 7 days after the action), so the Inbox draws them without a second request: the question, claim and chips, "Read and decide" / "Dismiss…" (a reason is required), "See the cases", or the quoted note with Undo.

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

## The inbox page

`/inbox` (`web/src/features/inbox/`) lists `GET /api/attention` for all repos and refetches on the `attention` event. It
works inside and outside a repo. "Inbox" is the first item of the header and a tab of the phone tab bar, with the
count (`counts.total`) as a badge; there is no badge at 0 (see [navigation.md](navigation.md)).

**Order** (client side, `sortAttention`): questions and environment problems first (one group), then failed merges,
failed runs, PRs that need a review, and last brain, production and setup items. Inside a group the longest wait is
first; an item without `since` goes last.

**A row** shows the repo, `#number title`, the summary, the kind and how long it waited ("waiting 3 h"). Its one action:

| `action` | button |
|---|---|
| `mark_reviewed` | **Mark reviewed**, in place (`POST /issues/<n>/reviewed`) |
| `retry_merge` | **Retry merge**, in place (the merge manager for that ticket on its board) |
| `retry_run` | **Retry run**, in place (resumes the run, like "Retry from failed step") |
| `answer`, `fix_environment` | link to the run (**Answer**, **Fix environment**) |
| `approve_brain` | link to Knowledge (**Review changes**) |
| `rerun_base` | **Re-run failed jobs** and **Merge anyway** in the app banner and in Telegram (switch `notify_base_red`); the inbox row only links to the board (**Open board**), where the same two buttons are |
| `open_board` | link to the repo's board (**Open board**) |
| `stub_orphaned` | **Turn into a ticket**, **Re-point** (a ticket number) and **Drop** (a note), in place (`POST /stubs/<id>/resolve`) |
| `fix_setup`, `fix_deploy` | link to Settings (**Open settings**); **Open run** when `fix_deploy` links to the verify run |
| `verify_repo` | **Verify repo**, in place (#1488): the one check-coverage item when a part has code but no tests or checks; it starts the exploring in `verify` mode (`POST /explore` with `{mode: verify}`), which tries the test commands of such parts again. `issue_number` is null |

After an in-place action the row shows its result ("Marked as reviewed") and leaves with the next refetch. When the
server refuses, the message shows on the row (`role="alert"`) and in a toast, and the row keeps its button.

**Filters** by repo and by kind (`?repo=<id>&repo=…&kind=<kind>`) live in the URL, so they survive a reload. Empty state:
"Nothing needs you." (or "Nothing matches these filters." with a Clear button).

**Elsewhere.** The home page's top section shows the first five rows with a "See all (N)" link. The dashboard's "Needs
you" panel is one line with the count and a link to the Inbox. On phones rows use the full width and the action is a
button at least 40 px high.

**Home cards.** A repo's card shows the counts Ready, Running and Failed, and a second row with the three review states of
`RepoCounts`: **Needs review**, **Merging** and **Merge failed**. "Merging" is not something that needs the owner, so it is
not in the chip **Needs you: N** (the repo's items of this list) which names the kinds behind it ("1 merge failed · 2 need
review"). **Brain: N waiting** (`knowledge_pending`) links to Knowledge. Chips show only above 0.

## Outside the page

Code: `web/src/features/attention/`. All of it reads the one `GET /api/attention` query and works in any tab of the app.

- **Tab title.** The count is a prefix of every page title: "(3) #198 Run tests · mifal". No prefix at 0. It follows the
  `attention` event without a reload.
- **Favicon.** A red dot on the logo while the count is above 0.
- **Browser notifications.** A switch in Global Settings, **off by default**, stored in this browser (`localStorage`;
  permission is per browser too). Turning it on asks the browser for permission. If it is refused the switch stays off and
  the page says what to do (the lock icon in the address bar, Notifications: Allow). If the browser has no `Notification`
  (an address that is neither localhost nor https), the switch is disabled and says so.
  - A new item of the kinds `question`, `environment`, `merge_failed`, `run_failed` and `needs_review` raises one
    notification: the title is the repo and ticket ("Widgets #12"), the body is the item's `summary`. `brain`, `prod` and
    `setup` items raise none.
  - **One per item `id`**, also with several tabs open and after a reload: the first tab to see an id takes it (a Web Lock
    around a `localStorage` record of the ids, kept 7 days). Turning the switch on does not announce what already waited.
  - **Not while you are looking at it.** Each visible, focused tab records its route; an item is skipped when such a tab
    shows its `link` or the Inbox.
  - A click focuses the tab and opens the item's `link`.

**Limits.** There is no service worker and no push: **a mifal tab must be open** (any page, any repo) for a notification to
be raised, and the browser may throttle a tab it put to sleep. Without a tab, Telegram (#241) is the way to hear about it.
No sounds and no quiet hours.

## Many requests at once, and a restart (#1275)

`GET /api/attention` (per `repo`) and `GET /api/repos` share their calculation: at most one runs per key. Requests that
arrive while it runs share **one** next calculation, which starts when the running one ends, so nobody gets a result
that was read before their own change. An error reaches everyone who waited for it and is not kept. There is no cache
by time (`shared_calc.py`; `refresh_attention` uses the same two).

After a start the repos do their first GitHub sync two at a time (`runtime/first_sync.py`): a repo with a run to resume
goes first, "Sync now" never waits, and a slow or failing sync gives its place back after 60 s. When all first syncs are
done the log has one line, `first syncs done in N.Ns since the start (M repos)`.


## Questions with answer first (issue #1473)

With `answer_first` on, the Inbox shows a waiting question without mifal's pick (no star, the stored random order). When the
first picks are kept and the owner has not seen the second screen, the item says "Look at mifal's picks". Nothing is sent by a
timer. Telegram has a button "Not sure, show me" per question and a second message with Keep mine / Switch (docs/chat.md).
