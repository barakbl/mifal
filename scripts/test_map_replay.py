#!/usr/bin/env python3
"""Replay merged PRs against the test map: what share of the server tests the map would select for each PR's changed
files, next to what the import selection (`runtime/targeted_tests.py`) picks. Prints a Markdown table.

    test_map_replay.py --map test-map.json --prs prs.json [--junit junit.xml] [--limit 40]

`prs.json` is `[{"number", "title"?, "files": [{"path"} | "path", ...]}]`, newest first (docs/ci.md gives the command
that writes it). Test time per file comes from the JUnit report (the `server-junit` artifact, or a local run's); without
it, or for a test file the report lacks, every test file weighs the same and the output says so. Provisional rules, #255
decides the real ones: a changed test file selects itself; a changed conftest or test helper, or a `server/src/mifal`
file the map has never seen (a new file), selects every test; a file outside `server/` selects nothing. The import
selection runs against the current checkout, an approximation of each PR's tree.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPERS = {"conftest.py", "api_helpers.py", "engine_stubs.py", "runner_helpers.py", "cli_helpers.py",
           "repo_template.py", "shard.py"}
TESTS = "server/tests/"
SRC = "server/src/mifal/"


def test_times(junit_path: str) -> dict[str, float]:
    """Seconds per test file (`server/tests/test_x.py`) from a JUnit report; every attempt of a retried test counts."""
    out: dict[str, float] = {}
    for case in ET.parse(junit_path).getroot().iter("testcase"):
        parts = [p for p in (case.get("classname") or "").split(".") if p]
        idx = next((i for i, p in enumerate(parts) if p[:1].isupper()), len(parts))
        path = case.get("file") or ("/".join(parts[:idx]) + ".py")
        if path == ".py":
            continue
        key = path if path.startswith("server/") else f"server/{path}"
        out[key] = out.get(key, 0.0) + float(case.get("time") or 0)
    return out


def select_by_map(tmap: dict[str, list[str]], changed: list[str], all_tests: set[str]) -> set[str]:
    known = {s for v in tmap.values() for s in v}
    selected: set[str] = set()
    for f in changed:
        if f.startswith(TESTS):
            name = f.rsplit("/", 1)[-1]
            if name in HELPERS:
                return set(all_tests)
            if f in all_tests:
                selected.add(f)
        elif f.startswith(SRC) and f.endswith(".py"):
            if f not in known:
                return set(all_tests)  # a new (or never-run) source file: the map cannot say
            selected.update(t for t, srcs in tmap.items() if f in srcs)
    return selected & all_tests


def select_by_imports(changed: list[str]) -> set[str]:
    sys.path.insert(0, str(ROOT / "server" / "src"))
    from mifal.runtime.targeted_tests import select_tests

    return {t for t in select_tests(ROOT, changed) if t.startswith(TESTS)}


def share(selected: set[str], times: dict[str, float], all_tests: set[str]) -> tuple[float, float]:
    total = sum(times.get(t, 0.0) for t in all_tests) or 1.0
    return 100 * len(selected) / max(len(all_tests), 1), 100 * sum(times.get(t, 0.0) for t in selected) / total


def replay(prs: list[dict], tmap: dict, times: dict[str, float], imports=select_by_imports) -> list[dict]:
    all_tests = set(tmap["tests"])
    if not all(t in times for t in all_tests):
        times = {t: 1.0 for t in all_tests}  # no usable time for some file: every file weighs the same
    rows = []
    for pr in prs:
        changed = sorted(f["path"] if isinstance(f, dict) else f for f in pr.get("files", []))
        row = {"pr": pr["number"], "files": len(changed),
               "map": share(select_by_map(tmap["tests"], changed, all_tests), times, all_tests),
               "imports": share(imports(changed) & all_tests, times, all_tests)}
        rows.append(row)
    return rows


def render(rows: list[dict]) -> str:
    cols = [("map", "map"), ("imports", "import")]
    head = "| PR | changed files | " + " | ".join(f"{n} % files | {n} % time" for _, n in cols) + " |"
    lines = [head, "|" + "---|" * (2 + 2 * len(cols))]
    for r in rows:
        cells = " | ".join(f"{r[k][0]:.0f} | {r[k][1]:.0f}" for k, _ in cols)
        lines.append(f"| #{r['pr']} | {r['files']} | {cells} |")
    med = " | ".join(f"**{statistics.median(r[k][0] for r in rows):.0f}** | "
                     f"**{statistics.median(r[k][1] for r in rows):.0f}**" for k, _ in cols)
    lines.append(f"| **median** | | {med} |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", required=True)
    ap.add_argument("--prs", required=True, help="a JSON file of merged PRs, newest first")
    ap.add_argument("--junit", help="a JUnit report, for the time per test file")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args(argv)
    tmap = json.loads(Path(args.map).read_text(encoding="utf-8"))
    prs = json.loads(Path(args.prs).read_text(encoding="utf-8"))
    times = test_times(args.junit) if args.junit else {}
    rows = replay(prs[: args.limit], tmap, times)
    if not rows:
        print("no PRs to replay", file=sys.stderr)
        return 1
    weighed = all(t in times for t in tmap["tests"])
    print(f"Replay of {len(rows)} merged PRs on the map of commit {tmap.get('commit', '?')[:10]} "
          f"({len(tmap['tests'])} test files).")
    if not weighed:
        print("No usable JUnit time for every test file: the '% time' columns count each test file the same.")
    print("A changed test helper, or a source file the map has never seen, selects every test, so those rows read 100%.")
    print()
    print(render(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
