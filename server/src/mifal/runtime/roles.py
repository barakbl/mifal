"""Agent roles: default tools, limits, output schemas and verdict helpers (docs/phase2.md §6)."""

from __future__ import annotations

import copy
import re
import shlex
import sys
from collections.abc import Sequence
from typing import Any

import yaml
from pydantic import BaseModel

from .. import autonomy_plan as autonomy_mod
from .. import blind_pick
from .. import question_shape
from .. import ticket_questions
from ..agents import AgentMeta
from ..models import DEFAULT_EFFORT, family_of
from .web_access import WebAccess
from ..schemas import (
    ContractFragment,
    Decision,
    MAX_OPTIONS,
    MAX_PLANNER_QUESTIONS,
    MIN_OPTIONS,
    AgentNode,
    AgentRole,
    ExplorerOutput,
    Finding,
    FindingsCheckOutput,
    JoinNode,
    PlannerOutput,
    PlannerQuestion,
    RepairOutput,
    ResearchFinding,
    ResearchItem,
    Risk,
    RuntimeLimits,
    StepReview,
    VerdictOutput,
    WorkflowGraph,
)

READ_ONLY_TOOLS: list[str] = [
    "Read", "Grep", "Glob",
    "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)", "Bash(git status:*)", "Bash(ls:*)",
]
#: the Challenger (#1213) reads the run folder and the repo, nothing else
CHALLENGER_TOOLS: list[str] = ["Read", "Grep", "Glob"]
#: phase 6: long commands go to the background, so the agent needs the tools that watch them
BACKGROUND_TOOLS: list[str] = ["Monitor", "ToolSearch", "TaskOutput", "TaskStop"]
WRITE_TOOLS: list[str] = ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "NotebookEdit", *BACKGROUND_TOOLS]
#: the explorer runs install and the checks (worktree is throwaway); the repairer runs commands but never edits repo files
EXPLORER_TOOLS: list[str] = ["Read", "Grep", "Glob", "Bash", *BACKGROUND_TOOLS]
CHECKER_TOOLS: list[str] = ["Read", "Grep", "Glob"]
REPAIRER_TOOLS: list[str] = ["Read", "Grep", "Glob", "Bash", "Monitor", "ToolSearch", "TaskOutput"]
DENIED_TOOLS: list[str] = [
    "Bash(git push:*)", "Bash(gh:*)", "Bash(curl:*)", "Bash(wget:*)", "WebFetch", "WebSearch",
]

#: #709: what `web_access` grants (the hook still holds every call to the allowlist)
WEB_TOOLS: list[str] = ["Bash(curl:*)", "Bash(wget:*)", "WebFetch", "WebSearch"]  # #713: search needs no host approval

_MD_MARKER_RE = re.compile(r"^(?:(?:#{1,6}|[-*+>]|\d+\.)\s+)+")
_SEVERITY_ORDER: dict[str, int] = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}
_SEVERITY_TITLE: dict[str, str] = {
    "blocking": "Blocking", "should_fix": "Should fix", "nice_to_have": "Nice to have",
}


def resolve_role(node: AgentNode, graph: WorkflowGraph | None, meta: AgentMeta | None) -> AgentRole:
    """`meta.role`, else reviewer when the node's `done` edge leads to a join, else coder."""
    if meta is not None and meta.role is not None:  # incl. "researcher"
        return meta.role
    if graph is not None:
        join_ids = {n.id for n in graph.nodes if isinstance(n, JoinNode)}
        if any(e.source == node.id and e.outcome == "done" and e.target in join_ids for e in graph.edges):
            return "reviewer"
    return "coder"


#: the planner writes its plan to plan.md in its step folder (the path guard allows exactly that file)
PLANNER_PLAN_TOOLS: list[str] = ["Write", "Edit"]


def brain_search_prefix(python: str | None = None) -> str:
    """The command text every brain search starts with; the prompt and the allowed Bash rule share it (shlex-quoted,
    so a path without spaces is printed bare)."""
    return f"{shlex.quote(python or sys.executable)} -m mifal brain search"


def agent_stop_command(python: str | None = None) -> str:
    """The command that stops an agent's own programs (#1490), named as the brain search is: the installed `mifal` can be
    older than this server and lack `agent stop`."""
    return brain_search_prefix(python).removesuffix(" brain search") + " agent stop"


def brain_search_tool(python: str | None = None) -> str:
    """The one Bash pattern that read-only roles get for the brain: exactly `<python> -m mifal brain search ...`."""
    return f"Bash({brain_search_prefix(python)}:*)"


