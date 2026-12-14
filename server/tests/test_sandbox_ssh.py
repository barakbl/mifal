"""Issue #638: remote sandboxes over ssh (docs/sandbox.md), against a fake ssh host (ssh_helpers.py). Nothing here
touches the real ~/.ssh or a real host; waits poll with a deadline."""

from __future__ import annotations

import shutil
import socket
import stat
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import yaml
from cli_helpers import make_git_repo, sh
from ssh_helpers import FakeHost, fake_ssh, free_port, pid_alive  # noqa: F401 - fake_ssh is a fixture

from mifal import sandbox as sb
from mifal import sandbox_ssh as ssh
from mifal.config import load_project
from mifal.schemas import SandboxConfig, SshSpec
from mifal.vcs.git import GitCli

SEEDS = Path(sb.__file__).parent / "seeds" / "sandbox"
SERVE = "exec python3 -m http.server $PORT --bind 127.0.0.1"


@pytest.fixture
def project(tmp_path: Path):
    return load_project(make_git_repo(tmp_path / "repo", origin=True))


def origin_of(project) -> str:
    return str(project.root.parent / "repo-origin.git")


def poll(check, what: str, seconds: float = 20.0) -> None:
    stop = threading.Event()
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, what
        stop.wait(0.05)


def make_ssh_sandbox(project, template: str = "ssh-process", name: str = "remote", ship: str = "auto", repo_url: str = "",
                     start: str = SERVE, seed: str = 'echo seeded > "$DATA/seed.txt"', extra: str = "",
                     port: int | None = None) -> int:
    """A sandbox folder from the template with its CONFIG block filled in; returns the remote port."""
    folder = project.mifal_dir / "sandbox" / name
    folder.mkdir(parents=True, exist_ok=True)
    port = port or free_port()
    (folder / "sandbox.yaml").write_text(
        f"kind: ssh\nhost: fakehost\nremote_dir: ~/sb/{name}\nremote_port: {port}\nready_timeout_s: 30\n{extra}",
        encoding="utf-8",
    )
    text = (SEEDS / f"{template}.sh.example").read_text(encoding="utf-8")
    text = text.replace('SHIP="auto"', f'SHIP="{ship}"').replace('REPO_URL=""', f'REPO_URL="{repo_url}"')
    lines = []
    config = True  # only the CONFIG block: the remote scripts below it have lines that start the same way
    for line in text.splitlines():
        config = config and not line.startswith("DIR=")
        if config and line.startswith("SEED_CMD="):
            line = f"SEED_CMD='{seed}'"
        elif config and line.startswith("START_CMD="):
            line = f"START_CMD='{start}'"
        lines.append(line)
    script = folder / "sandbox.sh"
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return port


def fetch(url: str) -> int:
    with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 - the test's own loopback url
        return resp.status


def spec(**kw) -> SshSpec:
    base = {"host": "fakehost", "remote_dir": "~/sb/app", "remote_port": free_port()}
    return SshSpec(**{**base, **kw})


def up(project):
    """start_and_wait on HEAD; the caller must bring_down."""
    target = sb.new_target(project, "remote")
    lines: list[str] = []
    res = sb.start_and_wait(project, target, GitCli(project.root).rev_parse("HEAD"), project.root, lines.append)
    return target, res, lines


# -- config -----------------------------------------------------------------------------------------


def test_ssh_config_requires_host_dir_and_port():
    for missing in ("host", "remote_dir", "remote_port"):
        data = {"kind": "ssh", "host": "h", "remote_dir": "~/sb/x", "remote_port": 8000}
        del data[missing]
        with pytest.raises(ValueError, match=missing):
            SandboxConfig.model_validate(data)


@pytest.mark.parametrize("field,value", [
    ("host", "-oProxyCommand=evil"), ("host", "a b"), ("host", "a\nProxyCommand x"), ("user", "-x"),
    ("identity_file", "/k\nHost *"), ("remote_dir", "/"), ("remote_dir", "~"), ("remote_dir", "~/"), ("remote_dir", "/tmp"),
    ("remote_dir", "~/a/../.."), ("remote_dir", "~/a b/c"),
])
def test_ssh_config_rejects_option_and_path_injection(field, value):
    data = {"kind": "ssh", "host": "h", "remote_dir": "~/sb/x", "remote_port": 8000, field: value}
    with pytest.raises(ValueError):
        SandboxConfig.model_validate(data)


