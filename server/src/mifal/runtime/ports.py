"""Adapter contracts between the engine and the outside world (docs/phase2.md §4–7, §16).

Real implementations:      mifal.github.gh.GhCliGitHub, mifal.vcs.git.GitCli,
                           mifal.runtime.agent_sdk.SdkAgentRunner, mifal.runtime.checks_runner.ScriptCheckRunner
Fakes for tests / e2e:     mifal.github.fake.FakeGitHub, mifal.runtime.agent_fake.FakeAgentRunner
The engine builds them with mifal.runtime.build.build_ports(project).

GitHub and Git are synchronous (subprocess based); the engine calls them via asyncio.to_thread.
AgentRunner and CheckRunner are async and must honour cancellation (asyncio.CancelledError).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from ..schemas import AgentRole, CheckRunResult, TokenUsage, TraceEntry

# --------------------------------------------------------------------------------------------
# GitHub
# --------------------------------------------------------------------------------------------


class GitHubError(RuntimeError):
    """Any failure talking to GitHub (gh missing, not authenticated, API error)."""


class GitHubGraphQLError(GitHubError):
    """GraphQL answered 200 with an `errors` list (often a transient server-side failure)."""


class GitHubRateLimited(GitHubError):
    """GitHub refused the request because the API rate limit is used up.

    `reset_at` is when the hourly REST quota refills (None: unknown, or a secondary limit that clears in a minute).
    """

    def __init__(self, message: str, reset_at: datetime | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


_TRANSIENT_RE = re.compile(r"timed out|GitHub request failed|HTTP 5\d\d\b", re.IGNORECASE)


def is_transient(exc: BaseException) -> bool:
    """A GitHub failure that may pass on its own: a timeout, a dropped connection or a 5xx. A rate limit, a missing login
    (401), 403, 404 and 422 will not heal by asking again, so they are not transient."""
    if isinstance(exc, GitHubRateLimited) or not isinstance(exc, GitHubError):
        return False
    return _TRANSIENT_RE.search(str(exc)) is not None


class RepoInfo(BaseModel):
    owner: str
    name: str
    default_branch: str = "main"
    viewer_login: str | None = None
    url: str = ""
    visibility: str | None = None  # phase 6: "public" | "private" | "internal" (None = unknown)

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.name}"


class GhComment(BaseModel):
    id: int
    author: str | None = None
    body: str = ""
    created_at: str = ""
    updated_at: str = ""


class GhIssue(BaseModel):
    number: int
    title: str
    body: str = ""
    state: Literal["open", "closed"] = "open"
    url: str = ""
    author: str | None = None
    labels: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)
    comments_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    #: GitHub's `issue_dependencies_summary.total_blocked_by` (open and closed blockers alike)
    blocked_by_total: int = 0
    #: why a closed issue was closed: "completed" | "not_planned" (None = open, or the adapter does not say)
    state_reason: str | None = None
    #: GitHub's `sub_issues_summary.total` (open and closed sub-issues alike)
    sub_issues_total: int = 0


class GhSubIssue(BaseModel):
    """One sub-issue of an umbrella issue (GitHub sub-issues), in the umbrella's order."""

    number: int
    state: Literal["open", "closed"] = "open"
    state_reason: str | None = None
    url: str = ""
    title: str = ""


class GhBlocker(BaseModel):
    """One issue that blocks another (GitHub issue dependencies, possibly in another repo)."""

    repo: str  # owner/name
    number: int
    state: Literal["open", "closed"] = "open"
    url: str = ""
    title: str = ""


class GhIssueDetail(GhIssue):
    comments: list[GhComment] = Field(default_factory=list)  # oldest first


class GhPr(BaseModel):
    number: int
    url: str = ""
    state: Literal["open", "closed", "merged"] = "open"
    #: when GitHub merged it (None = not merged, or the adapter does not say)
    merged_at: str | None = None
    #: the commit the merge made on the base branch (what Prod verify deploys); "" = not merged, or not reported
    merge_commit_sha: str = ""
    head: str  # branch name
    base: str
    title: str = ""
    body: str = ""
    #: the commit the PR's branch points at (a review mark is tied to it)
    head_sha: str = ""
    #: a draft PR (the `ci` step opens it so; Done marks it ready)
    draft: bool = False
    #: GitHub's `updated_at`; it changes when the PR gets a review, comment or push ("" = the adapter does not say)
    updated_at: str = ""
    #: only set by `get_pr`: None = GitHub is still computing it
    mergeable: bool | None = None
    #: only set by `get_pr`: clean | dirty (conflicts) | blocked | behind | unstable | draft | has_hooks | unknown
    mergeable_state: str = ""


