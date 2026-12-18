"""The package of one demo version (design_package.py): what a tester opens outside mifal."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mifal import design_package as dp

IDENT = dp.Identity(repo="r1", issue=12, slug="12-saved-filters", option="a", version=3, title="Saved filters",
                  published_at="2026-12-18T10:00:00Z")
PAGE = ('<!doctype html><html><head><title>x</title></head><body><p>hi</p>'
        '<script src="/api/design-kit/kit.js"></script><script src="/api/design-kit/icons.js"></script>'
        '<script src="app.js"></script></body></html>')


@pytest.fixture
def seeds():
    """The real review files of `seeds/design-kit/`, so the package is tested against what review.js reads."""
    return {name: dp.seed_text(name) for name in dp.REVIEW_FILES}


def version(tmp_path: Path) -> Path:
    src = tmp_path / "v3"
    (src / "sub").mkdir(parents=True)
    (src / "index.html").write_text(PAGE)
    (src / "app.js").write_text("const k = '/api/design-kit/kit.js';\n")
    (src / "sub" / "page.html").write_text(PAGE.replace('src="app.js"', 'src="../app.js"'))
    (src / "sub" / "x.css").write_text("p{}\n")
    (src / "notes.sh").write_text("echo no\n")
    (src / ".hidden.js").write_text("x\n")
    return src


def build(tmp_path: Path, **kw) -> Path:
    out = tmp_path / "out"
    dp.build_package(version(tmp_path), out, IDENT, **kw)
    return out


def test_no_reference_to_mifals_api_is_left(tmp_path, seeds):
    out = build(tmp_path)
    for p in out.rglob("*"):
        if p.is_file():
            assert "/api/design-kit/" not in p.read_text(), p


def test_the_kit_is_copied_and_referenced_relatively_at_any_depth(tmp_path, seeds):
    out = build(tmp_path)
    assert "window.kit" in (out / "mifal-kit" / "kit.js").read_text()
    assert (out / "mifal-kit" / "icons.js").is_file()
    assert 'src="./mifal-kit/kit.js"' in (out / "index.html").read_text()
    assert 'src="../mifal-kit/kit.js"' in (out / "sub" / "page.html").read_text()
    assert "'./mifal-kit/kit.js'" in (out / "app.js").read_text()


def test_every_html_has_the_review_files_the_identity_script_and_the_csp(tmp_path, seeds):
    out = build(tmp_path)
    for rel, up in (("index.html", "./"), ("sub/page.html", "../")):
        text = (out / rel).read_text()
        assert f'<link rel="stylesheet" href="{up}mifal-kit/review.css">' in text
        assert text.index("mifal-demo.js") < text.index("review.js")
        assert f'<script src="{up}mifal-kit/review.js"></script>' in text
        assert text.index("Content-Security-Policy") < text.index("<script")  # the policy comes before any script
        assert dp.PACKAGE_CSP.replace("'", "&#x27;") in text
    assert (out / "mifal-kit" / "review.js").read_text() == seeds["review.js"]
    assert (out / "mifal-kit" / "review.css").is_file()


def test_the_csp_is_the_tickets(tmp_path):
    assert dp.PACKAGE_CSP == ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                              "font-src 'self'; form-action 'none'; base-uri 'none'")


def test_mifal_demo_js_has_the_identity(tmp_path, seeds):
    text = (build(tmp_path) / "mifal-kit" / "mifal-demo.js").read_text()
    assert text.startswith("window.mifalDemo = ")
    for part in ('"issue": 12', '"ticket": 12', '"published_at": "2026-12-18T10:00:00Z"', '"slug": "12-saved-filters"', '"option": "a"', '"version": 3', '"repo": "r1"'):
        assert part in text


def test_mifal_demo_js_cannot_be_ended_early_by_a_title():
    text = dp.mifal_demo_js(dp.Identity("r", 1, "1-x", "a", 1, "</script><b>"))
    assert "</script>" not in text


def test_the_review_files_are_skipped_when_mifal_does_not_ship_them(tmp_path, monkeypatch):
    real = dp.seed_text
    monkeypatch.setattr(dp, "seed_text", lambda name: None if name.startswith("review.") else real(name))
    out = build(tmp_path)
    assert not (out / "mifal-kit" / "review.js").exists()
    assert "review." not in (out / "index.html").read_text()
    assert "mifal-demo.js" in (out / "index.html").read_text()


def test_pin_js_is_never_included(tmp_path, seeds):
    src = version(tmp_path)
    (src / "index.html").write_text(PAGE.replace("</body>", '<script src="/api/design-kit/pin.js"></script></body>'))
    out = tmp_path / "o2"
    dp.build_package(src, out, IDENT)
    assert "pin.js" not in (out / "index.html").read_text()
    assert not (out / "mifal-kit" / "pin.js").exists()


def test_symlinks_hidden_files_and_other_extensions_are_left_out(tmp_path, seeds):
    src = version(tmp_path)
    (src / "link.js").symlink_to(src / "app.js")
    out = tmp_path / "o2"
    written = dp.build_package(src, out, IDENT)
    assert "link.js" not in written and "notes.sh" not in written and ".hidden.js" not in written
    assert {"index.html", "app.js", "sub/page.html", "sub/x.css"} <= set(written)


def test_the_zip_variant_can_drop_the_csp(tmp_path, seeds):
    out = build(tmp_path, csp=False)
    assert "Content-Security-Policy" not in (out / "index.html").read_text()


def test_a_page_with_no_head_or_body_still_gets_everything(tmp_path, seeds):
    src = tmp_path / "bare"
    src.mkdir()
    (src / "index.html").write_text("<p>hi</p>")
    out = tmp_path / "o3"
    dp.build_package(src, out, IDENT)
    text = (out / "index.html").read_text()
    assert text.startswith("<meta http-equiv=") and text.endswith("review.js\"></script>")


def test_the_option_index_opens_the_newest_version_with_a_relative_link_and_a_refresh():
    page = dp.render_option_index("12-x", "a", [1, 3, 2])
    assert '<meta http-equiv="refresh" content="0; url=3/">' in page and 'href="3/"' in page
    assert re.findall(r'href="(\d+)/"', page)[1:] == ["3", "2", "1"]
    assert "No version is published" in dp.render_option_index("12-x", "a", [])


def test_the_design_index_lists_options_and_versions_and_escapes():
    page = dp.render_design_index("12-x", {"a": [1, 3], "b": [2], "c": []})
    assert 'href="a/3/"' in page and 'href="a/1/"' in page and 'href="b/2/"' in page and 'href="c/' not in page
    assert "No demo is published" in dp.render_design_index("12-x", {"a": []})


def test_write_indexes_writes_the_design_and_every_option_page(tmp_path):
    dp.write_indexes(tmp_path, "12-x", {"a": [1]}, ["a", "b"])
    assert (tmp_path / "index.html").is_file() and (tmp_path / "a" / "index.html").is_file()
    assert "No version" in (tmp_path / "b" / "index.html").read_text()
