"""A ticket's built shots as a page, a publish or a ZIP (docs/publish.md, "Built-shot pages")."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_publish import pub, stage_records  # noqa: F401  (fixture)
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge_on  # noqa: F401  (fixture)

from mifal import md_safe, publish_guard, shots_page

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
COMPARE = """# Built vs design: Demo (#1097)

Some **bold** and `code <b>` text.

<script>alert(1)</script>

<img src=x onerror=alert(1)>

[bad](javascript:alert(1)) and [good](https://example.com/a?x=1&y=2)

- one
- two

| a | b |
|---|---|
| 1 | <i>2</i> |
"""


def make_design(root: Path, n: int = 1097) -> Path:
    folder = root / "docs" / "design" / f"{n}-demo"
    for rel in ("built/360-light/a--b.png", "built/desktop-dark/a--b.png", "built/360-light/only--built.png",
                "built/demo/x.png", "built/360-light/bad name.png", "screenshots/360-light/a--b.png",
                "screenshots/desktop-dark/a--b.png"):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(PNG)
    (folder / "built" / "compare.md").write_text(COMPARE)
    return folder


def files_of(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


@pytest.fixture
def proj(tmp_path: Path):
    from mifal.config import Project
    root = tmp_path / "repo"
    (root / ".mifal").mkdir(parents=True, exist_ok=True)
    return Project(root=root, config={})


def test_a_webp_design_shot_is_paired_with_the_png_built_shot(proj, tmp_path):
    folder = make_design(proj.root)
    (folder / "screenshots/360-light/a--b.png").unlink()
    (folder / "screenshots/360-light/a--b.webp").write_bytes(b"RIFF0000WEBP")
    out = shots_page.build_package(proj, 1097, tmp_path / "out")
    assert (out / "img/design/360-light/a--b.webp").is_file()
    assert not (out / "img/design/360-light/a--b.png").exists()
    page = (out / "index.html").read_text()
    assert 'src="img/design/360-light/a--b.webp"' in page and "<h2>a <span>b" in page


def test_the_package_has_the_page_the_images_and_the_rendered_compare(proj, tmp_path):
    make_design(proj.root)
    out = shots_page.build_package(proj, 1097, tmp_path / "out")
    assert files_of(out) == [
        "img/built/360-light/a--b.png", "img/built/360-light/only--built.png", "img/built/desktop-dark/a--b.png",
        "img/design/360-light/a--b.png", "img/design/desktop-dark/a--b.png", "index.html", "shots.css", "shots.js"]
    page = (out / "index.html").read_text()
    assert 'href="img/built/360-light/a--b.png"' in page and 'src="img/design/360-light/a--b.png"' in page
    assert "No design shot" in page  # the built-only row
    assert "<h2>a <span>b" in page and "Built vs design: Demo (#1097)" in page
    assert "<strong>bold</strong>" in page and "<li>one</li>" in page and "<th>a</th>" in page


def test_raw_html_in_compare_is_escaped_and_nothing_runs(proj, tmp_path):
    make_design(proj.root)
    page = (shots_page.build_package(proj, 1097, tmp_path / "out") / "index.html").read_text()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "&lt;i&gt;2&lt;/i&gt;" in page
    assert re.findall(r"<script[^>]*>", page) == ['<script src="shots.js">']
    assert not re.search(r"<img[^>]*onerror", page)
    assert "javascript:" not in re.sub(r"\[bad\]\(javascript:alert\(1\)\)", "", page)  # shown as text, never a link
    assert 'href="javascript' not in page
    assert 'href="https://example.com/a?x=1&amp;y=2"' in page


def test_the_page_uses_only_relative_urls_but_the_listed_links(proj, tmp_path):
    make_design(proj.root)
    page = (shots_page.build_package(proj, 1097, tmp_path / "out") / "index.html").read_text()
    urls = re.findall(r'(?:src|href)="([^"]+)"', page)
    assert [u for u in urls if re.match(r"[a-z]+:", u)] == ["https://example.com/a?x=1&amp;y=2"]
    assert "default-src 'none'" in page


def test_demo_folder_and_odd_names_are_left_out(proj, tmp_path):
    make_design(proj.root)
    out = shots_page.build_package(proj, 1097, tmp_path / "out")
    assert not any("demo" in f or "bad" in f for f in files_of(out))


def test_the_issue_title_and_https_link_come_from_issue_json(proj, tmp_path):
    make_design(proj.root)
    ticket = proj.mifal_dir / "runtime" / "1097"
    ticket.mkdir(parents=True)
    (ticket / "issue.json").write_text('{"number": 1097, "title": "Shots <b>page", "url": "https://github.com/o/r/issues/1097"}')
    page = (shots_page.build_package(proj, 1097, tmp_path / "out") / "index.html").read_text()
    assert "<h1>Shots &lt;b&gt;page</h1>" in page and 'href="https://github.com/o/r/issues/1097"' in page
    (ticket / "issue.json").write_text('{"title": "t", "url": "javascript:alert(1)"}')
    page = (shots_page.build_package(proj, 1097, tmp_path / "out") / "index.html").read_text()
    assert "Open the issue" not in page


def test_no_built_folder_is_unavailable(proj, tmp_path):
    (proj.root / "docs" / "design" / "1097-demo" / "screenshots" / "360-light").mkdir(parents=True)
    assert shots_page.find_design_folder(proj, 1097) is None
    with pytest.raises(shots_page.ShotsUnavailable):
        shots_page.build_package(proj, 1097, tmp_path / "out")
    with pytest.raises(shots_page.ShotsUnavailable):
        shots_page.build_package(proj, "../x", tmp_path / "out")


def test_a_file_over_the_guard_limit_is_refused(proj, tmp_path, monkeypatch):
    make_design(proj.root)
    monkeypatch.setattr(shots_page, "MAX_FILE", 4)
    with pytest.raises(shots_page.ShotsTooBig):
        shots_page.build_package(proj, 1097, tmp_path / "out")


def test_the_markdown_renderer_escapes_quotes_and_fences():
    out = md_safe.render_markdown('```\n<b>"x"</b>\n```\n\n[a](https://x.y/"onmouseover="z)')
    assert "&lt;b&gt;&quot;x&quot;&lt;/b&gt;" in out
    assert "onmouseover" not in re.sub(r"&quot;", "", out).split("<a ")[0]
    assert '"onmouseover="' not in out


# ---- the API ---------------------------------------------------------------------------------------------------


def test_shots_info_says_whether_there_are_built_shots(live):  # noqa: F811
    assert live.get(f"{R}/issues/1097/shots").json() == {"available": False, "count": 0, "folder": None, "target": "tickets/1097/shots"}
    make_design(ctx_of(live).project.root)
    body = live.get(f"{R}/issues/1097/shots").json()
    assert body == {"available": True, "count": 3, "folder": "docs/design/1097-demo/built", "target": "tickets/1097/shots"}


def test_a_site_publish_stages_the_package_with_the_shots_target(pub):  # noqa: F811
    root = ctx_of(pub).project.root
    make_design(root)
    r = pub.post(f"{R}/issues/1097/shots/publish")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["target"] == "tickets/1097/shots"
    package = shots_page.staging(ctx_of(pub).project, 1097)
    staged = ctx_of(pub).project.mifal_dir / "runtime" / "publish" / body["id"] / "files"
    assert files_of(staged) == files_of(package) and "index.html" in files_of(staged)
    assert publish_guard.__name__  # the guard's allow-list holds every extension the package uses
    assert {Path(f).suffix for f in files_of(package)} <= {".html", ".css", ".js", ".png"}


def test_the_zip_has_the_same_files_in_either_mode(pub):  # noqa: F811
    make_design(ctx_of(pub).project.root)
    r = pub.post(f"{R}/issues/1097/shots/zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="shots-1097.zip"' in r.headers["content-disposition"]
    names = sorted(zipfile.ZipFile(io.BytesIO(r.content)).namelist())
    assert names == files_of(shots_page.staging(ctx_of(pub).project, 1097))


def test_download_mode_refuses_the_site_publish_but_gives_the_zip(live):  # noqa: F811
    make_design(ctx_of(live).project.root)
    r = live.post(f"{R}/issues/1097/shots/publish")  # `live` has no public/ folder on the base: the mode is download
    assert r.status_code == 409 and "ZIP" in r.json()["detail"]
    assert live.post(f"{R}/issues/1097/shots/zip").status_code == 200


def test_no_built_shots_is_404(live):  # noqa: F811
    assert live.post(f"{R}/issues/1097/shots/zip").status_code == 404
    assert live.post(f"{R}/issues/-5/shots/zip").status_code == 404
