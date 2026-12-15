"""How `GhCliGitHub` reaches GitHub (docs/phase2.md §4, "Transport").

Two transports with one interface, `request(method, path, body, paginate)` and `raw(path)`:

- `HttpTransport`: one persistent `httpx.Client` against the REST API, with a bounded in-memory ETag cache. An
  unchanged GET answers `304 Not Modified`, which GitHub does not count against the primary rate limit.
- `GhApiTransport`: one `gh api` process per call (the original behaviour), kept as the fallback.

`select_transport` picks one: `MIFAL_GITHUB_TRANSPORT=gh`, or no readable token, selects `gh api`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from collections import OrderedDict, deque
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from ..runtime.ports import GitHubError, GitHubRateLimited
from ..runtime.redact import register_secret

log = logging.getLogger("mifal.github")

TRANSPORT_ENV = "MIFAL_GITHUB_TRANSPORT"
_API_VERSION = "2022-11-28"
_NOT_LOGGED_IN = re.compile(r"not logged in|gh auth login|authentication required|no oauth token", re.I)
_HTTP_STATUS = re.compile(r"HTTP (\d{3})")
_NEXT_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="next"')
_NOT_LOGGED_IN_TEXT = "gh is not logged in: run `gh auth login`"


class _NotFound(GitHubError):
    """HTTP 404 from the API (callers may choose to ignore it)."""


def _tail(text: str, limit: int = 300) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def parse_stream(text: str) -> list[Any]:
    """Parse one or more concatenated JSON values (what `gh api --paginate` prints)."""
    dec = json.JSONDecoder()
    out: list[Any] = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        value, i = dec.raw_decode(text, i)
        out.append(value)
    return out


def merge_pages(values: list[Any]) -> list[Any]:
    merged: list[Any] = []
    for v in values:
        if isinstance(v, list):
            merged.extend(v)
        else:
            merged.append(v)
    return merged


def error_details(payload: Any) -> str:
    """GitHub's `errors` list of a failed request as text ("base invalid"): the part of a 422 that says what is wrong."""
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if not isinstance(errors, list):
        return ""
    parts: list[str] = []
    for e in errors:
        if isinstance(e, str):
            parts.append(e)
        elif isinstance(e, dict):
            text = e.get("message") or " ".join(str(e[k]) for k in ("field", "code") if e.get(k))
            if text:
                parts.append(str(text))
    return "; ".join(dict.fromkeys(parts))


def with_details(message: str, payload: Any) -> str:
    details = error_details(payload)
    return f"{message}: {details}" if message and details else (message or details)


def api_error(status: int, message: str, method: str, path: str) -> GitHubError:
    """The error for an HTTP status; the texts callers match on ("422", "already", the PATCH 404)."""
    text = message or "request failed"
    if status == 404:
        return _NotFound(f"GitHub returned HTTP 404 for {method} {path}: {text}")
    if status in (403, 429) and "rate limit" in text.lower():
        return GitHubRateLimited(f"GitHub rate limit exceeded ({method} {path}): {text}")
    return GitHubError(f"GitHub returned HTTP {status} for {method} {path}: {text}")


def gh_error(method: str, path: str, stdout: str, stderr: str) -> GitHubError:
    """The error for a failed `gh api` (stderr text, with the API error body on stdout)."""
    detail = stderr.strip() or stdout.strip()
    message = ""
    try:
        payload = json.loads(stdout)
        if isinstance(payload, dict):
            message = with_details(str(payload.get("message", "")), payload)
    except ValueError:
        pass
    if _NOT_LOGGED_IN.search(detail):
        return GitHubError(_NOT_LOGGED_IN_TEXT)
    m = _HTTP_STATUS.search(detail)
    status = int(m.group(1)) if m else None
    text = message or _tail(detail) or "request failed"
    if status == 404:
        return _NotFound(f"GitHub returned HTTP 404 for {method} {path}: {text}")
    if status in (403, 429, None) and "rate limit" in f"{message} {detail}".lower():
        return GitHubRateLimited(f"GitHub rate limit exceeded ({method} {path}): {text}")
    if status is not None:
        return GitHubError(f"GitHub returned HTTP {status} for {method} {path}: {text}")
    return GitHubError(f"gh api {method} {path} failed: {text}")


# ---------------------------------------------------------------------------------------- gh api


