"""The repo's types and schemas that a demo's fake data should be shaped by (docs/design-studio.md).

`collect_schemas` scans the repo for type definitions (Python SQLModel / pydantic / TypedDict / dataclass classes, TypeScript
interfaces and types, Prisma models, SQL tables), scores each by how well its name and fields match the words of the
brief's data section, and returns the best few as source text. Nothing but source files is read: no env files, databases or
runtime state. The text goes through the repo's redactor."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import Project
from .design_limits import py_limits, ts_limits
from .runtime.redact import project_redactor

MAX_DEFS = 10
MAX_DEF_LINES = 40
MAX_TOTAL_BYTES = 12_000
_MAX_FILE = 300_000
_SKIP_DIRS = {
    "node_modules", "dist", "build", ".git", ".mifal", ".venv", "venv", "__pycache__", ".next", "target", "coverage",
    "vendor", ".sandbox", "tests", "test", "__tests__", "e2e", "migrations", "alembic",
}
_NEVER = (".env", ".db", ".sqlite", ".sqlite3", ".pem", ".key")
_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "each", "all", "are", "list", "page", "view", "data", "shown",
    "shows", "show", "item", "items", "screen", "state", "states", "user", "users", "name", "type", "id", "a", "of", "to",
    "in", "on", "is", "or", "an", "as", "by", "it", "its", "has", "have", "can", "per",
}

_PY_CLASS = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:|^@dataclass[^\n]*\nclass\s+(\w+)\b", re.M)
_PY_BASES = ("SQLModel", "BaseModel", "TypedDict", "Base", "DeclarativeBase", "Model", "Schema")
_TS_DEF = re.compile(r"^(?:export\s+)?(?:declare\s+)?(?:interface\s+(\w+)[^{=\n]*\{|type\s+(\w+)(?:<[^>]*>)?\s*=\s*\{)", re.M)
_PRISMA = re.compile(r"^model\s+(\w+)\s*\{", re.M)
_SQL = re.compile(r"^\s*create\s+table\s+(?:if\s+not\s+exists\s+)?[`\"']?(\w+)[`\"']?\s*\(", re.M | re.I)


@dataclass
class SchemaContext:
    text: str = ""
    files: list[str] = field(default_factory=list)
    truncated: bool = False
    names: list[str] = field(default_factory=list)


@dataclass
class _Def:
    name: str
    path: str
    text: str
    fields: list[str]
    score: float = 0.0
    #: `tickets 10 to 60; budget_usd above 0, at most 100; mode one of trial, explore`: worked out from the whole definition
    limits: str = ""


def _words(text: str) -> set[str]:
    """Lower-case stems of the identifiers and words in a text (`RunRecord` → run, record; `runs` → run)."""
    out: set[str] = set()
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
        for part in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", tok):
            w = part.lower()
            if len(w) < 3 or w in _STOP:
                continue
            out.add(_stem(w))
    return out


def _stem(w: str) -> str:
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "xes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        return w[:-1]
    return w


def _walk(root: Path):
    stack = [(root, 0)]
    count = 0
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
                if p.name not in _SKIP_DIRS and not p.name.startswith(".") and depth < 8:
                    stack.append((p, depth + 1))
            elif p.is_file() and not p.name.lower().startswith(_NEVER[0]) and not p.name.lower().endswith(_NEVER[1:]):
                count += 1
                if count > 20_000:
                    return
                yield p


def _block(lines: list[str], start: int, indent_based: bool) -> list[str]:
    """The lines of a definition: by indentation (Python) or by braces/parens (others), capped."""
    return _full_block(lines, start, indent_based)[:MAX_DEF_LINES]


def _full_block(lines: list[str], start: int, indent_based: bool) -> list[str]:
    """The same lines, not capped (the limits are read from all of them)."""
    out = [lines[start]]
    if indent_based:
        for ln in lines[start + 1:]:
            if ln.strip() and not ln.startswith((" ", "\t")):
                break
            out.append(ln)
    else:
        depth = lines[start].count("{") + lines[start].count("(") - lines[start].count("}") - lines[start].count(")")
        for ln in lines[start + 1:]:
            out.append(ln)
            depth += ln.count("{") + ln.count("(") - ln.count("}") - ln.count(")")
            if depth <= 0:
                break
    while out and not out[-1].strip():
        out.pop()
    return out


def _fields(block: list[str]) -> list[str]:
    names: list[str] = []
    for ln in block[1:]:
        m = re.match(r"\s*(?:readonly\s+)?(\w+)\??\s*[:=]|\s*(\w+)\s+(?:\w+)", ln)
        if m:
            names.append(m.group(1) or m.group(2))
    return names


def _defs_of(path: Path, rel: str, text: str) -> list[_Def]:
    out: list[_Def] = []
    lines = text.splitlines()
    suffix = path.suffix.lower()

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos)

    if suffix == ".py":
        limits = py_limits(text) if _PY_CLASS.search(text) else {}
        for m in _PY_CLASS.finditer(text):
            name = m.group(1) or m.group(3)
            bases = m.group(2) or "dataclass"
            if m.group(1) and not any(b in bases for b in _PY_BASES):
                continue
            start = line_of(m.start()) if m.group(1) else line_of(m.start()) + 1
            block = _block(lines, start, True)
            out.append(_Def(name, rel, "\n".join(block), _fields(block), limits=limits.get(name, "")))
    elif suffix in (".ts", ".tsx", ".d.ts"):
        for m in _TS_DEF.finditer(text):
            block = _block(lines, line_of(m.start()), False)
            full = _full_block(lines, line_of(m.start()), False)
            out.append(_Def(m.group(1) or m.group(2), rel, "\n".join(block), _fields(block), limits=ts_limits(text, full)))
    elif suffix == ".prisma":
        for m in _PRISMA.finditer(text):
            block = _block(lines, line_of(m.start()), False)
            out.append(_Def(m.group(1), rel, "\n".join(block), _fields(block)))
    elif suffix == ".sql":
        for m in _SQL.finditer(text):
            block = _block(lines, line_of(m.start()), False)
            out.append(_Def(m.group(1), rel, "\n".join(block), _fields(block)))
    return out


def _wanted(rel: str) -> bool:
    low = rel.lower()
    name = low.rsplit("/", 1)[-1]
    if name.endswith((".prisma", ".sql")):
        return True
    if name.endswith(".py"):
        return any(k in low for k in ("model", "schema", "types", "entities", "db"))
    if name.endswith((".ts", ".tsx")):
        return name.endswith(".d.ts") or any(k in low for k in ("/types", "types.", "/models", "/schema", "schema.", "/api/"))
    return False


#: repo root -> (when scanned, every type definition found); a repo walk costs more than the ranking (#780)
_DEFS: dict[str, tuple[float, list[_Def]]] = {}
_DEFS_TTL_S = 30.0
_clock = time.monotonic


def _repo_defs(root: Path) -> list[_Def]:
    """The type definitions of the repo, scanned once per `_DEFS_TTL_S` (a build and its change requests ask again soon)."""
    hit = _DEFS.get(str(root))
    if hit is not None and _clock() - hit[0] < _DEFS_TTL_S:
        return hit[1]
    defs = _scan_defs(root)
    _DEFS[str(root)] = (_clock(), defs)
    return defs


def collect_schemas(project: Project | Path, data_shown: str, extra_text: str = "") -> SchemaContext:
    """The repo's types most relevant to `data_shown` (the brief's data section, plus `extra_text`: screens, goals)."""
    root = project.root if isinstance(project, Project) else project
    wanted = _words(data_shown) | _words(extra_text)
    if not wanted:
        return SchemaContext()
    defs = _repo_defs(root)
    primary = _words(data_shown)
    for d in defs:
        name_w = _words(d.name)
        field_w = set().union(*(_words(f) for f in d.fields)) if d.fields else set()
        d.score = 3.0 * len(name_w & primary) + 1.5 * len(name_w & wanted) + 0.5 * len(field_w & wanted)
    ranked = sorted((d for d in defs if d.score >= 1.5), key=lambda d: (-d.score, d.path, d.name))
    chosen: list[_Def] = []
    seen: set[str] = set()
    used = 0
    truncated = False
    for d in ranked:
        key = f"{d.path}:{d.name}"
        if key in seen:
            continue
        size = len(d.text.encode("utf-8")) + len(d.path) + len(d.limits) + 8
        if len(chosen) >= MAX_DEFS or used + size > MAX_TOTAL_BYTES:
            truncated = True
            continue
        seen.add(key)
        chosen.append(d)
        used += size
    red = project_redactor(project) if isinstance(project, Project) else None
    parts = [f"### {d.name}  ({d.path})\n```\n{d.text}\n```" + (f"\n{d.limits}" if d.limits else "") for d in chosen]
    text = "\n\n".join(parts)
    if red is not None:
        text = red.text(text)
    return SchemaContext(text=text, files=sorted({d.path for d in chosen}), truncated=truncated, names=[d.name for d in chosen])


def _scan_defs(root: Path) -> list[_Def]:
    defs: list[_Def] = []
    for p in _walk(root):
        rel = p.relative_to(root).as_posix()
        if not _wanted(rel):
            continue
        try:
            if p.stat().st_size > _MAX_FILE:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        defs += _defs_of(p, rel, text)
    return defs