class GhCheck(BaseModel):
    """One CI check on a commit: a check run or a commit status."""

    name: str
    state: Literal["pending", "success", "failure"]
    url: str = ""
    completed_at: str = ""  # ISO time the run finished (or the status last changed); "" while it is pending or unknown
    started_at: str = ""  # ISO time the check run started (the job's time is `completed_at - started_at`); "" for a status or unknown


class GhWorkflowRun(BaseModel):
    """One finished run of a workflow file (the nightly flake hunt)."""

    id: int
    head_sha: str
    url: str = ""
    conclusion: str = ""  # success | failure | cancelled | ...


class GhReview(BaseModel):
    id: int
    author: str | None = None
    state: str  # APPROVED | CHANGES_REQUESTED | COMMENTED | DISMISSED | PENDING
    body: str = ""
    submitted_at: str = ""
    commit_id: str = ""  # the head commit the review was made on


class GhReviewComment(BaseModel):
    id: int
    review_id: int | None = None
    author: str | None = None
    path: str = ""
    line: int | None = None
    body: str = ""


class GhTreeEntry(BaseModel):
    """One entry of a recursive git tree. `mode` 120000 is a symlink, 160000 a submodule."""

    path: str
    type: Literal["blob", "tree", "commit"] = "blob"
    mode: str = "100644"
    sha: str = ""
    size: int = 0


LabelSpec = tuple[str, str, str]  # (name, color hex without '#', description)


