"""Issue #180: the "Add feature toggle support" card: state from what mifal can see, the button, the planner rule."""

from __future__ import annotations

import json
import logging
import stat
from types import SimpleNamespace

import pytest
import yaml
from api_helpers import R, ctx_of
from fake_toggle_service import ADMIN_TOKEN, SMOKE_TOKEN, Served, build_app
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import toggles_setup as ts
from mifal.db import IssueRow
from mifal.github.fake import FakeGitHub
from mifal.prod import releases_path
from mifal.settings import load_repo_settings
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import GhPr
from mifal.schemas import PrRef

URL = f"{R}/prod/toggles-setup"


@pytest.fixture(autouse=True)
def fresh_cache():
    ts._cache.clear()
    yield
    ts._cache.clear()


@pytest.fixture
def svc(tmp_path):
    with Served(build_app(tmp_path / "svc.db")) as s:
        yield s


def names_of(root) -> tuple[str, str]:
    from mifal.config import load_project

    return ts.env_names(load_project(root))


def write_prod(root, url: str = "http://127.0.0.1:9", toggles: bool = False) -> None:
    admin, smoke = names_of(root)
    d = root / ".mifal" / "prod"
    d.mkdir(parents=True, exist_ok=True)
    (d / "deploy.sh").write_text("#!/bin/sh\n")
    data: dict = {"url": url}
    if toggles:
        data["toggles"] = {"base_url": url, "admin_token_env": admin, "smoke_token_env": smoke}
    (d / "prod.yaml").write_text(yaml.safe_dump(data))


def write_tokens(root, admin: str = ADMIN_TOKEN) -> None:
    a, sm = names_of(root)
    (root / ".env").write_text(f"{a}={admin}\n{sm}={SMOKE_TOKEN}\n")


def fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def setup_issues(live) -> list:
    return [i for i in fake(live).state.issues if ts.MARKER in i.body]


def src_of(live, **kw) -> ts.Sources:
    src = ts.sources_of(ctx_of(live))
    for k, v in kw.items():
        setattr(src, k, v)
    return src


def seed_ticket(live, number: int, state: str, labels: str = '["mifal:toggle:no"]') -> None:
    with Session(ctx_of(live).engine) as s:
        s.add(IssueRow(number=number, title=ts.TITLE, body=f"{ts.MARKER}\nbody", state=state, url=f"https://x/issues/{number}", labels_json=labels))
        s.commit()


def merged_run(**kw):
    pr = PrRef(number=5, url="https://x/pull/5", state="merged", merged_at="2026-01-01T00:00:00+00:00")
    return SimpleNamespace(kind="issue", status="succeeded", seq=1, current=[], pr=pr, **kw)


class Idx:
    def __init__(self, *runs):
        self.runs = list(runs)

    def list(self, ticket=None, limit=200):
        return self.runs


class Gh:
    def get_pr(self, number):
        return GhPr(number=number, state="merged", merge_commit_sha="abc1234abc1234", head="h", base="main")


def release(live, sha: str) -> None:
    path = releases_path(ctx_of(live).project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{"at": "2026-02-01T00:00:00+00:00", "action": "deploy", "release": "r1", "sha": sha, "result": "ok"}]))


# ---- states -------------------------------------------------------------------------------------


def test_not_set_up(live: TestClient):
    body = live.get(URL).json()
    assert body["state"] == "not_set_up" and body["ticket"] is None
    assert body["stack"] == "other" and body["prod_env_names"] == ["MIFAL_ADMIN_TOKEN", "MIFAL_SMOKE_TOKEN", "MIFAL_TRUSTED_PROXIES"]


def test_ticket_open_then_waiting_deploy_then_cannot_connect(live: TestClient):
    root = ctx_of(live).project.root
    write_prod(root, toggles=True)
    write_tokens(root)
    seed_ticket(live, 41, "open")
    view = ts.compute_state(src_of(live, index=Idx(), github=Gh()))
    assert view.state == "ticket_open" and view.ticket.number == 41 and view.ticket.state == "open"

    with Session(ctx_of(live).engine) as s:
        row = s.get(IssueRow, 41)
        row.state = "closed"
        s.add(row)
        s.commit()
    src = src_of(live, index=Idx(merged_run()), github=Gh())
    ts._cache.clear()
    assert ts.compute_state(src).state == "waiting_deploy"

    release(live, "abc1234abc1234def")  # the merged commit is live, but the service does not answer
    ts._cache.clear()
    view = ts.compute_state(src)
    assert view.state == "cannot_connect" and view.reason.startswith("unreachable") and view.hint


def test_closed_without_merge_does_not_count(live: TestClient):
    seed_ticket(live, 42, "closed")
    view = ts.compute_state(src_of(live, index=Idx(), github=Gh()))
    assert view.state == "not_set_up"


def test_marker_without_the_label_is_not_a_setup_ticket(live: TestClient):
    seed_ticket(live, 43, "open", labels="[]")
    assert ts.compute_state(src_of(live, index=Idx(), github=Gh())).state == "not_set_up"


def test_button_reopens_setup_when_configured_but_no_ticket(live: TestClient):
    root = ctx_of(live).project.root
    write_prod(root, toggles=True)
    assert live.get(URL).json()["state"] == "cannot_connect"
    r = live.post(URL)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "ticket_open" and len(setup_issues(live)) == 1


def test_connected_without_any_ticket(live: TestClient, svc):
    root = ctx_of(live).project.root
    write_prod(root, svc.url, toggles=True)
    write_tokens(root)
    body = live.get(URL).json()
    assert body["state"] == "connected" and body["ticket"] is None and body["toggle_count"] == 2
    assert ts.planner_block_reason(src_of(live)) is None


