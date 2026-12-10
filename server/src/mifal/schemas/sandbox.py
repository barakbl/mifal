"""Schemas: sandboxes (docs/sandbox.md)."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .common import ENV_NAME_PATTERN

SANDBOX_NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"


class SandboxConfig(BaseModel):
    """`.mifal/sandbox/<name>/sandbox.yaml`. Unknown keys are kept: the ssh kind adds its own."""

    model_config = ConfigDict(extra="allow")
    kind: Literal["local", "ssh"] = "local"
    url: str = "http://127.0.0.1:{port}"  # may contain {port}
    ready_timeout_s: int = Field(default=60, ge=1, le=900)
    idle: Any = None  # not used yet
    env: list[str] = Field(default_factory=list)  # variable names only (added to the repo's env_allow)

    @field_validator("env")
    @classmethod
    def _env_names(cls, names: list[str]) -> list[str]:
        bad = [n for n in names if not re.match(ENV_NAME_PATTERN, n)]
        if bad:
            raise ValueError(f"not a variable name: {bad[0]!r}")
        return names


class SandboxResult(BaseModel):
    """The one JSON object `sandbox.sh` prints on stdout."""

    model_config = ConfigDict(extra="ignore")
    status: Literal["ok", "failed"]
    url: str = ""
    summary: str = ""
    logs_hint: str | None = None


class SandboxJobRef(BaseModel):
    """Who holds a sandbox now, or the last job that used it."""

    holder: str = ""
    kind: str = ""
    sha: str = ""
    started_at: str = ""


class SandboxView(BaseModel):
    name: str
    kind: Literal["local", "ssh"] = "local"
    url: str = ""
    default: bool = False
    status: Literal["idle", "busy", "broken"] = "idle"
    problems: list[str] = Field(default_factory=list)
    last_job: SandboxJobRef | None = None


class SandboxTestResult(BaseModel):
    ok: bool
    status: Literal["ok", "failed"]
    summary: str = ""
    logs_hint: str | None = None
    log_tail: str = ""


class SandboxDefaultBody(BaseModel):
    name: str = Field(pattern=SANDBOX_NAME_PATTERN)
