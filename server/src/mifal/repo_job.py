"""The "Add repo" job (#1019): create a new GitHub project or clone one, step by step, resumable.

Create: folder, git_init, starter_files, gh_repo_create, commit, push, add. Clone: folder, clone, add.

- The state of a job is one JSON file per folder under `<mifal home>/add-jobs/` (the user's folder stays clean). It is
  written after every step change, so a restart or a reopened dialog finds the job where it was.
- Every step first looks at what is already there (the folder, `.git`, the remote, the commit, the registry), so a
  retry from the failed step, or a step that half ran before a crash, never repeats work or fails on its own leftovers.
- Nothing is ever deleted: not a folder, not a file, not a GitHub repo. A failed job leaves everything it made.
- Progress goes on the bus as `{"type": "add_job", "job": {...}}` after every change.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import repo_review
from .github.account import AccountRepo, GitHubAccountPort, parse_github_ref
from .runtime.ports import GitHubError
from .runtime.redact import default_redactor
from .schemas import AddJob, AddJobRequest, AddJobStep, JobKind, JobStepId
from .util import atomic_write, iso
from .vcs import git_safe

log = logging.getLogger("mifal.add_job")

CREATE_STEPS: tuple[JobStepId, ...] = ("folder", "git_init", "starter_files", "gh_repo_create", "commit", "push", "add")
CLONE_STEPS: tuple[JobStepId, ...] = ("folder", "clone", "add")
GIT_TIMEOUT_S = 300
THREAD_NAME = "mifal-add-job"
JOIN_TIMEOUT_S = 30


class JobError(Exception):
    """A step failed. The message is safe to show: one line, `<what happened>. next: <what to do>`."""

    def __init__(self, message: str, status: int = 409, reason: str = "job_failed") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.reason = reason


@dataclass
class Hooks:
    """What the job needs from the rest of mifal; the hub provides them, tests can stub them."""

    account: Callable[[], GitHubAccountPort]
    #: register `folder` as a repo (explore: queue the explorer now); returns the repo id. Idempotent for a known path.
    register: Callable[[Path, bool], str]
    #: after `register` of a created repo: remember to explore it after its first merged PR, and seed the design workflow
    after_create: Callable[[str, Path, bool], None]
    publish: Callable[[dict[str, Any]], None]


def folder_key(folder: Path) -> str:
    return hashlib.sha1(str(folder).encode("utf-8")).hexdigest()[:20]


def _now() -> str:
    return iso(datetime.now(timezone.utc))


def steps_for(kind: JobKind) -> tuple[JobStepId, ...]:
    return CREATE_STEPS if kind == "create" else CLONE_STEPS


def _git(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        out = git_safe.run(
            ["git", *args], cwd=folder, env=env, capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired:
        raise JobError(f"git {args[0]} took too long. next: check your network and retry") from None
    except OSError:
        raise JobError("git could not be run. next: install git and retry") from None
    if check and out.returncode != 0:
        detail = default_redactor().text((out.stderr or out.stdout).strip().splitlines()[-1] if (out.stderr or out.stdout).strip() else "")
        raise JobError(f"git {args[0]} failed{': ' + detail if detail else ''}. next: fix that and retry")
    return out


class AddJobs:
    def __init__(self, root: Path, hooks: Hooks) -> None:
        self.dir = root / "add-jobs"
        self.hooks = hooks
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}
        self._stopping = threading.Event()

    # ------------------------------------------------------------------ store

    def _path(self, folder: Path) -> Path:
        return self.dir / f"{folder_key(folder)}.json"

    def _load(self, folder: Path) -> dict[str, Any] | None:
        try:
            return json.loads(self._path(folder).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            log.warning("add job state %s is unreadable", self._path(folder).name)
            return None

    def _save(self, state: dict[str, Any]) -> None:
        state["updated_at"] = _now()
        atomic_write(self._path(Path(state["folder"])), json.dumps(state, indent=1))

    def _view(self, state: dict[str, Any]) -> AddJob:
        from .fs_browse import display

        req = AddJobRequest.model_validate(state["request"])
        failed = next((s for s in state["steps"] if s["status"] == "failed"), None)
        github = f"{req.owner}/{req.name}" if req.kind == "create" else state.get("github")
        if failed is None and state["status"] == "interrupted":
            failed = next((s for s in state["steps"] if s["status"] != "done"), None)
        return AddJob(
            id=state["id"], kind=req.kind, folder=state["folder"], display=display(Path(state["folder"])),
            github=github, visibility=req.visibility, steps=[AddJobStep(**s) for s in state["steps"]],
            status=state["status"], repo_id=state.get("repo_id"), failed_step=failed["id"] if failed else None,
            error=failed.get("error") if failed else None, updated_at=state["updated_at"],
        )

    def _emit(self, state: dict[str, Any]) -> None:
        self._save(state)
        try:
            self.hooks.publish({"type": "add_job", "job": self._view(state).model_dump(mode="json")})
        except Exception:  # noqa: BLE001 - progress is a courtesy; the state file is the truth
            log.exception("could not publish add job progress")

    # ------------------------------------------------------------------ api

    def get_for_folder(self, folder: Path) -> AddJob | None:
        state = self._load(folder)
        return self._view(state) if state else None

    def get(self, job_id: str) -> AddJob | None:
        state = self._find(job_id)
        return self._view(state) if state else None

    def list(self) -> list[AddJob]:
        out: list[AddJob] = []
        if self.dir.is_dir():
            for f in sorted(self.dir.glob("*.json")):
                try:
                    out.append(self._view(json.loads(f.read_text(encoding="utf-8"))))
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(out, key=lambda j: j.updated_at, reverse=True)

    def _find(self, job_id: str) -> dict[str, Any] | None:
        if self.dir.is_dir():
            for f in self.dir.glob("*.json"):
                try:
                    state = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if state.get("id") == job_id:
                    return state
        return None

    def recover(self) -> int:
        """At startup: a job left `running` by a stopped server becomes `interrupted` (retry resumes it)."""
        n = 0
        for job in self.list():
            if job.status == "running":
                state = self._load(Path(job.folder))
                if state is not None:
                    state["status"] = "interrupted"
                    for s in state["steps"]:
                        if s["status"] == "running":
                            s["status"] = "pending"
                    self._emit(state)
                    n += 1
        return n

    def create_job(self, req: AddJobRequest, folder: Path) -> AddJob:
        """Store a new job for `folder` (replacing a finished or stopped one). A running job is refused."""
        with self._lock:
            old = self._load(folder)
            if old is not None and old["status"] == "running" and self._alive(old["id"]):
                raise JobError(
                    "This folder is already being set up. next: wait for it to finish", 409, "job_running"
                )
            state = {
                "id": folder_key(folder) + "-" + hashlib.sha1(_now().encode()).hexdigest()[:6],
                "folder": str(folder), "request": req.model_dump(mode="json"), "status": "running",
                "steps": [{"id": s, "status": "pending", "error": None} for s in steps_for(req.kind)],
                "repo_id": None, "ctx": {},
            }
            self._emit(state)
            return self._view(state)

    def retry(self, job_id: str) -> AddJob:
        with self._lock:
            state = self._find(job_id)
            if state is None:
                raise JobError("There is no such job. next: start it again", 404, "job_not_found")
            if state["status"] == "running" and self._alive(job_id):
                raise JobError("This job is already running. next: wait for it", 409, "job_running")
            if state["status"] == "done":
                raise JobError("This job is already done. next: nothing to retry", 409, "job_done")
            for s in state["steps"]:
                if s["status"] != "done":
                    s["status"], s["error"] = "pending", None
            state["status"] = "running"
            self._emit(state)
            return self._view(state)

    def _alive(self, job_id: str) -> bool:
        t = self._threads.get(job_id)
        return t is not None and t.is_alive()

    def spawn(self, job_id: str) -> None:
        """Run the job on a `mifal-add-job` thread (joined by `stop`)."""
        t = threading.Thread(target=self.run, args=(job_id,), name=THREAD_NAME, daemon=True)
        with self._lock:
            self._threads[job_id] = t
        t.start()

    def join(self, job_id: str, timeout: float = JOIN_TIMEOUT_S) -> None:
        t = self._threads.get(job_id)
        if t is not None:
            t.join(timeout)

    def stop(self) -> None:
        """Server stopping: running jobs stop after their current step and stay resumable."""
        self._stopping.set()
        for t in list(self._threads.values()):
            t.join(JOIN_TIMEOUT_S)

    # ------------------------------------------------------------------ run

    def run(self, job_id: str) -> AddJob:
        """Run every step that is not done, in order, stopping at the first failure. Blocking; `spawn` threads it."""
        state = self._find(job_id)
        if state is None:
            raise JobError("There is no such job. next: start it again", 404, "job_not_found")
        req = AddJobRequest.model_validate(state["request"])
        folder = Path(state["folder"])
        state["status"] = "running"
        self._emit(state)
        for step in state["steps"]:
            if step["status"] == "done":
                continue
            if self._stopping.is_set():
                state["status"] = "interrupted"
                self._emit(state)
                return self._view(state)
            step.update(status="running", error=None)
            self._emit(state)
            try:
                getattr(self, f"_step_{step['id']}")(req, folder, state)
            except JobError as exc:
                step.update(status="failed", error=exc.message)
                state["status"] = "failed"
                self._emit(state)
                return self._view(state)
            except GitHubError as exc:
                step.update(status="failed", error=_github_message(exc))
                state["status"] = "failed"
                self._emit(state)
                return self._view(state)
            except Exception as exc:  # noqa: BLE001 - shown as the step's error, never swallowed
                log.exception("add job step %s failed", step["id"])
                step.update(status="failed", error=f"{type(exc).__name__} in this step. next: retry, or check the log")
                state["status"] = "failed"
                self._emit(state)
                return self._view(state)
            step["status"] = "done"
            self._emit(state)
        state["status"] = "done"
        self._emit(state)
        return self._view(state)

    # ------------------------------------------------------------------ steps (each one idempotent)

    def _step_folder(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        if folder.exists() and not folder.is_dir():
            raise JobError("That path is a file, not a folder. next: pick another folder")
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise JobError("The folder can't be created. next: pick a folder you can write to") from None
        if req.kind == "clone" and not (folder / ".git").exists() and any(folder.iterdir()):
            raise JobError("That folder is not empty. next: pick an empty folder or a new name")

    def _step_git_init(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        if not (folder / ".git").exists():
            _git(folder, "init", "-q", "-b", "main")

    def _step_starter_files(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        readme = folder / "README.md"
        if not any(p.name.lower().startswith("readme") for p in folder.iterdir()):
            text = f"# {req.name}\n" + (f"\n{req.description}\n" if req.description else "")
            readme.write_text(text, encoding="utf-8")
        ignore = folder / ".gitignore"
        if not ignore.exists():
            ignore.write_text(".DS_Store\n", encoding="utf-8")

    def _step_gh_repo_create(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        account = self.hooks.account()
        ctx = state.setdefault("ctx", {})
        if not ctx.get("remote_created"):
            existing = account.get_repo(req.owner, req.name)
            if existing is not None and self._origin(folder) != existing.clone_url:
                raise JobError(
                    f"{req.owner}/{req.name} already exists on GitHub. next: go back and pick another name",
                    409, "name_taken",
                )
            repo = existing or account.create_repo(req.owner, req.name, req.visibility == "private", req.description)
            ctx["remote_created"] = True
            ctx["clone_url"] = repo.clone_url
            self._save(state)
        self._set_origin(folder, ctx["clone_url"])

    @staticmethod
    def _origin(folder: Path) -> str | None:
        out = _git(folder, "remote", "get-url", "origin", check=False)
        return out.stdout.strip() if out.returncode == 0 else None

    def _set_origin(self, folder: Path, url: str) -> None:
        current = self._origin(folder)
        if current == url:
            return
        if current is None:
            _git(folder, "remote", "add", "origin", url)
        else:
            raise JobError("This folder already has another `origin` remote. next: remove it with git, then retry")

    def _step_commit(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        self._refuse_big_files(folder)  # #1570: GitHub refuses the push, but the first commit would be made: Retry would fail for good
        _git(folder, "add", "-A")
        staged = _git(folder, "diff", "--cached", "--quiet", check=False).returncode != 0
        has_head = _git(folder, "rev-parse", "--verify", "-q", "HEAD", check=False).returncode == 0
        if not staged and has_head:
            return
        ident: list[str] = []
        if not _git(folder, "config", "user.email", check=False).stdout.strip():
            ident = ["-c", "user.name=mifal", "-c", "user.email=mifal@localhost"]
        _git(folder, *ident, "commit", "-q", "--allow-empty", "-m", "Initial commit")

    @staticmethod
    def _refuse_big_files(folder: Path) -> None:
        """No commit while a file over 100 MB would be in it: name the files and say to ignore them. After they are in
        `.gitignore`, Retry commits without them (a file an earlier try staged is taken out of the index first)."""
        try:
            repo_review.unstage_ignored_big(folder)
            big = repo_review.big_files(folder)
        except repo_review.ReviewError as exc:
            raise JobError(f"{exc.message}. next: check the folder and retry") from None
        if not big:
            return
        shown = ", ".join(f"{rel} ({size / (1024 * 1024):.1f} MB)" for rel, size in big[:5])
        more = f" and {len(big) - 5} more" if len(big) > 5 else ""
        raise JobError(
            f"GitHub refuses files over 100 MB: {shown}{more}. next: add {'it' if len(big) == 1 else 'them'} to .gitignore, then retry",
            409, "big_files",
        )

    def _step_push(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        _git(folder, "push", "-q", "-u", "origin", "HEAD")

    def _step_clone(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        ref = parse_github_ref(req.source)
        if ref is None:
            raise JobError("That is not a GitHub repo. next: paste a github.com URL or owner/name", 422, "bad_source")
        repo: AccountRepo | None = self.hooks.account().get_repo(*ref)
        if repo is None:
            raise JobError(f"{ref[0]}/{ref[1]} was not found, or you can't see it. next: check the name", 404, "not_found")
        state["github"] = repo.full_name
        if (folder / ".git").exists():
            if self._origin(folder) not in (repo.clone_url, f"https://github.com/{repo.full_name}"):
                raise JobError("This folder is a different repo. next: pick another folder")
            return
        _git(folder.parent, "clone", "-q", repo.clone_url, str(folder))

    def _step_add(self, req: AddJobRequest, folder: Path, state: dict[str, Any]) -> None:
        creating = req.kind == "create"
        repo_id = self.hooks.register(folder, not creating)
        state["repo_id"] = repo_id
        if creating:
            self.hooks.after_create(repo_id, folder, req.seed_design)


def _github_message(exc: GitHubError) -> str:
    text = default_redactor().text(str(exc))
    if "401" in text or "not logged in" in text.lower():
        return "GitHub did not accept your login. next: run `gh auth login`, then retry"
    if "403" in text:
        return "GitHub refused this (no permission, or a rate limit). next: check your access and retry"
    if "422" in text and "already" in text.lower():
        return "That repo name is already taken on GitHub. next: go back and pick another name"
    return f"GitHub could not be reached or refused the request. next: check your network and retry ({text[-120:]})"
