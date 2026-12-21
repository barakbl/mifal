"""Isolation of a fact check script (#1265, docs/challenger.md, "The risk").

Every script runs inside a sandbox, whoever wrote it: no network at all (not even 127.0.0.1), no reading of the user's
home folder, of mifal's data or of the owner's checkout (but its own throwaway copy, the git objects the copy shares
and the tools on PATH it needs to start), and no writing outside the copy. macOS: `sandbox-exec` with a profile. Linux:
`bwrap` (bubblewrap) when it is installed. With neither, or when it does not start, the script does not run: there is no
switch to run it without.

The builders (`macos_profile`, `bwrap_argv`) are pure functions of real paths, so a test checks what they build on every
system. `check()` says whether this machine can isolate (it starts the sandbox once with `true` and remembers a success).
No FastAPI, no clock."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("mifal.fact_check_sandbox")

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
#: what a Linux sandbox may read: the system, read-only (a missing one is skipped)
BWRAP_SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/opt", "/nix")
DEV_WRITABLE = ("/dev/null", "/dev/tty", "/dev/dtracehelper")
PROBE_TIMEOUT_S = 10


@dataclass(frozen=True)
class Isolation:
    """What this machine offers: `kind` is `sandbox-exec` or `bwrap`; `exe` the program to run."""

    kind: str
    exe: str


@dataclass(frozen=True)
class Status:
    """Whether fact checks can run isolated here, and if not what to do. `fix` is a command for a person."""

    ok: bool
    kind: str  # sandbox-exec | bwrap | none
    detail: str
    fix: str | None = None
    isolation: Isolation | None = None


def real(path: str | Path) -> str:
    """A real path (`/private/tmp`, not `/tmp`): a sandbox profile matches the resolved name."""
    return os.path.realpath(os.fspath(path))


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _sb(path: str) -> str:
    """A path as a Scheme string of a sandbox profile."""
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def private_roots(*roots: str | Path) -> list[str]:
    """The real paths a script must not read: the home folder, mifal's data and the owner's checkout (dedup, no empty)."""
    seen: list[str] = []
    for r in roots:
        if not r:
            continue
        p = real(r)
        if p not in seen:
            seen.append(p)
    return seen


def tool_dirs(path_env: str, private: Sequence[str]) -> list[str]:
    """The PATH folders that sit inside a private root (a tool under `~/.local/bin`, `~/.pyenv/shims`): they stay readable
    so the script can start its tools. A folder that holds a private root (or is one of the data roots) never does."""
    homes = list(private[:1])  # the first root is the home folder
    out: list[str] = []
    for entry in path_env.split(os.pathsep):
        if not entry or not os.path.isdir(entry):
            continue
        p = real(entry)
        if not any(_under(p, h) for h in homes):
            continue
        if any(_under(r, p) or (r != homes[0] and _under(p, r)) for r in private):
            continue
        if p not in out:
            out.append(p)
    return out


def alternates_of(copy: str | Path) -> list[str]:
    """The object folders a `git clone --shared` copy reads through `objects/info/alternates` (real paths)."""
    f = Path(copy) / ".git" / "objects" / "info" / "alternates"
    try:
        lines = f.read_text().splitlines()
    except OSError:
        return []
    out: list[str] = []
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and os.path.isdir(line):
            out.append(real(line))
    return out


def macos_profile(copy: str, private: Sequence[str], objects: Sequence[str] = (), tools: Sequence[str] = ()) -> str:
    """The `sandbox-exec` profile. Later rules win: everything is allowed, then the network and the private roots are
    closed, then the copy, the shared git objects and the tools are opened again, and writing is closed except the copy."""
    lines = ["(version 1)", "(allow default)", "(deny network*)"]
    for root in private:
        lines.append(f"(deny file-read-data (subpath {_sb(root)}))")
    for p in (copy, *objects, *tools):
        lines.append(f"(allow file-read-data (subpath {_sb(p)}))")
    lines.append("(deny file-write*)")
    devs = " ".join(f"(literal {_sb(d)})" for d in DEV_WRITABLE)
    lines.append(f"(allow file-write* (subpath {_sb(copy)}) {devs} (regex #\"^/dev/fd/\"))")
    return "\n".join(lines) + "\n"


def bwrap_argv(
    exe: str, argv: Sequence[str], copy: str, objects: Sequence[str] = (), tools: Sequence[str] = (),
    system: Sequence[str] = BWRAP_SYSTEM,
) -> list[str]:
    """The `bwrap` command line: no network (`--unshare-all` and no `--share-net`), a root with the system read-only, the
    copy writable, the shared git objects and the tools read-only. Nothing else of the machine is in the sandbox: not the
    home folder, not mifal's data, not the owner's checkout."""
    cmd = [exe, "--unshare-all", "--die-with-parent"]
    for d in system:
        cmd += ["--ro-bind-try", d, d]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for p in tools:
        cmd += ["--ro-bind-try", p, p]
    for p in objects:
        cmd += ["--ro-bind", p, p]
    cmd += ["--bind", copy, copy, "--chdir", copy, "--"]
    return cmd + list(argv)


def detect() -> Isolation | None:
    """The isolation this system offers, or None: `sandbox-exec` on macOS, `bwrap` on Linux."""
    if sys.platform == "darwin":
        exe = SANDBOX_EXEC if os.access(SANDBOX_EXEC, os.X_OK) else shutil.which("sandbox-exec")
        return Isolation("sandbox-exec", exe) if exe else None
    if sys.platform.startswith("linux"):
        exe = shutil.which("bwrap")
        return Isolation("bwrap", exe) if exe else None
    return None


def wrap(
    iso: Isolation, argv: Sequence[str], copy: str | Path, private: Sequence[str], path_env: str | None = None,
) -> list[str]:
    """`argv` inside the sandbox of `iso`, for a script that runs in `copy`."""
    c = real(copy)
    objects = alternates_of(c)
    tools = tool_dirs(os.environ.get("PATH", "") if path_env is None else path_env, private)
    if iso.kind == "bwrap":
        return bwrap_argv(iso.exe, argv, c, objects, tools)
    return [iso.exe, "-p", macos_profile(c, private, objects, tools), *argv]


def install_text() -> tuple[str, str | None]:
    """(what is missing and what to install, the command): the text of the `error` result and of the doctor check."""
    if sys.platform == "darwin":
        return ("sandbox-exec is missing (it ships with macOS at /usr/bin/sandbox-exec)",
                "restore /usr/bin/sandbox-exec: reinstall macOS or run a Mac that has it")
    if sys.platform.startswith("linux"):
        return ("bwrap (bubblewrap) is not installed", "sudo apt-get install -y bubblewrap  # or: sudo dnf install bubblewrap")
    return (f"fact checks cannot run isolated on {sys.platform} (macOS and Linux only)", None)


_started: dict[str, bool] = {}


def _probe(iso: Isolation) -> str | None:
    """Start the sandbox once with `true`: None when it works, else why not. Only a success is remembered."""
    true = shutil.which("true") or "/usr/bin/true"
    with tempfile.TemporaryDirectory(prefix="mifal-sbx-") as tmp:
        argv = wrap(iso, [true], tmp, private_roots(Path.home()), path_env="")
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, check=False, cwd=real(tmp))
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)
    if proc.returncode != 0:
        return (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[-300:]
    return None


def check(*, probe: bool = True) -> Status:
    """Can a fact check run isolated on this machine? `probe=False` only looks for the program."""
    iso = detect()
    if iso is None:
        what, fix = install_text()
        return Status(False, "none", what, fix)
    if probe and not _started.get(iso.exe):
        why = _probe(iso)
        if why is not None:
            log.warning("fact check isolation (%s) did not start: %s", iso.kind, why)
            return Status(False, iso.kind, f"{iso.kind} is installed but did not start: {why}", _start_fix(iso), iso)
        _started[iso.exe] = True
    return Status(True, iso.kind, f"fact checks run isolated with {iso.kind}", None, iso)


def _start_fix(iso: Isolation) -> str | None:
    if iso.kind == "bwrap":
        return "allow user namespaces (sudo sysctl -w kernel.unprivileged_userns_clone=1) or run mifal where bwrap can start"
    return "run mifal outside another sandbox: sandbox-exec cannot start inside one"


def refusal_text(status: Status) -> str:
    """The output of the `error` result when the script cannot be isolated: what is wrong and what to do."""
    text = f"error: the fact check did not run, because it would run unisolated: {status.detail}."
    return text + (f" next: {status.fix}" if status.fix else " next: run mifal on macOS or Linux")
