"""Every run event type the code writes is one `RunEvent` accepts.

`RunEvent.type` is a closed Literal: writing a type it does not list raises a ValidationError inside the step,
and the run fails. That happened with "warning" (#454: "PR #463 was replaced by run 4" crashed the GitHub CI step).
"""

from __future__ import annotations

import logging
import re
import typing
from pathlib import Path

from mifal.config import load_project
from mifal.runtime import runindex
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import RunEvent

SRC = Path(runindex.__file__).resolve().parents[1]

# self._event("x", ...), ex._event("x", ...), stack's self._event(rec, "x", ...), env.emit("x", ...),
# append_event(paths, ticket, seq, "x", ...), label_requests' type="x"
_CALLS = [
    (None, re.compile(r'(?<![A-Za-z0-9])_event\(\s*(?:[A-Za-z_][\w.]*,\s*)?"([a-z_.]+)"')),
    (None, re.compile(r'\benv\.emit\(\s*"([a-z_.]+)"')),
    (None, re.compile(r'\bappend_event\(\s*[^,()]+,\s*[^,()]+,\s*[^,()]+,\s*"([a-z_.]+)"')),
    ("runtime/label_requests.py", re.compile(r'\btype="([a-z_.]+)"')),  # its _event(number, message, type=...)
]


def _allowed() -> set[str]:
    return set(typing.get_args(RunEvent.model_fields["type"].annotation))


def _written() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for only, pattern in _CALLS:
            if only is not None and path.relative_to(SRC).as_posix() != only:
                continue
            for m in pattern.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                found.setdefault(m.group(1), []).append(f"{path.relative_to(SRC)}:{line}")
    return found


def test_the_scan_finds_the_usual_types():
    written = _written()
    for t in ("info", "error", "warning", "run.finished", "label.reverted"):
        assert t in written, t


def test_every_written_event_type_is_allowed():
    allowed = _allowed()
    unknown = {t: where for t, where in _written().items() if t not in allowed}
    assert not unknown, f"event types RunEvent does not accept: {unknown}"


def test_a_warning_event_is_written_and_logged_as_a_warning(tmp_path, caplog):
    root = tmp_path / "proj"
    (root / ".mifal").mkdir(parents=True)
    (root / ".mifal" / "config.yaml").write_text("name: demo\n")
    paths = RuntimePaths(load_project(root))
    caplog.set_level(logging.INFO, logger="mifal.run")
    runindex.append_event(paths, "7", 1, "warning", "PR #9 was replaced by run 1", pr=9)

    lines = paths.events("7", 1).read_text(encoding="utf-8").splitlines()
    ev = RunEvent.model_validate_json(lines[-1])
    assert (ev.type, ev.data) == ("warning", {"pr": 9})
    assert [r.levelno for r in caplog.records if "replaced" in r.getMessage()] == [logging.WARNING]
