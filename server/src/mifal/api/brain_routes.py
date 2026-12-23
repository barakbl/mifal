"""The brain under `/api/repos/{repo}/brain`: pending diff, partial approve, notes, search, update (docs/brain.md §8)."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request

from .. import (
    brain,
    brain_ask,
    brain_judged,
    brain_index,
    brain_map,
    brain_map_edges,
    brain_map_whole,
    brain_note,
    brain_recheck,
    brain_remember,
)
from ..hub import RepoContext
from ..runtime import brain_impact, brain_judge, brain_usage, learning_gate, librarian
from ..runtime.redact import project_redactor
from ..runtime.paths import RuntimePaths
from ..schemas import (
    BrainFillerRequest,
    BrainFillerResult,
    BrainImpact,
    BrainImpactBaseline,
    BrainImpactNote,
    BrainImpactSummary,
    BrainJudgeNote,
    BrainLetInRequest,
    FixedAfter,
    BrainApproveRequest,
    BrainAskChat,
    BrainAskProposeRequest,
    BrainAskRequest,
    BrainCandidate,
    BrainMap,
    BrainMapPosition,
    BrainMapPositionsRequest,
    BrainMapTogether,
    BrainNote,
    BrainNoteDetail,
    BrainPending,
    BrainRememberRequest,
    BrainRememberResult,
    BrainRemoveRequest,
    BrainRetiredNote,
    BrainSearchHit,
    BrainView,
)
from ..settings import load_settings
from .deps import ApiError, ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}/brain", dependencies=[Depends(resolve_ctx)])


def vault_of(ctx: RepoContext) -> brain.Vault:
    return brain.Vault(brain.brain_dir(load_settings(ctx.project).brain_dir))


def repo_name(ctx: RepoContext) -> str | None:
    if ctx.runtime is None:
        return load_settings(ctx.project).repo
    return librarian.repo_name(ctx.runtime._exec_env())  # type: ignore[attr-defined]  # noqa: SLF001


_REBUILT: set[str] = set()  # repos whose counters were rebuilt from the step folders in this process


def _with_use(ctx: RepoContext, notes: list[BrainNote]) -> list[BrainNote]:
    """The usage counters of each note (docs/brain.md §11). The first look at a repo with step folders but no counters
    rebuilds them from the files."""
    try:
        use = brain_usage.counters(ctx.engine)
        key = str(ctx.project.root)
        if not use and key not in _REBUILT:
            _REBUILT.add(key)  # once per process, even when the files hold no use: an idle list costs nothing
            brain_usage.rebuild(ctx.engine, RuntimePaths(ctx.project).root, vault_of(ctx).path)
            use = brain_usage.counters(ctx.engine)
    except Exception as exc:  # noqa: BLE001 - the list works without counters
        log.warning("could not read the brain counters: %s", exc)
        return notes
    try:
        queued = brain_recheck.open_note_ids(ctx.engine)
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the re-check queue: %s", exc)
        queued = set()
    try:
        off = brain_impact.filler_off(
            ctx.engine, vault_of(ctx), repo_name(ctx) or "", notes=notes, runtime_root=RuntimePaths(ctx.project).root,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the filler rule: %s", exc)
        off = {}
    out = []
    for n in notes:
        if n.id in queued:
            n = n.model_copy(update={"recheck_pending": True})
        if n.id in off:
            n = n.model_copy(update={"filler_off_since": brain_impact.iso_day(off[n.id])})
        u = use.get(n.id)
        if u is not None:
            n = n.model_copy(update={
                "shown": u.shown, "inlined": u.inlined, "opened": u.opened, "cited": u.cited,
                "last_used": u.last_used.isoformat() if u.last_used else None,
                "delivered": u.delivered, "relevant": u.relevant,
                "last_delivered": u.last_delivered.isoformat() if u.last_delivered else None,
            })
        out.append(n)
    return out


def _candidates(vault: brain.Vault, repo: str) -> list[BrainCandidate]:
    """The learnings seen once, soonest to expire first."""
    out = []
    for c in learning_gate.open_candidates(vault, repo):
        at = learning_gate.expires_at(c)
        out.append(BrainCandidate(
            id=c["id"], title=str(c.get("title") or ""), body_md=str(c.get("body_md") or ""), kind=str(c.get("kind") or ""),
            first_seen=str(c.get("first_seen") or ""), expires_at=at.strftime("%Y-%m-%dT%H:%M:%SZ") if at else "",
            runs_left=learning_gate.runs_left(c, vault),
        ))
    return sorted(out, key=lambda c: (c.runs_left, c.expires_at))


def _vault_problem(ctx: RepoContext, vault: brain.Vault) -> str | None:
    """The doctor's "one brain vault" message when that check fails (issue #715)."""
    from .. import doctor

    roots = doctor.registered_roots(ctx.project.home) if ctx.project.home else []
    check = doctor.check_one_vault(vault.path, [ctx.project.root, *roots])
    return None if check.status == "ok" else f"{check.detail} Fix: {check.fix}"


