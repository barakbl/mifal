"""Splitting the server tests into CI shards (`pytest --shard I/N`, docs/ci.md).

A test file belongs to the shard `crc32(path) % N + 1`. Whole files stay together (module fixtures are not split), and
the hash is stable across processes (unlike `hash()`), so every xdist worker of a shard selects the same tests."""

from __future__ import annotations

import zlib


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


def shard_of(path: str, total: int) -> int:
    """The 1-based shard of a test file (the part of a node id before `::`)."""
    return zlib.crc32(path.replace("\\", "/").encode()) % total + 1
