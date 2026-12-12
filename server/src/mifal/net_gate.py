"""Auto-merge guards for the safety net's own PRs (R43).

A net child PR merges without a person only when every changed file is under the net folder, the scenario passed
3 times against the base commit, the black-box lint is clean and exactly one reviewer approved. Anything else falls
back to the board's review rule."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .config import Project
from .net_config import NetConfigError, load_net_config
from .schemas import NetLoopState

log = logging.getLogger("mifal.net")

CHILD_LABELS = ("safety-net-scenario", "safety-net-gap")
REQUIRED_PASSES = 3
REQUIRED_APPROVALS = 1
LINT_SUFFIXES = (".ts", ".tsx", ".js", ".mjs", ".cjs", ".py")

# an import that reaches the app's own code: a relative path that leaves the net folder, or the app's package/src
_BAD_TS = re.compile(r"""(?:from\s+|import\s*\(?\s*|require\(\s*)["'](\.\.\/\.\.[^"']*|(?:\.\.\/)+(?:src|app|server|web)\b[^"']*|@\/[^"']*|~\/[^"']*|src\/[^"']*)["']""")
_BAD_PY = re.compile(r"^\s*(?:from|import)\s+(?:mifal|src|app)\b", re.M)


class GateResult(BaseModel):
    ok: bool
    reasons: list[str] = []


def lint_text(rel: str, text: str) -> list[str]:
    """Imports of app code in one scenario file's text (`file:line: ...`)."""
    pat = _BAD_PY if rel.endswith(".py") else _BAD_TS
    return [f"{rel}:{text.count(chr(10), 0, m.start()) + 1}: imports app code ({m.group(0).strip()[:60]})" for m in pat.finditer(text)]


def blackbox_lint(folder: Path) -> list[str]:
    """Imports of app code in the scenarios under `folder` (`file:line: ...`); harness-internal and package imports pass."""
    issues: list[str] = []
    if not folder.is_dir():
        return issues
    for f in sorted(folder.rglob("*")):
        if f.suffix not in LINT_SUFFIXES or not f.is_file() or "node_modules" in f.parts:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        issues += lint_text(f.relative_to(folder).as_posix(), text)
    return issues


def git_reader(root: Path, sha: str, pr_number: int):
    """Reads a file as it is at the PR's head commit from the local clone (fetching the PR head when the commit is missing).
    Returns None for a file it cannot read: the gate then refuses."""
    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603, S607

    def read(path: str) -> str | None:
        try:
            if run("cat-file", "-e", f"{sha}^{{commit}}").returncode != 0 and run("fetch", "--quiet", "origin", f"pull/{pr_number}/head").returncode != 0:
                return None
            out = run("show", f"{sha}:{path}")
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout if out.returncode == 0 else None
    return read


def lint_pr(files: Iterable[str], folder: str, read) -> list[str]:
    """The black-box lint of the PR's own files at its head; a file that cannot be read is an issue (fail closed)."""
    prefix = folder.rstrip("/") + "/"
    issues: list[str] = []
    for f in files:
        if not f.startswith(prefix) or not f.endswith(LINT_SUFFIXES):
            continue
        text = read(f)
        issues += lint_text(f[len(prefix):], text) if text is not None else [f"{f}: could not read the file at the PR head"]
    return issues


def read_passes(project: Project, issue: int, head_sha: str) -> int:
    """Passes against the base, from `<mifal dir>/net/<n>.passes` = `{"passes": n, "sha": "<PR head the passes were run on>"}`.
    Passes of another head (or an unbound count) are worth 0."""
    try:
        raw = json.loads((project.mifal_dir / "net" / f"{issue}.passes").read_text(encoding="utf-8"))
        if isinstance(raw, dict) and head_sha and raw.get("sha") == head_sha:
            return max(0, int(raw.get("passes", 0)))
    except (OSError, ValueError, TypeError):
        pass
    return 0


def live_approvals(gh: Any, pr_number: int, head_sha: str) -> int:
    """Reviewers whose last decisive review is an approval made on the PR's current head."""
    latest: dict[str, tuple[str, str]] = {}
    for r in gh.list_reviews(pr_number):
        if r.state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[r.author or ""] = (r.state, r.commit_id)
    return sum(1 for state, sha in latest.values() if state == "APPROVED" and sha == head_sha)


def check_pr(files: Iterable[str], folder: str, passes_on_base: int, lint_issues: list[str], approvals: int) -> GateResult:
    reasons: list[str] = []
    prefix = folder.rstrip("/") + "/"
    outside = [f for f in files if not f.startswith(prefix)]
    if outside:
        reasons.append(f"changes files outside {prefix}: {', '.join(outside[:3])}")
    if passes_on_base < REQUIRED_PASSES:
        reasons.append(f"passed {passes_on_base} of {REQUIRED_PASSES} runs against the base")
    if lint_issues:
        reasons.append(f"black-box lint: {lint_issues[0]}")
    if approvals != REQUIRED_APPROVALS:
        reasons.append(f"{approvals} approving reviews, needs exactly {REQUIRED_APPROVALS}")
    return GateResult(ok=not reasons, reasons=reasons)


def _child_of(project: Project, issue: int) -> tuple[Any, NetLoopState] | None:
    d = project.mifal_dir / "net"
    for p in sorted(d.glob("*.loop.json")) if d.is_dir() else []:
        try:
            state = NetLoopState.model_validate(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            log.warning("unreadable loop record %s", p)
            continue
        for c in state.children:
            if c.issue == issue and c.kind != "harness":
                return c, state
    return None


def merge_gate(project: Project, gh: Any, issue: int, pr_number: int,
               reader: Callable[[str, str, int], Callable[[str], str | None]] = lambda root, sha, n: git_reader(root, sha, n)) -> GateResult | None:
    """None when `issue` is not a net scenario/gap child in a loop record (the board's rules apply as always); else the
    gate result. Membership comes from the local record, never from a label; the PR is read live, and any read failure refuses."""
    found = _child_of(project, issue)
    if found is None:
        return None
    try:
        cfg = load_net_config(project.config)
        files = gh.list_pr_files(pr_number)
        head = gh.get_pr(pr_number).head_sha
        if not head:
            return GateResult(ok=False, reasons=["the PR has no head commit to judge"])
        approvals = live_approvals(gh, pr_number, head)
        lint = lint_pr(files, cfg.folder, reader(project.root, head, pr_number))
    except (NetConfigError, Exception) as exc:  # noqa: BLE001 - never auto-merge on a read failure
        log.warning("net gate: could not judge #%s", issue, exc_info=True)
        return GateResult(ok=False, reasons=[f"could not read the PR or net config: {exc}"])
    return check_pr(files, cfg.folder, read_passes(project, issue, head), lint, approvals)