@runtime_checkable
class GitHub(Protocol):
    def repo(self) -> RepoInfo: ...

    def list_open_issues(self, limit: int = 200) -> list[GhIssue]:
        """Open issues only (pull requests excluded), newest first."""
        ...

    def get_issue(self, number: int) -> GhIssueDetail: ...

    def list_blocked_by(self, number: int) -> list[GhBlocker]:
        """Issues that block `number` (GitHub "blocked by"), with their current state; may include closed ones."""
        ...

    def add_blocked_by(self, number: int, blocker: int) -> None:
        """Mark `number` as blocked by the same-repo issue `blocker` (an existing link is not an error)."""
        ...

    def list_sub_issues(self, number: int) -> list[GhSubIssue]:
        """The sub-issues of `number` in their order, open and closed."""
        ...

    def add_sub_issue(self, parent: int, child: int) -> None:
        """Make the same-repo issue `child` a sub-issue of `parent` (an existing link is not an error)."""
        ...

    def parent_issue(self, number: int) -> int | None:
        """The number of the issue `number` is a sub-issue of, None when it has no parent."""
        ...

    def ensure_labels(self, labels: list[LabelSpec]) -> None:
        """Create missing labels (existing ones are left untouched)."""
        ...

    def create_issue(self, title: str, body: str, labels: list[str]) -> GhIssue:
        """Open a new issue with these labels (which must exist)."""
        ...

    def put_file(self, branch: str, path: str, data: bytes, message: str) -> str:
        """Commit `data` as `path` on `branch` (the branch is created from the default branch when missing). Returns the
        URL that shows the file in an issue (GitHub has no upload API for issue images). Raises GitHubError."""
        ...

    def list_labels(self) -> list[tuple[str, str]]:
        """Every label of the repo as (name, colour hex without `#`)."""
        ...

    def add_labels(self, number: int, labels: list[str]) -> None: ...

    def remove_labels(self, number: int, labels: list[str]) -> None:
        """Removing a label the issue does not have is not an error."""
        ...

    def create_comment(self, number: int, body: str) -> int:
        """Comment on an issue or PR; returns the comment id."""
        ...

    def update_comment(self, comment_id: int, body: str) -> None: ...

    def close_issue(self, number: int, comment: str | None = None, reason: str = "completed") -> None:
        """Phase 5: close the issue (`reason`: completed | not_planned), optionally commenting first ("Close: nothing to do")."""
        ...

    def reopen_issue(self, number: int) -> None:
        """Reopen a closed issue (the board manager's Undo of a close)."""
        ...

    def update_issue(self, number: int, title: str, body: str) -> None:
        """Replace the issue's title and body (the planner chat's "Edit ticket")."""
        ...

    def find_pr(self, head: str) -> GhPr | None:
        """Most recent PR (any state) whose head branch is `head`."""
        ...

    def closing_pr(self, number: int) -> GhPr | None:
        """The merged pull request (on any branch) that closed the issue `number`; None when none did (issue #651)."""
        ...

    def create_pr(self, head: str, base: str, title: str, body: str, draft: bool = False) -> GhPr: ...

    def mark_pr_ready(self, number: int) -> None:
        """Take a draft PR out of draft (the Done step after the `ci` step opened it as a draft, #393)."""
        ...

    def list_prs(self, head_prefix: str = "mifal/issue-", state: str = "all", limit: int = 100) -> list[GhPr]: ...

    def list_pr_files(self, number: int) -> list[str]:
        """The paths a pull request changes (issue #206: what the planner sees of tickets in flight)."""
        ...

    def list_pr_file_stats(self, number: int) -> list[tuple[str, int, int, bool]]:
        """(path, additions, deletions, removed) of every file a pull request changes (the risk from the diff)."""
        ...

    def update_pr_base(self, number: int, base: str) -> None:
        """Retarget the PR to the branch `base` (a stacked PR after its base PR merged)."""
        ...

    def update_pr_body(self, number: int, body: str) -> None:
        """Replace the PR's body (a later round refreshes the "Where to look" block)."""
        ...

    def get_pr(self, number: int) -> GhPr:
        """One PR with `mergeable` / `mergeable_state` filled in (the list endpoints leave them empty)."""
        ...

    def close_pr(self, number: int, comment: str | None = None) -> None:
        """Close the PR without merging it, optionally commenting first (#710: the person parked a run as not done)."""
        ...

    def merge_pr(self, number: int, method: str = "squash", sha: str | None = None, title: str | None = None,
                 message: str | None = None) -> None:
        """Merge the PR on GitHub (`merge` | `squash` | `rebase`); a refused merge raises GitHubError. With `sha`, GitHub
        refuses the merge when the PR head is no longer that commit. `title` becomes the squash/merge commit title
        (ignored for `rebase`, and when empty GitHub picks its own)."""
        ...

    def list_checks(self, sha: str) -> list[GhCheck]:
        """The commit's check runs and commit statuses, merged into one list (one call for the caller)."""
        ...

    def run_event(self, run_id: int) -> str:
        """The event that started the workflow run (`push`, `pull_request`, `schedule`, `workflow_dispatch`); "" when
        GitHub does not say."""
        ...

    def run_report(self, run_id: int, artifact: str) -> str | None:
        """The text of the first file in the workflow run's artifact `artifact` (the JUnit report), None when the run
        has no such artifact (docs/flaky-tests.md)."""
        ...

    def latest_run_report(self, branch: str, artifact: str, limit: int = 10) -> tuple[str, str] | None:
        """`(head_sha, text)` of artifact `artifact` from the newest successful run (push or nightly) on `branch` that has it (looks at
        the newest `limit` runs); None when none does (the test map, docs/ci.md)."""
        ...

    def list_workflow_runs(self, workflow: str, limit: int = 5) -> list[GhWorkflowRun]:
        """The newest finished runs of the workflow file `workflow` (e.g. `flake-hunt.yml`), newest first, whatever the
        event or branch (the nightly flake hunt, docs/flaky-tests.md)."""
        ...

    def failed_job_log(self, run_id: int) -> str:
        """The log of the run's failed jobs, joined; "" when there is none."""
        ...

    def rerun_failed_jobs(self, run_id: int) -> None:
        """`POST actions/runs/{run_id}/rerun-failed-jobs`: run only the jobs that failed again."""
        ...

    def list_reviews(self, pr_number: int) -> list[GhReview]: ...

    def list_review_comments(self, pr_number: int, review_id: int) -> list[GhReviewComment]: ...

    # ---- skills library: read-only repository contents (docs/skills.md) ----

    def default_branch(self) -> str:
        """The repository's default branch."""
        ...

    def get_ref_sha(self, ref: str) -> str:
        """The commit sha a branch, tag or sha resolves to; GitHubError (HTTP 404) when it does not exist."""
        ...

    def list_tree(self, sha: str) -> tuple[list[GhTreeEntry], bool]:
        """Every entry of the commit's tree, recursively, and whether GitHub truncated the listing."""
        ...

    def get_blob(self, sha: str) -> bytes:
        """The bytes of one blob."""
        ...


