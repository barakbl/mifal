"""Spec review (#606): the checkable list of a ticket, the screenshots the built app produced, and what the runtime
enforces on the reviewer's verdict table. Pure functions; a missing file is `[]`.

The reviewer judges. The runtime keeps it honest: a requirement without a row is `missing`, a `verify: screenshot`
requirement without a built screenshot is `missing` (unless the plan declares a stub), and every row that is not
`met` has a finding that blocks (`partial`, `missing`) or asks for evidence (`cant_verify`)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..design_flows import ACCEPTANCE_HEADING
from ..design_spec import REQ_CLOSE, REQ_OPEN
from ..schemas import Finding, SpecRow, VerdictOutput
from .design_wiring import _GAPS_RE, _tests_text

SPEC_AGENT = "agent-spec.md"
SPEC_WARNING = (
    "This workflow has no Spec review: the result will not be compared with the design (docs/workflows.md, Spec review)."
)
#: the Run tests step gets this folder (`MIFAL_SPEC_SHOTS_DIR`): `<screen>--<state>/<viewport>-<theme>.png` + index.json
SHOTS_DIR = "spec-shots"
SHOTS_ENV = "MIFAL_SPEC_SHOTS_DIR"
SHOTS_INDEX = "index.json"
#: where a test that does not know the env var writes; the executor copies it into the run
FALLBACK_SHOTS_DIR = "test-results/spec-shots"
MAX_IMAGES = 40

_REQ_LINE = re.compile(r"^\s*[-*]\s*\[([^\]\s]+)\]\s*(.*?)\s*(?:\(verify:\s*(\w+)\))?\s*$")
_BULLET = re.compile(r"^\s*[-*]\s+(?:\[[ xX]\]\s*)?(\S.*?)\s*$")
_REQ_ID_ONLY = re.compile(r"^\[?([A-Za-z]+-?\d+)\]?")
_MET_MARK = "mifal:requirements-met"


@dataclass(frozen=True)
class Req:
    id: str
    text: str
    verify: str = "screenshot"


def has_spec_review(graph: Any) -> bool:
    """Whether a node of the workflow graph runs the Spec review agent."""
    return any(n.type == "agent" and is_spec_agent(getattr(n, "agent", None)) for n in graph.nodes)


def is_spec_agent(agent: str | None) -> bool:
    """Whether a node's agent file is the Spec review's."""
    return bool(agent) and Path(str(agent)).name == SPEC_AGENT


def parse_requirements(body: str) -> list[Req]:
    """The `- [R7] text (verify: screenshot)` lines of the ticket's `## Requirements` block, in order."""
    start = (body or "").find(REQ_OPEN)
    if start < 0:
        return []
    end = body.find(REQ_CLOSE, start)
    block = body[start + len(REQ_OPEN): end if end >= 0 else len(body)]
    out: list[Req] = []
    for line in block.splitlines():
        m = _REQ_LINE.match(line)
        if m:
            out.append(Req(m.group(1), m.group(2).strip(), m.group(3) or "screenshot"))
    return out


def acceptance_bullets(body: str) -> list[str]:
    """The bullets under `## Acceptance criteria` (the fallback for a ticket without `## Requirements`); the line that
    only points at the requirement IDs is not one."""
    m = re.search(rf"^{re.escape(ACCEPTANCE_HEADING)}[ \t]*\n", body or "", re.M)
    if m is None:
        return []
    rest = body[m.end():]
    nxt = re.search(r"^#{1,6} ", rest, re.M)
    rest = rest[: nxt.start()] if nxt else rest
    out = []
    for line in rest.splitlines():
        b = _BULLET.match(line)
        if b and _MET_MARK not in line:
            out.append(b.group(1))
    return out


def spec_items(body: str) -> list[tuple[str, str]]:
    """What the reviewer ticks off: `(key, text)` per requirement (key = its ID), else per acceptance bullet
    (key = its number)."""
    reqs = parse_requirements(body)
    if reqs:
        return [(r.id, r.text) for r in reqs]
    return [(str(i), t) for i, t in enumerate(acceptance_bullets(body), 1)]


