"""Merge two versions of a note field by field (docs/brain.md, "When both branches changed a note").

mifal writes small stamps to a merged note (`verified`, `last_confirmed`, a new sighting) while the same note may wait
with an edit on the pending branch. For git two changed lines next to each other are a conflict, although nobody
disagrees. `merge_note` compares the frontmatter by key and answers only when no key and no sentence was changed in two
ways; anything else is for a person.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

#: days: the later one is right, both sides looked at the note
_DATES = frozenset({"verified", "updated"})
#: one sighting: the day, and the commit it was seen at
_CONFIRMED = ("last_confirmed", "confirmed_commit")
#: what mifal stamps on a note without changing what it says
STAMPS = frozenset({"verified", *_CONFIRMED, "runs", "restated_runs"})

_GONE = object()


class _Clash(Exception):
    pass


def _day(value: Any) -> str:
    return "" if value is _GONE or value is None else str(value)[:10]


def _list(base: Any, ours: Any, theirs: Any) -> list[Any]:
    """Both sides' additions and removals, in our order."""
    old = base if isinstance(base, list) else []
    dropped = [x for x in old if x not in ours or x not in theirs]
    out: list[Any] = []
    for x in [*ours, *theirs]:
        if x not in dropped and x not in out:
            out.append(x)
    return out


def _value(key: str, base: Any, ours: Any, theirs: Any) -> Any:
    if ours == theirs or theirs == base:
        return ours
    if ours == base:
        return theirs
    if key in _DATES and _day(ours) and _day(theirs):
        return max(ours, theirs, key=_day)
    if isinstance(ours, list) and isinstance(theirs, list):
        return _list(base, ours, theirs)
    if key == "runs" and all(type(x) is int for x in (ours, theirs)):
        start = base if type(base) is int else 1  # a note without `runs` was seen once
        return max(ours, theirs, ours + theirs - start)
    raise _Clash(key)


def merge_meta(base: dict[str, Any], ours: dict[str, Any], theirs: dict[str, Any]) -> dict[str, Any] | None:
    """The three-way merge of a note's frontmatter, in our key order; None when one key was changed in two ways."""
    out: dict[str, Any] = {}
    # the day and the commit are one fact: when both sides changed them, both come from the side that looked last
    later = theirs if _day(theirs.get(_CONFIRMED[0])) > _day(ours.get(_CONFIRMED[0])) else ours
    try:
        for key in dict.fromkeys([*ours, *theirs]):
            old, mine, other = base.get(key, _GONE), ours.get(key, _GONE), theirs.get(key, _GONE)
            both = mine not in (old, other) and other != old
            value = later.get(key, _GONE) if key in _CONFIRMED and both else _value(key, old, mine, other)
            if value is not _GONE:
                out[key] = value
    except _Clash:
        return None
    return out


def merge_note(
    base: str, ours: str, theirs: str, merge_text: Callable[[str, str, str], str | None],
) -> str | None:
    """The note with both sides' changes; None when they disagree. `merge_text(base, ours, theirs)` merges the text
    under the frontmatter and answers None on a conflict."""
    from .brain import make_note, split_frontmatter

    (meta0, body0), (meta1, body1), (meta2, body2) = (split_frontmatter(t) for t in (base, ours, theirs))
    if not (meta0 and meta1 and meta2):
        return None  # no frontmatter, or one that does not parse
    meta = merge_meta(meta0, meta1, meta2)
    if meta is None:
        return None
    b0, b1, b2 = (b.strip() + "\n" for b in (body0, body1, body2))
    body = b1 if b2 in (b0, b1) else b2 if b1 == b0 else merge_text(b0, b1, b2)
    return None if body is None else make_note(meta, body)


def only_stamped(base: str, changed: str) -> bool:
    """`changed` says the same as `base`: only stamps differ. The other side may delete or move such a note."""
    from .brain import split_frontmatter

    (meta0, body0), (meta1, body1) = split_frontmatter(base), split_frontmatter(changed)
    keys = {k for k in {*meta0, *meta1} if meta0.get(k, _GONE) != meta1.get(k, _GONE)}
    return bool(meta0 and meta1) and keys <= STAMPS and body0.strip() == body1.strip()
