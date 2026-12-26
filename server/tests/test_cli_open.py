"""`mifal open` and the signing of the CLI's writing calls (docs/security.md)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from typer.testing import CliRunner

from mifal import cli, owner_key
from mifal import issue_client as ic
from mifal.cli import app

runner = CliRunner()


class _Recorder(BaseHTTPRequestHandler):
    seen: list[dict] = []

    def _answer(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        self.rfile.read(length)
        type(self).seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers)})
        body = json.dumps({"code": "abc", "url": "http://127.0.0.1:1/connect#abc", "expires_at": "t"}).encode()
        self.send_response(201)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_PUT = do_GET = _answer

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def server():
    _Recorder.seen = []
    httpd = HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=httpd.serve_forever, name="mifal-test-recorder", daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(5)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


def test_a_writing_call_is_signed_and_the_key_is_not_sent(home, server):
    key, _ = owner_key.load_or_create(home)
    ic.Client(server, "r", home).request("POST", "/x", {"a": 1})
    sent = _Recorder.seen[0]["headers"]
    sig = sent[next(k for k in sent if k.lower() == owner_key.SIGNATURE_HEADER)]
    assert sig.startswith("v1.") and key not in json.dumps(_Recorder.seen)
    ok = owner_key.OwnerKey(key, "s" * 20)
    assert ok.signature_valid(sig, "POST", "/api/repos/r/x", b'{"a": 1}')


def test_a_reading_call_is_not_signed(home, server):
    owner_key.load_or_create(home)
    ic.Client(server, "r", home).request("GET", "/x")
    assert not any(k.lower() == owner_key.SIGNATURE_HEADER for k in _Recorder.seen[0]["headers"])


def test_inside_an_agent_the_key_is_not_read_or_sent(home, server, monkeypatch):
    owner_key.load_or_create(home)
    monkeypatch.setenv("MIFAL_AGENT", "1")
    ic.Client(server, "r", home).request("POST", "/x", {})
    headers = {k.lower(): v for k, v in _Recorder.seen[0]["headers"].items()}
    assert owner_key.SIGNATURE_HEADER not in headers and headers["x-mifal-agent"] == "1"


def test_open_prints_the_link(home, server):
    owner_key.load_or_create(home)
    result = runner.invoke(app, ["open", "--print", "--url", server, "--home", str(home)])
    assert result.exit_code == 0 and "/connect#abc" in result.stdout
    assert _Recorder.seen[0]["path"] == "/api/owner/codes"


def test_open_is_refused_inside_an_agent(home, monkeypatch):
    monkeypatch.setenv("MIFAL_AGENT", "1")
    result = runner.invoke(app, ["open", "--print", "--home", str(home)])
    assert result.exit_code == 5 and "next:" in result.output


def test_open_dry_run_changes_nothing(home, server):
    result = runner.invoke(app, ["open", "--dry-run", "--url", server, "--home", str(home)])
    assert result.exit_code == 0 and _Recorder.seen == []


def test_a_401_from_the_server_is_an_error_line(home, monkeypatch):
    def refused(fn):
        raise ic.ApiError(401, "no", "owner_key_needed")

    monkeypatch.setattr(cli, "_server_client", lambda url, home_: type("C", (), {"post_global": staticmethod(lambda p: refused(None))})())
    result = runner.invoke(app, ["open", "--print", "--home", str(home)])
    assert result.exit_code == 5 and "error: the server did not accept the owner key" in result.output
