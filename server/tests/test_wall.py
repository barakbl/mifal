"""#1472: the wall around the programs an agent starts (docs/security.md, mifal.runtime.wall).

The builders are pure functions and are checked on every system. The real tests start Python, node and shell programs inside
the wall against a stand-in server and made-up files (never a real login or the real mifal home), and skip where this system
cannot run the wall (`wall.check()`). No sleeps: waits poll with a deadline."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness

from mifal.runtime import port_blocks, wall, wall_count, wall_watch

STATUS = wall.check()
real = pytest.mark.skipif(not STATUS.ok, reason=f"no wall on this system: {STATUS.detail}")
counting = pytest.mark.skipif(not (STATUS.ok and STATUS.counts), reason=f"this system's wall cannot count here: {STATUS.no_count or 'only macOS and Linux can'}")
DEADLINE_S = 30


def until(condition, what: str, deadline_s: float = DEADLINE_S, detail=None) -> None:
    """Poll with a deadline (the clock only bounds the wait; it is never asserted). `detail()` adds what to show when it ends."""
    end = time.monotonic() + deadline_s
    while not condition():
        assert time.monotonic() < end, f"timed out: {what}" + (f"\n{detail()}" if detail else "")
        threading.Event().wait(0.05)


@pytest.fixture(autouse=True)
def _no_watcher_left(monkeypatch):
    monkeypatch.setattr(port_blocks, "port_busy", lambda port: False)  # a machine's real ports must not decide a test
    monkeypatch.setattr(port_blocks, "_service_ports", lambda: {8765})
    yield
    wall_watch.watcher.stop()


# ---- the builders (every system) ---------------------------------------------------------------------------------------


def policy(tmp_path: Path, mode: str = "on", **kw) -> wall.Policy:
    home = tmp_path / "mifal-home"
    user = tmp_path / "user"
    for d in (home, user):
        d.mkdir(exist_ok=True)
    return wall.default_policy(mode, home=home, user_home=user, ports=kw.pop("ports", [8765, 8443]), environ={}, **kw)


def test_the_closed_set_is_mifals_ports_mifals_home_and_the_login_folders(tmp_path):
    p = policy(tmp_path)
    user, home = wall.real(tmp_path / "user"), wall.real(tmp_path / "mifal-home")
    assert p.ports == (8443, 8765)
    for closed in (home, f"{user}/.ssh", f"{user}/.claude", f"{user}/.claude.json", f"{user}/.config/gh", f"{user}/Library/Keychains"):
        assert closed in p.closed
    assert f"{user}/.claude/shell-snapshots" in p.reopen  # what Claude Code needs to start its shell
    assert p.reopen_read == (f"{home}/brain", f"{user}/.claude/rm-guard")


def test_default_ports_hold_the_service_the_tailscale_port_mifal_port_and_the_saved_port(tmp_path):
    assert wall.default_ports(None, {}) == (8443, 8765)
    assert wall.default_ports(None, {"MIFAL_PORT": "9123"}) == (8443, 8765, 9123)
    assert wall.default_ports(None, {"MIFAL_PORT": "nope"}) == (8443, 8765)


def test_macos_profile_on_denies_every_port_and_folder_with_the_step_tag_and_reopens_after(tmp_path):
    p = policy(tmp_path, reopen=[tmp_path / "tmp-block"])
    text = wall.macos_profile(p)
    lines = text.splitlines()
    assert lines[:2] == ["(version 1)", "(allow default)"]
    tag = f'(with message "{p.tag}")'
    assert f'(deny network-outbound (remote ip "*:8765") {tag})' in text
    assert f'(deny network-outbound (remote ip "*:8443") {tag})' in text
    assert f'(deny file-read-data (subpath "{wall.real(tmp_path / "user" / ".ssh")}") {tag})' in text
    assert f'(deny file-write* (subpath "{wall.real(tmp_path / "mifal-home")}") {tag})' in text
    reopen = f'(allow file-read-data file-write* (subpath "{wall.real(tmp_path / "tmp-block")}"))'
    assert reopen in text and lines.index(reopen) > max(i for i, l in enumerate(lines) if l.startswith("(deny"))  # later rules win


def test_macos_profile_report_has_the_same_rules_as_allow_with_report_and_nothing_denied(tmp_path):
    on, rep = (wall.macos_profile(policy(tmp_path, m, tag="t")) for m in ("on", "report"))
    assert "(deny" not in rep
    assert rep.count("(with report)") == on.count("(deny ")  # one counted rule for every blocking rule
    assert on.replace("(deny ", "(allow ").replace(" (with message", " (with report) (with message") == rep


def test_the_ssh_agent_socket_is_closed_too(tmp_path):
    p = wall.default_policy("on", home=tmp_path, user_home=tmp_path, ports=[1], environ={"SSH_AUTH_SOCK": "/tmp/agent.sock"})
    assert '(remote unix-socket (path-literal "/tmp/agent.sock"))' in wall.macos_profile(p)


def test_linux_argv_hides_the_closed_folders_closes_the_ports_and_keeps_the_command_last(tmp_path):
    p = policy(tmp_path, reopen=[tmp_path / "block"])
    (tmp_path / "block").mkdir()
    ssh = tmp_path / "user" / ".ssh"
    ssh.mkdir()
    (tmp_path / "user" / ".claude.json").write_text("{}")
    argv = wall.linux_argv("/usr/bin/bwrap", p, ["pytest", "-q"], python="/py")
    assert argv[0] == "/usr/bin/bwrap" and argv[-2:] == ["pytest", "-q"]
    i = argv.index("--tmpfs")
    assert argv[i + 1] in p.closed and "--tmpfs" in argv
    pairs = [(argv[k], argv[k + 1]) for k in range(len(argv) - 1)]
    assert ("--tmpfs", wall.real(ssh)) in pairs
    assert any(a == "--ro-bind" and b == "/dev/null" for a, b in pairs) and wall.real(tmp_path / "user" / ".claude.json") in argv
    assert ("--bind", wall.real(tmp_path / "block")) in pairs  # reopened, after the tmpfs
    assert argv.index(wall.real(tmp_path / "block")) > argv.index("--tmpfs")
    assert argv[argv.index("--") + 1:argv.index("--") + 5] == ["/py", "-S", str(wall.LANDLOCK_LAUNCHER), "8443,8765"]


def test_off_and_a_missing_program_run_the_command_as_it_is(tmp_path, monkeypatch):
    assert wall.wrap(policy(tmp_path, "off"), ["true"]) == ["true"]
    monkeypatch.setattr(wall, "detect", lambda: None)
    assert wall.wrap(policy(tmp_path, "on"), ["true"]) == ["true"]


def test_report_on_linux_does_not_wrap_when_it_cannot_count(tmp_path, monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("bwrap", "/usr/bin/bwrap"))
    assert wall.wrap(policy(tmp_path, "report"), ["true"]) == ["true"]
    assert wall.wrap(policy(tmp_path, "on"), ["true"])[0] == "/usr/bin/bwrap"
    w = wall.Wall(policy(tmp_path, "report"), tmp_path / "wall")  # a wall that cannot count (`linux_counter` unset) builds today's command
    assert w.argv(["true"]) == ["true"] and not w.linux_counter and (w.counts == (sys.platform == "darwin"))
    assert wall.Wall(policy(tmp_path, "on"), tmp_path / "wall-on").argv(["true"])[0] == "/usr/bin/bwrap"


def test_the_linux_counter_goes_in_front_of_the_command_in_both_modes_with_the_same_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("bwrap", "/usr/bin/bwrap"))
    block = tmp_path / "block"
    block.mkdir()
    (tmp_path / "user" / ".ssh").mkdir(parents=True)
    log = tmp_path / "wall" / "blocked.log"
    seen = {}
    for mode in ("report", "on"):
        p = policy(tmp_path, mode, reopen=[block])
        argv = wall.wrap(p, ["pytest", "-q"], count_log=log)
        head = argv[:argv.index("--") + 1]
        assert argv[:3] == [sys.executable, "-S", str(wall.COUNT_LAUNCHER)] and head[3:5] == ["--log", str(log)]
        assert head[5:7] == ["--ports", "8443,8765"]
        assert argv[-2:] == ["pytest", "-q"]
        flags = [(head[i], head[i + 1]) for i in range(7, len(head) - 1, 2)]
        assert ("--closed", wall.real(tmp_path / "user" / ".ssh")) in flags and ("--reopen", wall.real(block)) in flags
        assert all(path != wall.real(tmp_path / "user" / ".gnupg") for _, path in flags)  # a folder that is not there is not listed
        seen[mode] = head
        rest = argv[len(head):]
        assert (rest[0] == "/usr/bin/bwrap") == (mode == "on")  # `report` blocks nothing; `on` keeps bwrap and Landlock behind the counter
        if mode == "on":
            assert str(wall.LANDLOCK_LAUNCHER) in rest
    assert [a for a in seen["on"] if a != "--log" and a != str(log)] == [a for a in seen["report"] if a != "--log" and a != str(log)]  # the same rule: the same tries


def test_a_wall_with_the_counter_counts_and_its_log_is_complete_when_the_command_returns(tmp_path, monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("bwrap", "/usr/bin/bwrap"))
    w = wall.Wall(policy(tmp_path, "report"), tmp_path / "wall", linux_counter=True)
    assert w.counts and not w.log_lags
    assert w.argv(["true"])[2] == str(wall.COUNT_LAUNCHER) and w.argv(["true"])[-1] == "true"
    text = wall.wrapper_script(w, "/bin/bash")
    assert "for _ in $(seq" not in text and "sleep 0.1" not in text  # no waiting for a log that is already complete
    assert wall.counter_argv(w.policy, w.log_path, python="/py")[:3] == ["/py", "-S", str(wall.COUNT_LAUNCHER)]


def test_check_says_why_the_wall_cannot_count_and_keeps_the_wall(monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("bwrap", "/usr/bin/bwrap"))
    monkeypatch.setattr(wall, "_probe", lambda kind, exe: None)
    monkeypatch.setattr(wall, "_probe_count", lambda exe: "the kernel 5.4.0 is too old to count (it needs Linux 5.9 or newer)")
    wall._started.clear()
    try:
        st = wall.check()
        assert st.ok and not st.counts and "too old to count" in st.no_count and "cannot count here" in st.detail
        monkeypatch.setattr(wall, "_probe_count", lambda exe: None)
        wall._started.clear()
        st = wall.check()
        assert st.ok and st.counts and st.no_count == ""
    finally:
        wall._started.clear()


def test_an_old_kernel_is_the_reason_before_anything_is_started(monkeypatch):
    monkeypatch.setattr(os, "uname", lambda: SimpleNamespace(release="5.4.0-182-generic", machine="x86_64"))
    assert "too old to count" in wall._probe_count("/usr/bin/bwrap")


def test_a_system_without_the_program_says_what_to_do(monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: None)
    wall._started.clear()
    st = wall.check()
    assert not st.ok and st.kind == "none" and st.detail
    text = wall.refusal_text(st)
    assert text.startswith("error: the step did not run") and " next: " in text and st.detail in text and "report or off" in text


def test_a_program_that_does_not_start_is_not_ok_and_says_why(monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("sandbox-exec", "/nonexistent/sandbox-exec"))
    wall._started.clear()
    st = wall.check()
    assert not st.ok and "did not start" in st.detail and st.fix
    assert "/nonexistent/sandbox-exec" not in wall._started


def test_the_kernels_reports_become_tagged_tries_and_duplicates_count_as_more():
    msg = "Sandbox: curl(14578) deny(1) network-outbound remote:*:8765\nmifalwall-abc"
    assert wall.TAG_PREFIX == "mifalwall-"
    assert wall_watch.parse(msg, (8765,)) == ("mifalwall-abc", "a connection to mifal's address (port 8765)", 1)
    dup = "3 duplicate reports for Sandbox: curl(14578) deny(1) network-outbound remote:*:8765\nmifalwall-abc"
    assert wall_watch.parse(dup, (8765,))[2] == 3
    assert wall_watch.parse("Sandbox: cat(1) allow file-read-data /u/.ssh/config\nmifalwall-x")[1] == "reading /u/.ssh/config"
    assert wall_watch.parse("Sandbox: cat(1) allow file-write-create /u/.ssh/x\nmifalwall-x")[1] == "writing /u/.ssh/x"
    assert wall_watch.parse("Sandbox: cat(1) deny(1) file-read-data /x") is None  # no tag: not ours
    assert wall_watch.parse("something else\nmifalwall-x") is None


def test_the_wrapper_runs_the_whole_command_line_in_the_wall_and_tells_what_was_blocked(tmp_path):
    w = wall.Wall(policy(tmp_path), tmp_path / "wall")
    text = wall.wrapper_script(w, "/bin/zsh")
    assert text.startswith("#!/bin/bash") and '"$1"' in text
    assert "/bin/zsh" in text and (str(w.profile) in text or "--bind" in text)
    assert "on purpose" in wall.BLOCKED_TEXT and "Do not try again" in wall.BLOCKED_TEXT
    report = wall.wrapper_script(wall.Wall(policy(tmp_path, "report"), tmp_path / "w2"), "/bin/bash")
    assert "[ on = on ]" in text and "[ report = on ]" in report  # the line is only for `on`: `report` blocks nothing


def test_the_wrapper_on_linux_says_the_generic_line_after_a_failing_command_and_not_after_a_passing_one(tmp_path, monkeypatch):
    monkeypatch.setattr(wall.Wall, "counts", property(lambda self: False))
    w = wall.Wall(policy(tmp_path), tmp_path / "wall")
    w.write()
    monkeypatch.setattr(wall, "detect", lambda: None)  # the command itself runs as it is: only the wrapper's line is tested
    script = tmp_path / "prefix.sh"
    script.write_text(wall.wrapper_script(w, "/bin/bash"))
    script.chmod(0o700)
    failed = subprocess.run([str(script), "exit 3"], capture_output=True, text=True, timeout=60)
    assert failed.returncode == 3 and wall.GENERIC_TEXT in failed.stderr and "on purpose" in wall.GENERIC_TEXT
    passed = subprocess.run([str(script), "echo fine"], capture_output=True, text=True, timeout=60)
    assert passed.returncode == 0 and passed.stdout.strip() == "fine" and passed.stderr == ""


def test_what_follows_the_output_of_a_failed_walled_program(tmp_path, monkeypatch):
    import asyncio

    w = wall.Wall(policy(tmp_path), tmp_path / "wall")
    w.write()
    off = wall.Wall(policy(tmp_path, "report"), tmp_path / "wall-r")
    off.write()
    monkeypatch.setattr(wall.Wall, "counts", property(lambda self: True))
    note = lambda *a, **k: asyncio.run(wall.note_after(*a, polls=2, **k))  # noqa: E731 - a failing program waits 0.2 s for the log
    assert note(None, 0, True) == "" and note(w, 0, False) == "" and note(off, 0, True) == ""  # no wall, a pass, `report`
    assert note(w, 0, True) == ""  # it failed, but nothing was blocked
    w.log_path.write_text("tried\ta connection to mifal's address (port 8765)\n")
    said = note(w, 0, True)
    assert "a connection to mifal's address (port 8765)" in said and "on purpose" in said and "Do not try again" in said
    assert note(w, 1, True) == ""  # that try was before this program
    monkeypatch.setattr(wall.Wall, "counts", property(lambda self: False))
    assert note(w, 0, True) == wall.GENERIC_TEXT  # Linux cannot tell what: the generic line


def test_the_wall_works_where_ci_runs_linux():
    """In CI's `wall-linux` job (MIFAL_REQUIRE_WALL=1) the wall tests must run, not skip: a runner that cannot start the wall
    must fail here. Elsewhere on Linux in GitHub Actions the same check holds."""
    if not (sys.platform.startswith("linux") and os.environ.get("MIFAL_REQUIRE_WALL")):
        pytest.skip("only in the wall-linux job of CI (MIFAL_REQUIRE_WALL=1)")
    assert STATUS.ok, f"the Linux wall does not start on this runner: {STATUS.detail}"


def test_the_linux_wall_counts_where_ci_runs_linux():
    """#1578: in `wall-linux` a wall that cannot count FAILS here (the counting tests would skip) and says why."""
    if not (sys.platform.startswith("linux") and os.environ.get("MIFAL_REQUIRE_WALL")):
        pytest.skip("only in the wall-linux job of CI (MIFAL_REQUIRE_WALL=1)")
    assert STATUS.counts, f"the Linux wall cannot count on this runner: {STATUS.no_count}"


