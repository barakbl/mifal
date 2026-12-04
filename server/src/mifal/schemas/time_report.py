"""GET /api/time-report: where the time of the last finished tickets went (docs/dashboard.md, "Where the time goes")."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TimePhaseInfo(BaseModel):
    id: str
    label: str
    group: str  # run | check | review | wait | merge: the colour family of the bar


class TicketTime(BaseModel):
    repo: str
    repo_name: str
    number: int | None = None
    title: str = ""
    url: str | None = None
    pr: int | None = None
    merged_at: str | None = None
    total_ms: int = 0  # the sum of the phases
    phases: dict[str, int] = Field(default_factory=dict)  # phase id -> ms (only phases above 0)
    high_load: list[str] = Field(default_factory=list)  # phases that ran while the load was above the core count


class PhaseStat(BaseModel):
    id: str
    label: str
    group: str
    total_ms: int = 0
    median_ms: int = 0  # across every listed ticket, tickets without the phase count as 0
    share: float = 0.0  # of the total time of all listed tickets, 0..1
    high_load_tickets: int = 0  # tickets where the phase ran above the core count


class ThroughputDay(BaseModel):
    date: str
    merged: int


class Throughput(BaseModel):
    days: int = 7
    merged: int = 0
    per_hour: float = 0.0
    per_day: float = 0.0
    series: list[ThroughputDay] = Field(default_factory=list)


class TimeReport(BaseModel):
    last: int
    repos: list[str] = Field(default_factory=list)
    phases: list[PhaseStat] = Field(default_factory=list)  # in pipeline order
    tickets: list[TicketTime] = Field(default_factory=list)  # newest merge first
    total_ms: int = 0
    throughput: Throughput = Field(default_factory=Throughput)
    summary: str = ""  # "Tests took 46% of the time; waiting for a check slot 18%; ..."
