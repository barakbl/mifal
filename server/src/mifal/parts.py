"""The parts of a repo and what checks each of them (#797, docs/repo-knowledge.md §2).

A *part* is a folder with its own manifest (`web/package.json`, `server/pyproject.toml`, `go.mod`, `Cargo.toml`) or the
loose scripts of a `scripts/` folder. `plan_coverage` says, per part and per kind (lint, typecheck, test), which command
covers it: the repo's own (`source: repo`), a zero-config baseline that lives in the generated check script
(`baseline`), or nothing (`none`). Everything here is deterministic: it reads files and never runs a command."""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .schemas import PartCommand

_SKIP_DIRS = frozenset({"node_modules", "dist", "build", "target", "vendor", "venv", "site-packages", "__pycache__"})
_MAX_DEPTH = 2
LOOSE_DIR = "scripts"
KINDS: tuple[str, ...] = ("lint", "typecheck", "test")

#: source file extensions per language (a changed file with one of them makes the part run)
LANG_EXTS: dict[str, tuple[str, ...]] = {
    "Python": (".py", ".pyi"),
    "TypeScript": (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".json"),
    "JavaScript": (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json"),
    "Go": (".go",),
    "Rust": (".rs",),
    "Shell": (".sh", ".bash"),
}
#: the files whose change can break a check of any part (manifests and tool config), matched by file name
CONFIG_NAMES: tuple[str, ...] = (
    "package.json", "tsconfig*.json", "pyproject.toml", "ruff.toml", ".ruff.toml", "mypy.ini", "setup.cfg", "setup.py",
    "pyrightconfig.json", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "*.lock", ".oxlintrc.json", ".eslintrc*",
    "eslint.config.*", "oxlint.json", "vite.config.*", "vitest.config.*",
)


@dataclass
class Part:
    dir: str  # repo-relative folder, "." for the root
    language: str
    manifest: str = ""  # the manifest file name; "" for loose scripts
    loose: bool = False
    data: dict[str, Any] = field(default_factory=dict)  # the parsed manifest (package.json / pyproject.toml)

    @property
    def label(self) -> str:
        return f"{self.dir}/" if self.dir != "." else "./"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}


def _js_language(d: Path, pkg: dict[str, Any]) -> str:
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    return "TypeScript" if (d / "tsconfig.json").is_file() or "typescript" in deps else "JavaScript"


def detect_parts(root: Path) -> list[Part]:
    """The parts of the repo at `root`: manifests up to two folders deep, then the loose scripts of `scripts/`
    (Python and Shell, each its own part) when no manifest part already covers that language there."""
    parts: list[Part] = []

    def scan(d: Path, rel: str, depth: int) -> None:
        names = {p.name for p in d.iterdir() if p.is_file()} if d.is_dir() else set()
        here = rel or "."
        if "package.json" in names:
            pkg = _read_json(d / "package.json")
            parts.append(Part(here, _js_language(d, pkg), "package.json", data=pkg))
        if "pyproject.toml" in names:
            parts.append(Part(here, "Python", "pyproject.toml", data=_read_toml(d / "pyproject.toml")))
        elif "setup.py" in names or "requirements.txt" in names:
            parts.append(Part(here, "Python", "requirements.txt" if "requirements.txt" in names else "setup.py"))
        if "go.mod" in names:
            parts.append(Part(here, "Go", "go.mod"))
        if "Cargo.toml" in names:
            parts.append(Part(here, "Rust", "Cargo.toml"))
        if depth >= _MAX_DEPTH:
            return
        try:
            subs = sorted(p for p in d.iterdir() if p.is_dir())
        except OSError:
            return
        for sub in subs:
            if sub.name.startswith(".") or sub.name in _SKIP_DIRS or sub.is_symlink():
                continue
            scan(sub, f"{rel}/{sub.name}" if rel else sub.name, depth + 1)

    try:
        scan(root, "", 0)
    except OSError:
        return parts
    loose = root / LOOSE_DIR
    if loose.is_dir():
        try:
            files = [p.name for p in loose.iterdir() if p.is_file()]
        except OSError:
            files = []
        for lang, exts in (("Python", (".py",)), ("Shell", (".sh", ".bash"))):
            if any(f.endswith(exts) for f in files) and not any(p.dir == LOOSE_DIR and p.language == lang for p in parts):
                parts.append(Part(LOOSE_DIR, lang, loose=True))
    return parts


