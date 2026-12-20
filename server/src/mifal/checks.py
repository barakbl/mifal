"""Checks registry: scan `.mifal/checks/` and upsert rows in SQLite."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select

from .config import Project
from .db import Check, utcnow
from .schemas import CheckDetail, CheckSummary
from .util import iso

CHECK_SUFFIXES = {".sh", ".py"}


def _scan_disk(project: Project) -> set[str]:
    base = project.checks_dir
    found: set[str] = set()
    if not base.is_dir():
        return found
    for p in base.rglob("*"):
        rel = p.relative_to(base)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if p.is_file() and p.suffix in CHECK_SUFFIXES:
            found.add(rel.as_posix())
    return found


def scan_checks(project: Project, session: Session) -> list[Check]:
    """Upsert rows for files on disk; flag vanished ones missing, un-flag returnees."""
    on_disk = _scan_disk(project)
    rows = {c.path: c for c in session.exec(select(Check)).all()}
    for path in sorted(on_disk):
        row = rows.get(path)
        if row is None:
            # Another session may insert the same path after our read: let the
            # database skip the duplicate instead of failing on checks.path.
            session.execute(
                insert(Check)
                .values(path=path, missing=False, created_at=utcnow())
                .on_conflict_do_nothing(index_elements=["path"])
            )
        elif row.missing:
            row.missing = False
            session.add(row)
    for path, row in rows.items():
        if path not in on_disk and not row.missing:
            row.missing = True
            session.add(row)
    session.commit()
    return list(session.exec(select(Check).order_by(Check.id)).all())  # type: ignore[arg-type]


def to_summary(c: Check) -> CheckSummary:
    assert c.id is not None
    return CheckSummary(
        id=c.id,
        path=c.path,
        name=Path(c.path).stem,
        missing=c.missing,
        created_at=iso(c.created_at),
    )


def to_detail(project: Project, c: Check) -> CheckDetail:
    content: str | None = None
    if not c.missing:
        path = (project.checks_dir / c.path).resolve()
        if path.is_relative_to(project.checks_dir.resolve()) and path.is_file():
            content = path.read_text(encoding="utf-8", errors="replace")
    return CheckDetail(**to_summary(c).model_dump(), content=content)
