"""`mifal` command line interface (docs/multirepo.md §9)."""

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

from .runtime.states import is_stopped
from . import __version__, self_update, service, tailscale as ts_mod
from .app import BIND_HOST_ENV
from .home import HOME_ENV, Home, load_global_settings, open_home, save_global_settings
from .hub import Hub, RepoConflictError, RepoInvalid, RepoNotFound
from .schemas import AddRepoRequest, UpdateRepoRequest

app = typer.Typer(
    help="mifal: a factory that builds and manages AI workflows.",
    epilog="Tab completion: `mifal completion zsh` or `mifal completion fish` (docs/cli.md). `mifal tui` opens the full-screen app.",
    no_args_is_help=True,
)


def _active_workflow_labels(project, ids: list[str]) -> list[str]:
    """`["default·v2", …]` for the active workflows of a repo."""
    from .workflows import WorkflowStore

    store = WorkflowStore(project)
    labels = []
    for wid in ids:
        try:
            version = store.meta(wid).active_version
        except LookupError:
            version = None
        labels.append(f"{wid}·v{version}" if version else wid)
    return labels
repo_app = typer.Typer(help="Register and manage repos.", no_args_is_help=True)
app.add_typer(repo_app, name="repo")

brain_app = typer.Typer(help="Search the brain (the local knowledge vault).", no_args_is_help=True)
app.add_typer(brain_app, name="brain")

issue_app = typer.Typer(help="Watch and drive the run behind a board card (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(issue_app, name="issue")

report_app = typer.Typer(help="Reports on how the factory spends its time.", no_args_is_help=True)
app.add_typer(report_app, name="report")

board_app = typer.Typer(help="View the kanban boards of a repo's workflows (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(board_app, name="board")

triage_app = typer.Typer(help="Triage new GitHub issues: pick a board and a priority (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(triage_app, name="triage")

HomeOpt = Annotated[
    Optional[Path],
    typer.Option("--home", help="mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal)."),
]
RepoOpt = Annotated[Optional[list[str]], typer.Option("--repo", "-r", help="Repo id (repeatable; default: all).")]


@report_app.command("time")
def report_time(
    repo: RepoOpt = None,
    last: Annotated[int, typer.Option("--last", min=1, max=200, help="How many of the last merged tickets.")] = 20,
    home: HomeOpt = None,
) -> None:
    """Where the time goes: per merged ticket, the time in each phase, with totals, medians and throughput."""
    from . import time_report

    hub = Hub(_open_home(home), mode="headless", start_runtime=False)
    unknown = [r for r in repo or [] if r not in hub.ids()]
    if unknown:
        typer.echo(f"Unknown repo: {', '.join(unknown)}", err=True)
        raise typer.Exit(2)
    typer.echo(time_report.render_table(time_report.build(hub, repo or [], last)))


@app.callback()
def _root() -> None:
    pass


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


def _open_home(home: Path | None) -> Home:
    return open_home(home)


def _tailscale_preflight(settings, bind_host: str) -> str:
    """Check that `tailscale serve` can work and set the env the server's identity check reads. Returns the URL.
    Raises `ts_mod.TailscaleError` when Tailscale is not ready or the server is bound beyond loopback."""
    if bind_host in ("0.0.0.0", "::"):
        raise ts_mod.TailscaleError(
            f"--tailscale needs the server on loopback, not {bind_host}: tailscale serve proxies to 127.0.0.1. "
            "Use --host 127.0.0.1 (or turn the setting off with `mifal tailscale off`)."
        )
    node = ts_mod.Tailscale().status()
    os.environ[ts_mod.NAME_ENV] = node.dns_name
    os.environ[ts_mod.LOGINS_ENV] = ",".join(ts_mod.allowed_logins(node, settings.tailscale_allowed_logins))
    return ts_mod.url_for(node)


def _tailscale_preflight_or_exit(settings, bind_host: str) -> str:
    try:
        return _tailscale_preflight(settings, bind_host)
    except ts_mod.TailscaleError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2 if bind_host in ("0.0.0.0", "::") else 1)


_HOST_HELP = "Bind host (default: global settings, 127.0.0.1)."
_PORT_HELP = "Bind port (default: global settings, 8765)."


@app.command()
def serve(
    host: Annotated[Optional[str], typer.Option(help=_HOST_HELP)] = None,
    port: Annotated[Optional[int], typer.Option(help=_PORT_HELP)] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the browser.")] = False,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes (dev).")] = False,
    tailscale: Annotated[bool, typer.Option("--tailscale", help="Also reach mifal over your tailnet (tailscale serve, port 8443; saved as a setting).")] = False,
    home: HomeOpt = None,
) -> None:
    """Serve the API and the built UI for every registered repo."""
    _serve(host, port, open_browser, reload, home, tailscale)


@app.command(hidden=True)
def ui(
    host: Annotated[Optional[str], typer.Option(help=_HOST_HELP)] = None,
    port: Annotated[Optional[int], typer.Option(help=_PORT_HELP)] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="Open the browser.")] = False,
    reload: Annotated[bool, typer.Option("--reload", help="Auto-reload on code changes (dev).")] = False,
    home: HomeOpt = None,
) -> None:
    """Deprecated alias of `mifal serve` (old launchd plists and self-update re-execs still run it)."""
    typer.echo("mifal ui is now mifal serve", err=True)
    _serve(host, port, open_browser, reload, home, False)


