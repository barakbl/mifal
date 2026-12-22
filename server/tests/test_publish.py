"""The publish workflow through the API (docs/publish.md): fake GitHub, real checks, the live runtime and merge line."""

from __future__ import annotations

import io
import subprocess
import zipfile
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import eventually, fake, merge_on, state_of, wait_for_stages  # noqa: F401  (fixtures)

from mifal import merge_manager


pytestmark = pytest.mark.engine("scheduler")  # the scheduler starts the publish run


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def pub(live, merge_on):  # noqa: F811
    """`live` with a `public/` folder on origin/main (so the effective mode is `site`) and the merge manager on."""
    root = ctx_of(live).project.root
    (root / "public").mkdir(exist_ok=True)
    (root / "public" / "index.html").write_text("<h1>home</h1>\n")
    git(root, "add", "-f", "public")
    git(root, "commit", "-q", "-m", "a public folder")
    git(root, "push", "-q", "origin", "main")
    return live


def source(live, name: str = "src1", files: dict[str, str] | None = None) -> Path:
    folder = ctx_of(live).project.mifal_dir / "runtime" / "sources" / name
    for rel, text in (files or {"index.html": "<p>demo</p>\n", "s/shot.css": "a{}\n"}).items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    return folder


def post(live, target="demos/a/3", folder: Path | None = None, **kw):
    return live.post(f"{R}/publish", json={"target": target, "files_from": str(folder or source(live)), **kw})


def stage_records(live) -> dict:
    return merge_manager.stage_records(ctx_of(live).engine)


def pr_of(live, n: int):
    return next((p for p in fake(live).list_prs(state="all") if p.head == f"mifal/issue-{n}"), None)


def wait_run(live, n: int) -> None:
    eventually(lambda: any(r["status"] == "succeeded" for r in live.get(f"{R}/runs?ticket={n}").json()),
               seen=lambda: live.get(f"{R}/runs?ticket={n}").json())


def press_merge(live, n: int) -> None:
    """The merge line's tick, pressed by hand: its own tick runs about once a minute. Waits for the run, then the stage."""
    wait_run(live, n)
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    fake(live).set_head_sha(pr_of(live, n).number, git(root, "rev-parse", f"origin/mifal/issue-{n}"))  # the fake has no real shas
    r = live.post(f"{R}/workflows/publish/merge", json={"number": n})
    assert r.status_code == 200, r.text
    wait_for_stages(live)


def test_the_issue_is_claimed_for_the_publish_board_and_queued_with_no_board_move(pub):
    r = post(pub)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["target"] == "demos/a/3" and body["id"].startswith("p") and body["url"] is None
    labels = fake(pub).labels_of(body["issue"])
    assert "mifal:wf:publish" in labels
    issue = fake(pub).get_issue(body["issue"])
    assert issue.title == "Publish demos/a/3" and f"<!-- mifal:publish {body['id']} -->" in issue.body
    board = pub.get(f"{R}/workflows/publish/board").json()
    card = next(c for c in board["cards"] if c["number"] == body["issue"])
    assert card["column"] != "backlog" and card["column"] != "triage"
    triage = pub.get(f"{R}/triage").json()
    assert body["issue"] not in [t["number"] for t in triage.get("tickets", triage.get("issues", []))]


def land(live, n: int) -> None:
    """The fake GitHub merges in its own state only: put the PR's commit on origin/main like the real merge would."""
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    git(root, "push", "-q", "origin", f"origin/mifal/issue-{n}:refs/heads/main")
    git(root, "fetch", "-q", "origin")


def publish_and_merge(live, **kw) -> int:
    n = post(live, **kw).json()["issue"]
    press_merge(live, n)
    eventually(lambda: state_of(live, pr_of(live, n).number) == "merged",
               seen=lambda: (state_of(live, pr_of(live, n).number), stage_records(live)))
    return n


def test_a_publish_with_files_only_under_its_target_reaches_live_and_merges_with_no_review(pub):
    n = publish_and_merge(pub)
    root = ctx_of(pub).project.root
    assert git(root, "show", f"origin/mifal/issue-{n}:public/demos/a/3/s/shot.css") == "a{}"
    assert git(root, "diff", "--name-only", f"origin/main...origin/mifal/issue-{n}").splitlines() == [
        "public/demos/a/3/index.html", "public/demos/a/3/s/shot.css"]
    assert merge_manager.review_marks(ctx_of(pub).engine).get(n) is None  # merged with no review mark
    listed = pub.get(f"{R}/publish").json()["publishes"]
    assert [(p["target"], p["issue"], p["state"]) for p in listed] == [("demos/a/3", n, "live")]


