# Merging is a stage: PR, rebase (or rebuild), local checks, targeted tests, merge

The merge manager dialog's "Start merging" button (and the minute tick) no longer merges anything itself. For each task whose
PR passes the manager's gates (review marks, risk rules, not a draft, no failing checks) it joins **the merge line** of
its repo and base branch (next section). The card whose turn it is gets a **merge stage**: one item per task that
covers the PR and the merge. The stage lives in `server/src/mifal/merge_stage.py`; the gates and the line stay in
`merge_manager.py` (`run`, `_decide`, `_start_turn`).

## The merge line: one PR at a time per repo and base branch

- **One run at a time, and a person waits.** A merge run holds the repo's `run_lock`; the minute check holds it while it
  asks GitHub about each PR. A merge that a person or the board manager asked for (Start merging, Retry merge, `/merge`,
  the manager's "retry merge"; all through `run_merge_manager`) waits for the lock up to `merge_manager.LOCK_WAIT_S`
  (30 s) in a worker thread, so other requests are answered meanwhile, and reads the board after it got the lock. If the
  lock is still taken, the answer is 409 `merge_busy` ("mifal is still checking the merge line. Try again in a
  minute.") and the server log has a warning with the reason and how long it waited. The minute tick never waits: it
  skips the board and comes back a minute later.
- **One line per `(repo, base branch)`**, shared by every board of the repo (`Runtime.line_holders`, keyed by the base).
  At most one PR of a line is in its turn; the others run nothing: no rebase, no CI wait, no polling.
- **Joining.** A card that passes the gates (`_decide(..., stage=True)`) gets a position at the **bottom** of its line:
  `IssueRow.merge_pos` (lower first; `merge_base` is the line). A card that stops passing the gates (CI red, a review
  mark withdrawn, no PR, a closed PR) leaves the line, keeps no position, and joins at the bottom again when it passes.
  Hand-made PRs (not mifal tasks) are never in a line.
- **The turn.** When no PR of the line holds the turn, the next turn goes to the eligible card with the lowest
  `merge_pos`, read fresh each time, so a reorder applies at once. Stack order wins: a sub-ticket whose base PR has
  not merged is skipped ("after #n, stacked") and keeps its place. Cards waiting in the line show `In line, #3, after
  #2` (outcome `train`). A card of another board of the repo that the run did not look at ends the pick: its own board's
  run (the same minute tick) starts it.
  Once the base PR has merged the card says "#n merged: moving onto main". If that move conflicts (or its tests
  fail), the stack is cleared and a `conflict` Fix run starts with the conflicted files and the base in its note, once
  per main commit. When no Fix can start, the card is Can't merge: "moving onto main conflicts in ...", with Send back.
  A PR that still carries the commits of a merged blocker (a squash merge leaves them behind, they conflict with the new
  ones) is repaired with `mifal issue rebase N` or the card's "Rebase onto main" (#1489): the carried commits are dropped, the
  targeted tests run, the branch is pushed with a lease and the PR retargeted. A run without a CI step moves onto the base
  branch before its PR opens, so it never gets there.
- **What the turn does,** holding the line until it ends: rebase onto `origin/<base>` (the Coder resolves conflicts);
  the targeted tests, when the rebase brought in new base commits (with the "Fix after rebase" Coder rounds); push;
  wait for CI (`required_checks`); merge. mifal sets the squash (and merge-commit) title itself to `<PR title> (#n)`,
  GitHub's own format, whatever the repo's default-message setting; a `rebase` merge keeps the commits and sends no
  title or message. It sets the body too (`merge_manager.squash_message`): the summary of the run's first Coder step,
  one "Round N: ..." line per later Coder round that changed code (at most 15 lines, cut at a word), a blank line and
  `Closes #n`; a run record without a Coder summary sends `Closes #n` alone. No step numbers, no "carried commits" notes.
  The branch's own commits are named `mifal(#n): <ticket title>` (at most 72 characters, the `mifal(#n):` prefix is what
  stacking reads) with the step in the commit body ("Coder, step 04 (round 1)", "Final changes before delivery",
  "Design <ref>"). The `(#n)` suffix is what "which PR moved the base" reads. The turn ends at the merge. On a board with a Prod verify node it ends after
  Verifying (`docs/prod.md`): the merged PR keeps the turn while its verify run is queued or running (`Runtime.verify_turns`); a verify run that waits for a person (the Ask approval, a sandbox question) gives the turn back, so the next PRs merge and join the Deploy all merged group. A running deploy or smoke test holds the line for everyone, whoever merged last.
- **Failing tests in the turn.** Failed targeted tests are rerun once (only the failed tests when their ids can be read
  from the output); a pass is recorded as a flake. A failing CI test job is rerun once per head (`CiRecovery`). If they
  still fail, the PR leaves the line to **Fix** (the Coder gets the failure: `checks_feedback`, or `tests` / `conflict`
  when the rebase's tests fail or the Coder cannot resolve a conflict) and the turn passes to the next card. The PR keeps
  its `merge_pos`, so after the fix it rejoins at its board position (`merge_manager.keeps_place`).
- **A stuck turn** (the wait ceiling `checks_max_wait_min`, or no progress for the idle limit) **steps aside**: "Stepped
  aside: <reason>", the turn passes on, the position is kept and the head is marked as retried
  (`auto_retried_head`). At its next turn the stage tries again, once per head. Stuck again, it goes to Failed with the
  reason and leaves the line.
- **Red `main`** pauses the whole line: no new turn starts (cards show `base_red`, "Paused: main is red"). A running
  turn waits as before, without its timer.
- **State for the board.** `BoardCard.merge_step` (`queued`, `rebase`, `resolve`, `tests`, `fix`, `push`, `ci`,
  `merging`, `deploy`, `verify`, `paused`, `stepped_aside`), `merge_step_started_at`, `merge_line_pos` (1 = in turn) and
  `merge_line_after` (the issue just ahead). `Board.merge_turn_seconds` holds how long the last 20 turns took (start to
  merge, or to the end of Prod verify) for the ETA (`merge_manager.record_turn`).
  `Board.tests_in` is the repo's setting (#852). With `tests_in: ci` the board has no Tests node column
  (only the guard tests run there; a column that still holds a card, such as one running them, stays), the GitHub CI
  column stays and the Merge column keeps its name, the card's steps row has no Tests entry, and the stage line reads: In line
  #2 (after #849) · Rebasing · CI running 3m · Merging · Verifying, and "CI red: back to the Coder (keeps place #2)" in
  a Fix round. A `local` repo keeps the Tests column and the Tests entry. The stored graph is not edited.
- **Restart.** The order is in the database and survives. A turn that was running is marked interrupted
  (`interrupt_stages`) and retried once per head; the turn is free again.

## What the stage does

1. **Rebase**, when the PR conflicts with its base or is behind it (with the rule `require_up_to_date`, also when its
   head lacks a commit of the base, see "A head that contains the base"). `git rebase origin/<base>` runs in the task's
   worktree. **Lines that both sides only added** (two tests at the end of one file, two rows of a table) are kept without
   a Coder, the base branch's first (`vcs/keep_both.py`): only when neither side changed or removed a line there, they do
   not add the same line or the same name, brackets balance, and Python and JSON still parse; lock files never. Everything
   after a conflict stays the same: the local checks, the tests, a new score of the diff, and a withdrawn review mark.
   While other files are conflicted the Coder resolves them and stages them (at most 5 rounds over the whole
   rebase); mifal runs `rebase --continue`. The rounds are recorded as one step, Resolve conflict (Coder). If the conflict is still there after that, the rebase is aborted and the
   stage **fails** with the conflicted files (category `conflict`). A person resolves it by hand.
   The rebase needs the runtime's git lock, which every git operation of the runtime shares. The lock is held only for
   git, never for tests (a stacked PR's restack runs its tests outside it). A stage that waits for the lock for more than
   about 30 seconds says so and names the holder: "Waiting for the git lock (restack of #333), 35s." Its step reads
   "Rebasing ..." only once the rebase can start. While a restack or retarget of this very PR runs its tests in the
   PR's worktree, the stage waits for it: "Waiting for the restack of this PR's tests (#333)."
   **Rebuild instead of rebase (#929).** A rebase replays every commit of the branch. When the branch holds merge commits
   (the Coder merged `origin/<base>` into it) the replay drops them and with them the Coder's earlier conflict
   resolutions; when it holds commits of another ticket whose PR was squash-merged, the replay brings those commits
   back, and some of their hunks apply without a conflict next to the squash commit's copy, so the content lands twice
   (a definition twice in a file, a section twice in a doc). mifal squash-merges, so the shape of the history does not
   matter, only the tree does. The stage therefore **rebuilds** such a branch: it merges `origin/<base>` into it
   (`git merge`, which keeps the earlier resolutions, replays nothing and merges identical stale hunks as one), the
   Coder resolves the conflicts of that merge the same way (the round limit is the same), and the result becomes **one
   commit on `origin/<base>`** (`git reset --soft` + commit, titled with the PR title). The old head is kept at
   `refs/mifal/replaced/<ticket>-<sha7>`. The step reads "Rebuilding ...", then "Rebuilt onto main as ...". The rebuild
   is chosen when the branch has merge commits and its head lacks a commit of the base, or when it has carried
   commits; any other branch takes the plain rebase. A **carried commit** is found wherever it sits (also after the
   run's own commit), by its subject (it names another ticket, `mifal(#873): ...`) or by its content: the same
   patch-id as a commit on the base, or a change that reverses cleanly on the base's tree (what a squash merge of
   the blocker leaves behind). The CI step does the same when it cannot drop carried commits with `rebase --onto`
   (docs/ci.md): it never leaves them in the history.
   **Local checks after a conflict fix.** When a conflict was resolved in the stage (by the Coder, or by keeping both sides), the stage runs
   cheap checks before the tests and before the push, as the step "Local checks": the repo's **lint** and **typecheck**
   commands from the profile (only those verified `pass`; none = skipped), and a **duplicate-definition guard**
   (`dup_guard.py`) over the files the branch changes against the base: a Python `def`/`class` at module or class
   level, a TypeScript/JavaScript top-level `function`, `class`, `type`, `enum`, `const`, `let` or `var`, or a Markdown
   heading that appears twice in one file and was not already twice on the base (overloads, setters and interface
   merging are not duplicates). A red check goes **back to the Coder** with its output (up to 2 fix rounds, each
   committed); still red, the stage fails with category `conflict` ("The conflict fix leaves a local check red")
   and nothing is pushed: the worktree goes back to the PR head.
   **Checks of the parts the profile does not run (#1488).** The profile's commands run only the parts they name, and a part
   delivery added to `profile.parts` has no command in them (a Go folder `go/` with its own `go.mod`). So after **every**
   rebase onto a base that moved, also a clean one, the stage compares the rebased tree with the profile (files only) and runs
   the generated lint and typecheck of the parts those commands do not reach and whose files the branch changes (Go:
   `go vet`, and a compile of the tests; Rust: `cargo check`). Two branches that are fine alone but declare the same name
   fail here, not on `main`. A failure goes back to the Coder like any local check (2 rounds, then the stage fails with
   category `conflict` and pushes nothing). A part that is red on `origin/<base>` too is logged and does not block.
2. **Targeted tests**, only after a rebase, and only with the repo setting `merge_tests: local`. The default follows
   the repo: `ci` when the repo has GitHub CI the merge waits for (the merge rules have saved required checks, or a
   workflow in `.github/workflows` is triggered by `pull_request`), otherwise `local`, so a repo without CI still tests
   after a rebase before it merges. It is computed once per repo (at setup, when the settings load and when merge rules
   are saved, cached in the repo database; a repo that adds CI later keeps the cached default until Repo settings load
   or merge rules are saved), never with a GitHub call per merge, and Repo settings → Merge shows it with
   its reason ("In GitHub CI only (default: this repo has CI)"). An explicit value always wins and is never migrated;
   `doctor` warns when a repo has CI but `local` is set explicitly. With
   `merge_tests: ci` ("Tests after a rebase: in GitHub CI only", Repo settings → Merge) the stage skips this step and
   the **Fix after rebase** rounds: the steps row shows Tests as skipped ("Not run here: the full suite runs in GitHub
   (`merge_tests: ci`)") and the stage goes rebase → resolve conflict → push → checks → merge. The merge still only
   merges the commit the stage pushed, and the required checks must pass on it. When CI is red on it, the failed jobs
   are rerun once as under "Red CI" below; a test that still fails goes back to the Coder (every failing test, not only
   those the PR touches) with the failing test ids, the base commits the rebase brought in and the note that the merged
   code wins; the card reads "CI failed after the rebase: sent back to the Coder" and the turn is freed.
   What follows describes `local`.
   Targeted tests: `runtime/targeted_tests.py` (`select_after_rebase`) picks the test files
   from three rules, for Python and for the web side (`*.test.ts` / `*.test.tsx`):
   1. the test files the PR itself adds or changes (`git diff origin/<base>...HEAD`, so the Coder's fix commits count);
   2. the test files added or changed by the base commits the rebase brought in (old merge base to the new base);
   3. for each file that conflicted during the rebase, and each source file changed by both the PR and those base
      commits: the tests that import it **directly** (one level, no transitive closure) and the test file with the
      matching name (`foo.py` and `test_foo.py`, `foo.ts` and `foo.test.ts`).

   At most 20 files: everything from rules 1 and 2, then rule 3 in name order up to 20. When rule 3 is cut the step says
   "Ran 20 of 63 mapped test files; CI runs the rest". The step's text gives the count per rule ("12 test file(s): 3 from
   this PR's own tests, 8 from the base commits, 1 mapped from conflicted or shared files"). If nothing is selected the
   step is skipped with "No test files changed or mapped; CI decides". The selection runs the repo profile's `test`
   command narrowed to those files (pytest, vitest, jest or `npm test`, per `cd` part of the command); if the command
   cannot be narrowed, the step is skipped too: the full suite runs in GitHub. CI recovery and stacked restacks still
   use the transitive mapping `select_tests`.

   **With the test map** (toggle `mifal-255-test-map-selection`, docs/ci.md "Test map"), when the board's merge rules
   require checks or wait for them and a usable map of the base branch exists, the Python test files come from the map
   in place of the import rule: the files this PR and the base commits changed (the rebase brought both) select the tests
   that list them. The JS tests still come from the rules above. The step says "N test file(s), selected by the map of
   abc1234". With no map, a map that is too old, a change that needs everything (docs/ci.md) or a board that does not
   wait for checks, the rules above apply as before; GitHub runs the full suite, which the Checks step waits for.

   The Tests step holds a **check slot** (`max_concurrent_checks`, docs/phase2.md), like a test check: while every slot
   is busy it shows "Waiting for another check to finish." and the timeout starts once it holds the slot. It holds no
   git lock while it waits, and a cancelled or stopped stage gives the slot back. The tests get the check's worker share
   (`PYTEST_XDIST_AUTO_NUM_WORKERS`, `VITEST_MAX_WORKERS` and `PLAYWRIGHT_WORKERS` = `performance cores // max_concurrent_checks`, see docs/ci.md; the Tests step records `workers`). The tests get their own block of ports and temp folder (`MIFAL_PORT_BASE`, `MIFAL_TEST_TMP`, docs/port-blocks.md). The tests after a stacked
   restack or retarget take a slot the same way, before they take the git lock.

   A failing test **fails the stage** (category `tests`) and blocks the merge; the output tail is on the board. Tests
   in quarantine (`docs/flaky-tests.md`) are deselected and the step says "Quarantined, not blocking: <ids>".

   **Exit code 5: no test ran (#1498).** pytest ends with exit code 5 when it collected nothing to run: the file skipped
   itself (`pytest.importorskip` of a module that is not installed), the repo's marker filter (`addopts = -m "not e2e"`)
   left every test out, or every test is quarantined. That is **no failure and no pass**. `test_outcome.ran_nothing`
   decides it, for the merge stage, for the tests after a stacked restack and for every other place that runs targeted
   tests (the Run tests step, the baseline, the explorer's verify); only exit code 5 of a command that runs pytest counts.
   1 (a test failed), 2 (a broken test file or an interrupted run) and the rest still fail the stage.
   - The step says so in plain words and never "Tests passed": "No test ran: `tests/test_ui.py` skipped itself." (or "the
     repo's marker filter leaves out every test in …", "every test in … is quarantined").
   - Something else then has to check the code: mifal runs **the repo's own test command** (the profile's, without file
     names) for the parts that hold a changed file, minus the parts whose targeted tests did run, in the same check slot
     and with the same ports and temp folder. Quarantined and `perf` tests stay out, as in the targeted run. It can take as
     long as the full suite, once per rebase where nothing ran. If it passes, the step is `succeeded` ("… The repo's own
     test command ran instead and passed: `…`"); if it fails, the stage fails like any failing test. If it runs no test
     either, or the repo has no test command for the changed files, the step is `skipped` ("… The repo's own test command
     ran no test either; the board's merge rules decide.") and the merge goes on by the board's rules.
   - **Opt-in tests are not picked.** A Python test file is opt-in when it sits in an `e2e` folder, or when it has tests and
     every one carries a marker that the `-m` of the repo's pytest `addopts` leaves out (read from `pytest.ini`,
     `pyproject.toml`, `tox.ini` or `setup.cfg`; a filter or a file mifal cannot read means "not opt-in"). They are left out of
     the selection before the cap of 20, like the JavaScript `e2e` specs always were. A PR that changes only opt-in tests gets
     the repo's own test command the same way. The repo's own `addopts` filter is joined with the `perf` filter
     (`-m "(not e2e) and not perf"`), so mifal's filter no longer switches the repo's off.
   - A failure that runs again and then runs **no test** stays a failure (a run without tests proves nothing).
   - A flaky failure in one command of a joined test command (`(cd server && …) && (cd web && …)`) reruns the failed tests; when
     they pass, the commands **after** the failed one run too, with the same failure and rerun handling, and the step counts as
     run only what really ran.
   - After a restack the same holds: an `info` event says "No test ran: …", and the failure text ends "on both tries".
   - The failing output for the Coder (the brief of a fix round, the stage detail, the Fix run) **starts with the command
     and its exit code**, then the failing tests (`FAILED …`), then "End of the output:" and the tail. Only the tail is ever
     shortened.

   **Fix after rebase (Coder).** When the tests fail after a rebase that **brought new commits from the base** (the
   branch's old merge-base differs from `origin/<base>`), the stage does not fail at once: it runs at most
   `MAX_TEST_FIX_ROUNDS` (2) Coder rounds, each followed by the same selection. Typical case: a PR merged on the
   base meanwhile built the same thing as this PR. The Coder's brief has:
   - the failing output (the tail, capped);
   - **what changed on the base**: for each PR merged between the old and the new base (`git log --first-parent`, with the
     `(#N)` of each subject): its number, title, the issue's acceptance criteria (best effort, capped) and its diff stat,
     then the full diff (capped) of the files both sides touch;
   - the rule: **the merged code wins where both did the same thing.** Remove or adapt this PR's own duplicate, never
     change or weaken the merged PR's behaviour or tests, keep this PR's own scope;
   - the usual guard: no push, no `.mifal/` edits. It may run the targeted tests. mifal commits its edits.
   Each round has its own folder `merge/fix-<k>` (prompt and trace, listed in `resolve_dirs`, cost added to the stage). If
   the tests pass, the stage goes on to the push. The Coder changed code, so the **review mark is withdrawn** (step
   Review: "The Coder changed code after the rebase; review it again") and the issue gets a comment listing the files it
   changed and the PRs it adapted to. If they still fail after 2 rounds the stage fails with `tests`; the message names
   the merged PRs ("Tests from #199 fail after the rebase (after 2 fix rounds)") and so does the issue comment. A branch
   with nothing new on the base gets no fix round: the failure is as before.
3. **Push** with `--force-with-lease` (only after a rebase). The Coder never pushes; its Bash guard forbids it. A review
   mark that held on the old head moves to the new head, since a rebase only moves the change onto the new base.
4. **Checks and merge.** The stage waits (every 30 s) until GitHub says the PR is mergeable, then merges through
   `_decide`. GitHub calls a PR `clean` when no check is registered on its head yet (this repo has no branch
   protection), so `_decide` also demands **finished checks on the exact head** whenever the repo has CI:
   - The repo has CI when a check exists on the base branch's head, on an earlier head of this PR (the stage's own
     pushes), or was seen once before (remembered per repo). A repo that never had a check merges as before and the
     `Checks` step says "No CI checks on this repo; merged without waiting for any."
   - With CI, a head with no check yet is a wait: "Waiting for CI to start on `abc1234`." This covers the moments after
     the stage's push, while the old head's run is cancelled and the new one has not registered. The idle limit (10
     minutes) ends the wait when no check ever starts: "No CI check started on `abc1234` within 10 minutes."
   - Every counted check on the head must have succeeded and at least one must be present. A running check is a wait;
     a failed one follows the normal `checks` path (rerun, then back to the Coder). GitHub reports a skipped check as
     a success, so a head where every check was skipped counts as passed.
   - A check run that GitHub leaves at `status: in_progress` although it already has a `conclusion` and a
     `completed_at` (seen on #645's `changes`) is finished: it counts with that conclusion, so the stage does not wait
     on it (`_check_run_state` in `github/gh.py`, used by `list_checks`, which every check reader goes through).
   - The board rule `required_checks` (default `test`) names checks that must be present and green, so one quick job
     such as `lint` finishing first is not enough: "Waiting for required checks on `abc1234`: test (not started)." A
     name is demanded only when the base branch's head has a check of that name, so a repo whose job is named otherwise
     is not blocked forever. The Merge manager dialog edits the list as chips (at most 20; an empty list waits for every
     check the PR has) and suggests the check names of the base branch's head, from
     `GET /workflows/{id}/merge-rules/check-names` (`{names}`, sorted, at most 30, `[]` when GitHub can't be asked).
   - The `Checks` step names what it accepted: "Checks passed: test, lint on `abc1234`."

   Failing checks fail the stage (`checks`). The
   deadline counts only time **without progress**: while at least one check on the expected head is queued or running
   the stage keeps waiting, and the step says what for ("Waiting for `test` (running 14m)"). It stops when
   - nothing is running and GitHub still does not call the PR mergeable for 10 minutes (the idle limit, for example
     required checks that never started): the stage fails with `timeout`; or
   - the hard ceiling is reached: the board's merge rule **Longest wait for checks** (`checks_max_wait_min`, 5 to 240
     minutes, default 60, read when the stage starts). With checks still running this is not a failure, see "Waiting for
     CI" under Retries.
   The board's merge rule **Test time a PR may add** (`test_time_budget_s`, 1 to 3600 seconds, default 20) is a warning
   only: a PR that adds more than that to the suite's test time, or a new test over 5 s, gets one comment per head and
   "Adds N s of tests" in its Merge section and on its card; the merge is not blocked (`ci.md`, "Test time (server)").
   A GitHub API error inside the wait (timeout, 5xx, connection reset) is retried after 30 s, 60 s and 120 s and fails the
   stage on the third in a row ("GitHub did not answer: ... (3 attempts)"); an answer that cannot change (403, 404, 405,
   422) fails at once, and a rate limit waits for its reset time. A new commit on the PR while it waits fails the stage (the stage's own pushes do not count; if main moved, it goes
   back to step 1, see below), so what merges is what was checked. The full suite runs in GitHub CI, not in the stage. Locally, the Run tests step runs everything by default; with the repo
   setting "Local tests: near the change" it runs only the tests near the change too (docs/repo-knowledge.md §3), so CI is
   the one place that runs the full suite before a merge.

### When main moves during the wait

Nothing else of the line merges during a turn, so a stage normally rebases once, at its start. The "main moved"
re-rebase is only a fallback for a person pushing or merging into the base during the turn. Each poll that sees the PR
**conflicting** (`dirty`) or **behind** (GitHub reports `behind` only when branch protection requires an up-to-date branch; otherwise the
state stays `clean`. With the board rule `require_up_to_date` on, the default, local git detects it and the stage goes
back to step 1; see "A head that contains the base") sends the stage **back to step 1** instead of failing it:

- The stage records "main moved, #184 merged" (the latest merged PR on the base; if none is found, the new base sha),
  runs `git rebase origin/<base>` again (the Coder resolves conflicts as before), reruns the targeted tests, pushes with
  the lease and waits for the checks again. A Coder edit withdraws the review mark, as in the first rebase.
- Each re-rebase is its own timeline step: `Rebase (2): main moved, #184 merged`, `Resolve conflict (Coder) (2)`,
  `Tests (2)`, `Push (2)`. The card's merge detail shows the latest one, so the extra time has an explanation.
- The stage's own push is not "a new commit arrived": the head it expects is updated after every push. It also
  remembers every head it started with or pushed. Within `PUSH_GRACE_S` of the last push, GitHub showing any of them
  (for example the first push after a second one) is a lagging answer, and the stage keeps waiting. A head the stage
  never had fails at once, also inside the grace; once the grace has passed an old own head fails too. The failure
  message and the log name both heads: "A new commit arrived on the PR while the merge waited (saw 7747a94, expected
  15809bd)".
- **Bound:** at most `MAX_REREBASES` (3) re-rebases per stage. After that the stage fails with category `conflict`,
  "main kept moving while the merge waited" and the detail "main kept moving: re-rebased 3 times; retry the merge".
  Without branch protection GitHub never reports `behind`; with the rule `require_up_to_date` off such a branch is never
  rebased and does not count. With it on, such updates do not count against `MAX_REREBASES`.
- **One at a time per line:** the stage holds the line's turn (`Runtime.line_holders[base]`, taken when the manager
  queues the stage) from its start to its end, so two ready PRs never race: the second starts after the first merged,
  already on the moved base, and rebases once. The turn is also released when the stage is cancelled or crashes.
  Stages of other repos have their own runtime and their own lines.
- Right after a push GitHub may still show the old state for a while (`PUSH_GRACE_S`); the stage waits that out.

### A head that contains the base (`require_up_to_date`)

GitHub reports `behind` only when branch protection requires an up-to-date branch, and a private repo on the free plan has
no branch protection. So a branch one or two commits behind the base looks `clean` and would merge although CI never ran
on the combination. The board rule **Merge only a branch that contains the current base** (`MergeRules.require_up_to_date`,
default **on**, also for boards saved before it existed; Merge manager dialog) closes that gap with local git:

- **Two checks.** After `git fetch origin <base>` (and the PR branch), a head is up to date when
  `git merge-base --is-ancestor origin/<base> origin/<head>` succeeds. The stage asks this **at its start**, on every
  poll while it waits for checks, and **again right before the merge call** (once it has the turn). GitHub's conflict
  states still count too. On: a PR merges only when its head contains the base **and** the checks GitHub reports belong
  to that head (the stage merges only the head it pushed or started on, and waits out the push grace). Off: as before.
- **A run that brought main in.** Before GitHub CI starts on a new head, the run merges a moved base into the branch
  (docs/workflows.md, "Main moved during the run"). The branch then contains the base, the check passes with "The branch is
  up to date with the base", and the stage goes on without a Rebase step and without a new CI.
- **Honest steps.** "The branch is up to date with the base." is written only after the ancestry check passed. When the
  rule makes the stage rebase, the step says why: `Rebase: 2 commits behind main (#199, #204)` (the PR numbers come from the
  `(#n)` of the commit subjects). When the base moves during the wait: `Rebase (2): main moved, #199 merged`, then Tests,
  Push and Checks again. The review mark behaves as for any rebase.
- **Not counted.** An update needed only because the base moved (GitHub says `clean`) does not count against
  `MAX_REREBASES`; a sanity cap of `MAX_BEHIND_UPDATES` (10) fails the stage with "main kept moving" if a person keeps
  merging by hand under it.
- **Two PRs ready together.** The stage that updated its branch keeps the board's merge turn until it merges or fails;
  the other is not started: it waits in the merge line ("In line · 2nd (after #n)"), has no stage and no "Checks" step,
  and its text is worked out from the live line, so it never names a PR that already merged. When its turn comes it
  starts, finds itself behind by exactly that PR, is updated once and keeps the turn in its turn. Each stage is updated once for every PR that merged before it, with no ping-pong.
- **Repos without CI.** The same path: rebase, the stage's local Tests step, push, merge.

Two `conflict` messages: "the rebase could not resolve the merge conflict" (a real rebase ran and the files are
listed) and "main kept moving while the merge waited" (the bound above). The issue comment, the card's merge detail and the
steps use the same wording; the comment names the PR that moved main.

### One CI per ticket: `tests_in: ci` (#838)

For a repo whose tests run only in CI the run waits for GitHub CI in parallel with the reviewers (#854, docs/workflows.md), so only
a PR with green CI and approved reviews joins the line. The turn:

- branch up to date with the base **and** CI green on that head (the run's `ci` step passed on it) → merge at once, no new CI
- CI went **red** on the current head after the run (a rerun, a new push) when the turn starts → the turn goes straight to a Fix (Coder) round with the failing
  tests and text (#825); the PR keeps its place (`keeps_place`) and the next PR takes the turn
- behind → rebase → push (the push cancels the old CI run) → wait for the CI on the new head → merge
- red CI in the turn (after one rerun of flaky jobs) or a conflict the Coder cannot resolve → Fix round, place kept

No local tests run after a rebase: the merge stage's `merge-tests` step is skipped, and so are the Stacker's targeted tests
after a restack or retarget; the rebased head is pushed and its CI must be green to merge. Every failing test then goes to
the Coder (the tests ran only in CI). `tests_in: local` keeps today's flow.

## Where it shows

- **The card in its turn** shows what the turn is doing: a live icon (rebase, Coder resolving, tests, Coder fixing,
  push, CI, merging, deploy, verify, paused, each with an `aria-label`), the step text with its elapsed time ("Rebasing
  on main", "Coder resolving a conflict · 2m", "Tests near the change · 1m", "CI: test · 4m of ~9m", "Merging",
  "Verifying", "Paused: main is red") and a steps row, `Rebase ✓ › Tests ✓ › CI ● › Merge` (plus `› Deploy › Verify` on
  Prod verify boards). The current step is highlighted, a failed one is marked, a skipped one is dimmed. The step
  text is an `aria-live="polite"` region. The row is derived from `merge_step` (earlier steps are done) and
  `merge_state`.
- **A waiting card** says "Queued · 2nd (after #330) · ~10m", "Queued · after #n, stacked" or "Stepped aside:
  <reason>; tries again at its turn".
- **ETA**: the median of the repo's last 10 completed turns (`BoardState.merge_turn_seconds`) × the turns ahead, plus
  what remains of the current turn. It is hidden until there are 3 turns of history and shown as "~10m" or "~1h 20m".
- **The "Merge queue" strip** above the board (shown while the line is not empty): the line in order with number,
  title, the current step of #1 and the ETA; tapping a PR scrolls to its card. On mobile it collapses to one line
  ("Merge queue: 4 · #330 in CI 4m") that expands on tap.
- **The merge dialog** lists the same line, and the PRs that can't merge yet with their reasons.
- **The Merge column.** The column before Failed is always titled **Merge** (on every board, not only with Prod verify).
  Its cards are in three groups, server side (`BoardCard.merge_group`, `board.py`) and in the web `sortCards`:
  **In line** (`line`), ordered by `merge_pos` with the PR in turn first; **Can't merge yet** (`blocked`), the PRs that fail
  a gate, each with its reason in `merge_gate` ("Needs your review", "Draft", "Checks failing on the PR", "Waiting for CI",
  "Conflict with main", ...; from the merge decision, `_decide`); and **Merged**, by date. The group titles show once the column
  has more than one group.
  **The `Draft` gate (#634).** A draft PR on a `mifal/issue-N` branch whose latest run **succeeded** is never deliberate: the
  merge manager marks it ready itself (`_decide(..., own_succeeded=True)`, three tries over about 20 s, `github/undraft.py`) and
  records the run event "Marked PR #N ready (the Done step could not)"; the PR then goes on through the gates. Drafts of
  running, failed or cancelled runs, and PRs that are not mifal's, are left alone. When the tries fail, the gate stays `Draft`
  with the reason, and the card has a **Mark ready** button (`POST /issues/{n}/mark-ready`, the same retrying path).
  **Reordering the line.** On desktop, drag a card inside the line; on a phone (no drag) use the card's overflow menu:
  **Move up**, **Move down**, **Move to top of line**. Both send `POST /issues/{n}/move {to: "merge", workflow, before}`
  (`before` = the card it goes ahead of, none = the end), and the server renumbers `merge_pos` 1, 2, 3, ... of that line
  (`merge_manager.line_move`). Rules: the card in turn can't move and nothing goes above it; a sub-ticket can't go above its
  base PR (nor a base PR below its sub-ticket); a card that left the line meanwhile is `409 stale`. The web applies the same
  rules for instant feedback (`lineMovePlan`) and the server stays authoritative.
- The card's merge badge: `In progress` (spinner, only the card holding the turn), `Queued · #k` or `Queued · after #N` (waiting, no spinner), then `Merged`, an amber `Waiting for CI` (the stage hit its ceiling with checks still running; the tooltip says which check; no comment, no Retry merge needed) or `Merge failed` (a failed card also shows a **Retry merge** action). The badge's tooltip is the stage's
  latest line (`BoardCard.merge_detail`), for example the failed test output.
- A failed stage also comments on the issue ("mifal could not merge PR #N ... Resolve it by hand, then press Retry merge on the card (or Start merging) on the
  board"). That comment is the notification.
- The stage record per task is in the `merge_stages` table (see "Where the merge state lives"): status, PR head, steps,
  detail, category, cost and `n`. The board shows the task's **latest stage**; every stage keeps its row.
  A stage that was running when the server stopped is marked failed on the next start (`interrupt_stages`), with `category: "error"` and `cause: "restart"`.
  The minute tick retries such a stage **once per PR head** (`auto_retried_head`); the new stage's first step is
  "Retry after restart". A second interruption on the same head waits for a person (Retry merge on the card). Start-up
  also aborts a rebase the stage left in its worktree (`git rebase --abort`) so the retry starts clean.
  A rebase that had **finished** (stopped during Tests, a Fix round or before the Push) leaves unpushed commits on the
  local branch. The stage records them in `.mifal/runtime/<ticket>/merge/own-rebase.json` (`branch`, `from` = the PR
  head the rebase started from, `shas` = the rebased head and the head after each "Fix after rebase" commit; cleared
  after the push). When the local branch differs from the PR, the retry drops it, with `git reset --hard origin/<branch>`, only if `from` is
  still the PR head and the local head is one of `shas`. The dropped sha is named in the Rebase step ("Dropped an
  unpushed rebase of this stage (248e559)") and kept under `refs/mifal/replaced/<ticket>-<sha7>`. Anything else (a
  commit the stage did not make, one on top of a recorded head, a PR head that moved) still fails with "The local
  branch … differs from the PR on GitHub. Resolve it by hand." and nothing is reset.
- **Every stage is also a file**: `.mifal/runtime/<ticket>/merge/stages/<n>.json` (`n` counts from 1, one more than the
  highest file when a stage starts). It holds `n`, `status`, `pr`, `head`, `category`, `detail`, `cost_usd`, `tokens`
  (the Coder's conflict rounds), `started_at`, `finished_at`, `run_seq` (the run that made the PR), the `steps` and
  `resolve_dirs` (`merge/resolve-<k>` and `merge/fix-<k>`, the Coder's round `k`, whose `trace.jsonl` the run page can open). A retry adds a
  new file and keeps the failed one. `interrupt_stages` closes the file of a running stage as failed too, with its
  running steps. The files are written atomically (`merge_manager.write_stage_file`) and read by
  `merge_manager.list_stages`; an unreadable file is skipped with a log warning. Stages saved before this change have no
  file.
- Every step has `name`, `status` (`running`, `succeeded`, `failed`, `skipped`), `detail`, `started_at` and `finished_at`
  (null while it runs), like a run step. The steps are Rebase, Resolve conflict (Coder, one step for all rounds, only
  when there is a conflict), Tests, Fix after rebase (Coder, only after a test failure on a rebased branch), Push, Checks and Merge (plus Review and Verify when they happen). A re-rebase repeats
  Rebase, Resolve conflict, Tests and Push with a ` (n)` suffix, e.g. `Rebase (2): main moved, #184 merged`.
  The Tests step also has `slot_wait_ms` (the wait for a check slot), `load_start`, `load_end` (the 1-minute load
  average) and `cpus`; "Where the time goes" in `docs/dashboard.md` reads them.
- The **dashboard** draws each stage after its run and counts its cost (`docs/dashboard.md`). The **run page** of the run
  whose PR the stage merges has a Merge section with every stage of that PR, also failed and retried ones
  (`RunDetail.merge_stages`; `GET /runs/{ticket}/{seq}/merge/{n}/resolve/{k}/trace` and `.../fix/{k}/trace` serve a round's trace).

## On the run page

The merge is a stage of the run (`web/src/features/runs`), not only a section at the bottom:

- **Header status.** A succeeded run with a PR reads "Succeeded · merging", "Succeeded · needs your review",
  "Succeeded · merge failed" (or another waiting state in plain words, such as "waiting for CI") or "Merged". It
  follows the board card (`merge_state`) and refreshes on every `board` event, with no reload. A failed merge shows the
  one-line summary of #221 under the status and **Retry merge** next to "Send back to Coder", without scrolling. With
  merging off, with no PR, or on an old record with no merge data, the header shows the run status alone.
- **Flow strip.** After Done: **Merge** (waiting, running, done, failed, needs your review, not needed) and, when the
  workflow has a Prod verify node, **Prod verify** (from the card's verify run). A click scrolls to the Merge section.
- **Run story.** The last sentence tells the merge state ("Opened PR #201, but the merge failed: <summary>.") and links
  to the Merge section.

## After a failed merge

When a stage fails and a plain retry would fail the same way (for example the tests failed after a rebase), do not reset
and redo the run. Use **Send back to Coder** (on the card next to Retry merge, in the card's menu, or on the run page):
write what should change (the dialog starts the note with the failure summary). mifal starts a `feedback` run on the same
branch and PR; its Coder gets your note and the failed stage's text (its detail and failed steps), fixes it with new
commits, and the checks and reviewers run again. The review mark is withdrawn when it pushes, so mark the PR reviewed
again, then merge. See `docs/workflows.md` (feedback runs).

### The one-line summary, and when the card's state is cleared

When a stage ends `failed`, the server stores a `summary` beside the raw `detail` (in the stage record and in
`merge/stages/<n>.json`). `merge_summary.summarize` builds it: what failed and the key fact, at most 140 characters
("Tests failed after rebase: 5 failed in tests/test_move_rules.py", "Checks failed: test (2 failed tests)", "Conflict in
3 files", "Interrupted by a restart"). For test output it uses the runner's own summary line and the failing file names,
never a path in a temp folder. A stage saved before summaries existed falls back to the first meaningful line of its detail.

- The board card carries `merge_summary` and `merge_run_seq` (the run that owns the stage); `GET /issues/{n}` carries
  `merge_summary`. The card shows the summary (two lines at most). A merge-failed card opens the owning run at `#merge`.
  The run page shows the raw detail in a wrapping `<pre>` with a maximum height.
- A merging card shows what it waits for, in text ("Waiting for CI: test · 6m", "Rebasing"). A card that waits for its
  turn shows "In line · 2nd (after #204)", recomputed on every board build from the current line, so it follows the queue
  when the holder merges, fails, is cancelled or steps aside for a red base. "Mark reviewed" is not offered while the task is merging.
- **Cleared when a new run starts.** `Engine.create_run` (issue and feedback runs) clears the task's merge state, stage
  record, unless the PR was merged. The board also ignores a stage whose `run_seq` is older than the
  card's latest run. The stage files stay: the earlier stage is still on the page of the run it belongs to.

## Retries

A failed stage on a PR head is started again only when something changed, or when a person asks for it (it would
otherwise fail the same way, and the Coder costs money). One stage runs per task at a time.

- **Retry merge** (on every card whose merge state is `merge_failed` or `sha_mismatch`, next to the failure text, and in
  the card's overflow menu on mobile) calls the merge API with that task's number only. It always starts a new stage and
  shows the outcome in a toast; the card shows Merging while it runs. On a card whose CI is red on the same head, with
  automatic CI recovery on and the one rerun of that head still unused, it starts a stage that reruns the failed jobs
  (the outcome is `merging`). When the rerun is used up, or recovery is off, the outcome stays `checks` ("CI failed:
  test."), with a note that the failed jobs were already rerun on this commit.
- **Start merging** (the dialog, all tasks) retries a task whose stage failed on the same head when either holds:
  - the failure was `checks` or `timeout` and GitHub's checks on that head are now all green (a rerun passed);
  - a check run on that head finished after the stage failed.
  A task that fails again is not retried in the same press. A skipped task says why instead of repeating "Merge
  failed", for example "Not retried: failed on this commit (the tests for the changed files failed after the rebase);
  nothing changed since." While checks are red or pending the gate answers first ("CI failed: test.").
- **The minute tick** retries a stage that failed on `checks` or `timeout` once the checks on the same head are green.
  That is at most one automatic retry per head (`auto_retried_head` in the stage record), and the stage's first step is
  "Retry after checks passed". Dialog retries are named "Retry after checks passed" or "Retry after new checks", a card
  retry "Retry merge".
- **Waiting for CI.** A stage that reaches the ceiling while checks still run on GitHub is a wait, not a failure: the
  card shows an amber **Waiting for CI** (the stage record has `waiting: true`, category `timeout`), the issue gets no
  "could not merge" comment, and the tick's retry above merges it once the checks are green. If they then fail, the
  normal `checks` path applies (CI recovery, then the failure comment).
- **GitHub did not answer.** A stage that failed with `error` because GitHub kept failing (`cause: "github"` in the
  stage record) is also retried once per head by the tick, "Retry after GitHub error", with no check requirement.
- **Interrupted by a restart.** A stage closed by `interrupt_stages` (`cause: "restart"`) is retried once per head by the tick, "Retry after restart", with no check requirement.
- A new commit on the PR starts fresh in every case.

The old "wait for running checks" switch is gone from the UI and the stored `wait_for_checks` rule is ignored: the stage always waits for the required checks, as long as `checks_max_wait_min` (merge rules form: Longest wait for checks) allows.

## Red CI: reruns and triage

When the required checks fail, the stage looks at **why** before it gives up (`merge_ci.py`, `docs/flaky-tests.md`). It
reads the JUnit report of the run (artifact `server-junit`) and falls back to the log of the failed jobs.

- **No test failed** (lint or typecheck, a lost runner, a timeout, a dependency install failure): the stage reruns the
  failed jobs once per head through the GitHub API (`POST /repos/{o}/{r}/actions/runs/{id}/rerun-failed-jobs`). The step
  reads "Rerunning failed jobs (1 of 1)" and the stage keeps waiting. A second failure on the same head fails the stage
  as before.
  - **The rerun waits for the whole run.** GitHub refuses to rerun failed jobs while other jobs of the same workflow
    run still run (HTTP 403 "This workflow is already running"). So when a job fails and another required job is still
    queued or running, the stage waits first. The step reads "Waiting for the other CI jobs before a rerun" and names the
    running jobs; the wait counts as progress for the idle timeout (the `checks_max_wait_min` ceiling still applies) and
    does not use up the rerun. Once the run has completed, the failed jobs are rerun. If GitHub still answers 403
    "already running", that is a wait too, not a failure; any other 403 fails the stage as before. A job that fails
    again after the rerun follows the normal path (a failing test goes back to the Coder, otherwise the stage fails).
- **A failing test job waits for the other test jobs (#849).** Before a failing test goes to the Coder, the stage waits
  until every test job of the run on that head has finished (`server (1..4)`, `web (1)`; not the aggregate `test` job, and
  not `lint`, `typecheck`, `build`, `changes` or the optional jobs). The step reads "CI failed in web (1); waiting for
  server (1..4) before sending to the Coder". The wait counts as progress; the `checks_max_wait_min` ceiling still applies
  and steps the turn aside. Then **one** feedback run lists the failing tests of all jobs: the JUnit report (the server
  shards) plus the tests named in the failed jobs' log (a vitest job has no JUnit). So the Coder is not sent back once
  per job, and a push does not cancel jobs that still ran.
- **A test failed even after its in-job retry** (no whole-job rerun, it would only repeat the failure). The test ids, the
  job, the run URL and a log excerpt (at most 2 KB) are saved on the stage record (`ci`):
  - a failing test that **maps to the PR's changed files** (`runtime/targeted_tests.py`: the changed tests, tests that
    import a changed module, `test_<name>.py`) starts **one automatic feedback run per head** (kind `checks`) with the test
    ids and the excerpt. The stage ends as "CI failed: sent back to the Coder", and the Coder's new commit starts a new
    stage after the run;
  - a failing test that is **not mapped** fails the stage as "CI failed on tests this PR does not touch: <ids>" with a
    single comment on the issue (once per head). A person decides. It is not recorded as a flake, because it was not seen
    to pass on the same commit.
- **Limits.** Per PR head: one whole-job rerun and one feedback run. The merge rules' **Fix red CI automatically** switch
  turns both off (the stage then fails as before). The card's merge tooltip shows the rerun and the triage.
- Flakes are recorded whatever the outcome, green runs included ("Retried and passed (recorded as flaky)" on the Checks
  step).

### What the GitHub CI node leaves to the stage

A run that has a GitHub CI node enters the line with its checks already green (docs/ci.md, "CI is part of the run"). The
stage still has its own CI recovery, for CI that turns red after **its** rebase (main moved). The merge manager follows one
extra rule: a card whose last run's CI step passed on the PR head is not shown as "Checks not passing" while that head's
checks are being run again (a re-run); a head that is simply red keeps the outcome it has today.


## Red main: merging pauses

CI also runs on every push to `main` (`docs/ci.md`). mifal reads the checks on the head commit of the base branch (the
repo's default branch) with the same counted checks as for a PR head (`base_health.py`; the optional `quarantine` and `stability` jobs are ignored, and so are the checks of any workflow run started by `schedule` or
`workflow_dispatch`, such as the nightly Flake hunt: it attaches to the head commit but never gates it).
The state is **green**, **running**, **red** or **none** (the repo has no CI).

- **Pause.** While the latest result is red, nothing merges into that base, by any path: the minute tick, Start merging,
  Retry merge and the stage's final merge all stop at the same gate. A task without a stage gets the outcome `base_red`
  and no stage starts; the cards stay in the line with their places, and no new turn starts for any of them. A stage
  that already runs **waits** ("Paused: main is red"): the wait timer does not run (its ceiling and idle limit move
  forward by the wait), it keeps its turn, and it never fails because of the pause.
- **No pause** while the checks on `main` are running or when there are none. One exception, stated as an assumption:
  while the rerun mifal started for a red commit is still running, merging stays paused (otherwise merges would slip
  through during the rerun). A failed GitHub read never pauses.
- **Reruns of a completed run only.** When **Fix red CI automatically** (`auto_ci_recovery`) is on, the failed jobs are
  rerun up to `base_rerun_limit` times per base commit (default 2, 0 to 3; the first rerun of a timing race can fail the
  same way). While any counted check of the head is still pending, nothing is called and nothing is counted: GitHub
  refuses a rerun with `HTTP 403 ... already running`. A rerun counts only when GitHub accepted it; "already running"
  is tried again on the next tick, any other GitHub error up to 3 times, then mifal gives up and says so (below).
  Before a rerun mifal reads what failed (the `server-junit` report, else the failed jobs' log, like a PR's recovery)
  and stores the test ids with the commit.
- **Green after a rerun means flake.** Every stored failing test is recorded in the flaky registry (`source: main`,
  how: `rerun`; `docs/flaky-tests.md`), so the fix-ticket and quarantine rules apply.
- **Still red after the reruns.** If every failing test is a known flaky test, the pause is lifted for that commit (as
  Merge anyway does), the tests' fix ticket moves to the top of Ready and the banner says why. Otherwise merging stays
  paused and one attention item `base_red` ("main is red at abc1234: <tests>; merging is paused") appears with Re-run
  failed jobs and Merge anyway. It goes to Telegram once per commit (`notify_base_red`, on by default).
- **Per base.** Only PRs whose base is the red branch wait; a PR into another base merges.
- **Resume** happens by itself when a newer base commit is green or the rerun passed.
- **Merge anyway** on the banner lifts the pause for that base commit only, after a confirmation (`POST
  /workflows/{id}/base-health/override`). **Re-run failed jobs** (`POST /workflows/{id}/base-health/rerun`) reruns once
  more past the limit. A newer red commit pauses again.
- **Where it shows.** The board API carries `base_health` (the web never calls GitHub). Every board that merges into the
  base shows the banner "Merging is paused: `test` failed on main (abc1234)", a link to the run and Merge anyway, on
  desktop and phone. Cards say "Paused: main is red". The snapshot refreshes with the minute tick and the stage's polls.

## Stacked PRs

A PR stacked on another sub-ticket's PR (docs/workflows.md, "Stacked umbrellas") is merged bottom-up. The merge manager does not start a stage for it while its base PR is open: the card shows `after #n, stacked`, or `Blocker #n failed: the stack is paused`. A stacked card is skipped when the line picks its next turn and keeps its `merge_pos`, so the next card goes while it waits in place. When the base PR merged, mifal rebases the branch `--onto origin/<base> <old blocker head>`, pushes it, retargets the PR to the base branch and clears `stack_on` (the stack tick, once a minute and after a run or stage ends). From then on it is a normal PR: the stage, `_decide` and the merge rules apply as always. When a merge stage pushes a rebased blocker branch, the PRs stacked on it are restacked by the same tick.

## Conflicts

The merge stage resolves conflicts itself. A `conflict` feedback run exists only for a restack (docs/workflows.md, "Stacked umbrellas").

## Risk from the diff

The risk level that decides whether a PR merges with no person looking is set by the Planner before any code exists,
from the issue text. A crafted issue can talk its way to `low`. So mifal scores the risk again from the diff, with rules
per repo (`risk_diff.py`), and the **effective level is the stricter of the Planner's and the diff's** (low < medium <
high; a run with no Planner level counts as high, as before).

**When it is scored.** When a run delivers (against its base), and again after a merge stage pushes a commit in which
the Coder wrote part of the head (a conflict resolution or a fix round). A rebase with no Coder change does not change
the PR's content, so it is not scored again. The run stores the result (`risk_diff` in `run.json`, with the per-file
facts) next to the Planner's level. The `mifal:risk:*` label, the card, the run page and the PR text show the effective
level and why: "High: touches `.github/workflows/ci.yml` (rule). The Planner said medium."

**What it looks at.** The level is the strictest of everything that matches:

- the repo's path rules, an ordered list of `glob → level` (`**` matches any folders). Starting values:
  `.github/workflows/**` → high; dependency manifests and lockfiles (`package.json`, `package-lock.json`,
  `pnpm-lock.yaml`, `yarn.lock`, `pyproject.toml`, `uv.lock`, `requirements*.txt`, `Cargo.toml`, `Cargo.lock`, `go.mod`,
  `go.sum`, `Gemfile`, `Gemfile.lock`) → medium;
- the changed lines (added plus deleted; generated files and lockfiles such as `*.lock`, `dist/**`, `*.min.*` and
  `*.snap` are not counted): more than 800 → medium, more than 2,000 → high (both editable);
- flags that are always on: a migration (the Planner's `migration` flag, or a path under `migrations/`,
  `alembic/versions/` or `db/migrate/`) → high; a deleted test file → medium.

**The mode** (per repo, the `risk_rules` setting; the default is `observe`):

| Mode | Diff risk | Merge rules use |
|---|---|---|
| `off` | not computed | the Planner's level |
| `observe` | computed, stored and shown | the Planner's level: no merge decision changes |
| `enforce` | computed, stored and shown | the effective level: a PR that maps to `review` waits for a review mark |

The merge manager, the merge stage (after a re-score) and the attention list all use the same level. The label follows
the effective level in `observe` and `enforce`. Which levels merge automatically stays the board's merge rules
(`levels`).

**Repo Settings → Merge** holds the mode, the rules (add, reorder, remove), the two size thresholds and the view "What
these rules would have done": the PRs merged in the last 30 days with the Planner's level, the diff level and its
reason, and whether each would have waited for a review mark, with a total ("7 of 31 merges would have waited"). It
scores again on every edit, before the edit is saved (`POST /api/repos/{repo}/risk-rules/preview`), from the facts the
runs stored, with no GitHub call. For PRs merged before the diff was stored it offers "Read from GitHub": the file lists
of at most 100 PRs, kept on the run so the next view makes no call. Use observe to tune the thresholds, then switch to
enforce.

API: `GET/PUT /api/repos/{repo}/risk-rules` (422 on an empty glob, a leading `/`, a backslash, more than 100 rules or a
medium threshold above the high one).

## Integration branches (issue #830)

An umbrella that runs as one (docs/workflows.md, "Run as one") merges its sub-PRs into `mifal/umbrella-N`. The merge line is per base branch, so such a PR has its own line and the stage (rebase, checks, merge) works unchanged. Only the gates differ for a PR whose base is an integration branch: it merges **automatically** once CI is green (its reviews passed when its run succeeded), with no review mark, no risk rule, no safety-net or autonomy hold. After the merge there is **no prod verify and no "done" bookkeeping**: the sub-ticket stays open and nothing is deployed. The **final PR** (head `mifal/umbrella-N`, base the base branch) goes through the normal gates and line, so CI, the risk rules, the mark and the autonomy hold apply to it. It joins the line through the umbrella's final `review` run: while the umbrella is in its `merging` phase the board takes that run (the one whose PR is the final PR) as the umbrella card's run, which the merge line reads like any card's run (risk = the highest of the sub-tickets). The card shows the merge state (train position, CI, needs mark, conflict). Review reruns of normal tickets still change nothing about their card. A red CI on it starts a feedback run of the umbrella ticket (its Coder works on the integration branch) with the inspector's guess at the sub-ticket that caused it in the failure text.

**Autonomous umbrellas** (#1526): a work ticket's PR into the shared branch does not wait for GitHub's checks (docs/autonomous-umbrella.md): `unstable` (checks running or failed) counts as mergeable, the CI gate is not read, and the Checks step says "Not waited for: all tests run at the gate". Its tests still run after a rebase, also with `merge_tests: ci`, because nothing else tests it before the gate: first the commands of the umbrella's `tests` list that match the changed files, then the picked tests, and the repo's whole test command when the command cannot be narrowed (it is not skipped as "GitHub runs the rest"). A draft, a conflict, a branch behind, a replaced head, a commit that was not verified, and a GitHub branch rule (`blocked`) stop it as always. The final PR still waits for CI.

Merging a sub-PR waits for green CI, so the repo's `pull_request` workflows must run for `mifal/umbrella-*` (for example `branches: [main, 'mifal/umbrella-*']`). Otherwise no checks ever start: mifal warns when "Run as one" is proposed, and the CI step fails fast with the reason (an environment failure) instead of waiting for `checks_max_wait_min`.


**Autonomous umbrella (#1527).** In an autonomous umbrella (`docs/autonomous-umbrella.md`) the contract tests of other tickets are red until those tickets are done. When CI fails only on those, the `ci` step counts the head as green, and `CiRecovery.on_failed` never sends the failure to the Coder. For a sub-PR into the umbrella branch (read from one run's JUnit report, every failing check a test job of it) it answers `excused` and the PR may merge; in any other case it raises `checks_unmapped` and the PR waits.

## Safety notes

- **Replaced heads:** when a run's push replaces the head of an open PR with a commit that does not build on it (the
  PR's previous head is not an ancestor of the new head), the run stores `replaced` (`pr`, `old_head`, `new_head`,
  `ref`) in `run.json`. The merge manager treats such a PR as `review` whatever the risk level, and the card says "PR #N
  was replaced by run S: review before merging". A person's review mark still lets it merge. The merge stage gate uses
  the same decision, so it is covered too. The old head is kept at `refs/mifal/replaced/<n>-<seq>` when the run reset
  the branch itself (docs/phase2.md).

- After a rebase the review mark moves to the new head only when no conflict had to be resolved. If the Coder edited files
  to resolve a conflict, the mark is withdrawn and a person reviews the new commit before the stage can merge.
- The stage merges only the commit it pushed (GitHub rejects the merge if the head moved) and refuses to start while a
  run of the same task is queued or running (they share the worktree).
- The targeted tests run the PR's code on the host with the repo's allowed env, like the normal Tests step.
- **Verified commit:** when a run delivers, it stores `git rev-parse HEAD` of its worktree as `verified_sha` in
  `run.json`. After the stage rebases and its targeted tests pass, it pushes and stores the new head as `verified_sha`,
  so the rebased commit is the verified one. Before merging, the merge manager compares the PR head with the run's
  `verified_sha`. A different head is not merged: the stage ends as `sha_mismatch` ("Commit mismatch", red on the card)
  with the detail "PR head X does not match the verified commit Y; manual intervention needed." One comment on the
  issue asks a person to re-run the task or merge by hand (once per head commit, the `merge_notices` table); the stage adds
  no second comment. The failed merge is the refusal plus that comment; mifal posts no commit status to GitHub. The
  merge call also sends the head as `sha`, so GitHub refuses (HTTP 409, reported the same way) if the head moves during
  the merge. Runs from before this field have no `verified_sha` and merge as before.

## Global defaults for new boards (#1187)

Who and what may auto-merge is asked once, at install (`scripts/install.sh`, or the install guide in chat), and saved
in the global settings (`merge_manager`, `merge_default_auto`, `merge_default_authors` in `~/.mifal/mifal.db`).
`mifal merge defaults [--on|--off] [--auto low|low,medium|all|none] [--author LOGIN ...] [--dry-run] [--json]`
reads and writes them with no running server; with no flags it prints what applies. The recommended answer is low
and medium risk, and only the installer's own tickets (their `gh` login).

- `merge_manager.get_rules` uses `merge_default_auto` for the levels of a board that saved no rules (never set: low
  `auto`, medium and high `review`). A board's saved rules win, level by level.
- It uses `merge_default_authors` for `auto_authors` the board never saved. With none set, the default is the cached
  GitHub account mifal runs as, as before. Saved global authors also apply before the first GitHub sync, when that
  account is not known yet.
- The Merge settings of a board (UI or `PUT /workflows/{id}/merge-rules`) save rules of their own for that board; after
  that, changing the global defaults does not change it. The global switch (`merge_manager`) is not per board.
- `mifal repo add` prints one line with what applies to the new repo's boards. It does not ask.

## Where the merge state lives

The merge state is in the repo database, in tables keyed by ticket, run and commit (`server/src/mifal/merge_store.py`
is the only module that reads or writes them). Each write is one row, so two stages writing at the same time do not
lose each other's rows.

| Table | Key | What |
|---|---|---|
| `merge_marks` | ticket, run, PR, head commit | The person's review mark, who and when. A mark on commit A does not hold on commit B. A clean rebase moves the mark to the new head; a rebase where the Coder resolved conflicts withdraws it. |
| `merge_stages` | ticket, `n` | One row per merge stage, kept as history: run, PR, head, status, category, cause, summary, detail, start and end, the file `merge/stages/<n>.json`, and the live record the card shows. A stage that is queued and has no file yet has `n` 0. |
| `merge_outcomes` | ticket, run, PR, head | The latest decision: merging, needs review, merge failed, merged, ... with its detail. |
| `merge_ci_recovery` | ticket, head | The rerun and the feedback run CI recovery used on that head. |
| `merge_notices` | ticket, head | The mismatch notice was posted for that head (once per head). |

**A new run starts clean.** The card shows only the outcomes of the task's current run (a `merged` one stays). Marks
and CI recovery belong to a commit, so a new run or a new head does not inherit them. A new run also clears the card's
latest-stage view; the stage rows stay as history.

**Migration.** Releases before #247 kept this in five JSON values of the `settings` table: `merge_reviewed`,
`merge_state`, `merge_stage`, `merge_sha_notified` and `ci_recovery`. At start-up, before interrupted stages are
handled, the engine copies them into the tables and deletes the keys. It first writes
`merge-state-backup-<UTC time>.json` in the repo's mifal folder, with the raw values. If that file cannot be written,
nothing is changed. With none of the keys left it does nothing, so it runs once. A stage that was `running` when the
server stopped is failed with cause `restart` as usual.

**Restore (downgrade).** Only for the release before #247, which reads the blobs:

1. Stop the service (unload the `com.mifal.ui` launchd job, or stop `mifal`).
2. For each key in the backup file, write it back into the database, as the JSON text of its value:
   `INSERT OR REPLACE INTO settings (key, value_json) VALUES ('merge_state', '<JSON, quotes doubled>');` (with `sqlite3`).
   The backup is `{"<key>": <value>, ...}`.
3. Empty the new tables, or the next start of a newer release has both:
   `DELETE FROM merge_marks; DELETE FROM merge_stages; DELETE FROM merge_outcomes; DELETE FROM merge_ci_recovery; DELETE FROM merge_notices;`
4. Start the older release. What happened after the migration (new marks, stages and outcomes) is lost: the older
   release has nowhere to keep the history.

## Autonomy: the decision hold

At autonomy level 3 a plan with a `high` risk decision holds the merge until the owner approves the decisions (the card
says "Waiting for your approval of N high-risk decisions"). See [autonomy.md](autonomy.md).