class FakeGitHubState(BaseModel):
    """JSON file behind FakeGitHub (MIFAL_FAKE_GITHUB). Tests seed and inspect it."""

    repo: RepoInfo = Field(
        default_factory=lambda: RepoInfo(owner="acme", name="widgets", default_branch="main",
                                         viewer_login="mifal-bot", url="https://github.com/acme/widgets")
    )
    issues: list[GhIssueDetail] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)  # name -> color
    #: issues opened on another repository (`create_issue_on`): {repo, title, body}
    outside_issues: list[dict[str, str]] = Field(default_factory=list)
    files: dict[str, str] = Field(default_factory=dict)  # `<branch>:<path>` → hex of the bytes put_file committed
    prs: list[GhPr] = Field(default_factory=list)
    reviews: dict[str, list[GhReview]] = Field(default_factory=dict)  # str(pr number) -> reviews
    review_comments: dict[str, list[GhReviewComment]] = Field(default_factory=dict)  # str(review id)
    pr_files: dict[str, list[str]] = Field(default_factory=dict)  # str(PR number) -> the files it changes
    #: str(PR number) -> [path, additions, deletions, removed] per file (`list_pr_file_stats`; falls back to `pr_files`)
    pr_file_stats: dict[str, list[list[Any]]] = Field(default_factory=dict)
    pr_comments: dict[str, list[GhComment]] = Field(default_factory=dict)  # str(pr number) -> conversation comments
    conflicts: list[int] = Field(default_factory=list)  # PR numbers with merge conflicts
    #: str(PR number) -> `get_pr` polls that still answer "not computed yet" (`mergeable` None, state `unknown`)
    mergeable_unknown: dict[str, int] = Field(default_factory=dict)
    pr_checks: dict[str, str] = Field(default_factory=dict)  # str(pr number) -> mergeable_state (default clean)
    checks: dict[str, list[GhCheck]] = Field(default_factory=dict)  # head sha -> CI checks
    run_reports: dict[str, str] = Field(default_factory=dict)  # "<run id>/<artifact>" -> report text
    run_events: dict[str, str] = Field(default_factory=dict)  # "<run id>" -> event ("push" when absent)
    branch_reports: dict[str, tuple[str, str]] = Field(default_factory=dict)  # "<branch>/<artifact>" -> (sha, text)
    workflow_runs: dict[str, list[GhWorkflowRun]] = Field(default_factory=dict)  # workflow file -> finished runs, newest first
    run_logs: dict[str, str] = Field(default_factory=dict)  # str(run id) -> failed jobs' log
    reruns: list[int] = Field(default_factory=list)  # run ids passed to rerun_failed_jobs
    rerun_error: str | None = None  # the next rerun_failed_jobs raises GitHubError(this), once
    blocked_by: dict[int, list[int]] = Field(default_factory=dict)  # issue number -> blocker numbers (same repo)
    sub_issues: dict[int, list[int]] = Field(default_factory=dict)  # umbrella number -> sub-issue numbers, in order
    #: skills library: commit sha -> {path: text}; `refs` maps a branch or tag to a commit sha; `modes` overrides a
    #: file's git mode (symlink = 120000). Empty = the built-in demo tree on `main`.
    trees: dict[str, dict[str, str]] = Field(default_factory=dict)
    refs: dict[str, str] = Field(default_factory=dict)
    modes: dict[str, dict[str, str]] = Field(default_factory=dict)
    next_id: int = 1000  # comment / review / PR id allocator
    calls: list[str] = Field(default_factory=list)  # audit log, e.g. "add_labels 7 mifal:in-progress"


# --------------------------------------------------------------------------------------------
# Git
# --------------------------------------------------------------------------------------------


class GitError(RuntimeError):
    pass


@dataclass
class WorktreeState:
    """What a worktree holds against a base commit, uncommitted and new files included (#1392)."""

    #: (path, added, deleted, old path of a rename or None), every file once, net of commits and uncommitted work
    files: list[tuple[str, int, int, str | None]] = field(default_factory=list)
    #: files not committed yet: changed (modified, deleted, renamed) and new
    changed: int = 0
    new: int = 0


