"""Parts of a tree against the parts the profile knows (#1488, docs/repo-knowledge.md §2 "A part that appears later").

Everything here is pure: it reads files and compares rows, it never runs a command and never calls a model.
- `refresh_rows`: the profile's part rows brought up to date with a tree (new parts added, vanished ones dropped);
- `uncovered`: the rows a check command does not reach, for the changed files (the step runs them next to the check);
- `unchecked` / `unchecked_text`: changed code that no check of that kind looked at (`not checked: go/ (Go), 38 files`);
- `all_documents`: whether every changed file is a document (only then a step may say "docs only")."""

from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .parts import (
    CONFIG_NAMES, KINDS, LANG_EXTS, LOOSE_DIR, Part, _assign, _lang_of_command, part_label, plan_coverage, split_command,
    usual_test_command, detect_parts,
)
from .schemas import PartCommand

DOC_EXTS: tuple[str, ...] = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".txt")
_DOC_STEMS = frozenset({"LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS", "CHANGELOG", "CONTRIBUTING", "README", "CODEOWNERS"})
#: `.txt` files that are not documents: they configure a build
_NOT_DOCS = ("requirements*.txt", "constraints*.txt", "CMakeLists.txt")
#: the languages that have a typecheck of their own (a part of another language never counts as unchecked for it)
_TYPECHECKED = frozenset({"Go", "Rust", "TypeScript"})
#: source files of a language mifal has no part for, outside every part's own extensions
_OTHER_CODE_EXTS = frozenset({".rb", ".java", ".kt", ".kts", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".php", ".swift", ".scala",
                              ".ex", ".exs", ".lua", ".dart", ".zig", ".pl", ".r"})
_CODE_EXTS = frozenset(e for lang, exts in LANG_EXTS.items() for e in exts if e != ".json") | _OTHER_CODE_EXTS


def is_document(path: str) -> bool:
    """A text or doc file: `.md .mdx .markdown .rst .adoc .txt` and LICENSE-like names. Images and config are not documents."""
    name = posixpath.basename(path)
    if any(fnmatch.fnmatch(name, pat) for pat in _NOT_DOCS) or any(fnmatch.fnmatch(name, pat) for pat in CONFIG_NAMES):
        return False
    return name.lower().endswith(DOC_EXTS) or name.split(".")[0].upper() in _DOC_STEMS


def all_documents(changed: list[str] | None) -> bool:
    """True when there are changed files and every one is a document; an unknown diff (None) is not."""
    return bool(changed) and all(is_document(f) for f in changed or [])


def _belongs(row: PartCommand, path: str, dirs: list[str]) -> bool:
    """The file is one this part is responsible for (the same rule as the generated check script)."""
    d = row.part
    if d != "." and not path.startswith(d + "/"):
        return False
    if row.part == "." and any(path.startswith(x + "/") for x in dirs if x != "."):
        return False
    if row.loose and posixpath.dirname(path) != d:
        return False
    base = posixpath.basename(path)
    return not row.exts or path.endswith(tuple(row.exts)) or any(fnmatch.fnmatch(base, c) for c in CONFIG_NAMES)


def part_files(rows: list[PartCommand], row: PartCommand, changed: list[str]) -> list[str]:
    dirs = sorted({r.part for r in rows})
    return [f for f in changed if _belongs(row, f, dirs)]


def _key(r: PartCommand) -> tuple[str, str]:
    return (r.part, r.language)


