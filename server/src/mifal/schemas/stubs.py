"""Schemas: stubs."""

from __future__ import annotations

from pydantic import BaseModel


class Stub(BaseModel):
    """A stand-in the Coder declared because it depends on another ticket's work (issue #532)."""

    file: str
    line: int | None = None
    waits_on: int
    what: str
