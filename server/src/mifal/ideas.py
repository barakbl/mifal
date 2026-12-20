"""Ideas (docs/design/976-*): create one from a line, add notes, search, suggest tags. Per repo, local only.

Notes are kept as written and never edited (R73). Tag suggestion is deterministic (a keyword map onto the starter
set): no model call, so no cost; `suggest_tags` is the one place a later AI call would replace.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sqlmodel import Session, col, select

from .db import IdeaBriefVersionRow, IdeaNoteRow, IdeaRow, utcnow
from .config import Project

STARTER_TAGS = ["ui", "feature", "architecture", "app", "infra", "bug", "research"]
MAX_TAGS = 12
MAX_TITLE = 80

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ui": ("ui", "ux", "screen", "page", "button", "layout", "design", "phone", "mobile", "dark mode", "icon", "modal"),
    "feature": ("feature", "add ", "support", "allow", "let the", "new "),
    "architecture": ("architecture", "refactor", "module", "split", "database", "schema", "api"),
    "app": ("app", "ios", "android", "telegram", "desktop"),
    "infra": ("infra", "deploy", "server", "ci", "docker", "backup", "cron", "launchd"),
    "bug": ("bug", "broken", "crash", "fails", "error", "wrong", "fix"),
    "research": ("research", "investigate", "compare", "what if", "explore", "idea:", "how could"),
}


def title_of(text: str) -> str:
    """The first non-empty line, trimmed to 80 characters."""
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    return line if len(line) <= MAX_TITLE else line[: MAX_TITLE - 1].rstrip() + "…"


def normalize_tags(tags: list[str] | None) -> list[str]:
    """Free text: lower case, trimmed, no duplicates, at most 12."""
    out: list[str] = []
    for t in tags or []:
        t = re.sub(r"\s+", " ", t.strip().lstrip("#").strip().lower())[:40]
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


def suggest_tags(text: str) -> list[str]:
    """Up to 3 starter tags whose keywords occur in the text, in starter order."""
    hay = f" {text.lower()} "
    found = []
    for tag in STARTER_TAGS:
        for kw in _KEYWORDS[tag]:
            pattern = rf"(?<![a-z0-9]){re.escape(kw.strip())}(?![a-z0-9])" if kw == kw.strip() else re.escape(kw)
            if re.search(pattern, hay):
                found.append(tag)
                break
    return found[:3]


def tags_of(row: IdeaRow) -> list[str]:
    try:
        value = json.loads(row.tags_json or "[]")
    except json.JSONDecodeError:
        return []
    return [t for t in value if isinstance(t, str)] if isinstance(value, list) else []


def create_idea(s: Session, text: str, tags: list[str] | None, source_kind: str, source_detail: str = "") -> IdeaRow:
    """Store the idea and its first note, which is `text` exactly as written."""
    row = IdeaRow(title=title_of(text), tags_json=json.dumps(normalize_tags(tags)), source_kind=source_kind, source_detail=source_detail)
    s.add(row)
    s.flush()
    assert row.id is not None
    s.add(IdeaNoteRow(idea_id=row.id, text=text, via=source_kind))
    s.commit()
    s.refresh(row)
    return row


def add_note(s: Session, row: IdeaRow, text: str, via: str) -> IdeaNoteRow:
    assert row.id is not None
    note = IdeaNoteRow(idea_id=row.id, text=text, via=via)
    s.add(note)
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    s.refresh(note)
    return note


def notes_of(s: Session, idea_id: int) -> list[IdeaNoteRow]:
    return list(s.exec(select(IdeaNoteRow).where(IdeaNoteRow.idea_id == idea_id).order_by(col(IdeaNoteRow.id))))


def brief_versions_of(s: Session, idea_id: int) -> int:
    return len(list(s.exec(select(IdeaBriefVersionRow.id).where(IdeaBriefVersionRow.idea_id == idea_id))))


def haystack(row: IdeaRow, notes: list[str]) -> str:
    return "\n".join([row.title, *notes, row.brief, *tags_of(row)]).lower()


def matches(text: str, q: str) -> bool:
    """Every whitespace-separated word of `q` occurs in `text` (a lower-case haystack). An empty query matches."""
    return all(w in text for w in q.lower().split())


def ideas_dir(project: Project, idea_id: int | None = None) -> Path:
    """The local folder of the idea files (git-ignored runtime state)."""
    base = project.mifal_dir / "runtime" / "ideas"
    return base / str(idea_id) if idea_id is not None else base


def suggests_ready(row: IdeaRow, note_count: int) -> bool:
    """The suggestion that an idea is ready to work on: it has a brief, or has grown to three notes or more. Only a hint:
    the owner confirms it (PATCH maturity=ready); nothing moves by itself."""
    if row.maturity not in ("spark", "shaping"):
        return False
    return row.ready_suggested or bool(row.brief.strip()) or note_count >= 3