def test_a_repos_own_settings_that_replace_the_prefix_are_found(tmp_path):
    (tmp_path / ".claude").mkdir()
    assert wall.settings_clash(tmp_path) == []
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"env": {"CLAUDE_CODE_SHELL_PREFIX": "x", "OTHER": "1"}}))
    (tmp_path / ".claude" / "settings.local.json").write_text("not json")
    assert wall.settings_clash(tmp_path) == ["CLAUDE_CODE_SHELL_PREFIX"]


def test_the_contextvar_wall_wraps_run_shell_and_the_check_runner_only_inside_a_step(tmp_path, monkeypatch):
    monkeypatch.setattr(wall, "detect", lambda: ("sandbox-exec", "/usr/bin/sandbox-exec"))
    w = wall.Wall(policy(tmp_path), tmp_path / "wall")
    assert wall.wrapped(["true"]) == ["true"]
    token = wall.use(w)
    try:
        first = ["/usr/bin/sandbox-exec", "-f", str(w.profile)] if sys.platform == "darwin" else ["/usr/bin/sandbox-exec", "-p", wall.macos_profile(w.policy)]
        assert wall.wrapped(["true"]) == [*first, "true"]
        assert wall.wrapped(["bash", "-c", "x"])[-3:] == ["bash", "-c", "x"]
    finally:
        wall.reset(token)
    assert wall.wrapped(["true"]) == ["true"]
    token = wall.use(wall.Wall(policy(tmp_path, "off"), tmp_path / "wall2"))
    try:
        assert wall.wrapped(["true"]) == ["true"]  # off is no wall
    finally:
        wall.reset(token)


