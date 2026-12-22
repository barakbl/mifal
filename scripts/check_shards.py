#!/usr/bin/env python3
"""CI step: every server test runs in exactly one shard.

Collects the tests of each shard (`pytest --collect-only --shard I/N`) and of the whole suite, and fails when two shards
share a test or when the shards together differ from the full collection. Nothing is executed. Run from `server/`:

    python ../scripts/check_shards.py 6 [-m "not quarantine and not perf"]
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor


def collect(extra: list[str]) -> list[str]:
    proc = subprocess.run(["uv", "run", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *extra],
                          capture_output=True, text=True)
    if proc.returncode not in (0, 5):  # 5 = nothing collected
        sys.stderr.write(proc.stdout + proc.stderr)
        raise SystemExit(f"pytest --collect-only failed ({proc.returncode})")
    return [line for line in proc.stdout.splitlines() if "::" in line and not line.startswith(" ")]


def main(argv: list[str]) -> int:
    total = int(argv[0])
    extra = argv[1:]
    with ThreadPoolExecutor(4) as pool:  # independent processes, on a runner with 4 CPUs
        full, *shards = pool.map(collect, [extra, *([*extra, "--shard", f"{i}/{total}"] for i in range(1, total + 1))])
    seen: dict[str, int] = {}
    problems: list[str] = []
    for i, ids in enumerate(shards, start=1):
        print(f"shard {i}/{total}: {len(ids)} tests")
        for t in ids:
            if t in seen:
                problems.append(f"in shard {seen[t]} and {i}: {t}")
            seen[t] = i
    missing = sorted(set(full) - set(seen))
    extra_ids = sorted(set(seen) - set(full))
    problems += [f"in no shard: {t}" for t in missing] + [f"not in the full collection: {t}" for t in extra_ids]
    print(f"full collection: {len(full)} tests, shards together: {len(seen)}")
    if problems:
        print("\n".join(problems[:50]))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
