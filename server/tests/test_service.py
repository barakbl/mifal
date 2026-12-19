"""`mifal service`: plist generation, the commands with `launchctl` faked, one server per home. All on tmp dirs."""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mifal import service
from mifal.cli import app


class FakeLaunchctl(service.Launchctl):
    """Records calls; a bootstrapped agent answers `print` with a canned output that has a pid."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.agents: set[str] = set()
        super().__init__(run=self._run, uid=501)

    def _run(self, args):
        self.calls.append(list(args))
        verb, label = args[1], args[-1].split("/")[-1]
        if verb == "print":
            ok = label in self.agents
            return subprocess.CompletedProcess(args, 0 if ok else 113, "gui/501/x = {\n\tpid = 4242\n}\n" if ok else "", "")
        if verb == "bootstrap":
            self.agents.add(Path(args[-1]).stem)
        elif verb == "bootout":
            self.agents.discard(label)
        return subprocess.CompletedProcess(args, 0, "", "")

    def verbs(self) -> list[str]:
        return [c[1] for c in self.calls if c[1] != "print"]


TOOLS = {"uv": "/opt/uv/bin/uv", "git": "/usr/bin/git", "gh": "/opt/homebrew/bin/gh", "node": "/opt/n/node", "npm": "/opt/n/npm"}


@pytest.fixture
def env(tmp_path: Path):
    out: list[str] = []
    svc = service.Service(
        home=tmp_path / "home",
        agents_dir=tmp_path / "agents",
        launchctl=FakeLaunchctl(),
        which=TOOLS.get,  # claude is missing
        python="/venv/bin/python",
        workdir=tmp_path / "checkout",
        platform="darwin",
        echo=out.append,
        fetch=lambda url: {"version": "0"},
        tailscale_check=lambda: True,
    )
    return svc, out


def _tailscale_on(svc: service.Service) -> None:
    from mifal.home import GlobalSettings, open_home, save_global_settings

    save_global_settings(open_home(svc.home), GlobalSettings(tailscale_serve=True))


class _Clock:
    """A fake clock that only `sleep` advances."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_plist_path_has_the_tailscale_dir_when_the_setting_is_on(env) -> None:
    svc, _ = env
    svc.which = lambda tool: "/usr/local/bin/tailscale" if tool == "tailscale" else TOOLS.get(tool)
    svc.install("127.0.0.1", 8765)
    assert "/usr/local/bin" not in plistlib.loads(svc.plist.read_bytes())["EnvironmentVariables"]["PATH"].split(":")
    _tailscale_on(svc)
    svc.install("127.0.0.1", 8765)
    assert "/usr/local/bin" in plistlib.loads(svc.plist.read_bytes())["EnvironmentVariables"]["PATH"].split(":")


def test_install_kickstarts_a_loaded_job_that_is_not_running(env) -> None:
    svc, out = env
    started: set[str] = set()
    real = svc.launchctl._run

    def run(args):
        if args[1] == "kickstart":
            started.add(args[-1].split("/")[-1])
        proc = real(args)
        if args[1] == "print" and proc.returncode == 0 and args[-1].split("/")[-1] not in started:
            return subprocess.CompletedProcess(args, 0, "gui/501/x = {\n\tstate = not running\n}\n", "")
        return proc

    svc.launchctl.run = run
    assert svc.install("127.0.0.1", 8765) == 0
    assert svc.launchctl.verbs() == ["bootstrap", "kickstart"]
    assert any("not running" in line for line in out)


def test_install_fails_when_health_never_comes(env) -> None:
    svc, out = env
    clock = _Clock()
    svc.clock, svc.sleep = clock, clock.sleep
    svc.fetch = lambda url: None
    assert svc.install("127.0.0.1", 8765) == 1
    assert any("did not come up within 30s" in line for line in out)
    assert not any(line.startswith("serving") for line in out)


