"""The Smoke tests card of Settings → Production (docs/smoke.md, "Getting a suite"; feature toggle `mifal-181-smoke-card`).

Reads the repo's `smoke/` folder from its default branch, opens the "write the smoke suite" ticket and runs the suite
against prod on demand. The suite loader and runner are the ones prod verify uses (`mifal.smoke`); nothing here
changes them."""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Project
from .prod_verify import open_verify_runs
from .runtime.executor import load_allowed_env
from .schemas import SmokeLastRun, SmokeRunState, SmokeStatus
from .smoke import run_smoke
from .smoke.config import DEFAULT_CHECK, SmokeConfigError, load_prod, load_suite
from .smoke.models import SmokeReport
from .util import utc_now_iso

log = logging.getLogger("mifal.smoke_card")

SETUP_MARKER = "<!-- mifal:smoke-setup -->"
SETUP_TITLE = "Write the smoke tests for production"
FIXTURES = ("page", "context", "request", "baseURL", "toggle")
RUN_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{4}$")
_LEGACY_RUN_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}$")  # `mifal smoke` without --out
_PROD_FILES = (Path(".mifal/prod/prod.yaml"), Path(".mifal/prod.yaml"), Path("prod.yaml"))
_FIXTURE_ARG_RE = re.compile(r"async\s*\(\s*\{([^}]*)\}", re.S)

SETUP_BODY = f"""{SETUP_MARKER}
Write the first real smoke suite for this repo. Production verify runs `smoke/api.yaml`, `smoke/flows/*.spec.ts` and the
ticket's `smoke/tickets/<n>.spec.ts` after every deploy (see `docs/smoke.md`). Without them it only checks that `GET /`
answers, which proves almost nothing.

Read the repo's routes and main pages first, then write:

1. **`smoke/api.yaml`**: a health check, the 3-8 most important read endpoints (expected status, key JSON fields, a
   latency bound), and `auth: session` checks for signed-in endpoints when the repo has the smoke session (#180).
2. **2-4 `smoke/flows/*.spec.ts`**: the main happy paths a user takes (sign in, the core page, one main action that does
   not change data). Use only the documented fixtures: `page`, `context`, `request`, `baseURL`, `toggle`. Erasable
   TypeScript only (no `enum`, no parameter properties).

**Read-only against prod.** No flow or check may create, change or delete real data. Anything that has to write uses the
smoke user's own data, and says so in a comment on the spec.

**Dry run before merge.** Run `mifal smoke --repo <this repo's id> --json` against prod and put the result in the PR body.
A failing smoke check is fixed, or explained in the PR body, before review passes. If you cannot run it (the smoke token
or `.mifal/prod/` is not available to you), say so in the PR body so a person runs it from Settings → Production →
Smoke tests → Run smoke now.
"""


class SmokeBusy(Exception):
    """A deploy, a verify run or another smoke run is in progress for the repo (HTTP 409)."""


class SmokeNotReady(Exception):
    """Smoke cannot run: prod.yaml is missing or has no usable URL (HTTP 422)."""


# -- reading the default branch ---------------------------------------------------------------


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=60, check=False)


def _default_ref(project: Project, branch: str) -> str | None:
    for ref in (f"origin/{branch}", branch):
        try:
            if _git(project.root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0:
                return ref
        except (OSError, subprocess.SubprocessError):
            return None
    return None


@contextlib.contextmanager
def materialized(project: Project, branch: str) -> Iterator[Path]:
    """A folder holding `smoke/` of the default branch plus the (git-ignored) prod.yaml, used as the suite's repo root.

    Without a git ref for the branch the working tree itself is used."""
    ref = _default_ref(project, branch)
    if ref is None:
        yield project.root
        return
    with tempfile.TemporaryDirectory(prefix="mifal-smoke-") as tmp:
        out = Path(tmp)
        archive = subprocess.run(["git", "archive", ref, "--", "smoke"], cwd=project.root, capture_output=True, timeout=120, check=False)
        if archive.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
                tar.extractall(out, filter="data")
        elif b"did not match" not in archive.stderr and b"not a valid object" not in archive.stderr:
            raise SmokeConfigError(f"cannot read smoke/ from {ref}: {archive.stderr.decode(errors='replace').strip()}")
        # no `smoke/` on the branch: the "none" state
        for rel in _PROD_FILES:
            src = project.root / rel
            if src.is_file():
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, out / rel)
        yield out