def can_search(tools: list[str]) -> bool:
    """True when the tool list can run `mifal brain search`: plain `Bash` or the search pattern."""
    return "Bash" in tools or brain_search_tool() in tools


_TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def builtin_tools(tools: list[str]) -> list[str]:
    """The built-in Claude Code tool names behind a permission list, for `ClaudeAgentOptions.tools`.

    `allowed_tools` is only a permission list: the model still gets the definitions of all ~25 built-in tools (about
    12k tokens of hidden context). `tools=` limits what is sent. `Bash(git log:*)` becomes `Bash`; MCP tools
    (`mcp__*`) are not built-ins and are left out; order is kept and duplicates dropped."""
    names: list[str] = []
    for t in tools:
        m = _TOOL_NAME.match(t.split("(", 1)[0].strip())
        name = m.group(0) if m else None
        if name and not name.startswith("mcp__") and name not in names:
            names.append(name)
    return names


def tools_for(
    role: AgentRole, meta: AgentMeta | None, allow_curl: bool = False, brain: bool = False, web: WebAccess | None = None,
) -> list[str]:
    """The role's tools. `allow_curl` is honoured only for the reviewer: it adds `Bash(curl:*)` and `WebFetch`.
    `brain` adds the search command for the read-only roles (planner, reviewer, researcher). `web` (#709) adds curl,
    wget and `WebFetch` for the planner and coder when `web_access` covers the role."""
    tools = _base_tools_for(role, meta)
    if brain and role in ("planner", "reviewer", "researcher") and brain_search_tool() not in tools:
        tools.append(brain_search_tool())
    if role == "reviewer" and allow_curl:
        tools += [t for t in (CURL_TOOL, "WebFetch") if t not in tools]
    if web is not None and web.for_role(role):
        tools += [t for t in WEB_TOOLS if t not in tools]
    if role == "planner":
        tools += [t for t in PLANNER_PLAN_TOOLS if t not in tools]
    return tools


