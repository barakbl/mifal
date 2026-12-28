"""Scripted stand-in for the Claude agent, used by tests and the e2e server (docs/phase2.md §6, §15).

Script format (YAML)::

    defaults: {delay_s: 0.2, cost_usd: 0.01, turns: 3}
    responses:                     # first matching rule wins; every match key is optional
      - match: {issue: 7, node: "Code review", attempt: 1, role: reviewer, ticket: "7"}
        structured: {verdict: request_changes, summary: "...", findings: [...]}
      - match: {role: coder}
        text: "Implemented the change."
        edits: [{path: "MIFAL_FAKE.md", append: "- {ticket} attempt {attempt}\\n"}]   # or {path, content}, or {git: [args]}
        tool_calls: [{tool: Edit, input: {file_path: "MIFAL_FAKE.md"}, output: "ok"}]
      - match: {issue: 9, node: Coder}
        error: "simulated failure"
      - match: {node: Planner, issue: 11}
        limit: agent_timeout
      - match: {issue: 12, node: Coder}
        stop_reason: schema_enforcement_failed   # #1349: no valid structured part; the step retries once, then fails
        usage_limit: "You've hit your 5-hour limit · resets 7:20pm (Asia/Jerusalem) (HTTP 429)"   # #398: pauses the run

Issue #1490: `killed_by: 15` (or 1, 2, 9) ends the answer as an error that a signal caused: the step is stopped from outside.

Phase 5: planner default is structured; issue-text markers steer it: `[fake:research]` (3 research questions once,
when `research` is in the schema's `next` enum), `[fake:ask]` (2 questions until an answer is in the brief),
`[fake:risk:high]`; `[fake:noop]` makes the default coder change nothing until the person verified. Rules can also
match `question` (substring of the research question in the prompt) and `index` (research agent number, from the
node name "<node> #N").

Phase 6: the `repairer` role answers `cause=unknown, fix=none` unless its prompt contains `[fake:repair:<command>]`
(then `fix=check_command` with that command); the `retro` role proposes one learning titled after the issue when the
prompt contains `[fake:learn]` (otherwise none); the explorer's output also carries `install`, `env` (names from
`.env.example`) and `setup_files`.

Issue #25: the default reviewer reads nothing but the diff stat on `[fake:shallow]` (`[fake:shallow-once]`: only
until the retry note asks for more) and reads files outside the diff on `[fake:deep]`.

Issue #828: the default planner sets `files` on `[fake:files=a.py,b.py]`; the `inspector` role (the umbrella inspector)
answers a note per `[fake:inspector-note=<sibling>]` or `[fake:inspector-note=<sibling>:<path>]` marker in its prompt; the
same markers `inspector-pause=` and `inspector-replan=` (#829) make it suggest a pause or a re-plan.

Issue #1061: for a design ticket (`<!-- mifal:design`) the default planner writes a `## Layout` section;
`[fake:layout-modal]` makes it a modal with a high-risk `product` decision, `[fake:layout-none]` leaves the section out;
`[fake:layout-mismatch]` makes the Spec review's verdict a blocking `[Layout]` finding.

Issue #120: the default planner also sets `toggle` on `[fake:toggle]` and `migration` on `[fake:migration]`.

Issue #503: the `triager` role picks the board of a `[fake:board=<id>]` marker (else the first one listed).

The daily stand-up (docs/daily.md): requests with ticket `daily` get a scrum-master turn or a participant's report; a
participant whose ticket text holds `[fake:fail]` fails.

Issue #411: the `manager` role answers a valid decision (resume or send back, recommended 0, confidence 0.9); rules
can match the `model` (Sonnet or Opus) to script an escalation.

`node` matches the node name or the agent file; `prompt` is a regular expression searched in the prompt (`^` matches at
a line start), for jobs that differ only by their prompt, such as the design studio's (`^# Design build` with `Option b of`). Rules without a matching `text`/`structured` fall back to a
role-based default (plan, coder summary, approving verdict, repository exploration).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from mifal import yamlio
from mifal.brain import split_generated

from ..schemas import (
    DetectedCommand,
    EnvVarNote,
    ExplorerOutput,
    Finding,
    RepairOutput,
    ResearchFinding,
    RetroLearning,
    RetroOutput,
    TokenUsage,
    TraceEntry,
    TraceResultData,
    SpecRow,
    VerdictOutput,
)
from . import step_time, usage_limit
from .context_report import estimate_tokens
from .ports import SCHEMA_FAILED, SCHEMA_FAILED_MESSAGE, AgentRequest, AgentResult, TraceSink
from .roles import render_verdict_md

_DEFAULTS: dict[str, Any] = {"delay_s": 0.2, "cost_usd": 0.01, "turns": 3}
_ISSUE_RE = re.compile(r"^# Issue #\d+: (.+)$", re.MULTILINE)
_LIMITS = {"agent_timeout", "agent_turns", "run_cost"}


class FakeScriptError(ValueError):
    pass


@dataclass
class _Plan:
    """The resolved response for one request."""

    text: str
    structured: dict[str, Any] | None
    edits: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    delay_s: float
    cost_usd: float
    turns: int
    error: str | None
    limit: str | None
    billing: str = "api"
    usage_limit: str | None = None
    stop_reason: str | None = None  # #1349: `schema_enforcement_failed` ends the answer without a valid structured part
    #: #714: what the fake session "loaded" (the init payload; a script can add `slash_commands`, `skills`, …)
    session: dict[str, Any] | None = None
    #: #1490: the signal that ended the agent's process (15: stopped from outside); the answer is an error
    killed_by: int | None = None


class FakeAgentRunner:
    #: the fake takes `AgentRequest.images` (a studio review attaches the changed screens' shots) and records them
    supports_images = True

    def __init__(self, script_path: Path | None = None) -> None:
        self._defaults = dict(_DEFAULTS)
        self.images_seen: list[list[Path]] = []
        #: #739: (node name, prompt, prompt_shared) of every request, so a test can compare what reviewers share
        self.prompts_seen: list[tuple[str, str, int]] = []
        #: #1405: (`resume_session`, the limit of the step's watch in seconds) of every request
        self.limits_seen: list[tuple[str | None, int | None]] = []
        self._rules: list[dict[str, Any]] = []
        if script_path is not None:
            data = yamlio.load(script_path.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                raise FakeScriptError(f"{script_path}: script must be a mapping")
            self._defaults.update(data.get("defaults") or {})
            self._rules = [r for r in data.get("responses") or [] if isinstance(r, dict)]

    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        self.prompts_seen.append((req.node_name, req.prompt, req.prompt_shared))
        self.limits_seen.append((req.resume_session, req.time.limit_s if req.time is not None else None))
        if req.images:
            self.images_seen.append(list(req.images))
        plan = self._plan(req)
        entries: list[TraceEntry] = []
        for n, call in enumerate(plan.tool_calls, 1):
            if req.box is not None:  # #1390: the same gate as the real runner, then the real box
                entries += await _box_call(req, f"fake-tool-{n}", call)
                continue
            entries += _tool_entries(f"fake-tool-{n}", str(call.get("tool", "Tool")), call.get("input") or {},
                                     str(call.get("output", "")))
        edit_error: str | None = None
        try:
            if req.role == "coder" and "conflict marker" in req.prompt:
                _resolve_markers(req.cwd)
            for n, edit in enumerate([] if req.box is not None else plan.edits, 1):  # #1390: `edits` write on the host: never for a box
                if "git" in edit:  # the agent runs git itself (commit, merge, reset)
                    out = _run_git(req.cwd, [str(a) for a in edit["git"]])
                    entries += _tool_entries(f"fake-edit-{n}", "Bash", {"command": "git " + " ".join(map(str, edit["git"]))}, out)
                    continue
                _apply_edit(req.cwd, edit)
                entries += _tool_entries(f"fake-edit-{n}", "Edit" if "append" in edit else "Write",
                                         {"file_path": edit["path"]}, f"Updated {edit['path']}")
        except (OSError, KeyError, FakeScriptError) as e:
            edit_error = f"Fake edit failed: {e}"
        final_text = plan.text
        _annotate_context(entries, req)

        on_trace(TraceEntry(seq=0, ts="", kind="prompt", text=req.prompt,
                            data={"system_prompt": req.system_prompt, "model": req.model, "tools": req.tools,
                                  "effort": req.effort}))
        watch = req.time
        pause = plan.delay_s / (len(entries) + 2)
        if watch is not None:  # #1405: the step's time passes on the watch's clock (`minutes` of a tool call)
            sink = on_trace

            def on_trace(entry: TraceEntry) -> None:  # noqa: F811 - the watch hears every entry, as with the real runner
                watch.observe(entry)
                sink(entry)

            watch.set_session("fake-session")
        spans = {f"fake-tool-{n}": call for n, call in enumerate(plan.tool_calls, 1)}

        async def emit() -> None:
            cursor = watch.clock() if watch is not None else 0.0
            for entry in entries:
                await asyncio.sleep(pause)
                call = spans.get(entry.tool_use_id or "") if watch is not None else None
                if call is not None and entry.kind == "tool_result":
                    # the call ends `minutes` of the watch's clock after the one before it; the clock moves by the watch's
                    # own polling, so the fake only looks at it (a test lets time pass with `StillClock.go`)
                    cursor += float(call.get("minutes") or 0) * 60
                    while watch.clock() < cursor:
                        await asyncio.sleep(0.002)
                    if call.get("write"):  # a file the tool call changes when it ends
                        (req.cwd / str(call["write"])).write_text(str(call.get("content", entry.tool_use_id)), encoding="utf-8")
                on_trace(entry)
            await asyncio.sleep(pause)
            if final_text:
                on_trace(TraceEntry(seq=0, ts="", kind="text", text=final_text))
            await asyncio.sleep(pause)

        if watch is None:
            await emit()
        else:
            driver = asyncio.ensure_future(emit())
            try:
                ended = await step_time.run_timed(driver, watch)
            except asyncio.CancelledError:
                driver.cancel()
                raise
            if ended.reason is not None:
                driver.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await driver
                msg = f"Agent step timed out after {watch.limit_s}s"
                on_trace(TraceEntry(seq=0, ts="", kind="limit", text=msg, data={"limit": "agent_timeout"}))
                return AgentResult(
                    status="limit", limit="agent_timeout", error=msg, cost_usd=plan.cost_usd, session_id="fake-session",
                    text=final_text, model=req.model, duration_ms=int(watch.elapsed() * 1000),
                    tokens=TokenUsage(input=plan.turns * 1200, output=plan.turns * 300), num_turns=plan.turns,
                )
            driver.result()

        usage = TokenUsage(input=plan.turns * 1200, output=plan.turns * 300)
        common: dict[str, Any] = {
            "cost_usd": plan.cost_usd, "tokens": usage, "num_turns": plan.turns, "session_id": "fake-session",
            "duration_ms": int(plan.delay_s * 1000), "model": req.model, "text": final_text,
            "billing": plan.billing,
            "session": {"init": {"model": req.model, "tools": list(req.tools), **(plan.session or {})},
                        "commands_changed": []},
        }
        failure = plan.error or edit_error
        if plan.killed_by:
            failure = failure or f"Command failed with exit code {128 + plan.killed_by} (exit code: {128 + plan.killed_by})"
        if failure:
            on_trace(TraceEntry(seq=0, ts="", kind="error", text=failure))
            return AgentResult(status="error", error=failure, killed_by=plan.killed_by, **common)
        if plan.usage_limit:  # the account's Claude usage limit (#398): the run pauses instead of failing
            on_trace(TraceEntry(seq=0, ts="", kind="error", text=plan.usage_limit))
            return AgentResult(
                status="usage_limited", error=plan.usage_limit,
                limit_until=usage_limit.parse_reset(plan.usage_limit, datetime.now(timezone.utc)), **common,
            )
        if plan.limit:
            on_trace(TraceEntry(seq=0, ts="", kind="limit", text=f"Simulated limit: {plan.limit}",
                                data={"limit": plan.limit}))
            return AgentResult(status="limit", limit=plan.limit, error=f"Simulated limit: {plan.limit}", **common)
        on_trace(TraceEntry(seq=0, ts="", kind="result", text="success", data=TraceResultData(
            subtype="success", cost_usd=plan.cost_usd, usage=usage, num_turns=plan.turns,
            duration_ms=int(plan.delay_s * 1000), stop_reason="end_turn", terminal_reason="completed",
            session_id="fake-session",
        ).model_dump()))
        if plan.stop_reason == SCHEMA_FAILED:
            return AgentResult(status="ok", structured=None, schema_failed=True, error=SCHEMA_FAILED_MESSAGE, **common)
        return AgentResult(status="ok", structured=_tldr_turn(req, _skill_turn(req, plan.structured)), **common)

    # ---- resolution ----

    def _plan(self, req: AgentRequest) -> _Plan:
        rule = next((r for r in self._rules if _matches(r.get("match") or {}, req)), {})
        merged = {**self._defaults, **{k: v for k, v in rule.items() if k != "match"}}
        limit = merged.get("limit")
        if limit is not None and limit not in _LIMITS:
            raise FakeScriptError(f"unknown limit {limit!r}; expected one of {sorted(_LIMITS)}")
        structured = merged.get("structured")
        text = merged.get("text")
        base = _role_default(req)
        subst = {"{ticket}": req.ticket, "{attempt}": str(req.attempt), "{node}": req.node_name}
        if structured is None and req.output_schema is not None:
            structured = base.structured or generate_from_schema(req.output_schema)
        if text is None:
            from_base = structured is base.structured and base.plan_file is not None
            text = base.text if from_base else _structured_text(structured) if structured is not None else base.text
        if structured is base.structured and base.plan_file is not None:  # the planner's plan.md (not for scripted `structured`)
            req.step_dir.mkdir(parents=True, exist_ok=True)  # a rule's own `text` is the plan
            plan_md = base.plan_file if merged.get("text") is None else _fill(str(text), subst)
            (req.step_dir / "plan.md").write_text(plan_md, encoding="utf-8")
        edits = merged["edits"] if "edits" in merged else base.edits
        tool_calls = merged["tool_calls"] if "tool_calls" in merged else base.tool_calls
        return _Plan(
            text=_fill(str(text), subst), structured=structured,
            edits=[{k: _fill(v, subst) if isinstance(v, str) else v for k, v in e.items()} for e in edits],
            tool_calls=tool_calls, delay_s=float(merged["delay_s"]), cost_usd=float(merged["cost_usd"]),
            turns=int(merged["turns"]), error=merged.get("error") or base.error, limit=limit,
            billing="subscription" if merged.get("billing") == "subscription" else "api",
            usage_limit=str(merged["usage_limit"]) if merged.get("usage_limit") else None,
            stop_reason=str(merged["stop_reason"]) if merged.get("stop_reason") else None,
            session=merged.get("session") if isinstance(merged.get("session"), dict) else None,
            killed_by=int(merged["killed_by"]) if merged.get("killed_by") else None,
        )


def _matches(match: dict[str, Any], req: AgentRequest) -> bool:
    for key, want in match.items():
        if key == "issue":
            if req.ticket != str(want):
                return False
        elif key == "ticket":
            if req.ticket != str(want):
                return False
        elif key == "node":
            if want not in (req.node_name, req.agent_file):
                return False
        elif key == "role":
            if req.role != want:
                return False
        elif key == "question":
            if str(want) not in _question_of(req):
                return False
        elif key == "index":
            if _index_of(req) != int(want):
                return False
        elif key == "attempt":
            if req.attempt != int(want):
                return False
        elif key == "resumed":  # #1405: the call continues a session (after more time or a mifal update)
            if bool(req.resume_session) != bool(want):
                return False
        elif key == "prompt_has":  # #1161: the second Spec ask (`## Missing rows`) can fail on its own
            if str(want) not in req.prompt:
                return False
        elif key == "model":  # the manager's Sonnet and Opus calls tell the two apart
            if req.model != want:
                return False
        elif key == "prompt":  # a regular expression searched in the prompt (`^` is a line start)
            if not re.search(str(want), req.prompt, re.MULTILINE):
                return False
        else:
            raise FakeScriptError(f"unknown match key {key!r}")
    return True


_INDEX_RE = re.compile(r"#(\d+)\s*$")
_QUESTION_RE = re.compile(r"## Your question \(#\d+\)\n\n(.*?)(?:\n\n## |\Z)", re.DOTALL)
_RISK_RE = re.compile(r"\[fake:risk:(low|medium|high)\]")
_REPAIR_RE = re.compile(r"\[fake:repair:([^\]\n]+)\]")
_RETRO_TITLE_RE = re.compile(r"^(?:Issue: |# Issue #\d+: )(.+)$", re.MULTILINE)


def _index_of(req: AgentRequest) -> int | None:
    m = _INDEX_RE.search(req.node_name)
    return int(m.group(1)) if m else None


def _question_of(req: AgentRequest) -> str:
    m = _QUESTION_RE.search(req.prompt)
    return m.group(1).strip() if m else ""


def _fill(text: str, subst: dict[str, str]) -> str:
    for k, v in subst.items():
        text = text.replace(k, v)
    return text


def _run_git(cwd: Path, args: list[str]) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise FakeScriptError(f"git {' '.join(args)} failed: {proc.stderr.strip()[-300:]}")
    return proc.stdout.strip()


def _resolve_markers(cwd: Path) -> None:
    """A merge was left to the Coder: keep the lines of both sides, as a real one mostly does."""
    for name in _run_git(cwd, ["diff", "--name-only", "--diff-filter=U"]).splitlines():
        path = cwd / name
        if path.is_file():
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            path.write_text("".join(ln for ln in lines if ln[:7] not in ("<<<<<<<", "=======", ">>>>>>>")), encoding="utf-8")


def _apply_edit(cwd: Path, edit: dict[str, Any]) -> None:
    root = cwd.resolve()
    target = (root / str(edit["path"])).resolve()
    if root != target and root not in target.parents:
        raise FakeScriptError(f"path {edit['path']!r} is outside the working directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    if "append" in edit:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(str(edit["append"]))
    elif "content" in edit:
        target.write_text(str(edit["content"]), encoding="utf-8")
    else:
        raise FakeScriptError("edit needs 'content' or 'append'")


def _annotate_context(entries: list[TraceEntry], req: AgentRequest) -> None:
    """#714: give the fake trace the per-turn usage and tool-result sizes the real runner records."""
    base = estimate_tokens(len(req.system_prompt) + len(req.prompt)) + 4000
    context, turn = base, 0
    for e in entries:
        if e.kind == "tool_use":
            turn += 1
            e.data = {"usage": {"input": 10, "cache_read": max(context - 500, 0), "cache_write": 490, "output": 120},
                      "context": context, "turn": turn, "compaction": False}
        elif e.kind == "tool_result":
            tokens = estimate_tokens(len(e.text or ""))
            e.data = {"tokens": tokens}
            context += tokens + 150


