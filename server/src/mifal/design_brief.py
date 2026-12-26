"""The Design brief as Markdown with fixed sections (docs/design-studio.md): written from the grill's structured brief,
edited by the person, and read back. `has_ui` is kept in a marker line so the file stays the one source."""

from __future__ import annotations

import hashlib
import re

from .schemas import BriefScreen, DesignBrief

SECTIONS = ("Goals", "Users", "Screens", "Data shown", "Constraints", "Out of scope", "Open questions")
BRIEF_MARKER = "<!-- mifal:design-brief -->"
_UI_RE = re.compile(r"<!--\s*has-ui:\s*(true|false)\s*-->", re.I)
_H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.M)
_BULLET_RE = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items if i.strip()) or "- (none)"


def brief_markdown(brief: DesignBrief) -> str:
    screens = []
    for s in brief.screens:
        line = f"- **{s.name}**" + (f": {s.purpose}" if s.purpose.strip() else "")
        screens.append("\n".join([line] + [f"  - {st}" for st in s.states if st.strip()]))
    parts = [f"# {brief.title.strip() or 'Design brief'}", f"<!-- has-ui: {'true' if brief.has_ui else 'false'} -->"]
    for name, body in (
        ("Goals", _bullets(brief.goals)), ("Users", _bullets(brief.users)),
        ("Screens", "\n".join(screens) or "- (none)"), ("Data shown", _bullets(brief.data_shown)),
        ("Constraints", _bullets(brief.constraints)), ("Out of scope", _bullets(brief.out_of_scope)),
        ("Open questions", _bullets(brief.open_questions)),
    ):
        parts.append(f"## {name}\n{body}")
    return "\n\n".join(parts) + "\n"


def _items(body: str) -> list[str]:
    out = []
    for line in body.splitlines():
        m = _BULLET_RE.match(line)
        if m and m.group(1).strip().lower() != "(none)":
            out.append(m.group(1).strip())
    return out


def parse_brief_markdown(text: str, default_has_ui: bool = True) -> DesignBrief:
    """The inverse of `brief_markdown`; lenient about what the person edited (unknown sections are ignored)."""
    ui = _UI_RE.search(text)
    title_m = re.search(r"^#\s+(.+?)\s*$", text, re.M)
    heads = list(_H2_RE.finditer(text))
    sections: dict[str, str] = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        sections[h.group(1).strip().lower()] = text[h.end():end]
    screens: list[BriefScreen] = []
    for line in sections.get("screens", "").splitlines():
        if not line.strip():
            continue
        m = _BULLET_RE.match(line)
        if m is None:
            continue
        if line[: len(line) - len(line.lstrip())] and screens:  # an indented bullet is a state of the last screen
            screens[-1].states.append(m.group(1).strip())
            continue
        head = re.sub(r"^\*\*(.+?)\*\*:?\s*", lambda x: x.group(1) + "\u0000", m.group(1).strip(), count=1)
        name, _, purpose = head.partition("\u0000")
        if name.strip().lower() != "(none)":
            screens.append(BriefScreen(name=name.strip()[:200], purpose=purpose.strip()[:1000]))
    return DesignBrief(
        title=(title_m.group(1).strip() if title_m else "")[:300],
        goals=_items(sections.get("goals", "")), users=_items(sections.get("users", "")), screens=screens[:30],
        data_shown=_items(sections.get("data shown", "")), constraints=_items(sections.get("constraints", "")),
        out_of_scope=_items(sections.get("out of scope", "")), open_questions=_items(sections.get("open questions", "")),
        has_ui=(ui.group(1).lower() == "true") if ui else default_has_ui,
    )


DECIDED_HEADING = "## Decided"
#: findings the person did not reject but did not settle either: the dev workflow should address them
CARRY_HEADING = "## Carry into implementation"


