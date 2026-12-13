"""Issue #722: the last 60 dropped learnings, replayed through the gate on copies (no real vault, no real worktree)."""

from __future__ import annotations

import json
from pathlib import Path

from mifal.runtime import learning_replay

FIXTURE = Path(__file__).parent / "fixtures" / "dropped_learnings.json"


def test_replaying_the_dropped_learnings_passes_the_moved_lines_and_variant_commands(tmp_path: Path) -> None:
    spec = json.loads(FIXTURE.read_text())
    results = learning_replay.replay(spec, tmp_path)
    assert len(results) == 60
    passed = [r for r in results if r.passed]
    assert len(passed) == 44  # 22 lines that moved + 22 commands behind cd / env / uv run / spacing
    assert all(r.title.startswith(("Moved line", "Command variant")) for r in passed)
    still: dict[str, int] = {}
    for r in results:
        for code in r.reasons:
            still[code] = still.get(code, 0) + 1
    assert still == {"file_missing": 5, "command_not_in_trace": 4, "id_unknown": 4, "no_support": 3}
    text = learning_replay.summary(results)
    assert text.startswith("44 of 60 dropped learnings now pass the gate") and "file_missing x5" in text


def test_the_replay_writes_nothing_outside_its_scratch_directory(tmp_path: Path) -> None:
    before = {p for p in FIXTURE.parent.iterdir()}
    learning_replay.replay(json.loads(FIXTURE.read_text()), tmp_path)
    assert {p for p in FIXTURE.parent.iterdir()} == before
