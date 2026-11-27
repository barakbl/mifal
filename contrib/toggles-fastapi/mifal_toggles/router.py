"""The `/__mifal/` router implementing the mifal toggle contract (docs/toggles.md)."""

from __future__ import annotations

import hmac
import ipaddress
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .ip import client_ip
from .models import Tester, Toggle, ToggleHistory, utcnow
from .settings import Settings

log = logging.getLogger("mifal.toggles")

State = Literal["off", "testers", "on"]
NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"


@dataclass
class _State:
    sessionmaker: sessionmaker[Session]
    settings: Settings


class ToggleOut(BaseModel):
    name: str
    description: str
    state: State
    ticket: int | None
    pr: int | None
    created_at: datetime
    changed_at: datetime
    changed_by: str


class ToggleIn(BaseModel):
    state: State | None = None
    description: str | None = Field(default=None, max_length=2000)
    ticket: int | None = None
    pr: int | None = None


class HistoryOut(BaseModel):
    at: datetime
    by: str
    from_state: State | None
    to_state: State
    description: str


class TesterModel(BaseModel):
    ip: str
    label: str = Field(default="", max_length=200)


class TestersIn(BaseModel):
    testers: list[TesterModel]


class WhoAmI(BaseModel):
    ip: str


def _bearer(authorization: str | None) -> str:
    scheme, _, value = (authorization or "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def _same(given: str, expected: str) -> bool:
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _out(t: Toggle) -> ToggleOut:
    return ToggleOut(
        name=t.name, description=t.description, state=t.state, ticket=t.ticket, pr=t.pr,  # type: ignore[arg-type]
        created_at=t.created_at, changed_at=t.changed_at, changed_by=t.changed_by,
    )


def _db(request: Request) -> Any:
    with request.app.state.mifal_toggles.sessionmaker() as session:
        yield session


Db = Annotated[Session, Depends(_db)]


def make_router(sessionmaker_: sessionmaker[Session], settings: Settings) -> APIRouter:
    state = _State(sessionmaker_, settings)

    def admin(authorization: Annotated[str | None, Header()] = None) -> None:
        if not _same(_bearer(authorization), settings.admin_token):
            raise HTTPException(401, "missing or invalid admin token", headers={"WWW-Authenticate": "Bearer"})

    router = APIRouter(prefix=settings.prefix)
    router.state = state  # type: ignore[attr-defined]
    guard = [Depends(admin)]

    @router.get("/toggles", dependencies=guard)
    def list_toggles(session: Db) -> list[ToggleOut]:
        return [_out(t) for t in session.scalars(select(Toggle).order_by(Toggle.name))]

    @router.put("/toggles/{name}", dependencies=guard)
    def put_toggle(
        name: Annotated[str, Path(pattern=NAME_PATTERN)], body: ToggleIn, session: Db,
        x_mifal_actor: Annotated[str | None, Header()] = None,
    ) -> ToggleOut:
        actor = (x_mifal_actor or "mifal")[:100]
        now = utcnow()
        toggle = session.get(Toggle, name)
        before: str | None = toggle.state if toggle else None
        if toggle is None:
            toggle = Toggle(name=name, state="off", description="", created_at=now, changed_at=now, changed_by=actor)
            session.add(toggle)
        description_changed = body.description is not None and body.description != toggle.description
        if body.description is not None:
            toggle.description = body.description
        for attr in ("ticket", "pr"):
            if attr in body.model_fields_set:
                setattr(toggle, attr, getattr(body, attr))
        if body.state is not None:
            toggle.state = body.state
        if before is None or toggle.state != before or description_changed:
            toggle.changed_at = now
            toggle.changed_by = actor
            session.add(ToggleHistory(
                name=name, at=now, by=actor, from_state=before, to_state=toggle.state, description=toggle.description,
            ))
        session.commit()
        session.refresh(toggle)
        return _out(toggle)

    @router.get("/toggles/{name}/history", dependencies=guard)
    def history(name: Annotated[str, Path(pattern=NAME_PATTERN)], session: Db) -> list[HistoryOut]:
        if session.get(Toggle, name) is None:
            raise HTTPException(404, f"no toggle {name!r}")
        rows = session.scalars(
            select(ToggleHistory).where(ToggleHistory.name == name).order_by(ToggleHistory.at.desc(), ToggleHistory.id.desc())
        )
        return [
            HistoryOut(at=h.at, by=h.by, from_state=h.from_state, to_state=h.to_state, description=h.description)  # type: ignore[arg-type]
            for h in rows
        ]

    @router.get("/testers", dependencies=guard)
    def get_testers(session: Db) -> list[TesterModel]:
        return [TesterModel(ip=t.ip, label=t.label) for t in session.scalars(select(Tester).order_by(Tester.ip))]

    @router.put("/testers", dependencies=guard)
    def put_testers(body: TestersIn, session: Db) -> list[TesterModel]:
        seen: dict[str, str] = {}
        for t in body.testers:
            try:
                ip = str(ipaddress.ip_address(t.ip.strip()))
            except ValueError:
                raise HTTPException(422, f"not an IP address: {t.ip!r}") from None
            seen[ip] = t.label
        for existing in session.scalars(select(Tester)):
            if existing.ip not in seen:
                session.delete(existing)
            else:
                existing.label = seen.pop(existing.ip)
        for ip, label in seen.items():
            session.add(Tester(ip=ip, label=label))
        session.commit()
        return get_testers(session)

    @router.get("/whoami", dependencies=guard)
    def whoami(request: Request) -> WhoAmI:
        return WhoAmI(ip=client_ip(request, settings.trusted_proxies))

    @router.post("/session")
    def session_(request: Request, session: Db, authorization: Annotated[str | None, Header()] = None) -> dict[str, Any]:
        ip = client_ip(request, settings.trusted_proxies)
        if not _same(_bearer(authorization), settings.smoke_token):
            log.warning("smoke session denied: bad token (ip=%s)", ip)
            raise HTTPException(401, "missing or invalid smoke token", headers={"WWW-Authenticate": "Bearer"})
        if not ip or session.get(Tester, ip) is None:
            log.warning("smoke session denied: ip not in testers (ip=%s)", ip)
            raise HTTPException(403, "client IP is not in the testers list")
        log.warning("smoke session issued (ip=%s)", ip)
        return settings.mint_session()

    return router


def install(app: FastAPI, sessionmaker_: sessionmaker[Session], settings: Settings | None = None) -> APIRouter:
    """Mount the router and register the state `is_on` reads. `settings` defaults to the environment."""
    settings = settings or Settings.from_env()
    router = make_router(sessionmaker_, settings)
    app.state.mifal_toggles = router.state  # type: ignore[attr-defined]
    app.include_router(router)
    return router
