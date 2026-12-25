"""Schemas: the before/after phone shots of a run (docs/phone-audit.md, "Reviewers")."""

from __future__ import annotations

from pydantic import BaseModel, Field


class PhoneSkip(BaseModel):
    """A touched route without shots, and why ("over the route limit", "time limit", "dependencies changed", ...)."""

    pattern: str
    reason: str


class PhoneState(BaseModel):
    """`<run>/phone-audit/state.json`: what the shots of this run cover. `before` is made once per run (a route is tried once),
    `after` again when web files changed since `after_sha`."""

    before_sha: str | None = None
    after_sha: str | None = None
    before: list[str] = Field(default_factory=list)  # route patterns whose four before shots exist
    before_tried: list[str] = Field(default_factory=list)  # patterns the before side was run for (never retried)
    after: list[str] = Field(default_factory=list)
    skipped: list[PhoneSkip] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)  # `route | size | theme | rule: detail` of the after shots
    areas: dict[str, str] = Field(default_factory=dict)  # route pattern -> area folder, for every route shot or skipped
    #: HEAD of the tree whose server code the app ran for each side (None: the shots did not make their own environment)
    before_server_sha: str | None = None
    after_server_sha: str | None = None
    #: Coder steps (without a commit) whose "the picture is wrong" answer got fresh after-shots (once each, #1485)
    reshot_for: list[str] = Field(default_factory=list)


class PhoneShotPair(BaseModel):
    size: str
    theme: str
    before: str | None = None  # path under `phone-audit/`, e.g. `before/board/r-repo-360-light.png`
    after: str | None = None


class PhoneRouteShots(BaseModel):
    pattern: str
    area: str
    shots: list[PhoneShotPair] = Field(default_factory=list)


class PhoneShots(BaseModel):
    """GET /api/runs/{ticket}/{seq}/phone-audit"""

    before_sha: str | None = None
    after_sha: str | None = None
    routes: list[PhoneRouteShots] = Field(default_factory=list)
    skipped: list[PhoneSkip] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
