"""Schemas: runtime status."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .common import RuntimeState


class RuntimeStatus(BaseModel):
    state: RuntimeState
    external_owner: str | None = None  # "mifal run · pid 123 · host"
    #: phase 4: ids of active workflows
    active_workflows: list[str] = Field(default_factory=list)
    repo: str | None
    running: int = 0
    queued: int = 0
    max_concurrent: int = 3
    last_sync_at: str | None = None
    sync_error: str | None = None
    #: `MIFAL_POLL_INTERVAL_S` when set: the engine polls at this interval instead of `poll_interval_s`
    poll_interval_override_s: int | None = None
    #: the repo is idle (nothing active for 10 minutes): it syncs at the idle pace until something happens
    idle: bool = False
    #: seconds between sync passes in force right now (None while not running)
    poll_every_s: int | None = None
    #: blockers shown as "Setup needed": "no_active_workflow" | "no_repo" | "gh_missing" | "gh_auth" | "git_missing"
    needs_setup: list[str] = Field(default_factory=list)
    #: phase 6: `.mifal/context/profile.json` exists (the board's "Verify" banner renders with the board, no extra
    #: request and no layout shift); None = unknown
    has_profile: bool | None = None
    #: stacked umbrellas: umbrella number -> queued sub-ticket runs that wait only for a slot
    waiting_for_slot: dict[int, int] = Field(default_factory=dict)
    #: GitHub API numbers of the last hour (None: not measured, e.g. the fake GitHub or the process transport)
    github_calls_1h: int | None = None
    #: share of those calls answered "304 Not Modified", in percent
    github_not_modified_pct: int | None = None
    #: the REST budget left, from the last response
    github_remaining: int | None = None
    #: #359: free GB on the repo's volume and the limit below which nothing starts
    disk_free_gb: float | None = None
    disk_min_gb: int | None = None
    #: #398: the Claude usage limit is in effect: when mifal resumes (ISO time) and how many runs wait for it
    usage_limit_until: str | None = None
    usage_limit_waiting: int = 0
