"""Where a learning belongs when it is not a note (docs/brain.md, "Routing").

Some learnings have a better place than the brain, and the gate sends them there with a reason the digest shows:

| learning | goes |
|---|---|
| its claim is a duration ("takes about N s/min") | dropped, `duration`: it changes with the machine and the load |
| `flaky-test` naming a test the flaky registry knows | dropped, `flaky_registry`; its text is added to the registry row |
| `flaky-test` naming a test the registry does not know | stays a candidate, with the test id in its body |
| a lint or type error whose code the tool's output of this run already names | dropped, `tool_explains` |

Pure apart from the registry write of `flaky_registry` (`flaky.add_text`).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import flaky

log = logging.getLogger("mifal.learning_route")

#: the drop codes of this module and what the digest says for each (`learning_gate.REASONS` carries them)
REASONS = {
    "duration": "a duration changes with the machine and the load: mifal measures it, a note would go stale",
    "flaky_registry": "the flaky-test registry already knows this test: the text went to its row",
    "tool_explains": "the tool's own output names this error and its fix",
}

_DURATION_RE = re.compile(
    r"\btakes?\s+(?:about|around|roughly|approximately|~)?\s*~?\d+(?:[.,]\d+)?\s*(?:s|secs?|seconds?|min|mins|minutes?)\b",
    re.IGNORECASE,
)
_NODE_RE = re.compile(r"[\w./-]*test_\w+\.py::[\w:\[\]./-]+")
_NAME_RE = re.compile(r"\btest_\w{3,}")
_RUFF_RE = re.compile(r"\b[A-Z]{1,4}\d{3,4}\b")
_MYPY_RE = re.compile(r"\[([a-z]+(?:-[a-z]+)+)\]")  # `[attr-defined]`


@dataclass(frozen=True)
class Routed:
    """A learning that goes elsewhere: `reason` is a code of `REASONS`, `detail` what happened (for the log)."""

    reason: str
    detail: str = ""


def _text(lr: Any) -> str:
    return f"{lr.title}\n{lr.body_md}"


def is_duration(lr: Any) -> bool:
    """The claim of the learning is how long something takes."""
    return bool(_DURATION_RE.search(_text(lr)))


def test_ids(lr: Any) -> list[str]:
    """The test ids a learning names: pytest node ids first, then bare `test_*` names (a trailing `_`/`...` is a cut)."""
    text = _text(lr) + "\n" + "\n".join(lr.evidence)
    ids = [m.group(0).rstrip(".,;:)`'\"") for m in _NODE_RE.finditer(text)]
    ids += [m.group(0) for m in _NAME_RE.finditer(_NODE_RE.sub(" ", text)) if not m.group(0).endswith(".py")]
    return list(dict.fromkeys(ids))


def _matches(token: str, test_id: str) -> bool:
    """Does `token` (a node id, or a function name or its start) name this registry row?"""
    if "::" in token:
        return test_id == token or test_id.endswith("/" + token) or token.endswith(test_id)
    return any(part.startswith(token) for part in test_id.split("::")[1:])


def known_tests(lr: Any, engine: Any, now: datetime | None = None) -> list[str]:
    """The registry rows (active, seen in the last 7 days) that the learning names."""
    tokens = test_ids(lr)
    if not tokens or engine is None:
        return []
    rows = [r.test_id for r in flaky.list_all(engine) if any(_matches(t, r.test_id) for t in tokens)]
    return list(flaky.known_flaky(engine, rows, now))


def _flaky(lr: Any, engine: Any, now: datetime | None) -> Routed | None:
    if getattr(lr, "kind", "") != "flaky-test":
        return None
    known = known_tests(lr, engine, now)
    if not known:
        return None
    text = f"{lr.title}: {lr.body_md}"
    for tid in known:
        flaky.add_text(engine, tid, text)
    return Routed("flaky_registry", ", ".join(known))


def explained_by_tool(lr: Any, failure_text: str) -> str:
    """The lint or type code the learning is about and the run's failing output names; "" when there is none."""
    if not failure_text:
        return ""
    text = _text(lr) + "\n" + "\n".join(lr.evidence)
    for code in [*_RUFF_RE.findall(text), *(f"[{c}]" for c in _MYPY_RE.findall(text))]:
        if code in failure_text:
            return code
    return ""


def route(lr: Any, run: Any, engine: Any = None, now: datetime | None = None) -> Routed | None:
    """The place for a learning that does not belong in a note; None when it does."""
    if is_duration(lr):
        return Routed("duration")
    try:
        hit = _flaky(lr, engine, now)
    except Exception:  # noqa: BLE001 - a broken registry must not cost the run its digest: the learning stays
        log.exception("could not look up the flaky registry for %r", lr.title)
        hit = None
    if hit is not None:
        return hit
    code = explained_by_tool(lr, run.failure_text())
    return Routed("tool_explains", code) if code else None


def link_flaky(lr: Any) -> Any:
    """A `flaky-test` learning about a test the registry does not know stays a candidate, with the test id in its
    body so the person who reads it can find the test."""
    if getattr(lr, "kind", "") != "flaky-test":
        return lr
    ids = test_ids(lr)
    if not ids or ids[0] in lr.body_md:
        return lr
    line = f"Test: `{ids[0]}` (not in the flaky-test registry yet; see docs/flaky-tests.md)."
    return lr.model_copy(update={"body_md": f"{lr.body_md.rstrip()}\n\n{line}"})
