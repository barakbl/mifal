"""Issue #584: the Deploy manager: the commit list, the release view, verify in a sandbox, deploy, post-deploy smoke
and the suggested (never automatic) rollback. Every repo lives under `tmp_path`."""

from __future__ import annotations

import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
from api_helpers import R, add_issue, app_client, ctx_of
from cli_helpers import make_git_repo, sh
from prod_helpers import calls
from prod_helpers import set_mode, setup_prod
from sandbox_helpers import make_sandbox
from sandbox_helpers import script as sb_script
from sqlmodel import Session

from mifal import deploy_manager as dm
from mifal import sandbox as sb
from mifal.config import load_project
from mifal.db import IssueRow
from mifal.schemas import SandboxJobRef

OK_REPORT = {"summary": {"total": 3, "passed": 3, "failed": 0}, "errors": []}
BAD_REPORT = {"summary": {"total": 3, "passed": 1, "failed": 2}, "errors": []}


@pytest.fixture
def repo(tmp_path: Path, web_dist: Path):
    root = make_git_repo(tmp_path / "repo")
    project = load_project(root)
    with app_client(project, web_dist) as c:
        assert c.get(f"{R}/deploy").status_code == 200  # the first read records the baseline: what is live now
        yield c
        dm.wait_idle(ctx_of(c).project, 30)
        dm._running.clear()


@pytest.fixture
def smoke(monkeypatch):
    """Replace the smoke run: records (sha, url) and answers with `result`."""
    box = SimpleNamespace(result=OK_REPORT, calls=[], gate=None, entered=threading.Event())

    def fake(project, git, sha, out_dir, url):
        box.calls.append((sha, url))
        box.entered.set()
        if box.gate is not None:
            assert box.gate.wait(30)
        return box.result

    monkeypatch.setattr(dm, "_smoke_suite", fake)
    return box


def commit(root: Path, subject: str) -> str:
    (root / "f.txt").write_text(subject)
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", subject, cwd=root)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def wait_job(client, job_id: str) -> dict:
    assert dm.wait_idle(ctx_of(client).project, 30)
    return client.get(f"{R}/deploy/jobs/{job_id}").json()


def root_of(client) -> Path:
    return ctx_of(client).project.root


def start(client, kind: str, sha: str, **extra):
    return client.post(f"{R}/deploy/{kind}", json={"sha": sha, "confirm": "yes", "confirm_live": "yes", **extra})


def commit_files(root: Path, subject: str, files: dict[str, str]) -> str:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", subject, cwd=root)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def test_lists_only_commits_after_the_last_deployed_one(repo, tmp_path, smoke):
    root = root_of(repo)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    shas = [commit(root, f"change {i} (#{100 + i})") for i in range(12)]
    state = setup_prod(ctx_of(repo).project, tmp_path / "st")
    body = repo.get(f"{R}/deploy").json()
    # the baseline (the commit that was live when the table was made) is history, not selectable
    assert body["last_deployed"]["sha"] == head and body["last_deployed"]["source"] == "baseline"
    assert body["configured"] and [c["sha"] for c in body["commits"]] == shas[::-1]
    assert body["in_prod_sha"] is None
    assert start(repo, "deploy", head).json()["reason"] == "unknown_commit"
    assert repo.get(f"{R}/deploy/release/{head}").status_code == 422

    job = start(repo, "deploy", shas[5]).json()
    assert wait_job(repo, job["id"])["state"] == "passed"
    assert calls(state)[0] == f"deploy {shas[5]}"
    body = repo.get(f"{R}/deploy").json()
    assert body["in_prod_sha"] == shas[5]
    assert body["last_deployed"]["sha"] == shas[5] and body["last_deployed"]["source"] == "deploy"
    assert body["last_deployed"]["commits"] == 6 and body["last_deployed"]["job"] == job["id"]
    assert [d["sha"] for d in body["deployments"]] == [shas[5], head]  # the history, newest first
    assert [c["sha"] for c in body["commits"]] == shas[6:][::-1]  # only what is newer than what was deployed
    assert start(repo, "deploy", shas[5]).json()["reason"] == "unknown_commit"  # already deployed: not selectable
    assert smoke.calls == [(shas[5], None)]  # the post-deploy smoke ran against prod, from that commit


