"""Finish design: the hand-off to the dev workflow (docs/design-studio.md, "Finish").

    docs PR   a PR from the design run adds `docs/design/<issue>-<slug>/`: the chosen demo (latest version), its
              screenshots, `brief.md` and a README. It says `Closes #<issue>`, so merging it (the normal merge stage:
              docs only, low risk) closes the design issue
    split     mifal proposes one ticket or several (a short read-only studio job, else one ticket from the brief); the
              person edits titles, bodies, order, links, workflow and "start now"
    create    through the batch path of `POST /issues/batch`: each ticket is blocked by the design issue (so nothing
              starts before the docs are on main), two or more get an umbrella that names the design issue; a ticket
              made from a design starts with `<!-- mifal:design <issue>-<slug> -->`, the marker the dev reviewers use
    brain     raw notes for the librarian (patterns chosen, dismissed findings, the profile)
    no UI     the brief says no UI: no demo and no review; brief, split, tickets. The docs PR (the brief) is an offer

A finish that fails half way stays retryable: `design/finish.json` remembers the PR, the umbrella and the tickets made,
and a retry only does what is missing. The run ends only when everything exists."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from .models import SONNET as _M_SONNET
from . import design_assumptions as das
from . import design_changes as dc
from . import design_docs as dd
from .design_brief import (
    CARRY_HEADING, clip, coder_decides_surface, decided_line, old_decided_line, parse_brief_markdown, parse_decided, section_items, surface_sentence,
    surfaces_named, unanswered,
)
from .design_profile import DesignProfileStore, own_theme
from .design_build import BriefNotApproved, DesignError, NotLatest, _planned
from .design_facts import LAYOUT_JSON, check_warnings, load_facts, read_facts
from .design_layout_check import frame_parts, screen_problems
from .design_flows import FLOWS_JSON, apply_flows, dump_flows, extract, flow_title, flows_of, read_flows
from .design_review import (
    DesignReview, coverage_first, coverage_gaps, opened_shots, retry_shots, shot_path,
)
from .design_spec import (
    SPEC_JSON, add_acceptance, apply_requirements, build_requirements, common_words, decisions_by_ticket, default_req_owners,
    dump_spec, meaningful as _meaningful, layout_requirements, named_requirements, out_of_scope_lines, overlap, req_screen,
    shotless, shotless_message, split_order,
)
from .design_shots import read_index, slug as shot_slug
from .runtime import design_state as ds
from .runtime.commit_msg import branch_commit_message
from .runtime.paths import issue_branch
from .runtime.ports import GitError, GitHubError
from .runtime.roles import READ_ONLY_TOOLS
from .schemas import (
    CreateBatchOptions, CreatedIssues, DesignBrief, FinishDesignRequest, FinishPr, FinishRequest, FinishResult,
    FinishResultItem, Flow, NewTask, NotRequirement, Requirement, Restated, SplitBlocker, SplitCheck, SplitDraft, SplitProposal,
    SplitScreen,
)
from .studio import StudioBudgetExceeded, _parked_step

log = logging.getLogger("mifal.design_finish")

SPLIT_HEADER = "# Design split"
SPLIT_MODEL = _M_SONNET
#: (max turns, timeout s, cost cap USD)
SPLIT_LIMITS = (10, 300, 0.5)
#: the most tickets one Finish keeps (`FinishRequest.tickets` allows the same)
MAX_TICKETS = 20
#: the most pictures the split job gets (a light desktop and a light 360 shot of every screen, #1303)
MAX_SPLIT_IMAGES = 40
MAX_DOCS_BYTES = 25 * 1024 * 1024
FINISH_JSON = "finish.json"
SPLIT_JSON = "split.json"
MATCH_SENTENCE = (
    "Match the demo's layout, flow, states and copy; implement with the repo's real components and patterns, "
    "do not copy the demo code."
)

PICTURE_WINS = (
    "Where the Layout text and a screenshot differ, the screenshot wins (after a `Decided:` line or an answer in this ticket)."
)
NEUTRAL_LOOK = (
    "The colors and fonts of the demo are neutral, not the app's: this repo has no design profile. Use the app's own styling."
)
OWN_LOOK = (
    "The demo has its own colors and fonts: `{path}`. Use them: they are part of this design."
)
LAYOUT_HEADING = "## Layout"
LAYOUT_REFERENCE = "The Layout section states the structure of each screen in words; the screenshots show it."
#: what a stand-in layout line says: Finish refuses a ticket that still has one
LAYOUT_TODO = "TODO: write this from the demo and the screenshots"
VIEWPORT_LABELS = (("desktop", "Desktop"), ("phone", "Phone (360)"))

SPLIT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tickets": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "title": {"type": "string"},
                "goal": {"type": "string"},
                "acceptance": {"type": "array", "items": {"type": "string"}},
                "screens": {"type": "array", "items": {
                    "type": "object",
                    "properties": {"screen": {"type": "string"}, "state": {"type": "string"}},
                    "required": ["screen"],
                }},
                "layout": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "screen": {"type": "string"}, "surface": {"type": "string"},
                        "desktop": {"type": "string"}, "phone": {"type": "string"},
                        "look": {"type": "array", "items": {"type": "string"}},
                        "interactions": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["screen", "desktop", "phone"],
                }},
                "out_of_scope": {"type": "array", "items": {"type": "string"}},
                "blocked_by": {"type": "array", "items": {"type": "string"}},
                "requirements": {"type": "array", "items": {"type": "string"}},
                "backend": {"type": "boolean"},
            },
            "required": ["key", "title", "goal"],
        }},
        "notes": {"type": "array", "items": {"type": "string"}},
        "not_requirements": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["id", "reason"],
        }},
    },
    "required": ["tickets"],
}

SPLIT_SYSTEM = (
    "You split a finished feature design into development tickets. Reply with the structured result only."
)

#: (create the tickets) → the batch result. The route passes the `POST /issues/batch` logic.
#: (ticket, blockers) -> the blockers that still could not be linked
LinkBlockers = Callable[[int, list[int]], Awaitable[list[int]]]
CreateTickets = Callable[[list[NewTask], CreateBatchOptions, list[tuple[int, str]], int | None], Awaitable[CreatedIssues]]
#: raw brain notes (title, body) → how many were stored
WriteNotes = Callable[[list[tuple[str, str]]], int]
EndRun = Callable[[int, FinishDesignRequest], Awaitable[Any]]


class FinishError(DesignError):
    reason = "finish_error"


class FinishInProgress(FinishError):
    status = 409
    reason = "finish_in_progress"


#: issue numbers whose Finish is running: a second tap (or tab) gets a 409 instead of a second docs PR
_FINISHING: set[int] = set()


class GateBlocked(FinishError):
    reason = "gate_blocked"


class TooLarge(FinishError):
    reason = "too_large"


class GitFailed(FinishError):
    status = 502
    reason = "git_error"


class GithubFailed(FinishError):
    status = 502
    reason = "github_error"


class BadSplit(FinishError):
    status = 422
    reason = "bad_split"


class BadFlows(FinishError):
    status = 422
    reason = "bad_flows"


class BadLayout(FinishError):
    status = 422
    reason = "bad_layout"


class RestatedCriteria(FinishError):
    status = 422
    reason = "restated_criteria"


class BadRequirements(FinishError):
    status = 422
    reason = "bad_requirements"


class OutOfScopeOwned(FinishError):
    status = 422
    reason = "out_of_scope_owned"


class StaleSplit(FinishError):
    status = 409
    reason = "stale_split"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return slug or "design"


@dataclass
class _Ctx:
    #: the "At Finish" / "Build tickets" section of the design issue (guidance for the split)
    issue_split: str = field(default="", init=False)
    record: Any
    design: Path
    brief_md: str
    brief: DesignBrief
    has_ui: bool
    option: str
    version: str | None
    number: int
    ref: str = ""
    path: str = ""
    shots: list[dict[str, Any]] = field(default_factory=list)
    #: findings the design review left for implementation (`## Carry into implementation`, plus undecided non-blocking ones)
    carry: list[str] = field(default_factory=list)
    #: states the owner said need no screenshot: `"<screen>::<state>"` → reason
    overrides: dict[str, str] = field(default_factory=dict)
    #: the flow map of the demo (screen -> screen transitions) and how far to trust it
    flows: list[Flow] = field(default_factory=list)
    flows_note: str = ""
    #: what the demo shows (`layout.json`, #1303); None when it could not be read: the Layout is then not compared
    facts: dict[str, Any] | None = None
    #: every item of the brief with an id (`spec.json`), and the ticket key that owns each id
    requirements: list[Requirement] = field(default_factory=list)
    req_owner: dict[str, str] = field(default_factory=dict)
    #: #1303: lines of the brief the split marked "not a requirement": id → reason (kept out of `requirements` unless a ticket owns it)
    dropped: dict[str, str] = field(default_factory=dict)
    #: requirement id → ticket key, as the split agent chose it for the requirements mifal cannot place by a screen
    agent_reqs: dict[str, str] = field(default_factory=dict)
    #: #612: `<viewport>-<theme>/<file>` → the approved shot file of an approved screen (the tickets show these)
    approved_shots: dict[str, Path] = field(default_factory=dict)
    #: #1135: the dark screenshots are not in the docs PR (the design was too big), and how big it was (MB)
    dark_left_out: bool = False
    dark_mb: int = 0
    #: #1414: the designer's assumptions nobody answered: they go into the tickets as "Not checked", never as a rule
    assumptions: list[dict[str, Any]] = field(default_factory=list)
    #: #1416: the requirements as the brief gives them (before a line marked "not a requirement" is left out) and the id of
    #: each carried finding (`c.carry` position, from 1)
    base_requirements: list[Requirement] = field(default_factory=list)
    carry_rids: dict[int, str] = field(default_factory=dict)
    #: #1416: `design_fingerprint` of the brief and the changes as `_ctx` read them
    fingerprint: str = ""

    @property
    def docs_shots(self) -> list[dict[str, Any]]:
        """`shots` as the docs PR names them: the files are WebP."""
        return [{**s, "file": dd.webp_name(str(s.get("file", "")))} for s in self.shots]


def design_fingerprint(design: Path, option: str, brief_md: str, has_ui: bool = True) -> str:
    """A short hash of what a split reads of the design: the brief and the review's changes (id, status, text, fix, reason,
    screen). A list made earlier has another one once a finding is carried or decided, or the brief is edited."""
    items = [
        {k: p.get(k) for k in ("id", "status", "text", "fix", "reason", "screen")}
        for p in (dc.items(design, option) if has_ui else []) if isinstance(p, dict)
    ]
    raw = json.dumps({"brief": brief_md, "changes": items}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def decided_lines(brief_md: str) -> list[str]:
    """The `Decided:` bullets of the brief (what the design review already settled), without the prefix."""
    stripped = (ln.lstrip("- ").strip() for ln in brief_md.splitlines())
    return [ln[len("Decided:"):].strip() for ln in stripped if ln.startswith("Decided:")]


@dataclass
class DecidedFinding:
    """A `Decided:` line of the brief. `pin_id` is set when a rejected change is behind it; a line written by hand has
    none (it has no screen and no fix) and goes to every ticket."""

    line: str
    text: str
    fix: str = ""
    screen: str = ""
    pin_id: str | None = None

    @property
    def hand(self) -> bool:
        return self.pin_id is None


def decided_findings(c: _Ctx) -> list[DecidedFinding]:
    """The decided lines of the brief, each matched to the rejected change it came from (in the new form or in the
    form before #1155). A line no change matches is hand-written."""
    by_line: dict[str, list[dict[str, Any]]] = {}
    if c.has_ui:
        for pin in dc.items(c.design, c.option):
            if isinstance(pin, dict) and pin.get("status") == "rejected":
                text, reason = str(pin.get("text", "")), str(pin.get("reason", ""))
                for form in (decided_line(text, reason), old_decided_line(text, reason)):
                    by_line.setdefault(form[len("Decided:"):].strip(), []).append(pin)
    out: list[DecidedFinding] = []
    for line in decided_lines(c.brief_md):
        pins = by_line.get(line)
        if not pins:
            out.append(DecidedFinding(line=line, text=parse_decided(line)[0]))
            continue
        pin = pins.pop(0)
        out.append(DecidedFinding(
            line=line, text=str(pin.get("text", "")), fix=str(pin.get("fix", "") or ""),
            screen=str(pin.get("screen", "") or ""), pin_id=str(pin.get("id", "")) or None,
        ))
    return out


def decided_for_tickets(
    findings: list[DecidedFinding], owned: list[tuple[str, list[str]]], brief_screens: list[Any],
) -> dict[str, list[str]]:
    """The decided lines each ticket gets. `owned`: `(key, brief screen names it owns)` in ticket order. A finding goes
    to the tickets that own its screen; with no screen, or a screen no ticket owns, to the first ticket. A line written
    by hand goes to every ticket."""
    out: dict[str, list[str]] = {key: [] for key, _ in owned}
    for f in findings:
        for key in finding_owners(f, owned, brief_screens):
            out[key].append(f.line)
    return out


def finding_owners(f: DecidedFinding, owned: list[tuple[str, list[str]]], brief_screens: list[Any]) -> list[str]:
    if not owned:
        return []
    if f.hand:
        return [key for key, _ in owned]
    found = _brief_screen(brief_screens, f.screen) if f.screen.strip() else None
    name = " ".join(found.name.split()) if found is not None else ""
    keys = [key for key, names in owned if name and name in {" ".join(n.split()) for n in names}]
    return keys or [owned[0][0]]


#: a criterion restates a finding when this share of the shorter text's meaningful words is in both
RESTATE_THRESHOLD = 0.5
#: ...and at least this many words are shared (two words in common are no restatement)
RESTATE_MIN_SHARED = 3

def restating(criterion: str, finding: str, common: frozenset[str] | set[str] = frozenset(), text: str | None = None) -> float:
    """How much `criterion` restates `finding` (0..1; `finding` = its text and its fix): the shared meaningful words as a
    share of the shorter side. 0 below `RESTATE_MIN_SHARED` shared words. The `common` words of the design do not count.
    With `text` (the finding's own text, not its fix) at least two of the shared words are from it (all of them when it
    has fewer than two): a criterion that only matches the fix is not a restatement."""
    a, b = _meaningful(criterion) - common, _meaningful(finding) - common
    shared = a & b
    if len(shared) < RESTATE_MIN_SHARED or not a or not b:
        return 0.0
    if text is not None:
        own = _meaningful(text) - common
        if len(shared & own) < min(2, len(own)):
            return 0.0
    return len(shared) / min(len(a), len(b))


def _criteria(body: str) -> list[str]:
    """The bullets of `## Acceptance criteria` (the `Address:` carry lines are open findings, not criteria)."""
    m = re.search(r"^## Acceptance criteria[ \t]*$", body, re.M)
    if m is None:
        return []
    nxt = re.search(r"^## ", body[m.end():], re.M)
    section = body[m.end(): m.end() + nxt.start() if nxt else len(body)]
    items = [ln[2:].strip() for ln in section.splitlines() if ln.startswith("- ")]
    return [i for i in items if i and not i.startswith("Address:")]


def check_restated(
    tickets: list[Any], findings: list[DecidedFinding], brief_screens: list[Any], common: frozenset[str] | set[str] = frozenset(),
) -> list[Restated]:
    """The criteria that restate a decided finding of a screen their ticket owns (a finding with no owner: the first
    ticket's). Only findings with a change behind them are checked: a hand-written line has no fix to compare."""
    if not tickets:
        return []
    names = [s.name for s in brief_screens]
    owned = [(t.key, owned_screens(t.body, names)) for t in tickets]
    out: list[Restated] = []
    for f in findings:
        if f.hand:
            continue
        keys = finding_owners(f, owned, brief_screens)
        for t in tickets:
            if t.key not in keys:
                continue
            for crit in _criteria(t.body):
                if restating(crit, f"{f.text} {f.fix}", common, f.text) >= RESTATE_THRESHOLD:
                    out.append(Restated(
                        ticket=t.key, criterion=crit, pin_id=str(f.pin_id), finding=clip(f.text, 200), screen=f.screen, line=f.line,
                    ))
    return out


def restated_message(items: list[Restated]) -> str:
    shown = "; ".join(f"ticket {r.ticket!r}: {clip(r.criterion, 120)!r} restates the decided finding {clip(r.finding, 80)!r}" for r in items[:3])
    more = f" (and {len(items) - 3} more)" if len(items) > 3 else ""
    return f"{shown}{more}. Drop the criterion, or reopen the finding."


_SPLIT_HEADING = re.compile(r"^(#{1,6})[ \t]+(?:at finish|build tickets)\b.*$", re.I | re.M)


def finish_section(issue_body: str) -> str:
    """The text under the first heading named `At Finish` or `Build tickets` (any level, any case) of the design issue,
    up to the next heading of the same or a higher level; empty when there is none."""
    m = _SPLIT_HEADING.search(issue_body or "")
    if m is None:
        return ""
    level = len(m.group(1))
    rest = issue_body[m.end():]
    nxt = re.search(rf"^#{{1,{level}}}[ \t]+\S", rest, re.M)
    return (rest[: nxt.start()] if nxt else rest).strip()


def ticket_body(
    *, goal: str, acceptance: list[str], screens: list[SplitScreen], out_of_scope: list[str], decided: list[str],
    design_path: str, shots: list[dict[str, Any]], has_ui: bool, carry: list[str] | None = None,
    overrides: dict[str, str] | None = None, layout: list[dict[str, Any]] | None = None,
    brief_has_states: bool | None = None, backend: bool = False, picked: str = "", look: str = "",
) -> str:
    """The body of one ticket (the marker line is added when it is created). `carry`: review findings that were not
    rejected but left for implementation: they are acceptance criteria and listed apart from what was decided.
    A state is listed with its screenshot links or, when the owner overrode it, with `no screenshot: <reason>`; a state
    with neither is not listed (never a bare line). "See the screenshots in the design folder" is only for a design whose
    brief has no states (`brief_has_states`, by default whether `screens` is not empty)."""
    if brief_has_states is None:
        brief_has_states = bool(screens)
    overrides = overrides or {}
    carry = [c for c in carry or [] if c.strip()]
    acceptance = [*acceptance, *[carry_item(c, address=True) for c in carry]]
    out = ["## Goal", "", goal.strip() or "See the design brief.", ""]
    if acceptance:
        out += ["## Acceptance criteria", "", *[f"- {a.strip()}" for a in acceptance if a.strip()], ""]
    if backend:
        out += ["Backend: no screen.", ""]
    elif has_ui:
        out += ["## Screens and states", ""]
        by: dict[tuple[str, str], dict[str, str]] = {}
        for s in shots:
            if s.get("theme") == "light":
                by.setdefault((str(s.get("screen", "")), str(s.get("state", ""))), {})[str(s.get("viewport"))] = str(s.get("file"))
        for sc in screens:
            files = by.get((sc.screen, sc.state), {})
            links = " · ".join(
                f"[{vp}]({design_path}screenshots/{vp}-light/{files[vp]})" for vp in ds.SHOT_VIEWPORTS if vp in files
            )
            reason = " ".join(overrides.get(f"{sc.screen}::{sc.state}", "").split())
            name = f"- {sc.screen}" + (f" · {sc.state}" if sc.state else "")
            if links:
                out.append(f"{name}: {links}")
            elif reason:
                out.append(f"{name}: no screenshot: {reason}")
        if not any(ln.startswith("- ") for ln in out[out.index("## Screens and states"):]) and not brief_has_states:
            out.append("- See the screenshots in the design folder.")
        out += ["", MATCH_SENTENCE, LAYOUT_REFERENCE, PICTURE_WINS, ""]
        if picked:  # #1303: the picked option is part of the contract, word for word
            out += ["## The picked option", "", picked, ""]
        if look:
            out += [look, ""]
        out += layout_section(screens, layout or [])
    out += [f"The design lives in `{design_path}` (brief, demo and screenshots).", ""]
    if out_of_scope:
        out += ["## Out of scope", "", *[f"- {o.strip()}" for o in out_of_scope if o.strip()], ""]
    if decided:
        out += ["## Decided in the design review", "", "Settled: do not raise these again.", "", *[f"- {d}" for d in decided], ""]
    if carry:
        out += [
            f"{CARRY_HEADING}", "",
            CARRY_INTRO, "",
            *[f"- {carry_item(c)}" for c in carry], "",
        ]
    return "\n".join(out).rstrip() + "\n"


#: what the agents read of a ticket (`runtime.brief._ISSUE_BODY_CAP`; a test keeps them equal)
TICKET_READ_LIMIT = 12 * 1024


def facts_lines(facts: dict[str, Any] | None) -> list[str]:
    """`## Facts read from the demo`: per screen what is visible (column headings, tabs, side panes, dialogs with place and
    size, what can be dragged), for the split job. Nothing for a design without `layout.json`."""
    if not facts:
        return []
    out = ["## Facts read from the demo (what a browser saw, per screen)", ""]
    for screen, data in facts.get("screens", {}).items():
        states = [s for s in (data.get("states") or {}).values() if isinstance(s, dict)]
        bits: list[str] = []
        for key, label in (("columns", "columns"), ("tabs", "tabs")):
            names = list(dict.fromkeys(n for st in states for vp in st.values() if isinstance(vp, dict) for n in vp.get(key, [])))
            if names:
                bits.append(f"{label}: {', '.join(names[:12])}")
        panes = {(p.get("side"), p.get("label")) for st in states for p in (st.get("desktop") or {}).get("panes", [])}
        if panes:
            bits.append("side panes: " + ", ".join(sorted(f"{side} ({label})" for side, label in panes if side)[:6]))
        dialogs = {
            f"{d.get('place')} {d.get('width')}x{d.get('height')}" for st in states for vp in st.values()
            if isinstance(vp, dict) for d in vp.get("dialogs", [])
        }
        bits.append("dialogs: " + (", ".join(sorted(dialogs)[:6]) if dialogs else "none in any state"))
        drag = max((int((st.get("desktop") or {}).get("draggable", 0) or 0) for st in states), default=0)
        if drag:
            bits.append(f"draggable things: up to {drag}")
        out.append(f"- {screen}: " + "; ".join(bits))
    return [*out, ""]


def oversize_problems(tickets: list[Any]) -> list[str]:
    """A warning for each ticket the agents would not read whole (#1303): split it, or shorten it."""
    return [
        f"{getattr(t, 'key', '')}: the body is {len(t.body.encode('utf-8')) // 1024} KB and the agents read {TICKET_READ_LIMIT // 1024} KB "
        "of a ticket: split it into smaller tickets"
        for t in tickets if len((getattr(t, "body", "") or "").encode("utf-8")) > TICKET_READ_LIMIT
    ]


def layout_section(screens: list[SplitScreen], layout: list[dict[str, Any]]) -> list[str]:
    """`## Layout`: one `###` block per screen the ticket owns, with its surface (a design decision) and one line each
    for desktop and phone. A screen the layout does not cover gets stand-in lines that Finish refuses (`check_layout`)."""
    names = list(dict.fromkeys(sc.screen for sc in screens if sc.screen.strip()))
    if not names:
        return []
    have = {" ".join(str(e.get("screen", "")).split()).lower(): e for e in layout if isinstance(e, dict)}
    out = [LAYOUT_HEADING, "", "Per screen and size: the regions in order, rough sizes, what stays and what swaps between "
           "screens, and what scrolls.", ""]
    for name in names:
        e = have.get(" ".join(name.split()).lower(), {})
        out += [f"### {name}"]
        if str(e.get("from", "")).strip():
            out += [f"- From: {' '.join(str(e['from']).split())} (same screen)"]
        if str(e.get("surface", "")).strip():
            out += [f"- Surface (design decision): {' '.join(str(e['surface']).split())}"]
        for key, label in VIEWPORT_LABELS:
            out += [f"- {label}: {' '.join(str(e.get(key, '')).split()) or LAYOUT_TODO}"]
        if not str(e.get("from", "")).strip():  # #1303: what makes this design, and what opens what: one requirement each
            for key, label in (("look", "Look"), ("interactions", "Interactions")):
                lines = e.get(key) if isinstance(e.get(key), list) else []
                out += [f"- {label}: {' '.join(str(x).split())}" for x in lines if str(x).strip()]
        out += [""]
    return out


def _norm_screen(name: Any) -> str:
    return " ".join(str(name).split()).lower()


def _usable_entry(e: Any) -> bool:
    """A Layout entry with both a desktop and a phone line that is not a TODO (what `check_layout` accepts)."""
    if not isinstance(e, dict):
        return False
    for key, _ in VIEWPORT_LABELS:
        text = " ".join(str(e.get(key, "")).split())
        if not text or text.upper().startswith("TODO"):
            return False
    return True


def share_layouts(items: list[tuple[str, list[SplitScreen], list[dict[str, Any]]]]) -> list[list[dict[str, Any]]]:
    """A screen is laid out once, whichever ticket owns it. `items`: (key, screens, layout) per ticket, in order. A ticket
    that owns a screen without a usable entry takes the entry of another ticket that has one (the one owning the most
    states of the screen, then the earlier), marked with `from`. A usable own entry always wins."""
    usable: list[dict[str, dict[str, Any]]] = []
    states: list[dict[str, int]] = []
    for _key, screens, layout in items:
        usable.append({_norm_screen(e.get("screen", "")): e for e in layout if _usable_entry(e)})
        count: dict[str, int] = {}
        for sc in screens:
            count[_norm_screen(sc.screen)] = count.get(_norm_screen(sc.screen), 0) + 1
        states.append(count)
    out: list[list[dict[str, Any]]] = []
    for i, (_key, screens, layout) in enumerate(items):
        extra: list[dict[str, Any]] = []
        replaced: set[str] = set()
        for name in dict.fromkeys(_norm_screen(sc.screen) for sc in screens if sc.screen.strip()):
            if name in usable[i]:
                continue
            best: int | None = None
            for j in range(len(items)):
                if j != i and name in usable[j] and (best is None or states[j].get(name, 0) > states[best].get(name, 0)):
                    best = j
            if best is None:
                continue
            src = usable[best][name]
            replaced.add(name)
            extra.append({
                "screen": name, "surface": src.get("surface", ""), "desktop": src["desktop"], "phone": src["phone"],
                "from": items[best][0],
            })
        out.append([e for e in layout if not (isinstance(e, dict) and _norm_screen(e.get("screen", "")) in replaced)] + extra)
    return out


def layout_of(body: str) -> dict[str, dict[str, str]]:
    """The `## Layout` section of a ticket body: lower-cased screen name -> {`surface`, `desktop`, `phone`} (as written)."""
    m = re.search(rf"^{re.escape(LAYOUT_HEADING)}[ \t]*$", body, re.M)
    if m is None:
        return {}
    nxt = re.search(r"^## ", body[m.end():], re.M)
    text = body[m.end(): m.end() + nxt.start() if nxt else len(body)]
    out: dict[str, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    for line in text.splitlines():
        h = re.match(r"^###\s+(.+?)\s*$", line)
        if h:
            cur = out.setdefault(" ".join(h.group(1).split()).lower(), {})
            continue
        item = re.match(r"^\s*[-*]\s+(Surface(?: \(design decision\))?|Desktop|Phone(?: \(360\))?)\s*:\s*(.*)$", line, re.I)
        if item and cur is not None:
            key = item.group(1).lower()
            cur["surface" if key.startswith("surface") else "desktop" if key == "desktop" else "phone"] = item.group(2).strip()
    return out


def check_surface(direction: str, tickets: list[Any]) -> list[str]:
    """Problems when the picked option's `direction` names a surface (drawer, modal, sheet, popover, panel) that no ticket
    has: the split fell back to a full-window page (#1282). No model. Only the picked option's direction is read."""
    wanted = [k for k in ("drawer", "modal", "sheet", "popover", "panel") if k in surfaces_named(direction)]
    if not wanted:
        return []
    have: list[tuple[str, str]] = []
    for t in tickets:
        for entry in layout_of(getattr(t, "body", "") or "").values():
            if entry.get("surface", "").strip():
                have.append((getattr(t, "key", "") or getattr(t, "title", ""), entry["surface"].strip()))
    named: set[str] = set()
    for _, surface in have:
        named |= surfaces_named(surface)
    if any(k in named for k in wanted):
        return []
    kind = wanted[0]
    seen = "; ".join(f"{k}: {clip(sv, 60)}" for k, sv in have) or "no ticket has a surface line"
    return [
        f"the picked option's direction says {clip(surface_sentence(direction, kind), 160)!r} but no ticket has a screen "
        f"with a {kind} surface ({seen}). Fix the Layout of the ticket that owns it."
    ]


def _decides(text: str) -> bool:
    return bool(re.search(r"coder\s+decides|up to the coder|coder'?s (?:choice|call)", text, re.I))


def owned_screens(body: str, names: list[str]) -> list[str]:
    """The screens of the brief a ticket body lists under `## Screens and states` (`- <screen>[ · <state>]: ...`)."""
    m = re.search(r"^## Screens and states[ \t]*$", body, re.M)
    if m is None:
        return []
    nxt = re.search(r"^## ", body[m.end():], re.M)
    lines = body[m.end(): m.end() + nxt.start() if nxt else len(body)].splitlines()
    return [
        n for n in names
        if any(ln.startswith(f"- {n}") and (ln[len(f"- {n}"):][:1] in ("", ":", " ")) and ln[len(f"- {n}"):].lstrip()[:1] in ("", ":", "·") for ln in lines)
    ]


def layout_issues(tickets: list[Any], screen_names: list[str]) -> list[tuple[str, str, str]]:
    """`(ticket key, screen, what is wrong)` for each screen a ticket owns without a Layout for desktop and phone, and each
    surface left to the coder."""
    problems: list[tuple[str, str, str]] = []
    for t in tickets:
        if getattr(t, "backend", False):
            continue
        names = owned_screens(t.body, screen_names)
        if not names:
            continue
        found = layout_of(t.body)
        for name in names:
            entry = found.get(" ".join(name.split()).lower())
            if entry is None:
                problems.append((t.key, name, f"ticket {t.key!r} has no Layout for {name!r}"))
                continue
            for key, label in VIEWPORT_LABELS:
                text = entry.get(key, "").strip()
                if not text or text.upper().startswith("TODO"):
                    problems.append((t.key, name, f"ticket {t.key!r}: {name!r} has no {label} layout"))
            if _decides(entry.get("surface", "")):
                problems.append((t.key, name, f"ticket {t.key!r}: the surface of {name!r} is a design decision, not the coder's"))
    return problems


def check_layout(tickets: list[Any], screen_names: list[str]) -> None:
    """422 unless every screen a ticket owns has a Layout entry for desktop and for phone, and no surface is left to the
    coder; the message names each offender."""
    problems = [msg for _, _, msg in layout_issues(tickets, screen_names)]
    if problems:
        raise BadLayout(
            "Every screen of a ticket needs a Layout for desktop and phone (the section `## Layout` of its body): "
            + "; ".join(problems) + "."
        )


_FRAME_WORD = re.compile(r"\b(frame|shell|navigation)\b", re.I)


def facts_problems(facts: dict[str, Any] | None, tickets: list[Any], screen_names: list[str]) -> dict[str, list[str]]:
    """screen -> what the Layout of the ticket that owns it gets wrong against the demo's facts (#1303). Nothing without
    facts (a design from before `layout.json`)."""
    out: dict[str, list[str]] = {}
    if not facts:
        return out
    # #1503: the ticket that builds the shared frame (sidebar, bottom tabs) describes it once for every screen
    frame_entries: list[tuple[str, dict[str, str]]] = []
    for t in tickets:
        if getattr(t, "backend", False):
            continue
        found = layout_of(t.body)
        owned = owned_screens(t.body, screen_names)
        if _FRAME_WORD.search(getattr(t, "title", "") or "") or any(_FRAME_WORD.search(n) for n in owned):
            frame_entries += [(n, found[k]) for n in owned if (k := " ".join(n.split()).lower()) in found]
    frame = frame_parts(facts, frame_entries) if frame_entries else None
    for t in tickets:
        if getattr(t, "backend", False):
            continue
        found = layout_of(t.body)
        for name in owned_screens(t.body, screen_names):
            entry = found.get(" ".join(name.split()).lower())
            if entry is not None and (bad := screen_problems(facts, name, entry, frame)):
                out.setdefault(name, []).extend(bad)
    return out


def open_facts_problems(
    facts: dict[str, Any] | None, tickets: list[Any], screen_names: list[str], overrides: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    """`(screen, problem)` of `facts_problems` for each screen the owner wrote no reason for."""
    reasons = {k: " ".join(v.split()) for k, v in (overrides or {}).items()}
    return [(screen, p) for screen, bad in facts_problems(facts, tickets, screen_names).items() if not reasons.get(screen) for p in bad]


def check_facts(
    facts: dict[str, Any] | None, tickets: list[Any], screen_names: list[str], overrides: dict[str, str] | None = None,
) -> None:
    """422 when a Layout leaves out a column, a tab or a side pane of the demo, or has the wrong surface. A written
    reason for the screen (`layout_overrides`) lets it pass."""
    problems = [p for _, p in open_facts_problems(facts, tickets, screen_names, overrides)]
    if problems:
        raise BadLayout(
            "The Layout does not match the demo: " + "; ".join(problems)
            + ". Fix the Layout of the ticket, or write a reason for the screen."
        )


def _no_states_message(tickets: list[Any]) -> str | None:
    bad = [t.key for t in tickets if not getattr(t, "backend", False) and not _state_lines(t.body)]
    if not bad:
        return None
    return "; ".join(f'ticket {k!r} has no state line under "## Screens and states"' for k in bad)


def _state_lines(body: str) -> list[str]:
    m = re.search(r"^## Screens and states[ \t]*$", body, re.M)
    if m is None:
        return []
    nxt = re.search(r"^## ", body[m.end():], re.M)
    section = body[m.end(): m.end() + nxt.start() if nxt else len(body)]
    return [ln for ln in section.splitlines() if ln.startswith("- ")]


def check_states(tickets: list[Any]) -> None:
    """422 unless every ticket of a UI design lists at least one state under `## Screens and states`: without one,
    `check_layout` sees no screen and passes without checking anything."""
    message = _no_states_message(tickets)
    if message:
        raise BadSplit(f"{message}. Every ticket of a design with screens lists the states it builds.")


def _match_state(states: list[str], text: str, *, prefix: bool = True) -> tuple[str | None, str]:
    """`(state, how)` for `text` among the exact `states` of one screen. `how`: `exact`, `slug`, `prefix`, `ambiguous`
    or `none`. A prefix is the real name starting with `text` (ignoring case), best when `text` is all of it up to a `:`
    or `(`; two states equally close make it ambiguous."""
    text = " ".join(text.split())
    if not text:
        return None, "none"
    if text in states:
        return text, "exact"
    for st in states:
        if shot_slug(st) == shot_slug(text):
            return st, "slug"
    if not prefix:
        return None, "none"
    low = text.lower()
    heads = [st for st in states if re.split(r"[:(]", st, maxsplit=1)[0].strip().lower() == low]
    plain = [st for st in states if st.lower().startswith(low)]
    for found in (heads, plain):
        if len(found) == 1:
            return found[0], "prefix"
        if len(found) > 1:
            return None, "ambiguous"
    return None, "none"


def _brief_screen(brief_screens: list[Any], name: str) -> Any | None:
    name = " ".join(name.split())
    for test in (lambda n: n == name, lambda n: n.lower() == name.lower(), lambda n: shot_slug(n) == shot_slug(name)):
        for s in brief_screens:
            if test(" ".join(s.name.split())):
                return s
    return None


def normalize_screens(brief_screens: list[Any], entries: list[SplitScreen]) -> tuple[list[SplitScreen], list[str]]:
    """The agent's `screens` of one ticket as the brief's real `(screen, state)` pairs, and what was repaired. Each entry
    is matched by the exact name, the same slug, a joined list (split on `,` and `;`, each part matched again) and a
    shortened name (a unique prefix). One that matches nothing is dropped; an empty state means every state of the screen."""
    out: list[SplitScreen] = []
    warnings: list[str] = []
    joined = 0

    def add(screen: str, state: str) -> None:
        if not any(o.screen == screen and o.state == state for o in out):
            out.append(SplitScreen(screen=screen, state=state))

    for e in entries:
        scr = _brief_screen(brief_screens, e.screen)
        if scr is None:
            warnings.append(f"screen {e.screen!r} is not in the brief: dropped")
            continue
        states = list(scr.states)
        text = " ".join(e.state.split())
        if not states:
            add(scr.name, "")
            continue
        if not text:
            for st in states:
                add(scr.name, st)
            continue
        state, how = _match_state(states, text)
        if state is not None:
            if how == "prefix":
                warnings.append(f"{text!r} read as {state!r}")
            add(scr.name, state)
            continue
        parts = [p.strip() for p in re.split(r"[,;]", text) if p.strip()] if how != "ambiguous" else []
        if len(parts) < 2:
            if how == "ambiguous":
                warnings.append(f"{text!r} of {scr.name!r} matches more than one state: dropped")
            else:
                warnings.append(f"state {text!r} of {scr.name!r} is not in the brief: dropped")
            continue
        n = 0
        for part in parts:
            state, how = _match_state(states, part)
            if state is None:
                warnings.append(
                    f"{part!r} of {scr.name!r} matches more than one state: dropped" if how == "ambiguous"
                    else f"state {part!r} of {scr.name!r} is not in the brief: dropped"
                )
                continue
            if how == "prefix":
                warnings.append(f"{part!r} read as {state!r}")
            add(scr.name, state)
            n += 1
        if n:
            joined += n
    if joined:
        warnings.insert(0, f"{joined} joined states split")
    return out, warnings


def assign_unowned(brief_screens: list[Any], owned: list[tuple[str, list[SplitScreen]]]) -> list[str]:
    """Give each state of the brief that no ticket lists to the ticket that owns most other states of its screen, else to
    the first ticket that owns the screen (a screen no ticket owns is left alone). `owned`: `(key, screens)`, changed in place."""
    taken = {(s.screen, s.state) for _, screens in owned for s in screens}
    added: dict[str, int] = {}
    for scr in brief_screens:
        for st in scr.states:
            if (scr.name, st) in taken:
                continue
            counts = [(sum(1 for s in screens if s.screen == scr.name), i) for i, (_, screens) in enumerate(owned)]
            counts = [(n, i) for n, i in counts if n]
            if not counts:
                continue
            _, idx = max(counts, key=lambda ni: (ni[0], -ni[1]))
            owned[idx][1].append(SplitScreen(screen=scr.name, state=st))
            added[owned[idx][0]] = added.get(owned[idx][0], 0) + 1
    return [f"{n} states had no ticket: added to {key}" if n != 1 else f"1 state had no ticket: added to {key}" for key, n in added.items()]


def _acyclic(drafts: list[SplitDraft]) -> list[SplitDraft]:
    """Drop blockers that are unknown, self, duplicated or close a cycle (the earlier edge wins)."""
    keys = [d.key for d in drafts]
    edges: dict[str, list[str]] = {k: [] for k in keys}

    def reaches(a: str, b: str) -> bool:
        seen, todo = set(), [a]
        while todo:
            x = todo.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                todo += edges[x]
        return False

    for d in drafts:
        for k in d.blocked_by:
            if k in edges and k != d.key and k not in edges[d.key] and not reaches(k, d.key):
                edges[d.key].append(k)
        d.blocked_by = edges[d.key]
    return drafts


def check_split(tickets: list[Any]) -> None:
    """422 for duplicate keys, unknown or self blockers and cycles (the editor sends what the person made)."""
    keys = [t.key for t in tickets]
    if len(set(keys)) != len(keys):
        raise BadSplit("ticket keys must be unique")
    for t in tickets:
        for k in t.blocked_by:
            if k not in keys or k == t.key:
                raise BadSplit(f"ticket {t.key!r} has a bad blocked-by link {k!r}")
    for t in tickets:
        if getattr(t, "backend", False) and (t.flows or _state_lines(t.body)):
            raise BadSplit(f"ticket {t.key!r} is a backend ticket: it lists no screen and wires no transition")
    probe = [SplitDraft(key=t.key, title="x", blocked_by=list(t.blocked_by)) for t in tickets]
    if sum(len(d.blocked_by) for d in _acyclic(probe)) != sum(len(t.blocked_by) for t in tickets):
        raise BadSplit("the blocked-by links form a cycle")


def _builds(d: Any, screen: str | None) -> bool:
    """The ticket builds `screen`: a draft lists it under its screens, a ticket of a request lists it under `## Screens and states`."""
    if not screen:
        return False
    screens = getattr(d, "screens", None)
    if screens is not None:
        return any(s.screen == screen for s in screens)
    return bool(owned_screens(getattr(d, "body", "") or "", [screen]))


def default_owners(drafts: list[SplitDraft], flows: list[Flow], named: dict[str, list[str]] | None = None) -> None:
    """Give every transition to a ticket: the one whose acceptance criterion names it (`named`: flow id → ticket keys; of
    several, the one that builds its `from` screen), else the one that builds its `from` screen, else (any screen, or one
    nobody builds) the one that builds the screen it opens, else the first UI ticket."""
    named = named or {}
    for d in drafts:
        d.flows = []
    ui = [d for d in drafts if not d.backend] or drafts
    for f in flows:
        if not ui:
            continue
        namers = [d for d in ui if d.key in named.get(f.id, [])]
        owner = (
            next((d for d in namers if _builds(d, f.from_.screen)), None)
            or (namers[0] if namers else None)
            or next((d for d in ui if _builds(d, f.from_.screen)), None)
            or next((d for d in ui if _builds(d, f.to.screen)), None)
            or ui[0]
        )
        owner.flows.append(f.id)


def _blocks(drafts: list[SplitDraft], a: str, b: str) -> bool:
    """True when ticket `a` is (transitively) blocked by ticket `b`."""
    by_key = {d.key: d for d in drafts}
    seen, todo = set(), [a]
    while todo:
        x = todo.pop()
        for k in by_key[x].blocked_by if x in by_key else []:
            if k == b:
                return True
            if k not in seen:
                seen.add(k)
                todo.append(k)
    return False


def order_by_flows(drafts: list[SplitDraft], flows: list[Flow], keep: set[str] | frozenset[str] = frozenset()) -> None:
    """Block a ticket whose screens link to another ticket's screens by that ticket, and give the second one both directions.

    Call after `default_owners`. The target ticket runs first, so its route exists when the owner of the link is built.
    Two tickets that link both ways: the one with more outgoing transitions runs second (a tie: the earlier in the list).
    Edges the split already has win; an edge that would close a cycle is dropped. A transition in `keep` (a ticket's
    criterion names it) stays where it is.
    """
    def ticket_of(screen: str) -> SplitDraft | None:
        return next((d for d in drafts if screen and any(s.screen == screen for s in d.screens)), None)

    # (from ticket, to ticket) -> transition ids, in the order of the map
    links: dict[tuple[str, str], list[str]] = {}
    for f in flows:
        a, b = ticket_of(f.from_.screen), ticket_of(f.to.screen)
        if a is not None and b is not None and a.key != b.key:
            links.setdefault((a.key, b.key), []).append(f.id)
    index = {d.key: i for i, d in enumerate(drafts)}
    by_key = {d.key: d for d in drafts}
    pairs = sorted({tuple(sorted(p, key=index.__getitem__)) for p in links}, key=lambda p: (index[p[0]], index[p[1]]))
    for first_listed, later_listed in pairs:
        out_a = len(links.get((first_listed, later_listed), []))
        out_b = len(links.get((later_listed, first_listed), []))
        # `second` waits for `first`; one direction only: the owner of the link (its `from`) is second
        if out_a and out_b:
            second, first = (later_listed, first_listed) if out_b > out_a else (first_listed, later_listed)
        elif out_a:
            second, first = first_listed, later_listed
        else:
            second, first = later_listed, first_listed
        if _blocks(drafts, first, second) or _blocks(drafts, second, first):
            pass  # already ordered (by the agent, or an earlier pair): keep it
        else:
            by_key[second].blocked_by.append(first)
    # the ticket that waits owns both directions of a pair
    for first_listed, later_listed in pairs:
        if not (links.get((first_listed, later_listed)) and links.get((later_listed, first_listed))):
            continue
        if _blocks(drafts, first_listed, later_listed):
            second = by_key[first_listed]
        elif _blocks(drafts, later_listed, first_listed):
            second = by_key[later_listed]
        else:
            continue
        moved = (set(links[(first_listed, later_listed)]) | set(links[(later_listed, first_listed)])) - set(keep)
        for d in drafts:
            if d is not second:
                d.flows = [i for i in d.flows if i not in moved]
        second.flows = [f.id for f in flows if f.id in moved or f.id in second.flows]


def render_flows(drafts: list[SplitDraft], flows: list[Flow]) -> None:
    """Put each draft's `## Flows this ticket wires` section into its body."""
    if not flows:  # a design of one screen: nothing changes
        return
    for d in drafts:
        if d.backend:
            continue
        d.body = apply_flows(d.body, [f for f in flows if f.id in d.flows])


def check_assignment(flows: list[Flow], tickets: list[Any]) -> None:
    """422 unless every transition of the map belongs to exactly one ticket; the message names each offender."""
    known = {f.id: f for f in flows}
    owners: dict[str, list[str]] = {}
    for t in tickets:
        for fid in t.flows:
            if fid not in known:
                raise BadFlows(f"ticket {t.key!r} wires an unknown transition {fid!r}: reload the split")
            owners.setdefault(fid, []).append(t.key)
    unassigned = [flow_title(f) for f in flows if f.id not in owners]
    twice = [f"{flow_title(known[fid])} ({', '.join(keys)})" for fid, keys in owners.items() if len(keys) > 1]
    problems = []
    if unassigned:
        problems.append("no ticket wires " + "; ".join(unassigned))
    if twice:
        problems.append("more than one ticket wires " + "; ".join(twice))
    if problems:
        raise BadFlows("Every transition between screens belongs to exactly one ticket: " + ". ".join(problems) + ".")


def check_requirements(reqs: list[Requirement], tickets: list[Any]) -> None:
    """422 unless every requirement belongs to exactly one ticket; the message names each offender."""
    known = {r.id: r for r in reqs}
    owners: dict[str, list[str]] = {}
    for t in tickets:
        for rid in t.requirements:
            if rid not in known:
                raise BadRequirements(f"ticket {t.key!r} owns an unknown requirement {rid!r}: reload the split")
            owners.setdefault(rid, []).append(t.key)

    def name(r: Requirement) -> str:
        return f"[{r.id}] {clip(r.text, 80)}"

    for rid, keys in owners.items():
        if known[rid].split_check:
            raise BadRequirements(
                f"error: ticket {keys[0]!r} owns {name(known[rid])}, which is about the split itself. "
                f"next: give [{rid}] to no ticket: Finish checks it."
            )
    unassigned = [name(r) for r in reqs if r.id not in owners and not r.split_check]
    twice = [f"{name(known[rid])} ({', '.join(keys)})" for rid, keys in owners.items() if len(keys) > 1]
    problems = []
    if unassigned:
        problems.append("no ticket owns " + "; ".join(unassigned))
    if twice:
        problems.append("more than one ticket owns " + "; ".join(twice))
    if problems:
        raise BadRequirements("Every requirement belongs to exactly one ticket: " + ". ".join(problems) + ".")


def _owned_by_ticket(reqs: list[Requirement], tickets: list[Any]) -> dict[str, list[Requirement]]:
    known = {r.id: r for r in reqs}
    return {t.key: [known[i] for i in t.requirements if i in known] for t in tickets}


def _norm_names(names: list[str]) -> set[str]:
    return {" ".join(n.split()).lower() for n in names}


def excluding_line(t: Any, r: Requirement, screen_names: list[str], common: frozenset[str] | set[str] = frozenset()) -> str | None:
    """The line of the ticket's `## Out of scope` that excludes requirement `r`. None when none does, and when the screen
    the requirement is about is one the ticket builds (an Out of scope line then names what lies beside that screen)."""
    screen = req_screen(r)
    if screen and " ".join(screen.split()).lower() in _norm_names(owned_screens(t.body, screen_names)):
        return None
    return next((ln for ln in out_of_scope_lines(t.body) if overlap(r.text, ln, common)), None)


def scope_conflicts(
    reqs: list[Requirement], tickets: list[Any], screen_names: list[str], common: frozenset[str] | set[str] = frozenset(),
) -> list[tuple[Any, Requirement, str]]:
    """`(ticket, requirement, the Out of scope line)` for each requirement a ticket owns although its own scope excludes it."""
    owned = _owned_by_ticket(reqs, tickets)
    return [
        (t, r, line) for t in tickets for r in owned[t.key]
        if (line := excluding_line(t, r, screen_names, common)) is not None
    ]


def scope_message(t: Any, r: Requirement, line: str) -> str:
    return (
        f"error: ticket {t.key!r} owns [{r.id}] {clip(r.text, 80)!r} but its Out of scope says {clip(line, 120)!r}. "
        f"next: give [{r.id}] to the ticket whose scope covers it."
    )


def scope_problems(
    reqs: list[Requirement], tickets: list[Any], screen_names: list[str] | None = None,
    common: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """One `error: ... next: ...` line per requirement a ticket owns although its own `## Out of scope` excludes it."""
    return [scope_message(*x) for x in scope_conflicts(reqs, tickets, screen_names or [], common)]


def criteria_conflicts(reqs: list[Requirement], tickets: list[Any]) -> list[tuple[Any, str, str, str]]:
    """`(ticket, criterion, requirement id, owner key)` for each acceptance criterion that names a requirement another
    ticket owns and whose owner does not name it too (when it does, the criterion is a reference, not a conflict)."""
    owner = {rid: t.key for t in tickets for rid in t.requirements}
    named = named_requirements(tickets, _criteria)
    out: list[tuple[Any, str, str, str]] = []
    for t in tickets:
        for crit in _criteria(t.body):
            if "mifal:requirements-met" in crit:
                continue
            for rid in dict.fromkeys(re.findall(r"\[(R\d+)\]", crit)):
                other = owner.get(rid)
                if other is not None and other != t.key and other not in named.get(rid, []):
                    out.append((t, crit, rid, other))
    return out


def repair_criteria(reqs: list[Requirement], drafts: list[Any]) -> list[str]:
    """#1503: mifal's own draft named a requirement of another ticket in a criterion. Replace the reference by the
    requirement's words (one line, uncut) in that criterion, so the person never sees the conflict. Only the draft is
    repaired: what the person sends is checked as before. Returns one note per replaced reference."""
    text = {r.id: " ".join(r.text.split()) for r in reqs}
    notes: list[str] = []
    now: dict[tuple[str, str], str] = {}  # (ticket, criterion as drafted) -> the criterion after the replacements so far
    for t, crit, rid, other in criteria_conflicts(reqs, drafts):
        cur = now.get((t.key, crit), crit)
        if rid not in text or f"- {cur}" not in t.body:
            continue
        words = "“" + re.sub(r"\[(R\d+)\]", r"\1", text[rid]) + "”"
        now[(t.key, crit)] = new = cur.replace(f"[{rid}]", words)
        t.body = t.body.replace(f"- {cur}", f"- {new}", 1)
        notes.append(f"{t.key}: a criterion named [{rid}] of {other}: replaced by the requirement's words")
    return notes


def criteria_message(t: Any, crit: str, rid: str, other: str) -> str:
    return (
        f"error: ticket {t.key!r} criterion {clip(crit, 100)!r} names [{rid}], owned by ticket {other!r}. "
        f"next: give [{rid}] to this ticket too (say why in the criterion), or drop it from the criterion."
    )


def criteria_problems(reqs: list[Requirement], tickets: list[Any]) -> list[str]:
    """One `error: ... next: ...` line per acceptance criterion that names a requirement another ticket owns (and whose
    owner does not name it too)."""
    return [criteria_message(*x) for x in criteria_conflicts(reqs, tickets)]


def check_scope(
    reqs: list[Requirement], tickets: list[Any], screen_names: list[str] | None = None,
    common: frozenset[str] | set[str] = frozenset(),
) -> None:
    """422 when a ticket owns a requirement its own Out of scope excludes."""
    problems = scope_problems(reqs, tickets, screen_names, common)
    if problems:
        more = f" (and {len(problems) - 3} more)" if len(problems) > 3 else ""
        raise OutOfScopeOwned(" | ".join(problems[:3]) + more)


def check_criteria_refs(reqs: list[Requirement], tickets: list[Any]) -> None:
    """422 when a criterion names a requirement another ticket owns."""
    problems = criteria_problems(reqs, tickets)
    if problems:
        more = f" (and {len(problems) - 3} more)" if len(problems) > 3 else ""
        raise OutOfScopeOwned(" | ".join(problems[:3]) + more)


def _fid(r: Requirement) -> str:
    return r.source.removeprefix("flow ").strip()


def _pick_namer(pool: list[Any], r: Requirement) -> Any | None:
    """The one ticket of `pool` (tickets whose criteria name `r`) that should own it: the only one, or the only one that
    builds its screen. None when it is not clear."""
    if len(pool) == 1:
        return pool[0]
    builders = [d for d in pool if _builds(d, req_screen(r))]
    return builders[0] if len(builders) == 1 else None


def suggest_owner(
    r: Requirement, tickets: list[Any], screen_names: list[str], common: frozenset[str] | set[str] = frozenset(),
    among: list[Any] | None = None,
) -> str:
    """The key of the ticket that should own `r`, where there is one clear answer: the ticket whose criterion names it, else
    the one that builds its screen; never one whose Out of scope excludes it. Empty otherwise."""
    pool = among if among is not None else tickets
    named = named_requirements(tickets, _criteria).get(r.id, [])
    for group in ([d for d in pool if d.key in named], [d for d in pool if _builds(d, req_screen(r))]):
        group = [d for d in group if excluding_line(d, r, screen_names, common) is None]
        if len(group) == 1:
            return str(group[0].key)
        if len(group) > 1:
            picked = _pick_namer(group, r)
            if picked is not None:
                return str(picked.key)
    return ""


def repair_owners(
    reqs: list[Requirement], drafts: list[SplitDraft], screen_names: list[str], common: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """Apply mifal's own `next:` advice where there is one clear answer (one pass), so the checks report only what is left:
    a requirement whose owner does not name it while one other ticket's criterion does goes there (unless the owner builds its
    screen); a requirement its owner's Out of scope excludes goes to its only candidate (the ticket that names it, else the one
    that builds its screen, else the only ticket whose scope does not exclude it). A flow requirement takes its transition
    along. Returns the notes of what moved."""
    by_key = {d.key: d for d in drafts}
    named = named_requirements(drafts, _criteria)
    moved_by_criteria = moved_by_scope = 0

    def owner_of(rid: str) -> SplitDraft | None:
        return next((d for d in drafts if rid in d.requirements), None)

    def move(r: Requirement, src: SplitDraft, dst: SplitDraft) -> None:
        src.requirements.remove(r.id)
        dst.requirements.append(r.id)
        if r.kind == "flow":
            fid = _fid(r)
            if fid in src.flows:
                src.flows.remove(fid)
            if fid not in dst.flows:
                dst.flows.append(fid)

    for r in reqs:
        o = owner_of(r.id)
        if r.split_check or o is None:
            continue
        others = [by_key[k] for k in named.get(r.id, []) if k in by_key and k != o.key]
        if others and o.key not in named.get(r.id, []) and not _builds(o, req_screen(r)):
            dst = _pick_namer(others, r)
            if dst is not None:
                move(r, o, dst)
                o = dst
                moved_by_criteria += 1
        if excluding_line(o, r, screen_names, common) is not None:
            candidates: Any = None
            for group in (
                [d for d in drafts if d.key in named.get(r.id, [])],
                [d for d in drafts if _builds(d, req_screen(r))],
                [d for d in drafts if not (d.backend and req_screen(r))],
            ):
                ok = [d for d in group if d is not o and excluding_line(d, r, screen_names, common) is None]
                if len(ok) == 1:
                    candidates = ok[0]
                    break
            if candidates is not None:
                move(r, o, candidates)
                moved_by_scope += 1
    notes: list[str] = []
    if moved_by_criteria:
        notes.append(f"{moved_by_criteria} requirement{'s' if moved_by_criteria != 1 else ''} given to the ticket whose criterion names it")
    if moved_by_scope:
        notes.append(f"{moved_by_scope} requirement{'s' if moved_by_scope != 1 else ''} moved out of a ticket whose Out of scope excludes it")
    return notes


CARRY_INTRO = "Not decided in the design review: address them in the implementation, or raise them in review."
_CARRY_MARK = re.compile(r"\s*<!-- mifal:carry ([0-9a-f]{8}) -->\s*$")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _carry_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]  # noqa: S324 - a tag, not a secret


def carry_item(finding: str, *, address: bool = False) -> str:
    """The text of a line mifal writes for a carried finding, marked (`<!-- mifal:carry <hash of the text> -->`) so a later
    run removes its own lines and nothing the owner wrote. A line the owner edited no longer matches its hash and stays."""
    text = _one_line(finding)
    return f"{'Address: ' if address else ''}{text} <!-- mifal:carry {_carry_hash(text)} -->"


def _is_mine(line: str, current: set[str], in_section: bool) -> bool:
    """Whether mifal wrote `line`: it carries its mark and the hash of its text, or (an older body, no mark) it equals the
    line of a finding that is carried now."""
    m = _CARRY_MARK.search(line)
    if m is not None:
        text = line[: m.start()].strip().removeprefix("- ").removeprefix("Address: ").strip()
        return _carry_hash(text) == m.group(1)
    stripped = line.strip()
    return any(stripped == f"- Address: {f}" or (in_section and stripped == f"- {f}") for f in current)


def apply_carry(body: str, mine: list[str], current: tuple[str, ...] | list[str] = ()) -> str:
    """The body with the carried findings in `mine` and no others: an `Address:` criterion each and the section `## Carry
    into implementation`. mifal's own lines of an earlier call (marked, or equal to a finding in `current`, all that are
    carried now) are replaced, so the result is the same however often it runs. A line the owner wrote, in the criteria or in
    the section, stays."""
    mine = [_one_line(c) for c in dict.fromkeys(mine) if c.strip()]
    now = {_one_line(c) for c in current} | set(mine)
    lines = body.split("\n")
    head = next((i for i, ln in enumerate(lines) if ln.rstrip() == CARRY_HEADING), None)
    end = head
    if head is not None:
        end = next((i for i in range(head + 1, len(lines)) if lines[i].startswith("## ") or lines[i].startswith("<!-- mifal:")), len(lines))
    removed = False
    kept: list[str] = []
    owner_section: list[str] = []
    for i, ln in enumerate(lines):
        inside = head is not None and end is not None and head < i < end
        if head is not None and i == head:
            continue
        if _is_mine(ln, now, inside) or (inside and ln.strip() == CARRY_INTRO):
            removed = True
            continue
        if inside:
            owner_section.append(ln)
        else:
            kept.append(ln)
    if not mine and not removed:
        return body
    while owner_section and not owner_section[0].strip():
        owner_section.pop(0)
    while owner_section and not owner_section[-1].strip():
        owner_section.pop()
    text = "\n".join(kept).rstrip() + "\n"
    for c in mine:
        text = add_acceptance(text, f"- {carry_item(c, address=True)}")
    section: list[str] = []
    if mine or owner_section:
        section = [CARRY_HEADING, ""]
        if mine:
            section += [CARRY_INTRO, "", *[f"- {carry_item(c)}" for c in mine]]
            if owner_section:
                section.append("")
        section += owner_section
        section.append("")
    if not section:
        return text
    marker = re.search(r"^<!-- mifal:(?:requirements|decisions|not-checked)\b", text, re.M)
    if marker is None:
        return text.rstrip() + "\n\n" + "\n".join(section).rstrip() + "\n"
    return text[: marker.start()] + "\n".join(section) + "\n" + text[marker.start():]


def flow_blockers(flows: list[Flow], tickets: list[Any], screen_names: list[str]) -> list[SplitBlocker]:
    """One blocker per transition that no ticket, or more than one ticket, wires (`check_assignment`, one by one)."""
    known = {f.id: f for f in flows}
    owners: dict[str, list[Any]] = {}
    out: list[SplitBlocker] = []
    for t in tickets:
        for fid in t.flows:
            if fid not in known:
                out.append(SplitBlocker(
                    kind="flow", ticket=t.key, flow=fid, message=f"ticket {t.key!r} wires an unknown transition {fid!r}: reload the split",
                ))
                continue
            owners.setdefault(fid, []).append(t)
    ui = [t for t in tickets if not getattr(t, "backend", False)] or list(tickets)
    for f in flows:
        mine = owners.get(f.id, [])
        if not mine:
            pool = [t for t in ui if _builds(t, f.from_.screen)] or [t for t in ui if _builds(t, f.to.screen)] or ui[:1]
            out.append(SplitBlocker(
                kind="flow", flow=f.id, suggest=pool[0].key if pool else "", message=f"no ticket wires {flow_title(f)}",
            ))
        elif len(mine) > 1:
            keep = next((t for t in mine if _builds(t, f.from_.screen)), mine[0])
            out.append(SplitBlocker(
                kind="flow", flow=f.id, suggest=keep.key,
                message=f"more than one ticket wires {flow_title(f)} ({', '.join(t.key for t in mine)})",
            ))
    return out


def requirement_blockers(
    reqs: list[Requirement], tickets: list[Any], screen_names: list[str], common: frozenset[str] | set[str] = frozenset(),
) -> list[SplitBlocker]:
    """One blocker per requirement that no ticket, or more than one ticket, owns, that a ticket owns without being able to
    (an unknown id, or one about the split itself): `check_requirements`, one by one. `suggest` is the one clear owner."""
    known = {r.id: r for r in reqs}
    owners: dict[str, list[Any]] = {}
    out: list[SplitBlocker] = []
    for t in tickets:
        for rid in t.requirements:
            if rid not in known:
                out.append(SplitBlocker(
                    kind="owner", ticket=t.key, requirement=rid, message=f"ticket {t.key!r} owns an unknown requirement {rid!r}: reload the split",
                ))
                continue
            owners.setdefault(rid, []).append(t)

    def name(r: Requirement) -> str:
        return f"[{r.id}] {clip(r.text, 80)}"

    for r in reqs:
        mine = owners.get(r.id, [])
        if r.split_check:
            if mine:
                out.append(SplitBlocker(
                    kind="owner", ticket=mine[0].key, requirement=r.id,
                    message=f"ticket {mine[0].key!r} owns {name(r)}, which is about the split itself: give [{r.id}] to no ticket, Finish checks it",
                ))
        elif not mine:
            out.append(SplitBlocker(
                kind="owner", requirement=r.id, suggest=suggest_owner(r, tickets, screen_names, common), message=f"no ticket owns {name(r)}",
            ))
        elif len(mine) > 1:
            out.append(SplitBlocker(
                kind="owner", requirement=r.id, suggest=suggest_owner(r, tickets, screen_names, common, among=mine) or mine[0].key,
                message=f"more than one ticket owns {name(r)} ({', '.join(t.key for t in mine)})",
            ))
    return out


def scope_blockers(
    reqs: list[Requirement], tickets: list[Any], screen_names: list[str], common: frozenset[str] | set[str] = frozenset(),
) -> list[SplitBlocker]:
    return [
        SplitBlocker(
            kind="scope", ticket=t.key, requirement=r.id, message=scope_message(t, r, line),
            suggest=suggest_owner(r, [x for x in tickets if x is not t], screen_names, common),
        ) for t, r, line in scope_conflicts(reqs, tickets, screen_names, common)
    ]


def criteria_blockers(reqs: list[Requirement], tickets: list[Any]) -> list[SplitBlocker]:
    return [
        SplitBlocker(
            kind="criteria", ticket=t.key, requirement=rid, criterion=crit, suggest=t.key,
            message=criteria_message(t, crit, rid, other),
        ) for t, crit, rid, other in criteria_conflicts(reqs, tickets)
    ]


def state_blockers(tickets: list[Any]) -> list[SplitBlocker]:
    return [
        SplitBlocker(kind="state", ticket=t.key, message=f'ticket {t.key!r} has no state line under "## Screens and states"')
        for t in tickets if not getattr(t, "backend", False) and not _state_lines(t.body)
    ]


def split_checked_lines(reqs: list[Requirement], tickets: list[Any]) -> list[str]:
    """For each requirement about the split itself, a line that says it holds: the split passed `check_split` (the
    keys are unique, the blockers known, no cycle), and the build order is the one the blockers give."""
    mine = [r for r in reqs if r.split_check]
    if not mine:
        return []
    order = ", ".join(split_order(tickets))
    return [
        f"- [{r.id}] {' '.join(r.text.split())} — holds: {len(tickets)} ticket{'s' if len(tickets) != 1 else ''}, built in order {order}"
        for r in mine
    ]


#: what mifal repaired in the agent's screens: a note, not something to check
_REPAIRED = re.compile(r"\d+ joined states split$|^\d+ states? had no ticket: added to |\bread as '")


def _split_notes(lines: list[str]) -> tuple[list[str], list[str]]:
    """`(warnings, notes)` of the lines `_drafts_from` collected: a repair of the screens is a note."""
    return [ln for ln in lines if not _REPAIRED.search(ln)], [ln for ln in lines if _REPAIRED.search(ln)]


def _one_line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit]


class DesignFinisher:
    """Companion of `DesignBuilder` / `DesignReview` for the last step of a design."""

    def __init__(
        self, reviewer: DesignReview, *, git: Any = None, workflows: list[str] | None = None,
        default_workflow: str | None = None, no_spec_review: list[str] | None = None,
    ) -> None:
        self.rv = reviewer
        self.b = reviewer.b
        self.studio = reviewer.studio
        self.git = git
        self.workflows = workflows or []
        self.default_workflow = default_workflow
        self.no_spec_review = no_spec_review or []

    # -- context -------------------------------------------------------------------------------------

    def _accepted_fingerprints(self, design: Path, option: str, version: str | None, given: str | None) -> set[str] | None:
        """The fingerprints a Finish may start from: the one of the list on screen (else the saved list's), and the one Finish's
        own settle wrote. None when nothing is known to compare (a list from before fingerprints) or once the docs PR or a
        ticket exists (a retry goes on with what the person saw)."""
        done = ds.read_json(design / FINISH_JSON, {})
        done = done if isinstance(done, dict) else {}
        if done.get("pr") or done.get("created"):
            return None
        expected = given
        if not expected:
            saved = ds.read_json(design / SPLIT_JSON, {})
            if isinstance(saved, dict) and saved.get("option") == option and saved.get("version") == version:
                expected = str(saved.get("fingerprint") or "") or None
        if not expected:
            return None
        return {expected, *([str(done["fingerprint"])] if done.get("fingerprint") else [])}

    def _ctx(
        self, number: int, option: str, version: str | None, *, gate: bool, fingerprint: str | None = None, guide: bool = True,
    ) -> _Ctx:
        record = self.b._sweep(self.b._record(number))
        _parked_step(record)
        design = self.b._design(record)
        meta = self.studio._meta(design)
        brief_md = self.b._brief_text(design)
        if not meta.get("approved") or not brief_md.strip():
            raise BriefNotApproved("approve the brief first")
        brief = parse_brief_markdown(brief_md)
        has_ui = bool(meta.get("has_ui", brief.has_ui))
        c = _Ctx(record, design, brief_md, brief, has_ui, option, None, number)
        c.ref = f"{number}-{slugify(brief.title)}"
        c.path = f"docs/design/{c.ref}/"
        if has_ui:
            self.b._check_option(option)
            versions = self.b._versions(design, option)
            if not versions:
                raise GateBlocked("Nothing is built yet.")
            c.version = versions[-1]
            if version is not None and version != c.version:
                raise NotLatest(f"the latest version is {c.version}: finish from that one")
            if gate:
                g = self.rv.finish_gate(number, option)
                if not g.can_finish:
                    raise GateBlocked(" ".join(g.blockers) or "The design is not ready to finish.")
                accepted = self._accepted_fingerprints(design, option, c.version, fingerprint)
                before = design_fingerprint(design, option, c.brief_md)
                if accepted is not None and before not in accepted:
                    raise StaleSplit("The design changed after this list was made. next: make the list again.")
                self.rv.settle_for_finish(number, option)  # the undecided non-blocking findings are carried
                c.brief_md = self.b._brief_text(design)
                after = design_fingerprint(design, option, c.brief_md)
                if accepted is not None and after != before:  # Finish's own settle changed them: a retry accepts the new one
                    self._restamp(design, after)
            index = read_index(design, option, c.version)
            if index.get("status") == "ok":
                c.shots = [s for s in index.get("shots", []) if isinstance(s, dict) and s.get("reached", True)]
            c.overrides = self.rv.shot_overrides(design, option)
            c.assumptions = das.open_items(design, option)
            self._use_approved_shots(c)
            if not gate:  # a proposal reads what Finish would carry: the brief's items and the undecided ones
                extra = self.rv.carry_lines(number, option)
            else:
                extra = []
        else:
            extra = []
        c.fingerprint = design_fingerprint(design, option, c.brief_md, has_ui)
        if not gate and guide:  # the design issue's own list of build tickets guides the proposal
            try:
                c.issue_split = finish_section(self.studio._issue_body(number))
            except Exception:  # noqa: BLE001 - the proposal works without it
                log.warning("design split: the issue body could not be read", exc_info=True)
        c.carry = [*dict.fromkeys([*section_items(c.brief_md, CARRY_HEADING), *extra])]
        if gate and not has_ui:  # no settle step here: the list is as old as the brief it was made from
            accepted = self._accepted_fingerprints(design, option, None, fingerprint)
            if accepted is not None and c.fingerprint not in accepted:
                raise StaleSplit("The design changed after this list was made. next: make the list again.")
        if gate and not has_ui and unanswered(c.brief_md):
            n = len(unanswered(c.brief_md))
            raise GateBlocked(f"{n} open question{' is' if n == 1 else 's are'} unanswered: answer each, or set it to \"Coder decides\" (with no screens there is no designer).")
        if gate and not has_ui and (surface := coder_decides_surface(c.brief_md)):
            raise GateBlocked(
                "The surface (a modal or a full window) is a design decision, not the coder's: choose one for "
                + "; ".join(f"“{q}”" for q in surface) + "."
            )
        return c

    @staticmethod
    def _restamp(design: Path, fingerprint: str) -> None:
        """Write the fingerprint of the design after Finish's own settle into `finish.json` (a retry accepts it) and `split.json`."""
        try:
            done = ds.read_json(design / FINISH_JSON, {})
            done = done if isinstance(done, dict) else {}
            done["fingerprint"] = fingerprint
            ds.write_json(design / FINISH_JSON, done)
            saved = ds.read_json(design / SPLIT_JSON, {})
            if isinstance(saved, dict) and saved:
                saved["fingerprint"] = fingerprint
                ds.write_json(design / SPLIT_JSON, saved)
        except OSError as exc:
            log.warning("design finish: could not save the fingerprint: %s", exc)

    def _use_approved_shots(self, c: _Ctx) -> None:
        """The tickets show each approved screen as it was approved (its approved version's shots), not as the latest
        version happens to look (#612)."""
        for screen, base, mine in dd.approved_parts(c.design, c.option):
            c.shots = [s for s in c.shots if s.get("screen") != screen] + mine
            for s in mine:
                key = ds.shot_key(str(s["viewport"]), str(s["theme"]), str(s["file"]))
                if (base / key).is_file():
                    c.approved_shots[key] = base / key

    def _saved_flows(self, c: _Ctx) -> None:
        """The flow map and facts the version already has on disk (else the flows of the saved list), never starting a walk:
        the check of the dialog runs after every edit and must not open a browser."""
        assert c.version
        if len(c.brief.screens) >= 2:
            c.flows = flows_of(read_flows(c.design, c.option, c.version))
            if not c.flows:  # nothing cached: the list on screen was made from some, and has them
                saved = ds.read_json(c.design / SPLIT_JSON, {})
                if isinstance(saved, dict) and saved.get("option") == c.option and saved.get("version") == c.version:
                    try:
                        c.flows = SplitProposal.model_validate(saved).flows
                        c.flows_note = str(saved.get("flows_note") or "")
                    except ValueError:
                        log.warning("design split: the saved list has bad flows")
        c.facts = read_facts(c.design, c.option, c.version)

    async def _load_flows(self, c: _Ctx, *, walk: bool = True) -> None:
        """The flow map of the version (cached): none for a design without UI or of one screen. `walk=False` reads only what is
        saved."""
        if c.has_ui and c.version:
            if walk:
                c.flows, c.flows_note = await extract(c.design, c.option, c.version, c.brief)
                c.facts = await load_facts(c.design, c.option, c.version, c.brief)
            else:
                self._saved_flows(c)
        c.requirements = build_requirements(c.brief, c.flows, c.carry)
        c.base_requirements = list(c.requirements)
        c.carry_rids = {}
        for r in c.requirements:
            if r.kind == "carry" and (m := re.search(r"#(\d+)$", r.source)):
                c.carry_rids[int(m.group(1))] = r.id

    def _render_spec(self, c: _Ctx, drafts: list[Any]) -> None:
        """Put each draft's `## Requirements` block (and the answers that concern it) into its body."""
        c.req_owner = {rid: d.key for d in drafts for rid in d.requirements}
        if not drafts:
            return
        by_id = {r.id: r for r in c.requirements}
        owners = {d.key: list(d.requirements) for d in drafts}
        decisions = decisions_by_ticket(c.brief_md, c.brief.open_questions, c.requirements, owners, drafts[0].key)
        for d in drafts:
            d.body = apply_requirements(d.body, [by_id[i] for i in d.requirements if i in by_id], decisions.get(d.key))

    # -- the files of the docs PR ----------------------------------------------------------------------

    def _readme(self, c: _Ctx) -> str:
        out = [f"# {c.brief.title}", "", f"Design of #{c.number}.", ""]
        if c.has_ui and (picked := self._picked_line(c)):  # #1303: what the owner picked, word for word
            out += [f"Picked option: {picked}", ""]
        if c.has_ui and c.version:
            out += [f"- Demo: option `{c.option}`, version `{c.version}` (`demo/index.html`; open it in a browser)."]
            reviews = self.rv._reviews(c.design, c.option, c.version, c.record)
            done = [r for r in reviews if r.get("status") == "done"]
            for who, text in (done[-1].get("summaries", {}) if done else {}).items():
                out.append(f"- {who.upper()} review: {_one_line(str(text), 400)}")
            out += ["- Screenshots: `screenshots/` (WebP; `index.json` lists them)."]
            if c.dark_left_out:
                out += [f"- Dark screenshots are not in the PR: the design was too big ({c.dark_mb} MB)."]
            if c.flows:
                out += [f"- Flow map: `flows.json` ({len(c.flows)} transitions between the screens, each wired by one ticket)."]
        if c.requirements:
            out += [f"- Spec: `spec.json` ({len(c.requirements)} requirements `R1`…, each owned by one ticket, except those about the split itself: Finish checks them)."]
        out += [
            "- Brief: `brief.md`.", "",
            f"Tickets made from this design start with `<!-- mifal:design {c.ref} -->`: the dev reviewers check the "
            "result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.",
            "",
        ]
        return "\n".join(out)

    def collect(self, c: _Ctx, encode: bool = True) -> list[tuple[str, Path | bytes]]:
        """(path relative to the design folder, source) of everything the docs PR adds. Only plain files inside the
        version folders: symlinks and anything outside are left out. The screenshots are WebP (#1135); when the PR is
        over the limit the dark ones are left out. `encode=False` returns the names with empty bytes (no encoding)."""
        limit = MAX_DOCS_BYTES
        files: list[tuple[str, Path | bytes]] = [("brief.md", c.brief_md.encode())]
        shots: dict[str, Path] = {}
        if c.has_ui and c.version:
            vdir = self.b._version_dir(c.design, c.option, c.version)
            files += [(f"demo/{rel}", p) for rel, p in dd.plain_files(vdir).items()]
            shots = dd.shot_sources(c.design, c.option, c.version)
            index = read_index(c.design, c.option, c.version)
            if index.get("status") != "ok":  # nothing known about the shots: the version's own index.json goes as it is
                sdir = ds.shots_dir(c.design, c.option, c.version)
                raw = None if sdir is None else dd.plain_files(sdir).get("index.json")
                if raw is not None:
                    files.append(("screenshots/index.json", raw))
            if c.flows:
                files.append((FLOWS_JSON, dump_flows(c.flows)))
            if c.facts:
                files.append((LAYOUT_JSON, (json.dumps(c.facts, indent=1, sort_keys=True) + "\n").encode()))
        if c.requirements:
            files.append((SPEC_JSON, dump_spec(c.requirements, c.req_owner)))
        c.dark_left_out = False
        enc: dict[str, bytes] = {}  # each screenshot is encoded once, here
        if shots and encode:
            for key, path in shots.items():
                if path.suffix.lower() in dd.IMAGE_SUFFIXES:
                    try:
                        enc[key] = dd.encode_webp(path)
                    except (OSError, ValueError, Image.DecompressionBombError) as exc:
                        raise DesignError(f"could not convert the screenshot {key} to WebP: {exc}") from exc

        def assemble(drop_dark: bool) -> tuple[list[tuple[str, Path | bytes]], int]:
            c.dark_left_out = drop_dark
            out = list(files)
            for key, path in sorted(shots.items()):
                if drop_dark and dd.is_dark(key):
                    continue
                if not encode:
                    out.append((f"screenshots/{dd.webp_name(key)}", b""))
                elif key in enc:
                    out.append((f"screenshots/{dd.webp_name(key)}", enc[key]))
                else:
                    out.append((f"screenshots/{key}", path))
            if shots and read_index(c.design, c.option, c.version).get("status") == "ok":
                idx = {k: v for k, v in read_index(c.design, c.option, c.version).items() if k != "shots"}
                listed = [s for s in c.docs_shots if not (drop_dark and s.get("theme") == "dark")]
                out.append(("screenshots/index.json", json.dumps({**idx, "status": "ok", "shots": listed}, indent=1).encode()))
            out.insert(0, ("README.md", self._readme(c).encode()))
            return out, sum(len(x) if isinstance(x, bytes) else x.stat().st_size for _, x in out)

        out, total = assemble(False)
        if encode and total > limit and any(dd.is_dark(k) for k in shots):
            c.dark_mb = dd.mb(total)
            out, total = assemble(True)
            if total > limit:
                raise TooLarge(
                    f"the design files are {dd.mb(total)} MB: over the {limit // (1024 * 1024)} MB limit "
                    "even without the dark screenshots: split the design"
                )
        if encode and total > limit:
            raise TooLarge(f"the design files are {dd.mb(total)} MB: over the {limit // (1024 * 1024)} MB limit")
        return out

    def _docs_blocking(self, c: _Ctx, files: list[tuple[str, Path | bytes]], base: str, branch: str) -> None:
        """Write the files into the run's worktree, commit and push (blocking: run it in a thread)."""
        git = self.git
        if git is None:
            raise GitFailed("git is not available")
        wt = self.studio.paths.worktree(c.record.ticket)
        try:
            try:
                git.fetch(base)
            except Exception as exc:  # noqa: BLE001 - a stale base is fine for a docs-only branch
                log.info("design finish: could not fetch %s: %s", base, exc)
            git.ensure_worktree(wt, branch, f"origin/{base}")
            target = wt / c.path
            if target.exists():
                shutil.rmtree(target)
            for rel, src in files:
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(src, bytes):
                    dest.write_bytes(src)
                else:
                    shutil.copyfile(src, dest)
            git.commit_all(wt, branch_commit_message(c.number, c.brief.title, f"Design {c.ref}"))
            git.push(wt, branch, True)
        except (GitError, OSError) as exc:
            raise GitFailed(f"could not push the docs branch: {exc}") from exc

    async def docs_pr(self, c: _Ctx) -> tuple[FinishPr, str]:
        """Open the docs PR; returns it and the branch it targets."""
        gh = self.studio.github
        if gh is None:
            raise GithubFailed("GitHub is not configured for this repo")
        files = await asyncio.to_thread(self.collect, c)
        branch = c.record.branch or issue_branch(c.number)
        try:
            base = gh.repo().default_branch
        except GitHubError as exc:
            raise GithubFailed(f"could not read the repo: {exc}") from exc
        await asyncio.to_thread(self._docs_blocking, c, files, base, branch)
        body = "\n".join([
            f"Closes #{c.number}", "", f"Design of #{c.number}: `{c.path}` (docs only, no code).", "",
            *[f"- `{c.path}{rel}`" for rel, _ in files[:60]], *(["- …"] if len(files) > 60 else []),
        ])
        try:
            existing = await asyncio.to_thread(gh.find_pr, branch)
            if existing is not None and existing.state == "open":
                return FinishPr(number=existing.number, url=existing.url), base
            pr = await asyncio.to_thread(gh.create_pr, branch, base, f"Design: {c.brief.title} (#{c.number})", body)
        except GitHubError as exc:
            raise GithubFailed(f"GitHub refused the docs PR: {exc}") from exc
        return FinishPr(number=pr.number, url=pr.url), base

    # -- the split proposal --------------------------------------------------------------------------

    def _fallback(self, c: _Ctx) -> list[SplitDraft]:
        screens = [SplitScreen(screen=s.name, state=st) for s in c.brief.screens for st in (s.states or [""])]
        body = ticket_body(
            goal="; ".join(c.brief.goals) or c.brief.title, acceptance=[*c.brief.goals, *c.brief.constraints],
            screens=screens, out_of_scope=c.brief.out_of_scope, decided=decided_lines(c.brief_md),
            design_path=c.path, shots=c.docs_shots, has_ui=c.has_ui, carry=c.carry,
            overrides=c.overrides, brief_has_states=any(s.states for s in c.brief.screens),
            picked=self._picked_line(c), look=self._look_line(c),
        )
        return [SplitDraft(
            key="t1", title=c.brief.title[:200] or f"Design #{c.number}", body=body, screens=screens,
            workflow=self.default_workflow,
        )]

    def _shot_lines(self, c: _Ctx) -> list[str]:
        """One desktop and one 360 shot (light) per screen: the files the split job can open."""
        by: dict[str, dict[str, str]] = {}
        for sh in c.docs_shots:
            if sh.get("theme") == "light":
                by.setdefault(str(sh.get("screen", "")), {}).setdefault(
                    str(sh.get("viewport")), f"screenshots/{sh.get('viewport')}-light/{sh.get('file')}"
                )
        return [f"- {name}: " + ", ".join(f"{vp} {path}" for vp, path in files.items()) for name, files in by.items()]

    @staticmethod
    def _issue_split_lines(c: _Ctx) -> list[str]:
        if not c.issue_split.strip():
            return []
        return [
            "## The design issue's own split (guidance)", "", c.issue_split.strip(), "",
            "Follow this list, one ticket per item, unless the screens say otherwise. Mark an item without a screen "
            "`backend`. If you differ (merge, split, drop or add an item), say so in `notes`, one line each.", "",
        ]

    def _option_info(self, c: _Ctx) -> tuple[str, str]:
        """(name, direction) of the picked option from the plan; empty when the plan does not hold it."""
        try:
            info = _planned(self.b._plan(c.design), c.option)
        except Exception as exc:  # noqa: BLE001 - a missing plan never blocks the split
            log.warning("design option plan unreadable: %s", exc)
            return "", ""
        if info is None:
            return "", ""
        return str(info[1].get("name") or ""), str(info[1].get("direction") or "")

    def _picked_line(self, c: _Ctx) -> str:
        """`Option B: <name>. Direction: <direction>`, word for word from the plan (#1303); "" when the plan has none."""
        name, direction = self._option_info(c)
        return f"Option {c.option.upper()}: {name}. Direction: {direction}".strip() if (name or direction) else ""

    def _neutral_look(self) -> bool:
        """The repo has no design profile (or a neutral one): the demo's colors and fonts are not the app's."""
        try:
            store = DesignProfileStore(self.b.project)
            return not store.exists() or store.status().get("status") == "neutral"
        except Exception:  # noqa: BLE001 - a profile that cannot be read never blocks the split
            log.warning("design profile unreadable", exc_info=True)
            return False

    def _own_theme_path(self, c: _Ctx) -> str | None:
        """#1503: where the picked version's own theme file is (`<design path>demo/<file>`), when it has one."""
        if not (c.has_ui and c.version):
            return None
        try:
            look_css = DesignProfileStore(self.b.project).css_text()
            rel = own_theme(self.b._version_dir(c.design, c.option, c.version), look_css)
        except Exception:  # noqa: BLE001 - a demo that cannot be read never blocks the split
            log.warning("demo theme unreadable", exc_info=True)
            return None
        return f"{c.path}demo/{rel}" if rel else None

    def _look_line(self, c: _Ctx) -> str:
        """The sentence about colors and fonts: the demo's own theme file (with its path), else the neutral sentence, else none."""
        path = self._own_theme_path(c)
        if path:
            return OWN_LOOK.format(path=path)
        return NEUTRAL_LOOK if self._neutral_look() else ""

    def _picked_lines(self, c: _Ctx) -> list[str]:
        name, direction = self._option_info(c)
        if not (name or direction):
            return []
        return [
            "## The picked option", "",
            f"Option {c.option.upper()}: {name}. Direction: {direction}".strip(), "",
            "The picked option's direction and the demo decide the surface of each screen (full-window page, modal, drawer, "
            "panel in a page, popover, bottom sheet): follow them.", "",
        ]

    def _split_shots(self, c: _Ctx) -> tuple[Path | None, list[dict[str, Any]]]:
        """(folder of the shots, the light reached shots) the split job must see: a light desktop and a light 360 shot of every
        screen (#1303). Nothing without a UI or a built version."""
        if not c.has_ui or not c.version:
            return None, []
        root = ds.shots_dir(c.design, c.option, c.version)
        # two sizes only (d8): the split job's pictures are a desktop and a 360 shot; `iphone-open` stays out of its coverage
        return root, [
            s for s in c.shots if s.get("reached", True) and s.get("theme") == "light" and s.get("viewport") in ("360", "desktop")
        ] if root is not None else []

    def _split_prompt(self, c: _Ctx, attached: int = 0) -> str:
        known: list[str] = []
        for s in c.brief.screens:
            known.append(f"- {s.name}" + (": exact states, one per line below" if s.states else ""))
            known += [f"  - {st}" for st in s.states]
        settled = [f"- [{f.screen or 'no screen'}] {clip(f.text, 400)}" for f in decided_findings(c)]
        return "\n".join([
            SPLIT_HEADER, "",
            f"Split the design of #{c.number} into development tickets. One ticket when the work is one coherent change; "
            f"several (at most {MAX_TICKETS}) when it has parts that can be built and merged separately. Size each ticket "
            "for one run (one coder session): split a ticket that would own more than about 10 requirements or several "
            "independent parts. A ticket that needs another one first lists its key in `blocked_by`.", "",
            *self._issue_split_lines(c),
            *self._picked_lines(c),
            *([f"## Pictures\n\nThe first {attached} pictures of this message are the light desktop shot and the light 360 "
               "shot of every screen: look at them before you write a Layout.", ""] if attached else []),
            "## Screens", "", *(known or ["(none: no UI)"]), "",
            "## Screenshots (relative to the design folder)", "", *(self._shot_lines(c) or ["(none)"]), "",
            *facts_lines(c.facts),
            "## Brief (approved)", "", c.brief_md.strip(), "",
            "## Settled in the design review: write no criterion that fixes or reverses these", "",
            *(settled or ["(none)"]), "",
            *([
                "## Not checked: guesses of the designer that nobody confirmed", "",
                *[f"- {a['text']}" + (f" ({a['screen']})" if a.get("screen") else "") for a in c.assumptions], "",
            ] if c.assumptions else []),
            "## Requirements (every item of the brief has an id; mifal assigns them to tickets itself)", "",
            *[f"- [{r.id}] {r.text}" for r in c.requirements], "", "## Rules", "",
            "- Each ticket: a short `title`, a `goal`, acceptance criteria taken from the brief, the `screens` (name and state "
            "as in the brief) it covers, and `out_of_scope`.",
            "- In `screens`, one entry per state, with the state's exact name from the list above: never join several states "
            "in one string, never shorten or reword a name. Every state of every screen belongs to one ticket.",
            "- Each ticket also has a `layout`: one entry per screen it owns, in words, with `desktop` and `phone` (360 wide). "
            "Say the regions and their order, rough sizes, what stays and what swaps between screens, and what scrolls. "
            "Write it from the demo and the screenshots listed below (open them: the shots stay the reference). "
            "`surface`: say the surface the design really has: full-window page, modal, drawer (say its side), panel in a "
            "page, popover, or bottom sheet on a phone, and what lies behind it (the page or board). The picked option "
            "(`## The picked option`) and the demo decide it: never default to a full-window page. It is a design decision, "
            "never `Coder decides`. Use the answers under `## Answers` when the brief has one. An answer `Owner corrected: …` "
            "was written by the owner and wins over the demo and the screenshots: follow it, and where the layout then "
            "differs from the demo, say why in a `layout_overrides` reason.",
            "- Each `layout` entry also has `look` (lines: what makes this design look like itself: the shapes, the colors "
            "that carry meaning, what a thing looks like when dragged) and `interactions` (lines: what can be dragged and "
            "where, the keys, what opens what). Each line is a requirement a reviewer checks, so write only what the demo "
            "and the facts show, one thing per line. When the picked option names a way to work (`sticky notes`, a "
            "board), it is in these lines.",
            "- The facts under `## Facts read from the demo` are what the browser saw: a column, a tab or a side pane they "
            "list must be in the Layout of the screen; a modal, drawer, sheet or popover is only right where they list a dialog.",
            "- When one ticket builds the shared frame (the sidebar and the bottom tabs that most screens show), put \"frame\" "
            "in its title and name the sidebar (left) and every bottom tab in its Layout; name any other side pane by its label: the other tickets need not repeat them.",
            "- When a line of the brief is not a requirement (a note about the process, a sentence of the design's own "
            "limits, \"nothing here is final design\"), list its id in `not_requirements` with a `reason`. Only lines of "
            "`Data shown`, `Constraints` and `Carry into implementation` can be one; the owner sees each and can undo it.",
            "- The findings under `Settled in the design review` are decisions: write no acceptance criterion that fixes or "
            "reverses one. Lines of the brief that start with `Decided:` are the same decisions.",
            *([
                "- The guesses under `Not checked` are not rules: write no acceptance criterion, Look or Interactions line "
                "that states one. mifal lists them in the tickets as \"Not checked\" itself.",
            ] if c.assumptions else []),
            "- Refer to the requirement ids (`[R3]`) in the acceptance criteria instead of repeating the requirement.",
            "- mifal gives a requirement to the ticket that owns the one screen it is about. In `requirements`, list the ids of "
            "the rest that you own (one that names no screen, several, or a screen only in passing): read each one and check it "
            "against your `out_of_scope`; a requirement about how the design is split (the build order) belongs to no ticket.",
            "- A ticket with no screen (a store, a runner, an agent, an API) sets `backend: true` and lists no `screens` "
            "and no `layout`; it lists its requirement ids in `requirements`.",
            "- Name in a criterion only the requirements your ticket owns.",
            "- Items under `Carry into implementation` are open review findings: the tickets address them (mifal adds them "
            "to the acceptance criteria itself).",
            "- Reply with the structured result: `tickets` (and `notes` when you differ from the design issue's own split).",
        ])

    def _drafts_from(self, c: _Ctx, structured: Any, warnings: list[str] | None = None) -> list[SplitDraft]:
        """The drafts of the agent's split. Its `screens` are matched to the brief first (joined or shortened states, an
        empty state, a state no ticket lists), and what was repaired is appended to `warnings`."""
        if warnings is None:
            warnings = []
        if not isinstance(structured, dict) or not isinstance(structured.get("tickets"), list):
            return []
        parsed: list[tuple[str, str, dict[str, Any], list[SplitScreen], list[dict[str, Any]]]] = []
        if len(structured["tickets"]) > MAX_TICKETS:
            warnings.append(f"{len(structured['tickets']) - MAX_TICKETS} tickets cut (at most {MAX_TICKETS})")
        if isinstance(structured.get("notes"), list):
            warnings.extend(f"differs from the issue's split: {' '.join(str(n).split())[:300]}" for n in structured["notes"] if str(n).strip())
        for i, raw in enumerate(structured["tickets"][:MAX_TICKETS], 1):
            if not isinstance(raw, dict) or not str(raw.get("title", "")).strip():
                continue
            key = str(raw.get("key") or f"t{i}")[:64]
            if any(p[0] == key for p in parsed):
                key = f"t{i}"
            entries = [
                SplitScreen(screen=str(s.get("screen", ""))[:200], state=str(s.get("state", ""))[:200])
                for s in raw.get("screens", []) if isinstance(s, dict) and str(s.get("screen", "")).strip()
            ] if isinstance(raw.get("screens"), list) and raw.get("backend") is not True else []
            screens, notes = normalize_screens(c.brief.screens, entries)
            warnings.extend(f"{key}: {n}" for n in notes)
            layout = [e for e in raw.get("layout", []) if isinstance(e, dict)] if isinstance(raw.get("layout"), list) else []
            parsed.append((key, " ".join(str(raw["title"]).split())[:200], raw, screens, layout))
        if c.has_ui:
            warnings.extend(assign_unowned(
                c.brief.screens, [(p[0], p[3]) for p in parsed if p[2].get("backend") is not True],
            ))
        has_states = any(s.states for s in c.brief.screens)
        picked, look = (self._picked_line(c), self._look_line(c)) if c.has_ui else ("", "")
        if c.has_ui and c.shots:
            have = {(str(x.get("screen", "")), str(x.get("state", ""))) for x in c.shots if x.get("theme") == "light"}
            bare = {
                (s.screen, s.state) for p in parsed for s in p[3]
                if (s.screen, s.state) not in have and f"{s.screen}::{s.state}" not in c.overrides
            }
            if bare:
                warnings.append(f"{len(bare)} states have no screenshot")
        shared = share_layouts([(p[0], p[3], p[4]) for p in parsed])
        decided = decided_for_tickets(
            decided_findings(c), [(p[0], [s.screen for s in p[3]]) for p in parsed], c.brief.screens,
        )
        drafts: list[SplitDraft] = []
        c.agent_reqs = {}
        for p in parsed:
            ids = p[2].get("requirements")
            for rid in ids if isinstance(ids, list) else []:
                c.agent_reqs.setdefault(str(rid).strip().upper(), p[0])
        c.dropped = {}  # #1303: a line of the brief that is no requirement, with the split's reason
        by_id = {r.id: r for r in c.requirements}
        for n in structured.get("not_requirements", []) if isinstance(structured.get("not_requirements"), list) else []:
            if not isinstance(n, dict):
                continue
            rid, reason = str(n.get("id", "")).strip().upper(), " ".join(str(n.get("reason", "")).split())[:300]
            r = by_id.get(rid)
            if r is None or r.kind not in ("data", "constraint", "carry") or not reason:
                warnings.append(f"{rid or '?'}: not a requirement was ignored (only a line of the brief with a reason can be one)")
                continue
            c.dropped[rid] = reason
        for (key, title, raw, screens, _own_layout), layout in zip(parsed, shared):
            def strs(name: str, raw: dict[str, Any] = raw) -> list[str]:
                v = raw.get(name)
                return [str(x) for x in v if str(x).strip()] if isinstance(v, list) else []

            backend = raw.get("backend") is True
            drafts.append(SplitDraft(
                key=key, title=title, screens=screens, backend=backend,
                body=ticket_body(
                    goal=str(raw.get("goal", "")), acceptance=strs("acceptance"), screens=screens,
                    out_of_scope=strs("out_of_scope"), decided=decided.get(key, []), design_path=c.path, shots=c.docs_shots, has_ui=c.has_ui,
                    overrides=c.overrides, layout=layout, brief_has_states=has_states, backend=backend,
                    picked=picked, look=look,
                ),
                blocked_by=strs("blocked_by"), workflow=self.default_workflow,
            ))
        return _acyclic(drafts)

    def _add_layout_reqs(self, c: _Ctx, tickets: list[Any], old: set[str] | frozenset[str] = frozenset()) -> None:
        """#1303: every Look and Interactions line of the tickets' Layout is a requirement with one owner. The ids come
        after the brief's (`R<n+1>`…) and are made again from the bodies whenever the owner has edited them."""
        base = [r for r in c.requirements if r.kind != "layout"]
        new, owners = layout_requirements(tickets, len(base))
        c.requirements = [*base, *new]
        for t in tickets:  # `old`: the layout ids of the proposal the person saw; an id nobody knows stays (Finish refuses it)
            t.requirements = [i for i in t.requirements if i not in old] + owners.get(t.key, [])

    def _not_checked(self, c: _Ctx, tickets: list[Any]) -> None:
        """Write the open assumptions into the ticket bodies as a `## Not checked` block (one that is there is replaced).
        A ticket that owns the assumption's screen gets it, else the first ticket."""
        if not c.has_ui or not tickets:
            return
        names = [s.name for s in c.brief.screens]
        mine = das.owners(c.assumptions, [(t.key, owned_screens(t.body, names)) for t in tickets])
        for t in tickets:
            t.body = das.apply_not_checked(t.body, mine.get(t.key, []))

    @staticmethod
    def _common(c: _Ctx) -> frozenset[str]:
        """The words of the whole design (its title, its screens, most of its requirements): not counted as overlap."""
        brief = c.brief
        return common_words(
            brief.title if brief is not None else "", [s.name for s in brief.screens] if brief is not None else [],
            [r for r in c.requirements if r.kind != "layout"],
        )

    @staticmethod
    def _assumption_warnings(c: _Ctx, tickets: list[Any]) -> list[str]:
        """A criterion that restates an assumption nobody confirmed would turn a guess into a rule."""
        common = DesignFinisher._common(c)
        return [
            f"{t.key}: the criterion {clip(crit, 100)!r} states an assumption nobody confirmed ({clip(str(a.get('text', '')), 80)}): "
            "answer it in the design, or drop the criterion"
            for t in tickets for crit in _criteria(t.body) for a in c.assumptions
            if restating(crit, str(a.get("text", "")), common) >= RESTATE_THRESHOLD
        ]

    def _apply_carry(self, c: _Ctx, tickets: list[Any]) -> None:
        """#1416: a carried finding is in one ticket only: the one that owns its requirement (else the one that would own it,
        else the first), as the `Address:` criterion and under `## Carry into implementation`."""
        if not tickets:
            return
        owner = {rid: t.key for t in tickets for rid in t.requirements}
        mine: dict[str, list[str]] = {t.key: [] for t in tickets}
        for i, text in enumerate(c.carry, 1):
            rid = c.carry_rids.get(i, "")
            key = owner.get(rid) or self._would_own(c, tickets, rid) or tickets[0].key
            mine[key].append(text)
        for t in tickets:
            t.body = apply_carry(t.body, mine[t.key], c.carry)

    def _own(
        self, c: _Ctx, drafts: list[SplitDraft], warnings: list[str] | None = None, notes: list[str] | None = None,
    ) -> None:
        """Default owners of the flows and the requirements (by what the criteria name first), the repair of what is still
        wrong, and their sections in the bodies. `warnings` gets the requirements nobody could place and the oversize
        tickets; `notes` what mifal moved by itself."""
        names = [s.name for s in c.brief.screens]
        common = self._common(c)
        reqs = [r for r in c.requirements if r.id not in c.dropped]
        named = named_requirements(drafts, _criteria)
        flow_named = {_fid(r): named[r.id] for r in reqs if r.kind == "flow" and r.id in named}
        default_owners(drafts, c.flows, flow_named)
        order_by_flows(drafts, c.flows, set(flow_named))
        unclear = default_req_owners(drafts, reqs, c.agent_reqs, named, common)
        moved = repair_owners(reqs, drafts, names, common)
        render_flows(drafts, c.flows)
        self._add_layout_reqs(c, drafts)
        self._render_spec(c, drafts)
        self._apply_carry(c, drafts)
        repaired = repair_criteria(reqs, drafts)
        if notes is not None:
            notes.extend(moved)
            notes.extend(repaired)
        if warnings is not None:
            warnings.extend(f"{rid} has no clear owner: check the ticket that got it" for rid in unclear)
            warnings.extend(oversize_problems(drafts))

    async def propose(self, number: int, option: str = "a", version: str | None = None) -> SplitProposal:
        """The proposal: an agent's split, else (failed, or the budget is used up) one ticket from the brief."""
        c = self._ctx(number, option, version, gate=False)
        await self._load_flows(c)
        proposal = SplitProposal(
            tickets=self._fallback(c), umbrella_title=f"Design: {c.brief.title}"[:200], design_path=c.path,
            has_ui=c.has_ui, files=[],
            workflows=self.workflows, default_workflow=self.default_workflow, no_spec_review=self.no_spec_review, flows=c.flows, flows_note=c.flows_note,
            requirements=c.requirements, fingerprint=c.fingerprint,
        )
        self._own(c, proposal.tickets)
        self._not_checked(c, proposal.tickets)
        proposal.requirements = c.requirements
        proposal.files = [rel for rel, _ in await asyncio.to_thread(self.collect, c, False)] if c.has_ui else ["README.md", "brief.md", *([SPEC_JSON] if c.requirements else [])]
        unseen_note = ""
        turns, timeout, cap = SPLIT_LIMITS
        root, shots = self._split_shots(c)
        coverage = len(coverage_gaps(shots, root, set())) if root is not None else 0
        images = (
            [shot_path(root, s) for s in coverage_first(shots)][: min(coverage, MAX_SPLIT_IMAGES)]
            if shots and root is not None and getattr(self.studio.agents, "supports_images", False) else []
        )
        prompt = self._split_prompt(c, attached=len(images))
        try:
            job, jdir = self.studio.begin_job(
                number, kind="split", prompt=prompt, system_prompt=SPLIT_SYSTEM, model=SPLIT_MODEL, max_budget_usd=cap,
            )
        except StudioBudgetExceeded:
            proposal.fallback = proposal.paused = True
            return proposal

        async def run_split(job: Any, jdir: Path, text: str, attach: list[Path]) -> tuple[Any, Any]:
            return await self.studio.execute_job(
                number, c.record.seq, job, jdir, role="researcher", agent_file=None, cwd=c.design,
                tools=list(READ_ONLY_TOOLS), system_prompt=SPLIT_SYSTEM, prompt=text, max_turns=turns, timeout_s=timeout,
                effort="low", output_schema=SPLIT_SCHEMA, images=attach,
            )

        try:
            done, result = await run_split(job, jdir, prompt, images)
            if done.status == "succeeded" and root is not None and shots:
                wanted = {str(shot_path(root, s)) for s in shots}
                gaps = coverage_gaps(shots, root, {str(p) for p in images} | opened_shots(jdir, wanted))
                if gaps:  # #1303: it saw too few screens: once more, with the missing ones attached and named
                    names = ", ".join(dict.fromkeys(sc for sc, _ in gaps))
                    self.studio.fail_job(number, c.record.seq, job.id, f"the split saw no picture of: {names}")
                    attach2, must = retry_shots(shots, root, images, gaps, MAX_SPLIT_IMAGES)
                    prompt2 = prompt + (
                        "\n## Shots you must open\n\nOpen each of these shots with the Read tool before you answer. Your first "
                        "try did not see some screens.\n\n"
                    ) + "\n".join(f"- {n}" for n in must) + "\n"
                    job, jdir = self.studio.begin_job(
                        number, kind="split", prompt=prompt2, system_prompt=SPLIT_SYSTEM, model=SPLIT_MODEL, max_budget_usd=cap,
                    )
                    done, result = await run_split(job, jdir, prompt2, attach2)
                    if done.status == "succeeded":
                        gaps2 = coverage_gaps(shots, root, {str(p) for p in attach2} | opened_shots(jdir, wanted))
                        if gaps2:
                            unseen_note = "the split still saw no picture of: " + ", ".join(dict.fromkeys(sc for sc, _ in gaps2))
        except Exception as exc:  # noqa: BLE001 - the proposal never blocks the flow
            log.warning("design split job failed: %s", exc)
            proposal.fallback = True
            return proposal
        warnings: list[str] = [unseen_note] if unseen_note else []
        drafts = self._drafts_from(c, result.structured if result is not None else None, warnings) if done.status == "succeeded" else []
        if not drafts:
            if done.status == "succeeded":
                self.studio.fail_job(number, c.record.seq, job.id, "the split gave no usable tickets")
            proposal.fallback = True
            return proposal
        notes: list[str] = []
        warnings, repaired = _split_notes(warnings)
        notes.extend(repaired)
        self._own(c, drafts, warnings, notes)
        self._not_checked(c, drafts)
        proposal.tickets = drafts
        proposal.requirements = c.requirements
        owner = {rid: d.key for d in drafts for rid in d.requirements}
        proposal.not_requirements = [
            NotRequirement(
                id=rid, text=next((r.text for r in c.requirements if r.id == rid), ""), reason=reason,
                owner=self._would_own(c, drafts, rid),
            ) for rid, reason in c.dropped.items() if rid not in owner
        ]
        warnings.extend(f"{n.id} is marked not a requirement: {n.reason}" for n in proposal.not_requirements)
        warnings.extend(self._assumption_warnings(c, drafts))
        proposal.restated = self._restated(c, drafts)  # what stops Finish is listed by `check_split_for`, not as a warning
        if c.has_ui:
            warnings.extend(check_surface(self._option_info(c)[1], drafts))
            notes.extend(check_warnings(c.facts))  # layout checks without a model (#1377)
            proposal.layout_problems = facts_problems(c.facts, drafts, [s.name for s in c.brief.screens])
        proposal.warnings = warnings
        proposal.notes = notes
        self._save_split(c, proposal)
        return proposal

    def _would_own(self, c: _Ctx, drafts: list[Any], rid: str) -> str:
        """The key of the ticket that would own a line again when the owner undoes "not a requirement"."""
        r = next((x for x in [*c.base_requirements, *c.requirements] if x.id == rid), None)
        if r is None or not drafts:
            return ""
        best = max(drafts, key=lambda d: len(_meaningful(r.text) & _meaningful(f"{d.title} {d.body.split('## ')[0]}")))
        return best.key

    def _restated(self, c: _Ctx, tickets: list[Any]) -> list[Restated]:
        return check_restated(tickets, decided_findings(c), c.brief.screens, self._common(c)) if c.has_ui else []

    def check_restated_for(self, number: int, req: FinishRequest) -> list[Restated]:
        """The criteria of the tickets of `req` that restate a decided finding (no agent runs, nothing is written)."""
        c = self._ctx(number, req.option, req.version, gate=False)
        return self._restated(c, req.tickets)

    def _is_stale(self, c: _Ctx, given: str | None) -> bool:
        """The brief or the review's changes are not what the list on screen (`given`, else the saved list) was made from."""
        accepted = self._accepted_fingerprints(c.design, c.option, c.version, given)
        return accepted is not None and c.fingerprint not in accepted

    async def check_split_for(self, number: int, req: FinishRequest) -> SplitCheck:
        """What Finish would refuse for the tickets of `req`, one blocker each (no agent runs, nothing is written). The same
        checks as `_finish`, in the same order, so the list is empty exactly when Finish gets past them."""
        c = await asyncio.to_thread(lambda: self._ctx(number, req.option, req.version, gate=False, guide=False))
        out = SplitCheck(stale=self._is_stale(c, req.fingerprint))
        req = req.model_copy(deep=True)
        tickets = req.tickets
        try:
            check_split(tickets)
        except BadSplit as exc:
            out.blockers.append(SplitBlocker(kind="split", message=str(exc)))
            return out
        await self._load_flows(c, walk=False)
        if c.has_ui:
            self._finish_requirements(c, req)
        names = [s.name for s in c.brief.screens]
        common = self._common(c)
        out.blockers += flow_blockers(c.flows, tickets, names)
        out.blockers += requirement_blockers(c.requirements, tickets, names, common)
        out.blockers += scope_blockers(c.requirements, tickets, names, common)
        out.blockers += criteria_blockers(c.requirements, tickets)
        if c.has_ui:
            out.blockers += state_blockers(tickets)
            out.blockers += [
                SplitBlocker(kind="layout", message=msg, ticket=key, screen=screen) for key, screen, msg in layout_issues(tickets, names)
            ]
            out.blockers += [
                SplitBlocker(kind="facts", message=msg, screen=screen)
                for screen, msg in open_facts_problems(c.facts, tickets, names, req.layout_overrides)
            ]
            out.restated = self._restated(c, tickets)
            out.blockers += [
                SplitBlocker(
                    kind="restated", ticket=r.ticket, criterion=r.criterion, screen=r.screen,
                    message=f"ticket {r.ticket!r}: {clip(r.criterion, 120)!r} restates the decided finding {clip(r.finding, 80)!r}",
                ) for r in out.restated
            ]
            lacking = shotless(c.requirements, c.shots, c.overrides)
            if lacking:
                out.blockers.append(SplitBlocker(
                    kind="screenshots",
                    message="Finish needs a screenshot for each requirement marked verify: screenshot. Missing: " + shotless_message(lacking),
                ))
        return out

    def _save_split(self, c: _Ctx, proposal: SplitProposal) -> None:
        """Keep the latest proposal in the design folder: a refused Finish is retried with the tickets the person saw."""
        proposal.option, proposal.version = c.option, c.version
        try:
            ds.write_json(c.design / SPLIT_JSON, proposal.model_dump(mode="json"))
        except OSError as exc:
            log.warning("design split: could not save the proposal: %s", exc)

    def saved_split(self, number: int, option: str = "a", version: str | None = None) -> SplitProposal | None:
        """The proposal `propose` saved, when it is for this option and version; no agent runs. Workflows are read fresh."""
        try:
            c = self._ctx(number, option, version, gate=False)
        except (NotLatest, GateBlocked):
            return None  # another version than the latest, or an option not built: nothing saved for it
        data = ds.read_json(c.design / SPLIT_JSON, {})
        if not isinstance(data, dict):
            return None
        try:
            saved = SplitProposal.model_validate(data)
        except ValueError:
            return None
        if saved.option != c.option or saved.version != c.version:
            return None
        saved.workflows, saved.default_workflow, saved.no_spec_review = self.workflows, self.default_workflow, self.no_spec_review
        self._not_checked(c, saved.tickets)  # an answer given since the proposal counts
        # #1503: a list saved before the repairs is repaired when opened (in memory: the file and the fingerprint stay)
        saved.notes.extend(repair_criteria(saved.requirements, saved.tickets))
        own = self._own_theme_path(c)
        if own:
            for t in saved.tickets:
                t.body = t.body.replace(NEUTRAL_LOOK, OWN_LOOK.format(path=own))
        return saved

    # -- finishing -----------------------------------------------------------------------------------

    def _finish_file(self, c: _Ctx) -> Path:
        return c.design / FINISH_JSON

    def _saved(self, c: _Ctx) -> dict[str, Any]:
        data = ds.read_json(self._finish_file(c), {})
        return data if isinstance(data, dict) else {}

    def _notes(self, c: _Ctx, tickets: list[FinishRequest | Any]) -> list[tuple[str, str]]:
        source = f"Source: design of #{c.number} ({c.brief.title}), `{c.path}`"
        notes: list[tuple[str, str]] = []
        chosen = [f"Goals: {'; '.join(c.brief.goals)}" if c.brief.goals else "", f"Constraints: {'; '.join(c.brief.constraints)}" if c.brief.constraints else ""]
        screens = ", ".join(s.name for s in c.brief.screens)
        notes.append((
            f"Design of #{c.number}: patterns chosen",
            "\n".join([ln for ln in chosen if ln] + ([f"Screens: {screens}"] if screens else [])
                      + [f"Tickets: {', '.join(t.title for t in tickets)}", "", source]),
        ))
        if c.has_ui and c.version:
            dismissed = [
                f"- {clip(str(p.get('text', '')))} — {_one_line(str(p.get('reason', '')), 200)}"
                for p in dc.items(c.design, c.option) if p.get("status") == "rejected"
            ]
            if dismissed:
                notes.append((f"Design of #{c.number}: why review findings were dismissed", "\n".join([*dismissed, "", source])))
            if c.carry:
                notes.append((f"Design of #{c.number}: review findings carried into implementation", "\n".join([*[f"- {x}" for x in c.carry], "", source])))
        profile = c.design / ds.PROFILE_JSON
        if profile.is_file():
            try:
                text = profile.read_text(encoding="utf-8")[:3000]
            except OSError:
                text = ""
            if text.strip():
                notes.append((f"Design of #{c.number}: the design profile", f"{text}\n\n{source}"))
        return notes

    async def finish(
        self, number: int, req: FinishRequest, *, create_tickets: CreateTickets, end_run: EndRun,
        write_notes: WriteNotes | None = None, relink: LinkBlockers | None = None,
    ) -> FinishResult:
        """Docs PR, tickets, brain notes, then end the run. Errors of one part keep the others and leave the run parked.
        One Finish per issue at a time: a parallel call gets `FinishInProgress` (409)."""
        if number in _FINISHING:  # no await between the check and the add: safe on one event loop
            raise FinishInProgress("finish is already running for this design; wait for it to end")
        _FINISHING.add(number)
        try:
            return await self._finish(
                number, req, create_tickets=create_tickets, end_run=end_run, write_notes=write_notes, relink=relink,
            )
        finally:
            _FINISHING.discard(number)

    def _finish_requirements(self, c: _Ctx, req: FinishRequest) -> None:
        """#1303: the Look and Interactions lines of the tickets as they are now become requirements again, and a line the
        split marked "not a requirement" (saved with its proposal) stays out unless a ticket owns it again (the undo)."""
        saved = ds.read_json(c.design / SPLIT_JSON, {})
        old = {
            str(r.get("id")) for r in (saved.get("requirements") or []) if isinstance(r, dict) and r.get("kind") == "layout"
        } if isinstance(saved, dict) else set()
        self._add_layout_reqs(c, req.tickets, old)
        if isinstance(saved, dict) and saved.get("option") == c.option and saved.get("version") == c.version:
            dropped = {str(n.get("id")) for n in saved.get("not_requirements", []) if isinstance(n, dict)}
            owned = {rid for t in req.tickets for rid in t.requirements}
            c.requirements = [r for r in c.requirements if r.id not in dropped or r.id in owned]

    async def _finish(
        self, number: int, req: FinishRequest, *, create_tickets: CreateTickets, end_run: EndRun,
        write_notes: WriteNotes | None = None, relink: LinkBlockers | None = None,
    ) -> FinishResult:
        c = await asyncio.to_thread(  # the gate is re-checked on the server, and so is whether the list is out of date
            lambda: self._ctx(number, req.option, req.version, gate=True, fingerprint=req.fingerprint)
        )
        check_split(req.tickets)
        await self._load_flows(c)
        if c.has_ui:
            self._finish_requirements(c, req)
        check_assignment(c.flows, req.tickets)  # before anything is created
        check_requirements(c.requirements, req.tickets)
        names = [s.name for s in c.brief.screens]
        check_scope(c.requirements, req.tickets, names, self._common(c))
        check_criteria_refs(c.requirements, req.tickets)
        if c.has_ui:
            check_states(req.tickets)
            check_layout(req.tickets, [s.name for s in c.brief.screens])
            check_facts(c.facts, req.tickets, [s.name for s in c.brief.screens], req.layout_overrides)
            restated = self._restated(c, req.tickets)
            if restated:
                raise RestatedCriteria(restated_message(restated))
            lacking = shotless(c.requirements, c.shots, c.overrides)
            if lacking:
                raise GateBlocked(
                    "Finish needs a screenshot for each requirement marked verify: screenshot. Missing: "
                    + shotless_message(lacking) + ". Retake the screenshots, or override the state with a reason."
                )
        c.req_owner = {rid: t.key for t in req.tickets for rid in t.requirements}
        self._apply_carry(c, req.tickets)  # a carried finding is in the ticket that owns its requirement, as the person left it
        self._not_checked(c, req.tickets)  # read again by `_ctx` just now: an answer given since the proposal counts
        saved = self._saved(c)
        saved["tickets"] = [
            {"key": t.key, "title": t.title, "body": t.body, "blocked_by": list(t.blocked_by)} for t in req.tickets
        ]
        ds.write_json(self._finish_file(c), saved)
        result = FinishResult()
        # 1. the docs PR
        if req.docs_pr and not saved.get("pr"):
            pr, base = await self.docs_pr(c)
            saved["pr"], saved["base"] = pr.model_dump(), base
            ds.write_json(self._finish_file(c), saved)
        if saved.get("pr"):
            result.pr = FinishPr(**saved["pr"])
        # 2. the tickets
        created: dict[str, dict[str, Any]] = saved.setdefault("created", {})
        if relink is not None:  # a retry first re-adds the blockers an earlier try could not link
            for v in created.values():
                if v.get("unlinked"):
                    v["unlinked"] = await relink(v["number"], list(v["unlinked"]))
            ds.write_json(self._finish_file(c), saved)
        todo = [t for t in req.tickets if t.key not in created]
        # no umbrella yet although two tickets exist: an earlier umbrella failed, a retry makes it
        if todo or (len(created) >= 2 and not saved.get("umbrella")):
            by_id = {r.id: r for r in c.requirements}
            decisions = decisions_by_ticket(
                c.brief_md, c.brief.open_questions, c.requirements,
                {t.key: list(t.requirements) for t in req.tickets}, req.tickets[0].key,
            )
            tasks = [
                NewTask(
                    key=t.key, title=t.title, body=apply_requirements(
                        apply_flows(t.body, [f for f in c.flows if f.id in t.flows]) if c.flows else t.body,
                        [by_id[i] for i in t.requirements if i in by_id], decisions.get(t.key),
                    ), workflow=t.workflow or self.default_workflow, start=t.start,
                    blocked_by=[k for k in t.blocked_by if k not in created],
                    blocked_by_issues=[number, *[created[k]["number"] for k in t.blocked_by if k in created]],
                    design=c.ref if c.has_ui else None,
                )
                for t in todo
            ]
            checked = split_checked_lines(c.requirements, req.tickets)
            opts = CreateBatchOptions(
                umbrella_title=req.umbrella_title or f"Design: {c.brief.title}", link_issues=[number],
                autonomy=3,  # issue #622: the design already made the product decisions
                note="\n".join(["## Checked at Finish (no build ticket)", "", *checked]) if checked else "",
            )
            existing = [(v["number"], v["title"]) for v in created.values()]
            batch = await create_tickets(tasks, opts, existing, saved.get("umbrella"))
            titles = {t.key: " ".join(t.title.split()) for t in todo}
            for item in batch.items:
                if item.number is not None:
                    created[item.key] = {
                        "number": item.number, "title": titles[item.key], "url": item.url, "started": item.started,
                        "unlinked": list(item.unlinked),
                    }
                elif item.error:
                    result.errors.append(f"{titles[item.key]}: {item.error}")
                if item.warning:
                    result.errors.append(f"{titles[item.key]}: {item.warning}")
            if batch.umbrella is not None:
                saved["umbrella"] = batch.umbrella.number
                saved["umbrella_url"] = batch.umbrella.url
            result.umbrella_error = batch.umbrella_error
            ds.write_json(self._finish_file(c), saved)
        for t in req.tickets:
            v = created.get(t.key)
            result.items.append(FinishResultItem(
                key=t.key, number=v["number"] if v else None, url=v.get("url", "") if v else "", started=bool(v and v.get("started")),
                error=None if v else "not created",
            ))
        if saved.get("umbrella"):
            result.umbrella = FinishPr(number=saved["umbrella"], url=saved.get("umbrella_url", ""))
        if any(t.key not in created for t in req.tickets) or result.umbrella_error:
            return result  # the run stays parked: a retry makes what is missing
        unlinked = [v for v in created.values() if v.get("unlinked")]
        if unlinked:  # a ticket not blocked by the design issue could start before the docs are on main
            result.errors.extend(
                f"#{v['number']} is not marked as blocked by the design issue: send the request again to retry the link"
                for v in unlinked
            )
            return result
        # 3. brain notes (best effort), then end the run
        if write_notes is not None and not saved.get("notes"):
            try:
                result.notes_written = write_notes(self._notes(c, list(req.tickets)))
            except Exception as exc:  # noqa: BLE001 - the brain never fails a finish
                log.warning("design finish: could not write the brain notes: %s", exc)
            saved["notes"] = result.notes_written
            ds.write_json(self._finish_file(c), saved)
        listing = ", ".join(f"#{v['number']}" for v in created.values())
        note = f"Design finished: tickets {listing}." if not result.pr else f"Design finished: docs PR #{result.pr.number}, tickets {listing}."
        record = c.record
        try:
            await end_run(number, FinishDesignRequest(
                pr_number=result.pr.number if result.pr else None, pr_url=result.pr.url if result.pr else "",
                branch=(record.branch or issue_branch(number)) if result.pr else "", base_branch=saved.get("base", ""),
                docs_path=c.path, note=note,
            ))
        except Exception as exc:  # noqa: BLE001 - everything exists: say so, a retry only ends the run
            log.warning("design finish: could not end the run: %s", exc)
            result.errors.append(f"Everything was created, but the design run could not be ended: {exc}")
            return result
        result.closed = True
        return result