def test_a_direct_url_is_required_without_a_tunnel():
    base = {"kind": "ssh", "host": "h", "remote_dir": "/srv/sb", "remote_port": 8000, "tunnel": False}
    with pytest.raises(ValueError, match="direct URL"):
        SandboxConfig.model_validate(base)
    with pytest.raises(ValueError, match="direct URL"):
        SandboxConfig.model_validate({**base, "url": "http://h:{port}"})
    assert SandboxConfig.model_validate({**base, "url": "http://h.tailnet:8000"}).tunnel is False


def test_a_bad_ssh_config_shows_in_problems(project, fake_ssh):
    make_ssh_sandbox(project)
    (project.mifal_dir / "sandbox" / "remote" / "sandbox.yaml").write_text("kind: ssh\nhost: h\n", encoding="utf-8")
    assert "remote_dir" in sb.problems(project, "remote")[0]


def test_the_ssh_spec_rejects_injection():
    with pytest.raises(ValueError):
        SshSpec(host="-oProxyCommand=x")
    with pytest.raises(ValueError):
        SshSpec(host="h", user="a\nb")


# -- the access test --------------------------------------------------------------------------------


def test_access_ok_passes_options_and_the_destination(fake_ssh):
    res = ssh.check_access(SshSpec(host="fakehost", user="deploy", ssh_port=2222, identity_file="/k/id"))
    assert res.ok and "deploy@fakehost" in res.summary
    argv = fake_ssh.calls()[-1]["argv"]
    assert argv[:4] == ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    assert argv[4:8] == ["-p", "2222", "-i", "/k/id"] and argv[-3:] == ["--", "deploy@fakehost", "true"]


def test_access_denied_says_to_load_the_key(fake_ssh, monkeypatch):
    fake_ssh.fail("deploy@fakehost: Permission denied (publickey).")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/agent")
    res = ssh.check_access(SshSpec(host="fakehost"))
    assert not res.ok and "ssh-add" in res.hint and not res.missing_alias
    monkeypatch.delenv("SSH_AUTH_SOCK")
    assert "SSH_AUTH_SOCK" in ssh.check_access(SshSpec(host="fakehost")).hint


def test_access_unknown_host_key_and_alias(fake_ssh, monkeypatch):
    fake_ssh.fail("Host key verification failed.")
    assert "ssh fakehost" in ssh.check_access(SshSpec(host="fakehost")).hint
    fake_ssh.fail("ssh: Could not resolve hostname nope: Name or service not known")
    res = ssh.check_access(SshSpec(host="nope"))
    assert res.missing_alias and "~/.ssh/config" in res.hint


# -- host prerequisites -----------------------------------------------------------------------------


def tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_prerequisites_all_met_changes_nothing_on_the_host(fake_ssh):
    res = ssh.check_prerequisites(spec(ship="git"))
    assert res.ok, res.summary
    assert {i.id for i in res.items} == {"git", "port", "writable", "disk"} and all(i.ok for i in res.items)
    assert tree(fake_ssh.root) == []  # never mkdir, install or write


def test_prerequisites_list_what_is_missing_with_the_fix(fake_ssh, monkeypatch):
    # a stripped PATH: git, rsync and docker are not found on the "host"
    stripped = fake_ssh.bin.parent / "stripped"
    stripped.mkdir()
    for tool in ("bash", "uname", "df", "awk", "dirname", "grep", "python3", "env", "ss", "lsof", "cat", "tail"):
        found = shutil.which(tool)
        if found:
            (stripped / tool).symlink_to(found)
    monkeypatch.setenv("PATH", f"{fake_ssh.bin}:{stripped}")
    res = ssh.check_prerequisites(spec(template="ssh-compose"))
    by = {i.id: i for i in res.items}
    assert not res.ok
    assert not by["git-or-rsync"].ok and "install" in by["git-or-rsync"].fix
    assert not by["docker"].ok and "docker" in by["docker"].fix.lower()
    assert not by["compose"].ok and by["compose"].fix
    assert by["port"].ok and by["disk"].ok
    assert tree(fake_ssh.root) == []


def test_prerequisites_compose_ok_with_a_docker_on_the_host(fake_ssh):
    fake_ssh.add_command("docker", "exit 0")
    res = ssh.check_prerequisites(spec(template="ssh-compose", ship="git"))
    assert res.ok, res.summary
    assert {"docker", "compose"} <= {i.id for i in res.items}


def test_prerequisites_report_a_busy_port_and_low_disk(fake_ssh):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        busy = s.getsockname()[1]
        res = ssh.check_prerequisites(spec(ship="git", remote_port=busy, min_disk_mb=10**9))
    by = {i.id: i for i in res.items}
    assert not res.ok and not by["port"].ok and "remote_port" in by["port"].fix
    assert not by["disk"].ok and "MB free" in by["disk"].detail and by["disk"].fix


