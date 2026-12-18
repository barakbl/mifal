"""The chat-report renderer (docs/publish.md, "Chat reports"): safe HTML, no network."""

from __future__ import annotations

import re

import pytest

from mifal.report_html import default_title, render_markdown, render_page, slugify


def test_raw_html_is_escaped():
    out = render_markdown('<script>alert(1)</script>\n\n<img src=x onerror=alert(1)>')
    assert "<script" not in out and "<img" not in out
    assert "&lt;script&gt;" in out and "&lt;img" in out


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "//evil.test/x", "/rel"])
def test_a_link_that_is_not_http_is_dropped_but_its_text_stays(url):
    out = render_markdown(f"[click]({url})")
    assert "<a" not in out and "href" not in out and "click" in out


def test_http_and_https_links_are_kept_and_escaped():
    out = render_markdown('[a](https://x.test/p?a=1&b="2") and [b](http://y.test)')
    assert 'href="https://x.test/p?a=1&amp;b=&quot;2&quot;"' in out and 'href="http://y.test"' in out
    assert "noopener" in out


def test_a_remote_image_becomes_its_alt_text():
    out = render_markdown("![a chart](https://x.test/y.png)")
    assert "<img" not in out and "src=" not in out and "y.png" not in out and "a chart" in out


def test_a_code_block_is_kept_and_escaped():
    out = render_markdown("```python\nif a < b:\n    print('<b>')\n```")
    assert out.startswith("<pre><code") and "if a &lt; b:\n    print(&#x27;&lt;b&gt;&#x27;)" in out and "<b>" not in out


def test_inline_code_is_not_formatted():
    assert "<code>a*b*c</code>" in render_markdown("use `a*b*c` here")


def test_a_table_is_kept():
    out = render_markdown("| a | b |\n|---|---|\n| 1 | <x> |\n| 2 | **y** |")
    assert out.count("<tr>") == 3 and "<th>a</th>" in out and "<td>&lt;x&gt;</td>" in out and "<strong>y</strong>" in out


def test_lists_quotes_headings_and_rules():
    out = render_markdown("## T\n\n- a\n- b\n\n1. x\n2. y\n\n> q\n\n---\n")
    for tag in ("<h2>T</h2>", "<ul><li>a</li><li>b</li></ul>", "<ol><li>x</li><li>y</li></ol>", "<blockquote><p>q</p></blockquote>", "<hr>"):
        assert tag in out


def test_snake_case_is_not_italic():
    assert "<em>" not in render_markdown("see my_var_name and a * b * c")


def test_the_page_has_title_date_footer_both_schemes_and_no_network():
    page = render_page("A <title>", "# Hi\n\ntext", "2026-12-18")
    assert "<title>A &lt;title&gt;</title>" in page and "2026-12-18" in page and "Made with mifal" in page
    assert "prefers-color-scheme:dark" in page
    assert not re.search(r"<(script|link|iframe|img)\b|\bsrc=|@import|url\(", page)
    assert "default-src 'none'" in page


def test_slugs():
    assert slugify("Weekly Findings: Q4!") == "weekly-findings-q4"
    assert slugify("!!!") == "report" and slugify("") == "report"
    assert len(slugify("a" * 200)) == 60 and not slugify("a" * 59 + " b").endswith("-")


def test_default_title():
    assert default_title("\n## The **big** [one](https://x.test)\n\nbody") == "The big one"
    assert default_title("first line\nsecond") == "first line"
    assert default_title("") == "Report"
