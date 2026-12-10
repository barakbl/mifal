"""Helpers for the sandbox tests: real `.mifal/sandbox/<name>/` folders with small scripts."""

from __future__ import annotations

import stat
from pathlib import Path

from mifal import sandbox as sb

# the script mifal generates when it migrates `sandbox_start`: starts the command in the checkout, pid file in data/
PROCESS_SCRIPT = sb._MIGRATED_SCRIPT

SERVE = "exec python3 -m http.server $PORT --bind 127.0.0.1"


def make_sandbox(project, name: str = "local", command: str = SERVE, script: str | None = None, yaml_text: str = "",
                 ready_timeout_s: int = 30) -> Path:
    """A sandbox folder. By default `command` is served by the process script; `script` replaces sandbox.sh."""
    folder = project.mifal_dir / "sandbox" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "sandbox.yaml").write_text(
        f"kind: local\nurl: 'http://127.0.0.1:{{port}}'\nready_timeout_s: {ready_timeout_s}\n{yaml_text}", encoding="utf-8",
    )
    (folder / "start.cmd").write_text(command + "\n", encoding="utf-8")
    path = folder / "sandbox.sh"
    path.write_text(script if script is not None else PROCESS_SCRIPT, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return folder


EMIT = r"""
emit() { python3 -c 'import json,sys; print(json.dumps({"status": sys.argv[1], "url": "", "summary": sys.argv[2], "logs_hint": sys.argv[3] or None}))' "$1" "$2" "${3:-}"; }
"""


def script(body: str) -> str:
    """A sandbox.sh made of `emit` and a case body, e.g. `up) emit ok started ;;`."""
    return f'#!/usr/bin/env bash\n{EMIT}\ncase "$1" in\n{body}\nesac\n'
