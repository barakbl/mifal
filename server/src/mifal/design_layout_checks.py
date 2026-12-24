"""Layout checks of a page without a model (#1377): `off-center`, `overlap` and `popup-outside`.

The rules are the phone audit's (`layout_rules/rules.mjs`, docs/phone-audit.md): the same code runs in the page, with the
same meaning and limits. They look at a touch phone (a coarse pointer makes the controls 44 px tall) at 360 px and at an
open iPhone (951 x 669). The demo's facts (`design_facts`) and the acceptance walk of the built app both call
`check_page`; a `Collector` keeps one finding per rule and element, naming the first place it was found."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from . import layout_rules

log = logging.getLogger("mifal.design")

#: the rules reported (the audit's `sideways-scroll`, `touch-target`... are not part of a design check)
RULES = ("off-center", "overlap", "popup-outside")
#: the sizes checked: the touch phone sizes of the shots (`design_state.TOUCH_VIEWPORTS`)
SIZES = ("360", "iphone-open")
#: what opens a menu, a select or a popover
TRIGGER_SELECTOR = '[aria-haspopup]:not([aria-haspopup="false"]), [aria-expanded="false"], summary'
MAX_TRIGGERS = 6
MAX_FINDINGS = 25
PAGE_DEADLINE_S = 20.0
SETTLE_MS = 120

_TRIGGERS_JS = """([sel, max]) => {
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || cs.visibility === 'hidden' || cs.display === 'none' || el.disabled) continue;
    if (el.closest('[inert], [data-mifal-scaffold], #state-switcher, .state-switcher, [data-state-switcher]')) continue;
    if (el.tagName === 'A' && el.getAttribute('href') && !el.getAttribute('href').startsWith('#')) continue;
    el.setAttribute('data-mifal-trigger', String(out.length));
    out.push((el.getAttribute('aria-label') || el.textContent || el.tagName).trim().replace(/\\s+/g, ' ').slice(0, 30));
    if (out.length >= max) break;
  }
  return out;
}"""


#: the signature of a popup: what a click can change in it (display, visibility, opacity up the tree, transform, size, and the
#: place of an absolute or fixed one). A static popup pushed down by another element keeps its signature.
_SIGNATURE_FN = """const sig = (el) => {
  const cs = getComputedStyle(el);
  let op = 1;
  for (let p = el; p; p = p.parentElement) op *= parseFloat(getComputedStyle(p).opacity || '1');
  const pos = cs.position === 'absolute' || cs.position === 'fixed' ? el.offsetLeft + ',' + el.offsetTop : '';
  return [cs.display, cs.visibility, op.toFixed(2), cs.transform, el.offsetWidth, el.offsetHeight, pos].join('|');
};"""

_MARK_JS = "(sel) => {" + _SIGNATURE_FN + """
  for (const el of document.querySelectorAll('[data-mifal-seen]')) el.removeAttribute('data-mifal-seen');
  for (const el of document.querySelectorAll(sel)) el.setAttribute('data-mifal-before', sig(el));
}"""

#: after the click: a popup whose signature is the same as before is not the trigger's, so it gets the `seen` mark
_UNMARK_JS = "(sel) => {" + _SIGNATURE_FN + """
  for (const el of document.querySelectorAll(sel)) {
    if (el.getAttribute('data-mifal-before') === sig(el)) el.setAttribute('data-mifal-seen', '1');
  }
}"""

#: wait until the boxes of the popups have not moved for 3 frames (a popup that slides in is measured where it stops)
_STABLE_JS = """(sel) => new Promise((done) => {
  const snap = () => [...document.querySelectorAll(sel)].map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].join(','); }).join('|');
  let last = snap(), still = 0, frames = 0;
  const tick = () => {
    const now = snap();
    still = now === last ? still + 1 : 0;
    last = now;
    if (still >= 3 || ++frames >= 40) return done(true);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})"""


async def _popups(page: Any, found: list[dict[str, Any]]) -> None:
    """Click up to MAX_TRIGGERS menu triggers one by one and add the popups that open off the screen to `found`. A popup the click did
    not change (same display, opacity, transform, size and place) is not the trigger's: it is left out."""
    popup_sel = layout_rules.selectors()[1]
    new_only = ", ".join(f"{part}:not([data-mifal-seen])" for part in popup_sel.split(", "))
    measure = layout_rules.page_function("measurePopups")
    labels = await page.evaluate(_TRIGGERS_JS, [TRIGGER_SELECTOR, MAX_TRIGGERS])
    url = page.url
    for i, label in enumerate(labels):
        trigger = page.locator(f'[data-mifal-trigger="{i}"]')
        try:
            await page.evaluate(_MARK_JS, popup_sel)
            await trigger.click(timeout=2000)
            await page.wait_for_timeout(SETTLE_MS)
            await page.evaluate(_STABLE_JS, popup_sel)
            await page.evaluate(_UNMARK_JS, popup_sel)
            found += await page.evaluate(measure, [new_only, label])
            if page.url != url:
                break  # the click left the page: nothing more to look at
            await page.keyboard.press("Escape")
            if await trigger.get_attribute("aria-expanded") == "true" or await trigger.evaluate("e => e.tagName === 'SUMMARY' && e.parentElement.open"):
                await trigger.click(timeout=2000)  # close it again so the next popup is alone on the page
        except Exception as exc:  # noqa: BLE001 - a trigger that cannot be clicked is not a finding
            log.info("layout check: trigger %r not clicked: %s", label, exc)


async def check_page(page: Any) -> list[dict[str, Any]]:
    """The findings of the page as it is open now: `[{rule, element, detail}]`. The page is changed (menus are opened).
    The rules get the audit's `allow` list (`LAYOUT_ALLOW`). When the popups run out of time, the rest is still reported."""
    control_sel, _ = layout_rules.selectors()
    measured = await page.evaluate(layout_rules.page_function("measureLayout"), [layout_rules.layout_allow(), control_sel])
    found = [m for m in measured if m.get("rule") in ("off-center", "overlap")]
    try:
        await asyncio.wait_for(_popups(page, found), timeout=PAGE_DEADLINE_S)
    except (asyncio.TimeoutError, TimeoutError):
        log.info("layout check: popups ran out of time: the findings so far are kept")
    return [
        {"rule": m["rule"], "element": str(m.get("key", "")), "detail": str(m.get("detail", ""))}
        for m in found if m.get("rule") in RULES and m.get("key") != "more"
    ]


@dataclass
class Collector:
    """One finding per rule and element: the first place it was found names screen, state and size."""

    found: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)

    def add(self, screen: str, state: str, size: str, items: list[dict[str, Any]]) -> None:
        for m in items:
            key = (m["rule"], m["element"])
            old = self.found.get(key)
            # pages are checked in parallel: the first place is the first in the order of SIZES, whichever finished first
            if old is None or SIZES.index(size) < SIZES.index(old["size"]):
                self.found[key] = {
                    "rule": m["rule"], "screen": screen, "state": state, "size": size, "element": m["element"], "detail": m["detail"],
                }

    def findings(self) -> list[dict[str, str]]:
        return list(self.found.values())[:MAX_FINDINGS]


def describe(check: dict[str, Any]) -> str:
    """One line for a person: rule, where (screen · state, size) and what."""
    where = str(check.get("screen", "")) + (f" · {check['state']}" if check.get("state") else "")
    return f"{check.get('rule')} on {where} at {check.get('size')}: {check.get('detail')}"
