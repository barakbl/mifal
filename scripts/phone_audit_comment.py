#!/usr/bin/env python3
"""The PR comment of the phone audit job: new failures as `page | size | theme | rule`, and the artifact link.

The audit runs in two engines (Chromium: 360, 390, 768 px; WebKit: the iPhone Duo sizes), each with its own report.

usage:
  phone_audit_comment.py <artifact-url> [<head-sha>] <engine>=<report.json> ...   print the one comment
  phone_audit_comment.py --check <engine>=<report.json> ...                       exit 1 when a report is missing or has failures

A missing report is said in the comment (the engine's run did not finish). Prints nothing when no report exists at all."""

from __future__ import annotations

import json
import sys
from pathlib import Path

MAX_LINES = 40
# One comment per PR: the CI step finds it by this marker and edits it on each push.
MARKER = "<!-- mifal:phone-audit -->"
SIZES_TEXT = {"chromium": "360, 390 and 768 px", "webkit": "the iPhone sizes (466, 951 and 669 px)"}


def _clean(text: object) -> str:
    return str(text).replace("`", "'").replace("\n", " ")


def comment(reports: dict[str, dict | None], url: str, sha: str = "") -> str:
    """`reports`: engine -> its report.json, or None when that engine left none."""
    head = f"{MARKER}\n### Phone audit\n\n" + (f"Head `{sha[:7]}`\n\n" if sha else "")
    failures: list[str] = []
    stale: list[str] = []
    missing = [e for e, r in reports.items() if r is None]
    for engine, report in reports.items():
        judged = (report or {}).get("judged") or {}
        failures += [f"{f} [{engine}]" for f in judged.get("failures", [])]
        stale += [f"{s} [{engine}]" for s in judged.get("stale", [])]
        failures += [f"rules test failed: {t} [{engine}]" for t in (report or {}).get("ruleFailures", [])]
    notes = "".join(f"**No report from {e}:** its run did not finish, see the job log.\n\n" for e in missing)
    ok_sizes = " and ".join(SIZES_TEXT.get(e, e) for e, r in reports.items() if r is not None)
    if not failures and not stale:
        body = f"Every page passes at {ok_sizes} in light and dark. " if ok_sizes else ""
        return head + notes + body + (f"[Contact sheets (artifacts `phone-audit-<engine>`)]({url})\n" if ok_sizes else "")
    lines = [f"- `{_clean(f)}`" for f in failures[:MAX_LINES]]
    if len(failures) > MAX_LINES:
        lines.append(f"- … and {len(failures) - MAX_LINES} more (see report.json)")
    lines += [f"- stale: {_clean(s)}" for s in stale[:MAX_LINES]]
    return head + notes + f"**{len(failures)}** new failure(s), {len(stale)} stale known entr(ies) (`page | size | theme | rule`):\n\n" + "\n".join(lines) + \
        f"\n\n[Contact sheets and screenshots (artifacts `phone-audit-<engine>`)]({url})\n"


def read(path: str) -> dict | None:
    p = Path(path)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


def check(reports: dict[str, dict | None]) -> list[str]:
    """What makes the `phone-audit` check red: a report that is missing, a new failure, a stale known entry."""
    out = [f"{e}: no report (the run did not finish)" for e, r in reports.items() if r is None]
    for e, r in reports.items():
        judged = (r or {}).get("judged") or {}
        out += [f"{e}: {f}" for f in judged.get("failures", [])]
        out += [f"{e}: stale {s}" for s in judged.get("stale", [])]
        out += [f"{e}: rules test failed: {t}" for t in (r or {}).get("ruleFailures", [])]
    return out


def _parse(pairs: list[str]) -> dict[str, dict | None]:
    out: dict[str, dict | None] = {}
    for pair in pairs:
        engine, _, path = pair.partition("=")
        out[engine] = read(path)
    return out


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args and args[0] == "--check":
        problems = check(_parse(args[1:]))
        for p in problems:
            print(p)
        return 1 if problems else 0
    pairs = [a for a in args if "=" in a and not a.startswith("http")]
    plain = [a for a in args if a not in pairs]
    if len(plain) < 1 or not pairs:
        print(__doc__, file=sys.stderr)
        return 2
    reports = _parse(pairs)
    if all(r is None for r in reports.values()):
        return 0
    print(comment(reports, plain[0], plain[1] if len(plain) > 1 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
