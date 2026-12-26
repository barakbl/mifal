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
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import ticket_ok
from .config import Project
from . import design_answers as dans
from .design_brief import (
    BRIEF_MARKER, DECIDED_HEADING, OWNER_CORRECTED, SURFACE_RE, add_to_section, answers as brief_answers, brief_sha, is_corrected,
    is_designer_decided, keep_answers, parse_brief_markdown, remove_from_section, set_answer, surface_questions, with_has_ui,
)
from .runtime import design_state
from .design_jobtrace import with_progress
from .runtime.paths import OUTPUT_MD, PROMPT_MD, RuntimePaths
from .runtime.ports import AgentRequest, AgentResult, AgentRunner
from .runtime.redact import project_redactor
from .runtime.roles import READ_ONLY_TOOLS
from .runtime.status_comment import review_comment_url
from .runtime.runindex import RunIndex, append_event, now_iso, save_record
from .runtime.trace import TraceWriter
from .schemas import AnswerItem, ApproveBriefRequest, BriefState, RunRecord, SaveBriefRequest, StartStudioJobRequest, StudioJob, StudioJobPhase, StudioState
from .settings import load_settings

log = logging.getLogger("mifal.studio")
#: the most of the issue body that reaches the studio page (and the feature grill)
ISSUE_BODY_MAX = 60_000
ISSUE_BODY_TTL = 60.0  # seconds a read issue body is reused

#: a budget below this is used up (float dust)
_EPS = 0.0005


class StudioError(Exception):
    """A studio request that cannot be served. `reason` is a stable code for the web."""

    status = 409
    reason = "studio_error"


class BadAnswer(StudioError):
    status = 422
    reason = "bad_answer"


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
        paused=remaining_usd(record) <= _EPS, jobs=with_progress(list(record.studio_jobs), paths.design_dir(record.ticket, record.seq)),
        options=design_state.list_options(paths.design_dir(record.ticket, record.seq)),
        title=(record.issue.title if record.issue else "") or "",
    )


def _parked_step(record: RunRecord) -> Any:
    step = studio_step(record)
    if step is None:
        raise NotAStudioRun("this run has no design studio")
    if record.status != "waiting" or step.status != "waiting":
        raise StudioClosed("the design is closed")
    return step