class GhApiTransport:
    """One `gh api` process per call."""

    name = "gh"
    label = "gh CLI"

    def __init__(self, gh: str = "gh", cwd: Path | None = None, timeout_s: float = 60, fallback_reason: str | None = None) -> None:
        self._gh = gh
        self._cwd = cwd
        self._timeout = timeout_s
        self.fallback_reason = fallback_reason

    def request(self, method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
        cmd = [self._gh, "api", "-X", method, path]
        if paginate:
            cmd.append("--paginate")
        if body is not None:
            cmd += ["--input", "-"]
        try:
            proc = subprocess.run(
                cmd,
                input=json.dumps(body) if body is not None else None,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                cwd=self._cwd,
            )
        except FileNotFoundError as e:
            raise GitHubError("GitHub CLI (gh) is not installed") from e
        except subprocess.TimeoutExpired as e:
            raise GitHubError(f"GitHub request timed out after {self._timeout:g}s ({method} {path})") from e
        if proc.returncode != 0:
            err = gh_error(method, path, proc.stdout, proc.stderr)
            if isinstance(err, GitHubRateLimited):
                err.reset_at = self._core_reset()
            raise err
        text = proc.stdout.strip()
        if not text:
            return None
        try:
            values = parse_stream(text)
        except ValueError as e:
            raise GitHubError(f"Unexpected response from gh ({method} {path})") from e
        return merge_pages(values) if paginate else values[0]

    def raw(self, path: str) -> bytes:
        """GET `path` and return the body as it is (an artifact zip, a job log)."""
        try:
            proc = subprocess.run([self._gh, "api", "-X", "GET", path], capture_output=True, timeout=self._timeout,
                                  cwd=self._cwd)
        except FileNotFoundError as e:
            raise GitHubError("GitHub CLI (gh) is not installed") from e
        except subprocess.TimeoutExpired as e:
            raise GitHubError(f"GitHub request timed out after {self._timeout:g}s (GET {path})") from e
        if proc.returncode != 0:
            raise gh_error("GET", path, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace"))
        return proc.stdout

    def _core_reset(self) -> datetime | None:
        """When the REST quota refills, if it is used up. `GET rate_limit` itself does not count against it. None when
        the quota is not empty (a secondary rate limit, which clears within a minute) or the call fails."""
        try:
            proc = subprocess.run(
                [self._gh, "api", "-X", "GET", "rate_limit"], capture_output=True, text=True, timeout=self._timeout, cwd=self._cwd
            )
            core = json.loads(proc.stdout)["resources"]["core"]
            if proc.returncode != 0 or int(core["remaining"]) > 0:
                return None
            return datetime.fromtimestamp(int(core["reset"]), timezone.utc)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return None

    def stats(self) -> dict[str, Any] | None:
        return None


# ---------------------------------------------------------------------------------------- http


class _Cached:
    __slots__ = ("etag", "data", "next_url", "size")

    def __init__(self, etag: str, data: Any, next_url: str | None, size: int) -> None:
        self.etag, self.data, self.next_url, self.size = etag, data, next_url, size


def read_token(gh: str = "gh", host: str | None = None, timeout_s: float = 10) -> str | None:
    """`gh auth token` (None when gh is missing, not logged in, or prints nothing)."""
    cmd = [gh, "auth", "token"] + (["--hostname", host] if host else [])
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except (OSError, subprocess.SubprocessError):
        return None
    token = proc.stdout.strip()
    return token if proc.returncode == 0 and token else None


def api_host() -> str:
    return os.environ.get("GH_HOST") or "github.com"


def base_url_for(host: str) -> str:
    return "https://api.github.com" if host == "github.com" else f"https://{host}/api/v3"


class HttpTransport:
    """A persistent `httpx.Client` with a bounded in-memory ETag cache and call statistics."""

    name = "http"
    label = "http (ETag)"
    fallback_reason = None

    def __init__(
        self,
        base_url: str,
        token_source: Callable[[], str | None],
        timeout_s: float = 60,
        max_entries: int = 512,
        max_bytes: int = 16 * 1024 * 1024,
        retry_after_cap_s: float = 10,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token_source = token_source
        self._timeout = timeout_s
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._retry_after_cap = retry_after_cap_s
        self._sleep = sleep
        self._client = httpx.Client(timeout=httpx.Timeout(timeout_s), follow_redirects=True)
        self._lock = threading.Lock()
        self._token: str | None = None
        self._cache: OrderedDict[str, _Cached] = OrderedDict()
        self._cache_bytes = 0
        self._calls: deque[tuple[float, bool]] = deque()  # (time, was 304)
        self._remaining: int | None = None
        self._limit: int | None = None
        self._reset: int | None = None

    # -- token

    def _get_token(self, refresh: bool = False) -> str:
        with self._lock:
            if self._token is None or refresh:
                token = self._token_source()
                if not token:
                    raise GitHubError(_NOT_LOGGED_IN_TEXT)
                register_secret(token)
                self._token = token
            return self._token

    # -- cache

    def _cache_get(self, url: str) -> _Cached | None:
        with self._lock:
            hit = self._cache.get(url)
            if hit is not None:
                self._cache.move_to_end(url)
            return hit

    def _cache_put(self, url: str, entry: _Cached) -> None:
        with self._lock:
            old = self._cache.pop(url, None)
            if old is not None:
                self._cache_bytes -= old.size
            if entry.size > self._max_bytes:
                return
            self._cache[url] = entry
            self._cache_bytes += entry.size
            while self._cache and (len(self._cache) > self._max_entries or self._cache_bytes > self._max_bytes):
                _, evicted = self._cache.popitem(last=False)
                self._cache_bytes -= evicted.size

    def _cache_drop(self, url: str) -> None:
        with self._lock:
            old = self._cache.pop(url, None)
            if old is not None:
                self._cache_bytes -= old.size

    # -- stats

    def _note(self, resp: httpx.Response) -> None:
        now = time.time()
        with self._lock:
            self._calls.append((now, resp.status_code == 304))
            self._prune(now)
            for header, attr in (("x-ratelimit-remaining", "_remaining"), ("x-ratelimit-limit", "_limit"),
                                 ("x-ratelimit-reset", "_reset")):
                try:
                    setattr(self, attr, int(resp.headers[header]))
                except (KeyError, ValueError):
                    pass

    def _prune(self, now: float) -> None:
        while self._calls and self._calls[0][0] < now - 3600:
            self._calls.popleft()

    def stats(self) -> dict[str, Any]:
        with self._lock:
            self._prune(time.time())
            calls = len(self._calls)
            not_modified = sum(1 for _, nm in self._calls if nm)
            return {"calls_1h": calls, "not_modified_1h": not_modified, "remaining": self._remaining,
                    "limit": self._limit, "reset": self._reset}

    # -- requests

    def _send(self, method: str, url: str, path: str, body: Any, etag: str | None) -> httpx.Response:
        """One request; a dropped connection is retried once (GET/HEAD always, a write only when the connect failed), a
        401 re-reads the token and retries once."""
        refreshed = False
        dropped = False
        while True:
            headers = {
                "Authorization": f"Bearer {self._get_token(refresh=False)}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": _API_VERSION,
                "User-Agent": "mifal",
            }
            if etag:
                headers["If-None-Match"] = etag
            try:
                resp = self._client.request(method, url, headers=headers, json=body)
            except httpx.TimeoutException as e:
                if isinstance(e, httpx.ConnectTimeout) and not dropped:  # never reached GitHub: safe for any method
                    dropped = True
                    continue
                raise GitHubError(f"GitHub request timed out after {self._timeout:g}s ({method} {path})") from e
            except httpx.TransportError as e:
                # a write that may have reached GitHub is not repeated; only a failed connect is safe to retry
                safe = method in ("GET", "HEAD") or isinstance(e, httpx.ConnectError)
                if dropped or not safe:
                    raise GitHubError(f"GitHub request failed ({method} {path}): {type(e).__name__}: {e}") from e
                dropped = True
                continue
            self._note(resp)
            if resp.status_code == 401 and not refreshed:
                refreshed = True
                self._get_token(refresh=True)
                continue
            return resp

    @staticmethod
    def _message(resp: httpx.Response) -> str:
        try:
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("message"):
                return with_details(str(payload["message"]), payload)
        except ValueError:
            pass
        return _tail(resp.text)

    def _fail(self, resp: httpx.Response, method: str, path: str) -> GitHubError:
        status = resp.status_code
        message = self._message(resp)
        if status == 401:
            return GitHubError(_NOT_LOGGED_IN_TEXT)
        if status in (403, 429):
            lowered = message.lower()
            exhausted = resp.headers.get("x-ratelimit-remaining") == "0"
            if exhausted or "rate limit" in lowered or resp.headers.get("retry-after"):
                reset_at: datetime | None = None
                retry_after = resp.headers.get("retry-after")
                if exhausted and resp.headers.get("x-ratelimit-reset", "").isdigit():
                    reset_at = datetime.fromtimestamp(int(resp.headers["x-ratelimit-reset"]), timezone.utc)
                elif retry_after and retry_after.isdigit():
                    reset_at = datetime.now(timezone.utc) + timedelta(seconds=int(retry_after))
                if reset_at is None:
                    reset_at = self._core_reset() or datetime.now(timezone.utc) + timedelta(seconds=60)
                return GitHubRateLimited(
                    f"GitHub rate limit exceeded ({method} {path}): {message or 'rate limit'}", reset_at)
        return api_error(status, message, method, path)

    def _core_reset(self) -> datetime | None:
        """When the REST quota refills, if it is used up (`GET rate_limit` does not count against it). None when quota
        is left or the call fails. Not sent through `_send`, so it cannot recurse."""
        try:
            resp = self._client.get(f"{self._base}/rate_limit", headers={
                "Authorization": f"Bearer {self._get_token(refresh=False)}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": _API_VERSION,
                "User-Agent": "mifal",
            })
            core = resp.json()["resources"]["core"]
            if resp.status_code != 200 or int(core["remaining"]) > 0:
                return None
            return datetime.fromtimestamp(int(core["reset"]), timezone.utc)
        except (httpx.HTTPError, GitHubError, ValueError, KeyError, TypeError):
            return None

    def _retry_after(self, resp: httpx.Response) -> float | None:
        """Seconds to wait when this is a short secondary limit (Retry-After within the cap), else None."""
        if resp.status_code not in (403, 429):
            return None
        value = resp.headers.get("retry-after", "")
        if not value.isdigit() or resp.headers.get("x-ratelimit-remaining") == "0":
            return None
        seconds = float(value)
        return seconds if seconds <= self._retry_after_cap else None

    def _page(self, method: str, url: str, path: str, body: Any) -> tuple[Any, str | None]:
        """One request (GET: conditional). Returns the parsed body and the next page URL."""
        cached = self._cache_get(url) if method == "GET" else None
        waited = False
        while True:
            resp = self._send(method, url, path, body, cached.etag if cached else None)
            if resp.status_code == 304 and cached is not None:
                return deepcopy(cached.data), cached.next_url
            if resp.status_code >= 400:
                wait = None if waited else self._retry_after(resp)
                if wait is not None:
                    waited = True
                    self._sleep(wait)
                    continue
                raise self._fail(resp, method, path)
            break
        text = resp.text.strip()
        if not text:
            return None, None
        try:
            data = resp.json()
        except ValueError as e:
            raise GitHubError(f"Unexpected response from GitHub ({method} {path})") from e
        next_url = None
        m = _NEXT_LINK.search(resp.headers.get("link", ""))
        if m:
            next_url = m.group(1)
        if method == "GET":
            etag = resp.headers.get("etag")
            if etag:
                self._cache_put(url, _Cached(etag, deepcopy(data), next_url, len(resp.content)))
            else:
                self._cache_drop(url)
        return data, next_url

    def request(self, method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
        url = f"{self._base}/{path.lstrip('/')}"
        data, next_url = self._page(method, url, path, body)
        if not paginate:
            return data
        values = [data]
        seen = {url}
        while next_url and next_url not in seen:
            seen.add(next_url)
            data, next_url = self._page(method, next_url, path, body)
            values.append(data)
        return merge_pages([v for v in values if v is not None])

    def raw(self, path: str) -> bytes:
        url = f"{self._base}/{path.lstrip('/')}"
        resp = self._send("GET", url, path, None, None)
        if resp.status_code >= 400:
            raise self._fail(resp, "GET", path)
        return resp.content

    def close(self) -> None:
        self._client.close()


# ---------------------------------------------------------------------------------------- selection

_logged = False
_shared: dict[str, HttpTransport] = {}
_shared_lock = threading.Lock()


def _log_once(transport: Any) -> None:
    global _logged
    with _shared_lock:
        if _logged:
            return
        _logged = True
    if transport.name == "http":
        log.info("GitHub transport: http (persistent connection, ETag conditional requests)")
    else:
        why = f" ({transport.fallback_reason})" if transport.fallback_reason else ""
        log.info("GitHub transport: gh CLI%s", why)


def select_transport(gh: str = "gh", cwd: Path | None = None, timeout_s: float = 60) -> GhApiTransport | HttpTransport:
    """`gh api` when `MIFAL_GITHUB_TRANSPORT=gh` or no token can be read, else the shared HTTP transport."""
    if os.environ.get(TRANSPORT_ENV, "").strip().lower() == "gh":
        t: GhApiTransport | HttpTransport = GhApiTransport(gh, cwd, timeout_s, f"{TRANSPORT_ENV}=gh")
        _log_once(t)
        return t
    host = api_host()
    with _shared_lock:
        shared = _shared.get(host)
    if shared is not None:
        return shared
    token = read_token(gh, host if host != "github.com" else None)
    if token is None:
        t = GhApiTransport(gh, cwd, timeout_s, "no token from `gh auth token`")
        _log_once(t)
        return t
    register_secret(token)
    http = HttpTransport(base_url_for(host), lambda: read_token(gh, host if host != "github.com" else None), timeout_s)
    http._token = token
    with _shared_lock:
        http = _shared.setdefault(host, http)
    _log_once(http)
    return http


def reset_for_tests() -> None:
    """Forget the shared transport and the once-only log flag."""
    global _logged
    with _shared_lock:
        for t in _shared.values():
            t.close()
        _shared.clear()
        _logged = False


__all__ = [
    "GhApiTransport", "HttpTransport", "select_transport", "api_error", "gh_error", "parse_stream", "read_token",
    "TRANSPORT_ENV", "reset_for_tests",
]