def _tool_entries(tool_id: str, tool: str, tool_input: dict[str, Any], output: str) -> list[TraceEntry]:
    return [
        TraceEntry(seq=0, ts="", kind="tool_use", tool=tool, tool_use_id=tool_id, input=tool_input),
        TraceEntry(seq=0, ts="", kind="tool_result", tool=tool, tool_use_id=tool_id, text=output, is_error=False),
    ]


async def _box_call(req: AgentRequest, tool_id: str, call: dict[str, Any]) -> list[TraceEntry]:
    """#1390: one scripted tool call of an agent that has a box. A name that `lab_tools.allowed` rejects (a built-in tool such as
    `Bash`) is refused and counted and nothing runs; a box tool goes to the real box, as the real runner's MCP server does."""
    from .. import lab_tools

    name = str(call.get("tool", "Tool"))
    tool_input = call.get("input") if isinstance(call.get("input"), dict) else {}
    entries = [TraceEntry(seq=0, ts="", kind="tool_use", tool=name, tool_use_id=tool_id, input=tool_input)]
    if not lab_tools.allowed(name, req.output_schema, req.box):
        req.box.log.refuse(name, tool_id)
        text, is_error = f"{name} is not available: this agent works only in its box, with {', '.join(lab_tools.names(req.box))}", True
    elif name.rsplit("__", 1)[-1] == lab_tools.LEFT:
        text, is_error = lab_tools.with_note(req.box, lab_tools.left_text(req.box)), False
    else:
        op = name.rsplit("__", 1)[-1]
        given = {k: tool_input[k] for k in lab_tools.KEYS.get(op, ()) if k in tool_input}
        try:
            answer = await req.box.call(op, given) if op in lab_tools.KEYS else {"ok": True, "output": ""}
        except Exception as e:  # a failed call is an answer, as in the real server
            answer = {"ok": False, "error": getattr(e, "what", None) or f"{type(e).__name__}: {e}"}
        text, is_error = lab_tools.answer_text(op, answer)
        text = lab_tools.with_note(req.box, text)
    entries.append(TraceEntry(seq=0, ts="", kind="tool_result", tool=name, tool_use_id=tool_id, text=text, is_error=is_error))
    return entries


def _structured_text(structured: dict[str, Any]) -> str:
    if isinstance(structured.get("plan_md"), str):
        return structured["plan_md"]
    if isinstance(structured.get("answer_md"), str):
        return structured["answer_md"]
    if isinstance(structured.get("diagnosis_md"), str):
        return structured["diagnosis_md"]
    try:
        return render_verdict_md(VerdictOutput.model_validate(structured))
    except ValueError:
        return json.dumps(structured, indent=2)


# --------------------------------------------------------------------------------------------
# Role defaults (the built-in script)
# --------------------------------------------------------------------------------------------


@dataclass
class _Base:
    text: str = ""
    structured: dict[str, Any] | None = None
    edits: list[dict[str, Any]] | None = None
    tool_calls: list[dict[str, Any]] | None = None
    plan_file: str | None = None  # planner default: written to plan.md in the step folder
    error: str | None = None  # the default response is a failure (the skill summary's `[fake:fail]` marker)

    def __post_init__(self) -> None:
        self.edits = self.edits or []
        self.tool_calls = self.tool_calls or []


#: the fake demo's script: it shows the screen and state of `#screen=<slug>&state=<slug>` (the hash convention)
_FAKE_APP_JS = """function slug(s){return String(s).toLowerCase().trim().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'');}
function show(){
  var h={};location.hash.replace(/^#/,'').split('&').forEach(function(p){var kv=p.split('=');if(kv[0])h[kv[0]]=kv[1]||'';});
  if(!h.screen)return;
  document.querySelectorAll('[data-screen]').forEach(function(e){e.style.display=slug(e.getAttribute('data-screen'))===h.screen?'':'none';});
  document.querySelectorAll('[data-state]').forEach(function(e){e.style.display=(!h.state||slug(e.getAttribute('data-state'))===h.state)?'':'none';});
}
document.querySelectorAll('[data-go]').forEach(function(b){b.addEventListener('click',function(){});});
window.addEventListener('hashchange',show);show();
"""


def _review_default(prompt: str) -> _Base:
    """The review jobs (design_review.py): the prompt says which reviewer it is. Flags in the prompt (the brief's open
    questions): `[fake:no-findings]` (a clean review), `[fake:review-fail]` (the UX reviewer's job fails), `[fake:blocking]` (the first finding is blocking),
    `[fake:unreachable]` (one more finding says a state cannot be reached from the demo's links),
    `[fake:ux-slug-names]` (the UX reviewer writes the screen as its `data-screen` slug)."""
    agent = "ux" if "Reviewer: ux" in prompt else "ui"
    if agent == "ux" and "[fake:review-fail]" in prompt:
        return _Base(text="", error="Fake review failure")
    m = re.search(r"^### (.+?)(?: · (.+))?$", prompt, re.M)
    screen, state = (m.group(1), m.group(2) or "") if m else ("", "")
    if agent == "ux" and "[fake:ux-slug-names]" in prompt:  # the UX reviewer writes `main-screen`, the brief says "Main screen" (#1412)
        screen, state = re.sub(r"[^a-z0-9]+", "-", screen.lower()).strip("-"), state.lower()
    findings: list[dict[str, Any]] = []
    if "[fake:no-findings]" not in prompt:
        findings = [
            {"severity": "should_fix", "summary": f"Fake {agent} finding: spacing is uneven", "fix": "Use the spacing scale",
             "screen": screen, "state": state, "viewport": "360", "theme": "light", "selector": "#main"},
            {"severity": "nice_to_have", "summary": f"Fake {agent} finding with a bad selector", "fix": "", "screen": screen,
             "state": state, "viewport": "desktop", "theme": "light", "selector": "div > > ["},
        ]
        if "[fake:no-shot]" in prompt:  # `[fake:no-shot]`: one more finding that names no shot (it is dropped)
            findings.append({
                "severity": "should_fix", "summary": f"Fake {agent} finding about nothing in particular", "fix": "",
                "screen": "", "state": "", "viewport": "360", "theme": "light", "selector": "body",
            })
        if "[fake:blocking]" in prompt:
            findings[0]["severity"] = "blocking"
        if "[fake:unreachable]" in prompt:
            findings.append({
                "severity": "blocking", "summary": f"The {state or 'default'} state is not reached from the demo link",
                "fix": "Support #screen=…&state=…", "screen": screen, "state": state, "viewport": "360", "theme": "light",
                "selector": "body",
            })
    structured: dict[str, Any] = {"summary": f"Fake {agent} review.", "findings": findings}
    calls: list[dict[str, Any]] = []
    if _DOC_HEADING in prompt:  # #1414: a reviewer opens the documents it was given (`[fake:unread-docs]`: it does not)
        docs = re.findall(r"^- `([^`]+)` \(\d+ KB\)$", prompt.split(_DOC_HEADING, 1)[1].split("\n## ", 1)[0], re.M)
        if "[fake:unread-docs]" not in prompt:
            calls = [{"tool": "Read", "input": {"file_path": d}, "output": "(the document)"} for d in docs]
        if "[fake:contradiction" in prompt:
            structured["contradictions"] = [_fake_contradiction(prompt, screen, state)]
    return _Base(text=f"Fake {agent} review.", structured=structured, tool_calls=calls)


_DOC_HEADING = "## Documents of the product"
#: the #1408 case: the demo takes 6 to 60 tickets, the document says 10 to 60
FAKE_QUOTE = "how many tickets (10 to 60)"


def _fake_assumptions(prompt: str) -> list[dict[str, Any]]:
    """`[fake:assumptions]`: the #1408 guesses (6 to 60 tickets, "Not now" back to draft); `[fake:assumptions-reworded]`
    words the first one again (a repeat mifal must not ask twice); `[fake:assumptions-bad]` answers something that is no list."""
    if "[fake:assumptions-bad]" in prompt:
        return "none"  # type: ignore[return-value]
    first = (
        "An experiment takes between 6 to 60 tickets" if "[fake:assumptions-reworded]" in prompt else "An experiment takes 6 to 60 tickets."
    )
    return [
        {"text": first, "screen": _fake_screen(prompt), "settles": "The limits in docs/lab.md"},
        {"text": "Not now puts an experiment back to draft.", "screen": "", "settles": "The allowed steps in docs/lab.md"},
    ]


