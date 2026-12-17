"""#1018: sandboxed folder browsing, mkdir and folder verdicts under the user's home (`/api/fs/browse|mkdir|verdict`)."""

from __future__ import annotations

import os
import subprocess

import pytest
from api_helpers import add_repo_dir, app_client, git_init, stub_factory

from mifal import home as home_mod
from mifal.schemas import GlobalSettings


@pytest.fixture
def uhome(tmp_path, monkeypatch):
    """A scratch user home (`~`); Path.home() follows $HOME."""
    h = (tmp_path / "uhome").resolve()
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    return h


@pytest.fixture
def api(project, web_dist, uhome):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        yield c


def _remote(path, slug):
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", f"https://github.com/{slug}.git"], check=True)


def _browse(api, path="", **q):
    return api.get("/api/fs/browse", params={"path": str(path), **q})


# -- browse (R39, R40, R48, R50) ---------------------------------------------------------------------


def test_browse_lists_folders_with_git_github_and_repo_id(api, uhome):
    dev = uhome / "dev"
    add_repo_dir(api, dev / "app", "app", github="acme/app")
    git_init(dev / "plain-git")
    (dev / "plain").mkdir()
    (dev / "a-file.txt").write_text("x")
    body = _browse(api, dev).json()
    assert body["path"] == str(dev) and body["display"] == "~/dev"
    names = [e["name"] for e in body["entries"]]
    assert names == ["app", "plain-git", "plain"]  # git first, then by name; files left out
    app = body["entries"][0]
    assert app == {
        "name": "app", "path": str(dev / "app"), "display": "~/dev/app", "is_git": True,
        "github": "acme/app", "repo_id": "app",
    }
    assert body["entries"][1]["github"] is None and body["entries"][1]["repo_id"] is None
    assert body["entries"][2]["is_git"] is False


def test_browse_breadcrumbs_parent_and_default_home(api, uhome):
    (uhome / "dev" / "x").mkdir(parents=True)
    body = _browse(api, uhome / "dev" / "x").json()
    assert [c["name"] for c in body["breadcrumbs"]] == ["~", "dev", "x"]
    assert body["breadcrumbs"][1]["path"] == str(uhome / "dev")
    assert body["parent"] == {"path": str(uhome / "dev"), "display": "~/dev"}
    top = _browse(api).json()  # empty path = home
    assert top["path"] == str(uhome) and top["display"] == "~" and top["parent"] is None
    assert [c["name"] for c in top["breadcrumbs"]] == ["~"]
    assert _browse(api, "~/dev").json()["path"] == str(uhome / "dev")


def test_browse_shortcuts_home_last_repo_and_repo_parents(api, uhome, project):
    add_repo_dir(api, uhome / "dev" / "app", "app")
    add_repo_dir(api, uhome / "work" / "svc", "svc")
    assert api.put("/api/last-repo", json={"id": "app"}).status_code == 204
    shortcuts = _browse(api).json()["shortcuts"]
    assert [(s["kind"], s["path"]) for s in shortcuts] == [
        ("home", str(uhome)), ("last_repo", str(uhome / "dev" / "app")),
        ("repo_parent", str(uhome / "dev")), ("repo_parent", str(uhome / "work")),
    ]
    assert str(project.root.parent) not in [s["path"] for s in shortcuts]  # the test repo lives outside ~


def test_browse_shortcut_for_last_parent_setting(api, uhome):
    (uhome / "ideas").mkdir()
    home_mod.remember_add_repo(api.app.state.hub.home, "orenk", "public", str(uhome / "ideas"))
    kinds = {s["kind"]: s for s in _browse(api).json()["shortcuts"]}
    assert kinds["last_parent"]["path"] == str(uhome / "ideas")


def test_hidden_folders_only_with_show_hidden(api, uhome):
    (uhome / ".cache").mkdir()
    (uhome / "visible").mkdir()
    assert [e["name"] for e in _browse(api).json()["entries"]] == ["visible"]
    assert _browse(api).json()["hidden_count"] == 1
    body = _browse(api, show_hidden="true").json()
    assert sorted(e["name"] for e in body["entries"]) == [".cache", "visible"]
    assert body["hidden_count"] == 0


