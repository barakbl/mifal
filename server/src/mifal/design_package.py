"""The package of one demo version (docs/design-studio.md, "Published demos"): the files testers open outside mifal.

Built by code, no agent. The same folder is published to the site or zipped:

- the version's files (regular files of the types a publish may hold; symlinks and hidden files are left out);
- `mifal-kit/kit.js` and `mifal-kit/icons.js` copied in, every `/api/design-kit/<file>` reference rewritten to the copy
  (mifal serves them from its API, which a tester has no access to); a `pin.js` tag is dropped (studio only);
- `mifal-kit/mifal-demo.js` (`window.mifalDemo`: where the demo comes from) and
  `mifal-kit/review.js` and `review.css`, added to every `.html`;
- a CSP meta tag on every `.html`.

The kit folder is `mifal-kit/`, not `_mifal/`: GitHub Pages (Jekyll) skips folders that start with an underscore.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from .publish_guard import ALLOWED_EXTENSIONS

KIT_DIR = "mifal-kit"
#: what the package copies from `seeds/design-kit/`; `review.js` and `review.css` are skipped only when missing
VENDORED = ("kit.js", "icons.js")
REVIEW_FILES = ("review.js", "review.css")
DEMO_JS = "mifal-demo.js"

PACKAGE_CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "form-action 'none'",
    "base-uri 'none'",
])

_KIT_REF = re.compile(r"/api/design-kit/([A-Za-z0-9._-]+)")
_PIN_TAG = re.compile(r"<script\b[^>]*/api/design-kit/pin\.js[^>]*>\s*</script>\s*", re.IGNORECASE)
_HEAD_OPEN = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_BODY_CLOSE = re.compile(r"</body\s*>", re.IGNORECASE)
_REWRITTEN = (".html", ".js")


@dataclass(frozen=True)
class Identity:
    """Where a package comes from; `window.mifalDemo` in the page."""

    repo: str
    issue: int
    slug: str  # `<issue>-<slug>`, the name of the design's docs folder
    option: str
    version: int
    title: str = ""
    published_at: str = ""  # ISO UTC time the package was built; review.js puts it in the review file



def seed_text(name: str) -> str | None:
    path = resources.files("mifal") / "seeds" / "design-kit" / name
    return path.read_text(encoding="utf-8") if path.is_file() else None


def mifal_demo_js(ident: Identity) -> str:
    """The script that sets `window.mifalDemo`. `</` is escaped so no value can end the script early."""
    # `ticket` and `published_at` are what review.js reads for the review file; `issue` is the same number
    data = {"repo": ident.repo, "issue": ident.issue, "ticket": ident.issue, "published_at": ident.published_at or None, "slug": ident.slug, "option": ident.option,
            "version": ident.version, "title": ident.title}
    body = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    return f"window.mifalDemo = Object.freeze({body});\n"


def rewrite_kit(text: str, prefix: str) -> str:
    """`/api/design-kit/kit.js` → `<prefix>mifal-kit/kit.js` (`prefix` is `./` or `../` steps up to the package root).
    A `pin.js` tag goes; a reference to a file that is not vendored stays as it is."""
    text = _PIN_TAG.sub("", text)

    def swap(m: re.Match[str]) -> str:
        return f"{prefix}{KIT_DIR}/{m.group(1)}" if m.group(1) in VENDORED else m.group(0)

    return _KIT_REF.sub(swap, text)


def inject_html(text: str, prefix: str, *, review: bool, css: bool, csp: bool) -> str:
    """The CSP meta first in `<head>` (a script before it would run before the policy), the review stylesheet in the
    head, `mifal-demo.js` and `review.js` last in the body."""
    head = ""
    if csp:
        head += f'<meta http-equiv="Content-Security-Policy" content="{html.escape(PACKAGE_CSP, quote=True)}">'
    if css:
        head += f'<link rel="stylesheet" href="{prefix}{KIT_DIR}/review.css">'
    tail = f'<script src="{prefix}{KIT_DIR}/{DEMO_JS}"></script>'
    if review:
        tail += f'<script src="{prefix}{KIT_DIR}/review.js"></script>'
    m = _HEAD_OPEN.search(text)
    text = text[:m.end()] + head + text[m.end():] if m else head + text
    ends = list(_BODY_CLOSE.finditer(text))
    return text[:ends[-1].start()] + tail + text[ends[-1].start():] if ends else text + tail


def _files(src: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src).parts
        if p.is_symlink() or not p.is_file() or any(part.startswith(".") for part in rel):
            continue
        if p.suffix.lower().lstrip(".") not in ALLOWED_EXTENSIONS:
            continue
        out.append(p)
    return out


def build_package(src: Path, out: Path, ident: Identity, *, csp: bool = True) -> list[str]:
    """Write the package of the version folder `src` into the empty folder `out`; returns the relative paths written."""
    kit = out / KIT_DIR
    kit.mkdir(parents=True, exist_ok=True)
    written: list[str] = []

    def put(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(path.relative_to(out).as_posix())

    for name in VENDORED:
        text = seed_text(name)
        if text is None:
            raise FileNotFoundError(f"the design kit file {name} is missing")
        put(kit / name, rewrite_kit(text, "../"))  # the usage comment in the file names the API path too
    reviewed = {name: seed_text(name) for name in REVIEW_FILES}
    for name, text in reviewed.items():
        if text is not None:
            put(kit / name, rewrite_kit(text, "../"))
    put(kit / DEMO_JS, mifal_demo_js(ident))

    for path in _files(src):
        rel = path.relative_to(src)
        dest = out / rel
        if rel.parts[0] == KIT_DIR:  # a demo's own folder of that name would shadow the kit
            continue
        prefix = "../" * (len(rel.parts) - 1) or "./"
        ext = path.suffix.lower()
        if ext in _REWRITTEN:
            text = rewrite_kit(path.read_text(encoding="utf-8", errors="replace"), prefix)
            if ext == ".html":
                text = inject_html(text, prefix, review=reviewed["review.js"] is not None,
                                   css=reviewed["review.css"] is not None, csp=csp)
            put(dest, text)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
            written.append(rel.as_posix())
    return written


# ---- the index pages -------------------------------------------------------------------------------------------

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
{extra}<title>{title}</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 40rem; margin: 0 auto; padding: 1.5rem 1rem; }}
a {{ display: inline-block; min-height: 44px; line-height: 44px; }}
ul {{ list-style: none; padding: 0; margin: 0 0 1rem; }}
.note {{ opacity: .7; }}
</style></head><body>
{body}
</body></html>
"""