@runtime_checkable
class Git(Protocol):
    """Operations on the project's repository (root = project root)."""

    def origin_repo(self) -> str | None:
        """`owner/name` parsed from `git remote get-url origin` (https or ssh), None if absent."""
        ...

    def fetch(self, branch: str) -> None: ...

    def recent_first_parent(self, ref: str, limit: int) -> list[tuple[str, str, str]]:
        """The newest `limit` first-parent commits of `ref` as (sha, committed-at ISO, subject), newest first."""
        ...

    def rev_parse(self, ref: str, cwd: Path | None = None) -> str: ...

    def save_ref(self, sha: str, ref: str) -> None:
        """Keep `sha` at `ref` locally and on origin (a new ref, so no force)."""
        ...

    def keep_ref(self, ref: str, sha: str) -> None:
        """Keep `sha` reachable at the local `ref` (a new ref; nothing is pushed)."""
        ...

    def remote_branch_exists(self, branch: str) -> bool: ...

    def ensure_worktree(self, path: Path, branch: str, base_ref: str, reset: bool = False) -> None:
        """Create (or reuse) a worktree at `path` on `branch`.

        New branch: created from `base_ref` (e.g. "origin/main"). Existing local branch: reused, or, when it only
        exists remotely, tracked. `reset=True` deletes the worktree + local branch first and recreates from base.
        """
        ...

    def remove_worktree(self, path: Path, delete_branch: str | None = None) -> None: ...

    def worktree_dirty(self, path: Path) -> bool:
        """Uncommitted changes (untracked files count, ignored ones do not) or a merge/rebase in progress."""
        ...

    def prune_stale_tracking_refs(self, prefix: str = "mifal/issue-") -> list[str]:
        """Delete `origin/<prefix>*` tracking refs whose branch is gone on the remote; returns the branches."""
        ...

    def merge_base(self, a: str, b: str, cwd: Path | None = None) -> str:
        """The best common ancestor of `a` and `b` (`git merge-base`); GitError when there is none."""
        ...

    def patch_id(self, base: str, head: str, cwd: Path | None = None) -> str:
        """What `head` changes since it left `base`, as one id that a clean rebase keeps; "" when it changes nothing."""
        ...

    def is_ancestor(self, ancestor: str, ref: str, cwd: Path | None = None) -> bool:
        """True when `ancestor` is reachable from `ref` (`git merge-base --is-ancestor`)."""
        ...

    def behind_commits(self, base: str, head: str, cwd: Path | None = None) -> list[tuple[str, str]]:
        """[(sha, subject)] of the commits on `base` that `head` does not contain, newest first."""
        ...

    def commits_ahead(self, base: str, head: str, cwd: Path | None = None) -> list[tuple[str, str]]:
        """[(sha, subject)] of the commits on `head` that `base` does not contain, newest first (read only)."""
        ...

    def is_on_base(self, base: str, sha: str, cwd: Path | None = None) -> bool | None:
        """True when a commit with the same patch as `sha` is already on `base` (`git cherry`); None when unknown (read only)."""
        ...

    def show_file(self, ref: str, path: str, cwd: Path | None = None) -> str | None:
        """The text of `path` at `ref`; None when the file is not there (read only)."""
        ...

    def merge_conflicts(self, a: str, b: str, cwd: Path | None = None) -> list[str]:
        """The files a merge of `b` into `a` would conflict in (`git merge-tree`; nothing is written to the tree)."""
        ...

    def merged_tree(self, a: str, b: str, cwd: Path | None = None) -> tuple[str, list[str]]:
        """(the tree id of a merge of `b` into `a`, the files it conflicts in) (`git merge-tree`; read only)."""
        ...

    def commit_time(self, ref: str, cwd: Path | None = None) -> int:
        """The committer time of `ref` in Unix seconds; GitError when `ref` is unknown."""
        ...

    def fast_forward(self, worktree: Path, branch: str) -> None:
        """Move the worktree's checked-out branch to `origin/<branch>` with `git merge --ff-only` (never a reset).
        GitError when the branch diverged or the worktree has conflicting local changes."""
        ...

    def merge_in(self, worktree: Path, ref: str) -> list[str]:
        """`git merge --no-edit <ref>` in the worktree. Returns the conflicted files ([] = merged cleanly or already
        up to date). A conflicted merge is left in place for the caller to resolve, never aborted."""
        ...

    def keep_both(self, worktree: Path, files: list[str], rebasing: bool = False) -> list[str]:
        """Of the unmerged `files`, those where both sides only added lines: written with both and staged. `rebasing`: git's
        sides are swapped, as in every rebase."""
        ...

    def merging(self, worktree: Path) -> bool:
        """A merge was started in the worktree and is not committed yet."""
        ...

    def merge_abort(self, worktree: Path) -> None:
        """`git merge --abort`; a no-op when no merge is in progress."""
        ...

    def merge_commits(self, worktree: Path, base_ref: str) -> list[str]:
        """The merge commits in `base_ref..HEAD`, oldest first."""
        ...

    def squash_onto(self, worktree: Path, base_ref: str, message: str) -> str | None:
        """`git reset --soft <base_ref>` and one commit of the tree the branch has now. Returns the new head, None when
        the tree equals the base's (nothing to commit)."""
        ...

    def carried_by_content(self, worktree: Path, base_ref: str) -> list[str]:
        """The non-merge commits of `base_ref..HEAD` whose change is already on `base_ref` (same patch-id, or the change
        reverses cleanly on the base's tree), oldest first."""
        ...

    def rebase(self, worktree: Path, ref: str) -> list[str]:
        """`git rebase <ref>` in the worktree. Returns the conflicted files ([] = rebased cleanly or up to date). A
        conflicted rebase is left in progress for the caller: resolve, `git add`, then `rebase_continue`."""
        ...

    def rebase_onto(self, worktree: Path, newbase: str, upstream: str) -> list[str]:
        """`git rebase --onto <newbase> <upstream>`: replay the commits after `upstream` onto `newbase` (a stacked branch
        after its base moved or was squash-merged). Returns the conflicted files, like `rebase`."""
        ...

    def rebase_continue(self, worktree: Path) -> list[str]:
        """`git add -A`, then `git rebase --continue` (no editor). Returns the files conflicted by the next commit ([] = finished)."""
        ...

    def rebase_abort(self, worktree: Path) -> None:
        """`git rebase --abort`; a no-op when no rebase is in progress."""
        ...

    def reset_hard(self, worktree: Path, ref: str) -> None:
        """`git reset --hard <ref>`: put the worktree's branch back on `ref` (a sha)."""
        ...

    def changed_files(self, worktree: Path, base: str) -> list[str]:
        """Files the branch changed against `base` (`git diff --name-only base...HEAD`)."""
        ...

    def changed_name_status(self, worktree: Path, base: str) -> list[tuple[str, str, str | None]]:
        """The branch's changes against `base` as (status letter, path, old path for a rename) (`git diff --name-status -M`)."""
        ...

    def worktree_changes(self, worktree: Path, base: str) -> list[str]:
        """Files that differ between `base` and the worktree: committed, staged, unstaged, deleted and new files."""
        ...

    def tree_hash(self, worktree: Path) -> str:
        """The tree hash of the worktree as it is now, uncommitted and new files included (the real index is untouched)."""
        ...

    def worktree_state(self, worktree: Path, base: str) -> WorktreeState:
        """The worktree as it is now against `base` (uncommitted and new files included; ignored files, `.mifal/` and
        nested worktrees left out) and how many files are not committed yet. The real index is untouched."""
        ...

    def unmerged_files(self, worktree: Path) -> list[str]:
        """Files with an unresolved merge conflict in the worktree's index ([] = none)."""
        ...

    def unresolved_conflicts(self, worktree: Path) -> list[str]:
        """Files that still contain conflict markers (unmerged files, or markers in the change against HEAD)."""
        ...

    def blame_commit(self, path: str, start: int, end: int, ref: str = "HEAD") -> list[str]:
        """The commits that last changed lines `start`..`end` of `path` at `ref` (distinct, [] when it cannot tell)."""
        ...

    def log_path(self, path: str, ref: str = "HEAD") -> list[tuple[str, int, str]]:
        """The commits that changed `path` as (sha, commit time in epoch seconds, subject), newest first."""
        ...

    # ---- phase 6 (docs/repo-knowledge.md §2, §6, §7) ----

    def ensure_detached_worktree(self, path: Path, ref: str) -> None:
        """(Re)create a throwaway worktree at `path`, detached at `ref` (a sha or "origin/main"). Any previous worktree
        or leftover directory at `path` is removed first. Used by explore, baseline and the knowledge PR."""
        ...

    def ls_tree(self, ref: str, paths: list[str]) -> list[tuple[str, str]]:
        """[(path, blob sha)] of files matching `paths` (pathspecs/globs, `git ls-tree -r <ref> -- <paths>`) at `ref`;
        [] when nothing matches. Raises GitError when `ref` is unknown."""
        ...

    def list_files(self, ref: str, prefix: str) -> list[str]:
        """The blobs under `prefix/` at `ref` (sorted); raises GitError when `ref` is unknown."""
        ...

    def discard_changes(self, worktree: Path) -> bool:
        """`git reset --hard HEAD` + `git clean -fd` (ignored files such as .venv stay). True if anything changed."""
        ...

    def create_branch_worktree(self, path: Path, branch: str, base_ref: str) -> None:
        """A fresh worktree at `path` on a NEW local branch `branch` from `base_ref` (knowledge PRs)."""
        ...

    def revert_commit(self, worktree: Path, sha: str) -> bool:
        """Revert the merge commit `sha` in the worktree (a new commit). False when it changes nothing any more;
        GitError when it does not revert cleanly."""
        ...

    def restore_paths(self, worktree: Path, ref: str, patterns: list[str]) -> list[str]:
        """#1585: files that match `patterns` and differ from `ref` go back to it (a file `ref` lacks is removed); the paths touched."""
        ...

    def commit_paths(self, worktree: Path, patterns: list[str], message: str) -> str | None:
        """#1585: commit only the changed, not ignored files that match `patterns`; the new sha, or None when none changed."""
        ...

    def push_head(self, worktree: Path, branch: str) -> None:
        """#1585: `git push origin HEAD:<branch>` (no force), also from a detached worktree."""
        ...

    def commit_all(self, worktree: Path, message: str) -> str | None:
        """`git add -A` + commit; returns the new sha or None when there was nothing to commit."""
        ...

    def show_patch(self, worktree: Path, sha: str) -> str:
        """Patch of one commit (`git show --format= <sha>`)."""
        ...

    def diff_stat(self, worktree: Path, base: str, head: str = "HEAD") -> list[tuple[str, int, int]]:
        """[(path, additions, deletions)] for `base..head`."""
        ...

    def diff_numstat_exact(self, worktree: Path, base: str, head: str = "HEAD") -> list[tuple[str, int, int]]:
        """`diff_stat` without rename detection and with exact (NUL-separated) paths, for the diff risk."""
        ...

    def changed_between(self, worktree: Path, base: str, head: str) -> list[str]:
        """Files that differ between `base` and `head` (`git diff --name-only --no-renames base..head`)."""
        ...

    def deleted_between(self, worktree: Path, base: str, head: str) -> list[str]:
        """Files that `base..head` deletes (`git diff --diff-filter=D`)."""
        ...

    def has_diff(self, worktree: Path, base: str) -> bool:
        """True if HEAD differs from `base` (committed changes)."""
        ...

    def diff_patch(self, worktree: Path, base: str, head: str = "HEAD") -> str:
        """The full patch of `base..head` (`git diff`), what a reviewer reviews."""
        ...

    def log_first_parent(self, worktree: Path, old: str, new: str) -> list[tuple[str, str]]:
        """[(sha, subject)] of `git log --first-parent old..new`, newest first."""
        ...

    def diff_patch_paths(self, worktree: Path, base: str, head: str, paths: list[str]) -> str:
        """The patch of `base..head` limited to `paths`."""
        ...

    def push(self, worktree: Path, branch: str, force_with_lease: bool = True) -> None: ...


