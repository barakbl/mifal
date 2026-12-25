"""One experiment of the Lab as an A4 PDF (#1446, docs/lab.md "Export to PDF").

The server opens the experiment's own page in its print view (`/r/<repo>/lab/<N>?print=1`, web/src/features/lab/print.tsx) with the
Chromium that makes the design shots (`design_shots.launched_browser`) and prints it. There is no second layout: the PDF is the page.
Read-only: nothing is stored and no model is called.

* The address is the server's own socket (its port, its bind host), never the request's `Host` header, and a request guard aborts every
  other origin and every method but GET and HEAD. That also keeps the export read-only (the page writes the last-used repo when it opens).
* The page says when it is ready (`data-print-state`), so nothing waits for a fixed time. One PDF is made at a time; a second request
  waits `QUEUE_LIMIT_S` for the first, one PDF may take `PDF_LIMIT_S`.
* A failure is a `PdfError` with the status, the one-line `error: ... next: ...` and the reason the contract names."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable, Mapping
from typing import Any
from urllib.parse import quote, urlsplit

from . import design_shots
from .api import sse

log = logging.getLogger("mifal.lab_pdf")

PDF_LIMIT_S = 60.0
QUEUE_LIMIT_S = 60.0
#: how often the wait for the PDF looks at the process signal (a thread's event cannot be awaited)
STOP_TICK_S = 0.25
#: A4 portrait, 14 mm margins; at 0.8 the page is about 860 CSS px wide, so the desktop layout (`md:`) applies
PDF_OPTIONS: dict[str, Any] = {
    "format": "A4",
    "print_background": True,
    "scale": 0.8,
    "margin": {"top": "14mm", "right": "14mm", "bottom": "14mm", "left": "14mm"},
}
READY = "[data-print-state=ready], [data-print-state=error]"
WILDCARD_BINDS = {"0.0.0.0": "127.0.0.1", "::": "[::1]"}


class PdfError(Exception):
    """A PDF that could not be made: the HTTP status, the one-line `error: ... next: ...` and the reason of the contract."""

    def __init__(self, status: int, detail: str, reason: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.reason = reason


#: (address of this server, repo, experiment number, time limit in seconds) -> the PDF; tests swap it for a function that returns bytes
Maker = Callable[[str, str, int, float], Awaitable[bytes]]
MAKER: Maker | None = None


def own_address(scope: Mapping[str, Any], bind_host: str | None) -> str:
    """`http://host:port` of this server's own socket. The port is the socket's; the host is the bind host (a wildcard bind is
    reached on loopback), else the socket's host. The request's `Host` header is never read: a forged one must not send Chromium away."""
    server = scope.get("server")
    if not server or server[1] is None:
        raise PdfError(502, "error: the address of this server is not known. next: run `mifal serve` on a port", "pdf_failed")
    host = (bind_host or "").strip() or str(server[0])
    host = WILDCARD_BINDS.get(host, host)
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{server[1]}"


def allowed(url: str, method: str, base: str) -> bool:
    """A request the print page may make: GET or HEAD to this server's own origin (or a `data:` address, which is no request)."""
    if method.upper() not in ("GET", "HEAD"):
        return False
    a, b = urlsplit(url), urlsplit(base)
    if a.scheme == "data":
        return True
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


def page_path(repo: str, experiment_id: int) -> str:
    return f"/r/{quote(repo, safe='')}/lab/{experiment_id}?print=1"


def _failed(experiment_id: int) -> PdfError:
    return PdfError(
        502, f"error: the page of experiment {experiment_id} could not be printed. next: open the experiment, then try again", "pdf_failed"
    )


def _timeout(limit_s: float) -> PdfError:
    return PdfError(504, f"error: the PDF was not ready after {limit_s:g} seconds. next: try again", "pdf_timeout")


def chromium_missing() -> PdfError:
    return PdfError(503, f"error: Chromium is not installed. next: {design_shots.INSTALL_HINT}", "chromium_missing")


async def _chromium_maker(base: str, repo: str, experiment_id: int, limit_s: float) -> bytes:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import TimeoutError as PlaywrightTimeout

    try:
        async with design_shots.launched_browser() as browser:
            # a fresh light context: the PDF is light whatever the app or the system is set to, and the open page is not touched
            ctx = await browser.new_context(
                color_scheme="light", reduced_motion="reduce", service_workers="block", viewport={"width": 1280, "height": 900},
            )
            try:
                ctx.set_default_timeout(limit_s * 1000)  # Playwright's own 30 s must not fire before ours
                ctx.set_default_navigation_timeout(limit_s * 1000)

                async def guard(route: Any) -> None:
                    req = route.request
                    if allowed(req.url, req.method, base):
                        await route.continue_()
                    else:
                        log.info("lab pdf: refused %s %s", req.method, req.url)
                        await route.abort()

                await ctx.route("**/*", guard)
                page = await ctx.new_page()
                await page.goto(base + page_path(repo, experiment_id), wait_until="domcontentloaded")
                await page.wait_for_selector(READY, state="attached")
                state, message = await page.eval_on_selector(
                    "[data-print-root]", "e => [e.dataset.printState || '', e.dataset.printError || '']"
                )
                if state != "ready":
                    log.warning("lab pdf: the page of experiment %s showed an error: %s", experiment_id, message)
                    raise _failed(experiment_id)
                return await page.pdf(**PDF_OPTIONS)
            finally:
                await ctx.close()
    except design_shots.ChromiumMissing as exc:
        log.info("lab pdf: %s", exc)
        raise chromium_missing() from exc
    except PlaywrightTimeout as exc:
        raise _timeout(limit_s) from exc
    except PlaywrightError as exc:
        log.warning("lab pdf: Chromium failed for experiment %s: %s", experiment_id, exc)
        raise _failed(experiment_id) from exc


async def _stopping(app: Any) -> None:
    """Returns when the server is stopping: its own event, or the process signal that comes before it."""
    event: asyncio.Event = app.state.stopping
    while not event.is_set() and not sse.server_exiting():
        try:
            await asyncio.wait_for(event.wait(), STOP_TICK_S)
        except TimeoutError:
            pass


async def _locked(app: Any, base: str, repo: str, experiment_id: int) -> bytes:
    lock: asyncio.Lock = app.state.lab_pdf_lock
    try:
        await asyncio.wait_for(lock.acquire(), QUEUE_LIMIT_S)
    except TimeoutError as exc:
        raise PdfError(409, "error: another PDF is still being made. next: try again in a minute", "pdf_busy") from exc
    try:
        limit = PDF_LIMIT_S
        try:
            return await asyncio.wait_for((MAKER or _chromium_maker)(base, repo, experiment_id, limit), limit)
        except TimeoutError as exc:
            raise _timeout(limit) from exc
    finally:
        lock.release()


async def make_pdf(app: Any, scope: Mapping[str, Any], repo: str, experiment_id: int) -> bytes:
    """The PDF of one experiment. One at a time per server; ends at once when the server is stopping."""
    base = own_address(scope, os.environ.get("MIFAL_BIND_HOST"))
    work = asyncio.ensure_future(_locked(app, base, repo, experiment_id))
    stop = asyncio.ensure_future(_stopping(app))
    try:
        await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        raise PdfError(503, "error: mifal is stopping. next: try again when it is back", "server_stopping")
    finally:
        for task in (work, stop):
            task.cancel()
        await asyncio.gather(work, stop, return_exceptions=True)
