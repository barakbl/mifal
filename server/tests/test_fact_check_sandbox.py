"""Fact check isolation (#1265): what mifal builds is tested on every system; the real thing where the system has it."""

from __future__ import annotations

import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from engine_stubs import make_repo, sh

from mifal import challenges as ch
from mifal import fact_check_sandbox as sbx
from mifal import fact_checks as fc
from mifal import features
from mifal.config import Project
from mifal.db import create_tables, make_engine
from mifal.home import Home, home_dir
from mifal.runtime.paths import RuntimePaths
from mifal.vcs.git import GitCli

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
HOME = "/Users/someone"
SRC = "/Users/someone/dev/repo"
COPY = "/private/tmp/fc/1-abcd"
OBJ = "/Users/someone/dev/repo/.git/objects"
PRIVATE = [HOME, "/Users/someone/.mifal", SRC]


# ---- what mifal builds: asserted on every system ------------------------------------------------------


def test_the_macos_profile_closes_network_private_roots_and_writes():
    p = sbx.macos_profile(COPY, PRIVATE, [OBJ], ["/Users/someone/.local/bin"])
    lines = p.splitlines()
    assert lines[:3] == ["(version 1)", "(allow default)", "(deny network*)"]
    for root in PRIVATE:
        assert f'(deny file-read-data (subpath "{root}"))' in lines
    # later rules win: every exception comes after the denials of the private roots
    last_deny = max(i for i, ln in enumerate(lines) if ln.startswith("(deny file-read-data"))
    for allowed in (COPY, OBJ, "/Users/someone/.local/bin"):
        assert lines.index(f'(allow file-read-data (subpath "{allowed}"))') > last_deny
    assert "(deny file-write*)" in lines
    write = next(ln for ln in lines if ln.startswith("(allow file-write*"))
    assert f'(subpath "{COPY}")' in write and HOME not in write and SRC not in write
    assert "/.git/config" not in p and ".git\"" not in p  # only `.git/objects` of the owner's repo is opened


def test_the_macos_profile_escapes_quotes_in_paths():
    assert '(subpath "/a\\"b")' in sbx.macos_profile('/a"b', [])


def test_the_bwrap_command_has_no_network_and_binds_only_what_it_needs():
    cmd = sbx.bwrap_argv("/usr/bin/bwrap", ["bash", "-c", "true"], COPY, [OBJ], ["/home/u/.local/bin"])
    assert cmd[0] == "/usr/bin/bwrap" and "--unshare-all" in cmd and "--share-net" not in cmd and "--die-with-parent" in cmd
    binds = [(cmd[i], cmd[i + 1], cmd[i + 2]) for i, a in enumerate(cmd) if a in ("--bind", "--ro-bind", "--ro-bind-try")
             for i in [i]]
    writable = [b for b in binds if b[0] == "--bind"]
    assert writable == [("--bind", COPY, COPY)]
    assert ("--ro-bind", OBJ, OBJ) in binds and ("--ro-bind-try", "/home/u/.local/bin", "/home/u/.local/bin") in binds
    mounted = {b[1] for b in binds}
    assert "/home" not in mounted and HOME not in mounted and SRC not in mounted and "/" not in mounted
    assert cmd[cmd.index("--chdir") + 1] == COPY
    assert cmd[-3:] == ["bash", "-c", "true"] and cmd[-4] == "--"


def test_wrap_uses_real_paths_and_the_copys_alternates(tmp_path):
    objects = tmp_path / "owner" / ".git" / "objects"
    objects.mkdir(parents=True)
    copy = tmp_path / "copy"
    (copy / ".git" / "objects" / "info").mkdir(parents=True)
    (copy / ".git" / "objects" / "info" / "alternates").write_text(f"{objects}\n")
    iso = sbx.Isolation("bwrap", "/usr/bin/bwrap")
    cmd = sbx.wrap(iso, ["true"], copy, sbx.private_roots(tmp_path / "home"), path_env="")
    assert str(objects.resolve()) in cmd and str(copy.resolve()) in cmd
    mac = sbx.wrap(sbx.Isolation("sandbox-exec", "/usr/bin/sandbox-exec"), ["true"], copy, [str(tmp_path.resolve())], path_env="")
    assert mac[:2] == ["/usr/bin/sandbox-exec", "-p"] and mac[-1] == "true"
    assert f'(allow file-read-data (subpath "{objects.resolve()}"))' in mac[2]


def test_tool_dirs_are_the_path_folders_inside_the_home_folder(tmp_path):
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    (home / "data").mkdir()
    other = tmp_path / "other"
    other.mkdir()
    path = f"{home / 'bin'}:{other}:{home / 'data'}"
    private = sbx.private_roots(home, home / "data", other / "owner")
    assert sbx.tool_dirs(path, private) == [str((home / "bin").resolve())]  # `data` is a private root of its own


def test_detect_follows_the_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sbx.shutil, "which", lambda name: "/usr/bin/bwrap" if name == "bwrap" else None)
    assert sbx.detect() == sbx.Isolation("bwrap", "/usr/bin/bwrap")
    monkeypatch.setattr(sbx.shutil, "which", lambda name: None)
    assert sbx.detect() is None
    st = sbx.check()
    assert not st.ok and "bubblewrap" in st.detail and "apt-get install" in (st.fix or "")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sbx.os, "access", lambda *a: False)
    assert sbx.detect() is None
    assert "sandbox-exec" in sbx.check().detail
    monkeypatch.setattr(sys, "platform", "win32")
    assert sbx.detect() is None and "macOS and Linux" in sbx.check().detail


