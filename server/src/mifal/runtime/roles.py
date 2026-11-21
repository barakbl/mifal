"""Agent roles: default tools, limits, output schemas and verdict helpers (docs/phase2.md §6)."""

from __future__ import annotations

import copy
import re
from typing import Any

from ..agents import AgentMeta
from ..schemas import (
    AgentNode,
    AgentRole,
    ExplorerOutput,
    Finding,
    JoinNode,
    RuntimeLimits,
    VerdictOutput,
    WorkflowGraph,
)

READ_ONLY_TOOLS: list[str] = [
    "Read", "Grep", "Glob",
    "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)", "Bash(git status:*)", "Bash(ls:*)",
]
WRITE_TOOLS: list[str] = ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "NotebookEdit"]
DENIED_TOOLS: list[str] = [
    "Bash(git push:*)", "Bash(gh:*)", "Bash(curl:*)", "Bash(wget:*)", "WebFetch", "WebSearch",
]

_MD_MARKER_RE = re.compile(r"^(?:(?:#{1,6}|[-*+>]|\d+\.)\s+)+")
_SEVERITY_ORDER: dict[str, int] = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}
_SEVERITY_TITLE: dict[str, str] = {
    "blocking": "Blocking", "should_fix": "Should fix", "nice_to_have": "Nice to have",
}


def resolve_role(node: AgentNode, graph: WorkflowGraph | None, meta: AgentMeta | None) -> AgentRole:
    """`meta.role`, else reviewer when the node's `done` edge leads to a join, else coder."""
    if meta is not None and meta.role is not None:
        return meta.role
    if graph is not None:
        join_ids = {n.id for n in graph.nodes if isinstance(n, JoinNode)}
        if any(e.source == node.id and e.outcome == "done" and e.target in join_ids for e in graph.edges):
            return "reviewer"
    return "coder"


def tools_for(role: AgentRole, meta: AgentMeta | None) -> list[str]:
    if meta is not None and meta.tools:
        return list(meta.tools)
    return list(WRITE_TOOLS if is_write_role(role) else READ_ONLY_TOOLS)


def is_write_role(role: AgentRole) -> bool:
    return role == "coder"


def step_limits(meta: AgentMeta | None, limits: RuntimeLimits) -> tuple[int, int]:
    """(max_turns, timeout_s) with the agent's frontmatter overriding the run's limits."""
    max_turns = meta.max_turns if meta is not None and meta.max_turns else limits.agent_max_turns
    timeout_s = meta.timeout_s if meta is not None and meta.timeout_s else limits.agent_timeout_s
    return max_turns, timeout_s


# --------------------------------------------------------------------------------------------
# JSON schemas for structured output
# --------------------------------------------------------------------------------------------


def _simplify(node: Any, defs: dict[str, Any]) -> Any:
    """Inline `$ref`s, drop titles/defaults, and expand enum-keyed dicts into explicit optional properties."""
    if isinstance(node, list):
        return [_simplify(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _simplify(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]), defs)
    out = {k: _simplify(v, defs) for k, v in node.items() if k not in ("title", "default", "$defs")}
    names = out.get("propertyNames")
    if isinstance(names, dict) and "enum" in names and isinstance(out.get("additionalProperties"), dict):
        value_schema = out.pop("additionalProperties")
        out.pop("propertyNames")
        out["properties"] = {k: copy.deepcopy(value_schema) for k in names["enum"]}
        out["additionalProperties"] = False
    return out


def _schema_of(model: type[VerdictOutput] | type[ExplorerOutput]) -> dict[str, Any]:
    raw = model.model_json_schema()
    return _simplify(raw, raw.get("$defs", {}))


VERDICT_SCHEMA: dict[str, Any] = _schema_of(VerdictOutput)
EXPLORER_SCHEMA: dict[str, Any] = _schema_of(ExplorerOutput)


# --------------------------------------------------------------------------------------------
# Verdict helpers
# --------------------------------------------------------------------------------------------


def _finding_location(f: Finding) -> str:
    if not f.file:
        return ""
    return f"{f.file}:{f.line}" if f.line else f.file


