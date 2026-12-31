"""Round 1 of #1578: the numbers of the experiment (scripts/wall_count_experiment.py) come back as the message of this test.

GitHub's log of a green job cannot be read from the checkout, but the message of a failing test reaches the Coder. So
**this test fails on purpose** until `docs/security.md` has the line `Measured on GitHub's runner` (round 2 copies the numbers there and
removes this test with the script). It is skipped everywhere but in the CI job `wall-linux`, which sets MIFAL_WALL_EXPERIMENT."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[2] / "docs" / "security.md"
MARKER = "Measured on GitHub's runner"


@pytest.mark.skipif(not os.environ.get("MIFAL_WALL_EXPERIMENT"), reason="only in the wall-linux job of CI")
def test_the_experiment_numbers_are_in_the_docs():
    result = json.loads(Path(os.environ["MIFAL_WALL_EXPERIMENT"]).read_text())
    if MARKER in DOCS.read_text():
        return
    message = "\n".join(result["lines"])
    pytest.fail(f"round 1 of #1578: copy these numbers into docs/security.md (\"{MARKER}\"), not an estimate:\n{message[:1000]}", pytrace=False)
