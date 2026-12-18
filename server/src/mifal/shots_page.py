"""A ticket's built shots as a static page (docs/publish.md, "Built-shot pages"). No agent, no network.

Source: the ticket's committed `docs/design/<n>-<slug>/built/<viewport>-<theme>/<screen>--<state>.png` and `compare.md`,
next to the design's own `screenshots/<viewport>-<theme>/` of the same names. The package is `index.html`, `shots.css`,
`shots.js` and the copied images, staged under `.mifal/runtime/publish/shots-<n>/` for the publish API.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .config import Project
from .runtime.paths import RuntimePaths

VIEWPORTS = ("360", "desktop")
THEMES = ("light", "dark")
_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_FOLDER_RE = re.compile(r"^(360|desktop)-(light|dark)$")
_TICKET_RE = re.compile(r"^[0-9]{1,9}$")
#: the publish guard's limits (docs/publish.md): a file over 5 MB or a package over 50 MB is refused there
MAX_FILE = 5 * 1024 * 1024
MAX_TOTAL = 50 * 1024 * 1024


class ShotsUnavailable(Exception):
    """The ticket has no `built/` folder with shots."""


class ShotsTooBig(Exception):
    """The package would be refused by the path guard."""


@dataclass(frozen=True)
class Row:
    viewport: str
    theme: str
    filename: str
    built: Path | None
    design: Path | None

    @property
    def screen(self) -> str:
        return _label(self.filename.removesuffix(".png").split("--", 1)[0])

    @property
    def state(self) -> str:
        parts = self.filename.removesuffix(".png").split("--", 1)
        return _label(parts[1]) if len(parts) > 1 else ""


def _label(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").strip() or slug


def _check_ticket(n: int | str) -> str:
    text = str(n)
    if not _TICKET_RE.fullmatch(text):
        raise ShotsUnavailable("the ticket number is not a number")
    return text


def _pngs(folder: Path) -> dict[str, Path]:
    """The plain PNG files of a folder with safe names; symlinks and anything else are left out."""
    out: dict[str, Path] = {}
    if not folder.is_dir() or folder.is_symlink():
        return out
    for p in sorted(folder.iterdir()):
        if p.is_symlink() or not p.is_file() or p.suffix != ".png" or not _NAME_RE.fullmatch(p.name):
            continue
        out[p.name] = p
    return out


def collect(folder: Path) -> list[Row]:
    """One row per (viewport, theme, file name) found in `built/` or in `screenshots/`, ordered by name."""
    keys: dict[tuple[str, str, str], tuple[Path | None, Path | None]] = {}
    for kind, base in (("built", folder / "built"), ("design", folder / "screenshots")):
        if not base.is_dir() or base.is_symlink():
            continue
        for sub in sorted(base.iterdir()):
            m = _FOLDER_RE.fullmatch(sub.name)
            if not m or sub.is_symlink() or not sub.is_dir():
                continue
            for name, path in _pngs(sub).items():
                key = (m.group(1), m.group(2), name)
                built, design = keys.get(key, (None, None))
                keys[key] = (path, design) if kind == "built" else (built, path)
    rows = [Row(v, t, n, b, d) for (v, t, n), (b, d) in keys.items() if b is not None]
    rows.sort(key=lambda r: (r.filename, VIEWPORTS.index(r.viewport), THEMES.index(r.theme)))
    return rows


def _worktree_roots(project: Project, n: str) -> list[Path]:
    return [RuntimePaths(project).worktree(n), project.root]


def find_design_folder(project: Project, n: int | str) -> Path | None:
    """The ticket's `docs/design/<n>-*/` that has a `built/` folder with at least one shot."""
    num = _check_ticket(n)
    for root in _worktree_roots(project, num):
        base = root / "docs" / "design"
        if not base.is_dir():
            continue
        for cand in sorted(base.glob(f"{num}-*")):
            if cand.is_dir() and not cand.is_symlink() and (cand / "built").is_dir() and collect(cand):
                return cand
    return None


def count(project: Project, n: int | str) -> tuple[Path | None, int]:
    folder = find_design_folder(project, n)
    return folder, (len(collect(folder)) if folder else 0)


# ---- markdown ------------------------------------------------------------------------------------------------------

_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])")


