"""The HTTP transport against a local server (no test calls GitHub), the selection and the token handling."""

from __future__ import annotations

import json
import logging
import threading
from datetime import timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

import pytest

from mifal.github import transport as tr
from mifal.github.gh import GhCliGitHub
from mifal.github.transport import GhApiTransport, HttpTransport, select_transport
from mifal.runtime.ports import GitHubError, GitHubRateLimited
from mifal.runtime.redact import Redactor

TOKEN = "tok_custom_shape_0123456789"


class Server:
    """A scripted API: `routes[(method, path)]` is a callable (handler) -> (status, headers, body | None)."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Callable[[BaseHTTPRequestHandler], tuple[int, dict[str, str], Any]]] = {}
        self.requests: list[dict[str, Any]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:  # noqa: D401
                pass

            def _serve(self) -> None:
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n) if n else b""
                outer.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                                       "body": body})
                fn = outer.routes.get((self.command, self.path))
                if fn is None:
                    status, headers, payload = 404, {}, {"message": "Not Found"}
                else:
                    status, headers, payload = fn(self)
                if payload == "DROP":
                    self.connection.close()
                    return
                raw = b"" if payload is None else (payload if isinstance(payload, bytes) else json.dumps(payload).encode())
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _serve

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


def make(server: Server, **kw: Any) -> HttpTransport:
    kw.setdefault("token_source", lambda: TOKEN)
    kw.setdefault("sleep", lambda s: None)
    return HttpTransport(server.url, **kw)


def etag_route(state: dict[str, Any]):
    def route(h: BaseHTTPRequestHandler):
        if h.headers.get("If-None-Match") == state["etag"]:
            return 304, {"ETag": state["etag"]}, None
        return 200, {"ETag": state["etag"], "X-RateLimit-Remaining": "4000", "X-RateLimit-Limit": "5000"}, state["body"]
    return route


def test_conditional_request_returns_stored_body(server):
    state = {"etag": '"a"', "body": [{"n": 1}]}
    server.routes[("GET", "/repos/o/r/issues")] = etag_route(state)
    t = make(server)
    assert t.request("GET", "repos/o/r/issues") == [{"n": 1}]
    assert "If-None-Match" not in server.requests[0]["headers"]
    assert t.request("GET", "repos/o/r/issues") == [{"n": 1}]
    assert server.requests[1]["headers"]["If-None-Match"] == '"a"'
    stats = t.stats()
    assert stats["calls_1h"] == 2 and stats["not_modified_1h"] == 1 and stats["remaining"] == 4000


def test_changed_resource_replaces_stored_answer(server):
    state = {"etag": '"a"', "body": {"v": 1}}
    server.routes[("GET", "/x")] = etag_route(state)
    t = make(server)
    assert t.request("GET", "x") == {"v": 1}
    state.update(etag='"b"', body={"v": 2})
    assert t.request("GET", "x") == {"v": 2}
    assert t.request("GET", "x") == {"v": 2}
    assert [r["headers"].get("If-None-Match") for r in server.requests] == [None, '"a"', '"b"']


def test_sends_token_and_api_headers(server):
    server.routes[("GET", "/x")] = lambda h: (200, {}, {})
    make(server).request("GET", "x")
    h = server.requests[0]["headers"]
    assert h["Authorization"] == f"Bearer {TOKEN}"
    assert h["Accept"] == "application/vnd.github+json"


def test_pagination_follows_link_and_each_page_is_conditional(server):
    def page1(h):
        return 200, {"ETag": '"p1"', "Link": f'<{server.url}/list?page=2>; rel="next"'}, [1, 2]

    def page2(h):
        if h.headers.get("If-None-Match") == '"p2"':
            return 304, {}, None
        return 200, {"ETag": '"p2"'}, [3]

    server.routes[("GET", "/list")] = lambda h: page1(h) if h.headers.get("If-None-Match") != '"p1"' else (
        304, {}, None)
    server.routes[("GET", "/list?page=2")] = page2
    t = make(server)
    assert t.request("GET", "list", paginate=True) == [1, 2, 3]
    assert t.request("GET", "list", paginate=True) == [1, 2, 3]  # the 304 first page still leads to page 2
    assert t.stats()["not_modified_1h"] == 2


def test_body_and_empty_answer(server):
    def post(h):
        return 201, {}, {"id": 5}

    server.routes[("POST", "/things")] = post
    server.routes[("DELETE", "/things/5")] = lambda h: (204, {}, None)
    t = make(server)
    assert t.request("POST", "things", {"a": 1}) == {"id": 5}
    assert json.loads(server.requests[0]["body"]) == {"a": 1}
    assert t.request("DELETE", "things/5") is None


def test_not_found_text(server):
    t = make(server)
    with pytest.raises(GitHubError) as e:
        t.request("PATCH", "repos/o/r/issues/comments/9", {"body": "x"})
    assert isinstance(e.value, tr._NotFound)
    assert str(e.value) == "GitHub returned HTTP 404 for PATCH repos/o/r/issues/comments/9: Not Found"


def test_http_error_text(server):
    server.routes[("POST", "/x")] = lambda h: (422, {}, {"message": "Validation Failed: already exists"})
    with pytest.raises(GitHubError) as e:
        make(server).request("POST", "x", {})
    assert str(e.value) == "GitHub returned HTTP 422 for POST x: Validation Failed: already exists"


def test_primary_rate_limit_has_reset(server):
    server.routes[("GET", "/x")] = lambda h: (
        403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1900000000"},
        {"message": "API rate limit exceeded for user"})
    with pytest.raises(GitHubRateLimited) as e:
        make(server).request("GET", "x")
    assert e.value.reset_at is not None and int(e.value.reset_at.replace(tzinfo=timezone.utc).timestamp()) == 1900000000
    assert str(e.value).startswith("GitHub rate limit exceeded (GET x): ")


def test_secondary_limit_short_retry_after_is_waited_once(server):
    calls = {"n": 0}

    def route(h):
        calls["n"] += 1
        if calls["n"] == 1:
            return 403, {"Retry-After": "2"}, {"message": "You have exceeded a secondary rate limit"}
        return 200, {}, {"ok": True}

    server.routes[("GET", "/x")] = route
    slept: list[float] = []
    t = make(server, sleep=slept.append)
    assert t.request("GET", "x") == {"ok": True}
    assert slept == [2.0]


def test_secondary_limit_long_retry_after_raises(server):
    server.routes[("GET", "/x")] = lambda h: (429, {"Retry-After": "120"}, {"message": "secondary rate limit"})
    slept: list[float] = []
    with pytest.raises(GitHubRateLimited) as e:
        make(server, sleep=slept.append).request("GET", "x")
    assert slept == [] and e.value.reset_at is not None


def test_secondary_limit_persisting_after_wait_raises(server):
    server.routes[("GET", "/x")] = lambda h: (403, {"Retry-After": "1"}, {"message": "secondary rate limit"})
    with pytest.raises(GitHubRateLimited):
        make(server).request("GET", "x")
    assert len(server.requests) == 2


def test_timeout_text(server):
    import time

    def slow(h):
        time.sleep(0.6)
        return 200, {}, {}

    server.routes[("GET", "/x")] = slow
    with pytest.raises(GitHubError) as e:
        make(server, timeout_s=0.1).request("GET", "x")
    assert str(e.value) == "GitHub request timed out after 0.1s (GET x)"


def test_dropped_connection_retried_once(server):
    calls = {"n": 0}

    def route(h):
        calls["n"] += 1
        return (200, {}, {"ok": 1}) if calls["n"] == 2 else (200, {}, "DROP")

    server.routes[("GET", "/x")] = route
    assert make(server).request("GET", "x") == {"ok": 1}
    assert calls["n"] == 2


def test_dropped_connection_twice_raises(server):
    server.routes[("GET", "/x")] = lambda h: (200, {}, "DROP")
    with pytest.raises(GitHubError) as e:
        make(server).request("GET", "x")
    assert "GitHub request failed (GET x)" in str(e.value)
    assert len(server.requests) == 2


def test_a_write_is_not_retried_after_a_dropped_connection(server):
    server.routes[("POST", "/x")] = lambda h: (200, {}, "DROP")
    with pytest.raises(GitHubError, match=r"GitHub request failed \(POST x\)"):
        make(server).request("POST", "x", {"a": 1})
    assert len(server.requests) == 1


def test_a_write_is_retried_when_the_connection_was_never_made() -> None:
    import socket

    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    t = HttpTransport(f"http://127.0.0.1:{port}", token_source=lambda: TOKEN, sleep=lambda s: None)
    sent: list[str] = []
    real = t._client.request

    def spy(*a, **k):
        sent.append(a[0])
        return real(*a, **k)

    t._client.request = spy  # type: ignore[method-assign]
    with pytest.raises(GitHubError):
        t.request("POST", "x", {})
    assert sent == ["POST", "POST"]


def test_rate_limit_without_headers_looks_up_the_reset(server):
    server.routes[("GET", "/x")] = lambda h: (403, {}, {"message": "API rate limit exceeded"})
    server.routes[("GET", "/rate_limit")] = lambda h: (
        200, {}, {"resources": {"core": {"remaining": 0, "reset": 1900000000}}})
    with pytest.raises(GitHubRateLimited) as e:
        make(server).request("GET", "x")
    assert e.value.reset_at is not None and int(e.value.reset_at.timestamp()) == 1900000000


def test_rate_limit_without_headers_and_with_quota_left_still_has_a_reset(server):
    server.routes[("GET", "/x")] = lambda h: (403, {}, {"message": "secondary rate limit"})
    server.routes[("GET", "/rate_limit")] = lambda h: (
        200, {}, {"resources": {"core": {"remaining": 10, "reset": 1900000000}}})
    with pytest.raises(GitHubRateLimited) as e:
        make(server).request("GET", "x")
    assert e.value.reset_at is not None


def test_mutating_a_result_leaves_the_cache_intact(server):
    state = {"etag": '"a"', "body": {"items": [1, 2]}}
    server.routes[("GET", "/x")] = etag_route(state)
    t = make(server)
    first = t.request("GET", "x")  # a 200: stored
    first["items"].append(99)
    second = t.request("GET", "x")  # a 304: served from the cache
    assert second == {"items": [1, 2]}
    second["items"].clear()
    assert t.request("GET", "x") == {"items": [1, 2]}


def test_401_rereads_token_once(server):
    tokens = iter(["old_token_value_1", "new_token_value_2"])

    def route(h):
        return (200, {}, {"ok": 1}) if h.headers["Authorization"] == "Bearer new_token_value_2" else (
            401, {}, {"message": "Bad credentials"})

    server.routes[("GET", "/x")] = route
    assert make(server, token_source=lambda: next(tokens)).request("GET", "x") == {"ok": 1}


def test_401_after_refresh_is_not_logged_in(server):
    server.routes[("GET", "/x")] = lambda h: (401, {}, {"message": "Bad credentials"})
    with pytest.raises(GitHubError, match="not logged in"):
        make(server).request("GET", "x")
    assert len(server.requests) == 2


def test_no_token_raises(server):
    with pytest.raises(GitHubError, match="not logged in"):
        make(server, token_source=lambda: None).request("GET", "x")


def test_raw_returns_bytes(server):
    server.routes[("GET", "/zip")] = lambda h: (200, {}, b"PK\x03\x04binary")
    assert make(server).raw("zip") == b"PK\x03\x04binary"


def test_cache_bounded_by_entries(server):
    for i in range(5):
        server.routes[("GET", f"/r{i}")] = etag_route({"etag": f'"{i}"', "body": {"i": i}})
    t = make(server, max_entries=3)
    for i in range(5):
        t.request("GET", f"r{i}")
    assert list(t._cache) == [f"{server.url}/r{i}" for i in (2, 3, 4)]


def test_cache_bounded_by_bytes(server):
    for i in range(3):
        server.routes[("GET", f"/r{i}")] = etag_route({"etag": f'"{i}"', "body": {"pad": "x" * 100}})
    t = make(server, max_bytes=250)
    for i in range(3):
        t.request("GET", f"r{i}")
    assert len(t._cache) == 2 and t._cache_bytes <= 250


def test_stats_empty_and_pruned(server):
    t = make(server)
    assert t.stats()["calls_1h"] == 0
    server.routes[("GET", "/x")] = lambda h: (200, {}, {})
    t.request("GET", "x")
    t._calls[0] = (t._calls[0][0] - 4000, False)
    assert t.stats()["calls_1h"] == 0


def test_token_not_in_logs_or_redacted_text(server, caplog):
    caplog.set_level(logging.DEBUG)
    server.routes[("GET", "/x")] = lambda h: (500, {}, {"message": "boom"})
    t = make(server)
    with pytest.raises(GitHubError):
        t.request("GET", "x")
    assert TOKEN not in caplog.text
    assert TOKEN not in Redactor(env={}).text(f"header Authorization: {TOKEN}")


# ------------------------------------------------------------------ selection


@pytest.fixture
def fresh(monkeypatch):
    tr.reset_for_tests()
    monkeypatch.delenv(tr.TRANSPORT_ENV, raising=False)
    monkeypatch.delenv("GH_HOST", raising=False)
    yield
    tr.reset_for_tests()


def test_env_selects_gh_transport(fresh, monkeypatch, caplog):
    monkeypatch.setenv(tr.TRANSPORT_ENV, "gh")
    monkeypatch.setattr(tr, "read_token", lambda *a, **k: pytest.fail("must not read a token"))
    caplog.set_level(logging.INFO, logger="mifal.github")
    assert isinstance(select_transport(), GhApiTransport)
    assert isinstance(select_transport(), GhApiTransport)
    assert [r.getMessage() for r in caplog.records].count("GitHub transport: gh CLI (MIFAL_GITHUB_TRANSPORT=gh)") == 1


def test_no_token_falls_back(fresh, monkeypatch, caplog):
    monkeypatch.setattr(tr, "read_token", lambda *a, **k: None)
    caplog.set_level(logging.INFO, logger="mifal.github")
    t = select_transport()
    assert isinstance(t, GhApiTransport) and t.fallback_reason
    assert len([r for r in caplog.records if r.name == "mifal.github"]) == 1


def test_token_selects_http_and_is_shared(fresh, monkeypatch, caplog):
    monkeypatch.setattr(tr, "read_token", lambda *a, **k: TOKEN)
    caplog.set_level(logging.INFO, logger="mifal.github")
    a = select_transport()
    assert isinstance(a, HttpTransport) and select_transport() is a
    assert TOKEN not in caplog.text
    assert TOKEN not in Redactor(env={}).text(f"x {TOKEN} y")


def test_host_follows_gh_host(monkeypatch):
    monkeypatch.setenv("GH_HOST", "ghe.example.com")
    assert tr.base_url_for(tr.api_host()) == "https://ghe.example.com/api/v3"
    assert tr.base_url_for("github.com") == "https://api.github.com"


def test_custom_gh_binary_uses_process_transport(fresh):
    assert isinstance(GhCliGitHub("a/b", gh="/nonexistent/gh")._transport, GhApiTransport)


# ------------------------------------------------------------------ the adapter over HTTP


def test_adapter_over_http(server):
    server.routes[("GET", "/repos/a/b")] = lambda h: (200, {}, {"default_branch": "trunk", "html_url": "u"})
    server.routes[("GET", "/user")] = lambda h: (200, {}, {"login": "me"})
    gh = GhCliGitHub("a/b", transport=make(server))
    info = gh.repo()
    assert info.default_branch == "trunk" and info.viewer_login == "me"
    assert gh.transport_name() == "http (ETag)"
    assert gh.transport_stats()["calls_1h"] == 2


def test_adapter_missing_issue_is_not_found(server):
    gh = GhCliGitHub("a/b", transport=make(server))
    with pytest.raises(GitHubError, match="HTTP 404"):
        gh.get_issue(7)


def test_register_secret_hides_a_custom_token_shape():
    from mifal.runtime.redact import register_secret

    register_secret("custom-shape-secret-77")
    assert Redactor(env={}).text("a custom-shape-secret-77 b") == "a «redacted» b"