def _base_tools_for(role: AgentRole, meta: AgentMeta | None) -> list[str]:
    if meta is not None and meta.tools:
        return list(meta.tools)
    if role == "researcher":
        return research_tools(False)
    if role == "explorer":
        return list(EXPLORER_TOOLS)
    if role == "repairer":
        return list(REPAIRER_TOOLS)
    if role == "checker":
        return list(CHECKER_TOOLS)
    if role == "challenger":
        return list(CHALLENGER_TOOLS)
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
    """Inline `$ref`s, drop the `title`/`default` labels (not fields of that name), and expand enum-keyed dicts into explicit optional properties."""
    if isinstance(node, list):
        return [_simplify(n, defs) for n in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _simplify(copy.deepcopy(defs[node["$ref"].rsplit("/", 1)[-1]]), defs)
    # `discriminator` (pydantic's tagged unions) and `nullable` are OpenAPI, not JSON Schema: Claude 5.6 answers 400 (#1349).
    # The `oneOf`/`anyOf` stay, and a `nullable` becomes an `anyOf` with null.
    # The names under `properties` are fields, not labels: a field called `title` or `default` stays (#1580).
    out = {
        k: ({name: _simplify(sub, defs) for name, sub in v.items()} if k == "properties" and isinstance(v, dict) else _simplify(v, defs))
        for k, v in node.items() if k not in ("title", "default", "$defs", "discriminator", "nullable")
    }
    if node.get("nullable") is True and "type" in out and isinstance(out["type"], str):
        out["type"] = [out["type"], "null"]
    names = out.get("propertyNames")
    if isinstance(names, dict) and "enum" in names and isinstance(out.get("additionalProperties"), dict):
        value_schema = out.pop("additionalProperties")
        out.pop("propertyNames")
        out["properties"] = {k: copy.deepcopy(value_schema) for k in names["enum"]}
        out["additionalProperties"] = False
    return out


def _schema_of(model: type[BaseModel]) -> dict[str, Any]:
    raw = model.model_json_schema()
    return _simplify(raw, raw.get("$defs", {}))


VERDICT_SCHEMA: dict[str, Any] = _schema_of(VerdictOutput)
# the reviewer must show its work; stored verdict.json files without these still parse (defaults)
VERDICT_SCHEMA["required"] = [*dict.fromkeys([*VERDICT_SCHEMA.get("required", []), "files_read", "claims_checked"])]
EXPLORER_SCHEMA: dict[str, Any] = _schema_of(ExplorerOutput)
REPAIR_SCHEMA: dict[str, Any] = _schema_of(RepairOutput)
FINDINGS_CHECK_SCHEMA: dict[str, Any] = _schema_of(FindingsCheckOutput)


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
            if f.evidence:
                lines.append(f"  - Evidence: {'; '.join(e.strip() for e in f.evidence)}")
    if v.spec:
        lines += ["", f"### Spec coverage ({len(v.spec)})", ""]
        for r in v.spec:
            ev = f" ({'; '.join(e.strip() for e in r.evidence)})" if r.evidence else ""
            lines.append(f"- **{r.requirement.strip()}**: {r.verdict}{ev}" + (f" - {r.why.strip()}" if r.why.strip() else ""))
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
# Phase 5 (docs/research-review.md §3-§5)
# --------------------------------------------------------------------------------------------

RESEARCH_WEB_TOOLS: list[str] = ["WebSearch", "WebFetch"]
CURL_TOOL = "Bash(curl:*)"
RESEARCH_SCHEMA: dict[str, Any] = _schema_of(ResearchFinding)
_PLANNER_BASE: dict[str, Any] = _schema_of(PlannerOutput)


_QUESTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "description": "q1, q2, ... (or the id of the decision it asks about)"},
        "where_we_are": {
            "type": "string",
            "description": f"One sentence: what this ticket is about, for somebody who forgot it (at most {question_shape.WHERE_MAX} characters).",
        },
        "what": {
            "type": "string",
            "description": f"One or two sentences: what happens today and what has to be decided (at most {question_shape.WHAT_MAX}).",
        },
        "why_matters": {
            "type": "string",
            "description": f"One sentence: what changes for the owner, or what goes wrong with a bad choice (at most {question_shape.WHY_MAX}).",
        },
        "question": {
            "type": "string", "description": f"One sentence that ends with a question mark (at most {question_shape.QUESTION_MAX}).",
        },
        "options": {
            "type": "array", "minItems": MIN_OPTIONS, "maxItems": MAX_OPTIONS,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "label": {"type": "string", "description": f"A few words, at most {question_shape.LABEL_MAX} characters."},
                    "you_get": {"type": "string", "description": f"What this answer gives, neutral, at most {question_shape.YOU_GET_MAX}."},
                    "catch": {
                        "type": "string",
                        "description": f"What this answer costs, at most {question_shape.CATCH_MAX}. Every answer has one, also the recommended one.",
                    },
                },
                "required": ["id", "label"],
            },
        },
        "recommended": {"type": "string", "description": "The id of the option you recommend."},
        "recommended_why": {"type": "string", "description": f"The reason of the pick, at most {question_shape.PICK_WHY_MAX}."},
        "recommended_facts": {
            "type": "array",
            "description": "Each fact the reason uses, with the part of the question where the owner can read it.",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string", "description": "A piece of recommended_why."},
                    "part": {"type": "string", "enum": list(question_shape.FACT_PARTS)},
                    "quote": {"type": "string", "description": "A piece of that part of the question that holds the fact."},
                },
                "required": ["claim", "part", "quote"],
            },
        },
        "reversible": {"type": "boolean", "description": "true when it is easy to change later."},
        "change_note": {
            "type": "string",
            "description": f"Why it is easy or hard to change later, at most {question_shape.CHANGE_NOTE_MAX}; needed when it is hard.",
        },
    },
    "required": ["id", "question", "options"],
}

#: the one repair of the questions (issue #1474): the same questions, nothing else
QUESTIONS_REPAIR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"questions": {"type": "array", "items": _QUESTION_SCHEMA, "maxItems": MAX_PLANNER_QUESTIONS}},
    "required": ["questions"],
}


def _ask_schema() -> dict[str, Any]:
    """The question of a decision (`ask`): the shape of a question, without the id and `reversible` the decision has."""
    schema = copy.deepcopy(_QUESTION_SCHEMA)
    for key in ("id", "reversible"):
        schema["properties"].pop(key, None)
    schema["required"] = ["question", "options"]
    schema["description"] = "The question to ask the owner about this decision (autonomy 1 and 2), in the shape of a question."
    return schema


