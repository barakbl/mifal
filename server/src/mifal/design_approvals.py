"""Approving a screen (docs/design-studio.md, "Approving a screen"): the store, the screen list, and the screenshot diff.

    approvals.json   {option: {screen: {version, shots: {<shot key>: <sha256>}, at}}}: an approved screen is frozen
                     (reviewers skip it, Apply must not change it). After every Apply the approved screens' shots are
                     retaken on the new version and compared with the approved ones: a screen that changed goes back to
                     `has open items` with "changed by v<n>: …" (`reopened: {version, reason}` replaces the approval).

This module is pure on purpose (no import of the builder): the builder and the reviewer call into it."""

from __future__ import annotations

import asyncio
import hashlib
import io
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

from . import design_changes as dc
from . import design_screens as dsc
from .design_shots import plan_shots, read_index, take_shots
from .runtime import design_state as ds
from .runtime.runindex import now_iso
from .schemas import DesignBrief, ScreenStateShots, ScreenStatus

#: (ticket, seq, option, version) whose screenshots are being taken by this process
SHOTS_ACTIVE: set[tuple[str, int, str, str]] = set()
#: the same keys, each with an event that is set when the pass ends: a review that starts meanwhile waits on it
_SHOTS_DONE: dict[tuple[str, int, str, str], asyncio.Event] = {}


def shots_begin(key: tuple[str, int, str, str]) -> None:
    """The shots of `key` are being taken. Idempotent: an Apply's retake nests inside the build's own mark."""
    SHOTS_ACTIVE.add(key)
    _SHOTS_DONE.setdefault(key, asyncio.Event())


def shots_end(key: tuple[str, int, str, str]) -> None:
    """The pass is over (or failed): wake whoever waits. Always call it in a `finally`; idempotent."""
    SHOTS_ACTIVE.discard(key)
    done = _SHOTS_DONE.pop(key, None)
    if done is not None:
        done.set()


async def shots_wait(key: tuple[str, int, str, str]) -> None:
    """Return when no pass is taking the shots of `key` (at once when none is: a test may add to the set by hand)."""
    while (done := _SHOTS_DONE.get(key)) is not None:
        await done.wait()

#: two shots of a screen are the same when at most this share of the pixels differ by more than TOLERANCE per channel
TOLERANCE = 8
MAX_DIFF_SHARE = 0.002


class ApprovalError(ValueError):
    """A screen cannot be approved or reopened (the message says why)."""


# -- the pixel diff ---------------------------------------------------------------------------------------

def png_changed(a: Path, b: Path) -> bool:
    """Whether two screenshots differ: identical bytes are the same; a different size or mode, a file that cannot be
    decoded or a missing file is changed; otherwise changed when more than MAX_DIFF_SHARE of the pixels differ by more
    than TOLERANCE in any channel. Pillow does the decoding and the comparison (the pure-Python one froze the server)."""
    try:
        da, db = a.read_bytes(), b.read_bytes()
    except OSError:
        return True
    if da == db:
        return False
    try:
        with Image.open(io.BytesIO(da)) as ia, Image.open(io.BytesIO(db)) as ib:
            ia.load()
            ib.load()
            if ia.size != ib.size or ia.mode != ib.mode:
                return True
            width, height = ia.size
            bands = ImageChops.difference(ia, ib).split()
            top = bands[0]
            for band in bands[1:]:
                top = ImageChops.lighter(top, band)
            lut = [255 if v > TOLERANCE else 0 for v in range(256)]
            differing = top.point(lut).histogram()[255]
    except Exception:  # not a PNG, truncated, too big (DecompressionBombError): counts as changed
        return True
    return differing > width * height * MAX_DIFF_SHARE


def shot_changed(old_base: Path | None, new_base: Path | None, key: str) -> bool:
    """Whether one shot differs between two versions. A shot of a size that older versions never had (`iphone-open`) has
    nothing to be compared with: it is not a change (#1377)."""
    if old_base is None or new_base is None:
        return True
    if ds.is_optional_shot_key(key) and not (old_base / key).exists():
        return False
    return png_changed(old_base / key, new_base / key)


