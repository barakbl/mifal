"""Which screen of the brief a change is about (docs/design-studio.md, "The changes list"): a reviewer writes
`experiment-running`, the brief says "Experiment running". The matcher turns the first into the second so that every
question of the studio ("which changes belong to this screen?") is asked of the brief's own names.

Pure on purpose: no import of the builder, the approvals or the reviewer; they all call into it. `design_changes` runs
`name_screens` on every read and write of the changes list, so a change reaches any consumer with the right name, however it
got there (a review, the chat, an imported review, an older design's file)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from .design_brief import parse_brief_markdown
from .design_shots import slug
from .runtime import design_state as ds

#: the statuses of a change that is still open: only these can be "not on a known screen" (a decided change is history)
OPEN = ("proposed", "approved")
#: what `slug` returns for a name with no Latin letter or digit: every such name would match every other
_NO_SLUG = "x"


def _loose(name: str) -> str:
    """Lower case, with spaces and hyphens removed."""
    return re.sub(r"[\s-]+", "", name.lower())


def _tiers(name: str) -> tuple[str, str, str]:
    return name, _loose(name), slug(name)


def match_name(names: Iterable[str], written: str) -> str | None:
    """The one of `names` that `written` means, or None when none or two do. Three tiers, each needing a unique hit: the exact
    name; the name without case, spaces and hyphens; the `data-screen` value (`design_shots.slug`, cut at 40 characters).
    Two names in a tier are never guessed between, and a tier is not tried after an ambiguous one."""
    options = list(dict.fromkeys(n for n in names if n))
    text = written.strip()
    if not text or not options:
        return None
    exact = [n for n in options if n == text]
    if exact:
        return exact[0]
    for tier in (1, 2):
        want = _tiers(text)[tier]
        if not want or (tier == 2 and want == _NO_SLUG):
            continue
        hits = [n for n in options if _tiers(n)[tier] == want]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return None
    return None


@lru_cache(maxsize=8)
def _parse(text: str) -> dict[str, tuple[str, ...]]:
    """`{screen: (state, …)}` of a brief's Markdown, in brief order."""
    brief = parse_brief_markdown(text)
    return {s.name: tuple(s.states) for s in brief.screens}


def brief_screens(design: Path) -> dict[str, tuple[str, ...]]:
    """The screens of the design's brief with their states; empty when there is no brief or it names no screen."""
    try:
        text = (design / ds.BRIEF_MD).read_text(encoding="utf-8")
    except OSError:
        return {}
    return _parse(text)


def resolve(
    screens: dict[str, tuple[str, ...]], extra: Iterable[str], screen: str, state: str = "",
) -> tuple[str, str, bool]:
    """`(screen, state, known)` for a change about `screen` / `state`. `screens` is the brief's; `extra` are names that are not
    in it any more but still mean something (an approved screen that was renamed afterwards). An empty screen is the whole
    page: known. A screen that matches nothing, or two, keeps its text and is not known."""
    written = screen.strip()
    if not written:
        return screen, state, True
    if not screens:  # no brief to match against: nothing is known to be wrong
        return screen, state, True
    hit = match_name(screens, written)
    if hit is None:
        other = match_name(extra, written)
        return (other, state, True) if other is not None else (screen, state, False)
    got = match_name(screens[hit], state) if state.strip() else None
    return hit, got if got is not None else state, True


def _approved_names(design: Path, option: str) -> list[str]:
    data = ds.read_json(design / ds.APPROVALS_JSON, {})
    mine = data.get(option, {}) if isinstance(data, dict) else {}
    return [str(k) for k in mine] if isinstance(mine, dict) else []


def _snapshot_names(design: Path, option: str) -> list[str]:
    """The screen names of the brief the option's latest version was made from: the cards, approvals and reviews use it, and it
    differs from `brief.md` while a screen was renamed or removed and no Apply has run yet."""
    versions = next((o["versions"] for o in ds.list_options(design) if o["id"] == option), [])
    nums = [int(v[1:]) for v in versions if isinstance(v, str) and v[1:].isdigit()]
    if not nums:
        return []
    snap = ds.brief_snapshot_file(design, option, f"v{max(nums)}")
    try:
        text = snap.read_text(encoding="utf-8") if snap is not None else ""
    except OSError:
        return []
    return list(_parse(text)) if text else []


def known_names(design: Path, option: str) -> list[str]:
    """The screen names a change of `option` may be about: the brief's, then those of the latest version's brief snapshot."""
    return list(dict.fromkeys([*brief_screens(design), *_snapshot_names(design, option)]))


def name_screens(design: Path, data: dict[str, list[dict[str, Any]]]) -> None:
    """In place: the `screen` (and `state`) of every change becomes the brief's own name. An open change whose screen matches
    nothing keeps its text and gets `screen_unknown` (a computed flag: `design_changes.write` never stores it)."""
    screens = brief_screens(design)
    if not screens:
        for items in data.values():
            for c in items:
                c.pop("screen_unknown", None)
        return
    for option, items in data.items():
        extra = [*_approved_names(design, option), *_snapshot_names(design, option)]
        for c in items:
            c.pop("screen_unknown", None)
            screen, state = str(c.get("screen") or ""), str(c.get("state") or "")
            if not screen.strip():
                continue
            name, st, known = resolve(screens, extra, screen, state)
            c["screen"], c["state"] = name, st
            if not known and c.get("status") in OPEN:
                c["screen_unknown"] = True


def is_unknown(change: dict[str, Any]) -> bool:
    """An open change that is not on a known screen (set by `name_screens` when the list was read)."""
    return bool(change.get("screen_unknown")) and change.get("status") in OPEN
