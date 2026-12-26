"""A design run's state on disk (docs/design-studio.md). The files are the truth; build paths only through here.

    <run>/design/brief.md
    <run>/design/options/<k>/v<n>/…      the files of one demo version
    <run>/design/options/<k>/.build-<job>/   a job's staging folder (never listed or served; renamed to v<n+1> on success)
    <run>/design/changes.json            {option: [change, …]}: the one list every change is decided on (#610)
    <run>/design/pins.json               the old {option: {version: [pin, …]}}: read once, to make `changes.json`, never written
    <run>/design/versions.json           {option: {version: {kind, from, job, cost_usd, summary, brief_sha, …}}}
    <run>/design/briefs/<k>-<v>.md       the brief a version was made from (a later brief edit is a change request)
    <run>/design/chat/<k>-<v>.json       the side chat about one version
    <run>/design/options.json            the options plan: {rounds: [{n, brief_sha, options: [{id, name, direction}]}], picked}
    <run>/design/options/<k>/_ref/…      never on disk for long: a change request's read-only copy of another option
    <run>/design/options/<k>/_docs/…     never on disk for long: the repo documents a build or an Apply may read (#1414)
    <run>/design/assumptions.json        {option: [assumption, …]}: what the designer assumed, and the owner's answers (#1414)
    <run>/design/review-docs/<k>-<v>-<r>/…  the same documents for a review; removed when the review ends
    <run>/design/shots/<k>/<v>/<viewport>-<theme>/<screen>--<state>.png + index.json   screenshots of one version
    <run>/design/approvals.json          {option: {screen: {version, shots: {<shot key>: <sha256>}, at}}} (#612: approved screens;
                                         a reopened one has `reopened: {version, reason}` instead)
    <run>/design/reviews/<k>-<v>.json    the reviews of one version: [{id, status, reviewers, …}]
    <run>/design/profile.json            reference to the repo profile
    <run>/design/jobs/<id>/              prompt and output of one studio job
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

BRIEF_MD = "brief.md"
BRIEF_META_JSON = "brief.json"  # {has_ui, approved, comment_id, comment_url}
OPTIONS_JSON = "options.json"
PINS_JSON = "pins.json"  # before #610: read for the migration only
CHANGES_JSON = "changes.json"
#: {option: {"<screen>::<state>": reason}}: states the owner said need no screenshot
SHOT_OVERRIDES_JSON = "shot-overrides.json"
APPROVALS_JSON = "approvals.json"
#: [{batch, option, screen, at, prior, changes: [{id, status, reason}]}]: the changes an approval dropped, for Undo (#1413)
DROPS_JSON = "drops.json"
PROFILE_JSON = "profile.json"
VERSIONS_JSON = "versions.json"
#: {auto_review: bool}: the design's settings (schemas/design_settings.py)
SETTINGS_JSON = "settings.json"
ASSUMPTIONS_JSON = "assumptions.json"
DESIGNER_ANSWERS_JSON = "designer-answers.json"
#: folders of a job's staging folder that are references, never part of a version (`strip_reference_dirs` removes them)
REFERENCE_DIRS = ("_ref", "_docs")
#: the folder of the repo documents in a job's working folder, as the prompt names it
DOCS_FOLDER = "_docs"

#: what a demo may hold (the same types the server serves) and how big it may get
DEMO_EXTENSIONS = (".html", ".css", ".js", ".svg", ".png", ".json", ".woff2")
MAX_DEMO_FILES = 200
MAX_DEMO_BYTES = 5 * 1024 * 1024

_OPTION_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_VERSION_RE = re.compile(r"^v[1-9][0-9]{0,3}$")
_JOB_RE = re.compile(r"^j[0-9]{1,6}$")


#: the first line of a ticket made from a design: `<!-- mifal:design 12-saved-filters -->` (the dev reviewers look for it)
DESIGN_MARKER_RE = re.compile(r"<!--\s*mifal:design\s+(\d+-[a-z0-9-]+)\s*-->")


def design_marker(ref: str) -> str:
    return f"<!-- mifal:design {ref} -->"


def ensure_design_dirs(design: Path) -> None:
    """Create the layout (idempotent); `changes.json` starts empty (a design that has only `pins.json` is converted when
    it is first written: design_changes.py)."""
    for sub in ("options", "reviews", "jobs"):
        (design / sub).mkdir(parents=True, exist_ok=True)
    if not (design / CHANGES_JSON).exists() and not (design / PINS_JSON).exists():
        (design / CHANGES_JSON).write_text("{}\n", encoding="utf-8")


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


def next_version(design: Path, option: str) -> str:
    """The id after the highest version on disk (`v1` for an option with none)."""
    versions = next((o["versions"] for o in list_options(design) if o["id"] == option), [])
    return f"v{max((int(v[1:]) for v in versions), default=0) + 1}"  # type: ignore[union-attr]


def staging_dir(design: Path, option: str, job_id: str) -> Path:
    """Where a job writes its demo: inside the option folder but not a version, so it is never listed or served."""
    if not _OPTION_RE.match(option) or not _JOB_RE.match(job_id):
        raise ValueError(f"bad option or job id: {option!r} {job_id!r}")
    return design / "options" / option / f".build-{job_id}"


def ref_dir(stage: Path, option: str) -> Path:
    """Where a change request's staging folder holds a read-only copy of another option (removed before validation)."""
    if not _OPTION_RE.match(option):
        raise ValueError(f"bad option id: {option!r}")
    return stage / "_ref" / option


