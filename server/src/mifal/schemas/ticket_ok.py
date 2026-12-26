"""Who wrote a ticket when it is not the owner (docs/security.md, "Who wrote it")."""

from __future__ import annotations

from pydantic import BaseModel


class WrittenBy(BaseModel):
    """Another author than the owner: the card, Triage and the move to Ready say "Written by @login, not you"."""

    login: str
    bot: bool = False
