"""Feature toggles: the proxy, the whoami refresh, an unreachable service and token redaction, against a fake
service (the contrib reference module served on a real socket)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import app_client, ctx_of
from cli_helpers import make_git_repo
from fake_toggle_service import ADMIN_TOKEN, SMOKE_TOKEN, Served, build_app

from mifal import toggles as tg
from mifal.config import load_project

PROD = "toggles:\n  base_url: {url}\n  admin_token_env: MIFAL_TOGGLES_SVC_ADMIN_TOKEN\n  smoke_token_env: MIFAL_TOGGLES_SVC_SMOKE_TOKEN\n"


def write_prod(root, url: str, token: str | None = ADMIN_TOKEN) -> None:
    d = root / ".mifal" / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "prod.yaml").write_text(PROD.format(url=url))
    env = f"MIFAL_TOGGLES_SVC_SMOKE_TOKEN={SMOKE_TOKEN}\n" + (f"MIFAL_TOGGLES_SVC_ADMIN_TOKEN={token}\n" if token else "")
    (root / ".env").write_text(env)


@pytest.fixture
def svc(tmp_path):
    with Served(build_app(tmp_path / "svc.db")) as s:
        yield s


@pytest.fixture
def api(tmp_path, web_dist, monkeypatch, svc):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")
    root = make_git_repo(tmp_path / "repo", origin=True)
    write_prod(root, svc.url)
    with app_client(load_project(root), web_dist) as c:
        yield c


def by_name(view: dict) -> dict:
    return {t["name"]: t for t in view["services"][0]["toggles"]}


def test_list_across_services(api, svc):
    r = api.get("/api/toggles")
    assert r.status_code == 200
    (service,) = r.json()["services"]
    assert service["repo"] == "test" and service["reachable"] is True and service["error"] is None
    assert set(by_name(r.json())) == {"new-checkout", "dark-mode"}
    assert by_name(r.json())["dark-mode"]["state"] == "on"
    # the first view learns this machine's IP from whoami and lists it in the testers
    assert service["machine_ip"] == "127.0.0.1"
    assert {"ip": "127.0.0.1", "label": tg.MACHINE_LABEL} in service["testers"]


def test_repo_without_prod_config_is_skipped(api, tmp_path):
    (ctx_of(api).project.root / ".mifal" / "prod" / "prod.yaml").unlink()
    assert api.get("/api/toggles").json() == {"services": []}
    assert api.put("/api/toggles/test/x", json={"state": "on"}).status_code == 404
    assert api.get("/api/toggles/test/testers").status_code == 404


def test_invalid_prod_config_is_skipped(api):
    prod = ctx_of(api).project.root / ".mifal" / "prod" / "prod.yaml"
    for text in ("", "[1, 2", "toggles: 3\n", "toggles:\n  base_url: ftp://x\n  admin_token_env: A\n", "toggles:\n  base_url: http://x\n"):
        prod.write_text(text)
        assert api.get("/api/toggles").json() == {"services": []}


def test_token_env_outside_the_prefix_is_refused(api, monkeypatch):
    """prod.yaml is repo-controlled: it must not make mifal send its own secrets (GH_TOKEN, API keys) to a service."""
    monkeypatch.setenv("GH_TOKEN", "gh-secret")
    prod = ctx_of(api).project.root / ".mifal" / "prod" / "prod.yaml"
    prod.write_text("toggles:\n  base_url: http://127.0.0.1:1\n  admin_token_env: GH_TOKEN\n")
    assert api.get("/api/toggles").json() == {"services": []}
    prod.write_text(PROD.format(url="http://127.0.0.1:1").replace("MIFAL_TOGGLES_SVC_SMOKE_TOKEN", "GH_TOKEN"))
    assert api.get("/api/toggles").json() == {"services": []}


def test_set_state_and_history(api):
    r = api.put("/api/toggles/test/new-checkout", json={"state": "testers"})
    assert r.status_code == 200 and r.json()["state"] == "testers" and r.json()["changed_by"] == "mifal"
    assert by_name(api.get("/api/toggles").json())["new-checkout"]["state"] == "testers"
    api.put("/api/toggles/test/new-checkout", json={"state": "on"})
    h = api.get("/api/toggles/test/new-checkout/history").json()
    assert [(e["from_state"], e["to_state"]) for e in h] == [("testers", "on"), ("off", "testers")]


def test_set_validation_and_unknown(api):
    assert api.put("/api/toggles/test/new-checkout", json={"state": "maybe"}).status_code == 422
    assert api.put("/api/toggles/test/new-checkout", json={}).status_code == 422
    assert api.put("/api/toggles/test/bad name!", json={"state": "on"}).status_code == 422
    assert api.get("/api/toggles/test/nope/history").status_code == 404
    assert api.put("/api/toggles/nosuchrepo/x", json={"state": "on"}).status_code == 404


def test_testers_read_write(api):
    api.get("/api/toggles")  # learn the machine IP
    got = api.get("/api/toggles/test/testers").json()
    assert got["machine_ip"] == "127.0.0.1"
    new = [{"ip": "203.0.113.5", "label": "Ann"}, {"ip": "127.0.0.1", "label": tg.MACHINE_LABEL}]
    r = api.put("/api/toggles/test/testers", json={"testers": new})
    assert r.status_code == 200 and sorted(t["ip"] for t in r.json()["testers"]) == ["127.0.0.1", "203.0.113.5"]
    assert api.put("/api/toggles/test/testers", json={"testers": [{"ip": "nope"}]}).status_code == 422
    dup = [{"ip": "1.1.1.1"}, {"ip": "1.1.1.1"}]
    assert api.put("/api/toggles/test/testers", json={"testers": dup}).status_code == 422


def test_whoami_refresh_replaces_the_machine_entry(api, svc):
    ctx = ctx_of(api)
    service = tg.service_of(ctx)
    service.put_testers([tg.Tester(ip="198.51.100.2", label=tg.MACHINE_LABEL), tg.Tester(ip="203.0.113.5", label="Ann")])
    assert tg.refresh_machine_ip(ctx) == "127.0.0.1"
    got = {t.ip: t.label for t in service.testers()}
    assert got == {"203.0.113.5": "Ann", "127.0.0.1": tg.MACHINE_LABEL}  # the stale machine IP is gone
    assert ctx.extra[tg.MACHINE_IP_KEY] == "127.0.0.1"


def test_hub_refresh_before_verify_and_hourly_job(api):
    hub = api.app.state.hub
    service = tg.service_of(ctx_of(api))
    assert api.portal.call(hub.refresh_machine_ip, "test") == "127.0.0.1"
    service.put_testers([])
    api.portal.call(tg.refresh_all_machine_ips, hub)  # what the hourly loop runs
    assert [t.ip for t in service.testers()] == ["127.0.0.1"]


def test_machine_route_adds_a_missing_ip(api, svc):
    service = tg.service_of(ctx_of(api))
    service.put_testers([])
    r = api.post("/api/toggles/test/testers/machine")
    assert r.status_code == 200
    body = r.json()
    assert (body["outcome"], body["machine_ip"]) == ("added", "127.0.0.1")
    assert body["testers"] == [{"ip": "127.0.0.1", "label": tg.MACHINE_LABEL}]
    assert [t.ip for t in service.testers()] == ["127.0.0.1"]


def test_machine_route_leaves_an_ip_listed_under_another_label(api, svc):
    service = tg.service_of(ctx_of(api))
    service.put_testers([tg.Tester(ip="127.0.0.1", label="Ann")])
    body = api.post("/api/toggles/test/testers/machine").json()
    assert (body["outcome"], body["label"]) == ("listed", "Ann")
    assert [(t.ip, t.label) for t in service.testers()] == [("127.0.0.1", "Ann")]


def test_machine_route_replaces_a_stale_machine_entry(api, svc):
    service = tg.service_of(ctx_of(api))
    service.put_testers([tg.Tester(ip="198.51.100.2", label=tg.MACHINE_LABEL), tg.Tester(ip="203.0.113.5", label="Ann")])
    body = api.post("/api/toggles/test/testers/machine").json()
    assert (body["outcome"], body["previous_ip"], body["machine_ip"]) == ("updated", "198.51.100.2", "127.0.0.1")
    assert {t["ip"]: t["label"] for t in body["testers"]} == {"203.0.113.5": "Ann", "127.0.0.1": tg.MACHINE_LABEL}


def test_machine_route_is_a_no_op_when_current(api, svc):
    service = tg.service_of(ctx_of(api))
    service.put_testers([tg.Tester(ip="127.0.0.1", label=tg.MACHINE_LABEL)])
    body = api.post("/api/toggles/test/testers/machine").json()
    assert body["outcome"] == "unchanged"
    assert [t.ip for t in service.testers()] == ["127.0.0.1"]


def test_machine_route_reports_a_failing_whoami(api, svc, monkeypatch):
    def boom(self):
        raise tg.ToggleServiceError("cannot reach the service")

    monkeypatch.setattr(tg.Service, "whoami", boom)
    r = api.post("/api/toggles/test/testers/machine")
    assert r.status_code == 502
    assert "cannot reach the service" in r.json()["detail"]
    assert ADMIN_TOKEN not in r.text


def test_machine_route_without_a_service_config_is_404(api, svc, monkeypatch):
    monkeypatch.setattr(tg, "service_of", lambda ctx: None)
    assert api.post("/api/toggles/test/testers/machine").status_code == 404


def test_unreachable_service_does_not_fail_the_page(api, tmp_path, web_dist, monkeypatch):
    write_prod(ctx_of(api).project.root, "http://127.0.0.1:9")  # nothing listens there
    r = api.get("/api/toggles")
    assert r.status_code == 200
    (service,) = r.json()["services"]
    assert service["reachable"] is False and service["toggles"] == [] and "cannot reach" in service["error"]
    assert api.put("/api/toggles/test/x", json={"state": "on"}).status_code == 502
    assert tg.refresh_machine_ip(ctx_of(api)) is None


def test_one_unreachable_service_among_several(tmp_path, web_dist, monkeypatch, svc):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    a = make_git_repo(tmp_path / "a", origin=True)
    b = make_git_repo(tmp_path / "b", origin=True)
    write_prod(a, svc.url)
    write_prod(b, "http://127.0.0.1:9")
    with app_client(load_project(a), web_dist, repo_id="a") as c:
        from mifal.schemas import AddRepoRequest

        c.portal.call(c.app.state.hub.add, AddRepoRequest(path=str(b), id="b", explore=False))
        services = {s["repo"]: s for s in c.get("/api/toggles").json()["services"]}
    assert services["a"]["reachable"] is True and services["b"]["reachable"] is False


def test_missing_or_wrong_token_is_an_error_row_without_leaking(api, svc):
    root = ctx_of(api).project.root
    write_prod(root, svc.url, token="wrong-token-value-0123456789")
    (service,) = api.get("/api/toggles").json()["services"]
    assert service["reachable"] is False and "401" in service["error"]
    write_prod(root, svc.url, token=None)
    (service,) = api.get("/api/toggles").json()["services"]
    assert service["reachable"] is False and "not set" in service["error"]


def test_tokens_never_reach_responses_or_logs(api, svc, caplog):
    caplog.set_level(logging.DEBUG)
    bodies = [
        api.get("/api/toggles").text,
        api.get("/api/toggles/test/testers").text,
        api.put("/api/toggles/test/new-checkout", json={"state": "on"}).text,
        api.get("/api/toggles/test/new-checkout/history").text,
    ]
    write_prod(ctx_of(api).project.root, "http://127.0.0.1:9", token=ADMIN_TOKEN)
    bodies.append(api.get("/api/toggles").text)
    bodies.append(api.put("/api/toggles/test/x", json={"state": "on"}).text)
    for text in [*bodies, caplog.text]:
        assert ADMIN_TOKEN not in text and SMOKE_TOKEN not in text


def test_service_errors_are_redacted(api, monkeypatch):
    service = tg.service_of(ctx_of(api))

    def boom(*a, **k):
        raise OSError(f"connection reset while sending Bearer {ADMIN_TOKEN}")

    monkeypatch.setattr(tg._opener, "open", boom)
    with pytest.raises(tg.ToggleServiceError) as exc:
        service.toggles()
    assert ADMIN_TOKEN not in str(exc.value)


def test_token_is_not_sent_across_a_redirect(tmp_path):
    from fastapi import FastAPI
    from fastapi.responses import RedirectResponse

    seen: list[str | None] = []
    target = FastAPI()

    @target.get("/__mifal/toggles")
    def t(authorization: str | None = None):  # noqa: ARG001
        return []

    @target.middleware("http")
    async def spy(request, call_next):
        seen.append(request.headers.get("authorization"))
        return await call_next(request)

    redirector = FastAPI()

    with Served(target) as dst:
        @redirector.get("/__mifal/toggles")
        def r():
            return RedirectResponse(f"{dst.url}/__mifal/toggles")

        with Served(redirector) as src:
            root = make_git_repo(tmp_path / "r")
            write_prod(root, src.url)
            service = tg.Service(load_project(root), tg.load_prod(load_project(root)))
            with pytest.raises(tg.ToggleServiceError):
                service.toggles()
    assert seen == []


def test_cleanup_ticket_gate(api):
    r = api.post("/api/toggles/test/new-checkout/cleanup-ticket")  # off
    assert r.status_code == 409
    api.put("/api/toggles/test/new-checkout", json={"state": "on"})  # on, but just now
    assert api.post("/api/toggles/test/new-checkout/cleanup-ticket").status_code == 409
    assert api.post("/api/toggles/test/missing/cleanup-ticket").status_code == 404
    r = api.post("/api/toggles/test/dark-mode/cleanup-ticket")  # seeded: on for 20 days
    assert r.status_code == 200, r.text
    assert r.json()["number"] > 0 and r.json()["url"]
    ctx = ctx_of(api)
    created = next(i for i in ctx.runtime.ports.github.list_issues() if i.number == r.json()["number"]) if hasattr(
        ctx.runtime.ports.github, "list_issues") else None
    if created is not None:
        assert "dark-mode" in created.title


def test_cleanup_eligible_boundary():
    now = datetime(2026, 1, 20, tzinfo=timezone.utc)
    t = lambda days, state="on": tg.ToggleView(  # noqa: E731
        name="x", state=state, changed_at=(now - timedelta(days=days)).isoformat())
    assert tg.cleanup_eligible(t(14), now) and tg.cleanup_eligible(t(30), now)
    assert not tg.cleanup_eligible(t(13), now) and not tg.cleanup_eligible(t(30, "testers"), now)
    assert not tg.cleanup_eligible(tg.ToggleView(name="x", state="on"), now)


def test_with_machine_keeps_other_labels():
    tester = tg.Tester
    assert tg.with_machine([], "1.1.1.1") == [tester(ip="1.1.1.1", label=tg.MACHINE_LABEL)]
    # an IP already listed under another label is not duplicated
    assert tg.with_machine([tester(ip="1.1.1.1", label="Ann")], "1.1.1.1") == [tester(ip="1.1.1.1", label="Ann")]


def test_toggles_api_is_not_swallowed_by_the_catch_all(api):
    assert api.get("/api/toggles/test/testers").status_code == 200
    assert api.get("/api/nothing-here").status_code == 404


def test_hourly_loop_runs_the_refresh(api, monkeypatch):
    from mifal import hub as hub_mod

    calls: list[int] = []

    async def fake(hub):
        calls.append(1)

    monkeypatch.setattr(hub_mod, "TOGGLES_FIRST_S", 0)
    monkeypatch.setattr(hub_mod.toggles_mod, "refresh_all_machine_ips", fake)

    async def run_loop() -> None:
        task = asyncio.create_task(api.app.state.hub._toggles_loop())
        for _ in range(100):
            if calls:
                break
            await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    api.portal.call(run_loop)
    assert calls == [1]


# ---- ticket smoke specs (issue #182) -------------------------------------------------------------


def _on(name: str, ticket: int | None, days: float, state: str = "on") -> tg.ToggleView:
    at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return tg.ToggleView(name=name, state=state, ticket=ticket, changed_at=at)  # type: ignore[arg-type]


def test_cleanup_ticket_text_smoke_section():
    t = _on("shop-5-menu", 5, 20)
    _, with_spec = tg.cleanup_ticket_text(t, spec_exists=True)
    assert "## Smoke test" in with_spec and "smoke/flows/<slug>.spec.ts" in with_spec
    assert "no `toggle` checks, no skips for Off" in with_spec and "Remove `smoke/tickets/5.spec.ts`" in with_spec
    _, no_spec = tg.cleanup_ticket_text(t, spec_exists=False)
    assert "Smoke test" not in no_spec
    _, no_ticket = tg.cleanup_ticket_text(_on("legacy", None, 20))
    assert "Search `smoke/tickets/`" in no_ticket and "`legacy`" in no_ticket
    assert tg.cleanup_ticket_text(t)[0].startswith(tg.CLEANUP_TITLE_PREFIX)


def test_ticket_specs_reads_the_default_branch(tmp_path):
    from cli_helpers import sh

    root = make_git_repo(tmp_path / "repo", origin=True)
    (root / "smoke" / "tickets").mkdir(parents=True)
    (root / "smoke" / "tickets" / "5.spec.ts").write_text("x")
    (root / "smoke" / "tickets" / "notes.md").write_text("x")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "spec", cwd=root)
    assert tg.ticket_specs(type("C", (), {"project": load_project(root), "id": "t"})()) == set()  # origin/main lacks it
    sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=root)
    ctx = type("C", (), {"project": load_project(root), "id": "t"})()
    assert tg.ticket_specs(ctx) == set()  # type: ignore[arg-type]  # remembered: git is not asked again within the TTL
    tg._SPECS.clear()
    assert tg.ticket_specs(ctx) == {5}  # type: ignore[arg-type]
    plain = tmp_path / "plain"
    plain.mkdir()
    assert tg.ticket_specs(type("C", (), {"project": load_project(plain), "id": "p"})()) == set()  # type: ignore[arg-type]


def test_orphan_specs():
    toggles = [_on("a", 1, 20), _on("b", 2, 2), _on("c", 3, 40, state="off")]
    found = tg.orphan_specs({1, 2, 3, 4}, toggles)
    assert [(o.ticket, o.toggle, o.reason) for o in found] == [(1, "a", "on-14d"), (4, None, "no-toggle")]


def test_repo_has_no_ticket_smoke_specs():
    from pathlib import Path

    assert not (Path(__file__).resolve().parents[2] / "smoke" / "tickets").exists()


def test_service_view_carries_the_cleanup_days():
    assert tg.ServiceView(repo="r", name="r", reachable=True).cleanup_after_days == tg.CLEANUP_AFTER_DAYS