def _serve(
    host: Optional[str],
    port: Optional[int],
    open_browser: bool,
    reload: bool,
    home: Path | None,
    tailscale: bool = False,
) -> None:
    import uvicorn

    h = _open_home(home)
    settings = load_global_settings(h)
    bind_host = host or settings.host
    bind_port = port or settings.port
    ts_url = None
    if tailscale:  # asked on the command line: fail before anything is served, and save the setting only on success
        ts_url = _tailscale_preflight_or_exit(settings, bind_host)
        if not settings.tailscale_serve:
            settings = save_global_settings(h, settings.model_copy(update={"tailscale_serve": True}))
    elif settings.tailscale_serve:  # asked by the setting (the launchd service): never take loopback access down with it
        try:
            ts_url = _tailscale_preflight(settings, bind_host)
        except ts_mod.TailscaleError as exc:
            typer.echo(f"warning: not serving on the tailnet: {exc}", err=True)
    os.environ[HOME_ENV] = str(h.root)
    os.environ[BIND_HOST_ENV] = bind_host
    os.environ[self_update.HOST_ENV] = "1"  # this process may update itself (docs/self-update.md)
    if reload:
        os.environ[self_update.RELOAD_ENV] = "1"

    owner = service.live_owner(h.root)  # one server per home (docs/service.md)
    if owner is not None:
        typer.echo(
            f"This home ({h.root}) is already served by {service.describe_owner(owner)}; not starting a second server.",
            err=True,
        )
        raise typer.Exit(1)

    if ts_url is not None:
        try:
            ts_mod.Tailscale().serve(bind_port)
            typer.echo(f"mifal on your tailnet at {ts_url}")
        except ts_mod.TailscaleError as exc:
            if tailscale:
                typer.echo(str(exc), err=True)
                raise typer.Exit(1)
            typer.echo(f"warning: not serving on the tailnet: {exc}", err=True)
            os.environ.pop(ts_mod.NAME_ENV, None)
            os.environ.pop(ts_mod.LOGINS_ENV, None)

    service.raise_open_file_limit()  # launchd's 256 broke the base test runs (false flaky tickets); children inherit it
    url = f"http://{'localhost' if bind_host in ('0.0.0.0', '::') else bind_host}:{bind_port}"
    typer.echo(f"mifal serving {h.root} at {url}")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    service.write_server_file(h.root, host=bind_host, port=bind_port, how=service.how_started())
    try:
        uvicorn.run(
            "mifal.app:app_factory",
            factory=True,
            host=bind_host,
            port=bind_port,
            reload=reload,
            log_level="info",
        )
    except KeyboardInterrupt:
        if not self_update.restart_requested():
            raise
    finally:
        if not self_update.restart_requested():  # a re-exec keeps the pid and rewrites the file
            service.clear_server_file(h.root)
    self_update.reexec_if_requested()  # a self-update asked for a restart: same interpreter, same argv


# -- mifal service: run `mifal serve` in the background (launchd) ------------------------------------

service_app = typer.Typer(help="Keep mifal running in the background (macOS launchd user agent).", no_args_is_help=True)
app.add_typer(service_app, name="service")


def _service(home: Path | None) -> service.Service:
    return service.Service(home=open_home(home).root, echo=typer.echo)


def _exit(code: int) -> None:
    if code:
        raise typer.Exit(code)


def _run_service(call) -> None:
    try:
        _exit(call())
    except service.ServiceError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)


@service_app.command("install")
def service_install(
    host: Annotated[Optional[str], typer.Option(help="Bind host (default: global settings, 127.0.0.1).")] = None,
    port: Annotated[Optional[int], typer.Option(help="Bind port (default: global settings, 8765).")] = None,
    tailscale: Annotated[bool, typer.Option("--tailscale", help="Also reach mifal over your tailnet (tailscale serve; saved as a setting).")] = False,
    home: HomeOpt = None,
) -> None:
    """Write the launchd agent and load it (safe to run again)."""
    svc = _service(home)
    h = open_home(home)
    settings = load_global_settings(h)
    if tailscale:
        _tailscale_preflight_or_exit(settings, host or settings.host)  # fails before launchd is touched
    elif settings.tailscale_serve:  # only the setting: the server's boot warns and goes on, so do the same
        try:
            _tailscale_preflight(settings, host or settings.host)
        except ts_mod.TailscaleError as exc:
            typer.echo(f"warning: not serving on the tailnet: {exc}", err=True)
    changed = tailscale and not settings.tailscale_serve
    if changed:
        save_global_settings(h, settings.model_copy(update={"tailscale_serve": True}))
    _run_service(lambda: svc.install(host or settings.host, port or settings.port, restart=changed))


@service_app.command("uninstall")
def service_uninstall(home: HomeOpt = None) -> None:
    """Stop the agent and remove its plist. The home is not touched."""
    _run_service(_service(home).uninstall)


@service_app.command("start")
def service_start(home: HomeOpt = None) -> None:
    """Load the agent (says who owns the home when another server runs)."""
    _run_service(_service(home).start)


@service_app.command("stop")
def service_stop(home: HomeOpt = None) -> None:
    """Unload the agent. A plain kill would be restarted by launchd (KeepAlive)."""
    _run_service(_service(home).stop)


@service_app.command("restart")
def service_restart(home: HomeOpt = None) -> None:
    """Restart the server."""
    _run_service(_service(home).restart)


@service_app.command("status")
def service_status(home: HomeOpt = None) -> None:
    """Running or not, pid, uptime, URL, version and whether self-update is available."""
    _run_service(_service(home).status)


@service_app.command("logs")
def service_logs(
    lines: Annotated[int, typer.Option("-n", "--lines", help="How many lines to show.")] = 50,
    follow: Annotated[bool, typer.Option("-f", "--follow", help="Keep following the log.")] = False,
    home: HomeOpt = None,
) -> None:
    """Show the tail of <home>/logs/service.log."""
    _run_service(lambda: _service(home).logs(lines, follow))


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
    """Turns bus events into log lines (prefixed with the repo id): run started/finished, step finished."""

    def __init__(self, hub: Hub) -> None:
        self._hub = hub
        self._runs: dict[tuple[str, str, int], str] = {}
        self._steps: dict[tuple[str, str, int, str], str] = {}

    def handle(self, event: dict[str, Any]) -> None:
        if event.get("type") not in ("run", "step") or "ticket" not in event:
            return
        repo_id = str(event.get("repo") or "")
        try:
            runtime = self._hub.get(repo_id).runtime
        except (RepoNotFound, RuntimeError):
            return
        if runtime is None:
            return
        ticket, seq = str(event["ticket"]), int(event["seq"])
        try:
            record = runtime.index.load(ticket, seq)  # type: ignore[attr-defined]
        except (OSError, ValueError):
            return
        label = f"{repo_id} run {ticket}/{seq}"
        for s in record.steps:
            key = (repo_id, ticket, seq, s.id)
            if is_stopped(s.status) and self._steps.get(key) != s.status:
                self._steps[key] = s.status
                tail = f" ({s.summary})" if s.summary else ""
                _log(f"  {label} step {s.id} {s.status} in {_format_ms(s.duration_ms)}{tail}")
        rkey = (repo_id, ticket, seq)
        if record.status != self._runs.get(rkey):
            self._runs[rkey] = record.status
            if record.status == "running":
                wf = f" [{record.workflow_id}·v{record.workflow_version}]" if record.workflow_id else ""
                _log(f"{label}{wf} started")
            elif record.status == "waiting":
                _log(f"{label} waiting for your answer (answer it in the mifal UI or on the GitHub issue)")
            elif is_stopped(record.status):
                extra = f": {record.error.message}" if record.error else (f" -> {record.pr.url}" if record.pr else "")
                _log(f"{label} {record.status} in {_format_ms(record.duration_ms)}, ${record.cost_usd:.2f}{extra}")


