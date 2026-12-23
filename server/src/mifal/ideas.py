"""Ideas (docs/design/976-*): create one from a line, add notes, search, suggest tags. Per repo, local only.

Notes are kept as written and never edited (R73). Tag suggestion is deterministic (a keyword map onto the starter
set): no model call, so no cost; `suggest_tags` is the one place a later AI call would replace.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

from sqlmodel import Session, col, select

from .db import IdeaBriefVersionRow, IdeaFileRow, IdeaLinkRow, IdeaNoteRow, IdeaRow, IssueRow, RunRow, TriageRow, utcnow
from .config import Project
from .runtime.states import is_listed_active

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


def capture(s: Session, text: str, source_kind: str, source_detail: str = "", tags: list[str] | None = None) -> tuple[IdeaRow, list[str]]:
    """The one capture path (page, CLI, chat): tags given are kept as they are; without any, the suggestions are stored.
    Returns the idea and the suggested tags."""
    suggested = suggest_tags(text) if tags is None else []
    return create_idea(s, text, tags if tags is not None else suggested, source_kind, source_detail), suggested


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


# -- the brief and its versions -------------------------------------------------------------------

#: the sections of a brief, as `## ` headings of the markdown (the page shows them in this order)
BRIEF_SECTIONS = ["Problem", "Who it is for", "Shape of a solution", "Scope", "Open questions", "Risks"]


def save_brief(s: Session, row: IdeaRow, text: str, by: str) -> IdeaBriefVersionRow | None:
    """Store `text` as the next brief version (and as the idea's current brief). Nothing changes, and None comes back,
    when it equals the current brief. A save by the owner uses `by="you"`."""
    assert row.id is not None
    if text.strip() == row.brief.strip():
        return None
    version = IdeaBriefVersionRow(idea_id=row.id, version=brief_versions_of(s, row.id) + 1, text=text, by=by or "you")
    s.add(version)
    row.brief = text
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    s.refresh(version)
    return version


def brief_versions(s: Session, idea_id: int) -> list[IdeaBriefVersionRow]:
    return list(s.exec(select(IdeaBriefVersionRow).where(IdeaBriefVersionRow.idea_id == idea_id).order_by(col(IdeaBriefVersionRow.version))))


def restore_version(s: Session, row: IdeaRow, version: int, by: str = "you") -> IdeaBriefVersionRow | None:
    """Bring an old version back as a new one (history is never rewritten). None when it is already the current brief."""
    assert row.id is not None
    old = next((v for v in brief_versions(s, row.id) if v.version == version), None)
    if old is None:
        raise KeyError(version)
    return save_brief(s, row, old.text, by)


# -- state of the ticket(s) -----------------------------------------------------------------------


def ticket_numbers_of(row: IdeaRow) -> list[int]:
    try:
        value = json.loads(row.ticket_numbers_json or "[]")
    except json.JSONDecodeError:
        value = []
    nums = [n for n in value if isinstance(n, int)] if isinstance(value, list) else []
    if row.ticket_number is not None and row.ticket_number not in nums:
        nums.insert(0, row.ticket_number)
    return nums


def ticket_state(s: Session, number: int | None) -> str | None:
    """open | closed | merged for a ticket in the issue cache (merged: a run of it has a merged PR); None when unknown."""
    if number is None:
        return None
    issue = s.get(IssueRow, number)
    if issue is None:
        return None
    if issue.state == "closed":
        merged = s.exec(select(RunRow.id).where(RunRow.issue_number == number, RunRow.pr_state == "merged")).first()
        return "merged" if merged is not None else "closed"
    return "open"


def ticket_progress(s: Session, numbers: list[int]) -> dict[int, dict]:
    """Where the tickets stand, for all of `numbers` in three queries (#1304: the list must not cost a query per idea).
    Each value: title, state (open|closed|merged|None), column, board, step (ticket|queued|running|pr|merged), pr_number."""
    out: dict[int, dict] = {}
    if not numbers:
        return out
    issues = {i.number: i for i in s.exec(select(IssueRow).where(col(IssueRow.number).in_(numbers)))}
    runs: dict[int, RunRow] = {}
    for r in s.exec(select(RunRow).where(col(RunRow.issue_number).in_(numbers)).order_by(col(RunRow.id))):
        if r.issue_number is not None and r.kind != "explore":
            runs[r.issue_number] = r  # the newest run wins
    boards = {t.number: t.board for t in s.exec(select(TriageRow).where(col(TriageRow.number).in_(numbers)))}
    for n in numbers:
        issue, run = issues.get(n), runs.get(n)
        if issue is None:
            out[n] = {"title": "", "state": None, "column": "", "board": "", "step": "ticket", "pr_number": None}
            continue
        merged = run is not None and run.pr_state == "merged"
        state = ("merged" if merged else "closed") if issue.state == "closed" else "open"
        if state == "merged":
            step, column = "merged", "Done"
        elif state == "closed":
            step, column = "ticket", "Closed"
        elif run is not None and run.pr_state == "open":
            step, column = "pr", "In review"
        elif run is not None and run.status == "running":
            step, column = "running", "In progress"
        elif run is not None and is_listed_active(run.status):
            step, column = "queued", "Queued"
        else:
            step, column = "ticket", "Ready" if issue.ready_since is not None else "Backlog"
        board = issue.workflow_id or boards.get(n) or (run.workflow_id if run is not None else "") or ""
        out[n] = {"title": issue.title, "state": state, "column": column, "board": board, "step": step,
                  "pr_number": run.pr_number if run is not None else None}
    return out


# -- files ----------------------------------------------------------------------------------------

MAX_FILE_BYTES = 10 * 1024 * 1024
IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_SAFE_SUFFIX = re.compile(r"^\.[A-Za-z0-9]{1,10}$")


def clean_file_name(name: str) -> str:
    """The name as shown: no folder part, no control characters, at most 120 characters."""
    base = re.split(r"[\\/]", name.replace("\x00", ""))[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip().lstrip(".")
    return base[:120] or "file"


def mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def too_large_message(size: int) -> str:
    return f"file is {mb(size)}; the limit is {mb(MAX_FILE_BYTES)}. next: pick a smaller file or link to it instead"


def save_file(project: Project, s: Session, row: IdeaRow, name: str, mime: str, data: bytes) -> IdeaFileRow:
    """Write the bytes under a generated name (never the client's path) and record the file."""
    assert row.id is not None
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(too_large_message(len(data)))
    shown = clean_file_name(name)
    suffix = Path(shown).suffix
    stored = uuid.uuid4().hex + (suffix.lower() if _SAFE_SUFFIX.match(suffix) else "")
    folder = ideas_dir(project, row.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / stored).write_bytes(data)
    mime = mime.split(";")[0].strip().lower() or "application/octet-stream"
    rec = IdeaFileRow(idea_id=row.id, name=shown, stored_name=stored, mime=mime, size=len(data))
    s.add(rec)
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    s.refresh(rec)
    return rec


def file_path(project: Project, rec: IdeaFileRow) -> Path:
    return ideas_dir(project, rec.idea_id) / rec.stored_name


def files_of(s: Session, idea_id: int) -> list[IdeaFileRow]:
    return list(s.exec(select(IdeaFileRow).where(IdeaFileRow.idea_id == idea_id).order_by(col(IdeaFileRow.id))))


def remove_file(project: Project, s: Session, rec: IdeaFileRow) -> None:
    file_path(project, rec).unlink(missing_ok=True)
    s.delete(rec)
    s.commit()


def drop_idea_files(project: Project, idea_id: int) -> None:
    shutil.rmtree(ideas_dir(project, idea_id), ignore_errors=True)


# -- links ----------------------------------------------------------------------------------------


def check_link(s: Session, kind: str, target: str) -> str:
    """The cleaned target, or ValueError with a one-line reason: a URL is http(s), a ticket and an idea exist."""
    target = target.strip()
    if kind == "url":
        if not re.match(r"^https?://[^\s/]+\S*$", target, re.IGNORECASE):
            raise ValueError("a link needs a full http or https address")
        return target
    if kind in ("ticket", "idea"):
        digits = target.lstrip("#")
        if not digits.isdigit():
            raise ValueError(f"a {kind} link is a number")
        n = int(digits)
        if kind == "ticket" and s.get(IssueRow, n) is None:
            raise ValueError(f"no ticket #{n} on this repo's boards")
        if kind == "idea" and s.get(IdeaRow, n) is None:
            raise ValueError(f"no idea #{n}")
        return str(n)
    if not target or ".." in target.split("/") or target.startswith("/"):
        raise ValueError("a brain link is a note id like repos/owner/name/gotchas/some-note")
    return target


def links_of(s: Session, idea_id: int) -> list[IdeaLinkRow]:
    return list(s.exec(select(IdeaLinkRow).where(IdeaLinkRow.idea_id == idea_id).order_by(col(IdeaLinkRow.id))))


# -- close, reopen --------------------------------------------------------------------------------


def close_idea(s: Session, row: IdeaRow, reason: str) -> None:
    """Closed ideas stay: kept, searchable, reopenable (R19)."""
    row.maturity = "closed"
    row.closed_reason = reason.strip() or None
    row.updated_at = utcnow()
    s.add(row)
    s.commit()


def reopen_idea(s: Session, row: IdeaRow) -> None:
    """Back to Ready when it has a brief, else to Shaping."""
    row.maturity = "ready" if row.brief.strip() else "shaping"
    row.closed_reason = None
    row.updated_at = utcnow()
    s.add(row)
    s.commit()


# -- the sketch -----------------------------------------------------------------------------------

#: the AI's drawing queue per (repo folder, idea): {"id": n, "ops": [...], "drawing": bool}. Memory only: a drawing
#: not yet fetched is lost on a restart, which is harmless.
_OPS: dict[tuple[str, int], dict] = {}


def queue_ops(project: Project, idea_id: int, ops: list[dict], drawing: bool) -> dict:
    key = (str(project.mifal_dir), idea_id)
    cur = _OPS.get(key, {"id": 0, "ops": [], "drawing": False})
    nxt = {"id": cur["id"] + 1 if ops else cur["id"], "ops": ops or cur["ops"], "drawing": drawing}
    _OPS[key] = nxt
    return nxt


def current_ops(project: Project, idea_id: int) -> dict:
    return _OPS.get((str(project.mifal_dir), idea_id), {"id": 0, "ops": [], "drawing": False})


def drop_ops(project: Project, idea_id: int) -> None:
    _OPS.pop((str(project.mifal_dir), idea_id), None)


def sketch_png_path(project: Project, idea_id: int) -> Path:
    return ideas_dir(project, idea_id) / "sketch.png"
