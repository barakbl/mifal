#!/usr/bin/env python3
"""The PR comment of the phone audit job: new failures as `page | size | theme | rule`, and the artifact link.

usage: phone_audit_comment.py <report.json> <artifact-url> [<head-sha>]. Prints nothing when the report is missing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

MAX_LINES = 40
# One comment per PR: the CI step finds it by this marker and edits it on each push.
MARKER = "<!-- mifal:phone-audit -->"


def _clean(text: object) -> str:
    return str(text).replace("`", "'").replace("\n", " ")


def comment(report: dict, url: str, sha: str = "") -> str:
    judged = report.get("judged") or {}
    failures = judged.get("failures", [])
    stale = judged.get("stale", [])
    head = f"{MARKER}\n### Phone audit\n\n" + (f"Head `{sha[:7]}`\n\n" if sha else "")
    if not failures and not stale:
        return head + f"Every page passes at 360, 390 and 768 px in light and dark. [Contact sheet (artifact `phone-audit`)]({url})\n"
    lines = [f"- `{_clean(f)}`" for f in failures[:MAX_LINES]]
    if len(failures) > MAX_LINES:
        lines.append(f"- … and {len(failures) - MAX_LINES} more (see report.json)")
    lines += [f"- stale: {_clean(s)}" for s in stale[:MAX_LINES]]
    return head + f"**{len(failures)}** new failure(s), {len(stale)} stale known entr(ies) (`page | size | theme | rule`):\n\n" + "\n".join(lines) + \
        f"\n\n[Contact sheet and screenshots (artifact `phone-audit`)]({url})\n"


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[1])
    if not path.is_file():
        return 0
    print(comment(json.loads(path.read_text(encoding="utf-8")), argv[2], argv[3] if len(argv) > 3 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