def _view(ctx: RepoContext) -> BrainView:
    vault = vault_of(ctx)
    repo = repo_name(ctx)
    problem = _vault_problem(ctx, vault)
    if not (vault.path / ".git").exists():
        return BrainView(brain_dir=str(vault.path), pending=BrainPending(), vault_problem=problem)
    pending = vault.pending(repo)
    pending.updating = bool(repo and librarian.repo_updating(repo))
    approval = load_settings(ctx.project).brain_approval
    if approval == "auto" and repo:
        _with_judge(vault, repo, pending)
    notes = _with_use(ctx, brain_index.list_notes(vault, repo)) if repo else []
    gating = learning_gate.enabled(ctx.project.home)  # toggle mifal-153-brain-evidence
    return BrainView(
        brain_dir=str(vault.path), vault_problem=problem, pending=pending, notes=notes,
        raw_waiting=len(vault.waiting(repo)) if repo else 0,
        lint=brain_index.lint(vault, ctx.project.root if gating else None, repo) if repo else [],
        learning_stats=learning_gate.stats(vault, repo) if gating and repo else None,
        candidates=_candidates(vault, repo) if gating and repo else [],
        approval=approval,
        auto_merged=vault.auto_merged(repo) if repo else [],
        dropped=brain_judged.dropped(vault, repo) if repo and approval == "auto" else [],
    )


def _with_judge(vault: brain.Vault, repo: str, pending: BrainPending) -> None:
    """Auto approval: the judge's sentence next to each pending note it left for the owner (only while the note is the
    text the judge read; a note that changed since has no sentence)."""
    asked = brain_judged.latest(vault, repo)
    for n in pending.notes:
        row = asked.get(n.path)
        if row is not None and row.get("verdict") == "ask" and row.get("sha") == brain_judged.note_sha(n.path, n.change, n.body_md):
            n.judge = BrainJudgeNote(reason=str(row.get("reason") or ""))
            continue
        for row in asked.values():  # the old half of a retire shows the sentence of the retired/ note
            if row.get("verdict") == "ask" and row.get("old_path") == n.path and row.get("old_sha") == brain_judged.note_sha(
                n.path, n.change, n.body_md,
            ):
                n.judge = BrainJudgeNote(reason=str(row.get("reason") or ""))
                break


def _changed(ctx: RepoContext) -> None:
    ctx.bus.brain()
    ctx.bus.knowledge()