def refresh_rows(
    old: list[PartCommand], root: Path, commands: Mapping[str, Any], *, branch: str = "", keep_removed: bool = False,
) -> list[PartCommand]:
    """The rows `old` would be for the tree at `root`.

    A part that still exists keeps its old rows, except that a `none` lint or typecheck row takes a baseline the part has now
    (a Go part gained one). A new part gets the rows of `plan_coverage`; its test row waits for a trial (a command mifal has
    not tried is not run). A part whose folder is gone is dropped (`keep_removed`: kept, delivery only adds). `branch` marks
    the new rows as brought by that branch (`pending_branch`)."""
    new = plan_coverage(root, commands)
    new = [r for r in new if r.part == "." or (root / r.part).is_dir()]  # a command that names a folder that is gone
    known = {_key(r) for r in old}
    old_by = {(r.part, r.language, r.kind): r for r in old}
    out: list[PartCommand] = []
    seen: set[tuple[str, str]] = set()
    parts = {p.dir + "\0" + p.language: p for p in detect_parts(root)}
    for n in new:
        seen.add(_key(n))
        if _key(n) not in known:
            row = n
            if n.kind == "test":
                part = parts.get(n.part + "\0" + n.language)
                usual = usual_test_command(part, root) if part is not None else None
                if n.source == "repo" and usual is not None and n.command == usual:  # mifal's own guess: it is tried first
                    row = n.model_copy(update={"command": "", "source": "none", "confidence": "low", "note": ""})
            out.append(row.model_copy(update={"pending_branch": branch}) if branch else row)
            continue
        o = old_by.get((n.part, n.language, n.kind))
        if o is None:
            out.append(n)
        elif o.source == "none" and n.source != "none" and n.kind != "test":
            out.append(n.model_copy(update={"pending_branch": o.pending_branch}))
        else:
            out.append(o)
    if keep_removed:
        out += [r for r in old if _key(r) not in seen]
    return sorted(out, key=lambda r: (r.part != ".", r.part, r.language, KINDS.index(r.kind)))


def new_parts(known: list[PartCommand], rows: list[PartCommand], branch: str = "") -> set[tuple[str, str]]:
    """The (part, language) of `rows` that are new in this ticket: the profile (`known`) did not have them, or it has them as
    brought by this ticket's `branch` and the base has not confirmed them. The root part never counts."""
    have = {_key(r) for r in known}
    mine = {_key(r) for r in known if branch and r.pending_branch == branch}
    return {_key(r) for r in rows if r.part != "." and (_key(r) not in have or _key(r) in mine)}


def same_rows(a: list[PartCommand], b: list[PartCommand]) -> bool:
    return [r.model_dump() for r in a] == [r.model_dump() for r in b]


TRIED = "tried "  # a failed trial's note starts with it: only a new explore tries that part's tests again


def untried_test_rows(rows: list[PartCommand], root: Path) -> list[tuple[PartCommand, str]]:
    """(test row, usual command) of each part whose usual test command mifal has not tried yet: a `none` test row whose note
    does not say a trial failed. Nothing is run here."""
    parts = {p.dir + "\0" + p.language: p for p in detect_parts(root)}
    out: list[tuple[PartCommand, str]] = []
    for r in rows:
        if r.kind != "test" or r.source != "none" or r.extra or r.note.startswith(TRIED):
            continue
        part = parts.get(r.part + "\0" + r.language)
        usual = usual_test_command(part, root) if part is not None else None
        if usual:
            out.append((r, usual))
    return out


def reached(rows: list[PartCommand], kind: str, command: str) -> set[tuple[str, str]] | None:
    """The parts (dir, language) a repo-wide `command` of `kind` runs in; None when it names no tool and no folder, so that it
    may cover everything (a `make check`)."""
    if not command.strip():
        return set()
    segs = split_command(command)
    if any(cwd == "." and _lang_of_command(seg) is None for cwd, seg in segs):
        return None
    parts = [Part(r.part, r.language, manifest="" if r.loose else "x", loose=r.loose) for r in {_key(r): r for r in rows}.values()]
    det = type("Det", (), {"command": command, "confidence": "medium"})()
    got = _assign(parts, {kind: det})
    return {(d, lang) for (d, lang, k) in got if k == kind}


