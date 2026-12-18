"""Builds the ZIP of a fixture demo version with mifal's own package code (design-publish.spec.ts runs it).

Usage: python build-demo-package.py <out.zip> <csp: 1|0>. The review bar is another ticket's file: a stand-in that
adds one element, so the spec can tell the script ran under the CSP.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from mifal import design_package as dp
from mifal import publish as pub

REVIEW_JS = """document.body.insertAdjacentHTML('beforeend', '<div id="mifal-review-bar">review bar for ' + window.mifalDemo.slug + '</div>');\n"""
PAGE = (
    '<!doctype html><html><head><meta charset="utf-8"><title>Fixture</title><link rel="stylesheet" href="style.css"></head><body>'
    '<h1 id="title">Fixture demo</h1><div id="out"></div>'
    '<script src="/api/design-kit/kit.js"></script><script src="/api/design-kit/icons.js"></script><script src="app.js"></script></body></html>'
)
APP = "document.getElementById('out').innerHTML = window.icons.svg('check', { size: 16 }) + ' kit ' + (typeof window.kit.state);\n"


def main(out: Path, csp: bool) -> None:
    real = dp.seed_text
    dp.seed_text = lambda name: REVIEW_JS if name == "review.js" else "/* review css */\n" if name == "review.css" else real(name)
    with tempfile.TemporaryDirectory() as tmp:
        src, pkg = Path(tmp) / "v3", Path(tmp) / "pkg"
        src.mkdir()
        (src / "index.html").write_text(PAGE)
        (src / "app.js").write_text(APP)
        (src / "style.css").write_text("#title { color: rgb(1, 2, 3); }\n")
        dp.build_package(src, pkg, dp.Identity("alpha", 1094, "1094-fixture", "a", 3, "Fixture"), csp=csp)
        out.write_bytes(pub.make_zip(pkg))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] == "1")