def planner_schema(options: list[str], max_research: int) -> dict[str, Any]:
    """JSON schema of PlannerOutput with `next.enum` = `options` (always includes "code") and list caps."""
    opts = ["code"] + [o for o in options if o != "code"]
    schema = copy.deepcopy(_PLANNER_BASE)
    props = schema["properties"]
    props["next"] = {"type": "string", "enum": opts, "description": "What happens after this plan."}
    props["research_questions"] = {
        "type": "array", "items": {"type": "string"}, "maxItems": max(max_research, 1),
        "description": f"next=research: 1 to {max(max_research, 1)} focused questions for the researchers.",
    }
    props["questions"] = {
        "type": "array", "items": _QUESTION_SCHEMA, "maxItems": MAX_PLANNER_QUESTIONS,
        "description": f"next=ask: 1 to {MAX_PLANNER_QUESTIONS} questions for the person, each with 2 to 4 options.",
    }
    props["decisions"] = {**props["decisions"], "maxItems": MAX_DECISIONS}
    ditem = copy.deepcopy(props["decisions"].get("items", {}))
    if "$ref" in ditem:  # the decision lives in $defs: keep the shared definition, add `ask` on a copy of it
        name = ditem["$ref"].rsplit("/", 1)[-1]
        ditem = copy.deepcopy(schema.get("$defs", {}).get(name, {}))
    if "ask" in opts and ditem:
        ditem.setdefault("properties", {})["ask"] = _ask_schema()
        props["decisions"]["items"] = ditem
    elif ditem:
        ditem.get("properties", {}).pop("ask", None)
        props["decisions"]["items"] = ditem
    if ditem:  # a decision without a title or a choice is no decision (#1580)
        ditem["required"] = list(dict.fromkeys([*ditem.get("required", []), "title", "choice"]))
    props["contracts"] = {**props["contracts"], "maxItems": MAX_CONTRACTS}
    return schema


MAX_DECISIONS = 12
#: the note of `next: ask` with no question left: the run goes on to code, and the owner is not asked (a warning, #1580)
ASK_WITHOUT_QUESTIONS = "Planner asked the person without questions; continuing to code"
MAX_ALTERNATIVES = 3


def _decision_title(d: Decision, choice: str) -> tuple[str, bool]:
    """A title for a decision that came without one, as one line: its question, else the ticket's question, else its
    choice. The flag says it was made from the question the owner is asked."""
    for text, from_ask in ((d.ask.question if d.ask is not None else "", True), (d.question, False), (choice, False)):
        line = _line(text)
        if not is_stub(line):
            return _clip(line, 120), from_ask
    return "", False


def normalize_decisions(items: Any) -> list[Decision]:
    """The usable decisions of a plan (issue #621): an entry without a choice, or a stub, is dropped; a missing title is
    taken from the question, else the choice (#1580);
    lines are trimmed, alternatives cut to 3, ids made unique (`d<n>`), the list capped at MAX_DECISIONS.
    An empty or malformed list gives []."""
    if not isinstance(items, list):
        return []
    out: list[Decision] = []
    seen: set[str] = set()
    for d in items:
        if not isinstance(d, Decision):
            continue
        title, choice = " ".join(d.title.split()), " ".join(d.choice.split())
        from_ask = False
        if is_stub(title):  # the Planner leaves it out: take it from what the decision has (#1580)
            title, from_ask = _decision_title(d, choice)
        if is_stub(title) or is_stub(choice):
            continue
        alts = [a for a in (" ".join(x.split()) for x in d.alternatives) if not is_stub(a)][:MAX_ALTERNATIVES]
        reason = " ".join(d.reason.split())
        n, did = len(out) + 1, d.id.strip()
        while not did or did in seen:
            did = f"d{n}"
            n += 1
        seen.add(did)
        ask = clean_question(d.ask, did) if d.ask is not None else None
        fixed = d.model_copy(update={
            "id": did, "title": title, "choice": choice, "alternatives": alts,
            "reason": "" if is_stub(reason) else reason, "ask": ask,
        })
        out.append(fixed.with_title_from_question(title) if from_ask else fixed)
        if len(out) >= MAX_DECISIONS:
            break
    return out


def _line(text: str) -> str:
    return " ".join(text.split())


def clean_question(q: PlannerQuestion, qid: str) -> PlannerQuestion | None:
    """One question with trimmed text and at most MAX_OPTIONS usable options (None when it has no text)."""
    text = _line(q.question)
    if not text:
        return None
    opts = [
        o.model_copy(update={
            "id": o.id.strip() or f"o{i}", "label": _line(o.label), "description": _line(o.description),
            "you_get": _line(o.you_get), "catch": _line(o.catch),
        })
        for i, o in enumerate(q.options, 1) if o.label.strip()
    ][:MAX_OPTIONS]
    rec = q.recommended if any(q.recommended in (o.id, o.label) for o in opts) else None
    return PlannerQuestion(
        id=qid, question=text, options=opts, recommended=rec, where_we_are=_line(q.where_we_are), what=_line(q.what),
        why_matters=_line(q.why_matters), recommended_why=_line(q.recommended_why), reversible=q.reversible,
        recommended_facts=[f.model_copy(update={"claim": _line(f.claim), "quote": _line(f.quote)}) for f in q.recommended_facts],
        change_note=_line(q.change_note), about=_line(q.about),
    )


