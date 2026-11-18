"""`mifal` command line interface."""

from __future__ import annotations

import asyncio
import os
import signal
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Optional

import typer

from . import __version__
from .app import BIND_HOST_ENV, PROJECT_ENV
from .config import Project, load_project, resolve_project_dir
from .db import create_tables, make_engine
from .initialize import init_project

app = typer.Typer(help="mifal: a factory that builds and manages AI factories.", no_args_is_help=True)

ProjectOpt = Annotated[
    Path,
    typer.Option("--project", "-p", help="Project directory (contains .mifal/)."),
]


@app.callback()
def _root() -> None:
    pass


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def init(project: ProjectOpt = Path(".")) -> None:
    """Create .mifal/ in PROJECT and seed built-in agents, checks and the default factory."""
    proj = init_project(project)
    typer.echo(f"Initialized mifal project at {proj.root}")


@app.command()
def ui(
    project: ProjectOpt = Path("."),
    host: Annotated[Optional[str], typer.Option(help="Bind host (default: config or 127.0.0.1).")] = None,
    port: Annotated[Optional[int], typer.Option(help="Bind port (default: config or 8765).")] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the browser.")] = False,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes (dev).")] = False,
) -> None:
    """Serve the API and the built UI for PROJECT (auto-inits when needed)."""
    import uvicorn

    root = resolve_project_dir(project)
    if not (root / ".mifal").is_dir():
        init_project(root)
        typer.echo(f"Initialized mifal project at {root}")
    cfg = load_project(root)
    bind_host = host or cfg.host
    bind_port = port or cfg.port
    os.environ[PROJECT_ENV] = str(root)
    os.environ[BIND_HOST_ENV] = bind_host

    url = f"http://{'localhost' if bind_host in ('0.0.0.0', '::') else bind_host}:{bind_port}"
    typer.echo(f"mifal serving {root} at {url}")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(
        "mifal.app:app_factory",
        factory=True,
        host=bind_host,
        port=bind_port,
        reload=reload,
        log_level="info",
    )


# -- mifal run: the headless engine -------------------------------------------------------------

DEFAULT_ONCE_TIMEOUT_S = 7200.0


def _log(message: str) -> None:
    typer.echo(f"{datetime.now().strftime('%H:%M:%S')} {message}")


def _format_ms(ms: int | None) -> str:
    if ms is None:
        return "-"
    seconds = ms // 1000
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


class _ProgressLogger:
    """Turns bus events into log lines: run started/finished, step finished."""

    def __init__(self, runtime: Any) -> None:
        self._runtime = runtime
        self._runs: dict[tuple[str, int], str] = {}
        self._steps: dict[tuple[str, int, str], str] = {}

    def handle(self, event: dict[str, Any]) -> None:
        if event.get("type") not in ("run", "step"):
            return
        ticket, seq = str(event["ticket"]), int(event["seq"])
        try:
            record = self._runtime.index.load(ticket, seq)
        except (OSError, ValueError):
            return
        label = f"run {ticket}/{seq}"
        for s in record.steps:
            key = (ticket, seq, s.id)
            if s.status in ("succeeded", "failed", "cancelled", "interrupted") and self._steps.get(key) != s.status:
                self._steps[key] = s.status
                tail = f" ({s.summary})" if s.summary else ""
                _log(f"  {label} step {s.id} {s.status} in {_format_ms(s.duration_ms)}{tail}")
        previous = self._runs.get((ticket, seq))
        if record.status != previous:
            self._runs[(ticket, seq)] = record.status
            if record.status == "running":
                _log(f"{label} started")
            elif record.status in ("succeeded", "failed", "cancelled", "interrupted"):
                extra = f": {record.error.message}" if record.error else (f" -> {record.pr.url}" if record.pr else "")
                _log(f"{label} {record.status} in {_format_ms(record.duration_ms)}, ${record.cost_usd:.2f}{extra}")


async def _run_headless(project: Project, once: bool, timeout_s: float) -> int:
    from .runtime.bus import EventBus
    from .runtime.engine import Runtime

    engine = make_engine(project.db_path)
    create_tables(engine)
    bus = EventBus()
    bus.bind_loop(asyncio.get_running_loop())
    runtime = Runtime(project, engine, bus, mode="headless")
    queue = bus.subscribe()
    progress = _ProgressLogger(runtime)

    async def pump() -> None:
        while True:
            progress.handle(await queue.get())

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    await runtime.start()
    try:
        status = runtime.status()
        if status.state == "external":
            typer.echo(f"Another mifal engine is already running for this project ({status.external_owner}).", err=True)
            return 1
        _log(f"mifal engine started for {project.root} (factory: {status.active_factory or 'none'}, repo: {status.repo or 'unknown'})")
        if status.active_factory is None:
            _log("no active factory is set: activate one in the UI (Factories) before issues can run")
        pump_task = asyncio.create_task(pump())
        try:
            if once:
                await runtime.sync_now()  # enqueue what is Ready right now; run_until_idle only drains
                waiter = asyncio.create_task(runtime.run_until_idle(timeout_s))
                stopper = asyncio.create_task(stop.wait())
                await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
                stopper.cancel()
                if stop.is_set():
                    waiter.cancel()
                    _log("interrupted; stopping (unfinished runs resume next time)")
                    return 130
                try:
                    waiter.result()
                except TimeoutError:
                    typer.echo(f"Timed out after {timeout_s:.0f}s with runs still active.", err=True)
                    return 1
            else:
                await stop.wait()
                _log("stopping (unfinished runs resume next time)")
        finally:
            pump_task.cancel()
            await asyncio.gather(pump_task, return_exceptions=True)
            progress.handle({"type": "board"})
    finally:
        bus.unsubscribe(queue)
        await runtime.stop()
        engine.dispose()
    _log("idle; done" if once else "stopped")
    return 0


@app.command()
def run(
    project: ProjectOpt = Path("."),
    once: Annotated[bool, typer.Option("--once", help="Process the queue until empty, then exit.")] = False,
    timeout: Annotated[float, typer.Option(help="With --once: give up waiting after this many seconds.")] = DEFAULT_ONCE_TIMEOUT_S,
) -> None:
    """Run the factory engine headless (no UI): sync GitHub, run Ready issues, open PRs."""
    root = resolve_project_dir(project)
    if not (root / ".mifal").is_dir():
        typer.echo(f"{root} is not a mifal project: run `mifal init` first.", err=True)
        raise typer.Exit(2)
    code = asyncio.run(_run_headless(load_project(root), once, timeout))
    if code:
        raise typer.Exit(code)


# -- mifal doctor ---------------------------------------------------------------------------------

_STATUS_MARK = {"ok": "ok   ", "warn": "WARN ", "error": "ERROR"}


@app.command()
def doctor(project: ProjectOpt = Path(".")) -> None:
    """Check that this machine and project are ready to run factories."""
    from . import doctor as doctor_mod

    root = resolve_project_dir(project)
    if not (root / ".mifal").is_dir():
        typer.echo(f"{root} is not a mifal project: run `mifal init` first.", err=True)
        raise typer.Exit(2)
    loaded = load_project(root)
    engine = make_engine(loaded.db_path)
    create_tables(engine)
    try:
        report = doctor_mod.run(loaded, None, engine)
    finally:
        engine.dispose()
    width = max(len(c.label) for c in report.checks)
    for c in report.checks:
        typer.echo(f"{_STATUS_MARK[c.status]}  {c.label.ljust(width)}  {c.detail}")
        if c.fix and c.status != "ok":
            typer.echo(f"       {' ' * width}  fix: {c.fix}")
    if not report.ok:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