def test_install_checks_that_the_tailnet_is_served(env) -> None:
    svc, out = env
    _tailscale_on(svc)
    from mifal import tailscale

    node = tailscale.TsNode(dns_name="mac.tail1.ts.net", login="me@x")
    svc.tailscale_check = lambda: True
    original = tailscale.Tailscale.status
    tailscale.Tailscale.status = lambda self: node  # type: ignore[method-assign]
    try:
        assert svc.install("127.0.0.1", 8765) == 0
        assert any(line == "tailscale: https://mac.tail1.ts.net:8443" or line.startswith("tailscale: https://") for line in out)
        out.clear()
        clock = _Clock()
        svc.clock, svc.sleep = clock, clock.sleep
        svc.tailscale_check = lambda: False
        assert svc.install("127.0.0.1", 8765) == 1
        assert any("not serving the tailnet" in line and "PATH" in line for line in out)
    finally:
        tailscale.Tailscale.status = original  # type: ignore[method-assign]


def test_plist_uses_the_checkout_venv_python_not_the_running_one(env, monkeypatch, tmp_path: Path) -> None:
    svc, out = env
    svc.python = None
    monkeypatch.setattr(sys, "executable", "/elsewhere/python")
    venv_python = tmp_path / "checkout" / "server" / ".venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.touch()
    svc.install("127.0.0.1", 8765)
    assert plistlib.loads(svc.plist.read_bytes())["ProgramArguments"][0] == str(venv_python)
    assert any(line.startswith(f"interpreter: {venv_python}") for line in out)
    venv_python.unlink()
    svc.install("127.0.0.1", 8765)
    assert plistlib.loads(svc.plist.read_bytes())["ProgramArguments"][0] == "/elsewhere/python"


def test_plist_contents(env) -> None:
    svc, out = env
    assert svc.install("127.0.0.1", 8765) == 0
    plist = plistlib.loads(svc.plist.read_bytes())
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] is True
    args = plist["ProgramArguments"]
    assert args[:6] == ["/venv/bin/python", "-m", "mifal", "serve", "--no-open", "--home"]
    assert "--reload" not in args
    assert args[args.index("--port") + 1] == "8765" and args[args.index("--host") + 1] == "127.0.0.1"
    log = str(svc.home / "logs" / "service.log")
    assert plist["StandardOutPath"] == log and plist["StandardErrorPath"] == log
    pathdirs = plist["EnvironmentVariables"]["PATH"].split(":")
    assert pathdirs[:4] == ["/opt/uv/bin", "/usr/bin", "/opt/homebrew/bin", "/opt/n"]
    assert "/bin" in pathdirs
    assert plist["EnvironmentVariables"]["MIFAL_HOME"] == str(svc.home)
    assert "MIFAL_RELOAD" not in plist["EnvironmentVariables"]
    assert any("missing tools" in line and "claude" in line for line in out)


def test_label_is_per_home(tmp_path: Path) -> None:
    assert service.label_for(tmp_path / "a") != service.label_for(tmp_path / "b")
    assert service.label_for(Path.home() / ".mifal") == service.DEFAULT_LABEL


def test_install_twice_is_install_once(env) -> None:
    svc, _ = env
    svc.install("127.0.0.1", 8765)
    first = svc.plist.read_bytes()
    svc.install("127.0.0.1", 8765)
    assert svc.plist.read_bytes() == first
    assert svc.launchctl.verbs() == ["bootstrap"]
    assert list(svc.plist.parent.iterdir()) == [svc.plist]
    svc.install("127.0.0.1", 9000)  # a changed config reloads the agent
    assert svc.launchctl.verbs() == ["bootstrap", "bootout", "bootstrap"]
    assert b"9000" in svc.plist.read_bytes()


def test_a_changed_tailscale_setting_restarts_without_touching_the_plist(env) -> None:
    svc, _ = env
    svc.install("127.0.0.1", 8765)
    first = svc.plist.read_bytes()
    svc.install("127.0.0.1", 8765, restart=True)  # `--tailscale` turned the setting on; the plist carries nothing of it
    assert svc.plist.read_bytes() == first
    assert svc.launchctl.verbs() == ["bootstrap", "kickstart"]


