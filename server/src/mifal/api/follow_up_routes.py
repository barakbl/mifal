"""Reviewer "nice to fix" follow-ups: list the pending ones, close one, or open a ticket from one."""

from __future__ import annotations

import asyncio
import subprocess
import time
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select

from .. import settings as settings_mod
from .. import followup_triage
from ..db import FollowUp, IssueRow
from ..runtime.finding_outcomes import sync_follow_up_outcomes
from ..followups_chat import FollowUpsChatError, run_followups_chat
from .. import features
from ..hub import RepoContext
from ..repo_base import base_branch_of
from ..runtime.sync import pick_default_workflow
from ..skill_runner import SkillRefused
from ..schemas import (
    MAX_NEW_ISSUE_TITLE,
    CreatedIssue,
    CreateFollowUpTicketRequest,
    CreateIssueRequest,
    FixedFollowUp,
    FollowUpIds,
    FollowUpsChatRequest,
    FollowUpsChatResponse,
    FollowUpsTicketRequest,
    FollowUpView,
    TriageSummary,
    LinkFollowUpsRequest,
    pr_url_from_issue,
)
from .deps import ApiError, CreatedNotPlaced, ctx_of, get_hub, resolve_ctx
from .runtime_routes import _runtime
from .workflow_routes import create_ticket
from ..vcs import git_safe

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

FollowUpParam = Annotated[int, PathParam(ge=1)]


def _iso(row: FollowUp) -> str:
    return row.created_at.strftime("%Y-%m-%dT%H:%M:%SZ")


#: (repo id, PR number) -> (looked up at, head sha); the head moves, so an entry lives a few minutes
_HEAD_CACHE: dict[tuple[str, int], tuple[float, str]] = {}
_HEAD_TTL_S = 300.0
_MAX_HEAD_LOOKUPS = 30  # distinct PRs asked of the host per list call; the rest link to the PR page


def _head_shas(ctx: RepoContext, numbers: set[int]) -> dict[int, str]:
    """PR number -> head sha, from the cache or the host; a PR the host cannot answer for is left out."""
    out: dict[int, str] = {}
    todo: list[int] = []
    now = time.monotonic()
    for key in [k for k, (at, _) in _HEAD_CACHE.items() if now - at >= _HEAD_TTL_S]:
        del _HEAD_CACHE[key]  # expired entries would otherwise pile up
    for n in sorted(numbers):
        hit = _HEAD_CACHE.get((ctx.id, n))
        if hit and now - hit[0] < _HEAD_TTL_S:
            out[n] = hit[1]
        else:
            todo.append(n)
    if todo and ctx.runtime is not None:
        github = ctx.runtime.ports.github

        def look(n: int) -> tuple[int, str]:
            try:
                return n, github.get_pr(n).head_sha
            except Exception:  # noqa: BLE001 - the host is unreachable or the PR is gone: no file link
                return n, ""

        with ThreadPoolExecutor(max_workers=8) as pool:
            for n, sha in pool.map(look, todo[:_MAX_HEAD_LOOKUPS]):
                if sha:
                    _HEAD_CACHE[(ctx.id, n)] = (now, sha)
                    out[n] = sha
    return out


def _file_url(pr_url: str, sha: str | None, row: FollowUp) -> str | None:
    if not (pr_url and sha and row.file):
        return None
    repo_url = pr_url.rsplit("/pull/", 1)[0]
    path = quote(row.file.lstrip("/"), safe="/")
    return f"{repo_url}/blob/{sha}/{path}" + (f"#L{row.line}" if row.line else "")


def _views(ctx: RepoContext, s: Session, rows: list[FollowUp], *, heads: bool = True) -> list[FollowUpView]:
    """The rows with their source ticket's title and the PR and file links (all best effort). `heads=False` skips the
    host lookup behind `file_url`."""
    issues = {
        n: s.get(IssueRow, n) for n in {int(r.run_ticket) for r in rows if r.run_ticket.isdigit()}
    }
    prs: dict[int, str] = {}
    for r in rows:
        issue = issues.get(int(r.run_ticket)) if r.run_ticket.isdigit() else None
        if r.pr_number and issue is not None:
            prs[r.pr_number] = pr_url_from_issue(issue.url, r.pr_number)
    head_of = _head_shas(ctx, {n for n, u in prs.items() if u}) if heads and any(prs.values()) else {}
    out = []
    for r in rows:
        issue = issues.get(int(r.run_ticket)) if r.run_ticket.isdigit() else None
        pr_url = prs.get(r.pr_number or 0) or None
        out.append(_view(r, ticket_title=issue.title if issue is not None else None, pr_url=pr_url,
                         file_url=_file_url(pr_url or "", head_of.get(r.pr_number or 0), r)))
    return out


