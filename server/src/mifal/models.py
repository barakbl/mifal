"""The one list of Claude models mifal knows (issue #1349).

`models.json` holds, per family: the current id, the label, the price and the older ids mifal still accepts. The
server, the seeds' guard test and the web page (`web/src/lib/models.json`, kept equal by a test) read it. The next
model is a change in that file only. Haiku is listed so its id is not written elsewhere; mifal does not move it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_DATA: dict[str, Any] = json.loads(Path(__file__).with_name("models.json").read_text(encoding="utf-8"))
FAMILIES: dict[str, dict[str, Any]] = _DATA["families"]
#: the effort every agent step sends when nothing sets one (Sonnet 5.6's API default is `medium`, 5.5's was `high`)
DEFAULT_EFFORT: str = _DATA["default_effort"]
#: the families an owner can pick for a Coder and that mifal moves between versions
MOVABLE: tuple[str, ...] = ("sonnet", "opus")


def current_id(fam: str) -> str:
    return FAMILIES[fam]["current"]


SONNET = current_id("sonnet")
OPUS = current_id("opus")
HAIKU = current_id("haiku")


def older_ids(fam: str) -> tuple[str, ...]:
    return tuple(FAMILIES[fam]["older"])


def known_ids() -> list[str]:
    """Every id mifal accepts, current first."""
    return [i for f in FAMILIES.values() for i in (f["current"], *f["older"])]


def family_of(model: str | None) -> str | None:
    """The family (`sonnet`, `opus`, `haiku`) of a model id or family name; None for anything else (Fable, custom)."""
    m = (model or "").strip().lower()
    for fam in FAMILIES:
        if m == fam or fam in m.split("-"):
            return fam
    return None


def label_of(model: str | None) -> str:
    """"Sonnet 5.5" for a known id, the raw id otherwise."""
    m = (model or "").strip()
    for f in FAMILIES.values():
        if m == f["current"] or m in f["older"]:
            return str(f["short"] if m == f["current"] else _short_of_older(f, m))
    return m


def _short_of_older(f: dict[str, Any], model: str) -> str:
    # "claude-sonnet-5-5" -> "Sonnet 5.5"
    parts = model.removeprefix("claude-").split("-")
    return f"{parts[0].capitalize()} {'.'.join(parts[1:])}"


def is_older(model: str | None) -> str | None:
    """The family when `model` is an older id of a movable family (the ones the Move button moves), else None."""
    m = (model or "").strip()
    for fam in MOVABLE:
        if m in FAMILIES[fam]["older"]:
            return fam
    return None


def price_ratio() -> dict[str, float]:
    """Output price of each family relative to Sonnet (Opus is 2x)."""
    base = FAMILIES["sonnet"]["price_out"]
    return {f: FAMILIES[f]["price_out"] / base for f in MOVABLE}


def turn_usd(model: str | None, tokens: dict[str, int]) -> float:
    """What one turn costs by the prices of `models.json` (dollars per million tokens): input, cache read at a tenth of the input
    price, cache write at 1.25 times it, and output. A model that is not a known family is priced as Opus, so the estimate is never
    too low. It is an estimate: the agent's own total replaces it when the agent says one."""
    fam = family_of(model) or "opus"
    price_in, price_out = float(FAMILIES[fam]["price_in"]), float(FAMILIES[fam]["price_out"])
    return (
        tokens.get("input", 0) * price_in + tokens.get("cache_read", 0) * price_in * 0.1
        + tokens.get("cache_write", 0) * price_in * 1.25 + tokens.get("output", 0) * price_out
    ) / 1_000_000