async def _run_headless(home: Home, repos: list[str] | None, once: bool, timeout_s: float) -> int:
    from .hub import Hub

    from . import logs

    logs.setup(home.root)
    hub = Hub(home, mode="headless", only=set(repos) if repos else None)
    hub.bus.bind_loop(asyncio.get_running_loop())
    if repos:
        unknown = [r for r in repos if r not in hub.ids()]
        if unknown:
            typer.echo(f"unknown repo: {', '.join(unknown)} (see `mifal repo list`)", err=True)
            return 2
    elif not hub.ids():
        typer.echo("No repos registered: add one with `mifal repo add PATH`.", err=True)
        return 2

    queue = hub.bus.subscribe()
    progress = _ProgressLogger(hub)

    async def pump() -> None:
        while True:
            progress.handle(await queue.get())

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    await hub.start()
    try:
        active = []
        paused = 0
        for rid in hub.ids() if not repos else repos:
            state, detail = hub.state(rid)
            if state != "ok":
                _log(f"{rid}: skipped ({detail or state})")
                continue
            ctx = hub.get(rid)
            rt = ctx.runtime
            status = rt.status() if rt else None
            if rt is None or status is None:
                continue
            if status.state == "external":
                typer.echo(f"{rid}: another mifal engine is already running for this repo ({status.external_owner}).", err=True)
                continue
            active_wf = _active_workflow_labels(ctx.project, status.active_workflows)
            _log(f"{rid}: engine started for {ctx.project.root} (workflows: {', '.join(active_wf) or 'none'}, repo: {status.repo or 'unknown'})")
            if not status.active_workflows:
                _log(f"{rid}: no active workflow is set: activate one in the UI (Workflows) before issues can run")
            if once and status.state == "paused":
                # a paused engine never drains its queue: waiting for it would only hit the timeout
                _log(f"{rid}: paused; skipped (resume it in the UI or with the runtime controls)")
                paused += 1
                continue
            active.append((rid, rt))
        if not active and paused:
            _log("every selected repo is paused; done")
            return 0
        if not active:
            typer.echo("Nothing to run: no repo is available.", err=True)
            return 1
        pump_task = asyncio.create_task(pump())
        try:
            if once:
                for _, rt in active:
                    await rt.sync_now()  # enqueue what is Ready right now; run_until_idle only drains
                waiter = asyncio.gather(*(rt.run_until_idle(timeout_s) for _, rt in active), return_exceptions=True)
                stopper = asyncio.create_task(stop.wait())
                await asyncio.wait({waiter, stopper}, return_when=asyncio.FIRST_COMPLETED)
                stopper.cancel()
                if stop.is_set():
                    waiter.cancel()
                    _log("interrupted; stopping (unfinished runs resume next time)")
                    return 130
                if any(isinstance(r, TimeoutError) for r in waiter.result()):
                    typer.echo(f"Timed out after {timeout_s:.0f}s with runs still active.", err=True)
                    return 1
            else:
                await stop.wait()
                _log("stopping (unfinished runs resume next time)")
        finally:
            pump_task.cancel()
            await asyncio.gather(pump_task, return_exceptions=True)
            while not queue.empty():
                progress.handle(queue.get_nowait())
    finally:
        hub.bus.unsubscribe(queue)
        await hub.stop()
    _log("idle; done" if once else "stopped")
    return 0


@app.command()
def run(
    repo: RepoOpt = None,
    once: Annotated[bool, typer.Option("--once", help="Process the queue until empty, then exit.")] = False,
    timeout: Annotated[float, typer.Option(help="With --once: give up waiting after this many seconds.")] = DEFAULT_ONCE_TIMEOUT_S,
    home: HomeOpt = None,
) -> None:
    """Run the workflow engine headless (no UI) for all repos, or --repo ID: sync GitHub, run Ready issues, open PRs."""
    code = asyncio.run(_run_headless(_open_home(home), repo, once, timeout))
    if code:
        raise typer.Exit(code)


@app.command("phone-audit")
def phone_audit_cmd(
    url: Annotated[Optional[str], typer.Option(help="Audit a running app (no seed, report only) instead of the fake server.")] = None,
    route: Annotated[Optional[list[str]], typer.Option("--route", help="Only this route pattern, e.g. '/r/:repo' (repeatable).")] = None,
    web_dir: Annotated[Optional[Path], typer.Option("--web-dir", help="The web/ folder of a mifal checkout.")] = None,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not open the contact sheet.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the failures as JSON.")] = False,
    out: Annotated[Optional[Path], typer.Option("--out", help="Write the screenshots and report to this folder (own port and home).")] = None,
    sizes: Annotated[Optional[str], typer.Option("--sizes", help="Only these widths, e.g. 360,390.")] = None,
    themes: Annotated[Optional[str], typer.Option("--themes", help="Only these themes, e.g. light,dark.")] = None,
) -> None:
    """Audit every page at 360, 390 and 768 px, light and dark (docs/phone-audit.md); open the contact sheet."""
    import json as _json

    from . import phone_audit

    web = phone_audit.find_web_dir(web_dir)
    if web is None:
        typer.echo("Could not find mifal's web/ folder (needs e2e/phone-audit.spec.ts): pass --web-dir.", err=True)
        raise typer.Exit(2)
    extra: dict = {}  # only what was asked for: the plain audit keeps its own defaults
    if out:
        extra["out"] = out.expanduser().resolve()
    if sizes:
        extra["sizes"] = [x.strip() for x in sizes.split(",") if x.strip()]
    if themes:
        extra["themes"] = [x.strip() for x in themes.split(",") if x.strip()]
    result = phone_audit.run_audit(web, url=url, routes=route, **extra)
    if as_json:
        typer.echo(_json.dumps({"report": str(result.report), "failures": result.failures}))
    else:
        for line in result.failures:
            typer.echo(line)
        typer.echo(f"report: {result.report}")
    if result.report.is_file() and not no_open:
        phone_audit.open_sheet(result.report)
    # a live run only reports (no known list): it fails only when the audit itself broke
    if result.code and (not url or not result.report.is_file()):
        raise typer.Exit(1)


