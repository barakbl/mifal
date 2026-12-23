"""The homepage (public/, docs/site.md): its install commands are the README's, and its files hang together.

Pure file parsing: no server, no browser, nothing timed.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
PUBLIC = ROOT / "public"
INDEX = PUBLIC / "index.html"


SITE_URL = "https://mifal.app/"  # GitHub Pages with a custom domain, .github/workflows/pages.yml

PROMPT = "Install mifal for me: follow https://mifal.app/agents/install.md"


def readme_commands() -> set[str]:
    """Every command line of the fenced `sh` blocks under the README's Install and Use it headings,
    and the Claude prompt in the `text` block under Install.

    A trailing `# comment` is dropped, and so are the comment-only continuation lines of a wrapped comment.
    """
    commands: set[str] = set()
    section = ""
    in_block = False
    for line in README.read_text(encoding="utf-8").splitlines():
        if not in_block and line.startswith("## "):
            section = line[3:].strip()
        if line.startswith("```"):
            in_block = (not in_block) and line.strip() in ("```sh", "```text")
            continue
        if in_block and section in ("Install", "Use it"):
            cmd = re.sub(r"\s+#.*$", "", line).strip()
            if cmd and not cmd.startswith("#"):
                commands.add(cmd)
    return commands


class Page(HTMLParser):
    """Collects what the checks below need from index.html."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.commands: list[str] = []
        self.imgs: list[dict[str, str | None]] = []
        self.refs: list[tuple[str, str]] = []  # (tag, url) of every src, href and srcset entry
        self.scripts: list[str] = []
        self.sheets: list[str] = []
        self._in_pre_code = False
        self._buf: list[str] = []
        self._pre = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "img":
            self.imgs.append(a)
        if tag == "script" and a.get("src"):
            self.scripts.append(a["src"] or "")
        if tag == "link" and a.get("rel") == "stylesheet":
            self.sheets.append(a.get("href") or "")
        for key in ("src", "href"):
            if a.get(key):
                self.refs.append((tag, a[key] or ""))
        if a.get("srcset"):
            for part in (a["srcset"] or "").split(","):
                if part.strip():
                    self.refs.append((tag, part.strip().split()[0]))
        if tag == "pre":
            self._pre = True
        if tag == "code" and self._pre:
            self._in_pre_code = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "pre":
            self._pre = False
        if tag == "code" and self._in_pre_code:
            self._in_pre_code = False
            self.commands.append("".join(self._buf).strip())

    def handle_data(self, data: str) -> None:
        if self._in_pre_code:
            self._buf.append(data)


def page() -> Page:
    p = Page()
    p.feed(INDEX.read_text(encoding="utf-8"))
    return p


def test_the_readme_has_the_commands_the_page_documents() -> None:
    cmds = readme_commands()
    for expected in (
        PROMPT,
        "git clone https://github.com/barakbl/mifal.git && cd mifal",
        "scripts/install.sh",
        "mifal repo add ~/dev/my-project",
        "mifal serve --open",
        "mifal service install",
    ):
        assert expected in cmds, f"README's Install/Use it blocks lost {expected!r}: update the page too"


def test_install_commands_on_the_page_are_the_readmes() -> None:
    on_page = page().commands
    assert on_page, "no copyable code blocks found in public/index.html"
    in_readme = readme_commands()
    differing = [c for c in on_page if c not in in_readme]
    assert not differing, f"commands on the page that README.md does not have: {differing}"
    # in README order: the page tells the same story
    assert on_page == [
        PROMPT,
        "git clone https://github.com/barakbl/mifal.git && cd mifal",
        "scripts/install.sh",
        "mifal repo add ~/dev/my-project",
        "mifal serve --open",
        "mifal service install",
    ]


def test_the_page_offers_claude_first_and_links_the_agent_files() -> None:
    html = INDEX.read_text(encoding="utf-8")
    assert 'href="#ask-claude"' in html and 'id="ask-claude"' in html
    assert html.index('id="ask-claude"') < html.index('class="reqs"'), "the Claude card comes before the manual steps"
    assert 'href="agents/install.md"' in html and 'href="llms.txt"' in html


