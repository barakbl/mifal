#!/usr/bin/env python3
"""SessionEnd: write a pointer to the transcript, plus the repo, into raw/sessions/ (the librarian compiles it later)."""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brainlib  # noqa: E402


def main() -> int:
    if brainlib.is_mifal_agent():  # mifal injects the briefing itself; its sessions aren't raw material
        return 0
    event = brainlib.read_event()
    cwd = str(event.get("cwd") or Path.cwd())
    repo, vault = brainlib.repo_of(cwd), brainlib.brain_dir()
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("session_id") or ""))[:64]
    if not repo or vault is None or not sid:
        return 0
    folder = vault / "raw" / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    target = folder / f"{sid}.md"
    if target.exists():
        return 0
    transcript = str(event.get("transcript_path") or "")
    target.write_text(
        f"---\nkind: session\nrepo: {repo}\ncreated: '{now}'\ntitle: Claude Code session {sid[:8]}\n---\n\n"
        f"Claude Code session `{sid}` in {repo} ended ({event.get('reason') or 'unknown reason'}).\n\n"
        f"Transcript: `{transcript}`\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        sys.exit(0)