def slug(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


# ---- the built screenshots -----------------------------------------------------------------------------------------


def built_shots(run_dir: Path) -> list[dict[str, Any]]:
    """The screenshots the tests saved under `<run>/spec-shots/` (listed in its `index.json`; a file that is not there
    is dropped). Each is `{requirement, screen, state, viewport, theme, path}`."""
    root = run_dir / SHOTS_DIR
    try:
        data = json.loads((root / SHOTS_INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("shots", []) if isinstance(data, dict) else data if isinstance(data, list) else []
    out: list[dict[str, Any]] = []
    for x in items:
        if not isinstance(x, dict) or not x.get("file"):
            continue
        path = root / str(x["file"])
        if path.is_file() and root.resolve() in path.resolve().parents:
            reqs = x.get("requirements") or ([x["requirement"]] if x.get("requirement") else [])
            out.append({
                "requirements": [str(r) for r in reqs], "screen": str(x.get("screen") or ""), "state": str(x.get("state") or ""),
                "viewport": str(x.get("viewport") or ""), "theme": str(x.get("theme") or ""), "path": path,
            })
    return out


def _priority(viewport: str, theme: str) -> int:
    """360 px and desktop in light first; dark and anything else after."""
    return 0 if theme == "light" and viewport in ("360", "desktop") else 1


def pair_shots(design: list[dict[str, Any]], built: list[dict[str, Any]], cap: int = MAX_IMAGES) -> list[dict[str, Any]]:
    """Design and built shots side by side, one entry per screen × state × viewport × theme with `design` and `built`
    paths (None when absent). At most `cap` images in all; light 360 px and desktop come before dark."""
    pairs: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for kind, shots in (("design", design), ("built", built)):
        for s in shots:
            key = (slug(s.get("screen")), slug(s.get("state")), str(s.get("viewport")), str(s.get("theme")))
            e = pairs.setdefault(key, {"screen": s.get("screen", ""), "state": s.get("state", ""), "viewport": key[2], "theme": key[3], "design": None, "built": None})
            e[kind] = s["path"]
    ordered = sorted(pairs.values(), key=lambda e: (_priority(e["viewport"], e["theme"]), slug(e["screen"]), slug(e["state"]), e["viewport"]))
    out: list[dict[str, Any]] = []
    used = 0
    for e in ordered:
        n = (e["design"] is not None) + (e["built"] is not None)
        if used + n > cap:
            continue
        used += n
        out.append(e)
    return out


# ---- stubs, plan gaps ----------------------------------------------------------------------------------------------


def _id_in(text: str, rid: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(rid)}(?![\w-])", text) is not None


def stubbed(plan_md: str, rid: str) -> bool:
    """The plan declares the requirement a stub: a line that names its ID and says `stub`."""
    return any(_id_in(line, rid) and re.search(r"\bstub", line, re.I) for line in (plan_md or "").splitlines())


def plan_gaps(plan_md: str, reqs: list[Req]) -> list[Req]:
    """The `verify: screenshot` requirements the plan's Tests section does not name (a declared stub is not a gap)."""
    text = _tests_text(_GAPS_RE.sub("", plan_md or ""))
    return [r for r in reqs if r.verify == "screenshot" and not _id_in(text, r.id) and not stubbed(plan_md, r.id)]


def gap_line(req: Req) -> str:
    return f"- No screenshot test planned for: {req.id} ({req.text[:80]})"


# ---- enforcing the verdict -----------------------------------------------------------------------------------------


def _row_key(row: SpecRow, known: list[str]) -> str | None:
    m = _REQ_ID_ONLY.match(row.requirement.strip())
    cand = m.group(1) if m else row.requirement.strip()
    for k in known:
        if cand.lower() == k.lower():
            return k
    return None


def _tied(f: Finding, row: SpecRow, key: str | None) -> bool:
    text = f.summary.lower()
    return (key is not None and _id_in(f.summary, key)) or row.requirement.strip().lower()[:40] in text


def enforce(
    v: VerdictOutput, body: str, shots: list[dict[str, Any]], plan_md: str,
) -> VerdictOutput:
    """The reviewer's verdict with the runtime's rules applied (see the module doc). The verdict word is left to
    the caller's `_effective_verdict`: it is `request_changes` when a blocking or should-fix finding exists."""
    reqs = parse_requirements(body)
    known = [r.id for r in reqs]
    rows = list(v.spec)
    by_key: dict[str, int] = {}
    for i, row in enumerate(rows):
        k = _row_key(row, known)
        if k is not None and k not in by_key:
            by_key[k] = i
    for r in reqs:
        if r.id not in by_key:
            rows.append(SpecRow(requirement=r.id, verdict="missing", why="The review gave no verdict for this requirement."))
            by_key[r.id] = len(rows) - 1
    shot_ids = {i.lower() for s in shots for i in s["requirements"]}
    for r in reqs:
        if r.verify != "screenshot" or r.id.lower() in shot_ids or stubbed(plan_md, r.id):
            continue
        i = by_key[r.id]
        rows[i] = rows[i].model_copy(update={
            "verdict": "missing",
            "why": f"No built screenshot for this requirement (verify: screenshot). {rows[i].why}".strip(),
        })
    findings = list(v.findings)
    for row in rows:
        if row.verdict == "met":
            continue
        key = _row_key(row, known)
        blocking = row.verdict in ("partial", "missing")
        want = ("blocking",) if blocking else ("blocking", "should_fix")
        if any(f.severity in want and _tied(f, row, key) for f in findings):
            continue
        label = f"[{key}] " if key else f"{row.requirement.strip()}: "
        if blocking:
            summary = f"{label}{'Not met' if row.verdict == 'missing' else 'Only partly met'}. {row.why}".strip()
            findings.append(Finding(severity="blocking", summary=summary, evidence=list(row.evidence)))
        else:
            summary = f"{label}Cannot verify. {row.why or 'Name the evidence that would show it is met.'}".strip()
            findings.append(Finding(severity="should_fix", summary=summary, evidence=list(row.evidence)))
    return v.model_copy(update={"spec": rows, "findings": findings})


def copy_fallback_shots(worktree: Path, run_dir: Path) -> bool:
    """Tests that wrote to `<worktree>/test-results/spec-shots/` (the env var was not set for them): copy the folder
    into the run unless the run already has an index. True when something was copied."""
    import shutil

    src, dst = worktree / FALLBACK_SHOTS_DIR, run_dir / SHOTS_DIR
    if not (src / SHOTS_INDEX).is_file() or (dst / SHOTS_INDEX).is_file():
        return False
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return True
