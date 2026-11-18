"""FastAPI application factory: JSON API under /api plus the static SPA."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from sqlalchemy import Engine
from sqlmodel import Session

from . import __version__, agents, checks
from .api.runtime_routes import RuntimeLike
from .api.runtime_routes import router as runtime_router
from .api.sse import install_server_exit_hook
from .config import Project, load_project
from .db import Check, create_tables, make_engine
from .runtime.bus import EventBus
from .runtime.engine import Runtime
from .runtime.ports import GitHubError
from .schemas import (
    FACTORY_NAME_PATTERN,
    AgentDetail,
    AgentSummary,
    CheckDetail,
    CheckSummary,
    CreateContent,
    CreateCopy,
    CreateEmpty,
    CreateFactoryRequest,
    CreateTemplate,
    DraftSaved,
    Factory,
    FactoryDetail,
    FactorySummary,
    Health,
)
from .store import (
    FactoryExists,
    FactoryInvalid,
    FactoryNotFound,
    FactoryStore,
    load_factory_file,
    load_template,
)

PROJECT_ENV = "MIFAL_PROJECT"
WEB_DIST_ENV = "MIFAL_WEB_DIST"
RUNTIME_ENV = "MIFAL_RUNTIME"  # "0" disables the engine
CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
BIND_HOST_ENV = "MIFAL_BIND_HOST"  # set by `mifal ui`; enables the Host check below
ALLOWED_HOSTS_ENV = "MIFAL_ALLOWED_HOSTS"  # extra comma-separated host names (e.g. behind a reverse proxy)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def allowed_hosts() -> set[str] | None:
    """Host names the server answers to, or None (no check) when it is bound to every interface on purpose."""
    bind = os.environ.get(BIND_HOST_ENV)
    if not bind or bind in ("0.0.0.0", "::"):
        return None
    extra = {h.strip().lower() for h in os.environ.get(ALLOWED_HOSTS_ENV, "").split(",") if h.strip()}
    return LOCAL_HOSTS | {bind.lower()} | extra


def _hostname(netloc: str) -> str:
    """"127.0.0.1:8765" -> "127.0.0.1", "[::1]:8765" -> "::1"."""
    netloc = netloc.strip().lower()
    if netloc.startswith("["):
        return netloc[1:].split("]", 1)[0]
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc

NameParam = Annotated[str, PathParam(pattern=FACTORY_NAME_PATTERN)]

_NO_UI_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>mifal</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:36rem;margin:15vh auto;padding:0 1rem;color:#222}
code{background:#eee;padding:.1em .35em;border-radius:4px}</style></head>
<body><h1>mifal</h1>
<p>The API is running, but no built UI was found.</p>
<p>Build it with <code>scripts/build.sh</code> (or <code>cd web &amp;&amp; npm run build</code>),
or point <code>MIFAL_WEB_DIST</code> at a built <code>dist</code> directory.</p>
<p>API health: <a href="/api/health"><code>/api/health</code></a></p>
</body></html>"""


def find_web_dist(project: Project) -> Path | None:
    """`<project>/.mifal/.core/web`, then `$MIFAL_WEB_DIST`, then repo `web/dist`."""
    candidates: list[Path] = [project.core_web_dir]
    env = os.environ.get(WEB_DIST_ENV)
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(Path(__file__).resolve().parents[3] / "web" / "dist")
    for c in candidates:
        if (c / "index.html").is_file():
            return c.resolve()
    return None


RuntimeFactory = Callable[[Project, Engine, EventBus], RuntimeLike]


def default_runtime_factory(project: Project, engine: Engine, bus: EventBus) -> RuntimeLike:
    return Runtime(project, engine, bus, mode="ui")


