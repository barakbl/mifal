#!/usr/bin/env python3
"""SessionStart: print the repo's briefing (`repos/<owner>/<name>/_hub.md`) as context for the session."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brainlib  # noqa: E402

MAX_WORDS = 1500


def main() -> int:
    if brainlib.is_mifal_agent():  # mifal injects the briefing itself; its sessions aren't raw material
        return 0
    event = brainlib.read_event()
    cwd = str(event.get("cwd") or Path.cwd())
    repo = brainlib.repo_of(cwd)
    vault, note = brainlib.resolve_brain()
    if not repo or vault is None:
        return 0
    try:
        text = (vault / "repos" / repo / "_hub.md").read_text(encoding="utf-8")
    except OSError:
        return 0
    if text.startswith("---\n") and "\n---" in text[4:]:
        text = text.split("\n---", 1)[1].lstrip("-\n")
    words = text.split()
    if len(words) > MAX_WORDS:
        text = " ".join(words[:MAX_WORDS])
    warning = f"Note: {note}\n\n" if note else ""
    print(f"# Brain briefing for {repo}\n\n{warning}{text.strip()}\n\n"
          f"(More: {vault}/repos/{repo}/ and topics/. Search: mifal brain search \"<words>\" --repo {repo})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - a hook never fails a session
        sys.exit(0)