async def comparable_base(design: Path, option: str, version: str, brief: DesignBrief, scratch: Path) -> Path | None:
    """The folder to compare a baseline version's shots from. A version shot before #1377 has 360 shots of a non-touch
    page, so a comparison with today's touch shots would reopen screens that did not change: that version is shot again
    with today's settings into `scratch` (its demo is still on disk). Returns None to use the version's own folder (it is
    current, or there is no browser)."""
    if read_index(design, option, version).get("touch"):
        return None
    out = scratch / version
    index = await take_shots(design, option, version, brief, out=out)
    return out if index.get("status") == "ok" else None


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
        why = f" ({index['error']})" if index.get("error") else ""
        raise ApprovalError(f"{screen} has no screenshots yet: run the review first, or take the screenshots{why}")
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


def raw_entry(design: Path, option: str, screen: str) -> dict[str, Any] | None:
    """The stored approvals entry of a screen as it is (approved, reopened, or None), to put it back on Undo."""
    got = of_option(design, option).get(screen)
    return dict(got) if isinstance(got, dict) else None


def restore_entry(design: Path, option: str, screen: str, prior: dict[str, Any] | None) -> None:
    """Undo of an approval: the screen is open again, as it was before (a reopened entry back, else none)."""
    if isinstance(prior, dict) and prior.get("version"):
        reopen(design, option, screen)
        return
    data = read(design)
    if isinstance(prior, dict) and prior.get("reopened"):
        data.setdefault(option, {})[screen] = prior
    else:
        data.get(option, {}).pop(screen, None)
    write(design, data)


def missing_files(design: Path, option: str) -> list[str]:
    """The approved screens whose approved shot files are gone from disk (Finish needs them for the tickets)."""
    out = []
    for screen, entry in approved(design, option).items():
        base = ds.shots_dir(design, option, str(entry.get("version")))
        if base is None or not entry.get("shots") or any(not (base / k).is_file() for k in entry["shots"]):
            out.append(screen)
    return out


def _compare(
    design: Path, option: str, entry: dict[str, Any], new_version: str, bases: dict[str, Path] | None = None,
) -> bool:
    """Whether any approved shot of the screen differs from the same shot on the new version. `bases` maps a version to
    the folder to compare from instead of its own (see `comparable_base`)."""
    version = str(entry["version"])
    old_base = (bases or {}).get(version) or ds.shots_dir(design, option, version)
    new_base = ds.shots_dir(design, option, new_version)
    if old_base is None or new_base is None:
        return True
    return any(shot_changed(old_base, new_base, k) for k in entry.get("shots", {}))


def compare_after_apply(
    design: Path, option: str, new_version: str, applied: str, bases: dict[str, Path] | None = None,
) -> list[str]:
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
        if _compare(design, option, entry, new_version, bases):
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
    shots_begin(key)
    try:
        await take_shots(design, option, new_version, brief)
        with tempfile.TemporaryDirectory(prefix="mifal-design-base-") as tmp:
            bases: dict[str, Path] = {}
            for old in dict.fromkeys(str(e.get("version")) for e in approved(design, option).values()):
                if old == new_version:
                    continue
                base = await comparable_base(design, option, old, brief, Path(tmp))
                if base is not None:
                    bases[old] = base
            return await asyncio.to_thread(compare_after_apply, design, option, new_version, applied, bases)
    finally:
        shots_end(key)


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
    unknown = any(dsc.is_unknown(c) for c in dc.items(design, option))  # a change on no known screen is open for the whole design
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
            reason = "reviewed, nothing open: approve it" if reviewed and not unknown else ""
        out.append(ScreenStatus(
            screen=screen, status=status, reason=reason, version=version, states=states, open_items=todo,  # type: ignore[arg-type]
            approved_items=sum(1 for c in open_items(design, option, screen) if c.get("status") == "approved"),
        ))
    return out
