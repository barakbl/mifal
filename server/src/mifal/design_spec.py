"""The spec of a design (docs/design-studio.md, "Spec and requirement IDs"): every item of the approved brief gets an
`R<n>` id, each id belongs to exactly one ticket, and `spec.json` in the docs PR lists them with their owner.

The list is built deterministically from the brief, the flow map and the carry list (never by the split agent), so the
proposal and the finish see the same ids. The tickets get a replaceable `## Requirements` block."""

from __future__ import annotations

import json
import re
from typing import Any

from .design_brief import answers, clip
from .design_flows import ACCEPTANCE_HEADING, flow_title
from .schemas import DesignBrief, Flow, Requirement, SplitDraft

SPEC_JSON = "spec.json"
REQ_OPEN, REQ_CLOSE = "<!-- mifal:requirements -->", "<!-- /mifal:requirements -->"
REQ_HEADING = "## Requirements"
DEC_OPEN, DEC_CLOSE = "<!-- mifal:decisions -->", "<!-- /mifal:decisions -->"
DEC_HEADING = "## Decisions"
_MET_LINE = re.compile(r"^.*<!-- mifal:requirements-met -->[ \t]*\n?", re.M)
_BACKEND = re.compile(
    r"\b(permission|permissions|authori[sz]|limit|limits|store|stored|storage|persist|persisted|validate|validation|"
    r"api|server|database|retention|expire|expires|rate|quota|audit|log|logged|encrypt|encrypted|write back|sync)\b", re.I,
)
_WORD = re.compile(r"\w{3,}")
_STOP = frozenset(
    "who what which when where does should will would could can may the and for are was were with from that this there "
    "have has not any all its our their into onto than then also how why".split()
)


def _verify_of(text: str) -> str:
    return "unit" if _BACKEND.search(text) else "e2e"


def build_requirements(brief: DesignBrief, flows: list[Flow], carry: list[str]) -> list[Requirement]:
    """One requirement per screen × state, **Data shown** bullet, **Constraints** bullet, flow and carry item, in that
    order (ids `R1`, `R2`, ...: the order is fixed so a proposal and a finish agree)."""
    out: list[Requirement] = []
    names = [s.name for s in brief.screens]

    def screen_in(text: str) -> str | None:
        low = text.lower()
        return next((n for n in sorted(names, key=len, reverse=True) if n and n.lower() in low), None)

    def add(text: str, kind: str, source: str, verify: str, screen: str | None = None, state: str | None = None) -> None:
        out.append(Requirement(
            id=f"R{len(out) + 1}", text=clip(text, 1000), kind=kind, screen=screen, state=state,  # type: ignore[arg-type]
            source=source, verify=verify,  # type: ignore[arg-type]
        ))

    for s in brief.screens:
        if s.states:
            for st in s.states:
                add(f"{s.name}: {st}", "state", f"brief: Screens ({s.name})", "screenshot", s.name, st)
        else:
            add(f"{s.name}" + (f": {s.purpose}" if s.purpose.strip() else ""), "screen", f"brief: Screens ({s.name})", "screenshot", s.name)
    for i, d in enumerate(brief.data_shown, 1):
        add(d, "data", f"brief: Data shown #{i}", "screenshot" if brief.has_ui else "unit", screen_in(d))
    for i, c in enumerate(brief.constraints, 1):
        add(c, "constraint", f"brief: Constraints #{i}", _verify_of(c), screen_in(c))
    for f in flows:
        add(flow_title(f), "flow", f"flow {f.id}", "e2e", f.from_.screen or None)
    for i, c in enumerate(carry, 1):
        add(c, "carry", f"brief: Carry into implementation #{i}", "screenshot" if brief.has_ui else "e2e", screen_in(c))
    return out


def shotless(reqs: list[Requirement], shots: list[dict[str, Any]], overrides: dict[str, str] | None = None) -> list[Requirement]:
    """The requirements marked `verify: screenshot` that name a screen (and a state) no reached shot shows. A state the
    owner overrode (`"<screen>::<state>"` -> reason) needs none. A requirement without a screen has nothing to shoot."""
    overrides = overrides or {}
    have = {(str(s.get("screen", "")), str(s.get("state", ""))) for s in shots if s.get("reached", True)}
    screens = {sc for sc, _ in have}
    out = []
    for r in reqs:
        if r.verify != "screenshot" or not r.screen:
            continue
        if r.state:
            ok = (r.screen, r.state) in have
        else:
            ok = r.screen in screens
        if not ok and f"{r.screen}::{r.state or ''}" not in overrides:
            out.append(r)
    return out


def shotless_message(missing: list[Requirement]) -> str:
    """One sentence that names the states: `[R32] Progress · running`."""
    names = [f"[{r.id}] {r.screen}" + (f" · {r.state}" if r.state else "") for r in missing]
    return ", ".join(names)