# --------------------------------------------------------------------------------------------
# Agents
# --------------------------------------------------------------------------------------------


@dataclass
class AgentRequest:
    step_dir: Path  # trace.jsonl / blobs live here (the runner writes them through `on_trace`)
    cwd: Path
    role: AgentRole
    agent_file: str | None  # e.g. "agent-coder.md" (None for built-ins like the explorer)
    node_name: str
    system_prompt: str
    prompt: str
    model: str
    tools: list[str]
    max_turns: int
    timeout_s: int
    max_budget_usd: float | None
    output_schema: dict[str, Any] | None = None  # JSON schema → structured output required
    env: dict[str, str] = field(default_factory=dict)
    #: phase 6: extra read-only roots for Read/Grep/Glob (Claude Code memory dir, Claude Code temp dirs)
    read_dirs: list[Path] = field(default_factory=list)
    #: #1263: folders inside `.mifal/` that Read/Glob/Grep may open for this request (the Challenger's one run), and a
    #: ban on secret files (`.env*`, `*.pem`, `*.key`, ssh keys) for those tools. Off for every other agent.
    open_dirs: list[Path] = field(default_factory=list)
    deny_secrets: bool = False
    #: #1264: the only shell command the request may run: it must start with this text (the brain search) and hold no shell
    #: syntax. Set, it also closes `WebFetch` and `WebSearch`. Empty for every other agent.
    bash_only: str = ""
    #: #612: PNG files attached to the prompt as images (a studio review gets the changed screens' shots this way)
    images: list[Path] = field(default_factory=list)
    #: phase 5: reasoning effort (None = not passed); denied tools (None = roles.DENIED_TOOLS)
    effort: str | None = None
    disallowed_tools: list[str] | None = None
    #: #709, #713: the web policy of the step (None = no web access); `web_asker` is the step's `WebBroker` (holds a call
    #: for an unknown host); `resume_session` continues the agent session of a step that parked on a web request
    web: Any = None
    web_asker: Any = None
    resume_session: str | None = None
    #: #1405: the step's `TimeWatch` (runtime/step_time.py): the runner waits through `run_timed` and stops the call when it
    #: says so. None = one fixed `timeout_s`, as for every call that is not a workflow step
    time: Any = None
    #: #739 (reviewers): the first `prompt_shared` characters of `prompt` are what every reviewer of a round shares; the SDK
    #: sends them as their own cacheable block, then the rest (0 = one block)
    prompt_shared: int = 0
    #: #1387: the Lab's closed doors (`runtime.closed_doors.ClosedDoors`) for an agent that works in a clean copy of the repo;
    #: `cwd` must be the copy. Set, the guard replaces every other hook, and there is no web and no plugin. None for every
    #: other agent.
    closed_doors: Any = None
    #: #1390: the Lab's box (`lab_box.Box`, locked and checked). Set, the agent keeps running on the host, every built-in tool is
    #: off and the only tools are the box's (`lab_tools`); any other call is refused and counted. None for every other agent.
    box: Any = None
    #: matching context for the fake runner
    ticket: str = ""
    attempt: int = 1


