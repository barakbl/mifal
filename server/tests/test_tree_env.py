"""#1485: the app behind the review shots and the design check runs the server code of the tree that is shown, in an
environment of its own; the environment of the running service is never changed. Real `uv run` on a tiny fake tree."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal import design_acceptance, design_spec_run, phone_audit, tree_env
from mifal.runtime import phone_shots

WHO = "import mifal; print(mifal.WHO)"


def git(cwd: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": os.environ["PATH"]}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def fake_tree(root: Path, who: str, lock: bool = True) -> Path:
    """A git checkout whose `mifal` answers `WHO = who`, with the lock file of the running service (or none)."""
    srv = root / "server"
    (srv / "src" / "mifal").mkdir(parents=True)
    (srv / "pyproject.toml").write_text('[project]\nname = "mifal"\nversion = "0"\nrequires-python = ">=3.12"\n')
    (srv / "src" / "mifal" / "__init__.py").write_text(f'WHO = "{who}"\n')
    if lock:
        (srv / "uv.lock").write_bytes(tree_env.running_lock().read_bytes())
    (root / "web").mkdir()
    (root / "web" / "keep").write_text("x")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return root


def answer(tree: Path, env: dict[str, str]) -> str:
    """What `uv run python` of the tree's server folder prints for `mifal.WHO`."""
    done = subprocess.run(["uv", "run", "python", "-c", WHO], cwd=tree / "server", env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith(("MIFAL_", "PHONE_AUDIT_", "E2E_"))}


def service_files() -> dict[str, tuple[int, int]]:
    """Every file of the running service's environment (bytecode caches left out: the test process itself writes those)."""
    seen = {}
    for base, dirs, files in os.walk(sys.prefix):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            f = os.path.join(base, name)
            try:
                st = os.lstat(f)
            except OSError:
                continue
            seen[f] = (st.st_mtime_ns, st.st_size)
    return seen


def test_the_running_service_does_not_answer_with_a_trees_marker():
    import mifal

    assert not hasattr(mifal, "WHO")  # so a tree's answer can only come from the tree


def test_the_same_lock_file_shares_the_packages_of_the_service_and_runs_no_sync(tmp_path):
    tree = fake_tree(tmp_path / "t", "after")
    calls: list[list[str]] = []

    def run(cmd, **kw):
        calls.append(list(cmd))
        return subprocess.run(cmd, **kw)

    made = tree_env.tree_env(tree, tmp_path / "scratch", clean_env(), run=run)
    assert not any("sync" in c for c in calls)
    pth = next((tmp_path / "scratch" / "tree-env").glob("lib/python*/site-packages/mifal-tree.pth")).read_text().splitlines()
    assert pth == [str(tree.resolve() / "server" / "src"), sysconfig.get_paths()["purelib"]]
    assert answer(tree, made.env) == "after"
    assert made.code_dir == tree.resolve() / "server" / "src" / "mifal" and made.commit == git(tree, "rev-parse", "HEAD")


def test_a_different_lock_file_gets_its_own_packages_from_a_frozen_sync_with_a_time_limit(tmp_path):
    tree = fake_tree(tmp_path / "t", "after")
    (tree / "server" / "uv.lock").write_bytes(tree_env.running_lock().read_bytes() + b"\n# another\n")
    calls: list[tuple[list[str], dict]] = []

    def run(cmd, **kw):
        calls.append((list(cmd), kw))
        if "sync" in cmd:
            (Path(kw["env"]["UV_PROJECT_ENVIRONMENT"]) / "lib" / "python3.12" / "site-packages").mkdir(parents=True)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return subprocess.run(cmd, **kw)

    made = tree_env.tree_env(tree, tmp_path / "scratch", clean_env(), run=run, sync_timeout_s=77)
    (sync, kw), = [c for c in calls if "sync" in c[0]]
    assert "--frozen" in sync and "--no-install-project" in sync and kw["timeout"] == 77
    assert kw["env"]["UV_PROJECT_ENVIRONMENT"] == str(tmp_path / "scratch" / "tree-packages")
    pth = next((tmp_path / "scratch" / "tree-env").glob("lib/python*/site-packages/mifal-tree.pth")).read_text()
    assert str(tmp_path / "scratch" / "tree-packages" / "lib") in pth and sysconfig.get_paths()["purelib"] not in pth
    assert answer(tree, made.env) == "after"


def test_a_tree_without_a_lock_file_gets_its_own_packages(tmp_path):
    tree = fake_tree(tmp_path / "t", "after", lock=False)
    assert not tree_env.same_lock(tree)


