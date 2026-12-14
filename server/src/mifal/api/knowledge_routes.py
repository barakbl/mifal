"""Repo profile, env candidates and the CLAUDE.md pull request under `/api/repos/{repo}` (docs/repo-knowledge.md §1, §8, §9)."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session

from .. import claude_md, envvars, repo_base
from .. import profile as profile_mod
from ..hub import RepoContext
from ..runtime.ports import GitError, GitHubError
from ..schemas import (
    EnvCandidate,
    KnowledgePrResult,
    RepoProfileView,
    RunRef,
)
from . import brain_routes
from .deps import ApiError, ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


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
        repo_base.refresh_staleness(ctx.extra, ctx.project, ports.git, ports.github)
        if ports is not None and profile is not None else (False, None)
    )
    ref = _explore_ref(ctx)
    return RepoProfileView(profile=profile, stale=stale, checked_at=checked_at, verifying=ref is not None, explore_run=ref)


# -- per-part checks (#797) ------------------------------------------------------------------------


@router.post("/checks/updates/accept")
def accept_check_update(request: Request, id: str) -> RepoProfileView:
    """Write the new per-part version of a check script the owner had edited (the old text stays in `.history/`)."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as session:
        if not profile_mod.accept_check_update(ctx.project, session, id):
            raise ApiError(404, "No such pending check update", "not_found")
    return get_profile(request)


@router.post("/checks/updates/dismiss")
def dismiss_check_update(request: Request, id: str) -> RepoProfileView:
    """Keep the owner's script; forget the offered one."""
    ctx = ctx_of(request)
    if not profile_mod.dismiss_check_update(ctx.project, id):
        raise ApiError(404, "No such pending check update", "not_found")
    return get_profile(request)


@router.post("/checks/coverage/dismiss")
def dismiss_coverage_notice(request: Request) -> RepoProfileView:
    """The coverage notice in the Inbox is read: it does not come back until the notes change."""
    ctx = ctx_of(request)
    profile_mod.dismiss_coverage_notice(ctx.project)
    return get_profile(request)


# -- env ------------------------------------------------------------------------------------------


@router.get("/env")
def get_env(request: Request) -> list[EnvCandidate]:
    return envvars.env_candidates(ctx_of(request).project)


# -- CLAUDE.md pull request -------------------------------------------------------------------------


@router.post("/knowledge/claude-md/pr")
async def open_pr(request: Request) -> KnowledgePrResult:
    """One PR with the brain's team notes (`team: true`) that CLAUDE.md does not have yet."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    ports = ctx.runtime.ports
    if ports.git is None or ports.github is None:
        raise ApiError(409, "This repo has no GitHub remote configured", "github_not_configured")
    vault, repo = brain_routes.vault_of(ctx), brain_routes.repo_name(ctx)
    entries: list[claude_md.ClaudeMdEntry] = []
    if repo is not None and (vault.path / ".git").exists():
        text = await asyncio.to_thread(claude_md.read_claude_md, ctx.project.root)
        entries = await asyncio.to_thread(claude_md.team_entries, vault, repo, text)
    if not entries:
        raise ApiError(409, "No team notes that CLAUDE.md does not have yet", "nothing_approved")
    try:
        open_prs = await asyncio.to_thread(ports.github.list_prs, claude_md.PR_BRANCH_PREFIX, "open")
    except GitHubError as exc:
        raise ApiError(502, f"Could not check for an open CLAUDE.md pull request: {exc}") from exc
    if open_prs:  # the notes stay "missing" from CLAUDE.md until it merges: do not open a duplicate
        raise ApiError(
            409, f"A CLAUDE.md pull request is already open: {open_prs[0].url or '#' + str(open_prs[0].number)}",
            "pr_already_open",
        )
    base = await asyncio.to_thread(repo_base.base_branch_of, ctx.project, ports.github)
    lock = getattr(ctx.runtime, "git_lock", None)
    named = getattr(ctx.runtime, "git", None)
    try:
        if isinstance(lock, asyncio.Lock):  # fetch + worktree: never concurrently with a run's git work
            async with (named("opening the CLAUDE.md PR") if callable(named) else lock):
                result = await asyncio.to_thread(
                    claude_md.open_claude_md_pr, ctx.project, ports.git, ports.github, base, entries,
                )
        else:
            result = await asyncio.to_thread(
                claude_md.open_claude_md_pr, ctx.project, ports.git, ports.github, base, entries,
            )
        ctx.bus.knowledge()
        return result
    except claude_md.NothingToPropose as exc:
        raise ApiError(409, str(exc), "nothing_approved") from exc
    except (GitError, GitHubError) as exc:
        raise ApiError(502, f"Could not open the pull request: {exc}") from exc
