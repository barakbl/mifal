# Merge conflicts: the auto-merger resolves them

When the merge manager's minute tick finds a task's PR in conflict with its base branch, it starts a **conflict run**.
The manual "Merge" action in the UI only reports the conflict; it never starts a run.

- A conflict run is a feedback run (`FeedbackRef.kind = "conflict"`). It starts at the workflow's `feedback_target`
  (the Coder) on the PR branch. Before the Coder starts, the executor runs `git merge origin/<base>` and leaves any
  conflict markers in the worktree. The Coder brief lists the conflicted files.
- The Coder's `done` edge leads to Lint, Typecheck, Tests and the reviews, so the result is verified again. The run
  pushes to the same PR and comments on it. The board shows the outcome `resolving` meanwhile.
- **Hold:** while a conflict run is active, or its PR is not merged yet, fresh queued issue runs do not start (so they
  open no PRs that could conflict in turn). Feedback runs, resumes and runs that already started are not held. It
  applies to every queued task of the repo, not only those touching the same files. The hold lives in the `settings`
  table (`merge_conflict`). Only one conflict is resolved at a time.
- **Release:** the hold ends when the PR is merged or closed, when the conflict run fails or is cancelled, or when the
  merge manager is turned off. Queued tasks then continue as usual.
- **Cannot resolve:** the run fails like any failed run and a person takes over. Each PR head gets one automatic
  attempt (`merge_conflict_tries`), so there is no retry loop.
- **Verified commit:** when a run delivers, it stores `git rev-parse HEAD` of its worktree as `verified_sha` in
  `run.json`. A conflict run delivers too, so its `verified_sha` is recalculated after the base was merged in. Before
  merging, the merge manager compares the PR head with the latest run's `verified_sha`. A different head is not merged:
  the outcome is `sha_mismatch` (shown red on the card) and one comment on the issue asks for manual intervention (once
  per head commit, `merge_sha_notified`). The merge call also sends the head as `sha`, so GitHub itself refuses (HTTP
  409, reported the same way) if the head moves during the merge. Runs from before this field have no
  `verified_sha` and merge as before.