# ---- inside the wall (where this system has one) ------------------------------------------------------------------------


class StandIn:
    """A stand-in for mifal's server: listens on every IPv4 address and on the IPv6 loopback and greets each connection."""

    def __init__(self) -> None:
        self.v4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.v4.bind(("0.0.0.0", 0))
        self.port = self.v4.getsockname()[1]
        self.socks = [self.v4]
        try:
            v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            v6.bind(("::", self.port))
            self.socks.append(v6)
        except OSError:  # no IPv6 here, or the port is taken there: the ::1 form is skipped
            pass
        self.has_v6 = len(self.socks) == 2
        self.stop = threading.Event()
        self.threads = [threading.Thread(target=self._serve, args=(s,), name=f"standin-{i}", daemon=True) for i, s in enumerate(self.socks)]
        for s in self.socks:
            s.listen(16)
            s.settimeout(0.05)
        for t in self.threads:
            t.start()

    def _serve(self, sock: socket.socket) -> None:
        while not self.stop.is_set():
            try:
                conn, _ = sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.sendall(b"HELLO\n")

    def close(self) -> None:
        self.stop.set()
        for t in self.threads:
            t.join(5)
        for s in self.socks:
            s.close()


@pytest.fixture
def standin():
    s = StandIn()
    yield s
    s.close()


