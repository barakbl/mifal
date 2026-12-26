"""`mifal ui --tailscale`, `mifal tailscale off` and the service setting, with a fake runner."""

import json
import subprocess

from typer.testing import CliRunner

from mifal import cli, tailscale
from mifal.home import load_global_settings, open_home, save_global_settings

runner = CliRunner()


class Fake:
    def __init__(self, backend="Running", serving=False):
        self.calls = []
        self.backend = backend
        self.serving = serving

    def __call__(self, args):
        self.calls.append(list(args))
        out = ""
        if args[1:3] == ["status", "--json"]:
            out = json.dumps({
                "BackendState": self.backend,
                "Self": {"DNSName": "mac.t.ts.net.", "UserID": 1},
                "User": {"1": {"LoginName": "me@x.com"}},
                "CertDomains": ["mac.t.ts.net"],
            })
        if args[1:3] == ["serve", "status"] and self.serving:
            out = "https://mac.t.ts.net:8443 (tailnet only)\n|-- / proxy http://127.0.0.1:8765"
        return subprocess.CompletedProcess(args, 0, out, "")


def patch(monkeypatch, fake):
    real = tailscale.Tailscale
    monkeypatch.setattr(cli.ts_mod, "Tailscale", lambda: real(fake))
    started = []
    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: started.append(k))
    monkeypatch.setattr(cli.service, "live_owner", lambda root: None)
    monkeypatch.setattr(cli.service, "write_server_file", lambda *a, **k: None)
    monkeypatch.setattr(cli.service, "clear_server_file", lambda *a, **k: None)
    monkeypatch.setattr(cli.service, "raise_open_file_limit", lambda: None)
    for env in (tailscale.NAME_ENV, tailscale.LOGINS_ENV, tailscale.IPS_ENV):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.delenv("MIFAL_BIND_HOST", raising=False)
    return started


def test_ui_tailscale_serves_and_saves_the_setting(monkeypatch):
    monkeypatch.delenv("MIFAL_OWNER_KEY", raising=False)  # the tests turn the key off; this one needs it
    fake = Fake()
    started = patch(monkeypatch, fake)
    res = runner.invoke(cli.app, ["serve", "--tailscale"])
    assert res.exit_code == 0, res.output
    assert "https://mac.t.ts.net:8443" in res.output
    from mifal import owner_key
    from mifal.home import home_dir

    secret = owner_key.load_or_create(home_dir())[1]  # the target carries the secret path (docs/security.md)
    assert ["tailscale", "serve", "--bg", "--https=8443", f"http://127.0.0.1:4995/_ts/{secret}"] in fake.calls
    assert started and started[0]["host"] == "127.0.0.1"
    assert load_global_settings(open_home()).tailscale_serve is True
    import os
    assert os.environ[tailscale.LOGINS_ENV] == "me@x.com"


def test_key_off_registers_the_plain_target(monkeypatch):
    # with the key off nothing strips the /_ts/<secret> prefix, so the entry must not carry one
    monkeypatch.setenv("MIFAL_OWNER_KEY", "off")
    fake = Fake()
    patch(monkeypatch, fake)
    res = runner.invoke(cli.app, ["serve", "--tailscale"])
    assert res.exit_code == 0, res.output
    assert ["tailscale", "serve", "--bg", "--https=8443", "http://127.0.0.1:4995"] in fake.calls


def test_ui_tailscale_refuses_a_wide_bind(monkeypatch):
    fake = Fake()
    started = patch(monkeypatch, fake)
    res = runner.invoke(cli.app, ["serve", "--tailscale", "--host", "0.0.0.0"])
    assert res.exit_code != 0 and not started
    assert not any("serve" in c for c in fake.calls)


def test_preflight_failure_does_not_start_the_server(monkeypatch):
    fake = Fake(backend="NeedsLogin")
    started = patch(monkeypatch, fake)
    res = runner.invoke(cli.app, ["serve", "--tailscale"])
    assert res.exit_code == 1 and not started
    assert "tailscale up" in res.output
    assert not any(c[1] == "serve" for c in fake.calls)
    assert load_global_settings(open_home()).tailscale_serve is False  # not saved after a failed attempt


