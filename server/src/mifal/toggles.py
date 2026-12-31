"""Feature toggles of every service with a prod (docs/toggles.md): reads the repo's prod config (`prod/prod.yaml`
under its mifal folder), proxies to each service's `/__mifal/` contract and keeps the "this machine" testers entry
current. Tokens are resolved here and never leave this module: errors are redacted and no model carries a token."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote, urlsplit

import yaml
from mifal import yamlio
from pydantic import BaseModel, Field

from . import envvars
from .config import Project
from .runtime.redact import Redactor
from .vcs import git_safe

if TYPE_CHECKING:
    from .hub import Hub, RepoContext

log = logging.getLogger(__name__)

MACHINE_LABEL = "this machine"
MACHINE_IP_KEY = "toggles_machine_ip"
TIMEOUT_S = 4.0
CLEANUP_AFTER_DAYS = 14
CLEANUP_TITLE_PREFIX = "Remove feature toggle"
TICKET_SPECS_DIR = "smoke/tickets"
MAX_BODY = 1_000_000
ACTOR = "mifal"
TOKEN_ENV_PREFIX = "MIFAL_TOGGLES_"  # prod.yaml is repo-controlled: only these env vars may be read as service tokens

ToggleState = Literal["off", "testers", "on"]


class ToggleServiceError(Exception):
    """A service call failed. The message is already redacted. `status` is the service's HTTP status (None: network)."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class ToggleView(BaseModel):
    name: str
    description: str = ""
    state: ToggleState = "off"
    ticket: int | None = None
    pr: int | None = None
    created_at: str = ""
    changed_at: str = ""
    changed_by: str = ""


class HistoryEntry(BaseModel):
    at: str = ""
    by: str = ""
    from_state: ToggleState | None = None
    to_state: ToggleState = "off"
    description: str = ""


class Tester(BaseModel):
    ip: str = Field(min_length=1, max_length=64)
    label: str = Field("", max_length=200)


class OrphanSpec(BaseModel):
    """A ticket smoke spec whose toggle is gone (`no-toggle`) or has been On for 14+ days (`on-14d`)."""

    ticket: int
    toggle: str | None = None
    reason: Literal["no-toggle", "on-14d"]


class ServiceView(BaseModel):
    repo: str
    name: str
    reachable: bool
    error: str | None = None
    toggles: list[ToggleView] = []
    testers: list[Tester] = []
    machine_ip: str | None = None
    ticket_specs: list[int] = []
    orphan_specs: list[OrphanSpec] = []
    #: how long a toggle stays On before its ticket spec is an orphan (the page words it from this)
    cleanup_after_days: int = CLEANUP_AFTER_DAYS


class TogglesView(BaseModel):
    services: list[ServiceView]


@dataclass(frozen=True)
class ProdToggles:
    base_url: str
    admin_token_env: str
    smoke_token_env: str | None = None


