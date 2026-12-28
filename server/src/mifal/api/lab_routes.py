"""The Lab's experiments (#1385, docs/lab.md): list, create, read, edit a draft, submit, approve, stop, decide, new version.
Every route answers 404 `reason: feature_off` while the toggle `mifal-1384-lab` is off. All rules live in `mifal.lab`."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request, Response

from .. import lab, lab_bench, lab_blocks, lab_box, lab_budget, lab_explore, lab_instructions, lab_own, lab_pdf, lab_trial
from ..repo_base import base_branch_of
from ..schemas import LabAsk, LabBench, LabBlocks, LabDecided, LabExperimentDetail, LabList, LabOwnCheck, LabTicketPlans
from .deps import ApiError, ctx_of, resolve_ctx
from .fact_check_routes import from_agent
from .manager_routes import person_of

router = APIRouter(prefix="/api/repos/{repo}/lab/experiments", dependencies=[Depends(resolve_ctx)])

bench_router = APIRouter(prefix="/api/repos/{repo}/lab", dependencies=[Depends(resolve_ctx)])

Body_ = Annotated[Any, Body()]


def _gate(request: Request) -> None:
    if not lab.enabled(ctx_of(request).project.home):
        raise ApiError(404, lab.off_message(), "feature_off")


def _owner_only(request: Request) -> str:
    """Approve, stop and decide are for a person: the Lab may never start an experiment the owner did not approve."""
    if from_agent(request):
        raise ApiError(403, "error: a mifal agent may not do this. next: ask the person to do it", "agent_refused")
    return person_of(request)


def _who(request: Request) -> str:
    return "agent" if from_agent(request) else person_of(request)


def _only_keys(body: Any, allowed: tuple[str, ...]) -> None:
    """The contract closes the stop and decide bodies: a stray key is a typo, so say so."""
    extra = sorted(k for k in body if k not in allowed) if isinstance(body, dict) else []
    if extra:
        raise ApiError(422, f"error: unknown field {', '.join(extra)}. next: send only {', '.join(allowed)}", "lab_refused")


def _refused(exc: lab.LabError) -> ApiError:
    return ApiError(exc.status, exc.message, "lab_refused")


def _detail(request: Request, row: Any) -> dict[str, Any]:
    ctx = ctx_of(request)
    out = lab.detail(ctx.engine, row)
    if row.mode == "trial" and row.step in ("planner", lab.OWN_STEP):  # #1388: the estimate, the counts and the limit of the measure
        out.update(lab_trial.extras(ctx.project, ctx.engine, row))
    if row.mode == "explore":  # #1464: the patch an Explore left; its report and drafts are in `result`
        out["patch_text"] = lab_explore.patch_text(ctx.project, row)
    return out


@router.get("", response_model=LabList)
def list_(request: Request, repo: str, state: str | None = None) -> dict[str, Any]:
    _gate(request)
    try:
        engine = ctx_of(request).engine
        out = lab.list_experiments(engine, repo, state)
        lab_trial.list_progress(engine, out["items"])
        return out
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("", response_model=LabExperimentDetail, status_code=201)
def create(request: Request, repo: str, body: Body_ = None) -> dict[str, Any]:
    _gate(request)
    try:
        project = ctx_of(request).project
        return _detail(request, lab.create(ctx_of(request).engine, repo, body, _who(request), lab_instructions.pinned(project), lab_own.commit_pin(project)))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.get("/{experiment_id}", response_model=LabExperimentDetail)
def read(request: Request, repo: str, experiment_id: int) -> dict[str, Any]:
    _gate(request)
    try:
        return _detail(request, lab.get_row(ctx_of(request).engine, experiment_id, repo))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.get("/{experiment_id}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
async def pdf(request: Request, repo: str, experiment_id: int) -> Response:
    """#1446: the page of one experiment as an A4 PDF, always light, every stage open (docs/lab.md "Export to PDF"). Read-only: nothing is
    stored and no model is called. The server opens its own page in Chromium; one PDF is made at a time."""
    await asyncio.to_thread(_gate, request)
    try:
        await asyncio.to_thread(lab.get_row, ctx_of(request).engine, experiment_id, repo)
    except lab.LabError as exc:
        raise _refused(exc) from exc
    app = request.app
    try:
        if app.state.web_dist is None:
            raise lab_pdf.PdfError(503, "error: the web UI is not built. next: scripts/build.sh", "no_ui")
        data = await lab_pdf.make_pdf(app, request.scope, repo, experiment_id)
    except lab_pdf.PdfError as exc:
        raise ApiError(exc.status, exc.detail, exc.reason) from exc
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="experiment-{experiment_id}.pdf"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{experiment_id}/tickets/{ticket}", response_model=LabTicketPlans)
def ticket_plans(request: Request, repo: str, experiment_id: int, ticket: int) -> dict[str, Any]:
    """#1388: both plans of one ticket of a Trial of the Planner. Only after the Trial has ended: before that no plan and no
    measure is shown, so that nobody reads a result before a look."""
    _gate(request)
    engine = ctx_of(request).engine
    try:
        row = lab.get_row(engine, experiment_id, repo)
        if row.state not in ("counted", "decided", "stopped"):
            raise lab.refusal(409, f"experiment {experiment_id} has not ended", f"mifal lab show {experiment_id}")
        if row.mode == "trial" and row.step == lab.OWN_STEP:  # #1465: both commands of one case
            return lab_own.ticket_case(row, lab_budget.jobs_of(engine, experiment_id), ticket)
        if row.mode != "trial" or row.step != "planner":
            raise lab.refusal(404, f"experiment {experiment_id} has no plans of tickets", f"mifal lab show {experiment_id}")
        return lab_trial.ticket_plans(row, lab_budget.jobs_of(engine, experiment_id), ticket)
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/check", response_model=LabOwnCheck)
async def check(request: Request, repo: str, experiment_id: int) -> dict[str, Any]:
    """#1465: run one case of a draft bring-your-own test on both sides in the box, in random order: both outputs and both scores, no
    verdict. A person only (it runs the draft's commands). Nothing is approved; a case of a list is then not used in the Trial."""
    await asyncio.to_thread(_gate, request)
    _owner_only(request)
    ctx = ctx_of(request)
    try:
        row = await asyncio.to_thread(lab.get_row, ctx.engine, experiment_id, repo)
        if row.mode != "trial" or row.step != lab.OWN_STEP:
            raise lab.refusal(409, f"experiment {experiment_id} is not a bring-your-own test", f"mifal lab show {experiment_id}")
        if row.state != "draft":
            raise lab.refusal(409, f"experiment {experiment_id} is {row.state}: only a draft is tried", f"mifal lab edit {experiment_id} --new-version")
        if not lab_own.claim(ctx.project):  # taken before the first await, so two requests cannot both pass
            raise lab.refusal(409, "another check is running", "wait for it to end")
        try:
            rts = ctx.runtime.lab_peers() if ctx.runtime is not None and hasattr(ctx.runtime, "lab_peers") else []
            engines = [ctx.engine, *[p.engine for p in rts if p.engine is not ctx.engine]]
            for eng in engines:
                if await asyncio.to_thread(lab_budget.in_flight, eng):
                    raise lab.refusal(409, "a Lab job is running in the box", "wait for it to end, then try again")
            if any(not t.done() for p in rts for t in getattr(p, "lab_stuck", ())):
                raise lab.refusal(409, "a Lab job that was cancelled has not ended yet", "wait for it to end, then try again")
        except BaseException:
            lab_own.release(ctx.project)
            raise
        try:
            return await lab_own.check_case(ctx.project, ctx.engine, row, claimed=True)
        except lab_box.BoxError as exc:
            state, _detail_ = await lab_box.status()
            raise ApiError(503 if state != "ok" else 500, f"error: {exc.what}. next: {exc.next}", "docker" if state != "ok" else "box_failed") from exc
        finally:
            lab_own.release(ctx.project)
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.patch("/{experiment_id}", response_model=LabExperimentDetail)
def edit(request: Request, repo: str, experiment_id: int, body: Body_ = None) -> dict[str, Any]:
    _gate(request)
    try:
        project = ctx_of(request).project
        return _detail(request, lab.edit(ctx_of(request).engine, repo, experiment_id, body, _who(request), lab_instructions.pinned(project), lab_own.commit_pin(project)))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/submit", response_model=LabExperimentDetail)
def submit(request: Request, repo: str, experiment_id: int) -> dict[str, Any]:
    _gate(request)
    try:
        return _detail(request, lab.submit(ctx_of(request).engine, repo, experiment_id, _who(request)))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/approve", response_model=LabExperimentDetail)
def approve(request: Request, repo: str, experiment_id: int, body: Body_ = None) -> dict[str, Any]:
    _gate(request)
    who = _owner_only(request)
    _only_keys(body, ("no_wait",))
    no_wait = body.get("no_wait", False) if isinstance(body, dict) else False
    if not isinstance(no_wait, bool):
        raise ApiError(422, "error: no_wait must be true or false. next: send {\"no_wait\": true}", "lab_refused")
    try:
        return _detail(request, lab.approve(ctx_of(request).engine, repo, experiment_id, who, no_wait))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/no-wait", response_model=LabExperimentDetail)
def no_wait(request: Request, repo: str, experiment_id: int, body: Body_ = None) -> dict[str, Any]:
    """#1409: a person switches "does not wait for tickets" for a running or paused experiment."""
    _gate(request)
    who = _owner_only(request)
    _only_keys(body, ("on",))
    on = body.get("on") if isinstance(body, dict) else None
    if not isinstance(on, bool):
        raise ApiError(422, "error: on must be true or false. next: send {\"on\": true}", "lab_refused")
    try:
        return _detail(request, lab.set_no_wait(ctx_of(request).engine, repo, experiment_id, on, who))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/stop", response_model=LabExperimentDetail)
def stop(request: Request, repo: str, experiment_id: int, body: Body_ = None) -> dict[str, Any]:
    _gate(request)
    who = _owner_only(request)
    _only_keys(body, ("reason",))
    try:
        reason = body.get("reason") if isinstance(body, dict) else None
        return _detail(request, lab.stop(ctx_of(request).engine, repo, experiment_id, reason, who))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/decide", response_model=LabDecided)
def decide(request: Request, repo: str, experiment_id: int, body: Body_ = None) -> dict[str, Any]:
    _gate(request)
    who = _owner_only(request)
    _only_keys(body, ("decision", "note"))
    body = body if isinstance(body, dict) else {}
    try:
        row, warnings = lab.decide(ctx_of(request).engine, repo, experiment_id, body.get("decision"), body.get("note"), who)
        return {**_detail(request, row), "warnings": warnings}
    except lab.LabError as exc:
        raise _refused(exc) from exc


@router.post("/{experiment_id}/new-version", response_model=LabExperimentDetail, status_code=201)
def new_version(request: Request, repo: str, experiment_id: int) -> dict[str, Any]:
    _gate(request)
    try:
        return _detail(request, lab.new_version(ctx_of(request).engine, repo, experiment_id, _who(request)))
    except lab.LabError as exc:
        raise _refused(exc) from exc


@bench_router.get("/bench", response_model=LabBench)
def bench(request: Request, repo: str) -> dict[str, Any]:
    """#1387: the pool of old tickets a Planner Trial can replay, how often they were used, and why other runs cannot be used."""
    _gate(request)
    ctx = ctx_of(request)
    github = ctx.runtime.ports.github if ctx.runtime is not None else None
    return lab_bench.bench(ctx.project, ctx.engine, repo, base_branch_of(ctx.project, github))


@bench_router.get("/blocks", response_model=LabBlocks)
def blocks(request: Request, repo: str) -> dict[str, Any]:
    """#1460: the catalog of what can be replayed, changed and counted (`lab_blocks`). The wizard, the CLI and an agent read it."""
    _gate(request)
    return lab_blocks.catalog()


def _asks(request: Request) -> Any:
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise ApiError(503, "error: the runtime is off, so nothing can be asked. next: turn the runtime on in Settings, or run mifal serve", "runtime_off")
    return runtime.lab_asks


@bench_router.post("/ask", response_model=LabAsk, status_code=202)
async def ask(request: Request, repo: str, body: Body_ = None) -> dict[str, Any]:
    """#1462: ask the Lab in plain words. Starts one question (an agent without tools drafts a Trial) and answers 202 with its id; poll
    `GET /lab/ask/{id}`. It spends money that counts in no budget, so only a person may ask. Nothing is saved, submitted or approved."""
    await asyncio.to_thread(_gate, request)
    _owner_only(request)
    _only_keys(body, ("question",))
    question = body.get("question") if isinstance(body, dict) else None
    if not isinstance(question, str):
        raise ApiError(422, "error: question must be text. next: send {\"question\": \"do brain notes help the Planner?\"}", "lab_refused")
    try:
        return _asks(request).start(repo, question)
    except lab.LabError as exc:
        raise _refused(exc) from exc


@bench_router.get("/ask/{ask_id}", response_model=LabAsk)
async def ask_read(request: Request, repo: str, ask_id: str) -> dict[str, Any]:
    """#1462: one question: `running`, then `done` (with its answer), `failed` or `cancelled`. Reading is open to agents."""
    await asyncio.to_thread(_gate, request)
    try:
        return _asks(request).get(ask_id)
    except lab.LabError as exc:
        raise _refused(exc) from exc


@bench_router.post("/ask/{ask_id}/cancel", response_model=LabAsk)
async def ask_cancel(request: Request, repo: str, ask_id: str) -> dict[str, Any]:
    """#1462: stop a running question now. Part of its cost may be spent already. A question that ended stays as it is."""
    await asyncio.to_thread(_gate, request)
    _owner_only(request)
    try:
        return _asks(request).cancel(ask_id)
    except lab.LabError as exc:
        raise _refused(exc) from exc
