#!/usr/bin/env python3
"""Write `server/tests/shard_times.json`: the seconds each server test file takes in CI, for the balanced shards.

Give it the `server-junit` reports of a few green runs on main (the mean of the runs is written, so one slow runner does
not count). Stale numbers only unbalance the shards, they never drop a test (docs/ci.md, "Balanced shards"):

    for r in $(gh run list --workflow CI --branch main --event push --status success --limit 5 --json databaseId --jq '.[].databaseId'); do
      gh run download "$r" -n server-junit -D "/tmp/shard-times/$r"; done
    python3 scripts/shard_times.py /tmp/shard-times/*/junit.xml
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "server" / "tests" / "shard_times.json"


def file_of(classname: str) -> str | None:
    """`tests.test_x.TestY` -> `tests/test_x.py`; None for a case that names no test file."""
    parts = classname.split(".")
    for i, part in enumerate(parts):
        if part.startswith("test_"):
            return "/".join(parts[: i + 1]) + ".py"
    return None


def seconds_per_file(report: Path) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for case in ET.parse(report).getroot().iter("testcase"):
        if (path := file_of(case.get("classname") or "")) is not None:
            out[path] += float(case.get("time") or 0)
    return dict(out)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    runs = [seconds_per_file(Path(p)) for p in argv]
    files = sorted(set().union(*runs))
    known = {f: [r[f] for r in runs if f in r] for f in files if (OUT.parents[1] / f).is_file()}
    OUT.write_text(json.dumps({f: round(sum(v) / len(v), 1) for f, v in known.items()}, indent=0) + "\n", encoding="utf-8")
    print(f"{OUT.name}: {len(known)} files from {len(runs)} run(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
