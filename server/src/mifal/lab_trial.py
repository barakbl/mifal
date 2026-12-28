"""The Lab's first runner: a Trial of the Planner (#1388, docs/lab.md "The Trial of the Planner").

For each old ticket the Planner step is replayed twice, side A and side B, in a clean copy of the repo at the commit the old
Planner started from (`lab_copy`), through the normal `AgentRunner`. The two sides get the same prompt, the same role, tools and
output format of today; the only difference is the change the plan names (the model, the effort, or both). Each plan is
measured against the files the merged change really touched (`lab_match`); the looks and the verdict are `lab_verdict`'s.

One side is one job, planned one at a time, so that a finished side survives a restart and no money goes to a ticket that is
already left out. Money, the gate, a stop and a restart are the loop's (`runtime/lab_loop.py`, `lab_budget`). This runner
writes no run record, no ticket row, no bus event and nothing in the brain: everything it keeps is in `lab_jobs` and in the
experiment's `ticket_list_json`.

A technical error (a crash, a timeout, no valid plan) repeats the side once, under a new key. A second failure leaves the
ticket out, a reserve ticket takes its place, and when more than 1 in 5 tickets is left out the experiment stops. A usage limit
is no error: the job is given back and runs again."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import lab, lab_bench, lab_blocks, lab_brain, lab_budget, lab_copy, lab_match, lab_verdict
from .agents import AgentMeta, load_agent_meta
from .config import Project
from .db import IssueRow, LabExperimentRow, LabJobRow
from .lab_runner import JobContext, JobResult, JobSpec, LabStop, LabUsageLimited
from .model_override import EFFORTS, FAMILY_IDS
from .repo_base import base_branch_of
from .runtime.brief import planner_system_prompt, time_limit_text
from .runtime.closed_doors import ClosedDoors
from .runtime.executor import PROMPT_SEPARATOR, _parse_planner, load_allowed_env, read_plan_file, redactor_for
from .runtime.paths import PROMPT_MD, RuntimePaths
from .runtime.ports import AgentRequest
from .runtime.roles import denied_tools_for, planner_schema, resolve_effort, step_limits, tools_for
from .runtime.trace import TraceWriter
from .schemas.settings import MODEL_PATTERN
from .settings import load_settings

log = logging.getLogger(__name__)

AGENT_FILE = "agent-planner.md"
STEP = "planner"
JOB_MAX_USD = 5.0
JOB_TIMEOUT_S = 1200
TRIES = 2  # a side runs once, and once more after a technical error
LIMIT_NOTE = lab_blocks.LIMIT_NOTE  # the note of file match; a measure of the catalog has its own
_KEY = re.compile(r"t(\d+):([ab]):(\d+)")
_MODEL = re.compile(MODEL_PATTERN)
_REPAIR = re.compile(r"\n\n## Repair\n\n.*\Z", re.S)
_TIME_LIMIT = re.compile(r"(?ms)^## Time limit\n.*?(?=^## |\Z)")
_ASK = re.compile(r"^- `ask`:", re.M)
_RESEARCH = re.compile(r"^- `research`:", re.M)
_MAX_RESEARCH = re.compile(r"ask up to (\d+) focused research questions")


# -- the change ----------------------------------------------------------------------------------------------------


def _bad(what: str, next_: str) -> lab.LabError:
    return lab.refusal(422, what, next_)


def _model_id(word: str, name: str) -> str:
    """The model id a side names: a family word (`sonnet`) or a model id."""
    if word in FAMILY_IDS:
        return FAMILY_IDS[word]
    if _MODEL.fullmatch(word):
        return word
    raise _bad(f"change.{name} names a model that is not one: {word!r}", "use sonnet, opus, haiku or a model id")


def _side(block: lab_blocks.Change, value: Any, name: str) -> dict[str, Any]:
    """One side of the change as `{model, effort, ...}` (the model resolved to an id), None for a setting it does not name. The
    keys of the block's own settings follow."""
    own = tuple(k for k in block.names if k not in ("model", "effort"))
    try:
        if isinstance(value, dict):
            extra = sorted(set(value) - {"model", "effort", *own, *block.hidden})
            if extra:
                raise _bad(f"change.{name} has unknown settings: {', '.join(extra)}", "a Planner side has a model and an effort")
            parts = {k: block.parse(v, name)[k] if k in own else v for k, v in value.items()}
        else:
            parts = block.parse(value, name)
    except lab_blocks.BlockError as exc:
        raise _bad(exc.what, exc.next) from exc
    model, effort = parts.get("model"), parts.get("effort")
    if model is not None and not (isinstance(model, str) and model.strip()):
        raise _bad(f"change.{name}.model must be a word", "use sonnet, opus, haiku or a model id")
    if effort is not None and effort not in EFFORTS:
        raise _bad(f"change.{name}.effort must be one of {', '.join(EFFORTS)}", "use low, medium, high, xhigh or max")
    side: dict[str, Any] = {"model": _model_id(model.strip(), name) if model is not None else None, "effort": effort}
    side.update({k: parts.get(k) for k in (*own, *block.hidden)})
    return side


def block_of(field: Any) -> lab_blocks.Change:
    """The change of the catalog a plan names, for the Planner. A 422 `LabError` that names the ones that exist when it is unknown."""
    block = lab_blocks.change(field)
    if block is None or block.step != STEP:
        ids = [c.id for c in lab_blocks.changes(STEP)]
        raise _bad(f"the Planner's change must be one of {', '.join(ids)}, not {field!r}", "use one of those fields")
    return block


