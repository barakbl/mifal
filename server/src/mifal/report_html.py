"""A chat report as one safe HTML page (docs/publish.md, "Chat reports"). Pure functions: no I/O, no agent.

The Markdown subset: headings, paragraphs, bullet and numbered lists, block quotes, fenced code, tables, rules, bold,
italic, inline code, links and images. Every text is escaped; raw HTML is never passed through; a link is kept only
when it is `http(s)`; an image becomes its alt text (the page has no network).
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlparse

_INLINE = re.compile(
    r"`(?P<code>[^`\n]+)`"
    r"|!\[(?P<alt>[^\]]*)\]\((?P<isrc>[^)\s]*)(?:\s[^)]*)?\)"
    r"|\[(?P<text>[^\]]+)\]\((?P<href>[^)\s]*)(?:\s[^)]*)?\)"
    r"|\*\*(?P<b1>.+?)\*\*"
    r"|(?<![\w_])__(?P<b2>.+?)__(?![\w_])"
    r"|\*(?P<i1>[^*\s](?:.*?[^*\s])?)\*"
    r"|(?<![\w_])_(?P<i2>[^_\s](?:.*?[^_\s])?)_(?![\w_])")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)\s*([\w+-]*)")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_HR = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_BULLET = re.compile(r"^\s*[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")


def _safe_url(url: str) -> str | None:
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
        return url.strip()
    return None


def render_inline(text: str) -> str:
    out: list[str] = []
    pos = 0
    for m in _INLINE.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        pos = m.end()
        if m.group("code") is not None:
            out.append(f"<code>{html.escape(m.group('code'))}</code>")
        elif m.group("alt") is not None:
            out.append(html.escape(m.group("alt")))  # no remote images: the alt text stays
        elif m.group("text") is not None:
            inner = render_inline(m.group("text"))
            url = _safe_url(m.group("href"))
            out.append(f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer nofollow">{inner}</a>'
                       if url else inner)
        elif m.group("b1") is not None or m.group("b2") is not None:
            out.append(f"<strong>{render_inline(m.group('b1') or m.group('b2'))}</strong>")
        else:
            out.append(f"<em>{render_inline(m.group('i1') or m.group('i2'))}</em>")
    out.append(html.escape(text[pos:]))
    return "".join(out)


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _starts_block(line: str) -> bool:
    return bool(_FENCE.match(line) or _HEADING.match(line) or _HR.match(line) or _BULLET.match(line)
                or _NUMBER.match(line) or _QUOTE.match(line))


def render_markdown(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        fence = _FENCE.match(line)
        if fence:
            marker, lang = fence.group(1), fence.group(2)
            i += 1
            body: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith(marker):
                body.append(lines[i])
                i += 1
            i += 1  # the closing fence (or the end)
            cls = f' class="language-{html.escape(lang, quote=True)}"' if lang else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(body))}</code></pre>")
            continue
        heading = _HEADING.match(line)
        if heading:
            n = len(heading.group(1))
            out.append(f"<h{n}>{render_inline(heading.group(2))}</h{n}>")
            i += 1
            continue
        if _HR.match(line):
            out.append("<hr>")
            i += 1
            continue
        if _QUOTE.match(line):
            quoted: list[str] = []
            while i < len(lines) and _QUOTE.match(lines[i]):
                quoted.append(_QUOTE.match(lines[i]).group(1))  # type: ignore[union-attr]
                i += 1
            out.append(f"<blockquote>{render_markdown(chr(10).join(quoted))}</blockquote>")
            continue
        if "|" in line and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1]) and "-" in lines[i + 1]:
            head = _cells(line)
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            th = "".join(f"<th>{render_inline(c)}</th>" for c in head)
            trs = "".join("<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in r) + "</tr>" for r in rows)
            out.append(f'<div class="table"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>')
            continue
        item = _BULLET.match(line) or _NUMBER.match(line)
        if item:
            ordered = bool(_NUMBER.match(line)) and not _BULLET.match(line)
            pattern = _NUMBER if ordered else _BULLET
            items: list[str] = []
            while i < len(lines):
                m = pattern.match(lines[i])
                if m:
                    items.append(m.group(1))
                    i += 1
                elif lines[i].strip() and lines[i][:1].isspace() and items and not _starts_block(lines[i].strip()):
                    items[-1] += " " + lines[i].strip()  # a wrapped line of the item
                    i += 1
                else:
                    break
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{render_inline(t)}</li>" for t in items) + f"</{tag}>")
            continue
        para = [line.strip()]
        i += 1
        while i < len(lines) and lines[i].strip() and not _starts_block(lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{render_inline(chr(10).join(para))}</p>")
    return "\n".join(out)


def slugify(title: str) -> str:
    """Lowercase `[a-z0-9-]`, at most 60 characters, `report` when nothing is left."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-")
    return slug or "report"


def default_title(markdown: str) -> str:
    """The first heading, else the first non-empty line, with the Markdown marks taken off."""
    first = ""
    for line in markdown.splitlines():
        s = line.strip()
        if not s or _FENCE.match(line):
            continue
        h = _HEADING.match(line)
        first = h.group(2) if h else s
        break
    first = re.sub(r"[`*_>#]+", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", first)).strip()
    return first[:200] or "Report"


_CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;--soft:#f6f8fa;--link:#0969da}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--line:#3d444d;--soft:#151b23;--link:#4493f8}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:46rem;margin:0 auto;padding:2rem 1rem 3rem;overflow-wrap:anywhere}
header{border-bottom:1px solid var(--line);margin-bottom:1.5rem;padding-bottom:1rem}
header h1{margin:0 0 .25rem;font-size:1.8rem;line-height:1.25}
time{color:var(--muted);font-size:.9rem}
a{color:var(--link)}
h1,h2,h3,h4,h5,h6{line-height:1.3;margin:1.6rem 0 .6rem}
code{font:.9em ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--soft);padding:.1em .35em;border-radius:4px}
pre{background:var(--soft);border:1px solid var(--line);border-radius:6px;padding:.9rem 1rem;overflow:auto}
pre code{background:none;padding:0;white-space:pre}
blockquote{margin:1rem 0;padding:0 1rem;border-left:4px solid var(--line);color:var(--muted)}
.table{overflow-x:auto;margin:1rem 0}
table{border-collapse:collapse;width:100%}
th,td{border:1px solid var(--line);padding:.4rem .7rem;text-align:left;vertical-align:top}
th{background:var(--soft)}
hr{border:0;border-top:1px solid var(--line);margin:1.5rem 0}
footer{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--line);color:var(--muted);font-size:.85rem}
"""


def render_page(title: str, markdown: str, date: str) -> str:
    """The whole page: embedded stylesheet (light and dark), title, date, the message, the footer. No script, no network."""
    t = html.escape(title)
    d = html.escape(date)
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
        "<meta name=\"referrer\" content=\"no-referrer\">\n"
        f"<title>{t}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n<main>\n"
        f"<header><h1>{t}</h1><time datetime=\"{d}\">{d}</time></header>\n"
        f"<article>\n{render_markdown(markdown)}\n</article>\n"
        "<footer>Made with mifal</footer>\n</main>\n</body>\n</html>\n")
