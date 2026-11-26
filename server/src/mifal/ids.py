"""Short, stable IDs for log lines, run events and trace entries (docs/logging.md "Entry IDs").

An ID is the first 12 hex chars of the sha256 of the entry's kind, place and content, so it is the same every time
it is computed and needs no stored state. A reference is `kind:id` with kind `log`, `ev` or `tr`.
"""

from __future__ import annotations

import hashlib
import re

KINDS = ("log", "ev", "tr")
ID_LEN = 12
ID_RE = re.compile(r"^[0-9a-f]{12}$")


def entry_id(kind: str, *parts: object) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown entry kind {kind!r}")
    h = hashlib.sha256("\x1f".join([kind, *(str(p) for p in parts)]).encode("utf-8", errors="replace"))
    return h.hexdigest()[:ID_LEN]


def make_ref(kind: str, id_: str) -> str:
    return f"{kind}:{id_}"


def parse_ref(ref: str) -> tuple[str, str]:
    """`kind:id` -> (kind, id). Raises ValueError when malformed."""
    kind, sep, id_ = ref.strip().partition(":")
    if not sep or kind not in KINDS or not ID_RE.match(id_):
        raise ValueError(f"bad entry reference {ref!r}: expected log:|ev:|tr: plus 12 hex characters")
    return kind, id_
