"""The Lab's main measure `file_match` (#1388, docs/lab.md "The measure"): how well a plan names the files the merged change
really touched. Pure: no git, no model, no clock.

With P the code files the plan names and M the code files of the merged change, `file_match = 2 x |P and M| / (|P| + |M|)`,
from 0 to 1. Only code files count (tests, docs, lock files and generated files do not: `code_files.is_code_file`). A rename
in the merged change counts as two paths in M, the old one and the new one. A plan without code files gets 0.

A plan may list a directory or a glob (`server/src/`, `web/**/*.tsx`). It then stands for the code files it covers, among the
files at the start commit and the merged files, so a broad entry costs precision and cannot be gamed."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .code_files import is_code_file
from .runtime.where_to_look import covers

_GLOB_CHARS = "*?[{"


@dataclass(frozen=True)
class Match:
    """`file_match`, and the two shares that explain it (they never decide): `recall` is the share of the merged files the plan
    named, `precision` the share of the planned files that were changed."""

    file_match: float
    recall: float
    precision: float
    planned: tuple[str, ...]  # P, sorted
    merged: tuple[str, ...]  # M, sorted
    hit: tuple[str, ...]  # P and M, sorted

    def as_dict(self) -> dict[str, object]:
        return {
            "file_match": self.file_match, "recall": self.recall, "precision": self.precision,
            "planned": list(self.planned), "merged": list(self.merged), "hit": list(self.hit),
        }


def clean_path(path: str, prefixes: Iterable[str] = ()) -> str:
    """A path as the plan wrote it, made relative to the repo: no `./`, no copy prefix, no leading slash."""
    p = path.strip().replace("\\", "/")
    for prefix in sorted((x.rstrip("/") + "/" for x in prefixes if x), key=len, reverse=True):
        if p.startswith(prefix):
            p = p[len(prefix):]
            break
    while p.startswith("./"):
        p = p[2:]
    return re.sub(r"/{2,}", "/", p).lstrip("/")


def planned_files(plan_files: Iterable[str], universe: Iterable[str] = (), prefixes: Iterable[str] = ()) -> list[str]:
    """P: the code files of the plan, made relative, with a directory or a glob expanded to the code files of `universe` it
    covers, no repeats, sorted."""
    known = sorted({clean_path(f) for f in universe if f})
    out: set[str] = set()
    for raw in plan_files:
        if not isinstance(raw, str):
            continue
        entry = clean_path(raw, prefixes)
        if not entry:
            continue
        broad = entry.endswith("/") or any(ch in entry for ch in _GLOB_CHARS) or any(f.startswith(entry + "/") for f in known)
        if broad:
            out.update(f for f in known if is_code_file(f) and covers([entry], f))
        elif is_code_file(entry):
            out.add(entry)
    return sorted(out)


def merged_files(merged: Iterable[str], renames: Iterable[tuple[str, str]] = ()) -> list[str]:
    """M: the code files of the merged change, and the old path of each rename (when it is a code file), sorted."""
    out = {clean_path(f) for f in merged if is_code_file(f)}
    out.update(clean_path(old) for _new, old in renames if old and is_code_file(old))
    return sorted(p for p in out if p)


def file_match(
    plan_files: Iterable[str], merged: Iterable[str], renames: Iterable[tuple[str, str]] = (), universe: Iterable[str] = (),
    prefixes: Iterable[str] = (),
) -> Match:
    """The measure for one plan against one merged change."""
    p = planned_files(plan_files, [*universe, *merged], prefixes)
    m = merged_files(merged, renames)
    hit = sorted(set(p) & set(m))
    score = 2 * len(hit) / (len(p) + len(m)) if p and m else 0.0
    return Match(
        file_match=score, recall=len(hit) / len(m) if m else 0.0, precision=len(hit) / len(p) if p else 0.0,
        planned=tuple(p), merged=tuple(m), hit=tuple(hit),
    )