def test_every_local_reference_exists_and_is_relative() -> None:
    p = page()
    missing: list[str] = []
    for tag, url in p.refs:
        if url.startswith(("#", "https://", "mailto:")):
            continue
        assert not url.startswith(("/", "http:", "file:")), f"<{tag}> uses a non-portable URL: {url}"
        if not (PUBLIC / url).is_file():
            missing.append(url)
    assert not missing, f"index.html points at files that do not exist: {missing}"


def test_no_external_scripts_or_stylesheets_so_it_works_offline() -> None:
    p = page()
    assert p.scripts and p.sheets
    for url in [*p.scripts, *p.sheets]:
        assert not re.match(r"^(https?:)?//", url), f"external asset: {url}"
    css = (PUBLIC / "style.css").read_text(encoding="utf-8")
    assert "@import" not in css and "url(http" not in css and "@font-face" not in css


def test_analytics_is_cookieless_and_only_on_the_published_site() -> None:
    # docs/site.md, "Analytics": the one outside script, loaded by analytics.js, never by a tag in the page
    js = (PUBLIC / "analytics.js").read_text(encoding="utf-8")
    assert "analytics.js" in page().scripts
    gate = js.index("location.hostname")
    load = js.index("gc.zgo.at/count.js")
    assert gate < load, "the host check comes before GoatCounter is loaded"
    code = re.search(r"const CODE = '([a-z0-9-]+)'", js)
    assert code, "a GoatCounter site code"
    assert "https://${CODE}.goatcounter.com/count" in js
    for gone in ("googletagmanager", "gtag(", "G-SB7Z6G0GP7"):
        assert gone not in js, f"Google Analytics is gone: {gone}"
    for other in PUBLIC.glob("*.js"):
        if other.name != "analytics.js":
            text = other.read_text(encoding="utf-8")
            assert "goatcounter" not in text and "googletagmanager" not in text, f"{other.name} loads analytics"
    assert "GoatCounter, without cookies" in INDEX.read_text(encoding="utf-8")


def test_every_image_has_alt_text_and_a_size() -> None:
    imgs = page().imgs
    assert len(imgs) >= 7  # the video's poster and the screenshots
    for img in imgs:
        assert (img.get("alt") or "").strip(), f"image without alt text: {img.get('src')}"
        assert img.get("width") and img.get("height"), f"image without a size (layout shift): {img.get('src')}"


def test_each_gallery_shot_has_a_light_and_a_dark_image() -> None:
    html = INDEX.read_text(encoding="utf-8")
    for name in re.findall(r'<img src="img/([a-z-]+)-light\.png"', html):
        assert (PUBLIC / "img" / f"{name}-light.png").is_file()
        assert (PUBLIC / "img" / f"{name}-dark.png").is_file()
        assert f'srcset="img/{name}-dark.png" media="(prefers-color-scheme: dark)"' in html
    assert (PUBLIC / "img" / "og.png").is_file()
    # crawlers ignore a relative og:image: the absolute URL of the Pages site (docs/site.md, "Hosting")
    assert f'property="og:image" content="{SITE_URL}img/og.png"' in html
    assert f'property="og:url" content="{SITE_URL}"' in html


