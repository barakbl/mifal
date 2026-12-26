"""In-memory / file-backed fake GitHub implementing `ports.GitHub` for tests and e2e (docs/phase2.md §15).

With `state_path` the JSON file (`FakeGitHubState`) is the source of truth: it is reloaded whenever it changes on
disk (browser e2e tests and pytest edit it from outside) and rewritten atomically after every mutation.
"""

from __future__ import annotations

import fcntl
import hashlib
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..runtime.ports import (
    FakeGitHubState,
    GhBlocker,
    GhSubIssue,
    GhCheck,
    GhWorkflowRun,
    GhComment,
    GhIssue,
    GhIssueDetail,
    GhPr,
    GhReview,
    GhReviewComment,
    GhTreeEntry,
    GitHubError,
    LabelSpec,
    RepoInfo,
)
from ..util import atomic_write

_MAX_CALLS = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class FakeGitHub:
    def __init__(self, state_path: Path | None = None, state: FakeGitHubState | None = None) -> None:
        self._path = state_path
        self._state = state or FakeGitHubState()
        self._tlock = threading.RLock()
        self._sig: tuple[int, int] | None = None
        self._faults: dict[str, tuple[Exception, int, bool]] = {}
        #: issue number -> the PR number that closed it (a test helper: `set_closing_pr`)
        self._closing: dict[int, int] = {}
        #: PR number -> the commit title `merge_pr` was given (None: none sent); tests assert it
        self.merge_titles: dict[int, str | None] = {}
        #: PR number -> the commit message body `merge_pr` was given (None: none sent)
        self.merge_messages: dict[int, str | None] = {}
        if state_path is not None:
            if state is not None or not state_path.exists():
                self._write()
            else:
                self._reload()

    # ------------------------------------------------------------------ persistence

    @property
    def state(self) -> FakeGitHubState:
        """The freshest state (reloaded from disk when it changed)."""
        with self._locked():
            return self._state

    def _signature(self) -> tuple[int, int] | None:
        assert self._path is not None
        try:
            st = self._path.stat()
        except FileNotFoundError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def _reload(self) -> None:
        assert self._path is not None
        sig = self._signature()
        if sig is None:
            self._write()
        elif sig != self._sig:
            self._state = FakeGitHubState.model_validate_json(self._path.read_text(encoding="utf-8"))
            self._sig = sig

    def _write(self) -> None:
        assert self._path is not None
        atomic_write(self._path, self._state.model_dump_json(indent=2))
        self._sig = self._signature()

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Thread lock + advisory file lock; reloads on entry."""
        with self._tlock:
            if self._path is None:
                yield
                return
            self._path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self._path.with_name(self._path.name + ".lock")
            with open(lock_path, "a") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    self._reload()
                    yield
                finally:
                    fcntl.flock(fh, fcntl.LOCK_UN)

    @contextmanager
    def _mutate(self, call: str | None = None) -> Iterator[FakeGitHubState]:
        """Locked read-modify-write; appends `call` to the audit log and persists."""
        with self._locked():
            yield self._state
            if call is not None:
                self._state.calls.append(call)
                del self._state.calls[:-_MAX_CALLS]
            if self._path is not None:
                self._write()

    # ------------------------------------------------------------------ internals

    @staticmethod
    def _next_number(s: FakeGitHubState) -> int:
        return max([i.number for i in s.issues] + [p.number for p in s.prs] + [0]) + 1

    @staticmethod
    def _issue(s: FakeGitHubState, number: int) -> GhIssueDetail:
        for i in s.issues:
            if i.number == number:
                return i
        raise GitHubError(f"GitHub returned HTTP 404 for issue #{number}: Not Found")

    @staticmethod
    def _touch(issue: GhIssueDetail) -> None:
        issue.updated_at = _now()

    @staticmethod
    def _url(s: FakeGitHubState, kind: str, number: int) -> str:
        return f"https://github.com/{s.repo.owner}/{s.repo.name}/{kind}/{number}"

    # ------------------------------------------------------------------ GitHub protocol

    def repo(self) -> RepoInfo:
        with self._locked():
            return self._state.repo.model_copy()

    def list_open_issues(self, limit: int = 200) -> list[GhIssue]:
        with self._locked():
            opened = [i for i in self._state.issues if i.state == "open"]
            opened.sort(key=lambda i: (i.created_at, i.number), reverse=True)
            return [
                GhIssue(**{**i.model_dump(exclude={"comments"}), "blocked_by_total": len(self._state.blocked_by.get(i.number, [])),
                      "sub_issues_total": len(self._state.sub_issues.get(i.number, []))})
                for i in opened[:limit]
            ]

    def get_issue(self, number: int) -> GhIssueDetail:
        with self._locked():
            issue = self._issue(self._state, number).model_copy(deep=True)
            issue.blocked_by_total = len(self._state.blocked_by.get(number, []))
            return issue

    def list_blocked_by(self, number: int) -> list[GhBlocker]:
        with self._mutate(f"list_blocked_by {number}") as s:
            self._issue(s, number)
            repo = f"{s.repo.owner}/{s.repo.name}"
            found: dict[int, GhIssueDetail] = {i.number: i for i in s.issues}
            out: list[GhBlocker] = []
            for n in s.blocked_by.get(number, []):
                blocker = found.get(n)
                out.append(GhBlocker(
                    repo=repo, number=n, state=blocker.state if blocker else "closed",  # unknown number = gone = closed
                    url=self._url(s, "issues", n), title=blocker.title if blocker else "",
                ))
            return out

    def set_blockers(self, number: int, blockers: list[int]) -> None:
        """Test / seed helper: replace the same-repo issues that block `number`."""
        with self._mutate(f"set_blockers {number} {' '.join(map(str, blockers))}".rstrip()) as s:
            self._issue(s, number)
            if blockers:
                s.blocked_by[number] = list(blockers)
            else:
                s.blocked_by.pop(number, None)

    def add_blocked_by(self, number: int, blocker: int) -> None:
        with self._mutate(f"add_blocked_by {number} {blocker}") as s:
            self._issue(s, number)
            self._issue(s, blocker)
            current = s.blocked_by.setdefault(number, [])
            if blocker not in current:
                current.append(blocker)

    def list_sub_issues(self, number: int) -> list[GhSubIssue]:
        with self._mutate(f"list_sub_issues {number}") as s:
            self._issue(s, number)
            found = {i.number: i for i in s.issues}
            out: list[GhSubIssue] = []
            for n in s.sub_issues.get(number, []):
                child = found.get(n)
                if child is None:
                    continue
                out.append(GhSubIssue(number=n, state=child.state, state_reason=child.state_reason,
                                      url=self._url(s, "issues", n), title=child.title))
            return out

    def add_sub_issue(self, parent: int, child: int) -> None:
        with self._mutate(f"add_sub_issue {parent} {child}") as s:
            self._issue(s, parent)
            self._issue(s, child)
            current = s.sub_issues.setdefault(parent, [])
            if child not in current:
                current.append(child)

    def set_sub_issues(self, parent: int, children: list[int]) -> None:
        """Test / seed helper: replace the sub-issues of `parent`."""
        with self._mutate(f"set_sub_issues {parent} {' '.join(map(str, children))}".rstrip()) as s:
            self._issue(s, parent)
            if children:
                s.sub_issues[parent] = list(children)
            else:
                s.sub_issues.pop(parent, None)

    def parent_issue(self, number: int) -> int | None:
        with self._mutate(f"parent_issue {number}") as s:
            self._issue(s, number)
            for parent, children in s.sub_issues.items():
                if number in children:
                    return parent
            return None

    def ensure_labels(self, labels: list[LabelSpec]) -> None:
        with self._mutate("ensure_labels " + " ".join(name for name, _, _ in labels)) as s:
            for name, color, _description in labels:
                s.labels.setdefault(name, color.lstrip("#"))

    def create_issue(self, title: str, body: str, labels: list[str]) -> GhIssue:
        self._fault("create_issue")
        with self._mutate() as s:
            n = self._next_number(s)
            now = _now()
            issue = GhIssueDetail(number=n, title=title, body=body, state="open", url=self._url(s, "issues", n),
                                  author=s.repo.viewer_login, labels=list(labels), created_at=now, updated_at=now)
            s.issues.append(issue)
            s.calls.append(f"create_issue {n} {' '.join(labels)}".rstrip())
            del s.calls[:-_MAX_CALLS]
            return GhIssue(**issue.model_dump(exclude={"comments"}))

    def put_file(self, branch: str, path: str, data: bytes, message: str) -> str:
        self._fault("put_file")
        with self._mutate(f"put_file {branch} {path}") as s:
            s.files[f"{branch}:{path}"] = data.hex()
            return f"https://github.com/{s.repo.owner}/{s.repo.name}/blob/{branch}/{path}?raw=true"

    def create_issue_on(self, repo: str, title: str, body: str) -> GhIssue:
        """Another repository's issue: only recorded (`calls`, `outside_issues`), nothing is stored on this repo."""
        with self._mutate(f"create_issue_on {repo}") as s:
            s.outside_issues.append({"repo": repo, "title": title, "body": body})
            return GhIssue(number=len(s.outside_issues), title=title, body=body, url=f"https://github.com/{repo}/issues/{len(s.outside_issues)}")

    def list_labels(self) -> list[tuple[str, str]]:
        with self._mutate() as s:
            return list(s.labels.items())

    def add_labels(self, number: int, labels: list[str]) -> None:
        with self._mutate(f"add_labels {number} {' '.join(labels)}") as s:
            issue = self._issue(s, number)
            for name in labels:
                if name not in issue.labels:
                    issue.labels.append(name)
                s.labels.setdefault(name, "ededed")
            self._touch(issue)

    def remove_labels(self, number: int, labels: list[str]) -> None:
        with self._mutate(f"remove_labels {number} {' '.join(labels)}") as s:
            issue = self._issue(s, number)
            issue.labels = [name for name in issue.labels if name not in labels]
            self._touch(issue)

    def create_comment(self, number: int, body: str) -> int:
        with self._mutate() as s:
            comment_id = self._append_comment(s, number, body, s.repo.viewer_login)
            s.calls.append(f"create_comment {number} -> {comment_id}")
            del s.calls[:-_MAX_CALLS]
            return comment_id

    def update_comment(self, comment_id: int, body: str) -> None:
        with self._mutate(f"update_comment {comment_id}") as s:
            for issue in s.issues:
                for c in issue.comments:
                    if c.id == comment_id:
                        c.body = body
                        c.updated_at = issue.updated_at = _now()
                        return
            for comments in s.pr_comments.values():
                for c in comments:
                    if c.id == comment_id:
                        c.body = body
                        c.updated_at = _now()
                        return
            raise GitHubError(f"GitHub returned HTTP 404 for comment {comment_id}: Not Found")

    def update_issue(self, number: int, title: str, body: str) -> None:
        with self._mutate(f"update_issue {number}") as s:
            issue = self._issue(s, number)
            issue.title = title
            issue.body = body
            self._touch(issue)

    def fail_next(self, call: str, exc: Exception, times: int = 1, after: bool = False) -> None:
        """Test helper: the next `times` calls of `call` raise `exc` (not persisted). With `after`, a mutating call does its
        work first and then raises, like a request that GitHub served but whose answer never arrived."""
        self._faults[call] = (exc, times, after)

    def _fault(self, call: str, after: bool = False) -> None:
        fault = self._faults.get(call)
        if fault is None or fault[2] != after:
            return
        exc, times, _ = fault
        if times <= 1:
            del self._faults[call]
        else:
            self._faults[call] = (exc, times - 1, after)
        raise exc

    def find_pr(self, head: str) -> GhPr | None:
        self._fault("find_pr")
        with self._locked():
            matches = [p for p in self._state.prs if p.head == head]
            return max(matches, key=lambda p: p.number).model_copy() if matches else None

    def set_closing_pr(self, number: int, pr_number: int) -> None:
        """Test helper: the PR `pr_number` closed the issue `number`."""
        self._closing[number] = pr_number

    def closing_pr(self, number: int) -> GhPr | None:
        with self._locked():
            pr_number = self._closing.get(number)
            pr = next((p for p in self._state.prs if p.number == pr_number), None)
            return pr.model_copy() if pr is not None and pr.state == "merged" else None

    def create_pr(self, head: str, base: str, title: str, body: str, draft: bool = False) -> GhPr:
        self._fault("create_pr")
        pr = self._create_pr(head, base, title, body, draft)
        self._fault("create_pr", after=True)
        return pr

    def _create_pr(self, head: str, base: str, title: str, body: str, draft: bool = False) -> GhPr:
        with self._mutate(f"create_pr {head} -> {base}") as s:
            if any(p.head == head and p.state == "open" for p in s.prs):
                raise GitHubError(f"GitHub returned HTTP 422 for POST pulls: a pull request for {head} already exists")
            number = self._next_number(s)
            pr = GhPr(number=number, url=self._url(s, "pull", number), state="open", head=head, base=base,
                      title=title, body=body, head_sha=f"fake{number:04d}a", updated_at=self._pr_stamp(), draft=draft)
            s.prs.append(pr)
            return pr.model_copy()

    def mark_pr_ready(self, number: int) -> None:
        self._fault("mark_pr_ready")
        with self._mutate(f"mark_pr_ready {number}") as s:
            for p in s.prs:
                if p.number == number:
                    p.draft = False
                    p.updated_at = self._pr_stamp()
                    return
            raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def update_pr_base(self, number: int, base: str) -> None:
        with self._mutate(f"update_pr_base {number} -> {base}") as s:
            for p in s.prs:
                if p.number == number:
                    p.base = base
                    p.updated_at = self._pr_stamp()
                    return
            raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def update_pr_body(self, number: int, body: str) -> None:
        with self._mutate(f"update_pr_body {number}") as s:
            for p in s.prs:
                if p.number == number:
                    p.body = body
                    p.updated_at = self._pr_stamp()
                    return
            raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def list_prs(self, head_prefix: str = "mifal/issue-", state: str = "all", limit: int = 100) -> list[GhPr]:
        with self._locked():
            prs = [p for p in self._state.prs if p.head.startswith(head_prefix) and state in ("all", p.state)]
            prs.sort(key=lambda p: p.number, reverse=True)
            return [p.model_copy() for p in prs[:limit]]

    def list_pr_files(self, number: int) -> list[str]:
        with self._locked():
            return list(self._state.pr_files.get(str(number), []))

    def list_pr_file_stats(self, number: int) -> list[tuple[str, int, int, bool]]:
        with self._mutate(f"list_pr_file_stats {number}") as s:
            stats = s.pr_file_stats.get(str(number))
            if stats is not None:
                return [(str(p), int(a), int(d), bool(r)) for p, a, d, r in stats]
            return [(p, 0, 0, False) for p in s.pr_files.get(str(number), [])]

    def list_reviews(self, pr_number: int) -> list[GhReview]:
        with self._locked():
            return [r.model_copy() for r in self._state.reviews.get(str(pr_number), [])]

    def list_review_comments(self, pr_number: int, review_id: int) -> list[GhReviewComment]:
        with self._locked():
            return [c.model_copy() for c in self._state.review_comments.get(str(review_id), [])]

    # ------------------------------------------------------------------ test helpers (not in the Protocol)

    def _pr_stamp(self) -> str:
        """A PR `updated_at` that changes on every mutation (`_now()` only has one-second resolution)."""
        self._pr_clock = getattr(self, "_pr_clock", 0) + 1
        return f"{_now()}#{self._pr_clock:06d}"

    def _bump_pr(self, s: FakeGitHubState, number: int) -> None:
        for p in s.prs:
            if p.number == number:
                p.updated_at = self._pr_stamp()

    def _append_comment(self, s: FakeGitHubState, number: int, body: str, author: str | None) -> int:
        comment_id = s.next_id
        s.next_id += 1
        now = _now()
        if any(p.number == number for p in s.prs) and not any(i.number == number for i in s.issues):
            s.pr_comments.setdefault(str(number), []).append(
                GhComment(id=comment_id, author=author, body=body, created_at=now, updated_at=now)
            )
            return comment_id
        issue = self._issue(s, number)
        issue.comments.append(GhComment(id=comment_id, author=author, body=body, created_at=now, updated_at=now))
        issue.comments_count = len(issue.comments)
        issue.updated_at = now
        return comment_id

    def add_issue(self, title: str, body: str = "", labels: Sequence[str] = (), number: int | None = None,
                  author: str | None = None) -> GhIssueDetail:
        """`author` defaults to the account mifal runs as: a ticket of another author asks for the owner's OK (docs/security.md)."""
        with self._mutate() as s:
            author = author if author is not None else s.repo.viewer_login
            n = number if number is not None else self._next_number(s)
            now = _now()
            issue = GhIssueDetail(number=n, title=title, body=body, state="open", url=self._url(s, "issues", n),
                                  author=author, labels=list(labels), created_at=now, updated_at=now)
            s.issues.append(issue)
            return issue.model_copy(deep=True)

    def add_comment(self, number: int, body: str, author: str = "octocat") -> int:
        with self._mutate() as s:
            return self._append_comment(s, number, body, author)

    def close_issue(self, number: int, comment: str | None = None, reason: str = "completed") -> None:
        """GitHub port (phase 5, logged as a call) and test helper."""
        if comment:
            self.create_comment(number, comment)
        with self._mutate(f"close_issue {number}") as s:
            issue = self._issue(s, number)
            issue.state = "closed"
            issue.state_reason = reason
            self._touch(issue)

    def reopen_issue(self, number: int) -> None:
        with self._mutate(f"reopen_issue {number}") as s:
            issue = self._issue(s, number)
            issue.state = "open"
            issue.state_reason = None
            self._touch(issue)

    def add_review(self, pr_number: int, state: str, author: str = "reviewer", body: str = "",
                   comments: Sequence[dict[str, Any]] = ()) -> GhReview:
        with self._mutate() as s:
            if not any(p.number == pr_number for p in s.prs):
                raise GitHubError(f"GitHub returned HTTP 404 for pull request #{pr_number}: Not Found")
            review_id = s.next_id
            s.next_id += 1
            head = next((p.head_sha for p in s.prs if p.number == pr_number), "")
            review = GhReview(id=review_id, author=author, state=state, body=body, submitted_at=_now(), commit_id=head)
            s.reviews.setdefault(str(pr_number), []).append(review)
            self._bump_pr(s, pr_number)
            for c in comments:
                comment_id = s.next_id
                s.next_id += 1
                s.review_comments.setdefault(str(review_id), []).append(
                    GhReviewComment(id=comment_id, review_id=review_id, author=author, path=c.get("path", ""),
                                    line=c.get("line"), body=c.get("body", "")))
            return review.model_copy()

    def set_pr_file_stats(self, number: int, stats: list[tuple[str, int, int, bool]]) -> None:
        with self._mutate() as s:
            s.pr_file_stats[str(number)] = [list(x) for x in stats]

    def set_pr_files(self, number: int, files: list[str]) -> None:
        with self._mutate() as s:
            s.pr_files[str(number)] = list(files)

    def _set_pr_state(self, number: int, state: str, call: str | None = None) -> None:
        with self._mutate(call) as s:
            for p in s.prs:
                if p.number == number:
                    p.state = state  # type: ignore[assignment]
                    p.updated_at = self._pr_stamp()
                    return
            raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def get_pr(self, number: int) -> GhPr:
        self._fault("get_pr")
        with self._locked():
            for p in self._state.prs:
                if p.number == number:
                    out = p.model_copy()
                    conflict = number in self._state.conflicts
                    left = self._state.mergeable_unknown.get(str(number), 0)
                    if left > 0:
                        self._state.mergeable_unknown[str(number)] = left - 1
                        out.mergeable, out.mergeable_state = None, "unknown"
                        return out
                    out.mergeable = not conflict
                    out.mergeable_state = "dirty" if conflict else self._state.pr_checks.get(str(number), "clean")
                    return out
        raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def list_checks(self, sha: str) -> list[GhCheck]:
        self._fault("list_checks")
        with self._locked():
            return [c.model_copy() for c in self._state.checks.get(sha, [])]

    def set_checks(self, sha: str, checks: list[GhCheck]) -> None:
        """Test helper: seed the commit's checks."""
        with self._mutate() as s:
            s.checks[sha] = list(checks)

    def run_event(self, run_id: int) -> str:
        with self._locked():
            return self._state.run_events.get(str(run_id), "push")

    def set_run_event(self, run_id: int, event: str) -> None:
        """Test helper: the event that started a workflow run (default `push`)."""
        with self._mutate() as s:
            s.run_events[str(run_id)] = event

    def run_report(self, run_id: int, artifact: str) -> str | None:
        with self._locked():
            return self._state.run_reports.get(f"{run_id}/{artifact}")

    def latest_run_report(self, branch: str, artifact: str, limit: int = 10) -> tuple[str, str] | None:
        with self._locked():
            hit = self._state.branch_reports.get(f"{branch}/{artifact}")
        return (hit[0], hit[1]) if hit else None

    def set_branch_report(self, branch: str, artifact: str, sha: str, text: str) -> None:
        """Test helper: seed the newest push run of `branch` with an artifact (the test map)."""
        with self._mutate() as s:
            s.branch_reports[f"{branch}/{artifact}"] = (sha, text)

    def list_workflow_runs(self, workflow: str, limit: int = 5) -> list[GhWorkflowRun]:
        with self._locked():
            return [r.model_copy() for r in self._state.workflow_runs.get(workflow, [])[:limit]]

    def set_workflow_runs(self, workflow: str, runs: list[GhWorkflowRun]) -> None:
        """Test helper: seed the finished runs of a workflow file, newest first."""
        with self._mutate() as s:
            s.workflow_runs[workflow] = list(runs)

    def failed_job_log(self, run_id: int) -> str:
        with self._locked():
            return self._state.run_logs.get(str(run_id), "")

    def rerun_failed_jobs(self, run_id: int) -> None:
        self._fault("rerun_failed_jobs")
        with self._mutate(f"rerun_failed_jobs {run_id}") as s:
            error, s.rerun_error = s.rerun_error, None  # raised once, then cleared
            if error is None:
                s.reruns.append(run_id)
        if error is not None:
            raise GitHubError(error)

    def set_run_report(self, run_id: int, artifact: str, text: str) -> None:
        """Test helper: seed an artifact (a JUnit report) of a workflow run."""
        with self._mutate() as s:
            s.run_reports[f"{run_id}/{artifact}"] = text

    def set_run_log(self, run_id: int, text: str) -> None:
        """Test helper: seed the log of a run's failed jobs."""
        with self._mutate() as s:
            s.run_logs[str(run_id)] = text

    def set_check_state(self, sha: str, name: str, state: str) -> None:
        """Test helper: move one check (running -> success / failure)."""
        with self._mutate() as s:
            for c in s.checks.get(sha, []):
                if c.name == name:
                    c.state = state  # type: ignore[assignment]
                    c.completed_at = "" if state == "pending" else datetime.now(timezone.utc).isoformat()
                    return
            raise GitHubError(f"no check {name} on {sha}")

    def set_head_sha(self, number: int, sha: str) -> None:
        """Test helper: push a new commit to the PR."""
        with self._mutate() as s:
            for p in s.prs:
                if p.number == number:
                    p.head_sha = sha
                    return
            raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")

    def merge_pr(self, number: int, method: str = "squash", sha: str | None = None, title: str | None = None,
                 message: str | None = None) -> None:
        with self._mutate(f"merge_pr {number} {method}") as s:
            pr = next((p for p in s.prs if p.number == number), None)
            if pr is None:
                raise GitHubError(f"GitHub returned HTTP 404 for pull request #{number}: Not Found")
            if pr.state != "open":
                raise GitHubError(f"GitHub returned HTTP 405 for PUT pulls/{number}/merge: Pull Request is not mergeable")
            if number in s.conflicts:
                raise GitHubError(f"GitHub returned HTTP 405 for PUT pulls/{number}/merge: merge conflict")
            if sha and pr.head_sha != sha:
                raise GitHubError(f"GitHub returned HTTP 409 for PUT pulls/{number}/merge: Head branch was modified")
            self.merge_titles[number] = title if title and method in ("squash", "merge") else None
            self.merge_messages[number] = message if message and method in ("squash", "merge") else None
            pr.state = "merged"
            pr.merged_at = _now()
            pr.merge_commit_sha = hashlib.sha1(f"merge:{number}:{pr.head_sha}".encode()).hexdigest()  # noqa: S324

    def close_pr(self, number: int, comment: str | None = None) -> None:
        """GitHub port (#710, logged as a call) and test helper."""
        if comment:
            self.create_comment(number, comment)
        self._set_pr_state(number, "closed", f"close_pr {number}")

    def labels_of(self, number: int) -> list[str]:
        with self._locked():
            return list(self._issue(self._state, number).labels)

    def pr_comment_bodies(self, pr_number: int) -> list[str]:
        with self._locked():
            return [c.body for c in self._state.pr_comments.get(str(pr_number), [])]

    def comment_bodies(self, number: int) -> list[str]:
        with self._locked():
            return [c.body for c in self._issue(self._state, number).comments]

    # ------------------------------------------------------------------ skills library: repository contents

    #: what an unseeded fake serves (dev `--fake` and e2e): one skill on `main`
    DEMO_SHA = "d" * 40
    DEMO_TREE = {
        "skills/demo-skill/SKILL.md": "---\nname: demo-skill\ndescription: A demo skill that tidies notes\n---\n\n# Demo skill\n\nTidy the notes.\n",
        "skills/demo-skill/notes.md": "Reference notes.\n",
    }

    def _trees(self) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
        s = self._state
        if s.trees:
            return s.trees, s.refs
        return {self.DEMO_SHA: dict(self.DEMO_TREE)}, {"main": self.DEMO_SHA}

    def default_branch(self) -> str:
        with self._locked():
            return self._state.repo.default_branch

    def get_ref_sha(self, ref: str) -> str:
        with self._locked():
            trees, refs = self._trees()
            if ref in refs:
                return refs[ref]
            if ref in trees:
                return ref
            raise GitHubError(f"GitHub returned HTTP 404 for GET commits/{ref}: No commit found for SHA: {ref}")

    @staticmethod
    def _blob_sha(tree_sha: str, path: str) -> str:
        return hashlib.sha1(f"{tree_sha}:{path}".encode()).hexdigest()  # noqa: S324

    def list_tree(self, sha: str) -> tuple[list[GhTreeEntry], bool]:
        with self._locked():
            trees, _ = self._trees()
            files = trees.get(sha)
            if files is None:
                raise GitHubError(f"GitHub returned HTTP 404 for GET git/trees/{sha}: Not Found")
            modes = self._state.modes.get(sha, {})
            return [
                GhTreeEntry(path=p, mode=modes.get(p, "100644"), sha=self._blob_sha(sha, p), size=len(c.encode()))
                for p, c in sorted(files.items())
            ], False

    def get_blob(self, sha: str) -> bytes:
        with self._locked():
            trees, _ = self._trees()
            for tree_sha, files in trees.items():
                for path, content in files.items():
                    if self._blob_sha(tree_sha, path) == sha:
                        return content.encode()
            raise GitHubError(f"GitHub returned HTTP 404 for GET git/blobs/{sha}: Not Found")

    def set_tree(self, files: dict[str, str], sha: str = "a" * 40, ref: str = "main",
                 modes: dict[str, str] | None = None) -> None:
        """Test helper: serve `files` ({path: text}) as commit `sha`, reachable as `ref`."""
        with self._mutate() as s:
            s.trees[sha] = dict(files)
            s.refs[ref] = sha
            if modes:
                s.modes[sha] = dict(modes)
