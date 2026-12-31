"""Commands the safety net runs (reach, mutants, programs) in a process group of their own, so a stop of mifal or a
timeout ends the whole group (node, browsers, servers) and not only the child."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
from pathlib import Path

from .runtime import wall
from .runtime.childenv import child_environ

log = logging.getLogger("mifal.net")

#: seconds to wait for the output after the group was killed: a child that left the group (`setsid`) can hold the pipe open (#1570)
DRAIN_S = 5.0


class OutputHeld(subprocess.TimeoutExpired):
    """A command ran out of time and its group was killed, but a child that left the group still holds its output: mifal
    stopped waiting for it. A `TimeoutExpired`, so the callers' handling of a timeout applies."""

    def __init__(self, cmd: object, timeout: float, drain: float = DRAIN_S) -> None:
        super().__init__(cmd, timeout)
        self.drain = drain

    def __str__(self) -> str:
        return (f"Command {self.cmd!r} timed out after {self.timeout:g} seconds and was stopped, but a child process still "
                f"holds its output: gave up waiting for it after {self.drain:g} seconds")


class Canceller:
    """The process groups of the commands running now. `cancel()` kills them all and refuses new ones until `reset()`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: set[subprocess.Popen] = set()
        self.cancelled = False

    def reset(self) -> None:
        with self._lock:
            self.cancelled = False

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            procs = list(self._procs)
        for p in procs:
            kill_group(p)

    def add(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._procs.add(proc)
            late = self.cancelled
        if late:  # the stop came between the start and now
            kill_group(proc)

    def drop(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._procs.discard(proc)

    def running(self) -> int:
        with self._lock:
            return len(self._procs)


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except OSError:
            pass


def run_command(command: str | list[str], cwd: Path, timeout: float, canceller: Canceller | None = None,
                env: dict[str, str] | None = None, shell: bool = False) -> tuple[int, str]:
    """(exit code, the tail of the output). Raises `subprocess.TimeoutExpired` (the group is killed) or `OSError`.
    The environment is mifal's without its process markers, plus `env`."""
    # #1472: inside the repo's wall when there is one (HubLoopEnv enters it). `shell=True` is `/bin/sh -c`, so it can be wrapped
    argv = ["/bin/sh", "-c", command] if shell and isinstance(command, str) else [command] if isinstance(command, str) else list(command)
    proc = subprocess.Popen(wall.wrapped(argv), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", start_new_session=True, env=child_environ(env), stdin=subprocess.DEVNULL)
    if canceller is not None:
        canceller.add(proc)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except BaseException as exc:
        kill_group(proc)
        try:
            proc.communicate(timeout=DRAIN_S)
        except subprocess.TimeoutExpired:
            _let_go(proc)
            log.warning("a child of %r still holds its output %gs after the group was killed: not waiting for it", command, DRAIN_S)
            if isinstance(exc, subprocess.TimeoutExpired):
                raise OutputHeld(command, timeout) from exc
        raise
    finally:
        if canceller is not None:
            canceller.drop(proc)
    return proc.returncode, out or ""


def _let_go(proc: subprocess.Popen) -> None:
    """Stop reading a program's output: close the pipe and reap the program (its group was killed)."""
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        pass


def tail(text: str, n: int = 5) -> str:
    return " | ".join(line.strip() for line in text.strip().splitlines()[-n:] if line.strip())
