"""One HTTP client that only ever talks to the configured prod origin."""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit

import httpx


class OffOriginError(RuntimeError):
    pass


def origin(url: str) -> tuple[str, str, int]:
    u = urlsplit(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    return (u.scheme, (u.hostname or "").lower(), port)


class ProdClient:
    """Resolves every path against the base URL, refuses any other origin and follows redirects by hand."""

    def __init__(self, base_url: str, timeout_s: float = 15.0, max_redirects: int = 5) -> None:
        self.base = base_url.rstrip("/")
        self._origin = origin(self.base)
        self._max_redirects = max_redirects
        self._client = httpx.Client(timeout=timeout_s, follow_redirects=False, trust_env=False)  # session cookie jar
        self._plain = httpx.Client(timeout=timeout_s, follow_redirects=False, trust_env=False)  # never sends cookies

    def url(self, path: str) -> str:
        full = urljoin(self.base + "/", path.lstrip("/")) if not urlsplit(path).scheme else path
        self.guard(full)
        return full

    def guard(self, url: str) -> None:
        if origin(url) != self._origin:
            raise OffOriginError(f"refusing request to {url!r}: only {self.base} is allowed")

    @property
    def cookies(self) -> httpx.Cookies:
        return self._client.cookies

    def request(
        self, method: str, path: str, *, headers: dict[str, str] | None = None, json=None, session: bool = False
    ) -> httpx.Response:
        """`session=True` uses the cookie jar (login and `session` checks); otherwise no cookie is ever sent."""
        url = self.url(path)
        http = self._client if session else self._plain
        for _ in range(self._max_redirects + 1):
            if not session:
                http.cookies.clear()
            resp = http.request(method, url, headers=headers, json=json)
            if resp.is_redirect and (loc := resp.headers.get("location")):
                url = urljoin(url, loc)
                self.guard(url)  # off-origin redirect: refuse before following
                if resp.status_code in (301, 302, 303):
                    method, json = "GET", None
                continue
            return resp
        raise RuntimeError(f"too many redirects for {path}")

    def close(self) -> None:
        self._client.close()
        self._plain.close()
