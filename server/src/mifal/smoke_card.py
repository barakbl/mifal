"""The "Smoke tests" card of the Production section (issue #181, docs/smoke.md "Getting a suite").

Three things: what the repo's default branch has under `smoke/` (worked out from git every time, never stored), ONE
"Create smoke tests" ticket in Ready, and "Run smoke now": `run_smoke()` against prod from a snapshot of the default
branch, in a background thread, one run at a time per repo and never while prod is deploying. Manual runs live in
`.mifal/runtime/smoke/<id>/` (`state.json`, `smoke.json`, artifacts)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from . import toggles
from .config import Project
from .prod import CONFIG, ProdService, prod_dir
from .repo_base import base_branch_of
from .runtime.paths import SMOKE_JSON, RuntimePaths
from .schemas import SmokeCardView, SmokeLastRun, SmokeRunning, SmokeRunView
from .smoke.config import SmokeConfigError, _load_suite
from .smoke.config import load_prod as load_smoke_prod
from .smoke.runner import run_smoke
from .toggles_setup import TOGGLE_NO_LABEL, SetupError, Sources, _labels, _ticket_view, sources_of
from .util import atomic_write
from .vcs.git import GitCli, GitError
from .vcs import git_safe

if TYPE_CHECKING:
    from .hub import RepoContext

log = logging.getLogger("mifal.smoke_card")

MARKER = "<!-- mifal:smoke-setup -->"
TITLE = "Create smoke tests"
ALLOWED_FIXTURES = ("page", "context", "request", "baseURL", "toggle")
RUN_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z(?:-[0-9]{1,3})?$")
STATE_JSON = "state.json"
#: `snapshot` reads at most this many files, none over this many characters (the card is polled; #780)
MAX_FILES = 300
MAX_FILE_CHARS = 1_000_000
#: manual run folders kept; older ones are removed when a run starts
KEEP_RUNS = 20
_TEST_PARAMS_RE = re.compile(r"async\s*\(\s*\{([^}]*)\}")
_SPEC_RE = re.compile(r"^smoke/(flows|tickets)/[^/]+\.spec\.ts$")


# -- reading the default branch -----------------------------------------------------------------


def _ref_of(project: Project, github: Any | None) -> tuple[GitCli, str]:
    """`origin/<base>` when it resolves, else the local `<base>`; "" when neither does."""
    git = GitCli(project.root)
    base = base_branch_of(project, github)
    for ref in (f"origin/{base}", base):
        try:
            git.rev_parse(ref)
            return git, ref
        except GitError:
            continue
    return git, ""


def snapshot(git: GitCli, ref: str, dest: Path) -> list[str]:
    """Write every file of `smoke/` at `ref` under `dest`; returns the repo paths."""
    try:
        files = git.list_files(ref, "smoke")
    except GitError:
        return []
    files = files[:MAX_FILES]
    written: list[str] = []
    for name in files:
        text = git.show_file(ref, name)
        if text is None or len(text) > MAX_FILE_CHARS:
            continue
        written.append(name)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return written


def invalid_fixtures(files: dict[str, str]) -> str:
    """The first spec that destructures a fixture outside the documented list ("" when all are fine)."""
    for name in sorted(files):
        for m in _TEST_PARAMS_RE.finditer(files[name]):
            for part in m.group(1).split(","):
                fixture = re.split(r"[:=]", part.strip(), maxsplit=1)[0].strip()
                if fixture and not fixture.startswith("...") and fixture not in ALLOWED_FIXTURES:
                    return f'{name}: fixture "{fixture}" is not allowed (use {", ".join(ALLOWED_FIXTURES)})'
    return ""


def read_suite(project: Project, github: Any | None) -> dict[str, Any]:
    """{state, ref, checks, flows, tickets, error}. Blocking (git)."""
    git, ref = _ref_of(project, github)
    out: dict[str, Any] = {"state": "none", "ref": ref, "checks": 0, "flows": 0, "tickets": 0, "error": ""}
    if not ref:
        return out
    with tempfile.TemporaryDirectory(prefix="mifal-smoke-card-") as tmp:
        root = Path(tmp)
        files = snapshot(git, ref, root)
        if not files:
            return out
        out["tickets"] = sum(1 for f in files if f.startswith("smoke/tickets/") and f.endswith(".spec.ts"))
        specs = {f: (root / f).read_text(encoding="utf-8", errors="replace") for f in files if _SPEC_RE.match(f)}
        try:
            suite = _load_suite(root)
        except SmokeConfigError as exc:
            out.update(state="invalid", error=str(exc).replace(f"{root}/", ""))
            return out
        out["flows"] = len(suite.flows)
        has_api = (root / "smoke" / "api.yaml").is_file() and bool(suite.checks)
        out["checks"] = len(suite.checks) if has_api else 0
        bad = invalid_fixtures(specs)
        if bad:
            out.update(state="invalid", error=bad)
        elif out["checks"] or out["flows"] or out["tickets"]:
            out["state"] = "suite"
    return out


# -- the last run -------------------------------------------------------------------------------


def _report_run(data: dict[str, Any], **fields: Any) -> SmokeLastRun | None:
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    try:
        total, passed, failed = int(summary.get("total", 0)), int(summary.get("passed", 0)), int(summary.get("failed", 0))
    except (TypeError, ValueError):
        return None
    ok = not data.get("errors") and failed == 0 and total > 0
    return SmokeLastRun(ok=ok, passed=passed, failed=failed, total=total, **fields)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def last_run(src: Sources) -> SmokeLastRun | None:
    """The newest of the latest verify run with a smoke report and the latest manual run."""
    found: list[SmokeLastRun] = []
    paths = RuntimePaths(src.project)
    if src.index is not None:
        try:
            summaries = [s for s in src.index.list(limit=60) if s.kind == "verify"]
        except Exception:  # noqa: BLE001 - the card must render without the run index
            log.exception("smoke card: cannot list runs")
            summaries = []
        for s in summaries:
            try:
                rec = src.index.load(s.ticket, s.seq)
            except (OSError, ValueError):
                continue
            step = next((st for st in reversed(rec.steps) if st.node_id == "smoke" and st.files.smoke), None)
            data = _read_json(paths.step_dir(rec.ticket, rec.seq, step.id) / SMOKE_JSON) if step else None
            if step is None or data is None:
                continue
            run = _report_run(
                data, id=f"{rec.ticket}/{rec.seq}", source="verify", at=rec.finished_at or rec.created_at,
                ticket=rec.ticket, seq=rec.seq, step=step.id,
            )
            if run is not None:
                found.append(run)
                break
    base = runs_dir(src.project)
    if base.is_dir():
        for d in sorted((p for p in base.iterdir() if p.is_dir() and RUN_ID_RE.match(p.name)), reverse=True):
            state = _read_json(d / STATE_JSON) or {}
            data = _read_json(d / SMOKE_JSON)
            if data is None:
                continue
            run = _report_run(data, id=d.name, source="manual", at=str(state.get("finished_at") or state.get("started_at") or ""))
            if run is not None:
                found.append(run)
                break
    return max(found, key=lambda r: r.at, default=None)


# -- the setup ticket ---------------------------------------------------------------------------


def find_open_ticket(src: Sources) -> Any | None:
    from sqlmodel import Session, col, select

    from .db import IssueRow

    with Session(src.engine) as s:
        rows = list(s.exec(
            select(IssueRow).where(col(IssueRow.body).contains(MARKER), IssueRow.state == "open")
            .order_by(col(IssueRow.number).desc())
        ).all())
    # the marker alone is not enough: anyone can file an issue with it, only mifal's ticket carries the no-toggle label
    for row in rows:
        if TOGGLE_NO_LABEL in _labels(row):
            return _ticket_view(src, row)
    return None


def ticket_text(project: Project, has_suite: bool, has_session: bool) -> tuple[str, str]:
    """Title and body of the smoke-setup ticket."""
    repo = project.root.name
    session = (
        "mifal has a smoke session for this service (feature toggle support, #180): add `auth: session` checks for the "
        "endpoints that need a signed-in user, and have the flows sign in as the smoke user."
        if has_session else
        "This service has no smoke session yet: write only checks and flows that work without signing in, and say in "
        "the PR which signed-in paths are left out (feature toggle support adds the smoke session)."
    )
    more = (
        "\nThe repo already has a `smoke/` folder. Read it first, keep what works and **add** what is missing: do not "
        "rewrite or delete existing checks or flows.\n" if has_suite else ""
    )
    body = f"""{MARKER}