def test_browse_missing_and_file_paths_are_404(api, uhome):
    (uhome / "f.txt").write_text("x")
    for p in (uhome / "nope", uhome / "f.txt"):
        r = _browse(api, p)
        assert r.status_code == 404 and r.json()["reason"] == "not_found"


# -- the sandbox (R46, R5) ---------------------------------------------------------------------------


def test_outside_home_is_403_after_resolving_symlinks(api, uhome, tmp_path):
    outside = tmp_path / "other"
    outside.mkdir()
    (uhome / "link").symlink_to(outside)
    (uhome / "inside").mkdir()
    attempts = [
        outside, "/", uhome / "inside" / ".." / ".." / "other", uhome / "link", uhome / "link" / "deeper",
        "~/../other",
    ]
    for p in attempts:
        r = _browse(api, p)
        assert r.status_code == 403, p
        assert r.json()["reason"] == "outside_home"
        assert str(uhome) not in r.text
        assert api.get("/api/fs/verdict", params={"path": str(p)}).status_code == 403
        assert api.post("/api/fs/mkdir", json={"parent": str(p), "name": "x"}).status_code == 403
    assert not (outside / "x").exists()


def test_symlink_out_of_home_is_not_listed_but_one_inside_is(api, uhome, tmp_path):
    outside = tmp_path / "other"
    outside.mkdir()
    (uhome / "real").mkdir()
    (uhome / "out").symlink_to(outside)
    (uhome / "alias").symlink_to(uhome / "real")
    names = [e["name"] for e in _browse(api).json()["entries"]]
    assert names == ["alias", "real"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_unreadable_folder_is_a_clean_403(api, uhome):
    locked = uhome / "locked-vault"
    locked.mkdir()
    locked.chmod(0)
    try:
        r = _browse(api, locked)
        assert r.status_code == 403 and r.json()["reason"] == "unreadable"
        assert str(uhome) not in r.text and "Permission denied" not in r.text and "Errno" not in r.text
        assert "~/locked-vault" in r.json()["detail"]
        v = api.get("/api/fs/verdict", params={"path": str(locked)})
        assert v.status_code == 403 and str(uhome) not in v.text
        m = api.post("/api/fs/mkdir", json={"parent": str(locked), "name": "x"})
        assert m.status_code == 403 and str(uhome) not in m.text
    finally:
        locked.chmod(0o755)


# -- mkdir (R47) -------------------------------------------------------------------------------------


def test_mkdir_creates_a_folder(api, uhome):
    r = api.post("/api/fs/mkdir", json={"parent": "~", "name": "new-idea"})
    assert r.status_code == 201
    assert r.json() == {"path": str(uhome / "new-idea"), "display": "~/new-idea"}
    assert (uhome / "new-idea").is_dir()


def test_mkdir_existing_name_is_409_and_never_overwrites(api, uhome, tmp_path):
    (uhome / "dir").mkdir()
    (uhome / "dir" / "keep.txt").write_text("keep")
    (uhome / "file").write_text("content")
    (uhome / "link").symlink_to(tmp_path)
    for name in ("dir", "file", "link"):
        r = api.post("/api/fs/mkdir", json={"parent": str(uhome), "name": name})
        assert r.status_code == 409 and r.json()["reason"] == "exists", name
    assert (uhome / "dir" / "keep.txt").read_text() == "keep"
    assert (uhome / "file").read_text() == "content"
    assert (uhome / "link").is_symlink() and os.listdir(tmp_path) != []


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\\b", "x" * 256, "a\x00b", " lead", "trail "])
def test_mkdir_bad_names_are_422(api, uhome, name):
    r = api.post("/api/fs/mkdir", json={"parent": str(uhome), "name": name})
    assert r.status_code == 422 and r.json()["reason"] == "bad_name"
    assert os.listdir(uhome) == []


def test_mkdir_other_os_errors_are_not_bad_name(api, uhome, monkeypatch):
    import errno

    def boom(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "mkdir", boom)
    r = api.post("/api/fs/mkdir", json={"parent": str(uhome), "name": "x"})
    assert r.status_code == 403 and r.json()["reason"] == "write_failed"
    assert str(uhome) not in r.text and "space" not in r.text


def test_mkdir_name_too_long_for_the_filesystem_is_bad_name(api, uhome, monkeypatch):
    import errno

    def boom(*a, **k):
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    monkeypatch.setattr(os, "mkdir", boom)
    r = api.post("/api/fs/mkdir", json={"parent": str(uhome), "name": "x"})
    assert r.status_code == 422 and r.json()["reason"] == "bad_name"


def test_mkdir_missing_parent_is_404(api, uhome):
    r = api.post("/api/fs/mkdir", json={"parent": str(uhome / "nope"), "name": "x"})
    assert r.status_code == 404
    assert not (uhome / "nope").exists()


# -- verdict (R41) -----------------------------------------------------------------------------------


def _verdict(api, path):
    r = api.get("/api/fs/verdict", params={"path": str(path)})
    assert r.status_code == 200, r.text
    return r.json()


def test_verdict_ready_git_repo_with_github_remote(api, uhome):
    git_init(uhome / "app")
    _remote(uhome / "app", "acme/app")
    v = _verdict(api, uhome / "app")
    assert v["verdict"] == "ready" and v["github"] == "acme/app" and v["is_git"] is True


def test_verdict_git_without_remote(api, uhome):
    git_init(uhome / "local")
    assert _verdict(api, uhome / "local")["verdict"] == "git_no_remote"


def test_verdict_empty_missing_and_ds_store_only(api, uhome):
    (uhome / "e").mkdir()
    (uhome / "d").mkdir()
    (uhome / "d" / ".DS_Store").write_text("")
    assert _verdict(api, uhome / "e")["verdict"] == "empty"
    assert _verdict(api, uhome / "d")["verdict"] == "empty"
    assert _verdict(api, uhome / "new-idea")["verdict"] == "empty"  # not created yet
    assert api.get("/api/fs/verdict", params={"path": str(uhome / "a" / "b")}).status_code == 404


def test_verdict_files_no_git(api, uhome):
    (uhome / "notes").mkdir()
    (uhome / "notes" / "a.txt").write_text("x")
    assert _verdict(api, uhome / "notes")["verdict"] == "files_no_git"


def test_verdict_inside_repo_names_the_top_folder(api, uhome):
    git_init(uhome / "app")
    (uhome / "app" / "src").mkdir()
    v = _verdict(api, uhome / "app" / "src")
    assert v["verdict"] == "inside_repo"
    assert v["top"] == {"path": str(uhome / "app"), "display": "~/app"}


def test_verdict_added_names_the_repo(api, uhome):
    add_repo_dir(api, uhome / "app", "app", github="acme/app")
    v = _verdict(api, uhome / "app")
    assert v["verdict"] == "added" and v["repo_id"] == "app" and v["github"] == "acme/app"
    assert v["repo_name"]


# -- settings (R45, R58) -----------------------------------------------------------------------------


def test_add_repo_settings_default_and_round_trip(api):
    s = api.get("/api/settings").json()
    assert (s["add_repo_owner"], s["add_repo_visibility"], s["add_repo_parent"]) == ("", "private", "")
    s.update(add_repo_owner="orenk", add_repo_visibility="public", add_repo_parent="~/dev")
    assert api.put("/api/settings", json=s).status_code == 200
    got = api.get("/api/settings").json()
    assert (got["add_repo_owner"], got["add_repo_visibility"], got["add_repo_parent"]) == ("orenk", "public", "~/dev")
    s["add_repo_visibility"] = "secret"
    assert api.put("/api/settings", json=s).status_code == 422


def test_old_stored_settings_load_with_defaults():
    old = GlobalSettings().model_dump()
    for k in ("add_repo_owner", "add_repo_visibility", "add_repo_parent"):
        old.pop(k)
    loaded = GlobalSettings.model_validate(old)
    assert loaded.add_repo_owner == "" and loaded.add_repo_visibility == "private" and loaded.add_repo_parent == ""


def test_remember_add_repo_persists_and_keeps_other_settings(api):
    home = api.app.state.hub.home
    home_mod.save_global_settings(home, GlobalSettings(poll_interval_s=77))
    home_mod.remember_add_repo(home, "orenk", "public", "~/dev")
    got = home_mod.load_global_settings(home)
    assert (got.add_repo_owner, got.add_repo_visibility, got.add_repo_parent) == ("orenk", "public", "~/dev")
    assert got.poll_interval_s == 77
