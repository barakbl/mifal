#!/usr/bin/env python3
"""Merge the JUnit files of the CI shards into one report: `merge_junit.py OUT.xml SHARD.xml...`.

Every `<testsuite>` goes under one `<testsuites>` root and every `<testcase>` is kept, including the repeated cases of
a retried test, so mifal's flake detection (`runtime/junit.py`) still sees a failed-then-passed test.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET


def merge(paths: list[str]) -> ET.ElementTree:
    root = ET.Element("testsuites")
    for path in paths:
        parsed = ET.parse(path).getroot()
        suites = [parsed] if parsed.tag == "testsuite" else list(parsed.iter("testsuite"))
        root.extend(suites)
    return ET.ElementTree(root)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: merge_junit.py OUT.xml SHARD.xml...", file=sys.stderr)
        return 2
    merge(argv[1:]).write(argv[0], encoding="utf-8", xml_declaration=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
