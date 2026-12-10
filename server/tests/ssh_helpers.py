"""A fake ssh host for the remote-sandbox tests (#638): a local `ssh` stands in for the real one.

`fake_ssh` puts an executable `ssh` first on PATH. It drops the options (`-o x`, `-p n`, `-i f`, `--`), takes the host and
runs the remote command locally with bash, with HOME set to the "host" folder (`FAKE_SSH_ROOT`), so `~/x` on the host lands in
a scratch dir and the real home is never touched. `-N -L a:127.0.0.1:b` becomes a small TCP forwarder (the process is the
tunnel, its pid is in the log). Every call is logged as a JSON line (argv, pid) to `FAKE_SSH_LOG`.
`FakeHost.fail(text, after=n)` makes the calls after the n-th exit 255 with that text (`heal()` ends it). The script has the
paths baked in: a sandbox script runs with a small base environment, so no FAKE_* variable would reach it."""

from __future__ import annotations

import json
import os
import socket
import stat
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

FAKE_SSH = textwrap.dedent(
    '''\
    #!/usr/bin/env python3
    import json, os, socket, sys, threading

    argv = sys.argv[1:]
    LOG, ROOT, FAIL = @LOG@, @ROOT@, @FAIL@
    with open(LOG, "a") as fh:
        fh.write(json.dumps({"argv": argv, "pid": os.getpid()}) + "\\n")
    if os.path.exists(FAIL):
        after, _, text = open(FAIL).read().partition("\\n")
        if sum(1 for _ in open(LOG)) > int(after):
            sys.stderr.write(text + "\\n")
            sys.exit(255)
    forward = None
    host = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "-p", "-i"):
            i += 2
            continue
        if a == "-N":
            i += 1
            continue
        if a == "-L":
            forward = argv[i + 1]
            i += 2
            continue
        if a == "--":
            host = argv[i + 1]
            i += 2
            break
        host = a  # rsync starts ssh without `--`
        i += 1
        break
    command = argv[i:]
    if forward:
        local, _, remote = forward.split(":")[0], None, forward.split(":")[-1]
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", int(local)))
        srv.listen(16)

        def pipe(a, b):
            try:
                while True:
                    data = a.recv(65536)
                    if not data:
                        break
                    b.sendall(data)
            except OSError:
                pass
            finally:
                for s in (a, b):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        while True:
            conn, _ = srv.accept()
            try:
                up = socket.create_connection(("127.0.0.1", int(remote)), timeout=5)
            except OSError:
                conn.close()
                continue
            threading.Thread(target=pipe, args=(conn, up), daemon=True).start()
            threading.Thread(target=pipe, args=(up, conn), daemon=True).start()
    env = dict(os.environ, HOME=ROOT)
    os.execvpe("bash", ["bash", "-c", " ".join(command)], env)
    '''
)


@dataclass
class FakeHost:
    bin: Path
    root: Path  # the host's home
    log: Path
    fail_file: Path

    def fail(self, text: str, after: int = 0) -> None:
        """Every ssh call after the first `after` ones fails (exit 255) with `text` on stderr."""
        self.fail_file.write_text(f"{after}\n{text}")

    def heal(self) -> None:
        self.fail_file.unlink(missing_ok=True)

    def calls(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def tunnel_calls(self) -> list[dict]:
        return [c for c in self.calls() if "-N" in c["argv"]]

    def add_command(self, name: str, body: str) -> None:
        """A fake program on the host's PATH (e.g. `docker`)."""
        path = self.bin / name
        path.write_text(f"#!/usr/bin/env bash\n{body}\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie (not yet reaped) is gone for our purposes
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
        return state != "Z"
    except OSError:
        return True


@pytest.fixture
def fake_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeHost:
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    root = tmp_path / "host-home"
    root.mkdir()
    home = tmp_path / "local-home"
    home.mkdir()
    log = tmp_path / "ssh.log"
    fail_file = tmp_path / "ssh.fail"
    ssh = bin_dir / "ssh"
    ssh.write_text(
        FAKE_SSH.replace("@LOG@", repr(str(log))).replace("@ROOT@", repr(str(root))).replace("@FAIL@", repr(str(fail_file)))
    )
    ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(home))
    return FakeHost(bin=bin_dir, root=root, log=log, fail_file=fail_file)
