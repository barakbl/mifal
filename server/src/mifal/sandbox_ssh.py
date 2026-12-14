"""Remote sandboxes over ssh (issue #638, docs/sandbox.md): the access test, the host prerequisites, the tunnel and the
`~/.ssh/config` block.

mifal never stores or reads private keys or passwords: a sandbox names a host (an alias of `~/.ssh/config`, or host, user,
port and the *path* of a key) and ssh authenticates through the agent (`SSH_AUTH_SOCK`). Every ssh process runs in its own
process group with a deadline, in batch mode (it never asks for anything), and everything it prints is redacted. Nothing
here installs or changes anything on the host: the prerequisite check is one read-only script."""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shlex
import signal
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import IO, Protocol

from .runtime.redact import Redactor
from .schemas import SshAccessResult, SshConfigBlock, SshPrereqItem, SshPrereqResult, SshSpec

log = logging.getLogger("mifal.sandbox")

ACCESS_TIMEOUT_S = 25.0
PREREQ_TIMEOUT_S = 45.0
TUNNEL_OPEN_S = 20.0
_TAIL = 2000
_ALIAS_BAD = re.compile(r"[*?!,#]")


class SshError(Exception):
    """A request refused (bad input, missing confirm)."""


class SshExists(SshError):
    """The `Host` alias is already in `~/.ssh/config`."""


class _Remote(Protocol):
    host: str
    user: str
    ssh_port: int | None
    identity_file: str


def destination(r: _Remote) -> str:
    return f"{r.user}@{r.host}" if r.user else r.host


def ssh_opts(r: _Remote) -> list[str]:
    """Options every ssh call gets: batch mode (no prompt can hang a run), a connect timeout, port and key path."""
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    if r.ssh_port:
        opts += ["-p", str(r.ssh_port)]
    if r.identity_file:
        opts += ["-i", r.identity_file]
    return opts


def _kill_group(proc: subprocess.Popen[bytes], sig: int = signal.SIGKILL) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, sig)


def _is_ssh(pid: int) -> bool:
    """Whether `pid` is an ssh process now (a reused pid belongs to something else)."""
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(re.match(r"\s*(\S*/)?ssh(\s|$)", out))


def kill_leftover_tunnel(pid_file: Path) -> None:
    """Kill the tunnel a dead mifal left behind (its pid is in `pid_file`), only if that pid is still an ssh."""
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pid = 0
    if pid > 1 and _is_ssh(pid):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGTERM)  # the tunnel is its own session leader: pgid == pid
    pid_file.unlink(missing_ok=True)


def _ssh(r: _Remote, remote: list[str], timeout_s: float, script: str | None = None) -> tuple[int | None, str, str]:
    """`ssh <opts> -- <dest> <remote...>`; `script` goes to its stdin. (exit code or None on timeout, stdout, stderr)."""
    argv = ["ssh", *ssh_opts(r), "--", destination(r), *remote]
    try:
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE if script is not None else subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True,
        )
    except OSError as exc:
        return 127, "", f"could not start ssh: {exc}"
    try:
        out, err = proc.communicate(script.encode() if script is not None else None, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=10)
        return None, "", ""
    return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def _red(red: Redactor | None) -> Redactor:
    return red if red is not None else Redactor()


# -- the access test ---------------------------------------------------------------------------------


def _hint(r: _Remote, stderr: str) -> tuple[str, bool]:
    """(what to do, the host is unknown to ssh)."""
    low = stderr.lower()
    if "could not resolve hostname" in low or "name or service not known" in low or "nodename nor servname" in low:
        return (
            f"ssh does not know '{r.host}'. Add a Host block for it to ~/.ssh/config (mifal shows it first and writes "
            "it only after you confirm), or fix the name.", True,
        )
    if "host key verification failed" in low or "remote host identification has changed" in low:
        return f"The host key is not trusted. Run `ssh {r.host}` once in a terminal, check the fingerprint and accept it.", False
    if "permission denied" in low:
        if not os.environ.get("SSH_AUTH_SOCK"):
            return "No ssh-agent is reachable (SSH_AUTH_SOCK is not set). Start one and load your key: `ssh-add`.", False
        return "The host refused your keys. Load the right key into your agent: `ssh-add <path to the key>`, then try again.", False
    if "connection refused" in low or "timed out" in low or "no route to host" in low or "network is unreachable" in low:
        return f"{r.host} did not answer. Check the address and port, that sshd runs and that the network or VPN is up.", False
    return "Run the same ssh command in a terminal to see why it fails.", False


