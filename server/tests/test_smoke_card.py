"""The Smoke tests card (#181, toggle `mifal-181-smoke-card`): status from the default branch, the setup ticket, run now.

Fake GitHub, fake deployed service (`smoke_fake_service`): nothing real is touched."""

from __future__ import annotations

import asyncio
import subprocess
import threading
from pathlib import Path

import pytest
import yaml
from api_helpers import R, ctx_of
from smoke_fake_service import TOKEN, FakeService
from test_api_integration import live, wait_for  # noqa: F401  (fixture)

from mifal import prod as prod_mod
from mifal import smoke_card
from mifal.home import load_global_settings, save_global_settings

P = f"{R}/prod/smoke"
GOOD_SPEC = "import { test } from '@playwright/test'\ntest('home', async ({ page, baseURL }) => { await page.goto(baseURL!) })\n"
BAD_SPEC = "import { test } from '@playwright/test'\ntest('x', async ({ page, browser }) => {})\n"
API = [{"name": "health", "path": "/api/health"}]


@pytest.fixture
def svc():
    s = FakeService().start()
    yield s
    s.stop()


def _on(live, value: bool = True) -> None:
    home = live.app.state.hub.home
    save_global_settings(home, load_global_settings(home).model_copy(update={"smoke_card": value}))


@pytest.fixture
def card(live):
    _on(live)
    return live


def _root(live) -> Path:
    return ctx_of(live).project.root


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def commit_smoke(live, files: dict[str, str]) -> None:
    """Commit `files` (relative to the repo) on main and move origin/main there, like a merged PR."""
    root = _root(live)
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
        _git(root, "add", "-f", rel)
    _git(root, "commit", "-m", "smoke")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")


def set_prod(live, svc: FakeService | None) -> None:
    d = ctx_of(live).project.mifal_dir / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "prod.yaml").write_text(yaml.safe_dump({"url": svc.url, "smoke_token": TOKEN, "timeout_s": 2}))


def wait_run(live, run_id: str, timeout: float = 30.0) -> dict:
    return wait_for(lambda: (r := live.get(f"{P}/runs/{run_id}").json())["status"] != "running" and r, timeout)


# -- the toggle -------------------------------------------------------------------------------------


def test_everything_is_404_while_the_toggle_is_off(live):
    assert live.get(P).status_code == 404
    assert live.post(f"{P}/setup").status_code == 404
    assert live.post(f"{P}/run").status_code == 404
    assert live.get(f"{P}/runs/20260101-000000-abcd").status_code == 404


# -- status -----------------------------------------------------------------------------------------


def test_none_when_the_branch_has_no_smoke_folder(card):
    body = card.get(P).json()
    assert body["state"] == "none" and (body["api_checks"], body["flows"], body["ticket_specs"]) == (0, 0, 0)
    assert body["prod_url_missing"] is True and body["last_run"] is None and body["setup_ticket"] is None


def test_suite_counts_come_from_the_default_branch_not_the_working_tree(card, svc):
    set_prod(card, svc)
    commit_smoke(card, {
        "smoke/api.yaml": yaml.safe_dump(API + [{"name": "me", "path": "/api/me"}]),
        "smoke/flows/home.spec.ts": GOOD_SPEC, "smoke/flows/other.spec.ts": GOOD_SPEC,
        "smoke/tickets/7.spec.ts": GOOD_SPEC,
    })
    (_root(card) / "smoke" / "flows" / "uncommitted.spec.ts").write_text(GOOD_SPEC)  # not on the branch
    body = card.get(P).json()
    assert body["state"] == "suite" and body["error"] is None
    assert (body["api_checks"], body["flows"], body["ticket_specs"]) == (2, 2, 1)
    assert body["prod_url_missing"] is False and body["branch"] == "main"


def test_invalid_api_yaml_reports_the_loader_error(card):
    commit_smoke(card, {"smoke/api.yaml": "- name: [unclosed\n"})
    body = card.get(P).json()
    assert body["state"] == "invalid" and "api.yaml" in body["error"] and "mifal-smoke-" not in body["error"]


def test_a_spec_with_a_fixture_outside_the_list_is_invalid(card):
    commit_smoke(card, {"smoke/api.yaml": yaml.safe_dump(API), "smoke/flows/bad.spec.ts": BAD_SPEC})
    body = card.get(P).json()
    assert body["state"] == "invalid"
    assert "smoke/flows/bad.spec.ts: unknown fixture 'browser'" in body["error"]


# -- the setup ticket -------------------------------------------------------------------------------


