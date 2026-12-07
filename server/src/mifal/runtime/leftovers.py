"""Processes an agent step leaves running (#487): mark them, find them, stop them, and watch for runaways.

Every agent process gets `MIFAL_RUN=<ticket>/<seq>`, `MIFAL_STEP=<step id>` and `MIFAL_ROOT=<project root>` in its
environment (`marker_env`). Children inherit them, including background and re-parented ones (`cmd &`, `( cmd & )`),
so the environment is how they are found again: `/proc/<pid>/environ` on Linux, `ps eww` on macOS. Only processes of
the current user are looked at.

- `scan()` lists the marked processes; `stop(procs)` sends SIGTERM, then SIGKILL after a grace period.
- The executor stops a step's leftovers when the step ends (any way), the run's leftovers when the run ends, and the
  runtime stops every leftover of its repo at start and stop (`reap_root`).
- `Watcher` flags marked processes of a running step that are re-parented to pid 1 and use a lot of CPU for minutes.
  `ps` reports CPU as an average over the process's life (macOS and Linux alike): a loop that burns from its start
  reads as busy at once, one that burned for a minute after a long idle does not.

Every read of the machine goes through `list_processes`, which tests replace; nothing here raises."""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("mifal.leftovers")

RUN_VAR, STEP_VAR, ROOT_VAR = "MIFAL_RUN", "MIFAL_STEP", "MIFAL_ROOT"
GRACE_S = 3.0
#: a re-parented process using at least this much CPU ...
RUNAWAY_CPU = 50.0
#: ... for this long (by the watcher's own clock) is a runaway
RUNAWAY_MIN_S = 180.0
CUT_COMMAND = 80


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    run: str  # "<ticket>/<seq>"
    step: str
    root: str
    cpu: float
    elapsed_s: int
    command: str


def marker_env(ticket: str, seq: int, step_id: str, root: Path | str) -> dict[str, str]:
    """The variables that tie a process to the step that started it."""
    return {RUN_VAR: f"{ticket}/{seq}", STEP_VAR: step_id, ROOT_VAR: str(root)}