def _bad_fixtures(spec: Path) -> list[str]:
    try:
        text = spec.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    bad: list[str] = []
    for m in _FIXTURE_ARG_RE.finditer(text):
        for part in m.group(1).split(","):
            name = re.split(r"[:=]", part, maxsplit=1)[0].strip().removeprefix("...")
            if name and name not in FIXTURES and name not in bad:
                bad.append(name)
    return bad


def _inspect(root: Path) -> tuple[str, int, int, int, str | None]:
    """(state, api, flows, tickets, error) of the suite under `root`."""
    try:
        suite = load_suite(root)
    except SmokeConfigError as exc:
        return "invalid", 0, 0, 0, str(exc).replace(str(root) + "/", "")
    api = [c for c in suite.checks if c != DEFAULT_CHECK]
    tickets = sorted((root / "smoke" / "tickets").glob("*.spec.ts")) if (root / "smoke" / "tickets").is_dir() else []
    problems = [
        f"{spec.relative_to(root)}: unknown fixture {name!r} (allowed: {', '.join(FIXTURES)})"
        for spec in [*suite.flows, *tickets] for name in _bad_fixtures(spec)
    ]
    if problems:
        return "invalid", len(api), len(suite.flows), len(tickets), "\n".join(problems)
    if not api and not suite.flows and not tickets:
        return "none", 0, 0, 0, None
    return "suite", len(api), len(suite.flows), len(tickets), None


# -- the setup ticket ---------------------------------------------------------------------------


def open_setup_ticket(github: Any) -> tuple[int, str] | None:
    """The open smoke-setup issue (number, url), or None. GitHub failing is "none found", never a card error."""
    if github is None:
        return None
    try:
        issues = github.list_open_issues()
    except Exception as exc:  # noqa: BLE001 - the card still shows the suite
        log.warning("could not list issues for the smoke-setup ticket: %s", exc)
        return None
    for issue in issues:
        if SETUP_MARKER in (issue.body or ""):
            return issue.number, issue.url
    return None


# -- runs ---------------------------------------------------------------------------------------


def runs_dir(project: Project) -> Path:
    return project.root / ".mifal" / "runtime" / "smoke"


def valid_run_id(run_id: str) -> bool:
    return bool(RUN_ID_RE.match(run_id) or _LEGACY_RUN_ID_RE.match(run_id))


#: repo root -> {run id: its task}; a run is "running" while its task is in here
_tasks: dict[str, dict[str, asyncio.Task[None]]] = {}
_started: dict[str, str] = {}


def _is_running(project: Project, run_id: str) -> bool:
    return run_id in _tasks.get(str(project.root), {})


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def read_run(project: Project, run_id: str) -> SmokeRunState | None:
    d = runs_dir(project) / run_id
    if not valid_run_id(run_id) or not d.is_dir():
        return None
    started = _started.get(f"{project.root}:{run_id}")
    report_file, error_file = d / "smoke.json", d / "error.txt"
    if report_file.is_file():
        try:
            report = SmokeReport.model_validate_json(report_file.read_text(encoding="utf-8"))
        except ValueError as exc:
            return SmokeRunState(id=run_id, status="error", started_at=started, error=f"unreadable smoke.json: {exc}")
        return SmokeRunState(
            id=run_id, status="done", started_at=started, finished_at=_iso(report_file.stat().st_mtime),
            ok=report.ok, report=report,
        )
    if _is_running(project, run_id):
        return SmokeRunState(id=run_id, status="running", started_at=started)
    if error_file.is_file():
        return SmokeRunState(id=run_id, status="error", started_at=started, error=error_file.read_text(encoding="utf-8").strip())
    return SmokeRunState(id=run_id, status="error", started_at=started, error="interrupted: the server restarted during the run")


def _last_manual(project: Project) -> SmokeLastRun | None:
    d = runs_dir(project)
    if not d.is_dir():
        return None
    for p in sorted((x for x in d.iterdir() if x.is_dir() and valid_run_id(x.name)), key=lambda x: x.name, reverse=True):
        state = read_run(project, p.name)
        if state is None or state.status == "running":
            continue
        if state.report is None:
            return SmokeLastRun(source="manual", at=state.finished_at or "", ok=False, error=state.error, run_id=p.name)
        return _last_run_of(state.report, "manual", state.finished_at or "", run_id=p.name)
    return None