def load_prod(project: Project) -> ProdToggles | None:
    """The `toggles:` section of the repo's `prod/prod.yaml`; None when the file or section is missing or invalid.
    (The file format is owned by #116: adjust only this function.)"""
    path = project.root / ".mifal" / "prod" / "prod.yaml"
    try:
        data = yamlio.load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return None
    section = data.get("toggles") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        return None
    base, env = section.get("base_url"), section.get("admin_token_env")
    if not isinstance(base, str) or not isinstance(env, str) or not base.strip() or not env.strip():
        return None
    if urlsplit(base.strip()).scheme not in ("http", "https"):
        return None
    if not env.strip().startswith(TOKEN_ENV_PREFIX):
        return None
    smoke = section.get("smoke_token_env")
    if isinstance(smoke, str) and smoke.strip() and not smoke.strip().startswith(TOKEN_ENV_PREFIX):
        return None
    return ProdToggles(
        base.strip().rstrip("/"), env.strip(), smoke.strip() if isinstance(smoke, str) and smoke.strip() else None
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # the bearer token must not follow a redirect
        return None


_opener = urllib.request.build_opener(_NoRedirect)


class Service:
    """One repo's toggle service: a blocking client (run it in a thread)."""

    def __init__(self, project: Project, cfg: ProdToggles) -> None:
        self.cfg = cfg
        self._token = envvars.resolve_value(project, cfg.admin_token_env) or ""
        secrets = [self._token]
        if cfg.smoke_token_env:
            secrets.append(envvars.resolve_value(project, cfg.smoke_token_env) or "")
        self._redactor = Redactor(env={}, extra_values=secrets)

    def _fail(self, text: str, status: int | None = None) -> ToggleServiceError:
        return ToggleServiceError(self._redactor.text(text)[:300], status)

    def call(self, method: str, path: str, body: Any = None, timeout: float = TIMEOUT_S) -> Any:
        if not self._token:
            raise self._fail(f"the admin token is not set (env {self.cfg.admin_token_env})")
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json", "X-Mifal-Actor": ACTOR}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.cfg.base_url}/__mifal{path}", data=data, method=method, headers=headers)
        try:
            with _opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_BODY + 1)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                parsed = json.loads(exc.read(2000) or b"null")
                detail = parsed.get("detail", "") if isinstance(parsed, dict) else ""
            except (ValueError, OSError):
                pass
            msg = f"HTTP {exc.code}" + (f": {detail}" if isinstance(detail, str) and detail else "")
            raise self._fail(msg, exc.code) from None
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            raise self._fail(f"cannot reach the service: {reason}") from None
        if len(raw) > MAX_BODY:
            raise self._fail("the service answered with too much data")
        try:
            return json.loads(raw)
        except ValueError:
            raise self._fail("the service did not answer with JSON") from None

    # -- contract calls -----------------------------------------------------------------------

    def toggles(self) -> list[ToggleView]:
        return [ToggleView.model_validate(t) for t in _list(self.call("GET", "/toggles"))]

    def put_toggle(self, name: str, state: str | None, description: str | None) -> ToggleView:
        body: dict[str, Any] = {}
        if state is not None:
            body["state"] = state
        if description is not None:
            body["description"] = description
        return ToggleView.model_validate(self.call("PUT", f"/toggles/{quote(name, safe='')}", body))

    def history(self, name: str) -> list[HistoryEntry]:
        out = self.call("GET", f"/toggles/{quote(name, safe='')}/history")
        return [HistoryEntry.model_validate(h) for h in _list(out)]

    def testers(self) -> list[Tester]:
        return [Tester.model_validate(t) for t in _list(self.call("GET", "/testers"))]

    def put_testers(self, testers: list[Tester]) -> list[Tester]:
        out = self.call("PUT", "/testers", {"testers": [t.model_dump() for t in testers]})
        return [Tester.model_validate(t) for t in _list(out)]

    def whoami(self) -> str:
        out = self.call("GET", "/whoami")
        ip = out.get("ip") if isinstance(out, dict) else None
        if not isinstance(ip, str) or not ip:
            raise self._fail("the service returned no IP")
        return ip


def _list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise ToggleServiceError("the service answered with an unexpected shape")
    return value


def service_of(ctx: RepoContext) -> Service | None:
    cfg = load_prod(ctx.project)
    return Service(ctx.project, cfg) if cfg is not None else None


def with_machine(testers: list[Tester], ip: str) -> list[Tester]:
    """`testers` with the "this machine" entry pointing at `ip` (added when missing; other entries untouched).
    An IP already listed under another label is left as is, and a stale machine entry is dropped."""
    others = [t for t in testers if t.label != MACHINE_LABEL]
    if any(t.ip == ip for t in others):
        return others
    return [*others, Tester(ip=ip, label=MACHINE_LABEL)]


class MachineSync(BaseModel):
    """What `sync_machine_ip` did: `added`, `unchanged` (already the machine entry), `listed` (the IP is under another
    label, `label`) or `updated` (a stale machine entry, `previous_ip`, was replaced)."""

    ip: str
    outcome: Literal["added", "unchanged", "listed", "updated"]
    previous_ip: str | None = None
    label: str | None = None
    testers: list[Tester]


