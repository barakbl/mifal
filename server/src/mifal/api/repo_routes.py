"""Repo-scoped factory, agent and check endpoints under `/api/repos/{repo}` (docs/multirepo.md §6)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi import Path as PathParam
from sqlmodel import Session

from .. import agents, checks
from ..db import Check
from ..importer import import_factory
from ..schemas import (
    FACTORY_NAME_PATTERN,
    AgentDetail,
    AgentSummary,
    CheckDetail,
    CheckSummary,
    CreateContent,
    CreateCopy,
    CreateEmpty,
    CreateFactoryRequest,
    CreateImport,
    CreateTemplate,
    DraftSaved,
    Factory,
    FactoryDetail,
    FactorySummary,
)
from ..store import (
    FactoryExists,
    FactoryInvalid,
    FactoryNotFound,
    load_factory_file,
    load_template,
)
from .deps import ctx_of, get_hub, resolve_ctx

NameParam = Annotated[str, PathParam(pattern=FACTORY_NAME_PATTERN)]

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


def _session(request: Request):
    with Session(ctx_of(request).engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(_session)]


# -- factories -----------------------------------------------------------------------------------


@router.get("/factories")
def list_factories(request: Request) -> list[FactorySummary]:
    return ctx_of(request).store.list()


@router.post("/factories", status_code=201)
def create_factory(body: CreateFactoryRequest, request: Request, session: SessionDep) -> FactoryDetail:
    ctx = ctx_of(request)
    store = ctx.store
    name = body.name
    if store.exists(name):
        raise HTTPException(409, f"factory {name!r} already exists")
    skipped: list[str] = []
    if isinstance(body, CreateEmpty):
        factory = Factory(name=name)
    elif isinstance(body, CreateTemplate):
        ids = {c.path: c.id for c in checks.scan_checks(ctx.project, session) if c.id}
        data = load_template(ids)
        data["name"] = name
        factory = Factory.model_validate(data)
    elif isinstance(body, CreateCopy):
        if not store.exists(body.copy_from):
            raise HTTPException(404, f"factory {body.copy_from!r} not found")
        try:
            factory = load_factory_file(store.file(body.copy_from))
        except FactoryInvalid as exc:
            raise HTTPException(422, str(exc)) from exc
    elif isinstance(body, CreateImport):
        source = get_hub(request).get(body.from_repo)  # 404 unknown repo, 409 missing repo
        try:
            factory, skipped = import_factory(source, ctx, body.from_factory)
        except FactoryNotFound as exc:
            raise HTTPException(404, f"factory {body.from_factory!r} not found in repo {body.from_repo!r}") from exc
        except FactoryInvalid as exc:
            raise HTTPException(422, str(exc)) from exc
    else:
        assert isinstance(body, CreateContent)
        factory = body.factory
    try:
        detail = store.create(name, factory.model_copy(update={"name": name}))
    except FactoryExists as exc:  # lost a race
        raise HTTPException(409, f"factory {name!r} already exists") from exc
    detail.import_skipped = skipped
    return detail


@router.get("/factories/{name}")
def get_factory(name: NameParam, request: Request) -> FactoryDetail:
    try:
        return ctx_of(request).store.get(name)
    except FactoryNotFound as exc:
        raise HTTPException(404, f"factory {name!r} not found") from exc
    except FactoryInvalid as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/factories/{name}")
def put_factory(name: NameParam, factory: Factory, request: Request) -> FactoryDetail:
    store = ctx_of(request).store
    if not store.exists(name):
        raise HTTPException(404, f"factory {name!r} not found")
    return store.put(name, factory)


@router.delete("/factories/{name}", status_code=204)
def delete_factory(name: NameParam, request: Request) -> Response:
    try:
        ctx_of(request).store.delete(name)
    except FactoryNotFound as exc:
        raise HTTPException(404, f"factory {name!r} not found") from exc
    return Response(status_code=204)


@router.put("/factories/{name}/draft")
def put_draft(name: NameParam, factory: Factory, request: Request) -> DraftSaved:
    try:
        return DraftSaved(draft_updated_at=ctx_of(request).store.put_draft(name, factory))
    except FactoryNotFound as exc:
        raise HTTPException(404, f"factory {name!r} not found") from exc


@router.delete("/factories/{name}/draft", status_code=204)
def delete_draft(name: NameParam, request: Request) -> Response:
    try:
        ctx_of(request).store.delete_draft(name)
    except FactoryNotFound as exc:
        raise HTTPException(404, f"factory {name!r} not found") from exc
    return Response(status_code=204)


# -- agents --------------------------------------------------------------------------------------


@router.get("/agents")
def list_agents(request: Request) -> list[AgentSummary]:
    return agents.list_agents(ctx_of(request).project)


@router.get("/agents/{file:path}")
def get_agent(file: str, request: Request) -> AgentDetail:
    try:
        detail = agents.get_agent(ctx_of(request).project, file)
    except agents.InvalidAgentFile as exc:
        raise HTTPException(400, str(exc)) from exc
    if detail is None:
        raise HTTPException(404, f"agent {file!r} not found")
    return detail


# -- checks --------------------------------------------------------------------------------------


@router.get("/checks")
def list_checks(request: Request, session: SessionDep) -> list[CheckSummary]:
    return [checks.to_summary(c) for c in checks.scan_checks(ctx_of(request).project, session)]


@router.get("/checks/{check_id}")
def get_check(check_id: int, request: Request, session: SessionDep) -> CheckDetail:
    project = ctx_of(request).project
    checks.scan_checks(project, session)
    row = session.get(Check, check_id)
    if row is None:
        raise HTTPException(404, f"check {check_id} not found")
    return checks.to_detail(project, row)