def render_verdict_md(v: VerdictOutput, reviewer: str | None = None) -> str:
    title = f"{reviewer}: " if reviewer else ""
    head = "Approved" if v.verdict == "approve" else "Changes requested"
    lines = [f"## {title}{head}", "", v.summary.strip()]
    for sev in _SEVERITY_ORDER:
        group = [f for f in v.findings if f.severity == sev]
        if not group:
            continue
        lines += ["", f"### {_SEVERITY_TITLE[sev]} ({len(group)})", ""]
        for f in group:
            loc = _finding_location(f)
            lines.append(f"- {f'`{loc}` ' if loc else ''}{f.summary.strip()}")
            if f.fix:
                lines.append(f"  - Fix: {f.fix.strip()}")
    return "\n".join(lines).rstrip() + "\n"


def merge_findings(items: list[tuple[str, VerdictOutput]]) -> list[Finding]:
    """All findings with `reviewer` set, blocking first, otherwise in the given order."""
    merged = [f.model_copy(update={"reviewer": name}) for name, v in items for f in v.findings]
    merged.sort(key=lambda f: _SEVERITY_ORDER[f.severity])
    return merged


_HEADING_RE = re.compile(r"^#{1,6}\s")
_FENCE_RE = re.compile(r"^(```|~~~)")


def first_line_summary(text: str, max_len: int = 140) -> str:
    """The first meaningful line of markdown for one-line summaries: body text is preferred over headings (a plan
    that starts with "## Goal" summarises as its first sentence, not "Goal"); list/quote markers are stripped and the
    result is truncated with an ellipsis."""
    heading = ""
    in_fence = False
    for raw in text.splitlines():
        stripped = raw.strip()
        if _FENCE_RE.match(stripped):
            in_fence = not in_fence
            continue
        if in_fence or not stripped or set(stripped) <= set("-=*_|: "):
            continue
        line = _MD_MARKER_RE.sub("", stripped).strip()
        if not line:
            continue
        if _HEADING_RE.match(stripped):
            heading = heading or line
            continue
        return _clip(line, max_len)
    return _clip(heading, max_len)


def _clip(line: str, max_len: int) -> str:
    return line if len(line) <= max_len else line[: max_len - 1].rstrip() + "…"


# --------------------------------------------------------------------------------------------
# Phase 5 (docs/research-review.md §3–§5) — STUBS: S2 implements
# --------------------------------------------------------------------------------------------

RESEARCH_WEB_TOOLS: list[str] = ["WebSearch", "WebFetch"]
CURL_TOOL = "Bash(curl:*)"


def planner_schema(options: list[str], max_research: int) -> dict[str, Any]:
    """JSON schema of PlannerOutput with `next.enum` = `options` (always includes "code") and list caps."""
    raise NotImplementedError


def normalize_planner(out: Any, options: list[str], max_research: int) -> tuple[Any, str | None]:
    """(PlannerOutput fixed up, note): an unavailable `next` or an empty question list becomes `code`; lists are
    trimmed (research to `max_research`, questions to MAX_PLANNER_QUESTIONS). `note` explains a downgrade."""
    raise NotImplementedError


def fallback_planner(text: str) -> Any:
    """PlannerOutput when the planner returned no valid structured output: plan_md = text, risk medium, next code."""
    raise NotImplementedError


def research_tools(allow_curl: bool) -> list[str]:
    """READ_ONLY_TOOLS + WebSearch/WebFetch (+ Bash(curl:*))."""
    raise NotImplementedError


def denied_tools_for(role: AgentRole, *, allow_curl: bool = False) -> list[str]:
    """DENIED_TOOLS minus what the role is granted (researcher: web tools, and curl when allowed)."""
    raise NotImplementedError


def resolve_effort(node_effort: str | None, meta: AgentMeta | None, default_effort: str | None) -> str | None:
    """node → agent frontmatter `effort` → settings default → None."""
    raise NotImplementedError


def render_research_md(items: list[Any]) -> str:
    """Merged findings: `## <question>` per ResearchItem with answer, confidence and sources (failed: a note)."""
    raise NotImplementedError


def render_review_md(review: Any, source_output: str | None) -> str:
    """What the person reads in a User review: instructions, then numbered questions or the source output."""
    raise NotImplementedError


#: JSON schema of ResearchFinding (S2 replaces with `_schema_of(ResearchFinding)`)
RESEARCH_SCHEMA: dict[str, Any] = {}