def test_an_unpublish_removes_exactly_the_target_folder(pub):
    land(pub, publish_and_merge(pub))
    land(pub, publish_and_merge(pub, target="demos/a/4", folder=source(pub, "src2")))
    n = publish_and_merge(pub, remove=True, folder=source(pub, "src3"))
    assert fake(pub).get_issue(n).title == "Unpublish demos/a/3"
    root = ctx_of(pub).project.root
    assert git(root, "diff", "--name-status", f"origin/main...origin/mifal/issue-{n}").splitlines() == [
        "D\tpublic/demos/a/3/index.html", "D\tpublic/demos/a/3/s/shot.css"]
    states = {p["target"]: p["state"] for p in pub.get(f"{R}/publish").json()["publishes"] if p["issue"] == n}
    assert states == {"demos/a/3": "removed"}
    land(pub, n)
    tree = git(root, "ls-tree", "-r", "--name-only", "origin/main", "public").splitlines()
    assert sorted(tree) == ["public/demos/a/4/index.html", "public/demos/a/4/s/shot.css", "public/index.html"]


def test_a_second_request_for_an_active_target_is_409(pub):
    assert post(pub).status_code == 201
    r = post(pub)
    assert r.status_code == 409 and "demos/a/3" in r.json()["detail"]
    assert post(pub, target="demos/other", folder=source(pub, "src2")).status_code == 201


@pytest.mark.parametrize("target", ["../x", "a/../b", "/abs", "a\\b", "a//b", "a/./b", "", "a b", "a/"])
def test_a_bad_target_is_422(pub, target):
    assert post(pub, target=target).status_code == 422


def test_files_from_outside_the_runtime_folder_is_422(pub, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "index.html").write_text("x")
    assert post(pub, folder=outside).status_code == 422
    assert post(pub, folder=ctx_of(pub).project.mifal_dir / "runtime" / "missing").status_code == 422
    assert pub.post(f"{R}/publish/zip", json={"files_from": str(outside), "name": "x"}).status_code == 422
    assert pub.post(f"{R}/publish", json={"target": "a/b", "files_from": "relative/dir"}).status_code == 422


def test_the_effective_mode_is_download_when_the_folder_is_missing_on_the_base(live):
    view = live.get(f"{R}/publish/settings").json()
    assert view["effective_mode"] == "download" and "public/" in view["reason"] and "main" in view["reason"]
    assert view["settings"] == {"mode": "site", "dir": "public", "base_url": None}
    r = post(live)
    assert r.status_code == 409 and "zip" in r.json()["detail"]


def test_the_effective_mode_is_site_with_the_folder_and_download_when_the_setting_says_so(pub):
    view = pub.get(f"{R}/publish/settings").json()
    assert view["effective_mode"] == "site" and view["reason"] is None
    settings = pub.get(f"{R}/settings").json()
    saved = {**settings["overrides"], "publish": {"mode": "download", "dir": "public", "base_url": "https://x.github.io/y/"}}
    assert pub.put(f"{R}/settings", json=saved).status_code == 200, "the settings page saves the publish section"
    view = pub.get(f"{R}/publish/settings").json()
    assert view["effective_mode"] == "download" and "download" in view["reason"]
    assert view["settings"]["base_url"] == "https://x.github.io/y/"


def test_the_url_is_the_base_url_and_the_target(pub):
    settings = pub.get(f"{R}/settings").json()
    saved = {**settings["overrides"], "publish": {"mode": "site", "dir": "public", "base_url": "https://x.github.io/y"}}
    assert pub.put(f"{R}/settings", json=saved).status_code == 200
    assert post(pub).json()["url"] == "https://x.github.io/y/demos/a/3/"