def _fake_answers(prompt: str) -> list[dict[str, str]]:
    """`[fake:answers]` answers every question listed under "Questions the designer decides" (#1501);
    `[fake:answers-partial]` leaves the last one out."""
    if "[fake:answers" not in prompt:
        return []
    found = re.findall(r"^- `(q\d+)`: ", prompt, re.M)
    if "[fake:answers-partial]" in prompt:
        found = found[:-1]
    return [{"id": i, "answer": f"The demo decides {i}: it shows the choice on its own screen."} for i in found]


def _fake_screen(prompt: str) -> str:
    from mifal.design_brief import parse_brief_markdown

    brief = parse_brief_markdown(prompt.split("## Brief (approved)", 1)[-1].split("## Rules", 1)[0])
    return brief.screens[0].name if brief.screens else ""


def _fake_contradiction(prompt: str, screen: str, state: str) -> dict[str, Any]:
    """`[fake:contradiction]`: the demo says 6 to 60 against `docs/lab.md` (`-bad-quote`: a quote that is in no document;
    `-noshot`: it names a screen with no shot; `-slug`: it writes its screen as a slug)."""
    return {
        "document": "docs/lab.md",
        "quote": "tickets can be any number" if "[fake:contradiction-bad-quote]" in prompt else FAKE_QUOTE,
        "demo": "The demo lets an experiment take 6 to 60 tickets",
        "fix": "Use 10 to 60", "screen": "Nowhere" if "[fake:contradiction-noshot]" in prompt
        else screen.lower().replace(" ", "-") if "[fake:contradiction-slug]" in prompt else screen,
        "state": "" if "[fake:contradiction-noshot]" in prompt else state, "viewport": "desktop", "theme": "light", "selector": "#main",
    }


def _merge_default(prompt: str) -> _Base:
    """The merge job of a design review (design_review.py): a finding repeats an existing item or an earlier new finding
    when its text is the same (so a repeated fake review merges); `[fake:merge-fail]` anywhere in the prompt fails the job."""
    if "[fake:merge-fail]" in prompt:
        return _Base(text="", error="Fake merge failure")
    existing = {}
    for m in re.finditer(r"^- (p\d+) · \w+ · .*? · `[^`]*` · (.*)$", prompt.split("## New findings")[0], re.M):
        existing.setdefault(m.group(2).strip(), m.group(1))
    seen: dict[str, str] = {}
    matches = []
    for m in re.finditer(r"^- n(\d+) · .*? · `[^`]*` · (.*)$", prompt.split("## New findings")[1], re.M):
        text = m.group(2).strip()
        same = existing.get(text) or seen.get(text)
        if same:
            matches.append({"new": int(m.group(1)), "same_as": same})
        else:
            seen[text] = f"n{m.group(1)}"
    return _Base(text="Fake merge.", structured={"matches": matches})


_PRAISE = ("great", "love", "nice", "good", "like", "perfect", "thanks", "awesome")


def _feedback_default(prompt: str) -> _Base:
    """design_feedback.py: one change per distinct comment that asks for something (praise and repeats are skipped).
    `[fake:feedback-none]`: no change at all. A `# Design feedback refine` prompt appends the person's reply to the change."""
    if prompt.startswith("# Design feedback refine"):
        cur = re.search(r"^Current change: (.+)$", prompt, re.M)
        reply = re.search(r"^Person's reply: (.+)$", prompt, re.M)
        old = json.loads(cur.group(1)) if cur else ""
        new = json.loads(reply.group(1)) if reply else ""
        return _Base(text="Refined.", structured={"text": f"{old} ({new})"})
    fence = prompt.split("```json", 1)[-1].split("```", 1)[0]
    comments = []
    for line in fence.splitlines():
        if line.startswith('{"id"'):
            comments.append(json.loads(line))
    groups: dict[str, list[str]] = {}
    praise = 0
    for c in comments:
        text = str(c.get("text", "")).strip()
        if not text or text.lower().startswith(_PRAISE):
            praise += 1
            continue
        groups.setdefault(text.lower(), []).append(str(c["id"]))
    if "[fake:feedback-none]" in prompt:
        groups = {}
    texts: dict[str, str] = {}
    for c in comments:
        texts.setdefault(str(c.get("text", "")).strip().lower(), str(c.get("text", "")).strip())
    changes = [{"text": texts[k], "comment_ids": ids} for k, ids in groups.items()]
    merged = sum(len(ids) - 1 for ids in groups.values())
    message = f"Fake feedback: {len(changes)} proposed, {praise} praise skipped, {merged} repeats merged."
    return _Base(text=message, structured={"message": message, "changes": changes})


def _design_default(req: AgentRequest) -> _Base | None:
    """The design studio's demo jobs (design_build.py): they key on the header of the prompt. Flags in the prompt:
    `[fake:bad-demo]` (writes a file type a demo may not have), `[fake:inline-script]` (an inline script),
    `[fake:skip-pins]` (a change request leaves its pins alone), `[fake:no-index]` (writes no index.html).
    A `# Design directions` prompt gets the requested number of fixed directions; a build renders its `## Direction`
    (name) in `index.html`, so options differ; a change request with a bring-over leaves a marker comment."""
    from mifal.design_brief import parse_brief_markdown

    prompt = req.prompt.lstrip()
    if prompt.startswith("# Design review"):
        return _review_default(prompt)
    if prompt.startswith("# Design self-check"):  # design_selfcheck.py: every change names the first after-shot (`[fake:selfcheck-noshot]`: none)
        ids = re.findall(r"^- id: (p\d+)", prompt, re.M)
        m = re.search(r"^- after · (.+?) · (.+?) · (\w+) · (\w+): ", prompt, re.M)
        shot = None if m is None or "[fake:selfcheck-noshot]" in prompt else {
            "screen": m.group(1), "state": "" if m.group(2) == "default" else m.group(2), "viewport": m.group(3), "theme": m.group(4),
        }
        return _Base(text="Checked.", structured={"summary": "Checked.", "pins": [
            {"id": i, "outcome": "applied", "reason": "visible in the after-shot", **({"shot": shot} if shot else {})} for i in ids
        ]})
    if prompt.startswith("# Design merge"):
        return _merge_default(prompt)
    if prompt.startswith("# Design split"):
        # `[fake:two-tickets]`: the second ticket is blocked by the first; `[fake:bad-split]`: no usable answer
        if "[fake:bad-split]" in prompt:
            return _Base(text="no tickets", structured={"tickets": []})
        brief = parse_brief_markdown(prompt.split("## Brief (approved)", 1)[-1].split("## Rules", 1)[0])
        screens = [{"screen": s.name, "state": st} for s in brief.screens for st in (s.states or [""])]
        # `[fake:no-layout]`: the agent states no layout (Finish then refuses the stand-in lines)
        layout = [] if "[fake:no-layout]" in prompt else [
            {
                "screen": s.name, "surface": "full-window page",
                "desktop": f"{s.name}: one column, header on top, content scrolls",
                "phone": f"{s.name}: a single list, header fixed, content scrolls",
            }
            for s in brief.screens
        ]
        tickets: list[dict[str, Any]] = [{
            "key": "t1", "title": f"Build {brief.title}", "goal": "Build the screens", "acceptance": ["It works"],
            "screens": screens, "layout": layout, "out_of_scope": brief.out_of_scope, "blocked_by": [],
        }]
        if "[fake:two-tickets]" in prompt:
            tickets.append({
                "key": "t2", "title": f"Polish {brief.title}", "goal": "Polish it", "acceptance": [], "screens": [],
                "out_of_scope": [], "blocked_by": ["t1"],
            })
        # the design issue's own split (`## The design issue's own split (guidance)`): one ticket per list item, the
        # first one with the screens, the others backend; `[fake:differ]` adds a note
        guide = prompt.split("## The design issue's own split (guidance)", 1)
        if len(guide) == 2:
            items = re.findall(r"^\s*(?:[-*]|\d+[.)])\s+(?:\[[ xX]\]\s*)?(.+)$", guide[1].split("\n## ", 1)[0], re.M)
            if items:
                tickets = [
                    {**tickets[0], "key": "t1", "title": items[0][:200]},
                    *[
                        {"key": f"t{i}", "title": it[:200], "goal": it, "acceptance": [], "backend": True, "out_of_scope": [], "blocked_by": ["t1"]}
                        for i, it in enumerate(items[1:], 2)
                    ],
                ]
                notes = ["merged two items"] if "[fake:differ]" in prompt else []
                return _Base(text="Split the design.", structured={"tickets": tickets, "notes": notes})
        return _Base(text="Split the design.", structured={"tickets": tickets})
    if prompt.startswith("# Design feedback"):
        return _feedback_default(prompt)
    if prompt.startswith("# Design chat"):
        m = re.search(r"version (v\d+)", prompt)
        reply = f"Fake chat reply about {m.group(1) if m else 'this version'}."
        found = [{"text": "Make the heading larger", "screen": "Main screen", "state": "", "selector": "h1"}] if "[fake:suggest]" in prompt else []
        return _Base(text=reply, structured={"answer": reply, "suggestions": found})
    if prompt.startswith("# Design profile"):  # design_profile.py: tokens from the prompt become the CSS
        tokens = re.findall(r"^- (--[\w-]+): ([^\n]+)$", prompt, re.M)[:12]
        css = ":root{" + "".join(f"{k}:{v};" for k, v in tokens) + "}\nbody{margin:0}"
        if "[fake:bad-css]" in prompt:
            css = '@import url("https://example.com/x.css");' + css
        return _Base(
            text="Made the profile.",
            structured={"profile_md": "# Design profile\n\n" + "\n".join(f"- {k}: {v}" for k, v in tokens), "css": css},
        )
    if prompt.startswith("# Design directions"):
        m = re.search(r"Propose (\d+) directions", prompt)
        count = min(max(int(m.group(1)) if m else 2, 1), 3)
        pool = [
            ("Dense table", "Everything in one compact sortable table with inline filters."),
            ("Cards and drawer", "Browsable cards; the details open in a side drawer."),
            ("Step wizard", "A guided step-by-step flow, one decision per screen."),
        ]
        return _Base(
            text="Proposed directions.",
            structured={"options": [{"name": n, "direction": d} for n, d in pool[:count]]},
        )
    flags: list[dict[str, Any]] = []
    if "[fake:bad-demo]" in prompt:
        flags.append({"path": "run.exe", "content": "MZ"})
    if "[fake:inline-script]" in prompt:
        flags.append({"path": "inline.html", "content": "<!doctype html><script>alert(1)</script>"})
    if prompt.startswith("# Design build"):
        brief = parse_brief_markdown(prompt.split("## Brief (approved)", 1)[-1].split("## Rules", 1)[0])
        switcher = "".join(f'<button data-go="{i}">{sc.name}</button>' for i, sc in enumerate(brief.screens))
        screens = "".join(
            f'<section data-screen="{sc.name}" id="screen-{i}"><h2>{sc.name}</h2><p>{sc.purpose}</p>'
            + "".join(f'<div data-state="{st}" class="state">{st}</div>' for st in sc.states) + "</section>"
            for i, sc in enumerate(brief.screens)
        )
        dm = re.search(r"^Option (\w+) of \d+: (.*?)\. Direction:", prompt, re.M)
        direction = f'<h1 class="direction">{dm.group(2)}</h1>' if dm else ""
        data_dir = f' data-direction="{dm.group(2)}"' if dm else ""
        html = (
            '<!doctype html><html><head><meta charset="utf-8"><title>Demo</title>'
            f'<link rel="stylesheet" href="style.css"></head><body{data_dir}>{direction}'
            f'<nav id="switcher" data-mifal-scaffold>{switcher}</nav><main id="main">{screens}</main>'
            '<script src="/api/design-kit/kit.js"></script><script src="app.js"></script></body></html>'
        )
        edits = [] if "[fake:no-index]" in prompt else [{"path": "index.html", "content": html}]
        edits += [
            {"path": "style.css", "content": "body{font-family:system-ui;background:#fff;color:#111}@media (prefers-color-scheme: dark){body{background:#111;color:#eee}}"},
            {"path": "app.js", "content": _FAKE_APP_JS},
            *flags,
        ]
        structured = (
            {"summary": "Built the demo.", "assumptions": _fake_assumptions(prompt)} if "[fake:assumptions" in prompt else None
        )
        if "[fake:answers" in prompt:
            structured = {**(structured or {"summary": "Built the demo."}), "answers": _fake_answers(prompt)}
        return _Base(text="Built the demo.", structured=structured, edits=edits)
    if prompt.startswith("# Design change request"):
        ids = re.findall(r"^- id: (p\d+)", prompt, re.M)
        outcome = "skipped" if "[fake:skip-pins]" in prompt else "applied"
        brought = re.findall(r"bring over an idea from option (\w+)", prompt)
        marks = "".join(f"\n<!-- brought over from {o} -->\n" for o in dict.fromkeys(brought))
        return _Base(
            text="Applied the change request.",
            structured={"summary": "Applied the change request.", "pins": [
                {"id": i, "outcome": outcome, "reason": "left as it was" if outcome == "skipped" else "done"} for i in ids
            ], **({"assumptions": _fake_assumptions(prompt)} if "[fake:assumptions" in prompt else {}),
                **({"answers": _fake_answers(prompt)} if "[fake:answers" in prompt else {})},
            edits=[{"path": "index.html", "append": "\n<!-- changed by the change request -->\n" + marks}, *flags],
        )
    return None


