"""The review panel rule (#739): which reviewers a change needs.

A small, low-risk change outside the app (static site files, docs, tests, config) does not need all five reviewers.
`decide` is pure: the executor passes the diff stat, the diff text, the plan's risk and the ticket labels.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

SMALL_LINES = 300  # changed lines (added + deleted) below which a change is "small"

#: agent file name prefix -> panel name; any other agent is not part of the panel (always runs)
_PANEL_FILES = (
    ("agent-security", "security"), ("agent-docs", "docs"), ("agent-ui-ux", "ui-ux"), ("agent-ui", "ui"),
    ("agent-ux", "ux"),
    ("agent-reviewer", "code"),
)
#: reviewers that follow the panel rule unless the node says `run_on: every`
PANEL_BY_DEFAULT = frozenset({"code", "security"})

#: files that are not the running app: static site, docs, tests, config
NON_RUNTIME = (
    "public/**", "docs/**", "**/*.md", "*.md", "**/tests/**", "tests/**", "**/test_*.py", "**/*.test.*", "**/e2e/**",
    "e2e/**", "playwright.config.*", "**/playwright.config.*",
)
#: tool config that counts as non-runtime only at the top level (no "/" in the path)
NON_RUNTIME_TOP = ("*.yml", "*.yaml", "*.json", "*.toml")
#: a path that makes a change sensitive whatever else it touches
SENSITIVE = ("server/**", "**/auth*", "auth*", "**/*secret*", "*secret*", ".env*", "**/.env*", ".github/**", ".mifal/**",
    # dependency manifests, lockfiles, deploy config and CSP/redirect files, at any depth
    "**/package.json", "package.json", "**/package-lock.json", "package-lock.json", "**/*lock*", "*lock*",
    "**/requirements*.txt", "requirements*.txt", "**/pyproject.toml", "pyproject.toml", "**/Dockerfile*", "Dockerfile*",
    "**/docker-compose*", "docker-compose*", "**/_headers", "_headers", "**/_redirects", "_redirects",
)
#: a path that is a web or site file (the UI and UX reviewers have something to look at)
SITE = ("public/**", "web/**", "**/*.html", "*.html", "**/*.css", "*.css")
#: files whose added lines are not scanned for risky code: prose, images, fonts, tests
_SKIP_SCAN = (
    "*.md", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.ico", "*.woff", "*.woff2", "*.ttf", "*.otf",
    "**/tests/**", "tests/**", "**/test_*.py", "**/*.test.*", "**/e2e/**", "e2e/**",
)
_RISKY_JS = re.compile(
    r"fetch\(|postMessage|innerHTML|outerHTML|insertAdjacentHTML|eval\(|new Function|localStorage|sessionStorage|<form"
    r"|XMLHttpRequest|WebSocket|sendBeacon|document\.(write|cookie)|(?:window|document)\.location\b|window\.open|<script|import\("
    r"|<[^<>]*\son\w+\s*=|setAttribute\(\s*['\"]on"
)

@dataclass(frozen=True)
class PanelDecision:
    run: bool
    reason: str = ""


def panel_name(agent_file: str | None) -> str | None:
    """The panel name of a reviewer agent file (`agent-security.md` -> `security`); None for any other agent."""
    name = (agent_file or "").rsplit("/", 1)[-1]
    for prefix, panel in _PANEL_FILES:
        if name.startswith(prefix):
            return panel
    return None


def _match(path: str, patterns: tuple[str, ...] | list[str]) -> bool:
    return any(fnmatch.fnmatch(path, p) or (p.endswith("/**") and path.startswith(p[:-2])) for p in patterns)


def _diff_path(line: str) -> str:
    """The new path of a `+++ ` header line, quoted or not; '' for /dev/null."""
    path = line[4:].split("\t")[0].strip()
    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1]
    return path[2:] if path.startswith("b/") else ""


def _risky_files(diff: str) -> bool:
    """True when an added line of any non-prose, non-test file handles input, storage or the network."""
    scan = False
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = _diff_path(line)
            scan = bool(path) and not _match(path, _SKIP_SCAN)
        elif line.startswith("diff --git"):
            scan = False
        elif scan and line.startswith("+") and _RISKY_JS.search(line):
            return True
    return False


def is_small_low_risk(
    stat: list[tuple[str, int, int]], diff: str, risk: str, non_runtime: tuple[str, ...] | list[str] = (),
) -> bool:
    """Risk `low`, fewer than 300 changed lines, only non-runtime files, none of them sensitive."""
    if risk != "low" or not stat:
        return False
    if sum(a + d for _, a, d in stat) >= SMALL_LINES:
        return False
    allowed = (*NON_RUNTIME, *non_runtime)
    for name, _, _ in stat:
        top_config = "/" not in name and _match(name, NON_RUNTIME_TOP)
        if _match(name, SENSITIVE) or not (top_config or _match(name, allowed)):
            return False
    return not _risky_files(diff)


def decide(
    panel: str | None, *, stat: list[tuple[str, int, int]] | None, diff: str, risk: str | None, labels: list[str],
    run_on: str | None, non_runtime: tuple[str, ...] | list[str] = (),
) -> PanelDecision:
    """Whether reviewer `panel` runs. `run_on` is the node's setting (None = the default for this reviewer)."""
    effective = run_on or ("panel" if panel in PANEL_BY_DEFAULT else "every")
    if panel is None or effective == "every":
        return PanelDecision(True)
    names = {panel, *panel.split("-")} if panel == "ui-ux" else {panel}  # one reviewer for both: review:ui or review:ux
    if any(label.strip().lower() in {f"review:{n}" for n in names} for label in labels):
        return PanelDecision(True)
    if stat is None or risk is None or not is_small_low_risk(stat, diff, risk, non_runtime):
        return PanelDecision(True)
    site = any(_match(name, SITE) for name, _, _ in stat)
    wanted = {"ui", "ux", "ui-ux", "docs"} if site else {"docs", "code"}
    if panel in wanted:
        return PanelDecision(True)
    return PanelDecision(False, f"small low-risk site change: {panel} review not needed" if site
                         else f"small low-risk docs or test change: {panel} review not needed")
