#!/usr/bin/env python3
"""Replay dropped learnings through the evidence gate on copies and say how many now pass (issue #722).

    cd server && uv run python ../scripts/replay_learning_gate.py [spec.json]

The spec (default `server/tests/fixtures/dropped_learnings.json`) holds a small world and the evidence of each dropped
learning (see `mifal.runtime.learning_replay`). Nothing real is read or written: the world is built in a temp dir.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from mifal.runtime import learning_replay

DEFAULT = Path(__file__).resolve().parent.parent / "server" / "tests" / "fixtures" / "dropped_learnings.json"


def main(argv: list[str]) -> int:
    spec = json.loads(Path(argv[1] if len(argv) > 1 else DEFAULT).read_text())
    with tempfile.TemporaryDirectory() as tmp:
        print(learning_replay.summary(learning_replay.replay(spec, Path(tmp))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