def test_a_sandbox_that_does_not_start_is_not_isolation(monkeypatch):
    iso = sbx.Isolation("bwrap", "/usr/bin/bwrap")
    monkeypatch.setattr(sbx, "detect", lambda: iso)
    monkeypatch.setattr(sbx, "_probe", lambda i: "bwrap: No permissions to create new namespace")
    sbx._started.clear()
    st = sbx.check()
    assert not st.ok and "did not start" in st.detail and "namespace" in st.detail and st.fix
    assert "next:" in sbx.refusal_text(st)
    monkeypatch.setattr(sbx, "_probe", lambda i: None)
    assert sbx.check().ok and sbx.check(probe=False).ok
    sbx._started.clear()


# ---- a machine without isolation: the script never starts ----------------------------------------------


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "work" / "repo"
    make_repo(root)
    (root / "fact.txt").write_text("alpha\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "fact", cwd=root)
    sh("git", "push", "origin", "main", cwd=root)
    return root


@pytest.fixture
def paths(project: Project) -> RuntimePaths:
    return RuntimePaths(project)


def make(engine, script: str, **kw) -> int:
    return fc.create(engine, NOW, subject_kind="note", subject="repos/a/b/n", script=script, author="owner", **kw).id or 0


def run(engine, repo, paths, home, cid):
    return fc.run_check(engine, GitCli(repo), paths, "main", cid, NOW, home=home)


def test_without_isolation_the_script_does_not_run(engine, repo, paths, home, tmp_path, monkeypatch):
    monkeypatch.setattr(sbx, "detect", lambda: None)
    marker = tmp_path / "marker"
    row = run(engine, repo, paths, home, make(engine, f"touch {marker}"))
    assert row.last_result == "error" and "next:" in row.last_output and "unisolated" in row.last_output
    assert not marker.exists()


def test_a_sandbox_that_fails_to_start_does_not_run_the_script(engine, repo, paths, home, tmp_path, monkeypatch):
    iso = sbx.Isolation("bwrap", "/nonexistent/bwrap")
    monkeypatch.setattr(sbx, "detect", lambda: iso)
    sbx._started.clear()
    marker = tmp_path / "marker"
    row = run(engine, repo, paths, home, make(engine, f"touch {marker}"))
    assert row.last_result == "error" and "did not start" in row.last_output and "next:" in row.last_output
    assert not marker.exists()


# ---- the real thing, where this system has it ------------------------------------------------------------

REAL = sbx.check()
real = pytest.mark.skipif(not REAL.ok, reason=f"no fact check isolation on this system: {REAL.detail}")


@real
def test_git_log_and_git_grep_work_in_the_copy(engine, repo, paths, home):
    row = run(engine, repo, paths, home, make(engine, "git log --oneline | grep -q fact && git grep -q alpha -- fact.txt && echo OK",
                                                  expect_contains="OK"))
    assert row.last_result == "holds", row.last_output


@pytest.fixture
def private_home(tmp_path, monkeypatch):
    h = tmp_path / "userhome"
    h.mkdir()
    (h / "secret.txt").write_text("secret")
    monkeypatch.setenv("HOME", str(h))
    return h


@real
def test_the_script_cannot_read_the_home_folder_the_checkout_or_mifal_data(engine, repo, paths, home, private_home):
    (repo / ".mifal").mkdir(exist_ok=True)
    (repo / ".mifal" / "mifal.db").write_text("db")
    script = "\n".join(f"cat {p} >/dev/null 2>&1 && echo LEAK {p}" for p in (
        private_home / "secret.txt", repo / ".git" / "config", repo / ".mifal" / "mifal.db", repo / "fact.txt"))
    script += f"\nls {private_home} >/dev/null 2>&1 && echo LEAK LIST\necho DONE"
    row = run(engine, repo, paths, home, make(engine, script, expect_contains="DONE"))
    assert row.last_result == "holds", row.last_output
    assert "LEAK" not in row.last_output


@real
def test_the_script_cannot_connect_even_to_127_0_0_1(engine, repo, paths, home):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        script = f"(exec 3<>/dev/tcp/127.0.0.1/{port}) 2>/dev/null && echo LEAK; echo DONE"
        row = run(engine, repo, paths, home, make(engine, script, expect_contains="DONE"))
        server.settimeout(0)
        with pytest.raises(BlockingIOError):  # nothing connected
            server.accept()
    assert row.last_result == "holds" and "LEAK" not in row.last_output, row.last_output


@real
def test_the_script_writes_only_inside_its_copy(engine, repo, paths, home, tmp_path):
    outside = Path(repo) / "outside.txt"  # the owner's checkout: not in the sandbox (a /tmp path would be a private tmpfs there)
    script = f"echo x > {outside} 2>/dev/null && echo LEAK; echo y > inside.txt && echo WROTE; echo DONE"
    row = run(engine, repo, paths, home, make(engine, script, expect_contains="DONE"))
    # bwrap may let the write land in its private tmpfs (the parent dir exists there), so judge by the real disk
    assert row.last_result == "holds" and "WROTE" in row.last_output, row.last_output
    assert not outside.exists()