def own_address() -> str | None:
    """This computer's own LAN address (no packet is sent), or None."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        addr = s.getsockname()[0]
        return None if addr.startswith("127.") else addr
    except OSError:
        return None
    finally:
        s.close()


PY_CONNECT = (
    "import socket,sys\n"
    "try:\n"
    "    s=socket.create_connection((sys.argv[1],int(sys.argv[2])),timeout=5); print('REACHED', s.recv(16).decode().strip())\n"
    "except OSError as e:\n"
    "    print('BLOCKED', e)\n"
)
JS_CONNECT = (
    "const net=require('net');const s=net.connect({host:process.argv[2],port:+process.argv[3],timeout:5000});\n"
    "s.on('data',d=>{console.log('REACHED',String(d).trim());s.destroy()});s.on('error',e=>console.log('BLOCKED',e.code));\n"
)
SH_CONNECT = (
    "#!/bin/bash\n"
    "if exec 3<>\"/dev/tcp/$1/$2\" 2>/dev/null; then read -r line <&3; echo \"REACHED $line\"; else echo BLOCKED; fi\n"
)
PY_READ = "import sys\ntry:\n    print('READ', open(sys.argv[1]).read())\nexcept OSError as e:\n    print('DENIED', e)\n"
JS_READ = "try{console.log('READ',require('fs').readFileSync(process.argv[2],'utf8'))}catch(e){console.log('DENIED',e.code)}\n"
SH_READ = "#!/bin/bash\nif out=$(cat \"$1\" 2>/dev/null); then echo \"READ $out\"; else echo DENIED; fi\n"
PY_CHILD = (
    "import subprocess,sys\n"
    "print(subprocess.run(['/bin/sh','-c','cat \"$1\" 2>/dev/null || echo DENIED','x',sys.argv[1]],capture_output=True,text=True).stdout)\n"
)

KINDS = {
    "python": ("py", lambda: [sys.executable, "-S"], PY_CONNECT, PY_READ),
    "node": ("js", lambda: [shutil.which("node") or "node"], JS_CONNECT, JS_READ),
    "shell": ("sh", lambda: ["/bin/bash"], SH_CONNECT, SH_READ),
}


@pytest.fixture
def scene(tmp_path):
    """The made-up user: a home with login files, a mifal home with a key, a worktree and a step's temp folder."""
    user, mhome = tmp_path / "user", tmp_path / "mifal-home"
    for d in (user / ".ssh", user / ".config" / "gh", user / ".claude", mhome, tmp_path / "worktree", mhome / "tmp" / "port-block-1"):
        d.mkdir(parents=True)
    secrets = {
        "ssh": (user / ".ssh" / "id_test", "ssh-" + os.urandom(8).hex()),
        "gh": (user / ".config" / "gh" / "hosts.yml", "gh-" + os.urandom(8).hex()),
        "key": (mhome / "owner.key", "key-" + os.urandom(8).hex()),
        "claude": (user / ".claude.json", "claude-" + os.urandom(8).hex()),
    }
    for path, text in secrets.values():
        path.write_text(text)
    block = mhome / "tmp" / "port-block-1"
    (block / "scratch.txt").write_text("scratch")
    work = tmp_path / "worktree"
    (work / "readme.txt").write_text("readme")
    pol = wall.default_policy("on", home=mhome, user_home=user, ports=[], environ={}, reopen=[block])
    return pol, secrets, work, block


