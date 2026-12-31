"""The Deploy manager (issue #584, docs/prod.md "Deploy manager"): pick one of the latest commits on the default
branch, see what shipping it puts in prod, verify it in a sandbox, deploy it with `.mifal/prod/deploy.sh`.

Everything is worked out from git, the issue table and the prod toggle service each time; the only state kept is the
jobs under `.mifal/runtime/deploy-manager/<id>/` (`state.json`, `log.txt`, `smoke/`) and `verified.json` (the commits
whose sandbox verify passed). One job per repo at a time; a deploy never waits for a verify and a rollback is never
automatic: a failed post-deploy smoke only notifies and suggests it."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import prod_verify, sandbox, toggles
from .config import Project
from .db import DeploymentRow, IssueRow, RunRow
from .prod import ProdBusy, ProdError, ProdService
from .repo_base import base_branch_of
from .runtime.paths import SMOKE_JSON
from .schemas import (
    DeployCommit, DeployedCommit, DeployJob, DeployLiveCheck, DeployLostCommit, DeployManagerView, DeployRelease, DeployRisk, DeploySummary, DeployTicket,
    DeployToggle, DeployWarning, SandboxJobRef, SandboxView,
)
from .toggles_setup import sources_of
from .sandbox_smoke import smoke_in_snapshot
from .smoke_card import _fetch, _ref_of, _report_run
from .smoke.models import NOT_RUN_PREFIX
from .util import atomic_write
from .vcs.git import GitCli, GitError

if TYPE_CHECKING:
    from .hub import RepoContext

log = logging.getLogger("mifal.deploy_manager")

HISTORY_LIMIT = 10
RANGE_LIMIT = 60
LOG_CAP = 20000
JOB_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z(?:-[0-9]{1,3})?$")
_PR_RE = re.compile(r"\(#(\d+)\)\s*$")
_REF_RE = re.compile(r"#(\d+)")

Notify = Callable[[str], None]


class DeployError(Exception):
    """A request the Deploy manager refuses; `status` is the HTTP status, `reason` a machine-readable code."""

    def __init__(self, status: int, message: str, reason: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason


def manager_dir(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "deploy-manager"


_state_lock = threading.Lock()
_running: dict[str, str] = {}  # str(project.root) -> id of the job in flight
_threads: dict[str, threading.Thread] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# -- verified commits ---------------------------------------------------------------------------


def _verified_path(project: Project) -> Path:
    return manager_dir(project) / "verified.json"


def _verified_raw(project: Project) -> dict[str, Any]:
    try:
        data = json.loads(_verified_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def verified_shas(project: Project) -> dict[str, str]:
    """{sha: id of the verify job that passed}, whichever sandbox it ran in (the old shape `{sha: job id}` is read too)."""
    out: dict[str, str] = {}
    for k, v in _verified_raw(project).items():
        out[str(k)] = str(v.get("job", "")) if isinstance(v, dict) else str(v)
    return out


def verified_in(project: Project) -> dict[str, str]:
    """{sha: name of the sandbox it was verified in} ("" for a commit verified before sandboxes were named)."""
    return {str(k): str(v.get("sandbox", "")) if isinstance(v, dict) else "" for k, v in _verified_raw(project).items()}


def _mark_verified(project: Project, sha: str, job_id: str, sandbox: str = "") -> None:
    with _state_lock:
        data = _verified_raw(project)
        data[sha] = {"job": job_id, "sandbox": sandbox}
        atomic_write(_verified_path(project), json.dumps(data, indent=2) + "\n")


# -- the commits --------------------------------------------------------------------------------


def _prod_sha(svc: ProdService) -> str | None:
    """The commit of the newest ok deploy (a rollback puts back an older release: its own sha when it has one)."""
    for e in svc.history(200):
        if e.action in ("deploy", "rollback") and e.result == "ok" and e.sha:
            return e.sha
    return None


def _ticket_of(session: Session, subject: str) -> tuple[int | None, int | None]:
    """(ticket, pr) of a squash commit: `(#PR)` at the end maps through the run's PR; else a `#N` that is a ticket."""
    pr_m = _PR_RE.search(subject)
    pr = int(pr_m.group(1)) if pr_m else None
    if pr is not None:
        run = session.exec(select(RunRow).where(RunRow.pr_number == pr, col(RunRow.issue_number).is_not(None))
                           .order_by(col(RunRow.seq).desc())).first()
        if run is not None and run.issue_number is not None:
            return run.issue_number, pr
    for m in _REF_RE.finditer(subject):
        n = int(m.group(1))
        if n != pr and session.get(IssueRow, n) is not None:
            return n, pr
    return None, pr


def _commit(session: Session, sha: str, at: str, subject: str, verified: dict[str, str]) -> DeployCommit:
    ticket, pr = _ticket_of(session, subject)
    return DeployCommit(sha=sha, subject=subject, at=at, ticket=ticket, pr=pr, verified=sha in verified)


def _is_in(git: GitCli, sha: str, prod: str | None) -> bool:
    if prod is None:
        return False
    try:
        return sha == prod or git.is_ancestor(sha, prod)
    except GitError:
        return False


class Listing(NamedTuple):
    """What the Deploy screen lists: the commit in prod, the last deployed commit, and the commits after it."""

    base: str
    prod: str | None
    last: DeployedCommit | None
    history: list[DeployedCommit]
    commits: list[DeployCommit]
    more: bool = False


