"""One fact, one entry: does a new learning restate something the brain already holds? (docs/brain.md §3)

Pure and deterministic, no model call. Two entries match when any of three signals holds:

1. **Words.** Their titles share enough distinctive words (`TITLE_SHARE` of the smaller title), or their titles and
   bodies together do (`TEXT_JACCARD`). Words are normalised like `make_signature` does (`brain_index._tokens`).
2. **Command.** Their evidence holds the same command after `norm_cmd` (a trivial command such as a bare `git` or `ls`
   proves nothing) and their texts share at least `MIN_COMMAND_WORDS` words: a command only corroborates.
3. **File and symbol.** Both cite the same `path: symbol`. A bare path is not enough: many facts live in one file.

`gate()` asks `find_match` against the open candidates, then the notes, then the titles noted in the last 90 days.
`is_machine_fact` tells a fact about the machine (commands and tools, no file of the repo) from one about the repo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .. import brain_index

#: share of the smaller title's words the other title must have (and at least `MIN_TITLE_WORDS` words in common)
TITLE_SHARE = 0.6
MIN_TITLE_WORDS = 3
#: Jaccard of the words of title + body
TEXT_JACCARD = 0.3
#: a command this short, or one of these alone, is not evidence of the same fact
_TRIVIAL_COMMANDS = frozenset({"git", "ls", "cd", "cat", "echo", "pwd", "uv", "npm", "make", "python", "pytest"})
MIN_COMMAND_CHARS = 6
#: a shared command only corroborates: the two texts must also share this many words (`uv run pytest -q` is cited by
#: unrelated learnings)
MIN_COMMAND_WORDS = 2


@dataclass(frozen=True)
class Doc:
    """One entry to compare: an open candidate, a note, or a title noted before (no body, no evidence)."""

    kind: str  # candidate | note | recent
    ref: str  # candidate id, note id, or the title
    title: str
    body: str = ""
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class Match:
    doc: Doc
    reason: str  # words | command | symbol


def _stem(tok: str) -> str:
    """A plural is the same word: `tooltips` and `tooltip`, `presets` and `preset`."""
    return tok[:-1] if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss") else tok


def _tokens(text: str) -> set[str]:
    return {_stem(t) for t in brain_index._tokens(text)}  # noqa: SLF001


def words_match(title: str, body: str, other_title: str, other_body: str) -> bool:
    a, b = _tokens(title), _tokens(other_title)
    common = a & b
    if len(common) >= MIN_TITLE_WORDS and len(common) >= TITLE_SHARE * min(len(a), len(b)):
        return True
    if not (body.strip() and other_body.strip()):
        return False
    ta, tb = a | _tokens(body), b | _tokens(other_body)
    return len(ta & tb) >= MIN_TITLE_WORDS and len(ta & tb) / len(ta | tb) >= TEXT_JACCARD


def _shared_words(title: str, body: str, other_title: str, other_body: str) -> int:
    return len((_tokens(title) | _tokens(body)) & (_tokens(other_title) | _tokens(other_body)))


def _commands(items: list[str] | tuple[str, ...]) -> set[str]:
    from . import learning_gate as g

    out: set[str] = set()
    for item in items:
        ev = g.parse_evidence(item)
        if ev.kind != "cmd":
            continue
        cmd = g.norm_cmd(ev.text)
        if len(cmd) >= MIN_COMMAND_CHARS and cmd not in _TRIVIAL_COMMANDS:
            out.add(cmd)
    return out


def command_match(a: list[str] | tuple[str, ...], b: list[str] | tuple[str, ...]) -> bool:
    return bool(_commands(a) & _commands(b))


def _symbols(items: list[str] | tuple[str, ...]) -> set[tuple[str, str]]:
    from . import learning_gate as g

    out: set[tuple[str, str]] = set()
    for item in items:
        ev = g.parse_evidence(item)
        if ev.kind == "symbol":
            out.add((ev.path, ev.text))
    return out


def symbol_match(a: list[str] | tuple[str, ...], b: list[str] | tuple[str, ...]) -> bool:
    return bool(_symbols(a) & _symbols(b))


def find_match(learning: Any, evidence: list[str], docs: list[Doc]) -> Match | None:
    """The first of `docs` that holds the same fact as `learning` (docs in the order of preference), or None."""
    title, body = str(learning.title), str(learning.body_md or "")
    for d in docs:
        if words_match(title, body, d.title, d.body):
            return Match(d, "words")
        if command_match(evidence, d.evidence) and _shared_words(title, body, d.title, d.body) >= MIN_COMMAND_WORDS:
            return Match(d, "command")
        if symbol_match(evidence, d.evidence):
            return Match(d, "symbol")
    return None


def is_machine_fact(kind: str, evidence: list[str]) -> bool:
    """An `environment` learning whose evidence names no file of the repo, only commands and tools, is a fact about the
    machine (BSD `sed`, zsh globs, `npm ci`)."""
    from . import learning_gate as g

    if kind != "environment" or not evidence:
        return False
    kinds = {g.parse_evidence(e).kind for e in evidence}
    return "cmd" in kinds and not kinds & {"path", "symbol"}
