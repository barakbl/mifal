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
    ("agent-security", "security"), ("agent-docs", "docs"), ("agent-ui", "ui"), ("agent-ux", "ux"),
    ("agent-reviewer", "code"),
)
#: reviewers that follow the panel rule unless the node says `run_on: every`
PANEL_BY_DEFAULT = frozenset({"code", "security"})

#: files that are not the running app: static site, docs, tests, config
NON_RUNTIME = (
    "public/**", "docs/**", "**/*.md", "*.md", "**/tests/**", "tests/**", "**/test_*.py", "**/*.test.*", "**/e2e/**",
    "e2e/**", "playwright.config.*", "**/playwright.config.*", "*.yml", "*.yaml", "*.json", "*.toml",
)
#: a path that makes a change sensitive whatever else it touches
SENSITIVE = ("server/**", "**/auth*", "auth*", "**/*secret*", "*secret*", ".env*", "**/.env*", ".github/**", ".mifal/**")
#: a path that is a web or site file (the UI and UX reviewers have something to look at)
SITE = ("public/**", "web/**", "**/*.html", "*.html", "**/*.css", "*.css")
_CODE_SUFFIXES = (".js", ".ts", ".tsx", ".jsx", ".mjs", ".html")
_RISKY_JS = re.compile(
    r"fetch\(|postMessage|innerHTML|eval\(|localStorage|sessionStorage|<form|XMLHttpRequest|WebSocket|sendBeacon"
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


def _risky_files(diff: str) -> bool:
    """True when an added line of a script or page file handles input, storage or the network."""
    in_code = False
    for line in diff.splitlines():
        if line.startswith("diff --git"):
            in_code = line.rstrip().endswith(_CODE_SUFFIXES)
        elif in_code and line.startswith("+") and not line.startswith("+++") and _RISKY_JS.search(line):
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
        if _match(name, SENSITIVE) or not _match(name, allowed):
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
    if any(label.strip().lower() == f"review:{panel}" for label in labels):
        return PanelDecision(True)
    if stat is None or risk is None or not is_small_low_risk(stat, diff, risk, non_runtime):
        return PanelDecision(True)
    site = any(_match(name, SITE) for name, _, _ in stat)
    wanted = {"ui", "ux", "docs"} if site else {"docs", "code"}
    if panel in wanted:
        return PanelDecision(True)
    return PanelDecision(False, f"small low-risk site change: {panel} review not needed" if site
                         else f"small low-risk docs or test change: {panel} review not needed")
