"""`mifal publish`: the CLI against the real publish API (fake runtime), and the upload route (docs/publish.md)."""

from __future__ import annotations

import base64
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from api_helpers import R, ctx_of
from cli_helpers import runner
from test_merge_manager import merge_on  # noqa: F401  (fixture)
from test_publish import post, pub, source  # noqa: F401  (fixtures)
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import cli
from mifal import issue_client as ic
from mifal.cli import app
from mifal.publish_guard import MAX_FILE_BYTES


class ApiClient(ic.Client):
    """The CLI's client, answered by the test client instead of the network."""

    def __init__(self, http) -> None:
        super().__init__("http://testserver", "test")
        self.http = http
        self.calls: list[tuple[str, str]] = []

    def _send(self, method: str, url: str, body: Any) -> Any:
        path = url[len(self.base):]
        self.calls.append((method, path))
        r = self.http.request(method, path, json=body)
        if r.status_code >= 400:
            detail = r.json().get("detail", "")
            raise ic.ApiError(r.status_code, detail if isinstance(detail, str) else json.dumps(detail))
        return r.json()


@pytest.fixture
def api(live, monkeypatch) -> ApiClient:  # noqa: F811
    client = ApiClient(live)
    monkeypatch.setattr(cli, "_issue_client", lambda repo, url, home: client)
    return client


@pytest.fixture
def site(tmp_path: Path) -> Path:
    folder = tmp_path / "site"
    (folder / "css").mkdir(parents=True)
    (folder / "index.html").write_text("<h1>hi</h1>\n")
    (folder / "css" / "a.css").write_text("a{}\n")
    return folder


def records(live) -> list[Path]:
    root = ctx_of(live).project.mifal_dir / "runtime" / "publish"
    return sorted(root.glob("p*")) if root.is_dir() else []


def uploads(live) -> list[Path]:
    root = ctx_of(live).project.mifal_dir / "runtime" / "publish-upload"
    return sorted(root.iterdir()) if root.is_dir() else []


def test_publish_stages_the_files_and_prints_the_issue_and_target(pub, api, site):  # noqa: F811
    result = runner.invoke(app, ["publish", str(site), "--to", "demos/x", "--title", "My page"])
    assert result.exit_code == 0, result.output
    assert "Publishing #" in result.stdout and "public/demos/x/" in result.stdout
    (rec,) = records(pub)
    staged = {p.relative_to(rec / "files").as_posix() for p in (rec / "files").rglob("*") if p.is_file()}
    assert staged == {"index.html", "css/a.css"}
    assert uploads(pub) == []  # the temp folder is gone
    assert pub.get(f"{R}/publish").json()["publishes"][0]["target"] == "demos/x"


def test_publish_json_matches_its_schema(pub, api, site):  # noqa: F811
    result = runner.invoke(app, ["publish", "push", str(site), "--to", "demos/j", "--json"])
    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout)
    assert doc["schema"] == 1 and doc["ok"] is True and doc["target"] == "demos/j" and doc["dir"] == "public"
    assert doc["files"] == 2 and doc["bytes"] == len("<h1>hi</h1>\n") + len("a{}\n") and isinstance(doc["issue"], int)
    assert set(doc) == {"schema", "ok", "id", "issue", "target", "dir", "url", "files", "bytes"}


def test_list_shows_the_publish_and_rm_starts_an_unpublish(pub, api, site):  # noqa: F811
    assert runner.invoke(app, ["publish", str(site), "--to", "demos/l"]).exit_code == 0
    listed = runner.invoke(app, ["publish", "list", "--json"])
    doc = json.loads(listed.stdout)
    assert doc["schema"] == 1 and [p["target"] for p in doc["publishes"]] == ["demos/l"]
    assert set(doc["publishes"][0]) == {"id", "target", "issue", "state", "url", "remove", "created_at"}
    text = runner.invoke(app, ["publish", "list"]).stdout
    assert text.startswith("demos/l  ") and "#" in text
    # the first publish is still running: its target is busy, another is not
    busy = runner.invoke(app, ["publish", "rm", "demos/l", "--json"])
    assert busy.exit_code == 5
    assert json.loads(busy.stdout)["error"]["code"] == "refused"
    ok = runner.invoke(app, ["publish", "rm", "demos/other", "--json"])
    assert ok.exit_code == 0, ok.output
    doc = json.loads(ok.stdout)
    assert set(doc) == {"schema", "ok", "id", "issue", "target"} and doc["target"] == "demos/other"
    assert any(p["remove"] for p in pub.get(f"{R}/publish").json()["publishes"])


def test_dry_run_writes_nothing_and_calls_no_server(pub, api, site):  # noqa: F811
    for argv in (["publish", str(site), "--to", "demos/d", "--dry-run"], ["publish", "rm", "demos/d", "--dry-run"]):
        result = runner.invoke(app, argv)
        assert result.exit_code == 0 and "dry run: would" in result.stdout, result.output
    assert api.calls == [] and records(pub) == [] and uploads(pub) == []
    doc = json.loads(runner.invoke(app, ["publish", str(site), "--to", "demos/d", "--dry-run", "--json"]).stdout)
    assert doc["dry_run"] is True and doc["would"]