def _view(row: FollowUp, *, ticket_title: str | None = None, pr_url: str | None = None,
          file_url: str | None = None) -> FollowUpView:
    assert row.id is not None
    return FollowUpView(
        ticket_title=ticket_title or None, pr_url=pr_url, file_url=file_url,
        id=row.id, summary=row.summary, detail=row.detail, reviewer=row.reviewer, run_ticket=row.run_ticket,
        run_seq=row.run_seq, step_id=row.step_id, status=row.status,  # type: ignore[arg-type]
        ticket_number=row.ticket_number, ticket_url=row.ticket_url, created_at=_iso(row),
        impact=row.impact, effort=row.effort, category=row.category,  # type: ignore[arg-type]
        file=row.file, line=row.line, pr_number=row.pr_number, workflow_id=row.workflow_id,
        ranked_by=row.ranked_by, group_ticket=row.group_ticket,  # type: ignore[arg-type]
        seen=row.seen or 1, closed_reason=row.closed_reason if row.closed_by == "triage" else None,
        closed_at=row.closed_at.strftime("%Y-%m-%dT%H:%M:%SZ") if row.closed_by == "triage" and row.closed_at else None,
    )


def _title(summary: str) -> str:
    title = " ".join(summary.split())
    return title if len(title) <= MAX_NEW_ISSUE_TITLE else title[: MAX_NEW_ISSUE_TITLE - 1] + "…"


def _plain(text: str) -> str:
    """Reviewer text goes into an issue body: no HTML comments, so it cannot pose as a `<!-- mifal:` marker."""
    return text.replace("<!--", "<! --")


def _pr_link(s: Session, row: FollowUp) -> str:
    """`[PR #n](url)` when the repo's URL is known from the source issue, else `PR #n`."""
    n = row.pr_number
    issue = s.get(IssueRow, int(row.run_ticket)) if row.run_ticket.isdigit() else None
    if issue is not None and "/issues/" in issue.url:
        return f"[PR #{n}]({issue.url.rsplit('/issues/', 1)[0]}/pull/{n})"
    return f"PR #{n}"


def _body(row: FollowUp, repo: str = "", pr: str = "") -> str:
    lines = [_plain(" ".join(row.summary.split())), ""]
    if row.detail:
        lines += [_plain(row.detail), ""]
    if row.file:  # older rows keep "Where:" inside `detail`
        lines += [f"Where: {_plain(row.file)}" + (f":{row.line}" if row.line else ""), ""]
    run = f"run {row.run_ticket}/{row.run_seq}"
    if repo:
        run = f"[{run}](/r/{repo}/runs/{row.run_ticket}/{row.run_seq})"
    lines += [
        f"- Created: {_iso(row)}",
        f"- Found by: {row.reviewer or 'reviewer'} in {run}"
        f" (`.mifal/runtime/{row.run_ticket}/runs/{row.run_seq}`)",
    ]
    if row.pr_number:
        lines.append(f"- Pull request: {pr or f'PR #{row.pr_number}'}")
    return "\n".join(lines)


_IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}
_EFFORT_RANK = {"S": 0, "M": 1, "L": 2}


def _rank_key(row: FollowUp) -> tuple[int, int, float, int]:
    """Impact high to low, then effort S to L (unranked last), then newest first."""
    return (
        _IMPACT_RANK.get(row.impact or "", 3), _EFFORT_RANK.get(row.effort or "", 3),
        -row.created_at.timestamp(), -(row.id or 0),
    )


def _pending(s: Session, follow_up_id: int) -> FollowUp:
    row = s.get(FollowUp, follow_up_id)
    if row is None:
        raise HTTPException(404, f"follow-up {follow_up_id} not found")
    if row.status != "pending":
        raise HTTPException(409, f"follow-up {follow_up_id} is already {row.status}")
    return row


@router.get("/follow-ups")
def list_follow_ups(
    request: Request,
    impact: Literal["high", "medium", "low"] | None = None,
    reviewer: str | None = None,
    category: str | None = None,
    sort: Literal["rank", "newest"] = "newest",
    links: bool = False,
    status: Literal["pending", "triaged"] = "pending",
) -> list[FollowUpView]:
    """The pending items, optionally filtered; `sort=rank` is impact, then effort, then newest (unranked last).
    `status=triaged` lists the items triage closed (with the reason) instead. `links=1` also looks up each PR's head on the host for `file_url` (the grouped page asks; the flat list does not)."""
    with Session(ctx_of(request).engine) as s:
        stmt = select(FollowUp).order_by(col(FollowUp.created_at).desc(), col(FollowUp.id).desc())
        if status == "triaged":
            stmt = stmt.where(FollowUp.status == "closed", FollowUp.closed_by == "triage")
        else:
            stmt = stmt.where(FollowUp.status == "pending")
        if impact:
            stmt = stmt.where(FollowUp.impact == impact)
        if reviewer:
            stmt = stmt.where(FollowUp.reviewer == reviewer)
        if category:
            stmt = stmt.where(FollowUp.category == category.strip().lower())
        rows = list(s.exec(stmt).all())
        if sort == "rank":
            rows.sort(key=_rank_key)
        return _views(ctx_of(request), s, rows, heads=links)