def _last_run_of(report: SmokeReport, source: str, at: str, **ref: Any) -> SmokeLastRun:
    s = report.summary
    return SmokeLastRun(
        source=source, at=at, ok=report.ok, passed=s.passed, failed=s.failed, total=s.total,  # type: ignore[arg-type]
        error=report.errors[0] if report.errors else None, **ref,
    )


def _last_verify(runtime: Any) -> SmokeLastRun | None:
    """The newest verify run that ran the smoke step."""
    index = getattr(runtime, "index", None)
    if index is None:
        return None
    try:
        summaries = [s for s in index.list(limit=60) if s.kind == "verify"]
    except Exception as exc:  # noqa: BLE001 - the card still shows the suite
        log.warning("could not list verify runs: %s", exc)
        return None
    for s in summaries:
        try:
            rec = index.load(s.ticket, s.seq)
        except (OSError, ValueError):
            continue
        for step in reversed(rec.steps):
            if not step.files.smoke or step.finished_at is None:
                continue
            f = index.paths.step_dir(s.ticket, s.seq, step.id) / step.files.smoke
            try:
                report = SmokeReport.model_validate_json(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            return _last_run_of(report, "verify", step.finished_at, ticket=s.ticket, seq=s.seq, step=step.id)
    return None


def _last_run(project: Project, runtime: Any) -> SmokeLastRun | None:
    found = [r for r in (_last_verify(runtime), _last_manual(project)) if r is not None and r.at]
    return max(found, key=lambda r: datetime.fromisoformat(r.at).timestamp(), default=None) if found else None


# -- status -------------------------------------------------------------------------------------


def smoke_status(project: Project, runtime: Any, branch: str, github: Any) -> SmokeStatus:
    try:
        with materialized(project, branch) as root:
            state, api, flows, tickets, error = _inspect(root)
    except (SmokeConfigError, OSError, subprocess.SubprocessError) as exc:
        state, api, flows, tickets, error = "invalid", 0, 0, 0, str(exc)
    try:
        load_prod(project.root)
        prod_url_missing = False
    except SmokeConfigError:
        prod_url_missing = True
    ticket = open_setup_ticket(github)
    return SmokeStatus(
        state=state, api_checks=api, flows=flows, ticket_specs=tickets, error=error, branch=branch,  # type: ignore[arg-type]
        prod_url_missing=prod_url_missing, setup_ticket=ticket[0] if ticket else None,
        setup_ticket_url=ticket[1] if ticket else None, last_run=_last_run(project, runtime),
        running_run=next(iter(_tasks.get(str(project.root), {})), None),
    )


# -- run now ------------------------------------------------------------------------------------


def start_run(project: Project, runtime: Any, branch: str, repo: str, deploying: bool) -> str:
    """Starts one smoke pass against prod in the background and returns its id. Raises SmokeBusy / SmokeNotReady."""
    root_key = str(project.root)
    if _tasks.get(root_key):
        raise SmokeBusy("a smoke run is already in progress for this repo")
    if deploying:
        raise SmokeBusy("a production action is running for this repo")
    if open_verify_runs(runtime.index):
        raise SmokeBusy("a verify run is in progress for this repo: wait for it to finish")
    try:
        load_prod(project.root)
    except SmokeConfigError as exc:
        raise SmokeNotReady(f"smoke needs a prod.yaml with a url: {exc}") from exc
    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    out_dir = runs_dir(project) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    _started[f"{root_key}:{run_id}"] = utc_now_iso()
    env = load_allowed_env(project)

    def work() -> None:
        with materialized(project, branch) as root:
            run_smoke(root, out_dir, repo=repo, env=env)

    async def go() -> None:
        try:
            await asyncio.to_thread(work)
        except Exception as exc:  # noqa: BLE001 - the card shows why, the server keeps going
            log.exception("smoke run %s crashed", run_id)
            (out_dir / "error.txt").write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
        finally:
            _tasks.get(root_key, {}).pop(run_id, None)

    _tasks.setdefault(root_key, {})[run_id] = asyncio.get_running_loop().create_task(go())
    return run_id


def run_file(project: Project, run_id: str, name: str) -> Path | None:
    """`smoke.json` or an artifact of a manual run (None when it is not one of them)."""
    from .runtime.paths import ARTIFACT_RE

    if not valid_run_id(run_id) or (name != "smoke.json" and not ARTIFACT_RE.match(name)):
        return None
    base = (runs_dir(project) / run_id).resolve()
    path = (base / name).resolve()
    return path if path.is_relative_to(base) and path.is_file() else None
