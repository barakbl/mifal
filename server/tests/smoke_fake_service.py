"""A fake deployed service for the smoke runner tests: toggle contract, session, a few API routes, a two-page flow."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

TOKEN = "smoke-token-0123456789abcdef"
SESSION = "sess-cookie-value-42"


class FakeService:
    def __init__(self) -> None:
        self.toggles: dict[str, str] = {"newflow": "off"}
        self.toggle_log: list[tuple[str, str]] = []
        self.paths: list[str] = []
        self.fail_toggle_set = False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:  # noqa: D401
                pass

            def _send(self, code: int, body: str | dict, ctype: str = "application/json", headers: dict | None = None):
                raw = (json.dumps(body) if isinstance(body, dict) else body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def _authed_token(self) -> bool:
                return self.headers.get("Authorization") == f"Bearer {TOKEN}"

            def _authed_session(self) -> bool:
                return f"sid={SESSION}" in (self.headers.get("Cookie") or "")

            def _body(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}") if n else {}

            def do_GET(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                outer.paths.append(f"GET {path}")
                if path.startswith("/__mifal/toggles/"):
                    if not self._authed_token():
                        return self._send(401, {"error": "no"})
                    return self._send(200, {"state": outer.toggles.get(path.rsplit("/", 1)[1], "off")})
                if path == "/":
                    return self._send(200, "<html><body><h1>home</h1><a href='/flow/page1'>start</a></body></html>", "text/html")
                if path == "/api/health":
                    return self._send(200, {"status": "ok", "version": {"n": 1}, "items": [{"id": 7}]})
                if path == "/api/feature":  # healthy with the toggle Off, broken once the feature is on
                    return self._send(200 if outer.toggles["newflow"] == "off" else 500, {"feature": outer.toggles["newflow"]})
                if path == "/api/slow":
                    time.sleep(1.0)
                    return self._send(200, {"status": "ok"})
                if path == "/api/hang":
                    time.sleep(5)
                    return self._send(200, {})
                if path == "/api/broken":
                    return self._send(500, {"error": "boom"})
                if path == "/api/me":
                    if not self._authed_session():
                        return self._send(401, {"error": "login"})
                    return self._send(200, {"user": "smoke"})
                if path == "/api/echo-auth":
                    return self._send(200, {"auth": self.headers.get("Authorization", "")})
                if path == "/api/private":
                    return self._send(200 if self._authed_token() else 401, {"ok": self._authed_token()})
                if path == "/redirect-away":
                    return self._send(302, "", headers={"Location": "http://127.0.0.1:9/elsewhere"})
                if path == "/flow/page1":
                    return self._send(200, "<html><body><h1>Page one</h1><a id='next' href='/flow/page2'>Next</a></body></html>", "text/html")
                if path == "/flow/page2":
                    state = outer.toggles["newflow"]
                    text = "Feature is on" if state != "off" else "Base page"
                    return self._send(200, f"<html><body><h1 id='t'>{text}</h1></body></html>", "text/html")
                if path == "/flow/me":
                    return self._send(200, f"<html><body><p id='who'>{'in' if self._authed_session() else 'out'}</p></body></html>", "text/html")
                self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                outer.paths.append(f"POST {path}")
                if path == "/__mifal/session":
                    if not self._authed_token():
                        return self._send(401, {"error": "bad token"})
                    return self._send(204, "", headers={"Set-Cookie": f"sid={SESSION}; Path=/; HttpOnly"})
                self._send(404, {"error": "not found"})

            def do_PUT(self) -> None:  # noqa: N802
                path = urlsplit(self.path).path
                outer.paths.append(f"PUT {path}")
                if path.startswith("/__mifal/toggles/") and self._authed_token():
                    if outer.fail_toggle_set:
                        return self._send(500, {"error": "nope"})
                    name = path.rsplit("/", 1)[1]
                    state = self._body()["state"]
                    outer.toggles[name] = state
                    outer.toggle_log.append((name, state))
                    return self._send(200, {"name": name, "state": state})
                self._send(401, {"error": "no"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> FakeService:
        self._thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