@router.get("/follow-ups/triage-summary")
def triage_summary(request: Request) -> TriageSummary:
    """What triage did in the last 7 days, and how many high-impact items are pending."""
    return TriageSummary(**followup_triage.summary(ctx_of(request).engine))


@router.post("/follow-ups/chat")
async def follow_ups_chat(body: FollowUpsChatRequest, request: Request) -> FollowUpsChatResponse:
    """The Follow-ups page's chat (feature toggle `mifal-157-followups-chat`): the open follow-ups, highest rank first,
    go in the brief; the agent reads the repo and the brain and cannot change anything. Nothing is saved."""
    ctx = ctx_of(request)
    hub = get_hub(request)
    if not features.is_on("mifal-157-followups-chat", hub.home):
        raise HTTPException(404, "the follow-ups chat is turned off (the mifal-157-followups-chat toggle)")
    runtime = _runtime(request)
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(FollowUp).where(FollowUp.status == "pending")).all())
        rows.sort(key=_rank_key)
        titles = {v.run_ticket: v.ticket_title for v in _views(ctx, s, rows[:60], heads=False) if v.ticket_title}
        s.expunge_all()
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_followups_chat(
            ctx.project, settings, runtime.ports.agents, body, rows, titles, home=hub.home, repo_id=ctx.id,
        )
    except SkillRefused as exc:
        raise ApiError(exc.status, str(exc), exc.reason) from exc
    except FollowUpsChatError as exc:
        raise HTTPException(502, f"The assistant could not answer: {exc}") from exc


@router.post("/follow-ups/link")
def link_follow_ups(body: LinkFollowUpsRequest, request: Request) -> list[FollowUpView]:
    """Marks several pending items as one ticket (an issue that already exists). All or nothing: 404 for an unknown
    id, 409 when any item is not pending."""
    ids = list(dict.fromkeys(body.ids))
    with Session(ctx_of(request).engine) as s:
        rows = {r.id: r for r in s.exec(select(FollowUp).where(col(FollowUp.id).in_(ids))).all()}
        missing = [i for i in ids if i not in rows]
        if missing:
            raise HTTPException(404, f"follow-up {missing[0]} not found")
        busy = [r for r in rows.values() if r.status != "pending"]
        if busy:
            raise HTTPException(409, f"follow-up {busy[0].id} is already {busy[0].status}")
        for r in rows.values():
            r.status, r.ticket_number, r.ticket_url = "ticket", body.issue_number, body.issue_url
            r.group_ticket = body.issue_number
            s.add(r)
        s.commit()
        sync_follow_up_outcomes(ctx_of(request).engine, list(rows))
        for r in rows.values():
            s.refresh(r)
        return [_view(rows[i]) for i in ids]


def _pending_rows(s: Session, ids: list[int]) -> list[FollowUp]:
    """The rows of `ids` (duplicates dropped, order kept). 404 for an unknown id, 409 when one is not pending."""
    ids = list(dict.fromkeys(ids))
    rows = {r.id: r for r in s.exec(select(FollowUp).where(col(FollowUp.id).in_(ids))).all()}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise HTTPException(404, f"follow-up {missing[0]} not found")
    busy = [rows[i] for i in ids if rows[i].status != "pending"]
    if busy:
        raise HTTPException(409, f"follow-up {busy[0].id} is already {busy[0].status}")
    return [rows[i] for i in ids]