def test_uninstall_leaves_the_home(env) -> None:
    svc, _ = env
    svc.home.mkdir()
    (svc.home / "keep.txt").write_text("x")
    svc.install("127.0.0.1", 8765)
    assert svc.uninstall() == 0
    assert not svc.plist.exists() and svc.label not in svc.launchctl.agents
    assert (svc.home / "keep.txt").read_text() == "x"


def test_stop_start_restart(env) -> None:
    svc, _ = env
    assert svc.start() == 1  # not installed
    svc.install("127.0.0.1", 8765)
    assert svc.stop() == 0 and svc.launchctl.verbs()[-1] == "bootout"
    assert svc.start() == 0 and svc.launchctl.verbs()[-1] == "bootstrap"
    assert svc.restart() == 0 and svc.launchctl.verbs()[-1] == "kickstart"
    assert svc.launchctl.calls[-1][:3] == ["launchctl", "kickstart", "-k"]


def test_status(env) -> None:
    svc, out = env
    assert svc.status() == 3 and "not installed" in out[0]
    svc.install("127.0.0.1", 8765)
    out.clear()

    def fetch(url: str):
        if url.endswith("/health"):
            return {"version": "0.1"}
        return {"status": "up_to_date", "current": "abcdef1234"}

    assert svc.status(fetch=fetch) == 0
    text = "\n".join(out)
    assert "pid 4242" in text and "http://127.0.0.1:8765" in text
    assert "version: abcdef1" in text and "self-update: available" in text
    assert "claude" in text
    out.clear()
    svc.status(fetch=lambda url: {"status": "unavailable", "reason": "the server runs with --reload"} if "update" in url else {"version": "1"})
    assert any("unavailable (the server runs with --reload)" in line for line in out)


def test_status_not_running(env) -> None:
    svc, out = env
    svc.install("127.0.0.1", 8765)
    svc.launchctl.agents.clear()
    out.clear()
    assert svc.status(fetch=lambda url: None) == 3
    assert "stopped" in out[0] and "mifal service start" in out[0]


def test_status_blocked_update(env) -> None:
    svc, out = env
    svc.install("127.0.0.1", 8765)
    out.clear()
    svc.status(fetch=lambda url: {"status": "blocked", "reason": "dirty tree"} if "update" in url else {"version": "1"})
    assert any("self-update: blocked (dirty tree)" in line for line in out)


def test_install_retries_bootstrap(env) -> None:
    svc, out = env
    svc.sleep = lambda s: None
    svc.install("127.0.0.1", 8765)
    real = svc.launchctl.bootstrap
    fails = [2]

    def flaky(plist):
        if fails[0]:
            fails[0] -= 1
            raise service.ServiceError("Input/output error")
        real(plist)

    svc.launchctl.bootstrap = flaky
    assert svc.install("127.0.0.1", 9000) == 0
    assert any("restarting the server" in line for line in out)
    assert svc.launchctl.loaded(svc.label)


def test_logs_tail(env) -> None:
    svc, out = env
    assert svc.logs() == 1
    service.log_path(svc.home).parent.mkdir(parents=True)
    service.log_path(svc.home).write_text("\n".join(f"line {i}" for i in range(10)))
    assert svc.logs(lines=3) == 0
    assert out[-1] == "line 7\nline 8\nline 9"


def test_other_platform_prints_plain_command(env) -> None:
    svc, out = env
    svc.platform = "linux"
    for call in (lambda: svc.install("127.0.0.1", 8765), svc.uninstall, svc.start, svc.stop, svc.restart, svc.status):
        out.clear()
        assert call() == 0
        assert "not supported yet" in out[0] and service.PLAIN_COMMAND in out[1]
    assert not svc.plist.exists() and svc.launchctl.calls == []