def sides_of(change: Any, *, equal_allowed: bool = False) -> dict[str, dict[str, Any]]:
    """Check the change of a Planner Trial and return both sides. Raises a 422 `lab.LabError`. A setting the field does not
    name must be equal on both sides; one side may not name a setting the other leaves to the default."""
    if not isinstance(change, dict):
        ids = ", ".join(c.id for c in lab_blocks.changes(STEP))
        raise _bad("a Planner Trial needs a change", f"name one change: {ids}")
    field = change.get("field")
    block = block_of(field)
    a, b = _side(block, change.get("a"), "a"), _side(block, change.get("b"), "b")
    named = block.names
    for setting in dict.fromkeys(("model", "effort", *named)):
        have = (a[setting] is not None, b[setting] is not None)
        if setting in named and have != (True, True):
            raise _bad(f"the change {field} names the {setting} on both sides", f"give the {setting} on side a and side b")
        if setting not in named and have not in ((True, True), (False, False)):
            raise _bad(f"the {setting} is not part of the change {field}: both sides give it, or neither", f"give the {setting} on both sides or on none")
        if setting not in named and a[setting] != b[setting]:
            raise _bad(f"the {setting} must be equal on both sides: it is not the change", f"use the field that names the {setting}")
    if "text" in block.hidden:  # the instructions: each side holds its text, and the two texts differ
        for name, side in (("a", a), ("b", b)):
            if not isinstance(side.get("text"), str) or not side["text"].strip():
                raise _bad(f"side {name} of {field} has no text", "give the text of the instructions, or today, or commit:<sha>")
        if not equal_allowed and a["text"] == b["text"]:
            raise _bad("the two sides have the same instructions text", "give two texts that differ")
    if not equal_allowed and a == b:
        raise _bad("the two sides of the change are equal", "give side a and side b different values")
    if not equal_allowed and not any(a[s] != b[s] for s in named):
        raise _bad(f"the sides do not differ in what {field} names", "change what the field names")
    return {"a": a, "b": b}


def resolve(sides: dict[str, dict[str, Any]], meta: AgentMeta | None, project: Project) -> dict[str, dict[str, Any]]:
    """The sides with today's default for a setting they leave out: the agent file's, else the repo's. The settings of the change's
    own (a number, a text) stay as they are."""
    settings = load_settings(project)
    out: dict[str, dict[str, Any]] = {}
    for name, side in sides.items():
        model = side["model"] or (meta.model if meta else None) or settings.default_model
        effort = side["effort"] or resolve_effort(None, meta, settings.default_effort, model)
        out[name] = {**{k: v for k, v in side.items() if k not in ("model", "effort")}, "model": model, "effort": effort}
    return out


def measure_of(row: LabExperimentRow) -> lab_blocks.Measure:
    """The main measure of a stored experiment. `check` refuses an unknown one before the Trial starts; a read path that meets one
    anyway (a block that left the catalog) reads file match and never raises. A bring-your-own test (#1465) has its own."""
    if row.step == lab.OWN_STEP:
        from . import lab_own

        return lab_own.measure_of(row)
    return lab_blocks.measure_or_default(row.main_measure)


# -- the facts -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Done:
    """What the jobs say about one side of one ticket."""

    ticket: int
    side: str
    result: dict[str, Any] | None  # the finished job's result
    failed: int  # failed tries
    cost_usd: float  # everything the side cost, failed tries included
    error: str  # the last error


def _parse_key(key: str) -> tuple[int, str, int] | None:
    m = _KEY.fullmatch(key)
    return (int(m.group(1)), m.group(2), int(m.group(3))) if m else None


def _by_side(jobs: list[LabJobRow]) -> dict[tuple[int, str], list[tuple[int, LabJobRow]]]:
    out: dict[tuple[int, str], list[tuple[int, LabJobRow]]] = {}
    for j in jobs:
        parsed = _parse_key(j.key)
        if parsed is not None:
            out.setdefault((parsed[0], parsed[1]), []).append((parsed[2], j))
    for tries in out.values():
        tries.sort(key=lambda t: t[0])
    return out


def _facts(jobs: list[LabJobRow]) -> dict[tuple[int, str], Done]:
    out: dict[tuple[int, str], Done] = {}
    for (ticket, side), tries in _by_side(jobs).items():
        done = next((j for _n, j in tries if j.status == "done"), None)
        result = json.loads(done.result_json or "null") if done is not None else None
        errors = [j.error for _n, j in tries if j.status == "failed" and j.error]
        out[(ticket, side)] = Done(
            ticket, side, result if isinstance(result, dict) else None, sum(1 for _n, j in tries if j.status == "failed"),
            sum(j.cost_usd or 0.0 for _n, j in tries), errors[-1] if errors else "",
        )
    return out


def _entries(row: LabExperimentRow) -> list[dict[str, Any]]:
    return [e for e in lab.ticket_list(row).get("tickets") or [] if isinstance(e, dict)]


def _order(entry: dict[str, Any]) -> tuple[str, str]:
    first = entry.get("first") if entry.get("first") in ("a", "b") else "a"
    return first, "b" if first == "a" else "a"


