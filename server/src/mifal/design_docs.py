"""The screenshots of a design's docs PR (#1135): written as WebP, sized before Finish.

The studio keeps PNGs; the docs PR holds each as WebP (quality 90, method 4: the same to the eye, 2.5 times smaller).
`DesignFinisher.collect` (the files) and `DesignReview` (the size shown in the Finish gate) both use this module, so
the gate and Finish agree. The cache keeps the encoded length per file, not the bytes."""

from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from . import design_approvals as da
from .design_shots import read_index
from .runtime import design_state as ds

log = logging.getLogger(__name__)

WEBP_QUALITY = 90
WEBP_METHOD = 4
IMAGE_SUFFIXES = (".png",)
#: README, flows.json, spec.json: what the gate adds on top of the demo, the brief and the screenshots
OTHER_ALLOWANCE = 64 * 1024

_lock = threading.Lock()
_sizes: dict[tuple[str, int, int], int] = {}


def encode_webp(path: Path) -> bytes:
    """One screenshot as WebP. The single encoder: the gate and Finish both come through here."""
    buf = io.BytesIO()
    with Image.open(path) as im:
        im.save(buf, "WEBP", quality=WEBP_QUALITY, method=WEBP_METHOD)
    return buf.getvalue()


def webp_name(rel: str) -> str:
    """`a/b.png` → `a/b.webp`; any other name stays."""
    return rel[:-4] + ".webp" if rel.lower().endswith(".png") else rel


def is_dark(key: str) -> bool:
    """A key `<viewport>-dark/<file>` is a dark-theme screenshot."""
    return key.split("/", 1)[0].endswith("-dark")


def _plain_files(root: Path | None) -> dict[str, Path]:
    """The plain files of a folder (no symlinks, nothing hidden, nothing that resolves outside), by relative name."""
    out: dict[str, Path] = {}
    if root is None or not root.is_dir():
        return out
    base = root.resolve()
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_symlink() or not p.is_file() or any(part.startswith(".") for part in rel.parts):
            continue
        try:
            p.resolve().relative_to(base)
        except (ValueError, OSError):
            continue
        out[rel.as_posix()] = p
    return out


def approved_parts(design: Path, option: str) -> list[tuple[str, Path, list[dict]]]:
    """(screen, the approved version's shots folder, that screen's reached shots) of each approved screen (#612)."""
    parts = []
    for screen, entry in da.approved(design, option).items():
        version = str(entry.get("version"))
        base = ds.shots_dir(design, option, version)
        mine = [
            s for s in read_index(design, option, version).get("shots", [])
            if isinstance(s, dict) and s.get("screen") == screen and s.get("reached", True)
        ]
        if base is not None and mine:
            parts.append((screen, base, mine))
    return parts


def shot_sources(design: Path, option: str, version: str) -> dict[str, Path]:
    """`<viewport>-<theme>/<file>` → the file of the docs PR: the version's own files (not `index.json`), where an
    approved screen's files come from its approved version."""
    out = {k: p for k, p in _plain_files(ds.shots_dir(design, option, version)).items() if k != "index.json"}
    for _screen, base, mine in approved_parts(design, option):
        for s in mine:
            key = ds.shot_key(str(s["viewport"]), str(s["theme"]), str(s["file"]))
            if (base / key).is_file():
                out[key] = base / key
    return out


def demo_bytes(design: Path, option: str, version: str) -> int:
    return sum(p.stat().st_size for p in _plain_files(_demo_dir(design, option, version)).values())


def _demo_dir(design: Path, option: str, version: str) -> Path | None:
    return ds.version_dir(design, option, version)


def size_of(path: Path) -> int:
    """The WebP size of a PNG (other files: their own size). Cached by path, mtime and size: a shot that did not
    change is not encoded again."""
    st = path.stat()
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return st.st_size
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _lock:
        hit = _sizes.get(key)
    if hit is not None:
        return hit
    try:
        n = len(encode_webp(path))
    except (OSError, ValueError) as exc:  # a broken image: Finish names it; the gate counts the raw file
        log.warning("design docs: could not encode %s: %s", path, exc)
        n = st.st_size
    with _lock:
        _sizes[key] = n
    return n


@dataclass
class DocsPlan:
    total: int  #: everything, as written with both themes
    light_total: int  #: without the dark screenshots
    dark_dropped: bool  #: the dark ones do not fit the limit and are left out
    fits: bool  #: the PR fits the limit (with the dark ones left out when `dark_dropped`)


def docs_plan(sources: dict[str, Path], other_bytes: int, limit: int) -> DocsPlan:
    total = other_bytes
    light = other_bytes
    for key, path in sources.items():
        n = size_of(path)
        total += n
        if not is_dark(key):
            light += n
    if total <= limit:
        return DocsPlan(total, light, False, True)
    return DocsPlan(total, light, True, light <= limit)


def mb(n: int) -> int:
    return -(-n // (1024 * 1024))