_seed_lock = threading.Lock()


def _deployed(row: DeploymentRow) -> DeployedCommit:
    try:
        n = len(json.loads(row.included_json))
    except ValueError:
        n = 0
    return DeployedCommit(sha=row.sha, subject=row.subject, at=row.at, source=row.source,  # type: ignore[arg-type]
                          release=row.release, job=row.job_id, commits=n)


def _ensure_baseline(ctx: RepoContext, git: GitCli, ref: str, prod: str | None) -> None:
    """The first read records what is live as the baseline deployment: the newest ok prod deploy, else `ref`'s head.
    (`db.create_tables` makes the table empty; git is needed for the commit, so the row is seeded here.)"""
    with _seed_lock, Session(ctx.engine) as s:
        if s.exec(select(DeploymentRow.id).limit(1)).first() is not None:
            return
        row: tuple[str, str, str] | None = None
        for target in (prod, ref):
            if not target:
                continue
            try:
                found = git.recent_first_parent(target, 1)
            except GitError:
                continue
            if found:
                row = found[0]
                break
        if row is None:
            return
        s.add(DeploymentRow(sha=row[0], subject=row[2], source="baseline", at=row[1] or _now()))
        s.commit()


def _follow_prod(ctx: RepoContext, git: GitCli, prod: str | None) -> None:
    """Keep the newest row on what prod runs: a rollback, or a deploy made outside this screen (CLI, verify run)."""
    if not prod:
        return
    with _seed_lock, Session(ctx.engine) as s:
        # a commit marked as deployed by hand says nothing about what prod runs: follow the newest real record
        newest = s.exec(select(DeploymentRow).where(DeploymentRow.source != "manual")
                        .order_by(col(DeploymentRow.id).desc()).limit(1)).first()
        if newest is None or newest.sha == prod:
            return
        try:
            if git.is_ancestor(prod, newest.sha):
                source = "rollback"
            elif git.is_ancestor(newest.sha, prod):
                source = "external"
            else:
                return  # not on one line of history: leave the record alone
            found = git.recent_first_parent(prod, 1)
        except GitError:
            return
        if not found or found[0][0] != prod:
            return
        s.add(DeploymentRow(sha=prod, subject=found[0][2], source=source, at=_now()))
        s.commit()


def list_commits(ctx: RepoContext, refresh: bool = False) -> Listing:
    """The last deployed commit and the commits newer than it, newest first. Blocking."""
    project = ctx.project
    github = ctx.runtime.ports.github if ctx.runtime is not None else None
    base = base_branch_of(project, github)
    if refresh:
        _fetch(project, base)
    git, ref = _ref_of(project, github)
    prod = _prod_sha(ProdService(project))
    if not ref:
        return Listing(base, prod, None, [], [])
    _ensure_baseline(ctx, git, ref, prod)
    _follow_prod(ctx, git, prod)
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(DeploymentRow).order_by(col(DeploymentRow.id).desc()).limit(HISTORY_LIMIT)).all())
    history = [_deployed(r) for r in rows]
    last = history[0] if history else None
    try:
        recent = git.recent_first_parent(ref, RANGE_LIMIT)
    except GitError:
        return Listing(base, prod, last, history, [])
    verified = verified_shas(project)
    out: list[DeployCommit] = []
    reached = last is None
    with Session(ctx.engine) as s:
        for sha, at, subject in recent:
            if last is not None and sha == last.sha:
                reached = True
                break
            out.append(_commit(s, sha, at, subject, verified))
    # the last deployed commit is older than the newest RANGE_LIMIT: those are all pending, but older ones are not listed
    more = not reached and len(recent) >= RANGE_LIMIT
    return Listing(base, prod, last, history, out, more)


def _pick(commits: list[DeployCommit], sha: str) -> tuple[int, DeployCommit] | None:
    for i, c in enumerate(commits):
        if c.sha.startswith(sha) or sha.startswith(c.sha):
            return i, c
    return None


# -- risk ---------------------------------------------------------------------------------------

#: (path pattern, level, why, how to lower the risk)
_RISK_RULES: list[tuple[re.Pattern[str], str, str, str]] = [
    (re.compile(r"(^|/)(migrations?|alembic)/|\.sql$|(^|/)schema[^/]*\.py$"), "high", "Changes the database schema",
     "Make the migration backward compatible (add, do not drop or rename), take a database backup first and keep a downgrade."),
    (re.compile(r"(^|/)\.mifal/prod/|(^|/)deploy\.sh$"), "high", "Changes how the app is deployed",
     "Run the dry-run from the production settings and verify the commit in a sandbox first."),
    (re.compile(r"(^|/)(Dockerfile[^/]*|docker-compose[^/]*|compose\.ya?ml)$"), "medium", "Changes the container setup",
     "Build and start it in the sandbox before deploying."),
    (re.compile(r"(^|/)\.env[^/]*$|(^|/)config\.(ya?ml|json|toml|ini)$|(^|/)settings\.py$"), "medium", "Changes configuration",
     "Check that every new setting exists in prod before deploying, or give it a safe default."),
    (re.compile(r"(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|uv\.lock|poetry\.lock|Cargo\.lock|go\.sum)$"), "medium",
     "Changes the dependencies", "Verify the build in a sandbox and keep the previous lockfile for a rollback."),
    (re.compile(r"(^|/)(db|models?)\.py$"), "medium", "Changes the database models",
     "Make new columns nullable or give them defaults, so the previous release still works after a rollback."),
]
_LEVELS = {"low": 0, "medium": 1, "high": 2}


