"""The workflow editor's chat: a one-shot planner-style agent that explains a workflow, gives tips and can propose an edit.

Stateless like the board's draft chat: the client sends the current graph and the conversation so far; nothing is stored
except a trace in a scratch dir. The agent has no tools and no repo access. A proposed graph is only a suggestion: the
server validates it and the person applies it (or not) in the editor."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session

from . import agents as agents_mod
from . import checks as checks_mod
from . import envvars, graph as graph_mod, skill_runner
from .config import Project
from .home import Home
from .runtime.paths import OUTPUT_MD, PROMPT_MD
from .runtime.ports import AgentRequest, AgentResult, AgentRunner
from .runtime.redact import Redactor, allowed_values
from .runtime.roles import _schema_of
from .runtime.trace import TraceWriter
from .schemas import ChatQuestion, RuntimeSettings, WorkflowChatRequest, WorkflowChatResponse, WorkflowGraph
from .workflows import dump_graph

log = logging.getLogger("mifal.workflow_chat")

CHAT_MAX_TURNS = 3
CHAT_TIMEOUT_S = 180
CHAT_BUDGET_USD = 0.4
CHAT_TICKET = "workflow-chat"
_KEEP_RUNS = 20

SYSTEM_PROMPT = (
    "You are the planner of a software team, helping a person edit a workflow in mifal: a directed graph (cycles are "
    "allowed) that a GitHub issue flows through. Node types: `start` (exactly one), `end`, `agent` (an AI agent "
    "does the work; `agent` is an agent file name), `check` (a deterministic command, by `check_id`), `join` "
    "(waits for parallel reviewers), `research` and `review` (waits for a person). Each "
    "edge has a `source`, a `target` and an `outcome` (done, pass, fail, ...) that routes the issue to the next step.\n\n"
    "Each turn you get the current workflow as YAML, the names of the agents and checks that exist, and the "
    "conversation. Then:\n"
    "- Answer the question in `reply`: a short, friendly message (a few lines). Give concrete tips and improvements "
    "(missing failure paths, unreachable nodes, missing review or test steps, loops with no way out).\n"
    "- Only when the person asks for a change, or an improvement is clearly worth making, set `proposal` to the "
    "COMPLETE edited graph (all nodes and edges, same shape as the input YAML as JSON). Keep existing node and edge "
    "ids and positions; give new nodes unique ids and positions that do not overlap. Use null when you only give "
    "advice or ask a question.\n"
    "- Never invent agent files or checks that are not listed. Never change what the person did not ask about.\n"
    "- The person reviews and applies a proposal themselves; say what you changed in `reply`.\n"
    "Answer only through the structured output."
)


class _Output(BaseModel):
    reply: str
    #: the complete edited graph (validated as a `WorkflowGraph` afterwards); null = advice only
    proposal: dict[str, Any] | None = Field(default=None)
    #: only a skill turn asks these (rendered as selectable cards)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


OUTPUT_SCHEMA: dict[str, Any] = _schema_of(_Output)


class WorkflowChatError(RuntimeError):
    """The agent run failed or returned something unusable."""


def build_prompt(req: WorkflowChatRequest, agent_names: list[str] | None = None, check_names: list[str] | None = None) -> str:
    parts = [
        "# Current workflow",
        "```yaml\n" + dump_graph(req.graph).rstrip() + "\n```",
        "# Available agents\n" + (", ".join(agent_names) if agent_names else "(none)"),
        "# Available checks\n" + (", ".join(check_names) if check_names else "(none)"),
    ]
    if req.messages:
        parts.append("# Conversation")
        parts += [f"{'Person' if m.role == 'user' else 'Planner'}: {m.content}" for m in req.messages]
    else:
        parts.append("The person opened the chat without a message: review the workflow and give tips.")
    return "\n\n".join(parts)


def _redactor(project: Project) -> Redactor:
    try:
        return Redactor(extra_values=allowed_values(envvars.allowed_env(project)))
    except Exception:  # noqa: BLE001
        return Redactor()


def _prune(root: Any) -> None:
    runs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
    for old in runs[:-_KEEP_RUNS]:
        for f in sorted(old.rglob("*"), reverse=True):
            f.unlink() if f.is_file() else f.rmdir()
        old.rmdir()


def _registered(project: Project, engine: Any) -> tuple[list[Any] | None, set[str] | None, dict[str, Any] | None]:
    """The registered checks, agent file names and agent roles; None for what cannot be read (existence is then not verified)."""
    try:
        listed = agents_mod.list_agents(project)
        agent_files: set[str] | None = {a.file for a in listed}
        roles: dict[str, Any] | None = {a.file: a.role for a in listed}
    except Exception:  # noqa: BLE001
        log.warning("workflow chat: cannot list agents", exc_info=True)
        agent_files, roles = None, None
    summaries: list[Any] | None = None
    if engine is not None:
        try:
            with Session(engine) as session:
                summaries = [checks_mod.to_summary(c) for c in checks_mod.scan_checks(project, session)]
        except Exception:  # noqa: BLE001
            log.warning("workflow chat: cannot list checks", exc_info=True)
    return summaries, agent_files, roles


def _usable_proposal(
    raw: dict[str, Any] | None, checks: list[Any] | None = None, agents: set[str] | None = None, roles: dict[str, Any] | None = None
) -> WorkflowGraph | None:
    """The proposal as a graph, or None when it does not parse or has errors (the reply is kept).

    Agent files and checks that do not exist count as errors when the lists could be read."""
    if raw is None:
        return None
    try:
        proposal = WorkflowGraph.model_validate(raw)
    except ValidationError:
        log.info("workflow chat: dropping a proposal that is not a graph")
        return None
    if not proposal.nodes:
        return None
    if any(i.severity == "error" for i in graph_mod.validate_graph(proposal, checks, agents, roles)):
        log.info("workflow chat: dropping a proposal with validation errors")
        return None
    return proposal


async def run_workflow_chat(
    project: Project, settings: RuntimeSettings, agents: AgentRunner, req: WorkflowChatRequest, engine: Any = None,
    *, home: Home | None = None, repo_id: str = "",
) -> WorkflowChatResponse:
    """One agent call. Raises `WorkflowChatError` when the agent fails or its output does not validate, and
    `SkillRefused` when `req.skill` is not active for this repo and chat or not approved (checked on every turn)."""
    skill = skill_runner.resolve(home, repo_id, "workflow", req.skill) if req.skill is not None and home is not None else None
    if req.skill is not None and skill is None:
        raise skill_runner.SkillRefused("skills are not available here")
    root = project.root / ".mifal" / "runtime" / "workflow-chat"
    run_dir = root / uuid.uuid4().hex[:12]
    run_dir.mkdir(parents=True, exist_ok=True)
    red = _redactor(project)
    checks, agent_files, roles = _registered(project, engine)
    agent_names = sorted(agent_files or [])
    check_names = sorted(c.path for c in checks or [])
    prompt = build_prompt(req, agent_names, check_names) + skill_runner.tldr_addendum(home, repo_id, "workflow")
    red.write_text(run_dir / PROMPT_MD, SYSTEM_PROMPT + "\n\n---\n\n" + prompt)
    writer = TraceWriter(run_dir, red)
    try:
        areq = AgentRequest(
            step_dir=run_dir, cwd=run_dir, role="planner", agent_file=None, node_name="Workflow chat",
            system_prompt=SYSTEM_PROMPT, prompt=prompt, model=settings.default_model, tools=[],
            max_turns=CHAT_MAX_TURNS, timeout_s=CHAT_TIMEOUT_S, max_budget_usd=CHAT_BUDGET_USD,
            output_schema=OUTPUT_SCHEMA, effort="low", ticket=CHAT_TICKET,
        )
        if skill is not None:
            areq = skill_runner.apply(areq, skill, skill_runner.scratch_dir(home), settings=settings)
            skill_runner.prepare(home, skill, areq.cwd)
        result: AgentResult = await agents.run(areq, writer.sink)
    finally:
        writer.close()
        if skill is not None:  # a turn that raised still leaves a (failed) usage row
            skill_runner.record_usage(home, skill, repo_id, "workflow", [result] if "result" in locals() else [])
    try:
        _prune(root)
    except OSError as exc:  # housekeeping only
        log.info("workflow chat: cannot prune old runs: %s", exc)
    capped = skill_runner.cap_message(home, skill.view, result) if skill is not None else None
    if capped is not None:  # the skill hit its per-turn budget: a normal reply, not an error
        return WorkflowChatResponse(reply=capped)
    if result.status != "ok":
        raise WorkflowChatError(result.error or f"The planner ended with status {result.status}")
    try:
        out = _Output.model_validate(result.structured or {})
    except ValidationError as exc:
        raise WorkflowChatError("The planner returned an answer that could not be read") from exc
    red.write_text(run_dir / OUTPUT_MD, out.reply)
    reply = red.text(out.reply).strip()
    proposal = _usable_proposal(out.proposal, checks, agent_files, roles)
    if out.proposal is not None and proposal is None:
        reply = (reply + "\n\n(I could not produce a valid edit for this. Try asking again.)").strip()
    questions = skill_runner.clean_questions(out.questions, red) if skill is not None else []
    return WorkflowChatResponse(reply=reply or "Here is a suggestion.", proposal=proposal, questions=questions)
