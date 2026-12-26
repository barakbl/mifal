"""GitHub access through the `gh` CLI (`gh api …`), implementing `ports.GitHub` (docs/phase2.md §4)."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .transport import GhApiTransport, HttpTransport, _NotFound, _tail, gh_error, select_transport
from ..runtime.ports import (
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
    GitHubGraphQLError,
    LabelSpec,
    RepoInfo,
)

_PER_PAGE = 100
_NOT_LOGGED_IN = re.compile(r"not logged in|gh auth login|authentication required|no oauth token", re.I)

_log = logging.getLogger(__name__)
_INCONSISTENT_LOGGED: set[Any] = set()


def _check_run_state(d: dict) -> str:
    """pending | success | failure for one check-run payload.

    A run with a conclusion and a `completed_at` is finished whatever `status` says: GitHub sometimes
    leaves `status: in_progress` on a run that has already concluded (#649)."""
    conclusion = d.get("conclusion")
    if conclusion and d.get("completed_at"):
        if d.get("status") != "completed":
            key = d.get("id") or (d.get("name"), d.get("completed_at"))
            if key not in _INCONSISTENT_LOGGED:
                if len(_INCONSISTENT_LOGGED) > 1000:
                    _INCONSISTENT_LOGGED.clear()
                _INCONSISTENT_LOGGED.add(key)
                _log.debug("check run %r has status %r but conclusion %r and completed_at: treating it as finished",
                           d.get("name"), d.get("status"), conclusion)
    elif d.get("status") != "completed":
        return "pending"
    return "success" if conclusion in ("success", "neutral", "skipped") else "failure"


def _login(user: Any) -> str | None:
    return user.get("login") if isinstance(user, dict) else None


#: GitHub's `author_association` values of people who may steer mifal: the repo owner, org members and collaborators.
#: Comments and reviews by anyone else (on a public repo, any GitHub user) are dropped as they are read, so they never
#: reach an agent's prompt, answer a waiting run, count as a node claim or start a feedback run (docs/workflows.md §Who can steer mifal on GitHub).
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def _trusted(d: dict[str, Any]) -> bool:
    """True for a comment or review by the owner, a member or a collaborator. GitHub always sends
    `author_association`; a payload without it (another GitHub-compatible host) is kept as before."""
    association = d.get("author_association")
    return association is None or str(association).upper() in TRUSTED_ASSOCIATIONS


JOB_MARK = "##[mifal-job]"  # = runtime.junit.JOB_MARK; a line before each failed job's log in `failed_job_log`


class GhCliGitHub:
    """`ports.GitHub` over the GitHub REST API (`github/transport.py`). `repo` is `owner/name`."""

    def __init__(
        self, repo: str, cwd: Path | None = None, gh: str = "gh", timeout_s: float = 60,
        transport: GhApiTransport | HttpTransport | None = None,
    ) -> None:
        if "/" not in repo:
            raise GitHubError(f"Invalid repository {repo!r}: expected owner/name")
        self._repo = repo
        self._owner = repo.split("/", 1)[0]
        self._cwd = cwd
        self._gh = gh
        self._timeout = timeout_s
        self._info: RepoInfo | None = None
        if transport is None:  # a custom binary (the tests' fake) always means one process per call
            transport = GhApiTransport(gh, cwd, timeout_s) if gh != "gh" else select_transport(gh, cwd, timeout_s)
        self._transport = transport

    # ------------------------------------------------------------------ transport

    def _run(self, method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
        return self._transport.request(method, path, body, paginate)

    @staticmethod
    def _error(method: str, path: str, stdout: str, stderr: str) -> GitHubError:
        return gh_error(method, path, stdout, stderr)

    def transport_name(self) -> str:
        """The transport in use, with the reason when it is a fallback."""
        t = self._transport
        return t.label + (f" (fallback: {t.fallback_reason})" if t.fallback_reason else "")

    def transport_stats(self) -> dict[str, Any] | None:
        """Calls in the last hour, how many were 304, and the remaining budget (None on the process transport)."""
        return self._transport.stats()


    def _get(self, path: str, paginate: bool = False) -> Any:
        return self._run("GET", path, paginate=paginate)

    def _repo_path(self, suffix: str) -> str:
        return f"repos/{self._repo}/{suffix}"

    # ------------------------------------------------------------------ mapping

    @staticmethod
    def _issue(d: dict[str, Any]) -> GhIssue:
        return GhIssue(
            number=d["number"],
            title=d.get("title") or "",
            body=d.get("body") or "",
            state="closed" if d.get("state") == "closed" else "open",
            url=d.get("html_url") or "",
            author=_login(d.get("user")),
            labels=[lb["name"] if isinstance(lb, dict) else str(lb) for lb in d.get("labels") or []],
            assignees=[a["login"] for a in d.get("assignees") or [] if isinstance(a, dict) and "login" in a],
            comments_count=d.get("comments") or 0,
            created_at=d.get("created_at") or "",
            updated_at=d.get("updated_at") or "",
            blocked_by_total=int((d.get("issue_dependencies_summary") or {}).get("total_blocked_by") or 0),
            state_reason=d.get("state_reason"),
            sub_issues_total=int((d.get("sub_issues_summary") or {}).get("total") or 0),
        )

    def _blocker(self, d: dict[str, Any]) -> GhBlocker:
        repo_url = d.get("repository_url") or ""
        marker = "/repos/"
        repo = repo_url.split(marker, 1)[1] if marker in repo_url else self._repo
        return GhBlocker(
            repo=repo,
            number=d["number"],
            state="closed" if d.get("state") == "closed" else "open",
            url=d.get("html_url") or "",
            title=d.get("title") or "",
        )

    @staticmethod
    def _comment(d: dict[str, Any]) -> GhComment:
        return GhComment(
            id=d["id"],
            author=_login(d.get("user")),
            body=d.get("body") or "",
            created_at=d.get("created_at") or "",
            updated_at=d.get("updated_at") or "",
        )

    @staticmethod
    def _pr(d: dict[str, Any]) -> GhPr:
        state = "merged" if d.get("merged_at") else ("closed" if d.get("state") == "closed" else "open")
        return GhPr(
            number=d["number"],
            url=d.get("html_url") or "",
            state=state,
            merged_at=d.get("merged_at") or None,
            merge_commit_sha=d.get("merge_commit_sha") or "" if d.get("merged_at") else "",
            head=(d.get("head") or {}).get("ref", ""),
            head_sha=(d.get("head") or {}).get("sha", "") or "",
            updated_at=d.get("updated_at") or "",
            base=(d.get("base") or {}).get("ref", ""),
            title=d.get("title") or "",
            body=d.get("body") or "",
            mergeable=d.get("mergeable"),
            mergeable_state=d.get("mergeable_state") or "",
            draft=bool(d.get("draft")),
        )

    # ------------------------------------------------------------------ GitHub protocol

    def repo(self) -> RepoInfo:
        if self._info is None:
            data = self._get(f"repos/{self._repo}")
            user = self._get("user")
            owner, name = self._repo.split("/", 1)
            self._info = RepoInfo(
                owner=owner,
                name=name,
                default_branch=data.get("default_branch") or "main",
                viewer_login=user.get("login") if isinstance(user, dict) else None,
                url=data.get("html_url") or f"https://github.com/{self._repo}",
                visibility=(data.get("visibility") or ("private" if data.get("private") else "public"))
                if isinstance(data, dict) and ("visibility" in data or "private" in data) else None,
            )
        return self._info

    def list_open_issues(self, limit: int = 200) -> list[GhIssue]:
        raw = self._get(self._repo_path(f"issues?state=open&per_page={_PER_PAGE}"), paginate=True)
        issues = [self._issue(d) for d in raw if isinstance(d, dict) and "pull_request" not in d]
        issues.sort(key=lambda i: i.created_at, reverse=True)
        return issues[:limit]

    def get_issue(self, number: int) -> GhIssueDetail:
        issue = self._issue(self._get(self._repo_path(f"issues/{number}")))
        comments = self._latest_comments(number, issue.comments_count)
        return GhIssueDetail(**issue.model_dump(), comments=comments)

    def list_blocked_by(self, number: int) -> list[GhBlocker]:
        raw = self._get(self._repo_path(f"issues/{number}/dependencies/blocked_by?per_page={_PER_PAGE}"), paginate=True)
        return [self._blocker(d) for d in raw if isinstance(d, dict) and "number" in d]

    def add_blocked_by(self, number: int, blocker: int) -> None:
        data = self._get(self._repo_path(f"issues/{blocker}"))
        issue_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(issue_id, int):
            raise GitHubError(f"cannot read the id of issue #{blocker}")
        try:
            self._run("POST", self._repo_path(f"issues/{number}/dependencies/blocked_by"), {"issue_id": issue_id})
        except GitHubError as exc:
            if "422" in str(exc) and "already" in str(exc).lower():
                return  # the link exists
            raise

    def list_sub_issues(self, number: int) -> list[GhSubIssue]:
        raw = self._get(self._repo_path(f"issues/{number}/sub_issues?per_page={_PER_PAGE}"), paginate=True)
        return [
            GhSubIssue(
                number=d["number"], state="closed" if d.get("state") == "closed" else "open",
                state_reason=d.get("state_reason"), url=d.get("html_url") or "", title=d.get("title") or "",
            )
            for d in raw or [] if isinstance(d, dict) and "number" in d
        ]

    def add_sub_issue(self, parent: int, child: int) -> None:
        data = self._get(self._repo_path(f"issues/{child}"))
        issue_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(issue_id, int):
            raise GitHubError(f"cannot read the id of issue #{child}")
        try:
            self._run("POST", self._repo_path(f"issues/{parent}/sub_issues"), {"sub_issue_id": issue_id})
        except GitHubError as exc:
            if "422" in str(exc) and "already" in str(exc).lower():
                return  # the link exists
            raise

    def parent_issue(self, number: int) -> int | None:
        try:
            data = self._get(self._repo_path(f"issues/{number}/parent"))
        except _NotFound:
            return None
        return int(data["number"]) if isinstance(data, dict) and isinstance(data.get("number"), int) else None

    def _latest_comments(self, number: int, count: int) -> list[GhComment]:
        if count <= 0:
            return []
        base = self._repo_path(f"issues/{number}/comments?per_page={_PER_PAGE}")
        last_page = (count + _PER_PAGE - 1) // _PER_PAGE
        raw: list[dict[str, Any]] = self._get(f"{base}&page={last_page}") or []
        if len(raw) < _PER_PAGE and last_page > 1:
            previous = self._get(f"{base}&page={last_page - 1}") or []
            raw = previous + raw
        return [self._comment(d) for d in raw[-_PER_PAGE:] if _trusted(d)]

    def ensure_labels(self, labels: list[LabelSpec]) -> None:
        existing = {d["name"].lower() for d in self._get(self._repo_path(f"labels?per_page={_PER_PAGE}"), paginate=True)}
        for name, color, description in labels:
            if name.lower() in existing:
                continue
            body = {"name": name, "color": color.lstrip("#"), "description": description}
            self._run("POST", self._repo_path("labels"), body)
            existing.add(name.lower())

    def create_issue(self, title: str, body: str, labels: list[str]) -> GhIssue:
        data = self._run("POST", self._repo_path("issues"), {"title": title, "body": body, "labels": labels})
        return self._issue(data)

    def put_file(self, branch: str, path: str, data: bytes, message: str) -> str:
        """Commit a file to `branch`, creating the branch from the default branch when it is missing."""
        try:
            self._get(self._repo_path(f"git/ref/heads/{quote(branch, safe='/')}"))
        except GitHubError as exc:
            if not (isinstance(exc, _NotFound) or "404" in str(exc)):
                raise
            sha = self.get_ref_sha(self.default_branch())
            self._run("POST", self._repo_path("git/refs"), {"ref": f"refs/heads/{branch}", "sha": sha})
        route = self._repo_path(f"contents/{quote(path, safe='/')}")
        body: dict[str, Any] = {"message": message, "content": base64.b64encode(data).decode(), "branch": branch}
        try:
            existing = self._get(f"{route}?ref={quote(branch, safe='/')}")
            if isinstance(existing, dict) and existing.get("sha"):
                body["sha"] = existing["sha"]  # the same path again replaces the file
        except GitHubError as exc:
            if not (isinstance(exc, _NotFound) or "404" in str(exc)):
                raise
        self._run("PUT", route, body)
        return f"https://github.com/{self._repo}/blob/{branch}/{quote(path, safe='/')}?raw=true"

    def create_issue_on(self, repo: str, title: str, body: str) -> GhIssue:
        """Open an issue on another repository (the manager's "Report to mifal"); no labels."""
        if repo.count("/") != 1 or any(c.isspace() for c in repo):
            raise GitHubError(f"Invalid repository {repo!r}: expected owner/name")
        data = self._run("POST", f"repos/{repo}/issues", {"title": title, "body": body})
        return self._issue(data)

    def list_labels(self) -> list[tuple[str, str]]:
        raw = self._get(self._repo_path(f"labels?per_page={_PER_PAGE}"), paginate=True)
        return [(str(d["name"]), str(d.get("color") or "ededed")) for d in raw or [] if isinstance(d, dict) and d.get("name")]

    def add_labels(self, number: int, labels: list[str]) -> None:
        if labels:
            self._run("POST", self._repo_path(f"issues/{number}/labels"), {"labels": labels})

    def remove_labels(self, number: int, labels: list[str]) -> None:
        for name in labels:
            try:
                self._run("DELETE", self._repo_path(f"issues/{number}/labels/{quote(name, safe='')}"))
            except _NotFound:
                continue

    def create_comment(self, number: int, body: str) -> int:
        data = self._run("POST", self._repo_path(f"issues/{number}/comments"), {"body": body})
        return int(data["id"])

    def update_comment(self, comment_id: int, body: str) -> None:
        self._run("PATCH", self._repo_path(f"issues/comments/{comment_id}"), {"body": body})

    def close_issue(self, number: int, comment: str | None = None, reason: str = "completed") -> None:
        if comment:
            self.create_comment(number, comment)
        self._run("PATCH", self._repo_path(f"issues/{number}"), {"state": "closed", "state_reason": reason})

    def reopen_issue(self, number: int) -> None:
        self._run("PATCH", self._repo_path(f"issues/{number}"), {"state": "open"})

    def update_issue(self, number: int, title: str, body: str) -> None:
        self._run("PATCH", self._repo_path(f"issues/{number}"), {"title": title, "body": body})

    def find_pr(self, head: str) -> GhPr | None:
        raw =self._get(self._repo_path(f"pulls?state=all&per_page={_PER_PAGE}&head={quote(f'{self._owner}:{head}', safe='')}"))
        prs = [d for d in raw or [] if (d.get("head") or {}).get("ref") == head]
        if not prs:
            return None
        prs.sort(key=lambda d: (d.get("created_at") or "", d["number"]), reverse=True)
        return self._pr(prs[0])

    def closing_pr(self, number: int) -> GhPr | None:
        """The merged PR a closed issue was closed by: a PR that cross-references it in the timeline and is merged."""
        events = self._get(self._repo_path(f"issues/{number}/timeline?per_page={_PER_PAGE}"), paginate=True)
        numbers: list[int] = []
        for e in events if isinstance(events, list) else []:
            if not isinstance(e, dict) or e.get("event") != "cross-referenced":
                continue
            src = (e.get("source") or {}).get("issue") or {}
            repo_url = str(src.get("repository_url") or "") if isinstance(src, dict) else ""
            same_repo = repo_url.endswith(f"/repos/{self._repo}") if repo_url else True
            if isinstance(src, dict) and same_repo and src.get("pull_request") and isinstance(src.get("number"), int):
                numbers.append(src["number"])
        for n in reversed(numbers):
            pr = self._pr(self._get(self._repo_path(f"pulls/{n}")))
            if pr.state == "merged":
                return pr
        return None

    def create_pr(self, head: str, base: str, title: str, body: str, draft: bool = False) -> GhPr:
        payload: dict[str, Any] = {"head": head, "base": base, "title": title, "body": body}
        if draft:
            payload["draft"] = True
        data = self._run("POST", self._repo_path("pulls"), payload)
        return self._pr(data)

    def mark_pr_ready(self, number: int) -> None:
        # the REST API cannot undraft a PR: GraphQL's markPullRequestReadyForReview takes the PR's node id
        node_id = (self._get(self._repo_path(f"pulls/{number}")) or {}).get("node_id")
        if not node_id:
            raise GitHubError(f"GitHub did not return the node id of pull request #{number}")
        query = "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { id } } }"
        out = self._run("POST", "graphql", {"query": query, "variables": {"id": node_id}})
        if isinstance(out, dict) and out.get("errors"):  # GraphQL answers 200 with an `errors` list
            raise GitHubGraphQLError(f"GitHub refused to mark pull request #{number} ready: {out['errors']}")

    def get_pr(self, number: int) -> GhPr:
        return self._pr(self._get(self._repo_path(f"pulls/{number}")))

    def update_pr_base(self, number: int, base: str) -> None:
        path = self._repo_path(f"pulls/{number}")
        self._run("PATCH", path, {"base": base})
        # A base change fires only `edited`, which starts no `pull_request` workflow, and the rebase push before it
        # ran while the PR still targeted the blocker's branch (#922). `reopened` does start them, so the PR's CI runs
        # for the new base in the merge turn.
        # The base is already changed, so a failed close is only a missed CI trigger: leave the PR open.
        try:
            self._run("PATCH", path, {"state": "closed"})
        except GitHubError as e:
            _log.warning("PR #%s retargeted to %s but not closed to re-trigger CI: %s", number, base, e)
            return
        try:
            self._run("PATCH", path, {"state": "open"})
        except GitHubError:
            try:  # one retry: a PR left closed is not found or merged
                self._run("PATCH", path, {"state": "open"})
            except GitHubError as e:
                raise GitHubError(f"PR #{number} was retargeted to {base} but is now closed and needs reopening: {e}") from e

    def update_pr_body(self, number: int, body: str) -> None:
        self._run("PATCH", self._repo_path(f"pulls/{number}"), {"body": body})

    def close_pr(self, number: int, comment: str | None = None) -> None:
        if comment:
            self.create_comment(number, comment)
        self._run("PATCH", self._repo_path(f"pulls/{number}"), {"state": "closed"})

    def merge_pr(self, number: int, method: str = "squash", sha: str | None = None, title: str | None = None,
                 message: str | None = None) -> None:
        body: dict[str, Any] = {"merge_method": method}
        if sha:
            body["sha"] = sha
        if title and method in ("squash", "merge"):  # GitHub ignores a title for rebase
            body["commit_title"] = title
        if message and method in ("squash", "merge"):  # nor a message for rebase
            body["commit_message"] = message
        self._run("PUT", self._repo_path(f"pulls/{number}/merge"), body)

    def list_prs(self, head_prefix: str = "mifal/issue-", state: str = "all", limit: int = 100) -> list[GhPr]:
        api_state = "closed" if state == "merged" else state
        raw = self._get(self._repo_path(f"pulls?state={api_state}&per_page={_PER_PAGE}&sort=created&direction=desc"), paginate=True)
        prs = [
            self._pr(d)
            for d in raw
            if isinstance(d, dict) and (d.get("head") or {}).get("ref", "").startswith(head_prefix)
        ]
        if state in ("open", "closed", "merged"):
            prs = [p for p in prs if p.state == state]
        return prs[:limit]

    def list_pr_files(self, number: int) -> list[str]:
        raw = self._get(self._repo_path(f"pulls/{number}/files?per_page={_PER_PAGE}"), paginate=True)
        return [d["filename"] for d in raw if isinstance(d, dict) and d.get("filename")]

    def list_pr_file_stats(self, number: int) -> list[tuple[str, int, int, bool]]:
        raw = self._get(self._repo_path(f"pulls/{number}/files?per_page={_PER_PAGE}"), paginate=True)
        return [
            (d["filename"], int(d.get("additions") or 0), int(d.get("deletions") or 0), d.get("status") == "removed")
            for d in raw if isinstance(d, dict) and d.get("filename")
        ]

    def list_checks(self, sha: str) -> list[GhCheck]:
        if not sha:
            return []
        out: list[GhCheck] = []
        runs = self._get(self._repo_path(f"commits/{sha}/check-runs?per_page={_PER_PAGE}"))
        for d in (runs or {}).get("check_runs") or []:
            state = _check_run_state(d)
            out.append(GhCheck(name=d.get("name") or "check", state=state, url=d.get("html_url") or "",
                               completed_at=d.get("completed_at") or "", started_at=d.get("started_at") or ""))  # type: ignore[arg-type]
        status = self._get(self._repo_path(f"commits/{sha}/status"))
        for d in (status or {}).get("statuses") or []:
            raw = d.get("state")
            state = "success" if raw == "success" else "pending" if raw == "pending" else "failure"
            out.append(GhCheck(name=d.get("context") or "status", state=state, url=d.get("target_url") or "",
                               completed_at=(d.get("updated_at") or "") if state != "pending" else ""))  # type: ignore[arg-type]
        return out

    def run_event(self, run_id: int) -> str:
        d = self._get(self._repo_path(f"actions/runs/{run_id}"))
        return str((d or {}).get("event") or "")

    def _run_raw(self, path: str) -> bytes:
        """GET `path` and return the body as it is (an artifact zip, a job log)."""
        return self._transport.raw(path)


    def run_report(self, run_id: int, artifact: str) -> str | None:
        raw = self._get(self._repo_path(f"actions/runs/{run_id}/artifacts?per_page={_PER_PAGE}"))
        found = next((a for a in (raw or {}).get("artifacts") or [] if a.get("name") == artifact and not a.get("expired")), None)
        if found is None:
            return None
        if int(found.get("size_in_bytes") or 0) > 50_000_000:
            return None  # far bigger than any JUnit report: not read into memory
        data = self._run_raw(self._repo_path(f"actions/artifacts/{found['id']}/zip"))
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if not n.endswith("/")]
                if not names or z.getinfo(names[0]).file_size > 20_000_000:
                    return None
                return z.read(names[0]).decode("utf-8", "replace")
        except zipfile.BadZipFile as e:
            raise GitHubError(f"artifact {artifact} of run {run_id} is not a zip file") from e

    def latest_run_report(self, branch: str, artifact: str, limit: int = 10) -> tuple[str, str] | None:
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", branch):
            return None
        raw = self._get(self._repo_path(
            f"actions/runs?branch={branch}&event=schedule&status=success&per_page={max(1, min(limit, 30))}"))
        for run in (raw or {}).get("workflow_runs") or []:
            if not isinstance(run, dict) or not run.get("id") or not run.get("head_sha"):
                continue
            text = self.run_report(int(run["id"]), artifact)
            if text is not None:
                return str(run["head_sha"]), text
        return None

    def list_workflow_runs(self, workflow: str, limit: int = 5) -> list[GhWorkflowRun]:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}\.ya?ml", workflow):
            return []
        raw = self._get(self._repo_path(f"actions/workflows/{workflow}/runs?status=completed&per_page={max(1, min(limit, 30))}"))
        out: list[GhWorkflowRun] = []
        for run in (raw or {}).get("workflow_runs") or []:
            if isinstance(run, dict) and run.get("id") and run.get("head_sha"):
                out.append(GhWorkflowRun(id=int(run["id"]), head_sha=str(run["head_sha"]), url=str(run.get("html_url") or ""),
                                         conclusion=str(run.get("conclusion") or "")))
        return out

    def failed_job_log(self, run_id: int) -> str:
        raw = self._get(self._repo_path(f"actions/runs/{run_id}/jobs?filter=latest&per_page={_PER_PAGE}"))
        logs = []
        for job in (raw or {}).get("jobs") or []:
            if job.get("conclusion") in ("failure", "timed_out", "cancelled"):
                try:
                    text = self._run_raw(self._repo_path(f"actions/jobs/{job['id']}/logs")).decode("utf-8", "replace")[-2_000_000:]  # the tail has the failures
                    logs.append(f"{JOB_MARK} {job.get('name') or job['id']}\n{text}")  # #1481: lets the CI step read each job on its own
                except _NotFound:
                    continue  # the log expired or the job never started
        return "\n".join(logs)

    def rerun_failed_jobs(self, run_id: int) -> None:
        self._run("POST", self._repo_path(f"actions/runs/{run_id}/rerun-failed-jobs"))

    def list_reviews(self, pr_number: int) -> list[GhReview]:
        raw = self._get(self._repo_path(f"pulls/{pr_number}/reviews?per_page={_PER_PAGE}"), paginate=True)
        return [
            GhReview(
                id=d["id"],
                author=_login(d.get("user")),
                state=d.get("state") or "",
                body=d.get("body") or "",
                submitted_at=d.get("submitted_at") or "",
                commit_id=d.get("commit_id") or "",
            )
            for d in raw
            if _trusted(d)
        ]

    def list_review_comments(self, pr_number: int, review_id: int) -> list[GhReviewComment]:
        raw = self._get(
            self._repo_path(f"pulls/{pr_number}/reviews/{review_id}/comments?per_page={_PER_PAGE}"), paginate=True
        )
        return [
            GhReviewComment(
                id=d["id"],
                review_id=review_id,
                author=_login(d.get("user")),
                path=d.get("path") or "",
                line=d.get("line") if d.get("line") is not None else d.get("original_line"),
                body=d.get("body") or "",
            )
            for d in raw
            if _trusted(d)
        ]

    # ------------------------------------------------------------------ skills library: repository contents

    def default_branch(self) -> str:
        data = self._get(f"repos/{self._repo}")
        return (data or {}).get("default_branch") or "main"

    def pages_url(self) -> str | None:
        """The GitHub Pages site of the repo (`GET /repos/{o}/{r}/pages` → `html_url`); None when it has none."""
        try:
            data = self._get(f"repos/{self._repo}/pages")
        except GitHubError:  # 404: no Pages site
            return None
        url = (data or {}).get("html_url") if isinstance(data, dict) else None
        return str(url) if url else None

    def get_ref_sha(self, ref: str) -> str:
        """The commit a branch, tag or sha points at (`GET commits/<ref>`); HTTP 404 when it does not exist."""
        data = self._get(self._repo_path(f"commits/{quote(ref, safe='/')}"))
        sha = (data or {}).get("sha") if isinstance(data, dict) else None
        if not sha:
            raise GitHubError(f"GitHub returned no commit for {ref!r}")
        return str(sha)

    def list_tree(self, sha: str) -> tuple[list[GhTreeEntry], bool]:
        data = self._get(self._repo_path(f"git/trees/{quote(sha, safe='')}?recursive=1"))
        data = data if isinstance(data, dict) else {}
        entries = [
            GhTreeEntry(path=d["path"], type=d.get("type") or "blob", mode=str(d.get("mode") or ""),
                        sha=d.get("sha") or "", size=int(d.get("size") or 0))
            for d in data.get("tree") or [] if isinstance(d, dict) and d.get("path")
        ]
        return entries, bool(data.get("truncated"))

    def get_blob(self, sha: str) -> bytes:
        data = self._get(self._repo_path(f"git/blobs/{quote(sha, safe='')}"))
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            raise GitHubError(f"Unexpected blob response for {sha}")
        try:
            return base64.b64decode(data.get("content") or "")
        except ValueError as e:
            raise GitHubError(f"Cannot decode blob {sha}") from e


# ------------------------------------------------------------------ doctor helpers


def gh_version(gh: str = "gh") -> str | None:
    """The installed gh version (e.g. "2.95.0"), or None when gh is missing."""
    try:
        proc = subprocess.run([gh, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    m = re.search(r"gh version (\S+)", proc.stdout)
    return m.group(1) if m else (proc.stdout.strip().splitlines() or [None])[0]


def gh_auth_login(gh: str = "gh") -> tuple[bool, str | None, str]:
    """(authenticated, login, detail) via `gh api user`."""
    try:
        proc = subprocess.run([gh, "api", "user"], capture_output=True, text=True, timeout=20)
    except FileNotFoundError:
        return False, None, "GitHub CLI (gh) is not installed"
    except subprocess.TimeoutExpired:
        return False, None, "gh api user timed out"
    if proc.returncode != 0:
        detail = _tail(proc.stderr or proc.stdout)
        if _NOT_LOGGED_IN.search(detail):
            return False, None, "gh is not logged in: run `gh auth login`"
        return False, None, detail or "gh api user failed"
    try:
        login = json.loads(proc.stdout).get("login")
    except (ValueError, AttributeError):
        return False, None, "Unexpected response from gh api user"
    return True, login, f"Logged in as {login}"