@pytest.mark.parametrize("how", ["timeout", "no_network"])
def test_no_time_or_no_network_for_the_packages_is_an_error_with_the_reason(tmp_path, how):
    tree = fake_tree(tmp_path / "t", "after", lock=False)

    def run(cmd, **kw):
        if how == "timeout":
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return SimpleNamespace(returncode=2, stdout="", stderr="error: Failed to fetch: network is unreachable")

    with pytest.raises(tree_env.TreeEnvError) as exc:
        tree_env.tree_env(tree, tmp_path / "scratch", clean_env(), run=run, sync_timeout_s=5)
    assert ("took longer than 5 s" if how == "timeout" else "network is unreachable") in str(exc.value)


def test_a_wrong_code_path_is_noticed_by_the_probe(tmp_path):
    tree = fake_tree(tmp_path / "t", "after")
    other = fake_tree(tmp_path / "o", "other")

    def run(cmd, **kw):
        if "run" in cmd:  # the probe finds the other tree's code
            return SimpleNamespace(returncode=0, stdout=str(other / "server" / "src" / "mifal" / "__init__.py") + "\n", stderr="")
        return subprocess.run(cmd, **kw)

    with pytest.raises(tree_env.TreeEnvError, match="other server code than the tree's"):
        tree_env.tree_env(tree, tmp_path / "scratch", clean_env(), run=run)


def test_a_tree_that_is_not_mifal_gets_no_uv_variables_and_no_foreign_python(tmp_path):
    tree = tmp_path / "other"
    tree.mkdir()
    env = {**clean_env(), "UV_PROJECT_ENVIRONMENT": "/x", "UV_NO_SYNC": "1", "VIRTUAL_ENV": "/v", "PYTHONPATH": "/p"}
    made = tree_env.tree_env(tree, tmp_path / "scratch", env)
    assert made.code_dir is None
    assert not any(k in made.env for k in ("UV_PROJECT_ENVIRONMENT", "UV_NO_SYNC", "VIRTUAL_ENV", "PYTHONPATH"))


def test_the_environment_of_the_service_is_the_same_afterwards_files_and_times(tmp_path):
    tree = fake_tree(tmp_path / "t", "after")
    before = service_files()
    made = tree_env.tree_env(tree, tmp_path / "scratch", clean_env())
    assert answer(tree, made.env) == "after"
    assert service_files() == before


# ---- the shots: "after" is the worktree, "before" is the base commit -------------------------------------------------


def audit_runner(answers: list[str], tree: Path):
    """Stands for Playwright: the app of the audit is `uv run` in the tree's server folder, in the env the audit made."""
    def runner(cmd, cwd, env, timeout=None):
        answers.append(answer(Path(cwd).parent, env))
        return SimpleNamespace(returncode=0)
    return runner


def test_the_after_app_runs_the_worktrees_server_code_and_the_before_app_the_bases(tmp_path):
    repo = fake_tree(tmp_path / "repo", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "server" / "src" / "mifal" / "__init__.py").write_text('WHO = "worktree"\n')
    git(repo, "commit", "-qam", "change")
    shooter = phone_shots.GitPhoneShooter()
    (repo / "web" / "playwright.config.ts").write_text("// phone-audit")
    (repo / "web" / "e2e").mkdir()
    (repo / "web" / "node_modules").mkdir()
    answers: list[str] = []
    after = phone_audit.run_audit(repo / "web", routes=["/r"], runner=audit_runner(answers, repo), out=tmp_path / "after", sizes=["360"])
    base_web = shooter.base_tree(repo, base, tmp_path / "base-wt")
    before = phone_audit.run_audit(base_web, routes=["/r"], runner=audit_runner(answers, repo), out=tmp_path / "before", sizes=["360"])
    shooter.drop_tree(repo, tmp_path / "base-wt")
    assert answers == ["worktree", "base"]
    assert after.server_sha == git(repo, "rev-parse", "HEAD") and before.server_sha == base and not after.error and not before.error


def test_a_tree_that_cannot_make_its_environment_gets_no_pictures_and_says_why(tmp_path, monkeypatch):
    def refuse(*a, **kw):
        raise tree_env.TreeEnvError("the tree's own packages took longer than 180 s (`uv sync`)")

    monkeypatch.setattr(tree_env, "tree_env", refuse)
    called = []
    res = phone_audit.run_audit(
        tmp_path / "web", routes=["/r"], runner=lambda *a, **k: called.append(1), out=tmp_path / "out", sizes=["360"],
    )
    assert not called and "took longer than 180 s" in res.error and res.server_sha == ""


def test_a_wrong_code_path_is_noticed_before_the_first_picture(tmp_path, monkeypatch):
    repo = fake_tree(tmp_path / "repo", "after")
    other = fake_tree(tmp_path / "o", "other")
    real = subprocess.run

    def run(cmd, **kw):
        if cmd[1:2] == ["run"]:
            return SimpleNamespace(returncode=0, stdout=str(other / "server" / "src" / "mifal" / "__init__.py"), stderr="")
        return real(cmd, **kw)

    monkeypatch.setattr(tree_env, "RUN", run)
    called = []
    res = phone_audit.run_audit(repo / "web", routes=["/r"], runner=lambda *a, **k: called.append(1), out=tmp_path / "out", sizes=["360"])
    assert not called and "other server code" in res.error


