"""Screenshots of a demo version (docs/design-studio.md): every screen x state of the brief at 360 px, an open iPhone
(951 x 669, light only) and desktop, in light and dark, taken with Playwright's Chromium. The two phone sizes are shot as
a touch screen, so `@media (pointer: coarse)` applies (#1377).

No socket is opened: the page lives at the made-up origin `http://demo.invalid/`, and every request is answered from
the version folder (and the vendored design kit) through `page.route`, with the same CSP headers the real route sends,
so a shot shows what the sandboxed frame shows. Anything else (another host) is aborted. The demo opens a screen and
state from the URL hash (`#screen=<slug>&state=<slug>`); a state it does not show is still shot but flagged
`reached: false`. Without Chromium the result is `unavailable` with the install hint (not an error)."""

from __future__ import annotations

import base64
import contextvars
import logging
import os
import re
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from . import layout_rules
from .runtime import design_state as ds
from .runtime import wall
from .runtime.runindex import now_iso
from .schemas import DesignBrief, Shot

log = logging.getLogger("mifal.design_shots")

ORIGIN = "http://demo.invalid"
VIEWPORT_SIZES = {"360": (360, 740), "iphone-open": layout_rules.sizes()["iphone-open"], "desktop": (1280, 800)}
MAX_ITEMS = 150
PAGE_TIMEOUT_MS = 15_000
INSTALL_HINT = "install the browser with `python -m playwright install chromium`"
INDEX_JSON = "index.json"

#: The demo's state switcher is mifal's scaffolding, not the design: the designer marks it `data-mifal-scaffold`
#: (older demos used one of the other selectors) and no shot shows it.
SCAFFOLD_CSS = (
    "[data-mifal-scaffold],#state-switcher,.state-switcher,[data-state-switcher]{display:none!important}"
)

_REACHED_JS = """([screen, state]) => {
  const norm = (x) => String(x).toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const shown = (e) => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const has = (attr, name) => [...document.querySelectorAll('[' + attr + ']')]
    .some((e) => norm(e.getAttribute(attr)) === name && shown(e));
  const seen = (attr) => [...new Set([...document.querySelectorAll('[' + attr + ']')]
    .filter(shown).map((e) => norm(e.getAttribute(attr))))];
  return {
    reached: (!screen || has('data-screen', screen)) && (!state || has('data-state', state)),
    screens: seen('data-screen'), states: seen('data-state'),
  };
}"""

WHY_MAX = 300


def why_text(url: str, screens: list[str], states: list[str], errors: list[str]) -> str:
    """Why a state was not reached: the URL used, the `data-screen` / `data-state` the page showed instead, and the
    first console or page error."""
    text = f"url {url}; found screen=[{', '.join(screens)}] state=[{', '.join(states)}]"
    if errors:
        text += f"; console error: {errors[0]}"
    return " ".join(text.split())[:WHY_MAX]


class ChromiumMissing(RuntimeError):
    """Playwright has no browser to launch."""


@dataclass(frozen=True)
class ShotItem:
    screen: str
    screen_slug: str
    state: str  # "" for a screen without states
    state_slug: str

    @property
    def file(self) -> str:
        return f"{self.screen_slug or 'demo'}--{self.state_slug or 'default'}.png"

    @property
    def hash(self) -> str:
        if not self.screen_slug:  # a brief with no screens: the page as it opens
            return ""
        return f"#screen={self.screen_slug}" + (f"&state={self.state_slug}" if self.state_slug else "")


def slug(name: str) -> str:
    """The name as the demo's hash convention spells it: lower case, every run of other characters one `-`. A trailing
    `( ... )` explanation is not part of the name (`no active agents (Start disabled)` is `no-active-agents`)."""
    short = re.sub(r"\s*\([^()]*\)\s*$", "", name).strip() or name
    return re.sub(r"[^a-z0-9]+", "-", short.lower().strip()).strip("-")[:40] or "x"


def all_shot_items(brief: DesignBrief) -> list[ShotItem]:
    """One item per screen x state (a screen without states gives one), not capped; file names are unique and safe."""
    items: list[ShotItem] = []
    seen: set[str] = set()
    for screen in brief.screens:
        for state in screen.states or [""]:
            item = ShotItem(screen.name, slug(screen.name), state, slug(state) if state else "")
            base, n = item, 2
            while item.file in seen:
                item = ShotItem(base.screen, f"{base.screen_slug}-{n}", base.state, base.state_slug)
                n += 1
            seen.add(item.file)
            items.append(item)
    return items


def plan_shots(brief: DesignBrief) -> list[ShotItem]:
    """The items the studio shoots: all_shot_items, at most MAX_ITEMS, in brief order (a brief without screens gives one)."""
    return all_shot_items(brief)[:MAX_ITEMS] or [ShotItem("Demo", "", "", "")]


