"""Issue #181: the "Smoke tests" card: status from the default branch, the setup ticket, and "Run smoke now".

Every repo here lives under `tmp_path` (the `live` fixture): nothing is written to the mifal checkout or `~/.mifal`."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest
import yaml
from api_helpers import R, ctx_of
from cli_helpers import sh
from fastapi.testclient import TestClient
from smoke_fake_service import FakeService
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import smoke_card as sc
from mifal.db import IssueRow
from mifal.github.fake import FakeGitHub
from mifal.runtime.paths import RuntimePaths

URL = f"{R}/prod/smoke"

API_OK = "- name: health\n  path: /api/health\n  json_keys: [status]\n- path: /api/health\n"
FLOW_OK = "import { test, expect } from '@playwright/test'\ntest('home', async ({ page, baseURL }) => {\n  await page.goto(baseURL!)\n})\n"


@pytest.fixture(autouse=True)
def clean_state():
    sc._running.clear()
    yield
    sc._running.clear()


def commit_smoke(root, files: dict[str, str], message: str = "smoke") -> None:
    """Commit `files` on main and push them to origin (the card reads `origin/main`)."""
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", message, cwd=root)
    sh("git", "push", "origin", "main", cwd=root)


def write_prod(root, url: str | None = "http://127.0.0.1:9") -> None:
    d = root / ".mifal" / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "deploy.sh").write_text("#!/bin/sh\n")
    (d / "prod.yaml").write_text(yaml.safe_dump({"url": url} if url else {}))


def fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def smoke_issues(live) -> list:
    return [i for i in fake(live).state.issues if sc.MARKER in i.body]


def root_of(live):
    return ctx_of(live).project.root


# -- status -------------------------------------------------------------------------------------


def test_status_none_without_smoke_folder(live: TestClient):
    body = live.get(URL).json()
    assert body["state"] == "none" and body["checks"] == body["flows"] == body["tickets"] == 0
    assert body["prod_url_set"] is False and body["last_run"] is None and body["setup_ticket"] is None


def test_status_suite_counts_and_ignores_uncommitted_files(live: TestClient):
    root = root_of(live)
    commit_smoke(root, {
        "smoke/api.yaml": API_OK, "smoke/flows/home.spec.ts": FLOW_OK, "smoke/flows/two.spec.ts": FLOW_OK,
        "smoke/tickets/7.spec.ts": FLOW_OK,
    })
    (root / "smoke" / "flows" / "uncommitted.spec.ts").write_text(FLOW_OK)  # not on the default branch: not counted
    body = live.get(URL).json()
    assert body["state"] == "suite" and body["error"] == ""
    assert (body["checks"], body["flows"], body["tickets"]) == (2, 2, 1)
    assert body["ref"] == "origin/main"


def test_status_invalid_api_yaml_reports_the_loader_error(live: TestClient):
    commit_smoke(root_of(live), {"smoke/api.yaml": "- name: x\n  status: not-a-number\n"})
    body = live.get(URL).json()
    assert body["state"] == "invalid"
    assert "api.yaml" in body["error"] and "path" in body["error"]
    assert str(root_of(live)) not in body["error"]


def test_status_invalid_for_a_fixture_outside_the_list(live: TestClient):
    bad = "import { test } from '@playwright/test'\ntest('x', async ({ page, browser }) => {})\n"
    commit_smoke(root_of(live), {"smoke/flows/bad.spec.ts": bad})
    body = live.get(URL).json()
    assert body["state"] == "invalid"
    assert 'smoke/flows/bad.spec.ts: fixture "browser" is not allowed' in body["error"]


def test_invalid_fixtures_reads_renames_and_defaults():
    ok = {"a": "test('x', async ({ page, context, request, baseURL, toggle }) => {})"}
    assert sc.invalid_fixtures(ok) == ""
    renamed = {"a": "test('x', async ({ page: p, baseURL = '', ...rest }) => {})"}
    assert sc.invalid_fixtures(renamed) == ""
    assert 'fixture "playwright"' in sc.invalid_fixtures({"a": "test('x', async ({ playwright }) => {})"})


def test_status_folder_without_usable_files_is_none(live: TestClient):
    commit_smoke(root_of(live), {"smoke/README.md": "notes"})
    assert live.get(URL).json()["state"] == "none"


def test_status_hint_when_prod_has_no_url(live: TestClient):
    root = root_of(live)
    assert live.get(URL).json()["prod_url_set"] is False
    write_prod(root, url=None)
    assert live.get(URL).json()["prod_url_set"] is False
    write_prod(root)
    body = live.get(URL).json()
    assert body["prod_url_set"] is True and body["prod_configured"] is True


def test_last_run_from_a_manual_run_folder(live: TestClient):
    root = root_of(live)
    d = sc.runs_dir(ctx_of(live).project) / "20260101T000000Z"
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"state": "done", "started_at": "2026-01-01T00:00:00+00:00", "finished_at": "2026-01-01T00:00:09+00:00"}))
    (d / "smoke.json").write_text(json.dumps({"summary": {"total": 3, "passed": 2, "failed": 1}, "errors": []}))
    last = live.get(URL).json()["last_run"]
    assert last["source"] == "manual" and last["id"] == "20260101T000000Z"
    assert (last["passed"], last["failed"], last["total"], last["ok"]) == (2, 1, 3, False)
    assert not (root / "smoke").exists()


def test_last_run_from_the_latest_verify_run(live: TestClient):
    ctx = ctx_of(live)
    paths = RuntimePaths(ctx.project)
    step = SimpleNamespace(id="05-smoke", node_id="smoke", files=SimpleNamespace(smoke="smoke.json"))
    rec = SimpleNamespace(ticket="9", seq=2, finished_at="2026-02-02T00:00:00+00:00", created_at="x", steps=[step])
    d = paths.step_dir("9", 2, "05-smoke")
    d.mkdir(parents=True)
    (d / "smoke.json").write_text(json.dumps({"summary": {"total": 4, "passed": 4, "failed": 0}, "errors": []}))

    class Idx:
        def list(self, ticket=None, limit=200):
            return [SimpleNamespace(kind="verify", ticket="9", seq=2)]

        def load(self, ticket, seq):
            return rec

    src = sc.sources_of(ctx)
    src.index = Idx()
    last = sc.last_run(src)
    assert (last.source, last.ticket, last.seq, last.step, last.ok) == ("verify", "9", 2, "05-smoke", True)
    assert (last.passed, last.total) == (4, 4)


# -- the ticket ---------------------------------------------------------------------------------


def test_setup_opens_one_ticket_in_ready_and_a_second_click_is_a_noop(live: TestClient):
    r = live.post(f"{URL}/setup")
    assert r.status_code == 200, r.text
    (issue,) = smoke_issues(live)
    assert issue.body.startswith(sc.MARKER) and issue.title == "Create smoke tests"
    assert "mifal:toggle:no" in issue.labels and "mifal:wf:default" in issue.labels
    assert "smoke/api.yaml" in issue.body and "smoke/flows" in issue.body and "mifal smoke --repo" in issue.body
    assert "create, change or delete real data" in issue.body
    assert r.json()["setup_ticket"]["number"] == issue.number
    board = live.get(f"{R}/workflows/default/board").json()
    assert {c["number"]: c["column"] for c in board["cards"]}[issue.number] != "backlog"

    again = live.post(f"{URL}/setup")
    assert again.status_code == 200 and again.json()["setup_ticket"]["number"] == issue.number
    assert len(smoke_issues(live)) == 1


def test_a_lookalike_ticket_without_the_label_does_not_count(live: TestClient):
    with Session(ctx_of(live).engine) as s:
        s.add(IssueRow(number=50, title="x", body=f"{sc.MARKER}\nbody", state="open", url="u", labels_json="[]"))
        s.commit()
    assert live.get(URL).json()["setup_ticket"] is None
    assert live.post(f"{URL}/setup").status_code == 200
    (issue,) = smoke_issues(live)  # the look-alike is only a cached row: mifal opened its own
    assert issue.number != 50


def test_a_closed_ticket_lets_the_button_open_a_new_one(live: TestClient):
    live.post(f"{URL}/setup")
    (issue,) = smoke_issues(live)
    with Session(ctx_of(live).engine) as s:
        row = s.get(IssueRow, issue.number)
        row.state = "closed"
        s.add(row)
        s.commit()
    assert live.get(URL).json()["setup_ticket"] is None


# -- run now ------------------------------------------------------------------------------------


def wait_run(live, run_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = live.get(f"{URL}/runs/{run_id}").json()
        if body["state"] != "running":
            return body
        time.sleep(0.1)
    raise AssertionError("smoke run did not finish")


@pytest.fixture
def service():
    s = FakeService().start()
    try:
        yield s
    finally:
        s.stop()


def test_run_now_runs_the_suite_against_prod(live: TestClient, service):
    root = root_of(live)
    write_prod(root, service.url)
    commit_smoke(root, {"smoke/api.yaml": "- name: health\n  path: /api/health\n  json_keys: [status]\n"})
    r = live.post(f"{URL}/run")
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "running"
    done = wait_run(live, r.json()["id"])
    assert done["state"] == "done", done
    assert done["report"]["summary"]["passed"] == 1 and done["report"]["summary"]["failed"] == 0
    assert done["report"]["base_url"] == service.url
    assert "GET /api/health" in service.paths
    card = live.get(URL).json()
    assert card["running"] is None and card["last_run"]["source"] == "manual" and card["last_run"]["ok"] is True
    assert not list(root.glob("smoke/**/smoke.json"))  # the run reads a snapshot, never writes into the checkout


def test_a_failing_run_is_reported_not_raised(live: TestClient, service):
    root = root_of(live)
    write_prod(root, service.url)
    commit_smoke(root, {"smoke/api.yaml": "- path: /nope\n"})
    done = wait_run(live, live.post(f"{URL}/run").json()["id"])
    assert done["state"] == "done"
    assert done["report"]["summary"]["failed"] == 1
    assert live.get(URL).json()["last_run"]["ok"] is False


def test_a_crash_in_the_runner_is_an_error_state(live: TestClient, service, monkeypatch):
    write_prod(root_of(live), service.url)

    def boom(*a, **kw):
        raise RuntimeError("playwright is gone")

    monkeypatch.setattr(sc, "run_smoke", boom)
    done = wait_run(live, live.post(f"{URL}/run").json()["id"])
    assert done["state"] == "error" and "playwright is gone" in done["error"] and done["report"] is None


def test_a_run_that_finishes_while_it_is_polled_is_never_interrupted(live: TestClient, monkeypatch):
    """#677: the job writes its final state and then leaves _running; a poll that read state.json just before that
    must not see "not live + stale running" and call the run interrupted."""
    project = ctx_of(live).project
    run_id = sc._new_id(project)
    d = sc.runs_dir(project) / run_id
    d.mkdir(parents=True)
    sc._write_state(d, state="running", started_at="t0")
    sc._running[str(project.root)] = sc.SmokeRunning(id=run_id, started_at="t0")
    real_read = sc._read_json
    calls = []

    def finishing_read(path):
        if not calls:  # the job finishes right after the poll's first read
            sc._write_state(d, state="error", started_at="t0", finished_at="t1", error="x")
            sc._running.pop(str(project.root), None)
            calls.append(path)
            return {"state": "running", "started_at": "t0"}
        return real_read(path)

    monkeypatch.setattr(sc, "_read_json", finishing_read)
    view = sc.get_run(project, run_id)
    assert view is not None and view.state != "interrupted"
    monkeypatch.setattr(sc, "_read_json", real_read)
    assert sc.get_run(project, run_id).state == "error"


def test_run_needs_prod_set_up_and_a_url(live: TestClient):
    r = live.post(f"{URL}/run")
    assert r.status_code == 422 and "not set up" in r.json()["detail"]
    write_prod(root_of(live), url=None)
    r = live.post(f"{URL}/run")
    assert r.status_code == 422
    assert not sc.runs_dir(ctx_of(live).project).exists()


def test_a_second_run_while_one_is_running_is_refused(live: TestClient, service, monkeypatch):
    write_prod(root_of(live), service.url)
    import threading

    gate = threading.Event()
    monkeypatch.setattr(sc, "run_smoke", lambda *a, **kw: gate.wait(10))
    first = live.post(f"{URL}/run").json()
    try:
        assert live.get(URL).json()["running"]["id"] == first["id"]
        r = live.post(f"{URL}/run")
        assert r.status_code == 409 and "already running" in r.json()["detail"]
        assert live.get(f"{URL}/runs/{first['id']}").json()["state"] == "running"
    finally:
        gate.set()
    assert wait_run(live, first["id"])["state"] == "done"


def test_run_is_refused_during_a_deploy(live: TestClient, service):
    import asyncio

    from mifal import prod as prod_mod

    root = root_of(live)
    write_prod(root, service.url)
    lock = prod_mod._locks.setdefault(str(root), asyncio.Lock())

    async def hold():
        await lock.acquire()

    asyncio.new_event_loop().run_until_complete(hold())  # locked() is all the guard reads
    try:
        r = live.post(f"{URL}/run")
        assert r.status_code == 409 and "deploying" in r.json()["detail"]
        assert live.get(URL).json()["blocked_reason"] == "deploying"
    finally:
        prod_mod._locks.pop(str(root), None)
    assert service.paths == []


def test_run_is_refused_while_a_verify_run_is_open(live: TestClient, service, monkeypatch):
    write_prod(root_of(live), service.url)
    ctx = ctx_of(live)
    monkeypatch.setattr(ctx.runtime.index, "active", lambda: [SimpleNamespace(kind="verify")])
    r = live.post(f"{URL}/run")
    assert r.status_code == 409 and "verify run" in r.json()["detail"]
    assert live.get(URL).json()["blocked_reason"] == "verify_open"
    assert service.paths == []


def test_nothing_blocks_the_run_by_default(live: TestClient):
    assert live.get(URL).json()["blocked_reason"] is None


def test_run_state_ids_and_files_are_guarded(live: TestClient):
    assert live.get(f"{URL}/runs/nope").status_code == 404
    assert live.get(f"{URL}/runs/20260101T000000Z").status_code == 404  # well-formed, no folder
    d = sc.runs_dir(ctx_of(live).project) / "20260101T000000Z"
    (d / "artifacts" / "single" / "x").mkdir(parents=True)
    (d / "artifacts" / "single" / "x" / "screenshot.png").write_bytes(b"png")
    (d / "secret.txt").write_text("no")
    ok = live.get(f"{URL}/runs/20260101T000000Z/files/artifacts/single/x/screenshot.png")
    assert ok.status_code == 200 and ok.content == b"png"
    for name in ("secret.txt", "../secret.txt", "artifacts/single/../../secret.txt", "state.json"):
        assert live.get(f"{URL}/runs/20260101T000000Z/files/{name}").status_code == 404
    assert live.get(f"{URL}/runs/..%2F..%2Fx/files/smoke.json").status_code == 404


def test_a_run_folder_without_a_report_is_an_interrupted_run(live: TestClient):
    d = sc.runs_dir(ctx_of(live).project) / "20260101T000000Z"
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"state": "running", "started_at": "2026-01-01T00:00:00+00:00"}))
    body = live.get(f"{URL}/runs/20260101T000000Z").json()
    assert body["state"] == "interrupted" and body["report"] is None


def test_snapshot_caps_the_file_count_and_skips_big_files(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "MAX_FILES", 3)
    monkeypatch.setattr(sc, "MAX_FILE_CHARS", 10)
    blobs = {"smoke/a.ts": "x", "smoke/big.ts": "y" * 11, "smoke/b.ts": "z", "smoke/c.ts": "w"}
    git = SimpleNamespace(list_files=lambda ref, prefix: sorted(blobs), show_file=lambda ref, name: blobs[name])
    assert sc.snapshot(git, "main", tmp_path) == ["smoke/a.ts", "smoke/b.ts"]  # c.ts is past the cap, big.ts too big
    assert sorted(p.name for p in (tmp_path / "smoke").iterdir()) == ["a.ts", "b.ts"]


def test_prune_runs_keeps_the_newest_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "runs_dir", lambda project: tmp_path)
    ids = [f"20261201T0000{n:02d}Z" for n in range(5)]
    for i in ids:
        (tmp_path / i).mkdir()
    (tmp_path / "notes").mkdir()
    assert sorted(sc.prune_runs(None, 2)) == ids[:3]
    assert sorted(p.name for p in tmp_path.iterdir()) == [*ids[3:], "notes"]
