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


class TestRule(BaseModel):
    __test__ = False  # not a pytest class

    paths: list[str]
    run: str


class UmbrellaContract(BaseModel):
    promises: list[Promise]
    tests: list[TestRule] = Field(default_factory=list)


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
