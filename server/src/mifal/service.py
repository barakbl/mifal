"""`mifal service`: run `mifal serve` in the background as a macOS launchd user agent (docs/service.md).

Everything that touches the machine takes its collaborator as a parameter (the `launchctl` runner, the tool
finder, the LaunchAgents folder, the home), so the tests run on tmp directories with a fake `launchctl`.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import DEFAULT_PORT

DEFAULT_LABEL = "com.mifal.ui"
TOOLS = ("uv", "git", "gh", "node", "npm", "claude")
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
SERVICE_ENV = "MIFAL_SERVICE"  # set to 1 in the plist: `how` in server.json is "service"
SERVER_FILE = "server.json"
UNSUPPORTED = "mifal service is not supported yet on this platform (macOS only). Run it yourself with:"
PLAIN_COMMAND = "mifal serve --no-open"


class ServiceError(Exception):
    """A user-facing failure (printed, exit 1)."""


# -- open files ----------------------------------------------------------------------------------

# launchd starts a user agent with a soft limit of 256 open files, and every test run mifal starts inherits it: a base
# run of the full suite (`pytest -n auto`) then failed with "Too many open files", passed on the rerun of its failures,
# and filed ~20 false flaky-test tickets in one day. The first value the kernel accepts wins (macOS refuses more than
# kern.maxfilesperproc, 61440 by default).
OPEN_FILES_WANTED = (65536, 61440, 10240)


def raise_open_file_limit(rlimit: object | None = None) -> int | None:
    """Raise this process's soft open-file limit, never lowering it; children inherit it. The new soft limit, or None
    when it is unchanged (already high enough, or the platform has no `resource` module)."""
    if rlimit is None:
        try:
            import resource as rlimit  # noqa: PLC0415 - POSIX only
        except ImportError:
            return None
    soft, hard = rlimit.getrlimit(rlimit.RLIMIT_NOFILE)  # type: ignore[attr-defined]
    infinity = rlimit.RLIM_INFINITY  # type: ignore[attr-defined]
    if soft == infinity:
        return None
    for want in OPEN_FILES_WANTED:
        if hard != infinity:
            want = min(want, hard)
        if want <= soft:
            return None
        try:
            rlimit.setrlimit(rlimit.RLIMIT_NOFILE, (want, hard))  # type: ignore[attr-defined]
        except (ValueError, OSError):
            continue
        return want
    return None


# -- paths and labels ----------------------------------------------------------------------------


def launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def is_default_home(home: Path) -> bool:
    return home.resolve() == (Path.home() / ".mifal").resolve()


def label_for(home: Path) -> str:
    """One home, one agent: the default home gets the plain label, any other a hash of its path."""
    if is_default_home(home):
        return DEFAULT_LABEL
    return f"{DEFAULT_LABEL}.{hashlib.sha1(str(home.resolve()).encode()).hexdigest()[:8]}"


def plist_path(home: Path, agents_dir: Path | None = None) -> Path:
    return (agents_dir or launch_agents_dir()) / f"{label_for(home)}.plist"


def plist_port(home: Path, agents_dir: Path | None = None) -> int | None:
    """The `--port` this home's service plist passes, or None when there is no (readable) plist or no port."""
    try:
        args = plistlib.loads(plist_path(home, agents_dir).read_bytes())["ProgramArguments"]
        return int(args[args.index("--port") + 1])
    except (OSError, ValueError, KeyError, IndexError, TypeError, plistlib.InvalidFileException):
        return None


def migrate_port_from_plist(home, agents_dir: Path | None = None) -> bool:
    """Installs from before the default moved to 4995: when global settings were never saved and the service plist
    names a port, save that port once, so the CLI and the server keep agreeing. Never runs once settings are saved."""
    from .home import GlobalSettings, global_settings_saved, save_global_settings

    root = getattr(home, "root", home)
    if global_settings_saved(home):
        return False
    port = plist_port(root, agents_dir)
    if port is None or not 1 <= port <= 65535:
        return False
    save_global_settings(home, GlobalSettings(port=port))
    return True


def log_path(home: Path) -> Path:
    return home / "logs" / "service.log"


