"""The flow map of a demo (docs/design-studio.md, "Finish"): every screen -> screen transition, so that no transition
belongs to no ticket.

Finish splits a design by screen; the clicks between the screens are what falls between the tickets. Two passes find them:

    static scan   the demo's source: `href="#screen=..."` links, `data-action="nav" data-screen="..."` buttons and the
                  `ACT` handlers of the other `data-action`s (a handler that calls `go('x')`, sets `S.screen = 'x'` or
                  starts a queue, one level deep). It sees what the browser cannot reach (a bulk bar that needs a selection)
    headless walk every screen x state of the brief is opened, each actionable element is clicked in a fresh page and
                  Escape is pressed once; a change of the `[data-screen]` is a transition. Without Chromium the walk is
                  `unavailable` and every entry of the static scan is listed for the owner to confirm

`flows.json` (in the docs PR) is a list of `{id, from: {screen, state, element: {selector, label}}, to: {screen, state},
kind, ambiguous, note}`. The split editor assigns each transition to exactly one ticket; a ticket's body lists its own."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .design_shots import ORIGIN, PAGE_TIMEOUT_MS, SCAFFOLD_CSS, ChromiumMissing, ShotItem, demo_router, launched_browser, plan_shots, slug
from .runtime import design_state as ds
from .schemas import DesignBrief, Flow, FlowElement, FlowEnd, FlowFrom

log = logging.getLogger("mifal.design_flows")

FLOWS_JSON = "flows.json"
MAX_FLOWS = 120
MAX_PER_PAGE = 40
FLOWS_HEADING = "## Flows this ticket wires"
FLOWS_OPEN, FLOWS_CLOSE = "<!-- mifal:flows -->", "<!-- /mifal:flows -->"
ACCEPTANCE_HEADING = "## Acceptance criteria"
_FLOW_LINE = re.compile(r"^.*<!-- mifal:flow \w+ -->[ \t]*\n?", re.M)

#: (design dir, option, version, items) -> observations `{from: {screen, state}, to: {screen, state}, element:
#: {selector, label, action}, trigger: "click"|"key"}`; tests swap it for a function that needs no browser
Walker = Callable[[Path, str, str, list[ShotItem]], Awaitable[list[dict[str, Any]]]]
WALKER: Walker | None = None
#: the whole walk of one demo version may take this long; after it the static scan stands alone
WALK_TIMEOUT_S = 90.0
_LOCKS: dict[str, asyncio.Lock] = {}


# -- names -----------------------------------------------------------------------------------------------------

def short_name(screen: str) -> str:
    """`Ticket detail / triage` is `Ticket detail` in a title."""
    return screen.split(" / ")[0].strip()


def flow_title(flow: Flow) -> str:
    """`Triage list · row → Ticket detail`; a queue says so: `... → Ticket detail (queue)`."""
    where = short_name(flow.from_.screen) or "Any screen"
    return f"{where} · {_flow_label(flow)} → {short_name(flow.to.screen) or 'Any screen'}" + (
        " (queue)" if flow.kind == "queue" else ""
    )


_TEMPLATE = re.compile(r"\$\{(?:[^{}]|\{[^{}]*\})*\}")


def clean_label(text: str) -> str:
    """A label without the demo's template code (`Open ${esc(en.repo_id)}${}` is `Open`): a label is what a person
    reads, never source text."""
    text = _TEMPLATE.sub(" ", text or "")
    text = text.replace("${", " ").replace("`", " ")
    return " ".join(text.split())


def describe(*names: str) -> str:
    """A short description for an element with no text and no aria-label: `open-repo` -> `Open repo`."""
    for name in names:
        words = " ".join(re.sub(r"[^A-Za-z]+", " ", clean_label(name)).split())
        if words:
            return words[:1].upper() + words[1:].lower()
    return ""


def _flow_label(flow: Flow) -> str:
    """What a person reads for the clicked element: its cleaned text, else a short description of its selector."""
    el = flow.from_.element
    return _label(el.label) or describe(el.selector) or "an element"


def _label(text: str) -> str:
    """The visible text of an element, without counts (`Triage all 12 one by one` is the same click for every count)
    and without template code."""
    text = re.sub(r"\b\d+\b", " ", clean_label(text))
    return " ".join(text.split()).strip(" (·-:")[:80]


def _bem_block(classes: str) -> str:
    first = (classes or "").split()[0] if (classes or "").split() else ""
    return re.split(r"__|--", first)[0]


# -- static scan -----------------------------------------------------------------------------------------------

_TAG = re.compile(r"<(a|button)\b", re.I)
_FN = re.compile(r"^([ \t]*)function\s+(\w+)\s*\(", re.M)
_GO = re.compile(r"""\bgo\(\s*['"]([\w-]+)['"]""")
_SET = re.compile(r"""\bS\.screen\s*=\s*['"]([\w-]+)['"]""")
_STR = re.compile(r"'((?:[^'\\\n]|\\.)*)'")
_TERNARY = re.compile(r"\(([^()?]*)\?([^:()]*):[^()]*\)")


def _block_end(js: str, start: int) -> int:
    """The index after the `}` that closes the first `{` at or after `start` (braces in strings are not told apart)."""
    depth, i = 0, js.find("{", start)
    while i != -1 and i < len(js):
        depth += {"{": 1, "}": -1}.get(js[i], 0)
        i += 1
        if depth == 0:
            return i
    return len(js)


def _functions(js: str) -> dict[str, str]:
    """Function name -> its source (from `function name(` to its closing brace), the outermost ones."""
    out: dict[str, str] = {}
    pos = 0
    while True:
        m = _FN.search(js, pos)
        if m is None:
            return out
        end = _block_end(js, m.end())
        out.setdefault(m.group(2), js[m.start():end])
        pos = end


def _handlers(js: str) -> dict[str, str]:
    """`ACT = { name: function..., 'other-name': ref }` -> action name -> its source."""
    start = re.search(r"\bACT\s*=\s*\{", js)
    if start is None:
        return {}
    end = re.search(r"^[ \t]*\};", js[start.end():], re.M)
    block = js[start.end(): start.end() + end.start()] if end else js[start.end():]
    entry = re.compile(r"""^([ \t]+)(?:'([\w-]+)'|([A-Za-z_]\w*))\s*:""", re.M)
    found = list(entry.finditer(block))
    if not found:
        return {}
    base = min(len(m.group(1)) for m in found)
    tops = [m for m in found if len(m.group(1)) == base]
    return {
        (m.group(2) or m.group(3)): block[m.end(): tops[i + 1].start() if i + 1 < len(tops) else len(block)]
        for i, m in enumerate(tops)
    }


def _targets(body: str, fns: dict[str, str], depth: int = 1) -> list[tuple[str, bool]]:
    """(screen slug, went through a queue starter) for every screen the handler opens: in its own code and in the
    functions it calls (`depth` levels; a handler that is just a function's name is that function)."""
    bare = re.fullmatch(r"\s*([A-Za-z_]\w*)\s*,?\s*", body)
    if bare and bare.group(1) in fns:
        body = fns[bare.group(1)]
    out = [(m.group(1), False) for m in [*_GO.finditer(body), *_SET.finditer(body)]]
    if depth > 0:
        for name in sorted({m.group(1) for m in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", body)}):
            if name in fns and name not in ("go", "render"):
                out += [(t, q or "queue" in name.lower()) for t, q in _targets(fns[name], fns, depth - 1)]
    return list(dict.fromkeys(out))


def _screens_of(name: str, fns: dict[str, str], depth: int = 3, seen: frozenset[str] = frozenset()) -> list[str]:
    """The screens a function draws into: the `data-screen` of its own page container, else its callers' screens."""
    own = []
    for m in re.finditer(r"""data-screen="([\w-]+)\"""", fns.get(name, "")):
        tag_start = fns[name].rfind("<", 0, m.start())
        if "data-action" not in fns[name][tag_start:m.start()]:  # `data-action="nav" data-screen="x"` is a target
            own.append(m.group(1))
    if own or depth == 0:
        return list(dict.fromkeys(own))
    out: list[str] = []
    for caller, src in fns.items():
        if caller != name and caller not in seen and re.search(rf"\b{re.escape(name)}\s*\(", src):
            out += _screens_of(caller, fns, depth - 1, seen | {name})
    found = list(dict.fromkeys(out))
    return found if len(found) <= 2 else []  # drawn on every screen: not one screen's element


def _inner_label(inner: str, js: bool) -> str:
    if not js:  # plain HTML: the text between the tags
        return _label(re.sub(r"<[^>]*>", " ", inner))
    inner = "'" + inner + "'"  # the text starts and ends inside a string literal of the demo's code
    inner = re.sub(r"\bic\(\s*'[^']*'(?:\s*,\s*'[^']*')?\s*\)", "", inner)
    for _ in range(3):
        inner = _TERNARY.sub(lambda m: m.group(2), inner)
    parts = []
    for lit in _STR.findall(inner):
        text = re.sub(r"<[^>]*>", " ", lit)
        if "=" in text or "<" in text or not re.search(r"[A-Za-z]", text):
            continue
        parts.append(text)
    return _label(" ".join(parts))


def _elements(src: str, js: bool) -> list[dict[str, str]]:
    """The `<a>` and `<button>` of a source text that carry a `data-action` or a `#screen=` link."""
    out = []
    for m in _TAG.finditer(src):
        stop = re.compile(r"[\"'\)]\s*>").search(src, m.end(), m.end() + 700)
        head = src[m.start(): stop.end() if stop else m.end() + 300]
        action = re.search(r'data-action="([\w-]+)"', head)
        href = re.search(r'href="#screen=([\w-]+)', head)
        if not action and not href:
            continue
        close = re.compile(rf"</{m.group(1)}>", re.I).search(src, m.end())
        inner = src[(stop.end() if stop else m.end()): close.start() if close else m.end() + 300]
        ident = re.search(r'\bid="([\w-]+)"', head)
        cls = re.search(r'\bclass="([^"]*)"', head)
        tag = m.group(1).lower()
        action_name = action.group(1) if action else "nav"
        selector = f"#{ident.group(1)}" if ident else f'{tag}[data-action="{action_name}"]'
        label = (
            _inner_label(inner, js) or _label((re.search(r'aria-label="([^"]+)"', head) or [None, ""])[1])
            or _label(_bem_block(cls.group(1) if cls else "")) or describe(ident.group(1) if ident else "", action_name)
        )
        target = re.search(r'data-screen="([\w-]+)"', head)
        out.append({
            "action": action_name, "selector": selector, "label": _label(label), "id": ident.group(1) if ident else "",
            "target": (target.group(1) if target else (href.group(1) if href else "")),
            "back": "back" if ("arrow-left" in inner or "back" in (ident.group(1) if ident else "")) else "",
        })
    return out


def static_scan(demo_dir: Path) -> list[dict[str, Any]]:
    """Observations (like the walker's) from the demo's HTML and JS."""
    texts: dict[str, str] = {}
    for p in sorted(demo_dir.glob("*")):
        if p.suffix.lower() in (".html", ".js") and p.is_file() and not p.is_symlink():
            try:
                texts[p.name] = p.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                log.warning("flows: could not read %s: %s", p, exc)
    js = "\n".join(t for n, t in texts.items() if n.endswith(".js"))
    fns, acts = _functions(js), _handlers(js)
    obs: list[dict[str, Any]] = []

    def add(froms: list[str], el: dict[str, str], to: str, queue: bool) -> None:
        for frm in froms or [""]:
            if frm == to:
                continue
            kind = "open" if el["action"] == "open" else "queue" if queue else "back" if el["back"] else "navigate"
            obs.append({
                "from": {"screen": frm, "state": ""}, "to": {"screen": to, "state": ""}, "trigger": "click",
                "element": {"selector": el["selector"], "label": el["label"], "action": el["action"]}, "kind": kind,
            })

    for name, text in texts.items():
        if name.endswith(".html"):
            for el in _elements(text, False):
                for to, queue in ([(el["target"], False)] if el["target"] else _targets(acts.get(el["action"], ""), fns)):
                    add([""], el, to, queue)
    for fn, src in fns.items():
        if "switcher__panel" in src:  # the demo's own state switcher is scaffolding, not the design
            continue
        for el in _elements(src, True):
            body = acts.get(el["action"], "")
            if el["target"]:
                found = [(el["target"], False)]
            else:
                found = _targets(body, fns)
            for to, queue in found:
                add(_screens_of(fn, fns), el, to, queue)
    return obs


# -- walk ------------------------------------------------------------------------------------------------------

_LIST_JS = """() => {
  const shown = (e) => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.disabled; };
  const norm = (x) => String(x || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  // every visible button and link, whatever its attributes are called (#1303): `data-act`, `data-do`, plain `<button>`s
  const actAttr = (e) => [...e.attributes].find((a) => /^data-/.test(a.name) && /act/.test(a.name) && a.name !== 'data-state');
  const els = [...document.querySelectorAll('*')].filter((e) =>
    (e.matches('a[href], button, [role="button"], [onclick]') || actAttr(e)) &&
    shown(e) && !['INPUT', 'SELECT', 'TEXTAREA'].includes(e.tagName) && !e.closest('[data-mifal-scaffold],.switcher__panel,#state-switcher'));
  window.__flowEls = els;
  return els.map((e, i) => ({
    i, tag: e.tagName.toLowerCase(), id: e.id || '', shell: !!e.closest('header, nav, [role="navigation"], [role="banner"]'),
    action: (actAttr(e) ? actAttr(e).value : '') || ((e.getAttribute('href') || '').startsWith('#screen') ? 'nav' : ''),
    attr: actAttr(e) ? actAttr(e).name : '', cls: (e.className || '').toString(),
    text: (e.getAttribute('aria-label') || e.innerText || e.textContent || '').trim(),
  }));
}"""

_WHERE_JS = """() => {
  const norm = (x) => String(x || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const pages = [...document.querySelectorAll('[data-screen][data-state]')].filter((e) => {
    const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !e.closest('[data-action]'); });
  const p = pages[0];
  return p ? [norm(p.getAttribute('data-screen')), norm(p.getAttribute('data-state'))] : ['', ''];
}"""

_SETTLE_JS = "() => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 60)))"


async def _playwright_walker(design: Path, option: str, version: str, items: list[ShotItem]) -> list[dict[str, Any]]:
    serve = demo_router(design, option, version)
    seen: list[dict[str, Any]] = []
    async with launched_browser() as browser:
        ctx = await browser.new_context(viewport={"width": 1280, "height": 800})
        try:
            await ctx.route("**/*", serve)

            async def open_item(item: ShotItem) -> Any:
                page = await ctx.new_page()
                page.set_default_timeout(PAGE_TIMEOUT_MS)
                await page.goto(f"{ORIGIN}/index.html{item.hash}", wait_until="load")
                await page.add_style_tag(content=SCAFFOLD_CSS)
                return page

            for item in items:
                page = await open_item(item)
                try:
                    start = await page.evaluate(_WHERE_JS)
                    els = await page.evaluate(_LIST_JS)
                finally:
                    await page.close()
                # one click per kind of element: the rows of a list are the same transition
                def group(e: dict[str, Any]) -> tuple[str, str, str]:
                    return (
                        e.get("action", ""), e.get("cls", ""),
                        (e.get("id", "") or e.get("text", "")) if e.get("shell") or not e.get("cls") else "",
                    )

                groups: dict[tuple[str, str, str], int] = {}
                for e in els:
                    groups[group(e)] = groups.get(group(e), 0) + 1
                done: set[tuple[str, str, str]] = set()
                targets: list[tuple[str, dict[str, Any]]] = [("click", e) for e in els] + [("key", {"i": -1})]
                for trigger, e in targets[: MAX_PER_PAGE + 1]:
                    gkey = group(e)
                    if trigger == "click":
                        if gkey in done:
                            continue
                        done.add(gkey)
                    page = await open_item(item)
                    try:
                        await page.evaluate(_LIST_JS)
                        if trigger == "click":
                            await page.evaluate("(i) => window.__flowEls[i].click()", e["i"])
                        else:
                            await page.keyboard.press("Escape")
                        await page.evaluate(_SETTLE_JS)
                        end = await page.evaluate(_WHERE_JS)
                    finally:
                        await page.close()
                    if not end[0] or end[0] == start[0]:
                        continue
                    repeated = trigger == "click" and groups.get(gkey, 0) > 1
                    label = (
                        "Esc" if trigger == "key" else _bem_block(e["cls"]) if repeated and _bem_block(e["cls"])
                        else _label(e["text"]) or _label(_bem_block(e["cls"])) or describe(e["action"], e.get("id", ""))
                    )
                    selector = (
                        "" if trigger == "key" else f'{e["tag"]}[{e.get("attr") or "data-action"}="{e["action"]}"]'
                        if e.get("action") and (repeated or not e["id"]) else f'#{e["id"]}' if e["id"]
                        else f'{e["tag"]}:has-text("{_label(e["text"]).replace(chr(34), "")}")' if _label(e["text"]) else ""
                    )
                    seen.append({
                        "from": {"screen": "" if e.get("shell") else start[0], "state": "" if e.get("shell") else start[1]}, "to": {"screen": end[0], "state": end[1]},
                        "element": {"selector": selector, "label": label, "action": e.get("action", "")}, "trigger": trigger,
                    })
        finally:
            await ctx.close()
    return seen


# -- merge -----------------------------------------------------------------------------------------------------

def _brief_name(name: str, brief: DesignBrief) -> str | None:
    """The brief's name of a screen the demo calls `name` (its slug): equal slugs, else a unique prefix."""
    if not name:
        return ""
    want = slug(name)
    names = [s.name for s in brief.screens]
    exact = [n for n in names if slug(n) == want]
    if exact:
        return exact[0]
    near = [n for n in names if slug(n).startswith(want) or want.startswith(slug(n))]
    return near[0] if len(near) == 1 else None


def _state_name(state: str, screen: str, brief: DesignBrief) -> str:
    for s in brief.screens:
        if s.name == screen:
            for st in s.states:
                if slug(st) == slug(state):
                    return st
    return ""


def _kind_of(o: dict[str, Any]) -> str:
    if o.get("kind"):
        return str(o["kind"])
    action = str(o.get("element", {}).get("action", ""))
    if o.get("trigger") == "key" or "back" in str(o.get("element", {}).get("selector", "")):
        return "back"
    return "open" if action == "open" else "navigate"


def merge(static: list[dict[str, Any]], walked: list[dict[str, Any]] | None, brief: DesignBrief) -> list[Flow]:
    """One `Flow` per distinct (from, to, element label); stable ids `f1`... ordered by screen and label. `walked`
    None: the walk did not run, so every entry is listed for the owner to confirm."""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for source, observations in (("static", static), ("walk", walked or [])):
        for o in observations:
            frm, to = str(o["from"]["screen"]), str(o["to"]["screen"])
            selector = str(o["element"].get("selector", ""))
            key = (frm, to, selector or str(o["element"].get("label", "")).lower())  # the same element, however it reads
            hit = merged.get(key)
            if hit is None:
                merged[key] = {**o, "sources": {source}, "states": {str(o["from"].get("state", ""))}}
                continue
            hit["sources"].add(source)
            hit["states"].add(str(o["from"].get("state", "")))
            if not hit.get("kind") and o.get("kind"):
                hit["kind"] = o["kind"]
    flows: list[Flow] = []
    for (frm, to, _), o in merged.items():
        from_name, to_name = _brief_name(frm, brief), _brief_name(to, brief)
        notes = []
        if from_name is None:
            notes.append(f"the demo screen '{frm}' is not in the brief")
        if to_name is None:
            notes.append(f"the demo screen '{to}' is not in the brief")
        if walked is None:
            notes.append("found by reading the demo only (no browser walk)")
        elif "walk" not in o["sources"]:
            notes.append("found in the demo's code, but the walk did not reach it")
        if from_name == "" and from_name is not None:
            notes.append("available on every screen")
        from_name, to_name = from_name if from_name is not None else frm, to_name if to_name is not None else to
        one_state, kind = len(o["states"]) == 1, _kind_of(o)
        flows.append(Flow(
            id="f0", from_=FlowFrom(
                screen=from_name, state=_state_name(next(iter(o["states"])), from_name, brief) if one_state else "",
                element=FlowElement(selector=str(o["element"].get("selector", ""))[:300], label=_label(str(o["element"].get("label", "")))[:200]),
            ),
            to=FlowEnd(screen=to_name, state=_state_name(str(o["to"].get("state", "")), to_name, brief)),
            kind=kind if kind in ("navigate", "open", "back", "queue") else "navigate",  # type: ignore[arg-type]
            ambiguous=walked is None or any(n != "available on every screen" for n in notes),
            note="; ".join(notes)[:300],
        ))
    order = {s.name: i for i, s in enumerate(brief.screens)}
    flows.sort(key=lambda f: (order.get(f.from_.screen, len(order)), f.from_.screen, f.from_.element.label.lower(), f.to.screen))
    for i, f in enumerate(flows[:MAX_FLOWS], 1):
        f.id = f"f{i}"
    return flows[:MAX_FLOWS]


# -- extract + cache -------------------------------------------------------------------------------------------

def _flows_file(design: Path, option: str, version: str) -> Path | None:
    return None if ds.version_dir(design, option, version) is None else design / "flows" / option / f"{version}.json"


def read_flows(design: Path, option: str, version: str) -> dict[str, Any]:
    path = _flows_file(design, option, version)
    return ds.read_json(path, {}) if path is not None else {}


def write_flows(design: Path, option: str, version: str, data: dict[str, Any]) -> None:
    path = _flows_file(design, option, version)
    if path is not None:
        ds.write_json(path, data)


def flows_of(data: dict[str, Any]) -> list[Flow]:
    out = []
    for raw in data.get("flows", []) if isinstance(data.get("flows"), list) else []:
        try:
            flow = Flow.model_validate(raw)
            if "${" in flow.from_.element.label:  # a cache written before labels were cleaned
                flow.from_.element.label = _flow_label(flow)
            out.append(flow)
        except ValueError:
            log.warning("flows: dropped a bad entry of the cache: %r", raw)
    return out


def dump_flows(flows: list[Flow]) -> bytes:
    import json

    return (json.dumps([f.model_dump(by_alias=True) for f in flows], indent=1) + "\n").encode()


async def extract(design: Path, option: str, version: str, brief: DesignBrief) -> tuple[list[Flow], str]:
    """The flow map of one demo version and a note on how far to trust it. A design of fewer than two screens has
    none. The result is cached per version (a version never changes) unless the browser was missing."""
    if len(brief.screens) < 2:
        return [], ""
    # one walk per version at a time: a second caller waits for it and then reads the cache
    async with _LOCKS.setdefault(f"{design}/{option}/{version}", asyncio.Lock()):
        return await _extract(design, option, version, brief)


async def _extract(design: Path, option: str, version: str, brief: DesignBrief) -> tuple[list[Flow], str]:
    cached = read_flows(design, option, version)
    if cached.get("status") == "ok" and isinstance(cached.get("flows"), list):
        return flows_of(cached), str(cached.get("note", ""))
    vdir = ds.version_dir(design, option, version)
    if vdir is None or not vdir.is_dir():
        return [], ""
    try:
        static = static_scan(vdir)
    except Exception as exc:  # noqa: BLE001 - a demo the scan cannot read still gets the walk
        log.warning("flows: static scan of %s/%s failed: %s", option, version, exc)
        static = []
    walker = WALKER or _playwright_walker
    status, note, walked = "ok", "", None
    try:
        walked = await asyncio.wait_for(walker(design, option, version, plan_shots(brief)), WALK_TIMEOUT_S)
    except ChromiumMissing as exc:
        status, note = "unavailable", f"The demo was not walked in a browser ({exc}): confirm every transition."
    except TimeoutError:
        log.warning("flows: walk of %s/%s timed out", option, version)
        status, note = "failed", f"The demo walk timed out after {WALK_TIMEOUT_S:g} s: confirm every transition."
    except Exception as exc:  # noqa: BLE001 - the demo or the browser failed: the owner sees why, the studio goes on
        log.exception("flows: walk of %s/%s failed", option, version)
        status, note = "failed", f"The demo walk failed ({type(exc).__name__}: {exc}): confirm every transition."[:400]
    flows = merge(static, walked, brief)
    if status == "ok" and not flows:
        note = ""
    if status != "unavailable":
        write_flows(design, option, version, {"status": status if status == "ok" else "failed", "note": note, "flows": [f.model_dump(by_alias=True) for f in flows]})
    return flows, note


# -- the ticket body -------------------------------------------------------------------------------------------

def _acceptance(f: Flow) -> str:
    where = f"on {short_name(f.from_.screen)}" if f.from_.screen else "on any screen"
    label = _flow_label(f)
    to = short_name(f.to.screen) or "the screen it leads to"
    verb = (
        f"returns to {to}" if f.kind == "back" else f"starts the queue and opens {to}" if f.kind == "queue" else f"opens {to}"
    )
    return f"Pressing Esc {where} {verb}" if label == "Esc" else f"Clicking {label} {where} {verb}"


def apply_flows(body: str, owned: list[Flow]) -> str:
    """The body with `## Flows this ticket wires` (and one acceptance line per transition) for `owned`; whatever an
    earlier call added is replaced, so the result is the same however often it runs."""
    body = re.sub(rf"\n*{re.escape(FLOWS_OPEN)}.*?{re.escape(FLOWS_CLOSE)}\n*", "\n\n", body, flags=re.S)
    body = _FLOW_LINE.sub("", body)
    body = body.rstrip() + "\n"
    if not owned:
        return body
    lines = [f"- {_acceptance(f)} <!-- mifal:flow {f.id} -->" for f in owned]
    m = re.search(rf"^{re.escape(ACCEPTANCE_HEADING)}[ \t]*\n", body, re.M)
    if m is None:
        body = body.rstrip() + f"\n\n{ACCEPTANCE_HEADING}\n\n" + "\n".join(lines) + "\n"
    else:
        nxt = re.search(r"^## ", body[m.end():], re.M)
        end = m.end() + nxt.start() if nxt else len(body)
        head, tail = body[:end].rstrip("\n"), body[end:]
        body = head + "\n" + "\n".join(lines) + "\n" + ("\n" + tail if tail else "")
    section = [FLOWS_OPEN, FLOWS_HEADING, "", "Every click that moves between screens belongs to exactly one ticket: this one wires these.", ""]
    for f in owned:
        sel = f", element `{f.from_.element.selector}`" if f.from_.element.selector else ""
        kind = "" if f.kind == "queue" else f" ({f.kind})"
        section.append(f"- {flow_title(f)}{kind}{sel}")
    section.append(FLOWS_CLOSE)
    return body.rstrip() + "\n\n" + "\n".join(section) + "\n"
