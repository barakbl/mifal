"""The review's check of the product's rules (docs/design-studio.md, "The rules check", #1414).

The reviewers get the repo documents the brief or the design issue names (design_documents.py) and compare the demo with
them. A contradiction is not a normal finding: it goes in its own list, `contradictions`, each with the document and a quote.
mifal sets the severity (`should_fix`), checks that the quote is really in a given document (a made-up quote is worse than
none: it is dropped with a warning) and keeps one that names no known shot (a normal finding without a shot is dropped).
The review says whether the rules were checked: only when a reviewer opened a given document or gave a valid quote."""

from __future__ import annotations

import re
from typing import Any

from .design_documents import Documents, prompt_lines as document_lines

MAX_CONTRADICTIONS = 10
QUOTE_MIN_CHARS = 8
QUOTE_CHARS = 400
CONTRADICTION_PROPS: dict[str, Any] = {
    "document": {"type": "string"},
    "quote": {"type": "string"},
    "demo": {"type": "string"},
    "fix": {"type": "string"},
    "screen": {"type": "string"},
    "state": {"type": "string"},
    "viewport": {"type": "string"},
    "theme": {"type": "string"},
    "selector": {"type": "string"},
}
CONTRADICTIONS_SCHEMA: dict[str, Any] = {"type": "array", "items": {
    "type": "object", "properties": CONTRADICTION_PROPS, "required": ["document", "quote", "demo"],
}}
NOT_CHECKED_LINE = "The product's rules were not checked: no document was named by the brief or the design issue."
_MARKS = re.compile(r"[`*_|>#~\\]")


def normalize(text: str) -> str:
    """Lower case, without Markdown marks and table bars, white space as one space."""
    return " ".join(_MARKS.sub(" ", text).lower().split())


def prompt_lines(documents: Documents, base: str) -> list[str]:
    """The review prompt's block: the documents, and the task. Without documents it says the rules are not judged."""
    lines = document_lines(documents, base, for_review=True)
    if not documents.files:
        return [
            *(lines(documents, base, for_review=True) if documents.left_out else ["## Documents of the product", ""]),
            "No document is available: do not judge the product's rules (limits, allowed steps, reasons, names of states) "
            "and leave `contradictions` empty.", "",
        ]
    return [
        *lines,
        "## The rules check", "",
        "Compare the screens, the code and `data.js` with these documents: limits (smallest, largest), allowed steps and "
        "transitions, reasons, names of states, who may do what. Every contradiction goes in `contradictions` (not in "
        f"`findings`; at most {MAX_CONTRADICTIONS}): `document` (its path), `quote` (copied word for word from the document: a "
        "quote that is not in a given document is dropped), `demo` (what the demo shows or does instead), `fix`, and the "
        "`screen`, `state`, `viewport` and `theme` of the shot where it shows, with a `selector` where you can. When the "
        "demo agrees with the documents, leave the list empty. Open every document before you answer.", "",
    ]


def find_document(quote: str, named: str, documents: Documents) -> str | None:
    """The path of the document that holds `quote` (white space, case, Markdown marks and table bars aside); the one the
    reviewer named is looked at first."""
    want = normalize(quote)
    if len(want) < QUOTE_MIN_CHARS:
        return None
    ordered = sorted(documents.files, key=lambda d: d.path != named and not d.path.endswith("/" + named.lstrip("/")))
    return next((d.path for d in ordered if want in normalize(d.text)), None)


def candidates(
    raw: list[tuple[str, dict[str, Any]]], documents: Documents,
) -> tuple[list[tuple[str, dict[str, Any], str]], list[str]]:
    """(agent, contradiction, the document its quote is in) of the valid ones, and a warning for each one dropped."""
    out: list[tuple[str, dict[str, Any], str]] = []
    warnings: list[str] = []
    for agent, c in raw:
        quote = " ".join(str(c.get("quote", "")).split())[:QUOTE_CHARS]
        demo = " ".join(str(c.get("demo", "")).split())
        if not demo:
            continue
        found = find_document(quote, str(c.get("document", "")), documents)
        if found is None:
            warnings.append(
                f"A reviewer ({agent}) named a contradiction with {str(c.get('document', ''))[:80]!r} but its quote is in no "
                f"given document, so it was dropped: {demo[:160]}"
            )
            continue
        out.append((agent, {**c, "quote": quote, "demo": demo}, found))
    return out, warnings


def text_of(c: dict[str, Any], document: str) -> str:
    demo = c["demo"].rstrip(". ")
    return f'{demo}. {document} says: "{c["quote"]}"'


def status(documents: Documents, read: set[str], quoted: set[str]) -> dict[str, Any]:
    """The review's `rules`, `documents`, `documents_unread` and `documents_left_out` fields."""
    left = [{"path": x.path, "reason": x.reason} for x in documents.left_out]
    if not documents.files:
        return {"rules": "no_documents", "documents": [], "documents_unread": [], "documents_left_out": left}
    seen = [p for p in documents.paths if p in read or p in quoted]
    return {
        "rules": "checked" if seen else "unread", "documents": seen,
        "documents_unread": [p for p in documents.paths if p not in seen], "documents_left_out": left,
    }