def _daily_default(req: AgentRequest) -> _Base:
    """The daily stand-up (docs/daily.md): the scrum master opens, replies (and ends) and summarises; a participant
    reports. `[fake:fail]` in a participant's own facts (its ticket title) makes that agent's call fail."""
    prompt = req.prompt
    if req.node_name == "Daily: Scrum master":
        if prompt.startswith("# The daily starts"):
            if "## Since last daily" in prompt:  # the recap is answered from its counts line, no extra call
                counts = next((ln for ln in prompt.splitlines() if ln.startswith("Counts: ")), "Counts: ")[len("Counts: "):]
                return _Base(text="", structured={"say": f"Good morning. Since last daily: {counts.rstrip('.')}.", "ask": [], "end": False})
            return _Base(text="", structured={"say": "Good morning. Let us go through the work in progress.", "ask": [], "end": False})
        if prompt.startswith("# The daily is over"):
            return _Base(text="", structured={
                "summary": "Fake summary: the agents reported their progress; nothing is blocked.",
                "action_items": [
                    {"title": "Follow up on the slowest ticket", "body": "Look at why it takes longest.", "why": "It was named in the daily."},
                    {"title": "Add a test for the reported edge case", "body": "Cover it in the suite.", "why": "An agent mentioned it."},
                ],
            })
        answers: list[dict[str, Any]] = []
        last = next((ln for ln in reversed(prompt.splitlines()) if ln.startswith("[user")), "")
        said = re.search(r"\b(accept|dismiss) #(\d+)(?::\s*(.*))?$", last)
        if said:
            answers.append({"id": int(said.group(2)), "action": said.group(1), "reason": (said.group(3) or "").strip()})
        return _Base(text="", structured={"say": "Thanks, that covers it. Ending the daily.", "ask": [], "end": True, "answers": answers})
    facts = prompt.split("## Your facts", 1)[-1].split("\n## ", 1)[0]
    if req.node_name == "Daily: Challenger":  # speaks last: the ids of the `Challenge #N` lines (the code keeps 3)
        ids = [int(n) for n in re.findall(r"^Challenge #(\d+)", facts, re.M)]
        return _Base(text="", structured={
            "report": "Fake report: the finished work took its rounds; the open challenges are named below.",
            "blockers": "", "next": "Decide the challenges that are proven.", "challenges": ids,
        })
    if "[fake:fail]" in facts:
        return _Base(text="", error="Fake daily failure")
    mid = "so far " if "mid-run" in facts else ""
    return _Base(text="", structured={"report": f"Fake report: work {mid}goes on as planned.", "blockers": "", "next": "Keep going."})


def _lab_ask_default(req: AgentRequest) -> _Base:
    """The answer to a question of the Lab (#1462). Markers in the question steer it: `[fake:missing]`, `[fake:cannot]`,
    `[fake:bad-draft]` (a draft the rules refuse, also after the repair note) and `[fake:fail]`."""
    prompt = req.prompt
    if "[fake:fail]" in prompt:
        return _Base(text="", error="Fake Lab question failure")
    draft = {
        "question": "Does high effort name more of the right files than medium effort?", "background": "Nothing known yet.",
        "change": {"field": "planner_effort", "a": {"model": "sonnet", "effort": "medium"}, "b": {"model": "sonnet", "effort": "high"}},
        "main_measure": "file_match", "h1": "High effort names more of the right files.", "h0": "Both efforts name the right files equally often.",
        "min_difference": 0.1, "tickets": 20, "budget_usd": 40.0,
        "why": {
            "blocks": "Effort is the one thing that differs.", "h1": "More thinking should help find files.", "h0": "If effort does nothing, nothing differs.",
            "min_difference": "Ten points is worth a change.", "tickets": "Twenty tickets give a fair look.", "budget": "Covers both sides on every ticket.",
        },
    }
    if "[fake:cannot]" in prompt:
        out: dict[str, Any] = {"answer": "cannot_test", "reason": "Whether the code feels nice cannot be counted or repeated."}
    elif "[fake:missing]" in prompt:
        out = {"answer": "missing_block", "draft": draft, "missing": {"block": "A block that changes the brain notes", "why": "The Lab cannot switch brain notes on or off for the Planner yet."}}
    else:
        if "[fake:bad-draft]" in prompt:
            draft["tickets"] = 5
        out = {"answer": "draft", "draft": draft}
    return _Base(text="", structured=out)


def _explore_default() -> _Base:
    """The lab operator of an Explore, scripted: it writes a short report and one draft of a Trial in the box, then says it is done."""
    from .. import lab

    draft = lab.TEMPLATE
    report = (
        "## What it tried\n\nIt read the files in the box.\n\n## What it saw\n\nNothing that proves anything.\n\n"
        "## What failed\n\nNothing failed.\n\n## What it did not try\n\nIt did not run the test suite.\n\n## I need\n\n- nothing\n"
    )
    return _Base(text="Done.", tool_calls=[
        {"tool": "mcp__box__write", "input": {"path": "/work/out/report.md", "content": report}},
        {"tool": "mcp__box__write", "input": {"path": "/work/out/drafts/1.yaml", "content": draft}},
    ])


def _role_default(req: AgentRequest) -> _Base:
    if req.ticket == "lab-try-box":  # the fixed task of `mifal lab try-box` (lab_try.py): a scripted run of it
        from .. import lab_try

        return _Base(text=lab_try.FAKE_SUMMARY, tool_calls=lab_try.fake_calls())
    if req.ticket == "daily":
        return _daily_default(req)
    if req.ticket.startswith("lab-explore-"):  # an Explore (lab_explore.py): a scripted run that writes a report and one draft
        return _explore_default()
    if req.ticket == "lab-ask":  # a question of `mifal lab ask` (lab_ask.py)
        return _lab_ask_default(req)
    design = _design_default(req)
    if design is not None:
        return design
    m = _ISSUE_RE.search(req.prompt)
    title = m.group(1).strip() if m else "the requested change"
    if req.role == "planner":
        return _planner_default(req, title)
    if req.ticket == "follow-up-backfill":  # the one-time follow-up ranking (runtime/follow_up_backfill.py)
        ids = [int(i) for i in re.findall(r"^## Item (\d+)$", req.prompt, re.MULTILINE)]
        impacts, efforts = ("high", "medium", "low"), ("S", "M", "L")
        return _Base(text="", structured={"items": [
            {"id": i, "impact": impacts[i % 3], "effort": efforts[i % 3], "category": "backfill"} for i in ids
        ]})
    if req.ticket == "telegram-skill":  # a Telegram skill session turn (chat/skill_session.py)
        if "[fake:fail]" in req.prompt:
            return _Base(text="", error="Fake skill failure")
        return _Base(text="", structured=_skill_turn(req, {"reply": "Fake skill reply", "questions": []}))
    if req.ticket == "telegram-ticket":  # the one-shot ticket draft of a session
        return _Base(text="", structured={"title": "Fake drafted ticket", "body": "Drafted from the chat.\n\n- [ ] Do it"})
    if req.ticket == "grill-research":
        return _Base(text="", structured={
            "suggested_option_id": "o1", "answer": "Fake research: the first option fits best.",
            "context_notes": "Fake context. Nothing was actually looked up."})
    if req.role == "researcher" and req.output_schema is None:  # a researcher agent node writes the document
        return _Base(
            text=f"# Research: {title}\n\n## Summary\n\nFake research document. Nothing was actually looked up.\n\n"
                 "## Sources\n\n- https://example.invalid/research/1\n",
            tool_calls=[{"tool": "WebSearch", "input": {"query": title}, "output": "example.invalid"}],
        )
    if req.role == "researcher":
        q = _question_of(req) or title
        finding = ResearchFinding(
            answer_md=f"Fake research answer for: {q}\n\nNothing was actually looked up.",
            sources=[{"title": "Example source", "url": f"https://example.invalid/research/{_index_of(req) or 1}"}],  # type: ignore[list-item]
            confidence="medium",
        )
        return _Base(
            text="", structured=finding.model_dump(mode="json"),
            tool_calls=[{"tool": "WebSearch", "input": {"query": q}, "output": "example.invalid"}],
        )
    if req.role == "coder":
        if "[fake:noop]" in req.prompt and "Verified by the person" not in req.prompt:
            return _Base(
                text=f"Nothing to change for {title}.\n\nI looked for the code the issue describes and it is already "
                "in the state the issue asks for, so I left the repository as it is. Please check the issue.",
                tool_calls=[{"tool": "Grep", "input": {"pattern": "legacy"}, "output": ""}],
            )
        return _Base(
            text=f"Implemented the change for {title}.\n\nTouched `MIFAL_FAKE.md`; nothing else needed.",
            edits=[{"path": "MIFAL_FAKE.md", "append": "- {ticket} {node} attempt {attempt}\n"}, *_contract_edits(req.prompt)],
            tool_calls=[
                {"tool": "Read", "input": {"file_path": "README.md"}, "output": "# Project\n"},
                {"tool": "Bash", "input": {"command": "git status --short"}, "output": ""},
            ],
        )
    if req.role == "reviewer":
        # `[fake:shallow]`: looks at nothing but the diff stat (`-once`: until it is told to read more);
        # `[fake:deep]`: reads files outside the diff
        retried = "Your review read only" in req.prompt
        shallow = "[fake:shallow]" in req.prompt or ("[fake:shallow-once]" in req.prompt and not retried)
        deep = "[fake:deep]" in req.prompt or ("[fake:shallow-once]" in req.prompt and retried)
        verdict = VerdictOutput(
            verdict="approve", summary="Looks good: the change matches the plan and the tests cover it.",
            findings=[Finding(
                severity="nice_to_have", summary="Consider adding a short note to the docs.",
                impact="low", effort="S", category="docs",
            )],
            files_read=[] if shallow else ["README.md"] if deep else [],
            claims_checked=[] if shallow else ["The change matches the plan: compared the diff with it"],
        )
        unwired = re.search(r"^- \[OWNED\] (.+?) · id ", req.prompt, re.M) if "### Flow map" in req.prompt and "[fake:unwired]" in req.prompt else None
        if unwired is not None:
            verdict = verdict.model_copy(update={
                "verdict": "request_changes", "summary": "An owned transition is not wired.",
                "findings": [Finding(
                    severity="blocking", summary=f'The element of "{unwired.group(1)}" has no navigation to a real route',
                    impact="high", effort="S", category="flow",
                )],
            })
        if "**Spec reviewer**" in req.prompt:  # #606: the Spec review's table (`[fake:spec-missing]`: the first row is missing)
            verdict = _spec_verdict(req.prompt, verdict)
        if shallow:
            calls = [{"tool": "Bash", "input": {"command": "git diff --stat"}, "output": " 1 file changed"}]
        elif deep:
            calls = [
                {"tool": "Read", "input": {"file_path": "README.md"}, "output": "# Project\n"},
                {"tool": "Grep", "input": {"pattern": "def main", "path": "src"}, "output": ""},
            ]
        else:
            calls = [{"tool": "Bash", "input": {"command": "git diff HEAD~1"}, "output": "diff --git"}]
        return _Base(text="", structured=verdict.model_dump(mode="json", exclude_none=True), tool_calls=calls)
    if req.role == "checker":
        return _checker_default(req)
    if req.role == "repairer":
        return _repairer_default(req)
    if req.role == "retro":
        return _retro_default(req)
    if req.role == "librarian":
        return _librarian_default(req)
    if req.role == "orchestrator" and req.node_name == "Deployment agent":
        return _Base(text="", structured=_deployer_default(req))
    if req.role == "orchestrator":
        return _Base(text="", structured=_orchestrator_default(req))
    if req.role == "triager":
        return _Base(text="", structured=_triager_default(req))
    if req.role == "regression_guess":
        return _Base(text="", structured=_regression_default(req))
    if req.role == "inspector":
        return _Base(text="", structured=_inspector_default(req))
    if req.role == "challenger":
        return _Base(text="", structured=_challenger_default(req))
    if req.role == "manager":
        return _Base(text="", structured={
            "analysis": "Fake analysis: the run stopped on an error that looks transient.",
            "options": [
                {"action": "resume", "params": {}, "label": "Resume the run", "why": "Continues from the failed step."},
                {"action": "send_back", "params": {"note": "Please look at the failure again."},
                 "label": "Send back to the Coder", "why": "Asks the Coder to fix it."},
            ],
            "recommended": 0, "confidence": 0.9, "escalate": False,
        })
    return _Base(text="", structured=_explorer_output(req.cwd).model_dump(mode="json"),
                 tool_calls=[{"tool": "Glob", "input": {"pattern": "*"}, "output": "README.md"}])


