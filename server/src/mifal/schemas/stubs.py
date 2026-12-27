"""Schemas: stubs."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .decisions import DecisionChange
from .umbrella_contract import ContractChange


class Stub(BaseModel):
    """A stand-in the Coder declared because it depends on another ticket's work (issue #532)."""

    file: str
    line: int | None = None
    waits_on: int
    what: str
    requirement: str | None = None  # #1243: the ticket requirement ("R11") this stand-in leaves unmet


class Handoff(BaseModel):
    """The Coder's optional handover (#249): deviations, doubts and the stubs that wait on another ticket (#532)."""

    deviations: list[str] = Field(default_factory=list)
    unsure: list[str] = Field(default_factory=list)
    deviation_affects: dict[str, str] = Field(default_factory=dict)  # #740: deviation text -> the criterion it leaves undone
    stubs: list[Stub] = Field(default_factory=list)
    decision_changes: list[DecisionChange] = Field(default_factory=list)  # #621: departures from the plan's decisions
    contract_changes: list[ContractChange] = Field(default_factory=list)  # #1527: asks to change a promise of the contract


class RoundNotes(BaseModel):
    """The Coder's handover of one round."""

    round: int
    step: str  # step id
    deviations: list[str] = Field(default_factory=list)
    unsure: list[str] = Field(default_factory=list)
    deviation_affects: dict[str, str] = Field(default_factory=dict)  # #740: deviation text -> the criterion it leaves undone
    stubs: list[Stub] = Field(default_factory=list)  # the stand-ins this round declared (#2293)