def uncovered(
    rows: list[PartCommand], kind: str, command: str, changed: list[str] | None, *, script_parts: "list[PartCommand] | set[tuple[str, str]] | None" = None,
) -> list[PartCommand]:
    """The rows of `kind` that have a command, whose files changed (all of them when the diff is unknown) and that neither the
    repo-wide `command` nor the per-part script reaches (`script_parts`: its rows, or the (part, language) pairs its table names)."""
    covered = reached(rows, kind, command)
    if covered is None:
        return []
    if isinstance(script_parts, set):
        covered = covered | script_parts
    else:
        covered = covered | {_key(r) for r in (script_parts or []) if r.kind == kind and r.source != "none" and r.command.strip()}
    out: list[PartCommand] = []
    for r in rows:
        if r.kind != kind or r.source == "none" or not r.command.strip() or _key(r) in covered:
            continue
        if changed is not None and not part_files(rows, r, changed):
            continue
        out.append(r)
    return out


@dataclass(frozen=True)
class Unchecked:
    label: str  # "go/ (Go)", "other files"
    files: int


def _owner(rows: list[PartCommand], path: str) -> PartCommand | None:
    """The part the file belongs to: the deepest part folder that holds it and whose language the file is code of."""
    dirs = sorted({r.part for r in rows})
    best: PartCommand | None = None
    for r in {_key(r): r for r in rows}.values():
        if not _belongs(r, path, dirs):
            continue
        if best is None or (r.part != "." and (best.part == "." or r.part.count("/") > best.part.count("/"))):
            best = r
    return best


def _kind_applies(row: PartCommand, kind: str) -> bool:
    if row.language == "Other":
        return False
    if kind == "typecheck":
        return row.language in _TYPECHECKED
    if kind == "test":
        return not row.loose and row.language != "Shell"
    return True


def unchecked(changed: list[str] | None, rows: list[PartCommand], kind: str,
              unreached: set[tuple[str, str]] | None = None) -> list[Unchecked]:
    """Changed code that no `kind` check looked at, per part: files that are not documents and belong to a part with no command
    of this kind, or are source files of no part at all. `unreached`: parts a repo-wide command that names no tool does not
    reach for sure (a new part under `make lint`): they count as having no command."""
    if not changed:
        return []
    counts: dict[str, int] = {}
    has = {_key(r) for r in rows if r.kind == kind and r.source != "none" and r.command.strip()} - (unreached or set())
    by_part = {_key(r): r for r in rows}
    for f in changed:
        if is_document(f):
            continue
        owner = _owner(rows, f)
        if owner is None:
            if posixpath.splitext(f)[1].lower() in _CODE_EXTS:
                counts["other files"] = counts.get("other files", 0) + 1
            continue
        row = by_part[_key(owner)]
        if _key(owner) in has or not _kind_applies(row, kind):
            continue
        label = part_label(row)
        counts[label] = counts.get(label, 0) + 1
    return [Unchecked(k, v) for k, v in counts.items()]


NOT_CHECKED_PREFIX = "not checked:"


def says_not_checked(summary: str | None) -> bool:
    """Whether a step summary carries the `not checked: ...` text (a skipped step with it is still shown to people and reviewers)."""
    return NOT_CHECKED_PREFIX in (summary or "")


def unchecked_text(groups: list[Unchecked], reasons: Mapping[str, str] | None = None) -> str:
    """`not checked: go/ (Go), 38 files` (several parts are joined with `; `); a part with a reason in `reasons` gets `: reason`."""
    if not groups:
        return ""
    bits = []
    for g in groups:
        why = (reasons or {}).get(g.label, "")
        bits.append(f"{g.label}, {g.files} file{'s' if g.files != 1 else ''}" + (f": {why}" if why else ""))
    return f"{NOT_CHECKED_PREFIX} " + "; ".join(bits)


__all__ = [
    "DOC_EXTS", "LOOSE_DIR", "Unchecked", "all_documents", "is_document", "part_files", "refresh_rows", "same_rows",
    "TRIED", "NOT_CHECKED_PREFIX", "says_not_checked", "unchecked", "unchecked_text", "uncovered", "untried_test_rows", "reached",
]
