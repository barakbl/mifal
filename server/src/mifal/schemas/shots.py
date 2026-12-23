"""#1059: a person accepted a design ticket without screenshots."""
from __future__ import annotations

from pydantic import BaseModel


class ShotsWaiver(BaseModel):
    by: str  # "@login", "ui", "manager" or "cli"
    why: str
    at: str


class AcceptedFinding(BaseModel):
    """#1243: a blocking finding a person accepted ("nothing changed?" review): it no longer blocks."""

    by: str
    why: str
    at: str
    file: str | None = None
    line: int | None = None
    summary: str
    item: str = ""  # the ticket item (requirement id or text) the finding belongs to; "" = none (#1351)
    kind: str = ""  # the verdict word of a spec finding: partial / missing / cant_verify; "" = none