#: #1329: what a step says when it ended while a command it waited for (moved by the shell limit, or running tests) ran
UNFINISHED_TESTS_SUMMARY = "ended before its tests finished"


#: Claude 5.6 can end a structured answer with this stop reason: the answer does not match the schema (#1349)
SCHEMA_FAILED = "schema_enforcement_failed"
SCHEMA_FAILED_MESSAGE = "The agent's answer did not match the required schema (stop reason schema_enforcement_failed), even after a retry."


@dataclass
class AgentResult:
    status: Literal["ok", "error", "limit", "cancelled", "usage_limited"]
    text: str = ""
    structured: dict[str, Any] | None = None
    limit: str | None = None  # "agent_timeout" | "agent_turns" | "run_cost"
    error: str | None = None
    cost_usd: float = 0.0
    tokens: TokenUsage = field(default_factory=TokenUsage)
    num_turns: int | None = None
    session_id: str | None = None
    duration_ms: int = 0
    model: str | None = None
    billing: Literal["api", "subscription"] | None = None  # how Claude billed this step (None = unknown)
    #: `usage_limited` (#398): the account's usage limit refused the call; when it resets (None: no time to read)
    limit_until: datetime | None = None
    #: #714: what the session loaded, from its system messages: {"init": <init data>, "commands_changed": [<data>, …]}
    session: dict[str, Any] | None = None
    #: #1329: commands the step waited for (moved by the shell limit, or running tests) that still ran when it ended
    unfinished_tests: list[str] = field(default_factory=list)
    #: #1349: the answer ended with the stop reason `schema_enforcement_failed` (Claude 5.6): no valid structured part
    schema_failed: bool = False
    #: #1387: how many tool calls the Lab's closed doors refused (None: the request had no closed doors)
    refused_calls: int | None = None
    #: #1490: the signal that ended the agent's process (1, 2, 9 or 15) when mifal did not ask for it; None otherwise
    killed_by: int | None = None


