"""The Layout of a ticket against the facts of the demo, without a model (#1303).

`design_facts` reads what is visible in every screen, state and size. A Layout entry that leaves out a column, a tab or
a side pane that the demo shows, or that names a modal, drawer, sheet or popover where the demo has no dialog (or the
other way round), is a problem; Finish names it and refuses until the text is right or the owner writes a reason."""

from __future__ import annotations

import re
from typing import Any

from .design_brief import surfaces_named, without_negated_surfaces

SURFACES = ("modal", "drawer", "sheet", "popover")
_PANE_WORDS = re.compile(r"\b(side ?pane|side ?bar|sidebar|beside|aside|side|pane|rail|split|two[- ]pane|right|left)\b", re.I)
_DIALOG_WORDS = re.compile(r"\b(dialog|modal|drawer|sheet|popover|overlay|lightbox|dialogue)\b", re.I)


def _cells(facts: dict[str, Any], screen: str) -> list[dict[str, Any]]:
    states = (facts.get("screens", {}).get(screen) or {}).get("states", {})
    return [states[s] for s in states if isinstance(states[s], dict)]


def _mentions(text: str, name: str) -> bool:
    words = [w for w in re.split(r"\W+", name.lower()) if w]
    return bool(words) and re.search(r"(?<!\w)" + r"\W+".join(map(re.escape, words)) + r"(?!\w)", text.lower()) is not None


_NAV_WORDS = re.compile(r"\b(side ?bar|side ?nav\w*|navigation|nav|rail|menu)\b", re.I)
_ENTRY_KEYS = ("surface", "desktop", "phone", "look", "interactions")


def _pane_key(p: dict[str, Any]) -> tuple[str, str]:
    """A pane is told apart by its side and its label without digits (a counter differs from screen to screen)."""
    return (str(p.get("side", "")), re.sub(r"\d+", "", str(p.get("label", ""))).strip().lower())


def _parts(facts: dict[str, Any], screen: str) -> tuple[set[str], set[tuple[str, str]]]:
    """(tab names, pane keys) visible anywhere on `screen`. Columns are content, never the frame."""
    names: set[str] = set()
    panes: set[tuple[str, str]] = set()
    for st in _cells(facts, screen):
        for vp in st.values():
            if isinstance(vp, dict):
                names.update(vp.get("tabs", []))
        panes.update(_pane_key(p) for p in (st.get("desktop") or {}).get("panes", []))
    return names, panes


def frame_parts(facts: dict[str, Any], entries: list[tuple[str, dict[str, str]]]) -> dict[str, Any]:
    """What the shared frame is (#1503): the tabs, columns and panes (`{"names": set, "panes": set}`) that count as part of
    it, given `entries`, the `(screen, Layout entry)` of the ticket(s) that build the frame. A part counts only when it is
    visible on a screen a frame ticket owns, visible on more than half of the screens of the facts, and the frame's Layout
    describes it: a tab by name, a left pane by a navigation word (sidebar, rail, menu...), any pane by its label."""
    screens = list((facts.get("screens") or {}).keys())
    out: dict[str, Any] = {"names": set(), "panes": set()}
    if not screens or not entries:
        return out
    text = " ".join(e.get(k, "") for _, e in entries for k in _ENTRY_KEYS)
    per = {s: _parts(facts, s) for s in screens}
    mine = [per[s] for s, _ in entries if s in per]
    half = len(screens) / 2
    for name in {n for names, _ in mine for n in names}:
        if sum(1 for names, _ in per.values() if name in names) > half and _mentions(text, name):
            out["names"].add(name)
    for key in {k for _, panes in mine for k in panes}:
        if sum(1 for _, panes in per.values() if key in panes) > half and (
            (key[0] == "left" and _NAV_WORDS.search(text)) or (key[1] and _mentions(text, key[1]))
        ):
            out["panes"].add(key)
    return out


def screen_problems(
    facts: dict[str, Any], screen: str, entry: dict[str, str], frame: dict[str, Any] | None = None,
) -> list[str]:
    """What the Layout `entry` of `screen` gets wrong against the facts. [] for a screen the facts do not know. `frame`
    (`frame_parts`): the parts the shared frame ticket describes are not reported here."""
    states = _cells(facts, screen)
    if not states:
        return []
    frame_names: set[str] = (frame or {}).get("names", set())
    frame_panes: set[tuple[str, str]] = (frame or {}).get("panes", set())
    text = " ".join(entry.get(k, "") for k in ("surface", "desktop", "phone", "look", "interactions"))
    out: list[str] = []
    # columns and tabs: named when they are there in more than one state (or the screen has one state). A phone folds the
    # columns into tabs: one name is one heading. The screen that is itself a tab (`Grill me`) owes the other tabs nothing.
    kinds: dict[str, str] = {}
    count: dict[str, int] = {}
    for st in states:
        here: set[str] = set()
        for vp in st.values():
            if isinstance(vp, dict):
                for key, kind in (("tabs", "tab"), ("columns", "column")):
                    for n in vp.get(key, []):
                        here.add(n)
                        kinds[n] = "column" if kinds.get(n) == "column" else kind
        for n in here:
            count[n] = count.get(n, 0) + 1
    need = 1 if len(states) == 1 else 2
    itself = {n for n, k in kinds.items() if k == "tab" and _mentions(screen, n)}
    for kind in ("column", "tab"):
        missing = [
            n for n in kinds
            if kinds[n] == kind and count[n] >= need and not (kind == "tab" and n in frame_names) and not _mentions(text, n)
            and not (itself and kind == "tab")
        ]
        if missing:
            out.append(f"{screen!r}: the Layout leaves out the {kind}{'s' if len(missing) > 1 else ''} {', '.join(missing)} that the demo shows")

    def own_panes(st: dict[str, Any]) -> list[dict[str, Any]]:
        return [p for p in (st.get("desktop") or {}).get("panes", []) if _pane_key(p) not in frame_panes]

    has_pane = sum(1 for st in states if isinstance(st.get("desktop"), dict) and own_panes(st))
    if has_pane >= need and not _PANE_WORDS.search(text):
        sides = sorted({p.get("side", "") for st in states for p in own_panes(st)} - {""})
        out.append(f"{screen!r}: the Layout leaves out the {'/'.join(sides) or 'side'} pane that the demo shows beside the main part")
    # the surface
    dialogs = [bool(vp.get("dialogs")) for st in states for vp in st.values() if isinstance(vp, dict)]
    named = surfaces_named(" ".join(entry.get(k, "") for k in ("surface", "desktop", "phone"))) & set(SURFACES)
    if named and not any(dialogs):
        out.append(
            f"{screen!r}: the Layout says {'/'.join(sorted(named))} but the demo has no dialog in any state of the screen: "
            "it is part of the page"
        )
    elif dialogs and all(dialogs) and not named and not _DIALOG_WORDS.search(without_negated_surfaces(text)):
        out.append(f"{screen!r}: the demo shows a dialog in every state of the screen but the Layout says nothing of it")
    return out
