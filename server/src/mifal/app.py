"""FastAPI application factory: JSON API under /api plus the static SPA."""

import asyncio
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import __version__
from . import home as home_mod
from . import hub as hub_mod
from . import logs as logs_mod
from . import shutdown
from .runtime import wall_watch
from .loop_watchdog import LoopWatchdog
from .logs import request_duration_s
from .api.deps import ApiError, CreatedNotPlaced
from .api.gates import TS_SCOPE_KEY, owner_gate
from .api.owner_routes import router as owner_router
from .owner_key import OwnerKey
from .api.add_routes import router as add_router
from .api.brain_routes import router as brain_router
from .api.context_routes import router as context_router
from .api.global_routes import router as global_router
from .api.knowledge_routes import router as knowledge_router
from .api.deploy_routes import router as deploy_router
from .api.sandbox_routes import router as sandbox_router
from .api.prod_routes import router as prod_router
from .api.flaky_routes import router as flaky_router
from .api.scorecard_routes import router as scorecard_router
from .api.autonomous_routes import router as autonomous_router
from .api.test_time_routes import router as test_time_router
from .api.follow_up_routes import router as follow_up_router
from .api.idea_ai_routes import router as idea_ai_router
from .api.idea_routes import router as idea_router
from .api.surprise_routes import router as surprise_router
from .api.triage_routes import global_router as triage_global_router, router as triage_router
from .api.log_routes import router as log_router
from .api.feature_routes import router as feature_router
from .api.challenge_routes import router as challenge_router
from .api.lab_routes import bench_router as lab_bench_router
from .api.lab_routes import router as lab_router
from .api.fact_check_routes import router as fact_check_router
from .api.tip_routes import router as tip_router
from .api.model_move_routes import router as model_move_router
from .api.manager_routes import global_router as manager_global_router, router as manager_router
from .api.stub_routes import router as stub_router
from .api.daily_routes import router as daily_router
from .api.toggle_routes import router as toggle_router
from .api.repo_routes import router as repo_router
from .api.design_routes import kit_router as design_kit_router
from .api.design_routes import router as design_router
from .api.net_routes import router as net_router
from .api.runtime_routes import router as runtime_router
from .api.sse import install_server_exit_hook
from .api.workflow_routes import _Invalid
from .api.publish_routes import router as publish_router
from .api.workflow_routes import router as workflow_router
from .runtime.ports import GitHubError
from .workflows import (
    VersionNotFound,
    WorkflowExists,
    WorkflowInvalid,
    WorkflowNotFound,
)

PROJECT_ENV = "MIFAL_PROJECT"  # legacy (phase 2); unused, kept while cli.py still imports it
WEB_DIST_ENV = "MIFAL_WEB_DIST"
RUNTIME_ENV = "MIFAL_RUNTIME"  # "0" disables the engine
CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
BIND_HOST_ENV = "MIFAL_BIND_HOST"  # set by `mifal serve`; enables the Host check below
ALLOWED_HOSTS_ENV = "MIFAL_ALLOWED_HOSTS"  # extra comma-separated host names (e.g. behind a reverse proxy)
TAILSCALE_NAME_ENV = "MIFAL_TAILSCALE_NAME"  # set by `mifal serve --tailscale`: the ts.net name behind `tailscale serve`
TAILSCALE_LOGINS_ENV = "MIFAL_TAILSCALE_LOGINS"  # comma-separated logins allowed on that name
TAILSCALE_LOGIN_HEADER = "tailscale-user-login"  # set by `tailscale serve`, which strips a client's copy
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def allowed_hosts() -> set[str] | None:
    """Host names the server answers to, or None (no check) when it is bound to every interface on purpose."""
    bind = os.environ.get(BIND_HOST_ENV)
    if not bind or bind in ("0.0.0.0", "::"):
        return None
    extra = {h.strip().lower() for h in os.environ.get(ALLOWED_HOSTS_ENV, "").split(",") if h.strip()}
    ts_name = os.environ.get(TAILSCALE_NAME_ENV, "").strip().lower()
    return LOCAL_HOSTS | {bind.lower()} | extra | ({ts_name} if ts_name else set())


def _hostname(netloc: str) -> str:
    """"127.0.0.1:4995" -> "127.0.0.1", "[::1]:4995" -> "::1"."""
    netloc = netloc.strip().lower()
    if netloc.startswith("["):
        return netloc[1:].split("]", 1)[0]
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc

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


def find_web_dist() -> Path | None:
    """`$MIFAL_WEB_DIST`, then `<clone>/web/dist`."""
    candidates: list[Path] = []
    env = os.environ.get(WEB_DIST_ENV)
    if env:
        candidates.append(Path(env).expanduser())
    candidates.append(Path(__file__).resolve().parents[3] / "web" / "dist")
    for c in candidates:
        if (c / "index.html").is_file():
            return c.resolve()
    return None