def create_app(
    project_dir: str | os.PathLike[str] | None = None,
    web_dist: str | os.PathLike[str] | None = None,
    *,
    runtime_factory: RuntimeFactory | None = None,
    start_runtime: bool | None = None,
) -> FastAPI:
    """Build the app. The engine runs inside its lifespan unless `start_runtime` is False
    (default: unless `MIFAL_RUNTIME=0`); then every runtime endpoint answers 503."""
    project = load_project(project_dir)
    for d in (project.agents_dir, project.checks_dir, project.factories_dir):
        d.mkdir(parents=True, exist_ok=True)
    engine: Engine = make_engine(project.db_path)
    create_tables(engine)
    store = FactoryStore(project)
    dist = Path(web_dist).resolve() if web_dist else find_web_dist(project)

    if start_runtime is None:
        start_runtime = os.environ.get(RUNTIME_ENV) != "0"
    make_runtime = runtime_factory or default_runtime_factory
    bus = EventBus()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        bus.bind_loop(asyncio.get_running_loop())
        app.state.stopping = asyncio.Event()
        install_server_exit_hook()
        runtime = make_runtime(project, engine, bus) if start_runtime else None
        app.state.runtime = runtime
        if runtime is not None:
            await runtime.start()
        try:
            yield
        finally:
            app.state.stopping.set()  # ends open SSE streams
            if runtime is not None:
                await runtime.stop()

    app = FastAPI(title="mifal", version=__version__, lifespan=lifespan)
    app.state.project = project
    app.state.engine = engine
    app.state.web_dist = dist
    app.state.bus = bus
    app.state.runtime = None
    app.state.stopping = asyncio.Event()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    hosts = allowed_hosts()

    @app.middleware("http")
    async def _local_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Defend the local server against other web pages: DNS rebinding (unknown Host) and cross-site requests
        that change state (a foreign Origin on POST/PUT/DELETE; browsers send no CORS preflight for bodiless POSTs)."""
        host = request.headers.get("host", "")
        if hosts is not None and _hostname(host) not in hosts:
            return JSONResponse(status_code=400, content={"detail": f"unknown host {host!r}"})
        origin = request.headers.get("origin")
        if request.method not in _SAFE_METHODS and origin and origin not in CORS_ORIGINS:
            if urlsplit(origin).netloc.lower() != host.lower():
                return JSONResponse(status_code=403, content={"detail": "cross-origin request refused"})
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"] if x not in ("body", "path"))
            parts.append(f"{loc}: {e['msg']}" if loc else str(e["msg"]))
        return JSONResponse(status_code=422, content={"detail": "; ".join(parts)})

    @app.exception_handler(GitHubError)
    async def _github_error(_: Request, exc: GitHubError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    def get_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    SessionDep = Annotated[Session, Depends(get_session)]
    api = APIRouter(prefix="/api")

    # -- health ----------------------------------------------------------
    @api.get("/health")
    def health() -> Health:
        return Health(version=__version__)

    # -- factories -------------------------------------------------------
    @api.get("/factories")
    def list_factories() -> list[FactorySummary]:
        return store.list()

    @api.post("/factories", status_code=201)
    def create_factory(body: CreateFactoryRequest, session: SessionDep) -> FactoryDetail:
        name = body.name
        if store.exists(name):
            raise HTTPException(409, f"factory {name!r} already exists")
        if isinstance(body, CreateEmpty):
            factory = Factory(name=name)
        elif isinstance(body, CreateTemplate):
            ids = {c.path: c.id for c in checks.scan_checks(project, session) if c.id}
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
        else:
            assert isinstance(body, CreateContent)
            factory = body.factory
        try:
            return store.create(name, factory.model_copy(update={"name": name}))
        except FactoryExists as exc:  # lost a race
            raise HTTPException(409, f"factory {name!r} already exists") from exc

    @api.get("/factories/{name}")
    def get_factory(name: NameParam) -> FactoryDetail:
        try:
            return store.get(name)
        except FactoryNotFound as exc:
            raise HTTPException(404, f"factory {name!r} not found") from exc
        except FactoryInvalid as exc:
            raise HTTPException(422, str(exc)) from exc

    @api.put("/factories/{name}")
    def put_factory(name: NameParam, factory: Factory) -> FactoryDetail:
        if not store.exists(name):
            raise HTTPException(404, f"factory {name!r} not found")
        return store.put(name, factory)

    @api.delete("/factories/{name}", status_code=204)
    def delete_factory(name: NameParam) -> Response:
        try:
            store.delete(name)
        except FactoryNotFound as exc:
            raise HTTPException(404, f"factory {name!r} not found") from exc
        return Response(status_code=204)

    @api.put("/factories/{name}/draft")
    def put_draft(name: NameParam, factory: Factory) -> DraftSaved:
        try:
            return DraftSaved(draft_updated_at=store.put_draft(name, factory))
        except FactoryNotFound as exc:
            raise HTTPException(404, f"factory {name!r} not found") from exc

    @api.delete("/factories/{name}/draft", status_code=204)
    def delete_draft(name: NameParam) -> Response:
        try:
            store.delete_draft(name)
        except FactoryNotFound as exc:
            raise HTTPException(404, f"factory {name!r} not found") from exc
        return Response(status_code=204)

    # -- agents ----------------------------------------------------------
    @api.get("/agents")
    def list_agents() -> list[AgentSummary]:
        return agents.list_agents(project)

    @api.get("/agents/{file:path}")
    def get_agent(file: str) -> AgentDetail:
        try:
            detail = agents.get_agent(project, file)
        except agents.InvalidAgentFile as exc:
            raise HTTPException(400, str(exc)) from exc
        if detail is None:
            raise HTTPException(404, f"agent {file!r} not found")
        return detail

    # -- checks ----------------------------------------------------------
    @api.get("/checks")
    def list_checks(session: SessionDep) -> list[CheckSummary]:
        return [checks.to_summary(c) for c in checks.scan_checks(project, session)]

    @api.get("/checks/{check_id}")
    def get_check(check_id: int, session: SessionDep) -> CheckDetail:
        checks.scan_checks(project, session)
        row = session.get(Check, check_id)
        if row is None:
            raise HTTPException(404, f"check {check_id} not found")
        return checks.to_detail(project, row)

    app.include_router(runtime_router)

    @api.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def api_not_found(rest: str) -> Response:
        raise HTTPException(404, f"no such endpoint: /api/{rest}")

    app.include_router(api)

    # -- static SPA ------------------------------------------------------
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> Response:
        web = app.state.web_dist
        if web is None:
            return HTMLResponse(_NO_UI_HTML)
        if path:
            candidate = (web / path).resolve()
            if candidate.is_relative_to(web) and candidate.is_file():
                return FileResponse(candidate)
            if "." in Path(path).name:  # missing asset: a real 404, not index.html
                raise HTTPException(404, "not found")
        return FileResponse(web / "index.html")

    return app


def app_factory() -> FastAPI:
    """Uvicorn entry point (`factory=True`); project dir comes from $MIFAL_PROJECT."""
    return create_app(os.environ.get(PROJECT_ENV))
