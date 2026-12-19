"""Schemas: small models of the Finish step: the PR it opens, and a split criterion that restates a decided finding (#1155)."""

from __future__ import annotations

from pydantic import BaseModel


class FinishPr(BaseModel):
    number: int
    url: str = ""


class Restated(BaseModel):
    """An acceptance criterion of a ticket that restates a finding the design review decided to leave as is."""

    ticket: str
    criterion: str
    #: the rejected change behind the finding (`Reopen the finding` reopens it)
    pin_id: str
    finding: str
    screen: str = ""
    #: the finding's line in the ticket's `## Decided in the design review` section (without the `Decided:` prefix)
    line: str = ""


class RestatedCheck(BaseModel):
    """`POST /issues/{n}/design/split/restated`: the criteria of the given tickets that restate a decided finding."""

    restated: list[Restated] = []
