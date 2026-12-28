"""Commands the safety net runs (reach, mutants, programs) in a process group of their own, so a stop of mifal or a
timeout ends the whole group (node, browsers, servers) and not only the child."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from pathlib import Path

from .runtime.childenv import child_environ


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
    proc = subprocess.Popen(command, shell=shell, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", start_new_session=True, env=child_environ(env), stdin=subprocess.DEVNULL)
    if canceller is not None:
        canceller.add(proc)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except BaseException:
        kill_group(proc)
        proc.communicate()
        raise
    finally:
        if canceller is not None:
            canceller.drop(proc)
    return proc.returncode, out or ""


def tail(text: str, n: int = 5) -> str:
    return " | ".join(line.strip() for line in text.strip().splitlines()[-n:] if line.strip())