class _TailscalePath:
    """`tailscale serve` is given `http://127.0.0.1:<port>/_ts/<secret>` and joins that path with the request path, so
    only requests that came through it carry the secret. The prefix is cut off in place (the access log never shows it)
    and the request is marked: a copied Tailscale login header from a local program proves nothing without it."""

    def __init__(self, app: Callable, owner: OwnerKey) -> None:
        self.app = app
        self.owner = owner

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] in ("http", "websocket") and scope.get("path", "").startswith("/_ts/") and self.owner.ts_secret:
            segs = scope["path"].split("/", 3)  # ['', '_ts', secret, 'rest...']
            if len(segs) >= 3 and self.owner.ts_secret_matches(segs[2]):
                tail = "/" + (segs[3] if len(segs) > 3 else "")
                scope["path"] = tail
                raw = scope.get("raw_path")
                if raw:
                    prefix = f"/_ts/{segs[2]}".encode()
                    scope["raw_path"] = (raw[len(prefix):] or b"/") if raw.startswith(prefix) else raw
                scope[TS_SCOPE_KEY] = True
        await self.app(scope, receive, send)


def create_app(
    home: str | os.PathLike[str] | None = None,
    web_dist: str | os.PathLike[str] | None = None,
    *,
    runtime_factory: hub_mod.RuntimeFactory | None = None,
    start_runtime: bool | None = None,
    hub: hub_mod.Hub | None = None,
    background: bool = True,
    runtime_loops: bool | Collection[str] | None = None,
) -> FastAPI:
    """Build the app around a `Hub` (every registered repo). The hub, and with it every repo's engine, runs inside
    the lifespan unless `start_runtime` is False (default: unless `MIFAL_RUNTIME=0`); then every runtime endpoint
    answers 503."""
    if hub is None:
        if start_runtime is None:
            start_runtime = os.environ.get(RUNTIME_ENV) != "0"
        hub = hub_mod.Hub(
            home_mod.open_home(home), mode="ui", runtime_factory=runtime_factory, start_runtime=start_runtime,
            background=background, runtime_loops=runtime_loops,
        )
    dist = Path(web_dist).resolve() if web_dist else find_web_dist()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logs_mod.setup(hub.home.root)
        shutdown.reset()
        hub.bus.bind_loop(asyncio.get_running_loop())
        watchdog = LoopWatchdog()
        watchdog.start()
        app.state.watchdog = watchdog
        app.state.stopping = asyncio.Event()
        app.state.lab_pdf_lock = asyncio.Lock()
        install_server_exit_hook()
        await hub.start()
        try:
            yield
        finally:
            since = shutdown.stop_requested_at() or time.monotonic()
            app.state.stopping.set()  # ends open SSE streams
            await hub.stop()
            await watchdog.stop()
            await hub.drain_workers(since)  # at most 10 s for worker threads, and the log says what it waited for
            await asyncio.to_thread(wall_watch.watcher.stop)  # #1472: the wall's `log stream` must not outlive the server
            logs_mod.teardown()

    owner = OwnerKey.open(hub.home.root)
    app = FastAPI(title="mifal", version=__version__, lifespan=lifespan, dependencies=[Depends(owner_gate)])
    app.state.hub = hub
    app.state.owner = owner
    app.state.web_dist = dist
    app.state.stopping = asyncio.Event()
    app.state.lab_pdf_lock = asyncio.Lock()  # one PDF of the Lab at a time (lab_pdf.py)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    hosts = allowed_hosts()
    ts_name = os.environ.get(TAILSCALE_NAME_ENV, "").strip().lower()
    ts_logins = {x.strip().lower() for x in os.environ.get(TAILSCALE_LOGINS_ENV, "").split(",") if x.strip()}

    @app.middleware("http")
    async def _local_only(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Defend the local server against other web pages: DNS rebinding (unknown Host) and cross-site requests
        that change state (a foreign Origin on POST/PUT/DELETE; browsers send no CORS preflight for bodiless POSTs).
        Requests under the tailnet name are served only for an allowed Tailscale login."""
        host = request.headers.get("host", "")
        peer = request.client.host if request.client else ""
        forwarded = request.headers.get("x-forwarded-host")
        if ts_name and forwarded and peer in LOCAL_HOSTS:  # a proxy on this machine; a remote peer's copy is ignored
            host = forwarded.split(",")[0].strip()
        if hosts is not None and _hostname(host) not in hosts:
            return JSONResponse(status_code=400, content={"detail": f"unknown host {host!r}"})
        # `tailscale serve` proxies from this machine, and may pass the client's own Host through, so the Host alone
        # cannot tell tailnet traffic from a local browser: a login header or any forwarding header marks a proxied
        # request too. A direct local browser sends none of them.
        proxied = (
            TAILSCALE_LOGIN_HEADER in request.headers
            or "x-forwarded-for" in request.headers
            or "x-forwarded-host" in request.headers
        )
        if ts_name and (_hostname(host) == ts_name or proxied):
            login = request.headers.get(TAILSCALE_LOGIN_HEADER, "").strip().lower()
            if login not in ts_logins:
                seen = f"the login {login!r}" if login else "no Tailscale login"
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": f"mifal is not open to {seen} here. Ask the mifal owner to run "
                        f"`mifal tailscale allow {login or '<login>'}` and restart."
                    },
                )
        origin = request.headers.get("origin")
        if request.method not in _SAFE_METHODS and origin and origin not in CORS_ORIGINS:
            if urlsplit(origin).netloc.lower() != host.lower():
                return JSONResponse(status_code=403, content={"detail": "cross-origin request refused"})
        return await call_next(request)

    @app.middleware("http")
    async def _timing(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        """Tells the access log how long the request took (`logs.AccessFilter` keeps slow ones and writes)."""
        started = time.perf_counter()
        response = await call_next(request)
        request_duration_s.set(time.perf_counter() - started)
        return response

    app.add_middleware(_TailscalePath, owner=owner)  # last added = outermost: it strips the secret path before anything logs it

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"] if x not in ("body", "path"))
            parts.append(f"{loc}: {e['msg']}" if loc else str(e["msg"]))
        return JSONResponse(status_code=422, content={"detail": "; ".join(parts)})

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.body)

    @app.exception_handler(CreatedNotPlaced)
    async def _created_not_placed(_: Request, exc: CreatedNotPlaced) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.body)

    @app.exception_handler(WorkflowNotFound)
    async def _wf_not_found(_: Request, exc: WorkflowNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(VersionNotFound)
    async def _version_not_found(_: Request, exc: VersionNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(WorkflowExists)
    async def _wf_exists(_: Request, exc: WorkflowExists) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc), "reason": "workflow_exists"})

    @app.exception_handler(WorkflowInvalid)
    async def _wf_invalid(_: Request, exc: WorkflowInvalid) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(_Invalid)
    async def _invalid_response(_: Request, exc: _Invalid) -> JSONResponse:
        return exc.response

    @app.exception_handler(GitHubError)
    async def _github_error(_: Request, exc: GitHubError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(hub_mod.RepoNotFound)
    async def _repo_not_found(_: Request, exc: hub_mod.RepoNotFound) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(hub_mod.RepoUnavailable)
    async def _repo_unavailable(_: Request, exc: hub_mod.RepoUnavailable) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc), "reason": exc.reason})

    @app.exception_handler(hub_mod.RepoConflictError)
    async def _repo_conflict(_: Request, exc: hub_mod.RepoConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=409, content={"detail": str(exc), "reason": exc.reason, "repo_id": exc.repo_id}
        )

    @app.exception_handler(hub_mod.RepoInvalid)
    async def _repo_invalid(_: Request, exc: hub_mod.RepoInvalid) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    app.include_router(owner_router)
    app.include_router(add_router)
    app.include_router(global_router)
    app.include_router(repo_router)
    app.include_router(workflow_router)
    app.include_router(publish_router)
    app.include_router(runtime_router)
    app.include_router(design_router)
    app.include_router(net_router)
    app.include_router(design_kit_router)
    app.include_router(knowledge_router)
    app.include_router(prod_router)
    app.include_router(deploy_router)
    app.include_router(sandbox_router)
    app.include_router(brain_router)
    app.include_router(context_router)
    app.include_router(log_router)
    app.include_router(follow_up_router)
    app.include_router(idea_ai_router)
    app.include_router(idea_router)
    app.include_router(surprise_router)
    app.include_router(triage_router)
    app.include_router(triage_global_router)
    app.include_router(flaky_router)
    app.include_router(scorecard_router)
    app.include_router(autonomous_router)
    app.include_router(test_time_router)
    app.include_router(toggle_router)
    app.include_router(feature_router)
    app.include_router(manager_router)
    app.include_router(challenge_router)
    app.include_router(lab_router)
    app.include_router(lab_bench_router)
    app.include_router(fact_check_router)
    app.include_router(tip_router)
    app.include_router(model_move_router)
    app.include_router(stub_router)
    app.include_router(daily_router)
    app.include_router(manager_global_router)

    catch_all = APIRouter(prefix="/api")

    @catch_all.api_route("/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def api_not_found(rest: str) -> Response:
        raise HTTPException(404, f"no such endpoint: /api/{rest}")

    app.include_router(catch_all)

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
    """Uvicorn entry point (`factory=True`); the home comes from $MIFAL_HOME."""
    return create_app(home_mod.home_dir())