def short(command: str, limit: int = CUT_COMMAND) -> str:
    one = " ".join(command.split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


# ---- reading the machine ---------------------------------------------------------------------------


def _etime_s(text: str) -> int:
    """`[[dd-]hh:]mm:ss` as seconds (0 when it does not parse)."""
    try:
        days, _, rest = text.rpartition("-")
        parts = [int(p) for p in rest.split(":")]
        secs = 0
        for p in parts:
            secs = secs * 60 + p
        return secs + (int(days) * 86400 if days else 0)
    except ValueError:
        return 0


_MARK = {name: re.compile(rf"(?:^|\s){name}=(\S+)") for name in (RUN_VAR, STEP_VAR, ROOT_VAR)}


def _read_proc() -> list[Proc]:
    """Linux: `/proc/<pid>/{environ,cmdline,stat}` of the processes this user owns."""
    uid, me = os.getuid(), os.getpid()
    clk = os.sysconf("SC_CLK_TCK")
    try:
        up = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return []
    out: list[Proc] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            env = (entry / "environ").read_bytes().split(b"\0")
            marks = {k.decode(errors="replace"): v.decode(errors="replace")
                     for k, _, v in (e.partition(b"=") for e in env) if k in (b"MIFAL_RUN", b"MIFAL_STEP", b"MIFAL_ROOT")}
            if RUN_VAR not in marks:
                continue
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            stat = (entry / "stat").read_text()
            fields = stat[stat.rindex(")") + 2:].split()  # state, ppid, ... utime(11), stime(12), ..., starttime(19)
            ppid, ticks, start = int(fields[1]), int(fields[11]) + int(fields[12]), int(fields[19])
        except (OSError, ValueError, IndexError):
            continue
        elapsed = max(up - start / clk, 0.01)
        out.append(Proc(int(entry.name), ppid, marks[RUN_VAR], marks.get(STEP_VAR, ""), marks.get(ROOT_VAR, ""),
                        round(ticks / clk / elapsed * 100, 1), int(elapsed), cmd))
    return out


def _ps(args: list[str]) -> str:
    try:
        return subprocess.run(["ps", *args], capture_output=True, text=True, timeout=15, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


@dataclass(frozen=True)
class Row:
    """One line of the plain process table."""

    pid: int
    ppid: int
    pgid: int
    cpu: float
    elapsed_s: int
    command: str


def _table(uid: str) -> dict[int, Row]:
    rows: dict[int, Row] = {}
    for line in _ps(["-ww", "-U", uid, "-o", "pid=,ppid=,pgid=,pcpu=,etime=,command="]).splitlines():
        parts = line.split(None, 5)
        if len(parts) < 6 or not all(p.isdigit() for p in parts[:3]):
            continue
        try:
            rows[int(parts[0])] = Row(int(parts[0]), int(parts[1]), int(parts[2]), float(parts[3]), _etime_s(parts[4]), parts[5].strip())
        except ValueError:
            continue
    return rows


def infer(table: dict[int, Row], marked: dict[int, dict[str, str]], own_pgid: int) -> dict[int, dict[str, str]]:
    """macOS hides the environment of Apple's own binaries (`/bin/sh`, `/bin/zsh`, `/bin/sleep`), so the marker of a shell
    or a `sleep` cannot be read. A process is marked too when it descends (by parent) from a marked one, or shares the
    process group of one (a group survives the re-parenting of its members). Our own group is never used: the agent CLI
    may share it with the service."""
    out = dict(marked)
    groups = {table[pid].pgid: m for pid, m in out.items() if pid in table and table[pid].pgid not in (0, 1, own_pgid)}
    changed = True
    while changed:
        changed = False
        for pid, row in table.items():
            if pid in out:
                continue
            source = out.get(row.ppid) or groups.get(row.pgid)
            if source is not None and pid > 1:
                out[pid] = source
                changed = True
                if row.pgid not in (0, 1, own_pgid):
                    groups.setdefault(row.pgid, source)
    return out


#: processes seen while their parent was alive, kept for the day they are re-parented: pid -> (command, markers)
_known: dict[int, tuple[str, dict[str, str]]] = {}


def _read_ps() -> list[Proc]:
    """macOS and other BSDs: `ps eww` appends the environment to each command. The plain table gives the rest, and lets us
    read the environment only after the command (a command line that merely names `MIFAL_RUN=` is not a marker)."""
    uid, me = str(os.getuid()), os.getpid()
    table = _table(uid)
    if not table:
        return []
    marked: dict[int, dict[str, str]] = {}
    for line in _ps(["eww", "-U", uid, "-o", "pid=,command="]).splitlines():
        pid_s, _, rest = line.strip().partition(" ")
        row = table.get(int(pid_s)) if pid_s.isdigit() else None
        if row is None or f"{RUN_VAR}=" not in rest:
            continue
        tail = rest[len(row.command):] if rest.startswith(row.command) else rest
        marks = {name: m.group(1) for name, rx in _MARK.items() if (m := rx.search(tail))}
        if RUN_VAR in marks:
            marked[row.pid] = marks
    try:
        own_pgid = os.getpgrp()
    except OSError:
        own_pgid = 0
    found = infer(table, marked, own_pgid)
    for pid, (command, marks) in list(_known.items()):  # seen before: still the same process?
        if pid not in table or table[pid].command != command:
            del _known[pid]
        elif pid not in found:
            found[pid] = marks
    for pid, marks in found.items():
        _known[pid] = (table[pid].command, marks)
    return [
        Proc(pid, table[pid].ppid, m[RUN_VAR], m.get(STEP_VAR, ""), m.get(ROOT_VAR, ""), table[pid].cpu, table[pid].elapsed_s,
             table[pid].command)
        for pid, m in sorted(found.items()) if pid != me and pid in table
    ]


def read_processes() -> list[Proc]:
    """Every marked process of this user (`[]` when the machine cannot be read)."""
    try:
        return _read_proc() if Path("/proc/self/environ").exists() else _read_ps()
    except Exception:  # noqa: BLE001 - a reader never breaks a step or the loop
        log.exception("could not list the marked processes")
        return []


#: the reader; tests replace it (the suite's conftest stubs it so no test looks at the real machine)
list_processes: Callable[[], list[Proc]] = read_processes


def scan(run: str | None = None, step: str | None = None, root: Path | str | None = None) -> list[Proc]:
    """Marked processes, optionally of one run (`ticket/seq`), step and project root. Never our own pid."""
    me = os.getpid()
    try:
        procs = list_processes()
    except Exception:  # noqa: BLE001
        log.exception("could not list the marked processes")
        return []
    return [
        p for p in procs
        if p.pid != me and (run is None or p.run == run) and (step is None or p.step == step)
        and (root is None or p.root == str(root))
    ]


# ---- stopping ----------------------------------------------------------------------------------------


def _alive(pid: int) -> bool:
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:  # our own child that ended: reap it
            return False
    except ChildProcessError:
        pass
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _send(pid: int, sig: int) -> bool:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        log.warning("not allowed to signal pid %s", pid)
        return False
    return True


def stop(
    procs: Iterable[Proc], grace_s: float = GRACE_S, *, alive: Callable[[int], bool] | None = None,
    send: Callable[[int, int], bool] | None = None, sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[Proc]:
    """SIGTERM every process, wait up to `grace_s` for them to go, SIGKILL what is left. Blocking: call it from a thread.
    Returns the processes that were still there to signal."""
    is_alive, kill = alive or _alive, send or _send
    me = os.getpid()
    todo = [p for p in procs if p.pid != me and p.pid > 1]
    signalled = [p for p in todo if kill(p.pid, signal.SIGTERM)]
    deadline = clock() + grace_s
    left = [p for p in signalled if is_alive(p.pid)]
    while left and clock() < deadline:
        sleep(0.1)
        left = [p for p in left if is_alive(p.pid)]
    for p in left:
        kill(p.pid, signal.SIGKILL)
    return signalled


def describe(procs: list[Proc], who: str = "agent") -> str:
    """`Stopped 6 processes the Coder left running: `while :; do :; done` ×6`."""
    counts = Counter(short(p.command) or f"pid {p.pid}" for p in procs)
    what = ", ".join(f"`{cmd}`" + (f" ×{n}" if n > 1 else "") for cmd, n in counts.most_common(4))
    if len(counts) > 4:
        what += f" and {len(counts) - 4} more kinds"
    n = len(procs)
    return f"Stopped {n} process{'es' if n != 1 else ''} the {who} left running: {what}"


def reap(run: str | None, step: str | None, root: Path | str, grace_s: float = GRACE_S) -> list[Proc]:
    """Stop the marked processes of one run/step in this project (blocking)."""
    procs = scan(run, step, root)
    return stop(procs, grace_s) if procs else []


def reap_root(root: Path | str, keep_runs: Iterable[str] = (), grace_s: float = GRACE_S) -> list[Proc]:
    """Stop every marked process of this project except those of `keep_runs` (a service start or stop; blocking)."""
    keep = set(keep_runs)
    procs = [p for p in scan(root=root) if p.run not in keep]
    return stop(procs, grace_s) if procs else []


# ---- the watcher ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Runaway:
    pid: int
    ticket: str
    seq: int
    step: str
    command: str
    cpu: float
    elapsed_s: int


def split_run(run: str) -> tuple[str, int] | None:
    ticket, _, seq = run.rpartition("/")
    return (ticket, int(seq)) if ticket and seq.isdigit() else None


class Watcher:
    """Flags marked processes of a running step that are re-parented to pid 1 and busy for `min_s` seconds."""

    def __init__(self, min_s: float = RUNAWAY_MIN_S, cpu: float = RUNAWAY_CPU) -> None:
        self.min_s, self.cpu = min_s, cpu
        self._since: dict[int, float] = {}
        self._flagged: dict[int, Runaway] = {}

    def tick(self, now: float, procs: Iterable[Proc], running: set[tuple[str, str]]) -> list[Runaway]:
        """`running` = (run, step id) pairs of the steps that run now. Returns the processes flagged for the first time."""
        procs = list(procs)
        busy = {
            p.pid: p for p in procs
            if p.ppid == 1 and p.cpu >= self.cpu and (p.run, p.step) in running and split_run(p.run) is not None
        }
        self._since = {pid: t for pid, t in self._since.items() if pid in busy}
        alive = {p.pid for p in procs}
        self._flagged = {pid: r for pid, r in self._flagged.items() if pid in alive}
        new: list[Runaway] = []
        for pid, p in busy.items():
            since = self._since.setdefault(pid, now)
            if now - since < self.min_s:
                continue
            ticket, seq = split_run(p.run)  # type: ignore[misc]
            run = Runaway(pid, ticket, seq, p.step, p.command, p.cpu, p.elapsed_s)
            if pid not in self._flagged:
                new.append(run)
            self._flagged[pid] = run
        return new

    def flagged(self) -> list[Runaway]:
        return list(self._flagged.values())
