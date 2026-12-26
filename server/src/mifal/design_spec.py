"""The spec of a design (docs/design-studio.md, "Spec and requirement IDs"): every item of the approved brief gets an
`R<n>` id, each id belongs to exactly one ticket, and `spec.json` in the docs PR lists them with their owner.

The list is built deterministically from the brief, the flow map and the carry list (never by the split agent), so the
proposal and the finish see the same ids. The tickets get a replaceable `## Requirements` block."""

from __future__ import annotations

import json
import re
from typing import Any

from .design_brief import answers, clip, decided_body, is_corrected, is_designer_decided, is_pending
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


_MEANING_WORD = re.compile(r"[a-z0-9]{3,}")
_MEANING_STOP = frozenset(
    "the and for with that this from are was were has have had not but its their there then than into onto when "
    "while which what also can cannot should must will would own all any each every one two per via use uses used "
    "show shows".split()
)
#: a requirement is about the split itself (the build order, how Finish divides the design), not about the product
_SPLIT_TEXT = re.compile(
    r"\b(build tickets? order|ticket order|build order|order of (the )?(build )?tickets|split (the|this) design)\b", re.I,
)
#: a screen named this far into a text (characters) is mentioned in passing, not its subject
SUBJECT_WITHIN = 40
_BUILT_IN = re.compile(r"\(#(\d+)\)")
BUILT_NOTE = "already built in #{n}: check it, do not build it again"
#: an out-of-scope line is met by a requirement when this share of its words, and at least `OVERLAP_MIN`, are in both
OVERLAP_SHARE = 0.6
OVERLAP_MIN = 2


def meaningful(text: str) -> set[str]:
    """The lowercase words of `text` without stop words and a plural `s`."""
    words = (w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in _MEANING_WORD.findall(text.lower()))
    return {w for w in words if w not in _MEANING_STOP}


def common_words(title: str, screen_names: list[str], reqs: list[Requirement]) -> frozenset[str]:
    """The words that belong to the whole design, so a shared one says nothing about a scope: the words of its title, a
    word in two or more screen names, a word in at least a quarter of the requirements (and at least four), and `page` /
    `screen`."""
    words = set(meaningful(title)) | {"page", "screen"}
    count: dict[str, int] = {}
    for name in screen_names:
        for w in meaningful(name):
            count[w] = count.get(w, 0) + 1
    words |= {w for w, n in count.items() if n >= 2}
    texts = [meaningful(r.text) for r in reqs]
    in_texts: dict[str, int] = {}
    for ws in texts:
        for w in ws:
            in_texts[w] = in_texts.get(w, 0) + 1
    words |= {w for w, n in in_texts.items() if n >= 4 and n * 4 >= len(texts)}
    return frozenset(words)


def overlap(requirement: str, scope_line: str, common: frozenset[str] | set[str] = frozenset()) -> bool:
    """Does `requirement` fall inside `scope_line` (an Out of scope bullet)? Most of the line's words are in the text. The
    `common` words of the design are not counted on either side; a line that lost words that way needs only as many shared
    words as it has left (at most `OVERLAP_MIN`), and a line with none left matches nothing."""
    full = meaningful(scope_line)
    a, b = meaningful(requirement) - common, full - common
    if not b:
        return False
    need = OVERLAP_MIN if len(b) == len(full) else min(OVERLAP_MIN, len(b))
    shared = len(a & b)
    return shared >= need and shared / len(b) >= OVERLAP_SHARE


def out_of_scope_lines(body: str) -> list[str]:
    """The bullets of `## Out of scope` of a ticket body."""
    m = re.search(r"^## Out of scope[ \t]*$", body, re.M)
    if m is None:
        return []
    nxt = re.search(r"^## ", body[m.end():], re.M)
    section = body[m.end(): m.end() + nxt.start() if nxt else len(body)]
    return [ln[2:].strip() for ln in section.splitlines() if ln.startswith("- ") and ln[2:].strip()]


