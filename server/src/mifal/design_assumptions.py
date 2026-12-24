"""What the designer assumed about the product's rules, and what the owner said about it (docs/design-studio.md, #1414).

A build or an Apply answers with a list of assumptions: the limits, allowed steps, reasons and names of states it took from
the brief or guessed, the screen it is about, and what would settle it. They are kept in `design/assumptions.json`
(`{option: [assumption, …]}`), shown in Refine as "Assumptions to check", and answered there:

    right       the owner confirmed it: the designer is told to keep it and not to ask again
    corrected   the owner said what is right: it became an approved change (a `Pin`), so the next Apply sends it
    open        nobody answered: Finish lists it and the build tickets say `Not checked: …`, never a rule

An answered assumption is never asked twice: a new one that repeats a stored one (the same words, or one wording that holds
all the words of the other, with the same numbers and the same negations) is dropped, while "6 to 60" and "10 to 60", or
"can be resumed" and "cannot be resumed", stay two different guesses."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import design_screens as dsc
from .design_brief import parse_brief_markdown
from .runtime import design_state as ds
from .runtime.redact import Redactor

MAX_PER_ANSWER = 12
TEXT_CHARS = 500
SETTLES_CHARS = 300
SCREEN_CHARS = 120
#: a new assumption repeats a stored one when one word set holds the other, this share of the shorter side is shared, and the numbers and negations are the same
REPEAT_THRESHOLD = 0.7
NOT_CHECKED_BEGIN = "<!-- mifal:not-checked -->"
NOT_CHECKED_END = "<!-- /mifal:not-checked -->"
NOT_CHECKED_HEADING = "## Not checked"
NOT_CHECKED_SENTENCE = (
    "The design assumed these and nobody confirmed them. They are not requirements: check the code and the documents "
    "first, and follow the product where it differs."
)
_BLOCK = re.compile(
    rf"\n*{re.escape(NOT_CHECKED_BEGIN)}.*?{re.escape(NOT_CHECKED_END)}\n*", re.S,
)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"[a-z]{3,}")
_NEGATION = re.compile(r"\b(?:not|no|never|cannot|only|can't|cant|won't|doesn't|isn't)\b")

#: the answer part of the build and Apply prompts
ANSWER_LINES = [
    "In `assumptions`, list every rule of the product that you assumed and did not see in the brief or in the documents above "
    "(a limit, an allowed step, a reason, the name of a state, who may do what): for each one `text` (what you assumed), "
    "`screen` (the brief's name of the screen it is about, or empty) and `settles` (what would settle it, for example the "
    "file or the person to ask). A guess you cannot name is still a guess: list it. An empty list is right when you assumed "
    "nothing.",
]


def read(design: Path) -> dict[str, list[dict[str, Any]]]:
    data = ds.read_json(design / ds.ASSUMPTIONS_JSON, {})
    return {k: [x for x in v if isinstance(x, dict)] for k, v in data.items() if isinstance(v, list)}


def write(design: Path, data: dict[str, list[dict[str, Any]]]) -> None:
    ds.write_json(design / ds.ASSUMPTIONS_JSON, data)


def items(design: Path, option: str) -> list[dict[str, Any]]:
    return read(design).get(option, [])


def open_items(design: Path, option: str) -> list[dict[str, Any]]:
    return [a for a in items(design, option) if a.get("status", "open") == "open"]


def _one_line(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _same(a: str, b: str) -> bool:
    """Whether two wordings are one assumption: the same text, or one holds all the words of the other (and they are mostly
    the same), with exactly the same numbers and the same negations. Doubt means new: asking twice costs less than losing a guess."""
    x, y = " ".join(a.lower().split()), " ".join(b.lower().split())
    if x == y:
        return True
    if set(_NUMBER.findall(x)) != set(_NUMBER.findall(y)):
        return False
    wa, wb = set(_WORD.findall(x)), set(_WORD.findall(y))
    if not wa or not wb:
        return False
    if not (wa <= wb or wb <= wa):
        return False  # a word the other side lacks may be the difference ("pause" against "delete")
    if set(_NEGATION.findall(x)) != set(_NEGATION.findall(y)):
        return False  # "can be resumed" against "cannot be resumed"
    return len(wa & wb) / min(len(wa), len(wb)) >= REPEAT_THRESHOLD


def add(
    design: Path, option: str, version: str, raw: Any, brief_md: str, redactor: Redactor,
) -> int:
    """Store the assumptions of a job's answer. `raw` is whatever the agent sent: anything that is not a list of objects with
    a text is ignored. Returns how many were stored."""
    if not isinstance(raw, list):
        return 0
    screens = {s.name for s in parse_brief_markdown(brief_md).screens}
    data = read(design)
    mine = data.setdefault(option, [])
    number = 1 + max((int(str(a.get("id", "s0"))[1:] or 0) for a in mine if str(a.get("id", "")).startswith("s") and str(a.get("id"))[1:].isdigit()), default=0)
    added = 0
    for entry in raw[:MAX_PER_ANSWER]:
        if not isinstance(entry, dict):
            continue
        text = _one_line(redactor.text(str(entry.get("text") or "")), TEXT_CHARS)
        if not text or any(_same(text, str(a.get("text", ""))) for a in mine):
            continue
        screen = dsc.match_name(screens, str(entry.get("screen") or "")) or ""
        mine.append({
            "id": f"s{number}", "text": text, "screen": _one_line(screen, SCREEN_CHARS),
            "settles": _one_line(redactor.text(str(entry.get("settles") or "")), SETTLES_CHARS), "status": "open",
            "version": version, "correction": "", "pin": None, "answered_at": "",
        })
        number += 1
        added += 1
    if added:
        write(design, data)
    return added


def prompt_lines(mine: list[dict[str, Any]]) -> list[str]:
    """For an Apply and a review: what the owner confirmed, corrected and left open, so none of it is asked again."""
    if not mine:
        return []
    right = [a for a in mine if a.get("status") == "right"]
    fixed = [a for a in mine if a.get("status") == "corrected"]
    opened = [a for a in mine if a.get("status", "open") == "open"]
    lines = ["## Assumptions so far", ""]
    if right:
        lines += ["The owner confirmed these: keep them as they are and do not list them again.", ""]
        lines += [f"- {a['text']}" for a in right] + [""]
    if fixed:
        lines += ["The owner corrected these (the correction is on the approved changes: follow it, never the old guess):", ""]
        lines += [f"- {a['text']} → right: {a.get('correction', '')}" for a in fixed] + [""]
    if opened:
        lines += ["Still open (nobody answered): do not list them again unless you change them.", ""]
        lines += [f"- {a['text']}" for a in opened] + [""]
    return lines


def _line(a: dict[str, Any]) -> str:
    text = _one_line(str(a.get("text", "")).replace("-->", "->"), TEXT_CHARS).rstrip(". ")
    screen = _one_line(a.get("screen"), SCREEN_CHARS)
    settles = _one_line(str(a.get("settles", "")).replace("-->", "->"), SETTLES_CHARS)
    return f"- Not checked: {text}" + (f" ({screen})" if screen else "") + (f". To settle: {settles}" if settles else "")


def strip_not_checked(body: str) -> str:
    return _BLOCK.sub("\n", body).rstrip() + "\n" if NOT_CHECKED_BEGIN in body else body


def apply_not_checked(body: str, mine: list[dict[str, Any]]) -> str:
    """The `## Not checked` block of a ticket body: the open assumptions, between two markers, so it is replaced when it is
    written again (safe to run twice) and removed when none is open."""
    bare = strip_not_checked(body)
    open_ = [a for a in mine if a.get("status", "open") == "open"]
    if not open_:
        return bare
    block = "\n".join([NOT_CHECKED_BEGIN, NOT_CHECKED_HEADING, "", NOT_CHECKED_SENTENCE, "", *[_line(a) for a in open_], NOT_CHECKED_END])
    return bare.rstrip() + "\n\n" + block + "\n"


def owners(open_: list[dict[str, Any]], owned: list[tuple[str, list[str]]]) -> dict[str, list[dict[str, Any]]]:
    """Ticket key → the open assumptions it gets: the tickets that own the assumption's screen, else the first ticket."""
    out: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in owned}
    for a in open_:
        want = " ".join(str(a.get("screen", "")).lower().split())
        keys = [key for key, names in owned if want and want in {" ".join(n.lower().split()) for n in names}]
        for key in keys or ([owned[0][0]] if owned else []):
            out[key].append(a)
    return out
