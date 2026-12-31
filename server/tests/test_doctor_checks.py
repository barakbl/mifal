from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from api_helpers import StubRuntime, save_workflow

from mifal import doctor
from mifal.config import Project
from mifal.db import create_tables, make_engine
from mifal.runtime.bus import EventBus
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings


@pytest.fixture
def engine(project: Project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


@pytest.fixture
def clean_env(monkeypatch):
    for var in ("MIFAL_FAKE", "MIFAL_FAKE_GITHUB", "MIFAL_FAKE_AGENT", *doctor._CLAUDE_ENV_AUTH, *doctor._CLAUDE_ENV_PROVIDERS):
        monkeypatch.delenv(var, raising=False)


def by_id(report):
    return {c.id: c for c in report.checks}


def git_init(project: Project) -> None:
    subprocess.run(["git", "init", "-q"], cwd=project.root, check=True)


def test_fake_env_reports_fakes_ok(project, engine, clean_env, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    git_init(project)
    rt = StubRuntime(project, engine, EventBus())
    save_workflow(project, engine, activate=True)
    report = doctor.run(project, rt, engine)
    checks = by_id(report)
    assert [c.id for c in report.checks] == ["git", "repo", "gh", "gh_auth", "github_transport", "sdk", "claude_auth", "agent_shell", "workflow", "disk", "fact_check_isolation", "wall"]
    for cid in ("repo", "gh", "gh_auth", "github_transport", "sdk", "claude_auth"):
        assert checks[cid].status == "ok" and "ok (fake)" in checks[cid].detail
    assert checks["git"].status == "ok" and checks["workflow"].status == "ok"
    assert report.ok


def test_not_a_git_repo_and_no_workflow(project, engine, clean_env, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setattr(doctor, "_check_git", lambda p: [doctor._check("git", "Git", "error", "not a repo", "git init")])
    report = doctor.run(project, None, engine)
    c = by_id(report)
    assert c["git"].fix == "git init" and c["workflow"].status == "error" and c["workflow"].fix is None
    assert not report.ok


def test_git_check_detects_non_repo(project, clean_env):
    # tmp project dirs live outside any repository
    [check] = doctor._check_git(project)
    assert check.status == "error" and check.fix == "git init"
    git_init(project)
    [check] = doctor._check_git(project)
    assert check.status == "ok"


def test_repo_from_settings_origin_or_missing(project, clean_env):
    git_init(project)
    missing = doctor._check_repo(project)
    assert missing.status == "error" and "git remote add origin" in missing.fix
    subprocess.run(["git", "remote", "add", "origin", "git@github.com:acme/thing.git"], cwd=project.root, check=True)
    origin = doctor._check_repo(project)
    assert origin.status == "ok" and "acme/thing" in origin.detail
    save_repo_settings(project, RepoSettings(repo="o/n"))
    assert "o/n" in doctor._check_repo(project).detail


def test_gh_missing_and_auth_states(clean_env, monkeypatch):
    monkeypatch.setattr(doctor, "gh_version", lambda: None)
    monkeypatch.setattr(doctor, "_installer", lambda: "brew")
    gh, auth, _transport = doctor._check_gh()
    assert gh.status == auth.status == "error" and "brew install gh" in gh.fix
    monkeypatch.setattr(doctor, "gh_version", lambda: "2.50.0")
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (False, None, "gh is not logged in: run `gh auth login`"))
    gh, auth, transport = doctor._check_gh()
    assert "fallback" in transport.detail
    assert gh.status == "ok" and auth.status == "error" and auth.fix == "gh auth login"
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (True, "octo", "Logged in as octo"))
    assert doctor._check_gh()[1].status == "ok" and doctor._check_gh()[2].detail.startswith("http")
    monkeypatch.setenv("MIFAL_GITHUB_TRANSPORT", "gh")
    assert doctor._check_gh()[2].detail.startswith("gh CLI")


def test_sdk_check(clean_env, monkeypatch):
    check, cli = doctor._check_sdk()
    assert check.id == "sdk" and check.status in ("ok", "error")
    monkeypatch.setattr(doctor, "find_claude_cli", lambda: None)
    check, cli = doctor._check_sdk()
    assert check.status == "error" and cli is None and "npm install" in check.fix


def test_claude_auth_via_env(clean_env, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert doctor._check_claude_auth("/nonexistent").status == "ok"


def test_claude_auth_via_cli_status(clean_env, monkeypatch):
    def fake_run(out):
        return lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run('{"loggedIn": true, "authMethod": "claude.ai"}'))
    assert doctor._check_claude_auth("/bin/claude").status == "ok"
    monkeypatch.setattr(subprocess, "run", fake_run('{"loggedIn": false}'))
    bad = doctor._check_claude_auth("/bin/claude")
    assert bad.status == "error" and "claude auth login" in bad.fix
    monkeypatch.setattr(subprocess, "run", fake_run("garbage"))
    assert doctor._check_claude_auth("/bin/claude").status == "warn"
    assert doctor._check_claude_auth(None).status == "warn"

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("claude", 15)

    monkeypatch.setattr(subprocess, "run", boom)
    assert doctor._check_claude_auth("/bin/claude").status == "warn"


def test_workflow_check_states(project, engine):
    from mifal.schemas import WorkflowGraph
    from mifal.workflows import WorkflowStore

    assert doctor._check_workflows(project, engine, []).status == "error"
    assert "no longer exists" in doctor._check_workflows(project, engine, ["ghost"]).detail
    store = WorkflowStore(project)
    (store.dir("default") / "versions" / "v1.yaml").write_text("nodes: [")
    assert doctor._check_workflows(project, engine, ["default"]).status == "error"
    save_workflow(project, engine, "good", activate=True)
    assert doctor._check_workflows(project, engine, ["good"]).status == "ok"
    save_workflow(project, engine, "empty", graph=WorkflowGraph(), type_id="dev")
    store.set_active("empty", 1)
    bad = doctor._check_workflows(project, engine, ["empty"])
    assert bad.status == "error" and "1 error" in bad.detail


def test_run_without_engine_argument_opens_its_own(project, clean_env, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    report = doctor.run(project, None)
    assert len(report.checks) == 12


def test_the_runtime_tree_is_walked_once_per_minute(tmp_path, monkeypatch):
    from mifal import doctor

    now = [100.0]
    monkeypatch.setattr(doctor, "_clock", lambda: now[0])
    (tmp_path / "a.txt").write_text("12345")
    assert doctor._dir_size(tmp_path) == 5
    (tmp_path / "b.txt").write_text("123")
    assert doctor._dir_size(tmp_path) == 5  # cached: no second walk
    now[0] += doctor._SIZE_TTL_S + 1
    assert doctor._dir_size(tmp_path) == 8


def test_the_fallback_transport_is_a_warning_and_http_says_it_is_inferred(clean_env, monkeypatch):
    monkeypatch.setattr(doctor, "gh_version", lambda: "2.50.0")
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (False, None, "not logged in"))
    assert doctor._check_gh()[2].status == "warn"
    monkeypatch.setattr(doctor, "gh_auth_login", lambda: (True, "octo", "Logged in as octo"))
    transport = doctor._check_gh()[2]
    assert transport.status == "ok" and "inferred" in transport.detail
    monkeypatch.setenv("MIFAL_GITHUB_TRANSPORT", "gh")
    assert doctor._check_gh()[2].status == "ok"


def test_the_agent_shell_falls_back_to_the_login_shell_and_says_when_it_is_unknown(monkeypatch):
    import types

    monkeypatch.setenv("SHELL", "/bin/zsh")
    assert doctor._check_agent_shell().status == "ok"
    monkeypatch.delenv("SHELL")
    monkeypatch.setattr(doctor.pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_shell="/bin/bash"))
    check = doctor._check_agent_shell()
    assert check.status == "ok" and "bash" in check.detail
    monkeypatch.setattr(doctor.pwd, "getpwuid", lambda uid: types.SimpleNamespace(pw_shell=""))
    check = doctor._check_agent_shell()
    assert check.status == "warn" and "unknown (the login shell is used)" in check.detail


