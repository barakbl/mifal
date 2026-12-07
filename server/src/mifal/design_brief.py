"""The Design brief as Markdown with fixed sections (docs/design-studio.md).

`render_brief` writes what a feature grill produced; `parse_brief` only checks that the fixed headings are there and
reads the has-UI flag, so a person can edit the text freely between them."""

from __future__ import annotations

import re

from .schemas import DesignBrief

TITLE = "# Design brief"
#: the `## ` headings, in order; a saved brief must have every one
SECTIONS = ("Summary", "Goals", "Users", "Screens", "Data shown", "Constraints", "Out of scope", "Open questions", "UI")

_HEADING_RE = re.compile(r"^## (.+?)\s*$", re.MULTILINE)
_HAS_UI_RE = re.compile(r"^\s*(?:[-*]\s*)?Has UI:\s*(yes|no)\b", re.IGNORECASE | re.MULTILINE)


def _bullets(items: list[str]) -> str:
    lines = [f"- {i.strip()}" for i in items if i.strip()]
    return "\n".join(lines) if lines else "_None._"


def render_brief(brief: DesignBrief) -> str:
    screens: list[str] = []
    for s in brief.screens:
        part = [f"### {s.name.strip() or 'Screen'}"]
        if s.purpose.strip():
            part.append(s.purpose.strip())
        states = [x.strip() for x in s.states if x.strip()]
        if states:
            part.append("States:\n" + "\n".join(f"- {x}" for x in states))
        screens.append("\n\n".join(part))
    ui = f"Has UI: {'yes' if brief.has_ui else 'no'}"
    if brief.has_ui_reason.strip():
        ui += f"\n\n{brief.has_ui_reason.strip()}"
    body = {
        "Summary": brief.summary.strip() or "_None._", "Goals": _bullets(brief.goals), "Users": _bullets(brief.users),
        "Screens": "\n\n".join(screens) or "_None._", "Data shown": _bullets(brief.data_shown),
        "Constraints": _bullets(brief.constraints), "Out of scope": _bullets(brief.out_of_scope),
        "Open questions": _bullets(brief.open_questions), "UI": ui,
    }
    return TITLE + "\n\n" + "\n\n".join(f"## {name}\n\n{body[name]}" for name in SECTIONS) + "\n"


def parse_brief(markdown: str) -> tuple[list[str], bool | None]:
    """(the `## ` headings found, the has-UI flag or None when the UI section does not say)."""
    found = [m.group(1).strip() for m in _HEADING_RE.finditer(markdown)]
    m = _HAS_UI_RE.search(markdown)
    return found, (m.group(1).lower() == "yes" if m else None)


def missing_sections(markdown: str) -> list[str]:
    found = {h.lower() for h in parse_brief(markdown)[0]}
    return [s for s in SECTIONS if s.lower() not in found]


def comment_marker(ticket: str, seq: int) -> str:
    return f"<!-- mifal:design-brief {ticket}/{seq} -->"


def comment_body(ticket: str, seq: int, markdown: str) -> str:
    """The issue comment: a marker (so it is never read as an answer) over the brief, without its own title."""
    text = markdown.strip()
    if text.startswith(TITLE):
        text = text[len(TITLE):].strip()
    return f"{comment_marker(ticket, seq)}\n### Design brief\n\n{text}\n"