def duplicate_state_slugs(brief: DesignBrief) -> list[str]:
    """Warnings for states of one screen that spell the same hash (`empty (first run)` and `empty (after delete)` are both
    `empty`): the demo cannot tell them apart, so both shoot the same state."""
    out: list[str] = []
    for screen in brief.screens:
        by_slug: dict[str, list[str]] = {}
        for state in screen.states:
            by_slug.setdefault(slug(state), []).append(state)
        for sl, names in by_slug.items():
            if len(names) > 1:
                joined = ", ".join(f"`{n}`" for n in names)
                out.append(f"{screen.name}: the states {joined} share the demo hash `state={sl}`: rename one so the demo can tell them apart")
    return out


def matrix(items: list[ShotItem]) -> list[tuple[ShotItem, str, str]]:
    return [(i, v, t) for v in ds.SHOT_VIEWPORTS for t in ds.shot_themes(v) for i in items]


#: A phone (`is_mobile`) lays a page without `<meta name="viewport">` out at 980 px wide, so a 360 px shot of such a demo
#: would be a zoomed-out page. The shot adds the tag when the page has none: the design is judged at the phone's width.
PHONE_VIEWPORT_JS = (
    "document.addEventListener('DOMContentLoaded', () => { if (!document.querySelector('meta[name=viewport]')) {"
    " const m = document.createElement('meta'); m.name = 'viewport'; m.content = 'width=device-width, initial-scale=1';"
    " document.head.appendChild(m); } });"
)


def context_options(viewport: str, theme: str) -> dict[str, Any]:
    """The browser context of one shot size: the phone sizes are a touch phone (coarse pointer), desktop is not."""
    w, h = VIEWPORT_SIZES[viewport]
    opts: dict[str, Any] = {"viewport": {"width": w, "height": h}, "color_scheme": theme}
    if viewport in ds.TOUCH_VIEWPORTS:
        opts.update(has_touch=True, is_mobile=True)
    return opts


#: (design dir, option, version, items, out dir) → shots as dicts; tests swap it for a function that writes tiny PNGs
Shooter = Callable[[Path, str, str, list[ShotItem], Path], Awaitable[list[dict[str, Any]]]]
SHOOTER: Shooter | None = None

#: a 1x1 transparent PNG (what a fake shooter writes)
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


#: set while a job's staging folder is shot (#612: the designer's self-check): the demo is answered from there, not from
#: the version folder
STAGE_ROOT: contextvars.ContextVar[Path | None] = contextvars.ContextVar("design_stage_root", default=None)


def _stage_file(root: Path, rel: str) -> Path | None:
    """A regular file strictly inside `root` (no `..`, no symlink), else None."""
    parts = rel.split("/")
    if not rel or rel.startswith("/") or "\\" in rel or "\0" in rel or any(p in ("", ".", "..") for p in parts):
        return None
    cur = root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return None
    return cur if cur.is_file() else None


def demo_router(design: Path, option: str, version: str) -> Callable[[Any], Awaitable[None]]:
    """The `page.route` handler that answers every request of the demo page from the version folder (no socket)."""
    from .api.design_routes import DEMO_HEADERS, KIT_FILES, MEDIA  # lazy: the routes import the builder, which imports this

    async def serve(route: Any) -> None:
        url = urlsplit(route.request.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN:
            await route.abort()
            return
        path = unquote(url.path)
        if path.startswith("/api/design-kit/"):
            name = path.rsplit("/", 1)[-1]
            if name not in KIT_FILES:
                await route.fulfill(status=404, body=b"not found")
                return
            body = (resources.files("mifal") / "seeds" / "design-kit" / name).read_bytes()
            await route.fulfill(status=200, headers={**DEMO_HEADERS, "Content-Type": MEDIA[".js"]}, body=body)
            return
        rel = path.lstrip("/") or "index.html"
        stage = STAGE_ROOT.get()
        file = _stage_file(stage, rel) if stage is not None else ds.demo_file(design, option, version, rel)
        ext = file.suffix.lower() if file is not None else ""
        if file is None or ext not in MEDIA:
            await route.fulfill(status=404, body=b"not found")
            return
        await route.fulfill(status=200, headers={**DEMO_HEADERS, "Content-Type": MEDIA[ext]}, body=file.read_bytes())

    return serve


@asynccontextmanager
async def launched_browser() -> AsyncIterator[Any]:
    """Playwright's Chromium; `ChromiumMissing` when Playwright or the browser is not installed."""
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise ChromiumMissing(f"Playwright is not installed ({INSTALL_HINT})") from exc
    from .smoke.flows import browsers_path

    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and browsers_path().is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_path())
    async with async_playwright() as pw:
        try:
            # #1472: inside a wall (the design acceptance's walk of a repo's app) the browser starts through it too
            exe = wall.wrapped_program(pw.chromium.executable_path) if wall.current() is not None else None
            browser = await (pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch())
        except PlaywrightError as exc:
            if "xecutable doesn't exist" in str(exc) or "playwright install" in str(exc):
                raise ChromiumMissing(f"Chromium is not installed ({INSTALL_HINT})") from exc
            raise
        try:
            yield browser
        finally:
            await browser.close()