def add_to_section(markdown: str, heading: str, line: str) -> str:
    """Append `- <line>` to the section `heading` (created at the end when missing). A line already there is not
    added twice. Nothing else in the brief changes, and the grill's sections do not include these."""
    item = "- " + " ".join(line.split())
    lines = markdown.rstrip("\n").split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == heading.lower()), None)
    if start is None:
        return "\n".join(lines + ["", heading, item]) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    if any(ln.strip() == item for ln in lines[start + 1:end]):
        return markdown
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1
    lines.insert(at, item)
    return "\n".join(lines) + "\n"


def remove_from_section(markdown: str, heading: str, line: str) -> str:
    """Take the `- <line>` item out of the section `heading` (every other line, and the heading, stay). A line that is not
    there leaves the brief as it is."""
    item = "- " + " ".join(line.split())
    lines = markdown.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == heading.lower()), None)
    if start is None:
        return markdown
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    for i in range(start + 1, end):
        if " ".join(lines[i].split()) == item:
            del lines[i]
            return "\n".join(lines)
    return markdown


def add_decision(markdown: str, line: str) -> str:
    """Append `- <line>` to the `## Decided` section."""
    return add_to_section(markdown, DECIDED_HEADING, line)


def add_carry(markdown: str, line: str) -> str:
    """Append `- <line>` to the `## Carry into implementation` section."""
    return add_to_section(markdown, CARRY_HEADING, line)


def section_items(markdown: str, heading: str) -> list[str]:
    """The bullets of one `##` section (empty when it is missing)."""
    lines = markdown.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == heading.lower()), None)
    if start is None:
        return []
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return _items("\n".join(lines[start + 1:end]))


def with_has_ui(markdown: str, has_ui: bool) -> str:
    """Make the marker line agree with the switch (the person's override)."""
    line = f"<!-- has-ui: {'true' if has_ui else 'false'} -->"
    if _UI_RE.search(markdown):
        return _UI_RE.sub(line, markdown, count=1)
    lines = markdown.split("\n")
    at = 1 if lines and lines[0].startswith("# ") else 0
    lines.insert(at, line)
    return "\n".join(lines)


#: a finding is kept whole up to this many characters (the dismiss reason the person types keeps its own, lower cap)
CLIP_LIMIT = 1000


#: the reason of a change left out when its screen is approved anyway (#1155: the decided line says so up front)
LEFT_OUT_REASON = "approved as is"
_LEFT_OUT_HEAD = "left as is (screen approved): "
_REJECTED_NEW = re.compile(r"^rejected \((.*?)\): (.*)$", re.S)


def decided_line(text: str, reason: str) -> str:
    """The brief line of a rejected change. It leads with the decision, so it never reads like a defect to fix."""
    body = clip(text)
    if reason == LEFT_OUT_REASON:
        return f"Decided: {_LEFT_OUT_HEAD}{body}"
    return f"Decided: rejected ({reason}): {body}"


def old_decided_line(text: str, reason: str) -> str:
    """The form before #1155 (`<finding> — rejected: <reason>`): briefs in progress keep it."""
    return f"Decided: {clip(text)} — rejected: {reason}"


def parse_decided(line: str) -> tuple[str, str]:
    """`(finding text, reason)` of a decided line (with or without the `Decided:` prefix), in the new or the old form.
    A hand-written line has no reason: `(line, "")`."""
    body = line.strip()
    if body.startswith("Decided:"):
        body = body[len("Decided:"):].strip()
    if body.startswith(_LEFT_OUT_HEAD):
        return body[len(_LEFT_OUT_HEAD):].strip(), LEFT_OUT_REASON
    m = _REJECTED_NEW.match(body)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    head, sep, reason = body.rpartition(" — rejected: ")
    if sep:
        return head.strip(), reason.strip()
    return body, ""


