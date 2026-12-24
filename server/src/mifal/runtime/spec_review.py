"""Spec review (#606): the checkable list of a ticket, the screenshots the built app produced, and what the runtime
enforces on the reviewer's verdict table. Pure functions; a missing file is `[]`.

The reviewer judges. The runtime keeps it honest: a requirement without a row is `missing`, a `verify: screenshot`
requirement without a built screenshot is `missing` when the screenshot tests ran (`cant_verify` when they did not:
#953) and a requirement the plan declares a stub is never `missing` or `partial`. Every other row that is not `met` has
a finding that blocks (`partial`, `missing`) or asks for evidence (`cant_verify`)."""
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
from .spec_shots import ENVIRONMENT_REASONS, REASONS, reason_text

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
#: in the summary of a finding about screenshots nobody could take: the reviewer verdict does not count it (#953)
NOT_RUN_MARK = "(screenshot tests not run)"
#: in the summary of a blocking finding the Planner must fix: the plan names no screenshot spec (#1059)
PLANNER_MARK = "(plan a screenshot spec)"
#: #1061: a design ticket's plan without a `## Layout` section; also a finding for the Planner
LAYOUT_MARK = "(plan a layout)"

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


def surface_reqs(body: str) -> list[Req]:
    """#1303: the `[S1]` rows the Spec review answers, one per screen of the ticket's `## Layout` that has a surface line
    (the brief lists them the same way). They are checked against the plan and the built screenshot, not by a shot of
    their own (`verify: plan`)."""
    from .layout_spec import surface_lines

    return [Req(f"S{i}", f"{scr}: surface is {sv}", "plan") for i, (scr, sv) in enumerate(surface_lines(body), 1)]


def all_reqs(body: str) -> list[Req]:
    """The `[R…]` requirements of the ticket and its `[S…]` surface rows: every id the table must answer."""
    return [*parse_requirements(body), *surface_reqs(body)]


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


def design_shots(root: Path) -> tuple[list[dict[str, Any]], str]:
    """The screenshots of a design folder (`<root>/screenshots/index.json`), each with its `path`, and a note: "" or why
    there are none (the folder is not here). One copy: the Spec review brief and the design acceptance both read it."""
    try:
        index = json.loads((root / "screenshots" / "index.json").read_text(encoding="utf-8"))
        shots = [x for x in index.get("shots", []) if isinstance(x, dict)] if isinstance(index, dict) else []
        out = []
        for x in shots:
            path = root / "screenshots" / f"{x.get('viewport')}-{x.get('theme')}" / str(x.get("file"))
            if path.is_file():
                out.append({**x, "path": path})
        return out, ""
    except (OSError, ValueError):
        return [], "Its folder is not in this worktree (the docs may not be merged yet): there are no design screenshots to compare with. "


def _priority(viewport: str, theme: str) -> int:
    """360 px and desktop in light first; dark and anything else after."""
    return 0 if theme == "light" and viewport in ("360", "desktop") else 1


def _cut(text: str | None) -> str:
    """A screen or state name by the rule that names the design's own files (`design_shots.slug`)."""
    from ..design_shots import slug as design_slug

    return design_slug(text or "")


def _full(text: str | None) -> str:
    """The same rule without the 40-character cut: a trailing `( ... )` dropped, runs of other characters one `-`."""
    short = re.sub(r"\s*\([^()]*\)\s*$", "", text or "").strip() or (text or "")
    return slug(short) or "x"


def _owned_index(owned: list[dict[str, Any]], screen: str | None, state: str | None) -> int | None:
    """The position of the ticket's screen × state that a shot belongs to (a screen listed without a state owns every
    state of it); None when the ticket does not own it."""
    sc, st = _cut(screen), _cut(state)
    for i, o in enumerate(owned):
        if _cut(o.get("screen")) == sc and (not o.get("state") or _cut(o.get("state")) == st):
            return i
    return None


