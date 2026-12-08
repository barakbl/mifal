"""The "Add feature toggle support" card (issue #180, docs/toggles.md "Adding toggle support to a service").

A service gets feature toggles when it hosts the `/__mifal/` contract. This module opens ONE setup ticket for that,
generates the two tokens into the repo's `.env`, fills `toggles:` in `prod.yaml` and works out, every time, how far
the repo got: never a stored "done" flag. Until the service is **connected**, the planner gives the repo's tickets no
toggle (`planner_block_reason`). Token values stay in `.env`: they never go in the ticket, a log or an API answer,
except the one `reveal` copy action."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import yaml
from mifal import yamlio
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import envvars
from . import settings as settings_mod
from .config import Project
from .db import IssueRow
from .prod import CONFIG, ProdError, ProdService, prod_dir
from .prod_setup import _check_url
from .schemas import (
    ENV_NAME_PATTERN,
    PrRef,
    TogglesSetupTicket,
    TogglesSetupView,
)
from .toggles import TOKEN_ENV_PREFIX, Service, ToggleServiceError, load_prod
from .util import atomic_write

if TYPE_CHECKING:
    from .hub import RepoContext

log = logging.getLogger("mifal.toggles_setup")

MARKER = "<!-- mifal:toggle-setup -->"
TITLE = "Add feature toggle support"
PROD_ADMIN_ENV = "MIFAL_ADMIN_TOKEN"
PROD_SMOKE_ENV = "MIFAL_SMOKE_TOKEN"
PROXIES_ENV = "MIFAL_TRUSTED_PROXIES"
CACHE_TTL_S = 60.0
_NAME_RE = re.compile(ENV_NAME_PATTERN)


class SetupError(Exception):
    """The button cannot do its job (no prod config, no workflow, GitHub off). `status` is the HTTP status."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Sources:
    """What the setup state is worked out from (a repo context, or the executor's environment)."""

    project: Project
    engine: Engine
    index: Any  # RunIndex: `.list(ticket=...)`
    github: Any | None  # GitHub port: `.get_pr(number)`


def sources_of(ctx: RepoContext) -> Sources:
    rt = ctx.runtime
    return Sources(ctx.project, ctx.engine, getattr(rt, "index", None), rt.ports.github if rt is not None else None)


# -- names, stack, ticket text ----------------------------------------------------------------


def repo_key(project: Project) -> str:
    from . import explorer

    return re.sub(r"[^A-Z0-9]+", "_", explorer.repo_name(project).upper()).strip("_") or "REPO"


def env_names(project: Project) -> tuple[str, str]:
    key = repo_key(project)
    return f"{TOKEN_ENV_PREFIX}{key}_ADMIN_TOKEN", f"{TOKEN_ENV_PREFIX}{key}_SMOKE_TOKEN"


def detect_stack(project: Project) -> str:
    """A read-only look at the dependency files: `fastapi-sqlalchemy` (the reference module in
    `contrib/toggles-fastapi/` fits) or `other` (implement the contract from docs/toggles.md in that stack)."""
    text = ""
    for name in ("pyproject.toml", "requirements.txt", "server/pyproject.toml", "backend/pyproject.toml",
                 "server/requirements.txt", "backend/requirements.txt", "api/requirements.txt"):
        try:
            text += (project.root / name).read_text(encoding="utf-8", errors="replace").lower() + "\n"
        except OSError:
            continue
    has = lambda pkg: re.search(rf"(?<![\w-]){pkg}(?![\w-])", text) is not None  # noqa: E731
    return "fastapi-sqlalchemy" if has("fastapi") and has("sqlalchemy") else "other"


def setup_ticket_text(stack: str, project: Project) -> tuple[str, str]:
    """Title and body of the setup ticket. No token value is ever part of it."""
    admin_env, smoke_env = env_names(project)
    if stack == "fastapi-sqlalchemy":
        how = (
            "This service is FastAPI + SQLAlchemy: copy the reference module `contrib/toggles-fastapi/` from the "
            "mifal repo (see `docs/toggles.md`) and wire it in."
        )
    else:
        how = (
            "Implement the `/__mifal/` contract from `docs/toggles.md` in this repo's own stack (mifal's "
            "`contrib/toggles-fastapi/` is the reference for the behaviour)."
        )
    body = f"""{MARKER}
Add feature toggle support to this service, so mifal can switch features Off / Testers / On from its Toggles page.

{how}

This ticket is the setup itself: it is **not** behind a toggle, and it is not a feature ticket.

## Acceptance criteria

- [ ] The `/__mifal` router is mounted, under the paths this repo uses (behind its proxy and auth rules).
- [ ] The three tables (toggles, history, testers) are created through the repo's migrations.
- [ ] `is_on(request, name)` is exported where request handlers can use it.
- [ ] A dedicated **non-admin smoke user** exists, with `mint_session`, so smoke tests can sign in.
- [ ] `{PROD_ADMIN_ENV}`, `{PROD_SMOKE_ENV}` and `{PROXIES_ENV}` are read from the environment and added to the repo's deploy config or compose file **with no values**.
- [ ] A public `GET /api/features` (or under the repo's API prefix) returns the names of the toggles that are on for the caller, using the same IP rules, so the web app can switch features. If the repo has a frontend, add a small web helper for it.
- [ ] Tests, including one that checks every contract endpoint and its error codes.
- [ ] The repo's docs describe the toggles, the three variables and `/api/features`.

mifal has already put the tokens in its own `.env` (`{admin_env}`, `{smoke_env}`). Do not look for them and do not
write token values anywhere in the repo: the person who deploys sets `{PROD_ADMIN_ENV}` and `{PROD_SMOKE_ENV}` in
production's environment.
"""
    return TITLE, body


