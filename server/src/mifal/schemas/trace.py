"""Schemas: trace."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .common import TokenUsage


TraceKind = Literal[
    "prompt", "text", "thinking", "tool_use", "tool_result", "system", "result", "error", "limit"
]


class TraceResultData(BaseModel):
    """`data` of a `result` trace entry (the agent's final ResultMessage). Every runner writes exactly these keys."""

    subtype: str  # "success" | "error_max_turns" | "error_max_budget_usd" | "error_during_execution" | …
    is_error: bool = False
    cost_usd: float = 0.0
    usage: TokenUsage = Field(default_factory=TokenUsage)
    num_turns: int | None = None
    duration_ms: int | None = None
    stop_reason: str | None = None
    terminal_reason: str | None = None
    session_id: str | None = None


class TraceEntry(BaseModel):
    """One line of trace.jsonl."""

    seq: int  # 0-based line number
    ts: str
    kind: TraceKind
    text: str | None = None
    tool: str | None = None  # tool_use / tool_result: tool name
    tool_use_id: str | None = None
    input: dict[str, object] | None = None  # tool_use
    is_error: bool | None = None  # tool_result
    truncated: bool = False
    blob: str | None = None  # "blobs/3.txt" when truncated
    bytes: int | None = None  # full size when truncated
    #: result: `TraceResultData`; prompt: {system_prompt, model, tools}; system: SDK payload; limit: {limit}
    data: dict[str, object] | None = None
    #: unique entry ID (docs/logging.md); None in files written before IDs existed
    id: str | None = None
    #: related entries as `kind:id` references (a tool_result points at its tool_use)
    refs: list[str] | None = None


class TracePage(BaseModel):
    entries: list[TraceEntry]
    next_offset: int
    done: bool  # step finished and no more lines
