"""Shared helpers for the one-brain-vault tests (#715): an old vault with notes, a fake `mifal` that names a vault."""

from __future__ import annotations

import json
import os
from pathlib import Path

from mifal import brain
from mifal.brain import Vault

REPO = "acme/app"


def note(title: str, body: str = "body", **meta: object) -> str:
    return brain.make_note({"type": "gotcha", "repos": [REPO], **meta}, f"# {title}\n\n{body}\n")


def make_vault(path: Path, notes: dict[str, str]) -> Vault:
    """A vault whose `main` holds `notes` (path -> text)."""
    vault = Vault(path).ensure()
    for rel, text in notes.items():
        vault.write_main(rel, text, f"add {rel}")
    return vault


def merge_pending(vault: Vault) -> list[str]:
    from mifal.schemas import BrainApproveRequest

    ids = [n.id for n in vault.pending().notes]
    return vault.approve(BrainApproveRequest(accepted=ids))


def fake_mifal(bin_dir: Path, vault: Path, stale_env: str | None = None) -> Path:
    """A `mifal` command that answers `brain path --json` the way a running service would; returns its folder."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"schema": 1, "path": str(vault), "source": "service", "stale_env": stale_env})
    exe = bin_dir / "mifal"
    exe.write_text(f"#!/bin/sh\nprintf '%s\\n' '{payload}'\n", encoding="utf-8")
    exe.chmod(0o755)
    return bin_dir


def with_path(bin_dir: Path) -> dict[str, str]:
    return {"PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}
