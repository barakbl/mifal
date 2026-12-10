"""The sandbox stage of a `verify` run (docs/sandbox.md, "The verify stage"): where the merged commit is smoke-tested
before prod is deployed, and the hold that asks a person when it fails or cannot start."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: why the stage waits for a person: the app runs but a check failed | the sandbox did not come up | it crashed on start
SandboxHold = Literal["smoke_failed", "cannot_start", "crash"]
#: what the person chose
SandboxDecisionAction = Literal["deploy_anyway", "deploy_without_sandbox", "fix", "retry", "stop"]


class SandboxStage(BaseModel):
    """`VerifyInfo.sandbox`: the sandbox the merged commit goes through before prod."""

    name: str
    #: up | smoke | down | done: where the stage is (the board card text)
    phase: Literal["up", "smoke", "down", "done"] = "up"
    result: Literal["passed", "failed", "cannot_start"] | None = None
    hold: SandboxHold | None = None
    reason: str = ""
    checks: list[str] = Field(default_factory=list)  # the failed checks, one line each
    log_tail: str = ""
    url: str = ""
    #: the commit whose smoke passed in the sandbox: a resumed run does not repeat it
    passed_sha: str = ""
    decision: SandboxDecisionAction | None = None
    #: a person chose to deploy without a passed sandbox (anyway, or because it could not start)
    without_sandbox: bool = False
