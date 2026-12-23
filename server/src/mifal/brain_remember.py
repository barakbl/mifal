"""`mifal brain remember`: the owner's decision, convention or gotcha as one raw brain entry (docs/brain.md §3).

The entry has the shape of the decisions of `runtime/retro_decisions.py` (`kind: feedback`, `kind_note`, `trigger: answer`,
`qualified: true`), so the librarian files it as a note that waits for approval. The same text for the same repo is
written once: a `text_hash` in the entry's frontmatter tells.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from . import brain

KINDS = ("decision", "convention", "gotcha")
DEFAULT_SOURCE = "owner, command line"
MAX_TEXT, MAX_WHY, MAX_PATHS = 2000, 1000, 10


class RememberError(ValueError):
    """The input is not acceptable (empty, too long, an unknown kind, a bad path)."""


@dataclass
class RememberResult:
    status: str  # "written" | "duplicate" | "dry_run"
    title: str
    body: str
    meta: dict[str, Any] = field(default_factory=dict)
    raw_id: str = ""


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def text_hash(repo: str, text: str) -> str:
    return hashlib.sha1(f"{repo}\n{_norm(text)}".encode()).hexdigest()[:16]  # noqa: S324 - an identity, not a secret


def build(repo: str, text: str, *, kind: str, why: str, paths: list[str], source: str) -> tuple[str, str, dict[str, Any]]:
    """(title, body, extra frontmatter) of the entry; raises RememberError on bad input."""
    text, why, source = text.strip(), why.strip(), source.strip() or DEFAULT_SOURCE
    if not text:
        raise RememberError("the text is empty")
    if kind not in KINDS:
        raise RememberError(f"unknown kind {kind!r} (use {', '.join(KINDS)})")
    if len(text) > MAX_TEXT or len(why) > MAX_WHY:
        raise RememberError(f"the text is limited to {MAX_TEXT} characters and --why to {MAX_WHY}")
    paths = [p.strip() for p in paths if p.strip()]
    if len(paths) > MAX_PATHS:
        raise RememberError(f"at most {MAX_PATHS} --path values")
    for p in paths:
        if p.startswith("/") or ".." in p.split("/"):
            raise RememberError(f"--path {p!r} must be a path inside the repo")
    one_line = " ".join(text.split())
    clipped = one_line if len(one_line) <= 100 else one_line[:99].rstrip() + "…"
    title = f"{kind.capitalize()}: {clipped}"
    parts = [text]
    if why:
        parts.append(f"Why: {why}")
    if paths:
        parts.append("Code paths: " + ", ".join(paths))
    parts.append(f"Source: {source}")
    extra: dict[str, Any] = {
        "kind_note": kind, "trigger": "answer", "qualified": True, "text_hash": text_hash(repo, text), "source": source,
        "origin": "owner",
    }
    if paths:
        extra["paths"] = paths
    return title, "\n\n".join(parts), extra


def _existing(vault: brain.Vault, repo: str, digest: str) -> str | None:
    folder = vault.path / "raw" / brain.RAW_KINDS["feedback"]
    if not folder.is_dir():
        return None
    for f in sorted(folder.glob("*.md")):
        try:
            meta, _ = brain.split_frontmatter(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if meta.get("text_hash") == digest and meta.get("repo") == repo:
            return f"{brain.RAW_KINDS['feedback']}/{f.stem}"
    return None


def remember(
    vault: brain.Vault, repo: str, text: str, *, kind: str = "decision", why: str = "", paths: list[str] | None = None,
    source: str = DEFAULT_SOURCE, redactor: Any = None, dry_run: bool = False,
) -> RememberResult:
    if redactor is not None:  # redact every field first: the frontmatter and the hash must hold no secret either
        text, why, source = redactor.text(text), redactor.text(why), redactor.text(source)
        paths = [redactor.text(p) for p in paths or []]
    title, body, extra = build(repo, text, kind=kind, why=why, paths=paths or [], source=source)
    with vault.lock:
        found = _existing(vault, repo, extra["text_hash"])
        if found:
            return RememberResult("duplicate", title, body, extra, found)
        if dry_run:
            return RememberResult("dry_run", title, body, extra)
        entry = vault.write_raw("feedback", title, body, repo=repo, redactor=redactor, extra=extra)
    return RememberResult("written", entry.title, entry.body_md, extra, entry.id)