# -- repo commands: which part a command covers ----------------------------------------------------

_TOOL_LANG = (
    ("JavaScript", re.compile(r"\b(npm|npx|pnpm|yarn|node|bun|vitest|jest|eslint|oxlint|tsc|playwright)\b")),
    ("Python", re.compile(r"\b(pytest|ruff|uv|python3?|mypy|pyright|flake8|pylint|tox|poetry)\b")),
    ("Go", re.compile(r"\bgo\b")),
    ("Rust", re.compile(r"\bcargo\b")),
    ("Shell", re.compile(r"\bshellcheck\b")),
)


def split_command(command: str) -> list[tuple[str, str]]:
    """`(folder, command)` segments of a shell command line: `cd web && npm test`, `(cd a && x) && (cd b && y)`,
    `npm --prefix web run lint`. The folder is "." when the command names none."""
    out: list[tuple[str, str]] = []
    cwd = "."
    for raw in re.split(r"\s*&&\s*|\s*;\s*", command.strip()):
        seg = raw.strip()
        reset = False
        if seg.startswith("("):
            seg, cwd = seg.lstrip("( ").strip(), "."
        if seg.endswith(")"):
            seg, reset = seg[:-1].strip(), True
        if not seg:
            if reset:
                cwd = "."
            continue
        m = re.match(r"^(?:cd|pushd)\s+(\S+)$", seg)
        if m:
            cwd = m.group(1).strip("'\"").removeprefix("./").rstrip("/") or "."
        else:
            seg_cwd = cwd
            pm = re.search(r"(?:--prefix|--directory|-C)[ =](\S+)", seg)
            if pm and cwd == ".":
                seg_cwd = pm.group(1).strip("'\"").removeprefix("./").rstrip("/") or "."
                seg = re.sub(r"\s*(?:--prefix|--directory|-C)[ =]\S+", "", seg, count=1)
            out.append((seg_cwd, seg))
        if reset:
            cwd = "."
    return out


def _lang_of_command(command: str) -> str | None:
    for lang, rx in _TOOL_LANG:
        if rx.search(command):
            return lang
    return None


def _same_family(lang: str, part_lang: str) -> bool:
    js = {"JavaScript", "TypeScript"}
    return lang == part_lang or (lang in js and part_lang in js)


def _assign(parts: list[Part], commands: Mapping[str, Any]) -> dict[tuple[str, str, str], tuple[str, str]]:
    """(dir, language, kind) -> (command, confidence) from the agent's repo-wide commands."""
    got: dict[tuple[str, str, str], tuple[str, str]] = {}
    for kind in KINDS:
        det = commands.get(kind)
        if det is None or not str(det.command).strip():
            continue
        conf = str(getattr(det, "confidence", "medium"))
        for cwd, seg in split_command(str(det.command)):
            lang = _lang_of_command(seg)
            here = [p for p in parts if p.dir == cwd and not p.loose]
            target = next((p for p in here if lang is None or _same_family(lang, p.language)), None)
            if target is None and cwd == "." and lang:
                same = sorted((p for p in parts if _same_family(lang, p.language)), key=lambda p: p.dir.count("/"))
                target = same[0] if same else None
            if target is None and here:
                target = here[0]
            if target is None:
                target = next((p for p in parts if p.dir == cwd), None)
            if target is None:
                target = Part(cwd, lang or "Other")
                parts.append(target)
            key = (target.dir, target.language, kind)
            prev = got.get(key)
            got[key] = (f"{prev[0]} && {seg}" if prev else seg, conf)
    return got


# -- baselines ----------------------------------------------------------------------------------------


def _py_tool_config(part: Part, root: Path, tool: str) -> bool:
    """The repo configures `tool` (ruff, mypy, pyright) for this Python part."""
    d = root / part.dir
    tool_cfg = (part.data.get("tool") or {}) if isinstance(part.data, dict) else {}
    if tool in tool_cfg:
        return True
    if tool == "ruff" and ((d / "ruff.toml").is_file() or (d / ".ruff.toml").is_file()):
        return True
    if tool == "mypy" and ((d / "mypy.ini").is_file() or (d / ".mypy.ini").is_file()):
        return True
    if tool == "pyright" and (d / "pyrightconfig.json").is_file():
        return True
    groups = (part.data.get("dependency-groups") or {}) if isinstance(part.data, dict) else {}
    deps: list[Any] = [x for g in groups.values() if isinstance(g, list) for x in g]
    project = part.data.get("project") or {} if isinstance(part.data, dict) else {}
    opt = project.get("optional-dependencies") or {} if isinstance(project, dict) else {}
    deps += [x for g in opt.values() if isinstance(g, list) for x in g]
    deps += list((tool_cfg.get("uv") or {}).get("dev-dependencies") or []) if isinstance(tool_cfg.get("uv"), dict) else []
    return any(isinstance(x, str) and re.match(rf"^{re.escape(tool)}\b", x.strip()) for x in deps)


