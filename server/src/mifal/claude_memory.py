"""Claude Code memory folder of a repo: read paths for agents, append-only writes of approved notes.

docs/repo-knowledge.md §9. Tests MUST set MIFAL_CLAUDE_DIR (never touch ~/.claude). Only two things are ever
written: a brand-new note file, and one appended line in MEMORY.md. Nothing is edited or deleted.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .schemas import KnowledgeItem

ENV_DIR = "MIFAL_CLAUDE_DIR"
INDEX = "MEMORY.md"
_INDEX_HEADER = "# Memory index\n\n"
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


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _yaml_str(text: str) -> str:
    return '"' + _one_line(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _description(item: KnowledgeItem) -> str:
    if item.description.strip():
        return _one_line(item.description)[:200]
    for line in item.body_md.splitlines():
        line = line.strip().lstrip("#-*> ").strip()
        if line:
            return line[:200]
    return item.title


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-")
    return slug or "note"


def write_note(root: Path, item: KnowledgeItem) -> str:
    """Write `mifal-<name>.md` (never overwriting: -2, -3, …) and append its line to MEMORY.md. Returns the file name."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get(ENV_DIR):
        raise RuntimeError(f"refusing to write Claude memory under pytest without {ENV_DIR} (would touch the real dir)")
    folder = memory_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    base = f"mifal-{_slug(item.name or item.title)}"
    n = 1
    while True:
        fname = f"{base}.md" if n == 1 else f"{base}-{n}.md"
        description = _description(item)
        text = (
            "---\n"
            f"name: {_yaml_str(item.name or item.title)}\n"
            f"description: {_yaml_str(description)}\n"
            "metadata:\n"
            f"  type: {item.memory_type}\n"
            "  source: mifal\n"
            f"  mifal_item: {item.id}\n"
            "---\n\n"
            f"{item.body_md.strip()}\n"
        )
        try:
            with (folder / fname).open("x", encoding="utf-8") as fh:  # exclusive: never overwrite
                fh.write(text)
            break
        except FileExistsError:
            n += 1
    index = folder / INDEX
    line = f"- [{_one_line(item.title).replace(']', ')')}]({fname}) — {description} (mifal)\n"
    existing = ""
    if index.exists():
        existing = index.read_text(encoding="utf-8", errors="replace")
    with index.open("a", encoding="utf-8") as fh:
        if not index.stat().st_size:
            fh.write(_INDEX_HEADER)
        elif not existing.endswith("\n"):
            fh.write("\n")
        fh.write(line)
    return fname


def index_titles(root: Path) -> list[str]:
    """Titles of the MEMORY.md index lines (`- [Title](file.md) — …`), for dedupe. [] when missing."""
    try:
        text = (memory_dir(root) / INDEX).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [m.group(1) for line in text.splitlines() if (m := _INDEX_LINE_RE.match(line))]


POINTER_MARK = "(mifal brain)"


def write_brain_pointer(root: Path, hub: Path) -> bool:
    """Append ONE line to MEMORY.md pointing at the repo's brain hub (docs/brain.md §2). False when it is there already.
    Nothing else is ever written or edited."""
    if os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get(ENV_DIR):
        raise RuntimeError(f"refusing to write Claude memory under pytest without {ENV_DIR} (would touch the real dir)")
    folder = memory_dir(root)
    index = folder / INDEX
    existing = index.read_text(encoding="utf-8", errors="replace") if index.exists() else ""
    if POINTER_MARK in existing:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    line = f"- [Brain briefing]({hub}) — everything learned about this repo; read it first {POINTER_MARK}\n"
    with index.open("a", encoding="utf-8") as fh:
        if not existing:
            fh.write(_INDEX_HEADER)
        elif not existing.endswith("\n"):
            fh.write("\n")
        fh.write(line)
    return True
