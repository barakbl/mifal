"""The before/after phone shots of a run (docs/phone-audit.md, "Reviewers", #750).

Before a UI or UX reviewer's brief is built, `ensure_shots` makes the screenshots of the routes the diff touches (a feature
folder of `web/e2e/phone-routes.json`): **before** on the run's base, once per run, **after** on HEAD, again only when web
files changed since the last after-shots. They land in `<run>/phone-audit/before|after/<area>/<route>-<w>-<theme>.png`
(`.jpg` when a PNG was over the size cap) with `state.json` beside them. It never fails a step: an error becomes a skipped
route with its reason."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from .. import phone_audit
from . import proc_group
from ..schemas.phone import PhoneSkip, PhoneState
from ..util import atomic_write
from ..vcs import git_safe

log = logging.getLogger(__name__)

SIDES = ("before", "after")
OVER_LIMIT = "over the route limit"
TIME_LIMIT = "time limit"
#: audit files the base keeps when it has them: its own seed runs against its own server
BASE_KEEPS = ("phone-seed.ts",)


@dataclass
class AuditOutcome:
    """What one audit pass did: the process code, whether the time limit killed it, the violations it found, and why it could
    not run at all (`error`)."""

    code: int = 0
    timed_out: bool = False
    violations: list[str] = field(default_factory=list)
    error: str = ""
    #: HEAD of the tree whose server code the app ran ("" when not known)
    server_sha: str = ""


class PhoneShooter(Protocol):
    """The slow, outside part (git worktree, Playwright), so tests inject a fake."""

    def audit(self, web_dir: Path, out_dir: Path, patterns: list[str], timeout_s: float) -> AuditOutcome:
        """Shoot these routes (360 px, 390 px and the open Duo at 951 px, light and dark) into `out_dir`; never raises."""
        ...

    def base_tree(self, repo: Path, sha: str, dest: Path) -> Path:
        """A checkout of `sha` at `dest` that can serve the web app with this checkout's audit harness; returns its `web/`."""
        ...

    def drop_tree(self, repo: Path, dest: Path) -> None: ...


