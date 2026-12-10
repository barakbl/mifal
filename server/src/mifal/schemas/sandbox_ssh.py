"""Schemas: the ssh side of sandboxes (#638, docs/sandbox.md): access test, host prerequisites, `~/.ssh/config` block."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .sandbox import _safe_remote_dir, _safe_ssh_word


class SshSpec(BaseModel):
    """Where a sandbox lives. The wizard sends it before the sandbox exists. Never carries a key or a password."""

    host: str
    hostname: str = ""  # only for a new `Host` block: the real address behind the alias
    user: str = ""
    ssh_port: int | None = Field(default=None, ge=1, le=65535)
    identity_file: str = ""  # a path
    remote_dir: str = ""
    remote_port: int | None = Field(default=None, ge=1, le=65535)
    template: Literal["ssh-process", "ssh-compose"] = "ssh-process"
    ship: Literal["auto", "git", "rsync"] = "auto"
    min_disk_mb: int = Field(default=2048, ge=0)

    @field_validator("host", "hostname", "user", "identity_file")
    @classmethod
    def _words(cls, value: str, info) -> str:  # noqa: ANN001
        if info.field_name == "host" or value:
            return _safe_ssh_word(value, info.field_name)
        return value

    @model_validator(mode="after")
    def _dir(self) -> SshSpec:
        if self.remote_dir:
            _safe_remote_dir(self.remote_dir)
        return self


class SshAccessResult(BaseModel):
    ok: bool
    summary: str = ""
    hint: str = ""
    missing_alias: bool = False  # the host is not known to ssh: the config block can be offered


class SshPrereqItem(BaseModel):
    id: str
    label: str
    ok: bool
    detail: str = ""
    fix: str = ""  # a command to show; mifal never runs it


class SshPrereqResult(BaseModel):
    ok: bool
    items: list[SshPrereqItem] = Field(default_factory=list)
    summary: str = ""


class SshConfigBlock(BaseModel):
    path: str
    block: str
    exists: bool = False  # the alias is already in the file


class SshConfigWriteBody(SshSpec):
    confirm: bool = False