def _challenger_default(req: AgentRequest) -> dict[str, Any]:
    """Issue #1213, a look of the Challenger: one valid challenge whose evidence is the run (`Run: T/S` in the brief) and
    its first step (the line "step `T/S/id`"), or the first note of a notes brief. `[fake:look-missing-step]` cites a step that
    does not exist (the look is dropped); `[fake:look-bad-title]` answers a title that is not a question (invalid). `[fake:look-fact-check]` adds a fact check,
    `[fake:look-bad-fact-check]` one that `fact_checks.create` refuses (#1265). `[fake:look-ticket-draft]` proposes a ticket and
    `[fake:look-own-action=<action>:<note>]` an own action (#1276)."""
    prompt = req.prompt
    run = re.search(r"^Run: (\d+/\d+)$", prompt, re.MULTILINE)
    step = re.search(r"step `(\d+/\d+/[^`]+)`", prompt)
    note = re.search(r"^- `([^`]+)`:", prompt, re.MULTILINE)
    if run is not None:
        evidence = [{"type": "run", "ref": run.group(1), "fact": "the run finished"}]
        if "[fake:look-missing-step]" in prompt:
            evidence.append({"type": "step", "ref": f"{run.group(1)}/99-nothing", "fact": "a step that is not there"})
        elif step is not None:
            evidence.append({"type": "step", "ref": step.group(1), "fact": "the first step"})
        kind = "R1"
    else:
        evidence = [{"type": "note", "ref": note.group(1) if note else "no-note", "fact": "the note was delivered"}]
        kind = "B3"
    fact_check: dict[str, Any] | None = None
    if "[fake:look-fact-check]" in prompt:
        fact_check = {
            "script": "git grep -q alpha -- fact.txt", "expect_exit": 0, "expect_contains": "", "timeout_s": 20,
            "files": ["fact.txt"], "proves": "The file fact.txt still says alpha.",
        }
    elif "[fake:look-bad-fact-check]" in prompt:  # `fact_checks.create` refuses it: the card stays
        fact_check = {"script": "true", "timeout_s": 600, "proves": "A timeout that is too long."}
    proposal: dict[str, Any] = {"proposal_kind": "none", "proposal_text": ""}
    if "[fake:look-ticket-draft]" in prompt:  # #1276: a look that proposes a ticket
        proposal = {"proposal_kind": "ticket_draft", "proposal_text": "Fix the rework in this run\n\nProblem: part of the run was done again.\n\nDone when: it is not."}
    own = re.search(r"\[fake:look-own-action=(\S+?):([^\]\s]+)\]", prompt)
    if own is not None:  # an own action: `<action>:<note id>`; an unknown action or note is stored as a ticket_draft
        proposal = {"proposal_kind": "own_action", "proposal_text": "Queue the note for a rewrite.", "own_action": own.group(1), "own_action_note": own.group(2)}
    return {
        **proposal,
        "fact_check": fact_check,
        "what_happened": "Fake look: the run passed and cost more than it needed to.",
        "title": "Did this run pass?" if "[fake:look-bad-title]" not in prompt else "This is not a question",
        "claim": "Fake claim: part of the run was done again.", "kind": kind, "evidence": evidence,
        "trade": "Fake trade: a look costs a little.",
        "ugly": "Fake ugly line: the rework may have been needed.",
        **_fake_plain(prompt),
    }


def _fake_plain(prompt: str) -> dict[str, str]:
    """#1281: the look's three plain texts. `[fake:look-no-plain]` leaves them out, `[fake:look-long-plain]` writes one too long:
    the card is made either way."""
    if "[fake:look-no-plain]" in prompt:
        return {}
    risk = "Fake risk: the rework may have been needed. This is one run." if "[fake:look-long-plain]" not in prompt else "x" * 400
    return {
        "summary": "Fake summary: part of the run was done again. Check whether that was needed.",
        "gain": "Fake gain: tickets like it may cost less.",
        "risk": risk,
    }


def _inspector_default(req: AgentRequest) -> dict[str, Any]:
    """Issue #828, the umbrella inspector. The map call writes a map of the `### #N title` lines of its prompt. A wake-up
    answers no note, except for each `[fake:inspector-note=<sibling>]` (or `=<sibling>:<path>`) marker in the evidence: one
    note naming that path, or the first file the sibling's plan lists in the prompt."""
    prompt = req.prompt
    out: dict[str, Any] = {"analysis": "Fake analysis.", "journal": "Fake: looked at the events.", "map_md": "", "notes": [], "actions": [], "not_acted": []}
    if prompt.startswith("Write the cross-ticket map"):
        subs = re.findall(r"^### #(\d+) (.*)$", prompt, re.MULTILINE)
        out["map_md"] = "# Map\n\n" + "\n".join(f"- #{n} {t}" for n, t in subs) + "\n"
        out["journal"] = f"Fake: read {len(subs)} sub-tickets."
        return out
    for m in re.finditer(r"\[fake:inspector-note=(\d+)(?::([^\]\s]+))?\]", prompt):
        sibling, path = int(m.group(1)), m.group(2)
        if path is None:
            line = re.search(rf"^- #{sibling} planned files: (.+)$", prompt, re.MULTILINE)
            path = line.group(1).split(",")[0].strip() if line else ""
        src = re.findall(r"^### Event \d+: #(\d+) ", prompt[: m.start()], re.MULTILINE)  # the event the marker is in
        out["notes"].append({
            "sibling": sibling, "cause": f"fake change touches {path}", "source": int(src[-1]) if src else None,
            "what_changed": "Fake: a sibling changed a shared file.", "how_it_affects": f"It touches {path}, which this ticket plans to change.",
            "what_to_do": "Fake: rebase your plan on it.", "evidence": {"files": [path] if path else []},
        })
    for m in re.finditer(r"\[fake:inspector-(pause|replan)=(\d+)(?::([^\]\s]+))?\]", prompt):
        kind, sibling, path = m.group(1), int(m.group(2)), m.group(3)
        if path is None:
            line = re.search(rf"^- #{sibling} planned files: (.+)$", prompt, re.MULTILINE)
            path = line.group(1).split(",")[0].strip() if line else ""
        src = re.findall(r"^### Event \d+: #(\d+) ", prompt[: m.start()], re.MULTILINE)
        out["actions"].append({
            "kind": kind, "sibling": sibling, "source": int(src[-1]) if src else None, "cause": f"fake {kind}: {path} changed",
            "reason": f"Fake: a sibling changed {path}, which #{sibling} plans to build on.",
            "note": "Fake: plan again on the changed file.", "evidence": {"files": [path] if path else []},
        })
    if not out["notes"] and not out["actions"]:
        out["not_acted"] = [{"what": "the events", "why": "Fake: no evidence names a sibling."}]
    return out


def _regression_default(req: AgentRequest) -> dict[str, Any]:
    """#1215, the guess of the ticket that caused a bug: the `[fake:cause=<ticket>]` marker in the bug text, else the
    first candidate listed (`- ticket #N: ...`)."""
    marked = re.search(r"\[fake:cause=(\d+)\]", req.prompt)
    first = re.search(r"^- ticket #(\d+):", req.prompt, re.MULTILINE)
    ticket = int(marked.group(1)) if marked else int(first.group(1)) if first else 0
    return {"ticket": ticket, "why": f"Fake: the bug names code that #{ticket} changed."}


def _triager_default(req: AgentRequest) -> dict[str, Any]:
    """The triage suggestion (docs/triage.md): the board of a `[fake:board=<id>]` marker in the ticket, else the first
    board listed (`- <id>: ...`), sure of itself. Failures and unsure answers are scripted (`structured:`, `limit:`)."""
    marked = re.search(r"\[fake:board=([\w-]+)\]", req.prompt)
    first = re.search(r"^- ([\w-]+):", req.prompt, re.MULTILINE)
    board = marked.group(1) if marked else first.group(1) if first else ""
    return {"board": board, "reason": f"Fake: the ticket fits {board}.", "confidence": 0.9, "runner_ups": []}


def _skill_turn(req: AgentRequest, structured: dict[str, Any] | None) -> dict[str, Any] | None:
    """A skill turn (`Skill` among the tools): the reply names the skill, and `[fake:questions]` adds question cards."""
    if "Skill" not in req.tools or structured is None or "questions" not in (req.output_schema or {}).get("properties", {}):
        return structured
    out = dict(structured)
    m = re.search(r"[Tt]he `([\w-]+)` skill", req.prompt)
    out["reply"] = f"[skill {m.group(1) if m else '?'}] {out.get('reply', '')}".strip()
    if "[fake:questions]" in req.prompt:
        out["questions"] = [{"id": "q1", "question": "Which scope?", "options": [{"id": "a", "label": "Small"}, {"id": "b", "label": "Large"}]}]
    return out


def _tldr_turn(req: AgentRequest, structured: dict[str, Any] | None) -> dict[str, Any] | None:
    """While TL;DR mode is on (its marker is in the prompt), a chat reply ends with a fake summary."""
    if structured is None or "TL;DR mode is on." not in req.prompt or not isinstance(structured.get("reply"), str):
        return structured
    return {**structured, "reply": f"{structured['reply']}\n\n**TL;DR** Fake summary of the conversation."}


_CHECK_ID_RE = re.compile(r"^(\d+)\. \*\*blocking\*\*(.*)$", re.MULTILINE)


def _spec_verdict(prompt: str, base: VerdictOutput) -> VerdictOutput:
    """The fake Spec review: one `met` row per requirement (or acceptance bullet) of the ticket in the prompt;
    `[fake:spec-missing]` makes the first one `missing`, with a blocking finding."""
    from .spec_review import spec_items

    items = spec_items(prompt)
    rows = [SpecRow(requirement=key, verdict="met", evidence=["README.md:1"], why="Done in the change.") for key, _ in items]
    # #1161: `[fake:spec-omit:R3]` leaves R3 out of the first table (the second ask, `## Missing rows`, has it);
    # `[fake:spec-omit-always:R3]` leaves it out every time
    omit = re.findall(r"\[fake:spec-omit:([^\]\s]+)\]", prompt) if "## Missing rows" not in prompt else []
    omit += re.findall(r"\[fake:spec-omit-always:([^\]\s]+)\]", prompt)
    if omit:
        rows = [row for row in rows if row.requirement not in omit]
    if rows and "[fake:spec-missing]" in prompt:
        rows[0] = SpecRow(requirement=rows[0].requirement, verdict="missing", why="Nothing in the change does this.")
        return base.model_copy(update={
            "verdict": "request_changes", "summary": "A requirement is missing.", "spec": rows,
            "findings": [Finding(severity="blocking", summary=f"[{rows[0].requirement}] Not met. Nothing in the change does this.")],
        })
    if "[fake:layout-mismatch]" in prompt:  # #1061: the plan's layout differs from the design's shots
        return base.model_copy(update={
            "verdict": "request_changes", "summary": "The plan's layout differs from the shots.", "spec": rows,
            "findings": [Finding(severity="blocking", summary="[Layout] The plan puts the screen in a modal; the shots show a full-window surface.")],
        })
    return base.model_copy(update={"spec": rows, "summary": f"{len(rows)} of {len(rows)} requirements are met."})


def _checker_default(req: AgentRequest) -> _Base:
    """A "Check findings" step: `confirmed` for every id. Markers in the prompt (a finding's text) change that:
    `[fake:check:not_confirmed]`, `[fake:check:unclear]` (all ids), `[fake:check:fail]` (the step fails)."""
    if "[fake:check:fail]" in req.prompt:
        return _Base(text="", error="Fake checker failure")
    status = (
        "not_confirmed" if "[fake:check:not_confirmed]" in req.prompt
        else "unclear" if "[fake:check:unclear]" in req.prompt else "confirmed"
    )
    reasons = {
        "confirmed": "The code has the problem.", "unclear": "Could not tell from the code.",
        "not_confirmed": "The code does not have this problem: the guard is already there.",
    }
    answers = [
        {"id": int(m.group(1)), "status": status, "reason": reasons[status], "looked_at": ["README.md"]}
        for m in _CHECK_ID_RE.finditer(req.prompt)
    ]
    return _Base(
        text="", structured={"answers": answers},
        tool_calls=[{"tool": "Read", "input": {"file_path": "README.md"}, "output": "# Project\n"}],
    )


def _repairer_default(req: AgentRequest) -> _Base:
    m = _REPAIR_RE.search(req.prompt)
    if m:
        out = RepairOutput(
            diagnosis_md=f"The check command is wrong, so the check could not run in this environment; the command `{m.group(1).strip()}` works instead.", cause="check_script",
            fix="check_command", command=m.group(1).strip(), verified=True,
        )
    else:
        out = RepairOutput(diagnosis_md="Could not find a fix for this environment problem after trying the usual suspects.", cause="unknown", fix="none")
    return _Base(
        text="", structured=out.model_dump(mode="json"),
        tool_calls=[{"tool": "Bash", "input": {"command": "which python3"}, "output": "/usr/bin/python3"}],
    )


_RAW_RE = re.compile(r"^### RAW (\S+)\nkind: \S+\ntitle: (.*)$", re.MULTILINE)
_LIB_REPO_RE = re.compile(r"^Repo: (\S+/\S+)$", re.MULTILINE)