# -- mifal repo ------------------------------------------------------------------------------------


def _print_notes(notes: list[str]) -> None:
    for note in notes:
        typer.echo(f"  - {note}")


async def _repo_add(home: Home, req: AddRepoRequest) -> int:
    # Without explore no runtime is needed. With explore the hub needs one to start the run. The hub is not
    # `start()`ed, so other repos stay closed (`add` opens only the new one); the explore run resumes in the
    # next `mifal serve` / `mifal run`.
    hub = Hub(home, mode="headless", start_runtime=req.explore)
    hub.bus.bind_loop(asyncio.get_running_loop())
    try:
        try:
            result = await hub.add(req)
        except (RepoConflictError, RepoInvalid) as e:
            typer.echo(f"Cannot add {req.path}: {e}", err=True)
            return 1
        repo = result.repo
        typer.echo(f"Added repo {repo.id} ({repo.name}) at {repo.path}" + (f" [{repo.github}]" if repo.github else " [no GitHub remote]"))
        _print_notes(result.notes)
        if result.explore_run is not None:
            run_ = result.explore_run
            typer.echo(f"Explore run {run_.ticket}/{run_.seq} is queued; it continues in the next `mifal serve` or `mifal run --repo {repo.id}`.")
        return 0
    finally:
        await hub.stop()


@repo_app.command("add")
def repo_add(
    path: Annotated[Path, typer.Argument(help="Path of the git repo (its top level).")],
    id: Annotated[Optional[str], typer.Option("--id", help="Repo id (default: slug of the folder name).")] = None,
    name: Annotated[Optional[str], typer.Option("--name", help="Display name.")] = None,
    explore: Annotated[bool, typer.Option("--explore/--no-explore", help="Queue the explorer agent run (a real agent run).")] = True,
    home: HomeOpt = None,
) -> None:
    """Register a repo (seeds <repo>/.mifal/ and starts exploring it unless --no-explore)."""
    try:
        req = AddRepoRequest(path=str(path), id=id, name=name, explore=explore)
    except ValueError as e:
        typer.echo(f"Invalid argument: {e}", err=True)
        raise typer.Exit(2) from e
    code = asyncio.run(_repo_add(_open_home(home), req))
    if code:
        raise typer.Exit(code)


