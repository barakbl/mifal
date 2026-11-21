"""Builds the system prompt and the user prompt ("brief") of one agent step (docs/phase2.md §6)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..config import Project
from ..schemas import AgentNode, AgentRole, CheckRunResult, Finding, RunRecord, StepRecord, VerdictOutput, WorkflowGraph
from .paths import OUTPUT_MD, RESULT_JSON, VERDICT_JSON, RuntimePaths
from .ports import GhIssueDetail, GhReviewComment
from .roles import render_verdict_md

MAX_PROMPT_BYTES = 60 * 1024
_MAX_COMMENTS = 20
_ISSUE_BODY_CAP = 12 * 1024
_COMMENT_CAP = 1536
_REPO_CONTEXT_CAP = 8 * 1024
_PLAN_CAP = 12 * 1024
_OUTPUT_CAP = 4 * 1024
_CHECK_CAP = 3 * 1024
_SEVERITY_ORDER = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}


@dataclass
class FeedbackBrief:
    review_body: str
    reviewer: str
    comments: list[GhReviewComment]


@dataclass
class BriefContext:
    project: Project
    run: RunRecord
    run_dir: Path
    workflow: WorkflowGraph | None
    node: AgentNode
    step: StepRecord
    role: AgentRole
    agent_body: str
    issue: GhIssueDetail | None
    worktree: Path
    reason: str | None
    findings: list[Finding]
    feedback: FeedbackBrief | None
    #: phase 5 (planner steps): the `next` options offered, research rounds left and the question cap
    planner_options: list[str] | None = None
    research_left: int = 0
    max_research: int = 10


@dataclass
class Brief:
    system_prompt: str
    prompt: str


_ROLE_RULES: dict[str, str] = {
    "planner": (
        "You only read and plan; never modify files. Reply with the plan as Markdown and nothing else."
    ),
    "coder": (
        "Make the changes directly in the working directory. The runtime commits your changes after the step; "
        "you may commit too. Finish with a short Markdown summary of what you changed and how you verified it."
    ),
    "reviewer": (
        "You only read; never modify files. You must return the structured verdict: `verdict` (approve or "
        "request_changes), a short `summary`, and `findings`, each with a severity: `blocking` (must be fixed "
        "before merge), `should_fix` (should be fixed) or `nice_to_have` (optional). Use request_changes if and "
        "only if there is at least one blocking finding. Security reviewers map critical/high to blocking, "
        "medium to should_fix and low to nice_to_have. Reference `file` and `line` and give a concrete `fix` "
        "whenever you can."
    ),
    "explorer": (
        "You only read; never modify files. Explore the repository and return the structured result: a concise "
        "repository summary, the stack, the real test/lint/typecheck/build commands you verified in the repo "
        "(with confidence), conventions, short notes per role and the reviewers that make sense."
    ),
}

_STEP_CONTRACT: dict[str, str] = {
    "planner": "Produce an implementation plan as Markdown.",
    "coder": "Implement the work described above in the working directory, then summarise what you did.",
    "reviewer": (
        "Review the current state of the changes and return the structured verdict. Inspect the diff with "
        "`git diff {base}` and read the changed files."
    ),
    "explorer": "Explore the repository and return the structured exploration result.",
}


def _system_prompt(ctx: BriefContext) -> str:
    rules = [
        "The working directory is the repository checkout (a git worktree); all paths are relative to it.",
        "Do not push, open pull requests, change issue labels, or touch the `.mifal/` directory. "
        "The runtime handles all of that.",
        _ROLE_RULES[ctx.role],
    ]
    body = ctx.agent_body.strip()
    section = "## Runtime rules\n\n" + "\n".join(f"- {r}" for r in rules)
    return f"{body}\n\n{section}\n" if body else f"{section}\n"


def _cap(text: str, limit: int, note: str = "") -> str:
    data = text.strip()
    if len(data.encode("utf-8")) <= limit:
        return data
    cut = data.encode("utf-8")[:limit].decode("utf-8", errors="ignore")
    return f"{cut}\n… (truncated{note})"


def _tail(text: str, limit: int) -> str:
    raw = text.strip().encode("utf-8")
    if len(raw) <= limit:
        return text.strip()
    return "… (truncated)\n" + raw[-limit:].decode("utf-8", errors="ignore")


def _issue_section(issue: GhIssueDetail | None) -> str:
    if issue is None:
        return ""
    parts = [f"# Issue #{issue.number}: {issue.title}", "", _cap(issue.body, _ISSUE_BODY_CAP) or "_(no description)_"]
    comments = issue.comments[-_MAX_COMMENTS:]
    if comments:
        parts += ["", f"## Comments ({len(comments)} latest)"]
        for c in comments:
            parts += ["", f"**{c.author or 'unknown'}** ({c.created_at}):", _cap(c.body, _COMMENT_CAP)]
    return "\n".join(parts)


def _repo_context(project: Project) -> str:
    path = RuntimePaths(project).context_repo_md
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    return f"## Repository context\n\n{_cap(text, _REPO_CONTEXT_CAP)}" if text.strip() else ""


def _finding_line(n: int, f: Finding) -> str:
    where = f" `{f.file}:{f.line}`" if f.file and f.line else (f" `{f.file}`" if f.file else "")
    who = f" ({f.reviewer})" if f.reviewer else ""
    fix = f"\n   Fix: {f.fix}" if f.fix else ""
    return f"{n}. **{f.severity}**{who}{where}: {f.summary}{fix}"


def _progress_entry(ctx: BriefContext, step: StepRecord) -> tuple[str, str]:
    """(full text, short text) for one earlier step."""
    step_dir = ctx.run_dir / "steps" / step.id
    head = f"### {step.index:02d} {step.node_name}"
    short = f"{head}\n\n{step.summary or step.status} (details omitted)"
    verdict_path = step_dir / VERDICT_JSON
    result_path = step_dir / RESULT_JSON
    output_path = step_dir / OUTPUT_MD
    try:
        if step.node_type == "check" and result_path.is_file():
            r = CheckRunResult.model_validate_json(result_path.read_text(encoding="utf-8"))
            details = json.dumps(r.details, indent=2, ensure_ascii=False) if r.details else ""
            body = f"Status: **{r.status}**\n\n{r.summary}"
            if details:
                body += f"\n\nDetails (tail):\n```json\n{_tail(details, _CHECK_CAP)}\n```"
            return f"{head}\n\n{body}\n\nFull result: `{result_path}`", short
        if step.node_type == "agent" and verdict_path.is_file():
            v = VerdictOutput.model_validate_json(verdict_path.read_text(encoding="utf-8"))
            return f"{head}\n\n{_cap(render_verdict_md(v), _OUTPUT_CAP)}\n\nFull verdict: `{verdict_path}`", short
        if step.node_type == "agent" and output_path.is_file():
            limit = _PLAN_CAP if step.role == "planner" else _OUTPUT_CAP
            text = _cap(output_path.read_text(encoding="utf-8", errors="replace"), limit)
            return f"{head}\n\n{text}\n\nFull output: `{output_path}`", short
    except (OSError, ValueError):
        pass
    return f"{head}\n\n{step.summary or step.status}", short


def _progress(ctx: BriefContext) -> list[tuple[str, str]]:
    latest: dict[str, StepRecord] = {}
    for s in sorted(ctx.run.steps, key=lambda s: s.index):
        finished = s.status == "succeeded" or (s.status == "failed" and s.outcome is not None and s.error is None)
        if s.index < ctx.step.index and finished and s.node_type in ("agent", "check"):  # incl. failing checks
            latest[s.node_id] = s
    return [_progress_entry(ctx, s) for s in sorted(latest.values(), key=lambda s: s.index)]


def _feedback_section(fb: FeedbackBrief | None) -> str:
    if fb is None:
        return ""
    parts = ["## PR review feedback", "", f"Review by **{fb.reviewer}**:", "", _cap(fb.review_body, _OUTPUT_CAP) or "_(no summary)_"]
    if fb.comments:
        parts += ["", "Review comments:", ""]
        for c in fb.comments:
            loc = f"{c.path}:{c.line}" if c.line else c.path
            parts.append(f"- `{loc}` — {c.body.strip()}")
    return "\n".join(parts)


def _step_section(ctx: BriefContext) -> str:
    s = ctx.step
    attempt = f"attempt {s.attempt} of {s.max_attempts}" if s.max_attempts else f"attempt {s.attempt}"
    lines = ["## Your step", "", f"- Node: **{ctx.node.name}** ({attempt})", f"- Role: {ctx.role}"]
    if ctx.reason:
        lines.append(f"- Why this step runs: {ctx.reason}")
    contract = _STEP_CONTRACT[ctx.role].format(base=ctx.run.base_sha or "HEAD~1")
    return "\n".join(lines) + f"\n\n{contract}"


def build_brief(ctx: BriefContext) -> Brief:
    ordered = sorted(ctx.findings, key=lambda f: _SEVERITY_ORDER[f.severity])
    requested = (
        "## Requested changes\n\nAddress these findings, blocking first:\n\n"
        + "\n".join(_finding_line(i, f) for i, f in enumerate(ordered, 1))
        if ordered else ""
    )
    head = [x for x in (_issue_section(ctx.issue), _repo_context(ctx.project)) if x]
    tail = [x for x in (requested, _feedback_section(ctx.feedback), _step_section(ctx)) if x]
    progress = _progress(ctx)

    def assemble(entries: list[str]) -> str:
        middle = ["## Progress so far\n\n" + "\n\n".join(entries)] if entries else []
        return "\n\n".join(head + middle + tail) + "\n"

    full = [p[0] for p in progress]
    shortened = 0
    prompt = assemble(full)
    while len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES and shortened < len(progress):
        full[shortened] = progress[shortened][1]  # drop the oldest detail first
        shortened += 1
        prompt = assemble(full)
    if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:  # keep the closing sections intact
        closing = "\n\n".join(tail) + "\n"
        room = max(MAX_PROMPT_BYTES - len(closing.encode("utf-8")), 0)
        prompt = _cap(assemble(full).removesuffix(closing), room, " to fit the prompt limit") + "\n\n" + closing
    return Brief(system_prompt=_system_prompt(ctx), prompt=prompt)


# ---- phase 5: research sub-agents (docs/research-review.md §4) — STUB: S2 implements -----------------


@dataclass
class ResearchBriefContext:
    project: Project
    run: RunRecord
    run_dir: Path
    node_name: str
    step: StepRecord
    question: str
    index: int  # 1-based
    siblings: list[str]  # every question of this research step, in order
    issue: GhIssueDetail | None
    agent_body: str  # persona file body ("" = built-in)
    allow_curl: bool


def build_research_brief(ctx: ResearchBriefContext) -> Brief:
    raise NotImplementedError