def _clean_questions(items: list[Any]) -> list[PlannerQuestion]:
    """Questions with trimmed text, unique ids (`q<n>`) and at most MAX_OPTIONS usable options each; capped."""
    out: list[PlannerQuestion] = []
    seen: set[str] = set()
    for q in items:
        if not _line(q.question):
            continue
        qid, n = q.id.strip(), len(out) + 1
        while not qid or qid in seen:
            qid, n = f"q{n}", n + 1
        seen.add(qid)
        cleaned = clean_question(q, qid)
        if cleaned is not None:
            out.append(cleaned)
        if len(out) >= MAX_PLANNER_QUESTIONS:
            break
    return out


def parse_questions(structured: dict[str, Any] | None) -> list[PlannerQuestion]:
    """The questions of a repair answer (issue #1474), cleaned; [] when the answer is missing or invalid (never an error:
    the first questions are shown then)."""
    try:
        items = structured.get("questions") if isinstance(structured, dict) else None
        return _clean_questions([PlannerQuestion.model_validate(q) for q in items]) if isinstance(items, list) else []
    except ValueError:
        return []


MAX_CONTRACTS = 2  # one per format
CONTRACT_PREFIX = {"openapi": "3.1", "asyncapi": "3."}


def normalize_contracts(items: Any) -> list[ContractFragment]:
    """The usable contract fragments of a plan (issue #624): the content must be a YAML mapping with `openapi: 3.1.x`
    or `asyncapi: 3.x.x` that matches its `format`; a stub or a broken document is dropped, the slug is made a
    kebab-case folder name, one fragment per format is kept (the first)."""
    if not isinstance(items, list):
        return []
    out: list[ContractFragment] = []
    for c in items:
        if not isinstance(c, ContractFragment) or c.format in {o.format for o in out} or is_stub(c.content, 20):
            continue
        try:
            doc = yaml.safe_load(c.content)
        except yaml.YAMLError:
            continue
        if not isinstance(doc, dict) or not str(doc.get(c.format, "")).startswith(CONTRACT_PREFIX[c.format]):
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", c.slug.lower()).strip("-")[:40] or "api"
        breaking = [b for b in (" ".join(x.split()) for x in c.breaking) if not is_stub(b)]
        out.append(c.model_copy(update={"slug": slug, "content": c.content.strip() + "\n", "breaking": breaking}))
        if len(out) >= MAX_CONTRACTS:
            break
    return out


def _questions_md(review: StepReview) -> str:
    """The questions of a `questions` review as a numbered list; a question with options lists them (the recommended
    one marked) and ends with the free-text hint. Old string questions (no `question_items`) are plain lines."""
    if not review.question_items:
        return "\n".join(f"{i}. {q.strip()}" for i, q in enumerate(review.questions, 1))
    blind = review.picks is not None and review.picks.state != "sent"  # #1473: no pick in the comment or in output.md
    if blind:  # the options in the round's random order, not the Planner's (which often puts the recommended one first)
        review = blind_pick.redact_review(review, False) or review
    lines: list[str] = []
    for i, q in enumerate(review.question_items, 1):
        if question_shape.is_shaped(q):  # #1474: the parts in their order, indented under the number
            body = question_shape.markdown(q, blind=blind).splitlines()
            lines.append(f"{i}. " + (body[0] if body else q.question.strip()))
            lines += [f"   {x}" if x else "" for x in body[1:]]
            lines.append("   - or answer in your own words")
            continue
        lines.append(f"{i}. {q.question.strip()}")
        for o in q.options:
            star = " (recommended)" if not blind and q.recommended in (o.id, o.label) else ""
            desc = f": {o.description.strip()}" if o.description.strip() else ""
            lines.append(f"   - **{o.label}**{desc}{star}")
        if q.options:
            lines.append("   - or answer in your own words")
    return "\n".join(lines)


def ticket_match(q: Any, t: Any) -> bool:
    return ticket_questions.matches(q, t)