def pair_shots_report(
    design: list[dict[str, Any]], built: list[dict[str, Any]], cap: int = MAX_IMAGES, owned: list[dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """`(rows, omitted)`: design and built shots side by side, one row per screen × state × viewport × theme with `design`
    and `built` paths (None when absent); `omitted` are the rows that did not fit `cap` images.

    A design and a built shot belong together when their screen and state names are equal by the rule of
    `design_shots.slug` (a trailing `( ... )` dropped, cut at 40 characters). When several design states share the cut
    name only the built shot with the full name pairs with its state.

    With `owned` (the ticket's `## Screens and states`) only the design shots of those screens and states are listed.
    Order: rows with both images, owned screens `NOT BUILT`, built shots with no design. Without `owned`: 360 px and
    desktop in light first, then by name."""
    by_cut: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    rows: list[dict[str, Any]] = []
    for s in design:
        e = {"screen": s.get("screen", ""), "state": s.get("state", ""), "viewport": str(s.get("viewport")), "theme": str(s.get("theme")),
             "design": s["path"], "built": None}
        e["_full"] = (_full(e["screen"]), _full(e["state"]), e["viewport"], e["theme"])
        rows.append(e)
        by_cut.setdefault((_cut(e["screen"]), _cut(e["state"]), e["viewport"], e["theme"]), []).append(e)
    for s in built:
        screen, state = s.get("screen", ""), s.get("state", "")
        vp, theme = str(s.get("viewport")), str(s.get("theme"))
        cands = [c for c in by_cut.get((_cut(screen), _cut(state), vp, theme), []) if c["built"] is None]
        full = (_full(screen), _full(state), vp, theme)
        hit = next((c for c in cands if c["_full"] == full), None)
        if hit is None and len(cands) == 1 and len(by_cut[(_cut(screen), _cut(state), vp, theme)]) == 1:
            hit = cands[0]
        if hit is not None:
            hit["built"] = s["path"]
        else:
            rows.append({"screen": screen, "state": state, "viewport": vp, "theme": theme, "design": None, "built": s["path"], "_full": full})
    # `iphone-open` (#1377): a repo's own screenshot tests may not shoot that size, and old designs have none: a design
    # row with no built shot is not a missing screen
    rows = [e for e in rows if not (e["viewport"] == "iphone-open" and e["design"] is not None and e["built"] is None)]
    if owned:
        kept: list[dict[str, Any]] = []
        for e in rows:
            idx = _owned_index(owned, e["screen"], e["state"])
            if e["design"] is not None and idx is None:
                if e["built"] is None:
                    continue  # a screen the ticket does not own is never `NOT BUILT`
                e = {**e, "design": None}
            e["_idx"] = idx if idx is not None else len(owned)
            kept.append(e)
        rows = kept

        def group(e: dict[str, Any]) -> int:
            return 0 if e["design"] and e["built"] else 1 if e["design"] else 2

        ordered = sorted(rows, key=lambda e: (group(e), _priority(e["viewport"], e["theme"]), e["_idx"], slug(e["screen"]), slug(e["state"]), e["viewport"]))
    else:
        ordered = sorted(rows, key=lambda e: (_priority(e["viewport"], e["theme"]), slug(e["screen"]), slug(e["state"]), e["viewport"]))
    out: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    used = 0
    for e in ordered:
        n = (e["design"] is not None) + (e["built"] is not None)
        e = {k: v for k, v in e.items() if not k.startswith("_")}
        if used + n > cap:
            omitted.append(e)
            continue
        used += n
        out.append(e)
    return out, omitted


def pair_shots(
    design: list[dict[str, Any]], built: list[dict[str, Any]], cap: int = MAX_IMAGES, owned: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """The rows of `pair_shots_report`, without the omitted ones."""
    return pair_shots_report(design, built, cap, owned)[0]


# ---- stubs, plan gaps ----------------------------------------------------------------------------------------------


def _id_in(text: str, rid: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(rid)}(?![\w-])", text) is not None


_STUB_LINE = re.compile(r"^\s*(?:[-*]\s*)?stub:", re.I)


def _declares_stub(line: str, rid: str) -> bool:
    """The declared form only: a line that starts with `Stub:` (after an optional bullet) and names the ID."""
    return _STUB_LINE.match(line) is not None and _id_in(line, rid)


def stubbed(plan_md: str, rid: str) -> bool:
    """The plan declares the requirement a stub: a `Stub: R7 (why)` line."""
    return any(_declares_stub(line, rid) for line in (plan_md or "").splitlines())


def stub_ref(plan_md: str, rid: str) -> str | None:
    """None when the plan does not declare the requirement a stub, else the issue it waits for (`#950`) or ""."""
    for line in (plan_md or "").splitlines():
        if _declares_stub(line, rid):
            m = re.search(r"#\d+", line)
            return m.group(0) if m else ""
    return None


def is_plan_finding(f: Finding) -> bool:
    """#1243: a finding about the plan (no screenshot spec planned, no `## Layout`): only the Planner can fix it."""
    return PLANNER_MARK in f.summary or LAYOUT_MARK in f.summary or f.summary.lstrip().startswith("[Layout]")


def planner_findings(findings: list[Finding]) -> bool:
    """#1059: every blocking finding is about a plan without a screenshot spec, or a plan layout (`[Layout]`), so the Planner fixes it, not the Coder."""
    blocking = [f for f in findings if f.severity == "blocking"]
    return bool(blocking) and all(is_plan_finding(f) for f in blocking)


def split_findings(findings: list[Finding]) -> tuple[list[Finding], list[Finding]]:
    """#1243: (the blocking plan findings, every other finding): the Planner fixes the first, the Coder the second."""
    plan = [f for f in findings if f.severity == "blocking" and is_plan_finding(f)]
    return plan, [f for f in findings if not (f.severity == "blocking" and is_plan_finding(f))]


def exempt_finding(f: Finding) -> bool:
    """A finding about screenshots the tests never took: the Coder cannot fix it, so it does not decide the verdict."""
    return NOT_RUN_MARK in f.summary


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


def missing_ids(v: VerdictOutput, body: str) -> list[str]:
    """#1161: the requirement ids the verdict's table has no row for (the ones `enforce` would report as no verdict)."""
    known = [r.id for r in all_reqs(body)]
    have = {k for k in (_row_key(row, known) for row in v.spec) if k is not None}
    return [k for k in known if k not in have]


def same_row(a: SpecRow, b: SpecRow, body: str) -> bool:
    """Whether two rows answer the same requirement id."""
    known = [r.id for r in all_reqs(body)]
    ka = _row_key(a, known)
    return ka is not None and ka == _row_key(b, known)


def merge_rows(v: VerdictOutput, extra: VerdictOutput, wanted: list[str], body: str) -> VerdictOutput:
    """#1161: `v` plus the rows (and findings) of the second answer `extra` for the ids in `wanted`; any other row is ignored."""
    known = [r.id for r in all_reqs(body)]
    want = set(wanted)
    rows = list(v.spec)
    seen: set[str] = set()
    added: list[SpecRow] = []
    for row in extra.spec:
        k = _row_key(row, known)
        if k in want and k not in seen:
            seen.add(k)
            added.append(row)
    if not added:
        return v
    return v.model_copy(update={"spec": [*rows, *added], "findings": [*v.findings, *(f for f in extra.findings if f not in v.findings)]})


def enforce(
    v: VerdictOutput, body: str, shots: list[dict[str, Any]], plan_md: str, shots_state: dict[str, Any] | None = None,
    waived: bool = False, layout_gap: bool = False,
    declared: dict[str, int] | None = None,
) -> VerdictOutput:
    """The reviewer's verdict with the runtime's rules applied (see the module doc). The verdict word is left to
    the caller's `_effective_verdict`: it is `request_changes` when a blocking or should-fix finding exists.
    `shots_state` is `spec_shots.read_status` (None: no step ran the screenshot tests). `waived`: a person accepted the
    ticket without screenshots (#1059). By the reason there is no shot: `no_specs` blocks and goes to the Planner,
    `failed` / `error` block and go to the Coder, `no_runner` / `no_chromium` need the person (`cant_verify`, exempt)
    until `waived`. `declared` (#1243): requirement id (lower case) -> the open ticket a stub the Coder declared waits on; it counts like a
    `Stub:` line of the plan. `layout_gap` (#1061): a design ticket's plan has no `## Layout` section: one blocking finding for the Planner."""
    reqs = all_reqs(body)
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
    ran = bool(shots_state) and shots_state.get("state") == "ran"
    reason = reason_text(str((shots_state or {}).get("reason") or ""))
    not_run: set[str] = set()
    to_planner: set[str] = set()
    state_reason = str((shots_state or {}).get("reason") or "")
    stubs: set[str] = set()
    for r in reqs:
        i = by_key[r.id]
        ref = stub_ref(plan_md, r.id)
        if ref is None and declared and r.id.lower() in declared:
            ref = f"#{declared[r.id.lower()]}"
        if ref is not None:  # #953: a declared stub never blocks, whatever the reviewer wrote
            if rows[i].verdict != "met":
                label = f"Declared stub ({ref})" if ref else "Declared stub"
                rows[i] = rows[i].model_copy(update={"verdict": "cant_verify", "why": label, "stub": ref})
                stubs.add(r.id)
            continue
        if r.verify != "screenshot" or r.id.lower() in shot_ids:
            continue
        if ran:
            out = str((shots_state or {}).get("output") or "").strip()  # a spec failed: the tail of its output
            rows[i] = rows[i].model_copy(update={
                "verdict": "missing",
                "why": f"No built screenshot for this requirement (verify: screenshot). {rows[i].why}".strip()
                + (f"\nSpec output:\n{out}" if out else ""),
            })
        elif shots_state and state_reason == "no_specs":  # #1059: the plan names no spec: back to the Planner
            to_planner.add(r.id)
            rows[i] = rows[i].model_copy(update={
                "verdict": "missing",
                "why": f"No screenshot spec is planned for this requirement (plan a screenshot spec for {r.id}). {PLANNER_MARK}",
            })
        elif shots_state and (state_reason == "failed" or state_reason.startswith(REASONS["error"]) or state_reason == "error"):
            out = str(shots_state.get("output") or "").strip()
            rows[i] = rows[i].model_copy(update={
                "verdict": "missing",
                "why": f"No built screenshot for this requirement ({reason}). Make the screenshot step work." + (
                    f"\nSpec output:\n{out}" if out else ""),
            })
        else:
            not_run.add(r.id)
            why = (
                f"The screenshot tests did not run ({reason}); a person accepted this ticket without screenshots."
                if waived and state_reason in ENVIRONMENT_REASONS else
                f"The screenshot tests did not run ({reason}); evidence needed: run the Playwright spec for {r.id} "
                "or a built screenshot."
            )
            rows[i] = rows[i].model_copy(update={"verdict": "cant_verify", "why": why})
    findings = list(v.findings)
    for row in rows:
        if row.verdict == "met":
            continue
        key = _row_key(row, known)
        if key in stubs:  # no finding; one the reviewer wrote for it is a note
            findings = [
                f.model_copy(update={"severity": "nice_to_have"}) if f.severity in ("blocking", "should_fix") and _tied(f, row, key)
                else f for f in findings
            ]
            continue
        if key in to_planner:  # the reviewer's own finding about it becomes the Planner's
            findings = [
                f.model_copy(update={"severity": "blocking", "summary": f"{f.summary} {PLANNER_MARK}"})
                if f.severity in ("blocking", "should_fix") and _tied(f, row, key) and PLANNER_MARK not in f.summary else f
                for f in findings
            ]
        if key in not_run:  # what the reviewer wrote about the missing shot is the same finding: the Coder cannot fix it
            findings = [
                f.model_copy(update={"severity": "should_fix", "summary": f"{f.summary} {NOT_RUN_MARK}"})
                if f.severity in ("blocking", "should_fix") and _tied(f, row, key) and NOT_RUN_MARK not in f.summary else f
                for f in findings
            ]
        blocking = row.verdict in ("partial", "missing")
        want = ("blocking",) if blocking else ("blocking", "should_fix")
        if any(f.severity in want and _tied(f, row, key) for f in findings):
            continue
        label = f"[{key}] " if key else f"{row.requirement.strip()}: "
        if blocking:
            summary = f"{label}{'Not met' if row.verdict == 'missing' else 'Only partly met'}. {row.why}".strip()
            findings.append(Finding(severity="blocking", summary=summary, evidence=list(row.evidence)))
        else:
            mark = f" {NOT_RUN_MARK}" if key in not_run else ""
            summary = f"{label}Cannot verify{mark}. {row.why or 'Name the evidence that would show it is met.'}".strip()
            findings.append(Finding(severity="should_fix", summary=summary, evidence=list(row.evidence)))
    if layout_gap and not any(LAYOUT_MARK in f.summary for f in findings):
        findings.append(Finding(
            severity="blocking", summary=f"[Layout] The plan has no ## Layout section for this design ticket. {LAYOUT_MARK}",
        ))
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


# ---- the pictures the review must see (#1303) ----------------------------------------------------------------------

#: the most side-by-side pictures attached to a Spec review request; the other states are opened with Read
MAX_PAIR_IMAGES = 12


def side_by_side(design: Path | None, built: Path | None, out: Path) -> Path | None:
    """One picture of the design (left) and the built screen (right), scaled to the same height, saved as PNG at `out`.
    A side with no picture is a grey panel marked in the file name only. None when no side can be read."""
    from PIL import Image

    sides: list[Any] = []
    for src in (design, built):
        if src is None:
            continue
        try:
            with Image.open(src) as im:
                sides.append(im.convert("RGB"))
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    if not sides:
        return None
    height = min(max(i.height for i in sides), 2400)
    scaled = [i.resize((max(1, round(i.width * height / i.height)), height)) for i in sides]
    sheet = Image.new("RGB", (sum(i.width for i in scaled) + 12 * (len(scaled) - 1), height), (128, 128, 128))
    x = 0
    for i in scaled:
        sheet.paste(i, (x, 0))
        x += i.width + 12
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "PNG")
    return out


def state_pictures(
    body: str, worktree: Path, built: list[dict[str, Any]], pairs_dir: Path | None = None, make: bool = True,
) -> list[dict[str, Any]]:
    """`[{screen, state, paths: [str], pair: Path | None}]` per state the ticket owns: every picture that shows it (the
    design's light shots, the built shots of the same screen and state, the side-by-side picture). With `pairs_dir` the
    side-by-side pictures (light desktop, else light 360) are made there. Only the ticket's own states."""
    from . import layout_spec

    out: list[dict[str, Any]] = []
    for n, sc in enumerate(layout_spec.owned_screens(body, worktree)):
        mine = [b for b in built if _owned_index([sc], b["screen"], b["state"]) is not None]
        paths = [*sc["shots"].values(), *(str(b["path"]) for b in mine)]
        pair = None
        if pairs_dir is not None:
            vp = "desktop" if "desktop" in sc["shots"] else next(iter(sc["shots"]))
            built_one = next((b["path"] for b in mine if b["viewport"] == vp and b["theme"] == "light"), None)
            target = pairs_dir / f"{n + 1:02d}-{slug(sc['screen'])}-{slug(sc['state']) or 'default'}.png"
            pair = side_by_side(Path(sc["shots"][vp]), built_one, target) if make else target if target.is_file() else None
            if pair is not None:
                paths.append(str(pair))
        out.append({"screen": sc["screen"], "state": sc["state"], "paths": paths, "pair": pair})
    return out


def opened_paths(trace: Path, wanted: set[str]) -> set[str]:
    """The wanted files the step's trace shows a `Read` of."""
    from .trace import read_trace

    entries, _ = read_trace(trace, 0, 100_000)
    return {
        p for e in entries if e.kind == "tool_use" and e.tool == "Read"
        if (p := str((e.input or {}).get("file_path", ""))) in wanted
    }


def unseen_screens(pictures: list[dict[str, Any]], seen: set[str]) -> list[str]:
    """The screens of the ticket of which the review saw no picture at all (`seen`: the files it was given as images or
    read), in the order of the ticket. A screen counts as seen when one picture of any of its states was seen."""
    by_screen: dict[str, bool] = {}
    for p in pictures:
        by_screen[p["screen"]] = by_screen.get(p["screen"], False) or any(x in seen for x in p["paths"])
    return [s for s, ok in by_screen.items() if not ok]


def mark_unseen(v: VerdictOutput, body: str, unseen: list[str]) -> VerdictOutput:
    """#1303: the rows about a screen the review never saw are `cant_verify`, never `met` (`enforce` then gives each a
    finding, so the review does not approve). A row belongs to a screen when its requirement text opens with the name."""
    if not unseen:
        return v
    reqs = {r.id: r for r in all_reqs(body)}
    known = list(reqs)
    names = [u.lower() for u in unseen]
    rows = []
    for row in v.spec:
        key = _row_key(row, known)
        text = reqs[key].text.lower() if key in reqs and reqs[key].verify in ("screenshot", "plan") else ""
        hit = next((n for n in names if text == n or text.startswith(n + ":") or text.startswith(n + " ")), None)
        if hit is not None and row.stub is None:
            row = row.model_copy(update={
                "verdict": "cant_verify",
                "why": f"The review opened no picture of {hit!r} (the design's or the built one). {NOT_SEEN_MARK}",
            })
        rows.append(row)
    return v.model_copy(update={"spec": rows})


#: in the `why` of a row the review gave no picture for
NOT_SEEN_MARK = "(no picture seen)"
