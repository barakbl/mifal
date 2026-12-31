"""Counting what the wall blocks (`on`) or would block (`report`) on macOS (#1472).

The profile of a step marks each report with the step's tag (`(with message "mifalwall-...")`). One `log stream` process
of this server reads the system's sandbox reports that carry a tag and appends one line per try to the step's
`blocked.log`: `<what>` in words. The wrapper script of the agent's shell reads the same file to tell the agent what was
blocked; the executor counts its lines at the end of the step. `report` and `on` write the same lines for the same
tries: both come from the one rule list of `wall.macos_profile`. Linux has no such log: it counts with its own launcher (`wall_count.py`, #1578) and needs no reader.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import threading
from pathlib import Path

from . import wall

log = logging.getLogger("mifal.wall.watch")

LOG = "/usr/bin/log"
READY_TIMEOUT_S = 10
THREAD_NAME = "mifal-wall-watch"
GRACE_S = 0.5  # the system's log reaches the watcher a moment after the program ran
_EVENT = re.compile(
    r"^(?:(?P<dup>\d+) duplicate reports? for )?Sandbox: (?P<proc>\S+?)\((?P<pid>\d+)\) (?P<verdict>allow|deny)(?:\(\d+\))? "
    r"(?P<op>\S+) (?P<target>.+)$"
)


def parse(message: str, ports: tuple[int, ...] = ()) -> tuple[str, str, int] | None:
    """(tag, what, tries) of one report of the kernel, or None when it is not a tagged report of ours. The kernel merges
    repeats into a line "N duplicate reports for ...": those are N more tries."""
    head, _, tag = message.partition("\n")
    tag = tag.strip()
    m = _EVENT.match(head.strip())
    if m is None or not tag.startswith(wall.TAG_PREFIX):
        return None
    tries = int(m["dup"]) if m["dup"] else 1
    return tag, wall.describe(m["op"], m["target"], ports), tries


class Watcher:
    """One `log stream` for every walled step of this server."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._steps: dict[str, tuple[Path, tuple[int, ...]]] = {}
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ensure(self) -> None:
        """Start the stream when it is not running and wait until it listens. Raises `OSError` when it cannot start."""
        if sys.platform != "darwin":
            return
        with self._lock:
            if self.running():
                return
            self._ready.clear()
            self._proc = subprocess.Popen(
                [LOG, "stream", "--style", "ndjson", "--predicate", f'sender == "Sandbox" AND eventMessage CONTAINS "{wall.TAG_PREFIX}"'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True, bufsize=1,
            )
            self._thread = threading.Thread(target=self._read, args=(self._proc,), name=THREAD_NAME, daemon=True)
            self._thread.start()
        if not self._ready.wait(READY_TIMEOUT_S):
            raise OSError("`log stream` did not start")

    def register(self, w: wall.Wall) -> None:
        with self._lock:
            self._steps[w.policy.tag] = (w.log_path, w.policy.ports)

    def unregister(self, w: wall.Wall) -> None:
        with self._lock:
            self._steps.pop(w.policy.tag, None)

    def stop(self) -> None:
        with self._lock:
            proc, thread = self._proc, self._thread
            self._proc = self._thread = None
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            if proc.stdout is not None:
                proc.stdout.close()
        if thread is not None:
            thread.join(timeout=5)

    def _read(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                if not line.startswith("{"):
                    self._ready.set()  # the stream's first line: it is attached
                    continue
                try:
                    message = json.loads(line).get("eventMessage", "")
                except ValueError:
                    continue
                self._record(message)
        except (OSError, ValueError):  # closed by `stop()`
            pass

    def _record(self, message: str) -> None:
        with self._lock:
            steps = dict(self._steps)
        for tag, (path, ports) in steps.items():
            if tag not in message:
                continue
            parsed = parse(message, ports)
            if parsed is None:
                continue
            _, what, tries = parsed
            try:
                with path.open("a") as f:
                    f.write((f"tried\t{what}\n") * tries)
            except OSError:
                log.warning("wall: could not write %s", path)


watcher = Watcher()
