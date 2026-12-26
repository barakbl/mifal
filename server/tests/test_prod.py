"""ProdService against a fake deploy script (docs/prod.md)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

import pytest
from engine_stubs import wait_for
from prod_helpers import TOKEN, calls, set_mode, setup_prod

from mifal.config import Project
from mifal.prod import ProdBusy, ProdError, ProdService, releases_path

SHA = "a" * 40


@pytest.fixture(autouse=True)
def _no_live_guard(monkeypatch):
    """These tests deploy made-up commits in any order: the never-older-over-newer guard has its own tests
    (test_deploy_group.py)."""
    from mifal import live_version

    monkeypatch.setattr(live_version, "compare", lambda git, live_sha, target: "newer")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def no_live_guard(monkeypatch):
    """These tests are about running the script: the made-up commits here are not in any git history. The guard
    ("never older over newer") is tested with a real git repo in test_deploy_guard.py."""
    async def allow(self, sha, confirm_live):
        return None

    monkeypatch.setattr(ProdService, "_guard", allow)


@pytest.fixture
def state(project: Project, tmp_path: Path) -> Path:
    return setup_prod(project, tmp_path / "prod-state", env_allow=["PROD_ADMIN_TOKEN"])


def test_missing_setup_is_none(project: Project):
    svc = ProdService(project)
    st = run(svc.status())
    assert st.prod == "none" and st.problems and st.setup_steps
    with pytest.raises(ProdError):
        run(svc.deploy(SHA))
    (project.mifal_dir / "prod").mkdir()
    st = run(svc.status())
    assert st.prod == "none" and any("deploy.sh" in p for p in st.problems)


def test_bad_prod_yaml_is_none(project: Project, state: Path):
    (project.mifal_dir / "prod" / "prod.yaml").write_text("deploy_timeout_s: soon\n")
    st = run(ProdService(project).status())
    assert st.prod == "none" and "deploy_timeout_s" in st.problems[0]


def test_deploy_current_rollback_and_log(project: Project, state: Path):
    svc = ProdService(project)
    e1, r1 = run(svc.deploy("1" * 40, ticket="7", run=2))
    assert r1.status == "ok" and e1.release == "r1111111" and e1.db_revision == "rev1" and e1.sha == "1" * 40
    e2, _ = run(svc.deploy("2" * 40))
    assert e2.db_revision == "rev2"
    assert run(svc.current()).release == "r2222222"
    e3, r3 = run(svc.rollback("r1111111"))
    assert r3.status == "ok" and e3.action == "rollback" and e3.db_revision == "rev1" and e3.sha == "1" * 40
    assert run(svc.current()).release == "r1111111"
    # the downgrade ran before the code switch, and the script was called with the right arguments
    assert calls(state)[:2] == [f"deploy {'1' * 40}", f"deploy {'2' * 40}"]
    assert "downgrade rev1" in calls(state)
    hist = svc.history()
    assert [h.action for h in hist] == ["rollback", "deploy", "deploy"]  # newest first
    assert hist[2].ticket == "7" and hist[2].run == 2
    assert all(h.at for h in hist)


def test_failed_rollback_is_recorded(project: Project, state: Path):
    entry, result = run(ProdService(project).rollback("nope"))
    assert result.status == "failed" and entry.result == "failed" and entry.release == "nope"


def test_dry_run_changes_nothing(project: Project, state: Path):
    svc = ProdService(project)
    run(svc.deploy("1" * 40))
    entry, result = run(svc.deploy("2" * 40, dry_run=True))
    assert result.status == "ok" and entry.action == "dry_run"
    assert calls(state)[-1] == f"deploy {'2' * 40} --dry-run"
    assert run(svc.current()).release == "r1111111"
    assert not (state / "releases" / "r2222222").exists()


def test_restore_backup(project: Project, state: Path):
    entry, result = run(ProdService(project).restore_backup("r1111111"))
    assert result.status == "ok" and entry.action == "restore"
    assert calls(state) == ["restore-backup r1111111"]


def test_keeps_last_five_releases(project: Project, state: Path):
    svc = ProdService(project)
    for i in range(1, 8):
        run(svc.deploy(f"{i}" * 40))
    assert len(list((state / "releases").iterdir())) == 5


def test_timeout_kills_the_script(project: Project, tmp_path: Path):
    state = setup_prod(project, tmp_path / "s", timeout_s=1)
    set_mode(state, "sleep")
    svc = ProdService(project)
    entry, result = run(svc.deploy(SHA))
    assert result.status == "failed" and "timed out" in result.summary and entry.result == "failed"
    pid = int((state / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        for _ in range(50):  # the process is gone (reaped) shortly after the kill
            os.kill(pid, 0)
            time.sleep(0.1)


@pytest.mark.parametrize("mode,expect", [("badjson", "no valid JSON"), ("nojson", "code 3"), ("schema", "no valid JSON")])
def test_bad_output_is_a_failed_result(project: Project, state: Path, mode: str, expect: str):
    set_mode(state, mode)
    entry, result = run(ProdService(project).deploy(SHA))
    assert result.status == "failed" and expect in result.summary and entry.result == "failed"


def test_bad_arguments_are_refused(project: Project, state: Path):
    svc = ProdService(project)
    for bad in ("--dry-run", "xyz", "abc; rm -rf /", "A" * 40):
        with pytest.raises(ProdError):
            run(svc.deploy(bad))
    for bad in ("--force", "a b", "../x", ""):
        with pytest.raises(ProdError):
            run(svc.rollback(bad))
    assert calls(state) == []


def test_concurrent_action_is_busy(project: Project, tmp_path: Path):
    state = setup_prod(project, tmp_path / "s", timeout_s=2)
    set_mode(state, "sleep")
    svc = ProdService(project)

    async def go():
        first = asyncio.create_task(svc.deploy(SHA))
        await wait_for(lambda: calls(state))  # the first deploy's script runs
        with pytest.raises(ProdBusy):
            await svc.deploy(SHA)
        await first

    run(go())


def test_secrets_are_redacted_everywhere(project: Project, state: Path):
    (project.root / ".env").write_text(f"PROD_ADMIN_TOKEN={TOKEN}\n")
    set_mode(state, "leak")
    svc = ProdService(project)
    entry, result = run(svc.deploy(SHA))
    assert result.status == "ok" and "unset" not in result.summary  # the script did get the token
    assert TOKEN not in result.model_dump_json() and TOKEN not in entry.model_dump_json()
    assert TOKEN not in releases_path(project).read_text()
    # a failing script that echoes the token in non-JSON output
    set_mode(state, "nojson")
    st = run(svc.status())
    assert TOKEN not in st.model_dump_json()


def test_status_excludes_prod_dir_from_git(tmp_path: Path, project: Project, state: Path):
    subprocess.run(["git", "init", "-q", str(project.root)], check=True)
    st = run(ProdService(project).status())
    assert st.prod == "configured" and st.url == "https://prod.example"
    excl = (project.root / ".git" / "info" / "exclude").read_text().splitlines()
    assert "/.mifal/prod/" in excl
    run(ProdService(project).status())
    assert (project.root / ".git" / "info" / "exclude").read_text().splitlines().count("/.mifal/prod/") == 1
