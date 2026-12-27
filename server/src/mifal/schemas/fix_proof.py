"""Schemas: the proof that the fix of a flaky test works (docs/flaky-tests.md, "Fix not proven")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FixProof(BaseModel):
    """`RunRecord.fix_proof`: what the run of a `mifal:flaky-fix` ticket found out after Run tests."""

    state: Literal["proven", "not_proven"]
    tests: list[str] = Field(default_factory=list)  # the flaky tests the ticket is about
    how: Literal["seed", "chaos", "changed_test"] | None = None
    proof_test: str = ""  # the test that failed on the merge base and passes on the branch
    seed: int | None = None  # the MIFAL_TEST_SEED or chaos seed of the proof
    tried: list[str] = Field(default_factory=list)  # what was tried, one line each
    reason: str = ""  # why it could not even be checked (not a pytest test, no test command, setup failed)
    seconds: float = 0.0
    round_step: str = ""  # the Run tests step whose "fail" sent the Coder its one round (a Coder that changes nothing is fine then)
    tree: str = ""  # the tree hash of the branch that was checked: the same code is not checked twice
