"""Helpers of the tests of the bring-your-own test (#1465): a plan body and an approved Trial made by the real writers."""

from __future__ import annotations

from typing import Any

from lab_helpers import REPO

from mifal import lab, lab_own
from mifal.config import Project

SCORE = 'cat "$OUT/stdout.txt"'


def own_body(
    a: str = "echo 1", b: str = "echo 2", score: str = SCORE, better: str = "higher", repeat: int | list[str] = 10, **kw: Any,
) -> dict[str, Any]:
    """A complete plan of a bring-your-own test; `kw` replaces top-level fields, `own` is merged into the own part."""
    own = {"cases": {"repeat": repeat} if isinstance(repeat, int) else repeat, "score": score, "unit": "points", "better": better, "time_limit_s": 30}
    own.update(kw.pop("own", {}))
    body: dict[str, Any] = {
        "mode": "trial", "step": "own", "question": "Does B score more than A?", "background": "Nothing known yet.", "h1": "B scores more",
        "h0": "Both score the same", "other_explanations": "none", "change": {"field": "own_command", "a": a, "b": b}, "own": own,
        "min_difference": 0.5, "looks": [10],
    }
    body.update(kw)
    return body


def draft(engine: Any, project: Project, **kw: Any) -> int:
    """A draft made by the real writer, with the commit pinned as the routes do."""
    return lab.create(engine, REPO, own_body(**kw), "owner", None, lab_own.commit_pin(project)).id  # type: ignore[return-value]


def approved(engine: Any, project: Project, **kw: Any) -> int:
    i = draft(engine, project, **kw)
    lab.submit(engine, REPO, i, "owner")
    lab.approve(engine, REPO, i, "owner")
    return i