def test_zip_has_the_relative_paths_and_skips_symlinks_and_git(site, tmp_path, monkeypatch):
    (site / "link").symlink_to(site / "index.html")
    (site / ".git").mkdir()
    (site / ".git" / "HEAD").write_text("ref")
    out = tmp_path / "out" / "site.zip"
    monkeypatch.setattr(cli, "_issue_client", lambda *a: pytest.fail("--zip must not call the server"))
    result = runner.invoke(app, ["publish", str(site), "--zip", str(out), "--json"])
    assert result.exit_code == 0, result.output
    assert sorted(zipfile.ZipFile(out).namelist()) == ["css/a.css", "index.html"]
    doc = json.loads(result.stdout)
    assert set(doc) == {"schema", "ok", "zip", "files", "bytes"} and doc["files"] == 2
    assert "skipped link" in result.stderr


def test_download_mode_is_the_one_line_error_with_next(live, api, site):  # noqa: F811
    result = runner.invoke(app, ["publish", str(site), "--to", "demos/x"])  # no public/ on the base: download
    assert result.exit_code == 5
    line = result.stderr.strip().splitlines()[-1]
    assert line.startswith("error: ") and f"next: mifal publish {site} --zip out.zip" in line
    assert api.calls == [("GET", "/api/repos/test/publish/settings")]
    assert records(live) == []
    as_json = json.loads(runner.invoke(app, ["publish", str(site), "--to", "demos/x", "--json"]).stdout)
    assert as_json["error"]["code"] == "refused" and as_json["error"]["next"] == f"mifal publish {site} --zip out.zip"


def test_bad_usage_is_exit_2(api, site, tmp_path):
    for argv in (["publish", str(site), "--to", "../x"], ["publish", str(site)], ["publish", str(tmp_path / "nope"), "--to", "a"], ["publish", "rm", "a b"]):
        result = runner.invoke(app, argv)
        assert result.exit_code == 2 and "next:" in result.stderr, (argv, result.output)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert runner.invoke(app, ["publish", str(empty), "--to", "a"]).exit_code == 2


def test_a_file_over_the_cap_fails_before_any_upload(api, site):
    (site / "big.bin").write_bytes(b"\0" * (MAX_FILE_BYTES + 1))
    result = runner.invoke(app, ["publish", str(site), "--to", "a/b"])
    assert result.exit_code == 2 and "file limit" in result.stderr and "next:" in result.stderr
    assert api.calls == []


# -- the upload route ------------------------------------------------------------------------------------------


def upload(live, files: dict[str, bytes], target="demos/u"):
    body = {"target": target, "files": [{"path": p, "data_b64": base64.b64encode(d).decode()} for p, d in files.items()]}
    return live.post(f"{R}/publish/upload", json=body)


@pytest.mark.parametrize("path", ["../x", "/abs", "a//b", "a b", "a/./b"])
def test_the_upload_refuses_bad_paths(pub, path):  # noqa: F811
    assert upload(pub, {path: b"x"}).status_code == 422
    assert records(pub) == [] and uploads(pub) == []


def test_the_upload_refuses_duplicates_bad_base64_and_oversize(pub):  # noqa: F811
    body = {"target": "a/b", "files": [{"path": "x", "data_b64": "eA=="}, {"path": "x", "data_b64": "eA=="}]}
    assert pub.post(f"{R}/publish/upload", json=body).status_code == 422
    body = {"target": "a/b", "files": [{"path": "x", "data_b64": "!!"}]}
    assert pub.post(f"{R}/publish/upload", json=body).status_code == 422
    r = upload(pub, {"big": b"\0" * (MAX_FILE_BYTES + 1)})
    assert r.status_code == 422 and "file limit" in r.json()["detail"]
    assert pub.post(f"{R}/publish/upload", json={"target": "a/b", "files": []}).status_code == 422
    assert records(pub) == [] and uploads(pub) == []


def test_the_upload_temp_folder_is_removed_when_the_publish_is_refused(pub):  # noqa: F811
    assert upload(pub, {"i.html": b"x"}).status_code == 201
    assert upload(pub, {"i.html": b"x"}).status_code == 409  # the target is still publishing
    assert uploads(pub) == []


def test_the_upload_in_download_mode_is_409_and_leaves_nothing(live):  # noqa: F811
    assert upload(live, {"i.html": b"x"}).status_code == 409
    assert records(live) == [] and uploads(live) == []


def test_files_from_is_optional_only_to_unpublish(pub):  # noqa: F811
    assert pub.post(f"{R}/publish", json={"target": "a/b"}).status_code == 422
    assert pub.post(f"{R}/publish", json={"target": "a/b", "remove": True}).status_code == 201