def docs_dir(stage: Path) -> Path:
    """Where a build's or an Apply's staging folder holds the repo's documents (read only, removed before validation)."""
    return stage / DOCS_FOLDER


def strip_reference_dirs(stage: Path) -> None:
    """Remove the read-only references (another option, the repo's documents): they are never part of a version."""
    for name in REFERENCE_DIRS:
        path = stage / name
        if path.is_dir() and not path.is_symlink():
            for sub in path.rglob("*"):  # the copies are read only: a folder must be writable to be emptied
                if sub.is_dir() and not sub.is_symlink():
                    sub.chmod(0o755)
            path.chmod(0o755)
        shutil.rmtree(path, ignore_errors=True)


def next_option_ids(design: Path, n: int, planned: list[str] | None = None) -> list[str]:
    """The next `n` unused option letters (not on disk and not in the plan): `a b c`, then `d e f` after a rebuild."""
    used = {str(o["id"]) for o in list_options(design)} | set(planned or [])
    free = [c for c in "abcdefghijklmnopqrstuvwxyz" if c not in used]
    if len(free) < n:
        raise ValueError("there are no option letters left")
    return free[:n]


def copy_tree(src: Path, dst: Path) -> None:
    """Copy a demo folder: regular files only (a symlink is never followed or copied)."""
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.rglob("*")):
        if path.is_symlink():
            continue
        target = dst / path.relative_to(src)
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