async def _playwright_shooter(
    design: Path, option: str, version: str, items: list[ShotItem], out: Path,
) -> list[dict[str, Any]]:
    serve = demo_router(design, option, version)
    shots: list[dict[str, Any]] = []
    async with launched_browser() as browser:
        for viewport in ds.SHOT_VIEWPORTS:
            for theme in ds.shot_themes(viewport):
                ctx = await browser.new_context(**context_options(viewport, theme))
                try:
                    if viewport in ds.TOUCH_VIEWPORTS:
                        await ctx.add_init_script(PHONE_VIEWPORT_JS)
                    await ctx.route("**/*", serve)
                    folder = out / f"{viewport}-{theme}"
                    folder.mkdir(parents=True, exist_ok=True)
                    for item in items:
                        page = await ctx.new_page()
                        errors: list[str] = []
                        page.on("console", lambda m, e=errors: e.append(m.text) if m.type == "error" else None)
                        page.on("pageerror", lambda x, e=errors: e.append(str(x)))
                        url = f"{ORIGIN}/index.html{item.hash}"
                        try:
                            page.set_default_timeout(PAGE_TIMEOUT_MS)
                            await page.goto(url, wait_until="load")
                            await page.add_style_tag(content=SCAFFOLD_CSS)  # hidden before the reached check too
                            probe = await page.evaluate(_REACHED_JS, [item.screen_slug, item.state_slug])
                            reached = bool(probe["reached"])
                            why = "" if reached else why_text(url, probe["screens"], probe["states"], errors)
                            await page.screenshot(path=str(folder / item.file), full_page=True)
                        finally:
                            await page.close()
                        shots.append({
                            "screen": item.screen, "state": item.state, "viewport": viewport, "theme": theme,
                            "file": item.file, "reached": reached, "why": why,
                        })
                finally:
                    await ctx.close()
    return shots


def read_index(design: Path, option: str, version: str) -> dict[str, Any]:
    base = ds.shots_dir(design, option, version)
    return ds.read_json(base / INDEX_JSON, {}) if base is not None else {}


def has_shots(index: dict[str, Any]) -> bool:
    """Whether the version has screenshots to look at: the pass ended `ok` and took at least one."""
    return index.get("status") == "ok" and bool(index.get("shots"))


def unreached(index: dict[str, Any], items: list[ShotItem]) -> list[tuple[ShotItem, str]] | None:
    """The items of the plan that no shot reached, each with what the page showed instead.

    None when the shots were not taken (no index, Chromium missing, the pass failed): nothing is known then.
    The finish gate and the box over the demo both use this, so they cannot disagree."""
    if index.get("status") != "ok":
        return None
    shots: list[Shot] = []
    for s in index.get("shots", []):
        try:
            shots.append(Shot(**s))
        except (TypeError, ValueError):
            continue
    out: list[tuple[ShotItem, str]] = []
    for item in items:
        mine = [s for s in shots if s.screen == item.screen and s.state == item.state]
        if not any(s.reached for s in mine):
            out.append((item, next((s.why for s in mine if s.why), "")))
    return out


def write_index(design: Path, option: str, version: str, data: dict[str, Any]) -> None:
    base = ds.shots_dir(design, option, version)
    if base is not None:
        ds.write_json(base / INDEX_JSON, data)


async def take_shots(
    design: Path, option: str, version: str, brief: DesignBrief, *, out: Path | None = None, stage: Path | None = None,
) -> dict[str, Any]:
    """Take every shot of the version and write `shots/<option>/<version>/index.json`; returns the index. A missing
    browser is `unavailable`; any other failure is `failed` with the message (the old shots are gone either way).

    `stage` + `out` (#612): shoot a job's staging folder (it will become `version`) into `out`, a folder of its own."""
    base = out if out is not None else ds.shots_dir(design, option, version)
    if base is None:
        raise ValueError("bad option or version")
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    items = plan_shots(brief)
    shooter = SHOOTER or _playwright_shooter
    # "touch": the phone sizes were shot as a touch screen (#1377); an index without it was made before and its 360 shots differ
    index: dict[str, Any] = {"status": "ok", "error": "", "shots": [], "made_at": now_iso(), "touch": True}
    token = STAGE_ROOT.set(stage)
    try:
        index["shots"] = await shooter(design, option, version, items, base)
    except ChromiumMissing as exc:
        shutil.rmtree(base, ignore_errors=True)
        base.mkdir(parents=True, exist_ok=True)
        index.update(status="unavailable", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - the demo or the browser failed: the person sees why, the studio goes on
        log.exception("design: screenshots of %s/%s failed", option, version)
        index.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500], shots=[])
    finally:
        STAGE_ROOT.reset(token)
    if out is not None:
        ds.write_json(base / INDEX_JSON, index)
    else:
        write_index(design, option, version, index)
    return index
