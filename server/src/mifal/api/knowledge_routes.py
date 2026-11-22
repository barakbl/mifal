"""Repo profile, env candidates and the Knowledge inbox under `/api/repos/{repo}` (docs/repo-knowledge.md §1, §8, §9)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam

from .. import envvars, knowledge
from .. import profile as profile_mod
from ..claude_memory import memory_dir
from ..hub import RepoContext
from ..runtime.ports import GitError, GitHub, GitHubError
from ..schemas import (
    EnvCandidate,
    KnowledgeItem,
    KnowledgePrResult,
    KnowledgeView,
    PrRef,
    RepoProfileView,
    RunRef,
    UpdateKnowledgeRequest,
)
from .deps import ApiError, ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

ItemParam = Annotated[str, PathParam(pattern=r"^k[0-9]{8}T[0-9]{6}-[0-9a-f]{4}$")]
HISTORY_LIMIT = 50
_OPEN_STATUSES = ("pending", "approved")


def store_of(ctx: RepoContext) -> knowledge.KnowledgeStore:
    def changed() -> None:
        ctx.bus.knowledge()
        try:
            ctx.bus.parent.repos()  # the nav badge (RepoSummary.knowledge_pending)
        except AttributeError:
            pass

    return knowledge.KnowledgeStore(ctx.project, changed)


def _github(ctx: RepoContext) -> GitHub | None:
    return ctx.runtime.ports.github if ctx.runtime is not None else None


# -- profile ------------------------------------------------------------------------------------


def _explore_ref(ctx: RepoContext) -> RunRef | None:
    if ctx.runtime is None:
        return None
    try:
        run = next((r for r in ctx.runtime.index.active() if r.kind == "explore"), None)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - a stub runtime without an index
        return None
    return RunRef(ticket=run.ticket, seq=run.seq) if run is not None else None


@router.get("/profile")
def get_profile(request: Request) -> RepoProfileView:
    ctx = ctx_of(request)
    try:
        profile = profile_mod.load_profile(ctx.project)
    except Exception:  # noqa: BLE001 - a broken profile.json reads as "none yet"
        log.exception("could not read the repo profile of %s", ctx.id)
        profile = None
    ports = ctx.runtime.ports if ctx.runtime is not None else None
    stale, checked_at = (
        knowledge.refresh_staleness(ctx.extra, ctx.project, ports.git, ports.github)
        if ports is not None and profile is not None else (False, None)
    )
    ref = _explore_ref(ctx)
    return RepoProfileView(profile=profile, stale=stale, checked_at=checked_at, verifying=ref is not None, explore_run=ref)


# -- env ------------------------------------------------------------------------------------------


@router.get("/env")
def get_env(request: Request) -> list[EnvCandidate]:
    return envvars.env_candidates(ctx_of(request).project)


# -- knowledge ------------------------------------------------------------------------------------


_REMOTE_KEY = "knowledge_remote"
REMOTE_TTL_S = 60.0


def _remote_facts(ctx: RepoContext) -> tuple[PrRef | None, bool | None]:
    """(newest open mifal/knowledge-* PR, repo is public) from GitHub, cached REMOTE_TTL_S per repo (the inbox is
    refetched on every knowledge event); (None, None) when unreachable."""
    cached = ctx.extra.get(_REMOTE_KEY)
    if isinstance(cached, tuple) and time.monotonic() - cached[0] < REMOTE_TTL_S:
        return cached[1], cached[2]
    pr, public = _fetch_remote_facts(ctx)
    ctx.extra[_REMOTE_KEY] = (time.monotonic(), pr, public)
    return pr, public


def _fetch_remote_facts(ctx: RepoContext) -> tuple[PrRef | None, bool | None]:
    gh = _github(ctx)
    if gh is None:
        return None, None
    pr: PrRef | None = None
    public: bool | None = None
    try:
        prs = gh.list_prs(knowledge.PR_BRANCH_PREFIX, "open")
        if prs:
            newest = max(prs, key=lambda p: p.number)
            pr = PrRef(number=newest.number, url=newest.url)
    except Exception as exc:  # noqa: BLE001
        log.info("could not list the knowledge PRs: %s", exc)
    try:
        visibility = gh.repo().visibility
        public = None if visibility is None else visibility == "public"
    except Exception as exc:  # noqa: BLE001
        log.info("could not read the repo visibility: %s", exc)
    return pr, public


@router.get("/knowledge")
async def get_knowledge(request: Request) -> KnowledgeView:
    ctx = ctx_of(request)
    store = store_of(ctx)
    items = await asyncio.to_thread(store.list)
    live = [i for i in items if i.status in _OPEN_STATUSES]
    history = [i for i in items if i.status not in _OPEN_STATUSES][:HISTORY_LIMIT]
    shown = sorted([*live, *history], key=lambda i: (i.created_at, i.id), reverse=True)
    pr, public = await asyncio.to_thread(_remote_facts, ctx)
    return KnowledgeView(
        items=shown, counts=store.counts(), claude_md_exists=(ctx.project.root / "CLAUDE.md").is_file(),
        claude_md_pr=pr, memory_dir=str(memory_dir(ctx.project.root)), repo_public=public,
    )


def _wrong(exc: knowledge.WrongStatus) -> ApiError:
    return ApiError(409, str(exc), "wrong_status")


def _missing(item_id: str) -> HTTPException:
    return HTTPException(404, f"knowledge item {item_id} not found")


@router.patch("/knowledge/{item_id}")
def patch_item(item_id: ItemParam, body: UpdateKnowledgeRequest, request: Request) -> KnowledgeItem:
    try:
        return store_of(ctx_of(request)).update(item_id, body)
    except KeyError as exc:
        raise _missing(item_id) from exc
    except knowledge.WrongStatus as exc:
        raise _wrong(exc) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/knowledge/{item_id}/approve")
def approve_item(item_id: ItemParam, request: Request) -> KnowledgeItem:
    try:
        return store_of(ctx_of(request)).approve(item_id)
    except KeyError as exc:
        raise _missing(item_id) from exc
    except knowledge.WrongStatus as exc:
        raise _wrong(exc) from exc


@router.post("/knowledge/{item_id}/reject")
def reject_item(item_id: ItemParam, request: Request) -> KnowledgeItem:
    try:
        return store_of(ctx_of(request)).reject(item_id)
    except KeyError as exc:
        raise _missing(item_id) from exc
    except knowledge.WrongStatus as exc:
        raise _wrong(exc) from exc


@router.post("/knowledge/claude-md/pr")
async def open_pr(request: Request) -> KnowledgePrResult:
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    store = store_of(ctx)
    if not store.approved_claude_md():
        raise ApiError(409, "No approved CLAUDE.md items to open a pull request for", "nothing_approved")
    ports = ctx.runtime.ports
    if ports.git is None or ports.github is None:
        raise ApiError(409, "This repo has no GitHub remote configured", "github_not_configured")
    base = await asyncio.to_thread(knowledge.base_branch_of, ctx.project, ports.github)
    lock = getattr(ctx.runtime, "git_lock", None)
    try:
        if isinstance(lock, asyncio.Lock):  # fetch + worktree: never concurrently with a run's git work
            async with lock:
                result = await asyncio.to_thread(store.open_claude_md_pr, ports.git, ports.github, base)
        else:
            result = await asyncio.to_thread(store.open_claude_md_pr, ports.git, ports.github, base)
        ctx.extra.pop(_REMOTE_KEY, None)  # the new PR shows right away
        return result
    except knowledge.NothingApproved as exc:
        raise ApiError(409, str(exc), "nothing_approved") from exc
    except (GitError, GitHubError) as exc:
        raise ApiError(502, f"Could not open the pull request: {exc}") from exc
