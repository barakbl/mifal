"""Approving a screen (docs/design-studio.md, "Approving a screen"): the store, the screen list, and the screenshot diff.

    approvals.json   {option: {screen: {version, shots: {<shot key>: <sha256>}, at}}}: an approved screen is frozen
                     (reviewers skip it, Apply must not change it). After every Apply the approved screens' shots are
                     retaken on the new version and compared with the approved ones: a screen that changed goes back to
                     `has open items` with "changed by v<n>: …" (`reopened: {version, reason}` replaces the approval).

This module is pure on purpose (no import of the builder): the builder and the reviewer call into it."""

from __future__ import annotations

import asyncio
import hashlib
import struct
import zlib
from pathlib import Path
from typing import Any

from . import design_changes as dc
from .design_shots import plan_shots, read_index, take_shots
from .runtime import design_state as ds
from .runtime.runindex import now_iso
from .schemas import DesignBrief, ScreenStateShots, ScreenStatus

#: (ticket, seq, option, version) whose screenshots are being taken by this process
SHOTS_ACTIVE: set[tuple[str, int, str, str]] = set()

#: two shots of a screen are the same when at most this share of the pixels differ by more than TOLERANCE per channel
TOLERANCE = 8
MAX_DIFF_SHARE = 0.002
#: bigger images are not decoded (a diff of 20 M samples would stall the loop): they count as changed
MAX_SAMPLES = 20_000_000


class ApprovalError(ValueError):
    """A screen cannot be approved or reopened (the message says why)."""


# -- the pixel diff ---------------------------------------------------------------------------------------

def _decode(data: bytes) -> tuple[int, int, int, list[bytes]] | None:
    """(width, height, bytes per pixel, unfiltered rows) of an 8-bit non-interlaced PNG (what Chromium writes), else None."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, idat, header = 8, [], None
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if header is None or not idat:
        return None
    width, height, depth, color, _comp, _flt, interlace = header
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if channels is None or depth != 8 or interlace != 0 or width * height * channels > MAX_SAMPLES:
        return None
    try:
        raw = zlib.decompress(b"".join(idat))
    except zlib.error:
        return None
    stride = width * channels
    if len(raw) != height * (stride + 1):
        return None
    rows: list[bytes] = []
    prev = bytearray(stride)
    for y in range(height):
        kind_, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        if kind_ == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 255
        elif kind_ == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif kind_ == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif kind_ == 4:
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif kind_ != 0:
            return None
        rows.append(bytes(line))
        prev = line
    return width, height, channels, rows


def png_changed(a: Path, b: Path) -> bool:
    """Whether two screenshots differ: identical bytes are the same; a different size, a file that cannot be decoded or a
    missing file is changed; otherwise changed when more than MAX_DIFF_SHARE of the pixels differ by more than TOLERANCE."""
    try:
        da, db = a.read_bytes(), b.read_bytes()
    except OSError:
        return True
    if da == db:
        return False
    ia, ib = _decode(da), _decode(db)
    if ia is None or ib is None or ia[:3] != ib[:3]:
        return True
    width, height, ch, rows_a = ia
    rows_b = ib[3]
    differing = 0
    for ra, rb in zip(rows_a, rows_b, strict=True):
        if ra == rb:
            continue
        for x in range(0, width * ch, ch):
            if any(abs(ra[x + k] - rb[x + k]) > TOLERANCE for k in range(ch)):
                differing += 1
    return differing > width * height * MAX_DIFF_SHARE


# -- the store ----------------------------------------------------------------------------------------------

def read(design: Path) -> dict[str, dict[str, dict[str, Any]]]:
    return ds.read_json(design / ds.APPROVALS_JSON, {})


def write(design: Path, data: dict[str, dict[str, dict[str, Any]]]) -> None:
    ds.write_json(design / ds.APPROVALS_JSON, data)


def of_option(design: Path, option: str) -> dict[str, dict[str, Any]]:
    got = read(design).get(option, {})
    return got if isinstance(got, dict) else {}


def approved(design: Path, option: str) -> dict[str, dict[str, Any]]:
    """screen → its approval (only the approved ones: a reopened screen has no `version`)."""
    return {k: v for k, v in of_option(design, option).items() if isinstance(v, dict) and v.get("version")}


def frozen_screens(design: Path, option: str) -> set[str]:
    return set(approved(design, option))


def screen_key(names: dict[str, Any] | set[str], screen: str) -> str | None:
    """The stored name of `screen` (case and spacing aside), or None."""
    want = " ".join(screen.lower().split())
    return next((n for n in names if " ".join(n.lower().split()) == want), None)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _screen_shots(index: dict[str, Any], screen: str) -> list[dict[str, Any]]:
    return [s for s in index.get("shots", []) if isinstance(s, dict) and s.get("screen") == screen]


def _hashes(design: Path, option: str, version: str, index: dict[str, Any], screen: str) -> dict[str, str]:
    base = ds.shots_dir(design, option, version)
    out: dict[str, str] = {}
    for s in _screen_shots(index, screen):
        key = ds.shot_key(str(s.get("viewport")), str(s.get("theme")), str(s.get("file")))
        if base is not None and (base / key).is_file():
            out[key] = _sha(base / key)
    return out


def overridden(overrides: dict[str, str], screen: str, state: str) -> bool:
    return f"{screen}::{state}" in overrides


def approve(
    design: Path, option: str, version: str, brief: DesignBrief, screen: str, overrides: dict[str, str],
) -> None:
    """Approve every state of a screen on `version`. Each state needs a reached shot or an override."""
    items = [i for i in plan_shots(brief) if i.screen == screen]
    if not items:
        raise ApprovalError(f"{screen} is not a screen of the brief")
    index = read_index(design, option, version)
    if index.get("status") != "ok":
        raise ApprovalError("take the screenshots first: the screen is approved from what it looks like")
    shots = _screen_shots(index, screen)
    absent = [
        i.state or "default" for i in items
        if not overridden(overrides, i.screen, i.state)
        and not any(s.get("state") == i.state and s.get("reached", True) for s in shots)
    ]
    if absent:
        raise ApprovalError(f"no screenshot of {', '.join(absent)}: retake the screenshots or mark it not needed")
    hashes = _hashes(design, option, version, index, screen)
    data = read(design)
    data.setdefault(option, {})[screen] = {"version": version, "shots": hashes, "at": now_iso()}
    write(design, data)


def reopen(design: Path, option: str, screen: str, reason: str = "reopened by you", version: str = "") -> None:
    data = read(design)
    entry = data.get(option, {}).get(screen)
    if not isinstance(entry, dict) or not entry.get("version"):
        raise ApprovalError(f"{screen} is not approved")
    data[option][screen] = {"reopened": {"version": version or str(entry.get("version")), "reason": reason}, "at": now_iso()}
    write(design, data)


def missing_files(design: Path, option: str) -> list[str]:
    """The approved screens whose approved shot files are gone from disk (Finish needs them for the tickets)."""
    out = []
    for screen, entry in approved(design, option).items():
        base = ds.shots_dir(design, option, str(entry.get("version")))
        if base is None or not entry.get("shots") or any(not (base / k).is_file() for k in entry["shots"]):
            out.append(screen)
    return out


def _compare(design: Path, option: str, entry: dict[str, Any], new_version: str) -> bool:
    """Whether any approved shot of the screen differs from the same shot on the new version."""
    old_base, new_base = ds.shots_dir(design, option, str(entry["version"])), ds.shots_dir(design, option, new_version)
    if old_base is None or new_base is None:
        return True
    return any(png_changed(old_base / k, new_base / k) for k in entry.get("shots", {}))


def compare_after_apply(design: Path, option: str, new_version: str, applied: str) -> list[str]:
    """The new version's shots exist: an approved screen whose shots changed is reopened ("changed by v<n>: <items>"), an
    unchanged one moves its approval to the new version. Returns the reopened screens."""
    index = read_index(design, option, new_version)
    if index.get("status") != "ok":
        return []  # no browser: nothing to compare with, the approvals stay on their version
    data = read(design)
    reopened: list[str] = []
    for screen, entry in approved(design, option).items():
        if str(entry.get("version")) == new_version:
            continue
        if _compare(design, option, entry, new_version):
            data[option][screen] = {
                "reopened": {"version": new_version, "reason": f"changed by {new_version}: {applied}".strip(": ")[:400]},
                "at": now_iso(),
            }
            reopened.append(screen)
        else:
            data[option][screen] = {
                "version": new_version, "shots": _hashes(design, option, new_version, index, screen), "at": now_iso(),
            }
    write(design, data)
    return reopened


async def retake_and_compare(
    key: tuple[str, int, str, str], design: Path, option: str, new_version: str, brief: DesignBrief, applied: str,
) -> list[str]:
    """After an Apply: retake the new version's shots (only when a screen is approved) and compare."""
    if not approved(design, option):
        return []
    SHOTS_ACTIVE.add(key)
    try:
        await take_shots(design, option, new_version, brief)
        return await asyncio.to_thread(compare_after_apply, design, option, new_version, applied)
    finally:
        SHOTS_ACTIVE.discard(key)


