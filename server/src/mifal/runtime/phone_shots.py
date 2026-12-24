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
from ..schemas.phone import PhoneSkip, PhoneState
from ..util import atomic_write

log = logging.getLogger(__name__)

SIDES = ("before", "after")
OVER_LIMIT = "over the route limit"
TIME_LIMIT = "time limit"


@dataclass
class AuditOutcome:
    """What one audit pass did: the process code, whether the time limit killed it, the violations it found, and why it could
    not run at all (`error`)."""

    code: int = 0
    timed_out: bool = False
    violations: list[str] = field(default_factory=list)
    error: str = ""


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
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class GitPhoneShooter:
    """The real one: Playwright through `phone_audit.run_audit`, the base as a detached `git worktree`."""

    def audit(self, web_dir: Path, out_dir: Path, patterns: list[str], timeout_s: float) -> AuditOutcome:
        if not (web_dir / "node_modules").exists():
            return AuditOutcome(code=127, error="web dependencies are not installed")
        res = phone_audit.run_audit(
            web_dir, routes=patterns, out=out_dir, sizes=list(phone_audit.SHOT_SIZES), themes=list(phone_audit.THEMES), timeout=timeout_s,
        )
        return AuditOutcome(code=res.code, timed_out=res.timed_out, violations=res.failures, error=res.error or res.warning)

    def base_tree(self, repo: Path, sha: str, dest: Path) -> Path:
        if dest.exists():
            self.drop_tree(repo, dest)
        _git(repo, "worktree", "add", "--detach", str(dest), sha)
        web, head_web = dest / "web", repo / "web"
        # the base may predate the audit: the shots use this checkout's harness (specs, rules, routes, config)
        shutil.copytree(head_web / "e2e", web / "e2e", dirs_exist_ok=True)
        shutil.copy2(head_web / "playwright.config.ts", web / "playwright.config.ts")
        nm = head_web / "node_modules"
        if nm.exists() and not (web / "node_modules").exists():
            (web / "node_modules").symlink_to(nm.resolve(), target_is_directory=True)
        return web

    def drop_tree(self, repo: Path, dest: Path) -> None:
        try:
            _git(repo, "worktree", "remove", "--force", str(dest))
        except (subprocess.CalledProcessError, OSError):
            shutil.rmtree(dest, ignore_errors=True)
            subprocess.run(["git", "worktree", "prune"], cwd=repo, capture_output=True)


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
    """Files under web/ changed between `since` and HEAD; an unknown commit counts as changed."""
    try:
        return bool(_git(worktree, "diff", "--name-only", f"{since}..HEAD", "--", "web/"))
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
    scratch: Path | None = None,
) -> ShotsReport:
    """Blocking (run it in a thread). See the module docstring; each side has its own `timeout_s`."""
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

    # before: the run's base, each route once
    todo = [r for r in selected if r["pattern"] not in state.before_tried]
    if todo and base_sha:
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
                    done, _ = _shoot(shooter, base_web, audit_dir / "before", todo, timeout_s, state, "before")
                finally:
                    shooter.drop_tree(worktree, tree)
                state.before = [*state.before, *done]
                state.before_sha = base_sha
        except Exception as exc:  # noqa: BLE001 - never a failed step
            log.warning("phone shots (before) failed: %s", exc)
            for p in patterns:
                _skip(state, p, f"no base checkout ({type(exc).__name__})", "before")
        _save(run_dir, state)

    # after: HEAD, again only when web files changed (or a new route is touched)
    patterns_now = [r["pattern"] for r in selected]
    stale = (
        state.after_sha is None or any(p not in state.after for p in patterns_now if not _skipped_for_good(state, p))
        or _web_changed(worktree, state.after_sha)
    )
    if stale and head:
        report.ran = True
        shutil.rmtree(audit_dir / "after", ignore_errors=True)
        done, outcome = _shoot(shooter, web, audit_dir / "after", selected, timeout_s, state, "after")
        state.after, state.after_sha = done, head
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
    max_routes: int, timeout_s: float, event: Callable[[str, str], None] | None = None,
) -> ShotsReport:
    """The async entry: one run at a time per run (the UI and UX reviewers ask together); the second waits and then finds
    the shots made. Never raises."""
    async with lock:
        try:
            report = await asyncio.to_thread(
                make_shots, shooter=shooter, worktree=worktree, run_dir=run_dir, base_sha=base_sha, diff=diff,
                max_routes=max_routes, timeout_s=timeout_s,
            )
        except Exception as exc:  # noqa: BLE001 - the review goes on without shots
            log.warning("phone shots failed: %s", exc)
            if event is not None:
                event("warn", f"Phone shots failed: {type(exc).__name__}: {exc}")
            return ShotsReport()
    if event is not None and report.ran:
        event("info", report.text())
    return report