@pytest.mark.parametrize(("suffix", "token", "needle"), [
    ("", "wrong-token", "401"),
    ("/nope", ADMIN_TOKEN, "404"),
    (":9", ADMIN_TOKEN, "unreachable"),
])
def test_cannot_connect_reasons(live: TestClient, svc, suffix, token, needle):
    root = ctx_of(live).project.root
    url = svc.url + suffix if suffix.startswith("/") else (svc.url.rsplit(":", 1)[0] + suffix if suffix else svc.url)
    write_prod(root, url, toggles=True)
    write_tokens(root, token)
    body = live.post(f"{URL}/check").json()
    assert body["state"] == "cannot_connect" and needle in body["reason"] and body["hint"]
    assert token not in json.dumps(body)


def test_missing_local_token_is_reported(live: TestClient):
    write_prod(ctx_of(live).project.root, toggles=True)
    assert "not in mifal's .env" in live.post(f"{URL}/check").json()["reason"]


# ---- the button ---------------------------------------------------------------------------------


def test_button_opens_one_ticket_and_writes_tokens(live: TestClient, caplog):
    caplog.set_level(logging.DEBUG)
    root = ctx_of(live).project.root
    write_prod(root)
    r = live.post(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "ticket_open" and body["ticket"]["state"] == "open"
    (issue,) = setup_issues(live)
    assert body["ticket"]["number"] == issue.number
    assert "mifal:toggle:no" in issue.labels and "mifal:wf:default" in issue.labels
    assert "GET /api/features" in issue.body and "mint_session" in issue.body and "MIFAL_ADMIN_TOKEN" in issue.body

    env = (root / ".env").read_text()
    tokens = [line.split("=", 1)[1] for line in env.splitlines()]
    assert len(tokens) == 2 and all(len(t) >= 32 for t in tokens)
    assert stat.S_IMODE((root / ".env").stat().st_mode) == 0o600
    prod = yaml.safe_load((root / ".mifal" / "prod" / "prod.yaml").read_text())
    assert prod["url"] == "http://127.0.0.1:9"
    admin, smoke = names_of(root)
    assert prod["toggles"] == {"base_url": "http://127.0.0.1:9", "admin_token_env": admin, "smoke_token_env": smoke}
    assert admin.startswith("MIFAL_TOGGLES_") and admin.endswith("_ADMIN_TOKEN")
    assert not ({admin, smoke} & set(load_repo_settings(ctx_of(live).project).env_allow))
    for t in tokens:
        assert t not in issue.body and t not in json.dumps(body) and t not in caplog.text and t not in live.get(URL).text

    # a second click, and a click with the ticket open, change nothing
    again = live.post(URL)
    assert again.json()["ticket"]["number"] == issue.number
    assert len(setup_issues(live)) == 1 and (root / ".env").read_text() == env


def test_button_needs_prod_setup(live: TestClient):
    assert live.post(URL).status_code == 422
    assert setup_issues(live) == []


def test_stack_detection(tmp_path):
    from mifal.config import load_project

    def project(files: dict[str, str]):
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        root.mkdir()
        for name, text in files.items():
            (root / name).write_text(text)
        return load_project(root)

    assert ts.detect_stack(project({"pyproject.toml": 'dependencies = ["fastapi>=0.1", "SQLAlchemy"]'})) == "fastapi-sqlalchemy"
    assert ts.detect_stack(project({"requirements.txt": "fastapi\nsqlalchemy==2\n"})) == "fastapi-sqlalchemy"
    assert ts.detect_stack(project({"pyproject.toml": 'dependencies = ["fastapi"]'})) == "other"
    assert ts.detect_stack(project({"package.json": '{"dependencies": {"express": "4"}}'})) == "other"
    title, body = ts.setup_ticket_text("fastapi-sqlalchemy", project({}))
    assert "contrib/toggles-fastapi" in body and body.startswith(ts.MARKER) and title == ts.TITLE
    assert "contrib/toggles-fastapi" in ts.setup_ticket_text("other", project({}))[1]  # the reference for behaviour only
    assert "Implement the `/__mifal/` contract" in ts.setup_ticket_text("other", project({}))[1]


# ---- reveal -------------------------------------------------------------------------------------


def test_reveal_once_per_click_only_until_connected(live: TestClient, svc):
    root = ctx_of(live).project.root
    assert live.post(f"{URL}/reveal", json={"which": "admin"}).status_code == 404  # no token yet
    write_prod(root)
    live.post(URL)
    r = live.post(f"{URL}/reveal", json={"which": "admin"})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["name"] == names_of(root)[0]
    assert r.json()["value"] in (root / ".env").read_text()
    # once connected, the tokens are no longer handed out
    write_prod(root, svc.url, toggles=True)
    write_tokens(root)
    ts._cache.clear()
    assert live.post(f"{URL}/reveal", json={"which": "smoke"}).status_code == 409


# ---- the planner rule ---------------------------------------------------------------------------


def test_planner_blocks_until_connected(live: TestClient, svc):
    root = ctx_of(live).project.root
    assert ts.planner_block_reason(src_of(live)) == "feature toggles are not set up for this repo"
    write_prod(root)
    live.post(URL)
    (issue,) = setup_issues(live)
    assert ts.planner_block_reason(src_of(live)) == f"feature toggles are being set up in #{issue.number}"
    write_prod(root, svc.url, toggles=True)
    write_tokens(root)
    ts._cache.clear()
    assert ts.planner_block_reason(src_of(live)) is None
