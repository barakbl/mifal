"""Issue #637: the sandbox setup wizard, `/api/repos/{repo}/sandboxes/setup/{chat,proof,apply}` (docs/sandbox.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from engine_stubs import wait_for_sync
from sandbox_helpers import SERVE, make_sandbox
from sandbox_helpers import script as sb_script
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import sandbox as sb
from mifal import sandbox_setup
from mifal.config import load_project
from mifal.schemas import SandboxJobRef, SandboxSetupChatRequest
from mifal.settings import load_repo_settings, save_repo_settings

S = f"{R}/sandboxes/setup"


@pytest.fixture
def repo(tmp_path: Path, web_dist: Path):
    project = load_project(make_git_repo(tmp_path / "repo"))
    with app_client(project, web_dist) as c:
        yield c


def draft(**kw):
    """A local process draft (the process script runs `start.cmd`) that serves the checkout."""
    return {"name": "local", "ready_timeout_s": 30, "files": {"start.cmd": SERVE + "\n"}, **kw}


def finished(client, job_id: str) -> dict:
    """The job once it left `running` (a deadline poll, never a bare sleep)."""
    return wait_for_sync(lambda: (j := client.get(f"{S}/proof/{job_id}").json())["state"] != "running" and j)


# -- chat ------------------------------------------------------------------------------------------------


def test_chat_drafts_a_whole_local_sandbox_with_reasons(live):  # noqa: F811
    res = live.post(f"{S}/chat", json={"messages": [], "draft": {"name": "local"}})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ready"] is True and body["reply"]
    d = body["draft"]
    assert d["kind"] == "local" and d["template"] == "process" and "start.cmd" in d["files"] and d["env"] == ["DATABASE_URL"]
    assert [r["key"] for r in d["reasons"]][:2] == ["template", "start"] and all(r["text"] for r in d["reasons"])


def test_a_correction_redrafts(live):  # noqa: F811
    msgs = [{"role": "user", "content": "the app listens on 8080"}]
    body = live.post(f"{S}/chat", json={"messages": msgs, "draft": {"name": "local"}}).json()
    assert any("8080" in r["text"] for r in body["draft"]["reasons"])


def test_chat_agent_failure_is_502(live):  # noqa: F811
    res = live.post(f"{S}/chat", json={"messages": [{"role": "user", "content": "[fake:fail]"}], "draft": {"name": "local"}})
    assert res.status_code == 502 and "could not answer" in res.json()["detail"]


def test_chat_bad_draft_shape_is_422(live):  # noqa: F811
    assert live.post(f"{S}/chat", json={"messages": [], "draft": {"name": "Bad Name"}}).status_code == 422
    assert live.post(f"{S}/chat", json={"messages": [], "draft": {"env": ["bad name;"]}}).status_code == 422


def test_the_repair_brief_has_the_files_and_the_last_failure(repo):
    project = ctx_of(repo).project
    make_sandbox(project, "local", script=sb_script('up) emit failed "port in use" "bind: address already in use" ;;'))
    assert repo.post(f"{R}/sandboxes/local/test").json()["ok"] is False
    prompt = sandbox_setup.build_prompt(project, SandboxSetupChatRequest.model_validate({
        "messages": [{"role": "user", "content": "fix it"}], "draft": {"name": "local"}, "repair": {"name": "local"},
    }))
    assert "The existing sandbox `local`" in prompt and "## sandbox.sh" in prompt and "## sandbox.yaml" in prompt
    assert "Its last failure" in prompt and "port in use" in prompt and "Person: fix it" in prompt
    assert repo.get(f"{R}/sandboxes/local").json()["last_test"]["summary"] == "port in use"


# -- proof -----------------------------------------------------------------------------------------------


def test_proof_passes_on_a_fake_app_and_leaves_the_sandbox_folder_alone(repo):
    project = ctx_of(repo).project
    (project.root / "index.html").write_text("on main")
    from cli_helpers import sh

    sh("git", "add", "-A", cwd=project.root)
    sh("git", "commit", "-m", "page", cwd=project.root)
    job = repo.post(f"{S}/proof", json={"draft": draft()})
    assert job.status_code == 200, job.text
    assert job.json()["state"] == "running" and job.json()["id"]
    done = finished(repo, job.json()["id"])
    assert done["state"] == "passed" and done["phase"] == "done" and done["summary"].startswith("ready in "), done
    assert not (project.mifal_dir / "sandbox").exists()  # nothing written by a proof
    last = sb.last_test_of(project, "local")  # the list status reads the proof under the draft's name
    assert last is not None and last.ok and last.summary == done["summary"]
    assert sandbox_setup._running == {}


def test_proof_of_a_broken_app_fails_with_the_log_tail_and_still_runs_down(repo):
    project = ctx_of(repo).project
    downs = project.root.parent / "downs"
    body = (
        'up) emit failed "the app exited" "see the log"; exit 0 ;;\n'
        f'down) emit ok "down"; echo down >> {downs} ;;\n'
        'logs) emit ok "boom: missing DATABASE_URL" ;;'
    )
    job = repo.post(f"{S}/proof", json={"draft": draft(sandbox_sh=sb_script(body), files={})}).json()
    done = finished(repo, job["id"])
    assert done["state"] == "failed" and done["summary"] == "the app exited"
    assert "boom: missing DATABASE_URL" in done["log_tail"]
    assert downs.read_text() == "down\n"
    last = sb.last_test_of(project, "local")
    assert last is not None and not last.ok and last.summary == "the app exited"


def test_a_second_proof_is_refused_while_one_runs(repo, tmp_path):
    gate = tmp_path / "gate"
    body = f'up) while [ ! -f {gate} ]; do sleep 0.05; done; emit failed "gate opened" ;;\ndown) emit ok down ;;\nlogs) emit ok "" ;;'
    first = repo.post(f"{S}/proof", json={"draft": draft(sandbox_sh=sb_script(body), files={})}).json()
    try:
        second = repo.post(f"{S}/proof", json={"draft": draft()})
        assert second.status_code == 409 and "already running" in second.json()["detail"]
        assert repo.get(f"{S}/proof/{first['id']}").json()["state"] == "running"
    finally:
        gate.write_text("open")
    assert finished(repo, first["id"])["summary"] == "gate opened"
    wait_for_sync(lambda: sandbox_setup._running == {})


def test_an_ssh_draft_without_host_details_is_refused(repo):
    # #638: sandbox.yaml of kind ssh needs host, remote_dir and remote_port
    res = repo.post(f"{S}/proof", json={"draft": draft(kind="ssh")})
    assert res.status_code == 422 and "required for kind ssh" in res.json()["detail"]


def test_an_invalid_draft_is_refused_before_any_proof(repo):
    res = repo.post(f"{S}/proof", json={"draft": {"name": "local"}})
    assert res.status_code == 422 and "no sandbox.sh" in res.json()["detail"]
    assert repo.post(f"{S}/proof", json={"draft": draft(ready_timeout_s=0)}).status_code == 422


def test_a_draft_that_holds_a_secret_value_is_refused(repo):
    project = ctx_of(repo).project
    (project.root / ".env").write_text("API_TOKEN=s3cr3t-value-0123456789\n")
    save_repo_settings(project, load_repo_settings(project).model_copy(update={"env_allow": ["API_TOKEN"]}))
    bad = draft(files={"start.cmd": "API_TOKEN=s3cr3t-value-0123456789 python3 -m http.server $PORT\n"})
    for path in ("proof", "apply"):
        res = repo.post(f"{S}/{path}", json={"draft": bad})
        assert res.status_code == 422 and "secret value" in res.json()["detail"], path


def test_unknown_job_is_404(repo):
    assert repo.get(f"{S}/proof/20260101T000000Z").status_code == 404
    assert repo.get(f"{S}/proof/not-a-job").status_code == 404


# -- apply -----------------------------------------------------------------------------------------------


def test_apply_writes_the_folder_env_allow_exclude_and_the_default(repo):
    project = ctx_of(repo).project
    res = repo.post(f"{S}/apply", json={"draft": draft(env=["DATABASE_URL"], seed_command="make seed")})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["default"] is True and body["env_allow"] == ["DATABASE_URL"]
    folder = project.mifal_dir / "sandbox" / "local"
    assert sorted(p.name for p in folder.iterdir()) == ["sandbox.sh", "sandbox.yaml", "seed.cmd", "start.cmd"]
    assert (folder / "sandbox.sh").stat().st_mode & 0o111  # executable
    assert (folder / "seed.cmd").read_text() == "make seed\n"
    assert sb.load_config(project, "local").env == ["DATABASE_URL"]
    assert load_repo_settings(project).env_allow == ["DATABASE_URL"]
    assert "/.mifal/sandbox/" in (project.root / ".git" / "info" / "exclude").read_text().splitlines()
    # the applied folder is a working sandbox
    assert [(v["name"], v["default"], v["status"]) for v in repo.get(f"{R}/sandboxes").json()] == [("local", True, "idle")]


def test_only_the_first_sandbox_becomes_the_default(repo):
    assert repo.post(f"{S}/apply", json={"draft": draft(name="one")}).json()["default"] is True
    assert repo.post(f"{S}/apply", json={"draft": draft(name="two", env=["A_VAR"])}).json()["default"] is False
    assert [(v["name"], v["default"]) for v in repo.get(f"{R}/sandboxes").json()] == [("one", True), ("two", False)]


def test_apply_over_an_existing_sandbox_needs_overwrite_and_keeps_data_and_unknown_keys(repo):
    project = ctx_of(repo).project
    folder = make_sandbox(project, "local", yaml_text="host: build.example.com\n")
    (folder / "data").mkdir()
    (folder / "data" / "keep").write_text("x")
    res = repo.post(f"{S}/apply", json={"draft": draft(url="http://127.0.0.1:{port}/health")})
    assert res.status_code == 409 and "already exists" in res.json()["detail"]
    assert "health" not in (folder / "sandbox.yaml").read_text()
    ok = repo.post(f"{S}/apply", json={"draft": draft(url="http://127.0.0.1:{port}/health"), "overwrite": True})
    assert ok.status_code == 200, ok.text
    text = (folder / "sandbox.yaml").read_text()
    assert "/health" in text and "host: build.example.com" in text
    assert (folder / "data" / "keep").read_text() == "x"


def test_apply_over_a_held_sandbox_is_refused(repo):
    project = ctx_of(repo).project
    make_sandbox(project, "local")
    sb.acquire(project, "local", SandboxJobRef(holder="verify job A"))
    try:
        res = repo.post(f"{S}/apply", json={"draft": draft(), "overwrite": True})
        assert res.status_code == 409 and "in use by" in res.json()["detail"]
    finally:
        sb.release(project, "local")


def test_env_allow_is_capped(repo):
    names = [f"VAR_{i}" for i in range(51)]
    res = repo.post(f"{S}/apply", json={"draft": draft(env=names)})
    assert res.status_code == 422, res.text  # the draft itself allows 50
    project = ctx_of(repo).project
    save_repo_settings(project, load_repo_settings(project).model_copy(update={"env_allow": names[:49]}))
    res = repo.post(f"{S}/apply", json={"draft": draft(env=["X_ONE", "X_TWO"])})
    assert res.status_code == 422 and "exceed 50" in res.json()["detail"]
