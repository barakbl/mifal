"""Schemas: the time of a long agent step (#1405). Imports no sibling module, so `runs.py` can build on it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: why the step waits for a person: the check saw going in circles or no work, the grace time of an unclear step ran out,
#: the limit was reached with no extension left (or extensions are off)
ParkReason = Literal["circles", "stuck", "unclear", "limit"]


class StepTimeAsk(BaseModel):
    """An open question while the agent keeps working: the check could not tell, a person may answer until `until`."""

    asked_at: str
    until: str
    reason: str = ""


class StepTimeFacts(BaseModel):
    """What the question shows (taken when the step was stopped)."""

    worked_s: int = 0
    cost_usd: float = 0.0
    files_changed: int = 0
    last_line: str = ""
    commands: list[str] = Field(default_factory=list)


class StepTime(BaseModel):
    """The time of one agent node of a run (`RunRecord.step_time[node_id]`). It survives a restart and the pause."""

    step_id: str = ""
    base_s: int = 0
    #: the limit of the call that runs now (or ran last); `used_s` is what the calls before it worked
    limit_s: int = 0
    used_s: int = 0
    #: what all the calls of this node cost so far (`StepRecord.cost_usd` holds the last call only)
    cost_usd: float = 0.0
    #: automatic extensions taken, and the seconds all extensions (automatic and approved) added
    extensions: int = 0
    extra_s: int = 0
    #: granted by a person, to be used by the next call
    approved_s: int = 0
    session_id: str | None = None
    ask: StepTimeAsk | None = None
    #: the next call of this node continues the session: after an approval, or after a pause for a mifal update
    resume: Literal["approved", "update"] | None = None
    parked: ParkReason | None = None
    facts: StepTimeFacts | None = None


class StepTimeRunState(BaseModel):
    """Mixed into `RunRecord`."""

    step_time: dict[str, StepTime] = Field(default_factory=dict)


class StepTimeView(BaseModel):
    """What the card, the run page and the API show about the limit of a step."""

    step_id: str
    node_name: str = ""
    base_s: int
    extra_s: int = 0
    extensions: int = 0
    max_extensions: int = 2
    asking: bool = False
    waiting: bool = False


class StepTimeRequest(BaseModel):
    """`POST .../step-time`: a person gives a step more time, or stops it."""

    choice: Literal["extend", "stop"]
    minutes: int | None = Field(None, ge=1, le=240)
    step_id: str | None = None