@router.post("/follow-ups/close")
def close_follow_ups(body: FollowUpIds, request: Request) -> list[FollowUpView]:
    """Closes several pending items. All or nothing: 404 for an unknown id, 409 when any item is not pending."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        rows = _pending_rows(s, body.ids)
        for r in rows:
            r.status = "closed"
            s.add(r)
        s.commit()
        sync_follow_up_outcomes(ctx.engine, [r.id for r in rows if r.id is not None])
        for r in rows:
            s.refresh(r)
        return [_view(r) for r in rows]


@router.post("/follow-ups/ticket")
async def ticket_from_follow_ups(body: FollowUpsTicketRequest, request: Request) -> CreatedIssue:
    """One issue (title and body as sent, on the workflow's Backlog) for several pending items, which all become
    `ticket` with the same `group_ticket`. The items are claimed first, so a double click opens one issue; when the
    issue cannot be created they go back to pending."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        rows = _pending_rows(s, body.ids)
        ids = [r.id for r in rows if r.id is not None]
        workflow = body.workflow
        if workflow is None:
            active = ctx.runtime.active_workflows() if ctx.runtime is not None else []
            first = next((r.workflow_id for r in rows if r.workflow_id and any(m.id == r.workflow_id for m in active)), None)
            workflow = first or pick_default_workflow(ctx.project, active)
        claim = sa_update(FollowUp).where(col(FollowUp.id).in_(ids), col(FollowUp.status) == "pending").values(status="ticket")
        if s.exec(claim).rowcount != len(ids):  # type: ignore[attr-defined]
            s.rollback()
            raise HTTPException(409, "some of the follow-ups are already taken")
        s.commit()
    sync_follow_up_outcomes(ctx.engine, ids)
    try:
        created = await create_ticket(
            ctx, CreateIssueRequest(title=body.title.strip() or _title("Follow-ups"), body=_plain(body.body), workflow=workflow, start=False),
        )
    except HTTPException as e:
        made = e.number if isinstance(e, CreatedNotPlaced) else None
        with Session(ctx.engine) as s:
            if made is not None:
                n = made
                s.exec(sa_update(FollowUp).where(col(FollowUp.id).in_(ids)).values(ticket_number=n, group_ticket=n))  # type: ignore[call-overload]
            else:
                s.exec(sa_update(FollowUp).where(col(FollowUp.id).in_(ids)).values(status="pending"))  # type: ignore[call-overload]
            s.commit()
        sync_follow_up_outcomes(ctx.engine)
        raise
    with Session(ctx.engine) as s:
        s.exec(sa_update(FollowUp).where(col(FollowUp.id).in_(ids)).values(ticket_number=created.number, ticket_url=created.url, group_ticket=created.number))  # type: ignore[call-overload]
        s.commit()
    return created


_GIT_TIMEOUT_S = 10
_MAX_FILE_BYTES = 5_000_000


_resolve_ref = followup_triage.resolve_ref


def _show(root: Path, ref: str, path: str) -> tuple[bool, bytes | None]:
    """(ref resolves, file bytes at `ref:path`); the bytes are None when the ref has no such file."""
    try:
        proc = git_safe.run(
            ["git", "-C", str(root), "show", f"{ref}:{path}"], capture_output=True, timeout=_GIT_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, None
    if proc.returncode == 0:
        return True, proc.stdout[:_MAX_FILE_BYTES]
    err = proc.stderr.decode("utf-8", "replace")
    # "exists on disk, but not in" / "does not exist in" / "path ... not in": the ref is fine, the file is gone
    return ("not in" in err or "does not exist" in err or "exists on disk" in err), None


def _fixed_reason(root: Path, ref: str, row: FollowUp) -> str | None:
    """Why the item looks fixed on `ref`, or None. Mechanical: the cited file is gone, or the cited line is past the
    end of the file. A row without a file is never flagged, and neither is one whose ref cannot be read."""
    path = (row.file or "").strip().lstrip("/")
    if not path or ".." in path.split("/") or path.startswith("-"):
        return None
    resolved, data = _show(root, ref, path)
    if not resolved:
        return None
    if data is None:
        return f"{path} no longer exists on {ref}"
    if row.line:
        lines = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
        if row.line > lines:
            return f"{path} has {lines} lines on {ref}, the item cites line {row.line}"
    return None


@router.post("/follow-ups/check-fixed")
async def check_fixed_follow_ups(body: FollowUpIds, request: Request) -> list[FixedFollowUp]:
    """Which of the pending items look fixed on the default branch: the cited file no longer exists there, or the cited
    line is past its end. Items whose source ticket is still open (the PR may not be merged) are never flagged. Reads git only (no fetch) and changes nothing; the page closes the confirmed ones."""
    ctx = ctx_of(request)
    ids = list(dict.fromkeys(body.ids))
    with Session(ctx.engine) as s:
        rows = [r for r in s.exec(select(FollowUp).where(col(FollowUp.id).in_(ids))).all() if r.status == "pending"]
        # an item from a PR that is still in flight cites files that main does not have yet: only closed tickets count
        merged = {
            r.id for r in rows
            if r.run_ticket.isdigit() and (issue := s.get(IssueRow, int(r.run_ticket))) is not None
            and issue.state == "closed"
        }
        rows = [r for r in rows if r.id in merged]
    github = ctx.runtime.ports.github if ctx.runtime is not None else None
    base = await asyncio.to_thread(base_branch_of, ctx.project, github)

    def check() -> list[FixedFollowUp]:
        ref = _resolve_ref(ctx.project.root, base)
        by_id = {r.id: r for r in rows}
        out = []
        for i in ids:
            r = by_id.get(i)
            if r is None:
                continue
            reason = _fixed_reason(ctx.project.root, ref, r) if ref else None
            if reason is not None:
                out.append(FixedFollowUp(id=i, reason=reason))
        return out

    return await asyncio.to_thread(check)


@router.post("/follow-ups/{follow_up_id}/close")
def close_follow_up(follow_up_id: FollowUpParam, request: Request) -> FollowUpView:
    with Session(ctx_of(request).engine) as s:
        row = _pending(s, follow_up_id)
        row.status = "closed"
        s.add(row)
        s.commit()
        sync_follow_up_outcomes(ctx_of(request).engine, [follow_up_id])
        s.refresh(row)
        return _view(row)


@router.post("/follow-ups/{follow_up_id}/reopen")
async def reopen_follow_up(follow_up_id: FollowUpParam, request: Request) -> FollowUpView:
    """Puts an item triage closed back to pending. Triage does not close it again for what it already judged."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = s.get(FollowUp, follow_up_id)
        if row is None:
            raise HTTPException(404, f"follow-up {follow_up_id} not found")
        if row.status != "closed" or row.closed_by != "triage":
            raise HTTPException(409, f"follow-up {follow_up_id} was not closed by triage")
        github = ctx.runtime.ports.github if ctx.runtime is not None else None
        base = await asyncio.to_thread(base_branch_of, ctx.project, github)
        ref = await asyncio.to_thread(_resolve_ref, ctx.project.root, base)
        head = await asyncio.to_thread(followup_triage.head_of, ctx.project.root, ref) if ref else None
        followup_triage.reopen(s, row, head)
        s.commit()
        s.refresh(row)
        return _view(row)


@router.post("/follow-ups/{follow_up_id}/ticket")
async def ticket_from_follow_up(
    follow_up_id: FollowUpParam, request: Request, options: CreateFollowUpTicketRequest | None = None,
) -> CreatedIssue:
    """Opens an issue prefilled from the item on a workflow's board (Backlog, or Ready with `start`) and marks the
    item `ticket`. The workflow is the request's, else the item's own, else the repo's default. The item is claimed
    first, so a double click opens one issue; a GitHub failure puts it back to pending. `workflow` in the answer is
    the board."""
    ctx = ctx_of(request)
    options = options or CreateFollowUpTicketRequest()
    with Session(ctx.engine) as s:
        row = _pending(s, follow_up_id)
        workflow = options.workflow
        if workflow is None:
            active = ctx.runtime.active_workflows() if ctx.runtime is not None else []
            if row.workflow_id and any(m.id == row.workflow_id for m in active):
                workflow = row.workflow_id
            else:
                workflow = pick_default_workflow(ctx.project, active)
        title, body = _title(row.summary), _body(row, ctx.id, _pr_link(s, row) if row.pr_number else "")
        claim = sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id, col(FollowUp.status) == "pending").values(status="ticket")
        if s.exec(claim).rowcount != 1:  # type: ignore[attr-defined]
            raise HTTPException(409, f"follow-up {follow_up_id} is already taken")
        s.commit()
    sync_follow_up_outcomes(ctx.engine, [follow_up_id])
    try:
        created = await create_ticket(ctx, CreateIssueRequest(title=title, body=body, workflow=workflow, start=options.start))
    except HTTPException as e:
        # create_ticket raises before the issue exists (503 runtime off, 409 no GitHub, 502 GitHub refused): back to
        # pending. After it exists (start failed: "Created issue #N, but ..."), keep the link so a retry cannot open
        # a duplicate. Any other (non-HTTP) late failure keeps the claim too.
        made = e.number if isinstance(e, CreatedNotPlaced) else None
        with Session(ctx.engine) as s:
            if made is not None:
                n = made
                s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(ticket_number=n, group_ticket=n))  # type: ignore[call-overload]
            else:
                s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(status="pending"))  # type: ignore[call-overload]
            s.commit()
        sync_follow_up_outcomes(ctx.engine)
        raise
    with Session(ctx.engine) as s:
        s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(ticket_number=created.number, ticket_url=created.url, group_ticket=created.number))  # type: ignore[call-overload]
        s.commit()
    return created