def sync_machine_ip(ctx: RepoContext, svc: Service | None = None) -> MachineSync | None:
    """Ask the service who we are and update its "this machine" testers entry. Blocking. None when the repo has no
    prod config; a `ToggleServiceError` / `ValueError` from the service is raised."""
    svc = svc or service_of(ctx)
    if svc is None:
        return None
    ip = svc.whoami()
    current = svc.testers()
    wanted = with_machine(current, ip)
    machine = next((t for t in current if t.label == MACHINE_LABEL), None)
    other = next((t for t in current if t.ip == ip and t.label != MACHINE_LABEL), None)
    previous_ip = None
    label = None
    if machine is not None and machine.ip == ip:
        outcome = "unchanged"
    elif other is not None:
        outcome, label = "listed", other.label
        previous_ip = machine.ip if machine is not None else None
    elif machine is not None:
        outcome, previous_ip = "updated", machine.ip
    else:
        outcome = "added"
    testers = current
    if sorted((t.ip, t.label) for t in wanted) != sorted((t.ip, t.label) for t in current):
        testers = svc.put_testers(wanted)
    ctx.extra[MACHINE_IP_KEY] = ip
    return MachineSync(ip=ip, outcome=outcome, previous_ip=previous_ip, label=label, testers=testers)


def refresh_machine_ip(ctx: RepoContext, svc: Service | None = None) -> str | None:
    """Like `sync_machine_ip`, but returns the IP; None when the repo has no prod config or the service can't be
    reached (logged, never raised)."""
    try:
        result = sync_machine_ip(ctx, svc)
    except (ToggleServiceError, ValueError) as exc:
        log.info("repo %s: toggles whoami refresh failed: %s", ctx.id, exc, extra={"repo": ctx.id})
        return None
    return result.ip if result else None


#: repo root -> (when read, specs); the Toggles page is polled and each read runs up to three git processes (#780)
_SPECS: dict[str, tuple[float, set[int]]] = {}
_SPECS_TTL_S = 10.0
_clock = time.monotonic


def ticket_specs(ctx: RepoContext) -> set[int]:
    """Ticket numbers with a `smoke/tickets/<n>.spec.ts` on the repo's default branch. Blocking. A failed git call
    means no specs (logged, never raised). Remembered for `_SPECS_TTL_S` seconds."""
    key = str(ctx.project.root)
    hit = _SPECS.get(key)
    if hit is not None and _clock() - hit[0] < _SPECS_TTL_S:
        return set(hit[1])
    found = _read_ticket_specs(ctx)
    _SPECS[key] = (_clock(), found)
    return set(found)


