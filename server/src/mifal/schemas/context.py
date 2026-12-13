"""What an agent step was given (#714): the prompt by section, the hidden session context, context size per turn."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: where a hidden-context item came from: the repo, mifal itself, or the owner's own setup (user config, claude.ai)
ContextOrigin = Literal["repo", "mifal", "personal"]
HiddenKind = Literal["tool", "mcp_server", "skill", "command", "plugin", "agent", "file", "preset"]


class PromptSection(BaseModel):
    """One part of the prompt, recorded by the brief builder as it assembled it."""

    id: str
    title: str
    #: a file path, a note id or "runtime"
    source: str = "runtime"
    chars: int = 0
    tokens: int = 0
    #: the builder cut this section short (a size cap or the prompt limit)
    cut: bool = False


class HiddenItem(BaseModel):
    kind: HiddenKind
    name: str
    origin: ContextOrigin
    detail: str = ""


class TurnContext(BaseModel):
    """One model turn's usage. `context` = input + cache_read + cache_write."""

    turn: int
    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0
    context: int = 0
    compaction: bool = False
    #: the trace line (`seq`) of the turn's first entry
    seq: int | None = None


class ToolWeight(BaseModel):
    tool: str
    #: the command, path or pattern the tool was called with
    label: str = ""
    tokens: int = 0
    #: the trace line of the tool result
    seq: int | None = None
    tool_use_id: str | None = None
    #: the trace entry's ID (`tr:<id>`), for a link to it
    entry_id: str | None = None


class ContextWarning(BaseModel):
    code: Literal["prompt_large", "section_growth", "personal_setup"]
    message: str
    #: the section a `section_growth` warning is about
    section: str | None = None


class ContextReport(BaseModel):
    """`context.json` of a step folder."""

    version: int = 1
    created_at: str = ""
    role: str = ""
    node_name: str = ""
    #: how tokens were estimated: a fixed rate, not a tokenizer
    estimate: str = "chars/3.5"
    prompt_chars: int = 0
    prompt_tokens: int = 0
    #: tokens of the first turn's real usage (the total, not per section); None until a turn reported
    first_turn_tokens: int | None = None
    #: first-turn tokens minus the prompt's estimate: the preset, tool definitions and MCP listings
    overhead_tokens: int | None = None
    model: str | None = None
    preset: str = "claude_code"
    tool_count: int = 0
    sections: list[PromptSection] = Field(default_factory=list)
    hidden: list[HiddenItem] = Field(default_factory=list)
    turns: list[TurnContext] = Field(default_factory=list)
    heaviest: list[ToolWeight] = Field(default_factory=list)
    start_tokens: int = 0
    peak_tokens: int = 0
    warnings: list[ContextWarning] = Field(default_factory=list)


class RunContextStep(BaseModel):
    step_id: str
    node_name: str
    role: str = ""
    start_tokens: int = 0
    peak_tokens: int = 0
    warnings: list[ContextWarning] = Field(default_factory=list)


class RunContext(BaseModel):
    """The run page's summary: context per step, the largest step, the warnings."""

    steps: list[RunContextStep] = Field(default_factory=list)
    largest: str | None = None
    warnings: int = 0


class RoleContextStats(BaseModel):
    role: str
    steps: int
    median_start: int
    median_peak: int


class SectionPoint(BaseModel):
    day: str
    tokens: int


class SectionHistory(BaseModel):
    role: str
    id: str
    title: str
    median: int
    points: list[SectionPoint] = Field(default_factory=list)


class RepoContextStats(BaseModel):
    days: int = 30
    warn_prompt_tokens: int = 20000
    roles: list[RoleContextStats] = Field(default_factory=list)
    sections: list[SectionHistory] = Field(default_factory=list)
