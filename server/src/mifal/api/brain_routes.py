"""The brain under `/api/repos/{repo}/brain`: pending diff, partial approve, notes, search, update (docs/brain.md §8)."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from .. import brain, brain_index, knowledge
from ..hub import RepoContext
from ..runtime import learning_gate, librarian
from ..schemas import (
    BrainApproveRequest,
    BrainNote,
    BrainPending,
    BrainSearchHit,
    BrainView,
    KnowledgeItem,
)
from ..settings import load_settings
from .deps import ApiError, ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}/brain", dependencies=[Depends(resolve_ctx)])


def vault_of(ctx: RepoContext) -> brain.Vault:
    return brain.Vault(brain.brain_dir(load_settings(ctx.project).brain_dir))


def _repo_name(ctx: RepoContext) -> str | None:
    if ctx.runtime is None:
        return load_settings(ctx.project).repo
    return librarian.repo_name(ctx.runtime._exec_env())  # type: ignore[attr-defined]  # noqa: SLF001


def _view(ctx: RepoContext) -> BrainView:
    vault = vault_of(ctx)
    repo = _repo_name(ctx)
    if not (vault.path / ".git").exists():
        return BrainView(brain_dir=str(vault.path), pending=BrainPending())
    pending = vault.pending(repo)
    pending.updating = bool(repo and librarian.repo_lock(repo).locked())
    notes = brain_index.list_notes(vault, repo) if repo else []
    gating = learning_gate.enabled(ctx.project.home)  # toggle mifal-153-brain-evidence
    return BrainView(
        brain_dir=str(vault.path), pending=pending, notes=notes,
        raw_waiting=len(vault.waiting(repo)) if repo else 0,
        lint=brain_index.lint(vault, ctx.project.root if gating else None, repo) if repo else [],
        learning_stats=learning_gate.stats(vault, repo) if gating and repo else None,
    )


def _changed(ctx: RepoContext) -> None:
    ctx.bus.brain()
    ctx.bus.knowledge()


@router.get("")
async def get_brain(request: Request) -> BrainView:
    return await asyncio.to_thread(_view, ctx_of(request))


@router.get("/pending")
async def get_pending(request: Request) -> BrainPending:
    return await asyncio.to_thread(lambda: vault_of(ctx_of(request)).pending(_repo_name(ctx_of(request))))


@router.get("/notes")
async def get_notes(request: Request) -> list[BrainNote]:
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), _repo_name(ctx)
    if not (vault.path / ".git").exists():
        return []
    return await asyncio.to_thread(brain_index.list_notes, vault, repo)


@router.get("/search")
async def search(request: Request, q: Annotated[str, Query(min_length=1, max_length=200)]) -> list[BrainSearchHit]:
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), _repo_name(ctx)
    if not (vault.path / ".git").exists():
        return []
    return await asyncio.to_thread(brain_index.search, vault, q, repo)


@router.post("/approve")
async def approve(body: BrainApproveRequest, request: Request) -> BrainView:
    """Merge the pending branch minus the notes that are not in `accepted` (their reasons go to raw/feedback/)."""
    ctx = ctx_of(request)
    vault = vault_of(ctx)
    try:
        await asyncio.to_thread(vault.approve, body, _repo_name(ctx))
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "nothing_pending") from exc
    _changed(ctx)
    await _lint_after_approval(ctx)
    return await asyncio.to_thread(_view, ctx)


async def _lint_after_approval(ctx: RepoContext) -> None:
    """After every approval the librarian lints the brain in the background. It spends no agent run when there is
    nothing to fix (`librarian.plan`); strays and broken links it finds go to the pending queue for the next approval."""
    if ctx.runtime is None:
        return
    try:
        env = ctx.runtime._exec_env()  # type: ignore[attr-defined]  # noqa: SLF001
        repo = await asyncio.to_thread(librarian.repo_name, env)
        if repo is None:
            return
        _entries, _problems, skip = await asyncio.to_thread(librarian.plan, librarian.vault_of(env), repo, "lint")
        if skip is None:
            librarian.schedule(env, repo, "lint")
    except Exception as exc:  # noqa: BLE001 - the approval itself succeeded
        log.warning("could not schedule the lint after the approval: %s", exc)


@router.post("/reject")
async def reject(body: BrainApproveRequest, request: Request) -> BrainView:
    ctx = ctx_of(request)
    await asyncio.to_thread(vault_of(ctx).reject, body.reasons, _repo_name(ctx))
    _changed(ctx)
    return await asyncio.to_thread(_view, ctx)


@router.post("/update", status_code=202)
async def update_now(request: Request) -> dict[str, bool | str | None]:
    """"Run librarian": compile waiting raw entries and fix lint problems for this repo. `started` is False, with a
    `reason`, when there is nothing for an agent to do (`librarian.plan`): no agent run is spent then."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "the runtime is disabled", "runtime_disabled")
    env = ctx.runtime._exec_env()  # type: ignore[attr-defined]  # noqa: SLF001
    repo = await asyncio.to_thread(librarian.repo_name, env)
    if repo is None:
        raise ApiError(409, "This repo has no GitHub remote configured", "github_not_configured")
    _entries, _problems, skip = await asyncio.to_thread(librarian.plan, librarian.vault_of(env), repo, "lint")
    if skip is not None:
        return {"started": False, "reason": skip}
    started = librarian.schedule(env, repo, "lint") is not None
    return {"started": started, "reason": None}


@router.post("/promote")
async def promote(request: Request) -> list[KnowledgeItem]:
    """Team notes (`team: true`) become approved CLAUDE.md items; the existing "Open pull request" then ships them."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), _repo_name(ctx)
    if repo is None or not (vault.path / ".git").exists():
        return []
    notes = [n for n in await asyncio.to_thread(brain_index.list_notes, vault, repo) if n.team]
    pairs = [
        (n.title, brain.split_frontmatter(vault.read_note(n.path))[1].strip()) for n in notes
    ]
    store = knowledge.KnowledgeStore(ctx.project, lambda: _changed(ctx))
    return await asyncio.to_thread(store.promote_team_notes, pairs)