# -- tokens and config ------------------------------------------------------------------------


def ensure_tokens(project: Project) -> None:
    """Both tokens into `.env` (only the missing ones, so a second click never rotates). They are not added to
    `env_allow`: mifal's own `Service` reads them directly, and agents and checks must not see them."""
    envvars.set_missing(project, {n: secrets.token_urlsafe(32) for n in env_names(project)})


def write_prod_toggles(project: Project, dry: bool = False) -> None:
    """Merge `toggles: {base_url, admin_token_env, smoke_token_env}` into `prod.yaml` (other keys are kept). `dry`
    only validates (raises `SetupError`)."""
    path = prod_dir(project) / CONFIG
    if not path.is_file():
        raise SetupError("production is not set up for this repo: set it up first", 409)
    try:
        loaded = yamlio.load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SetupError(f"{CONFIG} could not be read: {exc}", 422) from exc
    data: dict[str, Any] = loaded if isinstance(loaded, dict) else {}
    section = data.get("toggles") if isinstance(data.get("toggles"), dict) else {}
    base = section.get("base_url") or data.get("url")
    if not isinstance(base, str) or not base.strip():
        raise SetupError("prod.yaml has no url: set the production URL first", 409)
    admin_env, smoke_env = env_names(project)
    for name in (admin_env, smoke_env):
        if not _NAME_RE.match(name) or not name.startswith(TOKEN_ENV_PREFIX):
            raise SetupError(f"invalid env var name {name!r}", 422)
    try:
        _check_url("toggles.base_url", base.strip(), required=True)
    except ProdError as exc:
        raise SetupError(str(exc), 422) from exc
    new = {**section, "base_url": base.strip(), "admin_token_env": admin_env, "smoke_token_env": smoke_env}
    if dry or new == section:
        return
    data["toggles"] = new
    atomic_write(path, yamlio.dump(data, sort_keys=False, allow_unicode=True))


# -- the connection check ---------------------------------------------------------------------


@dataclass
class CheckResult:
    ok: bool
    count: int = 0
    reason: str = ""
    hint: str = ""
    at: str = ""