def check_access(r: _Remote, red: Redactor | None = None) -> SshAccessResult:
    """`ssh -o BatchMode=yes <host> true`. Never raises."""
    rd = _red(red)
    code, _out, err = _ssh(r, ["true"], ACCESS_TIMEOUT_S)
    if code == 0:
        return SshAccessResult(ok=True, summary=f"connected to {destination(r)}")
    if code is None:
        return SshAccessResult(
            ok=False, summary=f"ssh to {r.host} timed out after {ACCESS_TIMEOUT_S:g}s",
            hint=f"{r.host} did not answer. Check the address and port, that sshd runs and that the network or VPN is up.",
        )
    hint, missing = _hint(r, err)
    detail = rd.text(err.strip()[-_TAIL:])
    return SshAccessResult(ok=False, summary=detail or f"ssh exited with code {code}", hint=hint, missing_alias=missing)


# -- host prerequisites ------------------------------------------------------------------------------------

#: read-only: prints key=value lines, writes nothing. dir and port arrive as quoted arguments.
_PREREQ_SCRIPT = r'''
DIR="$1"; PORT="$2"
case "$DIR" in "~/"*) DIR="$HOME/${DIR#\~/}";; esac
echo "os=$(uname -s 2>/dev/null)"
for c in git rsync docker python3; do
  if command -v "$c" >/dev/null 2>&1; then echo "$c=yes"; else echo "$c=no"; fi
done
if docker compose version >/dev/null 2>&1; then echo "compose=yes"; else echo "compose=no"; fi
if command -v ss >/dev/null 2>&1; then
  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$PORT$"; then echo "port=busy"; else echo "port=free"; fi
elif command -v lsof >/dev/null 2>&1; then
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then echo "port=busy"; else echo "port=free"; fi
elif command -v python3 >/dev/null 2>&1; then
  python3 -c 'import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)' "$PORT" \
    && echo "port=busy" || echo "port=free"
else
  echo "port=unknown"
fi
d="$DIR"
while [ ! -e "$d" ] && [ "$d" != "/" ] && [ "$d" != "." ]; do d="$(dirname "$d")"; done
echo "free_kb=$(df -Pk "$d" 2>/dev/null | awk 'NR==2{print $4}')"
if [ -w "$d" ]; then echo "writable=yes"; else echo "writable=no"; fi
'''


def _install(os_name: str, pkg: str) -> str:
    if os_name == "Darwin":
        return f"brew install {pkg}"
    return f"sudo apt-get install -y {pkg}   # Debian/Ubuntu; on Fedora: sudo dnf install -y {pkg}"