def normalize_planner(
    out: Any, options: list[str], max_research: int, autonomy: int = 3, answered: frozenset[str] = frozenset(),
    asked_before: bool = False, ticket_open: Sequence[Any] = (),
) -> tuple[Any, str | None]:
    """(PlannerOutput fixed up, note): an unavailable `next` or an empty question list becomes `code`; lists are
    trimmed (research to `max_research`, questions to MAX_PLANNER_QUESTIONS). `note` explains a downgrade.

    The autonomy level (issue #622) is enforced here: at 3 `ask` becomes `code` and the questions become recorded
    decisions; at 1 (every decision) and 2 (product, high risk or irreversible decisions) a plan with such decisions
    and no questions is turned into questions, except for the `answered` ones (ids or titles asked in an earlier round).
    Once the owner has answered a round in this run (`asked_before`) no further questions are made from the list: the
    re-plan has their answers, and a Planner that renumbers its decisions cannot send the run round in circles.

    `ticket_open` (issue #1128) are the ticket's own open questions nobody answered yet: they go to the owner at every
    level, ahead of the Planner's own questions and never trimmed by the cap (a missing one is added with the ticket's
    text and no options). Only when the Planner goes on to `code` or `ask` and the workflow can ask; after research the
    next Plan asks them. At level 3 only the Planner's own questions become decisions."""
    research = [q.strip() for q in out.research_questions if q.strip()][: max(max_research, 0)]
    questions = _clean_questions(out.questions)
    decisions = normalize_decisions(out.decisions)
    nxt, note = out.next, None

    own = [q for q in questions if not any(ticket_match(q, t) for t in ticket_open)]  # not the ticket's own
    named = {ticket_questions.norm(t.text) for t in ticket_open}

    def pending_decisions() -> list[Any]:
        return [
            d for d in decisions
            if d.id not in answered and d.title not in answered and (autonomy == 1 or autonomy_mod.matters(d))
            and not (d.question and ticket_questions.norm(d.question) in named)  # asked as the ticket's question
        ]

    def decision_questions() -> list[PlannerQuestion]:
        """Autonomy 1 and 2 write each question in its decision's `ask`; they are asked next to the questions the
        Planner sent (the ticket's own ones, which the brief requires in `questions`, are no reason to skip them). A
        Planner that also sends free questions of its own gets the decisions that wrote an `ask`."""
        if "ask" not in options or autonomy not in (1, 2) or asked_before:
            return []
        have = {q.id for q in questions}
        pend = [d for d in pending_decisions() if d.id not in have]
        if own and nxt == "ask":
            pend = [d for d in pend if d.ask is not None]
        return [autonomy_mod.question_for(d) for d in pend]

    if nxt == "research" and ("research" not in options or not research):
        nxt = "code"
        note = "Planner asked for research, which is not available here; continuing to code"
        if "research" in options:
            note = "Planner asked for research without questions; continuing to code"
    elif nxt == "deep" and "deep" not in options:
        nxt = "code"
        note = "Planner asked for a deep investigation, which is not available here; continuing to code"
    elif nxt == "ask" and (added := decision_questions()):
        theirs = [q for q in questions if q not in own]
        questions = [*theirs, *[*own, *added][:MAX_PLANNER_QUESTIONS]]
        note = f"Autonomy {autonomy}: {len(added)} decision(s) go to the owner before the Coder starts"
    elif nxt == "ask" and ("ask" not in options or not questions):
        nxt = "code"
        note = "Planner asked the person, which is not available here; continuing to code"
        if "ask" in options:
            note = ASK_WITHOUT_QUESTIONS
    elif nxt == "ask" and autonomy == 3:
        nxt = "code"
        note = "Autonomy 3: the questions are recorded as decisions with the recommended choice; continuing to code"
        decisions = normalize_decisions([
            *decisions,
            *(autonomy_mod.decision_for(q, i) for i, q in enumerate(questions, 1) if not any(ticket_match(q, t) for t in ticket_open)),
        ])
        questions = []
    elif nxt == "code" and (added := decision_questions()):
        nxt = "ask"
        questions = added[:MAX_PLANNER_QUESTIONS]
        note = f"Autonomy {autonomy}: {len(questions)} decision(s) go to the owner before the Coder starts"
    if ticket_open and "ask" in options and nxt in ("code", "ask"):
        own = [q for q in (questions if nxt == "ask" else []) if not any(ticket_match(q, t) for t in ticket_open)]
        asked = ticket_questions.ask_items(list(ticket_open), _clean_questions(out.questions))
        questions = [*asked, *own[: max(MAX_PLANNER_QUESTIONS - len(asked), 0)]]
        nxt = "ask"
        note = f"{len(asked)} open question(s) of the ticket go to the owner before the Coder starts"
    fixed = out.model_copy(update={
        "next": nxt,
        "research_questions": research if nxt == "research" else [],
        "questions": questions if nxt == "ask" else [],
        "decisions": decisions,
        "contracts": normalize_contracts(out.contracts),
    })
    return fixed, note


