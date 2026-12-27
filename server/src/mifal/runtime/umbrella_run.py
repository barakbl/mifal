"""The umbrella run, the flight inspector (docs/workflows.md, "Umbrellas"): a long-lived run of kind `umbrella`.

It has no workflow graph. Its first step, `map`, reads every sub-ticket and writes `map.md`. Then it parks (`waiting`: no
executor, no slot) and wakes only when `inspector.watch` finds sibling events; each wake-up is one `wake` step and one
Opus call over the map, the journal and the events found since the last one. The run ends when the umbrella closes
(`Runtime.finish_umbrella_run`). Same surface as `VerifyExecutor`: `record`, `run()` and `cancel()`."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..schemas import InspectorOutput, RunError, RunRecord, StepRecord, StepStatus
from .. import ticket_ok
from . import inspector, integration, roles, umbrella_contract
from .executor import ExecEnv
from .paths import step_id
from .ports import AgentRequest, AgentResult
from .runindex import append_event, end_wait, now_iso, run_duration_ms, save_record, save_step
from .states import is_in_flight

log = logging.getLogger("mifal.runtime")

MAP, WAKE = "map", "wake"
_NAMES = {MAP: "Map", WAKE: "Wake"}
MAX_TURNS, TIMEOUT_S, CALL_BUDGET_USD = 6, 300, 2.0


class UmbrellaExecutor:
    def __init__(self, rt: Any, record: RunRecord) -> None:
        self.rt = rt
        self.env: ExecEnv = rt._exec_env()  # noqa: SLF001
        self.record = record
        self.paths = self.env.paths
        self._t0: dict[str, float] = {}
        self._work: asyncio.Task[None] | None = None
        self._cancelled = False
        #: the umbrella closed while a wake-up ran: the run ends when it parks
        self.ended = False

    # ---- helpers -----------------------------------------------------------------------------

    def _event(self, type_: str, message: str, **data: object) -> None:
        append_event(self.paths, self.record.ticket, self.record.seq, type_, message, **data)

    def _save(self, step: StepRecord | None = None) -> None:
        r = self.record
        r.active = [s.node_id for s in r.steps if s.status == "running"]
        save_record(self.paths, r)
        if step is not None:
            save_step(self.paths, r, step.index)
        self.env.index.upsert(r)
        self.env.bus.run(r.ticket, r.seq)
        if step is not None:
            self.env.bus.step(r.ticket, r.seq, step.id)
        self.env.bus.board()

    def cancel(self) -> None:
        self._cancelled = True
        if self._work is not None:
            self._work.cancel()

    def _begin(self, node_id: str) -> StepRecord:
        r = self.record
        index = max((s.index for s in r.steps), default=0) + 1
        n = 1 + sum(1 for s in r.steps if s.node_id == node_id and s.status != "interrupted")
        name = _NAMES[node_id] if node_id == MAP else f"{_NAMES[node_id]} {n}"
        step = StepRecord(
            id=step_id(index, name), index=index, node_id=node_id, node_type="agent", role="inspector", node_name=name,
            status="running", started_at=now_iso(), attempt=n,
        )
        r.steps.append(step)
        self._t0[step.id] = time.monotonic()
        self.paths.step_dir(r.ticket, r.seq, step.id).mkdir(parents=True, exist_ok=True)
        self._event("step.started", f"Started {step.id}", step=step.id)
        self._save(step)
        return step

    def _end(self, step: StepRecord, status: StepStatus, summary: str = "", error: RunError | None = None) -> None:
        step.status = status
        step.summary = summary or step.summary
        step.error = error or step.error
        step.finished_at = now_iso()
        step.duration_ms = int((time.monotonic() - self._t0.get(step.id, time.monotonic())) * 1000)
        self._event("step.finished", f"Finished {step.id}: {step.summary or status}", step=step.id, status=status)
        self._save(step)

    # ---- entry point -------------------------------------------------------------------------

    async def run(self) -> None:
        r = self.record
        try:
            self._work = asyncio.ensure_future(self._body())
            await self._work
        except asyncio.CancelledError:
            if self._cancelled:
                self._finish("cancelled", "Cancelled")
                return
            raise  # the runtime is stopping: the run stays as it is, recovery resumes it
        except _Held:
            return  # a usage limit before the first call: the run is queued again, the scheduler holds it
        except Exception as exc:  # noqa: BLE001 - a bug must end the wake-up, not the umbrella
            log.exception("umbrella run %s/%s crashed", r.ticket, r.seq)
            self._event("error", f"The inspector crashed: {type(exc).__name__}: {exc}")
            for s in r.steps:
                if is_in_flight(s.status):
                    self._end(s, "failed", f"{type(exc).__name__}: {exc}")
            if any(s.node_id == MAP and s.status == "succeeded" for s in r.steps):
                inspector.mark_processed(self.paths, r, len(inspector.unprocessed(self.paths, r)))  # no endless wake-ups
            self._park()

    async def _body(self) -> None:
        r = self.record
        for s in r.steps:  # a wake-up that was cut off by a restart is read again from the events
            if s.status == "running":
                s.status = "interrupted"
        if r.status != "running":
            r.status = "running"
            r.started_at = r.started_at or now_iso()
            if not r.steps:
                self._event("run.started", f"Run {r.seq} started: the inspector of umbrella #{r.ticket}")
            self._save()
        if not any(s.node_id == MAP and s.status == "succeeded" for s in r.steps):
            await self._map()
        elif inspector.pending_count(self.paths, r) > 0:
            await self._wake()
        self._park()

    def _park(self) -> None:
        r = self.record
        if self.ended:
            self._finish("succeeded", "The umbrella closed")
            return
        r.status = "waiting"
        end_wait(r)
        r.frontier, r.active = [], []
        self._event("info", "Parked: waiting for sibling events")
        self._save()

    def _finish(self, status: str, why: str) -> None:
        r = self.record
        for s in r.steps:
            if is_in_flight(s.status):
                self._end(s, "cancelled" if status == "cancelled" else "failed")
        r.status = status  # type: ignore[assignment]
        r.frontier, r.active = [], []
        end_wait(r)
        r.finished_at = now_iso()
        r.duration_ms = run_duration_ms(r)
        self._event("run.finished", f"Run {r.seq} {status}: {why}", status=status)
        self._save()

    # ---- the agent ---------------------------------------------------------------------------

    async def _ask(self, step: StepRecord, prompt: str) -> tuple[InspectorOutput | None, str]:
        """One Opus call. (the output, "") or (None, why). A usage limit raises `_UsageLimited`."""
        r = self.record
        req = AgentRequest(
            step_dir=self.paths.step_dir(r.ticket, r.seq, step.id), cwd=self.env.project.root, role="inspector",
            agent_file=None, node_name="Umbrella inspector", system_prompt=inspector.SYSTEM, prompt=prompt,
            model=inspector.MODEL, tools=[], max_turns=MAX_TURNS, timeout_s=TIMEOUT_S, max_budget_usd=CALL_BUDGET_USD,
            output_schema=roles._schema_of(InspectorOutput), ticket=r.ticket, attempt=step.attempt,  # noqa: SLF001
        )
        result: AgentResult = await self.env.ports.agents.run(req, lambda _entry: None)
        r.cost_usd += result.cost_usd or 0.0
        step.cost_usd = result.cost_usd or 0.0
        if result.status == "usage_limited":
            raise _UsageLimited(result.error or "usage limit")
        if result.status != "ok":
            return None, result.error or f"The agent ended with status {result.status}"
        try:
            return InspectorOutput.model_validate(result.structured), ""
        except ValueError as exc:
            return None, f"Invalid answer: {exc}"

    # ---- steps -------------------------------------------------------------------------------

    async def _sub_info(self) -> list[tuple[int, str, str, list[str], int]]:
        gh = self.env.ports.github
        number = int(self.record.ticket)
        out: list[tuple[int, str, str, list[str], int]] = []
        if gh is None:
            return out
        subs = await asyncio.to_thread(gh.list_sub_issues, number)
        for pos, sub in enumerate(subs, start=1):
            try:
                issue = await asyncio.to_thread(ticket_ok.agent_view, self.env.engine, gh, await asyncio.to_thread(gh.get_issue, sub.number))
                blockers = [b.number for b in await asyncio.to_thread(gh.list_blocked_by, sub.number)]
                out.append((sub.number, issue.title, issue.body or "", blockers, pos))
            except Exception as exc:  # noqa: BLE001 - one unreadable ticket must not stop the map
                log.warning("inspector could not read #%s: %s", sub.number, exc)
                out.append((sub.number, sub.title, "", [], pos))
        return out

    async def _map(self) -> None:
        r = self.record
        step = self._begin(MAP)
        subs = await self._sub_info()
        try:
            out, why = await self._ask(step, inspector.map_prompt(subs))
        except _UsageLimited as exc:
            self._end(step, "interrupted", f"Usage limit: {exc}")
            r.steps.remove(step)  # the map is asked again when the limit is over
            r.status, r.started_at = "queued", None
            self._save()
            raise _Held() from exc
        fallback = "# Map\n\n" + "\n".join(f"- #{n} {title} (order {pos})" for n, title, _b, _bl, pos in subs) + "\n"
        text = (out.map_md.strip() + "\n") if out is not None and out.map_md.strip() else fallback
        inspector.write_text(self.paths, r, inspector.MAP, text)
        entry = (out.journal if out is not None and out.journal else why or "Read every sub-ticket and wrote the map.")
        inspector.append_journal(self.paths, r, "Map", f"Read {len(subs)} sub-ticket(s). {entry}")
        self._end(step, "succeeded", f"Map of {len(subs)} sub-ticket(s)")
        if out is None:
            self._event("error", f"The map is a plain list: {why}")
            return
        await self._propose_run_as_one(out, [n for n, *_ in subs])

    async def _propose_run_as_one(self, out: InspectorOutput, subs: list[int]) -> None:
        """The map may already show a tightly coupled umbrella: the same gate and approval as in a wake-up."""
        from .manager import inspector_apply  # local: the actions import the engine, which imports this module

        wanted = [a for a in out.actions if a.kind == "run_as_one"]
        if not wanted:
            return
        kept, dropped = inspector.filter_actions(self.rt, int(self.record.ticket), wanted, subs, {}, {}, inspector_apply.suggestion_known(self.rt))
        for what, why_not in dropped:
            inspector.add_skipped(self.paths, self.record, what, why_not)
        for a in kept:
            line = await inspector_apply.propose_action(self.rt, self.record, a, out.analysis or out.journal or a.reason)
            inspector.append_journal(self.paths, self.record, "Run as one", line)

    async def _wake(self) -> None:
        r = self.record
        events = inspector.unprocessed(self.paths, r)
        if not events:
            return
        step = self._begin(WAKE)
        number = int(r.ticket)
        subs = inspector.subs_of(self.rt, number, r)
        siblings = inspector.sibling_lines(self.rt, subs)
        asked = {q.id for q in umbrella_contract.requests_of(self.env.engine, number, "waiting")}  # the ones the prompt shows
        prompt = inspector.wake_prompt(
            inspector.read_text(self.paths, r, inspector.MAP), inspector.read_text(self.paths, r, inspector.JOURNAL),
            events, siblings, umbrella_contract.request_section(self.env.engine, number),
        )
        try:
            out, why = await self._ask(step, prompt)
        except _UsageLimited as exc:
            r.steps.remove(step)
            self._event("info", f"Usage limit: the wake-up waits ({exc})")
            self._save()
            return  # the events stay unprocessed; `watch` wakes the run again once the limit is over
        await self._settle_contract(number, out, asked)
        summary = f"{len(events)} event(s)"
        sent: list[str] = []
        skipped: list[str] = []
        if out is None:
            inspector.append_journal(self.paths, r, "Wake-up failed", f"{summary} were not read: {why}")
            inspector.add_skipped(self.paths, r, summary, f"the inspector call failed: {why}")
            self._end(step, "failed", why[:200])
            inspector.mark_processed(self.paths, r, len(events))
            return
        facts = {n: inspector.sub_facts(self.rt, n) for n in subs}
        bodies = await self._bodies(subs)
        kept, dropped = inspector.filter_notes(out.notes, subs, facts, bodies, inspector.load_notes(self.paths, r))
        for what, why_not in dropped:
            inspector.add_skipped(self.paths, r, what, why_not)
            skipped.append(f"{what}: {why_not}")
        for item in out.not_acted:
            inspector.add_skipped(self.paths, r, item.what, item.why)
            skipped.append(f"{item.what}: {item.why}")
        from .manager import inspector_apply  # local: the actions import the engine, which imports this module

        for n in kept:
            _note, line = await inspector_apply.propose(self.rt, r, n, out.analysis or out.journal or n.cause)
            sent.append(line)
        kept_actions, dropped_actions = inspector.filter_actions(
            self.rt, number, out.actions, subs, facts, bodies, inspector_apply.suggestion_known(self.rt))
        for what, why_not in dropped_actions:
            inspector.add_skipped(self.paths, r, what, why_not)
            skipped.append(f"{what}: {why_not}")
        for a in kept_actions:
            sent.append(await inspector_apply.propose_action(self.rt, r, a, out.analysis or out.journal or a.reason))
        if out.map_md.strip():
            inspector.write_text(self.paths, r, inspector.MAP, out.map_md.strip() + "\n")
        body = [out.journal or out.analysis or "Looked at the events; nothing to do.", f"Events: {summary}."]
        if sent:
            body.append("Did: " + "; ".join(sent) + ".")
        if skipped:
            body.append("Chose not to act on: " + "; ".join(skipped) + ".")
        inspector.append_journal(self.paths, r, f"Wake-up {step.attempt}", "\n\n".join(body))
        inspector.mark_processed(self.paths, r, len(events))
        self._end(step, "succeeded", f"{summary}; {len(sent)} thing(s) done")

    async def _settle_contract(self, number: int, out: InspectorOutput | None, asked: set[str]) -> None:
        """#1527: record the answers to the waiting contract change requests (no answer, or a failed call, is a refusal: the
        contract stays), then write the accepted ones; each decision goes to the umbrella log with both texts and the reason."""
        from .. import autonomous  # late: it imports the runtime

        if not asked:
            return
        done = umbrella_contract.settle(self.env.engine, number, out.contract_decisions if out is not None else [], asked)
        for q in done:
            if q.state == "refused":
                autonomous.log_event(
                    self.rt, number, "contract",
                    f"Change of {q.promise} from #{q.ticket} refused. Old text: {q.old_text!r}. Asked text: {q.new_text!r}. "
                    f"Why asked: {q.why}. Why refused: {q.reason}", ticket=q.ticket)
        if any(q.state == "accepted" for q in done):
            try:
                await umbrella_contract.write_accepted(self.rt, number, str(integration.state(self.env.engine, number).get("branch") or integration.branch_name(number)))
            except Exception:  # noqa: BLE001 - the next pass of the umbrella finishes it
                log.warning("umbrella %s: the accepted contract change is not written yet", number, exc_info=True)

    async def _bodies(self, subs: list[int]) -> dict[int, str]:
        gh = self.env.ports.github
        out: dict[int, str] = {}
        if gh is None:
            return out
        for n in subs:
            try:
                out[n] = (await asyncio.to_thread(ticket_ok.agent_view, self.env.engine, gh, await asyncio.to_thread(gh.get_issue, n))).body or ""
            except Exception:  # noqa: BLE001 - the plan is the evidence; the body only adds to it
                out[n] = ""
        return out


class _UsageLimited(Exception):
    """The Claude usage limit is on: the call is made again later."""


class _Held(Exception):
    """The run goes back to the queue (a usage limit before the first call)."""