@router.post("/remember")
async def remember(body: BrainRememberRequest, request: Request) -> BrainRememberResult:
    """An owner's decision as one raw entry; the librarian is woken (docs/brain.md §3). Refused for a mifal agent."""
    if request.headers.get("x-mifal-agent") == "1":
        raise ApiError(403, "error: a mifal agent cannot write to the brain this way. next: put it under ## Learnings in the summary", "agent_refused")
    ctx = ctx_of(request)
    repo = repo_name(ctx)
    if not repo:
        raise ApiError(409, "error: this repo has no GitHub name yet. next: mifal serve, then run it again", "github_not_configured")
    try:
        res = await asyncio.to_thread(
            brain_remember.remember, vault_of(ctx), repo, body.text, kind=body.kind, why=body.why, paths=body.paths,
            source=body.source, redactor=project_redactor(ctx.project),
        )
    except brain_remember.RememberError as e:
        raise ApiError(422, str(e)) from e
    woke = False
    if res.status == "written":
        _changed(ctx)
        if ctx.runtime is not None:
            woke = librarian.schedule(ctx.runtime._exec_env(), repo) is not None  # type: ignore[attr-defined]  # noqa: SLF001
    return BrainRememberResult(status=res.status, raw_id=res.raw_id, title=res.title, woke=woke, repo=repo)  # type: ignore[arg-type]


@router.get("")
async def get_brain(request: Request) -> BrainView:
    return await asyncio.to_thread(_view, ctx_of(request))


@router.get("/pending")
async def get_pending(request: Request) -> BrainPending:
    return await asyncio.to_thread(lambda: vault_of(ctx_of(request)).pending(repo_name(ctx_of(request))))


@router.get("/notes")
async def get_notes(request: Request) -> list[BrainNote]:
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not (vault.path / ".git").exists():
        return []
    return await asyncio.to_thread(lambda: _with_use(ctx, brain_index.list_notes(vault, repo)))


@router.get("/map")
async def get_map(request: Request, scope: Annotated[Literal["repo", "whole"], Query()] = "repo") -> BrainMap:
    """One repo's notes (plus the topics they link to), their links and the saved box positions, or with
    `scope=whole` the notes of every repo (no positions). Read-only."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not repo or not (vault.path / ".git").exists():
        return BrainMap(repo=repo or "")

    def together(ids: set[str]) -> list[BrainMapTogether]:
        try:
            return brain_map_edges.together_pairs(RuntimePaths(ctx.project).root, ids)
        except Exception as exc:  # noqa: BLE001 - the map works without the used-together lines
            log.warning("could not read which notes are used together: %s", exc)
            return []

    def pending_ids() -> set[str]:
        try:
            return {n.id for n in vault.pending(repo).notes}
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read the pending notes: %s", exc)
            return set()

    if scope == "whole":
        return await asyncio.to_thread(
            lambda: brain_map_whole.build_whole(vault, repo, lambda ns: _with_use(ctx, ns), pending_ids(), together),
        )
    return await asyncio.to_thread(
        lambda: brain_map.build(
            vault, repo, lambda ns: _with_use(ctx, ns), brain_map.load_positions(ctx.project, repo), pending_ids(), together,
        ),
    )


@router.put("/map/positions")
async def put_map_positions(body: BrainMapPositionsRequest, request: Request) -> dict[str, BrainMapPosition]:
    """Remember where boxes were dragged (null forgets one). The vault is not touched."""
    ctx = ctx_of(request)
    repo = repo_name(ctx)
    if not repo:
        raise ApiError(404, "this repo has no brain yet", "not_found")
    try:
        return await asyncio.to_thread(brain_map.save_positions, ctx.project, repo, body.positions)
    except ValueError as exc:
        raise ApiError(422, str(exc), "too_many_positions") from exc


def _impact(ctx: RepoContext) -> BrainImpact:
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not repo or not (vault.path / ".git").exists():
        return BrainImpact()
    now = brain_impact.utcnow()
    root = RuntimePaths(ctx.project).root
    events = brain_impact.scan(root, vault, repo)
    notes = brain_index.list_notes(vault, repo)
    try:
        changed = brain_impact.code_changed_ids(brain_index.lint(vault, ctx.project.root, repo))
    except Exception as exc:  # noqa: BLE001 - the flag is a courtesy
        log.warning("could not read the lint for the impact view: %s", exc)
        changed = set()
    off = brain_impact.filler_off(ctx.engine, vault, repo, now, notes=notes, runtime_root=root)
    rows, baseline = brain_impact.impact(
        events, brain_usage.counters(ctx.engine), now, window_days=None, lint_changed=changed, filler_off_since=off,
    )
    titles = {n.id: n.title for n in notes}
    return BrainImpact(
        summary=BrainImpactSummary(**brain_impact.summary(root, vault, repo, events, now)),
        baseline=BrainImpactBaseline(**baseline),
        notes=[
            BrainImpactNote(**{**r, "fixed_after": FixedAfter(**r["fixed_after"]), "title": titles.get(r["id"], "")})
            for r in rows if r["id"] in titles  # a note retired or gone is not on the page
        ],
    )


@router.get("/impact")
async def get_impact(request: Request) -> BrainImpact:
    """Per note: deliveries, and the failure it warns about with it, missed, fixed after; the 7-day summary. Read-only."""
    ctx = ctx_of(request)
    return await asyncio.to_thread(_impact, ctx)


@router.post("/notes/{note_id:path}/filler")
async def set_filler(note_id: str, body: BrainFillerRequest, request: Request) -> BrainFillerResult:
    """The owner turns a note's filler use back on (after it was switched off for lack of relevant use)."""
    ctx = ctx_of(request)
    repo = repo_name(ctx)
    vault = vault_of(ctx)
    if not repo or not brain_note.valid_id(note_id) or not (vault.path / ".git").exists():
        raise ApiError(404, f"{note_id} is not a note of this repo", "not_found")
    notes = await asyncio.to_thread(brain_index.list_notes, vault, repo)
    if not any(n.id == note_id for n in notes):
        raise ApiError(404, f"{note_id} is not a note of this repo", "not_found")
    if body.on:
        await asyncio.to_thread(brain_impact.turn_filler_on, ctx.engine, note_id)
        ctx.bus.brain()
    off = await asyncio.to_thread(brain_impact.filler_off, ctx.engine, vault, repo, None, notes)
    return BrainFillerResult(filler_off_since=brain_impact.iso_day(off.get(note_id)))


