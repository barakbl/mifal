#!/usr/bin/env python3
"""Keep ONE GitHub issue about the night's phone audit (.github/workflows/ci.yml, job `phone-audit-night-issue`, docs/ci.md).

The nightly CI run audits every page. It reads the merged report of the `phone-audit` job and the job's result:

- red:    a failure, a stale known entry, a failed rules test, a part that left no report, or a job that did not succeed;
- green:  the job succeeded and the report has nothing in it.

Then it acts on the issue found by the marker `<!-- phone-audit-night -->` among the open issues of `github-actions[bot]`:

- red, no issue yet: open it, with the failing pages and the link to the run;
- red, issue open: replace its body; comment only when the list of failing pages changed;
- green: comment with the run link and close the issue; no issue: do nothing.

It never pauses merging: mifal ignores the checks of a `schedule` run (docs/merge-stage.md, "Red main").
Standard library only. `--dry-run` prints what it would write and writes nothing. Exit 0 = done, 1 = a GitHub call failed, 2 = bad arguments."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_night import BOT, DryRun, GitHub, GitHubError, Issues, clean  # noqa: E402

MARKER = "<!-- phone-audit-night -->"
TITLE = "Phone audit failed last night"
PAGES_RE = re.compile(r"<!-- phone-audit-night:pages (.*?) -->")
BODY_LIMIT = 65536
MAX_PAGES = 60


def entries(report: dict[str, Any] | None) -> list[str]:
    """Every line that makes the audit red, as `page | size | theme | rule: detail` (or a note about a part)."""
    if report is None:
        return ["no report: the audit did not finish"]
    judged = report.get("judged") or {}
    out = [str(f) for f in judged.get("failures", [])]
    out += [f"stale | {s}" for s in judged.get("stale", [])]
    out += [f"rules test | {t}" for t in report.get("ruleFailures", [])]
    out += [f"missing | {m}: no report" for m in report.get("missing", [])]
    return out


def by_page(lines: list[str]) -> dict[str, list[str]]:
    pages: dict[str, list[str]] = {}
    for line in lines:
        pages.setdefault(line.split(" | ", 1)[0].strip() or "?", []).append(line)
    return pages


def read_report(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def render(pages: dict[str, list[str]], run_url: str, result: str) -> str:
    rows = [f"- `{p}`: {len(v)} problem(s), e.g. `{clean(v[0], 160)}`" for p, v in sorted(pages.items())[:MAX_PAGES]]
    if len(pages) > MAX_PAGES:
        rows.append(f"- … and {len(pages) - MAX_PAGES} more pages")
    if not pages:
        rows = [f"- the job ended `{result}` and left no list of failing pages"]
    body = (
        f"{MARKER}\n<!-- phone-audit-night:pages {json.dumps(sorted(pages))} -->\n"
        f"The nightly phone audit of every page failed ([run]({run_url})).\n\n" + "\n".join(rows) +
        "\n\nThe full list is in the `phone-audit-report` artifact of the run. This issue does not pause merging; "
        "it closes itself on the next green night.\n"
    )
    return body[:BODY_LIMIT]


def pages_in(body: str) -> list[str]:
    m = PAGES_RE.search(body or "")
    try:
        found = json.loads(m.group(1)) if m else []
    except ValueError:
        return []
    return [p for p in found if isinstance(p, str)]


def change_comment(old: list[str], new: list[str], run_url: str) -> str | None:
    added, fixed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    if not added and not fixed:
        return None
    parts = []
    if added:
        parts.append("Newly failing: " + ", ".join(f"`{p}`" for p in added))
    if fixed:
        parts.append("Fixed: " + ", ".join(f"`{p}`" for p in fixed))
    return f"[Another red night]({run_url}). " + ". ".join(parts) + "."


def ours(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mine = [i for i in issues if "pull_request" not in i and MARKER in (i.get("body") or "") and (i.get("user") or {}).get("login") == BOT]
    return sorted(mine, key=lambda i: i["number"])


def act(lines: list[str], result: str, gh: Issues, run_url: str) -> str:
    found = ours(gh.open_issues())
    if result == "success" and not lines:
        for issue in found:
            gh.comment(issue["number"], f"[A green night]({run_url}): every page passes. Closing.")
            gh.close(issue["number"])
        return f"green: closed {len(found)} issue(s)" if found else "green: nothing to do"
    pages = by_page(lines)
    body = render(pages, run_url, result)
    if not found:
        return f"red: opened #{gh.create(TITLE, body)}"
    issue = found[0]
    before = pages_in(issue.get("body") or "")  # read before the update replaces the body
    gh.update(issue["number"], body)
    said = "updated"
    note = change_comment(before, sorted(pages), run_url)
    if note:
        gh.comment(issue["number"], note)
        said += " and commented"
    return f"red: {said} #{issue['number']}"


def main(argv: list[str] | None = None, gh: Issues | None = None) -> int:
    ap = argparse.ArgumentParser(description="Open, update or close the issue about the night's phone audit.")
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--run-url", required=True, help="the link to this workflow run")
    ap.add_argument("--report", required=True, type=Path, help="the merged report.json of the phone-audit job")
    ap.add_argument("--result", required=True, help="the result of the phone-audit job (success, failure, cancelled, skipped)")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written; write nothing")
    args = ap.parse_args(argv)
    if args.result == "skipped":
        print("skipped: the audit did not run, nothing to judge")
        return 0
    lines = entries(read_report(args.report))
    client: Issues = gh or GitHub(args.repo)
    if args.dry_run:
        client = DryRun(client)
    try:
        print(act(lines, args.result, client, args.run_url))
    except GitHubError as exc:
        print(f"error: {exc}\nnext: re-run the job, or check that the token may write issues", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