# ---- leftover programs (#1482) ----------------------------------------------------------------------------------


def _leftover_machine(monkeypatch, procs, rows=None, env_text=None):
    from mifal.runtime import leftovers

    monkeypatch.setattr(leftovers, "list_processes", lambda: list(procs))
    monkeypatch.setattr(leftovers, "read_table", lambda: dict(rows or {}))
    monkeypatch.setattr(leftovers, "read_env_text", lambda pids: dict(env_text or {}))
    monkeypatch.setattr(doctor, "registered_roots", lambda root: [])


def test_the_leftover_check_is_ok_when_nothing_is_left(tmp_path, monkeypatch):
    _leftover_machine(monkeypatch, [])
    check = doctor._check_leftover_programs(tmp_path)
    assert check.id == "leftover_programs" and check.label == "Leftover programs" and check.status == "ok"


def test_the_leftover_check_counts_age_and_memory_of_marked_programs_whose_owner_is_gone(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    from mifal.runtime import leftovers
    from mifal.runtime.leftovers import Proc

    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    home_id, root_id = leftovers.path_id(tmp_path), leftovers.path_id("/repo")
    dead = Proc(500, 1, "7/1", "05-ui", "/repo", 0.0, 3 * 86400, "uv run mifal serve", mark=f"{gone.pid}:5:{home_id}:{root_id}", rss_kb=200 * 1024)
    mine = Proc(501, 1, "7/2", "05-ui", "/repo", 0.0, 60, "vite", mark=f"{os.getpid()}:{leftovers.read_starts([os.getpid()])[os.getpid()]}:{home_id}:{root_id}")  # a living owner, no run record
    other_home = Proc(502, 1, "7/3", "05-ui", "/repo", 0.0, 60, "vite", mark=f"{gone.pid}:5:{leftovers.path_id('/other')}:{root_id}")
    _leftover_machine(monkeypatch, [dead, mine, other_home])
    check = doctor._check_leftover_programs(tmp_path)
    assert check.status == "warn" and "1 program left running" in check.detail
    assert "3 d 0 h old" in check.detail and "200 MB" in check.detail and "pid 500" in check.detail
    assert check.fix and "within an hour" in check.fix and not check.fix_needs_person


def test_the_tests_of_a_running_merge_stage_are_not_leftovers(tmp_path, monkeypatch):
    import os

    from mifal.runtime import leftovers
    from mifal.runtime.leftovers import Proc

    home_id, root_id = leftovers.path_id(tmp_path), leftovers.path_id("/repo")
    mark = f"{os.getpid()}:{leftovers.read_starts([os.getpid()])[os.getpid()]}:{home_id}:{root_id}"  # a living owner
    tests = Proc(510, 1, "7/1", "merge-tests", "/repo", 0.0, 60, "pytest", mark=mark)
    coder = Proc(511, 1, "7/1", "merge-coder", "/repo", 0.0, 60, "claude", mark=mark)
    _leftover_machine(monkeypatch, [tests, coder])
    monkeypatch.setattr(doctor, "registered_roots", lambda root: [Path("/repo")])
    assert doctor._run_says_over(Path("/repo"), "7/1", "merge-tests") is None  # before it reads any run.json
    assert doctor._run_says_over(Path("/repo"), "7/1", "merge-coder") is None
    check = doctor._check_leftover_programs(tmp_path)
    assert check.status == "ok"


def test_old_test_servers_without_the_mark_are_listed_and_need_a_person(tmp_path, monkeypatch):
    import tempfile

    from mifal.runtime import leftovers

    demo = f"{tempfile.gettempdir()}/demo-abc/home"
    rows = {
        900: leftovers.Row(900, 1, 900, 0.0, 20 * 86400, "uv run mifal ui --port 9", rss_kb=300 * 1024),
        901: leftovers.Row(901, 1, 901, 0.0, 60, "uv run mifal ui"),  # a person's own: its home is not a test folder
    }
    _leftover_machine(monkeypatch, [], rows, {900: f"uv run mifal ui --port 9 MIFAL_HOME={demo}", 901: "uv run mifal ui MIFAL_HOME=/Users/x/.mifal"})
    check = doctor._check_leftover_programs(tmp_path)
    assert check.status == "warn" and "20 d 0 h old" in check.detail and "300 MB" in check.detail
    assert "look like a mifal test server" in check.detail and "pid 900" in check.detail
    assert check.fix == "kill 900" and check.fix_needs_person


def test_the_wall_check_stays_ok_and_says_why_the_wall_cannot_count(monkeypatch):
    from mifal.runtime import wall

    why = "the kernel 5.4.0 is too old to count (it needs Linux 5.9 or newer)"
    detail = f"the wall works with bwrap; it cannot count here: {why}. Nothing is blocked less"
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", detail, None, False, "/usr/bin/bwrap", why))
    check = doctor._check_wall()
    assert (check.id, check.status) == ("wall", "ok") and why in check.detail and "cannot count here" in check.detail
    monkeypatch.setattr(wall, "check", lambda **_: wall.Status(True, "bwrap", "the wall works with bwrap and counts the tries, also in Report", None, True, "/usr/bin/bwrap"))
    assert doctor._check_wall().status == "ok" and "counts the tries" in doctor._check_wall().detail
