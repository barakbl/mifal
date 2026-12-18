"""Client side of `mifal publish` (docs/publish.md): scan a local folder and pack it as an upload or a ZIP.

Standard library only; no server call. The caps are the guard's (`publish_guard`), so a folder that passes here passes there.
"""

from __future__ import annotations

import base64
import os
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .publish_guard import MAX_FILE_BYTES, MAX_TOTAL_BYTES
from .schemas.publish import check_relative_path

#: left out of a publish (and of the ZIP), with a warning
SKIP_NAMES = {".git", ".DS_Store"}


@dataclass
class Scan:
    files: list[tuple[str, Path, int]] = field(default_factory=list)  # (relative posix path, file, bytes)
    warnings: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # what stops a publish (not a ZIP)

    @property
    def total(self) -> int:
        return sum(size for _, _, size in self.files)


def scan(folder: Path) -> Scan:
    """The regular files under `folder`, with their relative paths. Symlinks, `.git` and `.DS_Store` are skipped with a warning."""
    out = Scan()
    for root, dirs, names in os.walk(folder):
        here = Path(root)
        keep = []
        for d in sorted(dirs):
            p = here / d
            if d in SKIP_NAMES or p.is_symlink():
                out.warnings.append(f"skipped {p.relative_to(folder).as_posix()}/ ({'a symlink' if p.is_symlink() else 'not published'})")
            else:
                keep.append(d)
        dirs[:] = keep
        for n in sorted(names):
            p = here / n
            rel = p.relative_to(folder).as_posix()
            if n in SKIP_NAMES or p.is_symlink() or not p.is_file():
                out.warnings.append(f"skipped {rel} ({'a symlink' if p.is_symlink() else 'not published'})")
                continue
            out.files.append((rel, p, p.stat().st_size))
    for rel, _, size in out.files:
        try:
            check_relative_path(rel)
        except ValueError:
            out.problems.append(f"{rel}: a file name may hold only letters, digits, '.', '_' and '-'")
            continue
        if size > MAX_FILE_BYTES:
            out.problems.append(f"{rel}: {size / 1048576:.1f} MB is over the {MAX_FILE_BYTES // 1048576} MB file limit")
    if out.total > MAX_TOTAL_BYTES:
        out.problems.append(f"the folder is {out.total / 1048576:.1f} MB, over the {MAX_TOTAL_BYTES // 1048576} MB limit")
    return out


def upload_files(found: Scan) -> list[dict[str, str]]:
    """The body of `POST /publish/upload`: `{path, data_b64}` per file."""
    return [{"path": rel, "data_b64": base64.b64encode(p.read_bytes()).decode("ascii")} for rel, p, _ in found.files]


def write_zip(found: Scan, dest: Path) -> None:
    """The scanned files as a ZIP with their relative paths, written atomically (a failure leaves `dest` as it was)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, p, _ in found.files:
                z.write(p, rel)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