class Studio:
    """The studio of one repo: jobs and budget of its parked design runs."""

    def __init__(self, project: Project, index: RunIndex, agents: AgentRunner, bus: Any, github: Any = None, engine: Any = None) -> None:
        self.project = project
        self.paths = RuntimePaths(project)
        self.index = index
        self.agents = agents
        self.bus = bus
        self.github = github
        self.engine = engine  # the repo's database: another author's text is read as the owner OK'd it (ticket_ok)
        self._bodies: dict[int, tuple[float, str]] = {}

    # -- reads ---------------------------------------------------------------------------------

    def latest(self, number: int) -> RunRecord:
        record = self.index.latest_for_issue(number)
        if record is None or not is_design_run(record):
            raise NotAStudioRun(f"#{number} has no design run")
        return record

    def state(self, number: int) -> StudioState:
        state = state_of(self.latest(number), self.paths)
        state.body = self._issue_body(number)
        return state

    def _issue_body(self, number: int) -> str:
        """The design issue's body (the feature grill's starting text); empty when GitHub cannot be reached."""
        if self.github is None:
            return ""
        # The page polls this route and each read costs several GitHub calls: keep the body for a short while.
        cached = self._bodies.get(number)
        if cached is not None and time.monotonic() - cached[0] < ISSUE_BODY_TTL:
            return cached[1]
        try:
            issue = self.github.get_issue(number)
            if self.engine is not None:
                issue = ticket_ok.agent_view(self.engine, self.github, issue)
            body = str(issue.body or "")[:ISSUE_BODY_MAX]
        except Exception:  # noqa: BLE001 - the studio page works without the body
            log.warning("studio: the body of issue #%s could not be read", number, exc_info=True)
            return cached[1] if cached is not None else ""
        self._bodies[number] = (time.monotonic(), body)
        return body

    def set_selfcheck(self, number: int, seq: int, job_id: str, settled: list[dict[str, Any]]) -> None:
        """Save the settled outcome of each item the self-check looked at, on the job."""
        record = self.index.load(str(number), seq)
        job = next((j for j in record.studio_jobs if j.id == job_id), None)
        if job is not None:
            job.selfcheck = settled
            self._save(record, f"Studio job {job.id} self-check settled {len(settled)} items", "studio.job.phase", job=job.id)

    def _meta(self, design: Path) -> dict[str, Any]:
        try:
            data = json.loads((design / design_state.BRIEF_META_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _brief_state(self, record: RunRecord) -> BriefState:
        design = self.paths.design_dir(record.ticket, record.seq)
        meta = self._meta(design)
        try:
            markdown = (design / design_state.BRIEF_MD).read_text(encoding="utf-8")
        except OSError:
            markdown = ""
        return BriefState(
            markdown=markdown, has_ui=bool(meta.get("has_ui", True)), approved=bool(meta.get("approved")),
            comment_url=meta.get("comment_url"), demos_exist=any(o["versions"] for o in design_state.list_options(design)),  # type: ignore[union-attr]
            surface_questions=surface_questions(markdown),
            designer_answers=dans.for_option(design, picked) if (picked := self._picked_option(design)) else {},
        )

    def get_brief(self, number: int) -> BriefState:
        return self._brief_state(self.latest(number))

    def _write_brief(self, record: RunRecord, markdown: str, has_ui: bool, approved: bool, extra: dict[str, Any]) -> str:
        design = self.paths.design_dir(record.ticket, record.seq)
        design.mkdir(parents=True, exist_ok=True)
        text = project_redactor(self.project).text(with_has_ui(markdown, has_ui))
        (design / design_state.BRIEF_MD).write_text(text, encoding="utf-8")
        meta = {**self._meta(design), "has_ui": has_ui, "approved": approved, **extra}
        (design / design_state.BRIEF_META_JSON).write_text(json.dumps(meta), encoding="utf-8")
        return text

    def save_brief(self, number: int, req: SaveBriefRequest) -> BriefState:
        """Save an edit of the brief. An approved brief that changes is no longer the one on the issue."""
        record = self.latest(number)
        _parked_step(record)
        prior = self._brief_state(record)
        markdown = keep_answers(prior.markdown, req.markdown)
        parse_brief_markdown(markdown)  # lenient: only proves it is text we can read
        changed = prior.markdown != with_has_ui(markdown, req.has_ui)
        self._write_brief(record, markdown, req.has_ui, prior.approved and not changed, {})
        append_event(self.paths, record.ticket, record.seq, "info", "Design brief saved", studio="studio.brief.saved")
        self.bus.run(record.ticket, record.seq)
        return self._brief_state(record)

    def add_decision(self, number: int, line: str, heading: str = DECIDED_HEADING) -> None:
        """Write a "Decided: ..." bullet into the brief (under `heading`)."""
        self.add_decisions(number, [line], heading)

    def add_decisions(self, number: int, lines: list[str], heading: str = DECIDED_HEADING) -> None:
        """Write bullets into the brief section `heading` (and into every version's brief snapshot, so it is no brief
        change and asks for no "Apply brief edit"). The approved flag stays; the issue comment is updated once, best effort."""
        record = self.latest(number)
        _parked_step(record)
        design = self.paths.design_dir(record.ticket, record.seq)
        red = project_redactor(self.project)
        lines = [red.text(ln) for ln in lines]
        brief = design / design_state.BRIEF_MD
        try:
            old = brief.read_text(encoding="utf-8")
        except OSError:
            old = ""
        new = old
        for line in lines:
            new = add_to_section(new, heading, line)
        if new != old:
            brief.write_text(new, encoding="utf-8")
        for snap in sorted((design / "briefs").glob("*.md")):
            text = snap.read_text(encoding="utf-8")
            updated = text
            for line in lines:
                updated = add_to_section(updated, heading, line)
            if updated != text:
                snap.write_text(updated, encoding="utf-8")
        meta = self._meta(design)
        comment_id = meta.get("comment_id")
        if new != old and meta.get("approved") and isinstance(comment_id, int) and self.github is not None:
            try:
                self.github.update_comment(comment_id, f"{BRIEF_MARKER}\n{new}")
            except Exception as exc:  # noqa: BLE001 - the decision is saved; the comment catches up on the next approval
                log.warning("studio: could not update the brief comment %s for #%s: %s", comment_id, number, exc)

    def remove_decisions(self, number: int, lines: list[str], heading: str = DECIDED_HEADING) -> None:
        """Take bullets out of the brief section `heading` (and out of every version's brief snapshot): the undo of
        `add_decisions`. It is no brief change either; the issue comment is updated once, best effort."""
        record = self.latest(number)
        _parked_step(record)
        design = self.paths.design_dir(record.ticket, record.seq)
        red = project_redactor(self.project)
        lines = [red.text(ln) for ln in lines]

        def strip(text: str) -> str:
            for line in lines:
                text = remove_from_section(text, heading, line)
            return text

        brief = design / design_state.BRIEF_MD
        try:
            old = brief.read_text(encoding="utf-8")
        except OSError:
            old = ""
        new = strip(old)
        if new != old:
            brief.write_text(new, encoding="utf-8")
        for snap in sorted((design / "briefs").glob("*.md")):
            text = snap.read_text(encoding="utf-8")
            updated = strip(text)
            if updated != text:
                snap.write_text(updated, encoding="utf-8")
        meta = self._meta(design)
        comment_id = meta.get("comment_id")
        if new != old and meta.get("approved") and isinstance(comment_id, int) and self.github is not None:
            try:
                self.github.update_comment(comment_id, f"{BRIEF_MARKER}\n{new}")
            except Exception as exc:  # noqa: BLE001 - the undo is saved; the comment catches up on the next approval
                log.warning("studio: could not update the brief comment %s for #%s: %s", comment_id, number, exc)

    def save_answers(self, number: int, items: list[AnswerItem]) -> BriefState:
        """Write the answers to the open questions into `## Answers` of the brief and of every version's brief snapshot
        (no brief change: the approved flag stays). A question that is not an open question of the brief is refused."""
        record = self.latest(number)
        _parked_step(record)
        design = self.paths.design_dir(record.ticket, record.seq)
        red = project_redactor(self.project)
        brief = design / design_state.BRIEF_MD
        try:
            old = brief.read_text(encoding="utf-8")
        except OSError:
            old = ""
        known = parse_brief_markdown(old).open_questions
        for it in items:
            if it.question not in known:
                raise BadAnswer(f"{it.question!r} is not an open question of the brief")
            if it.coder_decides and it.designer_decides:
                raise BadAnswer("choose one of coder_decides and designer_decides")
            if not it.coder_decides and not it.designer_decides and not it.answer.strip():
                raise BadAnswer(f"answer {it.question!r}, or leave it to the designer")
            if it.coder_decides and SURFACE_RE.search(it.question):
                raise BadAnswer(f"{it.question!r} asks for the surface (a modal or a full window): that is a design decision, choose one")
        option = self._picked_option(design)

        def write(text: str) -> str:
            for it in items:
                if it.designer_decides:
                    dans.remember_constraint(design, it.question, red.text(it.constraint))
                    text = set_answer(text, it.question, "", constraint=red.text(it.constraint), designer_decides=True)
                    continue
                if it.coder_decides:
                    text = set_answer(text, it.question, "", True, red.text(it.constraint))
                    continue
                mine = red.text(it.answer)
                before = brief_answers(text).get(it.question, "")
                if is_designer_decided(before) or is_corrected(before):  # the owner changes what the designer said
                    text = set_answer(text, it.question, OWNER_CORRECTED + " ".join(mine.split()).replace("→", "->"), raw=True)
                else:
                    text = set_answer(text, it.question, mine)
            if option is not None and any(it.designer_decides for it in items):
                data = dans.read(design)
                text = dans.merge(text, dans.for_option(design, option), data["constraints"])
            return text

        self._write_answer_text(record, design, old, write)
        self.bus.run(record.ticket, record.seq)
        return self._brief_state(record)

    def _picked_option(self, design: Path) -> str | None:
        """The option whose designer answers stand in the brief: the picked one, or the only one built."""
        data = design_state.read_json(design / design_state.OPTIONS_JSON, {})
        picked = data.get("picked") if isinstance(data, dict) else None
        if isinstance(picked, str) and picked:
            return picked
        built = [str(o["id"]) for o in design_state.list_options(design) if o["versions"]]
        return built[0] if len(built) == 1 else None

    def _write_answer_text(self, record: RunRecord, design: Path, old: str, write: Any) -> str:
        """Write `write(text)` as the brief, into every version's brief snapshot and (when approved) the issue comment. Answers
        are not a brief change: a round that was made from the old brief is stamped with the new one."""
        brief = design / design_state.BRIEF_MD
        new = write(old)
        if new != old:
            brief.write_text(new, encoding="utf-8")
            self._restamp_rounds(design, old, new)
        for snap in sorted((design / "briefs").glob("*.md")):
            text = snap.read_text(encoding="utf-8")
            if (updated := write(text)) != text:
                snap.write_text(updated, encoding="utf-8")
        meta = self._meta(design)
        comment_id = meta.get("comment_id")
        if new != old and meta.get("approved") and isinstance(comment_id, int) and self.github is not None:
            try:
                self.github.update_comment(comment_id, f"{BRIEF_MARKER}\n{new}")
            except Exception as exc:  # noqa: BLE001 - the answers are saved; the comment catches up on the next approval
                log.warning("studio: could not update the brief comment %s for #%s: %s", comment_id, record.ticket, exc)
        return new

    @staticmethod
    def _restamp_rounds(design: Path, old: str, new: str) -> None:
        """A round whose brief fingerprint is the old brief's gets the new one: an answer is not a brief change."""
        data = design_state.read_json(design / design_state.OPTIONS_JSON, {})
        rounds = data.get("rounds") if isinstance(data, dict) else None
        if not isinstance(rounds, list):
            return
        before, after, hit = brief_sha(old), brief_sha(new), False
        for r in rounds:
            if isinstance(r, dict) and r.get("brief_sha") == before:
                r["brief_sha"], hit = after, True
        if hit:
            design_state.write_json(design / design_state.OPTIONS_JSON, data)

    def sync_answers(self, number: int, option: str) -> None:
        """Write the designer's answers of `option` into the brief (the pick, a build or an Apply of the picked option)."""
        record = self.latest(number)
        design = self.paths.design_dir(record.ticket, record.seq)
        try:
            old = (design / design_state.BRIEF_MD).read_text(encoding="utf-8")
        except OSError:
            return
        data = dans.read(design)
        mine = dans.for_option(design, option)
        self._write_answer_text(record, design, old, lambda text: dans.merge(text, mine, data["constraints"]))
        self.bus.run(record.ticket, record.seq)

    def approve_brief(self, number: int, req: ApproveBriefRequest) -> BriefState:
        """Save `design/brief.md` and post it on the design issue: a marked comment, updated in place on later approvals."""
        record = self.latest(number)
        _parked_step(record)
        if self.github is None:
            raise StudioError("GitHub is not available")
        design = self.paths.design_dir(record.ticket, record.seq)
        # Not approved until the comment is on the issue: a failed post leaves the brief open to a retry.
        text = self._write_brief(record, keep_answers(self._brief_state(record).markdown, req.markdown), req.has_ui, False, {})
        body = f"{BRIEF_MARKER}\n{text}"
        meta = self._meta(design)
        comment_id = meta.get("comment_id")
        if isinstance(comment_id, int):
            try:
                self.github.update_comment(comment_id, body)
            except Exception as exc:  # noqa: BLE001 - only a deleted comment (404) falls back to a new one
                if "404" not in str(exc):
                    raise
                log.info("studio: brief comment %s is gone: %s", comment_id, exc)
                comment_id = None
        if not isinstance(comment_id, int):
            comment_id = self.github.create_comment(int(record.ticket), body)
        url = review_comment_url(record.issue.url if record.issue else None, comment_id)
        meta.update(comment_id=comment_id, comment_url=url, has_ui=req.has_ui, approved=True)
        tmp = design / (design_state.BRIEF_META_JSON + ".tmp")
        tmp.write_text(json.dumps(meta), encoding="utf-8")
        tmp.replace(design / design_state.BRIEF_META_JSON)
        append_event(self.paths, record.ticket, record.seq, "info", "Design brief approved", studio="studio.brief.approved")
        self.bus.run(record.ticket, record.seq)
        return self._brief_state(record)

    # -- writes --------------------------------------------------------------------------------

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
        settings = load_settings(self.project)
        job, jdir = self.begin_job(
            number, kind=req.kind, prompt=req.prompt, system_prompt=req.system_prompt,
            model=req.model or settings.default_model, max_budget_usd=req.max_budget_usd,
        )
        worktree = self.paths.worktree(record.ticket)
        cwd = worktree if worktree.is_dir() else self.paths.run_dir(record.ticket, record.seq)
        done, _ = await self.execute_job(
            number, record.seq, job, jdir, role="researcher", agent_file=None, cwd=cwd, tools=list(READ_ONLY_TOOLS),
            system_prompt=req.system_prompt, prompt=req.prompt, max_turns=req.max_turns, timeout_s=req.timeout_s,
            effort="low",
        )
        return done

    def studio_settings(self, record: RunRecord) -> Any:
        """The studio step of the board's ACTIVE workflow version (not the version the run started on); None when there is none."""
        if not record.workflow_id:
            return None
        from .workflows import WorkflowNotFound, WorkflowStore
        try:
            version = WorkflowStore(self.project).active(record.workflow_id)
        except WorkflowNotFound:
            return None
        if version is None:
            return None
        return next((n for n in version.graph.nodes if n.type == "studio"), None)

    def begin_job(
        self, number: int, *, kind: str, prompt: str, system_prompt: str, model: str | None, max_budget_usd: float,
        option: str | None = None, version: str | None = None, effort: str | None = None,
    ) -> tuple[StudioJob, Path]:
        """Record a running job and hold its cap back from the budget (synchronously, so a request can refuse at once)."""
        record = self.latest(number)
        _parked_step(record)
        remaining = remaining_usd(record)
        if remaining <= _EPS:
            raise StudioBudgetExceeded(
                f"the run budget of ${record.studio_budget_usd:.2f} is used up: the studio is paused; raise it to go on"
            )
        job = StudioJob(
            id=f"j{len(record.studio_jobs) + 1}", kind=kind, model=model or load_settings(self.project).default_model, effort=effort,
            started_at=now_iso(), phase="starting", phase_at=now_iso(), cap_usd=round(min(max_budget_usd, remaining), 6), option=option, version=version,
        )
        design = self.paths.design_dir(record.ticket, record.seq)
        jdir = design_state.job_dir(design, job.id)
        jdir.mkdir(parents=True, exist_ok=True)
        project_redactor(self.project).write_text(
            jdir / PROMPT_MD, (system_prompt + "\n\n---\n\n" if system_prompt else "") + prompt,
        )
        job.prompt_file = f"jobs/{job.id}/{PROMPT_MD}"
        record.studio_jobs.append(job)
        self._save(record, f"Studio job {job.id} ({job.kind}) started", "studio.job.started", job=job.id)
        return job, jdir

    async def execute_job(
        self, number: int, seq: int, job: StudioJob, jdir: Path, *, role: Any, agent_file: str | None, cwd: Path,
        tools: list[str], system_prompt: str, prompt: str, max_turns: int, timeout_s: int, effort: str | None,
        output_schema: dict[str, Any] | None = None, read_dirs: Sequence[Path] | None = None,
        images: Sequence[Path] | None = None, again: bool = False,
    ) -> tuple[StudioJob, AgentResult | None]:
        """Run the agent of a begun job and record its end (cost replaces the hold). Returns the entry and the result.

        `again` (#612, the designer's self-check): a second pass inside the same job. Its trace goes to `jdir/selfcheck`, its
        cost is added to the job's, it gets what is left of the job's cap, and it never changes the job's status."""
        if again:
            self.set_phase(number, seq, job.id, "selfcheck")
            jdir = jdir / "selfcheck"
        else:
            self.set_phase(number, seq, job.id, "working")
        if again:
            jdir.mkdir(parents=True, exist_ok=True)
        cap = round(max(job.cap_usd - job.cost_usd, 0.0), 6) if again else job.cap_usd
        writer = TraceWriter(jdir, project_redactor(self.project))
        t0 = time.monotonic()
        try:
            result = await self.agents.run(AgentRequest(
                step_dir=jdir, cwd=cwd, role=role, agent_file=agent_file, node_name=f"Studio: {job.kind}",
                system_prompt=system_prompt, prompt=prompt, model=job.model or load_settings(self.project).default_model,
                tools=tools, max_turns=max_turns, timeout_s=timeout_s, max_budget_usd=cap, effort=effort,
                output_schema=output_schema, ticket=str(number), read_dirs=list(read_dirs or []), images=list(images or []),
            ), writer.sink)
        except BaseException as exc:  # incl. a cancelled request: the held back budget must not stay held
            error = f"{type(exc).__name__}: {exc}"
            self._finish(number, seq, job.id, None, error, int((time.monotonic() - t0) * 1000), jdir, again=again)
            raise
        finally:
            writer.close()
        return self._finish(number, seq, job.id, result, None, int((time.monotonic() - t0) * 1000), jdir, again=again), result

    def set_applying(self, number: int, seq: int, job_id: str, count: int) -> None:
        """An apply job: how many changes it carries (the page says "Applying 15 changes")."""
        record = self.index.load(str(number), seq)
        job = next((j for j in record.studio_jobs if j.id == job_id), None)
        if job is not None:
            job.applying = count
            self._save(record, f"Studio job {job.id} applies {count} changes", "studio.job.applying", job=job.id, applying=count)

    def set_phase(self, number: int, seq: int, job_id: str, phase: StudioJobPhase) -> None:
        """Move a job to the next phase of what the page shows (#663)."""
        record = self.index.load(str(number), seq)
        job = next((j for j in record.studio_jobs if j.id == job_id), None)
        if job is None or job.phase == phase:
            return
        job.phase, job.phase_at = phase, now_iso()
        self._save(record, f"Studio job {job.id} phase: {phase}", "studio.job.phase", job=job.id, phase=phase)

    def fail_job(self, number: int, seq: int, job_id: str, reason: str) -> StudioJob:
        """A job whose agent run ended but whose result could not be used: the cost stays, the entry says failed."""
        record = self.index.load(str(number), seq)
        job = next(j for j in record.studio_jobs if j.id == job_id)
        if job.status == "running":  # interrupted: nothing was recorded yet
            job.ended_at = now_iso()
            job.cost_usd = 0.0
        job.status = "failed"
        job.phase, job.phase_at = "failed", now_iso()
        job.error = project_redactor(self.project).text(reason)[:2000]
        self._save(record, f"Studio job {job.id} failed: {job.error}", "studio.job.finished", job=job.id, status="failed", cost_usd=job.cost_usd)
        return job

    # -- internals -----------------------------------------------------------------------------

    def _finish(
        self, number: int, seq: int, job_id: str, result: AgentResult | None, error: str | None, duration_ms: int,
        jdir: Path, again: bool = False,
    ) -> StudioJob:
        record = self.index.load(str(number), seq)  # fresh: the budget may have been raised meanwhile
        job = next(j for j in record.studio_jobs if j.id == job_id)
        if again:  # a second pass: only its cost counts
            extra = round(min(result.cost_usd, max(job.cap_usd - job.cost_usd, 0.0)), 6) if result is not None else 0.0  # within the cap
            job.cost_usd = round(job.cost_usd + extra, 6)
            record.cost_usd = round(record.cost_usd + extra, 6)
            self._save(record, f"Studio job {job.id} self-check (${extra:.2f})", "studio.job.selfcheck", job=job.id, cost_usd=extra)
            return job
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
        if job.status == "failed":
            job.phase, job.phase_at = "failed", now_iso()
        elif job.option is None:  # a demo job goes on (self-check, screenshots) and ends its phase itself
            job.phase, job.phase_at = "done", now_iso()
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

