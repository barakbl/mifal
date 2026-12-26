"""The repo's design profile (docs/design-studio.md, "Design profile and fake data").

Made once per repo and cached in `<repo>/.mifal/design/`:

    profile.md      a compact description of the app's look (tokens, fonts, spacing, radius, light/dark, components)
    design.css      a small self-contained stylesheet the demos include (`design-profile.css` in a demo)
    profile.json    meta: when, status (`ok` | `neutral`), fingerprint of the styling files it saw, screenshots, cost
    screenshots/    images of the real app the person uploaded (the profile agent and the Designer look at them)

`extract_styling` is deterministic (no agent): it finds the styling files and the tokens in them. A repo with nothing
recognisable gets a neutral profile without any agent run, and says so. Otherwise one read-only agent run writes the
profile and the CSS; mifal writes the files (the agent never does) and refuses CSS that loads anything."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Project
from .runtime.ports import AgentRequest
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.runindex import now_iso
from .settings import load_settings
from .util import atomic_write

log = logging.getLogger("mifal.design_profile")

PROFILE_MD = "profile.md"
DESIGN_CSS = "design.css"
PROFILE_JSON = "profile.json"
SCREENSHOTS = "screenshots"
#: the name the demo folder gets for the profile's CSS
DEMO_CSS = "design-profile.css"
PROFILE_HEADER = "# Design profile"
#: (max turns, timeout s, cost cap USD)
PROFILE_LIMITS = (25, 600, 1.0)
MAX_CSS_BYTES = 20_000
MAX_SHOT_BYTES = 5 * 1024 * 1024
MAX_SHOTS = 8
SHOT_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_SHOT_ID = re.compile(r"^[0-9a-f]{12}\.(png|jpg|webp)$")

_SKIP_DIRS = {
    "node_modules", "dist", "build", ".git", ".mifal", ".venv", "venv", "__pycache__", ".next", ".nuxt", "target",
    "coverage", "vendor", ".sandbox", "playwright-report", "test-results", "storybook-static",
}
_MAX_DEPTH = 7
_MAX_FILE = 200_000
_MAX_FILES = 400
_COMPONENTS = ("button", "card", "input", "table", "select", "dialog", "badge")

PROFILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"profile_md": {"type": "string"}, "css": {"type": "string"}},
    "required": ["profile_md", "css"],
}

NEUTRAL_PROFILE_MD = """# Design profile (neutral)

No recognisable styling was found in this repo, so demos use a neutral look.