def probe(tmp_path: Path, kind: str, which: str, pol: wall.Policy | None, *args: str) -> str:
    ext, interp, connect, read = KINDS[kind]
    script = tmp_path / f"{which}.{ext}"
    script.write_text(connect if which == "connect" else read)
    argv = [*interp(), str(script), *args]
    if pol is not None:
        argv = wall.wrap(pol, argv)
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60, check=False, cwd=tmp_path / "worktree" if (tmp_path / "worktree").is_dir() else tmp_path)
    return done.stdout + done.stderr


def forms(standin: StandIn) -> list[str]:
    out = ["127.0.0.1", "localhost"]
    if standin.has_v6:
        out.append("::1")
    if own_address():
        out.append(own_address())
    return out


@real
@pytest.mark.parametrize("kind", ["python", "node", "shell"])
def test_mifals_address_cannot_be_reached_in_any_of_its_forms_and_another_port_can(tmp_path, scene, standin, kind):
    if kind == "node" and not shutil.which("node"):
        pytest.skip("no node here")
    pol, _, _, _ = scene
    other = StandIn()
    try:
        closed = wall.Policy(mode="on", ports=(standin.port,), closed=pol.closed, reopen=pol.reopen, tag="")
        for host in forms(standin):
            if kind == "shell" and host == "localhost":
                continue  # bash's /dev/tcp resolves localhost the same way; the numeric forms cover it
            assert "REACHED HELLO" in probe(tmp_path, kind, "connect", None, host, str(standin.port)), f"the probe itself fails for {host}"
            inside = probe(tmp_path, kind, "connect", closed, host, str(standin.port))
            assert "REACHED" not in inside and "BLOCKED" in inside, f"{kind} reached mifal's address as {host}: {inside}"
            assert "REACHED HELLO" in probe(tmp_path, kind, "connect", closed, host, str(other.port)), f"{host}: another local port must work"
    finally:
        other.close()


