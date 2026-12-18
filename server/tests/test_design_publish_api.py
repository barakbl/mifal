"""Publishing a design's demo version: the ZIP, the site publish, the list and Unpublish (harness with fakes)."""

from __future__ import annotations

import io
import zipfile

import pytest
from api_helpers import R, ctx_of, step, write_run
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import fake, merge_on  # noqa: F401  (fixtures)
from test_publish import pub  # noqa: F401  (fixture)

from mifal import design_package as dp
from mifal import publish as pubmod
from mifal.runtime.design_state import ensure_design_dirs
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import StepReview

N = 900
REF = "900-saved-filters"
BASE = f"{R}/issues/{N}/design"
PAGE = '<!doctype html><html><head></head><body><script src="/api/design-kit/kit.js"></script></body></html>'


@pytest.fixture
def studio(monkeypatch):
    """The review files are another ticket's: stand-ins where the package looks, so the tests read the same package."""
    real = dp.seed_text
    stand_in = {"review.js": "/* review */\n", "review.css": "/* review */\n"}
    monkeypatch.setattr(dp, "seed_text", lambda name: stand_in.get(name, real(name)))


def design(live) -> None:  # noqa: F811
    project, engine = ctx_of(live).project, ctx_of(live).engine
    waiting = step(2, "n_studio", "Design studio", "studio", "waiting", review=StepReview(kind="studio"))
    write_run(project, engine, str(N), 1, status="waiting", steps=[step(1, "n_start", "Start", "start"), waiting])
    folder = RuntimePaths(project).design_dir(str(N), 1)
    ensure_design_dirs(folder)
    (folder / "brief.md").write_text("# Saved filters\n", encoding="utf-8")
    v3 = folder / "options" / "a" / "v3"
    v3.mkdir(parents=True)
    (v3 / "index.html").write_text(PAGE, encoding="utf-8")


@pytest.fixture
def zipped(live, studio):  # noqa: F811
    design(live)
    return live


@pytest.fixture
def site(pub, studio):  # noqa: F811
    design(pub)
    return pub


def staged(live, publish_id: str) -> set[str]:  # noqa: F811
    folder = pubmod.root_of(ctx_of(live).project) / publish_id / pubmod.FILES_DIR
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def finish(live, *ids: str, final: str = "live") -> None:  # noqa: F811
    """What the merge line does when the PR merged: the end state of the records."""
    project = ctx_of(live).project
    for rec in pubmod.records(project):
        if rec.id in ids:
            rec.final = final
            pubmod.save(project, rec)


def test_the_zip_is_the_package_and_is_named_after_the_design(zipped):
    r = zipped.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "zip"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == f'attachment; filename="{REF}-a-v3.zip"'
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(z.namelist())
    assert {"index.html", "mifal-kit/kit.js", "mifal-kit/icons.js", "mifal-kit/mifal-demo.js",
            "mifal-kit/review.js", "mifal-kit/review.css"} <= names
    assert "./mifal-kit/kit.js" in z.read("index.html").decode()
    assert '"slug": "900-saved-filters"' in z.read("mifal-kit/mifal-demo.js").decode()
    assert not any("pin.js" in n for n in names)


def test_the_zip_works_in_download_mode_and_accepts_v3(zipped):
    assert zipped.post(f"{BASE}/publish", json={"option": "a", "version": "v3", "mode": "zip"}).status_code == 200


@pytest.mark.parametrize("option,version", [("a", "9"), ("z", "3"), ("a", "x"), ("A/..", "3")])
def test_a_version_that_is_not_built_is_404(zipped, option, version):
    for mode in ("zip", "site"):
        assert zipped.post(f"{BASE}/publish", json={"option": option, "version": version, "mode": mode}).status_code == 404


def test_a_site_publish_in_download_mode_is_409_with_the_reason(zipped):
    r = zipped.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"})
    assert r.status_code == 409 and "public/" in r.json()["detail"] and "ZIP" in r.json()["detail"]
    assert pubmod.records(ctx_of(zipped).project) == []


def test_a_site_publish_starts_the_version_publish_and_the_index_publish(site):
    r = site.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["target"] == f"demos/{REF}/a/3" and body["id"].startswith("p")
    recs = {rec.target: rec for rec in pubmod.records(ctx_of(site).project)}
    assert set(recs) == {f"demos/{REF}/a/3", f"demos/{REF}"}
    assert not recs[f"demos/{REF}/a/3"].remove and not recs[f"demos/{REF}/a/3"].merge
    assert recs[f"demos/{REF}"].merge
    assert {"index.html", "mifal-kit/kit.js", "mifal-kit/mifal-demo.js"} <= staged(site, body["id"])
    assert staged(site, recs[f"demos/{REF}"].id) == {"index.html", "a/index.html"}
    assert 'href="a/3/"' in (pubmod.root_of(ctx_of(site).project) / recs[f"demos/{REF}"].id / "files" / "index.html").read_text()
    listed = site.get(f"{BASE}/published").json()["published"]
    assert [(p["option"], p["version"], p["state"], p["publish_id"]) for p in listed] == [("a", "3", "publishing", body["id"])]


