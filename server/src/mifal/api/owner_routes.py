"""Who is connected as the owner, and how a browser connects (docs/security.md, docs/api/1471-owner-key/openapi.yaml)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ..owner_key import COOKIE_MAX_AGE_S, OwnerKey
from .deps import ApiError
from .gates import TS_SCOPE_KEY, proof_of

router = APIRouter(prefix="/api/owner", tags=["owner"])

TAILSCALE_NAME_ENV = "MIFAL_TAILSCALE_NAME"


class OwnerState(BaseModel):
    state: str  # connected | not_connected | off
    via: str | None = None  # browser | tailscale | cli
    local_url: str


class OwnerCode(BaseModel):
    code: str
    url: str
    expires_at: str


class ConnectRequest(BaseModel):
    code: Annotated[str, Field(min_length=1, max_length=200)]


def _local_url(request: Request) -> str:
    server = request.scope.get("server")
    port = server[1] if server and server[1] else 80
    return f"http://127.0.0.1:{port}"


def _on_tailnet(request: Request) -> bool:
    name = os.environ.get(TAILSCALE_NAME_ENV, "").strip().lower()
    host = request.headers.get("host", "").strip().lower().rsplit(":", 1)[0]
    return bool(request.scope.get(TS_SCOPE_KEY) or (name and host == name))


@router.get("")
async def owner_state(request: Request) -> OwnerState:
    owner: OwnerKey = request.app.state.owner
    via, _ = await proof_of(request, owner)
    if not owner.enabled:
        return OwnerState(state="off", via=None, local_url=_local_url(request))
    return OwnerState(state="connected" if via else "not_connected", via=via, local_url=_local_url(request))


@router.post("/codes", status_code=201)
async def make_code(request: Request) -> OwnerCode:
    """A one-time code for the address this request was sent to (`mifal open`). The gate already checked the caller."""
    owner: OwnerKey = request.app.state.owner
    host = request.headers.get("host", "")
    code, expires = owner.make_code(host)
    return OwnerCode(
        code=code, url=f"http://{host}/connect#{code}",
        expires_at=datetime.fromtimestamp(expires, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


@router.post("/connect")
async def connect(body: ConnectRequest, request: Request, response: Response) -> OwnerState:
    owner: OwnerKey = request.app.state.owner
    local = _local_url(request)
    if not owner.enabled:
        return OwnerState(state="off", via=None, local_url=local)
    if _on_tailnet(request):
        raise ApiError(403, f"error: a browser connects at the local address. next: open {local}", "use_local_address")
    result = owner.use_code(body.code, request.headers.get("host", ""))
    if result == "wrong_host":
        raise ApiError(403, "error: this link was made for another address. next: open the link that mifal open printed", "owner_code_wrong_host")
    if result != "ok":
        raise ApiError(410, "error: this link was used already or is too old. next: run mifal open again", "owner_code_invalid")
    response.set_cookie(
        owner.cookie_name, owner.make_cookie(), max_age=COOKIE_MAX_AGE_S, path="/api", httponly=True, samesite="strict",
    )
    return OwnerState(state="connected", via="browser", local_url=local)