def test_setup_opens_one_ticket_and_a_second_click_is_a_no_op(card):
    gh = ctx_of(card).runtime.ports.github
    first = card.post(f"{P}/setup")
    assert first.status_code == 200, first.text
    made = first.json()
    assert made["created"] is True
    issue = gh.get_issue(made["number"])
    assert issue.body.startswith(smoke_card.SETUP_MARKER)
    assert "mifal:toggle:no" in issue.labels
    assert "smoke/api.yaml" in issue.body and "Read-only against prod" in issue.body and "mifal smoke --repo" in issue.body

    second = card.post(f"{P}/setup").json()
    assert second == {"number": made["number"], "url": made["url"], "created": False}
    assert len([c for c in gh._state.calls if c.startswith("create_issue")]) == 1
    assert card.get(P).json()["setup_ticket"] == made["number"]
    assert any(c["number"] == made["number"] for c in card.get(f"{R}/workflows/default/board").json()["cards"])


# -- run now ----------------------------------------------------------------------------------------


def test_run_now_runs_the_suite_against_prod(card, svc):
    set_prod(card, svc)
    commit_smoke(card, {"smoke/api.yaml": yaml.safe_dump(API)})
    started = card.post(f"{P}/run")
    assert started.status_code == 202, started.text
    run_id = started.json()["id"]
    done = wait_run(card, run_id)
    assert done["status"] == "done" and done["ok"] is True
    assert (done["report"]["summary"]["total"], done["report"]["summary"]["passed"]) == (1, 1)
    assert "GET /api/health" in svc.paths
    assert (_root(card) / ".mifal" / "runtime" / "smoke" / run_id / "smoke.json").is_file()
    assert "smoke-token" not in card.get(f"{P}/runs/{run_id}/files/smoke.json").text

    last = card.get(P).json()["last_run"]
    assert last["source"] == "manual" and last["run_id"] == run_id and last["ok"] is True and last["passed"] == 1


def test_a_failing_run_is_reported_not_raised(card, svc):
    set_prod(card, svc)
    commit_smoke(card, {"smoke/api.yaml": yaml.safe_dump([{"name": "broken", "path": "/api/broken", "status": 200}])})
    done = wait_run(card, card.post(f"{P}/run").json()["id"])
    assert done["status"] == "done" and done["ok"] is False and done["report"]["summary"]["failed"] == 1
    assert card.get(P).json()["last_run"]["ok"] is False


def test_run_needs_a_prod_url(card):
    r = card.post(f"{P}/run")
    assert r.status_code == 422 and r.json()["reason"] == "not_ready"


def test_a_second_run_while_one_is_running_is_refused(card, svc, monkeypatch):
    set_prod(card, svc)
    gate = threading.Event()
    real = smoke_card.run_smoke
    monkeypatch.setattr(smoke_card, "run_smoke", lambda *a, **k: (gate.wait(10), real(*a, **k))[1])
    run_id = card.post(f"{P}/run").json()["id"]
    assert card.get(f"{P}/runs/{run_id}").json()["status"] == "running"
    assert card.get(P).json()["running_run"] == run_id
    busy = card.post(f"{P}/run")
    assert busy.status_code == 409 and busy.json()["reason"] == "busy"
    gate.set()
    assert wait_run(card, run_id)["status"] == "done"
    assert card.post(f"{P}/run").status_code == 202  # free again
    wait_for(lambda: card.get(P).json()["running_run"] is None)


def test_run_is_refused_during_a_deploy(card, svc):
    set_prod(card, svc)
    lock = prod_mod._locks.setdefault(str(_root(card)), asyncio.Lock())
    asyncio.run(lock.acquire())  # a deploy holds it
    try:
        r = card.post(f"{P}/run")
        assert r.status_code == 409 and "production action" in r.json()["detail"]
    finally:
        prod_mod._locks.pop(str(_root(card)), None)


def test_run_is_refused_while_a_verify_run_is_open(card, svc, monkeypatch):
    set_prod(card, svc)
    monkeypatch.setattr(smoke_card, "open_verify_runs", lambda index: [object()])
    r = card.post(f"{P}/run")
    assert r.status_code == 409 and "verify run" in r.json()["detail"]


def test_run_state_ids_and_files_are_guarded(card, svc):
    assert card.get(f"{P}/runs/20260101-000000-abcd").status_code == 404
    assert card.get(f"{P}/runs/..%2F..%2Fetc").status_code in (404, 422)
    set_prod(card, svc)
    run_id = card.post(f"{P}/run").json()["id"]
    wait_run(card, run_id)
    assert card.get(f"{P}/runs/{run_id}/files/smoke.json").status_code == 200
    assert card.get(f"{P}/runs/{run_id}/files/..%2Fsmoke.json").status_code == 404
    assert card.get(f"{P}/runs/{run_id}/files/secret.txt").status_code == 404


def test_a_run_folder_without_a_report_is_an_interrupted_run(card):
    d = _root(card) / ".mifal" / "runtime" / "smoke" / "20260101-000000-abcd"
    d.mkdir(parents=True)
    body = card.get(f"{P}/runs/20260101-000000-abcd").json()
    assert body["status"] == "error" and "interrupted" in body["error"]
