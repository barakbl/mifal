"""Smoke runner tests against a local fake service (no real server is touched)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
import yaml

from mifal.smoke.config import MINIMAL_WARNING, SmokeConfigError, load_suite
from mifal.smoke.flows import chromium_installed, node_available
from mifal.smoke.http import OffOriginError, ProdClient
from mifal.smoke.jsonpath import MISSING, lookup
from mifal.smoke.runner import run_smoke
from smoke_fake_service import SESSION, TOKEN, FakeService

needs_browser = pytest.mark.skipif(
    not (node_available() and chromium_installed()), reason="Playwright driver or Chromium is not installed"
)

FLOW_PASS = """
import { test, expect } from "@mifal/smoke";
test("page two", async ({ page, baseURL }) => {
  await page.goto(baseURL + "/flow/page1");
  await page.click("#next");
  await expect(page.locator("#t")).toBeVisible();
});
"""
FLOW_FAIL = """
import { test, expect } from "@mifal/smoke";
test("breaks", async ({ page }) => {
  await page.goto("/flow/page1");
  await expect(page.locator("#nope")).toBeVisible();
});
"""
TICKET_SPEC = """
import { test, expect } from "@mifal/smoke";
test("new text", async ({ page, toggle }) => {
  await page.goto("/flow/page1");
  await page.click("#next");
  await expect(page.locator("#t")).toHaveText("Feature is on");
});
"""


@pytest.fixture()
def svc():
    s = FakeService().start()
    yield s
    s.stop()


def make_repo(tmp_path: Path, svc: FakeService, *, api=None, flows=None, tickets=None, prod_extra=None) -> Path:
    root = tmp_path / "repo"
    (root / ".mifal").mkdir(parents=True)
    prod = {"url": svc.url, "smoke_token": TOKEN, "timeout_s": 2, "flow_timeout_s": 90}
    prod.update(prod_extra or {})
    (root / ".mifal" / "prod.yaml").write_text(yaml.safe_dump(prod))
    if api is not None or flows or tickets:
        (root / "smoke").mkdir()
    if api is not None:
        (root / "smoke" / "api.yaml").write_text(yaml.safe_dump(api))
    for sub, files in (("flows", flows or {}), ("tickets", tickets or {})):
        for name, body in files.items():
            (root / "smoke" / sub).mkdir(parents=True, exist_ok=True)
            (root / "smoke" / sub / name).write_text(body)
    return root


API = [
    {"name": "health", "path": "/api/health", "json_keys": ["status", "version.n"], "json_paths": {"$.items[0].id": 7}},
    {"name": "me", "path": "/api/me", "auth": "session"},
    {"name": "private", "path": "/api/private", "auth": "api_token", "json_paths": {"ok": True}},
]


# -- helpers --------------------------------------------------------------------------------------


def test_jsonpath() -> None:
    d = {"a": {"b": [1, {"c": 2}]}}
    assert lookup(d, "$.a.b[1].c") == 2
    assert lookup(d, "a.b[0]") == 1
    assert lookup(d, "a.x") is MISSING
    assert lookup(d, "a.b[5]") is MISSING


def test_client_refuses_off_origin(svc: FakeService) -> None:
    c = ProdClient(svc.url, 2)
    with pytest.raises(OffOriginError):
        c.request("GET", "http://127.0.0.1:9/x")
    with pytest.raises(OffOriginError):  # redirect to another origin is refused before it is followed
        c.request("GET", "/redirect-away")
    c.close()


def test_missing_smoke_dir_runs_default_check(tmp_path: Path, svc: FakeService) -> None:
    root = make_repo(tmp_path, svc)
    suite = load_suite(root)
    assert [c.name for c in suite.checks] == ["default: GET /"] and suite.warnings == [MINIMAL_WARNING]
    rep = run_smoke(root, tmp_path / "out")
    assert rep.ok and rep.warnings == [MINIMAL_WARNING]
    assert rep.passes[0].name == "single" and rep.passes[0].summary.total == 1
    assert (tmp_path / "out" / "smoke.json").is_file()


def test_missing_prod_yaml_is_reported(tmp_path: Path) -> None:
    (tmp_path / "r").mkdir()
    rep = run_smoke(tmp_path / "r", tmp_path / "out")
    assert not rep.ok and "prod.yaml" in rep.errors[0]
    with pytest.raises(SmokeConfigError):
        from mifal.smoke.config import load_prod
        load_prod(tmp_path / "r")


# -- API checks -----------------------------------------------------------------------------------


def test_api_pass_with_session_and_token(tmp_path: Path, svc: FakeService) -> None:
    root = make_repo(tmp_path, svc, api=API, flows=None)
    # api.yaml only: no flows folder, so no browser
    rep = run_smoke(root, tmp_path / "out")
    assert rep.ok, rep.model_dump()
    assert [r.status for r in rep.passes[0].results] == ["pass"] * 3
    assert "POST /__mifal/session" in svc.paths
    assert all(p.startswith(("GET", "POST", "PUT")) for p in svc.paths)


def test_api_failures_and_latency(tmp_path: Path, svc: FakeService) -> None:
    api = [
        {"name": "broken", "path": "/api/broken"},
        {"name": "slow", "path": "/api/slow", "max_latency_ms": 100},
        {"name": "keys", "path": "/api/health", "json_keys": ["nope"], "json_paths": {"status": "bad"}},
        {"name": "hang", "path": "/api/hang"},
    ]
    rep = run_smoke(make_repo(tmp_path, svc, api=api), tmp_path / "out")
    by = {r.name: r for r in rep.passes[0].results}
    assert by["broken"].status == "fail" and "500" in by["broken"].error
    assert by["slow"].status == "fail" and "max 100" in by["slow"].error
    assert "missing JSON key nope" in by["keys"].error and "expected 'bad'" in by["keys"].error
    assert by["hang"].status == "timeout"
    assert not rep.ok and rep.summary.failed == 4


def test_bad_token_fails_session_check(tmp_path: Path, svc: FakeService) -> None:
    root = make_repo(tmp_path, svc, api=[{"name": "me", "path": "/api/me", "auth": "session"}], prod_extra={"smoke_token": "wrong-token-value-000"})
    rep = run_smoke(root, tmp_path / "out")
    r = rep.passes[0].results[0]
    assert r.status == "error" and "401" in r.error


def test_secrets_are_redacted(tmp_path: Path, svc: FakeService) -> None:
    api = [{"name": "echo", "path": "/api/echo-auth", "auth": "api_token", "json_paths": {"auth": "x"}}]
    out = tmp_path / "out"
    rep = run_smoke(make_repo(tmp_path, svc, api=api), out)
    assert rep.passes[0].results[0].status == "fail"
    text = (out / "smoke.json").read_text()
    assert TOKEN not in text and "«redacted»" in text
    assert TOKEN not in rep.model_dump_json()


def test_off_origin_redirect_is_an_error_result(tmp_path: Path, svc: FakeService) -> None:
    rep = run_smoke(make_repo(tmp_path, svc, api=[{"name": "r", "path": "/redirect-away", "status": 302}]), tmp_path / "out")
    r = rep.passes[0].results[0]
    assert r.status == "error" and "refusing request" in r.error
    assert not any("elsewhere" in p for p in svc.paths)


# -- toggle ---------------------------------------------------------------------------------------


def test_two_passes_set_and_restore_toggle(tmp_path: Path, svc: FakeService) -> None:
    svc.toggles["newflow"] = "on"  # previous state is neither Off nor Testers
    root = make_repo(tmp_path, svc, api=[{"name": "health", "path": "/api/health"}])
    rep = run_smoke(root, tmp_path / "out", ticket="5", toggle="newflow")
    assert [p.name for p in rep.passes] == ["base", "feature"]
    assert [p.toggle_state for p in rep.passes] == ["off", "testers"]
    assert svc.toggle_log == [("newflow", "off"), ("newflow", "testers"), ("newflow", "on")]
    assert svc.toggles["newflow"] == "on"
    assert rep.ok


def test_toggle_restored_after_crash(tmp_path: Path, svc: FakeService, monkeypatch) -> None:
    import mifal.smoke.runner as runner

    def boom(*a, **k):
        raise RuntimeError("runner crashed")

    monkeypatch.setattr(runner, "run_checks", boom)
    root = make_repo(tmp_path, svc, api=[{"name": "health", "path": "/api/health"}])
    svc.toggles["newflow"] = "testers"
    rep = run_smoke(root, tmp_path / "out", ticket="5", toggle="newflow")
    assert svc.toggles["newflow"] == "testers" and svc.toggle_log == [("newflow", "off"), ("newflow", "testers")]
    assert any("runner crashed" in e for e in rep.errors) and not rep.ok


def test_toggle_restored_on_keyboard_interrupt(tmp_path: Path, svc: FakeService, monkeypatch) -> None:
    import mifal.smoke.runner as runner

    def interrupt(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "run_checks", interrupt)
    root = make_repo(tmp_path, svc, api=[{"name": "health", "path": "/api/health"}])
    svc.toggles["newflow"] = "testers"
    with pytest.raises(KeyboardInterrupt):
        run_smoke(root, tmp_path / "out", toggle="newflow")
    assert svc.toggles["newflow"] == "testers"


def test_unrestorable_toggle_is_reported_loudly(tmp_path: Path, svc: FakeService) -> None:
    from mifal.smoke.api_checks import Auth
    from mifal.smoke.config import ProdConfig
    from mifal.smoke.toggle import ToggleClient, toggle_session

    client = ProdClient(svc.url, 2)
    cfg = ProdConfig(url=svc.url, smoke_token=TOKEN)
    tc = ToggleClient(client, cfg, Auth(client, cfg))
    errs: list[str] = []
    with pytest.raises(ValueError):
        with toggle_session(tc, "newflow", errs) as set_state:
            set_state("testers")
            svc.fail_toggle_set = True
            raise ValueError("test failed")
    assert len(errs) == 1 and "COULD NOT RESTORE" in errs[0]  # and the original exception still propagated


def test_toggle_read_failure_is_an_error(tmp_path: Path, svc: FakeService) -> None:
    root = make_repo(tmp_path, svc, api=[{"name": "h", "path": "/api/health"}], prod_extra={"smoke_token": "nope-nope-nope-1"})
    rep = run_smoke(root, tmp_path / "out", toggle="newflow")
    assert not rep.ok and "cannot read toggle" in rep.errors[0] or "returned 401" in rep.errors[0]


# -- flows (real Chromium against the fake service) -----------------------------------------------


@needs_browser
def test_flow_pass_and_session(tmp_path: Path, svc: FakeService) -> None:
    me = """