def test_prerequisites_when_ssh_fails(fake_ssh):
    fake_ssh.fail("Permission denied (publickey).")
    res = ssh.check_prerequisites(spec())
    assert not res.ok and "Permission denied" in res.summary and res.items == []


def test_prerequisites_need_dir_and_port(fake_ssh):
    with pytest.raises(ssh.SshError):
        ssh.check_prerequisites(SshSpec(host="fakehost"))


# -- ~/.ssh/config ----------------------------------------------------------------------------------


def test_config_block_preview_writes_nothing(fake_ssh):
    shown = ssh.preview_config_block(SshSpec(
        host="stage", hostname="10.0.0.5", user="deploy", ssh_port=2200, identity_file="/home/me/.ssh/id_ed25519",
    ))
    assert shown.block == (
        "Host stage\n    HostName 10.0.0.5\n    User deploy\n    Port 2200\n"
        "    IdentityFile /home/me/.ssh/id_ed25519\n    IdentitiesOnly yes\n"
    )
    assert not shown.exists and not Path(shown.path).exists()
    assert "IdentitiesOnly" not in ssh.config_block(SshSpec(host="stage"))


def test_config_block_is_written_only_with_confirm_and_never_twice(fake_ssh):
    s = SshSpec(host="stage", hostname="10.0.0.5")
    with pytest.raises(ssh.SshError, match="confirm"):
        ssh.write_config_block(s, confirm=False)
    path = ssh.config_path()
    assert not path.exists()
    written = ssh.write_config_block(s, confirm=True)
    assert written.exists and "HostName 10.0.0.5" in path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with pytest.raises(ssh.SshExists):
        ssh.write_config_block(s, confirm=True)
    ssh.write_config_block(SshSpec(host="other"), confirm=True)  # appended after a blank line
    text = path.read_text()
    assert text.count("Host stage") == 1 and "\n\nHost other\n" in text
    assert ssh.preview_config_block(s).exists


def test_config_block_alias_cannot_be_a_pattern(fake_ssh):
    with pytest.raises(ssh.SshError):
        ssh.config_block(SshSpec(host="*"))


# -- up / down through the template -----------------------------------------------------------------


def test_process_template_ships_by_git_runs_through_the_tunnel_and_cleans_up(project, fake_ssh):
    port = make_ssh_sandbox(project, ship="git", repo_url=origin_of(project))
    host_dir = fake_ssh.root / "sb" / "remote"
    target, res, lines = up(project)
    try:
        assert res.status == "ok", (res, lines)
        assert target.url == f"http://127.0.0.1:{target.local_port}" and target.port == port
        assert fetch(target.url) == 200  # through the tunnel
        assert (host_dir / "src" / "README.md").is_file() and (host_dir / "data" / "seed.txt").read_text() == "seeded\n"
        (tunnel,) = fake_ssh.tunnel_calls()
        assert f"{target.local_port}:127.0.0.1:{port}" in tunnel["argv"] and "ExitOnForwardFailure=yes" in tunnel["argv"]
        assert sb.run(project, target, "status", timeout_s=30).status == "ok"
    finally:
        down = sb.bring_down(project, target)
    assert down.status == "ok"
    assert not (host_dir / "data").exists() and (host_dir / "src").is_dir()  # data removed, src kept
    poll(lambda: not pid_alive(tunnel["pid"]), "the tunnel process is gone after down")
    assert target.tunnel is not None and target.tunnel.proc is None
    with pytest.raises(OSError):
        fetch(target.url)  # the app and the tunnel are gone


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_process_template_ships_by_rsync(project, fake_ssh):
    make_ssh_sandbox(project, ship="rsync")
    host_dir = fake_ssh.root / "sb" / "remote"
    target, res, lines = up(project)
    try:
        assert res.status == "ok", (res, lines)
        assert (host_dir / "src" / "README.md").is_file() and not (host_dir / "src" / ".git").exists()
        assert fetch(target.url) == 200
    finally:
        sb.bring_down(project, target)
    assert not (host_dir / "data").exists()


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_auto_falls_back_to_rsync_without_a_repo_url(project, fake_ssh):
    make_ssh_sandbox(project, ship="auto", repo_url="")
    target, res, lines = up(project)
    try:
        assert res.status == "ok", (res, lines)
        assert (fake_ssh.root / "sb" / "remote" / "src" / "README.md").is_file()
    finally:
        sb.bring_down(project, target)


