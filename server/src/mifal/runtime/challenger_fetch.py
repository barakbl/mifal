"""#1264: mifal's code downloads the one web page the owner allowed for a second look. The model gets no web tool: it gets
the text of this page inside `<untrusted>` (docs/challenger.md, "Looks").

Rules: `GET` of exactly the allowed URL, `https` only, no cookies or login, at most 5 MB and 60 s, text types only. A
redirect is followed only within the same host, at most 5 times. Private, loopback, link-local and reserved addresses are
refused, checked on the **resolved** address and again on every redirect; the connection goes to the address that was
checked (the host name is kept for the certificate), so a name that changes its answer cannot slip in.

Every refusal is a `FetchRefused` with a one-line `error: ... next: ...` reason the owner can read."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from .web_access import MAX_BYTES, MAX_SECONDS, _private_host

MAX_REDIRECTS = 5
MAX_CHARS = 60_000
CUT_NOTE = "(the page was cut here at 60,000 characters)"
MAX_URL_CHARS = 2000
TEXT_TYPES = frozenset({
    "text/html", "text/plain", "application/json", "text/markdown", "text/x-markdown", "application/xml", "text/xml",
    "application/xhtml+xml",
})
#: how a name becomes addresses: replaced in tests, so nothing touches the network
Resolver = Callable[[str], Awaitable[list[str]]]


class FetchRefused(Exception):
    """The page cannot be used; `reason` is the `error: ... next: ...` line the owner reads on the card."""

    def __init__(self, what: str, next_: str) -> None:
        self.reason = f"error: {what.rstrip('.')}. next: {next_}"
        super().__init__(self.reason)


@dataclass
class Page:
    url: str
    text: str
    cut: bool = False
    content_type: str = ""


async def resolve(host: str) -> list[str]:
    """The addresses of a host name (every one, so a mixed answer with one private address is refused)."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(i[4][0]).split("%", 1)[0] for i in infos))


def check_url(url: str) -> tuple[str, str]:
    """(host, netloc) of an acceptable URL, else a `FetchRefused`. https only, no login in the URL."""
    if len(url) > MAX_URL_CHARS:
        raise FetchRefused("the URL is too long", "ask for a shorter page address")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        parts.port  # noqa: B018 - raises on a bad port
    except ValueError as exc:
        raise FetchRefused(f"the URL is not valid ({exc})", "ask for a full https URL") from exc
    if parts.scheme != "https":
        raise FetchRefused(f"the page is not https ({parts.scheme or 'no scheme'}://)", "ask for the page with a full https URL")
    if not host:
        raise FetchRefused("the URL has no host", "ask for a full https URL")
    if parts.username is not None or parts.password is not None:
        raise FetchRefused("the URL has a login in it", "ask for a URL without a user name or password")
    if _private_host(host):
        raise FetchRefused(f"the host {host} is a private or local address", "ask for a page on the public internet")
    return host, parts.netloc


async def _public_address(host: str, resolver: Resolver) -> str:
    try:
        found = await resolver(host)
    except OSError as exc:
        raise FetchRefused(f"the host {host} cannot be resolved ({exc.strerror or type(exc).__name__})", "check the address, then ask again") from exc
    if not found:
        raise FetchRefused(f"the host {host} cannot be resolved", "check the address, then ask again")
    for raw in found:
        try:
            ok = ipaddress.ip_address(raw).is_global
        except ValueError:
            ok = False
        if not ok:
            raise FetchRefused(f"the host {host} resolves to a private address ({raw})", "ask for a page on the public internet")
    return found[0]


def _is_text(content_type: str) -> bool:
    base = content_type.split(";", 1)[0].strip().lower()
    return base in TEXT_TYPES or base.endswith(("+json", "+xml"))