def test_live_owner_refused(env, monkeypatch) -> None:
    monkeypatch.setattr(service, "http_get_json", lambda url: {"status": "ok"})
    svc, out = env
    svc.home.mkdir()
    service.write_server_file(svc.home, host="127.0.0.1", port=8765, how="dev --reload", pid=os.getppid())
    assert svc.install("127.0.0.1", 8765) == 1
    assert f"pid {os.getppid()}" in out[-2] and "dev --reload" in out[-2]
    assert not svc.plist.exists()
    svc.plist.parent.mkdir(parents=True)
    svc.plist.write_bytes(b"x")
    assert svc.start() == 1


def test_stale_owner_ignored(tmp_path: Path) -> None:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    service.write_server_file(tmp_path, host="h", port=1, how="manual", pid=proc.pid)
    assert service.live_owner(tmp_path) is None


def test_alive_pid_without_a_health_answer_is_stale(tmp_path: Path) -> None:
    seen: list[str] = []
    service.write_server_file(tmp_path, host="127.0.0.1", port=8765, how="manual", pid=os.getppid())
    assert service.live_owner(tmp_path, probe=lambda url: seen.append(url)) is None  # a reused pid
    assert seen == ["http://127.0.0.1:8765/api/health"]


def test_alive_pid_with_a_health_answer_is_the_owner(tmp_path: Path) -> None:
    service.write_server_file(tmp_path, host="0.0.0.0", port=9, how="manual", pid=os.getppid())
    seen: list[str] = []
    owner = service.live_owner(tmp_path, probe=lambda url: seen.append(url) or {"status": "ok"})
    assert owner is not None and owner["pid"] == os.getppid()
    assert seen == ["http://127.0.0.1:9/api/health"]


def test_alive_pid_without_a_port_is_trusted(tmp_path: Path) -> None:
    service.server_file(tmp_path).write_text(json.dumps({"pid": os.getppid(), "how": "manual"}), encoding="utf-8")
    assert service.live_owner(tmp_path, probe=lambda url: None) is not None


def test_serves_tailnet_passes_the_configured_port(env, monkeypatch) -> None:
    from mifal import tailscale

    svc, _ = env
    svc.tailscale_check = None
    seen: list[int | None] = []
    monkeypatch.setattr(tailscale.Tailscale, "is_serving", lambda self, port=None: seen.append(port) or True)
    monkeypatch.setattr(svc, "_configured_address", lambda: ("127.0.0.1", 9123))
    assert svc._serves_tailnet() is True
    assert seen == [9123]


def test_own_pid_is_not_an_owner_and_clear(tmp_path: Path) -> None:
    service.write_server_file(tmp_path, host="h", port=1, how="manual")
    assert service.live_owner(tmp_path) is None  # same pid: a re-exec
    service.clear_server_file(tmp_path)
    assert not service.server_file(tmp_path).exists()


def test_how_started() -> None:
    assert service.how_started({"MIFAL_SERVICE": "1"}) == "service"
    assert service.how_started({"MIFAL_RELOAD": "1"}) == "dev --reload"
    assert service.how_started({}) == "manual"


@pytest.mark.parametrize("command", ["serve", "ui"])
def test_serve_refuses_a_second_server(tmp_path: Path, monkeypatch, command: str) -> None:
    monkeypatch.setattr(service, "http_get_json", lambda url: {"status": "ok"})
    home = tmp_path / "home"
    monkeypatch.setenv("MIFAL_HOME", str(home))
    home.mkdir()
    service.write_server_file(home, host="127.0.0.1", port=8765, how="service", pid=os.getppid())
    res = CliRunner().invoke(app, [command, "--no-open"])
    assert res.exit_code == 1
    assert "already served by" in res.output and str(os.getppid()) in res.output
    assert ("mifal ui is now mifal serve" in res.output) == (command == "ui")


def test_ui_alias_is_hidden_from_help() -> None:
    out = CliRunner().invoke(app, ["--help"]).output
    commands = [line.split()[0] for line in out.splitlines() if line.startswith("  ") and line.split()]
    assert "serve" in commands and "ui" not in commands


def test_cli_service_not_darwin(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "platform", "linux")
    res = CliRunner().invoke(app, ["service", "status"])
    assert res.exit_code == 0 and "not supported yet" in res.output


