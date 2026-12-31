"""#1578: the Linux counter of the wall (mifal.runtime.wall_count, docs/security.md, "Counting on Linux").

The rule (what is one try), the words and the filter are pure and are checked on every system. The real tests start the
counter with made-up folders and a stand-in server and run only on Linux where seccomp can hand calls to a watcher; in the
CI job `wall-linux` (MIFAL_REQUIRE_WALL=1) a counter that does not start FAILS them instead of skipping. No sleeps: waits poll
with a deadline."""

from __future__ import annotations

import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mifal.runtime import wall, wall_count

LINUX = sys.platform.startswith("linux")
DEADLINE_S = 30


def until(condition, what: str, deadline_s: float = DEADLINE_S) -> None:
    end = time.monotonic() + deadline_s
    while not condition():
        assert time.monotonic() < end, f"timed out: {what}"
        threading.Event().wait(0.05)


# ---- the rule (every system) -------------------------------------------------------------------------------------------

CLOSED = ("/h/mifal", "/u/.ssh", "/u/.claude")
REOPEN = ("/u/.claude/session-env",)
READS = ("/h/mifal/brain",)


def tried(path: str, write: bool, exists: bool = True) -> bool:
    return wall_count.judge(path, write, CLOSED, REOPEN, READS, exists=lambda _p: exists)


def test_a_read_or_write_inside_a_closed_folder_is_a_try():
    assert tried("/u/.ssh/id_rsa", write=False)
    assert tried("/u/.ssh", write=False)  # listing the folder
    assert tried("/h/mifal/db.sqlite", write=True)
    assert not tried("/u/.sshx/id", write=False)  # another folder with the same start
    assert not tried("/tmp/work/file", write=True)


def test_reading_what_is_not_there_is_no_try_but_creating_it_is():
    assert not tried("/u/.ssh/missing", write=False, exists=False)
    assert tried("/u/.ssh/new", write=True, exists=False)


def test_a_reopened_folder_is_no_try_and_a_read_only_one_is_a_try_to_write():
    assert not tried("/u/.claude/session-env/a", write=True)
    assert not tried("/u/.claude/session-env/a", write=False)
    assert not tried("/h/mifal/brain/page.md", write=False)
    assert tried("/h/mifal/brain/page.md", write=True)
    assert tried("/u/.claude/settings.json", write=False)


def test_the_words_are_the_words_of_the_macos_log():
    ports = (8443, 8765)
    for port in ("8765", "9000"):
        assert wall_count.words("connect", port, ports) == wall.describe("network-outbound", f"remote:*:{port}", ports)
    assert wall_count.words("read", "/u/.ssh/id", ports) == wall.describe("file-read-data", "/u/.ssh/id", ports)
    assert wall_count.words("write", "/h/mifal/x", ports) == wall.describe("file-write-create", "/h/mifal/x", ports)


def test_only_a_tcp_address_with_a_port_is_read_from_connect():
    v4 = struct.pack("=H", socket.AF_INET) + struct.pack("!H", 8765) + bytes(4) + bytes(8)
    v6 = struct.pack("=H", socket.AF_INET6) + struct.pack("!H", 8443) + bytes(24)
    unix = struct.pack("=H", socket.AF_UNIX) + b"/run/agent.sock\0"
    assert wall_count.sockaddr_port(v4) == 8765
    assert wall_count.sockaddr_port(v6) == 8443
    assert wall_count.sockaddr_port(unix) is None
    assert wall_count.sockaddr_port(b"\x02") is None


def test_open_flags_say_whether_it_is_a_write():
    assert not wall_count.opens_for_write(os.O_RDONLY)
    assert not wall_count.opens_for_write(os.O_RDONLY | os.O_CLOEXEC | os.O_DIRECTORY)
    for flags in (os.O_WRONLY, os.O_RDWR, os.O_RDONLY | os.O_CREAT, os.O_RDONLY | os.O_TRUNC):
        assert wall_count.opens_for_write(flags)