def _git(cwd: Path, *args: str) -> str:
    return git_safe.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class GitPhoneShooter:
    """The real one: Playwright through `phone_audit.run_audit`, the base as a detached `git worktree`."""

    def audit(self, web_dir: Path, out_dir: Path, patterns: list[str], timeout_s: float) -> AuditOutcome:
        if not (web_dir / "node_modules").exists():
            return AuditOutcome(code=127, error="web dependencies are not installed")
        res = phone_audit.run_audit(
            web_dir, routes=patterns, out=out_dir, sizes=list(phone_audit.SHOT_SIZES), themes=list(phone_audit.THEMES), timeout=timeout_s,
        )
        return AuditOutcome(code=res.code, timed_out=res.timed_out, violations=res.failures, error=res.error or res.warning,
            server_sha=res.server_sha if not res.error else "",
        )

    def base_tree(self, repo: Path, sha: str, dest: Path) -> Path:
        if dest.exists():
            self.drop_tree(repo, dest)
        git_safe.add_worktree(_git, repo, dest, sha, ["--detach"])
        web, head_web = dest / "web", repo / "web"
        # the base may predate the audit: the shots use this checkout's audit files (`e2e/phone-*`: specs, rules, routes). The
        # base keeps its own seed, helpers and config (the ticket's seed code must not run against the old server, #1485);
        # a file the base lacks (or a config without the audit project) comes from this checkout
        for src in sorted((head_web / "e2e").rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(head_web / "e2e")
            target = web / "e2e" / rel
            ours = len(rel.parts) == 1 and rel.name.startswith("phone-") and rel.name not in BASE_KEEPS
            if ours or not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
        config = web / "playwright.config.ts"
        if not config.exists() or "phone-audit" not in config.read_text(encoding="utf-8", errors="replace"):
            shutil.copy2(head_web / "playwright.config.ts", config)
        nm = head_web / "node_modules"
        if nm.exists() and not (web / "node_modules").exists():
            (web / "node_modules").symlink_to(nm.resolve(), target_is_directory=True)
        return web

    def drop_tree(self, repo: Path, dest: Path) -> None:
        try:
            _git(repo, "worktree", "remove", "--force", str(dest))
        except (subprocess.CalledProcessError, OSError):
            shutil.rmtree(dest, ignore_errors=True)
            git_safe.run(["git", "worktree", "prune"], cwd=repo, capture_output=True)


# -- state -------------------------------------------------------------------------------------------


def state_file(run_dir: Path) -> Path:
    return run_dir / "phone-audit" / "state.json"


def _save(run_dir: Path, state: PhoneState) -> None:
    f = state_file(run_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(f, state.model_dump_json(indent=2))


def complete(directory: Path, route: dict) -> bool:
    """Every shot (each of `SHOT_SIZES`, light and dark) of a route exists."""
    return all(
        phone_audit.shot_file(directory, phone_audit.shot_stem(route, size, theme))
        for size in phone_audit.SHOT_SIZES for theme in phone_audit.THEMES
    )


def _web_changed(worktree: Path, since: str) -> bool:
    """Files that the pictures show changed between `since` and HEAD: the pages (web/), the server code and its lock file
    (#1485); an unknown commit counts as changed."""
    try:
        return bool(_git(worktree, "diff", "--name-only", f"{since}..HEAD", "--", "web/", "server/src/", "server/uv.lock"))
    except (subprocess.CalledProcessError, OSError):
        return True


def _skip(state: PhoneState, pattern: str, reason: str, side: str | None = None) -> None:
    """A route without shots; a side's reason starts with it ("before: time limit")."""
    reason = f"{side}: {reason}" if side else reason
    state.skipped = [s for s in state.skipped if not (s.pattern == pattern and s.reason.startswith(f"{side}: " if side else OVER_LIMIT))]
    state.skipped.append(PhoneSkip(pattern=pattern, reason=reason))


def _unskip(state: PhoneState, pattern: str, side: str | None = None) -> None:
    prefix = f"{side}: " if side else OVER_LIMIT
    state.skipped = [s for s in state.skipped if not (s.pattern == pattern and s.reason.startswith(prefix))]


# -- the work ----------------------------------------------------------------------------------------


@dataclass
class ShotsReport:
    """What one `ensure_shots` call did, for the run's event line."""

    before: int = 0
    after: int = 0
    skipped: int = 0
    ran: bool = False
    #: why a side could not be shot (the audit's own reason), for the run's warn event
    reasons: list[str] = field(default_factory=list)

    def text(self) -> str:
        return f"Phone shots: before {self.before} route(s), after {self.after}, skipped {self.skipped}"


def _shoot(
    shooter: PhoneShooter, web: Path, out: Path, routes: list[dict], timeout_s: float, state: PhoneState, side: str,
) -> tuple[list[str], AuditOutcome]:
    """One audit pass for `routes`; marks the routes that miss a shot as skipped. Returns the complete patterns."""
    try:
        outcome = shooter.audit(web, out, [r["pattern"] for r in routes], timeout_s)
    except Exception as exc:  # noqa: BLE001 - never a failed step
        log.warning("phone shots (%s) failed: %s", side, exc)
        outcome = AuditOutcome(code=1, error=f"audit error: {type(exc).__name__}")
    done: list[str] = []
    for r in routes:
        if complete(out, r):
            done.append(r["pattern"])
            _unskip(state, r["pattern"], side)
        else:
            _skip(state, r["pattern"], TIME_LIMIT if outcome.timed_out else (outcome.error or "the audit made no shots"), side)
    return done, outcome


def make_shots(
    *, shooter: PhoneShooter, worktree: Path, run_dir: Path, base_sha: str | None, diff: str, max_routes: int, timeout_s: float,
    scratch: Path | None = None, reshoot_for: str | None = None,
) -> ShotsReport:
    """Blocking (run it in a thread). See the module docstring; each side has its own `timeout_s`. `reshoot_for` is the id of a
    Coder step that changed nothing: its answer ("the picture is wrong") gets fresh after-shots, once per step."""
    report = ShotsReport()
    touched = phone_audit.touched_routes(phone_audit.load_routes(worktree), phone_audit.changed_paths(diff))
    if not touched or max_routes <= 0:
        return report
    state = phone_audit.read_state(run_dir)
    audit_dir = run_dir / "phone-audit"
    selected, over = touched[:max_routes], touched[max_routes:]
    state.areas.update({r["pattern"]: r.get("area", "rest") for r in selected})
    for r in over:
        _skip(state, r["pattern"], OVER_LIMIT)
    for r in selected:
        _unskip(state, r["pattern"])  # a route that fits the limit now
    try:
        head = _git(worktree, "rev-parse", "HEAD")
    except (subprocess.CalledProcessError, OSError):
        head = ""
    web = worktree / "web"

    def cancelled() -> bool:  # #1482: the step was cancelled while the first side ran: no second side
        w = proc_group.current()
        return w is not None and w.is_cancelled()

    # before: the run's base, each route once
    todo = [r for r in selected if r["pattern"] not in state.before_tried]
    if todo and base_sha and not cancelled():
        report.ran = True
        tree = scratch or audit_dir / "base-wt"
        patterns = [r["pattern"] for r in todo]
        state.before_tried = [*state.before_tried, *patterns]
        try:
            if _lock_changed(worktree, base_sha):
                for p in patterns:
                    _skip(state, p, "dependencies changed", "before")
            else:
                base_web = shooter.base_tree(worktree, base_sha, tree)
                try:
                    done, outcome = _shoot(shooter, base_web, audit_dir / "before", todo, timeout_s, state, "before")
                finally:
                    shooter.drop_tree(worktree, tree)
                state.before = [*state.before, *done]
                state.before_sha = base_sha
                state.before_server_sha = outcome.server_sha or None
                if outcome.error and not done:
                    report.reasons.append(f"before: {outcome.error}")
        except Exception as exc:  # noqa: BLE001 - never a failed step
            log.warning("phone shots (before) failed: %s", exc)
            for p in patterns:
                _skip(state, p, f"no base checkout ({type(exc).__name__})", "before")
        _save(run_dir, state)

    # after: HEAD, again only when web files changed (or a new route is touched)
    patterns_now = [r["pattern"] for r in selected]
    stale = (
        state.after_sha is None or any(p not in state.after for p in patterns_now if not _skipped_for_good(state, p))
        or _web_changed(worktree, state.after_sha) or (reshoot_for is not None and reshoot_for not in state.reshot_for)
    )
    if stale and head and not cancelled():
        report.ran = True
        shutil.rmtree(audit_dir / "after", ignore_errors=True)
        done, outcome = _shoot(shooter, web, audit_dir / "after", selected, timeout_s, state, "after")
        state.after, state.after_sha = done, head
        state.after_server_sha = outcome.server_sha or None
        if reshoot_for is not None and reshoot_for not in state.reshot_for:
            state.reshot_for = [*state.reshot_for, reshoot_for]
        if outcome.error and not done:
            report.reasons.append(f"after: {outcome.error}")
        state.violations = [v for v in outcome.violations if v.split(" | ", 1)[0] in set(patterns_now)]
    report.before, report.after, report.skipped = len(state.before), len(state.after), len(state.skipped)
    _save(run_dir, state)
    return report


def _skipped_for_good(state: PhoneState, pattern: str) -> bool:
    """An after route that already ran at this HEAD and missed shots is not retried until the web files change."""
    return any(s.pattern == pattern and s.reason.startswith("after: ") for s in state.skipped)


def _lock_changed(worktree: Path, base_sha: str) -> bool:
    """The npm lock file differs between the base and HEAD: the base would need its own install."""
    try:
        return bool(_git(worktree, "diff", "--name-only", f"{base_sha}..HEAD", "--", "web/package-lock.json"))
    except (subprocess.CalledProcessError, OSError):
        return False


async def ensure_shots(
    *, shooter: PhoneShooter, lock: asyncio.Lock, worktree: Path, run_dir: Path, base_sha: str | None, diff: str,
    max_routes: int, timeout_s: float, event: Callable[[str, str], None] | None = None, reshoot_for: str | None = None,
) -> ShotsReport:
    """The async entry: one run at a time per run (the UI and UX reviewers ask together); the second waits and then finds
    the shots made. Never raises."""
    async with lock:
        try:
            report = await asyncio.to_thread(
                make_shots, shooter=shooter, worktree=worktree, run_dir=run_dir, base_sha=base_sha, diff=diff,
                max_routes=max_routes, timeout_s=timeout_s, reshoot_for=reshoot_for,
            )
        except Exception as exc:  # noqa: BLE001 - the review goes on without shots
            log.warning("phone shots failed: %s", exc)
            if event is not None:
                event("warn", f"Phone shots failed: {type(exc).__name__}: {exc}")
            return ShotsReport()
    if event is not None and report.ran:
        event("info", report.text())
        for reason in report.reasons:
            event("warn", f"Phone shots not made ({reason})")
    return report