def clip(text: str, limit: int = CLIP_LIMIT) -> str:
    """One line, whitespace collapsed; longer than `limit`: cut at a word boundary with an ellipsis."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    cut = flat[: max(limit - 1, 1)]
    head, sep, _ = cut.rpartition(" ")
    return (head if sep and head else cut).rstrip(" ,;:-—") + "…"


ANSWERS_HEADING = "## Answers"
CODER_DECIDES = "Coder decides"
#: "Skip questions": waiting for the designer's answer (counts as unanswered); optional `: constraint`
DESIGNER_DECIDES = "Designer decides"
#: the designer's answer, written by mifal after a build or an Apply: `Designer decided: <what the demo does>`
DESIGNER_DECIDED = "Designer decided: "
#: the owner changed the designer's answer: `Owner corrected: <text>`; the build tickets say it overrides the demo
OWNER_CORRECTED = "Owner corrected: "
_ARROW = " → "


def answers(markdown: str) -> dict[str, str]:
    """question → answer, from the `## Answers` section (`- <question> → <answer>`). "Coder decides" with an optional
    constraint reads `Coder decides` or `Coder decides: <constraint>`."""
    out: dict[str, str] = {}
    for item in section_items(markdown, ANSWERS_HEADING):
        q, sep, a = item.rpartition(_ARROW)
        if sep and q.strip() and a.strip():
            out[q.strip()] = a.strip()
    return out


def brief_sha(text: str) -> str:
    """The fingerprint of a brief (the rounds of `options.json` and every version remember it)."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def is_pending(answer: str) -> bool:
    """`Designer decides` (with or without a constraint): the designer has not answered yet."""
    return answer.lower().startswith(DESIGNER_DECIDES.lower())


def is_designer_decided(answer: str) -> bool:
    return answer.startswith(DESIGNER_DECIDED.strip())


def is_corrected(answer: str) -> bool:
    return answer.startswith(OWNER_CORRECTED.strip())


def _arrowless(text: str) -> str:
    """One line, with no arrow: `answers()` splits on the last one."""
    return " ".join(text.split()).replace("→", "->")


def answer_text(answer: str, coder_decides: bool, constraint: str = "", designer_decides: bool = False) -> str:
    """The text stored for an answer (one line)."""
    if coder_decides or designer_decides:
        extra = _arrowless(constraint)
        head = CODER_DECIDES if coder_decides else DESIGNER_DECIDES
        return f"{head}: {extra}" if extra else head
    return _arrowless(answer)


def designer_decided_text(answer: str) -> str:
    return DESIGNER_DECIDED + _arrowless(answer)


def decided_body(answer: str) -> str:
    """The sentences after `Designer decided:` or `Owner corrected:`; the answer itself when it has neither."""
    for prefix in (DESIGNER_DECIDED, OWNER_CORRECTED):
        if answer.startswith(prefix.strip()):
            return answer[len(prefix.strip()):].lstrip(" :").strip()
    return answer


def constraint_of(answer: str) -> str:
    """`Designer decides: keep it small` (or `Coder decides: …`) → the constraint."""
    for head in (DESIGNER_DECIDES, CODER_DECIDES):
        if answer.lower().startswith(head.lower()):
            return answer[len(head):].lstrip(" :").strip()
    return ""


def set_answer(
    markdown: str, question: str, answer: str, coder_decides: bool = False, constraint: str = "", designer_decides: bool = False,
    raw: bool = False,
) -> str:
    """Write `- <question> → <answer>` under `## Answers`, replacing an earlier answer to the same question (never doubled).
    `raw`: `answer` is already the stored text (`Designer decided: …`)."""
    q = " ".join(question.split())
    line = f"- {q}{_ARROW}{answer if raw else answer_text(answer, coder_decides, constraint, designer_decides)}"
    lines = markdown.rstrip("\n").split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip().lower() == ANSWERS_HEADING.lower()), None)
    if start is None:
        return "\n".join(lines + ["", ANSWERS_HEADING, line]) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    for i in range(start + 1, end):
        m = _BULLET_RE.match(lines[i])
        if m and m.group(1).rpartition(_ARROW)[0].strip() == q:
            lines[i] = line
            return "\n".join(lines) + "\n"
    at = end
    while at > start + 1 and not lines[at - 1].strip():
        at -= 1
    lines.insert(at, line)
    return "\n".join(lines) + "\n"