Create the production smoke tests for this repo. After every merge, prod verify runs `smoke/api.yaml` and `smoke/flows/*.spec.ts` against the live service (see `docs/smoke.md` in the mifal repo). Without them verify only checks that `GET /` answers.

Read the repo's routes and its main pages first, then write the files below.
{more}
## What to write

- [ ] **`smoke/api.yaml`**: a health check, then the 3 to 8 most important **read** endpoints. Each check has the expected `status`, the key JSON fields (`json_keys` or `json_paths`) and a latency bound (`max_latency_ms`). {session}
- [ ] **2 to 4 `smoke/flows/*.spec.ts`**: the main happy paths a user takes: sign in, the core page, one main action that does not change data. Use **only** the documented fixtures: `page`, `context`, `request`, `baseURL`, `toggle`. Write erasable TypeScript only (no `enum`, no namespaces, no parameter properties).
- [ ] **Read-only against production.** No check or flow may create, change or delete real data. Anything that has to write uses the smoke user's own data and says so in a comment.
- [ ] **A dry run before merge.** Run `mifal smoke --repo {repo}` against prod (use the repo id shown in `mifal repo list` if it differs), put the result in the PR body, and fix or explain every failing check before review passes.

This ticket is not behind a feature toggle, and it does not add a `smoke/tickets/<n>.spec.ts`: those are only for toggled tickets. Do not touch code outside `smoke/`.
"""
    return TITLE, body


_locks: dict[str, asyncio.Lock] = {}


async def start(ctx: RepoContext) -> SmokeCardView:
    """The button: one smoke-setup ticket in Ready. A click while one is open creates nothing."""
    from fastapi import HTTPException

    from .api.workflow_routes import create_ticket
    from .schemas import CreateIssueRequest

    src = sources_of(ctx)
    lock = _locks.setdefault(str(ctx.project.root), asyncio.Lock())
    async with lock:
        if await asyncio.to_thread(find_open_ticket, src) is None:
            runtime = ctx.runtime
            if runtime is None or runtime.ports.github is None:
                raise SetupError("GitHub is not configured for this repo")
            active = runtime.active_workflows()
            if not active:
                raise SetupError("no workflow is active: activate one first")
            workflow = next((m.id for m in active if m.id == "default"), active[0].id)
            suite = await asyncio.to_thread(read_suite, ctx.project, src.github)
            title, body = ticket_text(ctx.project, suite["state"] == "suite", toggles.load_prod(ctx.project) is not None)
            try:
                await create_ticket(
                    ctx, CreateIssueRequest(title=title, body=body, start=True, workflow=workflow, toggle="no"), machine=True,
                )
            except HTTPException as exc:
                raise SetupError(str(exc.detail), exc.status_code) from exc
        return await asyncio.to_thread(compute_view, src)


# -- the view -----------------------------------------------------------------------------------


def runs_dir(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "smoke"


_state_lock = threading.Lock()
_running: dict[str, SmokeRunning] = {}  # str(project.root) -> the run in flight


_BLOCKED_TEXT = {"deploying": "prod is deploying: wait for it to finish", "verify_open": "a verify run is open: wait for it to finish"}


def blocked_reason(src: Sources, svc: ProdService | None = None) -> Literal["deploying", "verify_open"] | None:
    """Why "Run smoke now" would be refused right now: prod is deploying, or a verify run is open. One check for the
    button's reason in the view and for `start_run`."""
    if (svc or ProdService(src.project)).busy():
        return "deploying"
    if src.index is not None and any(r.kind == "verify" for r in src.index.active()):
        return "verify_open"
    return None