def test_reexec_keeps_module_form(monkeypatch) -> None:
    from mifal import self_update

    seen: dict = {}
    monkeypatch.setattr(sys, "orig_argv", ["/venv/bin/python", "-m", "mifal", "ui", "--no-open"], raising=False)
    monkeypatch.setattr(os, "execv", lambda exe, argv: seen.update(exe=exe, argv=argv))
    self_update.reexec()
    assert seen["argv"] == [sys.executable, "-m", "mifal", "ui", "--no-open"]


class FakeRlimit:
    """A stand-in for the `resource` module: refuses soft limits above `max_soft`, like macOS above maxfilesperproc."""

    RLIMIT_NOFILE = 8
    RLIM_INFINITY = -1

    def __init__(self, soft: int, hard: int, max_soft: int | None = None) -> None:
        self.soft, self.hard, self.max_soft = soft, hard, max_soft
        self.calls: list[tuple[int, int]] = []

    def getrlimit(self, which: int) -> tuple[int, int]:
        return self.soft, self.hard

    def setrlimit(self, which: int, limits: tuple[int, int]) -> None:
        self.calls.append(limits)
        if self.max_soft is not None and limits[0] > self.max_soft:
            raise ValueError("not allowed")
        self.soft = limits[0]


def test_open_file_limit_is_raised_from_launchds_256() -> None:
    fake = FakeRlimit(256, FakeRlimit.RLIM_INFINITY, max_soft=61440)
    assert service.raise_open_file_limit(fake) == 61440
    assert fake.soft == 61440 and fake.calls == [(65536, -1), (61440, -1)]


def test_open_file_limit_stays_under_the_hard_limit_and_is_never_lowered() -> None:
    capped = FakeRlimit(256, 4096)
    assert service.raise_open_file_limit(capped) == 4096 and capped.calls == [(4096, 4096)]
    high = FakeRlimit(1048576, FakeRlimit.RLIM_INFINITY)
    assert service.raise_open_file_limit(high) is None and high.calls == []
    unlimited = FakeRlimit(FakeRlimit.RLIM_INFINITY, FakeRlimit.RLIM_INFINITY)
    assert service.raise_open_file_limit(unlimited) is None


def test_open_file_limit_unchanged_when_every_value_is_refused() -> None:
    fake = FakeRlimit(256, FakeRlimit.RLIM_INFINITY, max_soft=300)
    assert service.raise_open_file_limit(fake) is None and fake.soft == 256


def test_install_on_an_unchanged_plist_starts_a_job_that_is_loaded_but_not_running(env) -> None:
    svc, out = env
    svc.install("127.0.0.1", 8765)
    started: set[str] = set()
    real = svc.launchctl._run

    def run(args):
        if args[1] == "kickstart":
            started.add(args[-1].split("/")[-1])
        proc = real(args)
        if args[1] == "print" and proc.returncode == 0 and args[-1].split("/")[-1] not in started:
            return subprocess.CompletedProcess(args, 0, "gui/501/x = {\n\tstate = not running\n}\n", "")
        return proc

    svc.launchctl.run = run
    out.clear()
    assert svc.install("127.0.0.1", 8765) == 0
    assert svc.launchctl.verbs() == ["bootstrap", "kickstart"]
    assert not any("nothing to change" in line for line in out)


def test_install_says_it_is_waiting_before_it_polls(env) -> None:
    svc, out = env
    _tailscale_on(svc)
    from mifal import tailscale

    clock = _Clock()
    svc.clock, svc.sleep = clock, clock.sleep
    seen: list[str] = []
    svc.fetch = lambda url: seen.append(out[-1]) or {"version": "0"}
    svc.tailscale_check = lambda: seen.append(out[-1]) or True
    node = tailscale.TsNode(dns_name="mac.tail1.ts.net", login="me@x")
    original = tailscale.Tailscale.status
    tailscale.Tailscale.status = lambda self: node  # type: ignore[method-assign]
    try:
        assert svc.install("127.0.0.1", 8765) == 0
    finally:
        tailscale.Tailscale.status = original  # type: ignore[method-assign]
    assert seen[0] == "waiting for the server (up to 30s)..."
    assert seen[-1] == "waiting for the tailnet (up to 30s)..."


