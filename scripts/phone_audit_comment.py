#!/usr/bin/env python3
"""The PR comment of the phone audit job: new failures as `page | size | theme | rule`, and the artifact link.

The audit runs in two engines (Chromium: 360, 390, 768 px; WebKit: the iPhone Duo sizes), each with its own report. An
engine may run in parts (#1481: WebKit in 3): `webkit=a.json,b.json,c.json`. Each part is a report of its own, named
"webkit part 2" when it is missing, and all of them go into one comment.

usage:
  phone_audit_comment.py <artifact-url> [<head-sha>] <engine>=<report.json>[,<report.json>...] ...   print the one comment
  phone_audit_comment.py --check <engine>=<report.json>[,...] ...                  exit 1 when a report is missing or has failures
  phone_audit_comment.py --merge OUT.json <engine>=<report.json>[,...] ...         write the one merged report

A missing report is said in the comment (the run did not finish). Prints nothing when no report exists at all."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MAX_LINES = 40
# One comment per PR: the CI step finds it by this marker and edits it on each push.
MARKER = "<!-- mifal:phone-audit -->"
SIZES_TEXT = {"chromium": "360, 390 and 768 px", "webkit": "the iPhone sizes (466, 951 and 669 px)"}


def _engine(key: str) -> str:
    """`webkit part 2` -> `webkit`."""
    return key.split(" part ", 1)[0]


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
    ok_sizes = " and ".join(dict.fromkeys(SIZES_TEXT.get(_engine(e), _engine(e)) for e, r in reports.items() if r is not None))
    scope = os.environ.get("PHONE_AUDIT_SCOPE", "").strip()  # what the change asked to check (phone_audit_choice.py)
    checked = f"Checked: {_clean(scope)}\n\n" if scope else ""
    if not failures and not stale:
        which = "Every page passes" if not scope or scope.startswith("all pages") else "The checked pages pass"
        body = f"{which} at {ok_sizes} in light and dark. " if ok_sizes else ""
        return head + checked + notes + body + (f"[Contact sheets (artifacts `phone-audit-<engine>`)]({url})\n" if ok_sizes else "")
    lines = [f"- `{_clean(f)}`" for f in failures[:MAX_LINES]]
    if len(failures) > MAX_LINES:
        lines.append(f"- … and {len(failures) - MAX_LINES} more (see report.json)")
    lines += [f"- stale: {_clean(s)}" for s in stale[:MAX_LINES]]
    return head + checked + notes + f"**{len(failures)}** new failure(s), {len(stale)} stale known entr(ies) (`page | size | theme | rule`):\n\n" + "\n".join(lines) + \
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
    """`engine=path` -> {engine: report}; `engine=a,b,c` -> {"engine part 1": report, ...}: a missing part stays in the dict as None."""
    out: dict[str, dict | None] = {}
    for pair in pairs:
        engine, _, paths = pair.partition("=")
        parts = [p for p in paths.split(",") if p]
        if len(parts) <= 1:
            out[engine] = read(parts[0] if parts else "")
            continue
        for i, path in enumerate(parts, 1):
            out[f"{engine} part {i}"] = read(path)
    return out


def merge(reports: dict[str, dict | None]) -> dict:
    """One report from every part: the page results, the judgement, the rules-test failures and the parts that left none."""
    judged: dict[str, list] = {"failures": [], "known": [], "stale": []}
    merged: dict = {"parts": {k: r is not None for k, r in reports.items()}, "missing": [k for k, r in reports.items() if r is None],
                    "results": [], "ruleFailures": [], "judged": judged}
    for key, r in reports.items():
        if r is None:
            continue
        merged["results"] += r.get("results") or []
        merged["ruleFailures"] += r.get("ruleFailures") or []
        for k in judged:
            judged[k] += (r.get("judged") or {}).get(k, [])
    return merged


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args and args[0] == "--merge":
        if len(args) < 3:
            print(__doc__, file=sys.stderr)
            return 2
        out = Path(args[1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(merge(_parse(args[2:])), indent=1), encoding="utf-8")
        return 0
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
