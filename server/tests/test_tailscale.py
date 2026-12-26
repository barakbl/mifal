"""`mifal.tailscale` with a fake `tailscale` runner (the real binary is never run)."""

import json
import subprocess

import pytest

from mifal.tailscale import Tailscale, TailscaleError, TsNode, allowed_logins, url_for


def status_json(**over):
    data = {
        "BackendState": "Running",
        "Self": {"DNSName": "Mac.tail1234.ts.net.", "UserID": 7},
        "User": {"7": {"LoginName": "Me@Example.com"}},
        "CertDomains": ["mac.tail1234.ts.net"],
    }
    data.update(over)
    return data


class Fake:
    def __init__(self, status=None, rc=0, missing=False):
        self.calls = []
        self.status = status if status is not None else status_json()
        self.rc = rc
        self.missing = missing

    def __call__(self, args):
        self.calls.append(list(args))
        if self.missing:
            raise FileNotFoundError("tailscale")
        out = json.dumps(self.status) if args[1:3] == ["status", "--json"] else ""
        return subprocess.CompletedProcess(args, self.rc, out, "boom" if self.rc else "")


def test_status_parses_name_and_login():
    node = Tailscale(Fake()).status()
    assert node == TsNode("mac.tail1234.ts.net", "me@example.com")
    assert url_for(node) == "https://mac.tail1234.ts.net:8443"


def test_missing_cli():
    with pytest.raises(TailscaleError, match="not found"):
        Tailscale(Fake(missing=True)).status()


def test_not_logged_in():
    with pytest.raises(TailscaleError, match="tailscale up"):
        Tailscale(Fake(status_json(BackendState="NeedsLogin"))).status()


def test_https_certificates_off():
    with pytest.raises(TailscaleError, match="HTTPS certificates"):
        Tailscale(Fake(status_json(CertDomains=None))).status()


def test_serve_and_off_touch_only_our_entry():
    fake = Fake()
    ts = Tailscale(fake)
    ts.serve(8765)
    ts.off()
    assert fake.calls == [
        ["tailscale", "serve", "--bg", "--https=8443", "http://127.0.0.1:8765"],
        ["tailscale", "serve", "--https=8443", "off"],
    ]
    assert not any(a in ("funnel", "reset") for c in fake.calls for a in c)


def test_serve_failure_is_an_error():
    with pytest.raises(TailscaleError, match="boom"):
        Tailscale(Fake(rc=1)).serve(8765)


def test_allowed_logins_owner_first_and_deduped():
    node = TsNode("a.ts.net", "me@example.com")
    assert allowed_logins(node, ["Other@x.com", "me@example.com", " "]) == ["me@example.com", "other@x.com"]


MINE = "https://mac.tail1234.ts.net:8443 (tailnet only)\n|-- / proxy http://127.0.0.1:8765\n"


def serving(status: str, port: int | None) -> bool:
    return Tailscale(_StatusFake(status)).is_serving(port)


class _StatusFake(Fake):
    def __init__(self, text):
        super().__init__()
        self.text = text

    def __call__(self, args):
        if args[1:3] == ["serve", "status"]:
            return subprocess.CompletedProcess(args, 0, self.text, "")
        return super().__call__(args)


def test_is_serving_needs_our_entry_and_port():
    assert serving(MINE, 8765)
    assert serving(MINE, None)
    assert not serving(MINE, 8766)
    assert not serving(MINE, 876)  # not a prefix match
    assert not serving("", 8765)


def test_is_serving_ignores_a_foreign_backend_on_8443():
    foreign = "https://mac.tail1234.ts.net (tailnet only)\n|-- / proxy http://127.0.0.1:8443\n"
    assert not serving(foreign, 8443)
    assert not serving(foreign, None)
    both = foreign + "\n" + MINE
    assert serving(both, 8765)
    other_port = "https://mac.tail1234.ts.net:9443 (tailnet only)\n|-- / proxy http://127.0.0.1:8765\n"
    assert not serving(other_port, 8765)


def test_status_reads_this_computers_own_tailnet_addresses():
    data = status_json()
    data["Self"]["TailscaleIPs"] = ["100.64.0.1", "fd7a::1"]
    assert Tailscale(Fake(data)).status().ips == ("100.64.0.1", "fd7a::1")


def test_serve_with_a_secret_registers_the_secret_path():
    fake = Fake()
    Tailscale(fake).serve(8765, "s3cret")
    assert fake.calls == [["tailscale", "serve", "--bg", "--https=8443", "http://127.0.0.1:8765/_ts/s3cret"]]


def test_the_serve_entry_with_a_secret_path_is_recognised():
    from mifal.tailscale import serves_status

    status = "https://mac.tail1234.ts.net:8443 (tailnet only)\n|-- / proxy http://127.0.0.1:8765/_ts/s3cret-x_1\n"
    assert serves_status(status, 8765)
    assert not serves_status(status, 9999)
