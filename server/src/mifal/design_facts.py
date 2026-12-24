"""Facts read from a demo without a model (#1303): for every screen, state and size, what is visible: the column
headings, the tabs, the side panes, the dialogs (with place and size) and how many things can be dragged.

They are saved as `layout.json` in the design folder. `design_layout_check` compares them with the Layout of the
tickets; the split job gets them in its prompt. A design from before this file has none: everything still works,
without the comparison."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .design_brief import DesignBrief
from .runtime import design_state as ds
from .design_layout_checks import SIZES as CHECK_SIZES, Collector, check_page
from .design_shots import (
    ORIGIN, PHONE_VIEWPORT_JS, ChromiumMissing, PAGE_TIMEOUT_MS, SCAFFOLD_CSS, ShotItem, all_shot_items, context_options, demo_router,
    launched_browser,
)

log = logging.getLogger("mifal.design")

LAYOUT_JSON = "layout.json"
#: the two sizes of a design (the shots use the same two)
VIEWPORTS: dict[str, dict[str, int]] = {"desktop": {"width": 1280, "height": 800}, "phone": {"width": 360, "height": 780}}
PARALLEL = 8
DEADLINE_S = 120.0
#: the layout checks (#1377) have a deadline of their own: when they run out, the other facts are kept
CHECKS_DEADLINE_S = 90.0

_PROBE_JS = """() => {
  const skip = '[data-mifal-scaffold],.switcher__panel,#state-switcher';
  const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.closest(skip); };
  const text = (e) => (e.getAttribute('aria-label') || e.innerText || e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
  const uniq = (xs) => [...new Set(xs.filter(Boolean))];
  const vw = innerWidth, vh = innerHeight;
  // tabs
  const tabs = uniq([...document.querySelectorAll('[role="tab"], [role="tablist"] > *, [class*="tabs"] > button, [class*="tabs"] > a')]
    .filter(shown).map(text));
  // columns: three or more siblings side by side, each with a heading of its own
  const columns = [];
  for (const p of document.querySelectorAll('*')) {
    if (!shown(p)) continue;
    const kids = [...p.children].filter(shown);
    if (kids.length < 3) continue;
    const rects = kids.map((k) => k.getBoundingClientRect());
    const top = rects[0].top;
    if (!rects.every((r, i) => Math.abs(r.top - top) < 6 && (i === 0 || r.left > rects[i - 1].left + 20))) continue;
    const heads = kids.map((k) => { const h = k.querySelector('h1,h2,h3,h4,h5,h6,[class*="title"],[class*="heading"],[class*="head"]'); return h ? text(h) : ''; });
    if (heads.filter(Boolean).length >= 3 && !p.matches('[role="tablist"]')) columns.push(...heads);
  }
  // side panes: an aside or a pane that takes a part of the width, at one edge
  const panes = [];
  for (const e of document.querySelectorAll('aside, [role="complementary"], [class*="pane"], [class*="sidebar"], [class*="side-"]')) {
    if (!shown(e)) continue;
    const r = e.getBoundingClientRect();
    if (r.width > vw * 0.7 || r.height < 80) continue;
    const head = e.querySelector('h1,h2,h3,h4,[class*="title"]');
    panes.push({ side: r.left + r.width / 2 > vw / 2 ? 'right' : 'left', width: Math.round(r.width), label: head ? text(head) : text(e).slice(0, 30) });
  }
  // dialogs
  const dialogs = [];
  for (const e of document.querySelectorAll('dialog, [role="dialog"], [role="alertdialog"], [aria-modal="true"], [class*="modal"], [class*="drawer"], [class*="sheet"], [class*="popover"], [class*="overlay"]')) {
    if (!shown(e)) continue;
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const floating = ['fixed', 'absolute'].includes(s.position) || e.tagName === 'DIALOG';
    if (!floating || (r.width >= vw * 0.98 && r.height >= vh * 0.98 && !e.matches('dialog,[role="dialog"],[aria-modal="true"]'))) continue;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    const place = r.width >= vw * 0.9 && cy > vh * 0.6 ? 'bottom' : cx < vw * 0.3 ? 'left' : cx > vw * 0.7 ? 'right' : 'center';
    dialogs.push({ place, width: Math.round(r.width), height: Math.round(r.height), label: text(e).slice(0, 40) });
  }
  // what can be dragged
  const draggable = [...document.querySelectorAll('[draggable="true"]')].filter(shown).length;
  return { columns: uniq(columns), tabs, panes, dialogs, draggable };
}"""


#: (design dir, option, version, brief) -> the facts; tests swap it for a function that needs no browser
Extractor = Callable[[Path, str, str, DesignBrief], Awaitable[dict[str, Any]]]
EXTRACTOR: Extractor | None = None


def _facts_file(design: Path, option: str, version: str) -> Path | None:
    return None if ds.version_dir(design, option, version) is None else design / "facts" / option / f"{version}.json"


def read_facts(design: Path, option: str, version: str) -> dict[str, Any] | None:
    """The saved facts of one version, or None (none taken, or a file that cannot be read)."""
    path = _facts_file(design, option, version)
    data = ds.read_json(path, {}) if path is not None else {}
    return data if isinstance(data, dict) and isinstance(data.get("screens"), dict) else None


async def load_facts(design: Path, option: str, version: str, brief: DesignBrief) -> dict[str, Any] | None:
    """The facts of the version: the saved ones, else read from the demo now and saved. None without a browser or when
    the read fails (the check of the Layout is then skipped, never guessed)."""
    cached = read_facts(design, option, version)
    if cached is not None:
        return cached
    path = _facts_file(design, option, version)
    if path is None:
        return None
    try:
        facts = await (EXTRACTOR or extract_facts)(design, option, version, brief)
    except ChromiumMissing as exc:
        log.info("facts of %s/%s not read: %s", option, version, exc)
        return None
    except Exception:  # noqa: BLE001 - the demo or the browser failed: Finish goes on without the comparison
        log.exception("facts of %s/%s could not be read", option, version)
        return None
    ds.write_json(path, facts)
    return facts


def check_warnings(facts: dict[str, Any] | None) -> list[str]:
    """The layout findings of the facts (`off-center`, `overlap`, `popup-outside`) as one line each, for the warnings of a
    review and of the split proposal. None or a file from before the checks: none."""
    from .design_layout_checks import describe

    return [describe(c) for c in (facts or {}).get("checks", []) if isinstance(c, dict)]


def _clean(label: str) -> str:
    """`Spark 6` and `Grill me $0.82` are `Spark` and `Grill me`: counts and prices are not names."""
    words = str(label).split()
    while len(words) > 1 and re.fullmatch(r"[\d$€£.,:+%]+\w?", words[-1]):
        words.pop()
    return " ".join(words)[:40]


def _clean_cell(cell: dict[str, Any]) -> dict[str, Any]:
    panes = {(p.get("side"), _clean(p.get("label", ""))): p for p in cell.get("panes", [])}
    return {
        "columns": list(dict.fromkeys(_clean(x) for x in cell.get("columns", []))),
        "tabs": list(dict.fromkeys(_clean(x) for x in cell.get("tabs", []))),
        "panes": [{**p, "label": lab} for (_, lab), p in panes.items()],
        "dialogs": cell.get("dialogs", []),
        "draggable": int(cell.get("draggable", 0) or 0),
    }


def build(
    items: list[ShotItem], cells: dict[tuple[str, str, str], dict[str, Any]], seconds: float,
    checks: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """The `layout.json` document: screens -> states -> sizes -> what is visible, and `checks`: the layout findings
    (`off-center`, `overlap`, `popup-outside`) with screen, state, size and element (#1377)."""
    screens: dict[str, Any] = {}
    for item in items:
        states = screens.setdefault(item.screen, {"states": {}})["states"]
        states[item.state or "default"] = {
            vp: _clean_cell(cells.get((item.screen, item.state, vp), {})) for vp in VIEWPORTS
        }
    return {
        "version": 1, "pages": len(items) * len(VIEWPORTS), "seconds": round(seconds, 1), "screens": screens,
        "checks": checks or [],
    }


async def layout_checks(browser: Any, serve: Any, items: list[ShotItem]) -> list[dict[str, str]]:
    """The layout findings of the demo: every screen x state opened as a touch phone at 360 px and as an open iPhone, with
    the scaffold hidden. One finding per rule and element. A failure here is logged and gives none (never fails the facts)."""
    collector = Collector()
    gate = asyncio.Semaphore(PARALLEL)
    contexts: dict[str, Any] = {}

    async def one(item: ShotItem, size: str) -> None:
        async with gate:
            page = await contexts[size].new_page()
            try:
                page.set_default_timeout(PAGE_TIMEOUT_MS)
                await page.goto(f"{ORIGIN}/index.html{item.hash}", wait_until="load")
                await page.add_style_tag(content=SCAFFOLD_CSS)
                await page.evaluate("() => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 60)))")
                collector.add(item.screen, item.state, size, await check_page(page))
            except Exception as exc:  # noqa: BLE001 - one page failing must not stop the others
                log.info("layout check of %s at %s failed: %s", item.file, size, exc)
            finally:
                await page.close()

    try:
        for size in CHECK_SIZES:
            contexts[size] = await browser.new_context(**context_options(size, "light"))
            await contexts[size].route("**/*", serve)
            await contexts[size].add_init_script(PHONE_VIEWPORT_JS)  # as the shots do: a demo without the tag is judged at the phone's width
        await asyncio.wait_for(
            asyncio.gather(*[one(i, size) for size in CHECK_SIZES for i in items]), timeout=CHECKS_DEADLINE_S,
        )
    except (asyncio.TimeoutError, TimeoutError):
        log.info("layout checks ran out of time: the findings so far are kept")
    except Exception:  # noqa: BLE001
        log.exception("layout checks failed")
    finally:
        for ctx in contexts.values():
            await ctx.close()
    return collector.findings()


async def extract_facts(design: Path, option: str, version: str, brief: DesignBrief) -> dict[str, Any]:
    """Open every screen x state x size of the demo and read what is visible. Raises `ChromiumMissing` without a browser."""
    items = all_shot_items(brief) or [ShotItem("Demo", "", "", "")]
    serve = demo_router(design, option, version)
    cells: dict[tuple[str, str, str], dict[str, Any]] = {}
    start = time.monotonic()
    gate = asyncio.Semaphore(PARALLEL)
    async with launched_browser() as browser:
        contexts = {}
        try:
            for vp, size in VIEWPORTS.items():
                ctx = await browser.new_context(viewport=size)
                await ctx.route("**/*", serve)
                contexts[vp] = ctx

            async def one(item: ShotItem, vp: str) -> None:
                async with gate:
                    page = await contexts[vp].new_page()
                    try:
                        page.set_default_timeout(PAGE_TIMEOUT_MS)
                        await page.goto(f"{ORIGIN}/index.html{item.hash}", wait_until="load")
                        await page.add_style_tag(content=SCAFFOLD_CSS)
                        await page.evaluate("() => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 60)))")
                        cells[(item.screen, item.state, vp)] = await page.evaluate(_PROBE_JS)
                    finally:
                        await page.close()

            await asyncio.wait_for(
                asyncio.gather(*[one(i, vp) for i in items for vp in VIEWPORTS]), timeout=DEADLINE_S
            )
        finally:
            for ctx in contexts.values():
                await ctx.close()
        checks = await layout_checks(browser, serve, items)
    return build(items, cells, time.monotonic() - start, checks)