def unanswered(markdown: str) -> list[str]:
    """The open questions of the brief that have no answer yet (`Designer decides` is still waiting for the designer)."""
    given = answers(markdown)
    return [q for q in section_items(markdown, "## Open questions") if q not in given or is_pending(given[q])]


def keep_answers(old: str, new: str) -> str:
    """`new` (an edit of the brief) with the `## Answers` of `old`, when the edit has no such section (the editor was
    opened before the questions were answered): an edit never drops the answers."""
    if any(ln.strip().lower() == ANSWERS_HEADING.lower() for ln in new.split("\n")):
        return new
    kept = answers(old)
    for q, a in kept.items():
        new = set_answer(new, q, a)
    return new


#: an open question about the surface a screen lives on: a modal or a full-window page. It is a design choice
SURFACE_RE = re.compile(
    r"modal|dialog|drawer|popover|bottom sheet|\bfull[- ]?(?:window|screen)\b|\bfull\s+(?:\S+\s+)?page\b|\bown page\b", re.I,
)


#: the surfaces a screen can live on, in the order they are named: kind -> words that name it
SURFACES: dict[str, re.Pattern[str]] = {
    "drawer": re.compile(r"\bdrawers?\b", re.I),
    "modal": re.compile(r"\bmodals?\b|\bdialogs?\b", re.I),
    "sheet": re.compile(r"\bsheets?\b", re.I),
    "popover": re.compile(r"\bpopovers?\b", re.I),
    "panel": re.compile(r"\bpanels?\b", re.I),
    "page": re.compile(r"\bfull[- ]?(?:window|screen)\b|\bfull\s+(?:\S+\s+)?page\b|\bown page\b|\bseparate page\b", re.I),
}


_SURFACE_WORD = r"(?:drawers?|modals?|dialogs?|(?:bottom\s+)?sheets?|popovers?|panels?)"
_SURFACE_UNIT = rf"(?:(?:an?|the)\s+)?(?:[\w-]+\s+)?{_SURFACE_WORD}\b"
#: a surface the text says it does not use: "not a modal", "no drawer", "without a side panel", "instead of a dialog", "non-modal"
#: (also what follows: "not a modal or a drawer"). "not a modal, a drawer" still names the drawer.
_NEGATED_SURFACE = re.compile(
    rf"\b(?:not|no|nor|without|instead\s+of|rather\s+than)\s+{_SURFACE_UNIT}(?:\s*,?\s*(?:or|nor)\s+{_SURFACE_UNIT})*"
    r"|\bnon-?(?:modal|drawer|dialog)\b",
    re.I,
)


def without_negated_surfaces(text: str) -> str:
    """`text` without the surfaces it rules out ("not a modal", "no drawer")."""
    return _NEGATED_SURFACE.sub(" ", text or "")


def surfaces_named(text: str) -> set[str]:
    """The kinds of surface (`SURFACES`) that `text` names. A surface the text rules out ("not a modal") is not named."""
    text = without_negated_surfaces(text)
    return {kind for kind, rx in SURFACES.items() if rx.search(text)}


def surface_sentence(text: str, kind: str) -> str:
    """The sentence of `text` that names the surface `kind` (the first one)."""
    for part in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if SURFACES[kind].search(part):
            return part.strip()
    return (text or "").strip()


def surface_questions(markdown: str) -> list[str]:
    """The open questions that ask for the surface of a screen (modal or full window)."""
    return [q for q in section_items(markdown, "## Open questions") if SURFACE_RE.search(q)]


def coder_decides_surface(markdown: str) -> list[str]:
    """The surface questions answered `Coder decides`: the surface is the design's choice, not the coder's."""
    given = answers(markdown)
    return [q for q in surface_questions(markdown) if given.get(q, "").lower().startswith(CODER_DECIDES.lower())]
