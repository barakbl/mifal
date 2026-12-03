#!/usr/bin/env python3
"""Build the test map from per-test coverage data (docs/ci.md, "Test map").

    test_map.py --data COVERAGE_FILE... --tests-dir server/tests --root-prefix server/ --commit SHA --out test-map.json
    test_map.py --compare A.json B.json     # exit 1 when the two maps differ (commit and time are ignored)

`pytest --cov --cov-context=test` records, per line, the tests whose setup, call or teardown ran it. Module code runs
once per process at import, before any test starts, so it has the empty context and counts for no test: a file that
tests only import is in no list. The map is `{"version": 1, "commit", "generated_at", "tests": {test file: [source
files]}}`, paths relative to the repo root (the form `git diff --name-only` prints).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SOURCE_DIR = "src/mifal/"  # relative to the server directory; only these files are mapped


def _coverage_data():
    try:
        from coverage import CoverageData
    except ImportError:
        sys.exit("test_map.py needs the `coverage` package (cd server && uv sync, or pip install coverage)")
    return CoverageData


def test_file_of(context: str) -> str | None:
    """`tests/test_a.py::TestK::t1|run` -> `tests/test_a.py`; the empty (import-time) context -> None."""
    if not context:
        return None
    return context.split("|", 1)[0].split("::", 1)[0] or None


def read_contexts(data_paths: list[str]) -> dict[str, dict[str, set[int]]]:
    """`{test file: {source file as recorded: {lines}}}`, import-time lines left out. The inputs are not modified."""
    CoverageData = _coverage_data()
    out: dict[str, dict[str, set[int]]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        merged = CoverageData(basename=str(Path(tmp) / ".coverage"))
        for p in data_paths:
            part = CoverageData(basename=p)
            part.read()
            merged.update(part)
        for src in merged.measured_files():
            for line, contexts in merged.contexts_by_lineno(src).items():
                for ctx in contexts:
                    tf = test_file_of(ctx)
                    if tf is not None:
                        out.setdefault(tf, {}).setdefault(src, set()).add(line)
    return out


def _source_path(recorded: str, root_prefix: str) -> str | None:
    """Repo-relative path of a measured file, or None when it is not under src/mifal."""
    p = recorded.replace("\\", "/")
    idx = p.find(SOURCE_DIR)
    if idx == -1 or (idx > 0 and p[idx - 1] != "/"):
        return None
    return f"{root_prefix}{p[idx:]}"


def build(data_paths: list[str], test_files: list[str], commit: str, root_prefix: str = "server/",
          now: datetime | None = None) -> dict:
    """The map. `test_files` are the paths relative to the server directory (`tests/test_x.py`)."""
    contexts = read_contexts(data_paths)
    tests: dict[str, list[str]] = {}
    for tf in sorted(set(test_files)):
        per_src: dict[str, list[int]] = {}
        for src, ls in contexts.get(tf, {}).items():
            path = _source_path(src, root_prefix)
            if path is not None:
                per_src[path] = sorted(ls)
        key = f"{root_prefix}{tf}"
        tests[key] = sorted(per_src)
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"version": 1, "commit": commit, "generated_at": stamp, "tests": tests}


def find_test_files(tests_dir: Path) -> list[str]:
    """`tests/test_x.py` for every `test_*.py` in the directory (named after the directory, as pytest's node ids are)."""
    return sorted(f"{tests_dir.name}/{p.name}" for p in tests_dir.glob("test_*.py"))


def same_map(a: dict, b: dict) -> list[str]:
    """What differs between two maps, commit and time ignored; empty when they are equal."""
    diffs: list[str] = []
    ta, tb = a.get("tests", {}), b.get("tests", {})
    for tf in sorted(set(ta) | set(tb)):
        if tf not in ta or tf not in tb:
            diffs.append(f"{tf}: only in {'second' if tf not in ta else 'first'}")
            continue
        va, vb = ta[tf], tb[tf]
        if va != vb:
            sa, sb = set(va), set(vb)
            diffs.append(f"{tf}: -{sorted(sa - sb)} +{sorted(sb - sa)}" if sa != sb else f"{tf}: lines differ")
    return diffs


def _dump(path: str, data: dict) -> None:
    Path(path).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", nargs="+", help="coverage data files (one per shard)")
    ap.add_argument("--tests-dir", default="server/tests")
    ap.add_argument("--root-prefix", default="server/", help="prefix that makes the recorded paths repo-relative")
    ap.add_argument("--commit", default="")
    ap.add_argument("--out", default="test-map.json")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"))
    args = ap.parse_args(argv)
    if args.compare:
        a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in args.compare)
        diffs = same_map(a, b)
        for d in diffs:
            print(d)
        print("maps are equal" if not diffs else f"{len(diffs)} test file(s) differ")
        return 1 if diffs else 0
    if not args.data:
        ap.error("--data is required")
    for p in args.data:
        if not Path(p).is_file():
            print(f"coverage data not found: {p}", file=sys.stderr)
            return 2
    files = find_test_files(Path(args.tests_dir))
    if not files:
        print(f"no test_*.py in {args.tests_dir}", file=sys.stderr)
        return 2
    tmap = build(args.data, files, args.commit, args.root_prefix)
    _dump(args.out, tmap)
    empty = sum(1 for v in tmap["tests"].values() if not v)
    print(f"{args.out}: {len(tmap['tests'])} test files ({empty} with no source line run)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
