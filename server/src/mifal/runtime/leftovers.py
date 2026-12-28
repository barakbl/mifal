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

Programs of a phone audit, a design check, a check script or a merge stage carry the same mark (#1482), plus
`MIFAL_MARK=<owner pid>:<owner start>:<home id>:<root id>` and `MIFAL_JOB=<one command>`. `left_over` says which marked
programs nobody owns any more; the runtime sweeps them at its start and once an hour. A signal goes out only after the
process's start time was read again, so a reused process number is never hit.

Every read of the machine goes through `list_processes`, `read_table` and `read_starts`, which tests replace; nothing
here raises."""

from __future__ import annotations

import calendar
import hashlib
import logging
import os
import re
import signal
import subprocess
import time
from collections import Counter
from dataclasses import replace
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("mifal.leftovers")

RUN_VAR, STEP_VAR, ROOT_VAR = "MIFAL_RUN", "MIFAL_STEP", "MIFAL_ROOT"
MARK_VAR, JOB_VAR = "MIFAL_MARK", "MIFAL_JOB"
GRACE_S = 3.0
#: how long a step, an audit or a check gives its programs to stop at a timeout or a cancel (Playwright stops its servers)
STEP_GRACE_S = 10.0
#: two readings of a start time (seconds) that differ by no more than this are the same process
START_SLACK_S = 1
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
    started: int = 0  # epoch seconds (0 = unknown): with the pid it names one process, a reused pid starts later
    rss_kb: int = 0
    mark: str = ""  # MIFAL_MARK
    job: str = ""  # MIFAL_JOB


def path_id(path: Path | str) -> str:
    """12 characters that name a path without telling it (a check must not learn where the service lives).
    A `Home` (as `features` takes it) names its folder."""
    if not isinstance(path, (str, Path)):
        path = path.root
    try:
        resolved = str(Path(path).expanduser().resolve())
    except (OSError, RuntimeError):
        resolved = str(path)
    return hashlib.sha256(resolved.encode()).hexdigest()[:12]


def home_path() -> Path:
    return Path(os.environ.get("MIFAL_HOME") or "~/.mifal").expanduser()


@dataclass(frozen=True)
class Mark:
    owner_pid: int
    owner_start: int
    home: str
    root: str


def parse_mark(text: str) -> Mark | None:
    parts = text.split(":")
    if len(parts) != 4 or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    return Mark(int(parts[0]), int(parts[1]), parts[2], parts[3])


def same_start(a: int, b: int) -> bool:
    return abs(a - b) <= START_SLACK_S


_own: dict[int, int] = {}


def _own_start(me: int) -> int:
    """Our own start time, read once (a mark is made for every step and every check; `ps` costs a process each time)."""
    if me not in _own:
        got = read_starts([me]).get(me, 0)
        if not got:
            return 0  # not read: ask again next time
        _own.clear()
        _own[me] = got
    return _own[me]


def marker_env(ticket: str, seq: int, step_id: str, root: Path | str, home: Path | str | None = None) -> dict[str, str]:
    """The variables that tie a process to the step that started it. `MIFAL_MARK` also says which mifal process owns it
    and which home and repo it belongs to, so a later sweep stops it only when that owner is gone or has finished the work."""
    me = os.getpid()
    started = _own_start(me)
    mark = f"{me}:{started}:{path_id(home if home is not None else home_path())}:{path_id(root)}"
    return {RUN_VAR: f"{ticket}/{seq}", STEP_VAR: step_id, ROOT_VAR: str(root), MARK_VAR: mark}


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


_NAMES = (RUN_VAR, STEP_VAR, ROOT_VAR, MARK_VAR, JOB_VAR)
_MARK = {name: re.compile(rf"(?:^|\s){name}=(\S+)") for name in _NAMES}


def _boot_time() -> int:
    try:
        for line in Path("/proc/stat").read_text().splitlines():
            if line.startswith("btime "):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _read_proc() -> list[Proc]:
    """Linux: `/proc/<pid>/{environ,cmdline,stat}` of the processes this user owns."""
    uid, me = os.getuid(), os.getpid()
    clk = os.sysconf("SC_CLK_TCK")
    page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
    boot = _boot_time()
    try:
        up = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return []
    names = {n.encode() for n in _NAMES}
    out: list[Proc] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            env = (entry / "environ").read_bytes().split(b"\0")
            marks = {k.decode(errors="replace"): v.decode(errors="replace")
                     for k, _, v in (e.partition(b"=") for e in env) if k in names}
            if RUN_VAR not in marks and JOB_VAR not in marks:
                continue
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            stat = (entry / "stat").read_text()
            fields = stat[stat.rindex(")") + 2:].split()  # state, ppid, ... utime(11), stime(12), ..., starttime(19), ..., rss(21)
            ppid, ticks, start = int(fields[1]), int(fields[11]) + int(fields[12]), int(fields[19])
            rss = int(fields[21]) * page_kb
        except (OSError, ValueError, IndexError):
            continue
        elapsed = max(up - start / clk, 0.01)
        out.append(Proc(int(entry.name), ppid, marks.get(RUN_VAR, ""), marks.get(STEP_VAR, ""), marks.get(ROOT_VAR, ""),
                        round(ticks / clk / elapsed * 100, 1), int(elapsed), cmd,
                        boot + int(start / clk) if boot else 0, rss, marks.get(MARK_VAR, ""), marks.get(JOB_VAR, "")))
    return out


def _ps(args: list[str]) -> str:
    try:
        env = {**os.environ, "LC_ALL": "C", "TZ": "UTC"}  # `lstart` reads the same way everywhere
        return subprocess.run(["ps", *args], capture_output=True, text=True, timeout=15, check=False, env=env).stdout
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
    started: int = 0
    rss_kb: int = 0


def _lstart(words: list[str]) -> int:
    """`Mon Dec 28 10:11:12 2026` (`ps -o lstart`, in UTC) as epoch seconds; 0 when it does not parse."""
    try:
        return calendar.timegm(time.strptime(" ".join(words), "%a %b %d %H:%M:%S %Y"))
    except ValueError:
        return 0


def _table(uid: str) -> dict[int, Row]:
    rows: dict[int, Row] = {}
    for line in _ps(["-ww", "-U", uid, "-o", "pid=,ppid=,pgid=,pcpu=,etime=,rss=,lstart=,command="]).splitlines():
        parts = line.split(None, 11)
        if len(parts) < 12 or not all(p.isdigit() for p in parts[:3]) or not parts[5].isdigit():
            continue
        try:
            rows[int(parts[0])] = Row(
                int(parts[0]), int(parts[1]), int(parts[2]), float(parts[3]), _etime_s(parts[4]), parts[11].strip(),
                _lstart(parts[6:11]), int(parts[5]))
        except ValueError:
            continue
    return rows


#: the process table; tests replace it (the suite's conftest stubs it so no test reads the real machine)
read_table: Callable[[], dict[int, Row]] = lambda: _table(str(os.getuid()))


def _read_starts(pids: list[int]) -> dict[int, int]:
    """pid -> start time (epoch seconds) of the processes that exist. Empty when `ps` cannot be read (our own pid is
    always asked for: if it is missing from the answer, the answer is worth nothing)."""
    me = os.getpid()
    want = sorted({*pids, me})
    got: dict[int, int] = {}
    for line in _ps(["-o", "pid=,lstart=", "-p", ",".join(map(str, want))]).splitlines():
        parts = line.split()
        if len(parts) == 6 and parts[0].isdigit():
            if started := _lstart(parts[1:]):
                got[int(parts[0])] = started
    return got if me in got else {}


#: pid -> start time; tests replace it
read_starts: Callable[[list[int]], dict[int, int]] = _read_starts


def starts_known(pids: list[int]) -> dict[int, int] | None:
    """The start times of the processes that exist; None when the machine could not be read (do not guess then)."""
    try:
        got = read_starts(pids)
    except Exception:  # noqa: BLE001
        log.exception("could not read the start times")
        return None
    return got or None


def infer(table: dict[int, Row], marked: dict[int, dict[str, str]], own_pgid: int) -> dict[int, dict[str, str]]:
    """macOS hides the environment of Apple's own binaries (`/bin/sh`, `/bin/zsh`, `/bin/sleep`), so the marker of a shell
    or a `sleep` cannot be read. A process is marked too when it descends (by parent) from a marked one, or shares the
    process group of one (a group survives the re-parenting of its members), when the leader of that group is gone or marked.
    Our own group is never used: the agent CLI may share it with the service."""
    out = dict(marked)

    def usable(pgid: int) -> bool:
        """A group is shared only when its leader is gone (a group survives the re-parenting of its members) or is marked
        itself. The leader of the service's own group is neither: the CLIs the SDK starts share that group, so one marked
        CLI there must not mark the service and every other agent (#1490)."""
        return pgid not in (0, 1, own_pgid) and (pgid not in table or pgid in out)

    groups = {table[pid].pgid: m for pid, m in out.items() if pid in table and table[pid].pgid not in (0, 1, own_pgid)}
    changed = True
    while changed:
        changed = False
        for pid, row in table.items():
            if pid in out:
                continue
            source = out.get(row.ppid) or (groups.get(row.pgid) if usable(row.pgid) else None)
            if source is not None and pid > 1:
                out[pid] = source
                changed = True
                if row.pgid not in (0, 1, own_pgid):
                    groups.setdefault(row.pgid, source)
    return out


#: processes seen while their parent was alive, kept for the day they are re-parented: pid -> (start time, markers)
_known: dict[int, tuple[int, dict[str, str]]] = {}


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
        if row is None or (f"{RUN_VAR}=" not in rest and f"{JOB_VAR}=" not in rest):
            continue
        tail = rest[len(row.command):] if rest.startswith(row.command) else rest
        marks = {name: m.group(1) for name, rx in _MARK.items() if (m := rx.search(tail))}
        if RUN_VAR in marks or JOB_VAR in marks:
            marked[row.pid] = marks
    try:
        own_pgid = os.getpgrp()
    except OSError:
        own_pgid = 0
    found = infer(table, marked, own_pgid)
    for pid, (started, marks) in list(_known.items()):  # seen before: still the same process? (an `exec` keeps the start)
        if pid not in table or not same_start(table[pid].started, started):
            _known.pop(pid, None)  # not `del`: a worker thread (the end of a command) may have dropped it already
        elif pid not in found:
            found[pid] = marks
    for pid, marks in found.items():
        _known[pid] = (table[pid].started, marks)
    return [
        Proc(pid, table[pid].ppid, m.get(RUN_VAR, ""), m.get(STEP_VAR, ""), m.get(ROOT_VAR, ""), table[pid].cpu, table[pid].elapsed_s,
             table[pid].command, table[pid].started, table[pid].rss_kb, m.get(MARK_VAR, ""), m.get(JOB_VAR, ""))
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


def scan(
    run: str | None = None, step: str | None = None, root: Path | str | None = None, job: str | None = None,
) -> list[Proc]:
    """Marked processes, optionally of one run (`ticket/seq`), step, project root and job. Never our own pid. A process
    that carries a mark is compared by the root's id (a path with a space cannot be read back from `ps`)."""
    me = os.getpid()
    try:
        procs = list_processes()
    except Exception:  # noqa: BLE001
        log.exception("could not list the marked processes")
        return []
    return [
        p for p in procs
        if p.pid != me and (run is None or p.run == run) and (step is None or p.step == step)
        and (job is None or p.job == job) and (root is None or _in_root(p, root))
    ]


def _in_root(p: Proc, root: Path | str) -> bool:
    mark = parse_mark(p.mark)
    return mark.root == path_id(root) if mark is not None else p.root == str(root)


# ---- stopping ----------------------------------------------------------------------------------------


def _zombie(pid: int) -> bool:
    """Linux: an exited process nobody has reaped yet (`kill(pid, 0)` still succeeds on it)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rindex(")") + 2:].split()[0] == "Z"
    except (OSError, ValueError, IndexError):
        return False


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
    return not _zombie(pid)


def _send(pid: int, sig: int) -> bool:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        log.warning("not allowed to signal pid %s", pid)
        return False
    return True


def with_descendants(procs: Iterable[Proc], table: dict[int, Row] | None = None) -> list[Proc]:
    """`procs` and every process below them (by parent), whatever their environment says: a program that cleared the
    mark is still its parent's child. Never our own pid or the processes we descend from."""
    rows = table if table is not None else read_table()
    out = {p.pid: p for p in procs}
    keep_out = set(lineage(os.getpid(), rows)) | {os.getpid()}
    children: dict[int, list[Row]] = {}
    for row in rows.values():
        children.setdefault(row.ppid, []).append(row)
    todo = list(out.values())
    while todo:
        parent = todo.pop()
        for row in children.get(parent.pid, []):
            if row.pid in out or row.pid in keep_out or row.pid <= 1:
                continue
            child = replace(parent, pid=row.pid, ppid=row.ppid, cpu=row.cpu, elapsed_s=row.elapsed_s, command=row.command,
                            started=row.started, rss_kb=row.rss_kb)
            out[row.pid] = child
            todo.append(child)
    return list(out.values())


def _same_process(procs: list[Proc]) -> list[Proc]:
    """The processes that are still the ones we saw: a pid that is gone, or now started later, is dropped. A process with
    no start time (a test's, or a reader that gave none) is kept."""
    checked = [p for p in procs if p.started]
    if not checked:
        return procs
    now = starts_known([p.pid for p in checked])
    if now is None:  # cannot tell: signal nothing that could be another process
        return [p for p in procs if not p.started]
    return [p for p in procs if not p.started or (p.pid in now and same_start(now[p.pid], p.started))]


def stop(
    procs: Iterable[Proc], grace_s: float = GRACE_S, *, alive: Callable[[int], bool] | None = None,
    send: Callable[[int, int], bool] | None = None, sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[Proc]:
    """SIGTERM every process, wait up to `grace_s` for them to go, SIGKILL what is left. Blocking: call it from a thread.
    The start time of each process is read again right before each signal: a process number that now belongs to another
    process gets nothing. Returns the processes that were still there to signal."""
    is_alive, kill = alive or _alive, send or _send
    me = os.getpid()
    todo = _same_process([p for p in procs if p.pid != me and p.pid > 1])
    signalled = [p for p in todo if kill(p.pid, signal.SIGTERM)]
    for p in signalled:  # #1490: an agent that ends now was stopped by mifal, not from outside
        _stopped[(p.root, p.run, p.step)] = time.monotonic()
    deadline = clock() + grace_s
    left = [p for p in signalled if is_alive(p.pid)]
    while left and clock() < deadline:
        sleep(0.1)
        left = [p for p in left if is_alive(p.pid)]
    for p in _same_process(left):
        kill(p.pid, signal.SIGKILL)
    return signalled


#: (root, run, step) -> when mifal itself last signalled a process of that step (`stopped_by_mifal`)
_stopped: dict[tuple[str, str, str], float] = {}
#: how long after mifal's own stop an agent's death still counts as mifal's doing
STOPPED_WINDOW_S = 15.0


def stopped_by_mifal(root: Path | str, run: str, step: str, within_s: float = STOPPED_WINDOW_S) -> bool:
    """True when mifal itself signalled a process of this step (or, with an empty `step`, of this run) in the last
    `within_s` seconds: an agent that ends by a signal then was not stopped from outside (#1490)."""
    now = time.monotonic()
    for (r, ru, st), at in list(_stopped.items()):
        if now - at > 300:
            del _stopped[(r, ru, st)]
        elif r == str(root) and ru == run and (st == step or not step) and now - at <= within_s:
            return True
    return False


# ---- what an agent may stop (#1490) -----------------------------------------------------------------------


def parent_of(pid: int, table: dict[int, Row] | None = None) -> int | None:
    rows = table if table is not None else _table(str(os.getuid()))
    row = rows.get(pid)
    return row.ppid if row is not None else None


def lineage(pid: int | None = None, table: dict[int, Row] | None = None) -> list[int]:
    """`pid` and its ancestors, nearest first (the process table is read once)."""
    rows = table if table is not None else _table(str(os.getuid()))
    out: list[int] = []
    cur = pid if pid is not None else os.getpid()
    while cur > 1 and cur not in out and len(out) < 64:
        out.append(cur)
        row = rows.get(cur)
        if row is None:
            break
        cur = row.ppid
    return out


def server_pid_of(run: str, step: str, root: Path | str, table: dict[int, Row] | None = None) -> int | None:
    """The pid of the process that started the agent of this step, read from the calling process's ancestors: the parent of the
    topmost ancestor that carries the step's mark. None when no ancestor does (the caller is no agent's command)."""
    marked = {p.pid for p in scan(run, step, root)}
    chain = lineage(os.getpid(), table)
    top = [pid for pid in chain if pid in marked]
    if not top:
        return None
    return parent_of(top[-1], table)


def own_programs(
    run: str, step: str, root: Path | str, server_pid: int | None, exclude: Iterable[int] = (),
) -> list[Proc]:
    """The programs a step started: its marked processes, without the agents themselves (a marked process whose parent is
    the server: the agent's own CLI, and the CLIs of the step's research sub-agents, which share its mark) and without
    `exclude` (the asking command's own lineage). Without `server_pid` a marked process whose parent is neither marked nor
    pid 1 counts as an agent."""
    procs = scan(run, step, root)
    skip = set(exclude)
    me = os.getpid()
    skip |= {p.pid for p in procs if p.ppid == me and os.path.basename(p.command.split(" ", 1)[0]) == "ps"}  # that read the table
    pids = {p.pid for p in procs}

    def is_agent(p: Proc) -> bool:
        if server_pid is not None:
            return p.ppid == server_pid
        return p.ppid not in pids and p.ppid > 1

    return [p for p in procs if p.pid not in skip and not is_agent(p)]


def owns_pid_for(run: str, step: str, root: Path | str, server_pid: int | None = None) -> Callable[[int], bool]:
    """The guard's question "may this agent signal this pid?": yes for a program of its own step, and for a pid that does not
    exist (the signal then does nothing). The table is read once per call of the returned function."""
    me = server_pid if server_pid is not None else os.getpid()

    def owns(pid: int) -> bool:
        if pid <= 1:
            return False
        if not _exists(pid):
            return True
        return pid in {p.pid for p in own_programs(run, step, root, me)}

    return owns


def _exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError:
        return False
    return True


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


# ---- what nobody owns any more (#1482) ----------------------------------------------------------------------


def owners_alive(procs: Iterable[Proc]) -> Callable[[int, int], bool]:
    """The question "is the process that started this work still there?" (pid and start time). The table is read once.
    When it cannot be read the answer is always yes: nothing is stopped on a guess."""
    pids = sorted({m.owner_pid for p in procs if (m := parse_mark(p.mark)) is not None})
    now = starts_known(pids) if pids else {}

    def alive(pid: int, started: int) -> bool:
        if now is None:
            return True
        return pid in now and (not started or same_start(now[pid], started))

    return alive


def left_over(
    p: Proc, *, root: Path | str, home_id: str, me: tuple[int, int], is_live: Callable[[Proc], bool],
    owner_alive: Callable[[int, int], bool],
) -> bool:
    """True when a marked program of this repo and this home is left over: its owner process is gone, or we are its owner
    and the work it was started for is not live any more. The work of another living process (a person's own
    `mifal phone-audit`, another mifal using the same home) and of another home or repo is never left over. A program
    with no `MIFAL_MARK` (started by an older mifal) is ours by its root, as before."""
    if not p.run:
        return False  # carries a job only: its owner is the call that is waiting for it
    mark = parse_mark(p.mark)
    if mark is None:
        return _in_root(p, root) and not is_live(p)
    if mark.root != path_id(root) or mark.home != home_id:
        return False
    if not owner_alive(mark.owner_pid, mark.owner_start):
        return True
    ours = mark.owner_pid == me[0] and (not me[1] or not mark.owner_start or same_start(me[1], mark.owner_start))
    return ours and not is_live(p)


def left_over_of(
    procs: Iterable[Proc], root: Path | str, home: Path | str, is_live: Callable[[Proc], bool],
) -> list[Proc]:
    """The programs among `procs` that `left_over` names. `procs` were read before `is_live` is asked: a step that starts
    in between has no program in the list yet."""
    procs = list(procs)
    me = os.getpid()
    mine = (me, (starts_known([me]) or {}).get(me, 0))
    alive = owners_alive(procs)
    hid = path_id(home)
    return [p for p in procs if left_over(p, root=root, home_id=hid, me=mine, is_live=is_live, owner_alive=alive)]


def _env_text(pids: list[int]) -> dict[int, str]:
    """pid -> the command line with the environment behind it (`ps eww`), for the few programs that are asked about."""
    out: dict[int, str] = {}
    if not pids:
        return out
    for line in _ps(["eww", "-p", ",".join(map(str, pids)), "-o", "pid=,command="]).splitlines():
        pid_s, _, rest = line.strip().partition(" ")
        if pid_s.isdigit():
            out[int(pid_s)] = rest
    return out


#: pid -> command line with environment; tests replace it
read_env_text: Callable[[list[int]], dict[int, str]] = _env_text


def age_text(seconds: int) -> str:
    days, rest = divmod(max(int(seconds), 0), 86400)
    hours, rest = divmod(rest, 3600)
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {rest // 60} min" if hours else f"{rest // 60} min"


def memory_text(kb: int) -> str:
    return f"{kb / 1024:.0f} MB" if kb < 1024 * 1024 else f"{kb / 1024 / 1024:.1f} GB"


def describe_left(procs: list[Proc], who: str) -> str:
    """`Stopped 2 programs left running by 05-ui-review: `uv run mifal serve` (3 d 4 h old, 212 MB), ...`"""
    n = len(procs)
    shown = ", ".join(
        f"`{short(p.command) or f'pid {p.pid}'}` ({age_text(p.elapsed_s)} old, {memory_text(p.rss_kb)})" for p in procs[:4]
    )
    if n > 4:
        shown += f" and {n - 4} more"
    return f"Stopped {n} program{'s' if n != 1 else ''} left running by {who}: {shown}"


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