def _pm_run(d: Path, script: str) -> str:
    if (d / "pnpm-lock.yaml").is_file():
        return f"pnpm run {script}"
    if (d / "yarn.lock").is_file():
        return f"yarn {script}"
    return f"npm run {script}"


def _manifest_command(part: Part, root: Path, kind: str) -> str | None:
    """The repo's own command for `kind` in this part, from its manifest scripts."""
    if part.language not in ("JavaScript", "TypeScript"):
        return None
    scripts = part.data.get("scripts") or {}
    if not isinstance(scripts, dict):
        return None
    d = root / part.dir
    if kind == "test":
        t = str(scripts.get("test") or "")
        return None if not t or "no test specified" in t else ("pnpm test" if (d / "pnpm-lock.yaml").is_file() else "npm test")
    names = ("lint",) if kind == "lint" else ("typecheck", "type-check", "tsc")
    name = next((n for n in names if n in scripts), None)
    return _pm_run(d, name) if name else None


def _tsconfig(part: Part, root: Path) -> str | None:
    d = root / part.dir
    return "tsconfig.json" if (d / "tsconfig.json").is_file() else None


def _baseline(part: Part, root: Path, kind: str) -> tuple[str, str, str] | None:
    """(command, confidence, note) of the zero-config baseline for `kind` in `part`, or None. A command runs in the
    part's folder, except the Python and Shell ones that name the folder themselves (they run from the repo root)."""
    lang = part.language
    here = part.dir
    if kind == "lint":
        if lang == "Python":
            if _py_tool_config(part, root, "ruff") and not part.loose:
                return ("uv run ruff check --output-format concise .", "high", "ruff is configured in this part")
            return (f"uvx ruff check --select F --output-format concise {shlex.quote(here)}", "medium",
                    "ruff's pyflakes rules (undefined names, unused imports, redefinitions)")
        if lang in ("JavaScript", "TypeScript"):
            return ("npx oxlint -f unix", "medium", "oxlint's default rules")
        if lang == "Go":
            return ("go vet ./...", "medium", "go vet")
        if lang == "Rust":
            return ("cargo clippy --message-format short", "medium", "cargo clippy")
        if lang == "Shell":
            files = "scripts/*.sh" if here == LOOSE_DIR else f"{shlex.quote(here)}/*.sh"
            return (f"if command -v shellcheck >/dev/null 2>&1; then shellcheck -f gcc {files}; fi", "low",
                    "shellcheck, when it is installed")
        return None
    if kind == "typecheck":
        if lang == "Go":  # compiles every package and its tests, writes no binary; the exit code decides (#1488)
            return ("go test -vet=off -run '^$' ./...", "medium", "go test -run '^$' (compiles the packages and their tests)")
        if lang == "Rust":
            return ("cargo check --all-targets --message-format short", "medium", "cargo check")
        if lang == "TypeScript" and (cfg := _tsconfig(part, root)):
            return (f"npx tsc --noEmit -p {shlex.quote(cfg)}", "medium", "tsc --noEmit")
        if lang == "Python" and not part.loose:
            if _py_tool_config(part, root, "pyright"):
                return ("uv run pyright", "medium", "pyright is configured in this part")
            if _py_tool_config(part, root, "mypy"):
                return ("uv run mypy .", "medium", "mypy is configured in this part")
    return None


def usual_test_command(part: Part, root: Path) -> str | None:
    """The command a language's own tooling runs the tests with (#1488): Go `go test ./...`, Rust `cargo test`, JavaScript the
    `test` script of its package.json. Python and the rest have none: there is no usual one. Nothing is run here."""
    if part.loose:
        return None
    if part.language == "Go":
        return "go test ./..."
    if part.language == "Rust":
        return "cargo test"
    return _manifest_command(part, root, "test")