def checkout_root() -> Path:
    import mifal

    here = Path(mifal.__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            return parent
    return Path.cwd()


def service_python(root: Path, fallback: str | None = None) -> tuple[str, str]:
    """`(python, why)`: the checkout's `server/.venv` Python, which self-update keeps current, whichever Python ran
    `install` (the uv tool's Python is not refreshed, so the next new dependency would crash the service). The venv's
    python is a symlink: it is not resolved, or it would point at the base interpreter without the venv."""
    venv_python = root / "server" / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python), "checkout venv"
    return fallback or sys.executable, "no server/.venv; using the running Python"


# -- tools and plist -----------------------------------------------------------------------------


def find_tools(which: Callable[[str], str | None] = shutil.which) -> tuple[dict[str, str], list[str]]:
    """`({tool: path}, [missing tools])` for the tools runs need."""
    found: dict[str, str] = {}
    missing: list[str] = []
    for tool in TOOLS:
        path = which(tool)
        if path:
            found[tool] = path
        else:
            missing.append(tool)
    return found, missing


def build_path(found: dict[str, str]) -> str:
    dirs: list[str] = []
    for path in found.values():
        d = str(Path(path).parent)
        if d not in dirs:
            dirs.append(d)
    for d in SYSTEM_PATH:
        if d not in dirs:
            dirs.append(d)
    return ":".join(dirs)


def build_plist(
    *,
    home: Path,
    host: str,
    port: int,
    found: dict[str, str],
    python: str | None = None,
    workdir: Path | None = None,
) -> dict:
    """The launchd job: `mifal serve --no-open` (never `--reload`), kept alive, logging to `<home>/logs/service.log`."""
    log = str(log_path(home))
    return {
        "Label": label_for(home),
        "ProgramArguments": [
            python or service_python(workdir or checkout_root())[0], "-m", "mifal", "serve", "--no-open",
            "--home", str(home), "--host", host, "--port", str(port),
        ],
        "WorkingDirectory": str(workdir or checkout_root()),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "EnvironmentVariables": {"PATH": build_path(found), "MIFAL_HOME": str(home), SERVICE_ENV: "1"},
    }


