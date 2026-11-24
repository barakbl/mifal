"""How deep a review went, measured from its trace (issue #25), not from what the reviewer says.

A review is *shallow* when the diff has more than `SHALLOW_LINES` changed lines and the reviewer opened no file
outside the diff's own files and their tests."""

from __future__ import annotations

import fnmatch
import json
import re
import shlex
from pathlib import Path, PurePosixPath

from ..schemas import ReviewDepth

SHALLOW_LINES = 50
_READ_TOOLS = ("Read", "Grep", "Glob")
_TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs"}


def is_test_path(path: str) -> bool:
    p = PurePosixPath(path)
    if any(part in _TEST_DIRS for part in p.parts[:-1]):
        return True
    name = p.name
    return name.startswith("test_") or ".test." in name or ".spec." in name or PurePosixPath(name).stem.endswith("_test")


def matches_paths(name: str, globs: list[str]) -> bool:
    """Git-pathspec-like match: `*` crosses `/`; `web/**` matches everything under `web/`."""
    for g in globs:
        g = g.strip().removeprefix("./")
        if not g:
            continue
        if g.endswith("/**"):
            base = g[:-3]
            if name == base or name.startswith(base + "/") or fnmatch.fnmatchcase(name, g):
                return True
            continue
        if g.startswith("**/") and fnmatch.fnmatchcase(name, g[3:]):
            return True
        if fnmatch.fnmatchcase(name, g) or name.startswith(g.rstrip("/") + "/"):
            return True
    return False


def _rel(value: str, worktree: Path | None) -> str:
    v = value.strip()
    if worktree is not None:
        root = str(worktree.resolve()).rstrip("/") + "/"
        for prefix in (root, str(worktree).rstrip("/") + "/"):
            if v.startswith(prefix):
                v = v[len(prefix):]
                break
    v = v.removeprefix("./")
    return v or "."


def _bash_paths(command: str) -> list[str]:
    """Paths named by `git show [rev:]path` and `git diff ... -- path` in a shell command."""
    out: list[str] = []
    for part in re.split(r"&&|\|\||;|\|", command):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        if len(words) < 3 or words[0] != "git":
            continue
        if words[1] == "show":
            for w in words[2:]:
                if w.startswith("-"):
                    continue
                out.append(w.split(":", 1)[1] if ":" in w else w)
        elif words[1] == "diff" and "--" in words:
            out += [w for w in words[words.index("--") + 1:] if not w.startswith("-")]
    return [p for p in out if p and not re.fullmatch(r"[0-9a-fA-F]{7,40}|HEAD[~^0-9]*", p)]


def _tool_paths(tool: str, tin: dict[str, object], worktree: Path | None) -> list[str]:
    def s(key: str) -> str | None:
        v = tin.get(key)
        return v if isinstance(v, str) and v else None

    if tool == "Read":
        v = s("file_path") or s("path")
        return [_rel(v, worktree)] if v else []
    if tool in ("Grep", "Glob"):
        base = s("path")
        pattern = s("pattern") if tool == "Glob" else None
        if pattern and not base:
            return [_rel(pattern, worktree)]
        if pattern and base:
            return [f"{_rel(base, worktree).rstrip('/')}/{pattern}"]
        return [_rel(base, worktree) if base else "."]
    if tool == "Bash":
        cmd = s("command")
        return [_rel(p, worktree) for p in _bash_paths(cmd)] if cmd else []
    return []


def trace_depth(
    trace_path: Path, diff_files: list[str], changed_lines: int, *, worktree: Path | None = None, offset: int = 0,
) -> ReviewDepth:
    """Depth of the trace entries from line `offset` on (a retry measures only its own attempt)."""
    files = set(diff_files)
    calls = 0
    inside: list[str] = []
    outside: list[str] = []
    try:
        lines = trace_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines[offset:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("kind") != "tool_use" or not isinstance(e.get("input"), dict):
            continue
        tool = str(e.get("tool") or "")
        paths = _tool_paths(tool, e["input"], worktree) if tool in (*_READ_TOOLS, "Bash") else []
        if tool in _READ_TOOLS or paths:
            calls += 1
        for p in paths:
            if p in files:
                if p not in inside:
                    inside.append(p)
            elif is_test_path(p) and p != ".":
                continue
            elif p not in outside:
                outside.append(p)
    return ReviewDepth(
        tool_calls=calls, files_outside=outside, files_in_diff=inside, changed_lines=changed_lines,
        shallow=changed_lines > SHALLOW_LINES and not outside,
    )


def retry_note(depth: ReviewDepth) -> str:
    read = ", ".join(depth.files_in_diff) or "the diff"
    return (
        f"\n\nYour review read only {read}. Read the code the change plugs into (its callers and what consumes its "
        "output) and review again."
    )