@pytest.mark.parametrize("arch", sorted(wall_count.SYSCALLS))
def test_the_filter_checks_the_architecture_and_hands_only_the_listed_calls_to_the_watcher(arch):
    program = wall_count.build_filter(arch)
    ins = [struct.unpack("=HBBI", program[i:i + 8]) for i in range(0, len(program), 8)]
    assert ins[0] == (wall_count.BPF_LD_W_ABS, 0, 0, 4)  # the architecture first
    assert ins[1][3] == wall_count.AUDIT_ARCH[arch] and ins[2][3] == wall_count.RET_ALLOW  # another one passes
    jumps = [i for i in ins if i[0] == wall_count.BPF_JEQ_K][1:]
    assert sorted(j[3] for j in jumps) == sorted(wall_count.SYSCALLS[arch].values())
    assert ins[-2][3] == wall_count.RET_ALLOW and ins[-1][3] == wall_count.RET_USER_NOTIF
    for pos, j in enumerate(i for i, x in enumerate(ins) if x[0] == wall_count.BPF_JEQ_K and i > 1):
        assert pos >= 0 and ins[j + 1 + ins[j][1]][3] == wall_count.RET_USER_NOTIF  # a match lands on the watcher
    only = wall_count.build_filter(arch, wall_count.CONNECT_ONLY)
    assert len(only) // 8 == 4 + 1 + 2


def test_the_command_line_is_read_and_a_bad_one_stops_with_the_usage():
    cfg, cmd = wall_count.parse(["--log", "/x/log", "--ports", "1,2", "--closed", "/a", "--closed", "/b", "--reopen", "/c",
                                 "--reopen-read", "/d", "--watch", "connect", "--", "echo", "hi"])
    assert (cfg.log, cfg.ports, cfg.closed, cfg.reopen, cfg.reopen_read, cfg.watch, cmd) == (
        "/x/log", "1,2", ["/a", "/b"], ["/c"], ["/d"], "connect", ["echo", "hi"])
    for bad in (["--log", "x"], ["--log", "x", "--"], ["--ports", "1", "--", "true"], ["--log", "x", "--nope", "1", "--", "true"]):
        with pytest.raises(SystemExit):
            wall_count.parse(bad)


# ---- the real counter (Linux) ------------------------------------------------------------------------------------------

LAUNCHER = [sys.executable, "-S", str(Path(wall_count.__file__))]


def counter_works() -> str | None:
    """None when the counter can start here, else why not."""
    if not LAUNCHER[2] or not LINUX:
        return "the counter is for Linux"
    import tempfile

    with tempfile.TemporaryDirectory(prefix="mifal-count-probe-") as tmp:
        log = Path(tmp) / "log"
        try:
            proc = subprocess.run([*LAUNCHER, "--log", str(log), "--ports", "1", "--", "true"], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)
        if proc.returncode != 0:
            return (proc.stderr or f"exit {proc.returncode}").strip()
        failed = Path(tmp) / "count-failed"
        return failed.read_text().strip() if failed.exists() else None


WHY_NOT = counter_works() if LINUX else "the counter is for Linux"
real = pytest.mark.skipif(WHY_NOT is not None and not os.environ.get("MIFAL_REQUIRE_WALL"), reason=f"no counter here: {WHY_NOT}")


def test_in_the_wall_linux_job_the_counter_must_start():
    """MIFAL_REQUIRE_WALL=1 (CI's `wall-linux`): a runner that cannot count fails here instead of skipping the real tests."""
    if not (LINUX and os.environ.get("MIFAL_REQUIRE_WALL")):
        pytest.skip("only in the wall-linux job of CI (MIFAL_REQUIRE_WALL=1)")
    assert WHY_NOT is None, f"the counter does not start on this runner: {WHY_NOT}"


class Place:
    """Made-up folders, a log and a stand-in server."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ssh, self.home, self.open = root / "user" / ".ssh", root / "mifal-home", root / "open"
        for d in (self.ssh, self.home, self.open, self.home / "brain", self.home / "tmp-block"):
            d.mkdir(parents=True)
        (self.ssh / "id_made_up").write_text("made up\n")
        (self.home / "brain" / "page.md").write_text("page\n")
        self.log = root / "count.log"
        self.log.write_text("")
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(16)
        self.port = self.server.getsockname()[1]

    def argv(self, cmd: list[str]) -> list[str]:
        return [*LAUNCHER, "--log", str(self.log), "--ports", f"{self.port},1", "--closed", os.path.realpath(self.ssh),
                "--closed", os.path.realpath(self.home), "--reopen", os.path.realpath(self.home / "tmp-block"),
                "--reopen-read", os.path.realpath(self.home / "brain"), "--", *cmd]

    def lines(self) -> list[str]:
        return self.log.read_text().splitlines()

    def run(self, cmd: list[str], **kw) -> subprocess.CompletedProcess:
        return subprocess.run(self.argv(cmd), capture_output=True, text=True, timeout=60, **kw)


@pytest.fixture
def place(tmp_path):
    p = Place(tmp_path)
    yield p
    p.server.close()


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


@real
def test_the_counter_counts_a_connection_a_read_and_a_write_and_lets_all_of_them_pass(place):
    code = f"""
import socket
for _ in range(2):
    s = socket.socket(); s.connect(('127.0.0.1', {place.port})); s.close()
