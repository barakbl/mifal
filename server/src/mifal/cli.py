"""`mifal` command line interface (docs/multirepo.md §9)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn, Optional

import typer

from .runtime.states import is_stopped
from . import __version__, owner_key as owner_key_mod, cli_json, merge_defaults, cli_safe, self_update, service, tailscale as ts_mod
from . import cli_lab_pdf
from . import shutdown as shutdown_mod
from .app import BIND_HOST_ENV
from .config import DEFAULT_PORT
from .cli_help import (
    EXIT_FAILED,
    EXIT_INTERRUPTED,
    EXIT_NOT_FOUND,
    EXIT_REFUSED,
    EXIT_UNREACHABLE,
    EXIT_USAGE,
    AgentCommand,
    AgentGroup,
    AgentTyper,
    display_path,
    doc,
)
from .cli_safe import DryRunOpt, YesOpt, confirm, dry_run_report, fail, parse_error_line
from .home import HOME_ENV, Home, load_global_settings, open_home, save_global_settings
from .hub import Hub, RepoConflictError, RepoInvalid, RepoNotFound
from .schemas import AddJobRequest, AddRepoRequest, GlobalSettings, UpdateRepoRequest

app = AgentTyper(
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
repo_app = AgentTyper(help="Register and manage repos.", no_args_is_help=True)
app.add_typer(repo_app, name="repo")

brain_app = AgentTyper(help="Search the brain (the local knowledge vault).", no_args_is_help=True)
app.add_typer(brain_app, name="brain")

issue_app = AgentTyper(help="Watch and drive the run behind a board card (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(issue_app, name="issue")

idea_app = AgentTyper(help="Capture and list ideas of a repo (talks to a running `mifal serve`; nothing goes to GitHub).", no_args_is_help=True)
app.add_typer(idea_app, name="idea")

report_app = AgentTyper(help="Reports on how the factory spends its time.", no_args_is_help=True)
app.add_typer(report_app, name="report")

board_app = AgentTyper(help="View the kanban boards of a repo's workflows (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(board_app, name="board")

triage_app = AgentTyper(help="Triage new GitHub issues: pick a board and a priority (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(triage_app, name="triage")
challenger_app = AgentTyper(help="The Challenger's challenges: list, show, accept, dismiss (talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(challenger_app, name="challenger")
from .cli_agent import agent_app  # noqa: E402  #1490: `mifal agent stop`

app.add_typer(agent_app, name="agent")
lab_app = AgentTyper(help="The Lab: locked experiments on old tickets. Plain word and scientific word side by side, e.g. Explore / Trial (exploratory / confirmatory research), the locked plan (pre-registration), looks (interim analyses) (docs/lab.md; talks to a running `mifal serve`).", no_args_is_help=True)
app.add_typer(lab_app, name="lab")

HomeOpt = Annotated[
    Optional[Path],
    typer.Option("--home", help="mifal home with the repo registry (default: $MIFAL_HOME or ~/.mifal)."),
]
RepoOpt = Annotated[Optional[list[str]], typer.Option("--repo", "-r", help="Repo id (repeatable; default: all).")]


@report_app.command("time")
@doc(changes="nothing (read-only)", needs="a registered repo", output="text table; --json: {schema, last, repos[], phases[], tickets[], total_ms, throughput, summary} (the time report)", example="mifal report time --last 10", exit="0 ok, 2 bad usage, 4 unknown repo")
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
        fail(f"unknown repo: {', '.join(unknown)}", "mifal repo list", EXIT_NOT_FOUND)
    report = time_report.build(hub, repo or [], last)
    if cli_json.active():
        cli_json.emit(report.model_dump(mode="json"))
        return
    typer.echo(time_report.render_table(report))


@app.callback()
def _root() -> None:
    pass


@app.command()
@doc(changes="nothing (read-only)", needs="", output="the version number, one line; --json: {schema, version}", example="mifal version", exit="0 ok")
def version() -> None:
    """Print the version."""
    if cli_json.active():
        cli_json.emit({"version": __version__})
        return
    typer.echo(__version__)


def _open_home(home: Path | None) -> Home:
    opened = open_home(home)
    service.migrate_port_from_plist(opened)
    return opened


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
    os.environ[ts_mod.IPS_ENV] = ",".join(node.ips)
    return ts_mod.url_for(node)


def _tailscale_preflight_or_exit(settings, bind_host: str) -> str:
    try:
        return _tailscale_preflight(settings, bind_host)
    except ts_mod.TailscaleError as exc:
        fail(str(exc), "mifal doctor", 2 if bind_host in ("0.0.0.0", "::") else 1)


_HOST_HELP = "Bind host (default: global settings, 127.0.0.1)."
_PORT_HELP = f"Bind port (default: global settings, {DEFAULT_PORT})."


@app.command()
@doc(changes="local files: <home>/server.json and logs; starts the server and may save the tailscale setting", needs="", output="text: the URL, then the server log until interrupted", example="mifal serve --open", exit="0 stopped, 1 another server owns this home or tailscale failed, 2 bad usage, 130 interrupted")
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
@doc(changes="same as mifal serve", needs="", output="same as mifal serve", example="mifal serve", exit="same as mifal serve")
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


def _open_connected(home: Path, url: str) -> None:
    """`mifal serve --open`: open the browser at a one-time link that connects it as the owner; the plain address when
    that fails (the page then offers to connect when a gate is pressed)."""
    from . import issue_client as ic

    target = url
    try:
        made = ic.Client(url, "", home).post_global("/api/owner/codes")
        target = made["url"]
    except (ic.ApiError, ic.ServerUnreachable, KeyError, TypeError):
        pass
    webbrowser.open(target)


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
            ts_mod.Tailscale().serve(bind_port, "" if owner_key_mod.key_off() else owner_key_mod.load_or_create(h.root)[1])
            typer.echo(f"mifal on your tailnet at {ts_url}")
        except ts_mod.TailscaleError as exc:
            if tailscale:
                fail(str(exc), "mifal tailscale status")
            typer.echo(f"warning: not serving on the tailnet: {exc}", err=True)
            os.environ.pop(ts_mod.NAME_ENV, None)
            os.environ.pop(ts_mod.LOGINS_ENV, None)
            os.environ.pop(ts_mod.IPS_ENV, None)

    service.raise_open_file_limit()  # launchd's 256 broke the base test runs (false flaky tickets); children inherit it
    url = f"http://{'localhost' if bind_host in ('0.0.0.0', '::') else bind_host}:{bind_port}"
    typer.echo(f"mifal serving {h.root} at {url}")
    if open_browser:
        threading.Timer(1.0, _open_connected, args=(h.root, url)).start()
    service.write_server_file(h.root, host=bind_host, port=bind_port, how=service.how_started())
    code = 0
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
            code = EXIT_INTERRUPTED
    finally:
        if not self_update.restart_requested():  # a re-exec keeps the pid and rewrites the file
            service.clear_server_file(h.root)
    self_update.reexec_if_requested()  # a self-update asked for a restart: same interpreter, same argv
    shutdown_mod.leave_if_workers_left(code)  # Python's exit would join threads the shutdown gave up on (#1365)
    if code:
        raise typer.Exit(code)


# -- mifal service: run `mifal serve` in the background (launchd) ------------------------------------

service_app = AgentTyper(help="Keep mifal running in the background (macOS launchd user agent).", no_args_is_help=True)
app.add_typer(service_app, name="service")


def _service(home: Path | None) -> service.Service:
    return service.Service(home=_open_home(home).root, echo=typer.echo)


def _exit(code: int) -> None:
    if code:
        raise typer.Exit(code)


def _run_service(call) -> None:
    try:
        _exit(call())
    except service.ServiceError as exc:
        fail(str(exc), "mifal service status")


@service_app.command("install")
@doc(changes="local files: the launchd agent plist; starts the service; may save the tailscale setting", needs="macOS", output="text lines; --json: {schema, ok, lines[]} (what the text shows)", example="mifal service install", exit="0 ok, 1 failed, 2 bad usage")
def service_install(
    host: Annotated[Optional[str], typer.Option(help="Bind host (default: global settings, 127.0.0.1).")] = None,
    port: Annotated[Optional[int], typer.Option(help=_PORT_HELP)] = None,
    tailscale: Annotated[bool, typer.Option("--tailscale", help="Also reach mifal over your tailnet (tailscale serve; saved as a setting).")] = False,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Write the launchd agent and load it (safe to run again)."""
    svc = _service(home)
    h = _open_home(home)
    settings = load_global_settings(h)
    if dry_run:
        where = f"http://{host or settings.host}:{port or settings.port}"
        would = (
            [f"keep the launchd agent {svc.plist} (already installed; restart only if its settings changed)"]
            if svc.plist.exists()
            else [f"write the launchd agent {svc.plist}"]
        )
        would.append(f"load it and keep the server running at {where}")
        if tailscale and not settings.tailscale_serve:
            would.append("save the setting tailscale_serve and serve mifal on the tailnet")
        dry_run_report(would)
        return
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
@doc(changes="local files: removes the launchd agent plist; stops the service", needs="macOS", output="text lines; --json: {schema, ok, lines[]}", example="mifal service uninstall --yes", exit="0 ok, 1 failed, 2 needs --yes (no terminal)")
def service_uninstall(yes: YesOpt = False, dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Stop the agent and remove its plist. The home is not touched."""
    svc = _service(home)
    if dry_run:
        dry_run_report([f"stop the launchd agent and remove {svc.plist}"] if svc.plist.exists() else ["do nothing: the service is not installed"])
        return
    confirm("Stop mifal's background service and remove it?", yes)
    _run_service(svc.uninstall)


@service_app.command("start")
@doc(changes="the running server: loads the launchd agent", needs="macOS, the service installed", output="text lines; --json: {schema, ok, lines[]}", example="mifal service start", exit="0 ok, 1 failed")
def service_start(dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Load the agent (says who owns the home when another server runs)."""
    if dry_run:
        dry_run_report(["load the launchd agent (the server starts)"])
        return
    _run_service(_service(home).start)


@service_app.command("stop")
@doc(changes="the running server: unloads the launchd agent (stops it)", needs="macOS, the service installed", output="text lines; --json: {schema, ok, lines[]}", example="mifal service stop", exit="0 ok, 1 failed")
def service_stop(dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Unload the agent. A plain kill would be restarted by launchd (KeepAlive)."""
    if dry_run:
        dry_run_report(["unload the launchd agent (the server stops)"])
        return
    _run_service(_service(home).stop)


@service_app.command("restart")
@doc(changes="the running server: restarts it", needs="macOS, the service installed", output="text lines; --json: {schema, ok, lines[]}", example="mifal service restart", exit="0 ok, 1 failed")
def service_restart(dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Restart the server."""
    if dry_run:
        dry_run_report(["restart the server through launchd"])
        return
    _run_service(_service(home).restart)


@service_app.command("status")
@doc(changes="nothing (read-only)", needs="macOS", output="text lines: running or not, pid, uptime, URL, version; --json: {schema, ok, lines[]}", example="mifal service status", exit="0 ok, 1 not running or failed")
def service_status(home: HomeOpt = None) -> None:
    """Running or not, pid, uptime, URL, version and whether self-update is available."""
    _run_service(_service(home).status)


@service_app.command("logs")
@doc(changes="nothing (read-only)", needs="macOS, the service installed", output="the log text; --json: {schema, ok, lines[]}; with -f it follows until interrupted (--json -f: JSON Lines {schema, line})", example="mifal service logs -n 100", exit="0 ok, 1 failed, 130 interrupted")
def service_logs(
    lines: Annotated[int, typer.Option("-n", "--lines", help="How many lines to show.")] = 50,
    follow: Annotated[bool, typer.Option("-f", "--follow", help="Keep following the log.")] = False,
    home: HomeOpt = None,
) -> None:
    """Show the tail of <home>/logs/service.log."""
    if follow and cli_json.active():
        _follow_log_as_json(service.log_path(_open_home(home).root), lines)
        return
    _run_service(lambda: _service(home).logs(lines, follow))


def _follow_log_as_json(path: Path, lines: int) -> None:
    """`service logs -f --json`: JSON Lines, one `{schema, line}` per log line, until interrupted."""
    import subprocess

    if not path.exists():
        fail(f"no log yet: {path}", "mifal service install")
    proc = subprocess.Popen(["tail", "-n", str(lines), "-f", str(path)], stdout=subprocess.PIPE, text=True, errors="replace")
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            cli_json.emit_line({"line": line.rstrip("\n")})
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
        proc.wait()


# -- mifal run: the headless engine -------------------------------------------------------------

DEFAULT_ONCE_TIMEOUT_S = 7200.0


def _log(message: str) -> None:
    typer.echo(f"{datetime.now().strftime('%H:%M:%S')} {message}", err=cli_json.active())  # --json: progress is stderr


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
            typer.echo(cli_safe.error_line(f"unknown repo: {', '.join(unknown)}", "mifal repo list"), err=True)
            return 2
    elif not hub.ids():
        typer.echo(cli_safe.error_line("no repos are registered", "mifal repo add PATH"), err=True)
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
            typer.echo(cli_safe.error_line("nothing to run: no repo is available", "mifal doctor"), err=True)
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
                    typer.echo(cli_safe.error_line(f"timed out after {timeout_s:.0f}s with runs still active", "mifal issue status N, or run it again with a longer --timeout"), err=True)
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
@doc(changes="local files and GitHub: runs the workflow engine (worktrees, branches, PRs, run state)", needs="a registered repo, gh logged in, Claude credentials", output="text: one log line per event; --json: {schema, ok, once} when it ends (the log lines go to stderr)", example="mifal run --once --repo owner-name", exit="0 ok, 1 nothing to run or timed out, 130 interrupted")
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
    if cli_json.active():
        cli_json.emit({"ok": True, "once": once})


@app.command("phone-audit")
@doc(changes="local files: screenshots and a report under --out or a temp folder; opens the contact sheet unless --no-open", needs="mifal's web/ folder and Playwright", output="text lines; --json: one JSON object", example="mifal phone-audit --no-open --json", exit="0 ok, 1 the audit broke, 2 bad usage or an iPhone size asked for without WebKit installed")
def phone_audit_cmd(
    url: Annotated[Optional[str], typer.Option(help="Audit a running app (no seed, report only) instead of the fake server.")] = None,
    route: Annotated[Optional[list[str]], typer.Option("--route", help="Only this route pattern, e.g. '/r/:repo' (repeatable).")] = None,
    web_dir: Annotated[Optional[Path], typer.Option("--web-dir", help="The web/ folder of a mifal checkout.")] = None,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not open the contact sheet.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the failures as JSON.")] = False,
    out: Annotated[Optional[Path], typer.Option("--out", help="Write the screenshots and report to this folder (own port and home).")] = None,
    sizes: Annotated[Optional[str], typer.Option("--sizes", help="Only these sizes, by width or name: 360, 390, 768 (Chromium) and iphone-closed, iphone-open, iphone-open-portrait (WebKit; 466, 951, 669), e.g. 360,iphone-open.")] = None,
    themes: Annotated[Optional[str], typer.Option("--themes", help="Only these themes, e.g. light,dark.")] = None,
) -> None:
    """Audit every page at 360, 390, 768 px and the iPhone Duo sizes (closed 466, open 951, turned 669), light and dark (docs/phone-audit.md); open the contact sheet."""
    import json as _json

    from . import phone_audit

    web = phone_audit.find_web_dir(web_dir)
    if web is None:
        fail("could not find mifal's web/ folder (needs e2e/phone-audit.spec.ts)", "pass --web-dir", 2)
    extra: dict = {}  # only what was asked for: the plain audit keeps its own defaults
    if out:
        extra["out"] = out.expanduser().resolve()
    if sizes:
        extra["sizes"] = [x.strip() for x in sizes.split(",") if x.strip()]
    if themes:
        extra["themes"] = [x.strip() for x in themes.split(",") if x.strip()]
    # an iPhone size that was asked for needs WebKit: say so before a long run (a plain run only warns, below)
    if phone_audit.asks_for_iphone(extra.get("sizes")) and not phone_audit.webkit_installed(web):
        fail("WebKit is not installed (the iPhone sizes run in Safari's engine)", phone_audit.WEBKIT_INSTALL, 2)
    result = phone_audit.run_audit(web, url=url, routes=route, **extra)
    if result.warning:
        typer.echo(f"warning: {result.warning}", err=True)
    if as_json:
        typer.echo(_json.dumps({"report": str(result.report), "failures": result.failures, **({"warning": result.warning} if result.warning else {})}))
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


def _repo_row(repo: Any) -> dict[str, Any]:
    return {"id": repo.id, "name": repo.name, "github": repo.github, "path": repo.path}


async def _repo_add(home: Home, req: AddRepoRequest, dry_run: bool = False) -> int:
    # Without explore no runtime is needed. With explore the hub needs one to start the run. The hub is not
    # `start()`ed, so other repos stay closed (`add` opens only the new one); the explore run resumes in the
    # next `mifal serve` / `mifal run`.
    hub = Hub(home, mode="headless", start_runtime=req.explore)
    hub.bus.bind_loop(asyncio.get_running_loop())
    try:
        try:
            if dry_run:
                insp, repo_id = await hub.check_add(req)
                would = [f"register {insp.path} as repo {repo_id}", f"seed {insp.path}/.mifal/ (config, agents, checks, workflows)"]
                if req.explore:
                    would.append("queue the explorer agent run")
                dry_run_report(would)
                return 0
            result = await hub.add(req)
        except RepoConflictError as e:
            if e.reason in ("path", "github") and e.repo_id:  # registered already: a second run changes nothing
                known = hub.summary(e.repo_id)
                if cli_json.active():
                    cli_json.emit({"ok": True, "already": True, "repo": _repo_row(known), "notes": [], "explore_run": None})
                else:
                    typer.echo(f"Repo {known.id} is already registered at {known.path}; nothing to do.")
                return 0
            fail(f"cannot add {req.path}: {e}", "mifal repo list, or pass another --id")
        except RepoInvalid as e:
            fail(f"cannot add {req.path}: {e}", "pass the top-level folder of a git repo")
        repo = result.repo
        if cli_json.active():
            run_ = result.explore_run
            cli_json.emit({
                "ok": True,
                "repo": _repo_row(repo),
                "notes": list(result.notes),
                "explore_run": {"ticket": run_.ticket, "seq": run_.seq} if run_ is not None else None,
                "merge_defaults": merge_defaults.summary_line(load_global_settings(home)),
            })
            return 0
        typer.echo(f"Added repo {repo.id} ({repo.name}) at {repo.path}" + (f" [{repo.github}]" if repo.github else " [no GitHub remote]"))
        _print_notes(result.notes)
        typer.echo(merge_defaults.summary_line(load_global_settings(home)))
        if result.explore_run is not None:
            run_ = result.explore_run
            typer.echo(f"Explore run {run_.ticket}/{run_.seq} is queued; it continues in the next `mifal serve` or `mifal run --repo {repo.id}`.")
        return 0
    finally:
        await hub.stop()


def _split_error(message: str) -> tuple[str, str]:
    """`error: <what>. next: <what to do>` (the job and route messages) -> (what, next)."""
    text = message.removeprefix("error: ")
    what, sep, next_ = text.partition(" next: ")
    return what.rstrip().rstrip("."), next_.strip() if sep else "mifal repo add --help"


def _fail_message(message: str, exit_code: int) -> NoReturn:
    what, next_ = _split_error(message)
    fail(what, next_, exit_code)


async def _repo_add_job(home: Home, req: AddJobRequest, dry_run: bool = False) -> int:
    """Create or clone through the job of the dialog (#1019), in this process: no `mifal serve` needed. Running the
    same command again resumes a job that stopped (the steps are idempotent)."""
    from . import add_repo as add_repo_mod, fs_browse, repo_job
    from .api.add_routes import _validate_job
    from .api.deps import ApiError

    # a clone is explored like any added repo, so its hub needs a runtime to queue the run; a new repo is not
    hub = Hub(home, mode="headless", start_runtime=req.kind == "clone" and not dry_run)
    loop = asyncio.get_running_loop()
    hub.bus.bind_loop(loop)
    try:
        jobs = add_repo_mod.jobs_of(hub, loop)
        try:
            folder = await asyncio.to_thread(_validate_job, hub, req)
        except ApiError as e:
            if e.status == 409 and e.body.get("reason") == "already_added" and e.body.get("repo_id"):
                known = hub.summary(str(e.body["repo_id"]))
                if cli_json.active():
                    cli_json.emit({"ok": True, "already": True, "repo": _repo_row(known)})
                else:
                    typer.echo(f"Repo {known.id} is already registered at {known.path}; nothing to do.")
                return 0
            _fail_message(e.detail, {409: EXIT_REFUSED, 404: EXIT_NOT_FOUND}.get(e.status, EXIT_USAGE if e.status == 422 else 1))
        except repo_job.JobError as e:
            _fail_message(e.message, 1)
        except fs_browse.FsError as e:
            fail(e.message.rstrip("."), "pass a folder inside your home folder", EXIT_USAGE)
        steps = list(repo_job.steps_for(req.kind))
        if dry_run:
            what = "create a GitHub repo from" if req.kind == "create" else "clone into"
            dry_run_report([f"{what} {folder}", *[f"run step {sid}" for sid in steps]])
            return 0
        try:
            job = await asyncio.to_thread(jobs.create_job, req, folder)
        except repo_job.JobError as e:
            _fail_message(e.message, EXIT_REFUSED if e.status == 409 else 1)
        if req.kind == "create":
            add_repo_mod.remember(hub, req.owner, req.visibility, str(folder.parent))
        jobs.spawn(job.id)
        try:
            # Wait until the job thread ends: a slow clone or push must not be reported as failed.
            while jobs._alive(job.id):
                await asyncio.to_thread(jobs.join, job.id, 1)
        except (KeyboardInterrupt, asyncio.CancelledError):
            # hub.stop() (finally) stops the job after its current step; it stays resumable.
            fail("interrupted: the job is paused", "run the same command again to resume", EXIT_INTERRUPTED)
        done = jobs.get(job.id) or job
        steps_out = [{"id": s.id, "status": s.status, "error": s.error} for s in done.steps]
        if done.status != "done":
            bad = next((s for s in done.steps if s.status == "failed" and s.error), None)
            what, next_ = _split_error(bad.error if bad and bad.error else done.error or "error: the job stopped. next: run the same command again")
            if cli_json.active():
                cli_json.fail_as("failed", next_)
            fail(what, next_, 1)
        repo = hub.summary(done.repo_id) if done.repo_id else None
        if cli_json.active():
            cli_json.emit({
                "ok": True, "kind": done.kind, "folder": str(folder), "github": done.github,
                "repo": _repo_row(repo) if repo is not None else None, "steps": steps_out, "status": done.status,
            })
            return 0
        verb = "Created" if done.kind == "create" else "Cloned"
        typer.echo(f"{verb} {done.github or folder} and added it as repo {done.repo_id} at {folder}")
        return 0
    finally:
        await hub.stop()


@repo_app.command("add")
@doc(
    changes="local files: seeds <repo>/.mifal/ and the registry; queues an explorer agent run unless --no-explore. --create makes a GitHub repo from the folder (git init, gh repo create, first push); --clone clones one into it",
    needs="a git repo, or for --create/--clone an authenticated gh (gh auth login) and network",
    output="text lines, the last says what auto-merge applies to the new repo's boards (it does not ask; change it with `mifal merge defaults`); --json: {schema, ok, repo{id,name,github,path}, notes[], explore_run{ticket,seq}|null, merge_defaults}; with --create/--clone: {schema, ok, kind, folder, github, repo{id,name,github,path}, steps[{id,status,error}], status}",
    example="mifal repo add . --no-explore  |  mifal repo add ~/dev/idea --create --owner me --dry-run  |  mifal repo add ~/dev/x --clone me/x",
    exit="0 ok (also when already added), 1 cannot add or a step failed (run it again to resume), 2 bad usage, 4 not found, 5 refused (already added, inside another repo, folder not empty)",
)
def repo_add(
    path: Annotated[Path, typer.Argument(help="Path of the git repo (its top level); with --create the folder to publish, with --clone the target folder.")],
    id: Annotated[Optional[str], typer.Option("--id", help="Repo id (default: slug of the folder name).")] = None,
    name: Annotated[Optional[str], typer.Option("--name", help="Display name; with --create the GitHub repo name (default: the folder name).")] = None,
    explore: Annotated[bool, typer.Option("--explore/--no-explore", help="Queue the explorer agent run (a real agent run).")] = True,
    create: Annotated[bool, typer.Option("--create", help="Turn the folder into a new GitHub repo (needs --owner).")] = False,
    clone: Annotated[Optional[str], typer.Option("--clone", help="Clone this GitHub repo (owner/name or URL) into PATH (empty or new).")] = None,
    owner: Annotated[Optional[str], typer.Option("--owner", help="With --create: the GitHub user or org that owns the repo.")] = None,
    public: Annotated[bool, typer.Option("--public/--private", help="With --create: the repo visibility (default private).")] = False,
    description: Annotated[Optional[str], typer.Option("--description", help="With --create: the GitHub repo description.")] = None,
    seed_design: Annotated[bool, typer.Option("--seed-design", help="With --create: seed the design workflow.")] = False,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Register a repo (seeds <repo>/.mifal/ and starts exploring it unless --no-explore). Safe to run again. --create / --clone do it from a new GitHub repo; run the same command again to resume."""
    if create and clone:
        fail("--create and --clone cannot be used together", "pick one of them", EXIT_USAGE)
    if not create and (owner or description or seed_design or public):
        fail("--owner, --public, --description and --seed-design need --create", "add --create, or drop them", EXIT_USAGE)
    if create or clone:
        if id:
            fail("--id is not used with --create or --clone", "drop --id", EXIT_USAGE)
        if create and not owner:
            fail("--create needs --owner", "mifal repo add PATH --create --owner OWNER", EXIT_USAGE)
        try:
            jreq = AddJobRequest(
                kind="create" if create else "clone", folder=str(path), owner=owner or "",
                name=(name or path.expanduser().resolve().name) if create else "",
                visibility="public" if public else "private", description=description or "",
                source=clone or "", seed_design=seed_design,
            )
        except ValueError as e:
            fail(f"invalid argument: {e}", "mifal repo add --help", EXIT_USAGE)
        code = asyncio.run(_repo_add_job(_open_home(home), jreq, dry_run))
        if code:
            raise typer.Exit(code)
        return
    try:
        req = AddRepoRequest(path=str(path), id=id, name=name, explore=explore)
    except ValueError as e:
        fail(f"invalid argument: {e}", "mifal repo add --help", EXIT_USAGE)
    code = asyncio.run(_repo_add(_open_home(home), req, dry_run))
    if code:
        raise typer.Exit(code)


@repo_app.command("list")
@doc(changes="nothing (read-only)", needs="", output="text table: ID NAME STATE GITHUB PATH; --json: {schema, repos[{id,name,state,github,path}]}", example="mifal repo list", exit="0 ok")
def repo_list(home: HomeOpt = None) -> None:
    """List registered repos."""

    async def go() -> list[Any]:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        return list(hub.summaries().repos)

    repos = asyncio.run(go())
    if cli_json.active():
        cli_json.emit({"repos": [{"id": r.id, "name": r.name, "state": r.state, "github": r.github, "path": r.path} for r in repos]})
        return
    if not repos:
        typer.echo("No repos registered: add one with `mifal repo add PATH`.")
        return
    rows = [(r.id, r.name, r.state, r.github or "-", r.path) for r in repos]
    header = ("ID", "NAME", "STATE", "GITHUB", "PATH")
    widths = [max(len(str(x[i])) for x in [header, *rows]) for i in range(5)]
    for row in [header, *rows]:
        typer.echo("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)).rstrip())


def _no_such_repo(repo_id: str) -> None:
    fail(f"no repo {repo_id!r}", "mifal repo list", EXIT_NOT_FOUND)


def _require_repo(home: Home, repo_id: str) -> None:
    if repo_id not in {r.id for r in Hub(home, mode="headless", start_runtime=False).summaries().repos}:
        _no_such_repo(repo_id)


@repo_app.command("remove")
@doc(changes="local files: removes the repo from the registry (its files stay)", needs="", output="one text line; --json: {schema, ok, removed}", example="mifal repo remove owner-name --yes", exit="0 ok, 1 cannot remove, 2 needs --yes (no terminal), 4 no such repo")
def repo_remove(repo_id: Annotated[str, typer.Argument(metavar="ID")], yes: YesOpt = False, dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Unregister a repo (its files, including .mifal/, are left untouched)."""
    if dry_run:
        _require_repo(_open_home(home), repo_id)
        dry_run_report([f"remove repo {repo_id} from the registry (its files stay)"])
        return
    confirm(f"Remove repo {repo_id} from the registry?", yes)

    async def go() -> int:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        try:
            await hub.remove(repo_id)
        except RepoNotFound:
            _no_such_repo(repo_id)
        except RepoConflictError as e:
            fail(f"cannot remove {repo_id}: {e}", "cancel its active runs (mifal issue cancel N), then run it again")
        finally:
            hub.release_threads()
        if cli_json.active():
            cli_json.emit({"ok": True, "removed": repo_id})
        else:
            typer.echo(f"Removed repo {repo_id} (files untouched).")
        return 0

    code = asyncio.run(go())
    if code:
        raise typer.Exit(code)


@repo_app.command("rename")
@doc(changes="local files: changes the repo id in the registry", needs="", output="one text line; --json: {schema, ok, renamed{from,to}}", example="mifal repo rename old-id new-id", exit="0 ok, 1 cannot rename, 2 bad usage, 4 no such repo")
def repo_rename(
    repo_id: Annotated[str, typer.Argument(metavar="ID")],
    new_id: Annotated[str, typer.Argument(metavar="NEW")],
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Change a repo's id."""
    if dry_run:
        try:
            UpdateRepoRequest(id=new_id)
        except ValueError as e:
            fail(f"invalid id: {e}", "use lowercase letters, digits and dashes", EXIT_USAGE)
        _require_repo(_open_home(home), repo_id)
        dry_run_report([f"rename repo {repo_id} to {new_id} in the registry"])
        return

    async def go() -> int:
        hub = Hub(_open_home(home), mode="headless", start_runtime=False)
        try:
            await hub.update(repo_id, UpdateRepoRequest(id=new_id))
        except RepoNotFound:
            _no_such_repo(repo_id)
        except (RepoConflictError, RepoInvalid) as e:
            fail(f"cannot rename {repo_id}: {e}", "mifal repo list")
        finally:
            hub.release_threads()
        if cli_json.active():
            cli_json.emit({"ok": True, "renamed": {"from": repo_id, "to": new_id}})
        else:
            typer.echo(f"Renamed repo {repo_id} -> {new_id}.")
        return 0

    try:
        code = asyncio.run(go())
    except ValueError as e:  # invalid slug
        fail(f"invalid id: {e}", "use lowercase letters, digits and dashes", EXIT_USAGE)
    if code:
        raise typer.Exit(code)


# -- mifal doctor ---------------------------------------------------------------------------------

_STATUS_MARK = {"ok": "ok   ", "warn": "WARN ", "error": "ERROR"}


def _print_report(checks: list[Any]) -> None:
    width = max(len(c.label) for c in checks)
    for c in checks:
        typer.echo(f"{_STATUS_MARK[c.status]}  {c.label.ljust(width)}  {c.detail}")
        if c.fix and c.status != "ok":
            who = "  (needs a person)" if c.fix_needs_person else ""
            typer.echo(f"       {' ' * width}  fix: {c.fix}{who}")


@app.command()
@doc(changes="nothing (read-only)", needs="", output="text: one line per check, with a fix line for each failing one; --json: {schema, ok, checks: [{id, ok, detail, fix, fix_needs_person, docs}]}", example="mifal doctor --json", exit="0 all checks pass, 1 a check failed, 4 no such repo")
def doctor(
    repo: Annotated[Optional[str], typer.Option("--repo", "-r", help="Also check this repo.")] = None,
    home: HomeOpt = None,
) -> None:
    """Check that this machine (and with --repo, that repo) is ready to run workflows."""
    from . import doctor as doctor_mod

    h = _open_home(home)
    machine = doctor_mod.run_local(h.root)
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
                _no_such_repo(repo)
            except RepoUnavailable as e:
                fail(str(e), "mifal repo list", EXIT_NOT_FOUND)
            finally:
                await hub.stop()

        report = asyncio.run(repo_checks())
        seen = {c.id for c in checks}
        checks += [c for c in report.checks if c.id not in seen]
        ok = ok and report.ok
    if cli_json.active():
        cli_json.emit({"ok": ok, "checks": [
            {"id": c.id, "ok": c.status != "error", "detail": c.detail, "fix": c.fix,
             "fix_needs_person": c.fix_needs_person, "docs": c.docs}
            for c in checks
        ]})
    else:
        _print_report(checks)
    if not ok:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()


def _resolved_brain(home: str | None):
    """The vault the service uses (else the env var, the setting, the default); a stale $MIFAL_BRAIN_DIR is said on stderr."""
    from . import brain_resolve

    try:
        resolved = brain_resolve.resolve(_open_home(home))
    except Exception:  # noqa: BLE001 - no home yet: the env var or default decides
        resolved = brain_resolve.resolve()
    if note := brain_resolve.stale_note(resolved):
        typer.echo(f"note: {note}", err=True)
    return resolved


@brain_app.command("search")
@doc(changes="nothing (read-only)", needs="a brain folder", output="text: path: title, then a snippet; --json: {schema, results[{path,title,snippet}]}", example="mifal brain search \"worktree\" --repo owner/name", exit="0 ok, 1 no brain yet")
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
        vault = brain.Vault(_resolved_brain(home).path)
    if not (vault.path / ".git").exists():
        fail(f"no brain at {vault.path} yet", "mifal serve (it makes the brain), or pass --vault", 1)
    hits = brain_index.search(vault, query, repo, limit)
    if cli_json.active():
        cli_json.emit({"results": [{"path": h.path, "title": h.title, "snippet": h.snippet} for h in hits]})
        return
    for hit in hits:
        typer.echo(f"{hit.path}: {hit.title}\n    {hit.snippet}")


@brain_app.command("scope-notes")
@doc(changes="local files: edits notes on the brain's pending branch", needs="a brain folder", output="text: one path per changed note; --json: {schema, ok, changed[paths]}", example="mifal brain scope-notes --repo owner/name", exit="0 ok, 1 no brain yet")
def brain_scope_notes(
    repo: Annotated[str, typer.Option("--repo", help="owner/name of the repo whose notes get `paths`.")],
    repo_dir: Annotated[Optional[Path], typer.Option("--repo-dir", help="The repo checkout (default: the current folder).")] = None,
    vault_dir: Annotated[Optional[str], typer.Option("--vault", help="The brain folder (default: the configured one).")] = None,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Give `paths` to the notes that cite code, on the pending branch (approve them like any librarian change)."""
    from . import brain, brain_migration
    from .config import load_project

    if vault_dir:
        vault = brain.Vault(Path(vault_dir))
    else:
        vault = brain.Vault(_resolved_brain(home).path)
    if not (vault.path / ".git").exists():
        fail(f"no brain at {vault.path} yet", "mifal serve (it makes the brain), or pass --vault", 1)
    project = load_project(repo_dir or Path.cwd())
    changed = brain_migration.scope_notes(project, vault, repo, dry_run=dry_run)
    if dry_run:
        dry_run_report([f"give `paths` to the note {rel}" for rel in changed] or ["change no note (nothing to scope)"])
        return
    if cli_json.active():
        cli_json.emit({"ok": True, "changed": list(changed)})
        return
    for rel in changed:
        typer.echo(rel)
    typer.echo(f"Scoped {len(changed)} note(s); approve them on the Knowledge page." if changed else "Nothing to scope.")


@brain_app.command("rebuild-usage")
@doc(changes="local files: the repo's mifal.db usage counters", needs="a repo checkout (current folder or --repo-dir)", output="one text line; --json: {schema, ok, steps}", example="mifal brain rebuild-usage", exit="0 ok, 1 failed")
def brain_rebuild_usage(
    repo_dir: Annotated[Optional[Path], typer.Option("--repo-dir", help="The repo checkout (default: the current folder).")] = None,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Recompute the note usage counters (shown, opened, cited) from the step folders' brain.json and traces."""
    from . import brain
    from .config import load_project
    from .db import create_tables, make_engine
    from .runtime import brain_usage
    from .runtime.paths import RuntimePaths
    from .settings import load_settings

    project = load_project(repo_dir or Path.cwd())
    vault = brain.Vault(brain.brain_dir(load_settings(project).brain_dir))
    if dry_run:
        from sqlmodel import create_engine

        # an in-memory database: nothing is created or written in the repo
        steps = brain_usage.rebuild(create_engine("sqlite://"), RuntimePaths(project).root, vault.path, dry_run=True)
        dry_run_report([f"recount the note usage of {steps} step(s) in {project.mifal_dir / 'mifal.db'}"])
        return
    engine = make_engine(project.mifal_dir / "mifal.db")
    create_tables(engine)
    steps = brain_usage.rebuild(engine, RuntimePaths(project).root, vault.path)
    if cli_json.active():
        cli_json.emit({"ok": True, "steps": steps})
        return
    typer.echo(f"Counted {steps} step(s).")


@brain_app.command("path")
@doc(changes="nothing (read-only)", needs="", output="the brain folder path, one line (a stale MIFAL_BRAIN_DIR is noted on stderr); --json: {schema, path, source, stale_env}", example="mifal brain path", exit="0 ok")
def brain_path(home: HomeOpt = None) -> None:
    """Print the brain folder: the running service's vault, else $MIFAL_BRAIN_DIR, else the brain_dir setting, else <mifal home>/brain."""
    resolved = _resolved_brain(home)
    if cli_json.active():
        cli_json.emit({"path": str(resolved.path), "source": resolved.source, "stale_env": resolved.stale_env})
        return
    typer.echo(str(resolved.path))


@brain_app.command("remember")
@doc(
    changes="the running server (or, when mifal is stopped, the brain folder): one raw entry in raw/feedback/ that wakes the librarian; the note it writes waits for approval on the Knowledge page; a person (refused inside a mifal agent)",
    needs="a registered repo with a GitHub name (current folder or --repo); mifal serve running to wake the librarian at once",
    output="text lines (saved or already there, whether the librarian was woken, where to approve); --json: {schema, ok, status: written|duplicate|dry_run, raw_id, title, woke, mifal_running, repo}",
    example="mifal brain remember \"The Ideas page looks different on purpose\" --why \"owner's choice\" --path web/src/features/ideas/",
    exit="0 ok (also when the same text is already there), 1 failed, 2 bad usage, 4 no such repo, 5 refused inside a mifal agent",
)
def brain_remember(
    text: Annotated[str, typer.Argument(help="The decision, in one or two sentences.")],
    why: Annotated[str, typer.Option("--why", help="Why (the librarian keeps it in the note).")] = "",
    path: Annotated[Optional[list[str]], typer.Option("--path", help="A code path the note is about (repeatable).")] = None,
    kind: Annotated[str, typer.Option("--kind", help="decision, convention or gotcha.")] = "decision",
    source: Annotated[str, typer.Option("--source", help="Where it was said.")] = "owner, command line",
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Save an owner's decision to the brain in one line. The librarian writes the note; you approve it on the Knowledge page."""
    from . import brain, brain_remember as br, issue_client as ic
    from .config import load_project
    from .envvars import allowed_env
    from .runtime.redact import Redactor, allowed_values
    from .settings import load_settings

    if os.environ.get(AGENT_ENV) == "1":
        fail(f"`mifal brain remember` is refused inside a mifal agent ({AGENT_ENV}=1): only a person saves decisions", "put it under ## Learnings in your summary", EXIT_AGENT_REFUSED, code="agent_refused")
    h = _open_home(home)
    try:
        repos = [(r.id, r.path) for r in Hub(h, mode="headless", start_runtime=False).summaries().repos]
        repo_id = ic.resolve_repo(repos, Path.cwd(), repo)
    except ic.RepoSelectionError as e:
        fail(str(e), e.next, EXIT_NOT_FOUND if isinstance(e, ic.NoRepoMatched) else EXIT_USAGE)
    if repo_id not in dict(repos):
        fail(f"no registered repo {repo_id!r}", "mifal repo list", EXIT_NOT_FOUND)
    project = load_project(Path(dict(repos)[repo_id]))
    settings = load_settings(project)
    if kind not in br.KINDS:
        fail(f"unknown kind {kind!r}", f"use --kind {'|'.join(br.KINDS)}", EXIT_USAGE)
    from .vcs.git import GitCli

    github = settings.repo or GitCli(project.root).origin_repo()
    paths = list(path or [])

    def local(*, dry: bool):
        if not github:
            fail("this repo has no GitHub name yet", "mifal serve, then run it again", 1)
        try:
            red = Redactor(extra_values=allowed_values(allowed_env(project)))
        except Exception:  # noqa: BLE001 - a broken .env still redacts the process-wide secrets
            red = Redactor()
        vault = brain.Vault(brain.brain_dir(settings.brain_dir))
        try:
            return br.remember(vault, github, text, kind=kind, why=why, paths=paths, source=source, redactor=red, dry_run=dry)
        except br.RememberError as e:
            fail(str(e), "check the text, --kind and --path", EXIT_USAGE)

    if dry_run:
        res = local(dry=True)
        if cli_json.active():
            cli_json.emit({"dry_run": True, "would": [f"write {res.title}"], "status": "duplicate" if res.status == "duplicate" else "dry_run", "title": res.title, "body": res.body, "repo": github})
            return
        typer.echo(f"dry run: would write the raw entry (repo {github}, kind: feedback, kind_note: {kind})" if res.status != "duplicate" else f"dry run: already in the brain ({res.raw_id}): nothing would be written")
        typer.echo(f"title: {res.title}")
        typer.echo(res.body)
        return
    client = ic.Client(ic.server_url(load_global_settings(h).port, url), repo_id, h.root)
    running, woke = True, False
    try:
        got = client.post("/brain/remember", {"text": text, "why": why, "paths": paths, "kind": kind, "source": source})
        status, raw_id, title, woke = got["status"], got["raw_id"], got["title"], bool(got.get("woke"))
    except ic.ServerUnreachable:
        running = False
        res = local(dry=False)
        status, raw_id, title = res.status, res.raw_id, res.title
    except ic.ApiError as e:
        if e.status == 422:
            fail(str(e.detail), "check the text, --kind and --path", EXIT_USAGE)

        err = e

        def again() -> None:
            raise err

        _issue_call(again)  # the shared message and exit code for the other API errors
        raise
    if cli_json.active():
        cli_json.emit({"ok": True, "status": status, "raw_id": raw_id, "title": title, "woke": woke, "mifal_running": running, "repo": github or repo_id})
        return
    if status == "duplicate":
        typer.echo(f"Already in the brain (raw/{raw_id}): nothing written.")
        return
    typer.echo(f"Saved to the brain (raw/{raw_id}). " + ("Librarian woken." if woke else "mifal is running; the librarian takes it at its next pass." if running else "mifal is not running: the librarian takes it at its next start (mifal serve)."))
    typer.echo(f"Approve the note on the Knowledge page: {ic.server_url(load_global_settings(h).port, url)}/knowledge")


@brain_app.command("import-vault")
@doc(changes="local files: notes of an older vault go to the live vault's pending branch (nothing is deleted; MOVED.md is added to the old vault once all is merged)", needs="an older brain folder", output="text: one path per imported note and a summary; --json: {schema, ok, imported[paths], skipped{path: reason}, sessions[paths], moved}", example="mifal brain import-vault ~/dev/mifal/.mifal/brain", exit="0 ok, 1 failed")
def brain_import_vault(
    old: Annotated[Path, typer.Argument(help="The older brain folder (its merged notes are imported).")],
    vault_dir: Annotated[Optional[str], typer.Option("--vault", help="The live brain folder (default: the service's).")] = None,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Copy the merged notes the live vault lacks (by path, then by title) to its pending branch, to approve like any
    librarian change; copy the session notes to raw/sessions/. Safe to run again."""
    from . import brain, brain_import

    live = Path(vault_dir).expanduser() if vault_dir else _resolved_brain(home).path
    try:
        res = brain_import.import_vault(live, old, dry_run=dry_run)
    except brain.BrainError as e:
        fail(str(e), "check the folder, or pass --vault <the live brain folder>", 1)
    if dry_run:
        dry_run_report([f"import the note {rel} into {live}" for rel in res.imported] + [f"copy {rel}" for rel in res.sessions]
                       or ["import nothing (the live vault has every note)"])
        return
    if cli_json.active():
        cli_json.emit({"ok": True, "imported": res.imported, "skipped": res.skipped, "sessions": res.sessions, "moved": res.moved})
        return
    for rel in res.imported:
        typer.echo(rel)
    typer.echo(f"Imported {len(res.imported)} note(s), skipped {len(res.skipped)}, copied {len(res.sessions)} session note(s)."
               + (" Approve the notes on the Knowledge page." if res.imported else ""))
    if res.moved:
        typer.echo(f"All notes are merged: wrote MOVED.md into {old}.")


# -- mifal issue ---------------------------------------------------------------------------------

AGENT_ENV = "MIFAL_AGENT"
EXIT_NOT_WAITING = EXIT_REFUSED  # the server answered 409 (shared exit codes, docs/cli.md)
EXIT_AGENT_REFUSED = EXIT_REFUSED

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
@doc(changes="local files: a report folder under <repo>/.mifal/runtime/smoke; calls the repo's deployed service", needs="a registered repo with prod.yaml", output="text; --json: the smoke report plus schema", example="mifal smoke --repo owner-name --json", exit="0 ok, 1 a check failed, 4 no such repo")
def smoke(
    repo: Annotated[str, typer.Option("--repo", "-r", help="Registered repo id (its prod.yaml and smoke/ folder are used).")],
    ticket: Annotated[Optional[str], typer.Option("--ticket", help="Ticket number: adds smoke/tickets/<n>.spec.ts.")] = None,
    toggle: Annotated[Optional[str], typer.Option("--toggle", help="Toggle under test: base pass Off, feature pass Testers.")] = None,
    out: Annotated[Optional[Path], typer.Option("--out", help="Output folder (default: <repo>/.mifal/runtime/smoke/<time>).")] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Smoke-check the deployed service of a repo: API checks and headless flows against its prod URL."""

    from .smoke import run_smoke

    h = _open_home(home)
    repos = {r.id: r.path for r in Hub(h, mode="headless", start_runtime=False).summaries().repos}
    if repo not in repos:
        _no_such_repo(repo)
    root = Path(repos[repo])
    out_dir = out or root / ".mifal" / "runtime" / "smoke" / datetime.now().strftime("%Y%m%d-%H%M%S")
    if dry_run:
        dry_run_report([f"run the smoke checks of {repo} against its deployed service", f"write the report to {out_dir}"])
        return
    from .config import load_project

    report = run_smoke(root, out_dir, repo=repo, ticket=ticket, toggle=toggle, project=load_project(root, home=h.root))
    if as_json:
        cli_json.emit(json.loads(report.model_dump_json()))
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


def _refuse_for_agents(action: str, group: str = "issue") -> None:
    if os.environ.get(AGENT_ENV) == "1":
        fail(f"`mifal {group} {action}` is refused inside a mifal agent ({AGENT_ENV}=1): only a person drives a run", "ask the person to run it", EXIT_AGENT_REFUSED, code="agent_refused")


def _issue_client(repo: str | None, url: str | None, home: Path | None):
    from . import issue_client as ic

    h = _open_home(home)
    try:
        repos = [(r.id, r.path) for r in Hub(h, mode="headless", start_runtime=False).summaries().repos]
        repo_id = ic.resolve_repo(repos, Path.cwd(), repo)
    except ic.RepoSelectionError as e:
        fail(str(e), e.next, EXIT_NOT_FOUND if isinstance(e, ic.NoRepoMatched) else EXIT_USAGE)
    return ic.Client(ic.server_url(load_global_settings(h).port, url), repo_id, h.root)


def _server_client(url: str | None, home: Path | None):
    """A client for the server-wide `/api/...` endpoints (no repo needed)."""
    from . import issue_client as ic

    h = _open_home(home)
    return ic.Client(ic.server_url(load_global_settings(h).port, url), "", h.root)


def click_context():
    """The running command's context (its path and parameters), or None."""
    from typer._click.globals import get_current_context

    return get_current_context(silent=True)


def _would_post(client, path: str, what: str, body: Any = None, warning: str | None = None) -> None:
    """`--dry-run` of a command that POSTs: say what it would send. The server is not called. A `warning` is printed too
    (stderr; in `--json` as `warnings`)."""
    import json as _json

    sent = f" {_json.dumps(body, ensure_ascii=False)}" if body is not None else ""
    line = f"{what} (POST {client._url(path)[len(client.base):]}{sent})"
    if warning is None:
        return dry_run_report([line])
    if cli_json.active():
        cli_json.emit({"dry_run": True, "would": [line], "warnings": [warning]})
        return
    dry_run_report([line])
    typer.echo(f"warning: {warning}", err=True)


def _issue_call(fn):
    """Run `fn()`; turn a server that is down or an API error into a clear message and a shared exit code (3, 4, 5, else 1)."""
    from . import issue_client as ic

    try:
        return fn()
    except ic.ServerUnreachable as e:
        fail(f"mifal serve is not reachable{' at ' + e.url if e.url else ''}", "mifal serve", EXIT_UNREACHABLE)
    except ic.ApiError as e:
        ctx = click_context()
        path, params = (display_path(ctx), dict(ctx.params)) if ctx else ("mifal", {})
        status_next = cli_json.next_for(EXIT_REFUSED, path, params)
        if e.reason == "not_waiting":
            fail(f"the run is not waiting for a review: {e.detail}", status_next, EXIT_NOT_WAITING, code="not_waiting")
        if "not logged in" in str(e.detail).lower():
            fail("gh is not logged in", "gh auth login")
        if e.status == 404:
            fail(f"not found: {e.detail}", "mifal board list", EXIT_NOT_FOUND)
        if e.status in (401, 403) and e.reason in ("owner_key_needed", "owner_key_wrong", "agent_refused"):
            if e.reason == "agent_refused":
                fail("a mifal agent may not do this", "ask the person to do it", EXIT_REFUSED, code="agent_refused")
            fail(
                "the server did not accept the owner key of this home",
                "run it with the same --home or $MIFAL_HOME as mifal serve (docs/security.md)", EXIT_REFUSED, code="owner_key",
            )
        if e.status == 422 and e.reason == "confirm":
            fail(str(e.detail), "add --confirm yes", EXIT_REFUSED, code="confirm")
        if e.status == 409:
            parsed = parse_error_line(str(e.detail))
            if parsed is not None:  # the server's refusal is already in the one-line form: print it as it is
                fail(parsed[0], parsed[1], EXIT_REFUSED, code=e.reason or None)
            fail(f"the server refused: {e.detail}", status_next, EXIT_REFUSED)
        fail(f"server error {e.status}: {e.detail}", "mifal doctor")


def _status_line(summary: dict[str, Any]) -> str:
    return f"run #{summary['ticket']}/{summary['seq']}: {summary['status']}"


@issue_app.command("status")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text lines; a waiting question is printed in one order: Where we are, What, Why it matters, the question, each answer with You get and The catch, Easy or Hard to change later, and last \"mifal would pick: ..., because ...\" (an older question is one line); --json: the server's run detail ({schema, record{ticket,seq,status,steps[],...}}); with --step: the step detail, whose review.question_items[] carry where_we_are, what, why_matters, options[{id,label,you_get,catch}], recommended, recommended_why, reversible, change_note, about", example="mifal issue status 42", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, issue or run")
def issue_status(
    number: IssueArg,
    as_json: Annotated[bool, typer.Option("--json", help="Print the raw run detail.")] = False,
    step: Annotated[Optional[str], typer.Option("--step", help="Print this step's output instead (e.g. the step a review reads).")] = None,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Print the latest run of an issue: status, steps and, when waiting, the review's questions."""
    from . import issue_client as ic

    client = _issue_client(repo, url, home)
    detail = _issue_call(lambda: client.latest_run(number))
    if detail is None:
        fail(f"issue #{number} has no run yet", "mifal board show", EXIT_NOT_FOUND)
    if step:
        rec = detail["record"]
        sd = _issue_call(lambda: client.get(f"/runs/{rec['ticket']}/{rec['seq']}/steps/{step}"))
        if as_json:
            _print_json(sd, "step")
        else:
            typer.echo(sd.get("output") or "(no output)")
        return
    if as_json:
        _print_json(detail, "run")
        return
    for line in ic.format_status(detail):
        typer.echo(line)


@issue_app.command("watch")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text lines, one per change of the run; a waiting question is printed in the same order as `issue status`; --json: JSON Lines {schema, event: update, ticket, seq, status, at, message}, then {schema, event: end, ticket, seq, status, at}", example="mifal issue watch 42 --trace", exit="0 run succeeded, 1 run failed or was cancelled or the server refused the request, 4 no such repo or issue, 130 interrupted (a server that is down is retried, never an exit)")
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
        if cli_json.active():
            cli_json.streamed()
        code = ic.watch(client, number, cli_json.stdout() if cli_json.active() else sys.stdout, trace=trace, json_lines=cli_json.active())
    except KeyboardInterrupt:
        code = 130
    raise typer.Exit(code)


def _round_of(client, number: int) -> dict[str, Any] | None:
    """The answer round of the question the run waits at (#1473), or None when there is none (answer first is off, or the run
    does not wait): the answer then goes the old way, in one step."""
    from . import issue_client as ic

    try:
        return client.get(f"/issues/{number}/review/picks")
    except ic.ApiError as e:
        if e.reason in ("no_round", "not_waiting") or e.status == 404:
            return None
        raise


def _round_post(client, number: int, step: str, body: dict[str, Any]) -> dict[str, Any]:
    return _issue_call(lambda: client.post(f"/issues/{number}/review/picks/{step}", body))


def _print_round(v: dict[str, Any], head: str) -> None:
    """The round as text: what happened, then every voice's pick, then what is next."""
    from . import blind_pick

    if cli_json.active():
        cli_json.emit({"ok": True, "round": v})
        return
    lines = [head, *blind_pick.lines_of_view(v)]
    if v["state"] == "compare":
        lines.append("Show the owner these picks (one try to convince, no more), then: mifal issue answer N --final [-a ...] (keep their picks, or give the new ones).")
    typer.echo("\n".join(lines))


@issue_app.command("answer")
@doc(changes="the running server: answers the User review the run waits at; with answer first on, stores your first picks, then the final ones. A round that was sent but never reached the run is sent again by running it again (no -a: the stored answers; -a: a new final pick). --dry-run reads the round (GET only) and prints the request that would really be sent", needs="mifal serve running, a run waiting at a User review; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}; with an answer round (--not-sure, or first picks): the picks of mifal and the assistant as text, --json {schema, ok, round{round, state, questions[]}}", example="mifal issue answer 42 -a \"yes\" --note \"ok\"", exit="0 ok, 2 bad usage (also --not-sure with -a, --final or --note, or --not-sure on a question without an answer round), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def issue_answer(
    number: IssueArg,
    answer: Annotated[Optional[list[str]], typer.Option("--answer", "-a", help='One per question, in order (repeatable; "" skips one). A "screenshots" review takes retry or accept (accept needs --note). A "no_change" review takes accept (needs --note), again, ticket_changed or stop. A "text_changed" review takes new, old or stop. With answer first on, the first answer stores the owner\'s first picks and shows the picks; send the final ones with --final.')] = None,
    note: Annotated[str, typer.Option("--note", help="A note for the run.")] = "",
    final: Annotated[bool, typer.Option("--final", help="Send the answers now. After the picks were shown: the final picks (no -a = keep the first ones). When the answers were saved but the run did not get them: sends them again. In a script: one step, stored as not measured. Not with --not-sure.")] = False,
    not_sure: Annotated[Optional[str], typer.Option("--not-sure", metavar="QUESTION", help="The owner is not sure about this question (q1, q2, ...): show mifal's pick before the answer. Stored as not sure. Needs an answer round, and goes with no -a, --final or --note (exit 2).")] = None,
    reason: Annotated[Optional[str], typer.Option("--reason", help="With --not-sure, what made it hard: unclear (I don't understand the question), cant_choose (I understand it, but can't choose), dont_care (it doesn't matter to me).")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Answer the User review a run waits at."""
    _refuse_for_agents("answer")
    if reason is not None and not_sure is None:
        fail("--reason goes with --not-sure", "mifal issue answer 42 --not-sure q1 --reason unclear", EXIT_USAGE, code="usage")
    if reason is not None and reason not in ("unclear", "cant_choose", "dont_care"):
        fail(f"{reason!r} is not a reason", "use unclear, cant_choose or dont_care", EXIT_USAGE, code="usage")
    if not_sure is not None and (answer or final or note):  # #1570: they would be dropped without a word
        fail("--not-sure cannot go with -a, --final or --note", "mifal issue answer 42 --not-sure q1, then answer with -a", EXIT_USAGE, code="usage")
    from . import issue_client as ic

    client = _issue_client(repo, url, home)
    warning = None

    def read_round() -> dict[str, Any] | None:
        nonlocal warning
        try:
            return _issue_answer_round(client, number, not_sure)
        except ic.ServerUnreachable as e:
            if not dry_run:
                raise
            warning = f"mifal serve is not reachable{' at ' + e.url if e.url else ''}: the answer round could not be read, so this is the request without one"
            return None

    rnd = _issue_call(read_round)  # --dry-run reads the round too (GET only): which request is sent depends on it
    kind, path, body = _issue_answer_request(number, rnd, list(answer or []), note, final, not_sure, reason)
    if dry_run:
        return _would_post(client, path, f"answer the review of #{number}" if kind == "one_step" else f"answer the question of #{number} ({kind})", body, warning)
    if kind == "reveal":
        v = _round_post(client, number, "reveal", body)
        _print_round(v, f"Not sure about {not_sure}: stored as not sure. mifal's pick:")
        if not cli_json.active():
            for q in v["questions"]:
                if q["id"] == not_sure and q["mifal"]:
                    label = next((o["label"] for o in q["options"] if o["id"] == q["mifal"]["option"]), q["mifal"]["option"])
                    typer.echo(f"mifal would pick: {label}, because {q['mifal']['why']}" if q["mifal"]["why"] else f"mifal would pick: {label}")
        return
    if kind == "final":  # the final picks after the second screen (no -a = keep the first ones), or a round that was sent but never reached the run
        v = _round_post(client, number, "final", body)
        return _print_round(v, "Sent the final answers.")
    if kind == "first":
        v = _round_post(client, number, "first", body)
        if v["state"] == "sent":
            return _print_round(v, "Sent. All picks are the same.")
        if not any(q["first"] for q in v["questions"]):
            typer.echo("The first picks are stored. The picks are shown after your own (mifal issue pick N ... or --no-pick).")
            return
        return _print_round(v, "The first picks are stored. mifal's picks:")
    summary = _issue_call(lambda: client.post(path, body))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"Answered. {_status_line(summary)}")


def _issue_answer_round(client, number: int, not_sure: str | None) -> dict[str, Any] | None:
    """The round `issue answer` works on. With `--not-sure` a question without a round is a usage error (#1570): there is
    nothing to be unsure in, and an answer of nothing must not reach the run. Not waiting and not found keep their codes."""
    from . import issue_client as ic

    if not_sure is None:
        return _round_of(client, number)
    try:
        return client.get(f"/issues/{number}/review/picks")
    except ic.ApiError as e:
        if e.reason == "no_round":
            fail("--not-sure needs an answer round, and this question has none", f"mifal issue answer {number} -a \"...\"", EXIT_USAGE, code="no_round")
        raise


def _issue_answer_request(number: int, rnd: dict[str, Any] | None, answer: list[str], note: str, final: bool, not_sure: str | None, reason: str | None) -> tuple[str, str, dict[str, Any]]:
    """The one request `issue answer` sends, as (kind, path, body): `reveal` (--not-sure), `first`, `final` or `one_step`.
    The real run and `--dry-run` use this, so the dry run describes the request that would really be sent."""
    steps = f"/issues/{number}/review/picks"
    if not_sure is not None:
        return "reveal", f"{steps}/reveal", {"round": rnd["round"] if rnd else None, "question": not_sure, "reason": reason}
    if rnd is not None and (rnd["state"] == "sent" or not final or rnd["state"] == "compare"):
        from . import ticket_questions

        ids = [q["id"] for q in rnd["questions"]]
        # "" leaves a question of the ticket (#1128) unanswered on purpose: stored as skipped, so the round can finish
        picks = [{"question": qid, "text": a} for qid, a in zip(ids, answer) if a.strip() or ticket_questions.is_ticket_id(qid)]
        body = {"round": rnd["round"], "picks": picks, "note": note}
        if final or rnd["state"] == "sent":  # a `sent` round whose run still waits: its answers are sent again
            return "final", f"{steps}/final", body
        if not picks:
            fail("give the owner's answers with -a, one per question", "mifal issue answer 42 -a \"...\"", EXIT_USAGE, code="usage")
        return "first", f"{steps}/first", body
    return "one_step", f"/issues/{number}/review/answer", {"answers": answer, "note": note}


@issue_app.command("pick")
@doc(changes="the running server: locks the assistant's own pick for each question of the waiting round (once), or says it gives none, or asks one question again with a new fact", needs="mifal serve running, a run waiting at questions with answer first on; a person's assistant (refused inside a mifal agent)", output="text: when it was locked, then mifal's pick per question (the only place that says it before the owner's first pick); --json: {schema, ok, round{...}}", example="mifal issue pick 42 -a b --why \"It can be undone.\" --catch a=\"Needs a migration.\"", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (not waiting, no round, already locked)")
def issue_pick(
    number: IssueArg,
    answer: Annotated[Optional[list[str]], typer.Option("--answer", "-a", help="Your pick, one per question in order: an answer's id or label.")] = None,
    why: Annotated[Optional[list[str]], typer.Option("--why", help="Why, one per question in order (one --why serves all).")] = None,
    catch: Annotated[Optional[list[str]], typer.Option("--catch", metavar="OPTION=TEXT", help="The catch of an answer if the owner picks it instead of yours (repeatable; locked with your pick).")] = None,
    no_pick: Annotated[bool, typer.Option("--no-pick", help="You give no pick. Needed before you may read the owner's first picks.")] = False,
    ask_again: Annotated[Optional[str], typer.Option("--ask-again", metavar="FACT", help="A fact the question did not hold, found after the owner answered: asks the question again with the fact in it. Never use it to convince.")] = None,
    question: Annotated[str, typer.Option("--question", help="The question (q1, q2, ...): with --ask-again the one to ask again (default the only one); with -a, lock a pick for only this one (a re-asked question).")] = "",
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Lock your own pick before the owner answers (the third voice of a question)."""
    _refuse_for_agents("pick")
    modes = [bool(answer), no_pick, ask_again is not None]
    if sum(modes) != 1:
        fail("give your picks with -a and --why, or --no-pick, or --ask-again FACT", "mifal issue pick 42 -a b --why \"...\"", EXIT_USAGE, code="usage")
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/review/picks/assistant", f"lock your pick for #{number}", {"picks": list(answer or []), "no_pick": no_pick})
    rnd = _issue_call(lambda: _round_of(client, number))
    if rnd is None:
        fail("this question has no answer round", f"mifal issue status {number}", EXIT_REFUSED, code="no_round")
    ids = [q["id"] for q in rnd["questions"]]
    if ask_again is not None:
        qid = question or (ids[0] if len(ids) == 1 else "")
        if qid not in ids:
            fail("say which question with --question", f"mifal issue pick {number} --ask-again \"...\" --question q1", EXIT_USAGE, code="usage")
        v = _round_post(client, number, "ask-again", {"round": rnd["round"], "question": qid, "fact": ask_again})
        return _print_round(v, f"Asked {qid} again with the new fact. The earlier round is kept, not counted.")
    if no_pick:
        v = _round_post(client, number, "assistant", {"round": rnd["round"], "no_pick": True})
        return _print_round(v, "You give no pick.")
    whys = list(why or [])
    if not whys or len(whys) not in (1, len(answer or [])):
        fail("give --why for each pick (or one for all)", "mifal issue pick 42 -a b --why \"...\"", EXIT_USAGE, code="usage")
    catches: dict[str, str] = {}
    for c in catch or []:
        key, sep, text = c.partition("=")
        if not sep or not key.strip() or not text.strip():
            fail(f"--catch needs OPTION=TEXT, got {c!r}", "mifal issue pick 42 -a b --why \"...\" --catch a=\"...\"", EXIT_USAGE, code="usage")
        catches[key.strip()] = text.strip()
    if question:
        if question not in ids or len(answer or []) != 1:
            fail("with --question give exactly one -a, for a question of this round", f"mifal issue pick {number} -a b --why \"...\" --question q2", EXIT_USAGE, code="usage")
        ids = [question]
    picks = []
    for i, (qid, a) in enumerate(zip(ids, answer or [])):
        mine = {k: t for k, t in catches.items() if k in next(q["order"] for q in rnd["questions"] if q["id"] == qid)}
        picks.append({"question": qid, "option": a, "why": whys[i] if len(whys) > 1 else whys[0], "catches": mine})
    v = _round_post(client, number, "assistant", {"round": rnd["round"], "picks": picks})
    if cli_json.active():
        return _print_round(v, "")
    typer.echo("Locked. Your pick can't be changed. Show the questions to the owner WITHOUT any pick, and take their answers.")
    for q in v["questions"]:
        if q["mifal"]:
            label = next((o["label"] for o in q["options"] if o["id"] == q["mifal"]["option"]), q["mifal"]["option"])
            typer.echo(f"{q['id']}: mifal would pick {label}, because {q['mifal']['why']}" if q["mifal"]["why"] else f"{q['id']}: mifal would pick {label}")


@issue_app.command("extend")
@doc(changes="the running server: gives the long agent step the run waits at (or asks about) more time, or stops it", needs="mifal serve running, a step that asks for more time (the run waits at \"More time\", or the Attention page shows the question); a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}", example="mifal issue extend 42 --minutes 60", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (no step asks for time, the run's cost limit is reached, or inside a mifal agent)")
def issue_extend(
    number: IssueArg,
    minutes: Annotated[Optional[int], typer.Option("--minutes", min=1, max=240, help="How many minutes to add (1 to 240; the screen offers 60 and 120).")] = None,
    stop: Annotated[bool, typer.Option("--stop", help="Stop here: end the run as a time limit does, the work stays in the worktree.")] = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Give the step a run waits at more time, or stop it. Only a person can."""
    _refuse_for_agents("extend")
    if stop == (minutes is not None):
        fail("give --minutes N to extend, or --stop to stop", "mifal issue extend 42 --minutes 60", EXIT_USAGE, code="usage")
    client = _issue_client(repo, url, home)
    body = {"choice": "stop"} if stop else {"choice": "extend", "minutes": minutes}
    if dry_run:
        return _would_post(client, f"/issues/{number}/step-time", f"{'stop' if stop else f'give {minutes} more minutes to'} the step of #{number}", body)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/step-time", body))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"{'Stopped' if stop else f'Gave {minutes} more minutes'}. {_status_line(summary)}")


@issue_app.command("close")
@doc(changes="the running server: closes the review and the GitHub issue", needs="mifal serve running, a run waiting at a User review; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}", example="mifal issue close 42 --note \"already done\" --yes", exit="0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def issue_close(
    number: IssueArg,
    note: Annotated[str, typer.Option("--note", help="Why nothing is left to do.")] = "",
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Close the review a run waits at ("nothing to do") and the issue."""
    _refuse_for_agents("close")
    if not dry_run:
        confirm(f"Close the review and the GitHub issue #{number}?", yes)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/review/close", f"close the review and the GitHub issue #{number}", {"note": note})
    summary = _issue_call(lambda: client.post(f"/issues/{number}/review/close", {"note": note}))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"Closed. {_status_line(summary)}")


@issue_app.command("cancel")
@doc(changes="the running server: cancels the active run", needs="mifal serve running, an active run; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}", example="mifal issue cancel 42 --yes", exit="0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def issue_cancel(number: IssueArg, yes: YesOpt = False, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Cancel the issue's active run."""
    _refuse_for_agents("cancel")
    if not dry_run:
        confirm(f"Cancel the active run of #{number}?", yes)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/cancel", f"cancel the active run of #{number}")
    summary = _issue_call(lambda: client.post(f"/issues/{number}/cancel"))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"Cancelled. {_status_line(summary)}")


@issue_app.command("retry")
@doc(changes="the running server: starts a new run of the issue", needs="mifal serve running; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}", example="mifal issue retry 42 --mode scratch", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def issue_retry(
    number: IssueArg,
    mode: Annotated[str, typer.Option("--mode", help="resume (from the failed step) or scratch (a fresh run).")] = "resume",
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Retry the issue's last run."""
    _refuse_for_agents("retry")
    if mode not in ("resume", "scratch"):
        fail("--mode must be `resume` or `scratch`", "mifal issue retry --help", EXIT_USAGE)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/retry", f"start a new run of #{number} ({mode})", {"mode": mode})
    summary = _issue_call(lambda: client.post(f"/issues/{number}/retry", {"mode": mode}))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"Retry started. {_status_line(summary)}")


@issue_app.command("send-back")
@doc(changes="the running server and GitHub: starts a feedback run on the same branch and PR, and comments the note on the PR", needs="mifal serve running; the latest run succeeded, failed or was cancelled, and the issue has an open PR; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, seq, status}", example="mifal issue send-back 42 --note \"fix the join: it drops the last verdict\"", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409: a run is in progress, the PR is merged or closed, or no run has a PR)")
def issue_send_back(
    number: IssueArg,
    note: Annotated[str, typer.Option("--note", help="What the Coder should change (required). After a run that used up its review rounds the findings left come first.")],
    model: Annotated[Optional[str], typer.Option("--model", help="The Coder's model for this round: sonnet or opus.")] = None,
    effort: Annotated[Optional[str], typer.Option("--effort", help="The Coder's effort for this round: low, medium, high, xhigh or max.")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Send the issue back to the Coder for one more round: a new run on the same branch and PR, with a full retry budget."""
    _refuse_for_agents("send-back")
    if not note.strip():
        fail("--note must say what to change", "pass --note \"...\"", EXIT_USAGE)
    body: dict[str, Any] = {"note": note.strip()}
    if model:
        body["model"] = model
    if effort:
        body["effort"] = effort
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/send-back", f"send #{number} back to the Coder", body)
    summary = _issue_call(lambda: client.post(f"/issues/{number}/send-back", body))
    if cli_json.active():
        cli_json.emit(_summary_doc(summary))
        return
    typer.echo(f"Sent back. {_status_line(summary)}")


_REBASE_WAIT_S = 1800.0  # the rebase runs the tests of the changed files before it pushes


def _rebase_lines(doc: dict[str, Any]) -> list[str]:
    """The text of a rebase preview or result: which case it is and which commits are dropped."""
    what = {
        "carried_from_merged": f"carries commits of merged #{doc.get('blocker')}",
        "blocker_not_merged": "carries commits of a ticket that has not merged"
        + (f" (#{doc['blocker']})" if doc.get("blocker") else ""),
        "nothing_carried": "carries no commits of another ticket",
    }[doc["case"]]
    lines = [f"{doc['branch']} {what}; own commits: {len(doc['kept'])}, dropped: {len(doc['dropped'])}"]
    lines += [f"  drop {c['sha']} {c['subject']}" for c in doc["dropped"]]
    lines += [f"warning: {w}" for w in doc["warnings"]]
    return lines


@issue_app.command("rebase")
@doc(changes="the running server, git and GitHub: rebases the issue's PR onto the base branch, drops the commits it carries from a merged blocker (a squash merge leaves them behind), runs the tests of the changed files when they run here, pushes with a lease and retargets the PR; resumes the run when its latest run failed or was cancelled", needs="mifal serve running; the issue has an open PR and its run is not active; a person (refused inside a mifal agent)", output="the case (carried_from_merged, blocker_not_merged or nothing_carried), the dropped commits and the new head; --json: {schema, ok, case, blocker, base, branch, dropped, kept, warnings, changed, head, kept_ref, resumed_seq}; --dry-run --json: the same without changed, head, kept_ref, resumed_seq", example="mifal issue rebase 25 --dry-run", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused (the server answered 409: the run is active, no open PR, the branch differs from GitHub, a conflict (the files are named) or failed tests; nothing was pushed)")
def issue_rebase(
    number: IssueArg,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Move the issue's PR onto the base branch and drop the commits it carries from a merged blocker."""
    _refuse_for_agents("rebase")
    client = _issue_client(repo, url, home)
    path = f"/issues/{number}/stack/rebase"
    if dry_run:  # asks the server what it would drop: read only, nothing is pushed or recorded
        doc = _issue_call(lambda: client.get(path))
        if cli_json.active():
            cli_json.emit({"dry_run": True, **doc})
            return
        for line in _rebase_lines(doc):
            typer.echo(f"dry run: {line}" if not line.startswith(("  ", "warning")) else line)
        typer.echo(f"dry run: would rebase #{number} onto {doc['base']}, push with a lease and retarget the PR (POST {path})")
        return
    doc = _issue_call(lambda: client.post_slow(path, _REBASE_WAIT_S))
    if cli_json.active():
        cli_json.emit({"ok": True, **doc})
        return
    for line in _rebase_lines(doc):
        typer.echo(line)
    if not doc["changed"]:
        typer.echo(f"Nothing to move: #{number} already sits on {doc['base']}. The PR points at it.")
    else:
        typer.echo(f"Rebased #{number} onto {doc['base']}: head {doc['head']}, the old head is kept at {doc['kept_ref']}.")
    if doc.get("resumed_seq") is not None:
        typer.echo(f"Resumed as run {doc['resumed_seq']}.")


@issue_app.command("accept-design")
@doc(changes="the running server and GitHub: closes the design umbrella with the reason", needs="mifal serve running, a design umbrella; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket}", example="mifal issue accept-design 42 --reason \"fine as it is\" --yes", exit="0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def issue_accept_design(
    number: IssueArg,
    reason: Annotated[str, typer.Option("--reason", help="Why the design is accepted as it is (required).")],
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Accept a design umbrella as it is, without its design acceptance passing: it is closed with the reason."""
    _refuse_for_agents("accept-design")
    if not reason.strip():
        fail("--reason must say why", "pass --reason \"...\"", EXIT_USAGE)
    if not dry_run:
        confirm(f"Accept the design #{number} as it is and close it?", yes)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/design-acceptance/accept", f"accept the design #{number} as it is and close it", {"reason": reason})
    _issue_call(lambda: client.post(f"/issues/{number}/design-acceptance/accept", {"reason": reason}))
    if cli_json.active():
        cli_json.emit({"ok": True, "ticket": number})
        return
    typer.echo(f"Accepted #{number} as it is.")


@issue_app.command("check-design")
@doc(changes="the running server and GitHub: runs the design acceptance of a design umbrella again (open or closed; a closed one stays closed); a failed check makes one fix ticket", needs="mifal serve running, a design umbrella with its design on the base branch", output="one text line; --json: {schema, ok, ticket}", example="mifal issue check-design 42 --json", exit="0 started, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409: not a design umbrella, the check is off or running)")
def issue_check_design(
    number: IssueArg,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Run the design acceptance of a design umbrella again: the repo's own screenshot tests, compared with the design."""
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/issues/{number}/design-acceptance/recheck", f"run the design check of #{number} again", {})
    _issue_call(lambda: client.post(f"/issues/{number}/design-acceptance/recheck", {}))
    if cli_json.active():
        cli_json.emit({"ok": True, "ticket": number})
        return
    typer.echo(f"Started the design check of #{number}. Its result is a comment on the umbrella.")


# -- mifal board / triage / merged / completion / tui ----------------------------------------------


JsonOpt = Annotated[bool, typer.Option("--json", help="Print the raw JSON instead of formatted text.")]


def _color() -> bool:
    from .cli_style import use_color

    return use_color(typer.get_text_stream("stdout"))


def _print_lines(lines: list[str]) -> None:
    # `typer.echo` strips ANSI itself on a non-TTY; `_color()` already decided, so print as is
    typer.echo("\n".join(lines), color=_color())


def _print_json(data: Any, key: str = "items") -> None:
    """The document of a command that answers with the server's data: a dict as it is, a list as `{key: [...]}`; `schema` is added."""
    cli_json.emit(data if isinstance(data, dict) else {key: data})


def _summary_doc(summary: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "ticket": summary.get("ticket"), "seq": summary.get("seq"), "status": summary.get("status")}


# -- mifal idea ----------------------------------------------------------------------------------

IdeaArg = Annotated[int, typer.Argument(metavar="ID", help="Idea number (see `mifal idea list`).")]


def _idea_text(text: str) -> str:
    if not text.strip():
        fail("an idea needs some text", "mifal idea add \"your idea\"", EXIT_USAGE, code="usage")
    return text


def _idea_call(fn, idea_id: int | None = None):
    """`_issue_call`, but a missing idea says so (and points at `mifal idea list`)."""
    from . import issue_client as ic

    try:
        return fn()
    except ic.ApiError as e:
        if e.status == 404 and idea_id is not None:
            fail(f"no idea #{idea_id}: {e.detail}", "mifal idea list", EXIT_NOT_FOUND)
        if e.status == 422:
            fail(f"the server refused the text: {e.detail}", "mifal idea add --help", EXIT_USAGE, code="usage")
        raise


def _idea_line(idea: dict[str, Any]) -> str:
    tags = " ".join(f"#{t}" for t in idea.get("tags", []))
    return f"#{idea['id']} [{idea['maturity']}] {idea['title']}" + (f"  {tags}" if tags else "")


@idea_app.command("add")
@doc(changes="the running server: stores a new idea in the repo's database (never on GitHub)", needs="mifal serve running, a registered repo", output="one text line; --json: {schema, ok, idea{id,title,maturity,status,tags[],notes[]}, suggested_tags[]}", example="mifal idea add \"let the board show a dark mode\" --tag ui", exit="0 ok, 2 bad usage (empty text, unknown --source), 3 mifal serve not reachable, 4 no such repo")
def idea_add(
    text: Annotated[str, typer.Argument(help="The idea, as you would write it in a note. The first line becomes the title.")],
    tag: Annotated[Optional[list[str]], typer.Option("--tag", "-t", help="A tag (free text, repeat for more). Without any, tags are suggested.")] = None,
    source: Annotated[str, typer.Option("--source", help="Where it came from: cli (default) or claude (a Claude Code session).")] = "cli",
    detail: Annotated[str, typer.Option("--detail", help="A few words on the origin, shown on the idea (e.g. the session topic).")] = "",
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Capture an idea. Spark maturity, source "cli" (or "claude" with --source claude)."""
    _idea_text(text)
    if source not in ("cli", "claude"):
        fail(f"unknown source '{source}'", "use --source cli or --source claude", EXIT_USAGE, code="usage")
    body: dict[str, Any] = {"text": text, "source_kind": source}
    if detail.strip():
        body["source_detail"] = detail.strip()
    if tag:
        body["tags"] = tag
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, "/ideas", "add an idea", body)
    created = _issue_call(lambda: _idea_call(lambda: client.post("/ideas", body)))
    if as_json:
        cli_json.emit({"ok": True, **created})
        return
    typer.echo(f"Saved idea {_idea_line(created['idea'])}")


@idea_app.command("list")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text lines; --json: {schema, ideas[{id,title,maturity,status,tags[],source_kind,notes[],...}], starter_tags[]}", example="mifal idea list --q dark --tag ui", exit="0 ok, 3 mifal serve not reachable, 4 no such repo")
def idea_list(
    q: Annotated[str, typer.Option("--q", help="Free-text search over titles, notes, briefs and tags (every word must match).")] = "",
    maturity: Annotated[Optional[str], typer.Option("--maturity", help="spark, shaping, ready, in_work or closed.")] = None,
    tag: Annotated[Optional[list[str]], typer.Option("--tag", "-t", help="Only ideas with this tag (repeat for more).")] = None,
    closed: Annotated[bool, typer.Option("--closed", help="Include closed ideas.")] = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """List the ideas of the repo, newest first (closed ones only with --closed)."""
    from urllib.parse import urlencode

    params: list[tuple[str, str]] = [("q", q)] if q else []
    if maturity:
        params.append(("maturity", maturity))
    params += [("tag", t) for t in tag or []]
    if closed:
        params.append(("include_closed", "true"))
    client = _issue_client(repo, url, home)
    listing = _issue_call(lambda: client.get("/ideas" + (f"?{urlencode(params)}" if params else "")))
    if as_json:
        _print_json(listing, "ideas")
        return
    ideas = listing["ideas"]
    _print_lines([_idea_line(i) for i in ideas] or ["No ideas."])


@idea_app.command("note")
@doc(changes="the running server: adds a note to an idea (notes are kept as written, never edited)", needs="mifal serve running, an existing idea", output="one text line; --json: {schema, ok, idea{id,title,notes[]}}", example="mifal idea note 7 \"also works on the phone\"", exit="0 ok, 2 bad usage (empty text), 3 mifal serve not reachable, 4 no such repo or idea")
def idea_note(
    number: IdeaArg,
    text: Annotated[str, typer.Argument(help="The note.")],
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Add a note to an idea."""
    _idea_text(text)
    body = {"text": text, "via": "cli"}
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/ideas/{number}/notes", f"add a note to idea #{number}", body)
    idea = _issue_call(lambda: _idea_call(lambda: client.post(f"/ideas/{number}/notes", body), number))
    if as_json:
        cli_json.emit({"ok": True, "idea": idea})
        return
    typer.echo(f"Added note {len(idea['notes'])} to idea #{number}")


@idea_app.command("show")
@doc(changes="nothing (read-only)", needs="mifal serve running, an existing idea", output="text: title, maturity, status, ticket, cost, links and the brief; --json: {schema, idea{id,title,maturity,status,brief,brief_versions,notes[],links[],files[],ticket_number,ticket_state,ticket_column,ticket_board,tickets[],file_count,total_cost_usd,...}}", example="mifal idea show 7", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or idea")
def idea_show(number: IdeaArg, as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Show one idea: its state, links, cost and brief."""
    client = _issue_client(repo, url, home)
    idea = _issue_call(lambda: _idea_call(lambda: client.get(f"/ideas/{number}"), number))
    if as_json:
        cli_json.emit({"ok": True, "idea": idea})
        return
    lines = [_idea_line(idea), f"status {idea['status']} · source {idea['source_kind']} · {len(idea['notes'])} notes · {len(idea.get('files', []))} files"]
    if idea.get("ticket_number") is not None:
        lines.append(f"ticket #{idea['ticket_number']} ({idea.get('ticket_state') or 'unknown'})")
    if idea.get("closed_reason"):
        lines.append(f"closed: {idea['closed_reason']}")
    lines.append(f"cost ${idea.get('total_cost_usd', 0):.2f}")
    lines += [f"link {ln['kind']}: {ln['target']}" for ln in idea.get("links", [])]
    lines.append(f"brief v{idea['brief_versions']}:" if idea["brief"].strip() else "no brief yet")
    if idea["brief"].strip():
        lines.append(idea["brief"].rstrip())
    _print_lines(lines)


@idea_app.command("brief")
@doc(changes="with --set: the running server saves the file's text as a new brief version by you (the same text makes no version)", needs="mifal serve running, an existing idea", output="the brief text; --versions: one line per version; --json: {schema, brief, versions[{version,by,created_at}]} or {schema, ok, idea}", example="mifal idea brief 7 --set brief.md --dry-run", exit="0 ok, 2 bad usage (unreadable or empty file), 3 mifal serve not reachable, 4 no such repo or idea")
def idea_brief(
    number: IdeaArg,
    set_file: Annotated[Optional[Path], typer.Option("--set", help="Save this markdown file as the next brief version. Sections are `## Problem`, `## Who it is for`, `## Shape of a solution`, `## Scope`, `## Open questions`, `## Risks`.")] = None,
    versions: Annotated[bool, typer.Option("--versions", help="List the versions instead of the brief.")] = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Read an idea's brief or save a new version of it."""
    client = _issue_client(repo, url, home)
    if set_file is not None:
        try:
            text = set_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            fail(f"cannot read {set_file}: {e}", "mifal idea brief --help", EXIT_USAGE, code="usage")
        if not text.strip():
            fail(f"{set_file} is empty", "write the brief as markdown first", EXIT_USAGE, code="usage")
        body = {"text": text, "by": "cli"}
        if dry_run:
            dry_run_report([f"save {len(text)} characters as the next brief of idea #{number} (PUT /ideas/{number}/brief)"])
            return
        idea = _issue_call(lambda: _idea_call(lambda: client.request("PUT", f"/ideas/{number}/brief", body), number))
        if as_json:
            cli_json.emit({"ok": True, "idea": idea})
            return
        typer.echo(f"Saved brief version {idea['brief_versions']} of idea #{number}")
        return
    if versions:
        got = _issue_call(lambda: _idea_call(lambda: client.get(f"/ideas/{number}/brief/versions"), number))
        if as_json:
            cli_json.emit({"versions": got["versions"]})
            return
        _print_lines([f"v{v['version']} by {v['by']} {v['created_at']}" for v in got["versions"]] or ["No brief versions."])
        return
    idea = _issue_call(lambda: _idea_call(lambda: client.get(f"/ideas/{number}"), number))
    if as_json:
        cli_json.emit({"brief": idea["brief"], "versions": idea["brief_versions"]})
        return
    typer.echo(idea["brief"].rstrip() or "No brief yet.")


def _idea_post(number: int, tail: str, body: dict, what: str, done: str, dry_run: bool, as_json: bool, repo, url, home) -> None:
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/ideas/{number}{tail}", what, body)
    idea = _issue_call(lambda: _idea_call(lambda: client.post(f"/ideas/{number}{tail}", body), number))
    if as_json:
        cli_json.emit({"ok": True, "idea": idea})
        return
    typer.echo(done.format(n=number, m=idea["maturity"]))


@idea_app.command("close")
@doc(changes="the running server: closes the idea (kept, searchable, can be reopened)", needs="mifal serve running, an existing idea", output="one text line; --json: {schema, ok, idea{id,maturity,closed_reason}}", example="mifal idea close 7 --reason \"not now\"", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or idea")
def idea_close(
    number: IdeaArg,
    reason: Annotated[str, typer.Option("--reason", help="Why it is closed.")] = "",
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Close an idea. It stays in the list with --closed."""
    _idea_post(number, "/close", {"reason": reason}, f"close idea #{number}", "Closed idea #{n}", dry_run, as_json, repo, url, home)


@idea_app.command("reopen")
@doc(changes="the running server: reopens a closed idea (Ready when it has a brief, else Shaping)", needs="mifal serve running, an existing idea", output="one text line; --json: {schema, ok, idea{id,maturity}}", example="mifal idea reopen 7", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or idea")
def idea_reopen(number: IdeaArg, dry_run: DryRunOpt = False, as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Reopen a closed idea."""
    _idea_post(number, "/reopen", {}, f"reopen idea #{number}", "Reopened idea #{n} as {m}", dry_run, as_json, repo, url, home)


@idea_app.command("link")
@doc(changes="the running server: links the idea to a URL, a ticket or another idea", needs="mifal serve running, an existing idea", output="one text line; --json: {schema, ok, idea{id,links[{kind,target}]}}", example="mifal idea link 7 --ticket 123", exit="0 ok, 2 bad usage (not exactly one of --link, --ticket, --idea; or a bad target), 3 mifal serve not reachable, 4 no such repo or idea")
def idea_link(
    number: IdeaArg,
    link_url: Annotated[Optional[str], typer.Option("--link", help="An http(s) address.")] = None,
    ticket: Annotated[Optional[int], typer.Option("--ticket", help="A ticket number of this repo.")] = None,
    other: Annotated[Optional[int], typer.Option("--idea", help="Another idea's number.")] = None,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Link an idea to a URL, a ticket or another idea."""
    given = [(k, v) for k, v in (("url", link_url), ("ticket", ticket), ("idea", other)) if v is not None]
    if len(given) != 1:
        fail("give exactly one of --link, --ticket, --idea", "mifal idea link --help", EXIT_USAGE, code="usage")
    kind, target = given[0]
    client = _issue_client(repo, url, home)
    body = {"kind": kind, "target": str(target)}
    if dry_run:
        return _would_post(client, f"/ideas/{number}/links", f"link idea #{number} to {kind} {target}", body)
    idea = _issue_call(lambda: _idea_call(lambda: client.post(f"/ideas/{number}/links", body), number))
    if as_json:
        cli_json.emit({"ok": True, "idea": idea})
        return
    typer.echo(f"Linked idea #{number} to {kind} {target}")


@idea_app.command("triage")
@doc(changes="GitHub and the running server: opens the idea's brief as a GitHub issue (with --several: an AI split into linked issues and an umbrella), then marks the idea In work. Open questions stay open for the run to ask; all of them go on the first ticket. --dry-run never runs the AI split", needs="mifal serve running, an existing Spark, Shaping or Ready idea, GitHub configured for the repo", output="one text line per issue; --json: {schema, ok, tickets[{number,title,url}], umbrella, warnings[]}; --dry-run: the issues it would open", example="mifal idea triage 7 --dry-run", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or idea, 5 refused (the idea is In work or Closed, or GitHub failed: nothing was created, try again)")
def idea_triage(
    number: IdeaArg,
    several: Annotated[bool, typer.Option("--several", help="Split the brief into several linked tickets with an AI call (costs a few cents).")] = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Move an idea to Triage: GitHub issue(s) from the brief, images attached, a link back, open questions kept open."""
    from . import issue_client as ic

    client = _issue_client(repo, url, home)

    def refused(e: ic.ApiError) -> None:
        parsed = parse_error_line(str(e.detail))
        if parsed is not None:
            fail(parsed[0], parsed[1], EXIT_REFUSED, code=e.reason or None)
        fail(str(e.detail), "mifal idea show " + str(number), EXIT_REFUSED, code=e.reason or None)

    try:
        # --dry-run changes nothing, so it never runs the paid AI split: it previews one ticket and says what --several would do
        split = several and not dry_run
        preview = _issue_call(lambda: client.post(f"/ideas/{number}/triage/preview" + ("?split=true" if split else ""), {}))
    except ic.ApiError as e:
        if e.status == 404:
            fail(f"no idea #{number}: {e.detail}", "mifal idea list", EXIT_NOT_FOUND)
        return refused(e)
    if split and not preview["several"]:
        fail(f"cannot split idea #{number}: {preview['split_error'] or 'no split'}", f"mifal idea triage {number}", EXIT_REFUSED, code="split_failed")
    tickets = preview["several"] if split else [preview["one"]]
    questions = [{"text": q["text"], "choice": q["choice"], "answer": q["answer"], "constraint": q["constraint"], "ticket": 0} for q in preview["questions"]]
    if dry_run:
        what = ["it would split the brief into several tickets with an AI call (a few cents); the dry run does not make that call"] if several else []
        dry_run_report([f"open {len(tickets)} GitHub issue{'s' if len(tickets) != 1 else ''} from idea #{number}: " + "; ".join(t["title"] for t in tickets)]
                       + what
                       + [f"keep {sum(1 for q in questions if q['choice'] == 'ask')} of {len(questions)} open questions open for the run to ask"])
        return
    body = {"mode": "several" if several else "one", "tickets": tickets, "questions": questions}
    try:
        done = _issue_call(lambda: client.post(f"/ideas/{number}/triage", body))
    except ic.ApiError as e:
        return refused(e)
    if as_json:
        cli_json.emit({"ok": True, **done})
        return
    _print_lines([f"#{t['number']} {t['title']}" for t in done["tickets"]] + ([f"umbrella #{done['umbrella']}"] if done.get("umbrella") else []) + [f"Idea #{number} is In work"] + [f"warning: {w}" for w in done["warnings"]])


CardArg = Annotated[str, typer.Argument(metavar="CARD", help="A card id from `mifal idea suggest` (like r1-2).")]


def _surprise_refused(e) -> None:
    """A refusal of the Surprise me routes (the server's line is already `error: ... next: ...`): exit 5, or 4 for an unknown card."""
    parsed = parse_error_line(str(e.detail))
    code = EXIT_NOT_FOUND if e.status == 404 else EXIT_REFUSED
    if parsed is not None:
        fail(parsed[0], parsed[1], code, code=e.reason or None)
    fail(str(e.detail), "mifal idea suggest", code, code=e.reason or None)


def _surprise_call(fn, statuses: tuple[int, ...] = (404, 409, 502)):
    """`_issue_call` for the Surprise me routes: their refusals are already `error: ... next: ...` lines."""
    from . import issue_client as ic

    def inner():
        try:
            return fn()
        except ic.ApiError as e:
            if e.status in statuses:
                _surprise_refused(e)
            raise

    return _issue_call(inner)


def _card_lines(card: dict[str, Any]) -> list[str]:
    cost = f" ~${card['board_cost_usd']:.0f}" if card.get("board_cost_usd") else ""
    return [
        f"{card['id']} [{card['size']}] {card['title']} (risk {card['risk']}: {card['risk_reason']}) -> {card['board']}{cost}",
        f"  problem: {card['problem']}", f"  shape: {card['shape']}",
        *[f"  {k}: {x}" for k in ("good", "bad", "ugly") for x in card[k]],
        *[f"  evidence {e['kind']}: {e['label'] or e['ref']}" for e in card["evidence"]],
    ]


@idea_app.command("suggest")
@doc(changes="the running server and your Claude budget: one proposing call and one critic call (about $0.50 a round), and the round's three cards are kept for `mifal idea take`. Nothing is saved as an idea and nothing goes to GitHub. --dry-run calls nothing", needs="mifal serve running with the runtime on, a registered repo with an active board", output="text: each card with its id, size, risk, board and evidence; --json: {schema, round, cost_usd, empty, note, cards[{id,title,size,problem,shape,risk,risk_reason,good[],bad[],ugly[],board,board_cost_usd,evidence[{kind,ref,label}]}]}; --dry-run: the expected cost", example="mifal idea suggest --focus \"something for onboarding\" --json", exit="0 ok (also when there is nothing new: empty is true), 3 mifal serve not reachable, 4 no such repo, 5 refused (the runtime is off, a round is already running, or the model failed: nothing was saved)")
def idea_suggest(
    focus: Annotated[str, typer.Option("--focus", help="An optional hint, like \"something for onboarding\".")] = "",
    more: Annotated[bool, typer.Option("--more", help="Three more: never a card of the last round.")] = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Surprise me: three grounded feature ideas (small, medium, bold), each checked by a separate critic."""
    client = _issue_client(repo, url, home)
    if dry_run:
        est = _issue_call(lambda: client.get("/surprise/estimate"))
        dry_run_report([f"propose three features and have them criticised: two model calls, about ${est['cost_usd']:.2f} (POST /surprise/suggest); nothing is called now"])
        return
    got = _surprise_call(lambda: client.post("/surprise/suggest", {"focus": focus, "more": more}))
    if as_json:
        cli_json.emit({"ok": True, **got})
        return
    if got["empty"]:
        typer.echo(got["note"])
        return
    _print_lines([ln for c in got["cards"] for ln in _card_lines(c)] + [f"round {got['round']} cost ${got['cost_usd']:.2f}", "next: mifal idea take CARD [--run]"])


@idea_app.command("take")
@doc(changes="the running server: saves the card as a Spark idea (source Surprise me, the card is its first brief). With --run it also opens the GitHub issue on the card's board, starts the run at once (it skips Triage) and marks the idea In work; the merge follows the board's autonomy and the idea's open questions stay open for the run to ask. --dry-run changes nothing", needs="mifal serve running, a card from `mifal idea suggest`, and with --run GitHub configured for the repo", output="one text line; --json: {schema, ok, idea{id,maturity,ticket_number,...}, ticket{number,url,board}|null, state: saved|running|queued|held, warning}", example="mifal idea take r1-2 --run", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or card, 5 refused (the card was already used, or GitHub failed: the idea stays a Spark: take again with `--run --idea ID`, the id is in the error)")
def idea_take(
    card: CardArg,
    run: Annotated[bool, typer.Option("--run", help="Also make the GitHub issue on the card's board and start the run (Idea + run).")] = False,
    idea: Annotated[Optional[int], typer.Option("--idea", min=1, help="A retry after GitHub failed: the Spark idea the first try saved (named in the error).")] = None,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Keep a Surprise me card as an idea (Idea), or keep it and start its run (Idea + run)."""
    client = _issue_client(repo, url, home)
    path = f"/surprise/cards/{card}/take"
    if dry_run:
        return _would_post(client, path, f"save card {card} as a Spark idea" + (" and run it on its board" if run else ""), {"run": run})
    body: dict[str, Any] = {"run": run} if idea is None else {"run": run, "idea_id": idea}
    done = _surprise_call(lambda: client.post(path, body))
    if as_json:
        cli_json.emit({"ok": True, **done})
        return
    saved = done["idea"]
    if done["ticket"]:
        typer.echo(f"Idea #{saved['id']} is In work -> #{done['ticket']['number']} on {done['ticket']['board']} ({done['state']})" + (f"\nwarning: {done['warning']}" if done.get("warning") else ""))
    else:
        typer.echo(f"Saved idea {_idea_line(saved)}")


@idea_app.command("reject")
@doc(changes="the running server: saves the card as a Closed idea with your reason, so it stays searchable and is not proposed again. --dry-run changes nothing", needs="mifal serve running, a card from `mifal idea suggest`", output="one text line; --json: {schema, ok, idea{id,maturity,closed_reason}}", example="mifal idea reject r1-3 --reason \"we already tried this\"", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or card, 5 refused (the card was already used)")
def idea_reject(
    card: CardArg,
    reason: Annotated[str, typer.Option("--reason", help="Why not (optional).")] = "",
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Not this: turn a Surprise me card down (a Closed idea, never proposed again)."""
    client = _issue_client(repo, url, home)
    path = f"/surprise/cards/{card}/reject"
    if dry_run:
        return _would_post(client, path, f"save card {card} as a Closed idea", {"reason": reason})
    done = _surprise_call(lambda: client.post(path, {"reason": reason}), (404, 409))
    if as_json:
        cli_json.emit({"ok": True, **done})
        return
    typer.echo(f"Closed idea #{done['idea']['id']} ({card} will not be proposed again)")


@board_app.command("list")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text lines; --json: {schema, workflows[{meta{id,...},active_version,counts...}]}", example="mifal board list --repo owner-name", exit="0 ok, 3 mifal serve not reachable, 4 no such repo")
def board_list(as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """List the workflows of the repo, each with its active version and card counts."""
    client = _issue_client(repo, url, home)
    workflows = _issue_call(lambda: client.get("/workflows"))
    if as_json:
        _print_json(workflows, "workflows")
        return
    from .cli_style import format_workflows

    _print_lines(format_workflows(workflows, color=_color()))


@board_app.command("show")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text: the columns with their cards; --json: the board ({schema, columns[{id,title,cards[]}], ...})", example="mifal board show default --column ready", exit="0 ok, 2 pass a workflow id, 3 mifal serve not reachable, 4 no such repo or workflow")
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
            fail(f"pass a workflow id (workflows: {names})", "mifal board show WORKFLOW", 2)
        workflow = active[0]
    board = _issue_call(lambda: client.get(f"/workflows/{workflow}/board"))
    if as_json:
        _print_json(board, "board")
        return
    _print_lines(format_board(board, color=_color(), column=column))


@triage_app.command("list")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text lines; --json: the triage listing ({schema, ...} as the server answers; --all-repos: every repo)", example="mifal triage list --all-repos", exit="0 ok, 3 mifal serve not reachable, 4 no such repo")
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
        _print_json(listing, "tickets")
        return
    _print_lines(format_triage(listing, color=_color(), recent=recent, show_repo=all_repos))


@triage_app.command("set")
@doc(changes="the running server and GitHub: moves the ticket to a board with a priority and labels", needs="mifal serve running; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket, board, priority, labels[]}", example="mifal triage set 12 --board default --priority high --label bug", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def triage_set(
    number: IssueArg,
    board: Annotated[str, typer.Option("--board", "-b", help="Workflow (board) id the ticket goes to.")],
    priority: Annotated[str, typer.Option("--priority", "-p", help="low, normal or high.")] = "normal",
    label: Annotated[Optional[list[str]], typer.Option("--label", "-l", help="A label to add (repeatable).")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Triage a ticket: send it to a board with a priority and labels."""
    _refuse_for_agents("triage set")
    if priority not in ("low", "normal", "high"):
        fail("--priority must be low, normal or high", "mifal triage set --help", EXIT_USAGE)
    client = _issue_client(repo, url, home)
    body = {"board": board, "priority": priority, "labels": label or []}
    if dry_run:
        return _would_post(client, f"/triage/{number}", f"triage #{number} to the board {board}", body)
    _issue_call(lambda: client.post(f"/triage/{number}", body))
    if cli_json.active():
        cli_json.emit({"ok": True, "ticket": number, "board": board, "priority": priority, "labels": list(label or [])})
        return
    typer.echo(f"Triaged #{number} -> {board} ({priority}).")


@triage_app.command("apply")
@doc(changes="the running server and GitHub: triages the tickets with their stored suggestion", needs="mifal serve running; a person (refused inside a mifal agent)", output="text lines: applied, then the skipped; --json: {schema, ok, applied[numbers], skipped[{number,reason}]} (exit 1 when some are skipped)", example="mifal triage apply 12 13 14", exit="0 all applied, 1 some skipped, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def triage_apply(
    numbers: Annotated[list[int], typer.Argument(metavar="N...", help="Issue numbers whose stored suggestion to apply.")],
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Apply the stored suggestion (board, normal priority, no labels) of one or more tickets."""
    from .cli_style import clean

    _refuse_for_agents("triage apply")
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, "/triage/apply", f"triage {', '.join('#' + str(n) for n in numbers)} with the stored suggestion", {"numbers": numbers})
    result = _issue_call(lambda: client.post("/triage/apply", {"numbers": numbers}))
    if cli_json.active():
        cli_json.emit({"ok": not result["skipped"], "applied": result["applied"], "skipped": result["skipped"]})
        if result["skipped"]:
            raise typer.Exit(1)
        return
    typer.echo(f"Applied: {', '.join('#' + str(n) for n in result['applied']) or 'none'}.")
    for skipped in result["skipped"]:
        typer.echo(f"Skipped #{skipped['number']}: {clean(skipped['reason'])}", err=True)
    if result["skipped"]:
        raise typer.Exit(1)


@triage_app.command("undo")
@doc(changes="the running server and GitHub: undoes a triage", needs="mifal serve running, the undo window open; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, ticket}", example="mifal triage undo 12 --yes", exit="0 ok, 2 bad usage or needs --yes (no terminal), 3 mifal serve not reachable, 4 no such repo or issue, 5 refused in this state (the server answered 409)")
def triage_undo(number: IssueArg, yes: YesOpt = False, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Undo the triage of a ticket (while the undo window is open)."""
    _refuse_for_agents("triage undo")
    if not dry_run:
        confirm(f"Undo the triage of #{number}?", yes)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/triage/{number}/undo", f"undo the triage of #{number}")
    _issue_call(lambda: client.post(f"/triage/{number}/undo"))
    if cli_json.active():
        cli_json.emit({"ok": True, "ticket": number})
        return
    typer.echo(f"Undid the triage of #{number}.")


# -- mifal challenger ----------------------------------------------------------------------------

ChallengeArg = Annotated[int, typer.Argument(metavar="ID", help="Challenge id (see `mifal challenger list`).")]


def _challenger_call(fn):
    """`_issue_call`, plus: the toggle off is a refusal with its own message, and any refusal of the store is shown as the
    server wrote it (`error: ... next: ...`)."""
    from . import issue_client as ic

    try:
        return fn()
    except ic.ApiError as e:
        if e.reason == "feature_off":
            fail("the Challenger is off", "turn on mifal-1204-challenger on the Toggles page", EXIT_REFUSED, code="feature_off")
        parsed = parse_error_line(str(e.detail))
        if parsed is not None:
            code = EXIT_NOT_FOUND if e.status == 404 else EXIT_USAGE if e.status == 422 else EXIT_REFUSED
            fail(parsed[0], parsed[1], code, code=e.reason or None)
        raise


def _challenger(fn):
    return _issue_call(lambda: _challenger_call(fn))


@challenger_app.command("list")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo, the toggle mifal-1204-challenger On", output="text lines, newest first; --json: {schema, items[{id,target,kind,title,state,outcome,evidence[],cost_amount,cost_unit,fact_check{id,result,at},waiting_since,...}]}", example="mifal challenger list --state your_call", exit="0 ok, 2 bad usage (unknown target or state), 3 mifal serve not reachable, 4 no such repo, 5 the Challenger is off")
def challenger_list(
    target: Annotated[Optional[str], typer.Option("--target", help="brain, run, setup or owner.")] = None,
    state: Annotated[Optional[str], typer.Option("--state", help="new, testing, your_call, applied or closed.")] = None,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """List the Challenger's challenges, newest first."""
    from .cli_style import format_challenges

    client = _issue_client(repo, url, home)
    query = "&".join(f"{k}={v}" for k, v in (("target", target), ("state", state)) if v)
    rows = _challenger(lambda: client.get("/challenges" + (f"?{query}" if query else "")))
    if as_json:
        _print_json(rows, "items")
        return
    _print_lines(format_challenges(rows, color=_color()))


@challenger_app.command("show")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo, the toggle mifal-1204-challenger On", output="text lines: the challenge, its plain texts (in short, what you get when the look wrote one, the risk, the cost estimate), what it costs, its evidence and its events; --json: {schema, id, state, plain{summary,gain,risk}, cost_estimate{text,stored{median,low,high,n,at},real_usd,summary}, evidence[], events[], cases[], standing{value,n,since} (where a pending effect stands now), fact_check{id,result,at}, waiting_since, ...}", example="mifal challenger show 7", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or challenge, 5 the Challenger is off")
def challenger_show(number: ChallengeArg, as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Show one challenge with its evidence and everything that happened to it."""
    from .cli_style import format_challenge

    client = _issue_client(repo, url, home)
    detail = _challenger(lambda: client.get(f"/challenges/{number}"))
    if as_json:
        _print_json(detail, "challenge")
        return
    _print_lines(format_challenge(detail, color=_color()))


@challenger_app.command("accept")
@doc(changes="the running server: the cases of a card made by a rule are computed again first, and when its claim no longer holds nothing is created and the card closes itself as not_proven; otherwise a challenge in your_call becomes applied, and a card that proposes an own action runs it first (queues the note for a rewrite, retires it, or switches its filler), as your yes", needs="mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, id, state}; a claim that no longer holds: error: challenge N no longer holds: <why>. next: nothing was created; see mifal challenger show N", example="mifal challenger accept 7", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (not in your_call, the claim no longer holds, the action was refused and the card stays in your_call, or the Challenger is off)")
def challenger_accept(number: ChallengeArg, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Accept the proposal of a challenge that waits for your call. An own action is run first; when it is refused the card stays."""
    _refuse_for_agents("challenger accept")
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/challenges/{number}/accept", f"accept challenge #{number}")
    row = _challenger(lambda: client.post(f"/challenges/{number}/accept"))
    if cli_json.active():
        cli_json.emit({"ok": True, "id": number, "state": row["state"]})
        return
    typer.echo(f"Accepted challenge #{number}: {row['state']}.")


@challenger_app.command("undo")
@doc(changes="the running server: records that an applied change was taken back (an event and the score); it does not reverse the change itself (#1217)", needs="mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, id}", example="mifal challenger undo 7", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (already undone, or the Challenger is off)")
def challenger_undo(number: ChallengeArg, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Mark an applied change as undone (the offer after "did not work"). Undo the change itself by hand until #1217."""
    _refuse_for_agents("challenger undo")
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/challenges/{number}/undo", f"mark challenge #{number} as undone")
    _challenger(lambda: client.post(f"/challenges/{number}/undo"))
    if cli_json.active():
        cli_json.emit({"ok": True, "id": number})
        return
    typer.echo(f"Marked challenge #{number} as undone. The change itself is not reversed: undo it by hand.")


@challenger_app.command("dismiss")
@doc(changes="the running server: closes the challenge as dismissed; an owner card also makes a ruling", needs="mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, id, state, outcome}", example='mifal challenger dismiss 7 --reason "already decided"', exit="0 ok, 2 bad usage (no --reason), 3 mifal serve not reachable, 4 no such repo or challenge, 5 refused (already closed, or the Challenger is off)")
def challenger_dismiss(
    number: ChallengeArg,
    reason: Annotated[Optional[str], typer.Option("--reason", help="Why it is dismissed (required; an owner card keeps it as a ruling).")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Dismiss a challenge with a reason."""
    _refuse_for_agents("challenger dismiss")
    if not reason or not reason.strip():
        fail("--reason must say why", 'pass --reason "..."', EXIT_USAGE)
    client = _issue_client(repo, url, home)
    body = {"reason": reason}
    if dry_run:
        return _would_post(client, f"/challenges/{number}/dismiss", f"dismiss challenge #{number}", body)
    row = _challenger(lambda: client.post(f"/challenges/{number}/dismiss", body))
    if cli_json.active():
        cli_json.emit({"ok": True, "id": number, "state": row["state"], "outcome": row.get("outcome")})
        return
    typer.echo(f"Dismissed challenge #{number}.")


RequestArg = Annotated[int, typer.Argument(metavar="REQUEST", help="Request id (see `mifal challenger show ID`).")]


def _answer_request(number: int, request_id: int, allow: bool, dry_run: bool, repo: str | None, url: str | None, home: str | None) -> None:
    verb = "allow" if allow else "deny"
    _refuse_for_agents(f"challenger {verb}")
    client = _issue_client(repo, url, home)
    path = f"/challenges/{number}/requests/{request_id}/answer"
    body = {"answer": verb}
    if dry_run:
        return _would_post(client, path, f"{verb} request {request_id} of challenge #{number}", body)
    out = _challenger(lambda: client.post(path, body))
    if cli_json.active():
        cli_json.emit({"ok": True, "id": number, "request": request_id, "state": out["request"]["state"], "open_requests": out["open_requests"], "second_look": (out.get("second_look") or {}).get("outcome")})
        return
    second = out.get("second_look")
    tail = f" A second look ran: {second['outcome']}." if second else (f" {out['open_requests']} still open." if out["open_requests"] else "")
    typer.echo(f"Request {request_id} of challenge #{number}: {out['request']['state']}.{tail}")


@challenger_app.command("allow")
@doc(changes="the running server: allows one request of a look (a web page or more budget); after the last open request is answered, one second look runs on the same run and updates the card, and it costs money", needs="mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, id, request, state, open_requests, second_look}", example="mifal challenger allow 7 2", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, challenge or request, 5 refused (answered already, the weekly cap is used up, or the Challenger is off)")
def challenger_allow(number: ChallengeArg, request_id: RequestArg, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Allow one thing a look asked for (one web page, or more budget for the second look)."""
    _answer_request(number, request_id, True, dry_run, repo, url, home)


@challenger_app.command("deny")
@doc(changes="the running server: denies one request of a look; when all requests of the card are denied nothing runs", needs="mifal serve running, the toggle mifal-1204-challenger On; a person (refused inside a mifal agent)", output="one text line; --json: {schema, ok, id, request, state, open_requests, second_look}", example="mifal challenger deny 7 2", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, challenge or request, 5 refused (answered already, or the Challenger is off)")
def challenger_deny(number: ChallengeArg, request_id: RequestArg, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Deny one thing a look asked for."""
    _answer_request(number, request_id, False, dry_run, repo, url, home)


# -- mifal lab -----------------------------------------------------------------------------------

LabArg = Annotated[int, typer.Argument(metavar="ID", help="Experiment id (see `mifal lab list`).")]
LAB_NEEDS = "mifal serve running, a registered repo, the toggle mifal-1384-lab On"
LAB_NEEDS_PERSON = LAB_NEEDS + "; a person (refused inside a mifal agent)"
LAB_OFF = ("the Lab is off", "turn on mifal-1384-lab on the Toggles page")


def _lab_call(fn):
    """`_issue_call`, plus: the toggle off is a refusal with its own message, and a refusal of the store is shown as the
    server wrote it (`error: ... next: ...`)."""
    from . import issue_client as ic

    try:
        return fn()
    except ic.ApiError as e:
        if e.reason == "feature_off":
            fail(*LAB_OFF, EXIT_REFUSED, code="feature_off")
        parsed = parse_error_line(str(e.detail))
        if parsed is not None:
            # 500 and above: the server could not do it (a missing browser, a time limit); that is a failure, not a refusal
            code = EXIT_NOT_FOUND if e.status == 404 else EXIT_USAGE if e.status == 422 else EXIT_FAILED if e.status >= 500 else EXIT_REFUSED
            fail(parsed[0], parsed[1], code, code=e.reason or None)
        raise


def _no_wait_warning() -> str:
    from . import lab as lab_mod

    return lab_mod.NO_WAIT_WARNING


def _lab(fn):
    return _issue_call(lambda: _lab_call(fn))


def _lab_local_gate(home: Path | None) -> None:
    """For what never calls the server (`--template`, `--dry-run`): the same refusal when the toggle is off."""
    from . import lab as lab_mod

    if not lab_mod.enabled(_open_home(home)):
        fail(*LAB_OFF, EXIT_REFUSED, code="feature_off")


def _lab_body(file: Path | None) -> dict[str, Any]:
    import yaml

    if file is None or not file.is_file():
        fail(f"no such file: {file}", "mifal lab new --template > experiment.yaml", EXIT_USAGE)
    try:
        body = yaml.safe_load(file.read_text())
    except (OSError, yaml.YAMLError) as e:
        fail(f"{file} is not valid YAML: {e}".splitlines()[0], "mifal lab new --template shows the shape", EXIT_USAGE)
    if not isinstance(body, dict):
        fail(f"{file} must hold one object of fields", "mifal lab new --template shows the shape", EXIT_USAGE)
    _lab_read_files(body, file)
    return body


def _lab_read_files(body: dict[str, Any], file: Path) -> None:
    """A side of the instructions may be `{file: path}`: the CLI reads the file (a relative path is relative to the experiment file)
    and sends `{text, name}`. The server never reads a path it is given."""
    def read(where: str, ref: Any, what: str) -> tuple[str, str]:
        path = Path(str(ref)).expanduser()
        path = path if path.is_absolute() else file.parent / path
        try:
            return path.read_text(encoding="utf-8"), path.name
        except (OSError, UnicodeDecodeError) as e:
            fail(f"{where} {path} cannot be read: {type(e).__name__}", f"give the path of a text file with {what}", EXIT_USAGE)

    own = body.get("own")  # #1465: the score script (and a command) may be a file; the server stores its text, and the file is never read again
    if isinstance(own, dict) and isinstance(own.get("score"), dict) and "file" in own["score"]:
        own["score"] = read("own.score.file", own["score"]["file"], "the score script")[0]
    change = body.get("change")
    if not isinstance(change, dict):
        return
    for name in ("a", "b"):
        side = change.get(name)
        if not isinstance(side, dict) or "file" not in side:
            continue
        if change.get("field") == "own_command":
            change[name] = read(f"change.{name}.file", side["file"], "the command")[0]
            continue
        text, fname = read(f"change.{name}.file", side["file"], "the Planner's instructions")
        change[name] = {"text": text, "name": fname}


def _lab_done(row: dict[str, Any], verb: str) -> None:
    if cli_json.active():
        cli_json.emit({"ok": True, "id": row["id"], "state": row["state"], "version": row["version"], "no_wait": bool(row.get("no_wait")), **({"warnings": row["warnings"]} if "warnings" in row else {})})
        return
    typer.echo(f"{verb} experiment #{row['id']}: {row['state']}.")
    for w in row.get("warnings") or []:
        typer.echo(f"warning: {w}", err=True)


@lab_app.command("list")
@doc(changes="nothing (read-only)", needs=LAB_NEEDS, output="text lines, newest first (a paused experiment says why; one that does not wait for tickets says so), then the count of experiments; --json: {schema, items[{id,mode,state,pause_code,pause_reason,no_wait,question,verdict,replication,...}], count{counted,with_difference,expected_false,text}}", example="mifal lab list --state counted", exit="0 ok, 2 bad usage (unknown state), 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off")
def lab_list(
    state: Annotated[Optional[str], typer.Option("--state", help="draft, waiting, running, paused, counted, decided or stopped.")] = None,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """List the Lab's experiments, newest first, with how many Trials (confirmatory research) were counted and how many false results to expect."""
    from .cli_style import format_lab_list

    client = _issue_client(repo, url, home)
    data = _lab(lambda: client.get("/lab/experiments" + (f"?state={state}" if state else "")))
    if as_json:
        _print_json(data)
        return
    _print_lines(format_lab_list(data, color=_color()))


@lab_app.command("bench")
@doc(changes="nothing (read-only)", needs=LAB_NEEDS, output="text lines: how many runs can be replayed, the pool by size and area, how often tickets were used, and why other runs cannot be used (one sentence per reason); --json: {schema, runs, usable, groups[{size,area,tickets,unused,explore,trial}], uses[{times,tickets}], left_out[{reason,text,runs}]}", example="mifal lab bench --json", exit="0 ok, 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off")
def lab_bench(as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Show which old tickets a Planner Trial can replay (the pool), how often they were used, and why other runs cannot be used."""
    from .cli_style import format_lab_bench

    client = _issue_client(repo, url, home)
    data = _lab(lambda: client.get("/lab/bench"))
    if as_json:
        _print_json(data)
        return
    _print_lines(format_lab_bench(data, color=_color()))


@lab_app.command("blocks")
@doc(changes="nothing (read-only)", needs=LAB_NEEDS, output="text lines: what can be replayed (steps), what can be different between the two sides (changes, with their values) and what can be counted (measures, with unit, direction and what each does not say); --json: {schema, steps[{id,name,sentence}], changes[{id,step,name,sentence,type (choice|number|text|on_off),values[{value,label}],open,combines[]}], measures[{id,name,unit,direction (higher|lower),step,sentence,spread|null,limit_note}]}", example="mifal lab blocks --json", exit="0 ok, 3 mifal serve not reachable, 4 no such repo, 5 the Lab is off")
def lab_blocks(as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """List the blocks a Lab experiment is made of: what can be replayed, what can be changed and what can be counted. Use their ids in a plan."""
    from .cli_lab_trial import format_blocks

    client = _issue_client(repo, url, home)
    data = _lab(lambda: client.get("/lab/blocks"))
    if as_json:
        _print_json(data)
        return
    _print_lines(format_blocks(data, color=_color()))


@lab_app.command("show")
@doc(changes="nothing (read-only)", needs=LAB_NEEDS, output="text lines (a bring-your-own test, step own, prints both commands and the score script in full with their newlines, the cases and the commit, and --ticket N shows both commands of one case: score, exit code, time, error, stdout, stderr; in --json its detail has own{commit,cases,score,unit,better,time_limit_s,checked[]} and the case has {ticket,case,first,left_out,a{exit_code,score,error,stdout,stderr,seconds,files[]},b{...}}; --instructions: the two instruction texts, each under its label; --json: {schema, id, a{label,source,text}, b{label,source,text}}): the record with the scientific word next to the plain one, the state with its reason (paused: ticket #12 is running), \"does not wait for tickets\" when that option is on, the money used, held and left, the jobs done and open, for a draft or a plan waiting for approval the chance that its plan finds a real difference of the smallest size (power), earlier experiments on the same step and change, replications and events. A Trial of the Planner adds: the estimate before approval (dollars and hours, and whether it comes from past steps or the price ratio), the counts while it runs (never a result before a look), and when it ended the verdict with its reason, \"better on 17, worse on 8, equal on 5 of 30\" (better means side B), the mean difference with its range, cost and time per side, tickets left out, one row per ticket, and always the limit of the measure; --ticket N shows both plans of one ticket once the Trial has ended; an Explore prints how it ended, its report (the first line is always \"This is exploration. Nothing here is proven.\"; a number that no cited file holds is marked \"not found in the files\"), its drafts of Trials (the draft's number, or the reason it is only text), what it asked for (shown, never granted) and where its patch is; --patch prints the patch of an Explore (--json: {schema, id, patch_text}); --json: {schema, id, state, pause_code, pause_reason, no_wait, mode, question, h1, h0, change, verdict, replication, plan_hash, self_check, budget{limit_usd,spent_usd,held_usd,left_usd,by_billing{api,subscription}}, jobs{open,running,done,failed,items[{key,title,status,max_usd,cost_usd,billing,error,attempts}]}, events[], earlier[], replications[], power (0 to 1, or null when it does not apply), estimate{usd,hours,sides{a,b},text}, progress{tickets,counted,left_out,to_come}, limit_note, measure{id,name,unit,direction (higher|lower)}|null (the main measure: its unit, and which direction is better; mean_difference and the rows are in that unit), result{verdict,reason,counts{n,b_better,a_better,equal,text},mean_difference,low,high,sides{a,b} (mean_measure when the measure is not file match),left_out[],rows[],limit_note}, ticket_rows[{ticket,title,a,b,outcome,left_out}]|null (counted, decided and stopped Trials; null before the end), stopped_sides{a,b}|null (the averages of a stopped Trial), patch_text|null (an Explore), an Explore's result{report,end_reason,drafts[{ok,text,reason,id}],needs[],patch{path,lines}|null,refused_calls,left_out[{path,why}],files[],numbers_not_found,sessions,hours,commit,runs[]} (verdict is null), ...}; with --ticket: {schema, ticket, first, left_out, merged_files[], a{model,effort,plan_md,files[],hit[],file_match,recall,precision,cost_usd,minutes,turns,questions,refused_calls,error,value (only when the measure is not file match)}, b{...}}", example="mifal lab show 3", exit="0 ok, 2 --instructions on an experiment that does not change the instructions, or --patch on one that left no patch, 3 mifal serve not reachable, 4 no such repo, experiment or ticket, 5 the Lab is off, or the Trial has not ended (--ticket)")
def lab_show(
    number: LabArg,
    ticket: Annotated[Optional[int], typer.Option("--ticket", help="Show both plans of this old ticket (a Trial of the Planner that has ended).")] = None,
    instructions: Annotated[bool, typer.Option("--instructions", help="Print the text of the Planner's instructions of both sides (a plan that changes the instructions).")] = False,
    patch: Annotated[bool, typer.Option("--patch", help="Print the patch an Explore left (it is only shown; mifal never applies it).")] = False,
    as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None,
) -> None:
    """Show one experiment: its plan, what is known before it, its state and what happened to it."""
    from .cli_lab_explore import patch_lines
    from .cli_lab_trial import format_instructions, format_ticket, instructions_of
    from .cli_style import format_lab, lab_power

    client = _issue_client(repo, url, home)
    if instructions:
        texts = instructions_of(_lab(lambda: client.get(f"/lab/experiments/{number}")))
        if texts is None:
            fail(f"experiment {number} does not change the Planner's instructions", f"mifal lab show {number}", EXIT_USAGE)
        if as_json:
            _print_json({"id": number, **texts})
            return
        _print_lines(format_instructions(texts, color=_color()))
        return
    if ticket is not None:
        plans = _lab(lambda: client.get(f"/lab/experiments/{number}/tickets/{ticket}"))
        if as_json:
            _print_json(plans)
            return
        if "case" in plans and plans["case"] is not None:  # #1465: a case of a bring-your-own test
            from .cli_lab_trial import format_case

            _print_lines(format_case(plans, color=_color()))
            return
        has_value = any(isinstance(plans.get(k), dict) and plans[k].get("value") is not None for k in ("a", "b"))
        measure = _lab(lambda: client.get(f"/lab/experiments/{number}")).get("measure") if has_value else None  # the unit of a measure that is not file match
        _print_lines(format_ticket(plans, color=_color(), measure=measure))
        return
    data = _lab(lambda: client.get(f"/lab/experiments/{number}"))
    if patch:
        lines = patch_lines(data)
        if lines is None:
            fail(f"experiment {number} left no patch", f"mifal lab show {number}", EXIT_USAGE)
        if as_json:
            _print_json({"id": number, "patch_text": data["patch_text"]})
            return
        _print_lines(lines)
        return
    if as_json:
        _print_json({**data, "power": lab_power(data)})
        return
    _print_lines(format_lab(data, color=_color()))


class _OptionalTemplate(AgentCommand):
    """`--template` alone prints the example; `--template NAME` makes a draft. Click has no option with an optional value, so a
    bare `--template` (last, or followed by another option) gets the word `print` here."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        out = list(args)
        for i, a in enumerate(out):
            if a == "--template" and (i + 1 == len(out) or out[i + 1].startswith("-")):
                out.insert(i + 1, "print")
                break
        return super().parse_args(ctx, out)


@lab_app.command("new", cls=_OptionalTemplate)
@doc(changes="the running server: a new draft in the repo database (it runs nothing); with --replicates, a draft with the plan of a counted Trial; with --template same-against-same, the self-check draft (two equal sides, 20 tickets, $60); the commit of a bring-your-own test (step: own) is written as a full hash when the draft is saved", needs=LAB_NEEDS, output="one text line; a bare --template prints a commented YAML file; --template own prints the working example of a bring-your-own test (two commands, a score script, the cases; it needs nothing but the box); --json: {schema, ok, id, state, version}", example="mifal lab new --template > experiment.yaml && mifal lab new --file experiment.yaml", exit="0 ok, 2 bad usage or a value the Lab refuses (a budget over 100, two changes, two equal sides), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (the Lab is off, or the original is not a counted Trial)")
def lab_new(
    file: Annotated[Optional[Path], typer.Option("--file", "-f", help="A YAML file with the fields (see --template).")] = None,
    template: Annotated[Optional[str], typer.Option("--template", metavar="[NAME]", help="Alone: print a commented example (the Planner on Sonnet against Opus, both at high effort). With `own`: print the example of a bring-your-own test. With `same-against-same`: make the self-check draft, a Trial with two equal sides that should end with \"no difference seen\".")] = None,
    replicates: Annotated[Optional[int], typer.Option("--replicates", help="Repeat a counted Trial on other tickets (a replication, same plan, own approval and budget).")] = None,
    budget: Annotated[Optional[float], typer.Option("--budget", help="With --replicates: the budget in dollars (default: the original's). With --template same-against-same: default $60.")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Start a draft from a YAML file or a replication of a counted Trial. A draft is saved even when it is not complete yet."""
    from . import lab as lab_mod

    if template in ("print", "own"):  # #1465: `--template own` prints the example of a bring-your-own test
        _lab_local_gate(home)
        text = lab_mod.template_own() if template == "own" else lab_mod.template()
        if cli_json.active():
            cli_json.emit({"template": text})
            return
        typer.echo(text, nl=False)
        return
    if template is not None and template != lab_mod.SELF_CHECK_TEMPLATE:
        fail(f"unknown template {template!r}", f"use mifal lab new --template {lab_mod.SELF_CHECK_TEMPLATE}, --template own, or --template alone to print the example", EXIT_USAGE)
    if template is not None and (file is not None or replicates is not None):
        fail("--template goes alone", "give one of --file, --template NAME or --replicates", EXIT_USAGE)
    if template is None and (file is None) == (replicates is None):
        fail("give exactly one of --file, --template or --replicates", "mifal lab new --template", EXIT_USAGE)
    if budget is not None and replicates is None and template is None:
        fail("--budget goes with --replicates or --template same-against-same", "put budget_usd in the file instead", EXIT_USAGE)
    if template is not None:
        body: dict[str, Any] = {"template": template, **({"budget_usd": budget} if budget is not None else {})}
    else:
        body = _lab_body(file) if file is not None else {"replicates": replicates, **({"budget_usd": budget} if budget is not None else {})}
    if dry_run:
        _lab_local_gate(home)
        client = _issue_client(repo, url, home)
        return _would_post(client, "/lab/experiments", "create an experiment draft", body)
    client = _issue_client(repo, url, home)
    row = _lab(lambda: client.post("/lab/experiments", body))
    _lab_done(row, "Created")


@lab_app.command("check")
@doc(
    changes="the running server and Docker: runs ONE case of a draft bring-your-own test on both sides in the box (no network, no login), in random order, and shows both outputs and both scores. It gives no verdict, calls no model and spends no money. Nothing is approved. A case of a list of names is then not used in the Trial (the Trial needs 10 cases without it); with \"repeat N times\" an extra case runs and nothing is used up. --dry-run runs nothing",
    needs=LAB_NEEDS_PERSON + "; Docker running; the experiment is a draft with step: own",
    output="text: the case, which side ran first, then for each side the score, the exit code, the time, an error when it has no score (the command failed or ran out of time, its output was left out, the score was not one number), the end of stdout and stderr and the output files; --json: {schema, id, case, first (a|b), excluded, a{exit_code,score,error,stdout,stderr,seconds,files[]}, b{...}} (no verdict)",
    example="mifal lab check 7",
    exit="0 ok (also when a command failed: its error is in the answer), 2 the experiment is not a bring-your-own test, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (the Lab is off, not a draft, another check or job is running, Docker is not running, or inside a mifal agent)",
)
def lab_check(number: LabArg, as_json: JsonOpt = False, dry_run: DryRunOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Try one case of a draft bring-your-own test on both sides in the box, before anything is approved."""
    from .cli_lab_trial import format_check

    client = _issue_client(repo, url, home)
    if dry_run:
        _lab_local_gate(home)
        return _would_post(client, f"/lab/experiments/{number}/check", f"run one case of experiment {number} on both sides in the box (no verdict, no money)")
    _refuse_for_agents("check", "lab")
    row = _lab(lambda: client.get(f"/lab/experiments/{number}"))
    own = row.get("own")
    if row.get("step") != "own" or not isinstance(own, dict):
        fail(f"experiment {number} is not a bring-your-own test", f"mifal lab show {number}", EXIT_USAGE)
    limit = int(own.get("time_limit_s") or 120)
    data = _lab(lambda: client.post_slow(f"/lab/experiments/{number}/check", 4 * limit + 600))  # two sides, each with two boxes and the score
    if as_json:
        _print_json(data)
        return
    _print_lines(format_check(data, color=_color()))


#: `mifal lab ask` polls the question this often and gives up (and cancels it) after the deadline
LAB_ASK_POLL_S = 1.0
LAB_ASK_DEADLINE_S = 300.0


def _lab_ask_wait(client, first: dict[str, Any]) -> dict[str, Any]:
    """Poll a question until it is no longer running. After the deadline, or on Ctrl-C, the question is cancelled. Tests replace this."""
    import time

    ask_id, end = first["id"], time.monotonic() + LAB_ASK_DEADLINE_S
    ask = first
    try:
        while ask["state"] == "running":
            if time.monotonic() > end:
                _lab_ask_cancel(client, ask_id)
                fail("the question took more than 5 minutes and was cancelled", "ask again, or ask something smaller", EXIT_FAILED, code="timeout")
            time.sleep(LAB_ASK_POLL_S)
            ask = _lab(lambda: client.get(f"/lab/ask/{ask_id}"))
    except KeyboardInterrupt:
        _lab_ask_cancel(client, ask_id)
        fail("interrupted: the question was cancelled", "ask again when you are ready; part of the $0.50 may be spent", EXIT_INTERRUPTED)
    return ask


def _lab_ask_cancel(client, ask_id: str) -> None:
    try:
        _lab(lambda: client.post(f"/lab/ask/{ask_id}/cancel"))
    except typer.Exit:
        raise
    except Exception as e:  # noqa: BLE001 - the cancel is best effort; the question ends by itself within its own limits
        typer.echo(f"warning: could not cancel the question: {e}", err=True)


@lab_app.command("ask")
@doc(changes="the running server and your Claude budget: one agent without tools drafts a Trial from your question, for at most $0.50 (shown, and in no experiment's budget). Nothing is saved, submitted or approved; with --save the checked plan is saved as a draft. --dry-run calls nothing", needs=LAB_NEEDS_PERSON, output="text: the answer (a draft with a reason for each part, the nearest test and a ticket text for a missing block, or why it cannot be tested), what it costs, the chance of finding the difference, the Trials so far, an earlier experiment with the same blocks, the cost of the question; --json: {schema, ok, id, state, question, cost_usd, max_usd, result{answer (draft|missing_block|cannot_test), plan{...}|null, sides{a,b}|null, why{blocks,h1,h0,min_difference,tickets,budget}, before{estimate,budget_usd,power,power_text,count,trials_text,earlier}|null, warnings[], missing{block,why}|null, ticket{title,body}|null, reason, explore_note}, saved{id,state}|null}; --dry-run: what would be sent", example="mifal lab ask \"do brain notes help the Planner?\" --json", exit="0 an answer (a draft, a missing block or a question that cannot be tested), 1 the model failed, the draft was refused twice, or the cost limit was reached, 2 bad usage (empty or too long question), 3 mifal serve not reachable, 4 no such repo, 5 refused (the Lab is off, the usage limit, another question is running, or inside a mifal agent), 130 interrupted (the question is cancelled)")
def lab_ask(
    question: Annotated[str, typer.Argument(help="What you want to find out, in plain words, for example \"do brain notes help the Planner?\".")],
    save: Annotated[bool, typer.Option("--save", help="Save the checked plan as a draft (a draft only: it is not sent for approval).")] = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Ask in plain words: an agent drafts the test, or says which block is missing, or why it cannot be tested. It writes a draft only."""
    from .cli_lab_ask import format_ask

    text = question.strip()
    if not text:
        fail("the question is empty", "write what you want to find out, for example mifal lab ask \"do brain notes help the Planner?\"", EXIT_USAGE)
    if len(text) > 1000:
        fail(f"the question is {len(text)} characters long; at most 1000 are allowed", "make it shorter", EXIT_USAGE)
    if dry_run:
        _lab_local_gate(home)
        client = _issue_client(repo, url, home)
        return _would_post(client, "/lab/ask", "ask the Lab (an agent without tools drafts a Trial; at most $0.50, in no experiment's budget)", {"question": text})
    _refuse_for_agents("ask", "lab")
    client = _issue_client(repo, url, home)
    first = _lab(lambda: client.post("/lab/ask", {"question": text}))
    ask = _lab_ask_wait(client, first)
    if ask["state"] != "done":
        parsed = parse_error_line(ask.get("error") or "")
        what, next_ = parsed if parsed else (f"the question ended {ask['state']}", "ask again")
        code = ask.get("code") or ask["state"]
        fail(what, next_, EXIT_REFUSED if code == "usage_limit" else EXIT_FAILED, code=code)
    saved = None
    result = ask["result"]
    if save and result["answer"] == "draft":
        row = _lab(lambda: client.post("/lab/experiments", result["plan"]))
        saved = {"id": row["id"], "state": row["state"]}
    if cli_json.active():
        # an `error` key means a failure to every reader of --json, and an answer has none
        cli_json.emit({"ok": True, **{k: v for k, v in ask.items() if k != "error"}, "saved": saved})
        return
    from urllib.parse import quote

    page = f"{client.base}/r/{quote(client.repo, safe='')}/lab/new?ask={ask['id']}"
    _print_lines(format_ask(ask, saved, page, color=_color()))
    if save and saved is None:
        typer.echo("note: nothing was saved: only a draft can be saved, and this answer is not one.", err=True)


@lab_app.command("edit")
@doc(changes="the running server: changes a draft from a YAML file (--file), submits it for approval (--submit), or makes a new draft of a locked experiment (--new-version); a locked plan never changes", needs=LAB_NEEDS, output="one text line; --json: {schema, ok, id, state, version}", example="mifal lab edit 3 --submit", exit="0 ok, 2 bad usage or a value the Lab refuses (a draft that is not complete lists every missing field), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not a draft, the Lab is off)")
def lab_edit(
    number: LabArg,
    file: Annotated[Optional[Path], typer.Option("--file", "-f", help="A YAML file with the fields to change (draft only).")] = None,
    submit: Annotated[bool, typer.Option("--submit", help="Send the complete draft to the owner for approval (the plan is locked then: pre-registration).")] = False,
    new_version: Annotated[bool, typer.Option("--new-version", help="Make a new draft with the next version of a locked experiment; the old one stays as it was.")] = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Change a draft, submit it, or make a new version. After approval no plan field can change."""
    if [file is not None, submit, new_version].count(True) != 1:
        fail("give exactly one of --file, --submit or --new-version", f"mifal lab edit {number} --submit", EXIT_USAGE)
    body = _lab_body(file) if file is not None else None
    if dry_run:
        _lab_local_gate(home)
        client = _issue_client(repo, url, home)
        if body is not None:
            from .cli_safe import dry_run_report as _report
            import json as _json

            return _report([f"change draft #{number} (PATCH /lab/experiments/{number} {_json.dumps(body, ensure_ascii=False)})"])
        path = f"/lab/experiments/{number}/" + ("submit" if submit else "new-version")
        return _would_post(client, path, f"{'submit' if submit else 'make a new version of'} experiment #{number}")
    client = _issue_client(repo, url, home)
    if body is not None:
        row = _lab(lambda: client.request("PATCH", f"/lab/experiments/{number}", body))
        return _lab_done(row, "Changed")
    if submit:
        return _lab_done(_lab(lambda: client.post(f"/lab/experiments/{number}/submit")), "Submitted")
    _lab_done(_lab(lambda: client.post(f"/lab/experiments/{number}/new-version")), "Created a new version as")


#: the CLI waits longer than the server's two limits together (a wait for another PDF, then its own), see lab_pdf.py
LAB_PDF_WAIT_S = 130


@lab_app.command("pdf")
@doc(changes="a file on this machine (the server stores nothing and calls no model): the page of one experiment as an A4 PDF, always light, all five stages open, the same file as the button \"Export to PDF\" on the page; without an option it writes experiment-<N>.pdf into .mifal/experiments in the folder of the experiment's repo (mifal creates it with a .gitignore of *, so git never sees it); --dir FOLDER writes there instead (created when missing, no .gitignore), the setting lab.pdf_dir is the default folder (a relative path counts from the repo's folder), --output FILE names the file; the order is --output, --dir, the setting, the default; a file that exists is not replaced without --force; --open opens the file in the computer's viewer", needs=LAB_NEEDS + ", Chromium installed (python -m playwright install chromium) and the web UI built; without --dir or --output the repo's folder on this machine", output="one text line: the path; --json: {schema, ok, id, path, bytes, warnings[] (only when --open could not open it)}; --dry-run: what would be written, and asks no server, creates no folder", example="mifal lab pdf 3 --dir ~/Desktop --open", exit="0 ok (a warning from --open does not change it), 1 failed (Chromium missing, the page could not be printed, the PDF took longer than 60 seconds, the file or folder could not be written), 2 bad usage (--output with --dir, the output is a folder, its folder is missing, or the --dir folder is a file), 3 mifal serve not reachable, 4 no such repo or experiment, or the repo's folder is not on this machine (pass --dir), 5 refused (the file exists and there is no --force, another PDF is still being made, or the Lab is off)")
def lab_pdf(
    number: LabArg,
    output: Annotated[Optional[Path], typer.Option("--output", "-o", help="The file to write (wins over --dir and the setting).")] = None,
    dir: Annotated[Optional[Path], typer.Option("--dir", help="The folder to write experiment-<ID>.pdf into (created when missing; a relative path counts from the current folder). Default: .mifal/experiments in the repo's folder, or the setting lab.pdf_dir. Files outside .mifal can be committed.")] = None,
    open_: Annotated[bool, typer.Option("--open", help="Open the PDF in the computer's viewer after it is written.")] = False,
    force: Annotated[bool, typer.Option("--force", help="Replace the file when it exists.")] = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Write one experiment as a PDF: the page of the Lab as it is now, light, with every stage open."""
    if output is not None and dir is not None:
        fail("--output and --dir cannot be used together", "pass one of them", EXIT_USAGE, code="usage")
    if dry_run:
        _lab_local_gate(home)
    client = _issue_client(repo, url, home) if output is None and dir is None else None
    repo_dir, setting = None, ""
    if client is not None:
        h = _open_home(home)
        repo_dir = cli_lab_pdf.repo_folder(h, client.repo)
        setting = load_global_settings(h).lab.pdf_dir
    target = cli_lab_pdf.plan(number, output, dir, force, repo_dir, setting)
    if dry_run:
        return dry_run_report([f"write experiment #{number} as a PDF to {target.path} (GET /lab/experiments/{number}/pdf)"])
    if client is None:
        client = _issue_client(repo, url, home)
    data = _lab(lambda: client.get_bytes(f"/lab/experiments/{number}/pdf", LAB_PDF_WAIT_S))
    if not data.startswith(b"%PDF"):
        fail("the server did not send a PDF", "mifal doctor", EXIT_FAILED, code="pdf_failed")
    cli_lab_pdf.write(target, data, force)
    warnings = [w] if open_ and (w := cli_lab_pdf.open_file(target.path)) else []
    if cli_json.active():
        cli_json.emit({"ok": True, "id": number, "path": str(target.path), "bytes": len(data), **({"warnings": warnings} if warnings else {})})
        return
    typer.echo(str(target.path))
    for w in warnings:
        typer.echo(f"warning: {w}", err=True)


@lab_app.command("approve")
@doc(changes="the running server: a waiting experiment starts and its plan is locked for good (plan_hash); it needs a runner for its mode and step; with --no-wait it also does not wait for tickets (not part of the plan)", needs=LAB_NEEDS_PERSON, output="one text line, with --no-wait the warning on stderr; --json: {schema, ok, id, state, version, no_wait, warnings[]}", example="mifal lab approve 3 --no-wait", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not waiting, not complete, no runner yet, an agent, or the Lab is off)")
def lab_approve(
    number: LabArg,
    no_wait: Annotated[bool, typer.Option("--no-wait", help="Run this experiment without waiting for tickets (still waits for the usage limit, the hours, other experiments and the budget).")] = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Approve a waiting experiment: it starts and its plan is locked (pre-registration). A draft must be submitted first."""
    _refuse_for_agents("approve", "lab")
    if dry_run:
        _lab_local_gate(home)
    client = _issue_client(repo, url, home)
    body = {"no_wait": True} if no_wait else None
    if dry_run:
        return _would_post(client, f"/lab/experiments/{number}/approve", f"approve experiment #{number} and lock its plan", body, _no_wait_warning() if no_wait else None)
    row = _lab(lambda: client.post(f"/lab/experiments/{number}/approve", body))
    if no_wait:
        row["warnings"] = [_no_wait_warning()]
    _lab_done(row, "Approved")


@lab_app.command("no-wait")
@doc(changes="the running server: a running or paused experiment stops waiting for tickets (or, with --off, waits again), from its next job on; a paused one goes on at the next look of the loop; the plan and plan_hash do not change", needs=LAB_NEEDS_PERSON, output="one text line, with the switch on the warning on stderr; --json: {schema, ok, id, state, version, no_wait, warnings[]}", example="mifal lab no-wait 3", exit="0 ok, 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (a draft, waiting or ended experiment, an agent, or the Lab is off)")
def lab_no_wait(
    number: LabArg,
    off: Annotated[bool, typer.Option("--off", help="Go back to waiting for tickets.")] = False,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Let a running or paused experiment go on without waiting for tickets, or (--off) wait for them again."""
    _refuse_for_agents("no-wait", "lab")
    if dry_run:
        _lab_local_gate(home)
    client = _issue_client(repo, url, home)
    path, body = f"/lab/experiments/{number}/no-wait", {"on": not off}
    if dry_run:
        what = f"make experiment #{number} wait for tickets again" if off else f"let experiment #{number} run without waiting for tickets"
        return _would_post(client, path, what, body, None if off else _no_wait_warning())
    row = _lab(lambda: client.post(path, body))
    if not off:
        row["warnings"] = [_no_wait_warning()]
    _lab_done(row, "Changed")


@lab_app.command("stop")
@doc(changes="the running server: a waiting, running or paused experiment is stopped for good, with the reason kept", needs=LAB_NEEDS_PERSON, output="one text line; --json: {schema, ok, id, state, version}", example='mifal lab stop 3 --reason "too costly"', exit="0 ok, 2 bad usage (no --reason), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (a draft, counted, decided or stopped one, an agent, or the Lab is off)")
def lab_stop(
    number: LabArg,
    reason: Annotated[Optional[str], typer.Option("--reason", help="Why it stops (required).")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Stop an experiment with a reason."""
    _refuse_for_agents("stop", "lab")
    if not reason or not reason.strip():
        fail("--reason must say why", 'pass --reason "..."', EXIT_USAGE)
    if dry_run:
        _lab_local_gate(home)
    client = _issue_client(repo, url, home)
    if dry_run:
        return _would_post(client, f"/lab/experiments/{number}/stop", f"stop experiment #{number}", {"reason": reason})
    _lab_done(_lab(lambda: client.post(f"/lab/experiments/{number}/stop", {"reason": reason})), "Stopped")


@lab_app.command("decide")
@doc(changes="the running server: a counted experiment is decided (adopted, rejected or new_experiment) with a note; adopting a clear Trial that no replication confirmed prints a warning and still works", needs=LAB_NEEDS_PERSON, output="one text line, the warnings on stderr; --json: {schema, ok, id, state, version, warnings[]}", example='mifal lab decide 3 adopted --note "worth the cost"', exit="0 ok, 2 bad usage (unknown decision, no --note), 3 mifal serve not reachable, 4 no such repo or experiment, 5 refused (not counted, an agent, or the Lab is off)")
def lab_decide(
    number: LabArg,
    decision: Annotated[str, typer.Argument(help="adopted, rejected or new_experiment.")],
    note: Annotated[Optional[str], typer.Option("--note", help="Why (required).")] = None,
    dry_run: DryRunOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Decide what to do with a counted experiment. A clear Trial is best confirmed by a replication (repeat on other tickets)."""
    _refuse_for_agents("decide", "lab")
    if decision not in ("adopted", "rejected", "new_experiment"):
        fail(f"unknown decision {decision!r}", "use adopted, rejected or new_experiment", EXIT_USAGE)
    if not note or not note.strip():
        fail("--note must say why", 'pass --note "..."', EXIT_USAGE)
    if dry_run:
        _lab_local_gate(home)
    client = _issue_client(repo, url, home)
    body = {"decision": decision, "note": note}
    if dry_run:
        return _would_post(client, f"/lab/experiments/{number}/decide", f"decide experiment #{number} as {decision}", body)
    _lab_done(_lab(lambda: client.post(f"/lab/experiments/{number}/decide", body)), "Decided")


def _run_cancellable(coro: Any) -> Any:
    """Run a coroutine so that Ctrl-C and SIGTERM cancel it (its `finally` removes the box), then exit 130."""

    async def main() -> Any:
        task = asyncio.ensure_future(coro)
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, task.cancel)
        try:
            return await task
        finally:
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.remove_signal_handler(sig)

    try:
        return asyncio.run(main())
    except (asyncio.CancelledError, KeyboardInterrupt):
        fail("interrupted: the box was removed", "mifal lab try-box --check-only", EXIT_INTERRUPTED)


def _try_box_text(report: Any) -> list[str]:
    from . import lab_try

    def row(w: Any) -> str:
        return f"  {'ok  ' if w.ok else 'FAIL'} {w.name}" + (f": {w.detail}" if not w.ok and w.detail else "")

    out = ["The locked-box check (the box must reach none of these):"]
    out += [f"  {'ok  ' if w.ok else 'FAIL'} {w.name}: {w.detail}" for w in report.locked]
    if not report.check_only:
        out += [f"What worked (agent {report.model or 'unknown'}, {report.turns if report.turns is not None else '?'} turns):"]
        out += [row(w) for w in report.worked]
        out += [
            f"Refused tool calls: {len(report.refused)}" + (f" ({', '.join(report.refused)})" if report.refused else ""),
            f"Tool calls: {report.calls}, median {report.median_call_s:.2f} s, longest {report.longest_call_s:.2f} s",
            f"Cost: ${report.cost_usd:.4f} (limit ${lab_try.MAX_USD:g}; not part of any experiment's budget)",
            f"Trace: {report.trace}",
        ]
    out.append(f"Box removed: {'yes' if report.removed else 'NO: run `docker ps -a --filter label=mifal.lab`'}")
    return out


@lab_app.command("try-box")
@doc(changes="Docker: starts one locked container with the Lab's label and removes it at the end (only containers with that label are ever touched); with the paid form it also runs one agent with a model (at most $1) whose tools work only inside the box; local files: a trace under <mifal home>/lab/try-box", needs="Docker installed and running (image about 400 MB, pulled once), the toggle mifal-1384-lab On; the paid form needs a person (refused inside a mifal agent), --check-only and --dry-run do not", output="text: the five locked-box checks, what worked, refused tool calls, tool-call times, cost, trace path, box removed; --json: {schema, ok, check_only, locked[{check,ok,found}], worked[{check,ok,detail}], refused[], calls, median_call_s, longest_call_s, cost_usd, turns, model, status, error, trace, box_removed}", example="mifal lab try-box --check-only", exit="0 all worked, 1 a check or the task failed, or Docker is missing or not running, 2 bad usage, 5 refused (the Lab is off, or the paid form inside a mifal agent), 130 interrupted")
def lab_try_box(
    check_only: Annotated[bool, typer.Option("--check-only", help="Only the free part: start the box and run the locked-box check; no model, no cost.")] = False,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Try the Lab's box: start one locked Docker container, prove it is locked, let one agent do a small task whose tools work only inside it, and remove it."""
    from . import lab_box, lab_try
    from .runtime.build import build_agent_runner

    if not check_only and not dry_run:
        _refuse_for_agents("try-box", "lab")  # a paid model run: only a person starts it
    _lab_local_gate(home)
    if dry_run:
        dry_run_report(lab_try.dry_run_lines(check_only))
        return
    h = _open_home(home)

    def say(message: str) -> None:
        typer.echo(message, err=True)

    try:
        report = _run_cancellable(lab_try.run_try(h.root, build_agent_runner(), check_only=check_only, say=say))
    except lab_box.BoxLocked as e:
        if not cli_json.active():  # the JSON error carries the same words in its message
            for name, ok, found in lab_box.LockedResult(e.found).lines() if e.found else []:
                typer.echo(f"  {'ok  ' if ok else 'FAIL'} {name}: {found}", err=True)
        fail(e.what, e.next, 1, code="box_not_locked")
    except lab_box.DockerMissing as e:
        fail(e.what, e.next, 1, code="docker_missing")
    except lab_box.DockerNotRunning as e:
        fail(e.what, e.next, 1, code="docker_not_running")
    except lab_box.BoxError as e:
        fail(e.what, e.next, 1, code="box_failed")
    if cli_json.active():
        cli_json.emit(report.as_dict())
    else:
        _print_lines(_try_box_text(report))
    if not report.ok:
        raise typer.Exit(1)


@app.command("merged")
@doc(changes="nothing (read-only)", needs="mifal serve running", output="text lines; --json: {schema, tickets[{ticket,title,url,merged_at,...}]}", example="mifal merged --last 5 --repo owner-name", exit="0 ok, 3 mifal serve not reachable, 4 no such repo")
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
        _print_json({"tickets": report["tickets"]})
        return
    _print_lines(format_merged(report, color=_color()))


@app.command("completion")
@doc(changes="nothing (read-only)", needs="", output="the shell script on stdout", example="mifal completion fish > ~/.config/fish/completions/mifal.fish", exit="0 ok, 2 bad usage")
def completion(shell: Annotated[str, typer.Argument(help="zsh or fish.")]) -> None:
    """Print the tab-completion script for a shell (zsh or fish); docs/cli.md has the install steps."""
    from typer._completion_shared import get_completion_script

    if shell not in ("zsh", "fish"):
        fail("the shell must be zsh or fish", "mifal completion zsh", 2)
    typer.echo(get_completion_script(prog_name="mifal", complete_var="_MIFAL_COMPLETE", shell=shell))


@app.command("tui")
@doc(changes="the running server, as the person drives it in the app", needs="mifal serve running, a terminal (TTY)", output="a full-screen app", example="mifal tui", exit="0 ok, 1 no terminal, 3 mifal serve not reachable, 4 no such repo")
def tui(
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Open the full-screen app: board, triage and merged tickets (needs `mifal serve` running)."""
    import sys

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        fail("`mifal tui` needs a terminal (stdin and stdout must be a TTY)", "mifal board show, or run it in a terminal")
    from .tui import MifalApp, TuiData

    client = _issue_client(repo, url, home)
    MifalApp(TuiData(client)).run()


# -- mifal help ---------------------------------------------------------------------------------------


@app.command("help")
@doc(changes="nothing (read-only)", needs="", output="text; --markdown: Markdown; --json: {schema, path, help} or, with --all, {schema, commands[{path, help}]}", example="mifal help --all --markdown", exit="0 ok, 2 bad usage, 4 no such command")
def help_cmd(
    command: Annotated[Optional[list[str]], typer.Argument(metavar="COMMAND...", help="The command path, e.g. `issue watch` (default: the command list).")] = None,
    all_commands: Annotated[bool, typer.Option("--all", help="Print the agent help of every command.")] = False,
    markdown: Annotated[bool, typer.Option("--markdown", help="With --all: Markdown, one section per command.")] = False,
) -> None:
    """Print the agent help of a command, or of every command with --all."""
    from . import cli_help

    root = typer.main.get_command(app)
    if all_commands and cli_json.active():
        entries = [("mifal", root), *cli_help._leaves(root, "mifal")]
        cli_json.emit({"commands": [{"path": p, "help": cli_help.agent_help(c, p)} for p, c in entries]})
        return
    if all_commands:
        typer.echo(cli_help.render_all(root, markdown=markdown), color=False)
        return
    if markdown:
        fail("--markdown needs --all", "mifal help --all --markdown", EXIT_USAGE)
    found = cli_help.find_command(root, command or [])
    if found is None:
        fail(f"no command {' '.join(command or [])!r}", "mifal help", EXIT_NOT_FOUND)
    if cli_json.active():
        cli_json.emit({"path": found[1], "help": cli_help.agent_help(*found)})
        return
    typer.echo(cli_help.agent_help(*found), nl=False, color=False)


# -- mifal publish -------------------------------------------------------------------------------------


class PublishGroup(AgentGroup):
    """`mifal publish FOLDER --to PATH` is `mifal publish push FOLDER --to PATH`: a first word that is no command is the folder."""

    def resolve_command(self, ctx, args):
        if args and args[0] not in self.commands:
            return "push", self.commands["push"], args
        return super().resolve_command(ctx, args)


publish_app = AgentTyper(
    help="Publish a folder of static files to the repo's publish folder, or as a ZIP (talks to a running `mifal serve`). `mifal publish FOLDER --to PATH` is `publish push`.",
    no_args_is_help=True, cls=PublishGroup, context_settings={"ignore_unknown_options": True},
)
app.add_typer(publish_app, name="publish")

PublishTargetOpt = Annotated[Optional[str], typer.Option("--to", help="Where in the publish folder, a relative path such as demos/my-page (needed unless --zip).")]


def _publish_target(raw: str | None, *, needed: bool) -> str | None:
    from .schemas.publish import check_relative_path

    if raw is None:
        if needed:
            fail("--to is missing", "mifal publish push FOLDER --to demos/my-page", EXIT_USAGE)
        return None
    try:
        return check_relative_path(raw.strip("/"))
    except ValueError as e:
        fail(f"bad target {raw!r}: {e}", "mifal publish push FOLDER --to demos/my-page", EXIT_USAGE)


@publish_app.command("push")
@doc(changes="the running server: stages the files and starts a publish (an issue and a PR); with --zip only a local ZIP file", needs="mifal serve running, a registered repo (not for --zip); a folder of static files, each file up to 5 MB and 50 MB in all", output="one text line with the issue, the target and the URL; --json: {schema, ok, id, issue, target, dir, url, files, bytes}; with --zip: {schema, ok, zip, files, bytes}", example="mifal publish ./site --to demos/my-page --title \"My page\"", exit="0 ok, 2 bad usage or a folder over the caps, 3 mifal serve not reachable, 4 no such repo, 5 refused (a download-only repo: use --zip; or a publish of the target is running)")
def publish_push(
    folder: Annotated[Path, typer.Argument(help="Folder of static files; its relative paths are kept.")],
    to: PublishTargetOpt = None,
    title: Annotated[Optional[str], typer.Option("--title", help="Issue and PR title (default: Publish <path>).")] = None,
    zip_file: Annotated[Optional[Path], typer.Option("--zip", help="Write a ZIP of the folder to this file instead: no issue, no PR, no server.")] = None,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Publish a folder of static files to <publish dir>/<path>/ through the publish workflow, or write a ZIP of it."""
    from . import publish_upload as up

    target = _publish_target(to, needed=zip_file is None)
    if not folder.is_dir():
        fail(f"{folder} is not a folder", "mifal publish push FOLDER --to demos/my-page", EXIT_USAGE)
    found = up.scan(folder)
    for w in found.warnings:
        typer.echo(f"warning: {w}", err=True)
    if not found.files:
        fail(f"{folder} has no files to publish", "put the files in the folder", EXIT_USAGE)
    size = f"{len(found.files)} files, {found.total / 1024:.0f} KB"
    if zip_file is not None:
        if dry_run:
            dry_run_report([f"write {zip_file} with {size} of {folder}"])
            return
        try:
            up.write_zip(found, zip_file)
        except OSError as e:
            fail(f"could not write {zip_file}: {e}", "pick a writable --zip path", EXIT_USAGE)
        if cli_json.active():
            cli_json.emit({"ok": True, "zip": str(zip_file), "files": len(found.files), "bytes": found.total})
            return
        typer.echo(f"Wrote {zip_file} ({size})")
        return
    if found.problems:
        fail("; ".join(found.problems[:5]), f"mifal publish push {folder} --zip out.zip" if all("MB" in x for x in found.problems) else "rename the files", EXIT_USAGE)
    client = _issue_client(repo, url, home)
    if dry_run:
        dry_run_report([f"publish {size} of {folder} to <publish dir>/{target}/ (POST /api/repos/{client.repo}/publish/upload)"])
        return
    view = _issue_call(lambda: client.get("/publish/settings"))
    if view.get("effective_mode") == "download":
        fail(str(view.get("reason") or "this repo publishes as a download only").rstrip("."), f"mifal publish {folder} --zip out.zip", EXIT_REFUSED)
    body = {"target": target, "files": up.upload_files(found)}
    if title:
        body["title"] = title
    made = _issue_call(lambda: client.post("/publish/upload", body))
    pub_dir = view["settings"]["dir"]
    if cli_json.active():
        cli_json.emit({"ok": True, "id": made["id"], "issue": made["issue"], "target": made["target"], "dir": pub_dir, "url": made.get("url"), "files": len(found.files), "bytes": found.total})
        return
    typer.echo(f"Publishing #{made['issue']} -> {pub_dir}/{made['target']}/ ({size})" + (f"\nURL {made['url']}" if made.get("url") else ""))


@publish_app.command("rm")
@doc(changes="the running server: starts an unpublish (an issue and a PR that removes the folder)", needs="mifal serve running, a registered repo, a repo that publishes to a site", output="one text line; --json: {schema, ok, id, issue, target}", example="mifal publish rm demos/my-page", exit="0 ok, 2 bad usage, 3 mifal serve not reachable, 4 no such repo, 5 refused (download-only repo, or a publish of the target is running)")
def publish_rm(
    path: Annotated[str, typer.Argument(help="The published path, such as demos/my-page.")],
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Unpublish <publish dir>/<path>/ through the publish workflow."""
    target = _publish_target(path, needed=True)
    client = _issue_client(repo, url, home)
    body = {"target": target, "remove": True}
    if dry_run:
        return _would_post(client, "/publish", f"unpublish {target}", body)
    made = _issue_call(lambda: client.post("/publish", body))
    if cli_json.active():
        cli_json.emit({"ok": True, "id": made["id"], "issue": made["issue"], "target": made["target"]})
        return
    typer.echo(f"Unpublishing #{made['issue']} {made['target']}")


@publish_app.command("list")
@doc(changes="nothing (read-only)", needs="mifal serve running, a registered repo", output="text rows: target, state, URL, issue; --json: {schema, publishes[{id, target, issue, state, url, remove, created_at}]}", example="mifal publish list --json", exit="0 ok, 3 mifal serve not reachable, 4 no such repo")
def publish_list(
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """The publishes of the repo: target, state, URL and issue."""
    client = _issue_client(repo, url, home)
    listing = _issue_call(lambda: client.get("/publish"))
    rows = listing.get("publishes", [])
    if cli_json.active():
        cli_json.emit({"publishes": rows})
        return
    if not rows:
        typer.echo("No publishes yet.")
        return
    for r in rows:
        typer.echo(f"{r['target']}  {r['state']}  {r.get('url') or '-'}  " + (f"#{r['issue']}" if r.get("issue") else "-"))


# -- mifal tailscale ---------------------------------------------------------------------------------

tailscale_app = AgentTyper(help="Reach mifal from your devices over the tailnet (tailscale serve).", no_args_is_help=True)
app.add_typer(tailscale_app, name="tailscale")


@tailscale_app.command("status")
@doc(changes="nothing (read-only)", needs="tailscale logged in", output="text lines; --json: {schema, ok, lines[]}", example="mifal tailscale status", exit="0 ok, 1 tailscale not ready")
def tailscale_status(home: HomeOpt = None) -> None:
    """The tailnet URL, mifal's serve entry and who is allowed in."""
    settings = load_global_settings(_open_home(home))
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
        typer.echo(re.sub(r"/_ts/[\w-]+", "/_ts/…", ts.serve_status()) or "  (none)")  # the secret path stays secret
    except ts_mod.TailscaleError as exc:
        fail(str(exc), "tailscale status")


@tailscale_app.command("off")
@doc(changes="local files: the global tailscale setting; removes mifal's tailscale serve entry", needs="tailscale logged in", output="text lines; --json: {schema, ok, lines[]}", example="mifal tailscale off", exit="0 ok, 1 tailscale failed")
def tailscale_off(dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Remove mifal's serve entry and turn the setting off (other serve entries stay)."""
    h = _open_home(home)
    settings = load_global_settings(h)
    if dry_run:
        dry_run_report(["turn the tailscale_serve setting off", f"remove mifal's tailscale serve entry on port {ts_mod.HTTPS_PORT} (other entries stay)"])
        return
    if settings.tailscale_serve:
        save_global_settings(h, settings.model_copy(update={"tailscale_serve": False}))
    ts = ts_mod.Tailscale()
    try:
        if ts.is_serving():
            ts.off()
        else:
            typer.echo(f"no serve entry on port {ts_mod.HTTPS_PORT}: nothing to remove")
    except ts_mod.TailscaleError as exc:
        fail(f"the setting is off, but {exc}", "mifal tailscale status")
    typer.echo(
        "mifal is no longer served on the tailnet. A running server keeps the ts.net name in its host check until it "
        "restarts: `mifal service restart` (or restart `mifal ui`)."
    )


@tailscale_app.command("allow")
@doc(changes="local files: the global settings (allowed logins)", needs="", output="one text line; --json: {schema, ok, lines[]}", example="mifal tailscale allow you@example.com", exit="0 ok, 1 empty login")
def tailscale_allow(login: Annotated[str, typer.Argument(help="Tailscale login, e.g. you@example.com.")], dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Let another Tailscale login in (besides the node owner). Applies after a restart."""
    h = _open_home(home)
    settings = load_global_settings(h)
    login = login.strip().lower()
    if not login:
        fail("the login is empty", "give a login such as you@example.com")
    if dry_run:
        dry_run_report([f"allow {login}" if login not in settings.tailscale_allowed_logins else f"do nothing: {login} is allowed already"])
        return
    if login not in settings.tailscale_allowed_logins:
        save_global_settings(h, settings.model_copy(update={"tailscale_allowed_logins": [*settings.tailscale_allowed_logins, login]}))
    typer.echo(f"{login} is allowed (restart the server to apply: `mifal service restart`)")


@tailscale_app.command("disallow")
@doc(changes="local files: the global settings (allowed logins)", needs="", output="one text line; --json: {schema, ok, lines[]}", example="mifal tailscale disallow you@example.com", exit="0 ok")
def tailscale_disallow(login: Annotated[str, typer.Argument(help="Tailscale login to remove.")], dry_run: DryRunOpt = False, home: HomeOpt = None) -> None:
    """Remove a login added with `mifal tailscale allow`. Applies after a restart."""
    h = _open_home(home)
    settings = load_global_settings(h)
    login = login.strip().lower()
    if dry_run:
        dry_run_report([f"stop allowing {login}"])
        return
    save_global_settings(h, settings.model_copy(update={"tailscale_allowed_logins": [x for x in settings.tailscale_allowed_logins if x.lower() != login]}))
    typer.echo(f"{login} is no longer allowed (restart the server to apply: `mifal service restart`)")


# -- mifal open: connect a browser as the owner --------------------------------------------------------


@app.command("open")
@doc(
    changes="the server: makes a one-time code (5 minutes, one use); opens your browser at the link",
    needs="mifal serve running; not inside a mifal agent",
    output="text: the link; --json: {schema, url, expires_at}",
    example="mifal open --print",
    exit="0 ok, 3 mifal serve not reachable, 5 refused (inside a mifal agent, or the owner key is not accepted)",
)
def open_cmd(
    print_only: Annotated[bool, typer.Option("--print", help="Only print the link; do not open the browser.")] = False,
    dry_run: DryRunOpt = False,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Connect your browser to mifal as the owner. The link works once, for 5 minutes, at the address it was made for."""
    if os.environ.get("MIFAL_AGENT") == "1":
        fail("a mifal agent may not connect a browser", "ask the person to run mifal open", EXIT_REFUSED, code="agent_refused")
    if dry_run:
        dry_run_report(["make a one-time link at the running server", "print it" if print_only else "print it and open it in your browser"])
        return
    client = _server_client(url, home)
    made = _issue_call(lambda: client.post_global("/api/owner/codes"))
    if cli_json.active():
        cli_json.emit({"url": made["url"], "expires_at": made["expires_at"]})
    else:
        typer.echo(made["url"])
    if not print_only and not cli_json.active():
        webbrowser.open(made["url"])


# -- mifal merge -------------------------------------------------------------------------------------

merge_app = AgentTyper(help="The merge defaults every new board starts with (who and what may auto-merge).", no_args_is_help=True)
app.add_typer(merge_app, name="merge")


# -- mifal deploy ------------------------------------------------------------------------------------

deploy_app = AgentTyper(help="Deploy everything that is merged: one deploy, always the newest version (docs/prod.md).", no_args_is_help=True)
app.add_typer(deploy_app, name="deploy")

DEPLOY_NEEDS = "mifal serve running, the repo set up for prod (.mifal/prod/)"


def _deploy_lines(view: dict[str, Any]) -> list[str]:
    tickets = ", ".join(f"#{t['number']}" for t in view.get("tickets", []))
    live = view.get("live") or {}
    lines = [f"state: {view.get('state')}"]
    if view.get("tickets"):
        target = view.get("target") or {}
        lines.append(f"{len(view['tickets'])} merged tickets go live: {tickets}")
        lines.append(f"live now: {live.get('release') or 'unknown'} ({(live.get('sha') or '-')[:7]}); new: {(target.get('sha') or '-')[:7]}; highest risk: {view.get('risk')}")
        if view.get("needs_yes"):
            lines.append('mifal cannot tell what is live: pass --confirm yes to deploy anyway')
    elif view.get("running"):
        lines.append(f"running: {', '.join('#' + str(n) for n in view['running']['tickets'])} ({view['running']['step']})")
    elif view.get("failed"):
        lines.append(f"failed: {view['failed']['error']}")
    return lines


@deploy_app.command("list")
@doc(
    changes="nothing: it only reads what the Deploy all merged button would ship",
    needs=DEPLOY_NEEDS,
    output="text lines; --json: {schema, ok, state[empty|waiting|running|failed], expect, live{known,sha,release}, target{sha}, relation, needs_yes, risk, tickets[{number,title,sha,risk,wait_for}], other_commits, lost[], blocked, running, next[], failed}",
    example="mifal deploy list --json",
    exit="0 ok, 3 mifal serve not reachable, 4 no such repo",
)
def deploy_list(as_json: JsonOpt = False, repo: IssueRepoOpt = None, url: UrlOpt = None, home: HomeOpt = None) -> None:
    """Show the merged tickets that wait for a deploy, what is live and what the next deploy would put live."""
    client = _issue_client(repo, url, home)
    view = _issue_call(lambda: client.get("/deploy/merged"))
    if cli_json.active():
        cli_json.emit({"ok": True, **view})
        return
    for line in _deploy_lines(view):
        typer.echo(line)


@deploy_app.command("merged")
@doc(
    changes="production: runs deploy.sh once for the newest merged commit and smoke-tests once; every waiting ticket goes live with it. It asks for the list it just read, so a list that changed in between is refused (exit 5) and shown again. A person only (refused inside a mifal agent)",
    needs=DEPLOY_NEEDS + ", at least one merged ticket waiting",
    output="text lines; --json: {schema, ok, id, sha, tickets[]}; --dry-run: what would go live (it only reads, and runs no script)",
    example="mifal deploy merged --yes  |  mifal deploy merged --confirm yes --yes  |  mifal deploy merged --dry-run --json",
    exit="0 ok (the deploy started), 2 bad usage (needs --yes), 3 mifal serve not reachable, 4 no such repo, 5 refused (nothing waits, a deploy runs, deploys are paused, the list changed, the live version is unknown and --confirm yes is missing, or an agent)",
)
def deploy_merged_cmd(
    confirm_: Annotated[str, typer.Option("--confirm", help='Type "yes" when mifal cannot tell what is live (unknown, or another line of history).')] = "",
    yes: YesOpt = False,
    dry_run: DryRunOpt = False,
    as_json: JsonOpt = False,
    repo: IssueRepoOpt = None,
    url: UrlOpt = None,
    home: HomeOpt = None,
) -> None:
    """Deploy all merged tickets once: the newest commit goes live and every waiting ticket with it."""
    _refuse_for_agents("merged", "deploy")
    client = _issue_client(repo, url, home)
    view = _issue_call(lambda: client.get("/deploy/merged"))
    if dry_run:
        tickets = ", ".join(f"#{t['number']}" for t in view.get("tickets", [])) or "nothing"
        target = (view.get("target") or {}).get("sha", "")[:7]
        return dry_run_report([f"deploy {target or 'nothing'} for {tickets} (POST /deploy/merged); the live version is {(view.get('live') or {}).get('release') or 'unknown'}"])
    if not view.get("tickets"):
        fail("no merged ticket waits for a deploy", "mifal deploy list", EXIT_REFUSED, code="nothing_waiting")
    tickets = ", ".join(f"#{t['number']}" for t in view["tickets"])
    confirm(f"Deploy {tickets} to prod now?", yes)
    started = _issue_call(lambda: client.post("/deploy/merged", {"expect": view["expect"], "confirm": confirm_}))
    if cli_json.active():
        cli_json.emit({"ok": True, **started})
        return
    typer.echo(f"deploy {started['id']} started: {tickets} go live together")


def _merge_defaults_doc(settings: Any) -> dict[str, Any]:
    return {
        "merge_manager": settings.merge_manager,
        "auto": merge_defaults.effective_auto(settings),
        "authors": list(settings.merge_default_authors),
        "configured": not merge_defaults.never_set(settings),
        "summary": merge_defaults.summary_line(settings),
    }


@merge_app.command("defaults")
@doc(
    changes="local files: the global settings (the merge switch, the default risk levels and trusted authors). A board that saved its own merge rules keeps them. Needs no running server",
    needs="nothing; with no flags it only prints",
    output="one text line; --json: {schema, ok, merge_manager, auto[low|medium|high], authors[], configured, summary, changed, would[]}",
    example="mifal merge defaults  |  mifal merge defaults --on --auto low,medium --author yoav  |  mifal merge defaults --off --dry-run",
    exit="0 ok, 2 bad usage (unknown --auto value or login)",
)
def merge_defaults_cmd(
    on: Annotated[Optional[bool], typer.Option("--on/--off", help="Turn the merge manager on or off (off by default).")] = None,
    auto: Annotated[Optional[str], typer.Option("--auto", help=f"Risk levels that merge by themselves on a new board: {merge_defaults.AUTO_HELP}.")] = None,
    author: Annotated[Optional[list[str]], typer.Option("--author", help="GitHub login whose tickets may auto-merge (repeat it). With none saved: the account mifal runs as. Replaces the saved list.")] = None,
    dry_run: DryRunOpt = False,
    home: HomeOpt = None,
) -> None:
    """Show or set who and what may auto-merge on every new board (a board's own rules win)."""
    h = _open_home(home)
    settings = load_global_settings(h)
    update: dict[str, Any] = {}
    would: list[str] = []
    if on is not None and on != settings.merge_manager:
        update["merge_manager"] = on
        would.append(f"turn the merge manager {'on' if on else 'off'}")
    if auto is not None:
        try:
            levels = merge_defaults.parse_auto(auto)
        except merge_defaults.BadAuto as e:
            fail(str(e), f"mifal merge defaults --auto {merge_defaults.AUTO_HELP.replace(' ', '')}", EXIT_USAGE)
        if levels != merge_defaults.effective_auto(settings) or settings.merge_default_auto is None:
            update["merge_default_auto"] = levels
            would.append(f"auto-merge {merge_defaults.levels_text(levels)} on new boards")
    if author is not None:
        logins = [x.strip() for x in author if x.strip()]
        try:
            checked = GlobalSettings.model_validate({"merge_default_authors": logins})
        except ValueError:
            fail(f"invalid GitHub login in {', '.join(logins)}", "pass GitHub logins such as yoav", EXIT_USAGE)
        if checked.merge_default_authors != settings.merge_default_authors:
            update["merge_default_authors"] = checked.merge_default_authors
            would.append(f"trust {', '.join(checked.merge_default_authors) or 'the GitHub account mifal runs as'} for auto-merge")
    if dry_run and (on is not None or auto is not None or author is not None):
        dry_run_report(would or ["change nothing: these defaults are saved already"])
        return
    if update:
        settings = save_global_settings(h, settings.model_copy(update=update))
    if cli_json.active():
        cli_json.emit({"ok": True, **_merge_defaults_doc(settings), "changed": bool(update), "would": []})
        return
    typer.echo(merge_defaults.summary_line(settings))