def test_no_tunnel_is_opened_for_a_failed_up(project, fake_ssh):
    make_ssh_sandbox(project, ship="git", repo_url="/nonexistent/repo.git")
    target, res, lines = up(project)
    try:
        assert res.status == "failed" and "git fetch" in res.summary
        assert fake_ssh.tunnel_calls() == []  # no tunnel for an app that never started
    finally:
        sb.bring_down(project, target)


def test_a_failing_seed_is_reported_with_its_output(project, fake_ssh):
    make_ssh_sandbox(project, ship="git", repo_url=origin_of(project), seed="echo boom >&2; exit 1")
    target, res, lines = up(project)
    try:
        assert res.status == "failed" and "starting the app" in res.summary
        assert "seed command failed" in (res.logs_hint or "") + "\n".join(lines)
    finally:
        sb.bring_down(project, target)


def test_the_tunnel_is_closed_also_when_the_app_never_answers(project, fake_ssh):
    make_ssh_sandbox(project, ship="git", repo_url=origin_of(project), start="sleep 600")
    cfg_path = project.mifal_dir / "sandbox" / "remote" / "sandbox.yaml"
    cfg_path.write_text(cfg_path.read_text().replace("ready_timeout_s: 30", "ready_timeout_s: 1"), encoding="utf-8")
    target, res, lines = up(project)
    try:
        assert res.status == "failed" and "did not answer" in res.summary
        (tunnel,) = fake_ssh.tunnel_calls()
    finally:
        sb.bring_down(project, target)
    poll(lambda: not pid_alive(tunnel["pid"]), "the tunnel process is gone")


def test_the_tunnel_is_closed_when_down_fails(project, fake_ssh):
    make_ssh_sandbox(project, ship="git", repo_url=origin_of(project))
    target, res, lines = up(project)
    assert res.status == "ok", (res, lines)
    (tunnel,) = fake_ssh.tunnel_calls()
    fake_ssh.fail("Connection refused", after=len(fake_ssh.calls()))
    down = sb.bring_down(project, target)
    assert down.status == "failed"
    poll(lambda: not pid_alive(tunnel["pid"]), "the tunnel process is gone")
    fake_ssh.heal()
    sb.run(project, target, "down")  # stop the app the failed down left behind


def test_a_tunnel_that_cannot_open_is_a_failed_result(project, fake_ssh):
    make_ssh_sandbox(project, ship="git", repo_url=origin_of(project))
    # up takes three ssh calls (prepare, ship, start); the tunnel is the fourth and fails
    fake_ssh.fail("bind: Address already in use. Permission denied (publickey).", after=3)
    target, res, lines = up(project)
    fake_ssh.heal()
    try:
        assert res.status == "failed" and "tunnel exited" in res.summary and "Permission denied" in res.summary
        assert res.logs_hint and "listens on port" in res.logs_hint and "is free" in res.logs_hint
        assert any("The tunnel could not open" in line for line in lines)
    finally:
        sb.bring_down(project, target)


def test_a_direct_url_opens_no_tunnel(project, fake_ssh):
    port = make_ssh_sandbox(project, ship="git", repo_url=origin_of(project))
    cfg_path = project.mifal_dir / "sandbox" / "remote" / "sandbox.yaml"
    cfg_path.write_text(cfg_path.read_text() + f"tunnel: false\nurl: http://127.0.0.1:{port}\n", encoding="utf-8")
    target, res, lines = up(project)
    try:
        assert res.status == "ok", (res, lines)
        assert target.url == f"http://127.0.0.1:{port}" and target.local_port is None
        assert fake_ssh.tunnel_calls() == []
        assert fetch(target.url) == 200
    finally:
        sb.bring_down(project, target)


def test_the_script_gets_the_ssh_environment(project, fake_ssh):
    make_ssh_sandbox(project, extra="user: deploy\nssh_port: 2222\nidentity_file: /keys/id\n")
    target = sb.new_target(project, "remote")
    env = sb._env(project, target)
    assert env["MIFAL_SANDBOX_HOST"] == "deploy@fakehost" and env["MIFAL_SANDBOX_REMOTE_DIR"] == "~/sb/remote"
    assert env["MIFAL_SANDBOX_SSH_OPTS"] == "-o BatchMode=yes -o ConnectTimeout=10 -p 2222 -i /keys/id"
    assert env["MIFAL_SANDBOX_PORT"] == str(target.port) and env["MIFAL_SANDBOX_LOCAL_PORT"] == str(target.local_port)
    assert target.port != target.local_port


