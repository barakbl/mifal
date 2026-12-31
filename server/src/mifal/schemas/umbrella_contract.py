"""Schemas: the contract file of an autonomous umbrella (docs/autonomous-umbrella.md, #1527)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

_Kind = Literal["new", "stays"]
_State = Literal["met", "not_met", "not_checked", "person"]
_ReqState = Literal["waiting", "accepted", "refused"]


class Promise(BaseModel):
    id: str
    text: str
    kind: _Kind
    check: str  # a test path (maybe `::name`) or `person: ...`
    tickets: list[int] = Field(default_factory=list)
    line: int = 0  # the line of the promise's `id` in the file
    #: the owner dropped it at the end (#1532): `dropped: true` in the file; `contract_of` leaves it out, so nothing checks it
    dropped: bool = False


class TestRule(BaseModel):
    __test__ = False  # not a pytest class

    paths: list[str]
    run: str


class NewTicket(BaseModel):
    """A ticket the contract says is missing (#1529): mifal opens it once the contract is in the shared branch."""

    key: str
    title: str
    text: str
    #: other new tickets (their keys) or tickets of the umbrella (numbers)
    blocked_by: list[str | int] = Field(default_factory=list)
    promises: list[str] = Field(default_factory=list)
    estimate_usd: float | None = None
    why: str = ""
    line: int = 0


class TicketEstimate(BaseModel):
    """The contract's own number for a ticket that is given (or new), with its reason."""

    ticket: int
    usd: float
    why: str
    line: int = 0


class Lane(BaseModel):
    """A group of tickets that change the same files: one ticket, one run, one review and one merge at a time."""

    key: str
    title: str
    owns: list[str]
    #: keys of `new_tickets` rows or numbers of tickets the umbrella has, in the order to build them
    steps: list[str | int]
    #: other lanes (keys), or tickets in no lane (keys or numbers)
    blocked_by: list[str | int] = Field(default_factory=list)
    #: shared helpers the lane must use (#1585): free text, written into the lane ticket
    helpers: list[str] = Field(default_factory=list)
    line: int = 0


class UmbrellaContract(BaseModel):
    promises: list[Promise]
    tests: list[TestRule] = Field(default_factory=list)
    new_tickets: list[NewTicket] = Field(default_factory=list)
    estimates: list[TicketEstimate] = Field(default_factory=list)
    lanes: list[Lane] = Field(default_factory=list)
    #: files a build makes (read and checked only)
    built: list[str] = Field(default_factory=list)


class PromiseResult(BaseModel):
    state: _State
    reason: str = ""


class ContractChange(BaseModel):
    """What a Coder asks for in its handover: new text for one promise, and why."""

    promise: str = Field(min_length=1, max_length=40)
    new_text: str = Field(min_length=1, max_length=600)
    why: str = Field(min_length=1, max_length=1200)


class ContractRequest(BaseModel):
    id: str
    ticket: int
    promise: str
    new_text: str
    why: str
    old_text: str = ""
    state: _ReqState = "waiting"
    reason: str = ""
    written: bool = False
    #: the Coder's version of the tests the promise names (path -> text), kept to be written when it is accepted
    files: dict[str, str] = Field(default_factory=dict)
    #: hash of each of those tests in the lock when the request came
    seen: dict[str, str] = Field(default_factory=dict)
    #: #1532: the tests as they were before this change was written (path -> text), to bring the old promise back
    old_files: dict[str, str] = Field(default_factory=dict)
    #: the owner brought the old promise back at the gate
    restored: bool = False