def risk_rules(sha: str, files: list[str]) -> list[DeployRisk]:
    """The fixed rules: one risk per rule that matches a changed path, with the paths named."""
    out: list[DeployRisk] = []
    for pattern, level, why, mitigation in _RISK_RULES:
        hit = [f for f in files if pattern.search(f)]
        if hit:
            shown = ", ".join(hit[:3]) + (f" and {len(hit) - 3} more" if len(hit) > 3 else "")
            out.append(DeployRisk(sha=sha, why=f"{why}: {shown}", mitigation=mitigation, level=level, source="rule"))  # type: ignore[arg-type]
    return out


def overall_level(risks: list[DeployRisk]) -> str:
    return max((r.level for r in risks), key=lambda x: _LEVELS[x], default="low")


def commit_files(git: GitCli, root: Path, sha: str) -> list[str]:
    try:
        return [name for name, _, _ in git.diff_stat(root, f"{sha}^", sha)]
    except GitError:
        return []  # the first commit of a repo has no parent


_FIX_RE = re.compile(r"\b(fix(es|ed)?|bug|hotfix|regression|crash)\b", re.IGNORECASE)
_PREFIX_RE = re.compile(r"^\s*mifal\(#\d+\):\s*|\s*\(#\d+\)\s*$")


def summarize(commits: list[DeployCommit], titles: dict[int, str]) -> DeploySummary:
    """New features and bug fixes of the commits, from the ticket titles and the subjects (no agent needed)."""
    out = DeploySummary()
    seen: set[str] = set()
    for c in commits:
        text = _PREFIX_RE.sub("", titles.get(c.ticket or -1) or c.subject).strip() or c.subject
        if text in seen:
            continue
        seen.add(text)
        (out.fixes if _FIX_RE.search(text) else out.features).append(text)
    return out


def _risk_level(run: RunRow | None) -> str:
    if run is None or not run.risk_json:
        return ""
    try:
        data = json.loads(run.risk_json)
    except ValueError:
        return ""
    return str(data.get("level") or "") if isinstance(data, dict) else ""


def describe(ctx: RepoContext, sha: str) -> DeployRelease:
    """What shipping `sha` puts in prod. 422 `DeployError` when it is not one of the listed commits. Blocking."""
    project = ctx.project
    listing = list_commits(ctx)
    prod = listing.prod
    found = _pick(listing.commits, sha)
    if found is None:
        raise DeployError(422, "that commit is not one of the commits waiting to be deployed", "unknown_commit")
    chosen = found[1]
    git = GitCli(project.root)
    in_range: list[DeployCommit] = listing.commits[found[0]:]  # the picked commit and every pending commit before it
    tickets: list[DeployTicket] = []
    warnings: list[DeployWarning] = []
    included: set[int] = set()
    with Session(ctx.engine) as s:
        runs: dict[int, RunRow] = {}
        for c in in_range:
            if c.ticket is None or c.ticket in included:
                continue
            included.add(c.ticket)
            issue = s.get(IssueRow, c.ticket)
            run = s.exec(select(RunRow).where(RunRow.issue_number == c.ticket, col(RunRow.pr_number).is_not(None))
                         .order_by(col(RunRow.seq).desc())).first()
            if run is not None:
                runs[c.ticket] = run
            tickets.append(DeployTicket(
                number=c.ticket, title=issue.title if issue else c.subject, sha=c.sha,
                umbrella=bool(issue and issue.umbrella), parent=issue.parent if issue else None,
            ))
        # a partial umbrella: some sub-tickets of the same umbrella are not merged at (or before) this commit
        cut = _parse(chosen.at)
        for parent in sorted({t.parent for t in tickets if t.parent is not None}):
            siblings = list(s.exec(select(IssueRow).where(IssueRow.parent == parent)).all())
            missing: list[int] = []
            for sib in siblings:
                if sib.number in included:
                    continue
                run = s.exec(select(RunRow).where(RunRow.issue_number == sib.number, RunRow.pr_state == "merged")
                             .order_by(col(RunRow.seq).desc())).first()
                merged_at = _parse(run.pr_merged_at) if run is not None else None
                if merged_at is None or (cut is not None and merged_at > cut):
                    missing.append(sib.number)
            if missing:
                total = len(siblings)
                done = total - len(missing)
                warnings.append(DeployWarning(
                    kind="partial_umbrella",
                    text=f"Only part of umbrella #{parent} is included ({done} of {total} sub-tickets); "
                         f"not in this commit: {', '.join('#' + str(n) for n in missing)}.",
                ))
        high = [n for n, r in runs.items() if _risk_level(r) == "high"]
        if high:
            warnings.append(DeployWarning(
                kind="high_risk", text=f"High-risk changes in this release: {', '.join('#' + str(n) for n in sorted(high))}.",
            ))
    risks = _commit_risks(git, project.root, in_range, runs)
    if prod and not _is_in(git, prod, chosen.sha):
        warnings.append(DeployWarning(kind="not_newer", text="Prod is on a commit that is not an ancestor of this one."))
    toggle_views, available = _toggles(ctx, included)
    for t in toggle_views:
        if t.in_release and t.state == "on":
            warnings.append(DeployWarning(kind="toggle_on", text=f"Toggle {t.name} (#{t.ticket}) is already On in prod."))
    if toggles.service_of(ctx) is not None and not available:
        warnings.append(DeployWarning(kind="toggles_unavailable", text="The toggle service did not answer: toggle states are unknown."))
    verified_ok = chosen.sha in verified_shas(project)
    if not verified_ok:
        warnings.insert(0, DeployWarning(kind="unverified", text="This commit has not been verified in the sandbox."))
    for t in tickets:
        t.toggle_names = [x.name for x in toggle_views if x.ticket == t.number]
    return DeployRelease(
        live_check=_live_view(ctx, git, chosen.sha),
        commit=chosen, commits=in_range, tickets=tickets, toggles=toggle_views, toggles_available=available,
        warnings=warnings, verified=verified_ok, last_deployed=listing.last,
        summary=summarize(in_range, {t.number: t.title for t in tickets}), risks=risks,
        overall_risk=overall_level(risks),  # type: ignore[arg-type]
    )