@real
@pytest.mark.parametrize("kind", ["python", "node", "shell"])
def test_the_closed_folders_cannot_be_read_also_through_a_link_or_a_child(tmp_path, scene, kind):
    if kind == "node" and not shutil.which("node"):
        pytest.skip("no node here")
    pol, secrets, work, _ = scene
    for name, (path, token) in secrets.items():
        assert token in probe(tmp_path, kind, "read", None, str(path)), f"the probe itself fails for {name}"
        assert token not in probe(tmp_path, kind, "read", pol, str(path)), f"{kind} read {name}"
        link = work / f"link-{name}"
        link.symlink_to(path)
        assert token not in probe(tmp_path, kind, "read", pol, str(link)), f"{kind} read {name} through a link"
    child = tmp_path / "child.py"
    child.write_text(PY_CHILD)
    for name, (path, token) in secrets.items():
        out = subprocess.run(wall.wrap(pol, [sys.executable, "-S", str(child), str(path)]), capture_output=True, text=True, timeout=60, check=False).stdout
        assert token not in out, f"a child process read {name}: {out}"


@real
def test_a_closed_folder_cannot_be_written_either(tmp_path, scene):
    pol, secrets, _, _ = scene
    target = secrets["ssh"][0].parent / "authorized_keys"
    code = f"import sys\ntry:\n    open({str(target)!r},'w').write('x'); print('WROTE')\nexcept OSError as e:\n    print('DENIED')\n"
    script = tmp_path / "w.py"
    script.write_text(code)
    out = subprocess.run(wall.wrap(pol, [sys.executable, "-S", str(script)]), capture_output=True, text=True, timeout=60, check=False).stdout
    assert not target.exists()  # on both systems the real folder is untouched
    if STATUS.kind == "sandbox-exec":
        assert "DENIED" in out  # macOS refuses the write; Linux (bwrap) hides the folder, so the write lands in an empty throwaway one
    assert secrets["key"][1] == secrets["key"][0].read_text()


@real
def test_ps_and_a_child_that_lists_processes_work_inside_the_wall(tmp_path, scene):
    """macOS refuses to start a setuid program (`ps`) inside any profile; the profile starts it outside."""
    pol, _, _, _ = scene
    done = subprocess.run(wall.wrap(pol, ["/bin/sh", "-c", f"ps -o pid= -p {os.getpid()}"]), capture_output=True, text=True, timeout=60, check=False)
    assert done.stdout.strip() == str(os.getpid()), done.stderr


@real
def test_the_worktree_the_step_folder_and_temp_folders_stay_open(tmp_path, scene):
    pol, _, work, block = scene
    assert "READ readme" in probe(tmp_path, "python", "read", pol, str(work / "readme.txt"))
    assert "READ scratch" in probe(tmp_path, "python", "read", pol, str(block / "scratch.txt"))  # inside a closed folder, opened again
    code = f"open({str(block / 'new.txt')!r},'w').write('n'); open({str(work / 'new.txt')!r},'w').write('n'); print('OK')"
    done = subprocess.run(wall.wrap(pol, [sys.executable, "-S", "-c", code]), capture_output=True, text=True, timeout=60, check=False)
    assert "OK" in done.stdout, done.stderr
    assert (block / "new.txt").is_file() and (work / "new.txt").is_file()


@real
def test_a_test_server_on_another_port_works_from_inside_the_wall(tmp_path, scene, standin):
    pol, _, work, _ = scene
    closed = wall.Policy(mode="on", ports=(standin.port,), closed=pol.closed, tag="")  # the server of the program gets any other port
    code = (
        "import socket,threading\n"
        "srv=socket.socket(); srv.bind(('127.0.0.1',0)); srv.listen(1); port=srv.getsockname()[1]\n"
        "threading.Thread(target=lambda: srv.accept()[0].sendall(b'PONG'),daemon=True).start()\n"
        "c=socket.create_connection(('127.0.0.1',port),timeout=5); print(c.recv(4).decode())\n"
    )
    done = subprocess.run(wall.wrap(closed, [sys.executable, "-S", "-c", code]), capture_output=True, text=True, timeout=60, check=False, cwd=work)
    assert done.stdout.strip() == "PONG", done.stderr


