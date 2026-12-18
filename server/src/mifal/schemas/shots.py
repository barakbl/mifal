"""#1059: a person accepted a design ticket without screenshots."""
from __future__ import annotations

from pydantic import BaseModel


class ShotsWaiver(BaseModel):
    by: str  # "@login", "ui", "manager" or "cli"
    why: str
    at: str