def pairs_of(row: LabExperimentRow, jobs: list[LabJobRow]) -> list[tuple[int, float, float]]:
    """`(ticket, a, b)` of every ticket with both sides measured, in the order of the list. Needed by the looks and the verdict."""
    facts = _facts(jobs)
    measure = measure_of(row)
    out = []
    for e in _entries(row):
        t = int(e["ticket"])
        a, b = facts.get((t, "a")), facts.get((t, "b"))
        if e.get("left_out") or a is None or b is None or a.result is None or b.result is None:
            continue
        va, vb = _value_of(measure, a.result), _value_of(measure, b.result)
        if va is None or vb is None:  # no value (a zero divisor): the ticket stays out of the pairs, `no_value` says why
            continue
        out.append((t, va, vb))
    return out


def no_value(row: LabExperimentRow, jobs: list[LabJobRow]) -> list[dict[str, Any]]:
    """The tickets with both sides finished whose measure has no value, each with the reason (#1461). Not a technical error: no
    reserve takes the place of such a ticket, and it does not count toward the 1 in 5."""
    facts = _facts(jobs)
    measure = measure_of(row)
    out = []
    for e in _entries(row):
        t = int(e["ticket"])
        a, b = facts.get((t, "a")), facts.get((t, "b"))
        if e.get("left_out") or a is None or b is None or a.result is None or b.result is None:
            continue
        gone = [s for s, f in (("a", a), ("b", b)) if _value_of(measure, f.result or {}) is None]
        if gone:
            out.append({"ticket": t, "reason": _no_value_reason(measure, row, gone)})
    return out


def _no_value_reason(measure: lab_blocks.Measure, row: LabExperimentRow, sides: list[str]) -> str:
    bottom = lab_blocks.number(str(row.main_measure).split("/")[1]) if "/" in str(row.main_measure) else None
    who = " and ".join(f"side {s.upper()}" for s in sides)
    if bottom is not None:
        return f"{measure.name.lower()} has no value: {who} has 0 {bottom.name.lower()}"
    return f"{measure.name.lower()} has no value: {who} did not store it"


def _tickets_left_out(row: LabExperimentRow) -> list[dict[str, Any]]:
    return [{"ticket": int(e["ticket"]), "reason": str(e["left_out"])} for e in _entries(row) if e.get("left_out")]


# -- the prompt ------------------------------------------------------------------------------------------------------


def user_prompt(saved: str) -> str:
    """The user part of a saved `prompt.md` (`system prompt + separator + prompt`): the old system prompt goes (today's replaces
    it), so does a repair note of a retry, and the time limit is the Lab's."""
    at = saved.find("## Runtime rules")
    cut = saved.find(PROMPT_SEPARATOR, at) if at >= 0 else -1
    text = saved[cut + len(PROMPT_SEPARATOR):] if cut >= 0 else saved
    text = _REPAIR.sub("", text)
    text = _TIME_LIMIT.sub("", text).rstrip("\n")
    limit = time_limit_text("planner", JOB_TIMEOUT_S)
    return f"{text}\n\n{limit}\n" if limit else f"{text}\n"


def _options(prompt: str) -> tuple[list[str], int]:
    """The `next` options the saved prompt offered, and its cap on research questions."""
    options = ["code"]
    if _RESEARCH.search(prompt):
        options.append("research")
    if _ASK.search(prompt):
        options.append("ask")
    m = _MAX_RESEARCH.search(prompt)
    return options, int(m.group(1)) if m else 10


# -- the runner ------------------------------------------------------------------------------------------------------


class _Watch:
    """The trace sink: it writes the trace and notes whether the model did anything (a text, a thought or a tool call)."""

    def __init__(self, writer: TraceWriter) -> None:
        self.writer = writer
        self.active = False

    def __call__(self, entry: Any) -> None:
        if getattr(entry, "kind", None) in ("text", "thinking", "tool_use"):
            self.active = True
        self.writer.sink(entry)


class _Started:
    """Whether the agent was called: before that an error cost nothing."""

    called = False


