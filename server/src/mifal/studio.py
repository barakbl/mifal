"""Studio jobs of a parked design run (docs/design-studio.md).

A job is one short one-shot agent call for a parked run: it starts at once, outside the run queue and the run's slot.
It is recorded in `RunRecord.studio_jobs` (a step-like entry with model, cost and prompt/output files under
`design/jobs/<id>/`) and counted against the run budget (`RunRecord.studio_budget_usd`, default $10).

The budget is held back when a job starts (its cap), so jobs started in parallel cannot go over it together; the real
cost replaces the hold when the job ends. At the cap the studio pauses and asks to raise the budget.

Every change of the record happens without an `await` between the load and the save, so no lock is needed: the run
files are the truth and the event loop is the only writer."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from . import design_brief
from .config import Project
from .runtime import design_state
from .runtime.paths import OUTPUT_MD, PROMPT_MD, RuntimePaths
from .runtime.ports import AgentRequest, AgentResult, AgentRunner
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.runindex import RunIndex, append_event, now_iso, save_record
from .runtime.trace import TraceWriter
from .runtime.status_comment import review_comment_url
from .schemas import BriefState, RunRecord, SaveBriefRequest, StartStudioJobRequest, StudioJob, StudioState
from .settings import load_settings

log = logging.getLogger("mifal.studio")

#: a budget below this is used up (float dust)
_EPS = 0.0005


class StudioError(Exception):
    """A studio request that cannot be served. `reason` is a stable code for the web."""

    status = 409
    reason = "studio_error"


class NotAStudioRun(StudioError):
    status = 404
    reason = "not_a_design_run"


class StudioClosed(StudioError):
    reason = "studio_closed"


class StudioBudgetExceeded(StudioError):
    status = 402
    reason = "budget_exhausted"


def spent_usd(record: RunRecord) -> float:
    """What the jobs cost: the real cost of finished ones plus the held back cap of running ones."""
    return round(sum(j.cap_usd if j.status == "running" else j.cost_usd for j in record.studio_jobs), 6)


def remaining_usd(record: RunRecord) -> float:
    return max(0.0, round(record.studio_budget_usd - spent_usd(record), 6))


def is_design_run(record: RunRecord) -> bool:
    return any(s.node_type == "studio" for s in record.steps)


def studio_step(record: RunRecord) -> Any:
    return next((s for s in record.steps if s.node_type == "studio"), None)


def state_of(record: RunRecord, paths: RuntimePaths) -> StudioState:
    step = studio_step(record)
    if step is None:
        raise NotAStudioRun("this run has no design studio")
    spent = spent_usd(record)
    return StudioState(
        ticket=record.ticket, seq=record.seq, status=record.status, stage=step.node_name,
        budget_usd=record.studio_budget_usd, spent_usd=spent, remaining_usd=remaining_usd(record),
        paused=remaining_usd(record) <= _EPS, jobs=list(record.studio_jobs),
        options=design_state.list_options(paths.design_dir(record.ticket, record.seq)),
        has_brief=(paths.design_dir(record.ticket, record.seq) / design_state.BRIEF_MD).is_file(),
    )


def _parked_step(record: RunRecord) -> Any:
    step = studio_step(record)
    if step is None:
        raise NotAStudioRun("this run has no design studio")
    if record.status != "waiting" or step.status != "waiting":
        raise StudioClosed("the design is closed")
    return step


class BriefInvalid(StudioError):
    status = 422
    reason = "brief_invalid"


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Studio:
    """The studio of one repo: jobs and budget of its parked design runs."""

    def __init__(self, project: Project, index: RunIndex, agents: AgentRunner, bus: Any, github: Any = None) -> None:
        self.project = project
        self.paths = RuntimePaths(project)
        self.index = index
        self.agents = agents
        self.bus = bus
        self.github = github  # None: the brief is saved but no comment is posted

    # -- reads ---------------------------------------------------------------------------------

    def latest(self, number: int) -> RunRecord:
        record = self.index.latest_for_issue(number)
        if record is None or not is_design_run(record):
            raise NotAStudioRun(f"#{number} has no design run")
        return record

    def state(self, number: int) -> StudioState:
        return state_of(self.latest(number), self.paths)

    def get_brief(self, number: int) -> BriefState:
        record = self.latest(number)
        design = self.paths.design_dir(record.ticket, record.seq)
        md = design / design_state.BRIEF_MD
        if not md.is_file():
            return BriefState(has_demos=bool(design_state.list_options(design)))
        meta = self._meta(design)
        text = md.read_text(encoding="utf-8")
        has_ui = meta.get("has_ui")
        return BriefState(
            markdown=text, has_ui=has_ui if isinstance(has_ui, bool) else design_brief.parse_brief(text)[1] is not False,
            comment_url=review_comment_url(record.issue.url if record.issue else None, record.brief_comment_id),
            has_demos=bool(design_state.list_options(design)), updated_at=meta.get("updated_at"),
        )

    @staticmethod
    def _meta(design: Path) -> dict[str, Any]:
        try:
            data = json.loads((design / design_state.BRIEF_META_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    # -- writes --------------------------------------------------------------------------------

    def save_brief(self, number: int, req: SaveBriefRequest) -> BriefState:
        """Approve the brief: write `design/brief.md`, then post it on the issue (or update that comment in place).

        After demos exist the edit is also appended to `brief.changes.json`: a change request for the editing stage."""
        record = self.latest(number)
        _parked_step(record)
        missing = design_brief.missing_sections(req.markdown)
        if missing:
            raise BriefInvalid("the brief is missing the sections: " + ", ".join(missing))
        red = project_redactor(self.project)
        text = red.text(req.markdown).strip() + "\n"
        design = self.paths.design_dir(record.ticket, record.seq)
        design_state.ensure_design_dirs(design)
        had_brief = (design / design_state.BRIEF_MD).is_file()
        at = now_iso()
        _write_atomic(design / design_state.BRIEF_MD, text)
        _write_atomic(design / design_state.BRIEF_META_JSON, json.dumps({"has_ui": req.has_ui, "updated_at": at}) + "\n")
        has_demos = bool(design_state.list_options(design))
        if has_demos and had_brief:
            changes_file = design / design_state.BRIEF_CHANGES_JSON
            try:
                changes = json.loads(changes_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                changes = []
            if not isinstance(changes, list):
                changes = []
            changes.append({"at": at, "markdown": text})
            _write_atomic(changes_file, json.dumps(changes, indent=2) + "\n")
        comment_id = self._post_comment(record, design_brief.comment_body(record.ticket, record.seq, text))
        # The GitHub call can take a while and this route runs in a thread: reload so a job that finished meanwhile is kept.
        record = self.latest(number)
        if comment_id is not None:
            record.brief_comment_id = comment_id
        self._save(
            record, "Design brief approved" if not (has_demos and had_brief) else "Design brief changed after demos exist",
            "studio.brief.changed" if has_demos and had_brief else "studio.brief.saved", has_ui=req.has_ui,
        )
        return self.get_brief(number)

    def _post_comment(self, record: RunRecord, body: str) -> int | None:
        """Create the brief comment, or update it in place; a deleted one is created again. Without a GitHub port: nothing."""
        if self.github is None:
            return None
        number = int(record.ticket)
        if record.brief_comment_id is not None:
            try:
                self.github.update_comment(record.brief_comment_id, body)
                return record.brief_comment_id
            except Exception as exc:  # noqa: BLE001  gone (404) or a hiccup: post a fresh one instead
                log.info("studio: cannot update brief comment %s: %s", record.brief_comment_id, exc)
        try:
            return self.github.create_comment(number, body)
        except Exception as exc:  # noqa: BLE001
            log.warning("studio: cannot post the design brief on #%s: %s", number, exc)
            raise StudioError(f"The brief is saved, but posting it on the issue failed: {exc}") from exc

    def raise_budget(self, number: int, budget_usd: float) -> StudioState:
        record = self.latest(number)
        if budget_usd <= record.studio_budget_usd:
            raise StudioError(f"the budget is ${record.studio_budget_usd:.2f}; it can only be raised")
        record.studio_budget_usd = round(budget_usd, 2)
        self._save(record, f"Studio budget raised to ${record.studio_budget_usd:.2f}", "studio.budget")
        return state_of(record, self.paths)

    async def start_job(self, number: int, req: StartStudioJobRequest) -> StudioJob:
        """Run one job to its end and return its entry. Raises `StudioBudgetExceeded` at the cap."""
        record = self.latest(number)
        _parked_step(record)
        remaining = remaining_usd(record)
        if remaining <= _EPS:
            raise StudioBudgetExceeded(
                f"the run budget of ${record.studio_budget_usd:.2f} is used up: the studio is paused; raise it to go on"
            )
        settings = load_settings(self.project)
        job = StudioJob(
            id=f"j{len(record.studio_jobs) + 1}", kind=req.kind, model=req.model or settings.default_model,
            started_at=now_iso(), cap_usd=round(min(req.max_budget_usd, remaining), 6),
        )
        design = self.paths.design_dir(record.ticket, record.seq)
        jdir = design_state.job_dir(design, job.id)
        jdir.mkdir(parents=True, exist_ok=True)
        red = project_redactor(self.project)
        red.write_text(jdir / PROMPT_MD, (req.system_prompt + "\n\n---\n\n" if req.system_prompt else "") + req.prompt)
        job.prompt_file = f"jobs/{job.id}/{PROMPT_MD}"
        record.studio_jobs.append(job)
        self._save(record, f"Studio job {job.id} ({job.kind}) started", "studio.job.started", job=job.id)

        worktree = self.paths.worktree(record.ticket)
        cwd = worktree if worktree.is_dir() else self.paths.run_dir(record.ticket, record.seq)
        writer = TraceWriter(jdir, red)
        t0 = time.monotonic()
        result: AgentResult | None = None
        error: str | None = None
        try:
            result = await self.agents.run(AgentRequest(
                step_dir=jdir, cwd=cwd, role="researcher", agent_file=None, node_name=f"Studio: {job.kind}",
                system_prompt=req.system_prompt, prompt=req.prompt, model=job.model or settings.default_model,
                tools=list(READ_ONLY_TOOLS), max_turns=req.max_turns, timeout_s=req.timeout_s,
                max_budget_usd=job.cap_usd, effort="low", ticket=record.ticket,
            ), writer.sink)
        except BaseException as exc:  # incl. a cancelled request: the held back budget must not stay held
            error = f"{type(exc).__name__}: {exc}"
            self._finish(number, record.seq, job.id, None, error, int((time.monotonic() - t0) * 1000), jdir)
            raise
        finally:
            writer.close()
        return self._finish(number, record.seq, job.id, result, None, int((time.monotonic() - t0) * 1000), jdir)

    # -- internals -----------------------------------------------------------------------------

    def _finish(
        self, number: int, seq: int, job_id: str, result: AgentResult | None, error: str | None, duration_ms: int,
        jdir: Path,
    ) -> StudioJob:
        record = self.index.load(str(number), seq)  # fresh: the budget may have been raised meanwhile
        job = next(j for j in record.studio_jobs if j.id == job_id)
        job.ended_at = now_iso()
        job.duration_ms = duration_ms
        if result is not None:
            job.cost_usd = round(result.cost_usd, 6)
            job.num_turns = result.num_turns
            job.model = result.model or job.model
            red = project_redactor(self.project)
            red.write_text(jdir / OUTPUT_MD, result.text or "")
            job.output_file = f"jobs/{job.id}/{OUTPUT_MD}"
            job.status = "succeeded" if result.status == "ok" else "failed"
            if result.status != "ok":
                job.error = result.error or result.limit or result.status
        else:
            job.cost_usd = 0.0
            job.status, job.error = "failed", error
        job.error = project_redactor(self.project).text(job.error) if job.error else None
        record.cost_usd = round(record.cost_usd + job.cost_usd, 6)
        self._save(
            record, f"Studio job {job.id} {job.status} (${job.cost_usd:.2f})", "studio.job.finished", job=job.id,
            status=job.status, cost_usd=job.cost_usd,
        )
        return job

    def _save(self, record: RunRecord, message: str, type_: str, **data: Any) -> None:
        save_record(self.paths, record)
        append_event(self.paths, record.ticket, record.seq, "info", message, studio=type_, **data)
        self.index.upsert(record)
        self.bus.run(record.ticket, record.seq)