def _librarian_default(req: AgentRequest) -> _Base:
    """Compile each raw entry of the brief into one note, then rewrite the hub (above the generated marker) and the repo's log.md in `req.cwd`."""
    m = _LIB_REPO_RE.search(req.prompt)
    repo = m.group(1) if m else "fake/repo"
    if "## Notes to re-check" in req.prompt:  # the re-check pass: `RECHECK:rewrite` / `RECHECK:retire` / `RECHECK:unsure` in a note's text
        lines = []
        for nid in re.findall(r"^### NOTE (\S+)$", req.prompt, flags=re.MULTILINE):
            f = req.cwd / f"{nid}.md"
            text = f.read_text(encoding="utf-8") if f.is_file() else ""
            answer = (
                "rewrite" if "RECHECK:rewrite" in text else "retire" if "RECHECK:retire" in text
                else "unsure" if "RECHECK:unsure" in text else "confirmed"
            )
            if answer == "rewrite":
                f.write_text(text.replace("RECHECK:rewrite", "Rewritten by the fake re-check."), encoding="utf-8")
            lines.append(json.dumps({"note": nid, "answer": answer, "why": f"Fake re-check: {answer}."}))
        return _Base(text="\n".join(lines), tool_calls=[])
    if "## Notes without a kind" in req.prompt:  # the one-time pass: add `kind` to each listed note, nothing else
        paths = re.findall(r"^- (\S+\.md) - ", req.prompt, flags=re.MULTILINE)
        for rel in paths:
            f = req.cwd / rel
            text = f.read_text(encoding="utf-8")
            if text.startswith("---\n") and "\nkind:" not in text.split("\n---", 1)[0]:
                f.write_text("---\nkind: convention\n" + text[4:], encoding="utf-8")
        return _Base(text=f"Gave {len(paths)} notes a kind.", tool_calls=[])
    entries = _RAW_RE.findall(req.prompt)
    links: list[str] = []
    for raw_id, title in entries:
        stem = re.sub(r"[^a-z0-9]+", "-", raw_id.lower()).strip("-")
        note = req.cwd / "repos" / repo / "gotchas" / f"{stem}.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(
            f"---\ntype: gotcha\nkind: convention\nrepos: [{repo}]\nsources: [{raw_id}]\nverified: 2026-11-22\nupdated: 2026-11-22\n"
            f"team: false\n---\n\n# {title or stem}\n\nFake librarian note compiled from {raw_id}.\n\nBack to [[_hub]].\n",
            encoding="utf-8",
        )
        links.append(stem)
    hub = req.cwd / "repos" / repo / "_hub.md"
    hub.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(f"- [[{s}]]" for s in links)
    prev = hub.read_text(encoding="utf-8") if hub.exists() else ""
    hand_prev, generated = split_generated(prev)  # the generated list below the marker is code's: keep it as it is
    old = "\n".join(ln for ln in hand_prev.splitlines() if ln.startswith("- [["))
    hub.write_text(
        f"---\ntype: hub\nrepos: [{repo}]\nsources: []\nupdated: 2026-11-22\nteam: false\n---\n\n# {repo} briefing\n\n"
        f"Fake briefing for {repo}.\n\n{(old + chr(10) if old else '')}{body}\n" + (("\n" + generated) if generated else ""),
        encoding="utf-8",
    )
    log = req.cwd / "repos" / repo / "log.md"
    log.write_text(
        (log.read_text(encoding="utf-8") if log.exists() else f"# Log of {repo}\n") + f"- {repo}: fake librarian: {len(entries)} entries\n",
        encoding="utf-8",
    )
    return _Base(text=f"Compiled {len(entries)} raw entries.", tool_calls=[{"tool": "Write", "input": {"file_path": str(hub)}, "output": ""}])


_RETRO_STEP_RE = re.compile(r"^- \[(\d{2,3}-[a-z0-9-]+)\]", re.MULTILINE)
_RETRO_SAME_RE = re.compile(r"\[fake:same-as:([\w-]+)\]")
_RETRO_CAND_RE = re.compile(r"^- (c-[0-9a-f]{8}): ", re.MULTILINE)


def _retro_default(req: AgentRequest) -> _Base:
    """`[fake:learn]`: a `failure` learning citing the first step of the run; `[fake:learn-observation]`: an
    `observation` (with `same_as` from `[fake:same-as:<id>]`, or the first open candidate of the brief when the prompt
    has `[fake:same-as:any]`); `[fake:learn-bad]`: evidence that does not exist."""
    drafts: list[RetroLearning] = []
    m = _RETRO_TITLE_RE.search(req.prompt)
    title = (m.group(1) if m else "the run")
    for marker in ("[fake:learn]", "[fake:learn-observation]", "[fake:learn-bad]"):
        title = title.replace(marker, "")
    title = title.strip() or "the run"
    step = _RETRO_STEP_RE.search(req.prompt)
    step_ref = step.group(1) if step else "ev:fake"
    body = "Fake learning: run the tests with the repo's own script."
    if "[fake:learn]" in req.prompt:
        drafts.append(RetroLearning(
            title=f"Learning from {title}"[:120], body_md=body, destination="memory", trigger="failure",
            kind="test-howto", evidence=[step_ref],
        ))
    if "[fake:learn-observation]" in req.prompt:
        same = _RETRO_SAME_RE.search(req.prompt)
        same_as = same.group(1) if same else None
        if same_as == "any":
            cand = _RETRO_CAND_RE.search(req.prompt)
            same_as = cand.group(1) if cand else None
        drafts.append(RetroLearning(
            title=f"Observation from {title}"[:120], body_md=body, destination="memory", trigger="observation",
            kind="convention", evidence=[step_ref], same_as=same_as,
        ))
    if "[fake:learn-bad]" in req.prompt:
        drafts.append(RetroLearning(
            title=f"Unfounded fact from {title}"[:120], body_md=body, destination="memory", trigger="failure",
            kind="convention", evidence=["nowhere/missing.py:99"],
        ))
    return _Base(text="", structured=RetroOutput(learnings=drafts).model_dump(mode="json"))


def _next_options(req: AgentRequest) -> list[str]:
    try:
        return list(req.output_schema["properties"]["next"]["enum"])  # type: ignore[index]
    except (KeyError, TypeError):
        return []


_DRAFT_TITLE_RE = re.compile(r"^Title: (.*)$", re.MULTILINE)


def _premortem_default(req: AgentRequest, title: str) -> dict[str, Any]:
    """The Premortem skill's turn: three risks with distinct signs. Markers: `[fake:bad-sign]` (an unknown sign until the
    prompt carries the retry note), `[fake:two-risks]` (too few risks until the retry note)."""
    retried = "Your last answer was invalid" in req.prompt
    risks = [
        {"risk": f"{title}: the change breaks an existing test", "why_here": "Fake evidence: tests/test_example.py",
         "likelihood": "medium", "sign": "check_failed:tests", "prevention": "Run the touched tests first."},
        {"risk": "The Planner needs a decision the ticket does not give", "why_here": "Fake evidence: the draft has no scope",
         "likelihood": "high", "sign": "planner_question", "prevention": "State the scope in the ticket."},
        {"risk": "A reviewer blocks on missing error handling", "why_here": "Fake evidence: an earlier run of this repo",
         "likelihood": "low", "sign": "review_blocking", "prevention": "Handle the error paths up front."},
    ]
    if "[fake:bad-sign]" in req.prompt and not retried:
        risks[0]["sign"] = "vibes"
    if "[fake:two-risks]" in req.prompt and not retried:
        risks = risks[:2]
    if "[fake:six-risks]" in req.prompt:
        risks = [dict(risks[i % 3], risk=f"Risk {i}") for i in range(6)]
    return {"reply": "Three risks. The Planner question is the likeliest.", "proposal": None, "board_ops": [], "risks": risks}


def _draft_chat_default(req: AgentRequest) -> dict[str, Any]:
    m = _DRAFT_TITLE_RE.search(req.prompt)
    title = (m.group(1).strip() if m else "") or "Untitled ticket"
    if title == "(empty)":
        title = "Untitled ticket"
    ops: list[dict[str, Any]] = []
    if "# Whiteboard" in req.prompt:
        ops = [
            {"kind": "rect", "id": "fake_a", "text": "Idea"},
            {"kind": "ellipse", "id": "fake_b", "text": "Result"},
            {"kind": "arrow", "from": "fake_a", "to": "fake_b"},
        ]
    if "`premortem` skill" in req.prompt:
        return _premortem_default(req, title)
    if "[fake:good]" in req.prompt:
        return {"reply": "This ticket looks complete. Nothing to change.", "proposal": None, "board_ops": ops}
    last_user = req.prompt.rsplit("Person:", 1)[-1] if "Person:" in req.prompt else ""
    if re.search(r"\bsplit\b", last_user, re.IGNORECASE):  # only when asked: the default answer has no split
        return {
            "board_ops": ops,
            "reply": "This is a big task with two differently scoped parts. I suggest splitting it.",
            "proposal": None,
            "split": [
                {"title": f"{title}: part one", "summary": "The first part.", "acceptance": ["Part one works"], "context": "", "blocked_by": []},
                {"title": f"{title}: part two", "summary": "The second part.", "acceptance": ["Part two works"], "context": "", "blocked_by": [0]},
            ],
        }
    if "The `ground-it` skill" in req.prompt or "started the `ground-it` skill" in req.prompt:
        em = re.search(r"\[fake:exists=([^\]\s]+)\]", req.prompt)
        path = em.group(1) if em else "server/src/mifal/skills.py"
        today = datetime.now(timezone.utc).date().isoformat()
        return {
            "board_ops": ops,
            "reply": f"Found that this already exists in {path}; narrowed the ask to what is missing.",
            "proposal": {
                "title": title,
                "summary": f"Fake grounded summary for: {title}.",
                "acceptance": ["A test checks the new behaviour", "The existing behaviour in the file above is unchanged",
                               "Out of scope: anything not named above"],
                "context": f"**Already exists**\n- `{path}`: the repo already does part of this ask.\n\n"
                           f"**Facts from the code ({today})**\n- `{path}` holds the code the change touches.",
            },
        }
    return {
        "board_ops": ops,
        "reply": "I tidied the title and added acceptance criteria. Please check them.",
        "proposal": {
            "title": f"{title} (reviewed)",
            "summary": f"Fake planner summary for: {title}.",
            "acceptance": ["The change works as described", "Tests cover the new behaviour"],
            "context": "",
        },
    }


_YAML_FENCE_RE = re.compile(r"```yaml\n(.*?)\n```", re.DOTALL)


def _workflow_chat_default(req: AgentRequest) -> dict[str, Any]:
    if "[fake:good]" in req.prompt:
        return {"reply": "This workflow looks fine. Nothing to change.", "proposal": None}
    m = _YAML_FENCE_RE.search(req.prompt)
    graph = yamlio.load(m.group(1)) if m else None
    if "[fake:bad]" in req.prompt and isinstance(graph, dict):  # a proposal with a dangling edge
        graph["edges"] = [*graph.get("edges", []), {"id": "e_bad", "source": "nope", "target": "nada", "outcome": "done"}]
    elif isinstance(graph, dict):
        for node in graph.get("nodes", []):
            if node.get("type") == "end":
                node["name"] = f"{node.get('name', 'Done')} (reviewed)"
                break
    return {"reply": "I renamed the End node. Apply it if you like.", "proposal": graph}


def _followups_chat_default(req: AgentRequest) -> dict[str, Any]:
    """The Follow-ups chat. The brief lists `#<id> | ...` lines, highest rank first: the top five become picks. Markers:
    `[fake:fixed]` (the last listed id is "already fixed"), `[fake:merge]` (the first two ids become one pick),
    `[fake:bad-ids]` (an extra pick for an id that is not in the brief)."""
    ids = [int(i) for i in re.findall(r"^#(\d+) \|", req.prompt, re.MULTILINE)]
    fixed: list[dict[str, Any]] = []
    if "[fake:fixed]" in req.prompt and ids:
        fixed = [{"id": ids.pop(), "summary": "Already handled", "reason": "The cited line was rewritten."}]
    groups = [[i] for i in ids[:5]]
    if "[fake:merge]" in req.prompt and len(groups) >= 2:
        groups = [[groups[0][0], groups[1][0]], *groups[2:]]
    if "[fake:bad-ids]" in req.prompt:
        groups.append([999_999])
    picks = [{
        "title": f"Fix follow-up {g[0]}", "why": "High impact for a small change.", "impact": "high", "effort": "S",
        "files": ["src/app.py"], "source_ids": g,
        "draft": {"summary": f"Fix the issue raised in follow-up {g[0]}.", "why": "It keeps coming up.",
                  "acceptance": ["The problem is gone", "A test covers it"], "files": ["src/app.py"]},
    } for g in groups]
    return {"reply": f"Here are my top {len(picks)}." if picks else "There is nothing to pick.", "picks": picks,
            "already_fixed": fixed, "questions": []}


def _sandbox_setup_default(req: AgentRequest) -> dict[str, Any]:
    """The sandbox setup wizard: drafts a local process sandbox that serves the repo with python's http.server. A
    `[fake:broken]` in the conversation drafts a start command that exits at once (the proof fails with its log)."""
    m = re.search(r"```json\n(.*?)\n```", req.prompt, re.DOTALL)
    try:
        draft = json.loads(m.group(1)) if m else {}
    except ValueError:
        draft = {}
    draft = dict(draft) if isinstance(draft, dict) else {}
    broken = "[fake:broken]" in req.prompt
    port = re.search(r"listens on (\d+)", req.prompt)
    command = "echo 'fake app cannot start: missing config' >&2; exit 3" if broken else "exec python3 -m http.server $PORT --bind 127.0.0.1"
    draft.update({
        "name": draft.get("name") or "local", "kind": draft.get("kind") or "local", "template": "process",
        "url": "http://127.0.0.1:{port}", "ready_timeout_s": 15, "sandbox_sh": "",
        "files": {"start.cmd": command + "\n"}, "env": draft.get("env") or ["DATABASE_URL"],
        "reasons": [
            {"key": "template", "text": "One web process and no compose file: the process template."},
            {"key": "start", "text": "README.md says the app is started with a single command."},
            {"key": "port", "text": f"The app listens on {port.group(1)}." if port else "mifal gives the app a free port in PORT."},
        ],
    })
    return {"reply": "I read the repo and drafted a local sandbox. Put DATABASE_URL in .env.", "draft": draft, "ready": True}