import { test, expect } from "@mifal/smoke";
test("session is applied", async ({ page }) => {
  await page.goto("/flow/me");
  await expect(page.locator("#who")).toHaveText("in");
});
"""
    root = make_repo(tmp_path, svc, api=[{"name": "h", "path": "/api/health"}], flows={"a.spec.ts": FLOW_PASS, "me.spec.ts": me})
    rep = run_smoke(root, tmp_path / "out")
    assert rep.ok, rep.model_dump_json(indent=1)
    flows = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert len(flows) == 2 and all(r.status == "pass" for r in flows)


@needs_browser
def test_flow_failure_has_artifacts(tmp_path: Path, svc: FakeService) -> None:
    out = tmp_path / "out"
    root = make_repo(tmp_path, svc, flows={"bad.spec.ts": FLOW_FAIL})
    rep = run_smoke(root, out)
    (r,) = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert r.status == "fail" and "#nope" in r.error or "visible" in r.error
    for rel in (r.artifacts.screenshot, r.artifacts.trace, r.artifacts.har):
        assert rel and (out / rel).is_file(), rel
    assert zipfile.is_zipfile(out / r.artifacts.trace)
    assert TOKEN not in (out / r.artifacts.har).read_text()
    assert not rep.ok


@needs_browser
def test_flow_timeout(tmp_path: Path, svc: FakeService) -> None:
    hang = 'import { test } from "@mifal/smoke";\ntest("hangs", async () => { await new Promise(() => {}); });\n'
    root = make_repo(tmp_path, svc, flows={"hang.spec.ts": hang}, prod_extra={"test_timeout_s": 1})
    rep = run_smoke(root, tmp_path / "out")
    (r,) = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert r.status == "timeout"


@needs_browser
def test_whole_run_timeout_kills_the_flow_process(tmp_path: Path, svc: FakeService) -> None:
    hang = 'import { test } from "@mifal/smoke";\ntest("hangs", async () => { await new Promise(() => {}); });\n'
    root = make_repo(tmp_path, svc, flows={"hang.spec.ts": hang}, prod_extra={"flow_timeout_s": 3})
    rep = run_smoke(root, tmp_path / "out")
    (r,) = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert r.status == "timeout" and "within 3" in r.error


@needs_browser
def test_ticket_run_two_passes(tmp_path: Path, svc: FakeService) -> None:
    root = make_repo(
        tmp_path, svc, api=[{"name": "h", "path": "/api/health"}],
        flows={"a.spec.ts": FLOW_PASS}, tickets={"5.spec.ts": TICKET_SPEC},
    )
    rep = run_smoke(root, tmp_path / "out", ticket="5", toggle="newflow")
    base, feature = rep.passes
    assert [r.kind for r in base.results] == ["api", "flow"]  # the ticket spec only runs in the feature pass
    assert [r.kind for r in feature.results] == ["api", "flow", "ticket"]
    assert rep.ok, rep.model_dump_json(indent=1)
    assert svc.toggles["newflow"] == "off"


@needs_browser
def test_flow_cannot_reach_foreign_origins(tmp_path: Path, svc: FakeService) -> None:
    spec = """