def test_setting_on_but_tailscale_not_ready_still_starts_on_loopback(monkeypatch):
    fake = Fake(backend="NeedsLogin")
    started = patch(monkeypatch, fake)
    h = open_home()
    save_global_settings(h, load_global_settings(h).model_copy(update={"tailscale_serve": True}))
    res = runner.invoke(cli.app, ["serve"])
    assert res.exit_code == 0, res.output
    assert started and "warning" in res.output
    assert not any(c[1] == "serve" for c in fake.calls)
    import os
    assert tailscale.NAME_ENV not in os.environ


def test_setting_alone_serves_on_the_next_start(monkeypatch):
    fake = Fake()
    started = patch(monkeypatch, fake)
    h = open_home()
    save_global_settings(h, load_global_settings(h).model_copy(update={"tailscale_serve": True}))
    assert runner.invoke(cli.app, ["serve"]).exit_code == 0
    assert started and any(c[1] == "serve" for c in fake.calls)


def test_tailscale_off_clears_the_setting(monkeypatch):
    fake = Fake(serving=True)
    patch(monkeypatch, fake)
    h = open_home()
    save_global_settings(h, load_global_settings(h).model_copy(update={"tailscale_serve": True}))
    res = runner.invoke(cli.app, ["tailscale", "off"])
    assert res.exit_code == 0, res.output
    assert load_global_settings(h).tailscale_serve is False
    assert ["tailscale", "serve", "--https=8443", "off"] in fake.calls


def test_tailscale_off_with_no_serve_entry_is_not_an_error(monkeypatch):
    fake = Fake(serving=False)
    patch(monkeypatch, fake)
    res = runner.invoke(cli.app, ["tailscale", "off"])
    assert res.exit_code == 0, res.output
    assert not any(c[-1] == "off" for c in fake.calls)


def test_allow_and_disallow_edit_the_logins(monkeypatch):
    patch(monkeypatch, Fake())
    assert runner.invoke(cli.app, ["tailscale", "allow", "Friend@X.com"]).exit_code == 0
    assert load_global_settings(open_home()).tailscale_allowed_logins == ["friend@x.com"]
    assert runner.invoke(cli.app, ["tailscale", "disallow", "friend@x.com"]).exit_code == 0
    assert load_global_settings(open_home()).tailscale_allowed_logins == []


def test_allow_with_a_blank_login_fails_and_saves_nothing(monkeypatch):
    patch(monkeypatch, Fake())
    res = runner.invoke(cli.app, ["tailscale", "allow", "  "])
    assert res.exit_code == 1 and "give a login such as you@example.com" in res.output
    assert load_global_settings(open_home()).tailscale_allowed_logins == []


class _Svc:
    def install(self, host, port, restart=False):
        self.args = (host, port, restart)
        return 0


def test_service_install_with_only_the_setting_on_warns_and_goes_on_when_tailscale_is_down(monkeypatch):
    patch(monkeypatch, Fake(backend="NeedsLogin"))
    svc = _Svc()
    monkeypatch.setattr(cli, "_service", lambda home=None: svc)
    h = open_home()
    save_global_settings(h, load_global_settings(h).model_copy(update={"tailscale_serve": True}))
    res = runner.invoke(cli.app, ["service", "install"])
    assert res.exit_code == 0, res.output
    assert "warning: not serving on the tailnet" in res.output and svc.args[0] == "127.0.0.1"


def test_service_install_with_the_flag_still_fails_fast_when_tailscale_is_down(monkeypatch):
    patch(monkeypatch, Fake(backend="NeedsLogin"))
    svc = _Svc()
    monkeypatch.setattr(cli, "_service", lambda home=None: svc)
    res = runner.invoke(cli.app, ["service", "install", "--tailscale"])
    assert res.exit_code == 1 and not hasattr(svc, "args")
    assert load_global_settings(open_home()).tailscale_serve is False
