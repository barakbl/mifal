"""Merge conflicts where both sides only added lines at the same place: keep both.

Two tickets that each add a test at the end of a file, a row to a table or a method to a class conflict for git, though
neither changed what the other wrote. In 16 merges replayed from December 2026, 99 of 148 conflicts were like this.
`keep_both` answers only when nothing suggests that the two sides did the same thing; any doubt leaves the file to the
Coder. It does not know what the code means: the caller runs the checks on the result.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import PurePosixPath

#: written by a tool as a whole: two halves of them are not a lock file
_GENERATED = re.compile(r"(^|/)(package-lock\.json|[^/]+\.lock)$")
_TEXT = {".md", ".mdx", ".txt", ".rst"}
_NAME = re.compile(
    r"\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:def|class|function|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
    r"|\s*[\"']?([A-Za-z_$][\w$.-]*)[\"']?\s*(?::|=(?!=)|\()"
)
_PAIRS = (("(", ")"), ("[", "]"), ("{", "}"))


def _split(text: str) -> list[str | tuple[str, str, str]] | None:
    """A `merge-file --diff3` result as plain text and `(ours, base, theirs)`; None when the markers do not add up."""
    out: list[str | tuple[str, str, str]] = []
    plain: list[str] = []
    sides: list[list[str]] = []
    for line in text.splitlines(keepends=True):
        mark = line[:7]
        if mark == "<<<<<<<" and line[7:8] == " ":
            if sides:
                return None
            out.append("".join(plain))
            plain, sides = [], [[]]
        elif sides and mark == "|||||||" and line[7:8] == " " and len(sides) == 1:
            sides.append([])
        elif sides and line.rstrip("\r\n") == "=======" and len(sides) == 2:
            sides.append([])
        elif sides and mark == ">>>>>>>" and line[7:8] == " ":
            if len(sides) != 3:
                return None
            ours, base, theirs = ("".join(s) for s in sides)
            out.append((ours, base, theirs))
            sides = []
        elif mark in ("<<<<<<<", "|||||||", ">>>>>>>"):
            return None  # the file itself holds something that looks like a marker
        else:
            (sides[-1] if sides else plain).append(line)
    if sides:
        return None
    out.append("".join(plain))
    return out


def _outer(side: str) -> list[str]:
    """The lines of a side at its smallest indentation: what it adds, without what is inside."""
    lines = [ln for ln in side.splitlines() if ln.strip()]
    depth = min((len(ln) - len(ln.lstrip()) for ln in lines), default=0)
    return [ln.strip() for ln in lines if len(ln) - len(ln.lstrip()) == depth]


def _same_thing(a: str, b: str) -> bool:
    """Both sides add the same line or the same name: they may be two versions of one thing."""
    def said(side: str) -> set[str]:
        return {ln for ln in _outer(side) if re.search(r"\w", ln) and not ln.startswith(("@", "```"))}

    def names(side: str) -> set[str]:
        return {m.group(1) or m.group(2) for ln in _outer(side) if (m := _NAME.match(ln))}

    return bool(said(a) & said(b)) or bool(names(a) & names(b))


def _whole(side: str) -> bool:
    return all(side.count(o) == side.count(c) for o, c in _PAIRS)


def _reads(path: str, text: str) -> bool:
    suffix = PurePosixPath(path).suffix
    try:
        if suffix == ".py":
            ast.parse(text)
        elif suffix == ".json":
            json.loads(text)
    except (SyntaxError, ValueError):
        return False
    return True


def keep_both(path: str, text: str) -> str | None:
    """The file with both sides of every conflict, the base branch's first; None when a person or a Coder must look.
    `text` is `git merge-file --diff3` of the branch (ours) and the base branch (theirs)."""
    if _GENERATED.search(path):
        return None
    parts = _split(text)
    if parts is None or not any(isinstance(p, tuple) for p in parts):
        return None
    prose = PurePosixPath(path).suffix in _TEXT
    out: list[str] = []
    for part in parts:
        if isinstance(part, str):
            out.append(part)
            continue
        ours, base, theirs = part
        if base or not ours.strip() or not theirs.strip() or _same_thing(ours, theirs):
            return None
        if not prose and not (_whole(ours) and _whole(theirs)):
            return None
        out.append(theirs if theirs.endswith("\n") else theirs + "\n")
        out.append(ours)
    merged = "".join(out)
    return merged if _reads(path, merged) else None
