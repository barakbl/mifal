"""When an old approval no longer covers the code (#1580, docs/workflows.md `lean_review_rounds`).

A reviewer without `paths` that approved is not run again in a later fix round (#213). That stands for a small fix. It does
not stand when the fix is big (more than `REREVIEW_LINES` counted lines since the commit it reviewed) or when the
acceptance criteria changed after the approval."""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath

from .depth import is_test_path
from .issue_watch import criteria_of
from .local_tests import is_doc
from .ports import Git

#: more changed lines than this since the reviewed commit: the approval does not stand (one number, no setting)
REREVIEW_LINES = 150


#: doc files without a suffix. Not `not_done.is_test_or_doc`: its name prefix match also takes `history.py` or `HistoryDrawer.tsx`
_DOC_FILES = {"README", "CHANGELOG", "CONTRIBUTING", "HISTORY", "LICENSE", "NOTICE"}


def counted(path: str) -> bool:
    """A file whose lines count: not a test file, not documentation."""
    p = PurePosixPath(path.strip().lstrip("./"))
    if p.name.upper() in _DOC_FILES or p.name == "conftest.py" or "e2e" in p.parts[:-1]:
        return False
    return not (is_doc(p.as_posix()) or is_test_path(p.as_posix()))


def criteria_key(body: str) -> str:
    """A short id of the acceptance criteria of an issue body (the same for a ticked box); of "" when it has none."""
    return hashlib.sha256((criteria_of(body) or "").encode("utf-8")).hexdigest()[:16]


def _merged_in_base(git: Git, worktree: Path, reviewed_sha: str, base_branch: str | None, base_sha: str | None) -> str | None:
    """The base-branch commit that came into the branch after `reviewed_sha` (a merge of the base, by mifal or by the
    Coder), or None when none did."""
    if base_branch:
        try:
            tip = git.merge_base(f"origin/{base_branch}", "HEAD", worktree)
        except Exception:  # noqa: BLE001 - no remote branch (a local base): the recorded base is tried next
            tip = ""
        if tip and not git.is_ancestor(tip, reviewed_sha, worktree):
            return tip
    if base_sha and not git.is_ancestor(base_sha, reviewed_sha, worktree) and git.is_ancestor(base_sha, "HEAD", worktree):
        return base_sha  # a stacked PR: the base is the blocker's head, not `origin/<base>`
    return None


def lines_since(git: Git, worktree: Path, reviewed_sha: str, base_branch: str | None, base_sha: str | None) -> int:
    """The added and removed lines of the work done since `reviewed_sha`, tests and docs left out. What came in with a
    merge of the base branch does not count: HEAD is compared with the reviewed commit with that base merged into it. In a
    file that merge conflicts in, only the added lines count (the markers and the dropped side are not the Coder's work).
    Raises when git cannot tell."""
    merged = _merged_in_base(git, worktree, reviewed_sha, base_branch, base_sha)
    start, conflicted = reviewed_sha, set[str]()
    if merged is not None:
        start, names = git.merged_tree(reviewed_sha, merged, worktree)
        conflicted = set(names)
    total = 0
    for name, added, removed in git.diff_numstat_exact(worktree, start, "HEAD"):
        if not counted(name):
            continue
        total += added if name in conflicted else added + removed
    return total
