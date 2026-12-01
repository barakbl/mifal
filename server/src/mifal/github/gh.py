"""GitHub access through the `gh` CLI (`gh api …`), implementing `ports.GitHub` (docs/phase2.md §4)."""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..runtime.ports import (
    GhBlocker,
    GhSubIssue,
    GhCheck,
    GhComment,
    GhIssue,
    GhIssueDetail,
    GhPr,
    GhReview,
    GhReviewComment,
    GhTreeEntry,
    GitHubError,
    GitHubRateLimited,
    LabelSpec,
    RepoInfo,
)

_PER_PAGE = 100
_NOT_LOGGED_IN = re.compile(r"not logged in|gh auth login|authentication required|no oauth token", re.I)
_HTTP_STATUS = re.compile(r"HTTP (\d{3})")


class _NotFound(GitHubError):
    """HTTP 404 from the API (callers may choose to ignore it)."""


def _parse_stream(text: str) -> list[Any]:
    """Parse one or more concatenated JSON values (what `gh api --paginate` prints)."""
    dec = json.JSONDecoder()
    out: list[Any] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        value, i = dec.raw_decode(text, i)
        out.append(value)
    return out


def _login(user: Any) -> str | None:
    return user.get("login") if isinstance(user, dict) else None


def _tail(text: str, limit: int = 300) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


