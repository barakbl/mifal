#!/usr/bin/env python3
"""Merge the JUnit files of the CI shards into one report: `merge_junit.py OUT.xml SHARD.xml...`.

Every `<testsuite>` goes under one `<testsuites>` root and every `<testcase>` is kept, including the repeated cases of
a retried test, so mifal's flake detection (`runtime/junit.py`) still sees a failed-then-passed test.

A rerun of the failed jobs uploads `server-junit-shard-N-a<attempt>` again, so a shard can have several reports (one per
attempt). The newest one is kept whole; of each older one only the failed or errored cases are kept. The failure of
attempt 1 stays in the merged report (a test that failed, then passed on the rerun, reads as flaky) and the tests that
only passed twice are not counted twice.

A case that was skipped is dropped when another report has the same test run (a test the shards skip for want of Docker
and the `lab-box` job runs): else the pair would read as a retry. A test skipped everywhere keeps its one skipped case.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

_ATTEMPT = re.compile(r"^(?P<shard>.*?)-a(?P<attempt>\d+)$")


def _shard_attempt(path: str) -> tuple[str, int]:
    """`shards/server-junit-shard-4-a2/junit.xml` -> ("shards/server-junit-shard-4", 2); no attempt suffix -> (path, 1)."""
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    m = _ATTEMPT.match(folder)
    return (m["shard"], int(m["attempt"])) if m else (path, 1)


def _failures_only(suite: ET.Element) -> ET.Element:
    kept = ET.Element(suite.tag, suite.attrib)
    kept.extend(c for c in suite.iter("testcase") if c.find("failure") is not None or c.find("error") is not None)
    return kept


def _drop_skipped_twins(root: ET.Element) -> None:
    """Drop a skipped case when another report ran the same test (a test the shards skip and a job runs, like the Docker tests)."""
    ran = {(c.get("classname"), c.get("name")) for c in root.iter("testcase") if c.find("skipped") is None}
    for parent in root.iter():
        for case in [c for c in parent if c.tag == "testcase"]:
            if case.find("skipped") is not None and (case.get("classname"), case.get("name")) in ran:
                parent.remove(case)


def merge(paths: list[str]) -> ET.ElementTree:
    newest: dict[str, int] = {}
    for path in paths:
        shard, attempt = _shard_attempt(path)
        newest[shard] = max(newest.get(shard, 0), attempt)
    root = ET.Element("testsuites")
    for path in paths:
        shard, attempt = _shard_attempt(path)
        parsed = ET.parse(path).getroot()
        suites = [parsed] if parsed.tag == "testsuite" else list(parsed.iter("testsuite"))
        root.extend(suites if attempt == newest[shard] else [_failures_only(s) for s in suites])
    _drop_skipped_twins(root)
    return ET.ElementTree(root)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: merge_junit.py OUT.xml SHARD.xml...", file=sys.stderr)
        return 2
    merge(argv[1:]).write(argv[0], encoding="utf-8", xml_declaration=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