_cache: dict[str, tuple[float, CheckResult]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _classify(exc: ToggleServiceError, admin_env: str) -> CheckResult:
    at = _now()
    if exc.status in (401, 403):
        return CheckResult(
            False, reason=f"401: the admin token is not set in prod ({exc})",
            hint=f"Set {PROD_ADMIN_ENV} in prod's environment to the value of {admin_env} (use the copy button), then redeploy.",
            at=at,
        )
    if exc.status == 404:
        return CheckResult(
            False, reason=f"404: the /__mifal router is not mounted ({exc})",
            hint="Mount the /__mifal router in the service and deploy it (see docs/toggles.md).", at=at,
        )
    if exc.status is None and str(exc).startswith("cannot reach"):
        return CheckResult(
            False, reason=f"unreachable: {exc}",
            hint="Check that prod is up and that `toggles.base_url` in prod.yaml is its public URL.", at=at,
        )
    if exc.status is None and "token is not set" in str(exc):
        return CheckResult(False, reason="the token is not in mifal's .env", hint="Click Add feature toggle support to generate the tokens.", at=at)
    return CheckResult(False, reason=str(exc) or "the service answered with an error", hint="See docs/toggles.md.", at=at)


def check(project: Project) -> CheckResult:
    """`GET /__mifal/whoami` and `GET /__mifal/toggles` with the admin token. Blocking; refreshes the cache."""
    cfg = load_prod(project)
    if cfg is None:
        result = CheckResult(False, reason="toggles are not configured in prod.yaml", at=_now())
    else:
        svc = Service(project, cfg)
        try:
            svc.whoami()
            count = len(svc.toggles())
            result = CheckResult(True, count=count, at=_now())
        except ToggleServiceError as exc:
            result = _classify(exc, cfg.admin_token_env)
        except ValueError:
            result = CheckResult(False, reason="the service answered with an unexpected shape", at=_now())
    _cache[str(project.root)] = (time.monotonic(), result)
    return result


def cached_check(project: Project) -> CheckResult:
    hit = _cache.get(str(project.root))
    if hit is not None and time.monotonic() - hit[0] < CACHE_TTL_S:
        return hit[1]
    return check(project)


# -- the ticket and the deploy ----------------------------------------------------------------


TOGGLE_NO_LABEL = "mifal:toggle:no"


def _labels(row: IssueRow) -> list[str]:
    try:
        raw = json.loads(row.labels_json or "[]")
    except ValueError:
        return []
    return [x if isinstance(x, str) else str(x.get("name", "")) for x in raw if isinstance(x, (str, dict))]


def find_ticket(src: Sources) -> TogglesSetupTicket | None:
    """The newest setup ticket that is open, else the newest closed one whose PR was merged. A ticket closed without
    a merge does not count (the button can open a new one)."""
    with Session(src.engine) as s:
        rows = list(s.exec(select(IssueRow).where(col(IssueRow.body).contains(MARKER)).order_by(col(IssueRow.number).desc())).all())
    # the marker alone is not enough: anyone can file an issue with it, only mifal's ticket carries the no-toggle label
    rows = [r for r in rows if TOGGLE_NO_LABEL in _labels(r)]
    for row in rows:
        if row.state == "open":
            return _ticket_view(src, row)
    for row in rows:
        view = _ticket_view(src, row)
        if view.pr is not None and view.pr.state == "merged":
            return view
    return None


def _ticket_view(src: Sources, row: IssueRow) -> TogglesSetupTicket:
    view = TogglesSetupTicket(number=row.number, url=row.url, state="closed" if row.state == "closed" else "open")
    summaries = _runs(src, row.number)
    issue_runs = [r for r in summaries if r.kind != "verify"]
    if issue_runs:
        latest = max(issue_runs, key=lambda r: r.seq)
        view.run_status, view.run_current = latest.status, list(latest.current)
    for r in sorted(issue_runs, key=lambda r: r.seq, reverse=True):
        if r.pr is not None:
            view.pr = r.pr
            if r.pr.state != "merged" and row.state == "closed" and src.github is not None:
                view.pr = _refresh_pr(src, r.pr)
            break
    return view


def _runs(src: Sources, number: int) -> list[Any]:
    if src.index is None:
        return []
    try:
        return list(src.index.list(ticket=str(number)))
    except Exception:  # noqa: BLE001 - the card must render without the run index
        log.exception("setup ticket #%s: cannot list runs", number)
        return []


def _refresh_pr(src: Sources, pr: PrRef) -> PrRef:
    try:
        gh = src.github.get_pr(pr.number)
    except Exception as exc:  # noqa: BLE001 - GitHub down: keep what the run record says
        log.info("setup PR #%s: cannot look it up: %s", pr.number, exc)
        return pr
    return pr.model_copy(update={"state": gh.state, "merged_at": gh.merged_at})


def _merge_sha(src: Sources, pr: PrRef | None) -> str:
    if pr is None or src.github is None:
        return ""
    try:
        return src.github.get_pr(pr.number).merge_commit_sha or ""
    except Exception as exc:  # noqa: BLE001
        log.info("setup PR #%s: cannot read its merge commit: %s", pr.number, exc)
        return ""


def _is_ancestor(project: Project, ancestor: str, descendant: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "-C", str(project.root), "merge-base", "--is-ancestor", ancestor, descendant],
            capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def deployed(src: Sources, ticket: TogglesSetupTicket) -> bool:
    """The merged setup commit is live: a verify run of the ticket succeeded, or an ok deploy of that commit (or of a
    descendant) is in the release log. Without the commit, an ok deploy after the merge time counts."""
    for r in _runs(src, ticket.number):
        if r.kind == "verify" and r.status == "succeeded":
            return True
    sha = _merge_sha(src, ticket.pr)
    merged_at = ticket.pr.merged_at if ticket.pr is not None else None
    for entry in ProdService(src.project).history(200):
        if entry.action != "deploy" or entry.result != "ok":
            continue
        if sha and entry.sha:
            if entry.sha == sha or entry.sha.startswith(sha[:7]) or _is_ancestor(src.project, sha, entry.sha):
                return True
        elif not sha and merged_at and entry.at >= merged_at:
            return True
    return False


# -- the state --------------------------------------------------------------------------------


def _view(src: Sources, state: str, ticket: TogglesSetupTicket | None, result: CheckResult | None = None) -> TogglesSetupView:
    admin_env, smoke_env = env_names(src.project)
    return TogglesSetupView(
        state=state,  # type: ignore[arg-type]
        stack=detect_stack(src.project),  # type: ignore[arg-type]
        ticket=ticket,
        reason=result.reason if result is not None and not result.ok else "",
        hint=result.hint if result is not None and not result.ok else "",
        toggle_count=result.count if result is not None and result.ok else None,
        admin_env=admin_env, smoke_env=smoke_env,
        prod_env_names=[PROD_ADMIN_ENV, PROD_SMOKE_ENV, PROXIES_ENV],
        checked_at=result.at if result is not None else None,
    )


def compute_state(src: Sources, fresh: bool = False) -> TogglesSetupView:
    """Blocking. `fresh` runs a new connection check instead of the 60 s cached one."""
    configured = load_prod(src.project) is not None
    result: CheckResult | None = None
    if configured:
        result = check(src.project) if fresh else cached_check(src.project)
        if result.ok:
            return _view(src, "connected", find_ticket(src), result)
    ticket = find_ticket(src)
    if ticket is None:
        return _view(src, "cannot_connect" if configured else "not_set_up", None, result)
    if ticket.state == "open":
        return _view(src, "ticket_open", ticket, result)
    if not deployed(src, ticket):
        return _view(src, "waiting_deploy", ticket, result)
    return _view(src, "cannot_connect", ticket, result)


def planner_block_reason(src: Sources) -> str | None:
    """None once connected; else why the planner must not give a ticket a toggle. Blocking."""
    try:
        view = compute_state(src)
    except Exception:  # noqa: BLE001 - a broken check must not stop planning; the repo is treated as not connected
        log.exception("toggle setup state failed")
        return "feature toggles are not set up for this repo"
    if view.state == "connected":
        return None
    if view.ticket is not None:
        return f"feature toggles are being set up in #{view.ticket.number}"
    return "feature toggles are not set up for this repo"


# -- the button -------------------------------------------------------------------------------

_locks: dict[str, asyncio.Lock] = {}


async def start(ctx: RepoContext) -> TogglesSetupView:
    """The button: one setup ticket in Ready, tokens in `.env`, names in `prod.yaml`. A second click, or a click with a
    ticket already open or merged, creates nothing."""
    from fastapi import HTTPException

    from .api.workflow_routes import create_ticket
    from .schemas import CreateIssueRequest

    src = sources_of(ctx)
    lock = _locks.setdefault(str(ctx.project.root), asyncio.Lock())
    async with lock:
        view = await asyncio.to_thread(compute_state, src)
        # cannot_connect without a ticket (toggles configured, setup ticket closed unmerged): a new one may open
        reopen = view.state == "cannot_connect" and view.ticket is None
        if view.state not in ("not_set_up", "ticket_open") and not reopen:
            return view
        if view.state != "ticket_open":
            runtime = ctx.runtime
            if runtime is None or runtime.ports.github is None:
                raise SetupError("GitHub is not configured for this repo")
            active = runtime.active_workflows()
            if not active:
                raise SetupError("no workflow is active: activate one first")
            workflow = next((m.id for m in active if m.id == "default"), active[0].id)
            await asyncio.to_thread(write_prod_toggles, ctx.project, True)  # fails before any ticket exists
            title, body = setup_ticket_text(detect_stack(ctx.project), ctx.project)
            try:
                await create_ticket(
                    ctx, CreateIssueRequest(title=title, body=body, start=True, workflow=workflow, toggle="no"), machine=True,
                )
            except HTTPException as exc:
                raise SetupError(str(exc.detail), exc.status_code) from exc
        # idempotent: also heals a first click that stopped after the ticket was opened
        await asyncio.to_thread(ensure_tokens, ctx.project)
        await asyncio.to_thread(write_prod_toggles, ctx.project)
        _cache.pop(str(ctx.project.root), None)
        return await asyncio.to_thread(compute_state, src)


def reveal(project: Project, which: str) -> tuple[str, str]:
    """(env name, token value) for the copy button. The caller must refuse once the service is connected."""
    admin_env, smoke_env = env_names(project)
    name = admin_env if which == "admin" else smoke_env
    value = envvars.resolve_value(project, name)
    if not value:
        raise SetupError("the token is not in mifal's .env: click Add feature toggle support first", 404)
    return name, value


async def check_all(hub: Any) -> None:
    """Hourly job: refresh the connection check of every repo with a toggles config."""
    for ctx in hub.contexts():
        if load_prod(ctx.project) is None:
            continue
        try:
            await asyncio.to_thread(check, ctx.project)
        except Exception:  # noqa: BLE001
            log.exception("repo %s: toggle setup check failed", ctx.id, extra={"repo": ctx.id})
