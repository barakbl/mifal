"""A design run's state on disk (docs/design-studio.md). The files are the truth; build paths only through here.

    <run>/design/brief.md
    <run>/design/brief.meta.json         has_ui, updated_at
    <run>/design/brief.changes.json      brief edits made after demos exist
    <run>/design/options/<k>/v<n>/…      the files of one demo version
    <run>/design/pins.json
    <run>/design/reviews/
    <run>/design/profile.json            reference to the repo profile
    <run>/design/jobs/<id>/              prompt and output of one studio job
"""

from __future__ import annotations

import re
from pathlib import Path

BRIEF_MD = "brief.md"
BRIEF_META_JSON = "brief.meta.json"  # {has_ui, updated_at}: the machine-readable copy
BRIEF_CHANGES_JSON = "brief.changes.json"  # edits after demos exist: [{at, markdown}] for the editing stage
PINS_JSON = "pins.json"
PROFILE_JSON = "profile.json"

_OPTION_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_VERSION_RE = re.compile(r"^v[1-9][0-9]{0,3}$")
_JOB_RE = re.compile(r"^j[0-9]{1,6}$")


def ensure_design_dirs(design: Path) -> None:
    """Create the layout (idempotent); `pins.json` starts empty."""
    for sub in ("options", "reviews", "jobs"):
        (design / sub).mkdir(parents=True, exist_ok=True)
    pins = design / PINS_JSON
    if not pins.exists():
        pins.write_text("{}\n", encoding="utf-8")


def version_dir(design: Path, option: str, version: str) -> Path | None:
    """`options/<option>/<version>`; None for names that are not plain option / version ids."""
    if not _OPTION_RE.match(option) or not _VERSION_RE.match(version):
        return None
    return design / "options" / option / version


def job_dir(design: Path, job_id: str) -> Path:
    if not _JOB_RE.match(job_id):
        raise ValueError(f"bad job id: {job_id!r}")
    return design / "jobs" / job_id


def list_options(design: Path) -> list[dict[str, object]]:
    """[{id, versions: ["v1", ...]}] of the demo options on disk, sorted."""
    root = design / "options"
    if not root.is_dir():
        return []
    out: list[dict[str, object]] = []
    for opt in sorted(p for p in root.iterdir() if p.is_dir() and _OPTION_RE.match(p.name)):
        versions = sorted(
            (p.name for p in opt.iterdir() if p.is_dir() and _VERSION_RE.match(p.name)), key=lambda v: int(v[1:])
        )
        out.append({"id": opt.name, "versions": versions})
    return out


def demo_file(design: Path, option: str, version: str, rel: str) -> Path | None:
    """The file `rel` of one demo version, or None when it is not a regular file strictly inside that version folder.

    Rejects empty, absolute, `..`, backslash and NUL paths, and anything that resolves through a symlink."""
    base = version_dir(design, option, version)
    if base is None or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    cur = base
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    if base.is_symlink() or not cur.is_file():
        return None
    try:
        cur.resolve().relative_to(base.resolve())
    except (ValueError, OSError):
        return None
    return cur