def _page(title: str, body: str, extra: str = "") -> str:
    return _PAGE.format(title=html.escape(title), body=body, extra=extra)


def render_option_index(slug: str, option: str, versions: list[int]) -> str:
    """`<option>/index.html`: opens the newest published version (a relative link plus a meta refresh)."""
    name = html.escape(option)
    if not versions:
        return _page(f"{slug} {option}", f"<h1>Option {name}</h1><p class=\"note\">No version is published.</p>"
                                          '<p><a href="../">All options</a></p>')
    top = max(versions)
    refresh = f'<meta http-equiv="refresh" content="0; url={top}/">\n'
    links = "".join(f'<li><a href="{v}/">Version {v}</a></li>' for v in sorted(versions, reverse=True))
    return _page(f"{slug} {option}", f'<h1>Option {name}</h1><p>Opening <a href="{top}/">version {top}</a>…</p>'
                                     f'<ul>{links}</ul><p><a href="../">All options</a></p>', refresh)


def render_design_index(slug: str, options: dict[str, list[int]]) -> str:
    """`<issue>-<slug>/index.html`: the options and their versions."""
    if not any(options.values()):
        body = f"<h1>{html.escape(slug)}</h1><p class=\"note\">No demo is published.</p>"
    else:
        rows = ""
        for opt in sorted(options):
            versions = sorted(options[opt], reverse=True)
            if not versions:
                continue
            links = " · ".join(f'<a href="{opt}/{v}/">v{v}</a>' for v in versions)
            rows += f'<li><strong><a href="{html.escape(opt)}/">Option {html.escape(opt)}</a></strong> {links}</li>'
        body = f"<h1>{html.escape(slug)}</h1><p class=\"note\">Demos of this design. Newest version first.</p><ul>{rows}</ul>"
    return _page(slug, body)


def write_indexes(out: Path, slug: str, options: dict[str, list[int]], known_options: list[str]) -> None:
    """The design's index and the index of every option in `known_options` (and in `options`), into `out`."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(render_design_index(slug, options), encoding="utf-8")
    for opt in sorted(set(known_options) | set(options)):
        (out / opt).mkdir(parents=True, exist_ok=True)
        (out / opt / "index.html").write_text(render_option_index(slug, opt, options.get(opt, [])), encoding="utf-8")