class GhCliGitHub:
    """`ports.GitHub` over `gh api`. `repo` is `owner/name`."""

    def __init__(self, repo: str, cwd: Path | None = None, gh: str = "gh", timeout_s: float = 60) -> None:
        if "/" not in repo:
            raise GitHubError(f"Invalid repository {repo!r}: expected owner/name")
        self._repo = repo
        self._owner = repo.split("/", 1)[0]
        self._cwd = cwd
        self._gh = gh
        self._timeout = timeout_s
        self._info: RepoInfo | None = None

    # ------------------------------------------------------------------ transport

    def _run(self, method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
        cmd = [self._gh, "api", "-X", method, path]
        if paginate:
            cmd.append("--paginate")
        if body is not None:
            cmd += ["--input", "-"]
        try:
            proc = subprocess.run(
                cmd,
                input=json.dumps(body) if body is not None else None,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                cwd=self._cwd,
            )
        except FileNotFoundError as e:
            raise GitHubError("GitHub CLI (gh) is not installed") from e
        except subprocess.TimeoutExpired as e:
            raise GitHubError(f"GitHub request timed out after {self._timeout:g}s ({method} {path})") from e
        if proc.returncode != 0:
            err = self._error(method, path, proc.stdout, proc.stderr)
            if isinstance(err, GitHubRateLimited):
                err.reset_at = self._core_reset()
            raise err
        text = proc.stdout.strip()
        if not text:
            return None
        try:
            values = _parse_stream(text)
        except ValueError as e:
            raise GitHubError(f"Unexpected response from gh ({method} {path})") from e
        if paginate:
            merged: list[Any] = []
            for v in values:
                if isinstance(v, list):
                    merged.extend(v)
                else:
                    merged.append(v)
            return merged
        return values[0]

    @staticmethod
    def _error(method: str, path: str, stdout: str, stderr: str) -> GitHubError:
        detail = stderr.strip() or stdout.strip()
        message = ""
        try:  # gh prints the API error body on stdout as JSON
            payload = json.loads(stdout)
            if isinstance(payload, dict):
                message = str(payload.get("message", ""))
        except ValueError:
            pass
        if _NOT_LOGGED_IN.search(detail):
            return GitHubError("gh is not logged in: run `gh auth login`")
        m = _HTTP_STATUS.search(detail)
        status = int(m.group(1)) if m else None
        text = message or _tail(detail) or "request failed"
        if status == 404:
            return _NotFound(f"GitHub returned HTTP 404 for {method} {path}: {text}")
        if status in (403, 429, None) and "rate limit" in f"{message} {detail}".lower():
            return GitHubRateLimited(f"GitHub rate limit exceeded ({method} {path}): {text}")
        if status is not None:
            return GitHubError(f"GitHub returned HTTP {status} for {method} {path}: {text}")
        return GitHubError(f"gh api {method} {path} failed: {text}")

    def _core_reset(self) -> datetime | None:
        """When the REST quota refills, if it is used up. `GET rate_limit` itself does not count against it. None when
        the quota is not empty (a secondary rate limit, which clears within a minute) or the call fails."""
        try:
            proc = subprocess.run(
                [self._gh, "api", "-X", "GET", "rate_limit"], capture_output=True, text=True, timeout=self._timeout, cwd=self._cwd
            )
            core = json.loads(proc.stdout)["resources"]["core"]
            if proc.returncode != 0 or int(core["remaining"]) > 0:
                return None
            return datetime.fromtimestamp(int(core["reset"]), timezone.utc)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return None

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
        return [self._comment(d) for d in raw[-_PER_PAGE:]]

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

    def update_issue(self, number: int, title: str, body: str) -> None:
        self._run("PATCH", self._repo_path(f"issues/{number}"), {"title": title, "body": body})

    def find_pr(self, head: str) -> GhPr | None:
        raw =self._get(self._repo_path(f"pulls?state=all&per_page={_PER_PAGE}&head={quote(f'{self._owner}:{head}', safe='')}"))
        prs = [d for d in raw or [] if (d.get("head") or {}).get("ref") == head]
        if not prs:
            return None
        prs.sort(key=lambda d: (d.get("created_at") or "", d["number"]), reverse=True)
        return self._pr(prs[0])

    def create_pr(self, head: str, base: str, title: str, body: str) -> GhPr:
        data = self._run("POST", self._repo_path("pulls"), {"head": head, "base": base, "title": title, "body": body})
        return self._pr(data)

    def get_pr(self, number: int) -> GhPr:
        return self._pr(self._get(self._repo_path(f"pulls/{number}")))

    def update_pr_base(self, number: int, base: str) -> None:
        self._run("PATCH", self._repo_path(f"pulls/{number}"), {"base": base})

    def update_pr_body(self, number: int, body: str) -> None:
        self._run("PATCH", self._repo_path(f"pulls/{number}"), {"body": body})

    def merge_pr(self, number: int, method: str = "squash", sha: str | None = None) -> None:
        body: dict[str, Any] = {"merge_method": method}
        if sha:
            body["sha"] = sha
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
            if d.get("status") != "completed":
                state = "pending"
            elif d.get("conclusion") in ("success", "neutral", "skipped"):
                state = "success"
            else:
                state = "failure"
            out.append(GhCheck(name=d.get("name") or "check", state=state, url=d.get("html_url") or "",
                               completed_at=d.get("completed_at") or ""))  # type: ignore[arg-type]
        status = self._get(self._repo_path(f"commits/{sha}/status"))
        for d in (status or {}).get("statuses") or []:
            raw = d.get("state")
            state = "success" if raw == "success" else "pending" if raw == "pending" else "failure"
            out.append(GhCheck(name=d.get("context") or "status", state=state, url=d.get("target_url") or "",
                               completed_at=(d.get("updated_at") or "") if state != "pending" else ""))  # type: ignore[arg-type]
        return out

    def _run_raw(self, path: str) -> bytes:
        """GET `path` and return the body as it is (an artifact zip, a job log)."""
        try:
            proc = subprocess.run([self._gh, "api", "-X", "GET", path], capture_output=True, timeout=self._timeout,
                                  cwd=self._cwd)
        except FileNotFoundError as e:
            raise GitHubError("GitHub CLI (gh) is not installed") from e
        except subprocess.TimeoutExpired as e:
            raise GitHubError(f"GitHub request timed out after {self._timeout:g}s (GET {path})") from e
        if proc.returncode != 0:
            raise self._error("GET", path, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace"))
        return proc.stdout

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

    def failed_job_log(self, run_id: int) -> str:
        raw = self._get(self._repo_path(f"actions/runs/{run_id}/jobs?filter=latest&per_page={_PER_PAGE}"))
        logs = []
        for job in (raw or {}).get("jobs") or []:
            if job.get("conclusion") in ("failure", "timed_out", "cancelled"):
                try:
                    logs.append(self._run_raw(self._repo_path(f"actions/jobs/{job['id']}/logs")).decode("utf-8", "replace")[-2_000_000:])  # the tail has the failures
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
            )
            for d in raw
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
        ]

    # ------------------------------------------------------------------ skills library: repository contents

    def default_branch(self) -> str:
        data = self._get(f"repos/{self._repo}")
        return (data or {}).get("default_branch") or "main"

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
