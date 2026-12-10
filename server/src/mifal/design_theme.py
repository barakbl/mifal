"""The focus view's light / dark switch for the stylesheets of a demo (docs/design-studio.md, "Focus view").

A demo follows `prefers-color-scheme`, which the page that frames it cannot set, and a stylesheet loaded from the server is
unreadable to the demo's own script (the frame is an opaque origin). So the pin script asks for the sheet again with
`?mifal-theme=light|dark`, and the sheet is served with its `prefers-color-scheme` features decided: the wanted scheme
matches always, the other never. Nothing else in the sheet changes, and the demo's CSP does not change.
"""

from __future__ import annotations

import re

THEMES = ("light", "dark")
_FEATURE = re.compile(r"\(\s*prefers-color-scheme\s*:\s*(light|dark)\s*\)", re.I)
_TRUE = "(min-width: 0px)"
_FALSE = "(min-width: 100000px)"


def themed_css(css: str, theme: str) -> str:
    """`css` with every `(prefers-color-scheme: x)` feature replaced by one that is always (x is `theme`) or never true."""
    if theme not in THEMES:
        return css
    return _FEATURE.sub(lambda m: _TRUE if m.group(1).lower() == theme else _FALSE, css)
