"""A tiny JSONPath subset: `$.a.b[0].c`, `a.b`, `a[1]`, `$.a[*]` is not supported."""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"\.?([A-Za-z0-9_\-]+)|\[(\d+)\]|\[\"([^\"]*)\"\]|\['([^']*)'\]")
MISSING = object()


def lookup(data: Any, path: str) -> Any:
    p = path.strip()
    if p.startswith("$"):
        p = p[1:]
    pos = 0
    cur = data
    while pos < len(p):
        m = _TOKEN.match(p, pos)
        if not m:
            raise ValueError(f"unsupported JSONPath {path!r}")
        pos = m.end()
        key, idx, dq, sq = m.groups()
        if idx is not None:
            if not isinstance(cur, list) or int(idx) >= len(cur):
                return MISSING
            cur = cur[int(idx)]
        else:
            name = key if key is not None else (dq if dq is not None else sq)
            if not isinstance(cur, dict) or name not in cur:
                return MISSING
            cur = cur[name]
    return cur