#: called for every trace entry, in order. The sink (runtime.trace.TraceWriter) assigns `seq`/`ts` if unset,
#: redacts and truncates; runners may build entries with seq=0.
TraceSink = Callable[[TraceEntry], None]


@runtime_checkable
class AgentRunner(Protocol):
    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        """Run one agent step to completion. Must not raise for agent/tool failures (return status="error");
        on asyncio cancellation, interrupt the agent and re-raise CancelledError."""
        ...


# --------------------------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------------------------


@dataclass
class CheckRequest:
    script: Path  # absolute path to .mifal/checks/<path>
    cwd: Path
    step_dir: Path  # stdout.log / stderr.log are written here
    timeout_s: int
    env: dict[str, str] = field(default_factory=dict)
    #: machine-wide check slots (runtime/check_slots.py): None = no limit. The timeout starts once a slot is held.
    slots_dir: Path | None = None
    max_parallel: int = 0
    on_wait: Callable[[], None] | None = None
    #: called with the seconds waited once the slot is held (#351)
    on_acquired: Callable[[float], None] | None = None
    #: False for cheap checks (lint, typecheck): they run without taking a slot
    use_slot: bool = True
    #: #303: the file the test runner reports progress to (`MIFAL_PROGRESS_FILE`), read every 2 s while the script runs;
    #: `on_progress(content)` gets the sanitised content (None: nothing readable). `on_queue(ahead)` is the slot queue
    #: (None: the slot is held). Errors in either never change the result.
    progress_file: Path | None = None
    on_progress: Callable[[dict[str, Any] | None], None] | None = None
    on_queue: Callable[[int | None], None] | None = None


@runtime_checkable
class CheckRunner(Protocol):
    async def run(self, req: CheckRequest) -> CheckRunResult:
        """Never raises for script failures: crash / invalid JSON / timeout → status "fail" with `error` set
        (`error` starts with "timeout" on timeout). Re-raises CancelledError after killing the process group."""
        ...


@dataclass
class Ports:
    github: GitHub | None  # None when no repo could be resolved (board still works from cache)
    git: Git | None
    agents: AgentRunner
    checks: CheckRunner
    fake: bool = False
    #: makes a run's before/after phone shots for the UI and UX reviewers (#750); None = no shots (fake mode, tests)
    phone_shooter: Any = None
