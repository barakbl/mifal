"""Shared helpers of the mifal-brain hooks (standard library only; they must never fail a session)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

_REMOTE_RE = re.compile(r"[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


#: set by mifal for the agents it runs: mifal already gives them the briefing, and their sessions are not the user's
MIFAL_AGENT_ENV = "MIFAL_AGENT"


def is_mifal_agent() -> bool:
    return bool(os.environ.get(MIFAL_AGENT_ENV))


def read_event() -> dict:
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def repo_of(cwd: str) -> str | None:
    """owner/name from the git remote `origin` of `cwd` (None when not a git repo or no remote)."""
    try:
        url = subprocess.run(
            ["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10, check=False
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = _REMOTE_RE.search(url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def resolve_brain() -> tuple[Path | None, str | None]:
    """(the vault, a note about a stale $MIFAL_BRAIN_DIR or None). `mifal brain path` decides: it asks the running
    service, so a stale MIFAL_BRAIN_DIR in the session's environment is not followed (it says so in `stale_env`).
    Without the `mifal` command: $MIFAL_BRAIN_DIR, else ~/.mifal/brain."""
    try:
        out = subprocess.run(["mifal", "brain", "path", "--json"], capture_output=True, text=True, timeout=10, check=False)
        data = json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else {}
        if isinstance(data, dict) and data.get("path"):
            path = Path(str(data["path"])).expanduser()
            stale = data.get("stale_env")
            note = (
                f"MIFAL_BRAIN_DIR={stale} is not the service's vault; using {path}. "
                "Remove the MIFAL_BRAIN_DIR line from ~/.claude/settings.json."
            ) if stale else None
            return path, note
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    env = os.environ.get("MIFAL_BRAIN_DIR")
    if env:
        return Path(env).expanduser(), None
    fallback = Path(os.environ.get("MIFAL_HOME") or Path.home() / ".mifal") / "brain"
    return (fallback if fallback.is_dir() else None), None


def brain_dir() -> Path | None:
    """The vault the service uses (see `resolve_brain`)."""
    return resolve_brain()[0]
