"""The phone audit (docs/phone-audit.md, #735): `mifal phone-audit` and the reviewers' contact-sheet section.

The audit itself is the Playwright spec `web/e2e/phone-audit.spec.ts`. Its route list is `web/e2e/phone-routes.json`,
read here too (the TS and the Python side share one JSON file)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROUTES_FILE = Path("web") / "e2e" / "phone-routes.json"
REPORT_DIR = Path("web") / "e2e" / "__phone__"
UI_REVIEWERS = ("agent-ui.md", "agent-ux.md")
SHOT_SIZES = ("360", "390")
THEMES = ("light", "dark")
MAX_SHOTS = 24


def slug(route: str) -> str:
    """The screenshot file stem of a route (the same rule as `slug` in web/e2e/phone-audit-rules.ts)."""
    return re.sub(r"^-|-$", "", re.sub(r"[^a-zA-Z0-9]+", "-", route.replace("*", "star"))) or "home"


def load_routes(root: Path) -> list[dict]:
    try:
        data = json.loads((root / ROUTES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    routes = data.get("routes") if isinstance(data, dict) else None
    return [r for r in routes if isinstance(r, dict) and r.get("pattern")] if isinstance(routes, list) else []


def changed_paths(diff: str) -> list[str]:
    """The files of a unified diff (`diff --git a/x b/x` lines)."""
    return re.findall(r"^diff --git a/\S+ b/(\S+)$", diff or "", flags=re.M)


def touched_routes(routes: list[dict], paths: list[str]) -> list[dict]:
    """The routes whose `featureDirs` hold a changed file, in list order."""
    return [r for r in routes if any(p.startswith(d) for p in paths for d in r.get("featureDirs") or [])]


def is_ui_reviewer(agent: str | None) -> bool:
    return bool(agent) and Path(str(agent)).name in UI_REVIEWERS


def reviewer_section(root: Path, run_dir: Path, diff: str, agent: str | None, role: str) -> str:
    """`## Phone audit` for the UI and UX reviewers: the contact-sheet images of the routes the diff touches, before
    (`<run>/phone-audit/before/`) and after (`.../after/`), at 360 and 390 px, light and dark. "" for any other role
    or for a diff that touches no page; a missing folder is one line, never a failure."""
    if role != "reviewer" or not is_ui_reviewer(agent):
        return ""
    touched = touched_routes(load_routes(root), changed_paths(diff))
    if not touched:
        return ""
    names = ", ".join(f"`{r['pattern']}`" for r in touched)
    head = f"## Phone audit\n\nThe change touches these pages: {names}.\n\n"
    lines: list[str] = []
    for r in touched:
        for size in SHOT_SIZES:
            for theme in THEMES:
                rel = f"{r.get('area', 'rest')}/{slug(r['pattern'])}-{size}-{theme}.png"
                before, after = run_dir / "phone-audit" / "before" / rel, run_dir / "phone-audit" / "after" / rel
                if before.is_file() or after.is_file():
                    lines.append(f"- {r['pattern']} · {size} px · {theme}: before {before if before.is_file() else 'none'} | after {after if after.is_file() else 'none'}")
    if not lines:
        return head + (
            "There are no phone screenshots for this change (`<run>/phone-audit/`). Run "
            f"`mifal phone-audit --route {touched[0]['pattern']}` and look at the contact sheet, or say in your finding "
            "that the layout was not checked in a browser at 360 px."
        )
    shown = lines[:MAX_SHOTS]
    more = f"\n… {len(lines) - MAX_SHOTS} more not listed" if len(lines) > MAX_SHOTS else ""
    text = head + "Open the images with the Read tool and check the layout at 360 and 390 px in both themes:\n\n" + "\n".join(shown) + more
    data = text.encode("utf-8")
    return text if len(data) <= 8 * 1024 else data[: 8 * 1024].decode("utf-8", errors="ignore") + "\n… (truncated)"


# -- the CLI ---------------------------------------------------------------------------------------


def find_web_dir(explicit: Path | None = None) -> Path | None:
    """The `web/` folder of a mifal checkout: `--web-dir`, `$MIFAL_WEB_DIST`'s parent, then this file's clone."""
    cands: list[Path] = []
    if explicit:
        cands.append(explicit.expanduser())
    env = os.environ.get("MIFAL_WEB_DIST")
    if env:
        cands.append(Path(env).expanduser().parent)
    cands.append(Path(__file__).resolve().parents[3] / "web")
    for c in cands:
        if (c / "e2e" / "phone-audit.spec.ts").is_file():
            return c.resolve()
    return None


@dataclass
class AuditResult:
    code: int
    report: Path
    failures: list[str]


def failures_of(report: Path, live: bool) -> list[str]:
    """`page | size | theme | rule: detail` lines from report.json: the new failures when the known list applied, every
    violation in a live run (report only)."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not live and isinstance(data.get("judged"), dict):
        return [*data["judged"].get("failures", []), *[f"STALE {s}" for s in data["judged"].get("stale", [])]]
    return [f"{r['route']} | {r['size']} | {r['theme']} | {v['rule']}: {v['detail']}"
            for r in data.get("results", []) for v in r.get("violations", [])]


def run_audit(
    web: Path,
    url: str | None = None,
    routes: list[str] | None = None,
    runner: Callable[..., "subprocess.CompletedProcess"] = subprocess.run,
) -> AuditResult:
    env = {**os.environ}
    if url:
        env["PHONE_AUDIT_URL"] = url
    if routes:
        env["PHONE_AUDIT_ROUTES"] = ",".join(routes)
    report = web / "e2e" / "__phone__" / "report.json"
    # an earlier run's results must never pass for this run's: a run that dies early leaves no report
    for stale in (report, report.with_name("contact-sheet.html"), report.with_name("areas.md")):
        stale.unlink(missing_ok=True)
    proc = runner(["npx", "playwright", "test", "--project=phone-audit", "--reporter=line,./e2e/phone-audit-reporter.ts"], cwd=web, env=env)
    failures = failures_of(report, live=bool(url)) if report.is_file() else []
    return AuditResult(code=proc.returncode, report=report, failures=failures)


def open_sheet(report: Path, opener: Callable[[str], object] = webbrowser.open) -> Path:
    sheet = report.parent / "contact-sheet.html"
    opener(sheet.as_uri())
    return sheet
