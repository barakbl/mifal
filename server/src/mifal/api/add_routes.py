"""Routes of the "Add repo" dialog, server side (#1019): GitHub account access, file review, the create/clone job."""

from __future__ import annotations

import asyncio
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Iterator

from fastapi import APIRouter, Query, Request

from .. import add_repo as add_repo_mod
from .. import fs_browse as fs_browse_mod
from .. import repo_review
from ..github.account import parse_github_ref
from ..home import load_global_settings
from ..hub import Hub
from ..repo_job import JobError, _github_message
from ..runtime.ports import GitHubError
from ..schemas import (
    AddJob, AddJobList, AddJobRequest, AddOptions, GitHubOwners, GitHubRepoItem, GitHubRepoList, IgnoreRequest,
    IgnoreResult, NameFree, ParsedRef, ParseRefRequest, ReviewRequest, ReviewResult,
)
from .deps import ApiError, get_hub

router = APIRouter(prefix="/api")

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except fs_browse_mod.FsError as exc:
        raise ApiError(exc.status, exc.message, exc.reason) from None
    except repo_review.ReviewError as exc:
        raise ApiError(422, f"error: {exc.message}. next: check the folder and try again", "review_failed") from None
    except JobError as exc:
        raise ApiError(exc.status, exc.message, exc.reason) from None
    except GitHubError as exc:
        raise ApiError(502, _github_message(exc), "github_error") from None


def _added_by_github(hub: Hub) -> dict[str, str]:
    return {r.github.lower(): r.id for r in hub._all_rows() if r.github}


def _check_name(owner: str, name: str) -> None:
    if not _OWNER_RE.match(owner) or not _NAME_RE.match(name) or name in {".", ".."}:
        raise ApiError(422, "error: that is not a valid GitHub owner or name. next: use letters, digits, - _ .", "bad_name")


@router.get("/add/options")
def add_options(request: Request) -> AddOptions:
    s = load_global_settings(get_hub(request).home)
    return AddOptions(
        design_available=add_repo_mod.design_available(), owner=s.add_repo_owner, visibility=s.add_repo_visibility,
        parent=s.add_repo_parent,
    )


@router.get("/github/owners")
def github_owners(request: Request) -> GitHubOwners:
    account = add_repo_mod.account_of(get_hub(request))
    with _errors():
        owners = account.owners()
        return GitHubOwners(user=account.user(), owners=owners)


@router.get("/github/name-free")
def github_name_free(
    request: Request, owner: Annotated[str, Query(min_length=1, max_length=100)],
    name: Annotated[str, Query(min_length=1, max_length=100)],
) -> NameFree:
    _check_name(owner, name)
    with _errors():
        return NameFree(owner=owner, name=name, free=add_repo_mod.account_of(get_hub(request)).name_available(owner, name))


@router.get("/github/repos")
def github_repos(request: Request, q: Annotated[str, Query(max_length=200)] = "") -> GitHubRepoList:
    hub = get_hub(request)
    with _errors():
        found = add_repo_mod.account_of(hub).search_repos(q)
    added = _added_by_github(hub)
    items = [
        GitHubRepoItem(
            full_name=r.full_name, owner=r.owner, name=r.name, private=r.private, description=r.description,
            pushed_at=r.pushed_at, repo_id=added.get(r.full_name.lower()), already_added=r.full_name.lower() in added,
        )
        for r in found
    ]
    return GitHubRepoList(query=q, repos=items)


@router.post("/github/parse")
def github_parse(body: ParseRefRequest, request: Request) -> ParsedRef:
    ref = parse_github_ref(body.text)
    if ref is None:
        raise ApiError(
            422, "error: that is not a GitHub repo. next: paste a github.com URL or owner/name", "bad_source"
        )
    full = f"{ref[0]}/{ref[1]}"
    repo_id = _added_by_github(get_hub(request)).get(full.lower())
    return ParsedRef(owner=ref[0], name=ref[1], full_name=full, repo_id=repo_id, already_added=repo_id is not None)


