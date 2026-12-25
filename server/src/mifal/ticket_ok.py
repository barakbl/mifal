"""Who wrote a ticket, and the text the owner said OK to (docs/security.md, "Who wrote it").

A ticket of another author may hold text that tries to steer an agent. So mifal asks once when it goes to Ready, stores
that text, and every run reads the stored text, never the live one. When the live text differs before a step starts, the
run waits for the owner (`text_changed`). The owner's own tickets (the GitHub account mifal runs as) are not touched.
"""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from .db import TicketOkRow
from .db.clock import utcnow

#: the most of the body the confirm question carries; a longer body says so and points to GitHub
EXCERPT_CHARS = 20_000


def text_sha(title: str, body: str) -> str:
    """A hash of the title and the body. Runs of whitespace count as one space, so a change of line ends (GitHub's web
    editor does that) or an extra space asks for nothing; words that are joined or split are a change."""
    flat = "\n".join(" ".join(part.split()) for part in (title or "", body or ""))
    return hashlib.sha256(flat.encode()).hexdigest()[:16]


def is_bot(login: str | None) -> bool:
    return bool(login) and login.lower().endswith("[bot]")  # type: ignore[union-attr]


def is_other_author(author: str | None, viewer: str | None) -> bool:
    """Another author than the owner. When GitHub can't say which account mifal runs as, every author is "another"."""
    if not author:
        return False  # a ticket with no author (the fake GitHub, a deleted account) has nobody to doubt
    return viewer is None or author.lower() != viewer.lower()


def cached_viewer(rt: Any) -> str | None:
    """The GitHub account mifal runs as, read once per runtime (None while GitHub can't say; then it is asked again)."""
    cached = getattr(rt, "_ticket_ok_viewer", None)
    if isinstance(cached, str) and cached:
        return cached
    gh = getattr(getattr(rt, "ports", None), "github", None)
    if gh is None:
        return None
    from . import merge_manager  # imported late: it pulls in the whole merge stage

    viewer = merge_manager.viewer_login(gh)
    if isinstance(viewer, str) and viewer:
        rt._ticket_ok_viewer = viewer
        return viewer
    return None


def written_by(author: str | None, viewer: str | None) -> dict[str, Any] | None:
    """`{login, bot}` for a ticket of another author, None for the owner's own."""
    if not is_other_author(author, viewer):
        return None
    return {"login": author, "bot": is_bot(author)}


def written_by_model(author: str | None, viewer: str | None) -> Any:
    """`written_by` as the schema model (None for the owner's own ticket)."""
    from .schemas import WrittenBy

    info = written_by(author, viewer)
    return WrittenBy(**info) if info else None


def excerpt(body: str) -> str:
    """The body as it is, tags and comments included: the owner must see what an agent will read. Shown as plain text."""
    text = body or ""
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[:EXCERPT_CHARS] + f"\n\n[… cut after {EXCERPT_CHARS} characters of {len(text)}: read the rest on GitHub before you confirm]"


def get(engine: Engine, number: int) -> TicketOkRow | None:
    with Session(engine) as s:
        row = s.get(TicketOkRow, number)
        return row.model_copy() if row is not None else None


def confirmed_numbers(engine: Engine) -> set[int]:
    """The tickets that have an OK."""
    from sqlmodel import select

    with Session(engine) as s:
        return set(s.exec(select(TicketOkRow.number)).all())


def store(engine: Engine, issue: Any, by: str = "owner") -> TicketOkRow:
    """Remember the title and the body of `issue` as the text the owner said OK to."""
    sha = text_sha(issue.title, issue.body)
    with Session(engine) as s:
        row = s.get(TicketOkRow, issue.number) or TicketOkRow(number=issue.number)
        row.author, row.title, row.body, row.sha = issue.author, issue.title, issue.body, sha
        row.ok_at, row.ok_by, row.refused_sha = utcnow(), by, None
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.model_copy()


def refuse(engine: Engine, number: int, sha: str) -> None:
    """"Go on with the old text": the change with this hash is not asked about again."""
    with Session(engine) as s:
        row = s.get(TicketOkRow, number)
        if row is not None:
            row.refused_sha = sha
            s.add(row)
            s.commit()


def needs_ok(engine: Engine, issue: Any, viewer: str | None) -> bool:
    """Another author wrote it and its current text has no OK yet."""
    if not is_other_author(issue.author, viewer):
        return False
    row = get(engine, issue.number)
    return row is None or row.sha != text_sha(issue.title, issue.body)


def awaiting(issue: Any, viewer: str | None, confirmed: set[int], siblings: list[Any] = ()) -> bool:  # type: ignore[assignment]
    """The start label stands on a ticket that waits for the owner's OK (the card and the Inbox say it): another author
    wrote it and no OK exists. An umbrella waits when one of its open sub-tickets (`siblings`) does."""
    if getattr(issue, "umbrella", False):
        return any(
            s.state == "open" and s.number not in confirmed and is_other_author(s.author, viewer) for s in siblings
        )
    return issue.number not in confirmed and is_other_author(issue.author, viewer)


def waiting_sub(issue: Any, parent: Any, viewer: str | None, confirmed: set[int]) -> bool:
    """An open sub-ticket of a tracking umbrella that has no run, whose author is another and that has no OK: the start
    label of the umbrella left it waiting (it has no label of its own). It is asked about with "Send to Ready"."""
    return (
        parent is not None and bool(getattr(parent, "umbrella", False)) and bool(getattr(parent, "tracking", False))
        and issue.state == "open" and issue.number not in confirmed and is_other_author(issue.author, viewer)
    )


def changed(engine: Engine, issue: Any, viewer: str | None) -> TicketOkRow | None:
    """The stored row when another author's live text differs from the OK'd text (and that change was not refused)."""
    if not is_other_author(issue.author, viewer):
        return None
    row = get(engine, issue.number)
    if row is None:
        return None
    live = text_sha(issue.title, issue.body)
    return row if live != row.sha and live != row.refused_sha else None


def pinned(engine: Engine, issue: Any, viewer: str | None = None) -> Any:
    """`issue` with the title and body the owner said OK to, when there is an OK (a row exists only for the ticket of
    another author); otherwise `issue` itself. `viewer` is not needed: it is kept for the callers that have it."""
    row = get(engine, issue.number)
    if row is None or (row.title == issue.title and row.body == issue.body):
        return issue
    return issue.model_copy(update={"title": row.title, "body": row.body})


def agent_view(engine: Engine, gh: Any, issue: Any) -> Any:
    """What an agent may read of a ticket outside a run (umbrella inspector, studio): the OK'd text; for another author's
    ticket with no OK yet, no text at all (the title and body stay empty until the owner confirms it)."""
    if get(engine, issue.number) is not None:
        return pinned(engine, issue)
    from . import merge_manager  # imported late: it pulls in the whole merge stage

    if is_other_author(issue.author, merge_manager.viewer_login(gh)):
        return issue.model_copy(update={"title": "", "body": ""})
    return issue


def facts(issue: Any, viewer: str | None) -> dict[str, Any]:
    """What the confirm question shows about one ticket (the `tickets` of a 409 `author_confirm`)."""
    return {
        "number": issue.number, "title": issue.title, "author": issue.author or "", "bot": is_bot(issue.author),
        "text_sha": text_sha(issue.title, issue.body), "excerpt": excerpt(issue.body),
    }


def note(author: str, bot: bool) -> str:
    """"Written by @name, not you", and the bot variant."""
    return f"Written by the bot @{author}, not you" if bot else f"Written by @{author}, not you"
