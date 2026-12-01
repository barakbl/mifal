"""Schemas: risk from the diff (docs/merge-stage.md, "Risk from the diff")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .common import RiskLevel

RiskMode = Literal["off", "observe", "enforce"]
MAX_RISK_RULES = 100
MAX_GLOB_LENGTH = 200


class RiskPathRule(BaseModel):
    """One `glob → level` rule. The strictest matching rule decides; the list order is the order of the reasons."""

    glob: str = Field(min_length=1, max_length=MAX_GLOB_LENGTH)
    level: RiskLevel

    @field_validator("glob")
    @classmethod
    def _glob(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("the glob is empty")
        if v.startswith("/"):
            raise ValueError("the glob is relative to the repo root: drop the leading /")
        if "\\" in v or "\0" in v:
            raise ValueError("use / in a glob, no backslashes")
        return v


def default_risk_paths() -> list[RiskPathRule]:
    manifests = [
        "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "pyproject.toml", "uv.lock",
        "requirements*.txt", "Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "Gemfile", "Gemfile.lock",
    ]
    return [RiskPathRule(glob=".github/workflows/**", level="high")] + [
        RiskPathRule(glob=f"**/{m}", level="medium") for m in manifests
    ]


class RiskRules(BaseModel):
    """The repo's rules for the risk from the diff (Repo Settings → Merge)."""

    mode: RiskMode = "observe"
    paths: list[RiskPathRule] = Field(default_factory=default_risk_paths, max_length=MAX_RISK_RULES)
    #: more changed lines than this: medium / high (generated files and lockfiles are not counted)
    medium_lines: int = Field(800, ge=1, le=1_000_000)
    high_lines: int = Field(2000, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def _thresholds(self) -> "RiskRules":
        if self.medium_lines > self.high_lines:
            raise ValueError("the medium threshold must not be above the high threshold")
        return self


class DiffFile(BaseModel):
    """What the risk score needs to know about one changed file; stored so a rule edit can re-score without git."""

    path: str
    added: int = 0
    deleted: int = 0
    removed: bool = False  # the file is deleted by the diff


class DiffReason(BaseModel):
    kind: Literal["rule", "size", "flag"]
    level: RiskLevel
    text: str


class DiffRisk(BaseModel):
    level: RiskLevel
    reasons: list[DiffReason] = Field(default_factory=list)
    lines: int = 0  # counted changed lines
    files: list[DiffFile] = Field(default_factory=list)
    migration: bool = False  # the Planner's migration flag at the time
    mode: RiskMode = "observe"
    head_sha: str | None = None
    computed_at: str = ""


class EffectiveRisk(BaseModel):
    """The stricter of the Planner's level and the diff's, with the reason."""

    level: RiskLevel
    planner_level: RiskLevel | None = None
    diff_level: RiskLevel | None = None
    reason: str = ""
    mode: RiskMode = "observe"


class RiskPreviewRequest(BaseModel):
    rules: RiskRules
    refresh: bool = False  # read the file list of old PRs from GitHub (at most 100, then cached)


class RiskPreviewItem(BaseModel):
    number: int
    pr: int | None = None
    title: str = ""
    merged_at: str | None = None
    planner_level: RiskLevel | None = None
    diff_level: RiskLevel | None = None
    reasons: list[DiffReason] = Field(default_factory=list)
    effective_level: RiskLevel
    would_wait: bool = False
    #: stored = the run kept the diff facts; github = read now; missing = no facts (press Load)
    source: Literal["stored", "github", "missing"] = "stored"


class RiskPreview(BaseModel):
    items: list[RiskPreviewItem] = Field(default_factory=list)
    total: int = 0
    would_wait: int = 0
    missing: int = 0
    days: int = 30