def _live_view(ctx: RepoContext, git: GitCli, sha: str) -> DeployLiveCheck:
    """The live version and how `sha` relates to it. Reads the release log; never runs deploy.sh."""
    from . import live_version

    live = live_version.read(ctx.project, ctx.engine)
    relation = live_version.compare(git, live.sha, sha)
    lost = []
    if live.sha and relation in ("diverged", "unknown"):
        lost = [DeployLostCommit(sha=s, subject=subj) for s, subj in live_version.lost(git, live.sha, sha)]
    return DeployLiveCheck(relation=relation, live_sha=live.sha, live_release=live.release, reason=live.reason, lost=lost)


def _commit_risks(git: GitCli, root: Path, commits: list[DeployCommit], runs: dict[int, RunRow]) -> list[DeployRisk]:
    """The fixed rules per commit (changed paths) and the risk check's `high` of the commit's ticket run."""
    out: list[DeployRisk] = []
    for c in commits:
        out += risk_rules(c.sha, commit_files(git, root, c.sha))
        run = runs.get(c.ticket) if c.ticket is not None else None
        if _risk_level(run) == "high":
            note = ""
            try:
                note = str((json.loads(run.risk_json or "{}") or {}).get("note") or "")  # type: ignore[union-attr]
            except ValueError:
                pass
            out.append(DeployRisk(
                sha=c.sha, level="high", source="run",
                why=f"Ticket #{c.ticket} was rated high risk by the risk check" + (f": {note}" if note else "."),
                mitigation="Ship it with its feature toggle off, or leave this commit out of this deployment.",
            ))
    return out


def _toggles(ctx: RepoContext, tickets: set[int]) -> tuple[list[DeployToggle], bool]:
    """The live toggle states from the prod toggle service: those of the release's tickets, then the rest."""
    service = toggles.service_of(ctx)
    if service is None:
        return [], False
    try:
        items = service.toggles()
    except Exception as exc:  # noqa: BLE001 - an unreachable service is a note on the screen, not an error
        log.info("deploy manager: toggle states unavailable: %s", type(exc).__name__)
        return [], False
    out = [DeployToggle(name=t.name, state=t.state, ticket=t.ticket, in_release=t.ticket in tickets) for t in items]
    out.sort(key=lambda t: (not t.in_release, t.name))
    return out, True


# -- jobs ---------------------------------------------------------------------------------------


def _job_dir(project: Project, job_id: str) -> Path:
    return manager_dir(project) / job_id


def _save(project: Project, job: DeployJob) -> None:
    data = job.model_dump(exclude={"log", "smoke"})
    atomic_write(_job_dir(project, job.id) / "state.json", json.dumps(data))


