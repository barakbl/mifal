"""A watchdog for the server's event loop (#1118).

A heartbeat task on the loop records a beat every `beat_s`. A small thread (`mifal-loop-watchdog`) looks at the last
beat: when none came for `stall_s` or more, the loop is blocked (sync work in an `async def` path), and the thread
logs one WARNING with how long it has been blocked, the loop thread's stack and the stacks of the other threads running
Python (a worker holding the GIL blocks the loop too; #1125). It logs again only after the loop has
recovered. `max_lag_ms` is the worst lag of the last `window_s` seconds (`GET /api/health`, `loop_lag_max_ms`).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from types import FrameType

from mifal.thread_frames import other_threads

log = logging.getLogger("mifal.loop_watchdog")

BEAT_S = 0.5
STALL_S = 1.0
WINDOW_S = 300.0
CHECK_S = 0.25
THREAD_NAME = "mifal-loop-watchdog"
MAX_THREADS = 20
MAX_FRAMES = 15
# (path suffix of the file, function) of an innermost frame that is a known wait
WAIT_FRAMES = (
    ("threading.py", "wait"),
    ("queue.py", "get"),
    ("selectors.py", "select"),
    ("concurrent/futures/thread.py", "_worker"),
)


def _is_waiting(frame: FrameType) -> bool:
    path = frame.f_code.co_filename.replace("\\", "/")
    return any(path.endswith("/" + f) and frame.f_code.co_name == fn for f, fn in WAIT_FRAMES)


class LoopWatchdog:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        loop_thread_id: int | None = None,
        stall_s: float = STALL_S,
        beat_s: float = BEAT_S,
        window_s: float = WINDOW_S,
    ) -> None:
        self._clock = clock
        self.loop_thread_id = loop_thread_id
        self.stall_s = stall_s
        self.beat_s = beat_s
        self.window_s = window_s
        self._lock = threading.Lock()
        self._last_beat = clock()
        self._reported = False
        self._lags: deque[tuple[float, float]] = deque()  # (when, lag in seconds)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._task: asyncio.Task[None] | None = None

    def beat(self) -> None:
        """Called on the loop: it is alive. A lag that ended counts in `max_lag_ms`."""
        now = self._clock()
        with self._lock:
            lag = now - self._last_beat
            if lag >= self.stall_s:
                self._record(now, lag)
            self._last_beat = now
            self._reported = False

    def _record(self, now: float, lag: float) -> None:
        self._lags.append((now, lag))
        while self._lags and now - self._lags[0][0] > self.window_s:
            self._lags.popleft()

    def check(self) -> bool:
        """Called from the watchdog thread (or a test): log one WARNING per stall. True when it logged."""
        now = self._clock()
        with self._lock:
            lag = now - self._last_beat
            if lag < self.stall_s:
                return False
            self._record(now, lag)
            if self._reported:
                return False
            self._reported = True
        log.warning("the event loop is blocked for %d ms so far; its stack:\n%s", int(lag * 1000), self._stack())
        return True

    def _stack(self) -> str:
        frames = other_threads()
        frame = frames.get(self.loop_thread_id) if self.loop_thread_id is not None else None
        if frame is None:
            text = "(the loop thread's stack is not available)"
        else:
            text = "".join(traceback.format_stack(frame)).rstrip()
        try:
            others = self._other_threads(frames)
        except Exception:
            log.exception("the loop watchdog could not read the other threads")
            return text
        return f"{text}\n\n{others}" if others else text

    def _other_threads(self, frames: dict[int, FrameType]) -> str:
        """The stacks of the other threads running Python: they may hold the GIL the loop waits for."""
        names = {t.ident: t.name for t in threading.enumerate()}
        skip = {self.loop_thread_id, threading.get_ident()}
        running: list[tuple[str, int, FrameType]] = []
        waiting = 0
        for ident, frame in frames.items():
            if ident in skip:
                continue
            if _is_waiting(frame):
                waiting += 1
            else:
                running.append((names.get(ident, "?"), ident, frame))
        running.sort(key=lambda item: (item[0], item[1]))
        parts = []
        for name, ident, frame in running[:MAX_THREADS]:
            stack = "".join(traceback.format_stack(frame, limit=MAX_FRAMES)).rstrip()
            parts.append(f"Thread {name} (id {ident}):\n{stack}")
        over = len(running) - MAX_THREADS
        if over > 0:
            parts.append(f"... and {over} more threads running Python not shown")
        if waiting:
            parts.append(f"{waiting} threads waiting (not running Python) left out")
        return "\n\n".join(parts)

    def max_lag_ms(self) -> float:
        """The worst lag of the last `window_s` seconds, including a stall still going on."""
        now = self._clock()
        with self._lock:
            worst = max((lag for when, lag in self._lags if now - when <= self.window_s), default=0.0)
            worst = max(worst, now - self._last_beat if now - self._last_beat >= self.stall_s else 0.0)
        return round(worst * 1000, 1)

    async def heartbeat(self) -> None:
        while True:
            self.beat()
            await asyncio.sleep(self.beat_s)

    def start(self) -> None:
        """Start the heartbeat task on the running loop and the watchdog thread."""
        self.loop_thread_id = threading.get_ident()
        self._stop.clear()
        self.beat()
        self._task = asyncio.get_running_loop().create_task(self.heartbeat(), name="mifal-loop-heartbeat")
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(CHECK_S):
            try:
                self.check()
            except Exception:
                log.exception("the loop watchdog failed")

    async def stop(self) -> None:
        self._stop.set()
        task, thread = self._task, self._thread
        self._task = self._thread = None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if thread is not None:
            await asyncio.to_thread(thread.join)
