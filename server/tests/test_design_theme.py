"""The focus view's theme switch for a demo's linked stylesheets (design_theme.py, served as `?mifal-theme=`)."""

from __future__ import annotations

from mifal.design_theme import themed_css

CSS = "body{background:#fff}@media (prefers-color-scheme: dark){body{background:#111}}@media(prefers-color-scheme:light) and (min-width:600px){p{color:#000}}"


def test_the_wanted_scheme_always_matches_and_the_other_never():
    dark = themed_css(CSS, "dark")
    assert "prefers-color-scheme" not in dark
    assert "@media (min-width: 0px){body{background:#111}}" in dark
    assert "@media(min-width: 100000px) and (min-width:600px)" in dark
    light = themed_css(CSS, "light")
    assert "@media (min-width: 100000px){body{background:#111}}" in light
    assert "@media(min-width: 0px) and (min-width:600px)" in light


def test_a_sheet_is_left_alone_for_no_or_an_unknown_theme():
    assert themed_css(CSS, "") == CSS
    assert themed_css(CSS, "blue") == CSS
    assert themed_css("body{color:red}", "dark") == "body{color:red}"