- **Font**: the system font stack (`system-ui`), 16 px body, 1.5 line height; headings semibold.
- **Colours**: a grey scale with one blue accent; light by default and dark with `prefers-color-scheme: dark`.
- **Radius**: 8 px on cards, inputs and buttons.
- **Spacing**: a 4 px scale (4, 8, 12, 16, 24, 32).
- **Components**: filled accent buttons, outlined secondary buttons, cards with a 1 px border, inputs with a visible focus ring.
"""

NEUTRAL_CSS = """:root {
  color-scheme: light dark;
  --background: #ffffff; --foreground: #18181b; --muted: #f4f4f5; --muted-foreground: #52525b;
  --border: #e4e4e7; --primary: #2563eb; --primary-foreground: #ffffff; --destructive: #dc2626;
  --radius: 8px; --font-sans: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-6: 24px; --space-8: 32px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --background: #09090b; --foreground: #fafafa; --muted: #18181b; --muted-foreground: #a1a1aa;
    --border: #27272a; --primary: #3b82f6; --primary-foreground: #ffffff; --destructive: #f87171;
  }
}
body { margin: 0; background: var(--background); color: var(--foreground); font: 16px/1.5 var(--font-sans); }
"""

NEUTRAL_NOTE = "No recognisable styling found in this repo: demos use a neutral look."


class ProfileError(Exception):
    status = 409
    reason = "profile_error"


class ProfileBusy(ProfileError):
    reason = "profile_busy"


class BadScreenshot(ProfileError):
    status = 415
    reason = "bad_screenshot"


class ScreenshotTooBig(ProfileError):
    status = 413
    reason = "screenshot_too_big"


class TooManyScreenshots(ProfileError):
    reason = "too_many_screenshots"


class NoScreenshot(ProfileError):
    status = 404
    reason = "not_found"


# -- deterministic extraction ------------------------------------------------------------------------------------


@dataclass
class StylingFacts:
    #: styling files seen (repo-relative), each with a content hash
    files: dict[str, str] = field(default_factory=dict)
    light: dict[str, str] = field(default_factory=dict)  # custom property → value (`:root`, `@theme`)
    dark: dict[str, str] = field(default_factory=dict)  # custom property → value (`.dark`, dark media query)
    fonts: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)  # repo-relative component files
    deps: list[str] = field(default_factory=list)  # styling dependencies of package.json
    tailwind: bool = False

    @property
    def recognisable(self) -> bool:
        return bool(self.light or self.dark or self.fonts or self.tailwind)

    @property
    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for rel in sorted(self.files):
            h.update(f"{rel}\0{self.files[rel]}\n".encode())
        return h.hexdigest()[:24]

    def summary(self) -> str:
        """The facts as prompt text."""
        lines: list[str] = []
        if self.light:
            lines += ["Light tokens:"] + [f"- {k}: {v}" for k, v in list(self.light.items())[:80]]
        if self.dark:
            lines += ["Dark tokens:"] + [f"- {k}: {v}" for k, v in list(self.dark.items())[:80]]
        if self.fonts:
            lines.append("Fonts: " + ", ".join(self.fonts[:12]))
        if self.deps:
            lines.append("Styling dependencies: " + ", ".join(self.deps))
        if self.components:
            lines += ["Component files:"] + [f"- {c}" for c in self.components[:30]]
        return "\n".join(lines)


_VAR = re.compile(r"(--[\w-]+)\s*:\s*([^;{}]+?)\s*(?:;|$)")
_FONT_FAMILY = re.compile(r"font-family\s*:\s*([^;}{]+)[;}]", re.I)
_FACE = re.compile(r"@font-face\s*{[^}]*font-family\s*:\s*['\"]?([^;'\"}]+)", re.I)
_BLOCK = re.compile(r"([^{}]+){([^{}]*)}")
_TW_FILES = ("tailwind.config.js", "tailwind.config.ts", "tailwind.config.cjs", "tailwind.config.mjs")
_STYLE_DEPS = ("tailwindcss", "@tailwindcss/vite", "styled-components", "@emotion/react", "@mui/material", "bootstrap",
               "@chakra-ui/react", "@radix-ui/react-slot", "@base-ui/react", "shadcn", "class-variance-authority", "sass")


def _walk(root: Path):
    seen = 0
    stack = [(root, 0)]
    while stack:
        d, depth = stack.pop()
        try:
            entries = sorted(d.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for p in entries:
            if p.is_symlink():
                continue
            if p.is_dir():
                if p.name not in _SKIP_DIRS and not p.name.startswith(".") and depth < _MAX_DEPTH:
                    stack.append((p, depth + 1))
            elif p.is_file():
                seen += 1
                if seen > 20_000:
                    return
                yield p


def _read(p: Path) -> str | None:
    try:
        if p.stat().st_size > _MAX_FILE:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _add_vars(target: dict[str, str], body: str) -> None:
    for name, value in _VAR.findall(body):
        target.setdefault(name, " ".join(value.split())[:160])


def _parse_css(css: str, facts: StylingFacts) -> bool:
    """Collect tokens from a stylesheet. True when it declares any token, font or theme."""
    css = _strip_comments(css)
    found = False
    for sel, body in _BLOCK.findall(css):
        sel = " ".join(sel.split())
        if sel.endswith("@theme") or sel.startswith("@theme") or sel.startswith("@theme inline"):
            _add_vars(facts.light, body)
            found = found or bool(_VAR.search(body))
        elif re.search(r"(^|[\s,])\.dark\b|\[data-theme=['\"]?dark|\[data-mode=['\"]?dark", sel):
            _add_vars(facts.dark, body)
            found = found or bool(_VAR.search(body))
        elif re.search(r":root|^html\b|^body\b|\.light\b", sel):
            _add_vars(facts.light, body)
            found = found or bool(_VAR.search(body))
    # a dark `prefers-color-scheme` block nests `:root { … }`
    for m in re.finditer(r"@media[^{]*prefers-color-scheme\s*:\s*dark[^{]*{(.*?})\s*}", css, flags=re.S):
        for _sel, body in _BLOCK.findall(m.group(1)):
            _add_vars(facts.dark, body)
            found = found or bool(_VAR.search(body))
    for fam in _FACE.findall(css) + [m.split(",")[0].strip(" '\"") for m in _FONT_FAMILY.findall(css)]:
        fam = fam.strip()
        if fam and not fam.startswith("var(") and fam.lower() not in ("inherit", "initial") and fam not in facts.fonts:
            facts.fonts.append(fam)
            found = True
    return found


def extract_styling(root: Path) -> StylingFacts:
    """Find the styling files of a repo and the tokens in them. Reads nothing outside `root`, skips dependencies and
    build output, and never reads env files."""
    facts = StylingFacts()
    css_hits = 0
    for p in _walk(root):
        rel = p.relative_to(root).as_posix()
        name = p.name
        low = name.lower()
        if name in _TW_FILES or name == "components.json":
            text = _read(p)
            if text is not None:
                facts.files[rel] = _hash(text)
                facts.tailwind = facts.tailwind or name in _TW_FILES
            continue
        if name == "package.json" and rel.count("/") <= 1:
            text = _read(p)
            if text is None:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})} if isinstance(data, dict) else {}
            hit = [d for d in _STYLE_DEPS if d in deps]
            if hit:
                facts.deps = sorted(set(facts.deps) | set(hit))
                facts.tailwind = facts.tailwind or "tailwindcss" in hit
                facts.files[rel] = _hash(json.dumps(sorted(hit)))
            continue
        if low.endswith((".css", ".scss")) and css_hits < _MAX_FILES:
            text = _read(p)
            if text is not None and _parse_css(text, facts):
                facts.files[rel] = _hash(text)
                css_hits += 1
                if "@import \"tailwindcss\"" in text or "@import 'tailwindcss'" in text or "@theme" in text:
                    facts.tailwind = True
            continue
        if low == "index.html" and rel.count("/") <= 1:
            text = _read(p)
            if text is not None:
                fams = re.findall(r"fonts\.googleapis\.com/css2?\?family=([^&\"':]+)", text)
                if fams:
                    facts.files[rel] = _hash(text)
                    for f in fams:
                        f = f.replace("+", " ")
                        if f not in facts.fonts:
                            facts.fonts.append(f)
            continue
        stem = p.stem.lower()
        if "/components/ui/" in "/" + rel and p.suffix in (".tsx", ".jsx", ".vue", ".svelte") and stem in _COMPONENTS:
            facts.components.append(rel)
    facts.components.sort()
    return facts


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


# -- the CSS the agent wrote -------------------------------------------------------------------------------------

_UNSAFE_CSS = (
    (re.compile(r"@import", re.I), "it uses @import"),
    (re.compile(r"url\(\s*(?!['\"]?data:)", re.I), "it loads a URL (only data: is allowed)"),
    (re.compile(r"expression\s*\(|javascript:|behavior\s*:|-moz-binding", re.I), "it has script-like CSS"),
    (re.compile(r"</?style|<script", re.I), "it has HTML in it"),
)


def check_css(css: str) -> str | None:
    """Why this CSS cannot be written into a demo (None: it is fine)."""
    if not css.strip():
        return "the CSS is empty"
    if len(css.encode("utf-8")) > MAX_CSS_BYTES:
        return f"the CSS is over {MAX_CSS_BYTES // 1000} KB"
    for pattern, why in _UNSAFE_CSS:
        if pattern.search(css):
            return why
    return None


# -- the store ---------------------------------------------------------------------------------------------------

_TASKS: set[asyncio.Task[Any]] = set()
#: repo roots whose profile this process is making (a `running` flag in a file could outlive a restart)
_ACTIVE: set[str] = set()

#: repo root -> (when scanned, facts); `status` is polled (#780)
_FACTS: dict[str, tuple[float, StylingFacts]] = {}
_FACTS_TTL_S = 3.0
_clock = time.monotonic


def _recent_styling(root: Path) -> StylingFacts:
    hit = _FACTS.get(str(root))
    if hit is not None and _clock() - hit[0] < _FACTS_TTL_S:
        return hit[1]
    facts = extract_styling(root)
    _FACTS[str(root)] = (_clock(), facts)
    return facts


async def drain() -> None:
    """Wait for the background profile runs of this process (tests; a clean shutdown)."""
    while _TASKS:
        await asyncio.gather(*list(_TASKS), return_exceptions=True)


def _spawn(coro: Coroutine[Any, Any, None]) -> None:
    task = asyncio.get_running_loop().create_task(coro)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


class DesignProfileStore:
    def __init__(self, project: Project) -> None:
        self.project = project
        self.dir = project.mifal_dir / "design"

    # -- files ---------------------------------------------------------------------------------------------

    @property
    def shots_dir(self) -> Path:
        return self.dir / SCREENSHOTS

    def _meta(self) -> dict[str, Any]:
        try:
            data = json.loads((self.dir / PROFILE_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_meta(self, meta: dict[str, Any]) -> None:
        atomic_write(self.dir / PROFILE_JSON, json.dumps(meta, indent=2))

    def exists(self) -> bool:
        return (self.dir / PROFILE_MD).is_file() and (self.dir / DESIGN_CSS).is_file()

    def profile_text(self) -> str:
        """The profile for a prompt: the made one, or the neutral one when none was made yet."""
        try:
            return (self.dir / PROFILE_MD).read_text(encoding="utf-8").strip() if self.exists() else NEUTRAL_PROFILE_MD.strip()
        except OSError:
            return NEUTRAL_PROFILE_MD.strip()

    def css_text(self) -> str:
        try:
            return (self.dir / DESIGN_CSS).read_text(encoding="utf-8") if self.exists() else NEUTRAL_CSS
        except OSError:
            return NEUTRAL_CSS

    def fingerprint(self) -> str:
        return str(self._meta().get("fingerprint", ""))

    def screenshots(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in sorted(self.shots_dir.glob("*")) if self.shots_dir.is_dir() else []:
            if p.is_file() and not p.is_symlink() and _SHOT_ID.match(p.name):
                out.append({"id": p.name, "name": str(self._meta().get("shot_names", {}).get(p.name, p.name)), "bytes": p.stat().st_size})
        return out

    def screenshot_paths(self) -> list[Path]:
        return [self.shots_dir / s["id"] for s in self.screenshots()]

    # -- state ----------------------------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """What the settings card shows. One scan of the styling files (remembered for `_FACTS_TTL_S`: the card is polled
        every 3 s), no agent."""
        meta = self._meta()
        exists = self.exists()
        facts = _recent_styling(self.project.root)
        shots = self.screenshots()
        shot_ids = sorted(s["id"] for s in shots)
        changed = sorted(set(facts.files) ^ set(meta.get("files", {}))) if exists else []
        for rel, h in facts.files.items():
            if exists and rel in meta.get("files", {}) and meta["files"][rel] != h:
                changed.append(rel)
        changed = sorted(set(changed))
        shots_changed = exists and shot_ids != sorted(meta.get("screenshot_ids", []))
        stale = exists and (facts.fingerprint != meta.get("fingerprint") or shots_changed)
        running = str(self.project.root) in _ACTIVE
        status = str(meta.get("status", "")) if exists else "missing"
        note = NEUTRAL_NOTE if status == "neutral" else (
            "" if exists else ("This repo has no recognisable styling: the profile will be neutral." if not facts.recognisable else "")
        )
        return {
            "exists": exists, "status": status, "made_at": meta.get("made_at"), "stale": bool(stale),
            "changed_files": changed[:20] + (["screenshots"] if shots_changed else []),
            "note": note, "summary": _summary_of(self.profile_text()) if exists else "",
            "css_bytes": len(self.css_text().encode("utf-8")) if exists else 0, "screenshots": shots,
            "running": running, "error": str(meta.get("error") or "") or None,
            "recognisable": facts.recognisable, "cost_usd": float(meta.get("cost_usd", 0.0)),
        }

    # -- screenshots -------------------------------------------------------------------------------------------

    def add_screenshot(self, name: str, data: bytes, content_type: str) -> dict[str, Any]:
        ext = SHOT_TYPES.get(content_type.split(";")[0].strip().lower())
        if ext is None or _sniff(data) != ext:
            raise BadScreenshot("a screenshot must be a PNG, JPEG or WebP image")
        if len(data) > MAX_SHOT_BYTES:
            raise ScreenshotTooBig(f"a screenshot can be at most {MAX_SHOT_BYTES // (1024 * 1024)} MB")
        if len(self.screenshots()) >= MAX_SHOTS:
            raise TooManyScreenshots(f"at most {MAX_SHOTS} screenshots: remove one first")
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        sid = f"{secrets.token_hex(6)}.{ext}"
        path = self.shots_dir / sid
        path.write_bytes(data)
        meta = self._meta()
        meta.setdefault("shot_names", {})[sid] = (name or sid).strip()[:80] or sid
        self._write_meta(meta)
        return {"id": sid, "name": meta["shot_names"][sid], "bytes": len(data)}

    def screenshot_path(self, sid: str) -> Path:
        if not _SHOT_ID.match(sid):
            raise NoScreenshot("no such screenshot")
        path = self.shots_dir / sid
        if not path.is_file() or path.is_symlink():
            raise NoScreenshot("no such screenshot")
        return path

    def remove_screenshot(self, sid: str) -> None:
        self.screenshot_path(sid).unlink()
        meta = self._meta()
        if isinstance(meta.get("shot_names"), dict) and meta["shot_names"].pop(sid, None) is not None:
            self._write_meta(meta)

    # -- making the profile -----------------------------------------------------------------------------------

    def refresh(self, agents: Any) -> dict[str, Any]:
        """Start making (or remaking) the profile. A repo with nothing recognisable gets the neutral profile at once."""
        key = str(self.project.root)
        if key in _ACTIVE:
            raise ProfileBusy("the design profile is being made: wait for it")
        facts = extract_styling(self.project.root)
        if not facts.recognisable:
            self._write(facts, status="neutral", profile_md=NEUTRAL_PROFILE_MD, css=NEUTRAL_CSS, cost=0.0, error=None)
            return self.status()
        _ACTIVE.add(key)
        try:
            _spawn(self._run(agents, facts, key))
        except BaseException:
            _ACTIVE.discard(key)
            raise
        return self.status()

    def _write(self, facts: StylingFacts, *, status: str, profile_md: str, css: str, cost: float, error: str | None) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        meta = self._meta()
        atomic_write(self.dir / PROFILE_MD, profile_md.strip() + "\n")
        atomic_write(self.dir / DESIGN_CSS, css.strip() + "\n")
        meta.update({
            "made_at": now_iso(), "status": status, "fingerprint": facts.fingerprint, "files": facts.files,
            "screenshot_ids": sorted(s["id"] for s in self.screenshots()), "cost_usd": cost, "error": error,
        })
        self._write_meta(meta)

    def _fail(self, message: str) -> None:
        meta = self._meta()
        meta["error"] = project_redactor(self.project).text(message)[:1000]
        self.dir.mkdir(parents=True, exist_ok=True)
        self._write_meta(meta)

    def prompt(self, facts: StylingFacts) -> str:
        shots = self.screenshot_paths()
        lines = [
            PROFILE_HEADER, "",
            "Describe how this app looks so that demos of new features look like it. Read the styling files below "
            "(and the component files) with Read, Grep and Glob; do not write files.", "",
            "## What mifal found", "", facts.summary() or "(no tokens found)", "",
            "## Styling files", "", *[f"- {f}" for f in sorted(facts.files)[:60]], "",
        ]
        if shots:
            lines += ["## Screenshots of the real app", "", "Read these images and match what you see:", ""]
            lines += [f"- {p}" for p in shots] + [""]
        lines += [
            "## Answer", "",
            "Reply with the structured result:", "",
            "- `profile_md`: a compact Markdown profile (under 80 lines): colour tokens in light and dark, fonts, type scale, "
            "spacing, radius, shadows, and how buttons, cards, inputs and tables look (heights, padding, borders, states).",
            "- `css`: one small self-contained stylesheet (under 12 KB) of the app's tokens as `:root` custom properties with a "
            "`.dark` override and `prefers-color-scheme: dark` fallback, plus base styles for `body`, headings, `.btn`, "
            ".card, `.input` and `table` that look like the real app. Use `var(--…)` tokens. No `@import`, no `url()` "
            "(except `data:`), no remote fonts: use system fonts as a fallback for any font the demo cannot load.",
        ]
        return "\n".join(lines)

    async def _run(self, agents: Any, facts: StylingFacts, key: str) -> None:
        try:
            turns, timeout, cap = PROFILE_LIMITS
            step_dir = self.project.mifal_dir / "runtime" / "design-profile"
            step_dir.mkdir(parents=True, exist_ok=True)
            shots_dir = self.shots_dir
            req = AgentRequest(
                step_dir=step_dir, cwd=self.project.root, role="researcher", agent_file=None, node_name="Design profile",
                system_prompt="You describe the look of an app for the designers who build demos of new features.",
                prompt=self.prompt(facts), model=load_settings(self.project).default_model, tools=list(READ_ONLY_TOOLS),
                max_turns=turns, timeout_s=timeout, max_budget_usd=cap, effort="low", output_schema=PROFILE_SCHEMA,
                read_dirs=[shots_dir] if shots_dir.is_dir() else [],
            )
            try:
                result = await agents.run(req, _no_trace)
            except Exception as exc:  # noqa: BLE001 - recorded in the profile state; the old profile stays
                log.exception("design profile: the agent run failed")
                self._fail(f"{type(exc).__name__}: {exc}")
                return
            if result.status != "ok" or not isinstance(result.structured, dict):
                self._fail(result.error or result.limit or "the agent gave no profile")
                return
            md = str(result.structured.get("profile_md") or "").strip()
            css = str(result.structured.get("css") or "")
            red = project_redactor(self.project)
            md, css = red.text(md), red.text(css)
            why = check_css(css) or ("the profile is empty" if not md else None)
            if why is not None:
                self._fail(f"the profile was not accepted: {why}")
                return
            self._write(facts, status="ok", profile_md=md, css=css, cost=round(result.cost_usd, 6), error=None)
        finally:
            _ACTIVE.discard(key)


def _no_trace(_entry: Any) -> None:  # the profile run keeps no trace
    return None


def _sniff(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _summary_of(md: str) -> str:
    """The first lines of the profile that are not headings: what the card shows."""
    lines = [ln.strip() for ln in md.splitlines() if ln.strip() and not ln.startswith("#")]
    return "\n".join(lines[:6])[:600]


# -- the demo's own theme (#1503) -------------------------------------------------------------------------------

_THEME_STEMS = ("theme", "tokens", "palette", "brand")
_LOOK_DECL = re.compile(r"(?:^|[;{\s])(?:--[\w-]+|color|background(?:-color)?|font(?:-family)?)\s*:", re.I)


def _squash(css: str) -> str:
    return "".join(_strip_comments(css).split()).lower()


def own_theme(demo: Path | None, look_css: str) -> str | None:
    """The path (relative to the demo folder) of the demo's own theme file, or None. A theme file is a plain `.css` file
    named theme, tokens, palette or brand that sets colors, fonts or custom properties and differs from the neutral css and
    from the repo's profile css (`look_css`); else a changed `design-profile.css`, only when the repo look is neutral.
    A `style.css` alone is not one: every demo has it."""
    from .design_docs import plain_files  # late: design_docs imports a module that imports this one

    files = plain_files(demo)
    neutral, repo = _squash(NEUTRAL_CSS), _squash(look_css)

    def theme_like(rel: str) -> bool:
        return rel.lower().endswith(".css") and any(s in Path(rel).stem.lower() for s in _THEME_STEMS)

    def read(rel: str) -> str | None:
        return _read(files[rel])

    for rel in sorted((r for r in files if theme_like(r)), key=lambda r: (Path(r).name.lower() != "theme.css", r)):
        text = read(rel)
        if text is None or not _LOOK_DECL.search(_strip_comments(text)):
            continue
        if _squash(text) not in (neutral, repo):
            return rel
    if "design-profile.css" in files and repo == neutral:
        text = read("design-profile.css")
        if text is not None and _squash(text) != neutral:
            return "design-profile.css"
    return None
