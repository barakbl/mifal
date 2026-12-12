"""Surface inventory (R30), scenario tags (R38) and per-language coverage adapters (R39).

The scan is a deterministic, heuristic read of the sources; the survey agent may refine it. A surface id is
`kind:normalised-name`; a scenario under the net folder tags the surfaces it covers with `@surface:<id>`."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .schemas import LanguageGauges, SurfaceItem, SurfaceKind

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".mifal", "coverage"}
LANGUAGES = {".py": "python", ".ts": "typescript", ".tsx": "typescript", ".js": "javascript", ".jsx": "javascript",
             ".go": "go", ".rs": "rust", ".java": "java", ".rb": "ruby"}
MAX_FILE_BYTES = 400_000
TAG = re.compile(r"@surface:([a-z_]+:[^\s'\"`*]+)")


def surface_id(kind: str, name: str) -> str:
    return f"{kind}:{re.sub(r'[^a-z0-9/_.{}:-]+', '-', name.strip().lower()).strip('-')}"


@dataclass(frozen=True)
class Adapter:
    language: str
    tool: str
    reach_available: bool
    mutation_available: bool


_ADAPTERS = {
    "python": Adapter("python", "coverage.py", True, True),
    "typescript": Adapter("typescript", "istanbul", True, True),
    "javascript": Adapter("javascript", "istanbul", True, True),
}


def adapter_for(language: str) -> Adapter:
    """Python and TS/JS have a reach and mutation adapter; every other language shows both as not available."""
    return _ADAPTERS.get(language, Adapter(language, "", False, False))


def gauges_of(language: str) -> LanguageGauges:
    a = adapter_for(language)
    return LanguageGauges(language=a.language, reach_available=a.reach_available, mutation_available=a.mutation_available, tool=a.tool)


def source_files(root: Path, limit: int = 4000) -> list[Path]:
    out: list[Path] = []
    stack = [root]
    while stack and len(out) < limit:
        d = stack.pop()
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.is_dir():
                if p.name not in SKIP_DIRS and not p.name.startswith("."):
                    stack.append(p)
            elif p.suffix in LANGUAGES:
                out.append(p)
    return out


def languages_of(files: list[Path]) -> list[str]:
    """Languages by file count, most first (typescript and javascript are told apart, both have an adapter)."""
    return [lang for lang, _ in Counter(LANGUAGES[f.suffix] for f in files).most_common()]


_PATTERNS: list[tuple[SurfaceKind, re.Pattern[str]]] = [
    ("http_route", re.compile(r"""@\w+\.(?:get|post|put|patch|delete)\(\s*["']([^"']+)["']""")),
    ("http_route", re.compile(r"""\b(?:app|router)\.(?:get|post|put|patch|delete)\(\s*["'`]([^"'`]+)["'`]""")),
    ("cli_command", re.compile(r"""@\w+\.command\(\s*(?:name\s*=\s*)?["']([^"']+)["']""")),
    ("cli_command", re.compile(r"""\.command\(\s*["'`]([\w-]+)["'`]""")),
    ("web_page", re.compile(r"""<Route\s+[^>]*path=["']([^"']+)["']""")),
    ("web_action", re.compile(r"""data-action=["']([\w-]+)["']""")),
    ("tui_key", re.compile(r"""\bBINDINGS\b.*?Binding\(\s*["']([^"']+)["']""")),
    ("outside_call", re.compile(r"""["'`]https?://(?!localhost|127\.0\.0\.1)([\w.-]+)""")),
    ("file_or_db_write", re.compile(r"""\b(?:CREATE TABLE|INSERT INTO)\s+(?:IF NOT EXISTS\s+)?["`]?(\w+)""", re.I)),
]


def _area(root: Path, f: Path) -> str:
    parts = f.relative_to(root).parts
    return "/".join(parts[:2]) if len(parts) > 2 else (parts[0] if len(parts) > 1 else ".")


def scan_surfaces(root: Path, files: list[Path], folder: str, only: list[str] | None = None) -> list[SurfaceItem]:
    """Every surface found in `files` (the net folder itself is skipped), covered when a scenario tags it."""
    covered = scenario_tags(root / folder)
    found: dict[str, SurfaceItem] = {}
    for f in files:
        rel = f.relative_to(root).as_posix()
        if rel.startswith(folder.rstrip("/") + "/"):
            continue
        if only and not any(rel == p.rstrip("/") or rel.startswith(p.rstrip("/") + "/") for p in only):
            continue
        try:
            if f.stat().st_size > MAX_FILE_BYTES:
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for kind, pat in _PATTERNS:
            for m in pat.finditer(text):
                sid = surface_id(kind, m.group(1))
                if sid not in found:
                    found[sid] = SurfaceItem(id=sid, kind=kind, name=m.group(1), area=_area(root, f),
                                             status="covered" if sid in covered else "missing")
    return sorted(found.values(), key=lambda s: (s.kind, s.name))


def scenario_tags(folder: Path) -> set[str]:
    """Surface ids tagged by `@surface:<id>` in the scenarios (`*.spec.ts`) under the net folder."""
    tags: set[str] = set()
    if folder.is_dir():
        for f in folder.rglob("*.spec.ts"):
            try:
                tags.update(TAG.findall(f.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    return tags


def counts_by_kind(items: list[SurfaceItem]) -> dict[str, int]:
    return dict(Counter(i.kind for i in items))