@router.post("/notes/{note_id:path}/recheck", status_code=202)
async def recheck_note(note_id: str, request: Request) -> dict[str, bool | int]:
    """"Re-check now": queue the note for the librarian's re-check (reason `manual`). Idempotent while one is open."""
    ctx = ctx_of(request)
    repo = repo_name(ctx)
    if not repo or not brain_note.valid_id(note_id) or not (note_id.startswith(f"repos/{repo}/") or note_id.startswith("topics/")):
        raise ApiError(404, f"{note_id} is not a note of this repo", "not_found")
    vault = vault_of(ctx)
    if not (vault.path / ".git").exists() or not any(n.id == note_id for n in await asyncio.to_thread(brain_index.list_notes, vault)):
        raise ApiError(404, f"{note_id} is not a note of this repo", "not_found")
    queued = await asyncio.to_thread(brain_recheck.enqueue_manual, ctx.engine, note_id)
    position = await asyncio.to_thread(brain_recheck.queue_position, ctx.engine, note_id)
    ctx.bus.brain()
    return {"queued": queued, "position": position}


_ASKING: set[tuple[str, str]] = set()  # (repo root, note id) with an agent turn running: one at a time per note


def _ask_note(ctx: RepoContext, note_id: str) -> tuple[brain.Vault, str, BrainNoteDetail]:
    """The vault, the repo and the note for an ask route; 404 for a note that is not this repo's."""
    vault, repo = vault_of(ctx), repo_name(ctx)
    found = None
    if repo and (vault.path / ".git").exists():
        found = brain_note.detail(
            vault, repo, note_id, lambda ns: _with_use(ctx, ns), ctx.engine, RuntimePaths(ctx.project).root,
        )
    if found is None:
        raise ApiError(404, f"{note_id} is not in the vault", "not_found")
    return vault, repo or "", found