def test_the_zip_returns_the_files_with_their_relative_paths(live):
    r = live.post(f"{R}/publish/zip", json={"files_from": str(source(live)), "name": "demo"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="demo.zip"' in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["index.html", "s/shot.css"]
    assert z.read("s/shot.css") == b"a{}\n"


def test_the_zip_leaves_symlinks_out(live):
    folder = source(live, "withlink")
    (folder / "link.txt").symlink_to("/etc/hosts")
    z = zipfile.ZipFile(io.BytesIO(live.post(f"{R}/publish/zip", json={"files_from": str(folder), "name": "d"}).content))
    assert "link.txt" not in z.namelist()


def test_a_publish_the_guard_refuses_is_never_merged(pub):
    folder = source(pub, "bad", {"index.html": "<p>x</p>", "run.sh": "echo hi"})
    n = post(pub, folder=folder).json()["issue"]
    eventually(lambda: pub.get(f"{R}/publish").json()["publishes"][0]["state"] == "failed",
               seen=lambda: [(s["node_name"], s["status"], s.get("failure_category"), s.get("summary"), s.get("error")) for s in pub.get(f"{R}/runs/{n}/1").json()["record"]["steps"]])
    assert not any(p.state == "merged" for p in fake(pub).list_prs(state="all"))
    run = pub.get(f"{R}/runs/{n}/1").json()["record"]
    guard = next(s for s in run["steps"] if s["node_name"] == "Path guard")
    assert guard["status"] == "failed" and "extension" in (guard["error"] or {}).get("message", "") + str(guard)
    root = ctx_of(pub).project.root
    git(root, "fetch", "-q", "origin")
    assert "run.sh" not in git(root, "ls-tree", "-r", "--name-only", "origin/main")


def hand_edit(live, n: int, tmp_path: Path, files: dict[str, str]) -> None:
    """Someone pushes a commit to the PR's branch on GitHub."""
    root = ctx_of(live).project.root
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", git(root, "remote", "get-url", "origin"), str(clone)], check=True, capture_output=True)
    git(clone, "checkout", "-q", f"mifal/issue-{n}")
    for rel, text in files.items():
        (clone / rel).parent.mkdir(parents=True, exist_ok=True)
        (clone / rel).write_text(text)
    git(clone, "add", "-A")
    git(clone, "-c", "user.email=t@example.com", "-c", "user.name=T", "commit", "-q", "-m", "by hand")
    git(clone, "push", "-q", "origin", f"mifal/issue-{n}")


def test_the_merge_stage_runs_the_guard_again_and_refuses_a_head_outside_the_target(pub, tmp_path):
    n = post(pub).json()["issue"]
    wait_run(pub, n)
    hand_edit(pub, n, tmp_path, {"public/evil.html": "<p>not mine</p>"})
    press_merge(pub, n)
    stage = stage_records(pub)[n]
    assert stage["status"] == "failed" and "path guard refuses" in stage["detail"] and "public/evil.html" in stage["detail"]
    assert state_of(pub, pr_of(pub, n).number) == "open"


def test_a_rebase_conflict_fails_the_stage_because_there_is_no_coder(pub):
    n = post(pub).json()["issue"]
    wait_run(pub, n)
    root = ctx_of(pub).project.root
    (root / "public" / "demos" / "a" / "3").mkdir(parents=True)
    (root / "public" / "demos" / "a" / "3" / "index.html").write_text("<p>someone else</p>\n")
    git(root, "add", "-f", "public")
    git(root, "commit", "-q", "-m", "main moved in the same file")
    git(root, "push", "-q", "origin", "main")
    pr = pr_of(pub, n).number
    with fake(pub)._mutate() as s:
        s.conflicts.append(pr)
    press_merge(pub, n)
    stage = stage_records(pub)[n]
    assert stage["status"] == "failed" and stage["category"] == "conflict" and "no Coder" in stage["detail"]
    assert state_of(pub, pr_of(pub, n).number) == "open"


# ---- chat reports -----------------------------------------------------------------------------------------------


@pytest.fixture
def day(monkeypatch):
    """A fixed date for the report folder: no wall clock."""
    monkeypatch.setattr("mifal.api.publish_routes._today", lambda: "2026-12-18")


def report(live, title="Weekly findings", markdown="# Heading\n\nSome **text**.\n", **kw):
    return live.post(f"{R}/publish/report", json={"title": title, "markdown": markdown, **kw})


def test_a_report_publish_starts_the_publish_workflow_with_the_report_target(pub, day):
    r = report(pub, publish=True)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["target"] == "reports/2026-12-18-weekly-findings"
    from mifal import publish as p

    recs = p.records(ctx_of(pub).project)
    assert [x.target for x in recs] == [body["target"]] and recs[0].issue == body["issue"]
    files = sorted(f.relative_to(p.root_of(ctx_of(pub).project) / recs[0].id / p.FILES_DIR).as_posix()
                   for f in (p.root_of(ctx_of(pub).project) / recs[0].id / p.FILES_DIR).rglob("*") if f.is_file())
    assert files == ["index.html"]


def test_a_second_same_day_report_with_the_same_title_gets_a_suffix(pub, day):
    assert report(pub, publish=True).json()["target"] == "reports/2026-12-18-weekly-findings"
    assert report(pub, publish=True).json()["target"] == "reports/2026-12-18-weekly-findings-2"
    assert report(pub, publish=True).json()["target"] == "reports/2026-12-18-weekly-findings-3"


def test_a_report_publish_in_download_mode_is_409(live, day):
    r = report(live, publish=True)
    assert r.status_code == 409 and "Download HTML" in r.json()["detail"]


def test_download_html_returns_the_one_file_in_either_mode(live, day):
    r = report(live, title="Q&A: what <now>?")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert 'filename="q-a-what-now.html"' in r.headers["content-disposition"]
    assert "<h1>Q&amp;A: what &lt;now&gt;?</h1>" in r.text and "2026-12-18" in r.text and "Made with mifal" in r.text
