"""Auto-merge guards for the safety net's own PRs (R43).

A net child PR merges without a person only when every changed file is under the net folder, the scenario passed
3 times against the base commit, the black-box lint is clean and exactly one reviewer approved. Anything else falls
back to the board's review rule."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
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

# an import that reaches the app's own code: a relative path that leaves the net folder, or the app's package/src
_BAD_TS = re.compile(r"""(?:from\s+|import\s*\(?\s*|require\(\s*)["'](\.\.\/\.\.[^"']*|(?:\.\.\/)+(?:src|app|server|web)\b[^"']*|@\/[^"']*|~\/[^"']*|src\/[^"']*)["']""")
_BAD_PY = re.compile(r"^\s*(?:from|import)\s+(?:mifal|src|app)\b", re.M)


class GateResult(BaseModel):
    ok: bool
    reasons: list[str] = []


def blackbox_lint(folder: Path) -> list[str]:
    """Imports of app code in the scenarios under `folder` (`file:line: ...`); harness-internal and package imports pass."""
    issues: list[str] = []
    if not folder.is_dir():
        return issues
    for f in sorted(folder.rglob("*")):
        if f.suffix not in (".ts", ".tsx", ".js", ".py") or not f.is_file() or "node_modules" in f.parts:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        pat = _BAD_PY if f.suffix == ".py" else _BAD_TS
        for m in pat.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            issues.append(f"{f.relative_to(folder).as_posix()}:{line}: imports app code ({m.group(0).strip()[:60]})")
    return issues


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


def merge_gate(project: Project, gh: Any, issue: int, pr_number: int) -> GateResult | None:
    """None when `issue` is not a net scenario/gap child (the board's rules apply as always); else the gate result."""
    if not any((project.mifal_dir / "net").glob("*.loop.json")):
        return None  # no gauge loop in this repo: nothing to guard, no GitHub read
    try:
        labels = gh.get_issue(issue).labels
    except Exception:  # an adapter error: not provably a net child, so the ordinary rules decide
        log.warning("net gate: could not read #%s", issue, exc_info=True)
        return None
    if not any(label in labels for label in CHILD_LABELS):
        return None
    found = _child_of(project, issue)
    if found is None:
        return GateResult(ok=False, reasons=["no loop record for this net ticket"])
    child, _ = found
    try:
        cfg = load_net_config(project.config)
        files = gh.list_pr_files(pr_number)
    except (NetConfigError, Exception) as exc:  # noqa: BLE001 - never auto-merge on a read failure
        return GateResult(ok=False, reasons=[f"could not read the PR or net config: {exc}"])
    return check_pr(files, cfg.folder, child.passes_on_base, blackbox_lint(project.root / cfg.folder), child.approvals)