def test_the_pages_workflow_publishes_public_from_main() -> None:
    import yaml

    wf = yaml.safe_load((PUBLIC.parent / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8"))
    on = wf.get("on", wf.get(True))  # YAML 1.1 reads the key `on` as True
    assert on["push"]["branches"] == ["main"] and "public/**" in on["push"]["paths"] and "workflow_dispatch" in on
    steps = wf["jobs"]["deploy"]["steps"]
    upload = next(s for s in steps if "upload-pages-artifact" in s.get("uses", ""))
    assert upload["with"]["path"] == "public"
    deploy = next(s for s in steps if "deploy-pages" in s.get("uses", ""))
    # a rerun keeps the earlier attempt's artifact: each attempt names its own, and the deploy reads the same one
    assert upload["with"]["name"] == deploy["with"]["artifact_name"] and "github.run_attempt" in upload["with"]["name"]
    assert wf["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}


def test_the_page_names_no_private_path_or_address() -> None:
    text = INDEX.read_text(encoding="utf-8")
    for bad in ("/Users/", "/home/", "@gmail", "token", "secret"):
        assert bad not in text, f"index.html contains {bad!r}"
    # the only repo it names is the project's own
    owners = set(re.findall(r"github\.com/([\w.-]+)/([\w-]+)", text))
    assert owners == {("barakbl", "mifal")}, owners


def test_phone_nav_lightbox_controls_and_tap_targets() -> None:
    html = INDEX.read_text(encoding="utf-8")
    css = (PUBLIC / "style.css").read_text(encoding="utf-8")
    js = (PUBLIC / "site.js").read_text(encoding="utf-8")
    assert "hide-sm" not in html and "hide-sm" not in css  # the nav is not hidden on phones
    assert "@media (max-width: 52rem)" in css
    assert 'aria-label="Previous screenshot"' in html and 'aria-label="Next screenshot"' in html
    assert "ArrowLeft" in js and "ArrowRight" in js and "pointerup" in js
    # the screenshot carousel: a row that snaps without JS, buttons and named chips with it
    assert 'data-carousel="shots" data-chips' in html and "scroll-snap-type: x mandatory" in css
    assert 'aria-label="Show the previous screenshot"' in html and 'aria-label="Show the next screenshot"' in html


MEDIA_URL = "https://barakbl.github.io/mifal-media/"  # the films' own Pages repo (docs/site.md, "Where the films live")
FILMS = ("idea-to-page", "cli-ui")  # the hero carousel, in order (docs/site.md)


def test_the_videos_stream_from_the_media_site_with_local_posters() -> None:
    html = INDEX.read_text(encoding="utf-8")
    tags = re.findall(r"<video\b[^>]*>", html)
    assert len(tags) == len(FILMS), "one <video> per film"
    for tag in tags:
        for attr in (" muted", " loop", " playsinline", ' preload="none"'):
            assert attr in tag, f"<video> lacks{attr}"
        assert "autoplay" not in tag  # site.js starts it once in view, after the page has loaded
    sources = re.findall(r'<source src="([^"]+)" type="video/(?:webm|mp4)"', html)
    assert sources == [f"{MEDIA_URL}{film}-{theme}.{ext}" for film in FILMS for theme in ("dark", "light") for ext in ("webm", "mp4")]
    # the films are not in this repo, where git would keep every take; the posters are, so the page paints without them
    assert not [*PUBLIC.rglob("*.mp4"), *PUBLIC.rglob("*.webm"), *PUBLIC.rglob("*.mov")]
    for film in FILMS:
        for theme in ("light", "dark"):
            assert (PUBLIC / "video" / f"{film}-{theme}-poster.jpg").is_file()
        assert f'srcset="video/{film}-dark-poster.jpg" media="(prefers-color-scheme: dark)"' in html
    # only the first film's poster is part of the first paint
    posters = re.findall(r'<img src="video/([a-z-]+)-light-poster\.jpg"[^>]*>', html)
    assert posters == list(FILMS)
    first, *rest = re.findall(r'<img src="video/[^"]+"[^>]*>', html)
    assert 'fetchpriority="high"' in first and all('loading="lazy"' in r and "fetchpriority" not in r for r in rest)
    # the text under each says what the film shows
    captions = {k: re.search(rf'<figcaption id="film-{k}">(.*?)</figcaption>', html, re.S) for k in ("idea", "cli-ui")}
    idea, cli = captions["idea"], captions["cli-ui"]
    assert idea and cli
    for words in ("planner chat", "Design Studio", "live demos", "brain", "fake mode"):
        assert words in idea.group(1), f"the idea-to-page caption lost {words!r}"
    for words in ("CLI and UI", "agent-first", "scripts", "--json"):
        assert words in cli.group(1), f"the CLI + UI caption lost {words!r}"
    # the title shows under the video; the long text sits behind a native "More" control
    for caption in (idea, cli):
        body = caption.group(1)
        title_end = body.index("</strong>")
        details = re.search(r'<details class="more"><summary>More</summary><div class="more-text">(.*?)</div></details>', body, re.S)
        assert details, "the long text is not behind <details class=\"more\">"
        assert details.start() > title_end, "the title must sit outside the details"
        assert len(details.group(1)) > 100