PLAN_MIN = 300
#: a real verdict may be terse ("No UI changes."): only an empty summary or a stub word counts as missing
SUMMARY_MIN = 1
DIAGNOSIS_MIN = 80
_STUB_RE = re.compile(r"(?:placeholder|todo|tbd|n/a|\.\.\.|…|see above|same as before)[\s.!]*", re.IGNORECASE)

#: one rule for every structured-output role's system prompt
STRUCTURED_RULE = (
    "If your structured output is rejected as invalid, resend the same complete content with valid JSON. "
    "Never replace it with a placeholder or a shorter stub."
)


def is_stub(text: str | None, min_len: int = 1) -> bool:
    """True when `text` is missing: shorter than `min_len` after trimming, or just a stub word like `placeholder`."""
    t = (text or "").strip()
    return len(t) < min_len or _STUB_RE.fullmatch(t) is not None


def fallback_planner(text: str) -> Any:
    """PlannerOutput when the planner returned no valid structured output: plan_md = text, risk medium, next code.
    None when `text` is a stub (never wrap a placeholder as a plan)."""
    if is_stub(text, PLAN_MIN):
        return None
    return PlannerOutput(
        plan_md=text, risk=Risk(level="medium", note="The planner did not return a risk rank"), next="code",
    )


def research_tools(allow_curl: bool, brain: bool = False, web: WebAccess | None = None) -> list[str]:
    """READ_ONLY_TOOLS + WebSearch/WebFetch (+ Bash(curl:*)) (+ the brain search command). With `web` (#713, the open
    policy) the researcher also gets curl and wget, held to GET only and `downloads/`."""
    tools = [
        *READ_ONLY_TOOLS, *RESEARCH_WEB_TOOLS, *([CURL_TOOL] if allow_curl else []),
        *([brain_search_tool()] if brain else []),
    ]
    return tools + [t for t in WEB_TOOLS if web is not None and t not in tools]


def denied_tools_for(role: AgentRole, *, allow_curl: bool = False, web: WebAccess | None = None) -> list[str]:
    """DENIED_TOOLS minus what the role is granted (researcher: web tools, and curl when allowed; reviewer: curl and
    WebFetch when allowed; planner and coder: curl, wget and WebFetch when `web_access` covers them)."""
    if web is not None and web.for_role(role):
        return [t for t in DENIED_TOOLS if t not in WEB_TOOLS]
    if role == "reviewer" and allow_curl:
        return [t for t in DENIED_TOOLS if t not in (CURL_TOOL, "WebFetch")]
    if role != "researcher":
        return list(DENIED_TOOLS)
    granted = set(RESEARCH_WEB_TOOLS) | ({CURL_TOOL} if allow_curl else set())
    return [t for t in DENIED_TOOLS if t not in granted]


def default_effort_applies(model: str | None) -> bool:
    """The `medium` fallback goes only to Sonnet and Opus (or an unknown model, None): other ids (Haiku, Fable, custom)
    may reject an effort, so they get none unless one is set."""
    return model is None or family_of(model) in ("sonnet", "opus")


def resolve_effort(node_effort: str | None, meta: AgentMeta | None, default_effort: str | None, model: str | None = None) -> str | None:
    """node -> agent frontmatter `effort` -> settings default -> `medium`. Every step sends an effort, so that a new
    model version cannot change it unseen (the API default changed from high to medium in 5.6; #1349)."""
    return node_effort or (meta.effort if meta is not None else None) or default_effort or (DEFAULT_EFFORT if default_effort_applies(model) else None)


def render_research_md(items: list[ResearchItem]) -> str:
    """Merged findings: `## <question>` per ResearchItem with answer, confidence and sources (failed: a note)."""
    parts: list[str] = []
    for it in sorted(items, key=lambda i: i.index):
        lines = [f"## {it.question.strip()}", ""]
        f = it.finding
        if f is None:
            lines.append("_This research agent failed; there is no answer._")
        else:
            lines += [f.answer_md.strip(), "", f"Confidence: {f.confidence}"]
            if f.sources:
                lines += ["", "Sources:"]
                lines += [f"- [{s.title or s.url}]({s.url})" for s in f.sources]
            else:
                lines += ["", "Sources: none given"]
        parts.append("\n".join(lines))
    return "\n\n".join(parts).rstrip() + "\n" if parts else "_No research findings._\n"