def _read_ticket_specs(ctx: RepoContext) -> set[int]:
    from .settings import load_settings

    root = ctx.project.root
    base = load_settings(ctx.project).base_branch
    if base is None:
        try:
            out = git_safe.run(
                ["git", "-C", str(root), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                capture_output=True, text=True, timeout=15, check=False,
            )
            base = out.stdout.strip().removeprefix("origin/") if out.returncode == 0 and out.stdout.strip() else "main"
        except (OSError, subprocess.SubprocessError):
            base = "main"
    for ref in (f"origin/{base}", base):
        try:
            out = git_safe.run(
                ["git", "-C", str(root), "ls-tree", "-r", "--name-only", ref, "--", TICKET_SPECS_DIR],
                capture_output=True, text=True, timeout=15, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("repo %s: listing ticket specs failed: %s", ctx.id, exc, extra={"repo": ctx.id})
            return set()
        if out.returncode == 0:
            found = (re.fullmatch(rf"{TICKET_SPECS_DIR}/(\d+)\.spec\.ts", line) for line in out.stdout.splitlines())
            return {int(m.group(1)) for m in found if m}
    return set()


def orphan_specs(specs: set[int], toggles: list[ToggleView], now: datetime | None = None) -> list[OrphanSpec]:
    """Ticket specs whose toggle is gone or has been On for CLEANUP_AFTER_DAYS or more."""
    by_ticket = {t.ticket: t for t in toggles if t.ticket}
    out: list[OrphanSpec] = []
    for n in sorted(specs):
        t = by_ticket.get(n)
        if t is None:
            out.append(OrphanSpec(ticket=n, reason="no-toggle"))
        elif cleanup_eligible(t, now):
            out.append(OrphanSpec(ticket=n, toggle=t.name, reason="on-14d"))
    return out


def _snapshot(ctx: RepoContext, svc: Service) -> ServiceView:
    view = ServiceView(repo=ctx.id, name=ctx.name, reachable=False)
    try:
        toggles, testers = svc.toggles(), svc.testers()
    except ToggleServiceError as exc:
        view.error = str(exc)
        return view
    except ValueError:  # pydantic: a malformed answer
        view.error = "the service answered with an unexpected shape"
        return view
    view.reachable, view.toggles, view.testers = True, toggles, testers
    if MACHINE_IP_KEY not in ctx.extra and refresh_machine_ip(ctx, svc) is not None:
        try:
            view.testers = svc.testers()
        except (ToggleServiceError, ValueError):
            pass
    specs = ticket_specs(ctx)
    view.ticket_specs = sorted(specs)
    view.orphan_specs = orphan_specs(specs, toggles)
    ip = ctx.extra.get(MACHINE_IP_KEY)
    view.machine_ip = ip if isinstance(ip, str) else None
    return view


async def list_all(hub: Hub) -> TogglesView:
    """Every repo with a prod toggles config, fetched concurrently. An unreachable service is a row, not an error."""
    jobs: list[tuple[RepoContext, Service]] = []
    for ctx in hub.contexts():
        svc = service_of(ctx)
        if svc is not None:
            jobs.append((ctx, svc))

    async def one(ctx: RepoContext, svc: Service) -> ServiceView:
        try:
            return await asyncio.to_thread(_snapshot, ctx, svc)
        except Exception:  # noqa: BLE001 - one broken service must not fail the page
            log.exception("repo %s: toggles snapshot failed", ctx.id, extra={"repo": ctx.id})
            return ServiceView(repo=ctx.id, name=ctx.name, reachable=False, error="unexpected error")

    return TogglesView(services=list(await asyncio.gather(*(one(c, s) for c, s in jobs))))


def cleanup_eligible(toggle: ToggleView, now: datetime | None = None) -> bool:
    """On for CLEANUP_AFTER_DAYS or more."""
    if toggle.state != "on" or not toggle.changed_at:
        return False
    try:
        changed = datetime.fromisoformat(toggle.changed_at)
    except ValueError:
        return False
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - changed >= timedelta(days=CLEANUP_AFTER_DAYS)


def cleanup_ticket_text(toggle: ToggleView, spec_exists: bool = False) -> tuple[str, str]:
    title = f"{CLEANUP_TITLE_PREFIX} `{toggle.name}` and its old code path"
    origin = ""
    if toggle.ticket:
        origin = f"Introduced in #{toggle.ticket}" + (f" (PR #{toggle.pr})" if toggle.pr else "") + ".\n"
    body = (
        f"The feature toggle `{toggle.name}` has been **On** since {toggle.changed_at}.\n\n"
        + (f"{toggle.description}\n\n" if toggle.description else "")
        + "Remove the toggle and the old (toggle-off) code path so the feature is always on, "
        "then delete the toggle from the service.\n\n" + origin
    )
    if toggle.ticket and spec_exists:
        spec = f"smoke/tickets/{toggle.ticket}.spec.ts"
        body += (
            f"\n## Smoke test\n\nMove this ticket's smoke test into `smoke/flows/<slug>.spec.ts` as a lasting flow, "
            "rewritten for the toggle-free path (no `toggle` checks, no skips for Off), or delete it if an existing "
            f"flow already covers the feature. Remove `{spec}`.\n"
        )
    elif not toggle.ticket:
        body += (
            f"\n## Smoke test\n\nThe ticket that introduced the toggle is unknown. Search `smoke/tickets/` for specs "
            f"that use `{toggle.name}`. Move each into `smoke/flows/<slug>.spec.ts` as a lasting flow, rewritten for "
            "the toggle-free path (no `toggle` checks, no skips for Off), or delete it if an existing flow already "
            "covers the feature. Remove the `smoke/tickets/` file.\n"
        )
    return title, body


async def refresh_all_machine_ips(hub: Hub) -> None:
    """Hourly job: update the "this machine" entry of every service."""
    for ctx in hub.contexts():
        if load_prod(ctx.project) is None:
            continue
        try:
            await asyncio.to_thread(refresh_machine_ip, ctx)
        except Exception:  # noqa: BLE001
            log.exception("repo %s: toggles refresh failed", ctx.id, extra={"repo": ctx.id})