def _prod_setup_default(req: AgentRequest) -> dict[str, Any]:
    """The production setup wizard: a fixed list of needs. The first answer is the URL, the second ends the chat."""
    m = _YAML_FENCE_RE.search(req.prompt)
    settings = yamlio.load(m.group(1)) if m else None
    settings = dict(settings) if isinstance(settings, dict) else {}
    answers = re.findall(r"^Person: (.*)$", req.prompt, re.MULTILINE)
    if answers:
        url = re.search(r"https?://\S+", answers[0])
        settings["url"] = url.group(0) if url else settings.get("url") or "https://prod.example"
    if len(answers) >= 2:
        settings["admin_token_env"] = settings.get("admin_token_env") or "PROD_ADMIN_TOKEN"
    ready = len(answers) >= 2

    def status(n: int) -> str:
        return "answered" if len(answers) >= n else "needed"

    items = [
        {"key": "url", "label": "Production URL", "status": status(1),
         "why": "The Dockerfile exposes a web app; mifal checks it after a deploy.",
         "how_to": "Give the public https URL of the app."},
        {"key": "admin_token", "label": "Admin token variable", "status": status(2),
         "why": "The toggle API in the code needs an admin token.",
         "how_to": "Put the token in the repo's .env as PROD_ADMIN_TOKEN and tell me the variable name."},
        {"key": "deploy", "label": "deploy.sh", "status": "needed" if not ready else "answered",
         "why": "mifal deploys by running .mifal/prod/deploy.sh.",
         "how_to": "The wizard copies an example; edit its CONFIG block for your host."},
    ]
    if ready:
        reply = "That is everything I need. Review the summary and apply it."
    elif answers:
        reply = "Thanks. Next: which environment variable holds the admin token? Give the NAME, never the value."
    else:
        reply = "I explored the repo. What is the public URL of your production app?"
    return {"reply": reply, "items": items, "settings": settings, "ready": ready}


def _deployer_default(req: AgentRequest) -> dict[str, Any]:
    """The deployment-agent (`Task: <name>` in the prompt): a fixed answer per task; the first commit is the risky one."""
    m = re.search(r"^Task: (\w+)", req.prompt, re.MULTILINE)
    task = m.group(1) if m else "chat"
    shas = re.findall(r"^- commit ([0-9a-f]{40})", req.prompt, re.MULTILINE)
    out: dict[str, Any] = {"reply": f"Fake deployment agent: {task}."}
    if task == "summary":
        out.update(features=["Fake feature"], fixes=["Fake fix"])
    elif task == "risk":
        out["overall_risk"] = "high" if shas else "low"
        out["risky"] = [{"sha": shas[0], "why": "Fake: touches a critical path", "mitigation": "Fake: ship it behind a toggle",
                         "level": "high"}] if shas else []
    elif task == "rollback":
        out["rollback_gaps"] = ["Fake: no database backup is mentioned"]
    elif task == "monitor":
        out["monitor"] = ["Fake: error rate", "Fake: latency of the main endpoints"]
    return out


def _orchestrator_default(req: AgentRequest) -> dict[str, Any]:
    """The run chat. Markers in the conversation: `[fake:retry]`, `[fake:ticket]`, `[fake:delegate]` (one call, then
    the answer once the agent's answer is in the prompt), `[fake:calls]` (always calls, to test the round cap)."""
    prompt = req.prompt
    out: dict[str, Any] = {"reply": "", "calls": [], "actions": []}
    m = re.search(r"^Run: .*?status: (\w+)", prompt, re.MULTILINE)
    status = m.group(1) if m else "unknown"
    answered = "Answers from the agents you called" in prompt
    if "[fake:calls]" in prompt:
        out["reply"] = "Still looking."
        out["calls"] = [{"agent": "researcher", "question": "Why did it fail?"}]
    elif "[fake:delegate]" in prompt and not answered:
        out["reply"] = "Let me ask the researcher."
        out["calls"] = [{"agent": "researcher", "question": "What does the failing code do?"}]
    elif "[fake:delegate]" in prompt:
        out["reply"] = "The researcher says: " + prompt.split("# Answers from the agents you called", 1)[1].strip()[:300]
    elif "[fake:badagent]" in prompt:
        out["reply"] = "Asking someone."
        out["calls"] = [{"agent": "coder", "question": "Fix it"}]
    else:
        out["reply"] = f"This run is {status}."
    if "[fake:retry]" in prompt:
        out["reply"] += " I propose to retry it."
        out["actions"].append({"type": "retry", "mode": "resume"})
    if "[fake:act]" in prompt:  # the Discuss chat of a manager item: one valid action, one unknown, one with bad params
        out["reply"] += " I propose to resume it."
        out["actions"] += [
            {"type": "manager_action", "action": "resume", "params": {}, "label": "Resume the run"},
            {"type": "manager_action", "action": "no_such_action", "params": {}, "label": "Nonsense"},
            {"type": "manager_action", "action": "send_back", "params": {"note": 5}, "label": "Send back"},
        ]
    if "[fake:ticket]" in prompt:
        out["reply"] += " I propose a research ticket."
        out["actions"].append({"type": "open_ticket", "title": "Why does this keep failing", "body": "Please investigate."})
    return out


_ASK_RE = re.compile(r"Ask at most (\d+) questions")


def _grill_questions_default(req: AgentRequest) -> dict[str, Any]:
    m = _ASK_RE.search(req.prompt)
    n = int(m.group(1)) if m else 3
    feature = "# Feature to design" in req.prompt
    return {"questions": [
        {"id": f"fq{i}", "text": f"Fake question {i}: " + ("which screen states matter?" if feature else "what should happen here?"), "why": "It closes a gap.",
         "options": [{"id": "a", "label": "Keep it simple"}, {"id": "b", "label": "Handle every edge case"}],
         "recommended": {"option": 1, "why": "Smallest thing that works."}, "runner_up": {"option": 2, "why": "Safer, but slower to build."}}
        for i in range(1, n + 1)
    ], "done": "# Earlier rounds" in req.prompt}


_SKILL_NAME_RE = re.compile(r"^Skill name: (.+)$", re.M)


def _skill_summary_default(req: AgentRequest) -> dict[str, Any]:
    m = _SKILL_NAME_RE.search(req.prompt)
    name = m.group(1).strip() if m else "skill"
    return {
        "purpose": f"Fake summary of the {name} skill.", "when_to_use": f"When you need {name}.",
        "does": ["reads the repo"], "risks": [], "label": name[:20], "icon": "sparkles",
    }


def _idea_fake(req: AgentRequest) -> _Base:
    """The scripted answers of the idea tools (#1145). `[fake:fail]` anywhere in the prompt makes the call fail."""
    if "[fake:fail]" in req.prompt:
        return _Base(text="", error="Fake idea tool failure")
    if req.ticket == "idea-grill-finish":
        return _Base(text="", structured={
            "brief": "## Problem\nPeople lose their place.\n\n## Who it is for\nOwners of the repo.\n\n## Shape of a solution\nA small panel.\n\n"
                     "## Scope\nNo offline editing.\n\n## Open questions\nWho may edit?\n\n## Risks\nNone known.",
            "changes": ["Scope: no offline editing", "Open questions: who may edit"], "summary": "You chose the simple path.",
        })
    if req.ticket == "idea-review":
        ticket = re.search(r"^- #(\d+) ", req.prompt, re.M)
        other = re.search(r"^- idea (\d+): ", req.prompt, re.M)
        findings: list[dict[str, Any]] = [
            {"kind": "code", "title": "The code already has a list view", "body": "Reuse it instead of a new screen."},
            {"kind": "missing", "title": "No way to measure success", "body": "Say what number should move."},
        ]
        if ticket:
            findings.insert(0, {"kind": "overlap", "title": f"Overlaps ticket #{ticket.group(1)}", "body": "Same area.",
                                "target_kind": "ticket", "target_ref": ticket.group(1)})
        if other:
            findings.insert(0, {"kind": "overlap", "title": f"Overlaps idea {other.group(1)}", "body": "Looks like a duplicate.",
                                "target_kind": "idea", "target_ref": other.group(1)})
        findings.append({"kind": "overlap", "title": "Overlaps a ticket that does not exist", "body": "x", "target_kind": "ticket", "target_ref": "99999"})
        return _Base(text="", structured={
            "value": {"level": "high", "why": "Many people ask for it."}, "effort": {"level": "medium", "why": "One screen and an API."},
            "risk": {"level": "low", "why": "Nothing it can break."}, "findings": findings,
        })
    if req.ticket == "idea-chat":
        msg = req.prompt.rsplit("# New message from the owner", 1)[-1].lower()
        out: dict[str, Any] = {"reply": "Here is my take: keep it small."}
        if "rewrite" in msg or "propose" in msg:
            out["reply"] = "I propose a sharper Problem section."
            out["proposal"] = {"section": "Problem", "after": "Owners lose track of what to do next."}
        return _Base(text="", structured=out)
    ids = [int(x) for x in re.findall(r"^## idea (\d+):", req.prompt, re.M)][:2]  # idea-ask
    return _Base(text="", structured={"answer": f"{len(ids)} ideas look related.", "idea_ids": ids})


def _tip_postmortem_fake(req: AgentRequest) -> _Base:
    """A post-mortem built from the runs in the prompt: one pattern from the first three runs that share a wrong verdict
    (when there are three), and one rule for it. `[fake:fail]` anywhere in the prompt makes the call fail."""
    if "[fake:fail]" in req.prompt:
        return _Base(text="", error="Fake post-mortem failure")
    by_verdict: dict[str, list[str]] = {}
    for ref, verdict in re.findall(r'"ref": "([^"]+)",(?:.|\n)*?"verdict": "([a-z_]+)"', req.prompt):
        by_verdict.setdefault(verdict, []).append(ref)
    patterns: list[dict[str, Any]] = []
    rules: list[dict[str, Any]] = []
    for verdict in ("too_low", "too_high"):
        refs = by_verdict.get(verdict, [])
        if len(refs) >= 3:
            patterns.append({"text": f"Fake pattern: tips that were {verdict.replace('_', ' ')}", "verdict": verdict, "tickets": refs[:3]})
            rules.append({"text": "Fake rule: look at the number of files before the tip.", "pattern_index": len(patterns) - 1,
                          "wrong_tickets": refs[:3], "right_tickets": by_verdict.get("right", [])[:1]})
    return _Base(text="", structured={"patterns": patterns, "rules": rules, "next": "longer"})


def _grill_finish_default(req: AgentRequest) -> dict[str, Any]:
    out: dict[str, Any] = {"summary": "You chose to keep things simple.", "suggestions": ["Add a test for the edge case", "State the expected behaviour"]}
    m = _DRAFT_TITLE_RE.search(req.prompt)
    if "# Feature to design" in req.prompt:
        t = re.search(r"^Title: (.+)$", req.prompt, re.M)
        out["brief"] = {
            "title": t.group(1).strip() if t else "Feature", "goals": ["Fake goal"], "users": ["Fake user"],
            "screens": [{"name": "Main screen", "purpose": "Shows the list", "states": ["Empty", "Loading", "Error"]}],
            "data_shown": ["Name", "Status"], "constraints": ["Works on mobile"], "out_of_scope": ["Admin tools"],
            "open_questions": ["Who may edit?"], "has_ui": "[fake:no-ui]" not in req.prompt,
        }
    elif m:  # a ticket
        title = m.group(1).strip()
        title = "Untitled ticket" if title in ("", "(empty)") else title
        out["proposal_draft"] = {"title": f"{title} (grilled)", "summary": "Fake summary after the grill.",
                                 "acceptance": ["The agreed behaviour works", "Tests cover the edge case"], "context": ""}
    else:  # a workflow: rename the End node like the workflow chat does
        out["proposal_graph"] = _workflow_chat_default(req)["proposal"]
    return out


def _slug(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower())[:6]) or "change"


_CONTRACT_BLOCK_RE = re.compile(r"`(docs/api/[^`\n]+\.yaml)`:\n\n```yaml\n(.*?)\n```", re.DOTALL)


def _contract_edits(prompt: str) -> list[dict[str, Any]]:
    """Issue #624: the fake Coder commits the contract fragments its brief shows (`## API contract`)."""
    return [{"path": path, "content": body + "\n"} for path, body in _CONTRACT_BLOCK_RE.findall(prompt)]


def fake_contracts(prompt: str) -> list[dict[str, Any]]:
    """Issue #624: the fragments the fake Planner writes. `[fake:contract]`: OpenAPI for `GET /fake/items` with an
    example; `[fake:contract-sse]` adds an AsyncAPI SSE channel `/fake/stream`; `[fake:contract-breaking]` redefines
    `GET /api/repos` without a field of its response and removes `DELETE /api/repos/{repo}`."""
    out: list[dict[str, Any]] = []
    if "[fake:contract-breaking]" in prompt:
        doc = {
            "openapi": "3.1.0", "info": {"title": "Fake breaking change", "version": "1"},
            "x-mifal-removes": ["DELETE /api/repos/{repo}"],
            "paths": {"/api/repos": {"get": {"responses": {"200": {"description": "ok", "content": {"application/json": {
                "schema": {"type": "array", "items": {"type": "object"}}, "example": []}}}}}}},
        }
        out.append({"format": "openapi", "slug": "breaking", "content": yaml.safe_dump(doc), "breaking": ["removes DELETE /api/repos/{repo}"]})
    if "[fake:contract]" in prompt:
        doc = {
            "openapi": "3.1.0", "info": {"title": "Fake items", "version": "1"},
            "paths": {"/fake/items": {"get": {"responses": {"200": {"description": "the items", "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Items"}, "example": {"items": [{"id": 1, "name": "one"}]}}}}}}}},
            "components": {"schemas": {"Items": {"type": "object", "required": ["items"], "properties": {"items": {
                "type": "array", "items": {"type": "object", "required": ["id", "name"], "properties": {
                    "id": {"type": "integer"}, "name": {"type": "string"}}}}}}}},
        }
        out.append({"format": "openapi", "slug": "fake-items", "content": yaml.safe_dump(doc), "breaking": []})
    if "[fake:contract-sse]" in prompt:
        doc = {
            "asyncapi": "3.0.0", "info": {"title": "Fake stream", "version": "1"},
            "channels": {"fakeStream": {"address": "/fake/stream", "messages": {"tick": {"$ref": "#/components/messages/tick"}}}},
            "components": {"messages": {"tick": {"payload": {
                "type": "object", "required": ["n"], "properties": {"n": {"type": "integer"}}},
                "examples": [{"payload": {"n": 1}}]}}},
        }
        out.append({"format": "asyncapi", "slug": "fake-stream", "content": yaml.safe_dump(doc), "breaking": []})
    return out


