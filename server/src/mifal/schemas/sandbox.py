"""Schemas: sandboxes (docs/sandbox.md)."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .common import ENV_NAME_PATTERN

SANDBOX_NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
_BAD_CHARS = re.compile(r"[\s\x00-\x1f\x7f]")


def _safe_ssh_word(value: str, what: str) -> str:
    """A host, user or key path that cannot become an ssh option or a config line (no leading `-`, no whitespace)."""
    if not value or value.startswith("-") or _BAD_CHARS.search(value):
        raise ValueError(f"{what} must not be empty, start with '-' or contain whitespace: {value!r}")
    return value


def _safe_remote_dir(value: str) -> str:
    """`~/x` or an absolute path of at least two parts: never `/` or the home folder itself."""
    if _BAD_CHARS.search(value) or "'" in value or '"' in value or ".." in value.split("/"):
        raise ValueError(f"remote_dir must not contain whitespace, quotes or '..': {value!r}")
    parts = [p for p in value.split("/") if p]
    if value.startswith("~/"):
        ok = len(parts) >= 2
    else:
        ok = value.startswith("/") and len(parts) >= 2
    if not ok:
        raise ValueError("remote_dir must be ~/<folder> or an absolute path with two or more parts, never / or ~")
    return value


class SandboxConfig(BaseModel):
    """`.mifal/sandbox/<name>/sandbox.yaml`. Unknown keys are kept: the ssh kind adds its own."""

    model_config = ConfigDict(extra="allow")
    kind: Literal["local", "ssh"] = "local"
    url: str = "http://127.0.0.1:{port}"  # may contain {port}
    ready_timeout_s: int = Field(default=60, ge=1, le=900)
    idle: Any = None  # not used yet
    env: list[str] = Field(default_factory=list)  # variable names only (added to the repo's env_allow)
    # kind: ssh (#638). No key material is ever stored: `identity_file` is a path, the agent does the rest.
    host: str = ""  # an alias of ~/.ssh/config, or a host name
    user: str = ""
    ssh_port: int | None = Field(default=None, ge=1, le=65535)
    identity_file: str = ""
    remote_dir: str = ""
    remote_port: int | None = Field(default=None, ge=1, le=65535)
    tunnel: bool = True  # reach the app through `ssh -N -L`; false: `url` is a direct URL
    min_disk_mb: int = Field(default=2048, ge=0)

    @field_validator("env")
    @classmethod
    def _env_names(cls, names: list[str]) -> list[str]:
        bad = [n for n in names if not re.match(ENV_NAME_PATTERN, n)]
        if bad:
            raise ValueError(f"not a variable name: {bad[0]!r}")
        return names

    @field_validator("host", "user", "identity_file")
    @classmethod
    def _ssh_words(cls, value: str, info: Any) -> str:
        return _safe_ssh_word(value, info.field_name) if value else value

    @model_validator(mode="after")
    def _ssh(self) -> SandboxConfig:
        if self.kind != "ssh":
            return self
        for key in ("host", "remote_dir", "remote_port"):
            if not getattr(self, key):
                raise ValueError(f"{key} is required for kind ssh")
        _safe_remote_dir(self.remote_dir)
        if not self.tunnel and (not self.url or "{port}" in self.url):
            raise ValueError("url must be a direct URL (without {port}) when tunnel is false")
        return self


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


class SandboxTestResult(BaseModel):
    ok: bool
    status: Literal["ok", "failed"]
    summary: str = ""
    logs_hint: str | None = None
    log_tail: str = ""
    at: str = ""  # when the test finished (set when it is recorded)


class SandboxView(BaseModel):
    name: str
    kind: Literal["local", "ssh"] = "local"
    url: str = ""
    host: str = ""
    default: bool = False
    status: Literal["idle", "busy", "broken"] = "idle"
    problems: list[str] = Field(default_factory=list)
    last_job: SandboxJobRef | None = None  # the newest verify job of this sandbox, not who holds it
    held_by: SandboxJobRef | None = None  # the job that holds the sandbox now (verify, test run or delete)
    last_test: SandboxTestResult | None = None  # the last Test (or setup proof) of this sandbox


class SandboxDefaultBody(BaseModel):
    name: str = Field(pattern=SANDBOX_NAME_PATTERN)
