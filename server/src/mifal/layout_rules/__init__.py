"""The phone audit's layout rules and the phone sizes, in one place (#1377).

`rules.mjs` holds the in-page rules (`off-center`, `overlap`, `popup-outside`, `safe-area`) that the Playwright audit
(web/e2e/phone-audit-rules.ts) imports and Design Studio runs in its own browser. `sizes.json` holds the iPhone Duo
sizes. A test fails when the audit's or the studio's sizes differ from the file.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_HERE = Path(__file__).parent


@lru_cache(maxsize=1)
def sizes() -> dict[str, tuple[int, int]]:
    """`{name: (width, height)}` of the iPhone sizes (closed, open, open turned)."""
    raw = json.loads((_HERE / "sizes.json").read_text(encoding="utf-8"))
    return {name: (int(v["width"]), int(v["height"])) for name, v in raw.items()}


@lru_cache(maxsize=1)
def rules_source() -> str:
    """The JS module without its `export` keywords: statements that define the rules, to run in a page."""
    text = (_HERE / "rules.mjs").read_text(encoding="utf-8")
    return re.sub(r"^export ", "", text, flags=re.MULTILINE)


def page_function(name: str) -> str:
    """A JS expression for `page.evaluate`: it evaluates to the function `name` with its rules around it."""
    if name not in ("measureLayout", "measurePopups"):
        raise ValueError(f"unknown rule function {name!r}")
    return f"(() => {{\n{rules_source()}\nreturn {name}\n}})()"


def selectors() -> tuple[str, str]:
    """`(CONTROL_SELECTOR, POPUP_SELECTOR)` as the JS module defines them."""
    src = rules_source()
    found = []
    for const in ("CONTROL_SELECTOR", "POPUP_SELECTOR"):
        m = re.search(rf"^const {const} = '(.*)'$", src, flags=re.MULTILINE)
        if not m:
            raise RuntimeError(f"{const} not found in rules.mjs")
        found.append(m.group(1))
    return found[0], found[1]


def layout_allow() -> list[str]:
    """The `allow` selectors the layout rules get (`LAYOUT_ALLOW` of rules.mjs): the audit passes the same one first."""
    m = re.search(r"^const LAYOUT_ALLOW = '(.*)'$", rules_source(), flags=re.MULTILINE)
    if not m:
        raise RuntimeError("LAYOUT_ALLOW not found in rules.mjs")
    return [m.group(1)]