class PlannerTrial:
    """The runner of `("trial", "planner")`. `copy_base` is the folder that holds the temporary copies (None: the system's)."""

    billing = "api"

    def __init__(self, copy_base: Path | None = None) -> None:
        self.copy_base = copy_base

    # -- the plan ---------------------------------------------------------------------------------------------------

    def check(self, row: LabExperimentRow) -> None:
        """Can this plan be run? A 422 `LabError` says why. Called when the plan is submitted and when it is approved."""
        sides_of(lab.plan_of(row)["change"], equal_allowed=bool(row.self_check))
        found = lab_blocks.measure(row.main_measure)
        if found is None or found.step != STEP:
            ids = [m.id for m in lab_blocks.measures(STEP)]
            raise _bad(
                f"the Planner Trial measures {' or '.join(ids)}, or one number divided by another, not {row.main_measure!r}",
                f"set main_measure: {ids[0]}, or <number>/<number> with one number that is better when lower and one when higher, for example cost_usd/hits",
            )

    def start(self, engine: Engine, row: LabExperimentRow) -> None:
        self.check(row)

    async def prepare(self, rt: Any, row: LabExperimentRow) -> None:
        """Pick the tickets (with a reserve of one in five) and pin what the two sides share, once, before the first job."""
        if lab.ticket_entries(row):
            return
        project: Project = rt.project
        pinned = await asyncio.to_thread(self._pin, project, row)
        base = await asyncio.to_thread(base_branch_of, project, rt.ports.github)
        try:
            await asyncio.to_thread(
                lambda: lab_bench.pick_for(
                    rt.engine, project, base, row.id or 0, None, reserve=(row.tickets or 0) // 5, planner=pinned,
                    usable=self._usable(project, row),
                ),
            )
        except lab.LabError as exc:
            if lab.ticket_entries(lab.get_row(rt.engine, row.id or 0)):  # picked meanwhile
                return
            if exc.status == 409:
                raise LabStop(exc.message.removeprefix("error: ")) from exc
            raise

    @staticmethod
    def _usable(project: Project, row: LabExperimentRow) -> Callable[[lab_bench.PoolEntry], str | None] | None:
        """For the brain-notes change a ticket is used only when the notes can be cut out of its saved prompt for sure."""
        if block_of((lab.plan_of(row)["change"] or {}).get("field")).id != "planner_brain_notes":
            return None
        paths = RuntimePaths(project)

        def usable(entry: lab_bench.PoolEntry) -> str | None:
            try:
                saved = (paths.step_dir(str(entry.ticket), entry.run, entry.step_id) / PROMPT_MD).read_text(encoding="utf-8")
            except OSError:
                return lab_brain.UNSURE
            return lab_brain.cut(user_prompt(saved))[1]

        return usable

    def _pin(self, project: Project, row: LabExperimentRow) -> dict[str, Any]:
        """The Planner as it is today, kept in the experiment: a change of settings during the Trial cannot make the sides unequal."""
        meta = load_agent_meta(project, AGENT_FILE)
        if meta is None:
            raise LabStop(f"the Planner's agent file {AGENT_FILE} is missing")
        sides = resolve(sides_of(lab.plan_of(row)["change"], equal_allowed=bool(row.self_check)), meta, project)
        max_turns, _timeout = step_limits(meta, load_settings(project).limits)
        return {
            "agent_file": meta.file, "body": meta.body, "tools": tools_for("planner", meta, brain=False, web=None),
            "max_turns": max_turns, "sides": sides,
        }

    async def plan(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> list[JobSpec]:
        """The next side to run, or none. One job at a time: a ticket's first side, its second, a repeat after an error, then the
        next ticket. After 10, 20 and 30 tickets (as the plan says) the verdict may end the Trial here. Raises `LabStop`."""
        if not _entries(row):
            raise RuntimeError("the tickets of the experiment are not picked yet")
        pairs = pairs_of(row, jobs)
        if pairs and len(pairs) in {*(lab.plan_of(row)["looks"] or []), row.tickets or 0}:
            res = await asyncio.to_thread(self._judge, row, pairs)
            if res.stop:
                return []
        return await asyncio.to_thread(self._next_job, engine, row, jobs)

    def _next_job(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> list[JobSpec]:
        """The first side that still has work, in the order of the list; a side that failed twice leaves its ticket out first."""
        facts, tries = _facts(jobs), _by_side(jobs)
        for e in _entries(row):
            if e.get("left_out"):
                continue
            t = int(e["ticket"])
            for side in _order(e):
                got = facts.get((t, side))
                if got is not None and got.result is not None:
                    continue
                if got is not None and got.failed >= TRIES:
                    self._leave_out(engine, row, t, got)
                    return self._next_job(engine, lab.get_row(engine, row.id or 0), jobs)
                made = len(tries.get((t, side), []))
                return [JobSpec(
                    key=f"t{t}:{side}:{made + 1}", title=f"ticket {t}, side {side.upper()}", max_usd=JOB_MAX_USD,
                    payload={"ticket": t, "side": side, "try": made + 1},
                )]
        return []

    def _leave_out(self, engine: Engine, row: LabExperimentRow, ticket: int, side: Done) -> None:
        """A side failed twice: the ticket is out (counted, with the reason) and a reserve takes its place; too many out stops it."""
        reason = f"side {side.side.upper()} failed twice: {side.error or 'no reason given'}"[:300]
        taken = lab.replace_ticket(engine, row.id or 0, ticket, reason)
        out = _tickets_left_out(lab.get_row(engine, row.id or 0))
        total = row.tickets or 0
        if len(out) > total // 5:
            raise LabStop(
                f"{len(out)} of {total} tickets were left out after a technical error twice (more than 1 in 5), so the Trial cannot be "
                f"trusted. The last one: ticket {ticket}, {reason}")
        if taken is None:
            raise LabStop(f"ticket {ticket} was left out ({reason}) and no reserve ticket is left to take its place")

    @staticmethod
    def _judge(row: LabExperimentRow, pairs: list[tuple[int, float, float]], short: bool = False) -> lab_verdict.Result:
        plan = lab.plan_of(row)
        measure = measure_of(row)
        return lab_verdict.judge(
            pairs, tickets=row.tickets or len(pairs), looks=plan["looks"] or [], min_difference=row.min_difference,
            seed=lab.ticket_seed(row) or 0, lower_is_better=measure.lower_is_better, unit=measure.unit,
            short=short,
        )

    # -- one side ---------------------------------------------------------------------------------------------------

    async def run(self, job: LabJobRow, ctx: JobContext) -> JobResult:
        """One side of one ticket. An error before the agent was called (a missing prompt, a copy that cannot be made) nothing was spent: the cost reported is 0. From the call on the real cost is reported first (`_book`)."""
        started = _Started()
        try:
            return await self._run(job, ctx, started)
        except Exception:
            if not started.called and not ctx.reported:
                ctx.report_cost(0.0)
            raise

    async def _run(self, job: LabJobRow, ctx: JobContext, started: _Started) -> JobResult:
        rt = ctx.rt
        payload = json.loads(job.payload_json or "{}")
        ticket, side, attempt = int(payload["ticket"]), str(payload["side"]), int(payload.get("try") or 1)
        row = lab.get_row(rt.engine, job.experiment_id)
        raw = lab.ticket_list(row)
        found = next((e for e in raw.get("tickets") or [] if isinstance(e, dict) and e.get("ticket") == ticket), None)
        pinned = raw.get("planner")
        if found is None or "bench" not in found or not isinstance(pinned, dict):
            raise RuntimeError(f"the facts of ticket {ticket} were not stored with the pick")
        entry = lab_bench.PoolEntry.from_dict(found["bench"])
        settings = pinned["sides"][side]
        block = block_of((lab.plan_of(row)["change"] or {}).get("field"))
        paths = RuntimePaths(rt.project)
        saved = await asyncio.to_thread(self._read, paths.step_dir(str(ticket), entry.run, entry.step_id) / PROMPT_MD)
        trace_dir = paths.lab_dir(job.experiment_id) / job.key.replace(":", "-")
        redactor = redactor_for(load_allowed_env(rt.project))
        async with lab_copy.clean_copy(rt.project.root, entry, base=self.copy_base) as copy:
            prompt = lab_copy.replay_prompt(
                user_prompt(saved), ticket=ticket, run=entry.run, step_id=entry.step_id, project_root=rt.project.root,
                copy=copy.repo, step_dir=copy.step,
            )
            options, max_research = _options(saved)
            plan_path = copy.step / "plan.md"
            if block.id == "planner_instructions":  # the side's own text, stored with the plan, in place of today's agent file
                settings = {**settings, "system_prompt": planner_system_prompt(rt.project, settings["text"], pinned["agent_file"])}
            system = planner_system_prompt(rt.project, pinned["body"], pinned["agent_file"])
            req = AgentRequest(
                step_dir=trace_dir, cwd=copy.repo, role="planner", agent_file=pinned["agent_file"], node_name="Planner",
                system_prompt=system, prompt=prompt, model=settings["model"], tools=list(pinned["tools"]),
                max_turns=int(pinned["max_turns"]), timeout_s=JOB_TIMEOUT_S, max_budget_usd=min(ctx.max_usd, JOB_MAX_USD),
                output_schema=planner_schema(options, max_research), env=load_allowed_env(rt.project), effort=settings["effort"],
                disallowed_tools=denied_tools_for("planner"), web=None, closed_doors=ClosedDoors(copy.repo, plan_path),
                ticket=str(ticket), attempt=attempt,
            )
            req = block.apply(req, settings)
            await asyncio.to_thread(trace_dir.mkdir, parents=True, exist_ok=True)
            # what this side really got (the change may be in the system prompt or in the prompt)
            await asyncio.to_thread(redactor.write_text, trace_dir / PROMPT_MD, req.system_prompt + PROMPT_SEPARATOR + req.prompt)
            writer = TraceWriter(trace_dir, redactor)
            watch = _Watch(writer)
            started.called = True
            try:
                result = await rt.ports.agents.run(req, watch)
            finally:
                writer.close()
            minutes = max(0.0, (result.duration_ms or 0) / 60000.0)
            self._book(ctx, result, watch)
            if result.status == "usage_limited":
                raise LabUsageLimited(result.limit_until)
            # d1: in a turn-limit experiment, a side that runs out of turns is a result, not a technical error
            ran_out = block.id == "planner_turns" and result.status == "limit" and result.limit == "agent_turns"
            if result.status != "ok" and not ran_out:
                why = result.error or (f"the agent hit the {result.limit} limit" if result.limit else f"the agent ended with {result.status}")
                raise RuntimeError(why)
            parsed = _parse_planner(result.structured, plan_path)
            if parsed is None and not ran_out:
                raise RuntimeError("the Planner gave no valid plan")
            universe = await asyncio.to_thread(self._tree, copy.repo)
            if parsed is not None:
                plan_md = redactor.text(parsed.plan_md)
            else:  # out of turns with no plan: no files, and whatever the Planner wrote in plan.md
                plan_md = redactor.text(await asyncio.to_thread(read_plan_file, plan_path))
        match = lab_match.file_match(
            (parsed.files if parsed is not None else None) or [], entry.merged_files, entry.renames, universe, prefixes=[str(copy.repo), str(copy.step)],
        )
        cost = float(result.cost_usd or 0.0)
        out = {
            "ticket": ticket, "side": side, "try": attempt, "model": settings["model"], "effort": settings["effort"],
            "plan_md": plan_md, "files": list(match.planned), "plan_files": [f for f in (parsed.files if parsed is not None else None) or [] if isinstance(f, str)],
            "file_match": match.file_match, "recall": match.recall, "precision": match.precision, "hit": list(match.hit),
            "cost_usd": cost, "minutes": round(minutes, 3), "turns": result.num_turns,
            "questions": len(parsed.questions) if parsed is not None and parsed.next == "ask" else 0,
            "refused_calls": result.refused_calls,
        }
        if ran_out:
            out["hit_turn_limit"] = True
        return JobResult(out, cost, result.billing or ctx.billing)

    @staticmethod
    def _book(ctx: JobContext, result: Any, watch: _Watch) -> None:
        """Tell the loop what the agent really cost. A failed call that says 0 although the model did work is not known to cost
        nothing: it is not reported, and the loop books the job's maximum (d10)."""
        cost = float(result.cost_usd or 0.0)
        if result.status != "ok" and cost <= 0.0 and watch.active:
            return
        ctx.report_cost(cost, result.billing)

    @staticmethod
    def _read(path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"the Planner's saved prompt cannot be read: {path.name}") from exc
        if not text.strip():
            raise RuntimeError("the Planner's saved prompt is empty")
        return text

    @staticmethod
    def _tree(repo: Path) -> list[str]:
        """The files of the copy: what a directory or a glob in the plan stands for."""
        p = lab_copy.git(repo, "ls-tree", "-r", "--name-only", "-z", "HEAD", check=False)
        return [f for f in p.stdout.split("\0") if f] if p.returncode == 0 else []

    # -- the result -------------------------------------------------------------------------------------------------

    async def finish(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> tuple[str, dict[str, Any]]:
        pairs = pairs_of(row, jobs)
        gone = no_value(row, jobs)
        if not pairs:
            reason = "no ticket had a value for both sides" if gone else "no ticket had both sides measured"
            out = {"verdict": "not_proven", "reason": reason, "n": 0, "limit_note": measure_of(row).limit_note,
                   "left_out": [*_tickets_left_out(row), *gone], "rows": []}
            check = file_match_check(row, jobs)
            if check is not None:
                out["file_match_check"] = check
            return "not_proven", out
        # tickets without a value are left out: the test is the final one on the tickets that gave a value
        res = await asyncio.to_thread(self._judge, row, pairs)
        if gone and not res.stop:  # a ticket without a value cannot be waited for: the final test on those that have one
            res = await asyncio.to_thread(self._judge, row, pairs, True)
        return res.verdict, self._result(row, jobs, pairs, res)

    def _result(
        self, row: LabExperimentRow, jobs: list[LabJobRow], pairs: list[tuple[int, float, float]], res: lab_verdict.Result,
    ) -> dict[str, Any]:
        facts = _facts(jobs)
        rows = []
        for t, a, b in pairs:
            ra, rb = facts[(t, "a")].result or {}, facts[(t, "b")].result or {}
            rows.append({
                "ticket": t, "a": a, "b": b, "difference": round(b - a, 6),
                "a_cost_usd": ra.get("cost_usd"), "b_cost_usd": rb.get("cost_usd"), "a_minutes": ra.get("minutes"), "b_minutes": rb.get("minutes"),
                "a_recall": ra.get("recall"), "b_recall": rb.get("recall"), "a_precision": ra.get("precision"), "b_precision": rb.get("precision"),
                "a_turns": ra.get("turns"), "b_turns": rb.get("turns"), "a_questions": ra.get("questions"), "b_questions": rb.get("questions"),
                "a_refused_calls": ra.get("refused_calls"), "b_refused_calls": rb.get("refused_calls"),
            })
        per_side = _per_side(row, jobs, pairs)
        out = {
            "verdict": res.verdict, "reason": res.reason, "stopped_early": res.stopped_early, "n": res.n,
            "counts": {
                "n": res.n, "b_better": res.b_better, "a_better": res.a_better, "equal": res.equal,
                "text": f"better on {res.b_better}, worse on {res.a_better}, equal on {res.equal} of {res.n}",
            },
            "mean_difference": res.mean_difference, "low": res.low, "high": res.high, "p": res.p, "limit": res.limit,
            "sides": per_side, "left_out": [*_tickets_left_out(row), *no_value(row, jobs)], "rows": rows, "self_check": row.self_check or None,
            "limit_note": measure_of(row).limit_note,
        }
        check = file_match_check(row, jobs)
        if check is not None:
            out["file_match_check"] = check
        if measure_of(row).lower_is_better:  # the sign of `mean_difference` no longer says which side is ahead: say it (a stored result of file match has no key)
            out["leans"] = res.leans
        return out


def _shown(row: LabExperimentRow, side: dict[str, Any]) -> dict[str, Any]:
    """A side as the page shows it: without the settings that only travel with it (the text of instructions, which `mifal lab show
    --instructions` prints)."""
    block = lab_blocks.change((lab.plan_of(row)["change"] or {}).get("field"))
    hidden = block.hidden if block is not None else ()
    return {k: v for k, v in side.items() if k not in hidden}


def file_match_check(row: LabExperimentRow, jobs: list[LabJobRow]) -> dict[str, Any] | None:
    """A cheap bad plan must not look like a win (#1461): for a measure of cost, minutes or turns (or one divided by another), the
    mean file match of both sides over every ticket with both sides finished, and a sentence when the cheaper side was worse at it.
    None for any other measure."""
    parts = str(row.main_measure).split("/")
    cheap = next((p for p in parts if p in CHEAP), None)
    if cheap is None or lab_blocks.measure(row.main_measure) is None:
        return None
    facts = _facts(jobs)
    done = {int(e["ticket"]) for e in _entries(row) if not e.get("left_out")}
    both = [(facts[(t, "a")].result or {}, facts[(t, "b")].result or {}) for t in sorted(done)
            if facts.get((t, "a")) is not None and facts.get((t, "b")) is not None
            and facts[(t, "a")].result is not None and facts[(t, "b")].result is not None]
    if not both:
        return None
    n = len(both)

    def mean(side: int, key: str) -> float:
        return sum(float(pair[side].get(key) or 0.0) for pair in both) / n

    a, b = round(mean(0, "file_match"), 6), round(mean(1, "file_match"), 6)
    ca, cb = mean(0, cheap), mean(1, cheap)
    cheaper = "a" if ca < cb else "b" if cb < ca else None
    worse = (cheaper == "a" and a < b) or (cheaper == "b" and b < a)
    text = (f"The cheaper side ({cheaper.upper()}) was worse at naming the right files." if worse and cheaper else None)
    return {"a": a, "b": b, "cheaper": cheaper, "text": text}


#: the numbers that say what a plan cost: a measure that is one of them, or divided by one, comes with the file match of both sides
CHEAP = ("cost_usd", "minutes", "turns")


def _per_side(row: LabExperimentRow, jobs: list[LabJobRow], pairs: list[tuple[int, float, float]]) -> dict[str, Any]:
    """The averages of each side over the counted tickets, and what the side cost in all (failed tries and left-out tickets included)."""
    facts = _facts(jobs)
    sides = (lab.ticket_list(row).get("planner") or {}).get("sides") or {}
    counted = {t for t, _a, _b in pairs}
    measure = measure_of(row)
    per_side: dict[str, Any] = {}
    for s in ("a", "b"):
        mine = [f for (t, name), f in facts.items() if name == s]
        done = [f.result for f in mine if f.result is not None and f.ticket in counted]
        n = len(done) or 1
        per_side[s] = {
            **_shown(row, sides.get(s) or {}), "tickets": len(done),
            "cost_usd": round(sum(f.cost_usd for f in mine), 6),  # failed tries and left-out tickets included
            "mean_cost_usd": round(sum(float(r.get("cost_usd") or 0.0) for r in done) / n, 6),
            "minutes": round(sum(float(r.get("minutes") or 0.0) for r in done), 3),
            "mean_minutes": round(sum(float(r.get("minutes") or 0.0) for r in done) / n, 3),
            "mean_file_match": round(sum(float(r["file_match"]) for r in done) / n, 6),
            "mean_recall": round(sum(float(r.get("recall") or 0.0) for r in done) / n, 6),
            "mean_precision": round(sum(float(r.get("precision") or 0.0) for r in done) / n, 6),
            "turns": sum(int(r.get("turns") or 0) for r in done), "questions": sum(int(r.get("questions") or 0) for r in done),
            "refused_calls": sum(int(r.get("refused_calls") or 0) for r in done),
            "failed_tries": sum(f.failed for f in mine),
        }
        if measure.value is not lab_blocks.file_match_value:  # the side's average of a measure that is not file match
            per_side[s]["mean_measure"] = round(sum(measure.value(r) for r in done) / n, 6)
    return per_side


# -- what the API shows ------------------------------------------------------------------------------------------

def progress(row: LabExperimentRow, jobs: list[LabJobRow]) -> dict[str, int]:
    """Only counts, never a number of the measure: `tickets` the plan wants, `counted` with both sides finished, `left_out`, `to_come` still to run. Read
    from the jobs' states, so no plan is parsed on every read."""
    done: set[tuple[int, str]] = set()
    for j in jobs:
        parsed = _parse_key(j.key)
        if parsed is not None and j.status == "done":
            done.add((parsed[0], parsed[1]))
    entries = _entries(row)
    kept = [e for e in entries if not e.get("left_out")]
    counted = sum(1 for e in kept if (int(e["ticket"]), "a") in done and (int(e["ticket"]), "b") in done)
    # `to_come`: the tickets that still count, after a reserve ticket took the place of a left-out one; all of them before the pick
    to_come = len(kept) - counted if entries else (row.tickets or 0)
    return {"tickets": row.tickets or 0, "counted": counted, "left_out": len(_tickets_left_out(row)), "to_come": to_come}


def list_progress(engine: Engine, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sets `progress` on the items of the list: the counts of a running or paused Trial of the Planner, None for the rest."""
    for item in items:
        item["progress"] = None
        if item["mode"] == "trial" and item["step"] in ("planner", lab.OWN_STEP) and item["state"] in ("running", "paused"):
            row = lab.get_row(engine, item["id"])
            item["progress"] = progress(row, lab_budget.jobs_of(engine, item["id"]))
    return items


def ticket_plans(row: LabExperimentRow, jobs: list[LabJobRow], ticket: int) -> dict[str, Any]:
    """Both plans of one ticket with their measures (`GET .../tickets/<n>`). The caller has checked that the Trial ended."""
    entries = {int(e["ticket"]): e for e in _entries(row)}
    entry = entries.get(ticket)
    if entry is None:
        raise lab.refusal(404, f"ticket {ticket} is not in experiment {row.id}", f"mifal lab show {row.id}")
    facts = _facts(jobs)
    measure = measure_of(row)
    sides = (lab.ticket_list(row).get("planner") or {}).get("sides") or {}
    bench = entry.get("bench") or {}
    out: dict[str, Any] = {
        "ticket": ticket, "first": _order(entry)[0], "left_out": entry.get("left_out") or None,
        "merged_files": list(bench.get("merged_files") or []),
    }
    for s in ("a", "b"):
        f = facts.get((ticket, s))
        r = f.result if f is not None else None
        setting = sides.get(s) or {}
        out[s] = None if f is None else {
            "model": (r or {}).get("model") or setting.get("model"), "effort": (r or {}).get("effort") or setting.get("effort"),
            "plan_md": (r or {}).get("plan_md", ""), "files": (r or {}).get("files", []), "hit": (r or {}).get("hit", []),
            "file_match": (r or {}).get("file_match", 0.0), "recall": (r or {}).get("recall", 0.0),
            "precision": (r or {}).get("precision", 0.0), "cost_usd": f.cost_usd, "minutes": (r or {}).get("minutes", 0.0),
            "turns": (r or {}).get("turns"), "questions": (r or {}).get("questions", 0),
            "refused_calls": (r or {}).get("refused_calls"), "error": "" if r is not None else f.error,
        }
        if out[s] is not None and r is not None and measure.value is not lab_blocks.file_match_value:
            out[s]["value"] = _value_of(measure, r)
    return out


def _titles(engine: Engine, numbers: list[int]) -> dict[int, str]:
    if not numbers:
        return {}
    with Session(engine) as s:
        return {i.number: i.title for i in s.exec(select(IssueRow).where(col(IssueRow.number).in_(numbers))).all()}


def _value_of(measure: lab_blocks.Measure, result: dict[str, Any]) -> float | None:
    """What a stored side result says for a measure; None when it lacks it (a read path never raises)."""
    try:
        return measure.value(result)
    except (KeyError, TypeError, ValueError):
        return None


def _outcome(a: float, b: float, lower_is_better: bool = False) -> str:
    d = 0.0 - (b - a) if lower_is_better else b - a  # the exact comparison `lab_verdict` counts with
    return "better" if d > 0 else "worse" if d < 0 else "equal"


def ended_facts(engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> dict[str, Any]:
    """What the page shows once a Trial has ended (#1422): one row per ticket, and the averages of a stopped Trial that has no
    result. Both are None before the end, so no number of the measure leaves while it runs."""
    if row.state not in ("counted", "decided", "stopped"):
        return {"ticket_rows": None, "stopped_sides": None}
    pairs = pairs_of(row, jobs)
    lower = measure_of(row).lower_is_better
    counted = {t: (a, b) for t, a, b in pairs}
    left = [(int(e["ticket"]), str(e["left_out"])) for e in _entries(row) if e.get("left_out")]
    left += [(g["ticket"], g["reason"]) for g in no_value(row, jobs)]
    titles = _titles(engine, [*counted, *(t for t, _why in left)])
    rows = [{"ticket": t, "title": titles.get(t, ""), "a": a, "b": b, "outcome": _outcome(a, b, lower), "left_out": None} for t, (a, b) in counted.items()]
    rows += [{"ticket": t, "title": titles.get(t, ""), "a": None, "b": None, "outcome": None, "left_out": why} for t, why in left]
    return {
        "ticket_rows": rows, "stopped_sides": _per_side(row, jobs, pairs) if row.state == "stopped" and pairs else None,
        "file_match_check": file_match_check(row, jobs) if row.state == "stopped" else None,
    }


def _sides_for_page(project: Project, row: LabExperimentRow) -> dict[str, Any] | None:
    """The two sides as the Trial will run them (#1419): the pinned ones once the tickets are picked, else the change with today's
    defaults. None for a change that is missing or cannot be run."""
    pinned = ((lab.ticket_list(row).get("planner") or {}).get("sides")) if row.ticket_list_json not in ("", "[]") else None
    if pinned:
        return {k: _shown(row, v) if isinstance(v, dict) else v for k, v in pinned.items()}
    try:
        sides = sides_of((lab.plan_of(row) or {}).get("change"), equal_allowed=True)
    except lab.LabError:
        return None
    return {k: _shown(row, v) for k, v in resolve(sides, load_agent_meta(project, AGENT_FILE), project).items()}


def measure_ref(row: LabExperimentRow) -> dict[str, Any] | None:
    """The unit and the direction of the main measure for the page and the CLI; None when the catalog does not know it."""
    if row.step == lab.OWN_STEP:
        return lab_blocks.ref(measure_of(row))
    found = lab_blocks.measure(row.main_measure)
    return lab_blocks.ref(found) if found is not None else None


def extras(project: Project, engine: Engine, row: LabExperimentRow) -> dict[str, Any]:
    """The fields a Planner Trial adds to its detail (docs/api/1388-lab-trial): the estimate before it runs, progress counts
    (never a measure), and the limit of the measure, always."""
    from . import lab_before, lab_estimate, lab_own

    if row.step == lab.OWN_STEP:
        return lab_own.extras(project, engine, row)
    jobs = lab_budget.jobs_of(engine, row.id or 0)
    before = lab_before.before(project, engine, row) if row.state == "draft" and not lab.missing(row) else None
    return {"sides": _sides_for_page(project, row), "before": before,
        "estimate": lab_estimate.for_row(project, row) if row.state in ("draft", "waiting") else None,
        "progress": progress(row, jobs), "limit_note": measure_of(row).limit_note, "measure": measure_ref(row),
        **ended_facts(engine, row, jobs),
    }