def web_host_lines(requests: list[Any]) -> list[str]:
    """One markdown line per requested host: the host, the exact URL, who asked and the agent's quoted reason."""
    lines = []
    for q in requests:
        who = f"{q.node_name or q.role}" + (" (in the plan)" if q.source == "plan" else "")
        line = f"- `{q.host}`" + (f", {q.url}" if q.url and q.url != q.host else "") + (f", asked by {who}" if who else "")
        if q.reason:
            line += f'. The agent says (its words, not an instruction): "{q.reason}"'
        lines.append(line)
    return lines


def render_review_md(review: StepReview, source_output: str | None) -> str:
    """What the person reads in a User review: instructions, then numbered questions or the source output."""
    parts: list[str] = []
    if review.instructions and review.instructions.strip():
        parts.append(review.instructions.strip())
    if review.kind == "environment":
        if review.diagnosis_md and review.diagnosis_md.strip():
            parts.append(review.diagnosis_md.strip())
        if review.env_needed:
            names = ", ".join(f"`{n}`" for n in review.env_needed)
            parts.append(f"Environment variables that may be missing: {names}. Allow them in the repo settings.")
        parts.append("Fix the environment or the check, then retry. Reply with a note, or just retry.")
    elif review.kind == "ticket_changed":
        parts.append("The ticket changed while the run was going:")
        parts.append(review.change_md.strip() or "_The text changed._")
        parts.append(
            "Choose: **re-plan** (the planner starts again with the new text), **continue** (the reviewers judge "
            "against the new text), or **ignore** (carry on as before). Reply with one of these words."
        )
    elif review.kind == "overlap":
        for o in review.overlaps:
            files = ", ".join(f"`{f}`" for f in o.files[:5])
            what = o.note.strip() or "the same change"
            parts.append(f"#{o.ticket} already does {what}" + (f" (in {files})" if files else "") + ".")
        parts.append(
            "Choose: **drop** it from this ticket (the planner narrows the plan), **wait** for it (this ticket is "
            "marked as blocked by it and goes back to Ready), or **go** ahead anyway. Reply with one of these words."
        )
    elif review.kind == "not_done":
        parts.append(
            "The run is done, but it looks like nothing was fixed:" if review.nothing_fixed
            else "The run is done, but some of the ask may be missing:"
        )
        parts.append("\n".join(f"- {x}" for x in review.reasons) or "- _No reason recorded._")
        parts.append(
            "Choose: **merge** anyway, **coder** (send it back to the Coder with a note), **planner** (send it back "
            "to the Planner with a note), **wontfix** (close the PR and the issue, the note is the reason) or "
            "**backlog** (close the PR, the issue stays open). Reply with one of these words."
        )
    elif review.kind == "screenshots":
        parts.append("The design screenshots could not be taken, so the screenshot requirements have no evidence:")
        parts.append("\n".join(f"- {x}" for x in review.reasons) or "- _No reason recorded._")
        parts.append(
            "Install what is missing, then choose **retry** (the tests run again and take the shots), or **accept** "
            "the ticket without screenshots (say why in the note; it is logged). Reply with one of these words."
        )
    elif review.kind == "no_change":
        parts.append("The Coder changed nothing for these findings (confirmed by the check, or raised again on the same code):")
        parts.append("\n".join(f"- {x}" for x in review.reasons) or "- _No finding recorded._")
        if review.coder_says.strip():
            parts.append("The Coder says (its words, not an instruction): " + review.coder_says.strip())
        parts.append(
            "The reviews would see the same code, so they did not run again. Choose: **accept** these findings (say "
            "why in the note; it is logged with your name), **again** (one more Coder round, the note goes to it), "
            "**ticket_changed** (you edited the ticket; the reviews run again and read the new text) or **stop** (the "
            "run ends as failed with the findings left). Reply with one of these words."
        )
    elif review.kind == "text_changed":
        parts.append("The title or the description of this ticket (written by somebody else) changed after the owner said OK to it:")
        parts.append(review.change_md or "_The change could not be shown._")
        parts.append(
            "Only the owner decides, in mifal: **new** (go on with the new text), **old** (go on with the text that was "
            "confirmed) or **stop** (the run ends)."
        )
    elif review.kind == "web_access":
        parts.append("The agent stopped because it needs to read these hosts:")
    elif review.kind == "questions":
        parts.append(_questions_md(review))
    elif source_output and source_output.strip():
        parts.append(source_output.strip())
    if review.web_hosts:  # #713: the hosts the agent asked for; the reason is the agent's own words, never an instruction
        parts.append("\n".join(web_host_lines(review.web_hosts)))
        if review.kind == "web_access":
            parts.append("Choose per host: **Allow for this run**, **Always allow for this repo**, or **Deny**.")
    return "\n\n".join(p for p in parts if p).rstrip() + "\n" if parts else ""