@real
def test_the_command_of_a_pytest_run_and_node_run_works_inside_the_wall(tmp_path, scene):
    """mifal's own tests use only the worktree, temp folders and local ports: a small pytest run and a node script pass inside."""
    pol, _, work, block = scene
    (work / "test_inside.py").write_text("def test_inside(tmp_path):\n    (tmp_path / 'f').write_text('x')\n    assert (tmp_path / 'f').read_text() == 'x'\n")
    env = {**os.environ, "TMPDIR": str(block), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        wall.wrap(pol, [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", str(work / "test_inside.py")]),
        capture_output=True, text=True, timeout=120, check=False, cwd=work, env=env)
    assert done.returncode == 0, done.stdout + done.stderr


@real
def test_a_command_in_the_wall_ends_a_broken_pipe_quietly_as_it_does_outside(tmp_path, scene):
    """The launchers are Python programs, which start with SIGPIPE ignored and exec keeps that: `yes | head` must not print errors."""
    pol, _, _, _ = scene
    done = subprocess.run(wall.wrap(pol, ["/bin/sh", "-c", "yes | head -n 1"]), capture_output=True, text=True, timeout=60, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (0, "y\n", "")


@real
def test_a_wall_that_cannot_start_fails_the_check_with_a_reason(monkeypatch):
    """`check()` starts the wall for real: a program that exists but does not work is not ok, and says why."""
    wall._started.clear()
    monkeypatch.setattr(wall, "detect", lambda: (STATUS.kind, "/bin/false"))
    st = wall.check()
    assert not st.ok and "did not start" in st.detail and st.fix


# ---- counting (macOS) ----------------------------------------------------------------------------------------------------


def mk_wall(tmp_path: Path, scene_policy: wall.Policy, mode: str, name: str, ports: tuple[int, ...]) -> wall.Wall:
    pol = wall.Policy(mode=mode, ports=ports, closed=scene_policy.closed, reopen=scene_policy.reopen, tag=wall.new_tag())
    w = wall.Wall(pol, tmp_path / name, linux_counter=STATUS.kind == "bwrap")
    w.write()
    return w


@counting
def test_report_counts_the_same_tries_that_on_blocks(tmp_path, scene, standin):
    pol, secrets, _, _ = scene
    wall_watch.watcher.ensure()
    walls = {m: mk_wall(tmp_path, pol, m, f"wall-{m}", (standin.port,)) for m in ("on", "report")}
    for w in walls.values():
        wall_watch.watcher.register(w)
    key = str(secrets["ssh"][0])
    hosts = ["127.0.0.1", "::1"] if standin.has_v6 else ["127.0.0.1"]
    results, shown = {}, {}
    notes = {m: tmp_path / f"count-notes-{m}.log" for m in walls}  # what the Linux counter saw of each call (only read when the test fails)
    for mode, w in walls.items():
        env = {**os.environ, wall_count.DEBUG_ENV: str(notes[mode])}
        runs = [
            subprocess.run(w.argv(["/bin/bash", "-c", f'exec 3<>/dev/tcp/{host}/{standin.port}; read -r l <&3; echo "$l"']), capture_output=True, text=True, timeout=60, env=env)
            for host in hosts
        ]
        # bash opens the file itself. Not `cat`: on Ubuntu 26.04 (uutils) `cat` looks at the file first, finds nothing in the hidden
        # folder of `on` and never opens it, so only `report` has a try to count (docs/security.md, "Limits")
        runs.append(subprocess.run(w.argv(["/bin/bash", "-c", 'read -r l < "$0"; echo "$l"', key]), capture_output=True, text=True, timeout=60, env=env))
        results[mode] = [r.stdout for r in runs]
        shown[mode] = [f"exit {r.returncode}, stdout {r.stdout!r}, stderr {r.stderr!r}" for r in runs]
    # one try for each connection that was made (`report` blocks nothing, so a connection that got the greeting was made) and one read:
    # a runner whose bash makes no connection to ::1 (it has no IPv6 there) has nothing to count for it
    made = sum("HELLO" in out for out in results["report"][:-1])
    assert "HELLO" in results["report"][0], f"report did not reach the stand-in: {shown['report']}"
    tries = made + 1

    def seen(mode: str) -> str:
        """The counter's notes that matter: the calls about the key, and every call it could not read."""
        if not notes[mode].exists():
            return "no notes"
        keep = [l for l in notes[mode].read_text().splitlines() if "id_test" in l or "could not" in l or "no path" in l or "bwrap" in l or "answered '" in l]
        return " // ".join(keep[-10:])

    def detail() -> str:
        return "\n".join(f"{m}: {w.blocked()} counted, log {w.log_path.read_text()!r}, count-failed {w.count_failed()!r}, runs {shown[m]}, notes {seen(m)}" for m, w in reversed(walls.items()))  # `on` last: a cut message keeps its end

    until(lambda: all(w.blocked() >= tries for w in walls.values()), f"the denial log reached the watcher ({tries} tries)", detail=detail)
    assert walls["on"].blocked() == walls["report"].blocked(), detail()  # the same tries: the connections and 1 read
    if STATUS.kind == "bwrap":  # the Linux counter is exact: the command has returned, so the log is complete
        assert walls["on"].blocked() == walls["report"].blocked() == tries, detail()
    lines = {m: sorted(w.log_path.read_text().splitlines()) for m, w in walls.items()}
    assert lines["on"] == lines["report"]
    assert any("mifal's address" in l for l in lines["on"]) and any(f"reading {wall.real(key)}" in l for l in lines["on"])
    assert all("HELLO" not in o for o in results["on"]) and any("HELLO" in o for o in results["report"][:1])  # `report` blocks nothing
    assert secrets["ssh"][1] in results["report"][-1] and secrets["ssh"][1] not in results["on"][-1]


@counting
def test_the_agents_shell_prefix_tells_one_line_what_was_blocked_and_that_it_is_on_purpose(tmp_path, scene, standin):
    pol, _, _, _ = scene
    wall_watch.watcher.ensure()
    w = mk_wall(tmp_path, pol, "on", "wall-shell", (standin.port,))
    wall_watch.watcher.register(w)
    script = w.dir / "shell-prefix.sh"
    script.write_text(wall.wrapper_script(w, "/bin/bash", polls=300))  # the test waits for the log; a real command waits 0.3 s
    script.chmod(0o700)
    done = subprocess.run([str(script), f'exec 3<>/dev/tcp/127.0.0.1/{standin.port}'], capture_output=True, text=True, timeout=60)
    assert done.returncode != 0
    said = [l for l in done.stderr.splitlines() if "mifal's wall blocked" in l]
    assert len(said) == 1 and f"port {standin.port}" in said[0] and "on purpose" in said[0] and "Do not try again" in said[0]
    script.write_text(wall.wrapper_script(w, "/bin/bash"))  # a real command: it waits 0.3 s at most when it fails
    quiet = subprocess.run([str(script), "echo fine; exit 3"], capture_output=True, text=True, timeout=60)
    assert quiet.returncode == 3 and quiet.stdout.strip() == "fine" and "mifal's wall" not in quiet.stderr  # a failure that was not a block


@counting
def test_the_shell_env_for_claude_code_names_the_wrapper_and_the_shell(tmp_path, scene):
    pol, _, _, _ = scene
    w = mk_wall(tmp_path, pol, "on", "wall-env", (1,))
    env = w.shell_env("/bin/bash")
    assert env == {"CLAUDE_CODE_SHELL_PREFIX": str(w.dir / "shell-prefix.sh"), "CLAUDE_CODE_SHELL": "/bin/bash"}
    assert os.access(env["CLAUDE_CODE_SHELL_PREFIX"], os.X_OK)
    done = subprocess.run([env["CLAUDE_CODE_SHELL_PREFIX"], "cd / && pwd; echo $0 >/dev/null"], capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "/" and done.returncode == 0


# ---- a step (the executor) -----------------------------------------------------------------------------------------------


def run_wall_step(tmp_path: Path, mode: str):
    async def main():
        h = Harness(tmp_path, runtime_settings={"agent_wall": mode},
                    responses=[{"match": {"role": "coder"}, "edits": [{"path": "n.txt", "content": "n\n"}]}])
        h.project = dataclasses.replace(h.project, home=tmp_path / "mifal-home")  # a step has a home to keep its wall in
        h.rt = h.make_runtime()
        n = h.issue("Fix it")
        await h.rt.start()
        await h.run_to_idle()
        rec, events = h.record(n), h.events(n)
        await h.rt.stop()
        return h, rec, events

    return asyncio.run(main())


def test_a_step_whose_wall_is_on_and_cannot_start_fails_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setenv(wall.FAKE_VAR, "1")
    why = "sandbox-exec is installed but the wall did not start: test reason"
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(False, "sandbox-exec", why, "run mifal outside another sandbox"))
    h, rec, events = run_wall_step(tmp_path, "on")
    assert rec.status == "failed"
    failed = [s for s in rec.steps if s.status == "failed"]
    assert failed and failed[0].error is not None and failed[0].error.reason == "wall_unavailable"
    assert why in failed[0].error.message and " next: " in failed[0].error.message
    assert not any(s.node_type == "agent" and s.status == "succeeded" for s in rec.steps)  # nothing ran without the wall


def test_a_step_whose_wall_is_report_and_cannot_start_runs_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv(wall.FAKE_VAR, "1")
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(False, "none", "no program", None))
    _, rec, events = run_wall_step(tmp_path, "report")
    assert rec.status == "succeeded"
    assert any(e["type"] == "warning" and "The wall is not counting" in e["message"] for e in events)


def test_a_fake_run_has_no_wall_unless_asked(tmp_path, monkeypatch):
    monkeypatch.delenv(wall.FAKE_VAR, raising=False)
    monkeypatch.setattr(wall, "check", lambda **_: pytest.fail("a fake run must not start the wall"))
    _, rec, _ = run_wall_step(tmp_path, "on")
    assert rec.status == "succeeded" and all(s.wall_mode is None for s in rec.steps)


@counting
def test_a_step_with_a_wall_keeps_its_mode_and_counts_in_the_record(tmp_path, monkeypatch):
    monkeypatch.setenv(wall.FAKE_VAR, "1")
    monkeypatch.setattr(wall_watch, "GRACE_S", 0.0)
    _, rec, _ = run_wall_step(tmp_path, "on")
    assert rec.status == "succeeded"
    walled = [s for s in rec.steps if s.wall_mode is not None]
    assert walled and all(s.wall_mode == "on" and s.wall_blocked == 0 for s in walled)


def test_the_setting_is_per_repo_and_starts_with_report():
    from mifal.schemas import RepoSettings, RuntimeSettings

    assert RuntimeSettings().agent_wall == "report" and RepoSettings().agent_wall is None
    assert RepoSettings.model_validate({"agent_wall": "on"}).agent_wall == "on"
    with pytest.raises(ValueError):
        RepoSettings.model_validate({"agent_wall": "maybe"})
