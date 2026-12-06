"""Feature toggles across services: `GET /api/toggles` and the per-repo set / testers / history / cleanup routes.
The service tokens are resolved server-side (see `mifal.toggles`) and never appear in a response."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Path, Request
from pydantic import BaseModel, Field

from .. import toggles as tg
from ..hub import RepoContext
from ..schemas import CreateIssueRequest
from .deps import RepoParam, get_hub
from .workflow_routes import create_ticket

router = APIRouter(prefix="/api/toggles")

NameParam = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")]


class SetToggleRequest(BaseModel):
    state: tg.ToggleState | None = None
    description: str | None = Field(default=None, max_length=2000)


class TestersRequest(BaseModel):
    testers: list[tg.Tester] = Field(max_length=200)


class TestersView(BaseModel):
    testers: list[tg.Tester]
    machine_ip: str | None = None


class MachineIpView(TestersView):
    outcome: Literal["added", "unchanged", "listed", "updated"]
    previous_ip: str | None = None
    label: str | None = None


class CleanupTicket(BaseModel):
    number: int
    url: str


def _service(request: Request, repo: str) -> tuple[RepoContext, tg.Service]:
    ctx = get_hub(request).get(repo)
    svc = tg.service_of(ctx)
    if svc is None:
        raise HTTPException(404, "this repo has no prod toggles config")
    return ctx, svc


async def _call(fn: Any, *args: Any) -> Any:
    """Run a blocking service call; a failure becomes 404/422 (the service said so) or 502 (message is redacted)."""
    try:
        return await asyncio.to_thread(fn, *args)
    except tg.ToggleServiceError as exc:
        status = exc.status if exc.status in (404, 422) else 502
        raise HTTPException(status, str(exc)) from exc
    except ValueError as exc:  # malformed answer
        raise HTTPException(502, "the service answered with an unexpected shape") from exc


@router.get("")
async def list_toggles(request: Request) -> tg.TogglesView:
    return await tg.list_all(get_hub(request))


# `testers` is registered before `{name}` so these routes win; a toggle can't be addressed by that name.
@router.get("/{repo}/testers")
async def get_testers(repo: RepoParam, request: Request) -> TestersView:
    ctx, svc = _service(request, repo)
    testers = await _call(svc.testers)
    ip = ctx.extra.get(tg.MACHINE_IP_KEY)
    return TestersView(testers=testers, machine_ip=ip if isinstance(ip, str) else None)


@router.put("/{repo}/testers")
async def put_testers(repo: RepoParam, body: TestersRequest, request: Request) -> TestersView:
    ctx, svc = _service(request, repo)
    seen: set[str] = set()
    for t in body.testers:
        if t.ip in seen:
            raise HTTPException(422, f"duplicate IP {t.ip}")
        seen.add(t.ip)
    testers = await _call(svc.put_testers, body.testers)
    ip = ctx.extra.get(tg.MACHINE_IP_KEY)
    return TestersView(testers=testers, machine_ip=ip if isinstance(ip, str) else None)


@router.post("/{repo}/testers/machine")
async def use_machine_ip(repo: RepoParam, request: Request) -> MachineIpView:
    """Ask the service for the IP it sees for mifal and make it the "this machine" tester now."""
    ctx, svc = _service(request, repo)
    r = await _call(tg.sync_machine_ip, ctx, svc)
    return MachineIpView(
        testers=r.testers, machine_ip=r.ip, outcome=r.outcome, previous_ip=r.previous_ip, label=r.label
    )


@router.put("/{repo}/{name}")
async def set_toggle(repo: RepoParam, name: NameParam, body: SetToggleRequest, request: Request) -> tg.ToggleView:
    _, svc = _service(request, repo)
    if body.state is None and body.description is None:
        raise HTTPException(422, "give a state or a description")
    return await _call(svc.put_toggle, name, body.state, body.description)


@router.get("/{repo}/{name}/history")
async def toggle_history(repo: RepoParam, name: NameParam, request: Request) -> list[tg.HistoryEntry]:
    _, svc = _service(request, repo)
    return await _call(svc.history, name)


@router.post("/{repo}/{name}/cleanup-ticket")
async def cleanup_ticket(repo: RepoParam, name: NameParam, request: Request) -> CleanupTicket:
    """Opens the issue that removes a toggle (and its old code path) once it has been On for 14 days."""
    ctx, svc = _service(request, repo)
    toggles = await _call(svc.toggles)
    toggle = next((t for t in toggles if t.name == name), None)
    if toggle is None:
        raise HTTPException(404, f"no toggle {name!r}")
    if not tg.cleanup_eligible(toggle):
        raise HTTPException(409, f"a cleanup ticket needs the toggle On for {tg.CLEANUP_AFTER_DAYS} days or more")
    specs = await asyncio.to_thread(tg.ticket_specs, ctx)
    title, text = tg.cleanup_ticket_text(toggle, spec_exists=toggle.ticket in specs)
    created = await create_ticket(ctx, CreateIssueRequest(title=title, body=text))
    return CleanupTicket(number=created.number, url=created.url)
