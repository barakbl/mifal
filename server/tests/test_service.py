"""`mifal service`: plist generation, the commands with `launchctl` faked, one server per home. All on tmp dirs."""

from __future__ import annotations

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
    )
    return svc, out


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


def test_live_owner_refused(env) -> None:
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
    commands = [line.split()[1] for line in out.splitlines() if line.startswith("│ ") and len(line.split()) > 1]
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
