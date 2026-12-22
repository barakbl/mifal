"""Splitting the server tests into CI shards (`pytest --shard I/N`, docs/ci.md, "Balanced shards").

The slowest shard decides how long a pull request waits, so the files are dealt out by the time they take in CI
(`shard_times.json`, written by `scripts/shard_times.py`): the longest file first, each to the shard with the least so far.
Whole files stay together (module fixtures are not split). The split depends only on the checkout, so every shard and every
xdist worker computes the same one, and each file lands in exactly one shard whatever the times say."""

from __future__ import annotations

import functools
import json
import zlib
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TIMES = TESTS / "shard_times.json"
#: what shard 1 does besides its tests (the shard check, the quarantined and the perf tests), in seconds of test time
SHARD_1_EXTRA_S = 160.0


def parse_shard(value: str) -> tuple[int, int]:
    """`2/4` -> (2, 4). Raises ValueError unless 1 <= I <= N."""
    try:
        left, right = value.split("/")
        index, total = int(left), int(right)
    except ValueError:
        raise ValueError(f"--shard must look like I/N (for example 2/4), got {value!r}") from None
    if not 1 <= index <= total:
        raise ValueError(f"--shard I/N needs 1 <= I <= N, got {value!r}")
    return index, total


def deal(files: list[str], times: dict[str, float], total: int) -> dict[str, int]:
    """`{file: shard}`. A file without a time (a new one) counts as an average one."""
    known = [times[f] for f in files if f in times]
    average = sum(known) / len(known) if known else 1.0
    load = [0.0] * total
    if total > 1:
        load[0] = min(SHARD_1_EXTRA_S, sum(known) / total)
    out: dict[str, int] = {}
    for f in sorted(files, key=lambda f: (-times.get(f, average), f)):
        least = load.index(min(load))
        load[least] += times.get(f, average)
        out[f] = least + 1
    return out


@functools.cache
def _plan(total: int) -> dict[str, int]:
    files = [p.relative_to(TESTS.parent).as_posix() for p in TESTS.rglob("test_*.py")]
    return deal(files, json.loads(TIMES.read_text(encoding="utf-8")), total)


def shard_of(path: str, total: int) -> int:
    """The 1-based shard of a test file (the part of a node id before `::`). A file outside `tests/` goes by its name."""
    path = path.replace("\\", "/")
    return _plan(total).get(path) or zlib.crc32(path.encode()) % total + 1