def test_publishing_a_version_that_is_being_published_is_409(site):
    assert site.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"}).status_code == 201
    assert site.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"}).status_code == 409


def test_the_list_is_empty_before_a_publish(site):
    assert site.get(f"{BASE}/published").json() == {"published": [], "folder_url": None}


def test_unpublish_removes_the_version_and_regenerates_both_index_pages(site):
    made = site.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"}).json()
    ids = [r.id for r in pubmod.records(ctx_of(site).project)]
    finish(site, *ids)
    listed = site.get(f"{BASE}/published").json()["published"]
    assert [(p["version"], p["state"]) for p in listed] == [("3", "live")]
    r = site.delete(f"{BASE}/published/a/3")
    assert r.status_code == 202, r.text
    removed_id, index_id = r.json()["ids"]
    recs = {rec.id: rec for rec in pubmod.records(ctx_of(site).project)}
    assert recs[removed_id].remove and recs[removed_id].target == f"demos/{REF}/a/3" and removed_id != made["id"]
    assert recs[index_id].merge and recs[index_id].target == f"demos/{REF}"
    folder = pubmod.root_of(ctx_of(site).project) / index_id / "files"
    assert "a/3/" not in (folder / "index.html").read_text() and "No demo is published" in (folder / "index.html").read_text()
    assert "No version is published" in (folder / "a" / "index.html").read_text()
    again = site.get(f"{BASE}/published").json()["published"]
    assert [(p["version"], p["removing"]) for p in again] == [("3", True)]
    finish(site, removed_id, index_id, final="removed")
    assert site.get(f"{BASE}/published").json() == {"published": [], "folder_url": None}


def test_the_index_pages_keep_the_other_versions(site):
    folder = RuntimePaths(ctx_of(site).project).design_dir(str(N), 1) / "options" / "a"
    (folder / "v4").mkdir()
    (folder / "v4" / "index.html").write_text(PAGE, encoding="utf-8")
    for v in ("3", "4"):
        assert site.post(f"{BASE}/publish", json={"option": "a", "version": v, "mode": "site"}).status_code == 201
        finish(site, *[r.id for r in pubmod.records(ctx_of(site).project)])
    r = site.delete(f"{BASE}/published/a/3")
    assert r.status_code == 202, r.text
    index_id = r.json()["ids"][1]
    page = (pubmod.root_of(ctx_of(site).project) / index_id / "files" / "a" / "index.html").read_text()
    assert 'url=4/' in page and 'href="3/"' not in page


def test_unpublishing_a_version_that_is_not_published_is_404(site):
    assert site.delete(f"{BASE}/published/a/3").status_code == 404
    assert site.delete(f"{BASE}/published/a/x").status_code == 404


def test_a_failed_publish_is_listed_with_its_reason(site):
    made = site.post(f"{BASE}/publish", json={"option": "a", "version": "3", "mode": "site"}).json()
    project = ctx_of(site).project
    stages = project.mifal_dir / "runtime" / str(made["issue"]) / "merge" / "stages"
    stages.mkdir(parents=True)
    (stages / "1.json").write_text('{"status": "failed", "detail": "The change touches x"}')
    listed = site.get(f"{BASE}/published").json()["published"]
    assert listed[0]["state"] == "failed" and listed[0]["error"] == "The change touches x"


def test_a_merge_publish_adds_its_files_and_keeps_what_the_folder_holds(tmp_path):
    """The index pages go into `demos/<ref>/` next to the version folders other publishes own."""
    import subprocess

    wt = tmp_path / "wt"
    (wt / "public" / "demos" / REF / "a" / "3").mkdir(parents=True)
    (wt / "public" / "demos" / REF / "a" / "3" / "index.html").write_text("v3")
    for cmd in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"]):
        subprocess.run(["git", "-C", str(wt), *cmd], check=True, capture_output=True)
    root = tmp_path / "project"
    rec = pubmod.PublishRecord(id="pmerge", target=f"demos/{REF}", dir="public", base="main", title="Update the index pages", merge=True,
                               issue=77, created_at="2026-12-18T00:00:00Z")
    folder = root / ".mifal" / "runtime" / "publish" / rec.id
    (folder / "files" / "a").mkdir(parents=True)
    (folder / "files" / "index.html").write_text("design index")
    (folder / "files" / "a" / "index.html").write_text("option index")
    (folder / pubmod.RECORD_FILE).write_text(rec.model_dump_json())
    pubmod.stage(root, "77", wt)
    base = wt / "public" / "demos" / REF
    assert (base / "a" / "3" / "index.html").read_text() == "v3"
    assert (base / "index.html").read_text() == "design index" and (base / "a" / "index.html").read_text() == "option index"