# -- the screens list ----------------------------------------------------------------------------------------

def open_items(design: Path, option: str, screen: str) -> list[dict[str, Any]]:
    want = " ".join(screen.lower().split())
    return [
        c for c in dc.items(design, option)
        if c.get("status") in ("proposed", "approved") and " ".join(str(c.get("screen", "")).lower().split()) == want
    ]


def screen_list(
    design: Path, option: str, brief: DesignBrief, index: dict[str, Any], overrides: dict[str, str], reviewed: bool,
) -> list[ScreenStatus]:
    """Every screen of the brief with its status (docs/design-studio.md): approved, not needed (every state overridden),
    has open items (an open item on the list, or reopened by a screenshot diff), or not reviewed."""
    appr, stored = approved(design, option), of_option(design, option)
    by_screen: dict[str, list[Any]] = {}
    for item in plan_shots(brief):
        by_screen.setdefault(item.screen, []).append(item)
    out: list[ScreenStatus] = []
    for screen, items in by_screen.items():
        shots = _screen_shots(index, screen)
        states = [
            ScreenStateShots(
                state=i.state, file=i.file, reached=any(s.get("state") == i.state and s.get("reached", True) for s in shots),
                override=overrides.get(f"{screen}::{i.state}", ""),
            )
            for i in items
        ]
        todo = len(open_items(design, option, screen))
        entry = stored.get(screen, {}) if isinstance(stored.get(screen), dict) else {}
        reason = ""
        if screen in appr:
            status, version = "approved", str(appr[screen]["version"])
        elif all(s.override for s in states):
            status, version = "not needed", ""
            reason = "; ".join(dict.fromkeys(s.override for s in states))
        elif todo or entry.get("reopened"):
            status, version = "has open items", ""
            reopened = entry.get("reopened")
            reason = str(reopened.get("reason", "")) if isinstance(reopened, dict) else ""
        else:
            status, version = "not reviewed", ""
            reason = "reviewed, nothing open: approve it" if reviewed else ""
        out.append(ScreenStatus(
            screen=screen, status=status, reason=reason, version=version, states=states, open_items=todo,  # type: ignore[arg-type]
        ))
    return out