_SKIP = {"script", "style", "noscript", "template", "svg", "head"}
_BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "pre", "table", "ul", "ol", "blockquote"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP and self._skip:
            self._skip -= 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_text(source: str) -> str:
    """The visible text of an HTML page: no scripts, styles or tags; blank runs collapsed."""
    parser = _Text()
    parser.feed(source)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w.-]+)", content_type, re.IGNORECASE)
    try:
        return body.decode(m.group(1) if m else "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


async def _hop(client: httpx.AsyncClient, url: str, host: str, ip: str) -> tuple[httpx.Response, bytes]:
    """One GET to the checked address. The body is read in pieces and stops at the size cap."""
    parts = urlsplit(url)
    shown = f"[{ip}]" if ":" in ip else ip
    port = f":{parts.port}" if parts.port else ""
    target = parts._replace(netloc=f"{shown}{port}").geturl()
    request = client.build_request(
        "GET", target, headers={"Host": parts.netloc.rsplit("@", 1)[-1], "Accept": "text/html,text/plain,application/json,text/markdown,application/xml;q=0.9"},
        extensions={"sni_hostname": host},
    )
    response = await client.send(request, stream=True)
    try:
        if 300 <= response.status_code < 400:
            return response, b""
        if response.status_code != 200:
            raise FetchRefused(f"the page answered {response.status_code}", "check the address, then ask again")
        ctype = response.headers.get("content-type", "")
        if not ctype:
            raise FetchRefused("the page has no content type", "ask for a text page (HTML, plain text, JSON, Markdown or XML)")
        if not _is_text(ctype):
            raise FetchRefused(
                f"the page is not text ({ctype.split(';', 1)[0].strip()})", "ask for a text page (HTML, plain text, JSON, Markdown or XML)")
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BYTES:
            raise FetchRefused("the page is larger than 5 MB", "ask for a smaller page")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise FetchRefused("the page is larger than 5 MB", "ask for a smaller page")
        return response, bytes(body)
    finally:
        await response.aclose()


#: tests put a `httpx.MockTransport` here (and replace `resolve`), so no test reaches the network
TRANSPORT: httpx.AsyncBaseTransport | None = None


async def fetch_page(
    url: str, *, resolver: Resolver | None = None, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = MAX_SECONDS,
) -> Page:
    """Download one page, or raise `FetchRefused` with the reason. No cookies, no login, no proxy from the environment."""
    try:
        async with asyncio.timeout(timeout_s):
            return await _fetch(url, resolver or resolve, transport or TRANSPORT)
    except TimeoutError as exc:
        raise FetchRefused("the page took longer than 60 seconds", "ask for a faster page") from exc
    except httpx.HTTPError as exc:
        raise FetchRefused(f"the page could not be downloaded ({type(exc).__name__})", "check the address, then ask again") from exc


async def _fetch(url: str, resolver: Resolver, transport: httpx.AsyncBaseTransport | None) -> Page:
    first_host, _ = check_url(url)
    current = url
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=httpx.Timeout(MAX_SECONDS),
    ) as client:
        for hops in range(MAX_REDIRECTS + 1):
            host, _ = check_url(current)
            if host != first_host:
                raise FetchRefused(f"the page redirects to another host ({host})", "ask for the address the page really lives at")
            ip = await _public_address(host, resolver)
            response, body = await _hop(client, current, host, ip)
            client.cookies.clear()  # no cookies, not even between hops
            if not 300 <= response.status_code < 400:
                break
            where = response.headers.get("location", "")
            if not where:
                raise FetchRefused(f"the page redirects ({response.status_code}) without saying where", "check the address, then ask again")
            if hops == MAX_REDIRECTS:
                raise FetchRefused("the page redirects more than 5 times", "ask for the address the page really lives at")
            current = urljoin(current, where)
        else:  # pragma: no cover - the loop always breaks or raises
            raise FetchRefused("the page redirects more than 5 times", "ask for the address the page really lives at")
    ctype = response.headers.get("content-type", "")
    text = _decode(body, ctype)
    if ctype.split(";", 1)[0].strip().lower() in ("text/html", "application/xhtml+xml"):
        text = html_text(text)
    cut = len(text) > MAX_CHARS
    return Page(url=url, text=text[:MAX_CHARS], cut=cut, content_type=ctype.split(";", 1)[0].strip())