@repo_app.command("list")
def repo_list(home: HomeOpt = None) -> None:
    """List registered repos."""

    async def go() -> list[Any]:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        return list(hub.summaries().repos)

    repos = asyncio.run(go())
    if not repos:
        typer.echo("No repos registered: add one with `mifal repo add PATH`.")
        return
    rows = [(r.id, r.name, r.state, r.github or "-", r.path) for r in repos]
    header = ("ID", "NAME", "STATE", "GITHUB", "PATH")
    widths = [max(len(str(x[i])) for x in [header, *rows]) for i in range(5)]
    for row in [header, *rows]:
        typer.echo("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)).rstrip())


@repo_app.command("remove")
def repo_remove(repo_id: Annotated[str, typer.Argument(metavar="ID")], home: HomeOpt = None) -> None:
    """Unregister a repo (its files, including .mifal/, are left untouched)."""

    async def go() -> int:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        try:
            await hub.remove(repo_id)
        except RepoNotFound:
            typer.echo(f"No repo {repo_id!r} (see `mifal repo list`).", err=True)
            return 1
        except RepoConflictError as e:
            typer.echo(f"Cannot remove {repo_id}: {e}", err=True)
            return 1
        finally:
            hub.release_threads()
        typer.echo(f"Removed repo {repo_id} (files untouched).")
        return 0

    code = asyncio.run(go())
    if code:
        raise typer.Exit(code)


@repo_app.command("rename")
def repo_rename(
    repo_id: Annotated[str, typer.Argument(metavar="ID")],
    new_id: Annotated[str, typer.Argument(metavar="NEW")],
    home: HomeOpt = None,
) -> None:
    """Change a repo's id."""

    async def go() -> int:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        try:
            await hub.update(repo_id, UpdateRepoRequest(id=new_id))
        except RepoNotFound:
            typer.echo(f"No repo {repo_id!r} (see `mifal repo list`).", err=True)
            return 1
        except (RepoConflictError, RepoInvalid) as e:
            typer.echo(f"Cannot rename {repo_id}: {e}", err=True)
            return 1
        finally:
            hub.release_threads()
        typer.echo(f"Renamed repo {repo_id} -> {new_id}.")
        return 0

    try:
        code = asyncio.run(go())
    except ValueError as e:  # invalid slug
        typer.echo(f"Invalid id: {e}", err=True)
        raise typer.Exit(2) from e
    if code:
        raise typer.Exit(code)


# -- mifal doctor ---------------------------------------------------------------------------------

_STATUS_MARK = {"ok": "ok   ", "warn": "WARN ", "error": "ERROR"}


def _print_report(checks: list[Any]) -> None:
    width = max(len(c.label) for c in checks)
    for c in checks:
        typer.echo(f"{_STATUS_MARK[c.status]}  {c.label.ljust(width)}  {c.detail}")
        if c.fix and c.status != "ok":
            typer.echo(f"       {' ' * width}  fix: {c.fix}")


@app.command()
def doctor(
    repo: Annotated[Optional[str], typer.Option("--repo", "-r", help="Also check this repo.")] = None,
    home: HomeOpt = None,
) -> None:
    """Check that this machine (and with --repo, that repo) is ready to run workflows."""
    from . import doctor as doctor_mod

    h = _open_home(home)
    machine = doctor_mod.run_machine()
    checks = list(machine.checks)
    ok = machine.ok
    if repo:

        async def repo_checks() -> Any:
            from .hub import RepoUnavailable

            hub = Hub(h, mode="headless", start_runtime=False)
            await hub.start()
            try:
                ctx = hub.get(repo)
                return doctor_mod.run(ctx.project, None, ctx.engine)
            except RepoNotFound:
                typer.echo(f"No repo {repo!r} (see `mifal repo list`).", err=True)
                raise typer.Exit(2) from None
            except RepoUnavailable as e:
                typer.echo(str(e), err=True)
                raise typer.Exit(2) from None
            finally:
                await hub.stop()

        report = asyncio.run(repo_checks())
        seen = {c.id for c in checks}
        checks += [c for c in report.checks if c.id not in seen]
        ok = ok and report.ok
    _print_report(checks)
    if not ok:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()


@brain_app.command("search")
def brain_search(
    query: Annotated[str, typer.Argument(help="Words to search for.")],
    repo: Annotated[Optional[str], typer.Option("--repo", help="owner/name: only that repo's notes and topics/.")] = None,
    limit: Annotated[int, typer.Option(help="Maximum hits.")] = 8,
    vault_dir: Annotated[Optional[str], typer.Option("--vault", help="The brain folder (default: the configured one).")] = None,
    home: HomeOpt = None,
) -> None:
    """Full-text search of the merged notes; with --repo only its folder, topics/ and index.md are searched."""
    from . import brain, brain_index

    if vault_dir:
        vault = brain.Vault(Path(vault_dir))
    else:
        setting = ""
        try:
            setting = load_global_settings(_open_home(home)).brain_dir
        except Exception:  # noqa: BLE001 - no home yet: the env var or default decides
            pass
        vault = brain.Vault(brain.brain_dir(setting))
    if not (vault.path / ".git").exists():
        typer.echo(f"No brain at {vault.path} yet.", err=True)
        raise typer.Exit(1)
    for hit in brain_index.search(vault, query, repo, limit):
        typer.echo(f"{hit.path}: {hit.title}\n    {hit.snippet}")


@brain_app.command("scope-notes")
def brain_scope_notes(
    repo: Annotated[str, typer.Option("--repo", help="owner/name of the repo whose notes get `paths`.")],
    repo_dir: Annotated[Optional[Path], typer.Option("--repo-dir", help="The repo checkout (default: the current folder).")] = None,
    vault_dir: Annotated[Optional[str], typer.Option("--vault", help="The brain folder (default: the configured one).")] = None,
    home: HomeOpt = None,
) -> None:
    """Give `paths` to the notes that cite code, on the pending branch (approve them like any librarian change)."""
    from . import brain, brain_migration
    from .config import load_project

    if vault_dir:
        vault = brain.Vault(Path(vault_dir))
    else:
        setting = ""
        try:
            setting = load_global_settings(_open_home(home)).brain_dir
        except Exception:  # noqa: BLE001 - no home yet: the env var or default decides
            pass
        vault = brain.Vault(brain.brain_dir(setting))
    if not (vault.path / ".git").exists():
        typer.echo(f"No brain at {vault.path} yet.", err=True)
        raise typer.Exit(1)
    project = load_project(repo_dir or Path.cwd(), home=_open_home(home).root)
    changed = brain_migration.scope_notes(project, vault, repo)
    for rel in changed:
        typer.echo(rel)
    typer.echo(f"Scoped {len(changed)} note(s); approve them on the Knowledge page." if changed else "Nothing to scope.")


@brain_app.command("rebuild-usage")
def brain_rebuild_usage(
    repo_dir: Annotated[Optional[Path], typer.Option("--repo-dir", help="The repo checkout (default: the current folder).")] = None,
    home: HomeOpt = None,
) -> None:
    """Recompute the note usage counters (shown, opened, cited) from the step folders' brain.json and traces."""
    from . import brain
    from .config import load_project
    from .db import create_tables, make_engine
    from .runtime import brain_usage
    from .runtime.paths import RuntimePaths
    from .settings import load_settings

    project = load_project(repo_dir or Path.cwd(), home=_open_home(home).root)
    engine = make_engine(project.mifal_dir / "mifal.db")
    create_tables(engine)
    vault = brain.Vault(brain.brain_dir(load_settings(project).brain_dir))
    steps = brain_usage.rebuild(engine, RuntimePaths(project).root, vault.path)
    typer.echo(f"Counted {steps} step(s).")


@brain_app.command("path")
def brain_path(home: HomeOpt = None) -> None:
    """Print the brain folder ($MIFAL_BRAIN_DIR, else the brain_dir setting, else <mifal home>/brain)."""
    from . import brain

    setting = ""
    try:
        setting = load_global_settings(_open_home(home)).brain_dir
    except Exception:  # noqa: BLE001
        pass
    typer.echo(str(brain.brain_dir(setting)))


# -- mifal issue ---------------------------------------------------------------------------------

AGENT_ENV = "MIFAL_AGENT"
EXIT_NOT_WAITING = 2
EXIT_AGENT_REFUSED = 3

IssueArg = Annotated[int, typer.Argument(metavar="N", help="Issue number.")]
def _complete_repo(incomplete: str) -> list[str]:
    """Shell completion of `--repo`: the registered repo ids. Never raises or prints."""
    try:
        return [r.id for r in Hub(open_home(None), mode="headless", start_runtime=False).summaries().repos if r.id.startswith(incomplete)]
    except Exception:  # a completer must stay silent whatever is wrong with the home
        return []


IssueRepoOpt = Annotated[
    Optional[str],
    typer.Option("--repo", "-r", help="Repo id (default: the registered repo containing the current directory).", autocompletion=_complete_repo),
]
UrlOpt = Annotated[Optional[str], typer.Option("--url", help="Server URL (default: http://127.0.0.1:<port from the global settings>).")]


@app.command()
def smoke(
    repo: Annotated[str, typer.Option("--repo", "-r", help="Registered repo id (its prod.yaml and smoke/ folder are used).")],
    ticket: Annotated[Optional[str], typer.Option("--ticket", help="Ticket number: adds smoke/tickets/<n>.spec.ts.")] = None,
    toggle: Annotated[Optional[str], typer.Option("--toggle", help="Toggle under test: base pass Off, feature pass Testers.")] = None,
    out: Annotated[Optional[Path], typer.Option("--out", help="Output folder (default: <repo>/.mifal/runtime/smoke/<time>).")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
    home: HomeOpt = None,
) -> None:
    """Smoke-check the deployed service of a repo: API checks and headless flows against its prod URL."""
    from .smoke import run_smoke

    h = _open_home(home)
    repos = {r.id: r.path for r in Hub(h, mode="headless", start_runtime=False).summaries().repos}
    if repo not in repos:
        typer.echo(f"Unknown repo {repo!r}: see `mifal repo list`.", err=True)
        raise typer.Exit(1)
    root = Path(repos[repo])
    out_dir = out or root / ".mifal" / "runtime" / "smoke" / datetime.now().strftime("%Y%m%d-%H%M%S")
    report = run_smoke(root, out_dir, repo=repo, ticket=ticket, toggle=toggle)
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
    else:
        for w in report.warnings:
            typer.echo(f"warning: {w}")
        for p in report.passes:
            state = f" ({p.toggle}={p.toggle_state})" if p.toggle else ""
            typer.echo(f"pass {p.name}{state}: {p.summary.passed}/{p.summary.total} passed")
            for r in p.results:
                typer.echo(f"  {'ok  ' if r.status == 'pass' else r.status.upper():7}{r.kind:7}{r.name} ({r.duration_ms} ms)")
                if r.error:
                    typer.echo(f"         {r.error.splitlines()[0][:200]}")
        for e in report.errors:
            typer.echo(f"error: {e}", err=True)
        typer.echo(f"report: {out_dir / 'smoke.json'}")
    if not report.ok:
        raise typer.Exit(1)


def _refuse_for_agents(action: str) -> None:
    if os.environ.get(AGENT_ENV) == "1":
        typer.echo(f"`mifal issue {action}` is refused inside a mifal agent ({AGENT_ENV}=1): only a person drives a run.", err=True)
        raise typer.Exit(EXIT_AGENT_REFUSED)


def _issue_client(repo: str | None, url: str | None, home: Path | None):
    from . import issue_client as ic

    h = _open_home(home)
    try:
        repos = [(r.id, r.path) for r in Hub(h, mode="headless", start_runtime=False).summaries().repos]
        repo_id = ic.resolve_repo(repos, Path.cwd(), repo)
    except ic.RepoSelectionError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from e
    return ic.Client(ic.server_url(load_global_settings(h).port, url), repo_id)


def _server_client(url: str | None, home: Path | None):
    """A client for the server-wide `/api/...` endpoints (no repo needed)."""
    from . import issue_client as ic

    return ic.Client(ic.server_url(load_global_settings(_open_home(home)).port, url), "")


def _issue_call(fn):
    """Run `fn()`; turn a server that is down or an API error into a clear message and exit code 1."""
    from . import issue_client as ic

    try:
        return fn()
    except ic.ServerUnreachable as e:
        typer.echo(f"Cannot reach the mifal server ({e}): start it with `mifal serve`.", err=True)
        raise typer.Exit(1) from e
    except ic.ApiError as e:
        if e.reason == "not_waiting":
            typer.echo(f"The run is not waiting for a review: {e.detail}", err=True)
            raise typer.Exit(EXIT_NOT_WAITING) from e
        typer.echo(f"Server error {e.status}: {e.detail}", err=True)
        raise typer.Exit(1) from e


def _status_line(summary: dict[str, Any]) -> str:
    return f"run #{summary['ticket']}/{summary['seq']}: {summary['status']}"


@issue_app.command("status")
def issue_status(
    number: IssueArg,
    as_json: Annotated[bool, typer.Option("--json", help="Print the raw run detail.")] = False,
    step: Annotated[Optional[str], typer.Option("--step", help="Print this step's output instead (e.g. the step a review reads).")] = None,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Print the latest run of an issue: status, steps and, when waiting, the review's questions."""
    import json

    from . import issue_client as ic

    client = _issue_client(repo, url, home)
    detail = _issue_call(lambda: client.latest_run(number))
    if detail is None:
        typer.echo(f"Issue #{number} has no run yet.", err=True)
        raise typer.Exit(1)
    if step:
        rec = detail["record"]
        sd = _issue_call(lambda: client.get(f"/runs/{rec['ticket']}/{rec['seq']}/steps/{step}"))
        typer.echo(json.dumps(sd, indent=2) if as_json else (sd.get("output") or "(no output)"))
        return
    if as_json:
        typer.echo(json.dumps(detail, indent=2))
        return
    for line in ic.format_status(detail):
        typer.echo(line)


@issue_app.command("watch")
def issue_watch(
    number: IssueArg,
    trace: Annotated[bool, typer.Option("--trace", help="Also print tool-call summaries (at most one line every 2 s).")] = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Print one line per change of the issue's run until it ends (exit 0 succeeded, 1 failed/cancelled). For Claude Code's Monitor tool."""
    import sys

    from . import issue_client as ic

    client = _issue_client(repo, url, home)
    try:
        code = ic.watch(client, number, sys.stdout, trace=trace)
    except KeyboardInterrupt:
        code = 130
    raise typer.Exit(code)


@issue_app.command("answer")
def issue_answer(
    number: IssueArg,
    answer: Annotated[Optional[list[str]], typer.Option("--answer", "-a", help='One per question, in order (repeatable; "" skips one).')] = None,
    note: Annotated[str, typer.Option("--note", help="A note for the run.")] = "",
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Answer the User review a run waits at."""
    _refuse_for_agents("answer")
    client = _issue_client(repo, url, home)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/review/answer", {"answers": list(answer or []), "note": note}))
    typer.echo(f"Answered. {_status_line(summary)}")


@issue_app.command("close")
def issue_close(
    number: IssueArg,
    note: Annotated[str, typer.Option("--note", help="Why nothing is left to do.")] = "",
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Close the review a run waits at ("nothing to do") and the issue."""
    _refuse_for_agents("close")
    client = _issue_client(repo, url, home)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/review/close", {"note": note}))
    typer.echo(f"Closed. {_status_line(summary)}")


@issue_app.command("cancel")
def issue_cancel(number: IssueArg, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Cancel the issue's active run."""
    _refuse_for_agents("cancel")
    client = _issue_client(repo, url, home)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/cancel"))
    typer.echo(f"Cancelled. {_status_line(summary)}")


@issue_app.command("retry")
def issue_retry(
    number: IssueArg,
    mode: Annotated[str, typer.Option("--mode", help="resume (from the failed step) or scratch (a fresh run).")] = "resume",
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Retry the issue's last run."""
    _refuse_for_agents("retry")
    if mode not in ("resume", "scratch"):
        typer.echo("--mode must be `resume` or `scratch`.", err=True)
        raise typer.Exit(2)
    client = _issue_client(repo, url, home)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/retry", {"mode": mode}))
    typer.echo(f"Retry started. {_status_line(summary)}")


@issue_app.command("accept-design")
def issue_accept_design(
    number: IssueArg,
    reason: Annotated[str, typer.Option("--reason", help="Why the design is accepted as it is (required).")],
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Accept a design umbrella as it is, without its design acceptance passing: it is closed with the reason."""
    _refuse_for_agents("accept-design")
    if not reason.strip():
        typer.echo("--reason must say why.", err=True)
        raise typer.Exit(2)
    client = _issue_client(repo, url, home)
    _issue_call(lambda: client.post(f"/issues/{number}/design-acceptance/accept", {"reason": reason}))
    typer.echo(f"Accepted #{number} as it is.")


# -- mifal board / triage / merged / completion / tui ----------------------------------------------


JsonOpt = Annotated[bool, typer.Option("--json", help="Print the raw JSON instead of formatted text.")]


def _color() -> bool:
    from .cli_style import use_color

    return use_color(typer.get_text_stream("stdout"))


def _print_lines(lines: list[str]) -> None:
    # `typer.echo` strips ANSI itself on a non-TTY; `_color()` already decided, so print as is
    typer.echo("\n".join(lines), color=_color())


def _print_json(data: Any) -> None:
    import json

    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))


@board_app.command("list", epilog="Example: mifal board list --repo owner-name")
def board_list(as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """List the workflows of the repo, each with its active version and card counts."""
    client = _issue_client(repo, url, home)
    workflows = _issue_call(lambda: client.get("/workflows"))
    if as_json:
        _print_json(workflows)
        return
    from .cli_style import format_workflows

    _print_lines(format_workflows(workflows, color=_color()))


@board_app.command("show", epilog="Example: mifal board show default --column ready")
def board_show(
    workflow: Annotated[Optional[str], typer.Argument(help="Workflow id (default: the only workflow with an active version).")] = None,
    column: Annotated[Optional[str], typer.Option("--column", "-c", help="Show only this column (id or title, e.g. ready).")] = None,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Show a workflow's board: its columns with the cards in each."""
    from .cli_style import format_board

    client = _issue_client(repo, url, home)
    if workflow is None:
        workflows = _issue_call(lambda: client.get("/workflows"))
        active = [w["meta"]["id"] for w in workflows if w["meta"].get("active_version")]
        if len(active) != 1:
            names = ", ".join(w["meta"]["id"] for w in workflows) or "none"
            typer.echo(f"Pass a workflow id (workflows: {names}).", err=True)
            raise typer.Exit(2)
        workflow = active[0]
    board = _issue_call(lambda: client.get(f"/workflows/{workflow}/board"))
    if as_json:
        _print_json(board)
        return
    _print_lines(format_board(board, color=_color(), column=column))


@triage_app.command("list", epilog="Example: mifal triage list --all-repos")
def triage_list(
    recent: Annotated[bool, typer.Option("--recent", help="List the recently triaged tickets (with undo) instead of the untriaged ones.")] = False,
    all_repos: Annotated[bool, typer.Option("--all-repos", help="Every open repo, not just one.")] = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """List the tickets waiting for triage, with the stored board suggestion."""
    from .cli_style import format_triage

    if all_repos:
        client = _server_client(url, home)
        listing = _issue_call(lambda: client.get_global("/api/triage" + (f"?repo={repo}" if repo else "")))
    else:
        client = _issue_client(repo, url, home)
        listing = _issue_call(lambda: client.get("/triage"))
    if as_json:
        _print_json(listing)
        return
    _print_lines(format_triage(listing, color=_color(), recent=recent, show_repo=all_repos))


@triage_app.command("set", epilog="Example: mifal triage set 12 --board default --priority high --label bug")
def triage_set(
    number: IssueArg,
    board: Annotated[str, typer.Option("--board", "-b", help="Workflow (board) id the ticket goes to.")],
    priority: Annotated[str, typer.Option("--priority", "-p", help="low, normal or high.")] = "normal",
    label: Annotated[Optional[list[str]], typer.Option("--label", "-l", help="A label to add (repeatable).")] = None,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Triage a ticket: send it to a board with a priority and labels."""
    _refuse_for_agents("triage set")
    if priority not in ("low", "normal", "high"):
        typer.echo("--priority must be low, normal or high.", err=True)
        raise typer.Exit(2)
    client = _issue_client(repo, url, home)
    _issue_call(lambda: client.post(f"/triage/{number}", {"board": board, "priority": priority, "labels": label or []}))
    typer.echo(f"Triaged #{number} -> {board} ({priority}).")


@triage_app.command("apply", epilog="Example: mifal triage apply 12 13 14")
def triage_apply(
    numbers: Annotated[list[int], typer.Argument(metavar="N...", help="Issue numbers whose stored suggestion to apply.")],
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Apply the stored suggestion (board, normal priority, no labels) of one or more tickets."""
    from .cli_style import clean

    _refuse_for_agents("triage apply")
    client = _issue_client(repo, url, home)
    result = _issue_call(lambda: client.post("/triage/apply", {"numbers": numbers}))
    typer.echo(f"Applied: {', '.join('#' + str(n) for n in result['applied']) or 'none'}.")
    for skipped in result["skipped"]:
        typer.echo(f"Skipped #{skipped['number']}: {clean(skipped['reason'])}", err=True)
    if result["skipped"]:
        raise typer.Exit(1)


@triage_app.command("undo", epilog="Example: mifal triage undo 12")
def triage_undo(number: IssueArg, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Undo the triage of a ticket (while the undo window is open)."""
    _refuse_for_agents("triage undo")
    client = _issue_client(repo, url, home)
    _issue_call(lambda: client.post(f"/triage/{number}/undo"))
    typer.echo(f"Undid the triage of #{number}.")


@app.command("merged", epilog="Example: mifal merged --last 5 --repo owner-name")
def merged(
    last: Annotated[int, typer.Option("--last", "-n", min=1, max=200, help="How many tickets.")] = 10,
    repo: Annotated[Optional[list[str]], typer.Option("--repo", "-r", help="Repo id (repeatable; default: all repos).", autocompletion=_complete_repo)] = None,
    as_json: JsonOpt = False,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """List the latest merged tickets, newest first: PR, when it merged and how long it took."""
    from .cli_style import format_merged

    client = _server_client(url, home)
    query = f"?last={last}" + "".join(f"&repo={r}" for r in repo or [])
    report = _issue_call(lambda: client.get_global("/api/time-report" + query))
    if as_json:
        _print_json(report["tickets"])
        return
    _print_lines(format_merged(report, color=_color()))


@app.command("completion", epilog="Example: mifal completion fish > ~/.config/fish/completions/mifal.fish")
def completion(shell: Annotated[str, typer.Argument(help="zsh or fish.")]) -> None:
    """Print the tab-completion script for a shell (zsh or fish); docs/cli.md has the install steps."""
    from typer._completion_shared import get_completion_script

    if shell not in ("zsh", "fish"):
        typer.echo("Shell must be zsh or fish.", err=True)
        raise typer.Exit(2)
    typer.echo(get_completion_script(prog_name="mifal", complete_var="_MIFAL_COMPLETE", shell=shell))


@app.command("tui")
def tui(
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Open the full-screen app: board, triage and merged tickets (needs `mifal serve` running)."""
    import sys

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        typer.echo("`mifal tui` needs a terminal (stdin and stdout must be a TTY).", err=True)
        raise typer.Exit(1)
    from .tui import MifalApp, TuiData

    client = _issue_client(repo, url, home)
    MifalApp(TuiData(client)).run()


# -- mifal tailscale ---------------------------------------------------------------------------------

tailscale_app = typer.Typer(help="Reach mifal from your devices over the tailnet (tailscale serve).", no_args_is_help=True)
app.add_typer(tailscale_app, name="tailscale")


@tailscale_app.command("status")
def tailscale_status(home: HomeOpt = None) -> None:
    """The tailnet URL, mifal's serve entry and who is allowed in."""
    settings = load_global_settings(open_home(home))
    ts = ts_mod.Tailscale()
    typer.echo(f"setting tailscale_serve: {'on' if settings.tailscale_serve else 'off'}")
    if settings.tailscale_allowed_logins:
        typer.echo(f"extra allowed logins: {', '.join(settings.tailscale_allowed_logins)}")
    try:
        typer.echo(f"mifal serve entry (port {ts_mod.HTTPS_PORT}): {'present' if ts.is_serving() else 'absent'}")
        node = ts.status()
        typer.echo(f"url: {ts_mod.url_for(node)}")
        typer.echo(f"allowed logins: {', '.join(ts_mod.allowed_logins(node, settings.tailscale_allowed_logins))}")
        typer.echo("serve config:")
        typer.echo(ts.serve_status() or "  (none)")
    except ts_mod.TailscaleError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)


@tailscale_app.command("off")
def tailscale_off(home: HomeOpt = None) -> None:
    """Remove mifal's serve entry and turn the setting off (other serve entries stay)."""
    h = open_home(home)
    settings = load_global_settings(h)
    if settings.tailscale_serve:
        save_global_settings(h, settings.model_copy(update={"tailscale_serve": False}))
    ts = ts_mod.Tailscale()
    try:
        if ts.is_serving():
            ts.off()
        else:
            typer.echo(f"no serve entry on port {ts_mod.HTTPS_PORT}: nothing to remove")
    except ts_mod.TailscaleError as exc:
        typer.echo(f"setting turned off, but: {exc}", err=True)
        raise typer.Exit(1)
    typer.echo(
        "mifal is no longer served on the tailnet. A running server keeps the ts.net name in its host check until it "
        "restarts: `mifal service restart` (or restart `mifal ui`)."
    )


@tailscale_app.command("allow")
def tailscale_allow(login: Annotated[str, typer.Argument(help="Tailscale login, e.g. you@example.com.")], home: HomeOpt = None) -> None:
    """Let another Tailscale login in (besides the node owner). Applies after a restart."""
    h = open_home(home)
    settings = load_global_settings(h)
    login = login.strip().lower()
    if not login:
        typer.echo("give a login such as you@example.com", err=True)
        raise typer.Exit(1)
    if login not in settings.tailscale_allowed_logins:
        save_global_settings(h, settings.model_copy(update={"tailscale_allowed_logins": [*settings.tailscale_allowed_logins, login]}))
    typer.echo(f"{login} is allowed (restart the server to apply: `mifal service restart`)")


@tailscale_app.command("disallow")
def tailscale_disallow(login: Annotated[str, typer.Argument(help="Tailscale login to remove.")], home: HomeOpt = None) -> None:
    """Remove a login added with `mifal tailscale allow`. Applies after a restart."""
    h = open_home(home)
    settings = load_global_settings(h)
    login = login.strip().lower()
    save_global_settings(h, settings.model_copy(update={"tailscale_allowed_logins": [x for x in settings.tailscale_allowed_logins if x.lower() != login]}))
    typer.echo(f"{login} is no longer allowed (restart the server to apply: `mifal service restart`)")