import { test } from "@mifal/smoke";
test("leaks", async ({ page }) => {
  await page.goto("/flow/page1");
  await page.evaluate(() => fetch("http://127.0.0.1:9/x").catch(() => null));
});
"""
    rep = run_smoke(make_repo(tmp_path, svc, flows={"leak.spec.ts": spec}), tmp_path / "out")
    (r,) = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert r.status == "fail" and "foreign origin" in r.error


def test_none_check_never_sends_the_session_cookie(tmp_path: Path, svc: FakeService) -> None:
    api = [
        {"name": "me", "path": "/api/me", "auth": "session"},
        {"name": "anon", "path": "/api/me", "auth": "none", "status": 401},
        {"name": "token only", "path": "/api/me", "auth": "api_token", "status": 401},
    ]
    rep = run_smoke(make_repo(tmp_path, svc, api=api), tmp_path / "out")
    assert [r.status for r in rep.passes[0].results] == ["pass"] * 3, rep.model_dump_json(indent=1)


def test_invalid_toggle_name_is_refused(tmp_path: Path, svc: FakeService) -> None:
    rep = run_smoke(make_repo(tmp_path, svc, api=API), tmp_path / "out", toggle="../admin")
    assert rep.errors and "invalid toggle name" in rep.errors[0]
    assert not any("admin" in p for p in svc.paths)


def test_session_cookie_is_redacted(tmp_path: Path, svc: FakeService) -> None:
    out = tmp_path / "out"
    api = [{"name": "me", "path": "/api/me", "auth": "session", "json_paths": {"user": "nobody"}}]
    run_smoke(make_repo(tmp_path, svc, api=api), out)
    assert SESSION not in (out / "smoke.json").read_text()


@needs_browser
def test_negated_matchers_pass_when_condition_is_false(tmp_path: Path, svc: FakeService) -> None:
    spec = """