print(open({str(place.ssh / 'id_made_up')!r}).read().strip())
open({str(place.home / 'new.txt')!r}, 'w').write('x')
"""
    proc = place.run(python(code))
    assert (proc.returncode, proc.stdout.strip()) == (0, "made up"), proc.stderr
    assert (place.home / "new.txt").read_text() == "x"  # nothing was blocked
    real_ssh, real_home = os.path.realpath(place.ssh), os.path.realpath(place.home)
    assert place.lines() == [
        f"tried\ta connection to mifal's address (port {place.port})", f"tried\ta connection to mifal's address (port {place.port})",
        f"tried\treading {real_ssh}/id_made_up", f"tried\twriting {real_home}/new.txt",
    ]


@real
def test_what_is_no_try_is_not_counted(place):
    other = socket.socket()
    other.bind(("127.0.0.1", 0))
    other.listen(1)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    try:
        code = f"""
import os, socket
s = socket.socket(); s.connect(('127.0.0.1', {other.getsockname()[1]})); s.close()      # another port
d = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); d.connect(('127.0.0.1', {place.port})); d.close()  # UDP
os.stat({str(place.ssh / 'id_made_up')!r})                                                # looking
try: open({str(place.ssh / 'missing')!r})                                                 # not there
except OSError: pass
open({str(place.home / 'tmp-block' / 'a')!r}, 'w').write('x')                              # reopened
open({str(place.home / 'brain' / 'page.md')!r}).read()                                    # reopened for reading
open({str(place.root / 'free.txt')!r}, 'w').write('x')                                     # outside
"""
        proc = place.run(python(code))
        assert proc.returncode == 0, proc.stderr
        assert place.lines() == []
    finally:
        other.close()
        udp.close()


@real
def test_a_link_a_relative_path_a_folder_and_a_rename_are_tries(place):
    link = place.root / "link-to-ssh"
    link.symlink_to(place.ssh)
    code = f"""
import os
open({str(link / 'id_made_up')!r}).read()
os.chdir({str(place.ssh)!r})
open('id_made_up').read()
os.listdir('.')
os.rename('id_made_up', 'id2')
os.unlink('id2')
os.makedirs({str(place.home / 'sub')!r})
"""
    proc = place.run(python(code))
    assert proc.returncode == 0, proc.stderr
    real_ssh, real_home = os.path.realpath(place.ssh), os.path.realpath(place.home)
    assert [ln.partition("\t")[2] for ln in place.lines()] == [
        f"reading {real_ssh}/id_made_up", f"reading {real_ssh}/id_made_up", f"reading {real_ssh}",
        f"writing {real_ssh}/id_made_up", f"writing {real_ssh}/id2", f"writing {real_home}/sub",
    ]


@real
def test_the_exit_code_and_a_signal_end_pass_through(place):
    assert place.run(["sh", "-c", "exit 7"]).returncode == 7
    assert place.run(["sh", "-c", "kill -TERM $$"]).returncode == -signal.SIGTERM
    assert place.run(["/nonexistent-program"]).returncode == 127


@real
def test_the_output_closes_when_the_command_ends_and_a_child_process_is_counted(place):
    proc = place.run(["sh", "-c", f"echo hi; sh -c 'cat {place.ssh}/id_made_up > /dev/null'"])
    assert (proc.returncode, proc.stdout) == (0, "hi\n")
    assert len(place.lines()) == 1


@real
def test_a_program_left_in_the_background_is_counted_after_the_launcher_returned(place):
    flag = place.root / "go"
    proc = place.run(["sh", "-c", f"(while [ ! -e {flag} ]; do :; done; cat {place.ssh}/id_made_up > /dev/null) > /dev/null 2>&1 & echo started"])
    assert (proc.returncode, proc.stdout) == (0, "started\n")
    assert place.lines() == []
    flag.write_text("go")
    until(lambda: place.lines(), "the background program's try is counted")
    assert len(place.lines()) == 1


@real
def test_when_the_launcher_is_killed_the_command_goes_with_it(place):
    ready = place.root / "ready"
    proc = subprocess.Popen(place.argv(["sh", "-c", f"touch {ready}; exec sleep 300"]), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(ready.exists, "the command started")
        proc.kill()
        proc.wait(timeout=30)
        until(lambda: not any(Path(f"/proc/{p}/cmdline").read_bytes().startswith(b"sleep\x00300") for p in map(int, filter(str.isdigit, os.listdir("/proc")))
                              if Path(f"/proc/{p}/cmdline").exists()), "the command ended")
    finally:
        proc.kill()
        proc.wait()
