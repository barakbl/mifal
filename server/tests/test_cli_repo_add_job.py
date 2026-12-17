"""#1020: `mifal repo add --create` / `--clone` run the job of the dialog (#1019) from the CLI."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mifal import add_repo
from mifal.cli import app
from mifal.github.account import FakeGitHubAccount

runner = CliRunner()


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    uhome = (tmp_path / "uhome").resolve()
    uhome.mkdir()
    monkeypatch.setenv("HOME", str(uhome))
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_BRAIN_DIR", str(tmp_path / "brain"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_AGENT", raising=False)
    fake = FakeGitHubAccount(tmp_path / "gh", user="orenk", orgs=["acme"])
    monkeypatch.setattr(add_repo, "make_account", lambda: fake)
    yield uhome, fake


def _git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout


def _seed_remote(tmp_path, fake):
    seed = tmp_path / "seed"
    seed.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "f.txt").write_text("hi")
    _git(seed, "add", "-A")
    _git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c")
    remote = fake.add_repo("acme", "tool", pushed_at="2026-01-01T00:00:00Z")
    _git(seed, "push", "-q", remote.clone_url, "HEAD:main")


def test_create_json_reports_every_step(env, tmp_path):
    uhome, fake = env
    folder = uhome / "dev" / "new-idea"
    res = runner.invoke(app, ["repo", "add", str(folder), "--create", "--owner", "orenk", "--json"])
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["ok"] is True and doc["kind"] == "create" and doc["github"] == "orenk/new-idea" and doc["status"] == "done"
    assert all(s["status"] == "done" for s in doc["steps"]) and doc["repo"]["path"] == str(folder)
    assert (folder / "README.md").is_file()
    assert not fake.name_available("orenk", "new-idea")


def test_clone_text_and_again_is_already_added(env, tmp_path):
    uhome, fake = env
    _seed_remote(tmp_path, fake)
    folder = uhome / "dev" / "tool"
    res = runner.invoke(app, ["repo", "add", str(folder), "--clone", "acme/tool"])
    assert res.exit_code == 0, res.output
    assert "Cloned acme/tool" in res.stdout and (folder / "f.txt").read_text() == "hi"
    again = runner.invoke(app, ["repo", "add", str(folder), "--clone", "acme/tool", "--json"])
    assert again.exit_code == 0 and json.loads(again.stdout)["already"] is True


def test_dry_run_changes_nothing(env):
    uhome, fake = env
    folder = uhome / "dev" / "idea"
    res = runner.invoke(app, ["repo", "add", str(folder), "--create", "--owner", "orenk", "--dry-run", "--json"])
    assert res.exit_code == 0, res.output
    doc = json.loads(res.stdout)
    assert doc["dry_run"] is True and any("gh_repo_create" in w for w in doc["would"])
    assert not folder.exists() and fake.name_available("orenk", "idea")


@pytest.mark.parametrize("args", [
    ["--create", "--clone", "acme/tool", "--owner", "x"],
    ["--create"],
    ["--owner", "orenk"],
    ["--clone", "acme/tool", "--seed-design"],
    ["--create", "--owner", "orenk", "--id", "x"],
])
def test_bad_flag_combinations_exit_2_with_a_next(env, args):
    uhome, _ = env
    res = runner.invoke(app, ["repo", "add", str(uhome / "x"), *args])
    assert res.exit_code == 2 and "next:" in res.output and res.output.startswith("error:")


def test_clone_of_a_missing_repo_fails_with_the_one_line_error(env):
    uhome, _ = env
    res = runner.invoke(app, ["repo", "add", str(uhome / "dev" / "none"), "--clone", "acme/none"])
    assert res.exit_code == 1 and "next:" in res.output


def test_a_non_empty_folder_is_refused(env, tmp_path):
    uhome, fake = env
    _seed_remote(tmp_path, fake)
    folder = uhome / "full"
    folder.mkdir()
    (folder / "a.txt").write_text("x")
    res = runner.invoke(app, ["repo", "add", str(folder), "--clone", "acme/tool"])
    assert res.exit_code == 5 and "not empty" in res.output and (folder / "a.txt").is_file()


def test_a_folder_outside_home_is_a_usage_error(env, tmp_path):
    res = runner.invoke(app, ["repo", "add", str(tmp_path / "elsewhere"), "--create", "--owner", "orenk"])
    assert res.exit_code == 2 and "next:" in res.output


def test_a_failed_step_then_the_same_command_resumes(env, monkeypatch):
    uhome, fake = env
    folder = uhome / "resume"
    fake.fail_next("create_repo")
    first = runner.invoke(app, ["repo", "add", str(folder), "--create", "--owner", "orenk"])
    assert first.exit_code == 1 and "next:" in first.output
    second = runner.invoke(app, ["repo", "add", str(folder), "--create", "--owner", "orenk", "--json"])
    assert second.exit_code == 0, second.output
    assert json.loads(second.stdout)["status"] == "done"


def test_a_slow_step_outlasting_the_join_timeout_still_ends_done(env, monkeypatch):
    import threading

    from mifal import repo_job

    uhome, fake = env
    gate = threading.Event()
    calls = {"n": 0}
    orig_join = repo_job.AddJobs.join
    orig_step = repo_job.AddJobs._step_git_init

    def short_join(self, job_id, timeout=0):
        calls["n"] += 1
        if calls["n"] >= 3:
            gate.set()  # the step finishes only after several join timeouts
        orig_join(self, job_id, 0.01)

    def slow_step(self, req, folder, state):
        assert gate.wait(30)
        orig_step(self, req, folder, state)

    monkeypatch.setattr(repo_job.AddJobs, "join", short_join)
    monkeypatch.setattr(repo_job.AddJobs, "_step_git_init", slow_step)
    res = runner.invoke(app, ["repo", "add", str(uhome / "slow"), "--create", "--owner", "orenk", "--json"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["status"] == "done" and calls["n"] >= 3
