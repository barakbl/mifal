"""Claude Code memory folder of a repo: read paths for agents, append-only writes of approved notes.

docs/repo-knowledge.md §9. OWNER: S3. Contract stub. Tests MUST set MIFAL_CLAUDE_DIR (never touch ~/.claude).
"""

from __future__ import annotations

from pathlib import Path

from .schemas import KnowledgeItem

ENV_DIR = "MIFAL_CLAUDE_DIR"
INDEX = "MEMORY.md"


def claude_dir() -> Path:
    """$MIFAL_CLAUDE_DIR, else $CLAUDE_CONFIG_DIR, else ~/.claude."""
    raise NotImplementedError


def project_key(root: Path) -> str:
    """Claude Code's project folder name: every non-alphanumeric character of the resolved path becomes '-'."""
    raise NotImplementedError


def memory_dir(root: Path) -> Path:
    """claude_dir()/projects/<project_key(root)>/memory (may not exist)."""
    raise NotImplementedError


def write_note(root: Path, item: KnowledgeItem) -> str:
    """Write `mifal-<name>.md` (never overwriting: -2, -3, …) and append its line to MEMORY.md. Returns the file name."""
    raise NotImplementedError


def index_titles(root: Path) -> list[str]:
    """Titles of the MEMORY.md index lines (`- [Title](file.md) — …`), for dedupe. [] when missing."""
    raise NotImplementedError