def is_split_text(text: str) -> bool:
    """The text is about the split: its phrase opens the text (a passing mention of Finish or the split is not enough)."""
    m = _SPLIT_TEXT.search(text)
    return m is not None and m.start() <= SUBJECT_WITHIN


def screen_subject(text: str, names: list[str]) -> str | None:
    """The screen `text` is about: the one screen it names, when the name opens the text. A text that names several
    screens, or one far into the text, is not about a screen (the split agent decides)."""
    low = text.lower()
    found = [(low.find(n.lower()), n) for n in sorted(set(names), key=len, reverse=True) if n and n.lower() in low]
    # a name inside a longer found name is the same mention
    found = [(i, n) for i, n in found if not any(n != m and n.lower() in m.lower() for _, m in found)]
    if len(found) != 1:
        return None
    i, n = found[0]
    return n if i <= SUBJECT_WITHIN else None


def split_order(tickets: list[Any]) -> list[str]:
    """The keys of `tickets` in build order (a blocker first; the given order otherwise)."""
    keys = [t.key for t in tickets]
    blockers = {t.key: [k for k in t.blocked_by if k in keys] for t in tickets}
    out: list[str] = []
    while len(out) < len(keys):
        ready = [k for k in keys if k not in out and all(b in out for b in blockers[k])]
        if not ready:  # a cycle: check_split refuses it before; keep the rest as given
            ready = [k for k in keys if k not in out]
        out.append(ready[0])
    return out


def _verify_of(text: str) -> str:
    return "unit" if _BACKEND.search(text) else "e2e"


