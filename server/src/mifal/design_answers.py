"""What the designer decided about the open questions the owner skipped (docs/design-studio.md, #1501).

"Skip questions" saves `Designer decides` under `## Answers`. A build or an Apply gets those questions and answers each one
in a sentence or two: what the demo does. The answers are kept per option in `design/designer-answers.json`
(`{"constraints": {question: constraint}, "answers": {option: {question: text}}, "versions": {"<option>/<version>": {question: text}}}`)
and the picked option's are written into the brief as `Designer decided: <text>`. The owner's answer always wins: `merge` only touches questions that are still
waiting (`Designer decides`) or carry an earlier designer answer, never an owner answer, a correction or `Coder decides`.
Each version also keeps a copy of its option's answers (`versions`), so restoring an old version brings back its answers (#1573);
a version from before the copy has none."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .design_brief import (
    answers as brief_answers, coder_decides_surface, constraint_of, designer_decided_text, is_designer_decided, is_pending, section_items, set_answer,
)
from .runtime import design_state as ds
from .runtime.redact import Redactor

ANSWER_CHARS = 500
MAX_ANSWERS = 50

ANSWER_LINES_HEAD = (
    "In `answers`, answer each question listed under `## Questions the designer decides`: for each one the `id` and, in "
    "one or two sentences, what this demo does (the choice it makes and where it shows). Answer from the demo you built; "
    "never leave one out and never answer with \"it depends\". The same goes for a question the owner left to the coder that "
    "only a designer may decide (a dialog or window): your answer is offered to the owner as a suggestion."
)

#: the schema of the optional `answers` part of a build and an Apply answer
ANSWERS_SCHEMA: dict[str, Any] = {"type": "array", "items": {
    "type": "object",
    "properties": {"id": {"type": "string"}, "answer": {"type": "string"}},
    "required": ["id", "answer"],
}}


def to_ask(markdown: str) -> list[tuple[str, str]]:
    """`(id, question)` of every open question that waits for the designer or has a designer answer (asked again by an Apply)."""
    given = brief_answers(markdown)
    surface = set(coder_decides_surface(markdown))  # a dialog or window question left to the coder: the owner must confirm it
    out: list[tuple[str, str]] = []
    for i, q in enumerate(section_items(markdown, "## Open questions"), 1):
        a = given.get(q)
        if a is not None and (is_pending(a) or is_designer_decided(a) or q in surface):
            out.append((f"q{i}", q))
    return out


def prompt_lines(markdown: str) -> list[str]:
    """The questions part of a build or Apply prompt (empty when no question waits for the designer)."""
    asked = to_ask(markdown)
    if not asked:
        return []
    given = brief_answers(markdown)
    lines = ["## Questions the designer decides", "", "The owner left these to you (or left a dialog or window question to the coder, which only the designer can decide). The demo you build is the answer.", ""]
    for qid, q in asked:
        extra = constraint_of(given.get(q, "")) if is_pending(given.get(q, "")) else ""
        lines.append(f"- `{qid}`: {q}" + (f" (the owner's constraint: {extra})" if extra else ""))
    return lines + [""]


def answer_lines(markdown: str) -> list[str]:
    return [ANSWER_LINES_HEAD] if to_ask(markdown) else []


def read(design: Path) -> dict[str, Any]:
    data = ds.read_json(design / ds.DESIGNER_ANSWERS_JSON, {})
    if not isinstance(data, dict):
        return {"constraints": {}, "answers": {}, "versions": {}}
    answers = data.get("answers")
    constraints = data.get("constraints")
    versions = data.get("versions")
    return {
        "versions": {k: v for k, v in versions.items() if isinstance(v, dict)} if isinstance(versions, dict) else {},
        "constraints": constraints if isinstance(constraints, dict) else {},
        "answers": {k: v for k, v in answers.items() if isinstance(v, dict)} if isinstance(answers, dict) else {},
    }


def for_option(design: Path, option: str) -> dict[str, str]:
    return {str(q): str(a) for q, a in read(design)["answers"].get(option, {}).items() if str(a).strip()}


def parse(raw: Any, asked: list[tuple[str, str]], redactor: Redactor) -> dict[str, str]:
    """question → one-line answer, from what the agent sent. Unknown ids, blank or non-text values are ignored."""
    if not isinstance(raw, list):
        return {}
    by_id = dict(asked)
    out: dict[str, str] = {}
    for entry in raw[:MAX_ANSWERS]:
        if not isinstance(entry, dict):
            continue
        q = by_id.get(str(entry.get("id") or "").strip())
        text = entry.get("answer")
        if q is None or not isinstance(text, str):
            continue
        text = " ".join(redactor.text(text).split())[:ANSWER_CHARS]
        if text:
            out[q] = text
    return out


def store(design: Path, option: str, found: dict[str, str], *, replace: bool) -> None:
    """Keep the answers of one option: a build replaces them, an Apply adds to them."""
    data = read(design)
    mine = {} if replace else dict(data["answers"].get(option, {}))
    mine.update(found)
    data["answers"][option] = mine
    ds.write_json(design / ds.DESIGNER_ANSWERS_JSON, data)


def keep(design: Path, option: str, version: str) -> None:
    """Copy the option's answers as they are now to the version that was just made (also when there are none)."""
    data = read(design)
    data["versions"][f"{option}/{version}"] = dict(data["answers"].get(option, {}))
    ds.write_json(design / ds.DESIGNER_ANSWERS_JSON, data)


def bring_back(design: Path, option: str, version: str) -> bool:
    """The option's answers become the copy kept with `version`. False (nothing changed) for a version with no copy."""
    data = read(design)
    copy = data["versions"].get(f"{option}/{version}")
    if copy is None:
        return False
    data["answers"][option] = dict(copy)
    ds.write_json(design / ds.DESIGNER_ANSWERS_JSON, data)
    return True


def remember_constraint(design: Path, question: str, constraint: str) -> None:
    """The owner's constraint of a waiting question, kept for when a designer answer is taken back."""
    data = read(design)
    if constraint.strip():
        data["constraints"][question] = constraint.strip()
    else:
        data["constraints"].pop(question, None)
    ds.write_json(design / ds.DESIGNER_ANSWERS_JSON, data)


def merge(markdown: str, option_answers: dict[str, str], constraints: dict[str, str] | None = None) -> str:
    """`markdown` with the designer's answers written into the questions that still wait for the designer (or carry an earlier
    designer answer). A question without a stored answer goes back to waiting. Owner answers, corrections and `Coder decides`
    stay as they are."""
    given = brief_answers(markdown)
    for q, a in given.items():
        if not (is_pending(a) or is_designer_decided(a)):
            continue
        if q in option_answers:
            markdown = set_answer(markdown, q, designer_decided_text(option_answers[q]), raw=True)
        elif is_designer_decided(a):
            markdown = set_answer(markdown, q, "", constraint=(constraints or {}).get(q, ""), designer_decides=True)
    return markdown