# -- launchctl -----------------------------------------------------------------------------------

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def _run(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(list(args), capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ServiceError(f"could not run {args[0]}: {exc}") from exc


@dataclass
class Launchctl:
    run: Runner = _run
    uid: int = field(default_factory=os.getuid)

    @property
    def domain(self) -> str:
        return f"gui/{self.uid}"

    def target(self, label: str) -> str:
        return f"{self.domain}/{label}"

    def print(self, label: str) -> str | None:
        """`launchctl print` output, or None when the agent is not loaded."""
        proc = self.run(["launchctl", "print", self.target(label)])
        return proc.stdout if proc.returncode == 0 else None

    def loaded(self, label: str) -> bool:
        return self.print(label) is not None

    def bootstrap(self, plist: Path) -> None:
        proc = self.run(["launchctl", "bootstrap", self.domain, str(plist)])
        if proc.returncode != 0:
            raise ServiceError(f"launchctl bootstrap failed: {(proc.stderr or proc.stdout).strip()}")

    def bootout(self, label: str) -> None:
        proc = self.run(["launchctl", "bootout", self.target(label)])
        if proc.returncode != 0 and self.loaded(label):
            raise ServiceError(f"launchctl bootout failed: {(proc.stderr or proc.stdout).strip()}")

    def kickstart(self, label: str) -> None:
        proc = self.run(["launchctl", "kickstart", "-k", self.target(label)])
        if proc.returncode != 0:
            raise ServiceError(f"launchctl kickstart failed: {(proc.stderr or proc.stdout).strip()}")


def parse_pid(printed: str | None) -> int | None:
    if not printed:
        return None
    for line in printed.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() == "pid" and value.strip().isdigit():
            return int(value.strip())
    return None


# -- one server per home -------------------------------------------------------------------------


def server_file(home: Path) -> Path:
    return home / SERVER_FILE


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def how_started(env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    if env.get(SERVICE_ENV) == "1":
        return "service"
    if env.get("MIFAL_RELOAD") == "1":
        return "dev --reload"
    return "manual"


def write_server_file(home: Path, *, host: str, port: int, how: str, pid: int | None = None) -> None:
    home.mkdir(parents=True, exist_ok=True)
    data = {"pid": pid or os.getpid(), "started_at": time.time(), "how": how, "host": host, "port": port}
    tmp = server_file(home).with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(server_file(home))


def clear_server_file(home: Path, pid: int | None = None) -> None:
    """Remove `server.json` if it is ours (a re-exec keeps the pid and rewrites it)."""
    owner = read_server_file(home)
    if owner and owner.get("pid") == (pid or os.getpid()):
        server_file(home).unlink(missing_ok=True)


def read_server_file(home: Path) -> dict | None:
    try:
        data = json.loads(server_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("pid"), int) else None


def live_owner(
    home: Path, *, me: int | None = None, probe: Callable[[str], dict | None] | None = None
) -> dict | None:
    """The `server.json` of a server that is alive and serves `home`, else None (a stale file counts as none).

    A live pid is not enough (it may have been reused after a reboot): when the file records a port, that port's
    `/api/health` must answer. Without a port the pid decides."""
    data = read_server_file(home)
    if data is None or data["pid"] == (me if me is not None else os.getpid()):
        return None
    if not pid_alive(data["pid"]):
        return None
    port = data.get("port")
    if isinstance(port, int) and not isinstance(port, bool):
        host = str(data.get("host") or "127.0.0.1")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        if ":" in host:
            host = f"[{host}]"
        if (probe or http_get_json)(f"http://{host}:{port}/api/health") is None:
            return None
    return data


def describe_owner(owner: dict) -> str:
    return f"pid {owner['pid']}, started with {owner.get('how', 'unknown')}"


# -- commands ------------------------------------------------------------------------------------


@dataclass
class Service:
    home: Path
    agents_dir: Path | None = None
    launchctl: Launchctl = field(default_factory=Launchctl)
    which: Callable[[str], str | None] = shutil.which
    python: str | None = None
    workdir: Path | None = None
    platform: str = field(default_factory=lambda: sys.platform)
    echo: Callable[[str], None] = print
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    fetch: Callable[[str], dict | None] = field(default=lambda url: http_get_json(url))
    tailscale_check: Callable[[], bool] | None = None  # whether the server serves the tailnet; default asks `tailscale`
    wait_seconds: float = 30.0

    @property
    def label(self) -> str:
        return label_for(self.home)

    @property
    def plist(self) -> Path:
        return plist_path(self.home, self.agents_dir)

    def _supported(self) -> bool:
        if self.platform == "darwin":
            return True
        self.echo(UNSUPPORTED)
        self.echo(f"  {PLAIN_COMMAND}")
        return False

    def _report_missing(self, missing: list[str]) -> None:
        if missing:
            self.echo(f"missing tools (runs need them; install them, then `mifal service install` again): {', '.join(missing)}")

    def _refuse_if_foreign_owner(self) -> bool:
        owner = live_owner(self.home)
        if owner is None:
            return False
        if owner.get("how") == "service":
            return False
        self.echo(f"This home is already served by {describe_owner(owner)}; not starting a second server.")
        self.echo("Stop that server first (for dev.sh: Ctrl+C).")
        return True

    def _tailscale_on(self) -> bool:
        from .home import load_global_settings, open_home

        return bool(load_global_settings(open_home(self.home)).tailscale_serve)

    def install(self, host: str, port: int, restart: bool = False) -> int:
        if not self._supported():
            return 0
        found, missing = find_tools(self.which)
        if self._refuse_if_foreign_owner():
            return 1
        if self._tailscale_on():
            # The service's PATH is built from these: `tailscale` is usually in /usr/local/bin, not in the system PATH.
            ts = self.which("tailscale")
            if ts:
                found = {**found, "tailscale": ts}
            else:
                self.echo("warning: tailscale is on but the 'tailscale' command was not found; the server cannot serve the tailnet")
        python = self.python
        if python is None:
            python, why = service_python(self.workdir or checkout_root())
        else:
            why = "given"
        self.echo(f"interpreter: {python} ({why})")
        data = plistlib.dumps(
            build_plist(home=self.home, host=host, port=port, found=found, python=python, workdir=self.workdir)
        )
        log_path(self.home).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.plist.parent.mkdir(parents=True, exist_ok=True)
        loaded = self.launchctl.loaded(self.label)
        unchanged = self.plist.exists() and self.plist.read_bytes() == data
        changed = True
        if loaded and unchanged and restart:
            self.echo("restarting the server to apply the new settings (active runs are interrupted and resume)")
            self.launchctl.kickstart(self.label)
        elif loaded and unchanged:
            try:
                running = parse_pid(self.launchctl.print(self.label)) is not None
            except ServiceError as exc:
                self.echo(str(exc))
                return 1
            if running:
                self.echo(f"already installed and running ({self.label}); nothing to change")
                changed = False
            else:  # loaded but not running: `_ensure_running` below starts it
                self.echo(f"already installed ({self.label}), but not running")
        else:
            if loaded:
                self.echo("restarting the server to apply the new settings (active runs are interrupted and resume)")
                self.launchctl.bootout(self.label)
                self._wait_unloaded()
            if not unchanged:
                self.plist.write_bytes(data)
            try:
                self._bootstrap_with_retry()
            except ServiceError as exc:
                self.echo(f"{exc}\nthe agent is now stopped; run `mifal service start` to start it")
                return 1
            self.echo(f"installed {self.plist}")
        if changed and not self._ensure_running(host, port):
            return 1
        self.echo(f"serving {self.home} at http://{_display_host(host)}:{port}  (logs: {log_path(self.home)})")
        code = self._report_tailscale(verify=True)
        self._report_missing(missing)
        return code

    def _poll(self, check: Callable[[], bool]) -> bool:
        """Call `check` until it is true or `wait_seconds` pass (on the injected clock and sleep)."""
        deadline = self.clock() + self.wait_seconds
        while True:
            if check():
                return True
            if self.clock() >= deadline:
                return False
            self.sleep(0.5)

    def _ensure_running(self, host: str, port: int) -> bool:
        """launchd does not always spawn a re-bootstrapped job: kickstart it, then wait for `/api/health`."""
        try:
            if parse_pid(self.launchctl.print(self.label)) is None:
                self.echo("the agent is loaded but not running; starting it")
                self.launchctl.kickstart(self.label)
        except ServiceError as exc:
            self.echo(str(exc))
            return False
        url = f"http://{_display_host(host)}:{port}/api/health"
        self.echo(f"waiting for the server (up to {self.wait_seconds:g}s)...")
        if self._poll(lambda: self.fetch(url) is not None):
            return True
        self.echo(f"the server did not come up within {self.wait_seconds:g}s (no response from {url}); see logs: {log_path(self.home)}")
        return False

    def _report_tailscale(self, verify: bool = False) -> int:
        """`tailscale: <url>` when the setting is on (a down Tailscale is the doctor's business). With `verify`, the URL
        is printed only once the server really serves the tailnet; otherwise it is an error (1)."""
        from . import tailscale

        try:
            if not self._tailscale_on():
                return 0
            url = tailscale.url_for(tailscale.Tailscale().status())
            if verify:
                self.echo(f"waiting for the tailnet (up to {self.wait_seconds:g}s)...")
            if verify and not self._poll(self._serves_tailnet):
                self.echo(
                    f"tailscale: on, but the server is not serving the tailnet yet (see {log_path(self.home)}; "
                    "is 'tailscale' on the service PATH?)"
                )
                return 1
            self.echo(f"tailscale: {url}")
        except tailscale.TailscaleError as exc:
            self.echo(f"tailscale: on, but not ready ({exc})")
        return 0

    def _serves_tailnet(self) -> bool:
        from . import tailscale

        if self.tailscale_check is not None:
            return self.tailscale_check()
        try:
            return tailscale.Tailscale().is_serving(self._configured_address()[1])
        except tailscale.TailscaleError:
            return False

    def _wait_unloaded(self, tries: int = 20) -> None:
        for _ in range(tries):
            if not self.launchctl.loaded(self.label):
                return
            self.sleep(0.25)

    def _bootstrap_with_retry(self, tries: int = 5) -> None:
        """launchd may still be tearing the old job down after `bootout`: retry a few times."""
        for attempt in range(tries):
            try:
                self.launchctl.bootstrap(self.plist)
                return
            except ServiceError:
                if attempt == tries - 1:
                    raise
                self.sleep(0.5)

    def uninstall(self) -> int:
        if not self._supported():
            return 0
        if self.launchctl.loaded(self.label):
            self.launchctl.bootout(self.label)
        if self.plist.exists():
            self.plist.unlink()
            self.echo(f"removed {self.plist}; the home {self.home} is untouched")
        else:
            self.echo("not installed")
        return 0

    def _require_plist(self) -> bool:
        if self.plist.exists():
            return True
        self.echo("not installed: run `mifal service install`")
        return False

    def start(self) -> int:
        if not self._supported() or not self._require_plist():
            return 0 if self.platform != "darwin" else 1
        if self.launchctl.loaded(self.label):
            self.echo("already running")
            return 0
        if self._refuse_if_foreign_owner():
            return 1
        self.launchctl.bootstrap(self.plist)
        self.echo("started")
        return 0

    def stop(self) -> int:
        """`bootout`, not a kill: with `KeepAlive` launchd would start a killed server again."""
        if not self._supported() or not self._require_plist():
            return 0 if self.platform != "darwin" else 1
        if not self.launchctl.loaded(self.label):
            self.echo("not running")
            return 0
        self.launchctl.bootout(self.label)
        self.echo("stopped (run `mifal service start` to start it again)")
        return 0

    def restart(self) -> int:
        if not self._supported() or not self._require_plist():
            return 0 if self.platform != "darwin" else 1
        if self.launchctl.loaded(self.label):
            self.launchctl.kickstart(self.label)
        else:
            if self._refuse_if_foreign_owner():
                return 1
            self.launchctl.bootstrap(self.plist)
        self.echo("restarted")
        return 0

    def status(self, fetch: Callable[[str], dict | None] | None = None) -> int:
        if not self._supported():
            return 0
        fetch = fetch or http_get_json
        installed = self.plist.exists()
        printed = self.launchctl.print(self.label) if installed else None
        pid = parse_pid(printed)
        _, missing = find_tools(self.which)
        if not installed:
            self.echo("not installed: run `mifal service install`")
            self._report_missing(missing)
            return 3
        host, port = self._configured_address()
        url = f"http://{_display_host(host)}:{port}"
        if pid is None:
            if printed is None:
                self.echo("stopped: run `mifal service start`")
            else:
                self.echo("loaded, but not running right now (launchd will start it)")
                owner = live_owner(self.home)
                if owner is not None and owner.get("how") != "service":
                    self.echo(f"blocked by {describe_owner(owner)}; see `mifal service logs`")
            self.echo(f"url: {url}")
            self._report_missing(missing)
            return 3
        self.echo(f"running, pid {pid}, up {uptime(pid) or 'unknown'}")
        self.echo(f"url: {url}")
        health = fetch(f"{url}/api/health")
        update = fetch(f"{url}/api/update")
        if health is None:
            self.echo("not responding yet")
        else:
            current = (update or {}).get("current")
            self.echo(f"version: {current[:7] if current else health.get('version', 'unknown')}")
        if update is None:
            self.echo("self-update: unknown")
        elif update.get("status") == "unavailable":
            self.echo(f"self-update: unavailable ({update.get('reason') or 'no reason given'})")
        elif update.get("status") == "blocked":
            self.echo(f"self-update: blocked ({update.get('reason') or 'no reason given'})")
        else:
            self.echo(f"self-update: available ({update.get('status')})")
        self._report_tailscale()
        self._report_missing(missing)
        return 0

    def logs(self, lines: int = 50, follow: bool = False) -> int:
        path = log_path(self.home)
        if not path.exists():
            self.echo(f"no log yet: {path}")
            return 1
        if follow:
            try:
                return subprocess.call(["tail", "-n", str(lines), "-f", str(path)])
            except KeyboardInterrupt:
                return 0
        self.echo("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]))
        return 0

    def _configured_address(self) -> tuple[str, int]:
        try:
            args = plistlib.loads(self.plist.read_bytes())["ProgramArguments"]
            return args[args.index("--host") + 1], int(args[args.index("--port") + 1])
        except (OSError, ValueError, KeyError, IndexError, plistlib.InvalidFileException):
            return "127.0.0.1", DEFAULT_PORT


def _display_host(host: str) -> str:
    return "localhost" if host in ("0.0.0.0", "::") else host


def uptime(pid: int) -> str | None:
    """`ps` elapsed time of the process (`[[dd-]hh:]mm:ss`), or None."""
    try:
        proc = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = proc.stdout.strip()
    return out or None


def http_get_json(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:  # noqa: S310 - our own local server
            data = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return data if isinstance(data, dict) else None