def compute_view(src: Sources) -> SmokeCardView:
    """Blocking."""
    suite = read_suite(src.project, src.github)
    try:
        load_smoke_prod(src.project.root)
        url_set = True
    except SmokeConfigError:
        url_set = False
    with _state_lock:
        running = _running.get(str(src.project.root))
    return SmokeCardView(
        **suite,
        prod_url_set=url_set,
        prod_configured=ProdService(src.project).configured(),
        setup_ticket=find_open_ticket(src),
        running=running,
        last_run=last_run(src),
        blocked_reason=blocked_reason(src),
    )


# -- run now ------------------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id(project: Project) -> str:
    base = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id, n = base, 1
    while (runs_dir(project) / run_id).exists():
        run_id, n = f"{base}-{n}", n + 1
    return run_id


def _write_state(out_dir: Path, **state: Any) -> None:
    atomic_write(out_dir / STATE_JSON, json.dumps(state))


def prune_runs(project: Project, keep: int = KEEP_RUNS) -> list[str]:
    """Remove all but the newest `keep` manual run folders (the run ids sort by time). Returns the removed ids."""
    base = runs_dir(project)
    if not base.is_dir():
        return []
    names = sorted((p.name for p in base.iterdir() if p.is_dir() and RUN_ID_RE.match(p.name)), reverse=True)
    gone = names[keep:]
    for name in gone:
        shutil.rmtree(base / name, ignore_errors=True)
    return gone