def test_compose_template_runs_docker_compose_on_the_host(project, fake_ssh):
    # the stack is faked: `docker compose up` starts a web server where the real one would publish the app
    fake_ssh.add_command(
        "docker",
        'echo "docker $*" >> "$HOME/docker.log"\n'
        'case "$*" in *" up -d"*) ( cd /tmp && nohup python3 -m http.server "$PORT" --bind 127.0.0.1 >/dev/null 2>&1 &\n'
        '  echo $! > "$HOME/app.pid" ) ;; esac\n'
        'case "$*" in *"down -v"*) [ -f "$HOME/app.pid" ] && kill "$(cat "$HOME/app.pid")" 2>/dev/null; rm -f "$HOME/app.pid";; esac\n'
        "exit 0",
    )
    (project.root / "compose.yaml").write_text("services: {}\n")
    sh("git", "add", "compose.yaml", cwd=project.root)
    sh("git", "commit", "-m", "compose", cwd=project.root)
    port = make_ssh_sandbox(project, "ssh-compose", ship="git", repo_url=str(project.root))
    host_dir = fake_ssh.root / "sb" / "remote"
    target, res, lines = up(project)
    try:
        assert res.status == "ok", (res, lines)
        assert target.port == port and fetch(target.url) == 200
        log = (fake_ssh.root / "docker.log").read_text()
        assert f"compose -p mifal-sb-remote -f {host_dir}/src/compose.yaml up -d --build" in log
        assert "exec -T app sh -c" in log
    finally:
        down = sb.bring_down(project, target)
    assert down.status == "ok"
    assert "down -v" in (fake_ssh.root / "docker.log").read_text().splitlines()[-1]
    assert not (host_dir / "data").exists()


def test_test_checks_access_first(project, fake_ssh):
    make_ssh_sandbox(project)
    fake_ssh.fail("Permission denied (publickey).")

    class Ctx:  # sandbox.test only needs the project before the access check
        runtime = None

    Ctx.project = project
    res = sb.test(Ctx, "remote")  # type: ignore[arg-type]
    assert not res.ok and "Permission denied" in res.summary and "ssh-add" in (res.logs_hint or "")


def test_the_view_names_the_host(project, fake_ssh):
    make_ssh_sandbox(project)
    view = sb.view_of(project, "remote", "")
    assert (view.kind, view.host, view.status) == ("ssh", "fakehost", "idle")


def test_the_fixture_yaml_is_valid(project, fake_ssh):
    make_ssh_sandbox(project)
    raw = yaml.safe_load((project.mifal_dir / "sandbox" / "remote" / "sandbox.yaml").read_text())
    assert SandboxConfig.model_validate(raw).tunnel is True


def _tunnel(tmp_path: Path, monkeypatch) -> tuple[ssh.Tunnel, list[list[str]]]:
    """A tunnel whose ssh never starts (Popen fails); the argv it tried is recorded."""
    argvs: list[list[str]] = []

    def popen(argv, **kw):
        argvs.append(argv)
        raise OSError("no ssh in tests")

    monkeypatch.setattr(ssh.subprocess, "Popen", popen)
    spec = SshSpec(host="box", remote_dir="/srv/app", remote_port=8000)
    return ssh.Tunnel(spec, 18000, 8000, pid_file=tmp_path / "tunnel.pid"), argvs


def test_the_tunnel_asks_ssh_for_keepalives(tmp_path, monkeypatch):
    tunnel, argvs = _tunnel(tmp_path, monkeypatch)
    assert "could not start ssh" in tunnel.open()
    (argv,) = argvs
    assert "ServerAliveInterval=15" in argv and "ServerAliveCountMax=3" in argv


def test_a_leftover_tunnel_is_killed_on_the_next_open(tmp_path, monkeypatch):
    tunnel, _ = _tunnel(tmp_path, monkeypatch)
    (tmp_path / "tunnel.pid").write_text("424242")
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(ssh.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(ssh, "_is_ssh", lambda pid: True)
    tunnel.open()
    assert [pid for pid, _ in killed] == [424242]
    assert not (tmp_path / "tunnel.pid").exists()


def test_a_reused_pid_that_is_not_ssh_is_left_alone(tmp_path, monkeypatch):
    tunnel, _ = _tunnel(tmp_path, monkeypatch)
    (tmp_path / "tunnel.pid").write_text("424242")
    killed: list[int] = []
    monkeypatch.setattr(ssh.os, "killpg", lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(ssh, "_is_ssh", lambda pid: False)
    tunnel.open()
    assert killed == [] and not (tmp_path / "tunnel.pid").exists()