@router.post("/add/review")
def add_review(body: ReviewRequest) -> ReviewResult:
    with _errors():
        folder = fs_browse_mod.resolve_in_home(body.folder)
        result = repo_review.review(folder, body.visibility)
    return result.model_copy(update={"folder": fs_browse_mod.display(folder)})


@router.post("/add/review/ignore")
def add_review_ignore(body: IgnoreRequest) -> IgnoreResult:
    with _errors():
        folder = fs_browse_mod.resolve_in_home(body.folder)
        return repo_review.add_to_gitignore(folder, body.paths)


def _validate_job(hub: Hub, body: AddJobRequest) -> Path:
    folder = fs_browse_mod.resolve_in_home(body.folder)
    if body.seed_design and (body.kind != "create" or not add_repo_mod.design_available()):
        raise ApiError(422, "error: the design workflow is not available. next: continue without it", "design_unavailable")
    rows = hub._all_rows()
    # a folder under a parent that does not exist yet is made by the job (the dialog's "new folder")
    found = fs_browse_mod.verdict(rows, str(folder)) if folder.parent.exists() else None
    kind = found.verdict if found else "empty"
    if kind == "added":
        raise ApiError(409, "error: that folder is already added. next: open it from the repo list", "already_added", repo_id=found.repo_id if found else None)
    if kind == "inside_repo":
        raise ApiError(409, "error: that folder is inside another repo. next: pick a folder outside it", "inside_repo")
    if body.kind == "create":
        _check_name(body.owner, body.name)
        if kind == "ready":
            raise ApiError(409, "error: that folder already has a GitHub remote. next: add it as an existing repo", "has_remote")
        return folder
    ref = parse_github_ref(body.source)
    if ref is None:
        raise ApiError(422, "error: that is not a GitHub repo. next: paste a github.com URL or owner/name", "bad_source")
    repo_id = _added_by_github(hub).get(f"{ref[0]}/{ref[1]}".lower())
    if repo_id is not None:
        raise ApiError(409, "error: that repo is already added. next: open it from the repo list", "already_added", repo_id=repo_id)
    if kind == "files_no_git":
        raise ApiError(409, "error: that folder is not empty. next: pick an empty folder or a new name", "not_empty")
    return folder


@router.post("/add/jobs", status_code=202)
async def add_job_start(body: AddJobRequest, request: Request) -> AddJob:
    hub = get_hub(request)
    jobs = add_repo_mod.jobs_of(hub, asyncio.get_running_loop())

    def start() -> AddJob:
        with _errors():
            folder = _validate_job(hub, body)
            job = jobs.create_job(body, folder)
        if body.kind == "create":
            add_repo_mod.remember(hub, body.owner, body.visibility, str(folder.parent))
        jobs.spawn(job.id)
        return job

    return await asyncio.to_thread(start)


@router.get("/add/jobs")
def add_job_list(request: Request, folder: Annotated[str, Query(max_length=4096)] = "") -> AddJobList:
    jobs = add_repo_mod.jobs_of(get_hub(request))
    with _errors():
        if folder:
            job = jobs.get_for_folder(fs_browse_mod.resolve_in_home(folder))
            return AddJobList(jobs=[job] if job else [])
    return AddJobList(jobs=jobs.list())


@router.get("/add/jobs/{job_id}")
def add_job_get(job_id: str, request: Request) -> AddJob:
    job = add_repo_mod.jobs_of(get_hub(request)).get(job_id)
    if job is None:
        raise ApiError(404, "error: there is no such job. next: start it again", "job_not_found")
    return job


@router.post("/add/jobs/{job_id}/retry", status_code=202)
async def add_job_retry(job_id: str, request: Request) -> AddJob:
    jobs = add_repo_mod.jobs_of(get_hub(request), asyncio.get_running_loop())

    def go() -> AddJob:
        with _errors():
            job = jobs.retry(job_id)
        jobs.spawn(job_id)
        return job

    return await asyncio.to_thread(go)
