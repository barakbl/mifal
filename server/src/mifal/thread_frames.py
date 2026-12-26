"""Read the stacks of the other threads without pinning frames in memory."""

from __future__ import annotations

import sys
import threading
from types import FrameType


def other_threads() -> dict[int, FrameType]:
    """`sys._current_frames()` without the calling thread's own entry.

    The dict from `sys._current_frames()` holds the caller's own frame, and that frame holds the dict: a reference cycle that
    keeps the locals of every thread's frames (an open response, a socket) alive until the garbage collector runs.
    """
    frames = sys._current_frames()
    frames.pop(threading.get_ident(), None)
    return frames
