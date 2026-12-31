"""The wall around the programs an agent starts (#1472, docs/security.md).

An agent's tools are checked, but the programs it starts (tests, scripts, build tools) run as the user. The wall closes
three things to them: mifal's own address (its port, on every address), mifal's home folder (the owner key, the database)
and the folders with logins (`~/.ssh`, `~/.claude`, `~/.config/gh`, the keychains). Everything else stays open: the
worktree, temp folders, tool caches, other local ports and the internet.

macOS: a `sandbox-exec` profile (allow by default, then close). Linux: `bwrap` hides the closed folders and a small
Landlock launcher (`wall_landlock.py`) closes the ports. The builders are pure functions of real paths, so a test checks
what they build on every system. Setting per repo: `off`, `report` (nothing is blocked; what would be blocked is counted
by `wall_watch.py`) or `on`. No FastAPI, no clock.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("mifal.wall")

MODES = ("off", "report", "on")
DEFAULT_MODE = "report"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
TAG_PREFIX = "mifalwall-"
SERVICE_PORT = 8765  # mifal serve's default (design_spec_run.SERVICE_PORT)
TAILSCALE_PORT = 8443  # `tailscale serve`'s https port (tailscale.HTTPS_PORT)
PROBE_TIMEOUT_S = 15
#: a run with fake ports has no wall, unless this variable is set (the wall tests of the executor set it)
FAKE_VAR = "MIFAL_WALL_FAKE"
#: a failing command waits this many 0.1 s steps for the denial log before the wrapper decides nothing was blocked
BLOCKED_POLLS = 3
#: macOS: setuid programs fail to start inside a profile ("Operation not permitted"); these are started outside it (they read nothing of ours)
SETUID_TOOLS = ("/bin/ps", "/usr/bin/top")
LANDLOCK_LAUNCHER = Path(__file__).with_name("wall_landlock.py")
#: shown to the agent when its program was blocked (the wrapper prints it); the wording says: on purpose, don't retry
BLOCKED_TEXT = (
    "mifal's wall blocked {what}. This is on purpose: programs you start may not reach mifal or the owner's logins. "
    "Do not try again; use the files of your worktree."
)
#: the line when the system cannot tell what was blocked (Linux): shown after a walled command failed
GENERIC_TEXT = (
    "If this failed because it could not reach mifal's address or read mifal's home or the owner's login folders (a refused "
    "connection, 'permission denied', an empty folder), that is mifal's wall, on purpose: do not try again; use the files "
    "of your worktree."
)


#: added to the system prompt of an agent whose programs run inside a wall that blocks
PROMPT_NOTE = (
    "\n\nThe programs you start (tests, scripts, build tools) run inside a wall that mifal put there on purpose: they cannot "
    "reach mifal's own address on this computer, mifal's home folder or the login folders of the user (`~/.ssh`, `~/.claude`, "
    "`~/.config/gh`, the keychain). \"Operation not permitted\", a refused connection or an empty folder there is the wall, "
    "not a bug: do not try again or look for a way around it; work with the files of your worktree and local ports."
)


@dataclass(frozen=True)
class Policy:
    """What is closed and what is opened again, all as real paths. `tag` marks the step in the system's denial log."""

    mode: str
    ports: tuple[int, ...]
    closed: tuple[str, ...]  # folders and files: no reading, no writing
    reopen: tuple[str, ...] = ()  # inside a closed folder, open again for reading and writing
    reopen_read: tuple[str, ...] = ()  # inside a closed folder, open again for reading
    sockets: tuple[str, ...] = ()  # unix sockets that start a program outside the wall (the ssh agent)
    tag: str = ""


@dataclass(frozen=True)
class Status:
    """Whether the wall works here. `counts` says whether `report` can count (macOS only)."""

    ok: bool
    kind: str  # sandbox-exec | bwrap | none
    detail: str
    fix: str | None = None
    counts: bool = False
    exe: str | None = None


def real(path: str | Path) -> str:
    """A real path (`/private/tmp`, not `/tmp`): a profile matches the resolved name."""
    return os.path.realpath(os.fspath(path))