# -- default port 4995 and the plist-to-settings migration (#1111) ------------------------------------------------


def _write_plist(path, port):
    import plistlib

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps({"ProgramArguments": ["python", "-m", "mifal", "serve", "--host", "127.0.0.1", "--port", str(port)]}))


def test_default_port_is_4995():
    from mifal.config import DEFAULT_PORT
    from mifal.schemas import GlobalSettings

    assert DEFAULT_PORT == 4995
    assert GlobalSettings().port == DEFAULT_PORT


def test_plist_port_is_saved_once_when_settings_were_never_saved(tmp_path):
    from mifal import issue_client as ic
    from mifal.home import global_settings_saved, load_global_settings, open_home

    h = open_home(tmp_path / "home")
    agents = tmp_path / "agents"
    _write_plist(service.plist_path(h.root, agents), 8765)
    assert service.migrate_port_from_plist(h, agents) is True
    assert global_settings_saved(h)
    assert load_global_settings(h).port == 8765
    assert ic.server_url(load_global_settings(h).port, None) == "http://127.0.0.1:8765"
    _write_plist(service.plist_path(h.root, agents), 9999)
    assert service.migrate_port_from_plist(h, agents) is False
    assert load_global_settings(h).port == 8765


def test_no_plist_saves_nothing_and_keeps_the_default(tmp_path):
    from mifal.home import global_settings_saved, load_global_settings, open_home

    h = open_home(tmp_path / "home")
    assert service.migrate_port_from_plist(h, tmp_path / "agents") is False
    assert not global_settings_saved(h)
    assert load_global_settings(h).port == 4995


def test_saved_settings_are_not_overwritten_by_the_plist(tmp_path):
    from mifal.home import GlobalSettings, load_global_settings, open_home, save_global_settings

    h = open_home(tmp_path / "home")
    save_global_settings(h, GlobalSettings(port=8765))
    agents = tmp_path / "agents"
    _write_plist(service.plist_path(h.root, agents), 7000)
    assert service.migrate_port_from_plist(h, agents) is False
    assert load_global_settings(h).port == 8765


def test_a_broken_plist_saves_nothing(tmp_path):
    from mifal.home import global_settings_saved, open_home

    h = open_home(tmp_path / "home")
    agents = tmp_path / "agents"
    p = service.plist_path(h.root, agents)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"\x00garbage")
    assert service.migrate_port_from_plist(h, agents) is False
    assert not global_settings_saved(h)


def test_help_names_the_default_port():
    from typer.testing import CliRunner

    from mifal.cli import app

    for args in (["serve", "--help"], ["service", "install", "--help"]):
        assert "4995" in CliRunner().invoke(app, args).output


def test_service_install_keeps_the_plist_port_when_settings_were_never_saved(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from mifal.cli import app
    from mifal.home import global_settings_saved, load_global_settings, open_home

    home = tmp_path / "home"
    agents = tmp_path / "agents"
    monkeypatch.setattr(service, "launch_agents_dir", lambda: agents)
    _write_plist(service.plist_path(open_home(home).root, agents), 8765)
    res = CliRunner().invoke(app, ["service", "install", "--dry-run", "--home", str(home)])
    assert res.exit_code == 0, res.output
    assert ":8765" in res.output
    assert ":4995" not in res.output
    assert load_global_settings(open_home(home)).port == 8765


def test_service_install_without_a_plist_uses_the_default_and_saves_nothing(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from mifal.cli import app
    from mifal.home import global_settings_saved, open_home

    home = tmp_path / "home"
    monkeypatch.setattr(service, "launch_agents_dir", lambda: tmp_path / "agents")
    res = CliRunner().invoke(app, ["service", "install", "--dry-run", "--home", str(home)])
    assert res.exit_code == 0, res.output
    assert ":4995" in res.output
    assert not global_settings_saved(open_home(home))