def default_req_owners(drafts: list[SplitDraft], reqs: list[Requirement]) -> None:
    """Give each requirement to one ticket: a screen or state to the ticket that covers it, a flow to the ticket that
    wires it, anything else to the ticket that owns the screen it names (the first ticket when none does).
    Call after `default_owners` / `order_by_flows`."""
    for d in drafts:
        d.requirements = []
    if not drafts:
        return

    def by_screen(screen: str | None, state: str | None = None) -> SplitDraft | None:
        if not screen:
            return None
        exact = next((d for d in drafts if any(s.screen == screen and s.state == (state or "") for s in d.screens)), None)
        return exact or next((d for d in drafts if any(s.screen == screen for s in d.screens)), None)

    for r in reqs:
        owner: SplitDraft | None = None
        if r.kind == "flow":
            fid = r.source.removeprefix("flow ").strip()
            owner = next((d for d in drafts if fid in d.flows), None)
        if owner is None:
            owner = by_screen(r.screen, r.state)
        (owner or drafts[0]).requirements.append(r.id)


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def decisions_by_ticket(
    brief_md: str, open_questions: list[str], reqs: list[Requirement], owners: dict[str, list[str]], first: str,
) -> dict[str, list[tuple[str, str]]]:
    """question → answer, per ticket key: a question goes to the owners of the requirements it shares at least two words
    with, else to the first ticket (so no answer is lost). `owners`: ticket key → requirement ids."""
    given = answers(brief_md)
    owner_of = {rid: key for key, ids in owners.items() for rid in ids}
    out: dict[str, list[tuple[str, str]]] = {}
    for q in open_questions:
        if q not in given:
            continue
        qw = _words(q)
        keys = [owner_of[r.id] for r in reqs if r.id in owner_of and len(qw & _words(r.text)) >= 2]
        for key in dict.fromkeys(keys or [first]):
            out.setdefault(key, []).append((q, given[q]))
    return out


def _add_acceptance(body: str, line: str) -> str:
    m = re.search(rf"^{re.escape(ACCEPTANCE_HEADING)}[ \t]*\n", body, re.M)
    if m is None:
        return body.rstrip() + f"\n\n{ACCEPTANCE_HEADING}\n\n{line}\n"
    nxt = re.search(r"^## ", body[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(body)
    head, tail = body[:end].rstrip("\n"), body[end:]
    return head + "\n" + line + "\n" + ("\n" + tail if tail else "")


def apply_requirements(body: str, owned: list[Requirement], decisions: list[tuple[str, str]] | None = None) -> str:
    """The body with `## Requirements` (one `- [R7] <text> (verify: screenshot)` line per owned requirement), one
    acceptance line that refers to the ids and, when there are answers, `## Decisions`. What an earlier call added is
    replaced, so the result is the same however often it runs."""
    for o, c in ((REQ_OPEN, REQ_CLOSE), (DEC_OPEN, DEC_CLOSE)):
        body = re.sub(rf"\n*{re.escape(o)}.*?{re.escape(c)}\n*", "\n\n", body, flags=re.S)
    body = _MET_LINE.sub("", body).rstrip() + "\n"
    if owned:
        ids = " ".join(f"[{r.id}]" for r in owned)
        body = _add_acceptance(body, f"- Every requirement under Requirements is met: {ids} <!-- mifal:requirements-met -->")
        lines = [
            REQ_OPEN, REQ_HEADING, "",
            "Each requirement has an ID; the acceptance criteria refer to them. `verify` is the planned evidence.", "",
            *[f"- [{r.id}] {' '.join(r.text.split())} (verify: {r.verify})" for r in owned], REQ_CLOSE,
        ]
        body = body.rstrip() + "\n\n" + "\n".join(lines) + "\n"
    if decisions:
        lines = [
            DEC_OPEN, DEC_HEADING, "", "Answers to the open questions of the brief: settled, do not raise them again.", "",
            *[f"- {' '.join(q.split())} → {' '.join(a.split())}" for q, a in decisions], DEC_CLOSE,
        ]
        body = body.rstrip() + "\n\n" + "\n".join(lines) + "\n"
    return body


def dump_spec(reqs: list[Requirement], ticket_of: dict[str, str]) -> bytes:
    """`spec.json`: `{"requirements": [...]}` with each requirement's owning ticket key."""
    data: list[dict[str, Any]] = []
    for r in reqs:
        item = r.model_copy(update={"ticket": ticket_of.get(r.id, r.ticket)}).model_dump()
        data.append(item)
    return (json.dumps({"requirements": data}, indent=2, ensure_ascii=False) + "\n").encode()