def _sb(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def new_tag() -> str:
    return TAG_PREFIX + secrets.token_hex(6)


def default_ports(home: Path | None = None, environ: dict[str, str] | None = None) -> tuple[int, ...]:
    """mifal's own ports: the service port, `MIFAL_PORT`, the port saved in the global settings, the port the running server
    wrote to its `server.json` (`mifal serve --port N`), the tailscale https port."""
    env = os.environ if environ is None else environ
    found = {SERVICE_PORT, TAILSCALE_PORT}
    if env.get("MIFAL_PORT", "").isdigit():
        found.add(int(env["MIFAL_PORT"]))
    if home is not None:
        try:
            from .. import service
            from ..home import Home, load_global_settings

            found.add(int(load_global_settings(Home(home)).port))
            live = service.read_server_file(Path(home))  # `mifal serve --port N` binds N and saves it only here
            if live is not None and isinstance(live.get("port"), int):
                found.add(live["port"])
        except Exception:  # noqa: BLE001 - an unreadable home is reported by the doctor; the default ports still close
            log.warning("wall: could not read the port of %s", home)
    return tuple(sorted(found))


def default_policy(
    mode: str, *, home: Path, ports: Sequence[int] | None = None, user_home: Path | None = None,
    reopen: Sequence[str | Path] = (), environ: dict[str, str] | None = None, tag: str = "",
) -> Policy:
    """The closed set of the ticket: mifal's home, the login folders and mifal's ports. `reopen` are folders of the step
    that sit inside a closed one (`MIFAL_TEST_TMP`). Only paths that exist are listed on Linux; macOS takes any."""
    env = os.environ if environ is None else environ
    uh = Path(user_home) if user_home is not None else Path.home()
    closed = [home, uh / ".ssh", uh / ".claude", uh / ".claude.json", uh / ".config" / "gh", uh / "Library" / "Keychains",
              uh / ".gnupg", uh / ".aws", Path("/Library/Keychains")]
    reopened = [*reopen]
    for name in ("MIFAL_TEST_TMP",):
        if env.get(name):
            reopened.append(env[name])
    # what Claude Code needs to start its shell, inside ~/.claude (no logins in them); the user's own `rm` guard is read
    reopened += [uh / ".claude" / "shell-snapshots", uh / ".claude" / "session-env"]
    reads = [home / "brain", uh / ".claude" / "rm-guard"]
    sockets = [env["SSH_AUTH_SOCK"]] if env.get("SSH_AUTH_SOCK") else []
    return Policy(
        mode=mode, ports=tuple(sorted(set(ports) if ports is not None else default_ports(home, env))),
        closed=_dedup(real(p) for p in closed), reopen=_dedup(real(p) for p in reopened),
        reopen_read=_dedup(real(p) for p in reads), sockets=tuple(sockets), tag=tag or new_tag(),
    )


def _dedup(items: Sequence[str] | object) -> tuple[str, ...]:
    out: list[str] = []
    for i in items:  # type: ignore[attr-defined]
        if i not in out:
            out.append(i)
    return tuple(out)


def macos_profile(p: Policy) -> str:
    """The `sandbox-exec` profile. Later rules win: everything is allowed, then the ports and the closed paths are denied
    (`on`) or allowed with a report (`report`: the same operations, counted instead of blocked), then the reopened folders."""
    deny = p.mode == "on"
    msg = f"(with message {_sb(p.tag)})" if p.tag else ""
    lines = ["(version 1)", "(allow default)"]

    def rule(op: str, target: str) -> str:
        return f"(deny {op} {target} {msg})" if deny else f"(allow {op} {target} (with report) {msg})"

    for port in p.ports:
        lines.append(rule("network-outbound", f'(remote ip "*:{port}")'))
    for sock in p.sockets:
        lines.append(rule("network-outbound", f"(remote unix-socket (path-literal {_sb(sock)}))"))
    for path in p.closed:
        sub = f"(subpath {_sb(path)})"
        lines.append(rule("file-read-data", sub))
        lines.append(rule("file-write*", sub))
    for path in p.reopen:
        lines.append(f"(allow file-read-data file-write* (subpath {_sb(path)}))")
    for path in p.reopen_read:
        lines.append(f"(allow file-read-data (subpath {_sb(path)}))")
    for tool in SETUID_TOOLS:  # the system refuses to start a setuid program inside any profile; these two only list processes
        lines.append(f"(allow process-exec (with no-sandbox) (literal {_sb(tool)}))")
    return "\n".join(lines) + "\n"


def linux_argv(bwrap: str, p: Policy, argv: Sequence[str], python: str | None = None) -> list[str]:
    """bwrap hides the closed folders (an empty `tmpfs`; a file becomes empty) and brings the reopened ones back; the
    Landlock launcher then closes the ports. Paths that do not exist are skipped. `report` is not built here."""
    out = [bwrap, "--bind", "/", "/", "--dev-bind", "/dev", "/dev", "--die-with-parent"]
    for path in p.closed:
        if os.path.isdir(path):
            out += ["--tmpfs", path]
        elif os.path.exists(path):
            out += ["--ro-bind", "/dev/null", path]
    for path in p.reopen:
        if os.path.isdir(path):
            out += ["--bind", path, path]
    for path in p.reopen_read:
        if os.path.isdir(path):
            out += ["--ro-bind", path, path]
    out.append("--")
    if p.ports:
        out += [python or sys.executable, "-S", str(LANDLOCK_LAUNCHER), ",".join(str(x) for x in p.ports), "--"]
    return [*out, *argv]


def detect() -> tuple[str, str] | None:
    """(kind, program) this system offers, or None."""
    if sys.platform == "darwin":
        return ("sandbox-exec", SANDBOX_EXEC) if os.access(SANDBOX_EXEC, os.X_OK) else None
    if sys.platform.startswith("linux"):
        exe = shutil.which("bwrap")
        return ("bwrap", exe) if exe else None
    return None


def wrap(p: Policy, argv: Sequence[str], profile: str | Path | None = None) -> list[str]:
    """`argv` inside the wall. `off` and (on Linux) `report` run it as it is. On macOS the profile is a file when `profile`
    is given (a step keeps one), else the argument itself."""
    found = detect()
    if p.mode == "off" or found is None:
        return list(argv)
    kind, exe = found
    if kind == "bwrap":
        return linux_argv(exe, p, argv) if p.mode == "on" else list(argv)
    if profile is not None:
        return [exe, "-f", os.fspath(profile), *argv]
    return [exe, "-p", macos_profile(p), *argv]


def install_text() -> tuple[str, str | None]:
    """(what is missing, the command to fix it): the text of the failed step and of the doctor check."""
    if sys.platform == "darwin":
        return ("sandbox-exec is missing (it ships with macOS at /usr/bin/sandbox-exec)",
                "restore /usr/bin/sandbox-exec: reinstall macOS or run a Mac that has it")
    if sys.platform.startswith("linux"):
        return ("bwrap (bubblewrap) is not installed", "sudo apt-get install -y bubblewrap  # or: sudo dnf install bubblewrap")
    return (f"the wall cannot run on {sys.platform} (macOS and Linux only)", None)


_started: dict[str, Status] = {}


def _probe(kind: str, exe: str) -> str | None:
    """Close a port of a listening stand-in and start the wall: None when the program is blocked and a program on
    another port is not, else why not. The probe is a real attempt, so a wall that starts but does not hold is found."""
    with tempfile.TemporaryDirectory(prefix="mifal-wall-") as tmp:
        closed_srv, open_srv = _listener(), _listener()
        try:
            port, other = closed_srv.getsockname()[1], open_srv.getsockname()[1]
            pol = Policy(mode="on", ports=(port,), closed=())
            code = "import socket,sys; s=socket.socket(); s.settimeout(3); s.connect(('127.0.0.1',int(sys.argv[1])))"
            for target, should_work in ((port, False), (other, True)):
                argv = wrap(pol, [sys.executable, "-S", "-c", code, str(target)])
                try:
                    proc = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, check=False, cwd=real(tmp))
                except (OSError, subprocess.SubprocessError) as exc:
                    return str(exc)
                if should_work and proc.returncode != 0:
                    return (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[-300:]
                if not should_work and proc.returncode == 0:
                    return "the closed port was still reachable from inside the wall"
        finally:
            closed_srv.close()
            open_srv.close()
    return None


def _listener() -> socket.socket:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    return s


def check(*, probe: bool = True) -> Status:
    """Does the wall work on this machine? `probe=False` only looks for the program. A success is remembered."""
    found = detect()
    if found is None:
        what, fix = install_text()
        return Status(False, "none", what, fix)
    kind, exe = found
    counts = kind == "sandbox-exec"
    if probe:
        if exe in _started:
            return _started[exe]
        why = _probe(kind, exe)
        if why is not None:
            log.warning("wall (%s) did not start: %s", kind, why)
            return Status(False, kind, f"{kind} is installed but the wall did not start: {why}", _start_fix(kind), counts, exe)
        _started[exe] = Status(True, kind, f"the wall works with {kind}" + ("" if counts else " (here nothing is counted yet, also with On: #1578; Report cannot count and starts no wall)"), None, counts, exe)
        return _started[exe]
    return Status(True, kind, f"{kind} is installed", None, counts, exe)


def _start_fix(kind: str) -> str | None:
    if kind == "bwrap":
        return ("allow user namespaces (sudo sysctl -w kernel.unprivileged_userns_clone=1) and use a Linux 6.7 or newer "
                "kernel (Landlock closes the ports)")
    return "run mifal outside another sandbox: sandbox-exec cannot start inside one"


def refusal_text(status: Status) -> str:
    """The failed step's message when the wall is `on` and cannot start (the one-line `error: ... next: ...` form)."""
    text = f"error: the step did not run, because the wall around its programs cannot start: {status.detail}."
    return text + (f" next: {status.fix}, or set the wall to report or off in the repo's settings" if status.fix
                   else " next: set the wall to report or off in the repo's settings")


# -- one wall per step -------------------------------------------------------------------------------------------------

@dataclass
class Wall:
    """A step's wall: its policy and its folder (`<mifal home>/wall/<step>/`, closed to the programs: the profile, the
    wrapper script, `blocked.log`). Set with `use()` while the step runs; `run_shell` and the checks runner wrap with it."""

    policy: Policy
    dir: Path
    profile: Path = field(init=False)
    #: what `wall_scope.leave` read when the wall was left (the folder may be gone after): the count and the last try
    final_count: int | None = field(default=None, init=False)
    final_last: str = field(default="", init=False)

    def __post_init__(self) -> None:
        self.profile = self.dir / "profile.sb"

    @property
    def mode(self) -> str:
        return self.policy.mode

    @property
    def log_path(self) -> Path:
        return self.dir / "blocked.log"

    def write(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.profile.write_text(macos_profile(self.policy))
        self.log_path.write_text("")

    def argv(self, argv: Sequence[str]) -> list[str]:
        return wrap(self.policy, argv, self.profile if sys.platform == "darwin" else None)

    def blocked(self) -> int:
        """How many tries were blocked (`on`) or would have been (`report`) so far."""
        try:
            return len(self.log_path.read_text().splitlines())
        except OSError:
            return 0

    @property
    def counts(self) -> bool:
        """Whether this system tells what was blocked (macOS: the denial log); Linux does not."""
        return sys.platform == "darwin"

    def last_blocked(self) -> str:
        """The words of the latest blocked try ("" when none)."""
        try:
            lines = self.log_path.read_text().splitlines()
        except OSError:
            return ""
        return lines[-1].partition("\t")[2] if lines else ""

    def report_line(self) -> str:
        """One short line for the tries counted when the wall was left ("" when none, or the system cannot count)."""
        if not self.counts or not self.final_count:
            return ""
        verb = "blocked" if self.mode == "on" else "would block"
        return f"The wall {verb} {self.final_count} try(ies) of this program, the last one: {self.final_last}"

    def shell_env(self, shell: str | None = None) -> dict[str, str]:
        """The environment that makes Claude Code run every shell command through the wall: a wrapper script as
        `CLAUDE_CODE_SHELL_PREFIX` (it gets the whole command line in `$1`) and the shell it must use."""
        sh = shell or pick_shell()
        script = self.dir / "shell-prefix.sh"
        script.write_text(wrapper_script(self, sh))
        script.chmod(0o700)
        return {"CLAUDE_CODE_SHELL_PREFIX": str(script), "CLAUDE_CODE_SHELL": sh}


def pick_shell(environ: dict[str, str] | None = None) -> str:
    """The shell Claude Code uses: `$SHELL` when it is bash or zsh, else the first zsh, then bash, on PATH."""
    env = os.environ if environ is None else environ
    sh = env.get("SHELL", "")
    if os.path.basename(sh) in ("bash", "zsh") and os.access(sh, os.X_OK):
        return sh
    return shutil.which("zsh") or shutil.which("bash") or "/bin/bash"


def wrapper_script(wall: Wall, shell: str, polls: int = BLOCKED_POLLS) -> str:
    """`CLAUDE_CODE_SHELL_PREFIX` script: run `$1` inside the wall. When it fails and the wall blocked something meanwhile
    (`on`), one line says what and that it is on purpose (Linux cannot tell what: a failing command gets the generic
    line). A failing command waits up to 0.3 s for the denial log; one that passed is only checked once (the log may be a
    moment late: the agent is also told about the wall in its prompt)."""
    inner = " ".join(shlex.quote(a) for a in wall.argv([shell, "-c", "__CMD__"])).replace("__CMD__", '"$1"')
    fmt = shlex.quote("\n" + BLOCKED_TEXT.replace("{what}", "%s") + "\n")
    if not wall.counts:  # Linux cannot tell what was blocked: a failing command gets the generic line
        after = f"""if [ {shlex.quote(wall.mode)} = on ] && [ "$rc" -ne 0 ]; then
  printf '\\n%s\\n' {shlex.quote(GENERIC_TEXT)} >&2
fi"""
    else:
        after = f"""if [ {shlex.quote(wall.mode)} = on ]; then
  now=$(wc -l < "$LOG" 2>/dev/null || echo 0)
  if [ "$rc" -ne 0 ]; then
    for _ in $(seq {polls}); do
      [ "$now" -gt "$before" ] && break
      sleep 0.1
      now=$(wc -l < "$LOG" 2>/dev/null || echo 0)
    done
  fi
  if [ "$now" -gt "$before" ]; then
    what=$(tail -n 1 "$LOG" | cut -f2-)
    printf {fmt} "$what" >&2
  fi
fi"""
    return f"""#!/bin/bash
# mifal's wall (#1472): runs the command line in $1 inside the wall. Written by mifal; do not edit.
LOG={shlex.quote(str(wall.log_path))}
before=$(wc -l < "$LOG" 2>/dev/null || echo 0)
{inner}
rc=$?
{after}
exit $rc
"""


_current: contextvars.ContextVar[Wall | None] = contextvars.ContextVar("mifal_wall", default=None)


def use(wall: Wall | None) -> contextvars.Token:
    """Make `wall` the wall of everything started from this task (and the tasks it starts) until `reset`."""
    return _current.set(wall)


def reset(token: contextvars.Token) -> None:
    _current.reset(token)


def current() -> Wall | None:
    w = _current.get()
    return w if w is not None and w.mode != "off" else None


def wrapped(argv: Sequence[str]) -> list[str]:
    """`argv` inside the wall of the current step, or as it is when there is none."""
    w = current()
    return w.argv(argv) if w is not None else list(argv)


def wrapped_program(exe: str) -> str:
    """A program that another program starts for itself (Playwright's own Chromium: `launch(executable_path=...)`) inside
    the current wall: a small script that runs `exe` through the wall with the arguments it gets. `exe` itself when there is
    no wall. The script sits in the wall's folder, which the programs cannot read."""
    w = current()
    if w is None:
        return exe
    script = w.dir / f"wrapped-{Path(exe).name}.sh"
    script.write_text("#!/bin/sh\nexec " + " ".join(shlex.quote(a) for a in w.argv([exe])) + ' "$@"\n')
    script.chmod(0o700)
    return str(script)


async def note_after(w: Wall | None, before: int, failed: bool, polls: int = BLOCKED_POLLS) -> str:
    """The line that goes after the output of a walled program that failed (`run_shell`, a check script): what was blocked
    and that it is on purpose (macOS, when the count grew since `before`), or the generic line (Linux). "" when the wall
    is not `on`, the program passed, or nothing was blocked. A failing program waits up to 0.1 s x `polls` for the log."""
    if w is None or w.mode != "on" or not failed:
        return ""
    if not w.counts:
        return GENERIC_TEXT
    for _ in range(polls):
        if await asyncio.to_thread(w.blocked) > before:
            break
        await asyncio.sleep(0.1)
    if await asyncio.to_thread(w.blocked) > before:
        return BLOCKED_TEXT.format(what=w.last_blocked())
    return ""


def describe(op: str, target: str, ports: Sequence[int]) -> str:
    """What the denial log line was about, in words for the agent and the run page."""
    m = re.fullmatch(r"remote:\*:(\d+)", target)
    if op == "network-outbound" and m:
        return f"a connection to mifal's address (port {m.group(1)})" if int(m.group(1)) in ports else f"a connection to port {m.group(1)}"
    if op == "network-outbound":
        return f"a connection to {target}"
    return f"{'writing' if op.startswith('file-write') else 'reading'} {target}"


#: variables of Claude Code's own settings that would replace the wall's
CLASH_NAMES = ("CLAUDE_CODE_SHELL_PREFIX", "CLAUDE_CODE_SHELL")


def settings_clash(cwd: Path) -> list[str]:
    """The names in `env` of the repo's `.claude/settings.json` and `settings.local.json` that would replace the wall's."""
    import json

    found: list[str] = []
    for name in ("settings.json", "settings.local.json"):
        try:
            env = json.loads((cwd / ".claude" / name).read_text()).get("env") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(env, dict):
            found += [n for n in CLASH_NAMES if n in env and n not in found]
    return found