@router.get("/notes/{note_id:path}/ask")
async def get_ask(note_id: str, request: Request) -> BrainAskChat:
    """The kept chat of one note (empty when there is none)."""
    ctx = ctx_of(request)
    vault, repo, _found = await asyncio.to_thread(_ask_note, ctx, note_id)
    chat = await asyncio.to_thread(brain_ask.load, ctx.project, note_id)
    if not chat.messages:  # lazily drop the chats of notes that are gone
        live = {n.id for n in await asyncio.to_thread(brain_index.list_notes, vault)}
        await asyncio.to_thread(brain_ask.prune, ctx.project, live)
    return chat


@router.post("/notes/{note_id:path}/ask")
async def ask_note(note_id: str, body: BrainAskRequest, request: Request) -> BrainAskChat:
    """One question about the note: a read-only agent turn. The question and the answer (with its cost) are kept."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "the runtime is disabled", "runtime_disabled")
    _vault, _repo, found = await asyncio.to_thread(_ask_note, ctx, note_id)
    key = (str(ctx.project.root), note_id)
    if key in _ASKING:
        raise ApiError(409, "This note is already being asked about", "ask_busy")
    _ASKING.add(key)
    try:
        chat = await asyncio.to_thread(brain_ask.load, ctx.project, note_id)
        try:
            return await brain_ask.run_ask(
                ctx.project, load_settings(ctx.project), ctx.runtime.ports.agents, found, chat, body.question,
            )
        except brain_ask.BrainAskError as exc:
            raise ApiError(502, f"The assistant could not answer: {exc}", "ask_failed") from exc
    finally:
        _ASKING.discard(key)


@router.post("/notes/{note_id:path}/ask/propose", status_code=202)
async def propose_fix(note_id: str, body: BrainAskProposeRequest, request: Request) -> BrainAskChat:
    """"Propose fix": the proposal of one answer goes to the vault's pending branch, where the person approves it."""
    ctx = ctx_of(request)
    vault, _repo, found = await asyncio.to_thread(_ask_note, ctx, note_id)
    chat = await asyncio.to_thread(brain_ask.load, ctx.project, note_id)
    msg = chat.messages[body.index] if body.index < len(chat.messages) else None
    if msg is None or msg.role != "assistant" or msg.proposal is None:
        raise ApiError(409, "That answer has no proposed fix", "nothing_proposed")
    if msg.proposed:
        raise ApiError(409, "That fix was already sent to the pending diff", "already_proposed")
    try:
        async with librarian.vault_run_lock(vault):
            await asyncio.to_thread(brain_ask.propose, vault, found.note.path, msg.proposal.body_md, msg.proposal.why, found.note.title)
    except brain_ask.ProposalRefused as exc:
        raise ApiError(409, str(exc), "proposal_refused") from exc
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "proposal_failed") from exc
    msg.proposed = True
    await asyncio.to_thread(brain_ask.save, ctx.project, chat)
    _changed(ctx)
    return chat


@router.get("/notes/{note_id:path}")
async def get_note(note_id: str, request: Request) -> BrainNoteDetail:
    """One note for the map's side panel. Read-only."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    found = None
    if repo and (vault.path / ".git").exists():
        found = await asyncio.to_thread(
            brain_note.detail, vault, repo, note_id, lambda ns: _with_use(ctx, ns), ctx.engine, RuntimePaths(ctx.project).root,
        )
    if found is None:
        raise ApiError(404, f"{note_id} is not in the vault", "not_found")
    return found


@router.get("/search")
async def search(request: Request, q: Annotated[str, Query(min_length=1, max_length=200)]) -> list[BrainSearchHit]:
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not (vault.path / ".git").exists():
        return []
    return await asyncio.to_thread(brain_index.search, vault, q, repo)


@router.get("/retired")
async def get_retired(request: Request) -> list[BrainRetiredNote]:
    """The notes moved to `retired/` (docs/brain.md §13), newest first."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not repo or not (vault.path / ".git").exists():
        return []
    return await asyncio.to_thread(brain_recheck.list_retired, vault, repo)


