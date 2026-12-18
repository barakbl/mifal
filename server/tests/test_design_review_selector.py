"""The review bar's selector builder (seeds/design-kit/review.js) and the studio's subset (design_selector.py) agree.

The same fixed examples are checked by web/src/lib/reviewSelector.test.ts (the builder produces exactly these strings)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mifal.design_selector import parse_selector, selector_matches

FIXTURE = json.loads((Path(__file__).parent / "data" / "review_selectors.json").read_text(encoding="utf-8"))
PAGE = f"<html><body>{FIXTURE['html']}</body></html>"
SELECTORS = [e["selector"] for e in FIXTURE["examples"]]


@pytest.mark.parametrize("selector", SELECTORS)
def test_the_builders_selector_is_in_the_studios_subset_and_found(selector: str) -> None:
    assert parse_selector(selector) is not None
    assert selector_matches(PAGE, selector)


def test_a_selector_outside_the_subset_is_rejected() -> None:
    assert parse_selector("div > *") is None
    assert not selector_matches(PAGE, "#app > ul.list:nth-of-type(9)")