import { test, expect } from "@mifal/smoke";
test("not matchers", async ({ page }) => {
  await page.goto("/flow/page1");
  await expect(page).not.toHaveURL("/nowhere");
  await expect(page.locator("body")).not.toContainText("zzz-not-there");
  await expect(page.locator("zzz")).not.toHaveCount(3);
});
"""
    rep = run_smoke(make_repo(tmp_path, svc, flows={"not.spec.ts": spec}), tmp_path / "out")
    assert rep.ok, rep.model_dump_json(indent=1)


@needs_browser
def test_spec_cannot_read_files_outside_its_tree(tmp_path: Path, svc: FakeService) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("top-secret")
    spec = f"""
import {{ test }} from "@mifal/smoke";
import fs from "node:fs";
test("reads", async () => {{ fs.readFileSync({json.dumps(str(secret))}, "utf8"); }});
test("fetches", async () => {{ await fetch({json.dumps(svc.url)}); }});
"""
    rep = run_smoke(make_repo(tmp_path, svc, flows={"x.spec.ts": spec}), tmp_path / "out")
    res = [r for r in rep.passes[0].results if r.kind == "flow"]
    assert len(res) == 2 and all(r.status == "fail" for r in res), rep.model_dump_json(indent=1)


# ---- Prod verify support (docs/prod.md): suites, the `.mifal/prod/` config, extra env ---------------------------------


def test_suites_narrow_what_runs(tmp_path, svc):
    root = make_repo(tmp_path, svc, api=[{"name": "health", "path": "/api/health"}], flows={"a.spec.ts": FLOW_PASS},
                     tickets={"7.spec.ts": TICKET_SPEC})
    full = load_suite(root, "7")
    assert (len(full.checks), len(full.flows), full.ticket_spec is not None) == (1, 1, True)
    api_only = load_suite(root, "7", ["api"])
    assert (len(api_only.checks), api_only.flows, api_only.ticket_spec) == (1, [], None)
    flows_ticket = load_suite(root, "7", ["flows", "ticket"])
    assert (flows_ticket.checks, len(flows_ticket.flows), flows_ticket.ticket_spec is not None) == ([], 1, True)
    assert len(load_suite(root, "7", []).checks) == 1  # empty = all


def test_a_filtered_out_suite_falls_back_to_the_default_check(tmp_path, svc):
    root = make_repo(tmp_path, svc, api=[{"name": "health", "path": "/api/health"}])
    suite = load_suite(root, None, ["flows"])
    assert [c.name for c in suite.checks] == ["default: GET /"] and any("matched nothing" in w for w in suite.warnings)


def test_run_smoke_reads_prod_yaml_from_the_prod_folder_and_the_token_from_env(tmp_path, svc):
    root = tmp_path / "repo"
    (root / ".mifal" / "prod").mkdir(parents=True)
    (root / ".mifal" / "prod" / "prod.yaml").write_text(yaml.safe_dump(
        {"url": svc.url, "smoke_token_env": "REPO_SMOKE_TOKEN", "admin_token_env": None, "timeout_s": 2}))
    (root / "smoke").mkdir()
    (root / "smoke" / "api.yaml").write_text(yaml.safe_dump([{"name": "private", "path": "/api/private", "auth": "api_token"}]))
    report = run_smoke(root, tmp_path / "out", env={"REPO_SMOKE_TOKEN": TOKEN})
    assert report.ok, report.model_dump()
    assert report.base_url == svc.url
    assert TOKEN not in (tmp_path / "out" / "smoke.json").read_text()