def _shaped(qid: str, question: str, options: list[tuple[str, str, str, str]], rec: str, **parts: Any) -> dict[str, Any]:
    """A question in the shape of issue #1474; `options` are (id, label, you_get, catch)."""
    out: dict[str, Any] = {
        "id": qid, "where_we_are": parts.pop("where", "A fake ticket is being planned."),
        "what": parts.pop("what", "The plan has an open point and needs an answer before the Coder starts."),
        "why_matters": parts.pop("why", "A bad choice here means the work is done twice."),
        "question": question,
        "options": [{"id": i, "label": label, "you_get": get, "catch": catch} for i, label, get, catch in options],
        "recommended": rec, "recommended_why": parts.pop("rec_why", "it is the smallest change."),
        "reversible": parts.pop("reversible", True), "change_note": parts.pop("note", "it only affects this ticket."),
    }
    return out


def _four_answers(qid: str = "q1") -> dict[str, Any]:
    """The example of the ticket: four answers, each with what you get and the catch."""
    return _shaped(
        qid, "What should count when a side runs out of turns?",
        [
            ("count", "Count it as a result", "an honest test that shows when the limit is too low.", "one unlucky run counts against that side."),
            ("retry", "Try once more, then count it", "less bad luck in the result.", "it costs more and takes longer."),
            ("leave", "Leave the ticket out, as today", "only finished plans are compared.", "a limit that is too low looks better than it is."),
            ("stop", "Stop the whole test", "no money spent on a doubtful result.", "you learn nothing from this test."),
        ], "count",
        where="The Lab gets a new test that gives the Planner fewer turns, to see if it still plans well.",
        what="Sometimes a side runs out of turns before its plan is finished. Today that counts as a technical error, and the ticket is left out.",
        why="Those are the tickets where the low limit hurts. Without them a bad limit can look good.",
        rec_why="running out of turns is what this test should find.", note="it only affects new tests.",
    )


def _planner_default(req: AgentRequest, title: str) -> _Base:
    plan = (
        f"## Goal\n\nDeliver: {title}.\n\n## Approach\n\nMake the smallest change that satisfies the "
        "issue, following existing conventions. Keep the diff focused and avoid unrelated edits.\n\n## Steps\n\n1. Locate the code the issue touches.\n"
        "2. Implement the change.\n3. Add or update tests.\n\n## Tests\n\nRun the project's test "
        "suite.\n\n## Open questions\n\nNone.\n"
    )
    calls = [
        {"tool": "Glob", "input": {"pattern": "**/*"}, "output": "README.md\nsrc/"},
        {"tool": "Read", "input": {"file_path": "README.md"}, "output": "# Project\n"},
    ]
    if req.ticket in ("idea-grill-finish", "idea-review", "idea-chat", "idea-ask"):
        return _idea_fake(req)
    if req.ticket == "tip-postmortem":  # the post-mortem of the Planner's tips (tip_postmortem.py)
        return _tip_postmortem_fake(req)
    if req.ticket == "grill-questions":
        return _Base(text="", structured=_grill_questions_default(req))
    if req.ticket == "skill-summary":
        if "[fake:fail]" in req.prompt:
            return _Base(text="", error="Fake skill summary failure")
        return _Base(text="", structured=_skill_summary_default(req))
    if req.ticket == "grill-finish":
        return _Base(text="", structured=_grill_finish_default(req))
    if req.ticket == "prod-setup":  # the production setup wizard
        if "[fake:fail]" in req.prompt:
            return _Base(text="", error="Fake prod setup failure")
        return _Base(text="", structured=_prod_setup_default(req))
    if req.ticket == "sandbox-setup":  # the sandbox setup wizard
        if "[fake:fail]" in req.prompt:
            return _Base(text="", error="Fake sandbox setup failure")
        return _Base(text="", structured=_sandbox_setup_default(req))
    if req.ticket == "workflow-chat":  # the workflow editor's chat
        return _Base(text="", structured=_workflow_chat_default(req))
    if req.ticket == "brain-ask":  # the brain map's "Ask about this note"
        question = req.prompt.rsplit("# Question", 1)[-1]  # the note text is data: only the question holds markers
        if "[fake:fail]" in question:
            return _Base(text="", error="Fake brain ask failure")
        out: dict[str, Any] = {"reply": "The note still matches the code it cites. Nothing has changed since it was confirmed."}
        if "[fake:fix]" in question:
            out = {
                "reply": "The note is out of date: it should say to run `uv sync --locked`.",
                "proposal": {"body_md": "# Updated note\n\nRun `uv sync --locked` before the tests.", "why": "The lockfile must not drift."},
            }
        return _Base(text="", structured=out)
    if req.ticket == "followups-chat":  # the Follow-ups page's chat
        return _Base(text="", structured=_followups_chat_default(req))
    if "proposal" in (req.output_schema or {}).get("properties", {}):  # the board's "New ticket" chat
        return _Base(text="", structured=_draft_chat_default(req))
    props = (req.output_schema or {}).get("properties", {})
    if "questions" in props and "plan_md" not in props:  # #1474: the one repair of the questions: nothing better to offer
        return _Base(text="", structured={"questions": []})
    if not props.get("plan_md"):
        return _Base(text=plan, tool_calls=calls)
    m = _RISK_RE.search(req.prompt)
    level = m.group(1) if m else "low"
    note = {"low": "Small, local change.", "medium": "Touches shared code.", "high": "Large blast radius."}[level]
    out: dict[str, Any] = {"risk": {"level": level, "note": note}, "next": "code"}
    tip = re.search(r"\[fake:tip:(sonnet|opus):(low|medium|high|xhigh|max)\]", req.prompt)
    if tip:  # issue #827: the Planner's model and effort advice
        out["coder_tip"] = {"model": tip.group(1), "effort": tip.group(2), "why": "Fake: scripted tip."}
    out["decisions"] = [  # issue #621: one or two decisions, so the engine and e2e tests see them
        {
            "id": "d1", "title": "Keep the change inside the existing module", "choice": "Extend the module in place",
            "alternatives": ["Add a new module"], "reason": "Smallest diff that satisfies the issue.",
            "risk": "low", "reversible": True, "kind": "technical",
            "ask": _shaped("d1", "Where should the change live?", [
                ("o1", "Extend the module in place", "the smallest diff.", "the module grows."),
                ("o2", "Add a new module", "a clean place for the new code.", "more files to read and keep."),
            ], "o1"),
        },
        {
            "id": "d2", "title": "Behaviour when the input is empty", "choice": "Show an empty state, no error",
            "alternatives": ["Return an error", "Hide the section"], "reason": "The ticket does not say; this is the least surprising.",
            "risk": "high" if "[fake:decisions-high]" in req.prompt else "medium", "reversible": "[fake:decisions-high]" not in req.prompt,
            "kind": "product",
            "ask": _shaped("d2", "What should the page show when the input is empty?", [
                ("o1", "An empty state, no error", "a calm page that says nothing is there yet.", "a mistake in the input is not pointed out."),
                ("o2", "An error", "a clear sign that the input is wrong.", "an empty input is not always wrong."),
                ("o3", "Hide the section", "a page without a gap.", "nobody learns that the section exists."),
            ], "o1", reversible="[fake:decisions-high]" not in req.prompt),
        },
    ]
    if "[fake:contract" in req.prompt:
        out["contracts"] = fake_contracts(req.prompt)
    retried = "previous structured output was invalid" in req.prompt
    if "[fake:stub]" in req.prompt or ("[fake:stub-once]" in req.prompt and not retried):
        out["plan_md"] = "placeholder"  # stub modes (tests): a placeholder instead of a plan
        return _Base(text="placeholder", structured=out, tool_calls=calls)
    if "[fake:toggle]" in req.prompt:
        out["toggle"] = {"name": f"fake-{req.ticket}-{_slug(title)}", "reason": "New user-facing behaviour."}
    if "[fake:migration]" in req.prompt:
        out.update(migration=True, migration_reason="Adds a column.")
    old_style = "[fake:plan-md]" in req.prompt  # old runs: the plan travels in the structured `plan_md`
    options = _next_options(req)
    if "[fake:research]" in req.prompt and "research" in options and "Research findings" not in req.prompt:
        out.update(
            next="research", plan=plan.replace("None.", "Needs research."),
            research_questions=[f"Fake research question {n} for {title}?" for n in (1, 2, 3)],
        )
    elif "[fake:deep]" in req.prompt and "deep" in options:
        out.update(next="deep", plan=plan.replace("None.", "Needs a deep investigation."))
    elif "[fake:ask-options]" in req.prompt and "ask" in options and "Answer:" not in req.prompt:  # issue #622
        out.update(
            next="ask", plan=plan.replace("None.", "Needs answers."),
            questions=[_shaped("q1", f"Which transport for {title}?", [
                ("sse", "SSE", "a one-way stream that is simple to run.", "the page cannot send on the same line."),
                ("ws", "WebSocket", "a two-way line.", "more to run and to keep alive."),
            ], "sse", rec_why="the page only listens.")],
        )
    elif "[fake:ask-four]" in req.prompt and "ask" in options and "Answer:" not in req.prompt:  # #1474: four answers
        out.update(next="ask", plan=plan.replace("None.", "Needs answers."), questions=[_four_answers()])
    elif "[fake:ask]" in req.prompt and "ask" in options and "Answer:" not in req.prompt:
        out.update(
            next="ask", plan=plan.replace("None.", "Needs answers."),
            questions=[f"Fake question {n} about {title}?" for n in (1, 2)],
        )
    if out["next"] == "ask":  # a Planner with questions of its own writes none in its decisions (#1474)
        for d in out["decisions"]:
            d.pop("ask", None)
    files = re.search(r"\[fake:files=([^\]]+)\]", req.prompt)  # issue #828: the paths the plan expects to change
    if files:
        out["files"] = [f.strip() for f in files.group(1).split(",") if f.strip()]
    plan = out.pop("plan", plan)
    if "<!-- mifal:design" in req.prompt and "[fake:layout-none]" not in req.prompt:  # #1061
        if "[fake:layout-modal]" in req.prompt:
            layout = "Desktop: a list plus a side verdict panel inside a wider modal. 360: the same list in a modal."
            out["decisions"] = [*out["decisions"], {
                "id": "d3", "title": "Layout differs from the shots", "choice": "A modal instead of a full-window surface",
                "alternatives": ["Build the full-window surface the shots show"],
                "reason": "The layout differs from the design's shots; a person should approve it.",
                "risk": "high", "reversible": False, "kind": "product",
            }]
        else:
            layout = "Desktop: one column per folder level on a full-window surface. 360: a single column."
        plan = plan.replace("## Tests", f"## Layout\n\n{layout}\n\n## Tests", 1)
    if old_style:
        out["plan_md"] = plan
    else:  # the plan goes to plan.md in the step folder; only the small fields are structured
        calls = [*calls, {"tool": "Write", "input": {"file_path": str(req.step_dir / "plan.md")}, "output": "ok"}]
        return _Base(text=plan, structured=out, tool_calls=calls, plan_file=plan)
    return _Base(text=plan, structured=out, tool_calls=calls)


def _explorer_output(cwd: Path) -> ExplorerOutput:
    commands: dict[str, DetectedCommand] = {}
    stack: list[str] = []
    pkg = cwd / "package.json"
    if pkg.is_file():
        stack.append("Node.js")
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError):
            scripts = {}
        for key in ("test", "lint", "typecheck", "build"):
            if isinstance(scripts, dict) and key in scripts:
                commands[key] = DetectedCommand(
                    command="npm test" if key == "test" else f"npm run {key}", confidence="high"
                )
    if (cwd / "pyproject.toml").is_file():
        stack.append("Python")
        commands.setdefault("test", DetectedCommand(command="pytest -q", confidence="medium"))
        commands.setdefault("lint", DetectedCommand(command="ruff check .", confidence="low"))
    name = cwd.name
    install = DetectedCommand(command="echo fake-install", confidence="low", note="fake runner") if stack else None
    env: list[EnvVarNote] = []
    example = cwd / ".env.example"
    if example.is_file():
        for line in example.read_text(encoding="utf-8", errors="replace").splitlines():
            key = line.split("=", 1)[0].strip().removeprefix("export ").strip()
            if "=" in line and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", key):
                env.append(EnvVarNote(name=key, purpose="from .env.example", required_for=["test"]))
    return ExplorerOutput(
        install=install, env=env[:20], setup_files=[f for f in ("package.json", "pyproject.toml") if (cwd / f).is_file()],
        summary_md=f"# {name}\n\nA {' / '.join(stack) or 'software'} repository.\n",
        stack=stack,
        commands=commands,  # type: ignore[arg-type]
        conventions_md="Follow the existing code style.\n",
        role_notes={"coder": "Run the tests before finishing."},
    )


def generate_from_schema(schema: dict[str, Any]) -> Any:
    """A minimal value that validates against `schema` (required properties only)."""
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [s for s in schema[key] if s.get("type") != "null"] or schema[key]
            return generate_from_schema(options[0])
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object":
        props = schema.get("properties", {})
        return {k: generate_from_schema(props[k]) for k in schema.get("required", []) if k in props}
    return {"string": "", "integer": 0, "number": 0, "boolean": False, "array": [], "null": None}.get(kind)
