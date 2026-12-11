"""Schemas: the sandbox setup wizard (issue #637, docs/sandbox.md)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .common import ENV_NAME_PATTERN
from .chat import DraftChatMessage
from .sandbox import SANDBOX_NAME_PATTERN
from .sandbox_ssh import SshSpec

_MAX_FILE_CHARS = 60_000
_MAX_FILES = 8


class SandboxReason(BaseModel):
    """One choice of the draft with its one-line reason."""

    key: str = Field(default="", max_length=60)
    text: str = Field(default="", max_length=400)


class SandboxDraft(BaseModel):
    """A whole sandbox as the wizard drafts it. The server writes it as `.mifal/sandbox/<name>/` (never the agent)."""

    name: str = Field(default="local", pattern=SANDBOX_NAME_PATTERN)
    kind: Literal["local", "ssh"] = "local"
    template: Literal["process", "compose"] = "process"
    sandbox_sh: str = Field(default="", max_length=_MAX_FILE_CHARS)
    url: str = Field(default="http://127.0.0.1:{port}", max_length=300)
    ready_timeout_s: int = Field(default=60, ge=1, le=900)
    env: list[str] = Field(default_factory=list, max_length=50)  # variable NAMES the sandbox needs
    seed_command: str = Field(default="", max_length=2000)
    #: where an ssh sandbox lives (#648): chosen by the person, never by the agent
    ssh: SshSpec | None = None
    #: other files of the folder (`start.cmd`, a compose override ...), by plain file name
    files: dict[str, str] = Field(default_factory=dict)
    reasons: list[SandboxReason] = Field(default_factory=list, max_length=30)

    @field_validator("env")
    @classmethod
    def _env_names(cls, names: list[str]) -> list[str]:
        bad = [n for n in names if not re.match(ENV_NAME_PATTERN, n)]
        if bad:
            raise ValueError(f"not a variable name: {bad[0]!r}")
        return names

    @field_validator("files")
    @classmethod
    def _files(cls, files: dict[str, str]) -> dict[str, str]:
        if len(files) > _MAX_FILES:
            raise ValueError(f"at most {_MAX_FILES} extra files")
        for fname, text in files.items():
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$", fname) or fname in ("sandbox.sh", "sandbox.yaml", "data"):
                raise ValueError(f"not a usable file name: {fname!r}")
            if len(text) > _MAX_FILE_CHARS:
                raise ValueError(f"{fname} is too long")
        return files


class SandboxRepair(BaseModel):
    name: str = Field(pattern=SANDBOX_NAME_PATTERN)


class SandboxSetupChatRequest(BaseModel):
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    draft: SandboxDraft = Field(default_factory=SandboxDraft)
    #: Repair / Edit: the existing sandbox the draft starts from (its files and last failure go in the brief)
    repair: SandboxRepair | None = None


class SandboxSetupChatResponse(BaseModel):
    reply: str
    draft: SandboxDraft = Field(default_factory=SandboxDraft)
    ready: bool = False


class SandboxProofRequest(BaseModel):
    draft: SandboxDraft


class SandboxProofJob(BaseModel):
    id: str
    state: Literal["running", "passed", "failed"] = "running"
    phase: str = ""  # up | ready | smoke | down | done
    summary: str = ""
    log_tail: str = ""
    smoke: str = ""  # "" = no smoke checks in the repo
    draft_hash: str = ""
    started_at: str = ""


class SandboxApplyRequest(BaseModel):
    draft: SandboxDraft
    overwrite: bool = False


class SandboxApplyResult(BaseModel):
    written: list[str] = Field(default_factory=list)
    env_allow: list[str] = Field(default_factory=list)
    default: bool = False
