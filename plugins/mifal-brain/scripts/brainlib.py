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


def brain_dir() -> Path | None:
    """$MIFAL_BRAIN_DIR, else `mifal brain path` (the brain_dir setting), else ~/.mifal/brain."""
    env = os.environ.get("MIFAL_BRAIN_DIR")
    if env:
        return Path(env).expanduser()
    try:
        out = subprocess.run(["mifal", "brain", "path"], capture_output=True, text=True, timeout=10, check=False)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip()).expanduser()
    except (OSError, subprocess.SubprocessError):
        pass
    fallback = Path(os.environ.get("MIFAL_HOME") or Path.home() / ".mifal") / "brain"
    return fallback if fallback.is_dir() else None
