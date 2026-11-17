"""`mifal` command line interface."""

from __future__ import annotations

import os
import threading
import webbrowser
from pathlib import Path
from typing import Annotated, Optional

import typer

from . import __version__
from .app import PROJECT_ENV
from .config import load_project, resolve_project_dir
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


if __name__ == "__main__":
    app()