def test_the_app_that_reports_other_code_leaves_its_reason_and_no_server_commit(tmp_path):
    repo = fake_tree(tmp_path / "repo", "after")
    out = tmp_path / "out"

    def runner(cmd, cwd, env, timeout=None):  # what the spec writes when `/api/health` names other code
        (out / phone_audit.CODE_ERROR_FILE).write_text("the started app runs the server code of /x, not of /y")
        return SimpleNamespace(returncode=1)

    res = phone_audit.run_audit(repo / "web", routes=["/r"], runner=runner, out=out, sizes=["360"])
    assert res.error.startswith("the started app runs the server code of /x") and res.server_sha == ""
    assert not (out / phone_audit.CODE_ERROR_FILE).exists()


# ---- the design check ------------------------------------------------------------------------------------------------


def test_the_spec_run_of_the_design_check_runs_the_trees_server_code(tmp_path, monkeypatch):
    repo = fake_tree(tmp_path / "repo", "umbrella")
    seen: list[str] = []

    def runner(cmd, cwd, env, timeout):
        seen.append(answer(repo, env))
        return SimpleNamespace(code=0, output="")

    monkeypatch.setattr(design_spec_run, "RUNNER", runner)
    monkeypatch.setattr(design_spec_run.spec_shots, "plan", lambda root, specs: (root, list(specs)))
    (repo / "node_modules").mkdir()
    run = design_spec_run.run_specs(repo, ["e2e/a.spec.ts"], tmp_path / "shots", 60)
    assert seen == ["umbrella"] and run.state in ("ran", "could_not_run")


def test_the_spec_run_that_cannot_make_the_environment_could_not_run_with_the_reason(tmp_path, monkeypatch):
    def refuse(*a, **kw):
        raise tree_env.TreeEnvError("no network")

    monkeypatch.setattr(tree_env, "tree_env", refuse)
    run = design_spec_run.run_specs(tmp_path, ["e2e/a.spec.ts"], tmp_path / "shots", 60)
    assert run.state == "could_not_run" and "no network" in run.reason


APP = (
    "import http.server, json, os, mifal\n"
    "code = os.environ.get('FAKE_CODE_DIR') or os.path.dirname(mifal.__file__)\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        body = json.dumps({'who': mifal.WHO, 'code_dir': code}).encode()\n"
    "        self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)\n"
    "    def log_message(self, *a): pass\n"
    "http.server.HTTPServer(('127.0.0.1', int(os.environ['PHONE_AUDIT_PORT'])), H).serve_forever()\n"
)


def walk_ctx(repo: Path, tmp_path: Path) -> tuple[design_acceptance.Ctx, str]:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    script = tmp_path / "app.py"
    script.write_text(APP)
    # the walker's isolated env gives the app its own port: the url names the port the env will pick, so the command reads it
    return design_acceptance.Ctx([], [], tmp_path / "out", tmp_path / "design", f"cd server && uv run python {script}", f"http://127.0.0.1:{port}/", repo), str(port)


def test_the_walk_of_the_design_check_starts_the_apps_with_the_trees_server_code(tmp_path, monkeypatch):
    repo = fake_tree(tmp_path / "repo", "umbrella")
    ctx, port = walk_ctx(repo, tmp_path)
    monkeypatch.setattr(design_spec_run, "free_port", lambda avoid: int(port))
    monkeypatch.setattr(design_acceptance, "APP_START_TIMEOUT_S", 60)
    got: list[str] = []

    async def fake_walk(c):
        import json
        import urllib.request

        got.append(json.loads(urllib.request.urlopen(c.url, timeout=5).read())["who"])
        return design_acceptance.Walk()

    monkeypatch.setattr(design_acceptance, "_walk_app", fake_walk)
    walk = asyncio.run(design_acceptance._playwright_walker(ctx))
    assert got == ["umbrella"] and walk.status != "unavailable", walk.note


def test_the_walk_refuses_an_app_that_reports_other_code_before_it_takes_any_picture(tmp_path, monkeypatch):
    repo = fake_tree(tmp_path / "repo", "umbrella")
    ctx, port = walk_ctx(repo, tmp_path)
    ctx.command = f"export FAKE_CODE_DIR=/elsewhere/server/src/mifal && {ctx.command}"
    monkeypatch.setattr(design_spec_run, "free_port", lambda avoid: int(port))
    walked: list[int] = []

    async def fake_walk(c):
        walked.append(1)
        return design_acceptance.Walk()

    monkeypatch.setattr(design_acceptance, "_walk_app", fake_walk)
    walk = asyncio.run(design_acceptance._playwright_walker(ctx))
    assert not walked and walk.status == "unavailable"