def _inline(text: str) -> str:
    """Escaped text with code, links, bold and italic. The text is escaped first; only the markup is added after."""
    esc = html.escape(text, quote=True)
    codes: list[str] = []

    def stash(m: re.Match[str]) -> str:
        codes.append(f"<code>{m.group(1)}</code>")
        return f"\x00{len(codes) - 1}\x00"

    esc = _INLINE_CODE.sub(stash, esc)
    esc = _LINK.sub(lambda m: f'<a href="{m.group(2)}" rel="noopener noreferrer" target="_blank">{m.group(1)}</a>', esc)
    esc = _BOLD.sub(r"<strong>\1</strong>", esc)
    esc = _ITALIC.sub(r"<em>\1</em>", esc)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], esc)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def render_markdown(text: str) -> str:
    """Markdown as safe HTML: every text run is escaped, so raw HTML shows as text. No images, no scripts."""
    out: list[str] = []
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            i += 1
            block: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + html.escape("\n".join(block), quote=True) + "</code></pre>")
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if m:
            flush()
            lvl = len(m.group(1)) + 1  # the page's own h1 is the ticket title
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|?[\s:|-]+\|?", lines[i + 1].strip()) and "-" in lines[i + 1]:
            flush()
            head = _cells(stripped)
            i += 2
            body: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                body.append(_cells(lines[i]))
                i += 1
            rows = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
            out.append("<div class=\"table\"><table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head)
                       + f"</tr></thead><tbody>{rows}</tbody></table></div>")
            continue
        lm = re.match(r"^([-*]|\d+\.)\s+(.*)$", stripped)
        if lm:
            flush()
            tag = "ol" if lm.group(1)[0].isdigit() else "ul"
            items: list[str] = []
            while i < len(lines):
                im = re.match(r"^([-*]|\d+\.)\s+(.*)$", lines[i].strip())
                if not im:
                    break
                items.append(f"<li>{_inline(im.group(2))}</li>")
                i += 1
            out.append(f"<{tag}>{''.join(items)}</{tag}>")
            continue
        if not stripped:
            flush()
        else:
            para.append(stripped)
        i += 1
    flush()
    return "\n".join(out)


# ---- the page ------------------------------------------------------------------------------------------------------

CSS = """\
:root{color-scheme:light dark;--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#ddd;--card:#f6f6f7;--acc:#5b3fd1}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#ececec;--mut:#a0a0a8;--line:#333;--card:#1d1d20;--acc:#a99bff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:16px}
h1{font-size:1.4rem;margin:0 0 4px}
a{color:var(--acc)}
.sub{color:var(--mut);margin:0 0 16px;overflow-wrap:anywhere}
.filters{display:flex;flex-wrap:wrap;gap:12px;margin:0 0 16px}
.filters label{display:flex;flex-direction:column;gap:4px;font-size:.85rem;color:var(--mut)}
.filters select{min-height:44px;min-width:140px;font:inherit;padding:0 8px;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:8px}
.row{border:1px solid var(--line);border-radius:12px;background:var(--card);padding:12px;margin:0 0 16px}
.row[hidden]{display:none}
.row h2{font-size:1rem;margin:0 0 8px;overflow-wrap:anywhere}
.row h2 span{color:var(--mut);font-weight:400}
.pair{display:grid;grid-template-columns:1fr;gap:12px}
@media (min-width:720px){.pair{grid-template-columns:1fr 1fr}}
figure{margin:0;min-width:0}
figcaption{font-size:.8rem;font-weight:600;color:var(--mut);text-transform:uppercase;letter-spacing:.04em;margin:0 0 4px}
figure img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px;background:#fff}
.none{padding:24px 8px;text-align:center;color:var(--mut);border:1px dashed var(--line);border-radius:8px}
.empty{color:var(--mut)}
.compare{margin-top:32px;overflow-wrap:anywhere}
.compare h2,.compare h3,.compare h4,.compare h5{margin:1.2em 0 .4em}
.compare pre{overflow:auto;background:var(--card);padding:8px;border-radius:8px}
.compare code{font-family:ui-monospace,monospace;font-size:.9em}
.table{overflow:auto}
table{border-collapse:collapse}
td,th{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
"""

JS = """\
(function () {
  var v = document.getElementById('f-viewport');
  var t = document.getElementById('f-theme');
  var rows = document.querySelectorAll('.row');
  var none = document.getElementById('no-match');
  function apply() {
    var shown = 0;
    rows.forEach(function (r) {
      var ok = (!v.value || r.dataset.viewport === v.value) && (!t.value || r.dataset.theme === t.value);
      r.hidden = !ok;
      if (ok) shown += 1;
    });
    none.hidden = shown !== 0;
  }
  v.addEventListener('change', apply);
  t.addEventListener('change', apply);
})();
"""