def test_the_deployment_records_what_was_included_and_switched_off(repo, tmp_path, smoke):
    from sqlmodel import select

    from mifal.db import DeploymentRow

    root = root_of(repo)
    a, b, c = commit(root, "a (#1)"), commit(root, "b (#2)"), commit(root, "c (#3)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    job = wait_job(repo, start(repo, "deploy", c, exclude=[b]).json()["id"])
    with Session(ctx_of(repo).engine) as s:
        row = s.exec(select(DeploymentRow).order_by(DeploymentRow.id.desc())).first()
    assert (row.sha, row.source, row.job_id, row.release) == (c, "deploy", job["id"], job["release"])
    import json

    assert json.loads(row.included_json) == [c, a] and json.loads(row.excluded_json) == [b]


def test_a_failed_deploy_is_not_recorded(repo, tmp_path, smoke):
    sha = commit(root_of(repo), "one (#1)")
    state = setup_prod(ctx_of(repo).project, tmp_path / "st")
    set_mode(state, "nojson")
    assert wait_job(repo, start(repo, "deploy", sha).json()["id"])["state"] == "failed"
    assert repo.get(f"{R}/deploy").json()["last_deployed"]["source"] == "baseline"


def test_an_unverified_deploy_needs_the_typed_yes(repo, tmp_path, smoke):
    root = root_of(repo)
    first, second, third = commit(root, "one (#1)"), commit(root, "two (#2)"), commit(root, "three (#3)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    for confirm in ("", "no", "yess", "y"):
        r = start(repo, "deploy", first, confirm=confirm)
        assert r.status_code == 422 and r.json()["reason"] == "confirm"
    assert repo.get(f"{R}/deploy").json()["job"] is None  # nothing started
    assert wait_job(repo, start(repo, "deploy", first, confirm="  YES ").json()["id"])["state"] == "passed"
    # a commit that was verified in the sandbox needs no confirmation
    dm._mark_verified(ctx_of(repo).project, second, "20260101T000000Z")
    r = repo.post(f"{R}/deploy/deploy", json={"sha": second})
    assert r.status_code == 202, r.text
    assert wait_job(repo, r.json()["id"])["state"] == "passed"
    # verify never needs it
    assert third  # (verify has no sandbox here: the confirm rule is not what refuses it)
    assert repo.post(f"{R}/deploy/verify", json={"sha": third}).json()["reason"] == "no_sandbox"


def test_risk_rules_name_the_path_and_how_to_lower_the_risk():
    risks = dm.risk_rules("a" * 40, ["server/migrations/001.sql", "deploy.sh", "uv.lock", "README.md", "web/config.yaml"])
    by = {r.why.split(":")[0]: r for r in risks}
    assert by["Changes the database schema"].level == "high" and "migrations/001.sql" in by["Changes the database schema"].why
    assert by["Changes the database schema"].mitigation  # the red line suggests how to lower it
    assert by["Changes how the app is deployed"].level == "high"
    assert by["Changes the dependencies"].level == "medium" and by["Changes configuration"].level == "medium"
    assert dm.risk_rules("a" * 40, ["README.md", "web/src/app.tsx"]) == []
    assert dm.overall_level(risks) == "high" and dm.overall_level([]) == "low"


def test_release_lists_risky_commits_summary_and_overall_risk(repo):
    ctx = ctx_of(repo)
    root = root_of(repo)
    add_issue(ctx.engine, 5, title="Fix the login redirect")
    add_issue(ctx.engine, 6, title="Add invoices")
    safe = commit_files(root, "mifal(#5): fix the login redirect (#50)", {"app.py": "x"})
    risky = commit_files(root, "mifal(#6): add invoices (#60)", {"migrations/002_invoices.sql": "create table t(x int);"})
    body = repo.get(f"{R}/deploy/release/{risky}").json()
    assert [c["sha"] for c in body["commits"]] == [risky, safe]
    assert body["overall_risk"] == "high"
    assert [(r["sha"], r["level"], r["source"]) for r in body["risks"]] == [(risky, "high", "rule")]
    assert "002_invoices.sql" in body["risks"][0]["why"] and body["risks"][0]["mitigation"]
    assert body["summary"] == {"features": ["Add invoices"], "fixes": ["Fix the login redirect"]}
    assert body["last_deployed"]["source"] == "baseline"
    # picking the older commit leaves out the newer one: its risk is not in that deployment
    only = repo.get(f"{R}/deploy/release/{safe}").json()
    assert only["risks"] == [] and only["overall_risk"] == "low"


def test_not_configured_disables_deploy_and_links_settings(repo):
    root = root_of(repo)
    sha = commit(root, "one (#1)")
    body = repo.get(f"{R}/deploy").json()
    assert body["configured"] is False and body["settings_link"] == "/r/test/settings" and body["problems"]
    r = start(repo, "deploy", sha)
    assert r.status_code == 409 and r.json()["reason"] == "not_configured"


def test_unknown_commit_is_refused(repo, tmp_path):
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    commit(root_of(repo), "one (#1)")
    assert start(repo, "deploy", "a" * 40).status_code == 422
    assert repo.get(f"{R}/deploy/release/{'a' * 40}").status_code == 422


def test_release_warns_for_part_of_an_umbrella_and_unverified(repo, tmp_path):
    ctx = ctx_of(repo)
    root = root_of(repo)
    for n in (10, 11, 12):
        add_issue(ctx.engine, n)
    with Session(ctx.engine) as s:
        s.get(IssueRow, 10).umbrella = True
        for n in (11, 12):
            s.get(IssueRow, n).parent = 10
        s.commit()
    commit(root, "mifal(#11): first half (#90)")
    sha = commit(root, "mifal(#11): fix (#91)")
    body = repo.get(f"{R}/deploy/release/{sha}").json()
    kinds = {w["kind"] for w in body["warnings"]}
    assert {"partial_umbrella", "unverified"} <= kinds
    umbrella = next(w for w in body["warnings"] if w["kind"] == "partial_umbrella")
    assert "#10" in umbrella["text"] and "#12" in umbrella["text"]
    assert [t["number"] for t in body["tickets"]] == [11] and body["verified"] is False


def test_release_shows_toggle_states(repo, monkeypatch):
    ctx = ctx_of(repo)
    add_issue(ctx.engine, 7, title="New thing")
    sha = commit(root_of(repo), "mifal(#7): new thing (#70)")
    views = [SimpleNamespace(name="new_thing", state="on", ticket=7), SimpleNamespace(name="other", state="off", ticket=3)]
    monkeypatch.setattr(dm.toggles, "service_of", lambda c: SimpleNamespace(toggles=lambda: views))
    body = repo.get(f"{R}/deploy/release/{sha}").json()
    assert body["toggles_available"] is True
    assert [(t["name"], t["state"], t["in_release"]) for t in body["toggles"]] == [("new_thing", "on", True), ("other", "off", False)]
    assert "toggle_on" in {w["kind"] for w in body["warnings"]}
    assert body["tickets"][0]["toggle_names"] == ["new_thing"]


def test_toggle_service_down_is_a_note_not_an_error(repo, monkeypatch):
    sha = commit(root_of(repo), "one (#1)")

    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(dm.toggles, "service_of", lambda c: SimpleNamespace(toggles=boom))
    body = repo.get(f"{R}/deploy/release/{sha}")
    assert body.status_code == 200 and body.json()["toggles_available"] is False
    assert "toggles_unavailable" in {w["kind"] for w in body.json()["warnings"]}


def test_failed_deploy_keeps_the_failure_log_and_skips_smoke(repo, tmp_path, smoke):
    sha = commit(root_of(repo), "one (#1)")
    state = setup_prod(ctx_of(repo).project, tmp_path / "st")
    set_mode(state, "nojson")
    job = wait_job(repo, start(repo, "deploy", sha).json()["id"])
    assert job["state"] == "failed" and "boom: something broke" in job["log"] and "deploy failed" in job["summary"]
    assert job["rollback_suggested"] is False and smoke.calls == []


def test_failed_post_deploy_smoke_notifies_and_suggests_but_never_rolls_back(repo, tmp_path, smoke, monkeypatch):
    root = root_of(repo)
    first, second = commit(root, "one (#1)"), commit(root, "two (#2)")
    state = setup_prod(ctx_of(repo).project, tmp_path / "st")
    sent: list[str] = []
    monkeypatch.setattr(type(repo.app.state.hub.chat), "notify_text", lambda self, text: sent.append(text))
    assert wait_job(repo, start(repo, "deploy", first).json()["id"])["state"] == "passed"
    smoke.result = BAD_REPORT
    job = wait_job(repo, start(repo, "deploy", second).json()["id"])
    assert job["state"] == "failed" and job["smoke_ok"] is False and job["release"] == f"r{second[:7]}"
    assert job["rollback_suggested"] and job["rollback_to"] == f"r{first[:7]}" and len(sent) == 1
    assert not any(c.startswith("rollback") for c in calls(state))  # suggested, not done

    bad = repo.post(f"{R}/deploy/rollback", json={"job": job["id"], "confirm": "nope"})
    assert bad.status_code == 422
    ok = repo.post(f"{R}/deploy/rollback", json={"job": job["id"], "confirm": job["rollback_to"]})
    assert ok.status_code == 200 and ok.json()["rolled_back"] is True
    assert f"rollback r{first[:7]}" in calls(state)
    again = repo.post(f"{R}/deploy/rollback", json={"job": job["id"], "confirm": job["rollback_to"]})
    assert again.status_code == 409


def test_a_post_deploy_smoke_the_wall_refused_does_not_suggest_a_rollback(repo, tmp_path, smoke, monkeypatch):
    """#1472: the wall could not start, so no spec ran: the release is live and unverified, not a failing service."""
    root = root_of(repo)
    first = commit(root, "one (#1)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    sent: list[str] = []
    monkeypatch.setattr(type(repo.app.state.hub.chat), "notify_text", lambda self, text: sent.append(text))
    smoke.result = {"summary": {"total": 0, "passed": 0, "failed": 0}, "errors": ["The smoke tests did not run: error: no wall next: x"]}
    job = wait_job(repo, start(repo, "deploy", first).json()["id"])
    assert job["state"] == "failed" and "did not run" in job["summary"]
    assert job["rollback_suggested"] is False and job["rollback_to"] is None and not job["smoke_ok"] and sent == []


def test_a_successful_deploy_shows_the_walls_report_lines_in_the_job_log(repo, tmp_path, smoke, monkeypatch):
    """#1472: under `report` the wall counts what it would block; the count must reach the job log of a good deploy."""
    from mifal.prod import ProdService

    root = root_of(repo)
    first = commit(root, "one (#1)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    real = ProdService.deploy

    async def deploy(self, *a, **k):
        entry, result = await real(self, *a, **k)
        return entry, result.model_copy(update={"logs_hint": "The wall would block 2 tries of the deploy script."})

    monkeypatch.setattr(ProdService, "deploy", deploy)
    smoke.result = {**OK_REPORT, "warnings": ["The wall would block 1 try of the smoke run."]}
    job = wait_job(repo, start(repo, "deploy", first).json()["id"])
    assert job["state"] == "passed" and job["smoke_ok"] is True
    assert "would block 2 tries of the deploy script" in job["log"]
    assert "would block 1 try of the smoke run" in job["log"]


def test_a_crashing_post_deploy_smoke_still_notifies_and_suggests_a_rollback(repo, tmp_path, smoke, monkeypatch):
    root = root_of(repo)
    first, second = commit(root, "one (#1)"), commit(root, "two (#2)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    sent: list[str] = []
    monkeypatch.setattr(type(repo.app.state.hub.chat), "notify_text", lambda self, text: sent.append(text))
    assert wait_job(repo, start(repo, "deploy", first).json()["id"])["state"] == "passed"

    def boom(*a, **k):
        raise RuntimeError("bad prod.yaml")

    monkeypatch.setattr(dm, "_smoke_suite", boom)
    job = wait_job(repo, start(repo, "deploy", second).json()["id"])
    assert job["state"] == "failed" and job["smoke_ok"] is False and job["release"] == f"r{second[:7]}"
    assert "smoke could not run" in job["summary"]
    assert job["rollback_suggested"] and job["rollback_to"] == f"r{first[:7]}" and len(sent) == 1


def test_screen_is_locked_while_a_job_runs(repo, tmp_path, smoke):
    root = root_of(repo)
    first, second = commit(root, "one (#1)"), commit(root, "two (#2)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    smoke.gate = threading.Event()
    job = start(repo, "deploy", first).json()
    assert smoke.entered.wait(30)
    try:
        view = repo.get(f"{R}/deploy").json()
        assert view["locked"] is True and view["job"]["id"] == job["id"] and view["job"]["state"] == "running"
        assert start(repo, "deploy", second).status_code == 409
        assert start(repo, "verify", second).status_code == 409
    finally:
        smoke.gate.set()
    assert wait_job(repo, job["id"])["state"] == "passed"
    assert repo.get(f"{R}/deploy").json()["locked"] is False


def test_a_job_that_was_running_at_restart_reads_as_interrupted(repo):
    project = ctx_of(repo).project
    job = dm.DeployJob(id="20260101T000000Z", kind="deploy", state="running", sha="a" * 40, started_at="x")
    dm._job_dir(project, job.id).mkdir(parents=True)
    dm._save(project, job)
    assert dm.get_job(project, job.id).state == "interrupted"


def test_a_job_that_finishes_while_it_is_polled_is_never_interrupted(repo, monkeypatch):
    project = ctx_of(repo).project
    key = str(project.root)
    job = dm.DeployJob(id="20260101T000000Z", kind="deploy", state="running", sha="a" * 40, started_at="x")
    dm._job_dir(project, job.id).mkdir(parents=True)
    dm._save(project, job)
    dm._running[key] = job.id

    class FinishesOnEnter:
        def __enter__(self):
            dm._save(project, job.model_copy(update={"state": "passed"}))
            dm._running.pop(key, None)

        def __exit__(self, *exc):
            return False

    try:
        with monkeypatch.context() as m:
            m.setattr(dm, "_state_lock", FinishesOnEnter())
            got = dm.get_job(project, job.id)
    finally:
        dm._running.pop(key, None)
    assert got is not None and got.state == "passed"


def test_verify_needs_a_sandbox(repo, tmp_path):
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(ctx_of(repo).project, tmp_path / "st")
    r = start(repo, "verify", sha)
    assert r.status_code == 409 and r.json()["reason"] == "no_sandbox"
    assert "no sandbox is configured" in r.json()["detail"]
    body = repo.get(f"{R}/deploy").json()
    assert body["sandbox_configured"] is False and body["sandboxes"] == [] and body["default_sandbox"] == ""


def test_verify_runs_the_commit_in_a_sandbox_and_remembers_it(repo, tmp_path, smoke, monkeypatch):
    project = ctx_of(repo).project
    root = root_of(repo)
    (root / "index.html").write_text("hello sandbox")
    sha = commit(root, "one (#1)")
    state = setup_prod(project, tmp_path / "st")
    box = make_sandbox(project)
    seen: list[str] = []

    def fake(project_, git, sha_, out_dir, url):
        smoke.calls.append((sha_, url))
        with urllib.request.urlopen(url, timeout=5) as resp:  # the sandbox is really serving that commit
            seen.append(resp.read().decode())
        return OK_REPORT

    monkeypatch.setattr(dm, "_smoke_suite", fake)
    job = wait_job(repo, start(repo, "verify", sha).json()["id"])
    assert job["state"] == "passed" and job["smoke_ok"] is True, job["log"]
    assert job["sandbox_name"] == "local"
    assert "hello sandbox" in seen[0] or "Directory listing" in seen[0]
    url = smoke.calls[0][1]
    with pytest.raises(urllib.error.URLError):  # the sandbox was stopped
        urllib.request.urlopen(url, timeout=2)
    assert not (box / "data").exists()  # `down` removed its data
    assert not (state / "log").exists()  # verify never calls deploy.sh
    release = repo.get(f"{R}/deploy/release/{sha}").json()
    assert release["verified"] is True and "unverified" not in {w["kind"] for w in release["warnings"]}
    assert repo.get(f"{R}/deploy").json()["commits"][0]["verified"] is True
    assert dm.verified_in(project) == {sha: "local"}
    view = repo.get(f"{R}/deploy").json()
    assert view["sandbox_configured"] is True and view["default_sandbox"] == "local"
    assert view["sandboxes"][0]["last_job"]["holder"] == f"verify job {job['id']}"


def test_verified_json_in_the_old_shape_still_counts(repo, tmp_path):
    project = ctx_of(repo).project
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(project, tmp_path / "st")
    dm._verified_path(project).parent.mkdir(parents=True, exist_ok=True)
    dm._verified_path(project).write_text(json.dumps({sha: "20260101T000000Z"}))
    assert dm.verified_shas(project) == {sha: "20260101T000000Z"} and dm.verified_in(project) == {sha: ""}
    assert repo.get(f"{R}/deploy").json()["commits"][0]["verified"] is True


def test_verify_in_a_picked_sandbox_and_a_commit_verified_in_any_counts(repo, tmp_path, smoke):
    project = ctx_of(repo).project
    root = root_of(repo)
    first, second = commit(root, "one (#1)"), commit(root, "two (#2)")
    setup_prod(project, tmp_path / "st")
    make_sandbox(project, "local")
    make_sandbox(project, "other")
    view = repo.get(f"{R}/deploy").json()
    assert [s["name"] for s in view["sandboxes"]] == ["local", "other"] and view["default_sandbox"] == "local"
    job = wait_job(repo, start(repo, "verify", first).json()["id"])  # the default
    assert job["state"] == "passed" and job["sandbox_name"] == "local", job["log"]
    job = wait_job(repo, start(repo, "verify", second, sandbox="other").json()["id"])  # a picked one
    assert job["state"] == "passed" and job["sandbox_name"] == "other", job["log"]
    assert dm.verified_in(project) == {first: "local", second: "other"}
    assert all(c["verified"] for c in repo.get(f"{R}/deploy").json()["commits"])
    assert repo.put(f"{R}/sandboxes/default", json={"name": "other"}).status_code == 200
    assert repo.get(f"{R}/deploy").json()["default_sandbox"] == "other"
    third = commit(root, "three (#3)")
    assert wait_job(repo, start(repo, "verify", third).json()["id"])["sandbox_name"] == "other"
    r = start(repo, "verify", third, sandbox="nope")
    assert r.status_code == 422 and r.json()["reason"] == "unknown_sandbox"


def test_verify_fails_when_the_sandbox_never_answers(repo, tmp_path, smoke):
    project = ctx_of(repo).project
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(project, tmp_path / "st")
    make_sandbox(project, command="echo crashing >&2; exit 3", ready_timeout_s=1)
    job = wait_job(repo, start(repo, "verify", sha).json()["id"])
    assert job["state"] == "failed" and "did not answer" in job["summary"] and "crashing" in job["log"]
    assert smoke.calls == []
    assert repo.get(f"{R}/deploy/release/{sha}").json()["verified"] is False


def test_a_failed_up_shows_the_summary_the_hint_and_the_logs(repo, tmp_path, smoke):
    project = ctx_of(repo).project
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(project, tmp_path / "st")
    body = (
        'up) emit failed "seed exploded" "see seed.log"; exit 0 ;;\n'
        'down) emit ok "down" ; echo down >> "$MIFAL_SANDBOX_DIR/downs" ;;\n'
        'logs) emit ok "line one of the app log" ;;'
    )
    box = make_sandbox(project, script=sb_script(body))
    job = wait_job(repo, start(repo, "verify", sha).json()["id"])
    assert job["state"] == "failed" and job["summary"] == "Verify failed: seed exploded"
    for text in ("seed exploded", "see seed.log", "line one of the app log"):
        assert text in job["log"], job["log"]
    assert smoke.calls == [] and (box / "downs").exists()  # down ran


def test_down_runs_after_a_failed_smoke(repo, tmp_path, smoke):
    project = ctx_of(repo).project
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(project, tmp_path / "st")
    box = make_sandbox(project)
    smoke.result = BAD_REPORT
    job = wait_job(repo, start(repo, "verify", sha).json()["id"])
    assert job["state"] == "failed" and job["smoke_ok"] is False
    assert not (box / "data").exists() and dm.verified_shas(project) == {}
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(smoke.calls[0][1], timeout=2)


def test_a_second_verify_waits_for_the_job_that_holds_the_sandbox(repo, tmp_path, smoke):
    project = ctx_of(repo).project
    sha = commit(root_of(repo), "one (#1)")
    setup_prod(project, tmp_path / "st")
    make_sandbox(project)
    holder = SandboxJobRef(holder="verify job 20260101T000000Z", kind="verify", started_at="x")
    sb.acquire(project, "local", holder)  # another job (the verify stage) has it
    try:
        job = start(repo, "verify", sha).json()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            now = repo.get(f"{R}/deploy/jobs/{job['id']}").json()
            if now["phase"] == "waiting":
                break
            threading.Event().wait(0.05)
        assert now["phase"] == "waiting" and now["state"] == "running"
        assert "held by verify job 20260101T000000Z" in now["log"]
        assert smoke.calls == []
    finally:
        sb.release(project, "local")
    assert wait_job(repo, job["id"])["state"] == "passed"


def test_the_last_deployed_commit_follows_prod_when_it_moves_outside_the_screen(repo, tmp_path, smoke):
    import asyncio

    from mifal.prod import ProdService

    root = root_of(repo)
    shas = [commit(root, f"change {i} (#{200 + i})") for i in range(3)]
    project = ctx_of(repo).project
    setup_prod(project, tmp_path / "st")
    _, first = asyncio.run(ProdService(project).deploy(shas[0], confirm_live="unknown"))
    asyncio.run(ProdService(project).deploy(shas[2]))  # a CLI deploy: only the prod history knows
    body = repo.get(f"{R}/deploy").json()
    assert (body["last_deployed"]["sha"], body["last_deployed"]["source"]) == (shas[2], "external")
    assert body["commits"] == []
    asyncio.run(ProdService(project).rollback(first.release))  # prod goes back (a rollback): its commits are pending again
    body = repo.get(f"{R}/deploy").json()
    assert (body["last_deployed"]["sha"], body["last_deployed"]["source"]) == (shas[0], "rollback")
    assert [c["sha"] for c in body["commits"]] == [shas[2], shas[1]]
    assert repo.get(f"{R}/deploy").json()["deployments"][0]["sha"] == shas[0]  # one row, not one per read


def test_a_list_cut_at_the_limit_says_older_commits_are_pending(repo, monkeypatch):
    root = root_of(repo)
    for i in range(4):
        commit(root, f"change {i} (#{300 + i})")
    assert repo.get(f"{R}/deploy").json()["more"] is False
    monkeypatch.setattr(dm, "RANGE_LIMIT", 3)
    body = repo.get(f"{R}/deploy").json()
    assert body["more"] is True and len(body["commits"]) == 3


def mark(client, sha: str, **extra):
    return client.post(f"{R}/deploy/mark", json={"sha": sha, "confirm": "yes", **extra})


def test_mark_as_deployed_records_the_commit_without_running_a_deploy(repo):
    root = root_of(repo)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    a, b, c = commit(root, "a (#1)"), commit(root, "b (#2)"), commit(root, "c (#3)")
    assert repo.get(f"{R}/deploy").json()["configured"] is False  # no deploy needed
    r = mark(repo, b, exclude=[a])
    assert r.status_code == 200 and (r.json()["sha"], r.json()["source"], r.json()["commits"]) == (b, "manual", 1)
    body = repo.get(f"{R}/deploy").json()
    assert (body["last_deployed"]["sha"], body["last_deployed"]["source"]) == (b, "manual")
    assert [d["sha"] for d in body["deployments"]] == [b, head]
    assert [x["sha"] for x in body["commits"]] == [c]
    assert body["job"] is None  # no job was created


def test_mark_as_deployed_needs_the_confirmation_and_a_listed_commit(repo):
    sha = commit(root_of(repo), "one (#1)")
    r = repo.post(f"{R}/deploy/mark", json={"sha": sha})
    assert r.status_code == 422 and r.json()["reason"] == "confirm"
    assert mark(repo, "a" * 40).json()["reason"] == "unknown_commit"
    body = repo.get(f"{R}/deploy").json()
    assert body["last_deployed"]["source"] == "baseline" and [c["sha"] for c in body["commits"]] == [sha]


def test_a_marked_commit_is_not_undone_by_following_prod(repo, tmp_path, smoke):
    import asyncio

    from mifal.prod import ProdService

    root = root_of(repo)
    shas = [commit(root, f"change {i} (#{300 + i})") for i in range(3)]
    project = ctx_of(repo).project
    setup_prod(project, tmp_path / "st")
    asyncio.run(ProdService(project).deploy(shas[0], confirm_live="unknown"))  # prod runs an older commit than the one marked
    assert mark(repo, shas[2]).status_code == 200
    for _ in range(2):
        body = repo.get(f"{R}/deploy").json()
        assert (body["last_deployed"]["sha"], body["last_deployed"]["source"]) == (shas[2], "manual")
    assert [d["source"] for d in body["deployments"]] == ["manual", "external", "baseline"]