def build_requirements(brief: DesignBrief, flows: list[Flow], carry: list[str]) -> list[Requirement]:
    """One requirement per screen × state, **Data shown** bullet, **Constraints** bullet, flow and carry item, in that
    order (ids `R1`, `R2`, ...: the order is fixed so a proposal and a finish agree)."""
    out: list[Requirement] = []
    names = [s.name for s in brief.screens]

    def screen_in(text: str) -> str | None:
        return screen_subject(text, names)

    def add(text: str, kind: str, source: str, verify: str, screen: str | None = None, state: str | None = None) -> None:
        split = kind in ("data", "constraint", "carry") and is_split_text(text)
        out.append(Requirement(
            id=f"R{len(out) + 1}", text=clip(text, 1000), kind=kind, screen=None if split else screen, state=state,  # type: ignore[arg-type]
            source=source, verify="manual" if split else verify, split_check=split,  # type: ignore[arg-type]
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


_LAYOUT_HEAD = re.compile(r"^## Layout[ \t]*$", re.M)
_LAYOUT_LINE = re.compile(r"^\s*[-*]\s+(Look|Interactions)\s*:\s*(\S.*?)\s*$", re.I)


def layout_lines(body: str) -> list[tuple[str, str, str]]:
    """`(screen, "Look" | "Interactions", text)` for each such line of the ticket's `## Layout`, in order. A screen that
    only points at another ticket's entry (`- From: ... (same screen)`) has none: the other ticket owns them."""
    m = _LAYOUT_HEAD.search(body or "")
    if m is None:
        return []
    nxt = re.search(r"^## ", body[m.end():], re.M)
    text = body[m.end(): m.end() + nxt.start() if nxt else len(body)]
    out: list[tuple[str, str, str]] = []
    screen, shared = "", False
    pending: list[tuple[str, str, str]] = []
    for line in text.splitlines():
        h = re.match(r"^###\s+(.+?)\s*$", line)
        if h:
            if not shared:
                out += pending
            screen, shared, pending = " ".join(h.group(1).split()), False, []
            continue
        if re.match(r"^\s*[-*]\s+From\s*:", line, re.I):
            shared = True
            continue
        item = _LAYOUT_LINE.match(line)
        if item and screen:
            pending.append((screen, item.group(1).capitalize(), " ".join(item.group(2).split())))
    if not shared:
        out += pending
    return out


def layout_requirements(tickets: list[Any], start: int) -> tuple[list[Requirement], dict[str, list[str]]]:
    """#1303: every Look and Interactions line of the Layout of the tickets is a requirement (`R<start+1>`…), owned by the
    ticket whose Layout has the line. Look is verified by a screenshot, Interactions by a test. Returns the requirements
    and the ids per ticket key."""
    out: list[Requirement] = []
    owners: dict[str, list[str]] = {}
    for t in tickets:
        if getattr(t, "backend", False):
            continue
        for screen, kind, text in layout_lines(getattr(t, "body", "") or ""):
            look = kind == "Look"
            r = Requirement(
                id=f"R{start + len(out) + 1}", text=clip(f"{screen} {kind.lower()}: {text}", 1000), kind="layout",
                screen=screen if look else None, source=f"layout: {screen} ({t.key})", verify="screenshot" if look else "e2e",
            )
            out.append(r)
            owners.setdefault(t.key, []).append(r.id)
    return out, owners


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


_CRIT_REQ = re.compile(r"\[(R\d+)\]")


def named_requirements(drafts: list[Any], criteria_of: Any) -> dict[str, list[str]]:
    """requirement id → the keys of the tickets whose acceptance criteria name it (`[R7]`), in ticket order.
    `criteria_of(body)` gives the criteria of a body; the line that lists every owned requirement is not a naming."""
    out: dict[str, list[str]] = {}
    for d in drafts:
        for crit in criteria_of(d.body):
            if "mifal:requirements-met" in crit:
                continue
            for rid in dict.fromkeys(_CRIT_REQ.findall(crit)):
                if d.key not in out.setdefault(rid, []):
                    out[rid].append(d.key)
    return out


def req_screen(r: Requirement) -> str | None:
    """The screen a requirement is about: its own, or the one of the Layout line it came from (`layout: <screen> (<key>)`;
    an Interactions line has no screen of its own)."""
    if r.screen:
        return r.screen
    m = re.match(r"^layout:\s*(.+?)\s*\([^()]*\)\s*$", r.source or "")
    return m.group(1) if m else None


def default_req_owners(
    drafts: list[SplitDraft], reqs: list[Requirement], agent: dict[str, str] | None = None,
    named: dict[str, list[str]] | None = None, common: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """Give each requirement to one ticket. One nobody listed (`agent`: id → ticket key, what the split agent listed) goes
    to the ticket whose acceptance criterion names it (`named`: id → keys; several: the one that builds its screen, else
    the first). Else a screen or state goes to the ticket that covers it, a flow to the ticket that wires it, one whose
    subject is a screen to the ticket that owns the screen. A requirement about the split itself (`split_check`) goes to
    no ticket. A requirement with no clear screen goes to the ticket the split agent chose, else to the ticket whose
    words fit it best, never to one whose Out of scope excludes it (`common`: the words of the whole design, not counted).
    Returns the ids that had no agent choice and no ticket naming them (the person at Finish should look). Call after
    `default_owners` / `order_by_flows`."""
    agent = agent or {}
    named = named or {}
    for d in drafts:
        d.requirements = []
    if not drafts:
        return []

    def by_screen(screen: str | None, state: str | None = None, among: list[SplitDraft] | None = None) -> SplitDraft | None:
        if not screen:
            return None
        pool = among if among is not None else drafts
        exact = next((d for d in pool if any(s.screen == screen and s.state == (state or "") for s in d.screens)), None)
        return exact or next((d for d in pool if any(s.screen == screen for s in d.screens)), None)

    def fit(r: Requirement) -> SplitDraft:
        chosen = next((d for d in drafts if d.key == agent.get(r.id)), None)
        if chosen is not None:
            return chosen
        allowed = [d for d in drafts if not any(overlap(r.text, ln, common) for ln in out_of_scope_lines(d.body))] or drafts

        def score(d: SplitDraft) -> int:
            return len(meaningful(r.text) & meaningful(f"{d.title} {d.body.split('## ')[0]}"))

        return max(allowed, key=lambda d: (score(d), -allowed.index(d)))

    unclear: list[str] = []
    for r in reqs:
        if r.split_check:
            continue
        owner: SplitDraft | None = None
        namers = [d for d in drafts if d.key in named.get(r.id, [])]
        if namers and r.id not in agent:
            owner = by_screen(req_screen(r), r.state, namers) or namers[0]
        if owner is None and r.kind == "flow":
            fid = r.source.removeprefix("flow ").strip()
            owner = next((d for d in drafts if fid in d.flows), None)
        if owner is None:
            owner = by_screen(r.screen, r.state)
        if owner is None and r.kind in ("data", "constraint", "carry"):
            if r.id not in agent and not namers:
                unclear.append(r.id)
            owner = fit(r)
        (owner or drafts[0]).requirements.append(r.id)
    return unclear


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def _decision_text(answer: str) -> str:
    """An answer as a build ticket says it: the designer's is marked, the owner's correction overrides the demo."""
    if is_designer_decided(answer):
        return f"Designer decided: {decided_body(answer)}"
    if is_corrected(answer):
        return f"{decided_body(answer)} (the owner's correction: it overrides what the demo and its screenshots show)"
    return answer


def decisions_by_ticket(
    brief_md: str, open_questions: list[str], reqs: list[Requirement], owners: dict[str, list[str]], first: str,
) -> dict[str, list[tuple[str, str]]]:
    """question → answer, per ticket key: a question goes to the owners of the requirements it shares at least two words
    with, else to the first ticket (so no answer is lost). `owners`: ticket key → requirement ids."""
    given = answers(brief_md)
    owner_of = {rid: key for key, ids in owners.items() for rid in ids}
    out: dict[str, list[tuple[str, str]]] = {}
    for q in open_questions:
        if q not in given or is_pending(given[q]):
            continue
        qw = _words(q)
        keys = [owner_of[r.id] for r in reqs if r.id in owner_of and len(qw & _words(r.text)) >= 2]
        for key in dict.fromkeys(keys or [first]):
            out.setdefault(key, []).append((q, _decision_text(given[q])))
    return out


def add_acceptance(body: str, line: str) -> str:
    m = re.search(rf"^{re.escape(ACCEPTANCE_HEADING)}[ \t]*\n", body, re.M)
    if m is None:
        return body.rstrip() + f"\n\n{ACCEPTANCE_HEADING}\n\n{line}\n"
    nxt = re.search(r"^## ", body[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(body)
    head, tail = body[:end].rstrip("\n"), body[end:]
    return head + "\n" + line + "\n" + ("\n" + tail if tail else "")


def _with_built(text: str) -> str:
    """`text` plus the note that an issue it names (`(#1128)`) already built it."""
    m = _BUILT_IN.search(text)
    return text if m is None else f"{text} — {BUILT_NOTE.format(n=m.group(1))}"


def apply_requirements(body: str, owned: list[Requirement], decisions: list[tuple[str, str]] | None = None) -> str:
    """The body with `## Requirements` (one `- [R7] <text> (verify: screenshot)` line per owned requirement), one
    acceptance line that refers to the ids and, when there are answers, `## Decisions`. What an earlier call added is
    replaced, so the result is the same however often it runs."""
    for o, c in ((REQ_OPEN, REQ_CLOSE), (DEC_OPEN, DEC_CLOSE)):
        body = re.sub(rf"\n*{re.escape(o)}.*?{re.escape(c)}\n*", "\n\n", body, flags=re.S)
    body = _MET_LINE.sub("", body).rstrip() + "\n"
    if owned:
        ids = " ".join(f"[{r.id}]" for r in owned)
        body = add_acceptance(body, f"- Every requirement under Requirements is met: {ids} <!-- mifal:requirements-met -->")
        lines = [
            REQ_OPEN, REQ_HEADING, "",
            "Each requirement has an ID; the acceptance criteria refer to them. `verify` is the planned evidence.", "",
            *[f"- [{r.id}] {_with_built(' '.join(r.text.split()))} (verify: {r.verify})" for r in owned], REQ_CLOSE,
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
        item = r.model_copy(update={"ticket": "split" if r.split_check else ticket_of.get(r.id, r.ticket)}).model_dump()
        data.append(item)
    return (json.dumps({"requirements": data}, indent=2, ensure_ascii=False) + "\n").encode()
