"""Design acceptance (docs/design-studio.md, "Design acceptance"): the check of a design umbrella's *result*.

A design umbrella (made by Finish) does not close when its last sub-ticket closes. `runtime/umbrella.py::_maybe_close`
asks `gate` first. The gate starts a background job (one per umbrella, tracked on the runtime) that

    1. starts the app with fake data (`.mifal/design-acceptance.yaml`: `start`, `url`),
    2. walks every transition of the design's flow map and asserts that the `to` screen is reached,
    3. screenshots every screen x state (360 and desktop, light and dark) and lets a vision reviewer compare them with
       the design's shots (layout, missing controls, copy).

Every flow reached and no `blocking` finding: `pass` (the umbrella closes with a comment that links the screenshots).
Otherwise `fail`: ONE fix ticket (sub-issue of the umbrella, claimed for its board) lists the broken flows and the
blocking findings; when it closes the check runs again. The owner can "accept as is" with a reason.

State is `<design dir>/acceptance.json`. The browser, the app and the vision reviewer are module hooks, so tests need
no Chromium, server or Claude."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import signal
import urllib.request
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .design_flows import flow_title, flows_of, read_flows, short_name
from .design_shots import (
    MAX_ITEMS, PAGE_TIMEOUT_MS, VIEWPORT_SIZES, ChromiumMissing, ShotItem, launched_browser, read_index,
)
from .runtime import design_state as ds
from .runtime.runindex import now_iso
from .schemas import Flow
from .schemas.studio import FlowElement

if TYPE_CHECKING:
    from .runtime.engine import Runtime
    from .runtime.ports import GhSubIssue, GitHub

log = logging.getLogger("mifal.design_acceptance")

ACCEPTANCE_JSON = "acceptance.json"
CONFIG_FILE = "design-acceptance.yaml"
#: the whole check (app start, walk, shots, vision) is cut off after this
ACCEPT_TIMEOUT_S = 900.0
APP_READY_TIMEOUT_S = 60.0
#: image pairs one vision call reads
MAX_VISION_PAIRS = 24
VISION_BUDGET_USD = 2.0
SEVERITIES = ("blocking", "should_fix", "nice_to_have")
TASK_PREFIX = "design-acceptance-"
FIX_TITLE = "Fix design acceptance of #{n}"
WHY_MAX = 300

# the states of acceptance.json
NONE, RUNNING, PASS, FAIL, ERROR, ACCEPTED = "none", "running", "pass", "fail", "error", "accepted"


class AcceptanceUnavailable(RuntimeError):
    """The check cannot run here (no app to start, no browser): the result is `error`, never a silent pass."""


@dataclass(frozen=True)
class DesignRef:
    design: Path
    option: str
    version: str
    umbrella: int


@dataclass
class Pair:
    screen: str
    state: str
    viewport: str
    theme: str
    app: Path
    design: Path


# --- hooks (tests swap them) ----------------------------------------------------------------------------------------

#: () -> async context manager yielding the base URL of the running app
AppRunner = Callable[["Runtime"], contextlib.AbstractAsyncContextManager[str]]
APP_RUNNER: AppRunner | None = None
#: (base url, flows) -> one result per flow: {id, title, ok, why}
Walker = Callable[[str, list[Flow]], Awaitable[list[dict[str, Any]]]]
APP_WALKER: Walker | None = None
#: (base url, wanted design shots, out dir) -> the shots taken, each {screen, state, viewport, theme, file}
Shooter = Callable[[str, list[dict[str, Any]], Path], Awaitable[list[dict[str, Any]]]]
APP_SHOOTER: Shooter | None = None
#: (runtime, pairs, broken flows) -> findings {severity, screen, state, text}
Reviewer = Callable[["Runtime", list[Pair], list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]]
VISION_REVIEWER: Reviewer | None = None


# --- the design of an umbrella and its state ------------------------------------------------------------------------


def find_design(rt: Runtime, umbrella: int) -> DesignRef | None:
    """The design whose Finish made umbrella `umbrella` (`finish.json` has it and the option/version) and which has a
    flow map; None for every other umbrella."""
    for finish in sorted(rt.paths.root.glob("*/runs/*/design/finish.json")):
        data = ds.read_json(finish, {})
        if not isinstance(data, dict) or data.get("umbrella") != umbrella:
            continue
        option, version = str(data.get("option") or ""), str(data.get("version") or "")
        design = finish.parent
        if option and version and flows_of(read_flows(design, option, version)):
            return DesignRef(design, option, version, umbrella)
    return None


def read_state(ref: DesignRef) -> dict[str, Any]:
    data = ds.read_json(ref.design / ACCEPTANCE_JSON, {})
    return data if isinstance(data, dict) else {}


def write_state(ref: DesignRef, data: dict[str, Any]) -> None:
    ds.write_json(ref.design / ACCEPTANCE_JSON, data)


def status_of(state: dict[str, Any]) -> str:
    if state.get("accepted"):
        return ACCEPTED
    return str(state.get("status") or NONE)


def _task_name(umbrella: int) -> str:
    return f"{TASK_PREFIX}{umbrella}"


def is_running(rt: Runtime, umbrella: int) -> bool:
    return any(t.get_name() == _task_name(umbrella) and not t.done() for t in rt._background)  # noqa: SLF001


async def wait_idle(rt: Runtime) -> None:
    """Wait for the acceptance jobs of the runtime (tests, shutdown)."""
    tasks = [t for t in rt._background if t.get_name().startswith(TASK_PREFIX)]  # noqa: SLF001
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def public(rt: Runtime, umbrella: int) -> dict[str, Any] | None:
    """What the umbrella card shows: None for an umbrella that is not a design umbrella."""
    ref = find_design(rt, umbrella)
    if ref is None:
        return None
    s = read_state(ref)
    status = status_of(s)
    if status == RUNNING and not is_running(rt, umbrella):
        status = NONE  # a restart killed the job
    return {
        "status": status,
        "error": s.get("error", ""),
        "flows": s.get("flows", []),
        "findings": s.get("findings", []),
        "fix_ticket": (s.get("fix_ticket") or {}).get("number"),
        "accepted_reason": (s.get("accepted") or {}).get("reason", ""),
    }


# --- the gate -------------------------------------------------------------------------------------------------------


async def gate(rt: Runtime, gh: GitHub, umbrella: int, subs: list[GhSubIssue], sig: str) -> bool:
    """True: close the umbrella now (not a design umbrella, passed, or accepted as is). Otherwise False, with the check
    started, running, failed (the fix ticket is open) or in error."""
    ref = await asyncio.to_thread(find_design, rt, umbrella)
    if ref is None:
        return True
    state = read_state(ref)
    status = status_of(state)
    if status == ACCEPTED or (status == PASS and state.get("sig") == sig):
        return True
    if is_running(rt, umbrella):
        return False
    if status == FAIL:
        fix = state.get("fix_ticket")
        if fix is None:
            if state.get("sig") == sig:  # the ticket could not be made last time: try again, never re-run for it
                await _file_fix_ticket(rt, gh, ref, state)
                return False
        else:
            sub = next((s for s in subs if s.number == fix["number"]), None)
            if sub is None:  # made but not linked yet
                await _file_fix_ticket(rt, gh, ref, state)
                return False
            if sub.state != "closed":
                return False  # the umbrella stays open until the fix ticket is done
            # the fix ticket is closed: run the check again
    if status == ERROR and state.get("sig") == sig:
        return False  # until the owner retries or accepts
    start(rt, gh, ref, sig)
    return False


async def release_fix_ticket(rt: Runtime, gh: GitHub, umbrella: int, subs: list[GhSubIssue]) -> list[GhSubIssue]:
    """An umbrella accepted as is does not wait for its open fix ticket: it is closed as not planned and the fresh
    sub-ticket list is returned."""
    open_subs = [s for s in subs if s.state != "closed"]
    if len(open_subs) != 1:
        return subs
    ref = await asyncio.to_thread(find_design, rt, umbrella)
    state = read_state(ref) if ref is not None else {}
    fix = state.get("fix_ticket") or {}
    if not state.get("accepted") or fix.get("number") != open_subs[0].number:
        return subs
    await asyncio.to_thread(gh.close_issue, open_subs[0].number, "Closed: the owner accepted the design as is.", "not_planned")
    return await asyncio.to_thread(gh.list_sub_issues, umbrella)


def start(rt: Runtime, gh: GitHub, ref: DesignRef, sig: str) -> bool:
    """Start the job unless one runs. False when one does."""
    if is_running(rt, ref.umbrella):
        return False
    state = read_state(ref)
    if state.get("fix_ticket"):  # a new failure gets a new ticket
        state.setdefault("earlier_fix_tickets", []).append(state["fix_ticket"])
        state["fix_ticket"] = None
    state.update(status=RUNNING, sig=sig, error="", started_at=now_iso())
    write_state(ref, state)
    task = asyncio.create_task(_job(rt, gh, ref, sig), name=_task_name(ref.umbrella))
    rt._background.add(task)  # noqa: SLF001
    task.add_done_callback(rt._background.discard)  # noqa: SLF001
    return True


async def retry(rt: Runtime, umbrella: int) -> bool:
    """The owner starts the check again (after an error, or after changing the app)."""
    ref = find_design(rt, umbrella)
    gh = rt.ports.github
    if ref is None or gh is None:
        return False
    state = read_state(ref)
    state.pop("accepted", None)
    write_state(ref, state)
    subs = await asyncio.to_thread(gh.list_sub_issues, umbrella)
    from .runtime.umbrella import _signature

    return start(rt, gh, ref, _signature(subs))


def accept_as_is(rt: Runtime, umbrella: int, reason: str) -> bool:
    ref = find_design(rt, umbrella)
    if ref is None:
        return False
    state = read_state(ref)
    state["accepted"] = {"reason": reason.strip(), "at": now_iso()}
    write_state(ref, state)
    return True


# --- the job --------------------------------------------------------------------------------------------------------


async def _job(rt: Runtime, gh: GitHub, ref: DesignRef, sig: str) -> None:
    state = read_state(ref)
    run = int(state.get("run", 0)) + 1
    out = ref.design / "acceptance" / str(run)
    try:
        result = await asyncio.wait_for(evaluate(rt, ref, out), ACCEPT_TIMEOUT_S)
    except asyncio.TimeoutError:
        result = {"status": ERROR, "error": f"the check took longer than {int(ACCEPT_TIMEOUT_S)} s and was stopped"}
    except (AcceptanceUnavailable, ChromiumMissing) as exc:
        result = {"status": ERROR, "error": str(exc)[:500]}
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the owner sees why; the umbrella stays open
        log.exception("design acceptance of #%s failed", ref.umbrella)
        result = {"status": ERROR, "error": f"{type(exc).__name__}: {exc}"[:500]}
    state = read_state(ref)
    state.update(result)
    state.update(sig=sig, result_sig=sig, run=run, finished_at=now_iso())
    write_state(ref, state)
    if result["status"] == FAIL:
        try:
            await _file_fix_ticket(rt, gh, ref, state)
        except Exception as exc:  # noqa: BLE001 - the next pass retries it
            log.warning("design acceptance of #%s: could not file the fix ticket: %s", ref.umbrella, exc)


async def evaluate(rt: Runtime, ref: DesignRef, out: Path) -> dict[str, Any]:
    """App start, walk, shots, vision. The dict is what `acceptance.json` takes."""
    flows = flows_of(read_flows(ref.design, ref.option, ref.version))
    wanted = _wanted_shots(ref)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    runner = APP_RUNNER or _default_runner
    async with runner(rt) as base:
        results = await (APP_WALKER or _playwright_walker)(base, flows)
        shots = await (APP_SHOOTER or _playwright_shooter)(base, wanted, out)
    broken = [r for r in results if not r.get("ok")]
    pairs = _pairs(ref, shots, out)
    findings: list[dict[str, Any]] = []
    if pairs:
        raw = await (VISION_REVIEWER or _vision_reviewer)(rt, pairs, broken)
        findings = [_finding(f, pairs) for f in raw if isinstance(f, dict)]
    blocking = [f for f in findings if f["severity"] == "blocking"]
    return {
        "status": FAIL if broken or blocking else PASS,
        "error": "",
        "flows": results,
        "findings": findings,
        "shots": [{k: s.get(k) for k in ("screen", "state", "viewport", "theme", "file")} for s in shots],
    }


def _wanted_shots(ref: DesignRef) -> list[dict[str, Any]]:
    index = read_index(ref.design, ref.option, ref.version)
    shots = [s for s in index.get("shots", []) if isinstance(s, dict) and s.get("reached", True) and s.get("file")]
    return shots[: MAX_ITEMS * len(ds.SHOT_VIEWPORTS) * len(ds.SHOT_THEMES)]


def _pairs(ref: DesignRef, shots: list[dict[str, Any]], out: Path) -> list[Pair]:
    """The app's shot next to the design's, same screen + state + viewport + theme. Spread over viewports and themes
    before the cap, so a long design is still seen at every size."""
    order = [("desktop", "light"), ("360", "light"), ("desktop", "dark"), ("360", "dark")]
    pairs: list[Pair] = []
    for viewport, theme in order:
        for s in shots:
            if s.get("viewport") != viewport or s.get("theme") != theme:
                continue
            mine = out / f"{viewport}-{theme}" / str(s["file"])
            theirs = ds.shot_file(ref.design, ref.option, ref.version, viewport, theme, str(s["file"]))
            if mine.is_file() and theirs is not None:
                pairs.append(Pair(str(s.get("screen", "")), str(s.get("state", "")), viewport, theme, mine, theirs))
    return pairs[:MAX_VISION_PAIRS]


def _finding(raw: dict[str, Any], pairs: list[Pair]) -> dict[str, Any]:
    severity = raw.get("severity") if raw.get("severity") in SEVERITIES else "should_fix"
    screen, state = str(raw.get("screen", "")), str(raw.get("state", ""))
    pair = next((p for p in pairs if p.screen == screen and p.state == state), None)
    return {
        "severity": severity, "screen": screen, "state": state, "text": " ".join(str(raw.get("text", "")).split())[:500],
        "app": f"{pair.viewport}-{pair.theme}/{pair.app.name}" if pair else "",
        "design": f"{pair.viewport}-{pair.theme}/{pair.design.name}" if pair else "",
    }


# --- the fix ticket -------------------------------------------------------------------------------------------------


def fix_body(umbrella: int, state: dict[str, Any], links: Callable[[str, str], str]) -> str:
    lines = [f"Design acceptance of umbrella #{umbrella} failed. Fix what follows, then close this ticket: the check runs again.", ""]
    broken = [r for r in state.get("flows", []) if not r.get("ok")]
    if broken:
        lines += ["## Broken flows", ""]
        lines += [f"- **{r.get('title', r.get('id'))}**: {r.get('why') or 'the target screen was not reached'}" for r in broken]
        lines.append("")
    blocking = [f for f in state.get("findings", []) if f.get("severity") == "blocking"]
    if blocking:
        lines += ["## Blocking findings", ""]
        for f in blocking:
            where = f"{f.get('screen')}" + (f" / {f['state']}" if f.get("state") else "")
            lines.append(f"- **{where}**: {f.get('text')}")
            if f.get("app"):
                lines.append(f"  - app: {links('app', f['app'])}; design: {links('design', f['design'])}")
        lines.append("")
    other = [f for f in state.get("findings", []) if f.get("severity") != "blocking"]
    if other:
        lines += [f"Also noted: {len(other)} should-fix / nice-to-have finding(s) (see the umbrella's acceptance result).", ""]
    return "\n".join(lines).rstrip() + "\n"


def shot_link(rt: Runtime, ref: DesignRef, kind: str, rel: str) -> str:
    """Where a person finds a screenshot: the file in mifal's run folder (the app's under `acceptance/<run>/`)."""
    state = read_state(ref)
    base = ref.design / "acceptance" / str(state.get("run", 1)) if kind == "app" else ds.shots_dir(ref.design, ref.option, ref.version)
    return f"`{base}/{rel}`"


async def _file_fix_ticket(rt: Runtime, gh: GitHub, ref: DesignRef, state: dict[str, Any]) -> None:
    """ONE fix ticket per failed result: a sub-issue of the umbrella, claimed for its board. Never a second one."""
    from .runtime.umbrella import claim_label_of

    if state.get("fix_ticket") is None:
        body = fix_body(ref.umbrella, state, lambda kind, rel: shot_link(rt, ref, kind, rel))
        labels = claim_label_of(rt, ref.umbrella)
        issue = await asyncio.to_thread(gh.create_issue, FIX_TITLE.format(n=ref.umbrella), body, labels)
        state["fix_ticket"] = {"number": issue.number, "url": getattr(issue, "url", "")}
        write_state(ref, state)  # before the link: a retry of the link never makes a second ticket
    await asyncio.to_thread(gh.add_sub_issue, ref.umbrella, state["fix_ticket"]["number"])


def comment_body(rt: Runtime, ref: DesignRef, marker: str) -> str:
    """The comment of a closing umbrella: the result and the screenshots (or the reason of "accept as is")."""
    state = read_state(ref)
    lines = [marker, f"### Design acceptance of #{ref.umbrella}", ""]
    accepted = state.get("accepted")
    if accepted:
        lines += [f"Accepted as is by the owner. Reason: {accepted.get('reason', '')}", ""]
    flows = state.get("flows", [])
    if flows:
        ok = sum(1 for r in flows if r.get("ok"))
        lines += [f"**{ok} of {len(flows)} flows reached their screen.**", "", "| Flow | Result |", "|---|---|"]
        lines += [f"| {r.get('title')} | {'reached' if r.get('ok') else 'NOT reached: ' + str(r.get('why', ''))} |" for r in flows]
        lines.append("")
    findings = state.get("findings", [])
    if findings:
        lines += ["Visual findings:"] + [f"- {f['severity']}: {f.get('screen')}: {f.get('text')}" for f in findings] + [""]
    shots = state.get("shots", [])
    if shots:
        folder = ref.design / "acceptance" / str(state.get("run", 1))
        lines.append(f"{len(shots)} screenshots (360 and desktop, light and dark): `{folder}`")
    return "\n".join(lines).rstrip() + "\n"


# --- default app, walker, shooter, reviewer -------------------------------------------------------------------------


@asynccontextmanager
async def _default_runner(rt: Runtime) -> AsyncIterator[str]:
    """Start the repo's fake-data app: `.mifal/design-acceptance.yaml` has `start` (a shell command run in the repo)
    and `url` (where it answers). Nothing configured: unavailable (the owner can accept as is)."""
    cfg_file = rt.project.mifal_dir / CONFIG_FILE
    try:
        cfg = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else None
    except (OSError, yaml.YAMLError) as exc:
        raise AcceptanceUnavailable(f"{cfg_file.name} is not readable: {exc}") from exc
    if not isinstance(cfg, dict) or not cfg.get("start") or not cfg.get("url"):
        raise AcceptanceUnavailable(
            f"no app to check: add `start` (a command that runs the app with fake data) and `url` to .mifal/{CONFIG_FILE}"
        )
    url = str(cfg["url"]).rstrip("/")
    proc = await asyncio.create_subprocess_shell(
        str(cfg["start"]), cwd=str(rt.project.root), start_new_session=True,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        deadline = asyncio.get_running_loop().time() + float(cfg.get("ready_timeout_s", APP_READY_TIMEOUT_S))
        while not await asyncio.to_thread(_answers, url):
            if proc.returncode is not None or asyncio.get_running_loop().time() > deadline:
                raise AcceptanceUnavailable(f"the app did not answer at {url}")
            await asyncio.sleep(0.5)
        yield url
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGTERM)
        await proc.wait()


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3):  # noqa: S310 - the repo's own configured local app
            return True
    except Exception:  # noqa: BLE001 - not up yet
        return False


_ARRIVED_JS = """([screen, slug]) => {
  const norm = (x) => String(x).toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  if (slug && [...document.querySelectorAll('[data-screen]')].some((e) => norm(e.getAttribute('data-screen')) === slug && shown(e))) return true;
  if (slug && norm(location.href).includes(slug)) return true;
  const t = document.body.innerText.toLowerCase();
  return !!screen && t.includes(screen.toLowerCase());
}"""


async def _arrived(page: Any, screen: str) -> bool:
    """The screen is shown: its `data-screen`, its slug in the URL, or its name on the page (bounded wait)."""
    if not screen:
        return True
    from .design_shots import slug

    try:
        await page.wait_for_function(_ARRIVED_JS, arg=[short_name(screen), slug(short_name(screen))], timeout=5000)
        return True
    except Exception:  # noqa: BLE001 - a timeout is "not reached"
        return False


async def _locate(page: Any, el: FlowElement) -> Any | None:
    if el.selector:
        loc = page.locator(el.selector).first
        if await loc.count():
            return loc
    if el.label:
        for loc in (page.get_by_role("button", name=el.label), page.get_by_role("link", name=el.label), page.get_by_text(el.label)):
            if await loc.count():
                return loc.first
    return None


async def _open_screen(page: Any, base: str, screen: str, state: str) -> bool:
    """Open a screen of the app: its hash convention, else the navigation entry with its name."""
    from .design_shots import slug

    await page.goto(base, wait_until="load")
    if not screen or await _arrived(page, screen):
        return True
    await page.goto(f"{base}/#screen={slug(short_name(screen))}" + (f"&state={slug(state)}" if state else ""), wait_until="load")
    if await _arrived(page, screen):
        return True
    await page.goto(base, wait_until="load")
    nav = await _locate(page, FlowElement(label=short_name(screen)))
    if nav is None:
        return False
    await nav.click()
    return await _arrived(page, screen)


async def _playwright_walker(base: str, flows: list[Flow]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    async with launched_browser() as browser:
        for flow in flows:
            ctx = await browser.new_context(viewport={"width": 1280, "height": 800})
            page = await ctx.new_page()
            page.set_default_timeout(PAGE_TIMEOUT_MS)
            ok, why = False, ""
            try:
                if not await _open_screen(page, base, flow.from_.screen, flow.from_.state):
                    why = f"could not open the screen {short_name(flow.from_.screen)}"
                else:
                    target = await _locate(page, flow.from_.element)
                    if target is None and flow.kind == "back":
                        await page.keyboard.press("Escape")
                    elif target is None:
                        why = f"no control {flow.from_.element.label or flow.from_.element.selector} on the screen"
                    else:
                        await target.click()
                    if not why:
                        ok = await _arrived(page, flow.to.screen)
                        why = "" if ok else f"the screen {short_name(flow.to.screen) or 'any'} was not reached after the click"
            except Exception as exc:  # noqa: BLE001 - one flow fails with the reason, the walk goes on
                why = f"{type(exc).__name__}: {exc}"[:WHY_MAX]
            finally:
                await ctx.close()
            results.append({"id": flow.id, "title": flow_title(flow), "ok": ok, "why": why})
    return results


async def _playwright_shooter(base: str, wanted: list[dict[str, Any]], out: Path) -> list[dict[str, Any]]:
    from .design_shots import slug

    taken: list[dict[str, Any]] = []
    async with launched_browser() as browser:
        for viewport in ds.SHOT_VIEWPORTS:
            w, h = VIEWPORT_SIZES[viewport]
            for theme in ds.SHOT_THEMES:
                ctx = await browser.new_context(viewport={"width": w, "height": h}, color_scheme=theme)
                folder = out / f"{viewport}-{theme}"
                folder.mkdir(parents=True, exist_ok=True)
                try:
                    for s in (x for x in wanted if x.get("viewport") == viewport and x.get("theme") == theme):
                        page = await ctx.new_page()
                        page.set_default_timeout(PAGE_TIMEOUT_MS)
                        try:
                            await _open_screen(page, base, str(s.get("screen", "")), str(s.get("state", "")))
                            await page.screenshot(path=str(folder / str(s["file"])), full_page=True)
                            taken.append({k: s.get(k) for k in ("screen", "state", "viewport", "theme", "file")})
                        except Exception as exc:  # noqa: BLE001 - a missing shot is a missing pair, not a failed check
                            log.info("acceptance: no shot of %s (%s): %s", s.get("file"), slug(str(s.get("screen", ""))), exc)
                        finally:
                            await page.close()
                finally:
                    await ctx.close()
    return taken


VISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"findings": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "screen": {"type": "string"}, "state": {"type": "string"}, "text": {"type": "string"},
        },
        "required": ["severity", "screen", "text"],
    }}},
    "required": ["findings"],
}

VISION_PROMPT = """You compare the built app with its design. For each pair below, Read both PNG files (the app's, then the
design's) and compare layout, controls and copy.

Severity: `blocking` = a control, screen or flow of the design is missing in the app; `should_fix` = layout or copy
differs in a way a person would notice; `nice_to_have` = small polish. Give one finding per problem with the `screen` and
`state` exactly as listed. Do not report differences that are only data (names, numbers, dates).
{broken}
Pairs:
{pairs}
"""


async def _vision_reviewer(rt: Runtime, pairs: list[Pair], broken: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .runtime.ports import AgentRequest
    from .runtime.roles import READ_ONLY_TOOLS

    step = pairs[0].app.parent.parent / "vision"
    step.mkdir(parents=True, exist_ok=True)
    listing = "\n".join(
        f"- screen {p.screen!r} state {p.state!r} ({p.viewport}, {p.theme}): app {p.app}  design {p.design}" for p in pairs
    )
    note = ("\nThese flows already failed (do not repeat them): " + "; ".join(str(b.get("title")) for b in broken) + "\n") if broken else ""
    req = AgentRequest(
        step_dir=step, cwd=step, role="reviewer", agent_file=None, node_name="design-acceptance",
        system_prompt="You review a built UI against its design from screenshots.",
        prompt=VISION_PROMPT.format(broken=note, pairs=listing), model="claude-sonnet-5-5", tools=list(READ_ONLY_TOOLS),
        max_turns=20, timeout_s=600, max_budget_usd=VISION_BUDGET_USD, output_schema=VISION_SCHEMA,
        read_dirs=[p.app.parent.parent for p in pairs[:1]] + [p.design.parent.parent for p in pairs[:1]],
    )
    result = await rt.ports.agents.run(req, lambda _entry: None)
    if result.status != "ok" or not isinstance(result.structured, dict):
        raise AcceptanceUnavailable(f"the vision reviewer gave no findings: {result.error or result.status}")
    return [f for f in result.structured.get("findings", []) if isinstance(f, dict)]