def _read_issue(project: Project, n: str) -> tuple[str | None, str | None]:
    path = RuntimePaths(project).issue_json(n)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    if not isinstance(data, dict):
        return None, None
    title = data.get("title") if isinstance(data.get("title"), str) else None
    url = data.get("url") if isinstance(data.get("url"), str) else None
    return title, url if url and url.startswith("https://") else None


def _figure(label: str, src: str | None, alt: str) -> str:
    if src is None:
        return f'<figure><figcaption>{label}</figcaption><div class="none">No {label.lower()} shot</div></figure>'
    s = html.escape(src, quote=True)
    return (f'<figure><figcaption>{label}</figcaption><a href="{s}" target="_blank" rel="noopener">'
            f'<img src="{s}" alt="{html.escape(alt, quote=True)}" loading="lazy"></a></figure>')


def _page(n: str, title: str, issue_url: str | None, rows: list[Row], compare_html: str) -> str:
    cards: list[str] = []
    for r in rows:
        key = f"{r.viewport}-{r.theme}/{r.filename}"
        alt = f"{r.screen} {r.state} ({r.viewport}, {r.theme})"
        cards.append(
            f'<section class="row" data-viewport="{r.viewport}" data-theme="{r.theme}">'
            f'<h2>{html.escape(r.screen)} <span>{html.escape(r.state)} · {r.viewport} · {r.theme}</span></h2>'
            '<div class="pair">'
            + _figure("Design", f"img/design/{key}" if r.design else None, f"Design: {alt}")
            + _figure("Built", f"img/built/{key}", f"Built: {alt}")
            + "</div></section>")
    link = (f' · <a href="{html.escape(issue_url, quote=True)}" rel="noopener noreferrer">Open the issue</a>' if issue_url else "")
    vopts = '<option value="">All</option>' + "".join(f'<option value="{v}">{v}</option>' for v in VIEWPORTS if any(r.viewport == v for r in rows))
    topts = '<option value="">All</option>' + "".join(f'<option value="{t}">{t}</option>' for t in THEMES if any(r.theme == t for r in rows))
    compare = f'<section class="compare" aria-label="Built vs design">{compare_html}</section>' if compare_html else ""
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\'; style-src \'self\'; script-src \'self\'">'
        f'<title>#{n} {html.escape(title)}: built shots</title><link rel="stylesheet" href="shots.css"></head>'
        f'<body><main><header><h1>{html.escape(title)}</h1><p class="sub">#{n}{link}</p></header>'
        '<div class="filters">'
        f'<label>Viewport<select id="f-viewport">{vopts}</select></label>'
        f'<label>Theme<select id="f-theme">{topts}</select></label></div>'
        + "".join(cards)
        + '<p id="no-match" class="empty" hidden>No shot matches this filter.</p>'
        + compare + '</main><script src="shots.js"></script></body></html>\n')


def build_package(project: Project, n: int | str, dest: Path) -> Path:
    """Write the page and its images into `dest` (emptied first). `ShotsUnavailable` when there is nothing to show."""
    num = _check_ticket(n)
    folder = find_design_folder(project, num)
    if folder is None:
        raise ShotsUnavailable(f"#{num} has no built/ folder with shots")
    rows = collect(folder)
    total = 0
    for r in rows:
        for p in (r.built, r.design):
            if p is not None:
                size = p.stat().st_size
                if size > MAX_FILE:
                    raise ShotsTooBig(f"{p.name} is {size // 1024} KB; the publish guard allows 5 MB per file")
                total += size
    if total > MAX_TOTAL:
        raise ShotsTooBig(f"the shots are {total // (1024 * 1024)} MB; the publish guard allows 50 MB per package")
    compare_md = folder / "built" / "compare.md"
    compare_text = ""
    if compare_md.is_file() and not compare_md.is_symlink():
        compare_text = compare_md.read_text(encoding="utf-8", errors="replace")
    issue_title, issue_url = _read_issue(project, num)
    title = issue_title
    if not title:
        h1 = re.search(r"^#\s+(.+)$", compare_text, re.M)
        title = h1.group(1).strip() if h1 else f"Ticket {num}"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for r in rows:
        for kind, p in (("built", r.built), ("design", r.design)):
            if p is not None:
                target = dest / "img" / kind / f"{r.viewport}-{r.theme}" / r.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, target)
    (dest / "shots.css").write_text(CSS, encoding="utf-8")
    (dest / "shots.js").write_text(JS, encoding="utf-8")
    (dest / "index.html").write_text(_page(num, title, issue_url, rows, render_markdown(compare_text)), encoding="utf-8")
    return dest


def staging(project: Project, n: int | str) -> Path:
    return project.mifal_dir / "runtime" / "publish" / f"shots-{_check_ticket(n)}"
