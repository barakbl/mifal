"""Which pages the phone audit checks on GitHub (docs/ci.md, docs/phone-audit.md, #1508).

The `changes` job of `.github/workflows/ci.yml` runs this with the files of a pull request on stdin. It decides:

- `pages`: the audit runs for the pages the change touches (`phone_audit.touched_routes()`, the same rule as the review screenshots);
- `all`: a shared file, the audit itself, or any doubt: every page;
- `none`: only tests, API types or fixtures changed: no audit (the jobs are green, not missing).

A push to main audits nothing; the nightly run and a manual run audit every page."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .phone_audit import load_routes, touched_routes

ALL, PAGES, NONE = "all", "pages", "none"
SEED_FILE = "web/e2e/phone-seed.ts"
#: the audit itself: a change here is checked on every page
AUDIT_PREFIXES = ("web/e2e/phone", "server/src/mifal/layout_rules/", "server/src/mifal/phone_audit", "scripts/phone_audit", ".github/workflows/ci.yml")
TEST_PREFIXES = ("web/src/test/", "web/src/lib/api/types/")
IMPORT_RE = re.compile(r"""from\s+['"](\.\./src/[^'"]+)['"]""")


@dataclass
class Choice:
    mode: str  # "all" | "pages" | "none"
    routes: list[str] = field(default_factory=list)  # route patterns, only for "pages"
    summary: str = ""


def seed_imports(root: Path) -> set[str]:
    """The files under `web/src/` that the audit's seed imports (without extension), read from the seed itself."""
    try:
        text = (root / SEED_FILE).read_text(encoding="utf-8")
    except OSError:
        return set()
    return {"web/src/" + m.group(1)[len("../src/"):] for m in IMPORT_RE.finditer(text)}


def _is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return (
        bool(re.search(r"\.test\.tsx?$", name))
        or path.startswith(TEST_PREFIXES)
        or path == "web/src/lib/api/types.ts"
        or (path.startswith("web/e2e/") and name.endswith(".spec.ts"))
    )


def _is_fixture(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(re.match(r".*(fixtures|testUtils)[^/]*\.tsx?$", name, flags=re.I)) and path.startswith("web/")


def _stem(path: str) -> str:
    return re.sub(r"\.tsx?$", "", path)


def classify(path: str, imported: set[str]) -> str:
    """`all`, `ignored`, or `claim` (ask the route list) for one changed file."""
    if path.startswith(AUDIT_PREFIXES):
        return ALL
    if not path.startswith("web/") or path.endswith(".md") or _is_test(path):
        return "ignored"
    if _is_fixture(path) and _stem(path) not in imported and not any(i.startswith(_stem(path) + "/") for i in imported):
        return "ignored"
    return "claim"


def views(route: dict) -> int:
    return 1 + len(route.get("also") or [])


def _short(paths: list[str], n: int = 1) -> str:
    return ", ".join(paths[:n]) + (f" (+{len(paths) - n} more)" if len(paths) > n else "")


def choose(root: Path, event: str, paths: list[str]) -> Choice:
    if event == "push":
        return Choice(NONE, summary="no audit: push to main (the nightly run checks all pages)")
    if event == "schedule":
        return Choice(ALL, summary="all pages: nightly run")
    if event != "pull_request":
        return Choice(ALL, summary="all pages: manual run")
    imported = seed_imports(root)
    routes = load_routes(root)
    kinds = {p: classify(p, imported) for p in paths if p}
    forced = [p for p, k in kinds.items() if k == ALL]
    claimed = [p for p, k in kinds.items() if k == "claim"]
    unclaimed = [p for p in claimed if not touched_routes(routes, [p])]
    if forced or unclaimed or (claimed and not routes):
        why = forced + unclaimed or claimed
        return Choice(ALL, summary=f"all pages: {_short(why)} changed")
    if not claimed:
        return Choice(NONE, summary="no audit: only tests, types or fixtures changed")
    hit = touched_routes(routes, claimed)
    total = sum(views(r) for r in routes)
    return Choice(PAGES, [r["pattern"] for r in hit], f"{sum(views(r) for r in hit)} of {total} views: {', '.join(r['pattern'] for r in hit)}")


def outputs(choice: Choice) -> str:
    return (
        f"audit={choice.mode}\n"
        f"audit_routes={','.join(choice.routes) if choice.mode == PAGES else ''}\n"
        f"audit_summary={choice.summary.replace(chr(10), ' ')}\n"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Choose the pages of the phone audit; the changed files come on stdin.")
    ap.add_argument("--event", required=True, help="the GitHub event: pull_request, push, schedule, workflow_dispatch")
    ap.add_argument("--root", type=Path, default=Path(".."), help="the repository root")
    args = ap.parse_args(argv)
    paths = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    sys.stdout.write(outputs(choose(args.root, args.event, paths)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