@router.post("/restore")
async def restore_note(body: BrainRemoveRequest, request: Request) -> list[BrainRetiredNote]:
    """Bring a retired note back to its folder and the index. Answers with the notes still retired."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not repo or not body.id.startswith(f"repos/{repo}/"):
        raise ApiError(404, f"{body.id} is not a retired note of this repo", "not_found")
    try:
        await asyncio.to_thread(brain_recheck.restore, vault, body.id)
    except brain.BrainNotFound as exc:
        raise ApiError(404, str(exc), "not_found") from exc
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "restore_failed") from exc
    _changed(ctx)
    return await asyncio.to_thread(brain_recheck.list_retired, vault, repo)


@router.post("/approve")
async def approve(body: BrainApproveRequest, request: Request) -> BrainView:
    """Merge the pending branch minus the notes that are not in `accepted` (their reasons go to raw/feedback/)."""
    ctx = ctx_of(request)
    vault = vault_of(ctx)
    try:
        await asyncio.to_thread(vault.approve, body, repo_name(ctx))
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "nothing_pending") from exc
    _changed(ctx)
    await _lint_after_approval(ctx)
    return await asyncio.to_thread(_view, ctx)


def _schedule_kinds(env: Any, repo: str) -> bool:
    """The one-time pass that gives every note of the repo a `kind` (toggle `mifal-153-brain-evidence`). It goes
    through the approval diff like any librarian run. True when it was scheduled."""
    if not learning_gate.enabled(env.project.home):
        return False
    _entries, _problems, skip = librarian.plan(librarian.vault_of(env), repo, "kinds")
    return skip is None and librarian.schedule(env, repo, "kinds") is not None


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
        if await asyncio.to_thread(_schedule_kinds, env, repo):
            return
        _entries, _problems, skip = await asyncio.to_thread(librarian.plan, librarian.vault_of(env), repo, "lint")
        if skip is None:
            librarian.schedule(env, repo, "lint")
    except Exception as exc:  # noqa: BLE001 - the approval itself succeeded
        log.warning("could not schedule the lint after the approval: %s", exc)


@router.post("/reject")
async def reject(body: BrainApproveRequest, request: Request) -> BrainView:
    ctx = ctx_of(request)
    try:
        await asyncio.to_thread(vault_of(ctx).reject, body.reasons, repo_name(ctx), body.refusals)
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "reject_failed") from exc
    _changed(ctx)
    return await asyncio.to_thread(_view, ctx)


@router.post("/auto-merged/remove")
async def remove_auto_merged(body: BrainRemoveRequest, request: Request) -> BrainView:
    """Undo a note that merged without approval. The reason is saved to raw/feedback/."""
    ctx = ctx_of(request)
    try:
        await asyncio.to_thread(vault_of(ctx).remove_auto_merged, body.id, body.refusal, repo_name(ctx))
    except brain.BrainNotFound as exc:
        raise ApiError(404, str(exc), "not_found") from exc
    except brain.NoteChanged as exc:
        raise ApiError(409, str(exc), "note_changed") from exc
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "remove_failed") from exc
    _changed(ctx)
    return await asyncio.to_thread(_view, ctx)


@router.post("/dropped/let-in")
async def let_in_dropped(body: BrainLetInRequest, request: Request) -> BrainView:
    """**Let it in anyway**: merge a note the judge dropped in the last 7 days (Auto approval). Refused for a mifal agent."""
    if request.headers.get("x-mifal-agent") == "1":
        raise ApiError(403, "error: a mifal agent cannot overrule the judge. next: ask the owner to press Let it in anyway", "agent_refused")
    ctx = ctx_of(request)
    repo = repo_name(ctx)
    if not repo:
        raise ApiError(404, "this repo has no brain yet", "not_found")
    try:
        await asyncio.to_thread(brain_judged.let_in, vault_of(ctx), repo, body.id)
    except brain.BrainNotFound as exc:
        raise ApiError(404, str(exc), "not_found") from exc
    except brain.NoteChanged as exc:
        raise ApiError(409, str(exc), "note_changed") from exc
    except brain.BrainError as exc:
        raise ApiError(409, str(exc), "let_in_failed") from exc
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
    if await asyncio.to_thread(_schedule_kinds, env, repo):
        return {"started": True, "reason": None}
    _entries, _problems, skip = await asyncio.to_thread(librarian.plan, librarian.vault_of(env), repo, "lint")
    if skip is not None:
        if env.settings.brain_approval == "auto" and await asyncio.to_thread(brain_judge.unjudged, librarian.vault_of(env), repo):
            return {"started": librarian.schedule(env, repo, "judge") is not None, "reason": None}  # notes wait for the judge
        return {"started": False, "reason": skip}
    started = librarian.schedule(env, repo, "lint") is not None
    return {"started": started, "reason": None}


def _keep_candidate(vault: brain.Vault, repo: str, cid: str) -> bool:
    """Take the candidate out of the waiting list and file it as a raw entry that qualifies at once (the person vouches
    for it); the librarian turns it into a pending note, which still goes through the approval. False: no such candidate."""
    cand = learning_gate.take_candidate(vault, repo, cid, how="kept_by_person")
    if cand is None:
        return False
    evidence = "; ".join(str(e) for e in cand.get("evidence") or [])
    try:
        vault.write_raw(
            "feedback", str(cand.get("title") or "A kept learning")[:120],
            f"{cand.get('body_md') or ''}\n\nKept by the person from \"Seen once\" (seen in {len(cand.get('runs') or [])} run). "
            f"Kind: {cand.get('kind') or 'convention'}. Destination: {cand.get('destination') or 'claude_md'}.\n"
            f"Evidence: {evidence}",
            repo=repo, extra={"trigger": "answer", "qualified": True, "origin": "owner", **({"kind_note": cand["kind"]} if cand.get("kind") else {})},
        )
    except Exception:
        with vault.lock:  # the learning must not be lost: put the candidate back
            items = learning_gate.load_candidates(vault)
            if not any(c.get("id") == cid for c in items):
                learning_gate._save_candidates(vault, [*items, cand])  # noqa: SLF001
        raise
    return True


@router.post("/candidates/{id}/keep")
async def keep_candidate(id: str, request: Request) -> BrainView:  # noqa: A002
    """"Keep" on a learning seen once: it becomes a pending note (approved like any other)."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if not repo or not (vault.path / ".git").exists() or not learning_gate.enabled(ctx.project.home):
        raise ApiError(404, "unknown candidate", "not_found")
    if not await asyncio.to_thread(_keep_candidate, vault, repo, id):
        raise ApiError(404, "unknown candidate", "not_found")
    _changed(ctx)
    if ctx.runtime is not None:
        try:
            librarian.schedule(ctx.runtime._exec_env(), repo)  # type: ignore[attr-defined]  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001 - the entry is saved; the librarian runs on the next wake
            log.warning("could not wake the librarian after a kept candidate: %s", exc)
    return await asyncio.to_thread(_view, ctx)


@router.post("/candidates/{id}/drop")
async def drop_candidate(id: str, request: Request) -> BrainView:  # noqa: A002
    """"Drop" on a learning seen once. Dropping one that is already gone is not an error."""
    ctx = ctx_of(request)
    vault, repo = vault_of(ctx), repo_name(ctx)
    if repo and (vault.path / ".git").exists():
        await asyncio.to_thread(learning_gate.take_candidate, vault, repo, id)
        _changed(ctx)
    return await asyncio.to_thread(_view, ctx)
