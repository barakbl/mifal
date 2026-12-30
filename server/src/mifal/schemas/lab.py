"""Schemas: the Lab's experiments as the API answers them (#1385, docs/lab.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .lab_ask import LabBefore
from .lab_trial import LabEstimate, LabFileMatchCheck, LabMeasureRef, LabProgress, LabSides, LabStoppedSides, LabTicketRow


class LabExperiment(BaseModel):
    """One experiment: its plan, state and result. The same fields as `LabExperimentRow`, with lists and objects as JSON."""

    model_config = ConfigDict(extra="ignore")

    id: int
    repo: str
    mode: Literal["trial", "explore"]
    state: str
    version: int
    previous_id: int | None = None
    replicates: int | None = None
    stop_reason: str = ""
    verdict: str | None = None
    result: dict[str, Any] | None = None
    decision: str | None = None
    decision_note: str = ""
    locked_at: str | None = None
    plan_hash: str = ""
    replication: Literal["not_repeated", "confirmed", "not_confirmed"] | None = None
    created: str
    updated: str
    question: str = ""
    source: str = "owner"
    background: str = ""
    background_refs: list[str] = []
    h1: str = ""
    h0: str = ""
    other_explanations: str = ""
    change: dict[str, Any] | None = None
    step: str = ""
    main_measure: str = ""
    side_measures: list[str] = []
    min_difference: float | None = None
    tickets: int | None = None
    looks: list[int] = []
    budget_usd: float | None = None
    #: why a paused experiment waits (#1386): the gate's code and its words; empty when it is not paused
    pause_code: Literal["", "usage_limit", "ticket", "hours", "experiment", "budget", "no_runner", "docker", "error"] = ""
    pause_reason: str = ""
    #: #1409: the experiment does not wait for tickets (not a plan field)
    no_wait: bool = False
    #: #1388: `same_against_same` for the owner's self-check, empty for a real Trial
    self_check: str = ""
    #: #1465: the plan of a bring-your-own test (`step: own`): the commit, the cases, the score script, the unit, the direction, the time
    #: limit and the cases `mifal lab check` tried; null for every other experiment
    own: dict[str, Any] | None = None


class LabEvent(BaseModel):
    at: str
    kind: str
    from_state: str = ""
    to_state: str = ""
    who: str = ""
    note: str = ""


class LabByBilling(BaseModel):
    api: float = 0.0
    subscription: float = 0.0


class LabBudget(BaseModel):
    """The money of an experiment (#1386): booked, held by the running job, and what is left. `subscription` amounts are a
    measure, not a bill."""

    limit_usd: float
    spent_usd: float
    held_usd: float
    left_usd: float
    by_billing: LabByBilling


class LabJob(BaseModel):
    key: str
    title: str
    status: Literal["open", "running", "done", "failed"]
    max_usd: float
    cost_usd: float | None = None
    billing: Literal["api", "subscription"] | None = None
    error: str = ""
    attempts: int = 0


class LabJobs(BaseModel):
    open: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0
    items: list[LabJob] = []


class LabExperimentDetail(LabExperiment):
    budget: LabBudget | None = None
    jobs: LabJobs = LabJobs()
    events: list[LabEvent]
    earlier: list[LabExperiment]
    replications: list[LabExperiment]
    #: #1388, a Trial of the Planner only: the estimate before it runs, the counts while it runs, and the limit of the measure
    estimate: LabEstimate | None = None
    progress: LabProgress | None = None
    limit_note: str | None = None
    #: #1419: the two sides with the defaults filled in (the pinned ones once the tickets are picked); null for an Explore and for a
    #: change that is missing or cannot be run
    sides: LabSides | None = None
    #: #1419: the plan fields a draft still lacks, by the rule of submit; empty in every other state
    missing: list[str] = []
    #: #1422: a Trial of the Planner that is counted, decided or stopped: the counted tickets, then the ones left out; null otherwise
    ticket_rows: list[LabTicketRow] | None = None
    #: #1422: the averages of a stopped Trial that counted a ticket; null otherwise
    stopped_sides: LabStoppedSides | None = None
    #: #1460: the unit and the direction of the main measure of a Trial of the Planner; null for another experiment and for a measure the catalog does not know
    measure: LabMeasureRef | None = None
    #: #1462: a complete draft of a Trial of the Planner: what it costs, the chance of finding the difference, the Trials counted so far and an earlier experiment with the same blocks; null otherwise
    before: LabBefore | None = None
    #: #1461: a stopped Trial of cost, minutes or turns: the file match of both sides next to it (a result carries its own)
    file_match_check: LabFileMatchCheck | None = None


    #: #1464: an Explore that changed code: the patch it left (cut at 200 KB), shown and never applied; null otherwise
    patch_text: str | None = None


class LabDecided(LabExperimentDetail):
    warnings: list[str] = []


class LabCount(BaseModel):
    counted: int
    with_difference: int
    expected_false: float
    text: str
    #: #1418: the same in plain words for the page; empty when no Trial was counted
    chance_text: str = ""


class LabListItem(LabExperiment):
    """A row of the list (#1418): the experiment, the money booked so far and, for a running or paused Trial of the Planner, the
    tickets done. Kept off `LabExperiment`, which `earlier` and `replications` share."""

    spent_usd: float = 0.0
    progress: LabProgress | None = None


class LabList(BaseModel):
    items: list[LabListItem]
    count: LabCount


class LabBenchGroup(BaseModel):
    size: Literal["1-3", "4-8", "9+"]
    area: Literal["server", "web", "both"]
    tickets: int
    unused: int
    explore: int
    trial: int


class LabBenchUses(BaseModel):
    times: int
    tickets: int


class LabBenchLeftOut(BaseModel):
    reason: Literal[
        "not_succeeded", "other_kind", "no_prompt", "no_plan_files", "not_a_fresh_start", "start_commit_missing",
        "unknown_merge", "already_in_start", "no_code_files", "older_run",
    ]
    text: str
    runs: int


class LabBench(BaseModel):
    """#1387: which old tickets a Planner Trial can replay, how often they were used, and why other runs cannot be used."""

    runs: int
    usable: int
    groups: list[LabBenchGroup]
    uses: list[LabBenchUses]
    left_out: list[LabBenchLeftOut]