def _fetch(project: Project, base: str) -> None:
    """Best effort: the newest default branch (a failure keeps what is local)."""
    try:
        git_safe.run(["git", "-C", str(project.root), "fetch", "--quiet", "origin", base],
                       capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _job(project: Project, git: GitCli, ref: str, run_id: str, started_at: str) -> None:
    from .runtime.executor import load_allowed_env

    out_dir = runs_dir(project) / run_id
    tmp = Path(tempfile.mkdtemp(prefix="mifal-smoke-run-"))
    try:
        snapshot(git, ref, tmp)
        src_prod = prod_dir(project) / CONFIG
        if src_prod.is_file():
            (tmp / ".mifal" / "prod").mkdir(parents=True)
            shutil.copyfile(src_prod, tmp / ".mifal" / "prod" / CONFIG)
        run_smoke(tmp, out_dir, repo=project.root.name, ticket=None, toggle=None, env=load_allowed_env(project), project=project)
        _write_state(out_dir, state="done", started_at=started_at, finished_at=_now())
    except Exception as exc:  # noqa: BLE001 - run_smoke reports a failing service itself; this is a crash
        log.exception("manual smoke run %s crashed", run_id)
        _write_state(out_dir, state="error", started_at=started_at, finished_at=_now(), error=f"{type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        with _state_lock:
            _running.pop(str(project.root), None)


def start_run(ctx: RepoContext) -> SmokeRunView:
    """Blocking. Refuses (SetupError) without a prod setup or URL, while a run or a verify run is open, or during a
    deploy; else starts the run in a thread and returns it as running."""
    project = ctx.project
    svc = ProdService(project)
    if svc.problems():
        raise SetupError("production is not set up for this repo: set it up first", 422)
    try:
        load_smoke_prod(project.root)
    except SmokeConfigError as exc:
        raise SetupError(f"smoke needs the production URL: set it in the Production setup ({exc})", 422) from exc
    src = sources_of(ctx)
    blocked = blocked_reason(src, svc)
    if blocked:
        raise SetupError(_BLOCKED_TEXT[blocked], 409)
    git, ref = _ref_of(project, src.github)
    if not ref:
        raise SetupError("the repo has no default branch to read the smoke tests from", 409)
    with _state_lock:
        if str(project.root) in _running:
            raise SetupError("a smoke run is already running for this repo", 409)
        run_id, started = _new_id(project), _now()
        _running[str(project.root)] = SmokeRunning(id=run_id, started_at=started)
    try:
        prune_runs(project, KEEP_RUNS - 1)  # room for the new folder
        (runs_dir(project) / run_id).mkdir(parents=True)
        _write_state(runs_dir(project) / run_id, state="running", started_at=started)
        _fetch(project, ref.removeprefix("origin/"))
        threading.Thread(target=_job, args=(project, git, ref, run_id, started), name=f"smoke-{run_id}", daemon=True).start()
    except BaseException:
        with _state_lock:
            _running.pop(str(project.root), None)
        raise
    return SmokeRunView(id=run_id, state="running", started_at=started)


def get_run(project: Project, run_id: str) -> SmokeRunView | None:
    """None for an id that is not a run id or has no folder."""
    if not RUN_ID_RE.match(run_id):
        return None
    d = runs_dir(project) / run_id
    if not d.is_dir():
        return None
    # Check liveness BEFORE reading the files: _job writes the final state, then pops _running, so "not live" here
    # means the files already hold the final state (reading files first could see a stale "running").
    with _state_lock:
        live = _running.get(str(project.root))
    state = _read_json(d / STATE_JSON) or {}
    report = _read_json(d / SMOKE_JSON)
    name = str(state.get("state") or "")
    if live is not None and live.id == run_id:
        name = "running"
    elif name == "running" or (name not in ("done", "error") and report is None):
        name = "interrupted"  # a restart killed it
    elif name not in ("done", "error"):
        name = "done"
    return SmokeRunView(
        id=run_id, state=name,  # type: ignore[arg-type]
        started_at=str(state.get("started_at") or ""), finished_at=state.get("finished_at"),
        error=str(state.get("error") or ""), report=report,
    )


def run_file(project: Project, run_id: str, name: str) -> Path | None:
    """A servable artifact of a manual run (guarded like a verify step's files), or None."""
    from .runtime.paths import ARTIFACT_RE

    if not RUN_ID_RE.match(run_id) or not (ARTIFACT_RE.match(name) or name == SMOKE_JSON):
        return None
    base = (runs_dir(project) / run_id).resolve()
    path = (base / name).resolve()
    return path if path.is_relative_to(base) and path.is_file() else None