def _parse_facts(out: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[a-z_0-9]+", key):
            facts[key] = value.strip()
    return facts


def prerequisite_items(spec: SshSpec, facts: dict[str, str]) -> list[SshPrereqItem]:
    os_name = facts.get("os", "")
    has_git, has_rsync = facts.get("git") == "yes", facts.get("rsync") == "yes"
    items: list[SshPrereqItem] = []
    if spec.ship == "git":
        items.append(SshPrereqItem(
            id="git", label="git on the host", ok=has_git, detail="found" if has_git else "not found",
            fix="" if has_git else _install(os_name, "git"),
        ))
    elif spec.ship == "rsync":
        items.append(SshPrereqItem(
            id="rsync", label="rsync on the host", ok=has_rsync, detail="found" if has_rsync else "not found",
            fix="" if has_rsync else _install(os_name, "rsync"),
        ))
    else:  # auto: either one will do
        ok = has_git or has_rsync
        items.append(SshPrereqItem(
            id="git-or-rsync", label="git or rsync on the host", ok=ok,
            detail=("git" if has_git else "") + (" and " if has_git and has_rsync else "") + ("rsync" if has_rsync else "")
            or "neither found",
            fix="" if ok else _install(os_name, "git"),
        ))
    if spec.template == "ssh-compose":
        has_docker = facts.get("docker") == "yes"
        items.append(SshPrereqItem(
            id="docker", label="Docker on the host", ok=has_docker, detail="found" if has_docker else "not found",
            fix="" if has_docker else "See https://docs.docker.com/engine/install/ (the convenience script: curl -fsSL https://get.docker.com | sh)",
        ))
        has_compose = facts.get("compose") == "yes"
        items.append(SshPrereqItem(
            id="compose", label="Docker Compose on the host", ok=has_compose,
            detail="found" if has_compose else "`docker compose version` failed",
            fix="" if has_compose else _install(os_name, "docker-compose-plugin") if os_name != "Darwin" else "brew install docker-compose",
        ))
    port = facts.get("port", "unknown")
    items.append(SshPrereqItem(
        id="port", label=f"port {spec.remote_port} free on the host", ok=port != "busy",
        detail={"free": "free", "busy": "in use"}.get(port, "could not tell (no ss, lsof or python3); the proof run will show"),
        fix=f"Pick another remote_port, or stop what listens on {spec.remote_port}: `ss -ltnp | grep :{spec.remote_port}`" if port == "busy" else "",
    ))
    writable = facts.get("writable") == "yes"
    items.append(SshPrereqItem(
        id="writable", label=f"{spec.remote_dir} can be created", ok=writable,
        detail="writable" if writable else "the nearest existing parent folder is not writable for this user",
        fix="" if writable else f"Choose a folder you own, or create it as an admin: `sudo mkdir -p {shlex.quote(spec.remote_dir)} && sudo chown $USER {shlex.quote(spec.remote_dir)}`",
    ))
    try:
        free_mb = int(facts.get("free_kb", "")) // 1024
    except ValueError:
        free_mb = -1
    if free_mb < 0:
        items.append(SshPrereqItem(id="disk", label="free disk space", ok=False, detail="could not read it (`df -Pk` failed)"))
    else:
        ok = free_mb >= spec.min_disk_mb
        items.append(SshPrereqItem(
            id="disk", label=f"{spec.min_disk_mb} MB of free disk space", ok=ok, detail=f"{free_mb} MB free",
            fix="" if ok else "Free space on the host (`docker system prune`, old checkouts) or lower min_disk_mb in sandbox.yaml",
        ))
    return items


def check_prerequisites(spec: SshSpec, red: Redactor | None = None) -> SshPrereqResult:
    """One read-only ssh call. Lists what is missing with the command that fixes it; never runs that command."""
    if not spec.remote_dir or not spec.remote_port:
        raise SshError("remote_dir and remote_port are required to check the host")
    rd = _red(red)
    code, out, err = _ssh(
        spec, ["bash", "-s", "--", shlex.quote(spec.remote_dir), shlex.quote(str(spec.remote_port))], PREREQ_TIMEOUT_S,
        script=_PREREQ_SCRIPT,
    )
    if code != 0:
        why = f"ssh to {spec.host} timed out" if code is None else rd.text(err.strip()[-_TAIL:]) or f"ssh exited with code {code}"
        return SshPrereqResult(ok=False, summary=f"could not check the host: {why}")
    items = prerequisite_items(spec, _parse_facts(out))
    missing = [i.label for i in items if not i.ok]
    return SshPrereqResult(
        ok=not missing, items=items, summary="the host is ready" if not missing else "missing: " + "; ".join(missing),
    )


# -- the tunnel --------------------------------------------------------------------------------------------


class Tunnel:
    """`ssh -N -L <local>:127.0.0.1:<remote> <host>` in a process group of its own; `close()` ends it (idempotent)."""

    def __init__(
        self, r: _Remote, local_port: int, remote_port: int, red: Redactor | None = None, pid_file: Path | None = None,
    ) -> None:
        self.r = r
        self.pid_file = pid_file
        self.local_port = local_port
        self.remote_port = remote_port
        self.red = _red(red)
        self.proc: subprocess.Popen[bytes] | None = None
        self._err: IO[bytes] | None = None

    def open(self, deadline_s: float = TUNNEL_OPEN_S) -> str:
        """"" once the local port accepts a connection, else why not (the ssh error, redacted)."""
        argv = [
            "ssh", "-N", "-L", f"{self.local_port}:127.0.0.1:{self.remote_port}", "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
            *ssh_opts(self.r), "--", destination(self.r),
        ]
        if self.pid_file is not None:
            kill_leftover_tunnel(self.pid_file)
        self._err = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self._err, start_new_session=True,
            )
        except OSError as exc:
            return f"could not start ssh: {exc}"
        if self.pid_file is not None:
            try:
                self.pid_file.parent.mkdir(parents=True, exist_ok=True)
                self.pid_file.write_text(str(self.proc.pid), encoding="utf-8")
            except OSError:
                log.warning("could not record the tunnel pid in %s", self.pid_file)
        stop = threading.Event()
        deadline = time.monotonic() + deadline_s
        while True:
            if self.proc.poll() is not None:
                return self._why(f"the ssh tunnel exited with code {self.proc.returncode}")
            try:
                with socket.create_connection(("127.0.0.1", self.local_port), timeout=0.5):
                    return ""
            except OSError:
                pass
            if time.monotonic() >= deadline:
                self.close()
                return f"the ssh tunnel did not open port {self.local_port} within {deadline_s:g}s"
            stop.wait(0.1)

    def _why(self, summary: str) -> str:
        text = ""
        if self._err is not None:
            self._err.seek(0)
            text = self._err.read().decode("utf-8", errors="replace").strip()
        return self.red.text(f"{summary}: {text[-_TAIL:]}" if text else summary)

    def close(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None:
            _kill_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _kill_group(proc)
                with contextlib.suppress(Exception):
                    proc.wait(timeout=10)
        if self.pid_file is not None:
            with contextlib.suppress(OSError):
                self.pid_file.unlink(missing_ok=True)
        if self._err is not None:
            with contextlib.suppress(Exception):
                self._err.close()
            self._err = None


# -- ~/.ssh/config -----------------------------------------------------------------------------------------


def config_path() -> Path:
    return Path.home() / ".ssh" / "config"


def _aliases(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2 and parts[0].lower() == "host":
            out.update(parts[1:])
    return out


def config_block(spec: SshSpec) -> str:
    """The `Host` block for the spec. No key material: `IdentityFile` is a path."""
    if _ALIAS_BAD.search(spec.host):
        raise SshError("the host alias must not contain * ? ! , or #")
    lines = [f"Host {spec.host}", f"    HostName {spec.hostname or spec.host}"]
    if spec.user:
        lines.append(f"    User {spec.user}")
    if spec.ssh_port:
        lines.append(f"    Port {spec.ssh_port}")
    if spec.identity_file:
        lines += [f"    IdentityFile {spec.identity_file}", "    IdentitiesOnly yes"]
    return "\n".join(lines) + "\n"


def preview_config_block(spec: SshSpec) -> SshConfigBlock:
    path = config_path()
    block = config_block(spec)
    try:
        exists = spec.host in _aliases(path.read_text(encoding="utf-8")) if path.is_file() else False
    except OSError as exc:
        raise SshError(f"{path} could not be read: {exc}") from exc
    return SshConfigBlock(path=str(path), block=block, exists=exists)


def write_config_block(spec: SshSpec, confirm: bool) -> SshConfigBlock:
    """Append the block, only when `confirm` is true and the alias is new."""
    if not confirm:
        raise SshError("confirm is required: show the block first and write it only after the user agrees")
    shown = preview_config_block(spec)
    if shown.exists:
        raise SshExists(f"{spec.host} is already in {shown.path}")
    path = config_path()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        prefix = "" if not existing else ("\n" if existing.endswith("\n") else "\n\n")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(prefix + shown.block)
    except OSError as exc:
        raise SshError(f"{path} could not be written: {exc}") from exc
    return shown.model_copy(update={"exists": True})