def _append(project: Project, job: DeployJob, text: str) -> None:
    text = ProdService(project).redactor().text(text)
    with (_job_dir(project, job.id) / "log.txt").open("a", encoding="utf-8") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def get_job(project: Project, job_id: str) -> DeployJob | None:
    if not JOB_ID_RE.match(job_id):
        return None
    d = _job_dir(project, job_id)
    # Ask whether the thread lives BEFORE reading the file: it saves its final state and only then leaves `_running`,
    # so "not live" means the final state is already on disk.
    with _state_lock:
        live = _running.get(str(project.root)) == job_id
    try:
        job = DeployJob.model_validate(json.loads((d / "state.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    if job.state == "running" and not live:
        job.state = "interrupted"  # a restart killed it
    job.log = _read(d / "log.txt")[-LOG_CAP:]
    try:
        smoke = json.loads((d / "smoke" / SMOKE_JSON).read_text(encoding="utf-8"))
        job.smoke = smoke if isinstance(smoke, dict) else None
    except (OSError, ValueError):
        job.smoke = None
    return job


def latest_job(project: Project) -> DeployJob | None:
    base = manager_dir(project)
    if not base.is_dir():
        return None
    for d in sorted((p for p in base.iterdir() if p.is_dir() and JOB_ID_RE.match(p.name)), reverse=True):
        job = get_job(project, d.name)
        if job is not None:
            return job
    return None


def _new_id(project: Project) -> str:
    base = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    job_id, n = base, 1
    while _job_dir(project, job_id).exists():
        job_id, n = f"{base}-{n}", n + 1
    return job_id


def sandbox_configured(project: Project) -> bool:
    """At least one sandbox exists (`.mifal/sandbox/<name>/`)."""
    return bool(sandbox.names(project))


def _last_sandbox_jobs(project: Project, limit: int = 100) -> dict[str, SandboxJobRef]:
    """The newest verify job of each sandbox, from the job states (cheap: no logs)."""
    base = manager_dir(project)
    out: dict[str, SandboxJobRef] = {}
    if not base.is_dir():
        return out
    dirs = sorted((p for p in base.iterdir() if p.is_dir() and JOB_ID_RE.match(p.name)), reverse=True)[:limit]
    for d in dirs:
        try:
            data = json.loads((d / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = str(data.get("sandbox_name") or "") if isinstance(data, dict) else ""
        if name and name not in out:
            out[name] = SandboxJobRef(
                holder=f"verify job {d.name}", kind="verify", sha=str(data.get("sha") or ""),
                started_at=str(data.get("started_at") or ""),
            )
    return out


def sandbox_views(ctx: RepoContext) -> list[SandboxView]:
    """Every sandbox of the repo with its state and last job. Blocking."""
    return sandbox.views(ctx.project, ctx.engine, _last_sandbox_jobs(ctx.project))


def sandbox_user(project: Project, name: str) -> str:
    """"verify job <id>" while a verify that uses (or waits for) the sandbox runs, else "". """
    with _state_lock:
        running = _running.get(str(project.root))
    if running is None:
        return ""
    job = get_job(project, running)
    if job is not None and job.kind == "verify" and job.sandbox_name == name and job.state == "running":
        return f"verify job {job.id}"
    return ""


def view(ctx: RepoContext, refresh: bool = False) -> DeployManagerView:
    """Blocking."""
    project = ctx.project
    svc = ProdService(project)
    problems = svc.problems()
    listing = list_commits(ctx, refresh)
    job = latest_job(project)
    with _state_lock:
        running = str(project.root) in _running
    return DeployManagerView(
        configured=not problems, problems=problems, settings_link="" if not problems else f"/r/{ctx.id}/settings",
        sandbox_configured=sandbox_configured(project), sandboxes=sandbox_views(ctx),
        default_sandbox=sandbox.get_default(project, ctx.engine), deploys_paused=prod_verify.deploys_paused(project),
        base=listing.base, in_prod_sha=listing.prod, last_deployed=listing.last, deployments=listing.history,
        commits=listing.commits, more=listing.more, job=job, locked=running or svc.busy(),
    )


def _check_can_start(ctx: RepoContext, kind: str, sha: str, confirm: str = "",
                     sandbox_name: str = "") -> tuple[DeployCommit, list[DeployCommit]]:
    """The listed commit (not yet deployed) and the commits that go with it; raises DeployError when the action may
    not start now. A deploy of a commit that was not verified in the sandbox needs `confirm` to be "yes"."""
    project = ctx.project
    svc = ProdService(project)
    if kind == "deploy":
        if not svc.configured():
            raise DeployError(409, "no deployment is configured for this repo: set it up in the repo settings", "not_configured")
        if prod_verify.deploys_paused(project):
            raise DeployError(409, "all deploys are paused (Settings → Pause all deploys)", "paused")
    elif not sandbox_configured(project):
        raise DeployError(409, "no sandbox is configured: add one in the repo settings (Sandboxes)", "no_sandbox")
    elif sandbox_name and sandbox_name not in sandbox.names(project):
        raise DeployError(422, f"no such sandbox: {sandbox_name}", "unknown_sandbox")
    commits = list_commits(ctx).commits
    found = _pick(commits, sha)
    if found is None:
        raise DeployError(422, "that commit is not one of the commits waiting to be deployed", "unknown_commit")
    chosen = found[1]
    if kind == "deploy" and not chosen.verified and confirm.strip().lower() != "yes":
        raise DeployError(422, 'this commit was not verified in the sandbox: type "yes" to deploy it anyway', "confirm")
    if svc.busy():
        raise DeployError(409, "another production action is running: wait for it to finish", "busy")
    index = sources_of(ctx).index
    if index is not None and any(r.kind == "verify" for r in index.active()):
        raise DeployError(409, "a prod verify run is open: wait for it to finish", "busy")
    return chosen, commits[found[0]:]


def _live_check(ctx: RepoContext, sha: str, confirm: str) -> str | None:
    """Never older over newer (docs/prod.md): a commit the live one contains is refused, also with a typed yes. When the
    live version is unknown or on another line of history, the typed yes is carried into the deploy as `confirm_live`.
    `confirm` is the yes for the live version only: the sandbox warning's yes does not count here."""
    from . import live_version

    live = live_version.read(ctx.project, ctx.engine)
    if live.sha is None:
        if confirm.strip().lower() != "yes":
            raise DeployError(422, f'mifal cannot tell what is live ({live.reason}): type "yes" to deploy anyway', "confirm")
        return "unknown"
    relation = live_version.compare(GitCli(ctx.project.root), live.sha, sha)
    if relation == "contained":
        raise DeployError(409, f"{sha[:7]} is already live (commit {live.sha[:7]}): nothing to deploy; use Rollback to go back", "already_live")
    if relation == "newer":
        return None
    if confirm.strip().lower() != "yes":
        why = "is on another line of history than" if relation == "diverged" else "cannot be compared with"
        raise DeployError(422, f'{sha[:7]} {why} the live commit {live.sha[:7]}: type "yes" to deploy anyway', "confirm")
    return live.sha


def _revert_check(ctx: RepoContext, sha: str, confirm: str) -> None:
    """A rolled-back change is never deployed again without an approval: while its revert PR is open nothing that
    contains it ships; once the revert is on main, a commit that has the change but not the revert needs the typed yes."""
    group = getattr(ctx.runtime, "deploy_group", None)
    if group is None:
        return
    revert_sha, revert_open = group.revert_status(sha)
    if revert_open:
        raise DeployError(409, group.revert_open_text(sha), "revert_open")
    if revert_sha is not None and confirm.strip().lower() != "yes":
        raise DeployError(422, f'{sha[:7]} still contains a change that was rolled back; its revert {revert_sha[:7]} is '
                               'not in it: type "yes" to deploy anyway', "confirm")


def start(ctx: RepoContext, kind: str, sha: str, notify: Notify | None = None, exclude: list[str] | None = None,
          confirm: str = "", sandbox_name: str = "", confirm_live_text: str = "") -> DeployJob:
    """Start a `verify` or `deploy` of a listed commit in a background thread. Blocking until it is started.
    `exclude` are the commits the person switched off: they are kept with the deployment record (the range up to `sha`
    is still what ships). A verify runs in `sandbox_name`, else in the default sandbox."""
    project = ctx.project
    chosen, in_range = _check_can_start(ctx, kind, sha, confirm, sandbox_name)
    confirm_live = _live_check(ctx, chosen.sha, confirm_live_text) if kind == "deploy" else None
    if kind == "deploy":
        _revert_check(ctx, chosen.sha, confirm_live_text)
    chosen_sandbox = (sandbox_name or sandbox.get_default(project, ctx.engine)) if kind == "verify" else ""
    full = chosen.sha
    off = [c.sha for c in in_range if any(c.sha.startswith(e) or e.startswith(c.sha) for e in exclude or [])]
    plan = _Plan(subject=chosen.subject, included=[c.sha for c in in_range if c.sha not in off], excluded=off)
    key = str(project.root)
    with _state_lock:
        if key in _running:
            raise DeployError(409, "a deploy manager job is already running for this repo", "busy")
        job = DeployJob(id=_new_id(project), kind=kind, state="running", sha=full, started_at=_now(),  # type: ignore[arg-type]
                        phase="sandbox" if kind == "verify" else "deploy", sandbox_name=chosen_sandbox)
        _running[key] = job.id
    try:
        _job_dir(project, job.id).mkdir(parents=True)
        _save(project, job)
        target = _verify_job if kind == "verify" else _deploy_job
        args = (project, job, notify) if kind == "verify" else (project, job, notify, ctx.engine, plan, confirm_live)
        def run_job() -> None:
            try:
                target(*args)
            finally:
                _settle(ctx)  # what the job put live is finished (docs/prod.md)

        thread = threading.Thread(target=run_job, name=f"mifal-deploy-{job.id}", daemon=True)
        with _state_lock:
            _threads[key] = thread
        thread.start()
    except BaseException:
        with _state_lock:
            _running.pop(key, None)
        raise
    return job


def _settle(ctx: RepoContext) -> None:
    """Waiting tickets whose commit is now live are finished. Runs on the runtime's loop: it writes runs and events."""
    runtime = ctx.runtime
    loop = getattr(runtime, "_loop", None)
    if runtime is None or loop is None:
        return

    def go() -> None:
        try:
            runtime.deploy_group.settle()
        except Exception:  # noqa: BLE001 - a settle that fails is repeated by the next read of the list
            log.exception("could not settle the waiting deploys")

    try:
        loop.call_soon_threadsafe(go)
    except RuntimeError:  # the loop is closed: the runtime is stopping, the next start settles
        log.info("the runtime stopped before the waiting deploys were settled")


def _reopen_rolled_back(ctx: RepoContext, rolled_sha: str, target_release: str) -> None:
    """After a rollback from the Deploy page the tickets of the rolled-back range wait again. On the runtime's loop."""
    runtime = ctx.runtime
    loop = getattr(runtime, "_loop", None)
    if runtime is None or loop is None:
        return

    def go() -> None:
        try:
            runtime.deploy_group.reopen_after_rollback(rolled_sha, target_release, None)
        except Exception:  # noqa: BLE001 - the rollback itself worked; the log tells what failed
            log.exception("could not reopen the tickets after a rollback")

    try:
        loop.call_soon_threadsafe(go)
    except RuntimeError:
        log.info("the runtime stopped before the rolled-back tickets were reopened")


def mark_deployed(ctx: RepoContext, sha: str, exclude: list[str] | None = None, confirm: str = "") -> DeployedCommit:
    """Record a listed commit as deployed without deploying it (no deploy command, job, smoke or sandbox run), for
    projects that need no real deploy or a deploy made by hand. Blocking."""
    if confirm.strip().lower() != "yes":
        raise DeployError(422, 'marking a commit as deployed needs a confirmation: type "yes"', "confirm")
    project = ctx.project
    with _state_lock:
        if str(project.root) in _running:
            raise DeployError(409, "a deploy manager job is already running for this repo", "busy")
    if ProdService(project).busy():
        raise DeployError(409, "another production action is running: wait for it to finish", "busy")
    commits = list_commits(ctx).commits
    found = _pick(commits, sha)
    if found is None:
        raise DeployError(422, "that commit is not one of the commits waiting to be deployed", "unknown_commit")
    index, chosen = found
    in_range = commits[index:]
    off = [c.sha for c in in_range if any(c.sha.startswith(e) or e.startswith(c.sha) for e in exclude or [])]
    included = [c.sha for c in in_range if c.sha not in off]
    with _seed_lock, Session(ctx.engine) as s:
        row = DeploymentRow(sha=chosen.sha, subject=chosen.subject, source="manual", included_json=json.dumps(included),
                            excluded_json=json.dumps(off), at=_now())
        s.add(row)
        s.commit()
        s.refresh(row)
        deployed = _deployed(row)
    _settle(ctx)
    return deployed


def wait_idle(project: Project, timeout_s: float = 60.0) -> bool:
    """Wait for the repo's job thread to end (tests, shutdown). True when none is running."""
    with _state_lock:
        thread = _threads.get(str(project.root))
    if thread is not None:
        thread.join(timeout_s)
        return not thread.is_alive()
    return True


def _finish(project: Project, job: DeployJob, state: str, summary: str) -> None:
    job.state = state  # type: ignore[assignment]
    job.summary = ProdService(project).redactor().text(summary)
    job.phase = ""
    job.finished_at = _now()
    _save(project, job)
    _release(project, job)


def _release(project: Project, job: DeployJob) -> None:
    """The repo may start another job (only if the running one is this job)."""
    with _state_lock:
        if _running.get(str(project.root)) == job.id:
            del _running[str(project.root)]


def _crash(project: Project, job: DeployJob, exc: BaseException) -> None:
    log.exception("deploy manager job %s crashed", job.id)
    with contextlib.suppress(Exception):
        _append(project, job, f"The job crashed: {type(exc).__name__}: {exc}")
    _finish(project, job, "failed", f"The job crashed: {type(exc).__name__}: {exc}")


def _smoke_suite(project: Project, git: GitCli, sha: str, out_dir: Path, url: str | None) -> dict[str, Any]:
    """Run the smoke suite of commit `sha` against `url` (None: prod's own url); returns the report as a dict."""
    return smoke_in_snapshot(project, git, sha, out_dir, url).model_dump(mode="json")


def _smoke_ok(report: dict[str, Any]) -> tuple[bool, str]:
    run = _report_run(report, id="", source="manual", at="")
    if run is None:
        return False, "the smoke report is unreadable"
    if report.get("errors"):
        return False, "smoke tests could not run: " + "; ".join(str(e) for e in report["errors"])[:300]
    return run.ok, f"{run.passed} of {run.total} smoke checks passed"


# -- verify -------------------------------------------------------------------------------------


def _verify_job(project: Project, job: DeployJob, notify: Notify | None) -> None:
    out_dir = _job_dir(project, job.id)
    git = GitCli(project.root)
    tmp: Path | None = None
    name = job.sandbox_name
    held = False
    target: sandbox.Target | None = None

    def say(text: str) -> None:
        _append(project, job, text)

    try:
        ref = SandboxJobRef(holder=f"verify job {job.id}", kind="verify", sha=job.sha, started_at=job.started_at)
        job.phase = "sandbox"
        _save(project, job)

        def waiting(text: str) -> None:
            # Log first: a poller that sees phase "waiting" must also see why.
            say(text[:1].upper() + text[1:])
            job.phase = "waiting"
            _save(project, job)

        sandbox.acquire(project, name, ref, on_wait=waiting)
        held = True
        job.phase = "sandbox"
        _save(project, job)
        tmp = Path(tempfile.mkdtemp(prefix="mifal-deploy-sandbox-"))
        work = tmp / "src"
        say(f"Checking out {job.sha[:7]} for sandbox {name}")
        git.ensure_detached_worktree(work, job.sha)
        target = sandbox.new_target(project, name)
        say(f"Starting sandbox {name} on port {target.port}")
        res = sandbox.start_and_wait(project, target, job.sha, work, say)
        if res.status != "ok":
            _finish(project, job, "failed", f"Verify failed: {res.summary or 'the sandbox did not come up'}")
            return
        job.phase = "smoke"
        _save(project, job)
        say(f"The sandbox answers at {target.url}: running the smoke tests")
        report = _smoke_suite(project, git, job.sha, out_dir / "smoke", target.url)
        ok, text = _smoke_ok(report)
        job.smoke_ok = ok
        say(text)
        if ok:
            _mark_verified(project, job.sha, job.id, name)
        _finish(project, job, "passed" if ok else "failed", f"Verify {'passed' if ok else 'failed'}: {text}")
    except Exception as exc:  # noqa: BLE001
        _crash(project, job, exc)
    finally:
        if target is not None:
            with contextlib.suppress(Exception):
                sandbox.bring_down(project, target, say)
        if tmp is not None:
            with contextlib.suppress(Exception):
                git.remove_worktree(tmp / "src")
            shutil.rmtree(tmp, ignore_errors=True)
        if held:
            sandbox.release(project, name)
        _release(project, job)


# -- deploy -------------------------------------------------------------------------------------


def _previous_release(svc: ProdService, release: str) -> str | None:
    """The release that was live before `release` (the newest other ok deploy or rollback)."""
    for e in svc.history(200):
        if e.action in ("deploy", "rollback") and e.result == "ok" and e.release and e.release != release:
            return e.release
    return None


class _Plan(NamedTuple):
    """What a deploy job records once prod is on the commit."""

    subject: str
    included: list[str]
    excluded: list[str]


def _record_deployment(engine: Engine, job: DeployJob, plan: _Plan) -> None:
    with Session(engine) as s:
        newest = s.exec(select(DeploymentRow).order_by(col(DeploymentRow.id).desc()).limit(1)).first()
        if newest is not None and newest.sha == job.sha and newest.source in ("external", "rollback"):
            # a read of the screen saw prod move first and recorded it: this row is the same deployment
            newest.source, newest.job_id, newest.release = "deploy", job.id, job.release
            newest.included_json, newest.excluded_json = json.dumps(plan.included), json.dumps(plan.excluded)
            s.add(newest)
            s.commit()
            return
        s.add(DeploymentRow(
            sha=job.sha, subject=plan.subject, source="deploy", included_json=json.dumps(plan.included),
            excluded_json=json.dumps(plan.excluded), job_id=job.id, release=job.release, at=_now(),
        ))
        s.commit()


def _deploy_job(project: Project, job: DeployJob, notify: Notify | None, engine: Engine | None = None,
                plan: _Plan | None = None, confirm_live: str | None = None) -> None:
    git = GitCli(project.root)
    svc = ProdService(project, engine)
    try:
        _append(project, job, f"Deploying {job.sha[:7]} with deploy.sh")
        try:
            entry, result = asyncio.run(svc.deploy(job.sha, confirm_live=confirm_live))
        except ProdError as exc:
            _append(project, job, str(exc))
            _finish(project, job, "failed", f"The deploy could not start: {exc}")
            return
        job.release = result.release or entry.release
        if result.status != "ok":
            _append(project, job, result.summary or "deploy.sh reported a failure")
            if result.logs_hint:
                _append(project, job, result.logs_hint)
            logs = asyncio.run(svc.logs())
            if logs:
                _append(project, job, "Recent production logs:\n" + logs)
            _finish(project, job, "failed", f"The deploy failed: {result.summary or 'deploy.sh reported a failure'}")
            return
        _append(project, job, f"Deployed as release {job.release or '(unnamed)'}: {result.summary}")
        if result.logs_hint:  # e.g. what the wall would have blocked under `report` (#1472); the status stays
            _append(project, job, svc.redactor().text(result.logs_hint))
        if engine is not None and plan is not None:  # prod is on this commit now, whatever the smoke says
            _record_deployment(engine, job, plan)
        job.phase = "post_smoke"
        _save(project, job)
        _append(project, job, "Running the smoke tests against prod")
        report: dict[str, Any] = {}
        try:
            report = _smoke_suite(project, git, job.sha, _job_dir(project, job.id) / "smoke", None)
            ok, text = _smoke_ok(report)
            not_run = any(str(e).startswith(NOT_RUN_PREFIX) for e in report.get("errors") or [])
        except Exception as exc:  # noqa: BLE001 - prod is already on the new release: a crash here still suggests a rollback
            log.exception("post-deploy smoke of job %s crashed", job.id)
            not_run = False
            ok, text = False, f"deployed, smoke could not run: {type(exc).__name__}: {exc}"
        if not_run:  # the wall could not start (#1472): the release is live and not verified; not a failing service
            _append(project, job, text)
            _finish(project, job, "failed", f"Deployed {job.sha[:7]} as {job.release}, but {text}")
            return
        job.smoke_ok = ok
        _append(project, job, text)
        for w in report.get("warnings") or []:  # the wall's report line of the smoke run (#1472)
            _append(project, job, svc.redactor().text(str(w)))
        if ok:
            _finish(project, job, "passed", f"Deployed {job.sha[:7]} as {job.release}; {text}")
            return
        job.rollback_to = _previous_release(svc, job.release)
        job.rollback_suggested = job.rollback_to is not None
        _finish(project, job, "failed", f"Deployed {job.sha[:7]} as {job.release}, but the smoke tests failed: {text}")
        if notify is not None:
            advice = f"Roll back to {job.rollback_to}?" if job.rollback_to else "There is no earlier release to roll back to."
            with contextlib.suppress(Exception):
                notify(f"🚨 Smoke tests failed after deploying {job.sha[:7]} ({project.root.name}). {advice} "
                       "Nothing was rolled back: open the Deploy screen to decide.")
    except Exception as exc:  # noqa: BLE001
        _crash(project, job, exc)
    finally:
        _release(project, job)


async def rollback(ctx: RepoContext, job_id: str, confirm: str) -> DeployJob:
    """The suggested rollback of a failed post-deploy smoke, after the user confirmed it by typing the release."""
    project = ctx.project
    job = get_job(project, job_id)
    if job is None:
        raise DeployError(404, "no such job", "not_found")
    if not job.rollback_suggested or not job.rollback_to or job.rolled_back:
        raise DeployError(409, "no rollback is suggested for this job", "no_rollback")
    if confirm != job.rollback_to:
        raise DeployError(422, "type the release name to confirm the rollback", "confirm")
    with _state_lock:
        if str(project.root) in _running:
            raise DeployError(409, "a deploy manager job is running: wait for it to finish", "busy")
    svc = ProdService(project)
    try:
        entry, result = await svc.rollback(job.rollback_to)
    except ProdError as exc:
        raise DeployError(409 if isinstance(exc, ProdBusy) else 422, str(exc), "prod") from exc
    if result.status != "ok":
        raise DeployError(502, f"the rollback failed: {result.summary}", "rollback_failed")
    job.rolled_back = True
    _save(project, job)
    _append(project, job, f"Rolled back to {entry.release}: {result.summary}")
    _reopen_rolled_back(ctx, job.sha, entry.release)
    return get_job(project, job_id) or job
