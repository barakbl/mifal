"""The changes list of a design (docs/design-studio.md, "The changes list"): one flat list per option, the only place a
change is decided and the only input to Apply.

    design/changes.json   {option: [change, …]}   a change is a `Pin` (schemas/studio.py): `status` proposed | approved |
                                                  applied | rejected | carried, `source` you | chat | ui | ux | brief

Before #610 the file was `pins.json`, `{option: {version: [pin, …]}}`, with the statuses open / proposed / applied /
lost / dismissed / deferred / resolved. A parked design that has only that file is converted when it is first written
(`read` converts in memory, so a finished design is read the same way and never touched). `to_pins` is the way back."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import design_screens as dsc
from .runtime import design_state as ds

#: old pin status → change status
_STATUS = {
    "open": "approved", "proposed": "proposed", "applied": "applied", "dismissed": "rejected", "deferred": "carried",
    "lost": "rejected", "resolved": "rejected", "approved": "approved", "rejected": "rejected", "carried": "carried",
}
_PIN_STATUS = {"approved": "open", "proposed": "proposed", "applied": "applied", "rejected": "dismissed", "carried": "deferred"}
#: statuses of a change that is still to be decided or done (shown on the demo, kept when it is applied)
LIVE = ("proposed", "approved", "carried")


def _convert(pin: dict[str, Any], version: str) -> dict[str, Any]:
    out = {k: v for k, v in pin.items() if k != "repeat_of"}
    old = str(out.get("status", "open"))
    out["status"] = _STATUS.get(old, "approved")
    if old == "lost" and not out.get("reason"):
        out["reason"] = "the target no longer exists"
    if old == "resolved" and not out.get("reason"):
        out["reason"] = "resolved by you"
    out["source"] = "you" if out.get("source", "user") == "user" else out["source"]
    out.setdefault("version", version)
    if old == "applied":
        out.setdefault("applied_in", "")
    return out


def migrate(pins: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """`pins.json` → `changes.json`. A pin an apply carried to the next version is the same change as its original: the
    original is dropped and the copy keeps the version it was raised in."""
    out: dict[str, list[dict[str, Any]]] = {}
    for option, versions in pins.items():
        if not isinstance(versions, dict):
            continue
        copied = {
            str(p["carried_from"]) for items in versions.values() if isinstance(items, list)
            for p in items if isinstance(p, dict) and p.get("carried_from")
        }
        items = out.setdefault(option, [])
        for version, pins_of in versions.items():
            for p in pins_of if isinstance(pins_of, list) else []:
                if not isinstance(p, dict) or f"{version}/{p.get('id')}" in copied:
                    continue
                c = _convert(p, version)
                origin = str(p.get("carried_from") or "")
                if origin:
                    c["version"] = origin.split("/", 1)[0]
                    c.pop("carried_from", None)
                items.append(c)
    return out


def to_pins(changes: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """The downgrade: `changes.json` → the `pins.json` shape the code before #610 reads. Each change goes on the version it
    was raised in; the new fields are kept (an old reader ignores them), the old statuses and sources come back."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for option, items in changes.items():
        for c in items:
            p = {k: v for k, v in c.items() if k not in ("version", "notes", "bumps", "applied_in", "screen", "state", "viewport", "theme", "screen_unknown")}
            p["status"] = _PIN_STATUS.get(str(c.get("status")), "open")
            p["source"] = "user" if c.get("source") in ("you", "chat", "brief") else c.get("source", "user")
            out.setdefault(option, {}).setdefault(str(c.get("version") or "v1"), []).append(p)
    return out


def _read_raw(design: Path) -> dict[str, list[dict[str, Any]]]:
    file = design / ds.CHANGES_JSON
    if file.is_file():
        data = ds.read_json(file, {})
        return {k: [c for c in v if isinstance(c, dict)] for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}
    legacy = ds.read_json(design / ds.PINS_JSON, {})
    return migrate(legacy) if isinstance(legacy, dict) else {}


def read(design: Path) -> dict[str, list[dict[str, Any]]]:
    """`{option: [change, …]}`: from `changes.json`, else (a design older than #610) converted from `pins.json`. The screen
    of every change is the brief's own name (`design_screens`, #1412), however it was written; an open change that matches
    no screen has `screen_unknown`. That is done here, on every read, so an older design needs no rewritten file."""
    data = _read_raw(design)
    dsc.name_screens(design, data)
    return data


def write(design: Path, data: dict[str, list[dict[str, Any]]]) -> None:
    """Saves the list with the screens matched to the brief; `screen_unknown` is computed and never stored."""
    dsc.name_screens(design, data)
    out = {o: [{k: v for k, v in c.items() if k != "screen_unknown"} for c in cs] for o, cs in data.items()}
    ds.write_json(design / ds.CHANGES_JSON, out)


def items(design: Path, option: str) -> list[dict[str, Any]]:
    return read(design).get(option, [])


def next_number(data: dict[str, list[dict[str, Any]]]) -> int:
    top = 0
    for changes in data.values():
        for c in changes:
            cid = str(c.get("id", ""))
            if cid[1:].isdigit():
                top = max(top, int(cid[1:]))
    return top + 1