def run_dir(row: PartCommand) -> str:
    """Where a part's command runs: its folder, except a baseline that names the folder itself (from the repo root)."""
    if row.source == "baseline" and (row.command.startswith("uvx ruff") or "shellcheck" in row.command):
        return "."
    return row.part


def plan_coverage(root: Path, commands: Mapping[str, Any], parts: list[Part] | None = None) -> list[PartCommand]:
    """Every (part, kind) with its command and source. `commands` are the explorer's repo-wide commands (anything with
    `.command` and `.confidence`, keyed test/lint/typecheck/...): a part they cover keeps them (`repo`); a part whose
    manifest has its own lint, typecheck or test script uses that (`repo`); the rest gets the baseline (`baseline`) or
    nothing (`none`, with a note)."""
    parts = list(parts) if parts is not None else detect_parts(root)
    assigned = _assign(parts, commands)
    rows: list[PartCommand] = []
    for part in sorted(parts, key=lambda p: (p.dir != ".", p.dir, p.language)):
        exts = list(LANG_EXTS.get(part.language, ()))
        for kind in KINDS:
            base: dict[str, Any] = {"part": part.dir, "language": part.language, "kind": kind, "exts": exts, "loose": part.loose}
            got = assigned.get((part.dir, part.language, kind))
            if got is not None:
                rows.append(PartCommand(command=got[0], confidence=got[1], source="repo", **base))  # type: ignore[arg-type]
                continue
            own = None if part.loose else _manifest_command(part, root, kind)
            if own:
                rows.append(PartCommand(command=own, confidence="high", source="repo", **base))
                continue
            has_files = bool(part.manifest) or part.loose  # a part made up from a command has no files to check
            bl = _baseline(part, root, kind) if kind != "test" and has_files else None
            if bl is not None:
                rows.append(PartCommand(command=bl[0], confidence=bl[1], source="baseline", note=bl[2], **base))  # type: ignore[arg-type]
                continue
            note = "Python: no type checker" if kind == "typecheck" and part.language == "Python" else ""
            rows.append(PartCommand(command="", confidence="low", source="none", note=note, **base))  # type: ignore[arg-type]
    return rows


def rows_for_kind(rows: list[PartCommand], kind: str) -> list[PartCommand]:
    """The rows of one kind that have a command (what a check script of that kind runs)."""
    return [r for r in rows if r.kind == kind and r.source != "none" and r.command.strip()]


def needs_parts_script(rows: list[PartCommand], kind: str) -> bool:
    """The per-part script is used for a kind when the repo has more than one part or a part runs a baseline: only it
    skips the parts a diff does not touch. A repo with one part and a command of its own keeps the plain script."""
    mine = rows_for_kind(rows, kind)
    many = len({(r.part, r.language) for r in rows}) > 1
    return kind in ("lint", "typecheck") and bool(mine) and (many or any(r.source == "baseline" for r in mine))


def part_label(row: PartCommand) -> str:
    return f"{row.part}/ ({row.language})" if row.part != "." else f"root ({row.language})"


def coverage_notes(rows: list[PartCommand]) -> list[str]:
    """The one notice after exploring: parts with no linter of their own, or no tests."""
    notes: list[str] = []
    for row in rows:
        if row.kind == "lint" and row.source == "baseline":
            notes.append(f"{part_label(row)} has no linter configured: the Lint step uses {row.note}")
        elif row.kind == "lint" and row.source == "none":
            notes.append(f"{part_label(row)} has no linter configured and no baseline: its files are not linted")
        elif row.kind == "test" and row.source == "none":
            why = f": {row.note}" if row.note else ""
            notes.append(f"{part_label(row)} has no tests configured{why}")
    return notes


def coverage_table_md(rows: list[PartCommand]) -> str:
    """The part × kind table for repo.md: `repo`, `baseline` or `none` per cell."""
    if not rows:
        return ""
    by_part: dict[tuple[str, str], dict[str, str]] = {}
    for r in rows:
        by_part.setdefault((r.part, r.language), {})[r.kind] = r.source
    lines = ["| Part | Language | Lint | Typecheck | Test |", "|---|---|---|---|---|"]
    for (part, lang), cells in by_part.items():
        lines.append(f"| {part} | {lang} | {cells.get('lint', 'none')} | {cells.get('typecheck', 'none')} | {cells.get('test', 'none')} |")
    return "\n".join(lines)
