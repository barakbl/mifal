"""Claude Code memory folder of a repo: read paths for agents (docs/repo-knowledge.md §9).

Tests MUST set MIFAL_CLAUDE_DIR (never touch ~/.claude). Nothing is written, edited or deleted here.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

ENV_DIR = "MIFAL_CLAUDE_DIR"
INDEX = "MEMORY.md"
_INDEX_LINE_RE = re.compile(r"^\s*-\s*\[([^\]]+)\]\(([^)]*)\)")


def claude_dir() -> Path:
    """$MIFAL_CLAUDE_DIR, else $CLAUDE_CONFIG_DIR, else ~/.claude."""
    for var in (ENV_DIR, "CLAUDE_CONFIG_DIR"):
        value = os.environ.get(var)
        if value:
            return Path(value).expanduser()
    return Path.home() / ".claude"


def project_key(root: Path) -> str:
    """Claude Code's project folder name: every non-alphanumeric character of the resolved path becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))


def memory_dir(root: Path) -> Path:
    """claude_dir()/projects/<project_key(root)>/memory (may not exist)."""
    return claude_dir() / "projects" / project_key(root) / "memory"


def index_titles(root: Path) -> list[str]:
    """Titles of the MEMORY.md index lines (`- [Title](file.md) — …`), for dedupe. [] when missing."""
    try:
        text = (memory_dir(root) / INDEX).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [m.group(1) for line in text.splitlines() if (m := _INDEX_LINE_RE.match(line))]