_INLINE_SCRIPT_RE = re.compile(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>(.*?)</script\s*>", re.I | re.S)
def validate_demo(root: Path) -> str | None:
    """Why a demo folder cannot become a version, or None when it can.

    It needs an `index.html`, only types the server serves, no symlinks, a bounded size, and no inline `<script>`
    (the demo CSP allows `script-src 'self'` only, so an inline script would silently not run)."""
    if not root.is_dir():
        return "the agent wrote no demo folder"
    files = 0
    total = 0
    for path in root.rglob("*"):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            return f"{rel} is a symlink"
        if rel.split("/", 1)[0] in REFERENCE_DIRS:
            return f"{rel}: a reference folder is not part of a demo"
        if path.is_dir():
            continue
        if path.suffix.lower() not in DEMO_EXTENSIONS:
            return f"{rel}: this file type is not allowed in a demo"
        files += 1
        total += path.stat().st_size
        if files > MAX_DEMO_FILES:
            return f"more than {MAX_DEMO_FILES} files"
        if total > MAX_DEMO_BYTES:
            return f"more than {MAX_DEMO_BYTES // (1024 * 1024)} MB"
    if not (root / "index.html").is_file():
        return "there is no index.html"
    for path in root.rglob("*.html"):
        if _INLINE_SCRIPT_RE.search(path.read_text(encoding="utf-8", errors="replace")):
            return f"{path.relative_to(root).as_posix()} has an inline <script>: put scripts in .js files"
    return None


def read_json(path: Path, default: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_json(path: Path, data: Any) -> None:
    """Atomic: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def chat_file(design: Path, option: str, version: str) -> Path | None:
    base = version_dir(design, option, version)
    return None if base is None else design / "chat" / f"{option}-{version}.json"


SHOT_VIEWPORTS = ("360", "iphone-open", "desktop")
SHOT_THEMES = ("light", "dark")
#: The sizes that are shot as a touch phone (`has_touch`, `is_mobile`): `@media (pointer: coarse)` applies there (#1377).
TOUCH_VIEWPORTS = ("360", "iphone-open")
#: A viewport shot in light only: an open iPhone has the desktop layout, dark has the same layout (#1377).
LIGHT_ONLY_VIEWPORTS = ("iphone-open",)


#: How the prompts spell a size a person picked in the focus view: the iPhone sizes carry their pixels and touch (#1377).
VIEWPORT_PROMPT = {"iphone-closed": "iphone-closed (466 x 678 px, touch)", "iphone-open": "iphone-open (951 x 669 px, touch)"}


def viewport_prompt(viewport: str) -> str:
    return VIEWPORT_PROMPT.get(viewport, viewport)


def shot_themes(viewport: str) -> tuple[str, ...]:
    """The themes shot at a viewport: both, except the sizes that are light only."""
    return ("light",) if viewport in LIGHT_ONLY_VIEWPORTS else SHOT_THEMES


def is_optional_shot_key(key: str) -> bool:
    """Whether a shot key (`iphone-open-light/x.png`) may be missing: versions made before the size existed have none."""
    return key.split("-light/", 1)[0] in LIGHT_ONLY_VIEWPORTS if "-light/" in key else False
_SHOT_FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}\.png$")


def shots_dir(design: Path, option: str, version: str) -> Path | None:
    """`shots/<option>/<version>`: where the screenshots of one version live (None for bad ids)."""
    return None if version_dir(design, option, version) is None else design / "shots" / option / version


def shot_file(design: Path, option: str, version: str, viewport: str, theme: str, name: str) -> Path | None:
    """One screenshot, or None unless it is a plain `.png` file strictly inside the version's shots folder."""
    base = shots_dir(design, option, version)
    if base is None or viewport not in SHOT_VIEWPORTS or theme not in shot_themes(viewport) or not _SHOT_FILE_RE.match(name):
        return None
    cur = base / f"{viewport}-{theme}" / name
    for part in (base, base / f"{viewport}-{theme}", cur):
        if part.is_symlink():
            return None
    if not cur.is_file():
        return None
    try:
        cur.resolve().relative_to(base.resolve())
    except (ValueError, OSError):
        return None
    return cur


def review_file(design: Path, option: str, version: str) -> Path | None:
    base = version_dir(design, option, version)
    return None if base is None else design / "reviews" / f"{option}-{version}.json"


def brief_snapshot_file(design: Path, option: str, version: str) -> Path | None:
    base = version_dir(design, option, version)
    return None if base is None else design / "briefs" / f"{option}-{version}.md"


def shot_key(viewport: str, theme: str, file: str) -> str:
    """The key of one screenshot inside a version's shots folder: `360-light/home--default.png`."""
    return f"{viewport}-{theme}/{file}"
